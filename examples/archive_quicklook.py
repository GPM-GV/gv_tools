"""Archive file selection and time subsetting for check_gv_tools.ipynb."""

from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from gv_tools import io


DEFAULT_UNITS = {
    "RM60": "RM60-1",
    "R.M. Young": "PIERS0042",
    "WS800": "PIERS0042",
    "Met One": "GAIL",
    "PIERS gauge": "PIERS0042",
    "PIERS Parsivel": "PIERS0042",
    "APU Parsivel": "apu07",
    "2DVD": "2dvd_sn37",
    "MRR2": "mrr2-02",
    "MRRPro": "mrrpro-01",
    "Scanning radar": "radar",
}
PIERS_FIELDS = {"R.M. Young": "WX", "WS800": "WS800", "PIERS gauge": "TB",
                "PIERS Parsivel": "Parsivel"}


def time_period(day_text, start_text, end_text):
    start_text = "00:00" if start_text is None else start_text
    end_text = "24:00" if end_text is None else end_text
    day = date.fromisoformat(day_text)
    start = datetime.combine(day, datetime.strptime(start_text, "%H:%M").time())
    end = (datetime.combine(day + timedelta(days=1), time.min) if end_text == "24:00"
           else datetime.combine(day, datetime.strptime(end_text, "%H:%M").time()))
    if end <= start:
        raise ValueError("END_TIME must follow START_TIME on the selected day. Use 24:00 for midnight.")
    return pd.Timestamp(start), pd.Timestamp(end)


def archive_files(root, instrument, unit, start, end, radar_file=None):
    """Search only the selected instrument, unit and archive dates."""
    root = Path(root).expanduser().resolve()
    if instrument != "Scanning radar" and not root.is_dir():
        raise FileNotFoundError(f"Archive mount unavailable: {root}")
    if instrument != "Scanning radar" and (not unit or Path(unit).name != unit or unit in {".", ".."}):
        raise ValueError("UNIT must be a station or instrument directory name.")
    day = start.date()
    month = start.strftime("%Y%m")
    stamp = start.strftime("%Y%m%d")
    next_day = day + timedelta(days=1)
    if instrument == "Scanning radar":
        if radar_file is None:
            raise ValueError("Set RADAR_FILE to a real Level II, SIGMET/IRIS, UF or CF/Radial volume.")
        path = (root / Path(radar_file).expanduser()).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Radar volume not found: {path}")
        return [path]
    if instrument == "RM60":
        folder = root / "RM60" / unit / day.strftime("%Y/%m/%d")
        if folder.is_dir() and any(p.is_file() and not p.name.startswith(".") for p in folder.glob("*.csv")):
            return [folder]
        raise FileNotFoundError(f"No RM60 logger CSVs in {folder}")
    if instrument in PIERS_FIELDS:
        folder = root / "PIERS_Gauges_Daily" / unit
        def packets(d):
            directory = folder / d.strftime("%Y/%m/%d")
            return sorted(p for p in directory.glob(f"{unit}_{PIERS_FIELDS[instrument]}_{d:%Y%m%d}*")
                          if p.suffix.lower() in {".csv", ".zip", ".dat"})
        paths = packets(day)
        if paths and instrument == "PIERS Parsivel" and end.date() == next_day:
            paths.extend(packets(next_day))
        if paths and instrument == "PIERS gauge":
            # Rate calculations need context on both sides of the selected interval.
            if start.time() == time.min:
                paths = packets(day - timedelta(days=1)) + paths
            if end.date() == next_day:
                paths.extend(packets(next_day))
        folder = folder / day.strftime("%Y/%m/%d")
    elif instrument == "APU Parsivel":
        folder = root / "apu" / unit
        paths = []
        # A telegram stamped in the following hour can complete the last minute.
        for hour in pd.date_range(start.floor("h"), end.floor("h"), freq="h"):
            directory = folder / hour.strftime("%Y%m")
            paths.extend(sorted(p for p in directory.glob(f"{unit}_{hour:%Y%m%d%H}.*")
                                if p.suffix.lower() in {".zip", ".dat", ".csv"}))
    elif instrument == "Met One":
        folder = root / "aio"
        paths = list(folder.glob(f"AIO_{unit}_{month}.dat"))
        if day.day == 1 and start.time() == time.min:
            previous = day - timedelta(days=1)
            paths = list(folder.glob(f"AIO_{unit}_{previous:%Y%m}.dat")) + paths
    elif instrument == "2DVD":
        folder = root / "2dvd" / unit / "ascii"
        base = day.strftime("V%y%j.drops")
        # A plain file and its compressed copy contain the same day's drops.
        paths = [p for ext in (".txt", ".zip", ".tgz", ".tar.gz", ".txt.zip")
                 if (p := folder / (base + ext)).is_file()][:1]
    elif instrument == "MRR2":
        folder = root / "mrr" / unit / "NetCDF" / month
        base = day.strftime("%m%d.ave.nc")
        paths = [p for p in (folder / base, folder / (base + ".zip")) if p.is_file()][:1]
    elif instrument == "MRRPro":
        folder = root / "mrr" / unit / "NetCDF" / month / stamp
        paths = []
        for hour in pd.date_range(start.floor("h"), end.ceil("h"), freq="h", inclusive="left"):
            base = hour.strftime("%Y%m%d_%H0000.nc")
            paths.extend([p for p in (folder / base, folder / (base + ".zip")) if p.is_file()][:1])
    else:
        raise ValueError(f"Choose an instrument from {', '.join(DEFAULT_UNITS)}")
    if not paths:
        raise FileNotFoundError(f"No {instrument} files for {unit} on {day} in {folder}")
    return paths


def subset_time(data, start, end):
    """Select [start, end) from an xarray time coordinate or a pandas frame."""
    if isinstance(data, xr.Dataset):
        times = pd.DatetimeIndex(data.time.values)
        return data.isel(time=(times >= start) & (times < end))
    times = pd.DatetimeIndex(data["time"] if "time" in data else data.index)
    if times.tz is not None:
        times = times.tz_convert("UTC").tz_localize(None)
    return data.loc[(times >= start) & (times < end)]


def read_mrr_window(paths, model, start, end):
    """Keep plotted time-height fields in memory while reading hourly spectra."""
    names = ["MRR_H", "MRR_Capital_Z", "MRR_W", "MRR_RR", "Ze", "VEL", "RR",
             "reflectivity_factor", "radial_velocity", "spectrum_width"]
    frames = []
    for path in paths:
        with io.read_mrr(path) as ds:
            if ds.attrs["mrr_model"] != model:
                raise ValueError(f"Expected {model} in {path}, found {ds.attrs['mrr_model']}")
            selected = subset_time(ds[[name for name in names if name in ds]], start, end)
            if selected.sizes["time"]:
                frames.append(selected.load())
    if not frames:
        raise ValueError(f"No {model} profiles between {start} and {end}.")
    result = xr.concat(frames, dim="time", data_vars="minimal", coords="minimal", join="exact").sortby("time")
    return result.isel(time=~result.indexes["time"].duplicated())


def radar_sweep(path, start, end):
    """Select the first full sweep in the requested UTC period."""
    from netCDF4 import num2date

    volume = io.read_radar(path)
    clock = volume.time
    for index, rays in enumerate(volume.iter_slice()):
        ticks = clock["data"][rays]
        if not len(ticks):
            continue
        lo, hi = pd.to_datetime(num2date([np.min(ticks), np.max(ticks)], clock["units"],
                                         only_use_cftime_datetimes=False))
        if start <= lo and hi < end:
            return volume.extract_sweeps([index]), index, lo, hi
    raise ValueError(f"No complete sweep in {path.name} between {start} and {end} UTC.")


def render_quicklook(root, workspace, instrument, unit, day, start_time=None, end_time=None,
                     radar_file=None, tip_depth_mm=None):
    """Read one archive day and return the selected observations and saved PNG path."""
    start, end = time_period(day, start_time, end_time)
    paths = archive_files(root, instrument, unit, start, end, radar_file)
    rain = sweep = None
    if instrument in ("R.M. Young", "WS800", "Met One"):
        reader = io.read_ws800_full if instrument == "WS800" else io.read_aio
        observations = subset_time(reader(paths, XARRAY=True, site_id=unit), start, end)
    elif instrument in ("APU Parsivel", "PIERS Parsivel"):
        daily = io.read_parsivel(paths, start_date=day, end_date=day, include_header=True)
        observations = subset_time(daily, start, end)
        if not observations.telegram_count.sum().item():
            raise ValueError(f"No Parsivel telegrams in the selected period for {unit} on {day}")
    elif instrument == "RM60":
        reports = io.read_rm60(paths[0], day=day)
        observations = subset_time(reports, start, end)
    elif instrument == "PIERS gauge":
        gauge = io.read_gauge(paths)
        counters = gauge[gauge.measurement.str.fullmatch(r"TB_.*_tips", case=False)]
        observations = subset_time(counters, start, end)
        rain = None
        if tip_depth_mm is not None and not observations.empty:
            rain = subset_time(io.tipping_bucket_rain(counters, tip_depth_mm=tip_depth_mm), start, end)
    elif instrument == "2DVD":
        observations = subset_time(io.read_2dvd(paths[0], date=day), start, end)
    elif instrument in ("MRR2", "MRRPro"):
        observations = read_mrr_window(paths, instrument, start, end)
    else:
        observations, sweep, first_ray, last_ray = radar_sweep(paths[0], start, end)

    output = plot_archive_period(observations, workspace, instrument, unit, start, end, paths,
                                 rain=rain, sweep=sweep)
    return observations, output


def plot_archive_period(observations, workspace, instrument, unit, start, end, paths, *,
                        rain=None, sweep=None, title=None, figsize=None, dpi=150, **style):
    """Plot a selected instrument dataset and return the saved PNG path."""
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from gv_tools import graph

    day = start.date().isoformat()
    window = (start.strftime("%H:%M"), "24:00" if end.date() != start.date() else end.strftime("%H:%M"))
    period = "_".join(value.replace(":", "") for value in window)
    label = instrument.lower().replace(".", "").replace(" ", "_")
    identity = paths[0].stem if instrument == "Scanning radar" else unit
    output = workspace / "Output" / "check_gv_tools" / day / f"{identity}_{label}_{start:%Y%m%d}_{period}.png"
    title = title or f"{unit} | {instrument} | {day} | {window[0]}–{window[1]}"

    if instrument != "Scanning radar":
        count = len(observations) if isinstance(observations, pd.DataFrame) else observations.sizes["time"]
        if not count:
            raise ValueError(f"No observations in the selected period: {title}")

    output.parent.mkdir(parents=True, exist_ok=True)
    if instrument in ("R.M. Young", "Met One", "WS800"):
        plot_weather = graph.plot_ws800_full_quicklook if instrument == "WS800" else graph.plot_aio_quicklook
        fig = plot_weather(observations, savefig=output, title=title, **style)
    elif instrument in ("APU Parsivel", "PIERS Parsivel"):
        fig = graph.plot_parsivel_quicklook(observations, day=day, savefig=output, title=title, **style)
    elif instrument == "RM60":
        fig = graph.plot_rm60_quicklook(observations, savefig=output, unit=unit, time_window=window, title=title, **style)
    elif instrument == "PIERS gauge":
        fig, axes = plt.subplots(1 if rain is None else 2, 1, squeeze=False, sharex=True,
                                 figsize=(10, 5), layout="constrained")
        ax = axes[0, 0]
        colors = style.pop("colors", {})
        line_color = style.pop("color", None)
        for name, records in observations.groupby("measurement"):
            ax.step(records.index, records.value, where="post", label=name, color=colors.get(name, line_color), **style)
        ax.set(title=title, ylabel="Counter (tips)")
        ax.legend()
        if rain is not None:
            ax_rate = axes[1, 0]
            for name in rain.columns[rain.columns.str.endswith("_rate_mm_h")]:
                ax_rate.step(rain.index, rain[name], where="post", label=name, color=colors.get(name, line_color), **style)
            ax_rate.set_ylabel("Rain rate (mm/h)")
            ax_rate.legend()
        axes[-1, 0].set_xlabel("UTC")
    elif instrument == "2DVD":
        fig, ax = plt.subplots(figsize=(7, 4), layout="constrained")
        diameter_limits = style.pop("diameter_limits", None)
        velocity_limits = style.pop("velocity_limits", None)
        scatter_style = {"s": 6, "alpha": 0.4, "rasterized": True, **style}
        ax.scatter(observations.reported_diameter_mm, observations.measured_velocity_m_s,
                   **scatter_style)
        ax.set(title=title, xlabel="Reported diameter (mm)", ylabel="Measured fall velocity (m/s)",
               xlim=diameter_limits, ylim=velocity_limits)
    elif instrument in ("MRR2", "MRRPro"):
        names = {"MRR_Capital_Z": "Reflectivity", "MRR_W": "Fall velocity", "MRR_RR": "Rain rate",
                 "Ze": "Reflectivity", "VEL": "Radial velocity", "RR": "Rain rate",
                 "reflectivity_factor": "Reflectivity", "radial_velocity": "Radial velocity",
                 "spectrum_width": "Spectrum width"}
        fields = style.pop("fields", None)
        if fields is None:
            fields = [name for name in names if name in observations]
        if not fields or any(name not in names or name not in observations for name in fields):
            raise ValueError(f"Choose MRR fields from {[name for name in names if name in observations]}.")
        labels = {name: f"{names[name]} ({observations[name].attrs.get('units', '')})".replace(" ()", "")
                  for name in fields}
        style.setdefault("field_labels", labels)
        fig = graph.plot_mrr_time_height_quicklook(observations, fields, savefig=output,
                                                  time_range=(start, end), title=title, **style)
    else:
        field = style.pop("field", None)
        if field is None:
            preferred = ("reflectivity", "reflectivity_horizontal", "corrected_reflectivity")
            field = next((name for name in preferred if name in observations.fields), next(iter(observations.fields)))
        if field not in observations.fields:
            raise ValueError(f"Choose a radar field from {list(observations.fields)}.")
        if observations.nrays == 1:
            fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
            values = observations.get_field(0, field)[0]
            max_range = style.pop("max_range_km", None)
            ax.scatter(observations.range["data"] / 1000, values, c=values, **style)
            if max_range is not None:
                ax.set_xlim(0, max_range)
            ax.set(title=f"{title} | sweep {sweep}", xlabel="Range (km)",
                   ylabel=f"{field} ({observations.fields[field].get('units', '')})")
        elif observations.scan_type.lower() == "ppi":
            style.setdefault("add_borders", False)
            style.setdefault("add_map_features", False)
            fig = graph.plot_radar_ppi_quicklook(observations, field=field, savefig=output,
                                                 title=title, **style)
        elif observations.scan_type.lower() == "rhi":
            fig = graph.plot_radar_rhi_quicklook(observations, field=field, savefig=output, title=title, **style)
        else:
            raise ValueError(f"Unsupported scan geometry: {observations.scan_type}")

    # Use the requested bounds even when reports cover only part of the interval.
    for axis in fig.axes:
        if isinstance(axis.xaxis.get_major_locator(), mdates.DateLocator):
            axis.set_xlim(start, end)
            locator = mdates.AutoDateLocator(minticks=3, maxticks=10)
            axis.xaxis.set_major_locator(locator)
            axis.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    if figsize is not None:
        fig.set_size_inches(*figsize)
    fig.savefig(output, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return output
