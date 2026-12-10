"""Vaisala RM60 interval CSVs and diameter-resolved observations."""

from __future__ import annotations

import csv
from datetime import date
from io import StringIO
from pathlib import Path
import re

import numpy as np
import pandas as pd
import xarray as xr


def _read_interval(path: Path, day: date | None) -> pd.DataFrame:
    # Validate widths before pandas can silently pad a short row or infer an index.
    try:
        contents = path.read_text(encoding="utf-8-sig")
        reader = csv.reader(StringIO(contents), strict=True)
        header = next(reader, [])
        # Newer logger exports prefix the CSV header with one location record.
        location_row = (len(header) == 2 and header[0].startswith("latitude=")
                        and header[1].startswith("longitude="))
        if location_row:
            header = next(reader, [])
        if "time" not in header or len(set(header)) != len(header) or "" in header:
            raise ValueError("expected unique, nonempty column names including 'time'")
        if "source_file" in header:
            raise ValueError("logger column conflicts with 'source_file'")
        for row in reader:
            if row and len(row) != len(header):
                raise ValueError(f"line {reader.line_num} has {len(row)} fields, expected {len(header)}")
        interval_df = pd.read_csv(StringIO(contents), skiprows=int(location_row), dtype={"time": "string", "status": "string"},
                            keep_default_na=False, na_values=["", "NaN"])
        times = interval_df["time"]
        if not times.str.fullmatch(r"[0-9]{14}").fillna(False).all():
            raise ValueError("expected 14 digits (YYYYMMDDhhmmss) in every time field")
        interval_df["time"] = pd.to_datetime(times, format="%Y%m%d%H%M%S", errors="raise")
        if day is not None and not interval_df["time"].dt.date.eq(day).all():
            raise ValueError(f"observation outside selected day {day}")
    except (ValueError, csv.Error) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    interval_df["source_file"] = path.name
    return interval_df


def read_rm60(source: str | Path, *, day: date | str | None = None) -> pd.DataFrame:
    """Read one logger CSV or the CSV files directly inside one unit's day directory.

    Return all original columns, a timezone-naive logger time and the source
    basename. Retain duplicate reports and their stable file order. Supply an
    ISO date to validate the selected day. An archive directory ending in
    YYYY/MM/DD supplies this date automatically.
    """
    path = Path(source).expanduser()
    expected = date.fromisoformat(day) if isinstance(day, str) else day
    directory = path if path.is_dir() else path.parent
    if expected is None and re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", "/".join(directory.parts[-3:])):
        expected = date(*map(int, directory.parts[-3:]))
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.is_file()
                       and not p.name.startswith(".") and p.suffix.lower() == ".csv")
        if not files:
            raise FileNotFoundError(f"No RM60 CSV files in {path}")
    else:
        files = [path]

    interval_frames = []
    for path in files:
        interval_df = _read_interval(path, expected)
        if interval_frames and set(interval_df.columns) != set(interval_frames[0].columns):
            raise ValueError(f"{path}: column names differ from {files[0].name}")
        interval_frames.append(interval_df)
    daily_df = pd.concat(interval_frames, ignore_index=True)
    if daily_df["time"].dt.normalize().nunique() > 1:
        raise ValueError(f"{source}: expected observations from one logger day")
    return daily_df.sort_values("time", kind="stable", ignore_index=True)


def rm60_dsd_dataset(daily_df: pd.DataFrame) -> xr.Dataset:
    """Unpack logger bins using the time column or the frame's DatetimeIndex."""
    if "time" in daily_df.columns:
        times = daily_df["time"]
    elif isinstance(daily_df.index, pd.DatetimeIndex):
        times = daily_df.index
    else:
        raise ValueError("DSD observations require a time column or a DatetimeIndex")
    bins = []
    for name in daily_df.columns:
        if name.lower().startswith("dsd"):
            match = re.fullmatch(r"dsd\d*_([\d.]+)-([\d.]+)mm", name, re.IGNORECASE)
            if not match:
                raise ValueError(f"Cannot read diameter limits from {name!r}")
            bins.append((float(match[1]), float(match[2]), name))
    if not bins:
        raise ValueError("No DSD columns found (expected e.g. dsd01_0.17-0.26mm)")
    bins.sort()
    lowers, uppers, columns = zip(*bins)
    lower = np.array(lowers)
    upper = np.array(uppers)
    if (lower < 0).any() or (lower >= upper).any() or not np.array_equal(upper[:-1], lower[1:]):
        raise ValueError("Expected ordered, contiguous diameter classes of positive width")

    dsd_df = daily_df.loc[:, list(columns)].apply(pd.to_numeric, errors="raise")
    dsd_ds = xr.Dataset(
        data_vars={"drop_size_distribution": (
            ("time", "drop_diameter"), dsd_df.to_numpy(dtype=float, na_value=np.nan),
            {"long_name": "Drop size distribution as reported by the RM60 logger", "units": "m-3 mm-1"},
        )},
        coords={
            "time": times.to_numpy(),
            "drop_diameter": ("drop_diameter", (lower + upper) / 2, {"units": "mm"}),
            "drop_diameter_lower": ("drop_diameter", lower, {"units": "mm"}),
            "drop_diameter_upper": ("drop_diameter", upper, {"units": "mm"}),
            "drop_diameter_width": ("drop_diameter", upper - lower, {"units": "mm"}),
            "source_column": ("drop_diameter", list(columns)),
        },
    )
    for name, units in (("reflectivity_dBZ", "dBZ"), ("precip_intensity_mmh", "mm/h"), ("precip_accum_mm", "mm")):
        if name in daily_df:
            data = pd.to_numeric(daily_df[name], errors="raise")
            dsd_ds[name] = ("time", data.to_numpy(dtype=float, na_value=np.nan), {"units": units})
    if "precip_type_synop" in daily_df:
        codes = pd.to_numeric(daily_df["precip_type_synop"], errors="raise")
        dsd_ds["precip_type_synop"] = (
            "time", codes.to_numpy(dtype=float, na_value=np.nan),
            {"long_name": "RM60 precipitation type", "code_table": "WMO 4680"},
        )
    return dsd_ds
