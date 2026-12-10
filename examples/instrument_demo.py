"""Daily archive windows and inline figures for the instrument demonstration."""

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from IPython.display import Image, display
from pandas import Timestamp

from archive_catalog import ArchiveCatalog
from archive_quicklook import archive_files, plot_archive_period, subset_time, time_period


@dataclass
class ArchiveDay:
    workspace: Path
    instrument: str
    station: str
    start: Timestamp
    end: Timestamp
    files: list[Path]

    @property
    def date(self):
        return self.start.date().isoformat()

    def select(self, observations):
        """Keep reports from the start time up to, but excluding, the end time."""
        return subset_time(observations, self.start, self.end)

    def plot(self, observations, **options):
        if self.instrument != "Scanning radar":
            count = observations.sizes["time"] if hasattr(observations, "sizes") else len(observations)
            if not count or (self.instrument.endswith("Parsivel") and not observations.telegram_count.sum().item()):
                print(f"No observations for {self.station} in the selected period on {self.date}.")
                return
        path = plot_archive_period(observations, self.workspace, self.instrument, self.station,
                                   self.start, self.end, self.files, **options)
        display(Image(filename=str(path), width=850))
        print(path.relative_to(self.workspace))


class ArchiveDemo:
    def __init__(self, root, workspace):
        self.root = Path(root).expanduser()
        self.workspace = Path(workspace).expanduser()
        self.catalog = ArchiveCatalog(self.root)

    def days(self, instrument, station, *, dates, times, radar_file=None):
        """Yield the selected archive days, resolving open date bounds from the station inventory."""
        first, last = [date.fromisoformat(value) if value is not None else None for value in dates]
        if first and last and first > last:
            raise ValueError("The end date must be on or after the start date.")
        if first is None or last is None:
            catalog = self.catalog
            if instrument == "Scanning radar":
                catalog = ArchiveCatalog(self.root, radar_file)
                units = catalog.units(instrument)
                if units:
                    station = units[0]
            available = [date.fromisoformat(value) for value in catalog.dates(instrument, station)]
            selected = (day for day in available if (first is None or first <= day) and (last is None or day <= last))
        else:
            selected = (first + timedelta(days=i) for i in range((last - first).days + 1))
        found = False
        for day in selected:
            start, end = time_period(day.isoformat(), *times)
            try:
                files = archive_files(self.root, instrument, station, start, end, radar_file)
            except FileNotFoundError as exc:
                print(exc)
                continue
            found = True
            yield ArchiveDay(self.workspace, instrument, station, start, end, files)
        if not found and (first is None or last is None):
            print(f"No archive files for {station} in the selected date range.")
