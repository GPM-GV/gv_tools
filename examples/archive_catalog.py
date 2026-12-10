"""Discover station and day choices using the same layouts as archive_quicklook."""
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
import csv
import os
import re

from gv_tools import io
from archive_quicklook import PIERS_FIELDS


def _children(path):
    return path.iterdir() if path.is_dir() else ()


def _digits(path, size):
    if path.is_dir():
        with os.scandir(path) as entries:
            for entry in entries:
                if len(entry.name) == size and entry.name.isascii() and entry.name.isdigit() and entry.is_dir():
                    yield Path(entry.path)


def _filenames(folder):
    if folder.is_dir():
        with os.scandir(folder) as entries:
            for entry in entries:
                if not entry.name.startswith(".") and entry.is_file():
                    yield entry.name


def _iso(stamp):
    try:
        return date.fromisoformat(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}").isoformat()
    except ValueError:
        return None


def _day_folders(station):
    for year in _digits(station, 4):
        for month in _digits(year, 2):
            for folder in _digits(month, 2):
                stamp = year.name + month.name + folder.name
                day = _iso(stamp)
                if day:
                    yield folder, stamp, day


def _rm60_has_reports(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream)
        header = next(rows, [])
        if len(header) == 2 and header[0].startswith("latitude=") and header[1].startswith("longitude="):
            header = next(rows, [])
        return "time" in header and any(row for row in rows)


class ArchiveCatalog:
    """Cache file inventories for this notebook session. Recreate to refresh."""

    def __init__(self, root, radar_file=None):
        self.root = Path(root).expanduser().resolve()
        self.radar_file = radar_file
        self._piers = None
        self._units = {}
        self._dates = {}

    def _piers_dates(self):
        if self._piers is None:
            result = {name: defaultdict(set) for name in PIERS_FIELDS}
            by_field = {field: name for name, field in PIERS_FIELDS.items()}
            for station in (self.root / "PIERS_Gauges_Daily").glob("PIERS[0-9]*"):
                for folder, stamp, day in _day_folders(station):
                    for name in _filenames(folder):
                        parts = name.split("_", 2)
                        if (len(parts) == 3 and parts[0] == station.name and parts[1] in by_field
                                and parts[2].startswith(stamp) and name.lower().endswith((".csv", ".dat", ".zip"))):
                            result[by_field[parts[1]]][station.name].add(day)
            self._piers = result
        return self._piers

    def _radar(self):
        if self.radar_file is None:
            return {}
        from netCDF4 import num2date
        path = self.root / Path(self.radar_file).expanduser()
        volume = io.read_radar(path)
        unit = str(volume.metadata.get("instrument_name") or path.stem)
        days = set()
        for rays in volume.iter_slice():
            ticks = volume.time["data"][rays]
            if len(ticks):
                first, last = num2date([ticks.min(), ticks.max()], volume.time["units"])
                if first.strftime("%Y-%m-%d") == last.strftime("%Y-%m-%d"):
                    days.add(first.strftime("%Y-%m-%d"))
        self._dates["Scanning radar", unit] = sorted(days)
        return {unit} if days else set()

    def units(self, instrument):
        if not self.root.is_dir():
            raise FileNotFoundError(f"Archive mount unavailable: {self.root}")
        if instrument not in self._units:
            if instrument in PIERS_FIELDS:
                units = self._piers_dates()[instrument]
            elif instrument == "Scanning radar":
                units = self._radar()
            elif instrument == "Met One":
                units = {m[1] for p in _children(self.root / "aio")
                         if (m := re.fullmatch(r"AIO_([^_]+)_\d{6}\.dat", p.name)) and p.is_file()}
            else:
                family, pattern = {"RM60": ("RM60", "RM60*"), "2DVD": ("2dvd", "2dvd_sn*"),
                                   "APU Parsivel": ("apu", "apu[0-9]*"), "MRR2": ("mrr", "mrr2-*"),
                                   "MRRPro": ("mrr", "mrrpro-*")}[instrument]
                units = [p.name for p in (self.root / family).glob(pattern)
                         if p.is_dir() and next(self._file_days(instrument, p.name), None)]
            self._units[instrument] = sorted(units)
        return self._units[instrument]

    def dates(self, instrument, unit):
        key = instrument, unit
        if key not in self._dates:
            if instrument in PIERS_FIELDS:
                days = self._piers_dates()[instrument].get(unit, ())
            elif instrument == "Met One":
                days = (day for p in sorted((self.root / "aio").glob(f"AIO_{unit}_??????.dat"))
                        for day in io.discover_metone(p))
            else:
                days = self._file_days(instrument, unit)
            self._dates[key] = sorted(set(days))
        return self._dates[key]

    def _file_days(self, instrument, unit):
        if instrument == "RM60":
            for folder, stamp, day in _day_folders(self.root / "RM60" / unit):
                if any(_rm60_has_reports(folder / name) for name in _filenames(folder) if name.endswith(".csv")):
                    yield day
        elif instrument == "2DVD":
            for name in _filenames(self.root / "2dvd" / unit / "ascii"):
                m = re.fullmatch(r"V(\d{2})(\d{3})\.drops\.(?:txt|zip|tgz|tar\.gz|txt\.zip)", name)
                if m and 1 <= int(m[2]) <= 366:
                    year = 2000 + int(m[1])
                    day = date(year, 1, 1) + timedelta(days=int(m[2]) - 1)
                    if day.year == year:
                        yield day.isoformat()
        elif instrument == "APU Parsivel":
            pattern = re.compile(re.escape(unit) + r"_(\d{8})([01]\d|2[0-3])\.(?:zip|csv|dat)")
            for month in _digits(self.root / "apu" / unit, 6):
                for name in _filenames(month):
                    match = pattern.fullmatch(name)
                    if match and match[1].startswith(month.name) and (day := _iso(match[1])):
                        yield day
        else:
            for month in _digits(self.root / "mrr" / unit / "NetCDF", 6):
                if instrument == "MRR2":
                    for p in month.glob(f"{month.name[-2:]}??.ave.nc*"):
                        match = re.fullmatch(r"(\d{4})\.ave\.nc(?:\.zip)?", p.name)
                        if match and (day := _iso(month.name[:4] + match[1])) and p.is_file():
                            yield day
                elif instrument == "MRRPro":
                    for folder in _digits(month, 8):
                        if not folder.name.startswith(month.name) or not (day := _iso(folder.name)):
                            continue
                        if any(re.fullmatch(folder.name + r"_(?:[01]\d|2[0-3])0000\.nc(?:\.zip)?", p.name)
                               and p.is_file() for p in folder.glob(f"{folder.name}_*.nc*")):
                            yield day
