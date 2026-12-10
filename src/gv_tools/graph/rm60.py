"""Daily precipitation quicklooks for Vaisala RM60 logger observations."""

from datetime import time
from numbers import Integral

import numpy as np
import pandas as pd

from ..io.rm60 import rm60_dsd_dataset
from ..quicklooks import _pyplot, _required_output

# Vaisala RM60 guide M213218EN-B, section "RM60 SYNOP codes" (WMO 4680).
RM60_SYNOP_TYPES = {
    0: "No precipitation",
    40: "Precipitation, type unknown",
    50: "Drizzle",
    51: "Light drizzle",
    52: "Moderate drizzle",
    53: "Heavy drizzle",
    57: "Light drizzle and rain",
    58: "Moderate/heavy drizzle and rain",
    60: "Rain",
    61: "Light rain",
    62: "Moderate rain",
    63: "Heavy rain",
    67: "Light rain/drizzle and snow",
    68: "Moderate/heavy rain/drizzle and snow",
    70: "Snow",
    71: "Light snow",
    72: "Moderate snow",
    73: "Heavy snow",
    89: "Hail",
}


def _time_limits(day, time_window):
    day_end = day + pd.Timedelta(days=1)
    if time_window is None:
        return day, day_end

    def clock_time(value):
        if value == "24:00":
            return day_end
        return pd.Timestamp.combine(day.date(), time.fromisoformat(value))

    start, end = map(clock_time, time_window)
    if start >= end:
        raise ValueError("time_window must increase within one logger day")
    return start, end


def _validate_color_edges(colorbar_edges):
    colorbar_edges = np.asarray(colorbar_edges, dtype=float)
    if (colorbar_edges.ndim != 1 or len(colorbar_edges) < 2
            or not np.isfinite(colorbar_edges).all() or colorbar_edges[0] < 0
            or not (np.diff(colorbar_edges) > 0).all()):
        raise ValueError("colorbar_edges must be a strictly increasing sequence of at least two finite nonnegative values")
    return colorbar_edges


def _color_scale(values, bounds, log_scale, edges):
    """Keep observed zeros distinct from positive values below the chosen bounds."""
    from matplotlib.colors import BoundaryNorm, LogNorm, Normalize

    positive = np.isfinite(values) & (values > 0)
    if edges is not None:
        low, high = edges[0], edges[-1]
        norm = BoundaryNorm(edges, len(edges) - 1)
    elif bounds is None:
        low, high = (values[positive].min(), values[positive].max()) if positive.any() else (1., 10.)
        if log_scale:
            # Round auto bounds to decades so band edges are easy to compare.
            low = 10.0 ** np.floor(np.log10(low))
            high = max(10.0 ** np.ceil(np.log10(high)), 10 * low)
        else:
            low = 0.
    else:
        low, high = bounds
        if not np.isfinite([low, high]).all() or not 0 <= low < high or (log_scale and low == 0):
            raise ValueError("colorbar_bounds must increase from a nonnegative (positive for log) minimum")
    if edges is None:
        norm = LogNorm(low, high) if log_scale else Normalize(low, high)
    zeros = values == 0
    values[~(positive | zeros)] = np.nan
    values[positive] = np.clip(values[positive], low, high)
    # Assign true zeros the under-range color, including when edges start at zero.
    values[zeros] = np.nextafter(low, -np.inf) if edges is not None else (
        low / 2 if log_scale else low - (high - low))
    return norm


def _limits_and_ticks(limits, *, name, scale):
    """Read an optional tick step in the panel's physical units."""
    if limits is None:
        return None, None
    if len(limits) not in (2, 3):
        raise ValueError(f"{name} expects (minimum, maximum[, tick_step])")
    low, high = limits[:2]
    for bound in (low, high):
        if bound is not None and (not np.isfinite(bound) or (scale == "log" and bound <= 0)):
            raise ValueError(f"{name} needs finite bounds, strictly positive for log scale")
    if low is not None and high is not None and low >= high:
        raise ValueError(f"{name} minimum must be less than maximum")
    if len(limits) == 2:
        return (low, high), None
    step = limits[2]
    if low is None or high is None or not np.isfinite(step) or step <= 0:
        raise ValueError(f"{name} requires numeric endpoints and a positive finite tick step")
    # Allow a few ulps for fractional steps such as 0.1.
    count = np.nextafter((high - low) / step, np.inf)
    if count > 1000:
        raise ValueError(f"{name} would generate over 1000 tick intervals; increase the tick step")
    ticks = low + step * np.arange(int(np.floor(count)) + 1)
    return (low, high), np.minimum(ticks, high)


def _reported_series(field, gap_starts):
    """Keep every logger reading and break the plotted line across outages."""
    return pd.concat([field.to_series(), pd.Series(np.nan, index=gap_starts)]).sort_index(kind="stable")


def _add_accumulation_axis(ax, rate_line, depth, limits, style):
    bounds, ticks = _limits_and_ticks(limits, name="accumulation_limits", scale="linear")
    right = ax.twinx()
    right.grid(False)
    line_style = {"color": rate_line.get_color(), "linestyle": "--", "linewidth": 1.8, **(style or {})}
    depth_line, = right.plot(depth.index, depth, **line_style)
    if bounds is None:
        peak = depth.max()
        bounds = (0, 1.05 * peak if np.isfinite(peak) and peak > 0 else 1)
    if ticks is not None:
        right.set_yticks(ticks)
    right.set(ylim=bounds, ylabel="Accumulated precipitation (mm)")
    right.legend([rate_line, depth_line], ["Rate", "RM60 accumulation"], loc="upper left", fontsize="small")


def _dsd_mesh_data(dsd_ds, sample_seconds):
    """Return native bin edges, gap-aware spectra and intervals without coverage."""
    if not np.isfinite(sample_seconds) or sample_seconds <= 0:
        raise ValueError("sample_seconds must be finite and positive")
    if not dsd_ds.sizes["time"]:
        raise ValueError("The selected day has no observations")
    spectra = dsd_ds.drop_size_distribution.transpose("time", "drop_diameter")
    spectra_df = spectra.to_pandas().sort_index(kind="stable")
    if spectra_df.index.hasnans:
        raise ValueError("The plot requires valid logger times")
    # Exclude invalid concentrations before averaging coincident spectra.
    spectra_df = spectra_df.where(np.isfinite(spectra_df) & (spectra_df >= 0))
    if spectra_df.index.has_duplicates:
        spectra_df = spectra_df.groupby(level="time").mean()
    times = pd.DatetimeIndex(spectra_df.index)
    day = times[0].normalize()
    day_end = day + pd.Timedelta(days=1)
    if times[-1] >= day_end:
        raise ValueError("The plot requires observations within one logger day")

    # A mesh cell ends after one reporting interval, even if the next report is late.
    ends = times + pd.Timedelta(seconds=sample_seconds)
    gaps = ends[:-1] < times[1:]
    gap_starts = ends[:-1][gaps]
    starts = times.union(gap_starts)
    plot_df = spectra_df.reindex(starts)
    x_edges = starts.append(pd.DatetimeIndex([min(ends[-1], day_end)]))
    y_edges = np.r_[dsd_ds.drop_diameter_lower.values, dsd_ds.drop_diameter_upper.values[-1]]
    values = plot_df.to_numpy(dtype=float, copy=True).T
    uncovered = [(day, times[0]), *zip(gap_starts, times[1:][gaps]), (x_edges[-1], day_end)]
    return x_edges, y_edges, values, uncovered


def plot_rm60_quicklook(data, output=None, *, savefig=None, unit="RM60", dpi=150, sample_seconds: float = 12,
             time_window=None, title=None, figsize=(12, 7.5),
             cmap="viridis", colorbar_bins=8, colorbar_bounds=None, colorbar_edges=None,
             colorbar_location="right", log_scale=True,
             diameter_limits=None, reflectivity_limits=None, intensity_limits=None, intensity_scale="linear",
             reflectivity_style=None, intensity_style=None, precip_type_style=None, zero_color="white",
             missing_color="#d9d9d9", grid=False, time_label="Logger time (HH:MM)",
             intensity_label="Precipitation intensity\n(mm/h)", show_accumulation=False,
             accumulation_limits=None, accumulation_style=None):
    """Save a logger-day quicklook and return its editable Matplotlib Figure.

    Pass the DataFrame from read_rm60 or Dataset from rm60_dsd_dataset.
    Specify a filename with output or savefig. Parent directories are created.

    time_window accepts two logger times, e.g. ("04:00", "09:00"). All
    panel limits accept (min, max) or (min, max, tick_step). The tick step is
    additive in mm, dBZ or mm/h. Log intensity needs positive
    bounds. colorbar_bins sets the number of discrete DSD colors, evenly
    spaced in log or linear DSD units according to log_scale. Explicit
    colorbar_edges override colorbar_bins, colorbar_bounds and log_scale.
    The reflectivity and intensity styles accept Matplotlib line properties.
    precip_type_style accepts scatter marker properties (s, color, marker, alpha). Use plt.rc_context for shared styling.
    Set show_accumulation=True to overlay the reported precip_accum_mm on the
    intensity panel when both fields are available. The default uses no overlay.
    Raw logger datasets containing only diameter classes yield a single panel.
    """
    plt = _pyplot()
    import matplotlib.dates as mdates
    from matplotlib.patches import Patch
    from matplotlib.ticker import FuncFormatter, NullLocator

    destination = _required_output(output, savefig)
    dsd_ds = rm60_dsd_dataset(data) if isinstance(data, pd.DataFrame) else data
    if colorbar_edges is not None:
        colorbar_edges = _validate_color_edges(colorbar_edges)
        colorbar_bins = len(colorbar_edges) - 1
    elif not isinstance(colorbar_bins, Integral) or colorbar_bins < 2:
        raise ValueError("colorbar_bins must be an integer of at least 2")
    if intensity_scale not in ("linear", "log"):
        raise ValueError("intensity_scale must be 'linear' or 'log'")
    diameter_limits, diameter_ticks = _limits_and_ticks(
        diameter_limits, name="diameter_limits", scale="linear")
    reflectivity_limits, reflectivity_ticks = _limits_and_ticks(
        reflectivity_limits, name="reflectivity_limits", scale="linear")
    intensity_limits, intensity_ticks = _limits_and_ticks(
        intensity_limits, name="intensity_limits", scale=intensity_scale)
    x_edges, y_edges, values, uncovered = _dsd_mesh_data(dsd_ds, sample_seconds)
    day = x_edges[0].normalize()
    x_limits = _time_limits(day, time_window)
    gap_starts = pd.DatetimeIndex([left for left, _ in uncovered[1:-1]])
    norm = _color_scale(values, colorbar_bounds, log_scale, colorbar_edges)
    plot_cmap = plt.get_cmap(cmap).resampled(colorbar_bins).with_extremes(under=zero_color, bad=missing_color)

    line_panels = [
        ("reflectivity_dBZ", "Reflectivity\n(dBZ)", reflectivity_limits, reflectivity_ticks, "linear",
         {"color": "#365c91", "linewidth": 0.9, **(reflectivity_style or {})}),
        ("precip_intensity_mmh", intensity_label, intensity_limits, intensity_ticks, intensity_scale,
         {"color": "#087968", "linewidth": 0.9, **(intensity_style or {})}),
    ]
    line_panels = [panel for panel in line_panels if panel[0] in dsd_ds]
    heights = [2] + [1] * len(line_panels)
    has_types = "precip_type_synop" in dsd_ds
    if has_types:
        type_series = dsd_ds["precip_type_synop"].to_series()
        type_series = type_series[np.isfinite(type_series)]
        # Draw each report in its own categorical row, including timestamp ties.
        codes, rows = np.unique(type_series.to_numpy(), return_inverse=True)
        heights.append(max(1, 0.18 * len(codes)))
    fig, axes_grid = plt.subplots(len(heights), 1, sharex=True, squeeze=False,
                                  height_ratios=heights,
                                  figsize=figsize, layout="constrained")
    axes = axes_grid[:, 0]
    dsd_ax = axes[0]
    dsd_ax.set_facecolor(missing_color)
    mesh = dsd_ax.pcolormesh(x_edges, y_edges, np.ma.masked_invalid(values), cmap=plot_cmap,
                             norm=norm, shading="flat", rasterized=True)
    colorbar = fig.colorbar(mesh, ax=dsd_ax, location=colorbar_location, pad=0.025,
                            ticks=colorbar_edges,
                            format=FuncFormatter(lambda x, _: f"{x:g}") if colorbar_edges is not None else None)
    units = dsd_ds.drop_size_distribution.attrs.get("units")
    colorbar.set_label("N(D) (m⁻³ mm⁻¹)" if units == "m-3 mm-1" else f"DSD ({units or 'logger values'})")
    if diameter_ticks is not None:
        dsd_ax.set_yticks(diameter_ticks)
    dsd_ax.set(ylabel="Drop diameter (mm)", ylim=diameter_limits or (y_edges[0], y_edges[-1]))
    dsd_ax.legend(handles=[Patch(facecolor=zero_color, edgecolor="0.6", label="Zero DSD"),
                           Patch(facecolor=missing_color, label="Missing / invalid DSD")],
                  loc="lower left", bbox_to_anchor=(0, 1), ncol=2, frameon=False, fontsize="small")

    for ax, (name, label, limits, ticks, scale, style) in zip(axes[1:], line_panels):
        series = _reported_series(dsd_ds[name], gap_starts)
        if scale == "log":
            series = series.where(np.isfinite(series) & (series > 0))
            ax.set_yscale("log")
            if not series.notna().any():
                ax.text(0.5, 0.5, "No positive intensity observations", transform=ax.transAxes,
                        ha="center", va="center")
        line, = ax.plot(series.index, series.to_numpy(), **style)
        if ticks is not None:
            ax.set_yticks(ticks)
            ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}"))
            if scale == "log":
                ax.yaxis.set_minor_locator(NullLocator())
        ax.set(ylabel=label, ylim=limits)
        if name == "precip_intensity_mmh" and show_accumulation and "precip_accum_mm" in dsd_ds:
            depth = _reported_series(dsd_ds["precip_accum_mm"], gap_starts)
            _add_accumulation_axis(ax, line, depth, accumulation_limits, accumulation_style)

    if has_types:
        type_ax = axes[-1]
        type_ax.set_ylabel("Precipitation type")
        labels = [f"{code:02g}  {RM60_SYNOP_TYPES.get(code, 'Unmapped code')}" for code in codes]
        type_ax.set_yticks(np.arange(len(codes)), labels)
        type_ax.set_ylim(-0.5, max(len(codes), 1) - 0.5)
        if len(codes):
            style = {"marker": ".", "s": 12, "color": "#603e81", **(precip_type_style or {})}
            type_ax.scatter(type_series.index, rows, **style)
        else:
            type_ax.text(0.5, 0.5, "No precipitation-type reports", transform=type_ax.transAxes,
                         ha="center", va="center")

    for ax in axes[1:]:
        for left, right in uncovered:
            if left < right:
                ax.axvspan(left, right, color=missing_color, linewidth=0, zorder=0)

    for ax in axes:
        ax.grid(grid)
    axes[-1].set(xlim=x_limits, xlabel=time_label)
    axes[-1].xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=13))
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    fig.suptitle(title if title is not None else f"{unit}  |  Precipitation quicklook  |  {day:%Y-%m-%d}")
    fig.align_ylabels(axes)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=dpi)
    return fig
