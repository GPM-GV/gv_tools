"""OTT Parsivel / Parsivel2 telegram decoding and drop-size-distribution parameters.

How a day is built (changed in 0.65.0)
--------------------------------------
* Every input -- a plain ``.csv``/``.dat`` file or the ``.csv``/``.dat``/``.txt``
  members of a ``.zip`` archive -- is read in memory. Nothing is extracted to
  disk and nothing is written to the working directory.
* Each source is first scanned for its earliest and latest telegram stamp (a
  byte-level look at the 14 characters before every ``;``). Sources are then
  decoded in that order and a UTC day is produced once no unread source can
  hold a telegram for it. File names are never trusted for dates, so any name
  works and a file holding parts of several days is handled correctly. Only
  the days spanned by the files being read are held in memory, and inside a
  file whose stamps never go backwards a day is produced as soon as the file
  is 30 minutes past its end, so a long time-ordered file costs about one day
  of memory.
* A telegram is accepted only when it is whole: a valid 14-digit
  ``YYYYMMDDhhmmss`` stamp, ``;``, exactly ``spectrum_offset`` header fields
  plus 1024 non-negative integer counts (a trailing comma is allowed). A line
  with one header field more or less is rejected instead of being read with
  every count shifted into the neighbouring class. A missing final newline,
  a stray quote or a non-UTF-8 byte can only cost the telegram it touches.
* Telegrams are keyed by their own time stamp, so a telegram that appears in
  more than one file (a ``*_daily`` file and its packets, overlapping
  archives) is counted once.
* Each telegram holds the drops of the measuring interval that ends at its
  stamp. The interval is inferred per telegram from the spacing of its
  neighbours (largest locally supported spacing that fits most gaps) and the
  telegram is counted in the minute that holds the centre of its interval
  (``time_binning="stamp"`` restores 0.50.0's stamp binning).
  Systematic losses can be indistinguishable from a longer measuring interval.
* One-minute sums are reported on a complete minute grid. Minutes without a
  telegram are missing (NaN), not dry. ``telegram_count`` and
  ``sample_duration`` (sum of the telegrams' intervals) are reported for every
  minute and every rate uses ``sample_duration``, not a fixed 60 s.
* (0.71.0) A NASA APU/PIERS telegram whose sensor status is above
  ``max_sensor_status`` (default 1; OTT status 2 and 3 mean no usable
  measurement) is pooled -- it still shows the cadence and duplicates -- but
  left out of every product, so such a minute is missing, not dry. A header
  that does not decode no longer costs its spectrum.

Science (changed in 0.65.0)
---------------------------
The number concentration in diameter class *i* is::

    N(D_i) dD_i = sum_j n_ij / (A_i * dt * V_ij)            [m-3]
    A_i         = 180 mm * (30 mm - D_i / 2)                (effective beam area)
    V_ij        = V_j      (measured velocity class centre, default) or
                  Vt(D_i)  (Gunn-Kinzer terminal velocity, fall_speed="theoretical")

0.50.0 divided every count by the terminal velocity of *diameter class j*
broadcast along the *velocity* axis, which mixed the two axes. Moments,
liquid water content, reflectivity, Dm, sigma_m and Nw all follow from
``N(D)`` and the flux-based rain rate uses the counted drop volume over the
effective area and the sampled time.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields as _dataclass_fields, replace
from datetime import date, datetime
from importlib.resources import files as resource_files
import io
import logging
import math
import operator
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import warnings
import zlib
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd

LOGGER = logging.getLogger(__name__)

N_CLASSES = 32
N_SPECTRUM = N_CLASSES * N_CLASSES
SPECTRUM_OFFSET = 9
SAMPLING_LENGTH_MM = 180.0
SAMPLING_WIDTH_MM = 30.0
SECONDS_PER_DAY = 86_400
MINUTES_PER_DAY = 1_440
_UNIX_EPOCH_ORDINAL = 719_163  # date(1970, 1, 1).toordinal()
_EARLIEST_STAMP = 1_104_537_600  # 2005-01-01 UTC: earlier stamps come from a logger whose clock was not set
_FUTURE_MARGIN = 30 * 86_400  # stamps more than 30 days ahead of the computer clock are impossible
_NEAR_DUPLICATE_S = 2  # equal spectra stamped this close together are one telegram logged twice

SUPPORTED_INPUT_SUFFIXES = {".zip", ".csv", ".dat"}
_MEMBER_SUFFIXES = {".csv", ".dat", ".txt"}

# A stand-alone run of 8, 10, 12 or 14 digits that begins with a valid
# 20YYMMDD date: _20260810_daily, apu04_2026081000, PIERS..._20260810001005.
FILENAME_STAMP = re.compile(
    r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])((?:\d{2}){0,3})(?!\d)"
)
# Kept for callers of 0.50.x. Accepts a stand-alone date with an optional
# joined or underscore-separated hour, preserving the 0.50.1 filename fix.
DATE_PATTERN = re.compile(
    r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])"
    r"(?:_?(?:[01]\d|2[0-3]))?(?!\d)"
)
_TELEGRAM_START = re.compile(r"(?<!\d)(\d{14});", re.ASCII)

FALL_SPEED_METHODS = ("measured", "theoretical")
CLASS_TABLES = ("ott", "legacy")


# ---------------------------------------------------------------------------
# Class definitions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ParsivelClasses:
    """Diameter/velocity class definitions and the velocity-diameter filter."""

    name: str
    diameter: np.ndarray
    diameter_width: np.ndarray
    velocity: np.ndarray
    velocity_width: np.ndarray
    terminal_velocity: np.ndarray
    mask: np.ndarray  # bool, (diameter, velocity)
    description: str = ""
    settings: dict = field(default_factory=dict)

    @property
    def sampling_area_mm2(self) -> np.ndarray:
        """Effective Parsivel sampling area for each diameter class (mm2)."""
        return SAMPLING_LENGTH_MM * (SAMPLING_WIDTH_MM - self.diameter / 2.0)


@dataclass(frozen=True)
class NASAApuTelegramHeader:
    """Decoded nine-field header used by NASA APU and PIERS loggers."""

    station_id: str
    sensor_status: int
    sensor_temperature_c: int
    particle_count: int
    rain_intensity_mm_h: float
    radar_reflectivity_dbz: float
    visibility_m: int | float
    synop_wawa_4680: int
    synop_ww_4677: int
    _no_echo: bool | None = field(default=None, repr=False, compare=False)


_NASA_MODIFIED_PARSIVEL_ID = re.compile(r"(?:APU\d{2,}|PIERS\d{4,})", re.IGNORECASE)

SYNOP_WAWA_4680 = {
    0: "No precipitation",
    47: "Light or moderate freezing precipitation", 48: "Heavy freezing precipitation",
    51: "Light drizzle", 52: "Moderate drizzle", 53: "Heavy drizzle",
    54: "Light freezing drizzle", 55: "Moderate freezing drizzle", 56: "Heavy freezing drizzle",
    57: "Light drizzle with rain", 58: "Moderate or heavy drizzle with rain",
    61: "Light rain", 62: "Moderate rain", 63: "Heavy rain",
    64: "Light freezing rain", 65: "Moderate freezing rain", 66: "Heavy freezing rain",
    67: "Light rain or drizzle with snow", 68: "Moderate or heavy rain or drizzle with snow",
    71: "Light snow", 72: "Moderate snow", 73: "Heavy snow", 77: "Snow grains",
    87: "Light soft hail", 88: "Moderate or heavy soft hail", 89: "Hail",
}
SYNOP_WW_4677 = {
    0: "No precipitation",
    51: "Light continuous non-freezing drizzle",
    53: "Moderate continuous non-freezing drizzle",
    55: "Heavy continuous non-freezing drizzle",
    56: "Light freezing drizzle", 57: "Moderate or heavy freezing drizzle",
    58: "Light drizzle and rain", 59: "Moderate or heavy drizzle and rain",
    60: "Light intermittent non-freezing rain", 61: "Light continuous non-freezing rain",
    62: "Moderate intermittent non-freezing rain", 63: "Moderate continuous non-freezing rain",
    64: "Heavy intermittent non-freezing rain", 65: "Heavy continuous non-freezing rain",
    66: "Light freezing rain", 67: "Moderate or heavy freezing rain",
    68: "Light rain or drizzle and snow", 69: "Moderate or heavy rain or drizzle and snow",
    71: "Light continuous snow", 73: "Moderate continuous snow", 75: "Heavy continuous snow",
    77: "Snow grains",
    87: "Light soft hail", 88: "Moderate or heavy soft hail",
    89: "Light hail", 90: "Moderate or heavy hail",
}

_SYNOP_PHASES = {
    4680: {
        "no_precip": {0},
        "liquid": {51, 52, 53, 57, 58, 61, 62, 63},
        "mixed": {67, 68},
        "snow": {71, 72, 73, 77},
        "freezing": {47, 48, 54, 55, 56, 64, 65, 66},
        "hail": {87, 88, 89},
    },
    4677: {
        "no_precip": {0},
        "liquid": {51, 53, 55, 58, 59, 60, 61, 62, 63, 64, 65},
        "mixed": {68, 69},
        "snow": {71, 73, 75, 77},
        "freezing": {56, 57, 66, 67},
        "hail": {87, 88, 89, 90},
    },
}

PRECIPITATION_TYPE_IDS = {
    "No Precip": 10,
    "Liquid": 20,
    "Mixed": 30,
    "Snow": 40,
    "Hail": 50,
    "Unknown": 99,
}
MISSING_PRECIPITATION_TYPE_ID = -1

# OTT sensor status (telegram field 18, the ST field of the NASA header):
# 0 OK, 1 laser glass dirty but measurements still possible, 2 glass dirty or
# partially covered and no usable measurement possible, 3 laser damaged.
# Telegrams above max_sensor_status are left out of the products.
DEFAULT_MAX_SENSOR_STATUS = 1
# The Parsivel reports no precipitation (Z = 0) as -9.99 dBZ (-9.999 in the 32-bit field).
NO_ECHO_DBZ = -9.99
_HIGHEST_SENSOR_STATUS = 3
_STATUS_TEXT = {"0": 0, "1": 1, "2": 2, "3": 3}
_STATION_CACHE: dict[str, bool] = {}

# One bit per broad phase, so a minute's phases can be OR-ed together.
_PHASE_BIT = {
    phase: 1 << position
    for position, phase in enumerate(("no_precip", "liquid", "mixed", "snow", "freezing", "hail"))
}


def _phase_bit_table(table: int) -> np.ndarray:
    bits = np.full(100, _PHASE_BIT["liquid"], dtype=np.int64)  # unmapped codes count as liquid
    for phase, codes in _SYNOP_PHASES[table].items():
        for code in codes:
            bits[code] = _PHASE_BIT[phase]
    return bits


_SYNOP_PHASE_BITS = {table: _phase_bit_table(table) for table in _SYNOP_PHASES}


def interpret_synop_code(code: int, table: int) -> str:
    """Return the OTT precipitation interpretation for a SYNOP code."""
    lookup = SYNOP_WAWA_4680 if table == 4680 else SYNOP_WW_4677 if table == 4677 else None
    if lookup is None:
        raise ValueError("SYNOP table must be 4680 or 4677")
    value = int(code)
    return lookup.get(value, f"Unmapped SYNOP Table {table} code {value:02d}")


def _synop_phase(code: int, table: int) -> str:
    """Return the broad phase represented by one OTT-produced SYNOP code."""
    try:
        categories = _SYNOP_PHASES[table]
    except KeyError as exc:
        raise ValueError("SYNOP table must be 4680 or 4677") from exc
    value = int(code)
    for phase, values in categories.items():
        if value in values:
            return phase
    # The requested reduction defines liquid by the absence of a frozen,
    # snow, or hail category. Preserve the raw code and description so an
    # unexpected firmware value remains auditable.
    return "liquid"


def combined_synop_precipitation_type(
    wawa_codes: Sequence[int], ww_codes: Sequence[int]
) -> str:
    """Reduce both SYNOP fields in one minute to one precipitation category.

    ``No Precip`` requires every code in both tables to report no
    precipitation. ``Snow`` and ``Hail`` require matching evidence from both
    tables. Explicit liquid/frozen mixtures, freezing rain, conflicting
    frozen types, or disagreement between liquid and frozen evidence are
    ``Mixed``. Otherwise the result is ``Liquid``.
    """
    wawa = [_synop_phase(value, 4680) for value in wawa_codes]
    ww = [_synop_phase(value, 4677) for value in ww_codes]
    if not wawa or not ww:
        raise ValueError("both SYNOP tables require at least one code")
    phases = wawa + ww
    if set(phases) == {"no_precip"}:
        return "No Precip"
    evidence = {phase for phase in phases if phase != "no_precip"}
    if evidence <= {"liquid"}:
        return "Liquid"
    if "mixed" in evidence or "freezing" in evidence:
        return "Mixed"
    if evidence == {"snow"} and "snow" in wawa and "snow" in ww:
        return "Snow"
    if evidence == {"hail"} and "hail" in wawa and "hail" in ww:
        return "Hail"
    return "Mixed"


def parse_nasa_apu_header(body: str | Sequence[str]) -> NASAApuTelegramHeader:
    """Decode the nine NASA-modified fields before the 1024 spectrum counts.

    ``body`` may be the complete text after the timestamp semicolon or a
    sequence containing its first nine fields. The documented order is
    ``STATION,ST,TEMP,N,R,Z,VIS,WX4680,WX4677,RAW_DATA``, where
    ``STATION`` is an APU or PIERS identifier.
    """
    return _parse_nasa_apu_header(body, allow_invalid_visibility=False)


def _parse_nasa_apu_header(body: str | Sequence[str], *, allow_invalid_visibility: bool) -> NASAApuTelegramHeader:
    if isinstance(body, str):
        fields = body.split(",", SPECTRUM_OFFSET)
        del fields[SPECTRUM_OFFSET:]
    else:
        fields = [str(value) for value in body]
    if len(fields) != SPECTRUM_OFFSET:
        raise ValueError(f"NASA-modified Parsivel header requires {SPECTRUM_OFFSET} fields; got {len(fields)}")
    station = fields[0].strip().upper()
    if _NASA_MODIFIED_PARSIVEL_ID.fullmatch(station) is None:
        raise ValueError(f"invalid NASA-modified Parsivel station identifier: {fields[0].strip()!r}")
    try:  # int() and float() ignore surrounding white space
        status, temperature, particles = int(fields[1]), int(fields[2]), int(fields[3])
        rain, reflectivity = float(fields[4]), float(fields[5])
        visibility, wx4680, wx4677 = int(fields[6]), int(fields[7]), int(fields[8])
    except ValueError as exc:
        raise ValueError("NASA-modified Parsivel header contains a non-numeric measurement") from exc
    # Checked in this order, so the first failing field names the error.
    if not 0 <= status <= 3:
        raise ValueError("sensor status must be 0..3")
    if not -99 <= temperature <= 100:
        raise ValueError("sensor temperature must be -99..100 degC")
    if not 0 <= particles <= 99_999:
        raise ValueError("particle count must be 0..99999")
    if not (math.isfinite(rain) and 0 <= rain <= 9_999.999):
        raise ValueError("rain intensity must be 0..9999.999 mm/h")
    # The 16-bit field (OTT 33) runs -9.99..99.99; -9.999..99.999 also admits the
    # 32-bit field (OTT 07). Either minimum means no precipitation (Z = 0).
    if not (math.isfinite(reflectivity) and -9.999 <= reflectivity <= 99.999):
        raise ValueError("radar reflectivity must be -9.999..99.999 dBZ")
    if not 0 <= visibility <= 20_000:
        if not allow_invalid_visibility:
            raise ValueError("visibility must be 0..20000 m")
        visibility = math.nan
    if not 0 <= wx4680 <= 99:
        raise ValueError("SYNOP wawa code must be 00..99")
    if not 0 <= wx4677 <= 99:
        raise ValueError("SYNOP ww code must be 00..99")
    # The number of fractional digits distinguishes -9.99 (16-bit sentinel)
    # from -9.990 (32-bit measurement). -9.999 is the 32-bit sentinel.
    fraction = fields[5].strip().lower().partition("e")[0].partition(".")[2]
    no_echo = reflectivity == (-9.999 if len(fraction) >= 3 else NO_ECHO_DBZ)
    return NASAApuTelegramHeader(
        station, status, temperature, particles, rain, reflectivity,
        visibility, wx4680, wx4677, _no_echo=no_echo,
    )


def _nasa_status(body: str) -> int | None:
    """Sensor status of a NASA APU/PIERS telegram body; None for any other layout.

    Reads only the station and status fields, so the status is known (and a
    telegram the sensor flags as unusable can be left out) without decoding
    the whole header.
    """
    first = body.find(",")
    if first < 0:
        return None
    station = body[:first]
    known = _STATION_CACHE.get(station)
    if known is None:
        known = _NASA_MODIFIED_PARSIVEL_ID.fullmatch(station.strip().upper()) is not None
        if len(_STATION_CACHE) < 4_096:
            _STATION_CACHE[station] = known
    if not known:
        return None
    second = body.find(",", first + 1)
    text = body[first + 1:second] if second > 0 else body[first + 1:]
    status = _STATUS_TEXT.get(text)
    if status is None:
        try:
            status = int(text)
        except ValueError:
            return None
        if not 0 <= status <= _HIGHEST_SENSOR_STATUS:
            return None
    return status


def _data_root():
    return resource_files("gv_tools").joinpath("data", "parsivel")


def _read_two_columns(name: str) -> tuple[np.ndarray, np.ndarray]:
    text = _data_root().joinpath(name).read_text(encoding="ascii")
    values = np.loadtxt(io.StringIO(text), comments="#", dtype=float)
    return values[:, 0], values[:, 1]


def terminal_velocity(diameter_mm) -> np.ndarray:
    """Raindrop terminal fall speed (m s-1) near sea level after Gunn & Kinzer (1949).

    Values are linearly interpolated from the bundled 0.2 mm table. Below
    0.1 mm the Stokes-regime scaling ``V ~ D**2`` is used and above the table
    (11.9 mm) the speed stays at its 9.175 m s-1 plateau.
    """
    text = _data_root().joinpath("terminal_velocity_gunn_kinzer.txt").read_text(encoding="ascii")
    table = np.loadtxt(io.StringIO(text), comments="#", dtype=float)
    d_table, v_table = table[:, 0], table[:, 2]
    diameter = np.asarray(diameter_mm, dtype=float)
    speed = np.interp(diameter, d_table, v_table)
    small = diameter < d_table[0]
    speed = np.where(small, v_table[0] * (diameter / d_table[0]) ** 2, speed)
    return np.where(diameter > 0, speed, 0.0)


def velocity_filter_mask(
    diameter, velocity, terminal, *, tolerance: float | None = 0.5, max_diameter_mm: float | None = 10.0
) -> np.ndarray:
    """Return the boolean (diameter, velocity) mask of plausible raindrop cells.

    A cell is kept when its velocity class centre lies within
    ``(1 - tolerance) * Vt(D) .. (1 + tolerance) * Vt(D)`` and the diameter class
    centre is below ``max_diameter_mm``. ``tolerance=None`` keeps every
    velocity; ``max_diameter_mm=None`` keeps every diameter.
    """
    diameter = np.asarray(diameter, dtype=float)
    velocity = np.asarray(velocity, dtype=float)
    terminal = np.asarray(terminal, dtype=float)
    if tolerance is None:
        mask = np.ones((diameter.size, velocity.size), dtype=bool)
    else:
        tolerance = float(tolerance)
        if not 0 < tolerance:
            raise ValueError("velocity_filter must be positive or None")
        lower = (1.0 - tolerance) * terminal[:, None]
        upper = (1.0 + tolerance) * terminal[:, None]
        mask = (velocity[None, :] >= lower) & (velocity[None, :] <= upper)
    if max_diameter_mm is not None:
        mask &= (diameter < float(max_diameter_mm))[:, None]
    return mask


def _ott_classes(velocity_filter, max_diameter_mm) -> ParsivelClasses:
    diameter, diameter_width = _read_two_columns("diameter.dat")
    velocity, velocity_width = _read_two_columns("velocity.dat")
    terminal = terminal_velocity(diameter)
    mask = velocity_filter_mask(
        diameter, velocity, terminal, tolerance=velocity_filter, max_diameter_mm=max_diameter_mm
    )
    return ParsivelClasses(
        name="ott",
        diameter=diameter,
        diameter_width=diameter_width,
        velocity=velocity,
        velocity_width=velocity_width,
        terminal_velocity=terminal,
        mask=mask,
        description=(
            "OTT Parsivel2 class centres and widths (manual); velocity filter "
            f"+/-{velocity_filter} x Gunn-Kinzer Vt(D); classes below {max_diameter_mm} mm"
        ),
        settings={"velocity_filter": velocity_filter, "max_diameter_mm": max_diameter_mm},
    )


def _legacy_mask_frame(table_dir=None) -> pd.DataFrame:
    root = Path(table_dir) if table_dir else _data_root()
    return pd.read_csv(root.joinpath("parsivel_conditional_matrix.txt"), header=None)


def _legacy_table_frame(table_dir=None) -> pd.DataFrame:
    root = Path(table_dir) if table_dir else _data_root()
    return pd.read_csv(root.joinpath("parsivel_diameter_py.txt"), sep=r"\s+")


def classes_from_tables(dv_parms: pd.DataFrame, df_mask: pd.DataFrame, *, name="table") -> ParsivelClasses:
    """Build class definitions from 0.50.0-style tables (``load_tables`` output)."""
    required = {"Drop_bin", "Measured_Vt", "Theoretical_Vt", "Delta-D"}
    missing = required.difference(dv_parms.columns)
    if missing:
        raise ValueError(f"Diameter table is missing columns: {sorted(missing)}")
    matrix = np.nan_to_num(df_mask.to_numpy(dtype=float)[:, :N_CLASSES], nan=0.0)
    if len(dv_parms) != N_CLASSES or matrix.shape != (N_CLASSES, N_CLASSES):
        raise ValueError(
            f"Expected 32 bins and a 32x32 mask; got {len(dv_parms)} and {df_mask.shape}"
        )
    _, velocity_width = _read_two_columns("velocity.dat")
    # The mask file is stored with velocity classes in rows and diameter
    # classes in columns; transpose to (diameter, velocity).
    mask = matrix.T != 0
    return ParsivelClasses(
        name=name,
        diameter=dv_parms["Drop_bin"].to_numpy(float),
        diameter_width=dv_parms["Delta-D"].to_numpy(float),
        velocity=dv_parms["Measured_Vt"].to_numpy(float),
        velocity_width=velocity_width,
        terminal_velocity=dv_parms["Theoretical_Vt"].to_numpy(float),
        mask=mask,
        description="Classes and mask read from parsivel_diameter_py.txt / parsivel_conditional_matrix.txt",
    )


def _legacy_classes(table_dir=None) -> ParsivelClasses:
    table = _legacy_table_frame(table_dir)
    mask_frame = _legacy_mask_frame(table_dir)
    classes = classes_from_tables(table, mask_frame, name="legacy")
    mask = classes.mask.copy()
    if table_dir is None and mask[24, 20]:
        # The bundled 0.50.0 matrix keeps one isolated cell, 9.5 mm drops at
        # 4.4 m s-1, outside the +/-50 % band every other cell follows.
        mask[24, 20] = False
    return ParsivelClasses(
        name="legacy",
        diameter=classes.diameter,
        diameter_width=classes.diameter_width,
        velocity=classes.velocity,
        velocity_width=classes.velocity_width,
        terminal_velocity=classes.terminal_velocity,
        mask=mask,
        description=(
            "0.50.0 tables: diameters and widths scaled by 1.03 from the OTT classes, "
            "the table's Measured_Vt column as velocity centres, bundled conditional matrix"
        ),
    )


def get_parsivel_classes(
    classes: str = "ott",
    *,
    velocity_filter: float | None = 0.5,
    max_diameter_mm: float | None = 10.0,
    table_dir: str | os.PathLike[str] | None = None,
) -> ParsivelClasses:
    """Return the class definitions used to integrate Parsivel spectra.

    ``classes="ott"`` (default) uses the OTT Parsivel2 class centres/widths and
    rebuilds the velocity filter from ``velocity_filter`` and
    ``max_diameter_mm``. ``classes="legacy"`` reproduces the 0.50.0 tables. A
    ``table_dir`` holding 0.50.0-format tables overrides both.
    """
    if table_dir is not None:
        return _legacy_classes(table_dir)
    key = str(classes).strip().lower()
    if key == "ott":
        return _ott_classes(velocity_filter, max_diameter_mm)
    if key == "legacy":
        return _legacy_classes()
    raise ValueError(f"classes must be one of {CLASS_TABLES}")


def load_tables(table_dir: str | os.PathLike[str] | None = None, *, classes: str = "ott"):
    """Return ``(dv_parms, mask)`` in the 0.50.0 table layout.

    ``dv_parms`` has the columns ``Drop_bin``, ``Delta-D``, ``Theoretical_Vt``,
    ``Measured_Vt`` (velocity class centre), ``50%>Velt`` and ``50%<Velt``.
    ``mask`` is 32 x 33 with velocity classes in rows, diameter classes in
    columns and an empty last column, exactly like the bundled file. With
    ``table_dir`` the files there are read unchanged.
    """
    if table_dir is not None:
        dv = _legacy_table_frame(table_dir)
        mask = _legacy_mask_frame(table_dir)
        classes_from_tables(dv, mask)  # validates
        return dv, mask
    selected = get_parsivel_classes(classes)
    dv = pd.DataFrame(
        {
            "Drop_bin": selected.diameter,
            "Delta-D": selected.diameter_width,
            "Theoretical_Vt": selected.terminal_velocity,
            "Measured_Vt": selected.velocity,
            "50%>Velt": 0.5 * selected.terminal_velocity,
            "50%<Velt": 1.5 * selected.terminal_velocity,
        }
    )
    matrix = np.full((N_CLASSES, N_CLASSES + 1), np.nan)
    matrix[:, :N_CLASSES] = selected.mask.T.astype(float)
    return dv, pd.DataFrame(matrix)


# ---------------------------------------------------------------------------
# Telegram parsing
# ---------------------------------------------------------------------------

_DAY_START_CACHE: dict[str, int | None] = {}


def _epoch_seconds(stamp: str) -> int | None:
    """Convert a 14-digit ``YYYYMMDDhhmmss`` stamp to seconds since 1970-01-01 UTC."""
    key = stamp[:8]
    start = _DAY_START_CACHE.get(key, -1)
    if start == -1:
        try:
            start = (
                date(int(key[0:4]), int(key[4:6]), int(key[6:8])).toordinal() - _UNIX_EPOCH_ORDINAL
            ) * SECONDS_PER_DAY
        except ValueError:
            start = None
        if len(_DAY_START_CACHE) < 200_000:
            _DAY_START_CACHE[key] = start
    if start is None:
        return None
    hour, minute, second = int(stamp[8:10]), int(stamp[10:12]), int(stamp[12:14])
    if hour > 23 or minute > 59 or second > 59:
        return None
    return start + hour * 3600 + minute * 60 + second


def _slow_spectrum(fields: Sequence[str]) -> np.ndarray | None:
    values = np.empty(N_SPECTRUM, dtype=np.int64)
    for index, raw in enumerate(fields):
        token = raw.replace(" ", "").strip()
        if token in ("", "None"):
            values[index] = 0
            continue
        try:
            values[index] = int(token)
        except ValueError:
            try:
                number = float(token)
            except ValueError:
                return None
            if not np.isfinite(number) or not float(number).is_integer():
                return None
            values[index] = int(number)
    return values


_OK, _BAD_LAYOUT, _BAD_VALUE = 0, 1, 2


def _spectrum_counts(body: str, offset: int, strict: bool = True) -> tuple[np.ndarray | None, int]:
    """Return ``(counts, status)`` for one telegram body (the text after ``;``).

    With ``strict`` the body must hold exactly ``offset`` header fields and
    1024 counts, optionally followed by one empty field (a trailing comma).
    A telegram with one header field more or less would otherwise be read
    with every count shifted into the neighbouring diameter class.
    """
    body = body.rstrip()
    # Fields, not counting one empty field after a trailing comma.
    fields_present = body.count(",") + (0 if body.endswith(",") else 1)
    expected = offset + N_SPECTRUM
    if fields_present != expected and (strict or fields_present < expected):
        return None, _BAD_LAYOUT
    rest = body.split(",", offset)[offset] if offset else body
    values = None
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        try:
            parsed = np.fromstring(rest, dtype=np.int64, sep=",")
        except (ValueError, DeprecationWarning):
            parsed = None
    if parsed is not None and (parsed.size == N_SPECTRUM or (not strict and parsed.size > N_SPECTRUM)):
        values = parsed[:N_SPECTRUM]
    else:
        fields = rest.split(",", N_SPECTRUM)
        if len(fields) < N_SPECTRUM:
            return None, _BAD_LAYOUT
        values = _slow_spectrum(fields[:N_SPECTRUM])
        if values is None:
            return None, _BAD_VALUE
    if values.min() < 0 or values.max() > np.iinfo(np.uint16).max:
        return None, _BAD_VALUE
    return values.astype(np.uint16), _OK


def _segments(text: str):
    """Split a line into ``(stamp, body)`` telegram segments."""
    stamp, separator, body = text.partition(";")
    if separator and len(stamp) == 14 and stamp.isascii() and stamp.isdigit() and ";" not in body:
        return [(stamp, body)]
    starts = [match.start() for match in _TELEGRAM_START.finditer(text)]
    bounds = [*starts, len(text)]
    return [
        (text[begin:begin + 14], text[begin + 15:end].rstrip())
        for begin, end in zip(bounds[:-1], bounds[1:])
    ]


_HEADER_OFF, _HEADER_STRICT, _HEADER_LENIENT = 0, 1, 2


def _decode_line(line: str, spectrum_offset: int, strict_fields: bool, header_mode: int,
                 layout: list | None, want_status: bool):
    """Return ``([(epoch, counts, header, status), ...], rejected)`` for one line.

    ``header_mode`` ``_HEADER_STRICT`` rejects a telegram whose NASA header
    does not decode; ``_HEADER_LENIENT`` keeps its spectrum with ``header``
    None, so asking for header products never changes the drop counts.
    ``status`` is the NASA sensor status when ``want_status`` and the layout
    is the NASA one, else None.
    """
    text = line.strip("\x00 \t\r\n﻿")
    if not text:
        return [], 0
    segments = _segments(text)
    if not segments:
        return [], 1
    nasa = spectrum_offset == SPECTRUM_OFFSET
    telegrams = []
    rejected = 0
    for stamp, body in segments:
        epoch = _epoch_seconds(stamp) if len(stamp) == 14 and stamp.isascii() and stamp.isdigit() else None
        if epoch is None:
            rejected += 1
            continue
        counts, outcome = _spectrum_counts(body, spectrum_offset, strict_fields)
        if counts is None:
            rejected += 1
            if outcome == _BAD_LAYOUT and layout is not None:
                trimmed = body.rstrip()
                layout.append(trimmed.count(",") + (0 if trimmed.endswith(",") else 1))
            continue
        header = None
        if header_mode:
            if not nasa:
                raise ValueError("NASA-modified Parsivel header decoding requires spectrum_offset=9")
            try:
                header = _parse_nasa_apu_header(body, allow_invalid_visibility=header_mode == _HEADER_LENIENT)
            except ValueError:
                if header_mode == _HEADER_STRICT:
                    rejected += 1
                    continue
        if header is not None:
            status = header.sensor_status
        else:
            # Legacy NASA APU files carry station, status and temperature only.
            status = _nasa_status(body) if want_status and spectrum_offset in (3, SPECTRUM_OFFSET) else None
        telegrams.append((epoch, counts, header, status))
    return telegrams, rejected


def parse_telegram_line(line: str, *, spectrum_offset: int = SPECTRUM_OFFSET, strict_fields: bool = True,
                        include_header: bool = False, _layout: list | None = None):
    """Return ``(telegrams, rejected)`` for one text line.

    ``telegrams`` is a list of ``(epoch_seconds, counts)`` with ``counts`` a
    ``uint16`` array of the 1024 raw spectrum values in instrument order.
    With ``include_header=True``, the list instead contains
    ``(epoch_seconds, counts, NASAApuTelegramHeader)`` and the NASA-modified
    header is decoded and validated; a telegram whose header does not
    validate is rejected here. (The readers keep such a telegram's spectrum
    and leave only its header values missing.)
    Two telegrams run together on one line are split at their time stamps
    and text before a time stamp is ignored.
    """
    telegrams, rejected = _decode_line(
        line, spectrum_offset, strict_fields, _HEADER_STRICT if include_header else _HEADER_OFF,
        _layout, False,
    )
    if include_header:
        return [(epoch, counts, header) for epoch, counts, header, _ in telegrams], rejected
    return [(epoch, counts) for epoch, counts, _, _ in telegrams], rejected


@dataclass
class _Source:
    """One readable text stream: a plain file or a member of an archive."""

    label: str
    path: Path
    member: str | None = None
    priority: int = 1  # 0 for *_daily files: on equal start they are read first
    first: int | None = None  # earliest telegram stamp (epoch s), from _scan
    last: int | None = None
    ordered: bool = False  # stamps never decrease through the source
    days: frozenset = frozenset()  # UTC day numbers of the usable stamps, from _scan

    @contextmanager
    def binary(self):
        if self.member is None:
            with self.path.open("rb") as stream:
                yield stream
        else:
            with ZipFile(self.path) as archive, archive.open(self.member) as stream:
                yield stream

    def lines(self) -> Iterator[str]:
        with self.binary() as raw:
            yield from io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline=None)


_SEMICOLON = re.compile(rb";")
_READ_ERRORS = (OSError, EOFError, BadZipFile, zlib.error)


def _stamps_before_semicolons(data: bytes, start: int = 0) -> list[bytes]:
    """14-digit stamps that directly precede a ``;`` (and are not part of a longer number).

    Only semicolons at or after ``start`` are examined; ``data[0]`` must be
    the start of the stream whenever fewer than 15 bytes precede ``start``.
    """
    found = []
    for match in _SEMICOLON.finditer(data, start):
        end = match.start()
        if end < 14:
            continue
        stamp = data[end - 14:end]
        if stamp.isdigit() and (end == 14 or not data[end - 15:end - 14].isdigit()):
            found.append(stamp)
    return found


def _usable_epoch(epoch: int | None, latest: int | None) -> bool:
    """True for a stamp that can belong to a Parsivel telegram (2005 to ``latest``)."""
    return epoch is not None and epoch >= _EARLIEST_STAMP and (latest is None or epoch <= latest)


def _latest_stamp() -> int:
    """Latest possible telegram stamp: the computer clock plus 30 days (a little clock error is allowed)."""
    return int(time.time()) + _FUTURE_MARGIN


def _scan(source: _Source, latest: int | None = None) -> tuple[int, int] | None:
    """Return the earliest and latest usable telegram stamp in a source (epoch seconds).

    Only the 14 bytes before each ``;`` are looked at, in 8 MB chunks, so this
    is far cheaper than decoding. Stamps that are not a calendar time, or lie
    before 2005 or after ``latest``, are ignored here as the decoder ignores
    them. Processing order and the release of finished days rely on these
    spans, not on file names. The scan also records the UTC days of the
    stamps (``source.days``) and whether the stamps never decrease
    (``source.ordered``), which lets days be released while a long source is
    still being read.
    """
    low = high = previous = None
    ordered = True
    day_keys: set[bytes] = set()
    tail = b""
    try:
        with source.binary() as stream:
            while True:
                chunk = stream.read(1 << 23)
                if not chunk:
                    break
                data = tail + chunk
                found = _stamps_before_semicolons(data, len(tail))
                # the 15 bytes a stamp and its preceding byte need; semicolons
                # inside them were examined with this chunk
                tail = data[-15:]
                if not found:
                    continue
                if ordered:
                    sequence = found if previous is None else [previous, *found]
                    if not all(a <= b for a, b in zip(sequence, sequence[1:])):
                        # judge the order on the stamps the decoder will use
                        sequence = [
                            stamp for stamp in sequence if _usable_epoch(_epoch_seconds(stamp.decode()), latest)
                        ]
                        ordered = all(a <= b for a, b in zip(sequence, sequence[1:]))
                for stamp in reversed(found):
                    if _usable_epoch(_epoch_seconds(stamp.decode()), latest):
                        previous = stamp
                        break
                day_keys.update(stamp[:8] for stamp in found)
                # 14-digit stamps sort like the times they encode, so the
                # extremes only need checking; an impossible extreme costs one
                # pass over this chunk's stamps
                first = _epoch_seconds(min(found).decode())
                last = _epoch_seconds(max(found).decode())
                if not (_usable_epoch(first, latest) and _usable_epoch(last, latest)):
                    usable = [
                        epoch for epoch in (_epoch_seconds(stamp.decode()) for stamp in found)
                        if _usable_epoch(epoch, latest)
                    ]
                    if not usable:
                        continue
                    first, last = min(usable), max(usable)
                low = first if low is None else min(low, first)
                high = last if high is None else max(high, last)
    except _READ_ERRORS as exc:
        # Keep what was readable (e.g. an archive member with a bad CRC is
        # only detected at its end); each telegram is still validated. The
        # decoder may read further than the scan did, so the order of the
        # rest is unknown.
        LOGGER.warning("Input %s is damaged (%s); using the telegrams before the damage", source.label, exc)
        ordered = False
    if low is None:
        return None
    days = set()
    for key in day_keys:
        start = _epoch_seconds(key.decode() + "000000")
        if start is not None and start + SECONDS_PER_DAY > _EARLIEST_STAMP and (latest is None or start <= latest):
            days.add(start // SECONDS_PER_DAY)
    source.ordered = ordered
    source.days = frozenset(days)
    return low, high


def _iter_paths(input_path) -> list[tuple[Path, bool]]:
    """Return ``(path, found_in_directory)`` for every supported input."""
    items = [input_path] if isinstance(input_path, (str, os.PathLike)) else list(input_path)
    found: list[tuple[Path, bool]] = []
    for item in items:
        path = Path(item).expanduser()
        if path.is_file():
            if path.suffix.lower() not in SUPPORTED_INPUT_SUFFIXES:
                raise ValueError(f"Unsupported input type {path.suffix!r}; use ZIP, CSV, or DAT")
            found.append((path, False))
        elif path.is_dir():
            found.extend(
                (candidate, True) for candidate in sorted(path.rglob("*"))
                if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_INPUT_SUFFIXES
            )
        else:
            raise FileNotFoundError(f"Input does not exist: {path}")
    return list(dict.fromkeys(found))


def _sources(path: Path) -> list[_Source]:
    priority = 0 if "_daily" in path.name.casefold() else 1
    if path.suffix.lower() != ".zip":
        return [_Source(path.name, path, priority=priority)]
    try:
        with ZipFile(path) as archive:
            members = [
                member.filename for member in archive.infolist()
                if not member.is_dir()
                and "__MACOSX" not in Path(member.filename).parts
                and Path(member.filename).suffix.lower() in _MEMBER_SUFFIXES
            ]
    except _READ_ERRORS as exc:
        LOGGER.warning("Skipping unreadable archive %s: %s", path.name, exc)
        return []
    return [
        _Source(
            path.name if Path(member).stem == path.stem else f"{path.name}:{member}",
            path, member, priority=priority,
        )
        for member in members
    ]


def _stamp_info(name: str) -> tuple[pd.Timestamp, bool] | None:
    for match in FILENAME_STAMP.finditer(Path(name).name):
        digits = "".join(match.groups())
        pattern = {8: "%Y%m%d", 10: "%Y%m%d%H", 12: "%Y%m%d%H%M", 14: "%Y%m%d%H%M%S"}[len(digits)]
        try:
            return pd.Timestamp(datetime.strptime(digits, pattern)), len(digits) > 8
        except ValueError:
            continue
    return None


def filename_stamp(name: str) -> pd.Timestamp | None:
    """Return the date/time stamp encoded in a Parsivel file name, if any.

    Accepts stand-alone 8-, 10-, 12- or 14-digit stamps: ``*_20260810_daily``,
    ``apu04_2026081000.zip`` and ``PIERS0042_Parsivel_20260810001005.zip``.
    """
    info = _stamp_info(name)
    return None if info is None else info[0]


def _name_outside_window(path: Path, first_day, last_day) -> bool:
    """True for a directory file whose name shows it is a packet/daily file far outside the window.

    Only names that describe at most one day (a 10/12/14-digit packet stamp or
    a ``*_daily`` file) are skipped, with one day of margin; files named by
    the user are never skipped by name.
    """
    if first_day is None and last_day is None:
        return False
    info = _stamp_info(path.name)
    if info is None:
        return False
    stamp, has_time = info
    if not has_time and "_daily" not in path.name.casefold():
        return False
    day = _day_number(stamp)
    return (first_day is not None and day < first_day - 1) or (last_day is not None and day > last_day + 1)


# ---------------------------------------------------------------------------
# Telegram interval (sample duration)
# ---------------------------------------------------------------------------

_CADENCE_HALF_WINDOW = 15  # gaps on each side of a telegram
_CADENCE_MIN_SUPPORT = 3
_NEIGHBOUR_REACH = 2 * _CADENCE_HALF_WINDOW  # telegrams an inconclusive telegram may borrow across
_MIN_INTERVAL_S = 10  # shortest Parsivel measuring interval (OTT: 10 s to 1 h)
_MAX_INTERVAL_S = 3600  # longest Parsivel measuring interval
_HALF_SPAN = _MAX_INTERVAL_S // 2  # a telegram's sampling centre is at most this far before its stamp


def _snap_gaps(gaps: np.ndarray) -> np.ndarray:
    """Remove +/-1 s logger jitter from gaps near a multiple of 5 s."""
    gaps = np.asarray(gaps, dtype=np.float64)
    nearest = np.round(gaps / 5.0) * 5.0
    return np.where((nearest > 0) & (np.abs(gaps - nearest) <= 1.0), nearest, gaps)


def _cadence_candidates(gaps: np.ndarray) -> np.ndarray:
    """The 8 most frequent gap values that can be a measuring interval (>= 10 s)."""
    values, counts = np.unique(gaps, return_counts=True)
    possible = values >= _MIN_INTERVAL_S - 0.5
    values, counts = values[possible], counts[possible]
    return np.sort(values[np.argsort(-counts, kind="stable")[:8]])


def _consistency(gaps: np.ndarray, candidates: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(is a whole multiple of the candidate, equals the candidate) for each candidate x gap."""
    multiple = np.round(gaps[None, :] / candidates[:, None])
    is_multiple = (multiple >= 1) & (np.abs(gaps[None, :] - candidates[:, None] * multiple) <= 1.0)
    is_equal = np.abs(gaps[None, :] - candidates[:, None]) <= 1.0
    return is_multiple, is_equal


def _pick(multiple_share: np.ndarray, equal_count: np.ndarray, candidates: np.ndarray):
    """Largest candidate that >= 80 % of the gaps are multiples of and that occurs >= 3 times.

    Returns the pick and the number of gaps equal to it (NaN / 0 when none).
    """
    ok = (multiple_share >= 0.8) & (equal_count >= _CADENCE_MIN_SUPPORT)
    chosen = np.where(ok, candidates[:, None], -np.inf)
    best = chosen.argmax(axis=0)
    columns = np.arange(chosen.shape[1])
    pick = chosen[best, columns]
    support = np.where(np.isfinite(pick), equal_count[best, columns], 0)
    return np.where(np.isfinite(pick), pick, np.nan), support


def _mode(gaps: np.ndarray, min_support: int = _CADENCE_MIN_SUPPORT) -> float | None:
    """Measuring interval of a whole gap sequence (see :func:`_rolling_mode`), if clear."""
    gaps = np.asarray(gaps, dtype=np.float64)
    gaps = gaps[np.isfinite(gaps)]
    if gaps.size == 0:
        return None
    candidates = _cadence_candidates(gaps)
    is_multiple, is_equal = _consistency(gaps, candidates)
    ok = (is_multiple.mean(axis=1) >= 0.8) & (is_equal.sum(axis=1) >= min_support)
    return float(candidates[ok].max()) if ok.any() else None


def _most_common(values: np.ndarray) -> float | None:
    """Most frequent value (the smallest on a tie), or None for no values."""
    values = np.asarray(values, dtype=np.float64)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return None
    unique, counts = np.unique(values, return_counts=True)
    return float(unique[np.argmax(counts)])


def _rolling_mode(gaps: np.ndarray) -> np.ndarray:
    """Measuring interval of the telegram that closes each gap (NaN when it cannot be told).

    A lost telegram makes a gap a whole multiple of the measuring interval,
    so over a window of gaps the interval is the largest gap value that (a)
    at least 80 % of the window's gaps are whole multiples of and (b) itself
    occurs at least three times. This can tolerate losses when enough
    single-interval gaps remain. The rule is applied
    to the 15 gaps before, the 15 gaps after and the 31 gaps around each
    gap; the largest answer that does not exceed the gap itself is kept
    (measuring intervals cannot overlap), which keeps a change of the
    logger's interval sharp.
    """
    size = gaps.size
    candidates = _cadence_candidates(gaps)
    if candidates.size == 0:
        return np.full(size, np.nan)
    is_multiple, is_equal = _consistency(gaps, candidates)
    cumulative_multiple = np.concatenate(
        [np.zeros((candidates.size, 1), np.int64), np.cumsum(is_multiple, axis=1, dtype=np.int64)], axis=1
    )
    cumulative_equal = np.concatenate(
        [np.zeros((candidates.size, 1), np.int64), np.cumsum(is_equal, axis=1, dtype=np.int64)], axis=1
    )
    position = np.arange(size)
    half = _CADENCE_HALF_WINDOW
    picks, strength = [], []
    for before, after in ((half, half), (half, 0), (0, half)):
        low = np.clip(position - before, 0, size)
        high = np.clip(position + after + 1, 0, size)
        share = (cumulative_multiple[:, high] - cumulative_multiple[:, low]) / (high - low)[None, :]
        pick, support = _pick(share, cumulative_equal[:, high] - cumulative_equal[:, low], candidates)
        picks.append(pick)
        strength.append(support / (high - low))
    picks, strength = np.vstack(picks), np.vstack(strength)
    allowed = np.isfinite(picks) & (picks <= gaps[None, :] + 1.0)
    # The window whose answer explains most of its gaps exactly wins; on a
    # tie the centred window (listed first) is kept.
    strength = np.where(allowed, strength, -1.0)
    best = strength.argmax(axis=0)
    result = picks[best, position]
    result[~allowed[best, position]] = np.nan
    return result


def telegram_intervals(times, *, fallback: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Return the measuring interval (s) of each telegram and how it was found.

    ``times`` are sorted, unique telegram stamps (s). Each telegram gets the
    most frequent spacing in its neighbourhood (rolling mode, see
    :func:`_rolling_mode`). A telegram whose own windows are inconclusive (a
    stamp delayed by a few seconds, a short burst of irregular spacings) takes
    the interval of the nearest telegram, within 30 telegrams, that has one;
    the rest get the sequence's most frequent spacing (or, when the spacings
    are too irregular for one, its most common local answer), then
    ``fallback``. The
    second array holds ``"local"``, ``"neighbour"``, ``"sequence"``,
    ``"fallback"`` or ``"none"``.
    """
    times = np.asarray(times, dtype=np.float64)
    size = times.size
    intervals = np.full(size, np.nan)
    source = np.full(size, "none", dtype=object)
    if size >= 2:
        gaps = _snap_gaps(np.diff(times))
        gaps = np.where(gaps > _MAX_INTERVAL_S, np.nan, gaps)
        usable = np.isfinite(gaps)
        local = np.full(gaps.size, np.nan)
        if usable.any():
            local[usable] = _rolling_mode(gaps[usable])
        # telegram i closes the gap before it; the first telegram uses gap 0
        per_telegram = np.r_[local[:1], local]
        found = np.isfinite(per_telegram)
        intervals[found], source[found] = per_telegram[found], "local"
        if found.any() and not found.all():
            known, unknown = np.flatnonzero(found), np.flatnonzero(~found)
            after = np.searchsorted(known, unknown)
            before = known[np.clip(after - 1, 0, known.size - 1)]
            after = known[np.clip(after, 0, known.size - 1)]
            nearest = np.where(np.abs(unknown - before) <= np.abs(after - unknown), before, after)
            close = np.abs(nearest - unknown) <= _NEIGHBOUR_REACH
            intervals[unknown[close]] = per_telegram[nearest[close]]
            source[unknown[close]] = "neighbour"
        sequence = _mode(gaps[usable]) if usable.any() else None
        if sequence is None and found.any():
            # spacings too irregular for one answer: the most common local one
            sequence = _most_common(per_telegram[found])
        missing = ~np.isfinite(intervals)
        if sequence is not None and missing.any():
            intervals[missing], source[missing] = sequence, "sequence"
    missing = ~np.isfinite(intervals)
    if fallback is not None and missing.any():
        intervals[missing], source[missing] = float(fallback), "fallback"
    return intervals, source


# ---------------------------------------------------------------------------
# Day assembly
# ---------------------------------------------------------------------------


def _day_number(value) -> int | None:
    if value is None:
        return None
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_convert("UTC").tz_localize(None)
    return int(stamp.normalize().value // 1_000_000_000 // SECONDS_PER_DAY)


def _day_label(day: int) -> str:
    return pd.Timestamp(day * SECONDS_PER_DAY, unit="s").strftime("%Y-%m-%d")


class _Assembler:
    """Pool telegrams by time stamp and turn finished UTC days into products."""

    def __init__(self, classes, *, fall_speed, telegram_interval_s, full_day, include_spectrum, include_header,
                 synop_unknown_drop_threshold, spectrum_offset, strict_fields, time_binning,
                 first_day, last_day, latest=None, max_sensor_status=DEFAULT_MAX_SENSOR_STATUS,
                 expected_station=None):
        self.classes = classes
        self.fall_speed = fall_speed
        self.user_interval = None if telegram_interval_s is None else float(telegram_interval_s)
        self.full_day = full_day
        self.include_spectrum = include_spectrum
        self.include_header = include_header
        self.synop_unknown_drop_threshold = synop_unknown_drop_threshold
        self.max_sensor_status = int(max_sensor_status)
        self.unusable: set[int] = set()  # pooled stamps whose sensor status is above max_sensor_status
        self.status: dict[int, tuple[int, int]] = {}  # highest readable status and its source
        self.status_conflicts: set[int] = set()
        self.unusable_total = 0
        self.invalid_header_total = 0
        self.invalid_visibility_total = 0
        # The station the files are named for, when it is a NASA APU/PIERS identifier.
        expected = None if expected_station is None else str(expected_station).strip().upper()
        self.expected_station = (
            expected if expected and _NASA_MODIFIED_PARSIVEL_ID.fullmatch(expected) else None
        )
        self.reported_files: set[int] = set()  # sources whose rejected lines a product reports
        self.spectrum_offset = int(spectrum_offset)
        self.strict_fields = strict_fields
        self.time_binning = time_binning
        self.first_day, self.last_day = first_day, last_day
        self.keep_from = None if first_day is None else first_day * SECONDS_PER_DAY - _HALF_SPAN
        self.keep_until = None if last_day is None else (last_day + 1) * SECONDS_PER_DAY + _HALF_SPAN
        self.latest = latest
        self.spectra: dict[int, np.ndarray] = {}
        self.headers: dict[int, NASAApuTelegramHeader] = {}
        self.header_origin: dict[int, int] = {}
        self.visibility_origin: dict[int, int] = {}
        self.header_station_id: str | None = None
        self.header_station_where = ""  # file and time of the first decoded header
        self.origin: dict[int, int] = {}
        self.labels: list[str] = []
        self.source_days: list[frozenset] = []
        self.rejected: list[int] = []
        self.duplicates: dict[int, int] = {}
        self.conflicts: dict[int, int] = {}
        self.layout_fields: list[int] = []
        self.late = 0
        self.impossible = 0
        self.released_until: int | None = None  # end of the last day produced (s)
        self.released_through: int | None = None  # last day produced (day number)
        self.frozen: dict[int, tuple[float, str]] = {}  # intervals of telegrams left for the next day
        self.context = np.empty(0, dtype=np.int64)
        self.previous_interval: float | None = None
        self.assumed_warned = False

    # -- reading ---------------------------------------------------------
    def read(self, source: _Source, cap: int | None = None):
        """Decode one source; yield days that become complete while reading it.

        Days can only complete inside a source whose stamps never decrease
        (``source.ordered``): once its stamps pass ``day end + _HALF_SPAN`` no
        later line can belong to the day, so the pool holds at most the day
        being read and the 30 minutes after it. ``cap`` is the release limit
        set by the sources not yet read. With a date window, single-telegram
        lines stamped outside it are skipped without decoding their spectrum,
        and an ordered source is closed at the first stamp after it.
        """
        label_id = len(self.labels)
        self.labels.append(source.label)
        self.source_days.append(source.days)
        self.rejected.append(0)
        rejected = 0
        release_at = None  # stamp from which the earliest pooled day can be released
        windowed = self.keep_from is not None or self.keep_until is not None
        keep_from = -math.inf if self.keep_from is None else self.keep_from
        keep_until = math.inf if self.keep_until is None else self.keep_until
        header_mode = _HEADER_LENIENT if self.include_header else _HEADER_OFF
        try:
            for line in source.lines():
                if windowed and line[14:15] == ";" and line.find(";", 15) == -1:
                    stamp = line[:14]
                    epoch = _epoch_seconds(stamp) if stamp.isascii() and stamp.isdigit() else None
                    if epoch is not None and not keep_from <= epoch < keep_until:
                        if source.ordered and epoch >= keep_until and _usable_epoch(epoch, self.latest):
                            break  # every later telegram of this source is after the window
                        continue
                telegrams, bad = _decode_line(
                    line, self.spectrum_offset, self.strict_fields, header_mode, self.layout_fields, True,
                )
                rejected += bad
                for epoch, counts, header, status in telegrams:
                    added = self._add(epoch, counts, label_id, header=header, status=status)
                    if not added:
                        rejected += 1  # impossible time stamp
                        continue
                    if source.ordered and (release_at is None or epoch >= release_at):
                        limit = epoch - _HALF_SPAN if cap is None else min(epoch - _HALF_SPAN, cap)
                        self.rejected[label_id] = rejected
                        yield from self.release(limit)
                        release_at = self._release_at(cap)
        except _READ_ERRORS as exc:
            LOGGER.warning("Stopped reading %s: %s", source.label, exc)
        self.rejected[label_id] = rejected
        if rejected:
            LOGGER.info("%s: %d line(s) were not complete telegrams", source.label, rejected)

    def _add(self, epoch: int, counts: np.ndarray, label_id: int, *,
             header: NASAApuTelegramHeader | None = None, status: int | None = None) -> bool:
        """Pool one telegram; False when its stamp is impossible (before 2005 or far in the future)."""
        if not _usable_epoch(epoch, self.latest):
            self.impossible += 1
            return False
        if (self.keep_from is not None and epoch < self.keep_from) or (
            self.keep_until is not None and epoch >= self.keep_until
        ):
            return True
        if self.released_until is not None and epoch < self.released_until:
            self.late += 1  # belongs to a day already produced
            return True
        if header is not None and header.station_id != self.header_station_id:
            self._new_station(header.station_id, epoch, label_id)
        known = self.spectra.get(epoch)
        day = epoch // SECONDS_PER_DAY
        if known is None:
            self.spectra[epoch] = counts
            self.origin[epoch] = label_id
        elif np.array_equal(known, counts):
            self.duplicates[day] = self.duplicates.get(day, 0) + 1
        else:
            self.conflicts[day] = self.conflicts.get(day, 0) + 1
            return True
        incoming_status = None if status is None else (status, label_id)
        self._merge_telegram_metadata(epoch, incoming_status, header, label_id, label_id)
        return True

    def _merge_telegram_metadata(self, epoch, incoming_status, header, header_source, visibility_source):
        """Merge the metadata of a copy without changing the retained spectrum."""
        status_entry = self.status.get(epoch)
        if incoming_status is not None:
            status = incoming_status[0]
            if status_entry is not None and status != status_entry[0]:
                self.status_conflicts.add(epoch)
            if status_entry is None or status > status_entry[0]:
                status_entry = self.status[epoch] = incoming_status
                if status > self.max_sensor_status:
                    self.unusable.add(epoch)
        previous = self.headers.get(epoch)
        if header is not None:
            if previous is None:
                previous = self.headers[epoch] = header
                self.header_origin[epoch] = header_source
                if visibility_source != header_source:
                    self.visibility_origin[epoch] = visibility_source
            elif math.isnan(previous.visibility_m) and not math.isnan(header.visibility_m):
                previous = self.headers[epoch] = replace(previous, visibility_m=header.visibility_m)
                self.visibility_origin[epoch] = visibility_source
        # The same conservative status governs the output and the filter,
        # even when the copy reporting it has a damaged header.
        if previous is not None and status_entry is not None and previous.sensor_status != status_entry[0]:
            self.headers[epoch] = replace(previous, sensor_status=status_entry[0])

    def _remove_telegram(self, epoch: int) -> None:
        del self.spectra[epoch]
        del self.origin[epoch]
        self.headers.pop(epoch, None)
        self.header_origin.pop(epoch, None)
        self.visibility_origin.pop(epoch, None)
        self.frozen.pop(epoch, None)
        self.status.pop(epoch, None)
        self.status_conflicts.discard(epoch)
        self.unusable.discard(epoch)

    def _new_station(self, station: str, epoch: int, label_id: int) -> None:
        """Take the first header's station as the reference; any other station is an error."""
        where = f"{self.labels[label_id]} at {pd.Timestamp(epoch, unit='s')}"
        if self.header_station_id is not None:
            named = (
                f"; the files are named for {self.expected_station}" if self.expected_station is not None else ""
            )
            raise ValueError(
                "NASA-modified Parsivel station identifier must be the same in every packet; "
                f"found {self.header_station_id!r} ({self.header_station_where}) and {station!r} ({where}){named}"
            )
        self.header_station_id = station
        self.header_station_where = where
        if self.expected_station is not None and station != self.expected_station:
            LOGGER.warning(
                "%s: the NASA header names station %s, but the files are read as instrument %s; "
                "check that the files are named for the instrument that wrote them",
                where, station, self.expected_station,
            )

    # -- releasing -------------------------------------------------------
    def _next_day(self) -> int:
        """The day the earliest pooled telegram can belong to that is not produced yet."""
        day = (min(self.spectra) - _HALF_SPAN) // SECONDS_PER_DAY
        return day if self.released_through is None else max(day, self.released_through + 1)

    def _release_at(self, cap: int | None) -> float | None:
        """First stamp of an ordered source at which ``release`` can produce a day."""
        if not self.spectra:
            return None  # decide after the next telegram
        day_end = (self._next_day() + 1) * SECONDS_PER_DAY
        if cap is not None and day_end > cap:
            return math.inf  # held back by an unread source
        return day_end + _HALF_SPAN

    def release(self, upto: int | None):
        """Yield ``(YYYY-MM-DD, frames)`` for every day ending at or before ``upto``.

        Each pass produces the day of the earliest pooled telegram (or the day
        after the last one produced, if later). That telegram is consumed by
        this day or the next, and the day number only grows, so the loop
        always ends. A day that cannot be produced yet is not remembered:
        telegrams for earlier days may still be added.
        """
        while self.spectra:
            day = self._next_day()
            day_end = (day + 1) * SECONDS_PER_DAY
            if upto is not None and day_end > upto:
                break
            frames = self._release_day(day)
            self.released_through = day
            self.released_until = day_end
            if frames is not None:
                yield _day_label(day), frames

    def _intervals(self, keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if self.user_interval is not None:
            return np.full(keys.size, self.user_interval), np.full(keys.size, "user", dtype=object)
        context = self.context[self.context < (keys[0] if keys.size else 0)]
        times = np.r_[context, keys]
        intervals, source = telegram_intervals(times)
        intervals, source = intervals[context.size:], source[context.size:]
        missing = ~np.isfinite(intervals)
        if missing.any():
            fallback, how = self.previous_interval, "previous_day"
            if fallback is None:
                pool = np.sort(np.fromiter(self.spectra, dtype=np.int64, count=len(self.spectra)))
                gaps = _snap_gaps(np.diff(pool))
                fallback, how = _mode(gaps[gaps <= _MAX_INTERVAL_S]), "later_telegrams"
            if fallback is None:
                fallback, how = 60.0, "assumed"
                if not self.assumed_warned:
                    LOGGER.warning(
                        "Too few telegrams to infer the Parsivel measuring interval near %s; "
                        "assuming 60 s (pass telegram_interval_s to set it)",
                        pd.Timestamp(int(keys[0]), unit="s"),
                    )
                    self.assumed_warned = True
            intervals[missing], source[missing] = fallback, how
        return intervals, source

    def _drop_repeats(self, keys: np.ndarray) -> np.ndarray:
        """Remove telegrams logged twice: an equal spectrum stamped 1-2 s after another.

        The Parsivel cannot send telegrams less than 10 s apart, so two equal
        spectra that close are one telegram logged twice -- unless they fill a
        gap: a telegram stamped late can land just before the next one, and
        then the spacing on one side of the pair is about two intervals.
        """
        gaps = np.diff(keys)
        if keys.size < 2 or not np.any(gaps <= _NEAR_DUPLICATE_S):
            return keys
        keep = np.ones(keys.size, dtype=bool)
        last = 0
        for position in range(1, keys.size):
            first, second = int(keys[last]), int(keys[position])
            if second - first <= _NEAR_DUPLICATE_S and np.array_equal(self.spectra[first], self.spectra[second]):
                nearby = gaps[max(0, position - 10):position + 10]
                nearby = nearby[nearby >= _MIN_INTERVAL_S - 1]
                usual = float(np.median(nearby)) if nearby.size else None
                before = first - int(keys[last - 1]) if last > 0 else 0
                after = int(keys[position + 1]) - second if position + 1 < keys.size else 0
                if usual is None or max(before, after) <= 1.5 * usual:
                    keep[position] = False
                    stamp_day = second // SECONDS_PER_DAY
                    self.duplicates[stamp_day] = self.duplicates.get(stamp_day, 0) + 1
                    header_source = self.header_origin.get(second)
                    self._merge_telegram_metadata(
                        first, self.status.get(second), self.headers.get(second),
                        header_source, self.visibility_origin.get(second, header_source),
                    )
                    if second in self.status_conflicts:
                        self.status_conflicts.add(first)
                    self._remove_telegram(second)
                    continue
            last = position
        return keys[keep]

    def _release_day(self, day: int):
        day_start, day_end = day * SECONDS_PER_DAY, (day + 1) * SECONDS_PER_DAY
        low, high = day_start - _HALF_SPAN, day_end + _HALF_SPAN
        keys = np.fromiter((key for key in self.spectra if low <= key < high), dtype=np.int64)
        if keys.size == 0:
            return None
        keys.sort()
        keys = self._drop_repeats(keys)
        intervals, how = self._intervals(keys)
        # A telegram holds the drops of the interval that ENDS at its stamp;
        # bin it by the centre of that interval.
        centre = keys - intervals / 2.0 if self.time_binning == "centre" else keys.astype(np.float64)
        if self.frozen:
            # A telegram left for this day by the previous one keeps the
            # interval that put it here: with more neighbours its interval can
            # come out longer and move its centre back into a finished day.
            for position in np.flatnonzero(centre < day_start).tolist():
                kept = self.frozen.get(int(keys[position]))
                if kept is not None:
                    intervals[position], how[position] = kept
                    centre[position] = keys[position] - kept[0] / 2.0
        take = (centre >= day_start) & (centre < day_end)
        consumed = centre < day_end
        self.late += int(np.count_nonzero(consumed & (centre < day_start)))
        day_keys, day_intervals, day_centre = keys[take], intervals[take], centre[take]
        day_list = day_keys.tolist()
        spectra = [self.spectra[key] for key in day_list]
        # A telegram whose header did not decode has no entry: its header values are missing.
        headers = [self.headers.get(key) for key in day_list] if self.include_header else None
        origins = {self.origin[key] for key in day_list}
        origins.update(self.header_origin[key] for key in day_list if key in self.header_origin)
        origins.update(self.visibility_origin[key] for key in day_list if key in self.visibility_origin)
        status_entries = [self.status.get(key) for key in day_list]
        origins.update(entry[1] for entry in status_entries if entry is not None)
        statuses = (
            np.array([entry[0] if entry is not None else np.nan for entry in status_entries])
            if headers is not None else None
        )
        status_conflicts = sum(key in self.status_conflicts for key in day_list)
        usable = None
        if self.unusable:
            usable = np.fromiter((key not in self.unusable for key in day_list), dtype=bool, count=len(day_list))
        done = keys[consumed]
        for key in done.tolist():
            self._remove_telegram(key)
        for position in np.flatnonzero(~consumed).tolist():
            self.frozen[int(keys[position])] = (float(intervals[position]), how[position])
        self.context = np.r_[self.context, done][-(2 * _CADENCE_HALF_WINDOW + 1):]
        if day_keys.size and np.any(how[take] != "assumed"):
            self.previous_interval = _most_common(day_intervals[how[take] != "assumed"])
        inside = (self.first_day is None or day >= self.first_day) and (
            self.last_day is None or day <= self.last_day
        )
        if day_keys.size == 0 or not inside:
            return None
        return self._products(
            day, day_keys, day_centre, day_intervals, how[take], np.stack(spectra), origins, headers,
            usable, statuses, status_conflicts,
        )

    def _products(self, day, packet_keys, centre, intervals, how, spectra, origins, headers,
                  usable, statuses, status_conflicts):
        """Build the day's tables; ``usable`` False marks telegrams left out by sensor status."""
        day_start = day * SECONDS_PER_DAY
        minute = np.floor((centre - day_start) / 60.0).astype(np.int64)
        order = np.argsort(minute, kind="stable")
        minute, intervals, spectra = minute[order], intervals[order], spectra[order]
        used = None if usable is None else usable[order]
        ordered_headers = [headers[position] for position in order.tolist()] if self.include_header else None
        bounds = np.r_[np.flatnonzero(np.r_[True, minute[1:] != minute[:-1]]), minute.size]
        counts = np.zeros((MINUTES_PER_DAY, N_SPECTRUM), dtype=np.int32)
        telegrams = np.zeros(MINUTES_PER_DAY, dtype=np.int32)
        seconds = np.zeros(MINUTES_PER_DAY, dtype=np.float64)
        # A slice sum per minute is ~15x faster than np.add.reduceat along axis 0.
        for begin, end in zip(bounds[:-1].tolist(), bounds[1:].tolist()):
            row = minute[begin]
            if used is None or used[begin:end].all():
                counts[row] = spectra[begin:end].sum(axis=0, dtype=np.int32)
                telegrams[row] = end - begin
                seconds[row] = intervals[begin:end].sum()
            else:
                keep = used[begin:end]
                counts[row] = spectra[begin:end][keep].sum(axis=0, dtype=np.int32)
                telegrams[row] = int(np.count_nonzero(keep))
                seconds[row] = intervals[begin:end][keep].sum()
        del spectra
        # Field 93 lists the 32 diameter classes of velocity class 1, then of
        # velocity class 2, ...: reshape to (velocity, diameter) and transpose.
        grid = np.ascontiguousarray(counts.reshape(MINUTES_PER_DAY, N_CLASSES, N_CLASSES).transpose(0, 2, 1))
        index = pd.to_datetime(day_start + 60 * np.arange(MINUTES_PER_DAY, dtype=np.int64), unit="s")
        first_received, last_received = index[minute[[0, -1]]]
        window = slice(None)
        if not self.full_day:
            # Minutes that received a telegram, used or not, so the window is the same either way.
            observed = minute[bounds[:-1]]
            window = slice(int(observed[0]), int(observed[-1]) + 1)
            grid, telegrams, seconds, index = grid[window], telegrams[window], seconds[window], index[window]
        duration = np.where(telegrams > 0, seconds, np.nan)
        parameters, nd, moments = integral_parameters(grid, duration, self.classes, fall_speed=self.fall_speed)
        parms, psd, moment_frame = _frames(index, parameters, nd, moments, self.classes, telegrams, seconds)
        unusable = 0 if used is None else int(used.size - np.count_nonzero(used))
        invalid_headers = 0
        invalid_visibility = 0
        if self.include_header:
            invalid_headers = sum(1 for header in headers if header is None)
            invalid_visibility = sum(1 for header in headers if header is not None and math.isnan(header.visibility_m))
            one_minute_headers = minute_header_dataframe(
                minute, bounds, ordered_headers, intervals,
                unknown_drop_threshold=self.synop_unknown_drop_threshold, usable=used,
                packet_status=statuses[order],
            )
            one_minute_headers = one_minute_headers.iloc[window]
            one_minute_headers.index = index
            for column in one_minute_headers:
                parms[column] = one_minute_headers[column].to_numpy()
        used = sorted(origins)
        touching = sorted(set(used).union(
            item for item, days in enumerate(self.source_days) if day in days
        ))
        by_file = {self.labels[item]: self.rejected[item] for item in touching if self.rejected[item]}
        self.reported_files.update(touching)
        dominant = _most_common(intervals)
        sources, tally = np.unique(how.astype(str), return_counts=True)
        if self.conflicts.get(day):
            LOGGER.warning(
                "%s: %d telegram(s) share a time stamp with a different spectrum; the first read was kept",
                _day_label(day), self.conflicts[day],
            )
        if status_conflicts:
            LOGGER.warning(
                "%s: %d duplicate telegram(s) have conflicting sensor statuses; the highest readable status was used",
                _day_label(day), status_conflicts,
            )
        self.unusable_total += unusable
        self.invalid_header_total += invalid_headers
        self.invalid_visibility_total += invalid_visibility
        parms.attrs.update(
            telegrams=int(centre.size) - unusable,
            unusable_status_telegrams=unusable,
            conflicting_sensor_status_telegrams=status_conflicts,
            max_sensor_status=self.max_sensor_status,
            duplicate_telegrams=int(self.duplicates.get(day, 0)),
            conflicting_telegrams=int(self.conflicts.get(day, 0)),
            rejected_lines=int(sum(by_file.values())),
            rejected_lines_by_file="; ".join(f"{name}={count}" for name, count in by_file.items()),
            telegram_interval_s=(int(dominant) if dominant is not None and float(dominant).is_integer() else dominant),
            telegram_interval_source=str(sources[int(np.argmax(tally))]),
            time_binning=self.time_binning,
            received_minute_start=first_received.isoformat(),
            received_minute_end=last_received.isoformat(),
            source_files=", ".join(self.labels[item] for item in used),
            parsivel_classes=self.classes.name,
            fall_speed_method=self.fall_speed,
            class_description=self.classes.description,
            velocity_filter=str(self.classes.settings.get("velocity_filter", "table")),
            max_diameter_mm=str(self.classes.settings.get("max_diameter_mm", "table")),
        )
        if self.synop_unknown_drop_threshold is not None:
            parms.attrs["synop_unknown_drop_threshold"] = self.synop_unknown_drop_threshold
        if self.include_header:
            parms.attrs["invalid_header_telegrams"] = invalid_headers
            parms.attrs["invalid_visibility_telegrams"] = invalid_visibility
        frames = (parms, psd, moment_frame)
        if self.include_spectrum:
            frames = (*frames, spectrum_dataarray(index, grid, self.classes, telegrams))
        if self.include_header:
            if not self.include_spectrum:
                frames = (*frames, None)
            frames = (*frames, header_dataframe(packet_keys, headers))
        return frames

    def report(self) -> None:
        if self.impossible:
            LOGGER.warning(
                "%d telegram(s) had an impossible time stamp (before 2005, or over 30 days ahead of this "
                "computer's clock): the logger clock was not set, and they were rejected", self.impossible,
            )
        if self.late:
            LOGGER.warning(
                "%d telegram(s) arrived after their day had been produced and were not used", self.late
            )
        if self.unusable_total:
            LOGGER.warning(
                "%d telegram(s) reported a sensor status above max_sensor_status=%d (OTT: 2 = laser glass "
                "dirty or partly covered, no usable measurement; 3 = laser damaged) and were left out of "
                "the products; pass max_sensor_status=3 to use them", self.unusable_total, self.max_sensor_status,
            )
        if self.invalid_header_total:
            LOGGER.warning(
                "%d telegram(s) had a NASA APU/PIERS header that could not be decoded; their spectra were "
                "retained where usable and their header values are missing", self.invalid_header_total,
            )
        if self.invalid_visibility_total:
            LOGGER.warning(
                "%d telegram(s) reported visibility outside 0..20000 m; visibility is missing "
                "and other decoded fields were retained", self.invalid_visibility_total,
            )
        unreported = {
            label: count for item, (label, count) in enumerate(zip(self.labels, self.rejected))
            if count and item not in self.reported_files
        }
        if unreported:
            LOGGER.warning(
                "%d line(s) that were not complete telegrams are in no product's rejected_lines, because "
                "their files added nothing to a day that was produced: %s", sum(unreported.values()),
                "; ".join(f"{label}={count}" for label, count in unreported.items()),
            )
        if self.layout_fields:
            fields, counts = np.unique(np.asarray(self.layout_fields), return_counts=True)
            seen = ", ".join(f"{count} with {field_count} fields" for field_count, count in zip(fields, counts))
            LOGGER.warning(
                "Rejected telegrams whose field count does not match spectrum_offset=%d + 1024 counts "
                "(%s); set spectrum_offset (or strict_fields=False) if the logger layout differs",
                self.spectrum_offset, seen,
            )


_HEADER_FIELDS = tuple(item.name for item in _dataclass_fields(NASAApuTelegramHeader) if not item.name.startswith("_"))
_HEADER_VALUES = operator.attrgetter(*_HEADER_FIELDS)
_HEADER_NUMBERS = operator.attrgetter(*_HEADER_FIELDS[1:])  # every field but the station
_SYNOP_DESCRIPTIONS = {
    table: [interpret_synop_code(code, table) for code in range(100)] for table in (4680, 4677)
}


def _synop_description(code: int, table: int) -> str:
    return _SYNOP_DESCRIPTIONS[table][code] if 0 <= code < 100 else interpret_synop_code(code, table)


def header_dataframe(packet_keys, headers) -> pd.DataFrame:
    """Return one decoded NASA-modified header row per telegram whose header decoded.

    ``headers`` entries of None (a header that did not decode) have no row.
    """
    keys = np.asarray(packet_keys).tolist()
    pairs = [(key, header) for key, header in zip(keys, headers) if header is not None]
    frame = pd.DataFrame.from_records(
        [_HEADER_VALUES(header) for _, header in pairs], columns=list(_HEADER_FIELDS),
    )
    frame["synop_wawa_4680_description"] = [_synop_description(header.synop_wawa_4680, 4680) for _, header in pairs]
    frame["synop_ww_4677_description"] = [_synop_description(header.synop_ww_4677, 4677) for _, header in pairs]
    frame.index = pd.to_datetime([key for key, _ in pairs], unit="s")
    frame.index.name = "packet_time"
    return frame


def _phase_bits(codes: np.ndarray, table: int) -> np.ndarray:
    codes = codes.astype(np.int64)
    if codes.size and (codes.min() < 0 or codes.max() > 99):
        return np.fromiter(
            (_PHASE_BIT[_synop_phase(code, table)] for code in codes.tolist()), dtype=np.int64, count=codes.size
        )
    return _SYNOP_PHASE_BITS[table][codes]


def _classify_phase_bits(wawa: np.ndarray, ww: np.ndarray) -> np.ndarray:
    """:func:`combined_synop_precipitation_type` for OR-ed phase bits of each minute."""
    none, liquid = _PHASE_BIT["no_precip"], _PHASE_BIT["liquid"]
    snow, hail = _PHASE_BIT["snow"], _PHASE_BIT["hail"]
    both = wawa | ww
    evidence = both & ~none
    kinds = np.full(both.shape, "Mixed", dtype=object)
    kinds[both == none] = "No Precip"
    kinds[(evidence != 0) & ((evidence & ~liquid) == 0)] = "Liquid"
    kinds[(evidence == snow) & ((wawa & snow) != 0) & ((ww & snow) != 0)] = "Snow"
    kinds[(evidence == hail) & ((wawa & hail) != 0) & ((ww & hail) != 0)] = "Hail"
    return kinds


def minute_header_dataframe(minute, bounds, headers, intervals, *, unknown_drop_threshold=None,
                            usable=None, packet_status=None) -> pd.DataFrame:
    """Aggregate decoded NASA-modified headers onto the 1440-row minute grid.

    Weight packet rain intensity and linear reflectivity by sampled duration.
    Sensor temperature and visibility are averaged over packet observations.
    ``minute`` holds each telegram's minute of the day, sorted, and
    ``bounds`` the start of each minute's run plus the total count.

    Reflectivity is averaged as linear Z with a no-echo packet (-9.99 dBZ)
    counted as Z = 0; a minute without echo is -9.99. The sensor status is
    the minute's highest packet status (0-3).

    When ``unknown_drop_threshold`` is set, an otherwise ``No Precip`` minute
    becomes ``Unknown`` when the sum of the usable decoded packet particle
    counts is greater than the threshold.

    ``headers`` entries may be None (a header that did not decode). Telegrams
    with ``usable`` False (left out for their sensor status) count in the
    minute's status but add nothing else. ``packet_status`` may also provide
    readable statuses for packets whose other header fields did not decode.
    A minute without a usable decoded header has missing measurement values.
    """
    rows = {
        "Header Station ID": np.full(MINUTES_PER_DAY, "", dtype=object),
        "Header Sensor Status": np.full(MINUTES_PER_DAY, np.nan),
        "Header Sensor Temperature": np.full(MINUTES_PER_DAY, np.nan),
        "Header Particle Count": np.full(MINUTES_PER_DAY, np.nan),
        "Header Precipitation Rate": np.full(MINUTES_PER_DAY, np.nan),
        "Header Radar Reflectivity": np.full(MINUTES_PER_DAY, np.nan),
        "Header Visibility": np.full(MINUTES_PER_DAY, np.nan),
        "Header Precipitation Type": np.full(MINUTES_PER_DAY, "", dtype=object),
        "Header Precipitation ID": np.full(
            MINUTES_PER_DAY, MISSING_PRECIPITATION_TYPE_ID, dtype=np.int16
        ),
    }
    present = [position for position, header in enumerate(headers) if header is not None]
    station_ids = {headers[position].station_id for position in present}
    if len(station_ids) > 1:
        raise ValueError(
            "NASA-modified Parsivel station identifier must be the same in every packet; "
            f"found {sorted(station_ids)}"
        )
    minute = np.asarray(minute, dtype=np.int64)
    starts = np.asarray(bounds, dtype=np.int64)[:-1]
    if packet_status is None:
        packet_status = np.array([header.sensor_status if header is not None else np.nan for header in headers])
    if starts.size:
        rows["Header Sensor Status"][minute[starts]] = np.fmax.reduceat(np.asarray(packet_status), starts)
    if present:
        count = len(headers)
        valid = np.zeros(count, dtype=bool)
        valid[present] = True
        values = np.zeros((count, len(_HEADER_FIELDS) - 1), dtype=np.float64)
        values[present] = [_HEADER_NUMBERS(headers[position]) for position in present]
        _, temperature, particles, rain, dbz, visibility, wawa, ww = values.T
        use = valid if usable is None else valid & np.asarray(usable, dtype=bool)
        weights = np.where(use, np.asarray(intervals, dtype=np.float64), 0.0)
        seen = np.add.reduceat(valid.astype(np.int64), starts) > 0
        used_count = np.add.reduceat(use.astype(np.int64), starts)
        used = used_count > 0
        rows["Header Station ID"][minute[starts[seen]]] = headers[present[0]].station_id
        target = minute[starts[used]]
        if target.size:
            def total(column):
                return np.add.reduceat(np.where(use, column, 0.0), starts)[used]

            count_used = used_count[used]
            particle_sum = total(particles)
            weight_sum = np.add.reduceat(weights, starts)[used]
            rows["Header Sensor Temperature"][target] = total(temperature) / count_used
            rows["Header Particle Count"][target] = particle_sum
            rows["Header Precipitation Rate"][target] = np.add.reduceat(rain * weights, starts)[used] / weight_sum
            # Average Z, not dBZ, over the sampled time; a no-echo packet is Z = 0, so it
            # dilutes the minute's echo instead of adding 0.1 mm6 m-3. A minute without
            # echo keeps the instrument's -9.99.
            no_echo = np.zeros(count, dtype=bool)
            for position in present:
                decoded = headers[position]
                no_echo[position] = decoded._no_echo if decoded._no_echo is not None else (
                    decoded.radar_reflectivity_dbz in (NO_ECHO_DBZ, -9.999)
                )
            linear = np.where(no_echo, 0.0, 10.0 ** (dbz / 10.0))
            linear_z = np.add.reduceat(linear * weights, starts)[used] / weight_sum
            with np.errstate(divide="ignore"):
                rows["Header Radar Reflectivity"][target] = np.where(
                    linear_z > 0, 10.0 * np.log10(linear_z), NO_ECHO_DBZ
                )
            known_visibility = use & np.isfinite(visibility)
            visibility_count = np.add.reduceat(known_visibility.astype(np.int64), starts)[used]
            visibility_sum = np.add.reduceat(np.where(known_visibility, visibility, 0.0), starts)[used]
            rows["Header Visibility"][target] = np.divide(
                visibility_sum, visibility_count, out=np.full(target.size, np.nan),
                where=visibility_count > 0,
            )
            kinds = _classify_phase_bits(
                np.bitwise_or.reduceat(np.where(use, _phase_bits(wawa, 4680), 0), starts)[used],
                np.bitwise_or.reduceat(np.where(use, _phase_bits(ww, 4677), 0), starts)[used],
            )
            if unknown_drop_threshold is not None:
                kinds[(kinds == "No Precip") & (particle_sum > unknown_drop_threshold)] = "Unknown"
            rows["Header Precipitation Type"][target] = kinds
            rows["Header Precipitation ID"][target] = [PRECIPITATION_TYPE_IDS[kind] for kind in kinds]
    frame = pd.DataFrame(rows)
    frame.index.name = "time"
    return frame


# ---------------------------------------------------------------------------
# Integral parameters
# ---------------------------------------------------------------------------

PARAMETER_COLUMNS = (
    "Total Drops", "Concentration", "LWC", "Z", "dBZ", "Rain", "Dm", "Dmax",
    "Sigma_M", "Nw", "V", "Raw Drops", "Telegrams", "Sample_Seconds",
)


def integral_parameters(counts, sample_seconds, classes: ParsivelClasses, *, fall_speed: str = "measured"):
    """Compute DSD parameters from summed (time, diameter, velocity) counts.

    ``sample_seconds`` is the sampled duration of every row. Rows whose
    duration is missing/zero or whose counts are not finite are returned as
    NaN. Returns ``(parameters, nd, moments)`` as NumPy arrays: ``parameters``
    is a dict keyed by the :data:`PARAMETER_COLUMNS` names, ``nd`` is N(D)
    (time, diameter) in m-3 mm-1 and ``moments`` holds M0..M7 in m-3 mm^n.
    Only rows that contain drops are integrated; observed rows without drops
    get zeros for the extensive quantities and NaN for Dm, sigma_m, Nw, dBZ,
    Dmax and the mean fall speed.
    """
    method = str(fall_speed).strip().lower()
    if method not in FALL_SPEED_METHODS:
        raise ValueError(f"fall_speed must be one of {FALL_SPEED_METHODS}")
    counts = np.asarray(counts)
    if counts.ndim != 3 or counts.shape[1:] != (N_CLASSES, N_CLASSES):
        raise ValueError(f"Expected (time, 32, 32) counts; got {counts.shape}")
    rows = counts.shape[0]
    seconds = np.broadcast_to(np.asarray(sample_seconds, dtype=np.float64), (rows,)).copy()
    finite_rows = (
        np.isfinite(counts).all(axis=(1, 2)) if np.issubdtype(counts.dtype, np.floating)
        else np.ones(rows, dtype=bool)
    )
    valid = np.isfinite(seconds) & (seconds > 0) & finite_rows
    raw_total = np.zeros(rows)
    raw_total[valid] = counts[valid].sum(axis=(1, 2), dtype=np.float64)
    active = np.flatnonzero(valid & (raw_total > 0))

    diameter = classes.diameter
    area = classes.sampling_area_mm2
    if np.any(area <= 0):
        raise ValueError("diameter classes produce a non-positive sampling area")
    if method == "measured":
        speed = np.broadcast_to(classes.velocity[None, :], (N_CLASSES, N_CLASSES))
    else:
        speed = np.broadcast_to(classes.terminal_velocity[:, None], (N_CLASSES, N_CLASSES))
    keep = classes.mask & (speed > 0)
    weight = np.zeros((N_CLASSES, N_CLASSES))
    weight[keep] = 1e6 / (area[:, None] * speed)[keep]  # mm2 -> m2

    zeros = np.where(valid, 0.0, np.nan)
    nd = np.repeat(zeros[:, None], N_CLASSES, axis=1)
    moments = np.repeat(zeros[:, None], 8, axis=1)
    parameters = {name: zeros.copy() for name in (
        "Total Drops", "Concentration", "LWC", "Z", "Rain", "Raw Drops",
    )}
    missing = np.full(rows, np.nan)
    for name in ("dBZ", "Dm", "Dmax", "Sigma_M", "Nw", "V"):
        parameters[name] = missing.copy()
    parameters["Raw Drops"][valid] = raw_total[valid]

    if active.size:
        filtered = counts[active].astype(np.float64) * keep[None, :, :]
        dt = seconds[active]
        per_diameter = filtered.sum(axis=2)  # filtered counts per diameter class
        total = per_diameter.sum(axis=1)
        number = np.einsum("tdv,dv->td", filtered, weight) / dt[:, None]  # N(D) dD [m-3]
        moment = number @ (diameter[:, None] ** np.arange(8)[None, :])  # [m-3 mm^n]
        m3, m4, m6 = moment[:, 3], moment[:, 4], moment[:, 6]
        with np.errstate(divide="ignore", invalid="ignore"):
            dm = np.where(m3 > 0, m4 / m3, np.nan)
            spread = (number * diameter**3 * (diameter[None, :] - dm[:, None]) ** 2).sum(axis=1)
            sigma_m = np.sqrt(np.where(m3 > 0, spread / m3, np.nan))
            nw = np.where(m4 > 0, (256.0 / 6.0) * m3**5 / m4**4, np.nan)
            dbz = np.where(m6 > 0, 10.0 * np.log10(m6), np.nan)
            mean_speed = np.where(total > 0, (filtered.sum(axis=1) @ classes.velocity) / total, np.nan)
        volume_per_area = (np.pi / 6.0) * diameter**3 / area  # mm of water per drop
        last = np.where(per_diameter > 0, np.arange(N_CLASSES)[None, :], -1).max(axis=1)
        nd[active] = number / classes.diameter_width[None, :]  # [m-3 mm-1]
        moments[active] = moment
        updates = {
            "Total Drops": total,
            "Concentration": moment[:, 0],
            "LWC": (np.pi / 6.0) * 1e-3 * m3,  # g m-3 with rho_w = 1 g cm-3
            "Z": m6,
            "dBZ": dbz,
            "Rain": (per_diameter @ volume_per_area) * 3600.0 / dt,
            "Dm": dm,
            "Dmax": np.where(last >= 0, diameter[np.maximum(last, 0)], np.nan),
            "Sigma_M": sigma_m,
            "Nw": nw,
            "V": mean_speed,
        }
        for name, values in updates.items():
            parameters[name][active] = values
    return parameters, nd, moments


def _frames(index, parameters, nd, moments, classes, telegrams=None, seconds=None):
    data = dict(parameters)
    if telegrams is not None:
        data["Telegrams"] = np.asarray(telegrams, dtype=np.int32)
    if seconds is not None:
        data["Sample_Seconds"] = np.asarray(seconds, dtype=np.float64)
    parms = pd.DataFrame(data, index=index)
    psd = pd.DataFrame(nd, index=index, columns=classes.diameter)
    psd.attrs["diameter_width"] = [float(value) for value in classes.diameter_width]
    moment_frame = pd.DataFrame(moments, index=index, columns=[f"M{i}" for i in range(8)])
    return parms, psd, moment_frame


def get_integral_parameters(instrument, ds_1min, df_mask, dv_parms, *, fall_speed="measured", sample_seconds=None):
    """0.50.0-compatible wrapper: parameters, PSD and moments from a 1-min Dataset.

    ``ds_1min["drops"]`` holds (time, Diam, Vel) counts. NaN rows are treated
    as missing. ``sample_seconds`` defaults to ``ds_1min["sample_duration"]``
    when present, otherwise 60 s per row.
    """
    del instrument  # retained for signature compatibility
    classes = classes_from_tables(dv_parms, df_mask)
    drops = ds_1min["drops"].transpose("time", "Diam", "Vel").to_numpy()
    if sample_seconds is None:
        sample_seconds = (
            ds_1min["sample_duration"].to_numpy() if "sample_duration" in ds_1min else 60.0
        )
    parameters, nd, moments = integral_parameters(drops, sample_seconds, classes, fall_speed=fall_speed)
    return _frames(pd.DatetimeIndex(ds_1min.time.to_numpy()), parameters, nd, moments, classes)


def spectrum_dataarray(index, grid, classes: ParsivelClasses, telegrams=None):
    """Return summed raw counts as an ``xarray.DataArray`` (time, diameter, velocity).

    Minutes without telegrams are NaN (missing), not zero.
    """
    import xarray as xr

    values = np.asarray(grid, dtype=np.float32)
    if telegrams is not None:
        values[np.asarray(telegrams) == 0] = np.nan
    return xr.DataArray(
        values,
        dims=("time", "drop_diameter", "fall_velocity"),
        coords={
            "time": index,
            "drop_diameter": classes.diameter,
            "fall_velocity": classes.velocity,
        },
        attrs={
            "units": "1",
            "long_name": "Raw Parsivel counts summed per minute, before the velocity-diameter filter",
        },
    )


def iter_days(
    input_path,
    instrument: str | None = None,
    *,
    start_date=None,
    end_date=None,
    classes: str = "ott",
    fall_speed: str = "measured",
    velocity_filter: float | None = 0.5,
    max_diameter_mm: float | None = 10.0,
    telegram_interval_s: float | None = None,
    full_day: bool = True,
    include_spectrum: bool = False,
    include_header: bool = False,
    synop_unknown_drop_threshold: int | None = None,
    max_sensor_status: int | None = DEFAULT_MAX_SENSOR_STATUS,
    spectrum_offset: int = SPECTRUM_OFFSET,
    strict_fields: bool = True,
    time_binning: str = "centre",
    table_dir=None,
    temp_root=None,
):
    """Yield ``(YYYY-MM-DD, frames)`` in date order.

    ``frames`` is ``(parameters, psd, moments)`` -- plus a raw-count
    ``xarray.DataArray`` when ``include_spectrum=True`` and a native-cadence
    NASA-modified APU/PIERS header DataFrame when ``include_header=True``. The header values
    are also aggregated onto the one-minute parameter frame. A telegram whose
    header does not decode keeps its spectrum; only its header values are
    missing (counted in the ``invalid_header_telegrams`` attribute).
    ``synop_unknown_drop_threshold=N`` changes an otherwise ``No Precip``
    minute to ``Unknown`` when the sum of the usable decoded packet-reported
    particle counts is greater than N; the default ``None`` disables this rule.

    ``instrument``, when it is an APU or PIERS identifier (the readers pass the
    one the files are named for), is compared with the station in the first
    decoded NASA header, and a mismatch is logged as a warning; packets naming
    a second station are an error.

    ``max_sensor_status`` (default 1) leaves out of every product the NASA
    APU/PIERS telegrams whose header sensor status is higher: OTT status 2
    (laser glass dirty or partly covered) and 3 (laser damaged) mean that no
    usable measurement was possible. Such a minute is missing, not dry; the
    ``unusable_status_telegrams`` attribute counts them and the per-packet
    header table still lists those whose headers decode. The same filter
    applies to legacy three-field NASA APU telegrams (``spectrum_offset=3``).
    Matching copies use the highest readable status for filtering and output.
    ``max_sensor_status=3`` (or None) uses every telegram, as 0.70.0 did.
    Telegrams without a readable NASA status are always used. Every source is
    first scanned for its earliest and latest telegram stamp; sources are
    then decoded in that order and a day is produced once no unread source
    can hold a telegram for it, so files may be named anything and only the
    days spanned by the files being read are held in memory (about one day
    for a long file whose stamps never go backwards). With ``start_date`` or
    ``end_date``, lines stamped outside the window are skipped before their
    spectrum is decoded.

    ``time_binning="centre"`` (default) puts each telegram in the minute that
    holds the centre of its measuring interval (stamp - interval / 2);
    ``"stamp"`` uses the stamp itself, as 0.50.0 did. ``strict_fields``
    rejects telegrams whose field count is not ``spectrum_offset + 1024``
    (plus an optional trailing comma).
    """
    if temp_root is not None:
        warnings.warn(
            "temp_root is ignored: Parsivel inputs are read in memory and no scratch files are written",
            DeprecationWarning, stacklevel=2,
        )
    method = str(fall_speed).strip().lower()
    if method not in FALL_SPEED_METHODS:
        raise ValueError(f"fall_speed must be one of {FALL_SPEED_METHODS}")
    binning = str(time_binning).strip().lower()
    if binning not in ("centre", "center", "stamp"):
        raise ValueError("time_binning must be 'centre' or 'stamp'")
    binning = "centre" if binning == "center" else binning
    if telegram_interval_s is not None and not 0 < float(telegram_interval_s) <= _MAX_INTERVAL_S:
        raise ValueError(f"telegram_interval_s must be between 0 and {_MAX_INTERVAL_S} s")
    if synop_unknown_drop_threshold is not None:
        if isinstance(synop_unknown_drop_threshold, (bool, np.bool_)):
            raise ValueError("synop_unknown_drop_threshold must be a non-negative integer or None")
        try:
            threshold = int(synop_unknown_drop_threshold)
            numeric_threshold = float(synop_unknown_drop_threshold)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "synop_unknown_drop_threshold must be a non-negative integer or None"
            ) from exc
        if threshold < 0 or numeric_threshold != threshold:
            raise ValueError("synop_unknown_drop_threshold must be a non-negative integer or None")
        if not include_header:
            raise ValueError("synop_unknown_drop_threshold requires include_header=True")
        synop_unknown_drop_threshold = threshold
    if max_sensor_status is None:
        max_sensor_status = _HIGHEST_SENSOR_STATUS
    if (
        isinstance(max_sensor_status, (bool, np.bool_))
        or not isinstance(max_sensor_status, (int, np.integer))
        or not 0 <= int(max_sensor_status) <= _HIGHEST_SENSOR_STATUS
    ):
        raise ValueError("max_sensor_status must be an integer from 0 to 3, or None to use every telegram")
    if include_header and int(spectrum_offset) != SPECTRUM_OFFSET:
        raise ValueError("include_header=True requires spectrum_offset=9 (the NASA APU/PIERS layout)")
    selected = get_parsivel_classes(
        classes, velocity_filter=velocity_filter, max_diameter_mm=max_diameter_mm, table_dir=table_dir
    )
    first_day, last_day = _day_number(start_date), _day_number(end_date)
    latest = _latest_stamp()
    assembler = _Assembler(
        selected, fall_speed=method, telegram_interval_s=telegram_interval_s, full_day=full_day,
        include_spectrum=include_spectrum, include_header=include_header,
        synop_unknown_drop_threshold=synop_unknown_drop_threshold,
        spectrum_offset=spectrum_offset, strict_fields=strict_fields,
        time_binning=binning, first_day=first_day, last_day=last_day, latest=latest,
        max_sensor_status=int(max_sensor_status), expected_station=instrument,
    )
    sources: list[_Source] = []
    for path, in_directory in _iter_paths(input_path):
        if in_directory and _name_outside_window(path, first_day, last_day):
            continue
        for source in _sources(path):
            span = _scan(source, latest)
            if span is None:
                continue
            source.first, source.last = span
            if assembler.keep_from is not None and source.last < assembler.keep_from:
                continue
            if assembler.keep_until is not None and source.first >= assembler.keep_until:
                continue
            sources.append(source)
    sources.sort(key=lambda item: (item.first, item.priority, item.label))
    for index, source in enumerate(sources):
        # Unread sources hold no telegram stamped before their earliest stamp,
        # so every day ending _HALF_SPAN before it is complete.
        cap = sources[index + 1].first - _HALF_SPAN if index + 1 < len(sources) else None
        yield from assembler.read(source, cap)
        if cap is not None:
            yield from assembler.release(cap)
    yield from assembler.release(None)
    assembler.report()


def run(input_path, instrument=None, *, start_date=None, end_date=None, table_dir=None, temp_root=None, **options):
    """Decode Parsivel inputs and return ``{YYYY-MM-DD: (parameters, psd, moments)}``.

    ``input_path`` may be a file, a directory searched recursively or a
    sequence of files/directories. Keyword options are those of
    :func:`iter_days`.
    """
    return dict(iter_days(
        input_path, instrument, start_date=start_date, end_date=end_date,
        table_dir=table_dir, temp_root=temp_root, **options,
    ))


def process_input(input_path, instrument, year, month, day, *, table_dir=None, temp_root=None, **options):
    """Return ``(parameters, psd, moments)`` for one UTC date (empty frames if absent)."""
    date_text = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    results = run(
        input_path, instrument, start_date=date_text, end_date=date_text,
        table_dir=table_dir, temp_root=temp_root, **options,
    )
    if date_text not in results:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    return results[date_text][:3]


def discover_input_dates(input_path):
    """Return the UTC dates that hold telegram stamps in Parsivel inputs.

    Every file is scanned (a fast byte-level look at the stamps, no decoding)
    and the distinct UTC days of its usable stamps are listed; a gap between
    two days in one file adds no dates. Products are built by the centre of
    each telegram's interval, so a telegram stamped just after midnight can
    also put a minute into the day before, and a listed day whose telegrams
    are all rejected yields no product.
    """
    latest = _latest_stamp()
    days: set[int] = set()
    for path, _ in _iter_paths(input_path):
        for source in _sources(path):
            if _scan(source, latest) is not None:
                days.update(source.days)
    return [pd.Timestamp(day * SECONDS_PER_DAY, unit="s") for day in sorted(days)]


# ---------------------------------------------------------------------------
# 0.50.0 compatibility helpers
# ---------------------------------------------------------------------------


def get_dataset_from_parsivel(path, year, month, day, dv_parms, order="F"):
    """Read one file's telegrams for a date into ``(Dataset, counts)`` (0.50.0 API).

    ``order="F"`` (OTT field 93 order, diameter varying fastest) gives the
    (time, Diam, Vel) layout. Telegrams are selected by their own time stamp
    and duplicates are counted once.
    """
    import xarray as xr

    target = _day_number(f"{int(year):04d}-{int(month):02d}-{int(day):02d}")
    stamps: dict[int, np.ndarray] = {}
    for source in _sources(Path(path)):
        try:
            for line in source.lines():
                for epoch, counts in parse_telegram_line(line)[0]:
                    if epoch // SECONDS_PER_DAY == target:
                        stamps.setdefault(epoch, counts)
        except _READ_ERRORS as exc:
            LOGGER.warning("Stopped reading %s: %s", source.label, exc)
    if not stamps:
        LOGGER.warning("No valid rows for %s%s%s in %s", year, month, day, Path(path).name)
        return None, None
    keys = sorted(stamps)
    times = pd.to_datetime(np.asarray(keys, dtype=np.int64), unit="s")
    flat = np.stack([stamps[key] for key in keys]).astype(np.float64)
    data = np.stack([row.reshape((N_CLASSES, N_CLASSES), order=order) for row in flat])
    dataset = xr.Dataset(
        {"drops": (["time", "Diam", "Vel"], data)},
        coords={
            "time": times,
            "Diam": dv_parms["Drop_bin"].to_numpy(),
            "Vel": dv_parms["Measured_Vt"].to_numpy(),
        },
        attrs={"description": "Parsivel data"},
    )
    return dataset, data


def _scratch_root(instrument, year, month, day, temp_root):
    if temp_root is None:
        return Path(tempfile.mkdtemp(prefix=f"gv_tools_parsivel_{instrument}_{year}{month}{day}_"))
    root = Path(temp_root) / "tmp" / str(instrument) / f"{year}{month}{day}"
    root.mkdir(parents=True, exist_ok=True)
    return root


def unzip_files_parallel(zip_files, instrument, year, month, day, temp_root=None):
    """Deprecated: extract archive members to a private scratch directory.

    Members are written as ``<archive stem>__<member path>`` so equal member
    names in different archives no longer overwrite each other. Without
    ``temp_root`` a new private temporary directory is used, never the
    current working directory.
    """
    warnings.warn(
        "unzip_files_parallel is deprecated; run()/iter_days() read archives in memory",
        DeprecationWarning, stacklevel=2,
    )
    if not zip_files:
        return [], None
    root = _scratch_root(instrument, year, month, day, temp_root)
    extracted = []
    for zip_path in map(Path, zip_files):
        for source in _sources(zip_path):
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", source.member or source.label)
            destination = root / f"{zip_path.stem}__{safe}"
            with source.binary() as raw, destination.open("wb") as out:
                shutil.copyfileobj(raw, out)
            extracted.append(str(destination))
    return extracted, root


def concatenate_files(paths, instrument, year, month, day, temp_root=None):
    """Deprecated: join text files, adding a newline wherever a file lacks one."""
    warnings.warn(
        "concatenate_files is deprecated; run()/iter_days() read each file separately",
        DeprecationWarning, stacklevel=2,
    )
    if not paths:
        raise ValueError("Cannot concatenate an empty file list")
    root = _scratch_root(instrument, year, month, day, temp_root)
    destination = root / "combined_input.csv"
    with destination.open("wb") as output:
        for path in paths:
            data = Path(path).read_bytes()
            output.write(data)
            if data and not data.endswith((b"\n", b"\r")):
                output.write(b"\n")
    return destination, root


__all__ = [
    "NASAApuTelegramHeader",
    "ParsivelClasses",
    "PARAMETER_COLUMNS",
    "PRECIPITATION_TYPE_IDS",
    "MISSING_PRECIPITATION_TYPE_ID",
    "classes_from_tables",
    "discover_input_dates",
    "filename_stamp",
    "get_integral_parameters",
    "get_parsivel_classes",
    "integral_parameters",
    "combined_synop_precipitation_type",
    "interpret_synop_code",
    "iter_days",
    "load_tables",
    "parse_telegram_line",
    "parse_nasa_apu_header",
    "SYNOP_WAWA_4680",
    "SYNOP_WW_4677",
    "process_input",
    "run",
    "telegram_intervals",
    "terminal_velocity",
    "velocity_filter_mask",
]
