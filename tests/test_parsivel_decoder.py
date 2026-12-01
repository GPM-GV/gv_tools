"""Tests for the 0.65.0 Parsivel decoder (gv_tools._parsivel)."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd
import pytest

import gv_tools
from gv_tools import _parsivel as P

HEADER = "0.12,1.2,61,23.5,9999,18000,123,25,0"


def spectrum(cells: dict[tuple[int, int], int] | None = None) -> list[int]:
    """1024 raw values in OTT field-93 order from {(diameter, velocity): count}."""
    values = [0] * 1024
    for (diameter, velocity), count in (cells or {}).items():
        values[velocity * 32 + diameter] = count
    return values


def telegram(moment: datetime, cells=None, *, body_values=None) -> str:
    values = body_values if body_values is not None else spectrum(cells)
    return f"{moment:%Y%m%d%H%M%S};{HEADER}," + ",".join(f"{v:03d}" for v in values) + ","


RAIN = {(10, 20): 3, (12, 21): 2, (14, 22): 1}  # 1.375 mm @ 4.4 m/s etc. (inside the filter)


def write_zip(path: Path, member: str, lines: list[str], *, final_newline=True) -> Path:
    text = "\n".join(lines) + ("\n" if final_newline else "")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, text)
    return path


def piers_day(tmp_path: Path, day=datetime(2026, 8, 10), *, interval=10, skip=()):
    """Write 10-minute PIERS packets stamped at the END of their interval (+5 s)."""
    paths = []
    start = day - timedelta(minutes=10)
    while start < day + timedelta(days=1):
        end = start + timedelta(minutes=10)
        stamp = end + timedelta(seconds=5)
        lines = []
        moment = start + timedelta(seconds=5)
        while moment <= end:
            if not any(lo <= moment < hi for lo, hi in skip):
                lines.append(telegram(moment, RAIN))
            moment += timedelta(seconds=interval)
        name = f"PIERS0042_Parsivel_{stamp:%Y%m%d%H%M%S}"
        if lines:
            paths.append(write_zip(tmp_path / f"{name}.zip", f"{name}.csv", lines))
        start = end
    return paths


def test_fourteen_digit_piers_names_are_readable_and_day_keeps_its_last_minutes(tmp_path):
    paths = piers_day(tmp_path)
    dataset = gv_tools.io.read_parsivel(paths, start_date="2026-08-10", end_date="2026-08-10")
    assert str(dataset.time.values[0])[:16] == "2026-08-10T00:00"
    assert str(dataset.time.values[-1])[:16] == "2026-08-10T23:59"
    # 23:50-23:59 live in the packet stamped 2026-08-11 00:00:05
    tail = dataset.sel(time=slice("2026-08-10T23:50", "2026-08-10T23:59"))
    assert tail.sizes["time"] == 10
    assert (tail.telegram_count.values == 6).all()
    assert np.isfinite(tail.precipitation_rate.values).all()
    assert int(dataset.telegram_count.sum()) == 8640


def test_ten_digit_apu_names_are_readable(tmp_path):
    lines = [telegram(datetime(2026, 8, 10, 0, 0, 30) + timedelta(minutes=i), RAIN) for i in range(60)]
    source = write_zip(tmp_path / "apu04_2026081000.zip", "apu04_2026081000.csv", lines)
    dataset = gv_tools.io.read_parsivel([source])
    assert dataset.attrs["instrument_id"] == "apu04"
    assert dataset.sizes["time"] == 60
    assert dataset.attrs["telegram_interval_s"] == 60
    assert gv_tools.io.discover_parsivel([source]) == ["2026-08-10"]


def test_minutes_without_telegrams_are_missing_not_dry(tmp_path):
    outage = (datetime(2026, 8, 10, 6, 0), datetime(2026, 8, 10, 6, 30))
    paths = piers_day(tmp_path, skip=[outage])
    result = P.run(paths)["2026-08-10"][0]
    window = result.loc["2026-08-10 06:00":"2026-08-10 06:29"]
    assert (window["Telegrams"] == 0).all()
    assert window["Rain"].isna().all()
    assert window["Total Drops"].isna().all()
    assert (window["Sample_Seconds"] == 0).all()
    assert result.loc["2026-08-10 06:30", "Rain"] > 0


def test_daily_file_and_packets_count_each_telegram_once(tmp_path):
    packets = piers_day(tmp_path)
    daily_lines = []
    for path in packets:
        with zipfile.ZipFile(path) as archive:
            daily_lines.extend(archive.read(archive.namelist()[0]).decode().splitlines())
    write_zip(tmp_path / "PIERS0042_Parsivel_20260810_daily.zip", "PIERS0042_Parsivel_20260810_daily.csv", daily_lines)
    alone = P.run(packets)["2026-08-10"][0]
    both = P.run(tmp_path)["2026-08-10"][0]
    assert both["Telegrams"].sum() == alone["Telegrams"].sum() == 8640
    pd.testing.assert_series_equal(both["Rain"], alone["Rain"])
    assert both.attrs["duplicate_telegrams"] == 8640  # every packet telegram is also in the daily file


def test_equal_member_names_in_different_archives_are_both_read(tmp_path):
    first = write_zip(tmp_path / "PIERS0042_Parsivel_20260810001005.zip", "data.csv",
                      [telegram(datetime(2026, 8, 10, 0, 1), RAIN)])
    second = write_zip(tmp_path / "PIERS0042_Parsivel_20260810002005.zip", "data.csv",
                       [telegram(datetime(2026, 8, 10, 0, 12), RAIN)])
    result = P.run([first, second], full_day=False)["2026-08-10"][0]
    assert int(result["Telegrams"].sum()) == 2


def test_missing_final_newline_quotes_and_bad_bytes_only_cost_their_own_telegram(tmp_path):
    base = datetime(2026, 8, 10, 12, 0, 0)
    good = [telegram(base + timedelta(seconds=10 * i), RAIN) for i in range(6)]
    quoted = good[2].replace(";", ';"', 1)  # a stray quote after the ';' (header field)
    broken = good[3][:500] + "\x93" + good[3][501:]  # non-UTF-8 byte inside the spectrum
    first = tmp_path / "PIERS0042_Parsivel_20260810120005.csv"
    first.write_bytes(("\n".join([good[0], good[1], quoted]) ).encode())  # no final newline
    second = tmp_path / "PIERS0042_Parsivel_20260810120105.csv"
    second.write_bytes(("\n".join([broken, good[4], good[5]]) + "\n").encode("latin-1"))
    parms = P.run([first, second], full_day=False)["2026-08-10"][0]
    # The quote is in a header field, so that telegram survives; only the
    # corrupted spectrum is rejected.
    assert int(parms["Telegrams"].sum()) == 5
    assert parms.attrs["rejected_lines"] == 1


def test_two_telegrams_run_together_on_one_line_are_split(tmp_path):
    base = datetime(2026, 8, 10, 12, 0, 0)
    line = telegram(base, RAIN) + telegram(base + timedelta(seconds=10), RAIN)
    source = tmp_path / "PIERS0042_Parsivel_20260810_daily.csv"
    source.write_text(line + "\n")
    parms = P.run(source, full_day=False)["2026-08-10"][0]
    assert int(parms["Telegrams"].sum()) == 2


def test_no_scratch_files_are_written(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    piers_day(data)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    P.run(data)
    assert list(work.iterdir()) == []
    with pytest.warns(DeprecationWarning):
        P.run(data, temp_root=work)
    assert list(work.iterdir()) == []


def test_source_attributes_hold_no_directories(tmp_path):
    paths = piers_day(tmp_path)
    dataset = gv_tools.io.read_parsivel(tmp_path)
    assert str(tmp_path) not in dataset.attrs["source"]
    assert str(tmp_path) not in dataset.attrs["source_files"]
    assert paths[0].name in dataset.attrs["source_files"]


def test_single_cell_number_concentration_uses_that_cells_velocity():
    classes = P.get_parsivel_classes("ott")
    diameter, velocity = 12, 21  # 1.875 mm, 5.2 m s-1 (inside the filter)
    assert classes.mask[diameter, velocity]
    counts = np.zeros((1, 32, 32))
    counts[0, diameter, velocity] = 10
    parameters, nd, moments = P.integral_parameters(counts, [60.0], classes)
    area_m2 = 180e-3 * (30e-3 - classes.diameter[diameter] / 2 * 1e-3)
    expected = 10 / (area_m2 * 60.0 * classes.velocity[velocity] * classes.diameter_width[diameter])
    assert nd[0, diameter] == pytest.approx(expected, rel=1e-12)
    assert parameters["Concentration"][0] == pytest.approx(expected * classes.diameter_width[diameter])
    theoretical, nd_t, _ = P.integral_parameters(counts, [60.0], classes, fall_speed="theoretical")
    assert nd_t[0, diameter] == pytest.approx(
        expected * classes.velocity[velocity] / classes.terminal_velocity[diameter]
    )
    # rain rate is a volume flux and does not depend on the fall-speed choice
    volume = math.pi / 6 * classes.diameter[diameter] ** 3
    rain = 10 * volume / (area_m2 * 1e6) * 3600 / 60
    assert parameters["Rain"][0] == pytest.approx(rain)
    assert theoretical["Rain"][0] == pytest.approx(rain)


def test_parameters_match_textbook_formulas():
    classes = P.get_parsivel_classes("ott")
    rng = np.random.default_rng(3)
    counts = np.where(classes.mask, rng.poisson(4, (32, 32)), 0)[None].astype(float)
    parameters, nd, moments = P.integral_parameters(counts, [60.0], classes)
    d, dd = classes.diameter, classes.diameter_width
    m = [float((nd[0] * d**k * dd).sum()) for k in range(8)]
    assert moments[0] == pytest.approx(m)
    assert parameters["Dm"][0] == pytest.approx(m[4] / m[3])
    variance = float((nd[0] * dd * d**3 * (d - m[4] / m[3]) ** 2).sum()) / m[3]
    assert parameters["Sigma_M"][0] == pytest.approx(math.sqrt(variance))  # sigma_m is a standard deviation
    lwc = math.pi / 6 * 1e-3 * m[3]
    assert parameters["LWC"][0] == pytest.approx(lwc)
    assert parameters["Nw"][0] == pytest.approx(4**4 / (math.pi * 1e-3) * lwc / (m[4] / m[3]) ** 4)
    assert parameters["dBZ"][0] == pytest.approx(10 * math.log10(m[6]))


def test_dry_observed_minute_has_zero_rain_and_undefined_shape_parameters():
    classes = P.get_parsivel_classes("ott")
    parameters, nd, moments = P.integral_parameters(np.zeros((1, 32, 32)), [60.0], classes)
    assert parameters["Rain"][0] == 0 and parameters["Z"][0] == 0
    assert np.isnan(parameters["dBZ"][0]) and np.isnan(parameters["Dm"][0])
    assert np.isnan(parameters["Sigma_M"][0]) and np.isnan(parameters["Dmax"][0])


def test_partial_minute_rates_use_the_sampled_duration(tmp_path):
    base = datetime(2026, 8, 10, 12, 0, 5)
    lines = [telegram(base + timedelta(seconds=10 * i), RAIN) for i in range(12)]  # 12:00 and 12:01 full
    lines = lines[:6] + lines[6:9]  # 12:01 keeps only 3 of its 6 telegrams
    source = tmp_path / "PIERS0042_Parsivel_20260810_daily.csv"
    source.write_text("\n".join(lines) + "\n")
    parms = P.run(source, full_day=False)["2026-08-10"][0]
    assert list(parms["Telegrams"]) == [6, 3]
    assert list(parms["Sample_Seconds"]) == [60.0, 30.0]
    # Same drops per telegram -> same rate in both minutes.
    assert parms["Rain"].iloc[1] == pytest.approx(parms["Rain"].iloc[0])


def test_legacy_classes_and_tables_round_trip():
    legacy = P.get_parsivel_classes("legacy")
    assert legacy.diameter[0] == pytest.approx(0.064)
    assert not legacy.mask[24, 20]  # isolated cell removed
    dv, mask = P.load_tables(classes="legacy")
    assert mask.shape == (32, 33)
    rebuilt = P.classes_from_tables(dv, mask)
    np.testing.assert_array_equal(rebuilt.mask, legacy.mask)
    ott_dv, _ = P.load_tables()
    assert ott_dv["Drop_bin"].iloc[0] == pytest.approx(0.062)
    assert ott_dv["Measured_Vt"].iloc[10] == pytest.approx(1.1)


def test_get_integral_parameters_keeps_its_signature():
    import xarray as xr

    dv, mask = P.load_tables()
    drops = np.zeros((2, 32, 32))
    drops[0, 12, 21] = 5
    drops[1] = np.nan  # a missing minute
    dataset = xr.Dataset(
        {"drops": (("time", "Diam", "Vel"), drops)},
        coords={"time": pd.date_range("2026-08-10", periods=2, freq="min")},
    )
    parms, psd, moments = P.get_integral_parameters("PIERS0042", dataset, mask, dv)
    assert parms["Rain"].iloc[0] > 0
    assert np.isnan(parms["Rain"].iloc[1])
    assert list(moments.columns) == [f"M{i}" for i in range(8)]


def test_filename_stamps_and_content_based_discovery(tmp_path):
    assert P.filename_stamp("PIERS0042_Parsivel_20260810001005.zip") == pd.Timestamp("2026-08-10 00:10:05")
    assert P.filename_stamp("apu04_2026081000.zip") == pd.Timestamp("2026-08-10 00:00")
    assert P.filename_stamp("PIERS0042_Parsivel_20260810_daily.zip") == pd.Timestamp("2026-08-10")
    # named for Aug 11, holds only an Aug 10 telegram: dates come from the content
    boundary = write_zip(
        tmp_path / "PIERS0042_Parsivel_20260811000005.zip", "x.csv",
        [telegram(datetime(2026, 8, 10, 23, 59, 55), RAIN)],
    )
    assert [str(day.date()) for day in P.discover_input_dates(boundary)] == ["2026-08-10"]


def test_optional_raw_spectrum_marks_missing_minutes(tmp_path):
    base = datetime(2026, 8, 10, 12, 0, 30)
    source = tmp_path / "PIERS0042_Parsivel_20260810_daily.csv"
    source.write_text("\n".join(telegram(base + timedelta(minutes=2 * i), RAIN) for i in range(3)) + "\n")
    dataset = gv_tools.io.read_parsivel([source], include_spectrum=True, telegram_interval_s=60)
    assert dataset.raw_spectrum.dims == ("time", "drop_diameter", "fall_velocity")
    assert np.isnan(dataset.raw_spectrum.sel(time="2026-08-10T12:01").values).all()
    assert float(dataset.raw_spectrum.sel(time="2026-08-10T12:00").sum()) == 6
    raw = gv_tools.io.read_parsivel_raw([source], include_spectrum=True, telegram_interval_s=60)
    assert raw.spectrum is not None and raw.spectrum.sizes["time"] == 1440
    assert raw.parameters.attrs["telegrams"] == 3


def _apu_day(day, *, interval=60, offset=30, start=None, end=None):
    moment = (start or day) + timedelta(seconds=offset)
    stop = end or day + timedelta(days=1)
    lines = []
    while moment < stop:
        lines.append(telegram(moment, RAIN))
        moment += timedelta(seconds=interval)
    return lines


def test_interval_survives_heavy_random_loss(tmp_path):
    rng = np.random.default_rng(0)
    lines = [line for line in _apu_day(datetime(2026, 8, 10)) if rng.random() > 0.6]
    source = tmp_path / "apu04_20260810_daily.csv"
    source.write_text("\n".join(lines) + "\n")
    inferred = P.run(source)["2026-08-10"][0]
    truth = P.run(source, telegram_interval_s=60)["2026-08-10"][0]
    assert inferred.attrs["telegram_interval_s"] == 60
    pd.testing.assert_series_equal(inferred["Rain"], truth["Rain"])


def test_interval_change_within_a_day_is_followed(tmp_path):
    day = datetime(2026, 8, 10)
    lines = _apu_day(day, end=day + timedelta(hours=12)) + _apu_day(
        day, interval=10, offset=5, start=day + timedelta(hours=12)
    )
    source = tmp_path / "apu04_20260810_daily.csv"
    source.write_text("\n".join(lines) + "\n")
    parms = P.run(source)["2026-08-10"][0]
    assert (parms.loc["2026-08-10 06:00":"2026-08-10 11:59", "Sample_Seconds"] == 60).all()
    assert (parms.loc["2026-08-10 12:00":"2026-08-10 18:00", "Sample_Seconds"] == 60).all()
    assert (parms.loc["2026-08-10 12:00":"2026-08-10 18:00", "Telegrams"] == 6).all()
    # same drops per telegram: a 10 s telegram is a 6x higher rate
    assert parms.loc["2026-08-10 18:00", "Rain"] == pytest.approx(6 * parms.loc["2026-08-10 06:00", "Rain"])


def test_telegram_is_counted_in_the_minute_holding_its_interval_centre(tmp_path):
    # 60 s telegrams stamped on the minute: 12:01:00 holds 12:00:00-12:01:00
    source = tmp_path / "apu04_20260810_daily.csv"
    source.write_text("\n".join(_apu_day(datetime(2026, 8, 10, 12), offset=0, end=datetime(2026, 8, 10, 12, 5))) + "\n")
    centre = P.run(source, full_day=False)
    stamp = P.run(source, full_day=False, time_binning="stamp")["2026-08-10"][0]
    assert list(centre) == ["2026-08-10"]
    assert str(centre["2026-08-10"][0].index[0]) == "2026-08-10 11:59:00"
    assert str(stamp.index[0]) == "2026-08-10 12:00:00"


def test_partial_archive_cannot_replace_a_complete_day(tmp_path):
    for day in (8, 9, 10):
        (tmp_path / f"apu04_202608{day:02d}_daily.csv").write_text(
            "\n".join(_apu_day(datetime(2026, 8, day))) + "\n"
        )
    # an archive named for Aug 11 that also holds the second half of Aug 9
    week = _apu_day(datetime(2026, 8, 9), start=datetime(2026, 8, 9, 12), end=datetime(2026, 8, 11, 12))
    write_zip(tmp_path / "apu04_20260811.zip", "apu04_week.csv", week)
    days = list(P.iter_days(tmp_path))
    labels = [label for label, _ in days]
    assert labels == sorted(set(labels))  # each day produced once
    result = dict(days)
    assert int(result["2026-08-09"][0]["Telegrams"].sum()) == 1440
    assert result["2026-08-09"][0].attrs["duplicate_telegrams"] == 720


def test_date_filter_reads_multi_day_file_named_by_its_first_day(tmp_path):
    lines = []
    for day in range(1, 6):
        lines += _apu_day(datetime(2026, 8, day))
    month = tmp_path / "apu04_20260801_month.csv"
    month.write_text("\n".join(lines) + "\n")
    assert len(P.process_input(month, "apu04", 2026, 8, 4)[0]) == 1440
    assert list(P.run(month, start_date="2026-08-04", end_date="2026-08-04")) == ["2026-08-04"]


@pytest.mark.parametrize("header_fields", [8, 10])
def test_telegram_with_wrong_header_field_count_is_rejected(header_fields):
    values = spectrum({(12, 21): 9})
    header = ",".join(["0"] * header_fields)
    line = "20260810120000;" + header + "," + ",".join(f"{v:03d}" for v in values) + ","
    telegrams, rejected = P.parse_telegram_line(line)
    assert telegrams == [] and rejected == 1
    shifted, _ = P.parse_telegram_line(line, spectrum_offset=header_fields)
    assert shifted[0][1][21 * 32 + 12] == 9


def test_nasa_apu_header_is_decoded_without_shifting_spectrum():
    values = spectrum({(12, 21): 30})
    body = "APU07,0,016,00030,0000.688,21.82,13639,61,62," + ",".join(
        f"{value:03d}" for value in values
    ) + ","
    telegrams, rejected = P.parse_telegram_line(
        "20261003220000;" + body, include_header=True
    )
    assert rejected == 0
    epoch, counts, header = telegrams[0]
    assert pd.Timestamp(epoch, unit="s") == pd.Timestamp("2026-10-03 22:00:00")
    assert counts[21 * 32 + 12] == 30
    assert header == P.NASAApuTelegramHeader(
        station_id="APU07",
        sensor_status=0,
        sensor_temperature_c=16,
        particle_count=30,
        rain_intensity_mm_h=0.688,
        radar_reflectivity_dbz=21.82,
        visibility_m=13639,
        synop_wawa_4680=61,
        synop_ww_4677=62,
    )


def test_nasa_apu_header_validation_rejects_bad_status():
    body = "APU07,4,016,00000,0000.000,-9.99,20000,00,00," + ",".join(["000"] * 1024)
    assert P.parse_telegram_line(
        "20261003220000;" + body, include_header=True
    ) == ([], 1)


def test_piers_station_identifier_is_accepted_in_nasa_modified_header():
    body = "PIERS0034,0,019,00000,0000.000,-9.99,19996,00,00," + ",".join(["000"] * 1024) + ","
    telegrams, rejected = P.parse_telegram_line(
        "20250104000005;" + body, include_header=True
    )
    assert rejected == 0
    assert telegrams[0][2].station_id == "PIERS0034"


@pytest.mark.parametrize("source_kind", ["single_packet", "daily_csv", "daily_archive"])
def test_piers_packet_and_daily_header_precipitation_ids(tmp_path, source_kind):
    values = ",".join(["000"] * 1024)
    specifications = (
        # seconds, particles, wawa, ww, expected category ID
        (5, 0, 0, 0, 10),
        (65, 1, 61, 61, 20),
        (125, 1, 67, 68, 30),
        (185, 1, 71, 73, 40),
        (245, 1, 89, 90, 50),
        (305, 11, 0, 0, 99),
    )
    lines = []
    for seconds, particles, wawa, ww, _ in specifications:
        moment = datetime(2025, 1, 4) + timedelta(seconds=seconds)
        lines.append(
            f"{moment:%Y%m%d%H%M%S};PIERS0034,0,019,{particles:05d},"
            f"0000.000,-9.99,20000,{wawa:02d},{ww:02d},{values},"
        )
    if source_kind == "single_packet":
        source = tmp_path / "PIERS0034_Parsivel_20250104000005.csv"
        source.write_text("\n".join(lines) + "\n")
    elif source_kind == "daily_csv":
        source = tmp_path / "PIERS0034_Parsivel_20250104_daily.csv"
        source.write_text("\n".join(lines) + "\n")
    else:
        source = write_zip(
            tmp_path / "PIERS0034_Parsivel_20250104_daily.zip",
            "PIERS0034_Parsivel_20250104_daily.csv",
            lines,
        )

    options = dict(
        start_date="2025-01-04", end_date="2025-01-04",
        include_header=True, telegram_interval_s=10, time_binning="stamp",
        synop_unknown_drop_threshold=10,
    )
    raw = gv_tools.io.read_parsivel_raw([source], **options)
    observed = raw.parameters.loc[raw.parameters["Header Station ID"] != ""]
    assert observed["Header Precipitation ID"].tolist() == [
        item[-1] for item in specifications
    ]
    assert observed["Header Precipitation ID"].dtype == np.dtype("int16")

    dataset = gv_tools.io.read_parsivel([source], **options)
    assert dataset.header_precipitation_id.values.tolist() == [
        item[-1] for item in specifications
    ]
    assert dataset.header_precipitation_id.dtype == np.dtype("int16")
    assert dataset.packet_station_id.values.tolist() == ["PIERS0034"] * 6


def test_nasa_apu_headers_have_native_and_one_minute_products(tmp_path):
    values = spectrum({(12, 21): 30})
    specifications = (
        # second, status, temp, particles, rain, dBZ, visibility, wawa, ww
        (10, 0, 10, 1, 1.0, 10.0, 1000, 61, 61),
        (20, 2, 20, 2, 3.0, 20.0, 3000, 71, 71),
        (70, 0, 30, 4, 5.0, 30.0, 5000, 89, 90),
        (130, 0, 20, 1, 0.2, 5.0, 8000, 71, 73),
        (190, 0, 20, 0, 0.0, -9.99, 20000, 0, 0),
        (250, 0, 20, 2, 0.4, 8.0, 7000, 52, 53),
    )
    lines = []
    for second, status, temperature, particles, rain, dbz, visibility, wawa, ww in specifications:
        moment = pd.Timestamp("2026-10-03 22:00:00") + pd.Timedelta(seconds=second)
        header = (
            f"APU07,{status},{temperature:03d},{particles:05d},{rain:08.3f},"
            f"{dbz:.2f},{visibility:05d},{wawa:02d},{ww:02d}"
        )
        lines.append(
            f"{moment:%Y%m%d%H%M%S};{header}," + ",".join(f"{value:03d}" for value in values) + ","
        )
    source = tmp_path / "apu07_2026100322.csv"
    source.write_text("\n".join(lines) + "\n")

    # max_sensor_status=3 uses the status-2 packet too, so every packet is averaged.
    raw = gv_tools.io.read_parsivel_raw(
        [source], include_header=True, telegram_interval_s=10, time_binning="stamp",
        max_sensor_status=3,
    )
    assert raw.headers is not None
    assert raw.headers.shape[0] == 6
    assert raw.headers.iloc[0]["station_id"] == "APU07"
    assert raw.headers.iloc[0]["sensor_temperature_c"] == 10
    assert raw.headers.iloc[0]["synop_wawa_4680_description"] == "Light rain"

    first = raw.parameters.loc["2026-10-03 22:00:00"]
    assert first["Header Station ID"] == "APU07"
    assert first["Header Sensor Status"] == 2  # the highest packet status (0 and 2)
    assert first["Header Sensor Temperature"] == 15
    assert first["Header Particle Count"] == 3
    assert first["Header Precipitation Rate"] == 2
    assert first["Header Radar Reflectivity"] == pytest.approx(17.4036269)
    assert first["Header Visibility"] == 2000
    assert first["Header Precipitation Type"] == "Mixed"
    assert first["Header Precipitation ID"] == 30
    assert raw.parameters["Header Precipitation ID"].dtype == np.dtype("int16")
    assert (raw.parameters["Header Precipitation ID"] == -1).sum() == 1435

    dataset = gv_tools.io.read_parsivel(
        [source], include_header=True, telegram_interval_s=10, time_binning="stamp",
        max_sensor_status=3,
    )
    assert dataset.sizes["packet_time"] == 6
    assert dataset.header_precipitation_type.values.tolist() == [
        "Mixed", "Hail", "Snow", "No Precip", "Liquid"
    ]
    assert dataset.header_precipitation_id.values.tolist() == [30, 50, 40, 10, 20]
    assert dataset.header_precipitation_id.dtype == np.dtype("int16")
    assert dataset.header_precipitation_id.attrs["flag_values"].tolist() == [10, 20, 30, 40, 50, 99]
    assert dataset.header_precipitation_id.attrs["missing_value"] == -1
    assert dataset.packet_synop_wawa_code.values.tolist() == [61, 71, 89, 71, 0, 52]
    assert dataset.packet_synop_ww_code.values.tolist() == [61, 71, 90, 73, 0, 53]


def test_header_rate_and_reflectivity_weight_each_packet_duration():
    headers = [
        P.NASAApuTelegramHeader("APU07", 0, 10, 1, 0.0, 10.0, 1000, 61, 61),
        P.NASAApuTelegramHeader("APU07", 0, 20, 2, 12.0, 20.0, 3000, 61, 61),
    ]
    result = P.minute_header_dataframe(
        np.array([0, 0]), np.array([0, 2]), headers, np.array([10.0, 30.0])
    ).iloc[0]
    assert result["Header Precipitation Rate"] == pytest.approx(9.0)
    assert result["Header Radar Reflectivity"] == pytest.approx(10 * math.log10(77.5))
    assert result["Header Particle Count"] == 3
    assert result["Header Sensor Temperature"] == 15
    assert result["Header Visibility"] == 2000


@pytest.mark.parametrize("table", [4680, 4677])
def test_ott_synop_codes_87_and_88_are_soft_hail(table):
    assert P.interpret_synop_code(87, table) == "Light soft hail"
    assert P.interpret_synop_code(88, table) == "Moderate or heavy soft hail"


@pytest.mark.parametrize(
    ("wawa", "ww", "expected"),
    [
        ([0], [0], "No Precip"),
        ([51, 61], [53, 63], "Liquid"),
        ([67], [68], "Mixed"),
        ([61], [71], "Mixed"),
        ([71], [73], "Snow"),
        ([89], [90], "Hail"),
        ([87], [88], "Hail"),
        ([64], [66], "Mixed"),
        ([71], [90], "Mixed"),
    ],
)
def test_combined_synop_precipitation_type(wawa, ww, expected):
    assert P.combined_synop_precipitation_type(wawa, ww) == expected


def test_no_precip_with_more_than_user_threshold_is_unknown(tmp_path):
    values = ",".join(["000"] * 1024)
    source = tmp_path / "apu07_2026100322.csv"
    # A complete minute: six 10 s packets holding 11 particles in all.
    source.write_text(
        "\n".join(
            f"202610032200{second:02d};APU07,0,016,{count:05d},0000.000,-9.99,20000,00,00,{values},"
            for second, count in zip(range(0, 60, 10), (2, 2, 2, 2, 2, 1))
        ) + "\n"
    )

    common = dict(
        include_header=True, telegram_interval_s=10, time_binning="stamp"
    )
    disabled = gv_tools.io.read_parsivel([source], **common)
    boundary = gv_tools.io.read_parsivel(
        [source], synop_unknown_drop_threshold=11, **common
    )
    unknown = gv_tools.io.read_parsivel(
        [source], synop_unknown_drop_threshold=10, **common
    )

    assert disabled.header_precipitation_type.item() == "No Precip"
    assert boundary.header_precipitation_type.item() == "No Precip"
    assert unknown.header_particle_count.item() == 11
    assert unknown.header_precipitation_type.item() == "Unknown"
    assert unknown.header_precipitation_id.item() == 99
    assert unknown.attrs["synop_unknown_drop_threshold"] == 10


@pytest.mark.parametrize("threshold", [-1, 1.5, True, np.bool_(True), np.inf, "not-a-number"])
def test_unknown_drop_threshold_must_be_non_negative_integer(tmp_path, threshold):
    with pytest.raises(ValueError, match="non-negative integer"):
        P.run(
            tmp_path, include_header=True,
            synop_unknown_drop_threshold=threshold,
        )


def test_unknown_drop_threshold_requires_header_output(tmp_path):
    with pytest.raises(ValueError, match="requires include_header=True"):
        P.run(tmp_path, synop_unknown_drop_threshold=10)


def test_nasa_apu_station_identifier_must_be_constant(tmp_path):
    values = ",".join(["000"] * 1024)
    lines = [
        f"202610032200{second:02d};{station},0,016,00000,0000.000,-9.99,20000,00,00,{values},"
        for second, station in ((0, "APU07"), (10, "APU08"))
    ]
    source = tmp_path / "apu07_2026100322.csv"
    source.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="same in every packet"):
        gv_tools.io.read_parsivel_raw(
            [source], include_header=True, telegram_interval_s=10, time_binning="stamp"
        )


def test_nasa_apu_packet_arrays_merge_across_days(tmp_path):
    values = ",".join(["000"] * 1024)
    files = []
    for day in (3, 4):
        source = tmp_path / f"apu07_202610{day:02d}22.csv"
        source.write_text(
            f"202610{day:02d}220010;APU07,0,016,00000,0000.000,-9.99,20000,00,00,{values},\n"
        )
        files.append(source)
    raw = gv_tools.io.read_parsivel_raw(
        files, include_header=True, telegram_interval_s=10, time_binning="stamp"
    )
    dataset = gv_tools.io.read_parsivel(
        files, include_header=True, telegram_interval_s=10, time_binning="stamp"
    )
    assert raw.headers.index.tolist() == [
        pd.Timestamp("2026-10-03 22:00:10"), pd.Timestamp("2026-10-04 22:00:10")
    ]
    assert dataset.sizes["packet_time"] == 2
    assert dataset.packet_station_id.values.tolist() == ["APU07", "APU07"]
    assert dataset.header_precipitation_type.sel(time="2026-10-04 22:00").item() == "No Precip"


def _nasa_lines(rows, cells=RAIN):
    """NASA APU telegrams: rows of (second after 22:00, status, temperature field, particles)."""
    values = ",".join(f"{value:03d}" for value in spectrum(cells))
    lines = []
    for second, status, temperature, particles in rows:
        moment = pd.Timestamp("2026-10-03 22:00:00") + pd.Timedelta(seconds=second)
        lines.append(
            f"{moment:%Y%m%d%H%M%S};APU07,{status},{temperature},{particles:05d},0002.500,30.00,"
            f"15000,61,61,{values},"
        )
    return lines


def test_telegrams_the_sensor_flags_unusable_are_left_out(tmp_path):
    # OTT status 2 (glass covered) and 3 (laser damaged): no usable measurement.
    source = tmp_path / "apu07_2026100322.csv"
    source.write_text("\n".join(_nasa_lines([
        (10, 0, "016", 6), (20, 2, "016", 60), (30, 0, "016", 6),  # minute 22:00
        (70, 3, "016", 6), (80, 2, "016", 6),                      # minute 22:01: nothing usable
        (130, 1, "016", 6),                                         # minute 22:02: dirty but usable
    ])) + "\n")
    common = dict(telegram_interval_s=10, time_binning="stamp")
    raw = gv_tools.io.read_parsivel_raw([source], include_header=True, **common)
    parms = raw.parameters
    assert parms.loc["2026-10-03 22:00", "Telegrams"] == 2
    assert parms.loc["2026-10-03 22:00", "Sample_Seconds"] == 20
    assert parms.loc["2026-10-03 22:01", "Telegrams"] == 0
    assert np.isnan(parms.loc["2026-10-03 22:01", "Rain"])  # missing, not dry
    assert parms.loc["2026-10-03 22:02", "Telegrams"] == 1
    assert parms.attrs["unusable_status_telegrams"] == 3
    assert parms.attrs["telegrams"] == int(parms["Telegrams"].sum()) == 3
    # the header products use the same telegrams; the status still shows the fault
    assert parms.loc["2026-10-03 22:00", "Header Particle Count"] == 12
    assert parms.loc["2026-10-03 22:00", "Header Sensor Status"] == 2
    assert parms.loc["2026-10-03 22:01", "Header Sensor Status"] == 3
    assert parms.loc["2026-10-03 22:02", "Header Sensor Status"] == 1
    assert np.isnan(parms.loc["2026-10-03 22:01", "Header Particle Count"])
    assert parms.loc["2026-10-03 22:01", "Header Precipitation ID"] == -1
    assert raw.headers.shape[0] == 6  # every packet is still listed
    # the same telegrams are left out without header products
    plain = gv_tools.io.read_parsivel_raw([source], **common).parameters
    pd.testing.assert_series_equal(plain["Telegrams"], parms["Telegrams"])
    pd.testing.assert_series_equal(plain["Rain"], parms["Rain"])
    # max_sensor_status=3 (or None) uses every telegram, as 0.70.0 did
    for every in (3, None):
        everything = gv_tools.io.read_parsivel_raw([source], max_sensor_status=every, **common).parameters
        assert int(everything["Telegrams"].sum()) == 6
        assert everything.attrs["unusable_status_telegrams"] == 0
    stricter = gv_tools.io.read_parsivel_raw([source], max_sensor_status=0, **common).parameters
    assert int(stricter["Telegrams"].sum()) == 2
    dataset = gv_tools.io.read_parsivel([source], include_header=True, **common)
    assert dataset.attrs["unusable_status_telegrams"] == 3
    assert dataset.attrs["max_sensor_status"] == 1
    assert dataset.telegram_count.sel(time="2026-10-03 22:01").item() == 0


@pytest.mark.parametrize("with_headers", [False, True])
@pytest.mark.parametrize("middle_status", [0, 3])
def test_fault_only_minutes_define_the_received_span(tmp_path, with_headers, middle_status):
    source = tmp_path / "apu07_2026100322.csv"
    source.write_text("\n".join(_nasa_lines([
        (10, 2, "016", 6), (70, middle_status, "016", 6), (130, 3, "bad", 6),
    ])) + "\n")
    dataset = gv_tools.io.read_parsivel(
        [source], include_header=with_headers, telegram_interval_s=10, time_binning="stamp",
    )
    assert dataset.indexes["time"].equals(pd.date_range("2026-10-03 22:00", periods=3, freq="min"))
    assert dataset.telegram_count.values.tolist() == [0, int(middle_status == 0), 0]
    assert np.isnan(dataset.precipitation_rate.values[[0, 2]]).all()
    assert dataset.attrs["received_minute_start"] == "2026-10-03T22:00:00"
    assert dataset.attrs["received_minute_end"] == "2026-10-03T22:02:00"
    if with_headers:
        assert dataset.header_sensor_status.values.tolist() == [2, middle_status, 3]
        assert dataset.packet_sensor_status.values.tolist() == [2, middle_status]


def test_legacy_three_field_nasa_telegram_status(tmp_path):
    source = tmp_path / "apu07_2026100322.csv"
    lines = [
        ",".join(line.split(",")[:3] + line.split(",")[9:])
        for line in _nasa_lines([(10, 2, "016", 6), (70, 0, "016", 6)])
    ]
    source.write_text("\n".join(lines) + "\n")
    dataset = gv_tools.io.read_parsivel(
        [source], spectrum_offset=3, telegram_interval_s=10, time_binning="stamp",
    )
    assert dataset.telegram_count.values.tolist() == [0, 1]
    assert dataset.attrs["unusable_status_telegrams"] == 1


@pytest.mark.parametrize("value", [-1, 4, 1.5, True, "1"])
def test_max_sensor_status_must_be_a_status(tmp_path, value):
    with pytest.raises(ValueError, match="max_sensor_status"):
        P.run(tmp_path, max_sensor_status=value)


def test_header_products_need_the_nasa_layout(tmp_path):
    with pytest.raises(ValueError, match="spectrum_offset=9"):
        P.run(tmp_path, include_header=True, spectrum_offset=10)


def test_a_header_that_does_not_decode_keeps_its_spectrum(tmp_path):
    source = tmp_path / "apu07_2026100322.csv"
    source.write_text("\n".join(_nasa_lines([
        (10, 0, "016", 6), (20, 0, "2x1", 6), (30, 0, "250", 6), (70, 0, "018", 6),
    ])) + "\n")
    common = dict(telegram_interval_s=10, time_binning="stamp")
    with_headers = gv_tools.io.read_parsivel_raw([source], include_header=True, **common)
    without = gv_tools.io.read_parsivel_raw([source], **common)
    # asking for header products does not change the drop counts
    for column in ("Telegrams", "Total Drops", "Rain", "Sample_Seconds"):
        pd.testing.assert_series_equal(with_headers.parameters[column], without.parameters[column])
    assert int(with_headers.parameters["Telegrams"].sum()) == 4
    assert with_headers.parameters.attrs["invalid_header_telegrams"] == 2
    assert with_headers.headers.shape[0] == 2  # only the headers that decoded
    first = with_headers.parameters.loc["2026-10-03 22:00"]
    assert first["Header Sensor Temperature"] == 16
    assert first["Header Particle Count"] == 6
    dataset = gv_tools.io.read_parsivel([source], include_header=True, **common)
    assert dataset.attrs["invalid_header_telegrams"] == 2
    assert dataset.sizes["packet_time"] == 2


def test_an_intact_copy_supplies_a_header_or_status_the_first_copy_lacked(tmp_path):
    # The daily file is read before the packet file holding the same telegrams.
    intact = _nasa_lines([(10 * k, 0, "016", 6) for k in range(30)])
    damaged = [text.replace(",15000,", ",,") if k % 3 == 0 else text for k, text in enumerate(intact)]
    daily = tmp_path / "apu07_20261003_daily.csv"
    packets = tmp_path / "apu07_2026100322.csv"
    daily.write_text("\n".join(damaged) + "\n")
    packets.write_text("\n".join(intact) + "\n")
    raw = gv_tools.io.read_parsivel_raw(
        [daily, packets], include_header=True, telegram_interval_s=10, time_binning="stamp"
    )
    assert raw.headers.shape[0] == 30
    assert raw.parameters.attrs["invalid_header_telegrams"] == 0
    assert raw.parameters.attrs["duplicate_telegrams"] == 30
    assert set(raw.parameters.attrs["source_files"].split(", ")) == {daily.name, packets.name}
    # the copy read first has no readable status; the intact copy says 2 (unusable)
    covered = _nasa_lines([(10 * k, 2, "016", 6) for k in range(30)])
    daily.write_text("\n".join(text.replace(";APU07,2,", ";APU07,,") for text in covered) + "\n")
    packets.write_text("\n".join(covered) + "\n")
    parms = P.run([daily, packets], telegram_interval_s=10)["2026-10-03"][0]
    assert int(parms["Telegrams"].sum()) == 0
    assert parms.attrs["unusable_status_telegrams"] == 30
    assert set(parms.attrs["source_files"].split(", ")) == {daily.name, packets.name}


@pytest.mark.parametrize("statuses", [(2, 0), (0, 2)])
@pytest.mark.parametrize("stamp_difference", [0, 2])
def test_duplicate_status_matches_filter_even_when_a_copy_has_a_bad_header(tmp_path, statuses, stamp_difference):
    daily = tmp_path / "apu07_20261003_daily.csv"
    packets = tmp_path / "apu07_2026100322.csv"
    daily.write_text(_nasa_lines([(10, statuses[0], "bad", 6)])[0] + "\n")
    packets.write_text(_nasa_lines([(10 + stamp_difference, statuses[1], "016", 6)])[0] + "\n")
    options = dict(telegram_interval_s=10, time_binning="stamp")

    dataset = gv_tools.io.read_parsivel([daily, packets], include_header=True, **options)
    plain = gv_tools.io.read_parsivel([daily, packets], **options)
    assert dataset.telegram_count.item() == plain.telegram_count.item() == 0
    assert dataset.header_sensor_status.item() == dataset.packet_sensor_status.item() == 2
    assert dataset.attrs["conflicting_sensor_status_telegrams"] == plain.attrs["conflicting_sensor_status_telegrams"] == 1
    assert set(dataset.attrs["source_files"].split(", ")) == {daily.name, packets.name}


def test_invalid_numeric_visibility_preserves_the_rest_of_the_ingest_header(tmp_path):
    source = tmp_path / "PIERS0045_Parsivel_20261003_daily.csv"
    lines = [line.replace("APU07", "PIERS0045") for line in _nasa_lines([
        (10, 0, "016", 6), (20, 0, "017", 6), (70, 0, "019", 6),
    ])]
    lines[0] = lines[0].replace(",15000,", ",22455,")
    lines[2] = lines[2].replace(",15000,", ",22456,")
    source.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="visibility"):
        P.parse_nasa_apu_header(lines[0].partition(";")[2])
    dataset = gv_tools.io.read_parsivel(
        [source], include_header=True, telegram_interval_s=10, time_binning="stamp",
    )
    assert dataset.sizes["packet_time"] == 3
    assert dataset.header_precipitation_id.values.tolist() == [20, 20]
    np.testing.assert_allclose(dataset.packet_visibility.values, [np.nan, 15000, np.nan])
    np.testing.assert_allclose(dataset.header_visibility.values, [15000, np.nan])
    assert dataset.attrs["invalid_visibility_telegrams"] == 2
    assert dataset.attrs["invalid_header_telegrams"] == 0


def test_precipitation_id_stays_int16_across_a_day_without_data(tmp_path):
    values = ",".join(["000"] * 1024)
    files = []
    for day in (3, 5):  # nothing on 4 October
        source = tmp_path / f"apu07_202610{day:02d}22.csv"
        source.write_text(f"202610{day:02d}220010;APU07,0,016,00000,0000.000,-9.99,20000,00,00,{values},\n")
        files.append(source)
    dataset = gv_tools.io.read_parsivel(
        files, include_header=True, telegram_interval_s=10, time_binning="stamp"
    )
    ids = dataset.header_precipitation_id
    assert ids.dtype == np.dtype("int16")
    assert ids.sel(time="2026-10-04 12:00").item() == -1
    assert set(np.unique(ids.values).tolist()) == {-1, 10}
    assert ids.attrs["missing_value"] == -1
    assert dataset.telegram_count.dtype == np.dtype("int32")


def test_vectorized_minute_types_match_the_reference_classifier():
    rng = np.random.default_rng(7)
    codes = sorted(set(range(100)))
    minute = np.sort(rng.integers(0, 1440, 3000))
    bounds = np.r_[np.flatnonzero(np.r_[True, minute[1:] != minute[:-1]]), minute.size]
    headers = [
        P.NASAApuTelegramHeader("APU07", 0, 10, int(rng.integers(0, 30)), 1.0, 10.0, 1000,
                                int(rng.choice(codes)), int(rng.choice(codes)))
        for _ in range(minute.size)
    ]
    frame = P.minute_header_dataframe(minute, bounds, headers, np.full(minute.size, 10.0))
    for begin, end in zip(bounds[:-1], bounds[1:]):
        group = headers[begin:end]
        expected = P.combined_synop_precipitation_type(
            [item.synop_wawa_4680 for item in group], [item.synop_ww_4677 for item in group]
        )
        assert frame["Header Precipitation Type"].iloc[minute[begin]] == expected
        assert frame["Header Precipitation ID"].iloc[minute[begin]] == P.PRECIPITATION_TYPE_IDS[expected]


def _header_minute(tmp_path, rows, **options):
    """One-minute header columns for rows of (second, particles, dBZ text, wawa, ww)."""
    values = ",".join(["000"] * 1024)
    source = tmp_path / "apu07_2026100322.csv"
    source.write_text("\n".join(
        f"{pd.Timestamp('2026-10-03 22:00:00') + pd.Timedelta(seconds=second):%Y%m%d%H%M%S};"
        f"APU07,0,016,{particles:05d},0000.000,{dbz},20000,{wawa:02d},{ww:02d},{values},"
        for second, particles, dbz, wawa, ww in rows
    ) + "\n")
    raw = gv_tools.io.read_parsivel_raw(
        [source], include_header=True, telegram_interval_s=10, time_binning="stamp", **options
    )
    return raw.parameters


def test_packets_without_echo_count_as_zero_reflectivity(tmp_path):
    # One 10 s packet at 5 dBZ and five without echo: the minute's mean Z is 10**0.5 / 6.
    parms = _header_minute(tmp_path, [(0, 1, "05.00", 61, 61)] + [
        (second, 0, "-9.99", 0, 0) for second in range(10, 60, 10)
    ] + [(60 + second, 0, "-9.999", 0, 0) for second in range(0, 60, 10)])
    assert parms.loc["2026-10-03 22:00", "Header Radar Reflectivity"] == pytest.approx(
        10 * math.log10(10 ** 0.5 / 6)
    )
    # no echo in the whole minute: the instrument's -9.99, exactly (32-bit -9.999 accepted)
    assert parms.loc["2026-10-03 22:01", "Header Radar Reflectivity"] == -9.99
    assert parms.attrs["invalid_header_telegrams"] == 0


@pytest.mark.parametrize("echo", ["-9.995", "-9.990"])
def test_weak_32_bit_echo_is_distinct_from_the_two_sentinels(tmp_path, echo):
    parms = _header_minute(tmp_path, [(0, 1, echo, 61, 61), (10, 0, "-9.99", 0, 0), (20, 0, "-9.999", 0, 0)])
    assert parms.loc["2026-10-03 22:00", "Header Radar Reflectivity"] == pytest.approx(float(echo) - 10 * math.log10(3))


def test_unknown_rule_compares_the_raw_sum_even_in_a_partial_minute(tmp_path):
    # Stamp jitter leaves seven packets in one minute and five in the next.
    seconds = [0, 9, 18, 27, 36, 45, 54, 65, 76, 87, 98, 109]
    parms = _header_minute(
        tmp_path, [(second, 2, "-9.99", 0, 0) for second in seconds], synop_unknown_drop_threshold=11,
    )
    minutes = parms.loc["2026-10-03 22:00":"2026-10-03 22:01"]
    assert minutes["Telegrams"].tolist() == [7, 5]
    assert minutes["Header Particle Count"].tolist() == [14, 10]
    assert minutes["Header Precipitation Type"].tolist() == ["Unknown", "No Precip"]


def test_header_station_is_checked_against_the_instrument(tmp_path, caplog):
    values = ",".join(["000"] * 1024)
    source = tmp_path / "PIERS0042_Parsivel_20250104_daily.csv"
    source.write_text(
        f"20250104000005;PIERS0034,0,019,00000,0000.000,-9.99,20000,00,00,{values},\n"
    )
    with caplog.at_level("WARNING", logger="gv_tools._parsivel"):
        dataset = gv_tools.io.read_parsivel([source], include_header=True, telegram_interval_s=10)
    assert "names station PIERS0034" in caplog.text and "PIERS0042" in caplog.text
    assert dataset.packet_station_id.values.tolist() == ["PIERS0034"]
    caplog.clear()
    stray = tmp_path / "other" / "PIERS0034_Parsivel_20250104_daily.csv"
    stray.parent.mkdir()
    stray.write_text(
        f"20250104000005;PIERS0034,0,019,00000,0000.000,-9.99,20000,00,00,{values},\n"
        f"20250104000015;PIERS0043,0,019,00000,0000.000,-9.99,20000,00,00,{values},\n"
    )
    with pytest.raises(ValueError, match=r"same in every packet.*PIERS0034_Parsivel_20250104_daily.csv") as caught:
        gv_tools.io.read_parsivel([stray], include_header=True, telegram_interval_s=10)
    # both packets are located, so the stray one can be found whichever comes first
    assert "00:00:05" in str(caught.value) and "00:00:15" in str(caught.value)
    assert "named for PIERS0034" in str(caught.value)
    with caplog.at_level("WARNING", logger="gv_tools._parsivel"):
        P.run(stray.parent, "PIERS0043", max_sensor_status=1)  # no header products: no check
    assert "names station" not in caplog.text


def test_rejections_in_files_that_add_no_day_are_reported(tmp_path, caplog):
    good = tmp_path / "apu04_20260810.csv"
    good.write_text("\n".join(_apu_day(datetime(2026, 8, 10))) + "\n")
    broken = tmp_path / "apu04_20260812.csv"
    bad = ",".join(["001"] * 1023 + ["x1"])  # every count line is damaged
    broken.write_text("\n".join(f"202608120{hour}0000;{HEADER},{bad}," for hour in range(3)) + "\n")
    with caplog.at_level("WARNING", logger="gv_tools._parsivel"):
        days = P.run(tmp_path)
    assert sorted(days) == ["2026-08-10"]
    assert "apu04_20260812.csv=3" in caplog.text


def _reference_minute_headers(minute, bounds, headers, intervals, threshold, usable):
    """Per-minute loop with the documented rules, to check the vectorized table."""
    rows = {}
    for begin, end in zip(bounds[:-1], bounds[1:]):
        decoded = [position for position in range(begin, end) if headers[position] is not None]
        if not decoded:
            continue
        used = [position for position in decoded if usable[position]]
        row = {"Header Station ID": headers[decoded[0]].station_id,
               "Header Sensor Status": max(headers[position].sensor_status for position in decoded)}
        if used:
            group = [headers[position] for position in used]
            weights = np.asarray([intervals[position] for position in used])
            linear = [0.0 if item.radar_reflectivity_dbz in (-9.99, -9.999) else 10 ** (item.radar_reflectivity_dbz / 10)
                      for item in group]
            mean_z = float(np.average(linear, weights=weights))
            count = sum(item.particle_count for item in group)
            kind = P.combined_synop_precipitation_type(
                [item.synop_wawa_4680 for item in group], [item.synop_ww_4677 for item in group]
            )
            if kind == "No Precip" and threshold is not None and count > threshold:
                kind = "Unknown"
            row.update({
                "Header Sensor Temperature": np.mean([item.sensor_temperature_c for item in group]),
                "Header Particle Count": count,
                "Header Precipitation Rate": np.average([item.rain_intensity_mm_h for item in group], weights=weights),
                "Header Radar Reflectivity": 10 * math.log10(mean_z) if mean_z > 0 else -9.99,
                "Header Visibility": np.mean([item.visibility_m for item in group]),
                "Header Precipitation Type": kind,
                "Header Precipitation ID": P.PRECIPITATION_TYPE_IDS[kind],
            })
        rows[int(minute[begin])] = row
    return rows


@pytest.mark.parametrize("seed", range(6))
def test_minute_header_table_matches_a_per_minute_reference(seed):
    rng = np.random.default_rng(seed)
    size = int(rng.integers(50, 600))
    minute = np.sort(rng.integers(0, 1440, size))
    bounds = np.r_[np.flatnonzero(np.r_[True, minute[1:] != minute[:-1]]), size]
    codes = [0, 0, 0, 51, 53, 58, 61, 62, 63, 67, 68, 71, 73, 77, 87, 88, 89, 90, 45, 64]
    headers = [
        None if rng.random() < 0.1 else P.NASAApuTelegramHeader(
            "APU07", int(rng.integers(0, 4)), int(rng.integers(-30, 40)), int(rng.integers(0, 40)),
            float(rng.choice([0.0, 0.5, 3.2])), float(rng.choice([-9.99, -9.999, -3.0, 12.5, 41.0])),
            int(rng.integers(0, 20001)), int(rng.choice(codes)), int(rng.choice(codes)),
        )
        for _ in range(size)
    ]
    intervals = rng.choice([10.0, 10.0, 20.0, 60.0], size)
    usable = rng.random(size) < 0.8
    threshold = None if seed % 2 else 12
    frame = P.minute_header_dataframe(
        minute, bounds, headers, intervals, unknown_drop_threshold=threshold, usable=usable
    )
    expected = _reference_minute_headers(minute, bounds, headers, intervals, threshold, usable)
    assert frame["Header Precipitation ID"].dtype == np.dtype("int16")
    for row in range(1440):
        got = frame.iloc[row]
        if row not in expected:
            assert got["Header Station ID"] == "" and got["Header Precipitation ID"] == -1
            assert np.isnan(got["Header Sensor Status"])
            continue
        for column, value in expected[row].items():
            if isinstance(value, str):
                assert got[column] == value, (row, column)
            else:
                assert got[column] == pytest.approx(value, rel=1e-12, abs=1e-12), (row, column)
        if "Header Precipitation Type" not in expected[row]:  # decoded, but nothing usable
            assert got["Header Precipitation Type"] == "" and got["Header Precipitation ID"] == -1
            assert np.isnan(got["Header Particle Count"])


def test_undated_names_are_released_day_by_day(tmp_path, monkeypatch):
    for day in range(1, 8):
        (tmp_path / f"apu04_2026-08-{day:02d}.csv").write_text("\n".join(_apu_day(datetime(2026, 8, day))) + "\n")
    held = []
    original = P._Assembler.read

    def spy(self, source, cap=None):
        yield from original(self, source, cap)
        held.append(len({key // 86400 for key in self.spectra}))

    monkeypatch.setattr(P._Assembler, "read", spy)
    assert len(list(P.iter_days(tmp_path))) >= 7
    assert max(held) <= 2


def test_one_long_ordered_file_is_released_while_it_is_read(tmp_path, monkeypatch):
    lines = []
    for day in range(1, 8):
        lines += _apu_day(datetime(2026, 8, day))
    single = tmp_path / "apu04_august.csv"
    single.write_text("\n".join(lines) + "\n")
    held = []
    original = P._Assembler._add

    def spy(self, epoch, counts, label_id, **options):
        added = original(self, epoch, counts, label_id, **options)
        held.append(len({key // 86400 for key in self.spectra}))
        return added

    monkeypatch.setattr(P._Assembler, "_add", spy)
    days = dict(P.iter_days(single))
    assert sorted(days) == [f"2026-08-{day:02d}" for day in range(1, 8)]
    assert max(held) <= 2  # never more than the day being read and the one before
    monkeypatch.undo()
    # identical products to reading the same telegrams in shuffled order (no early release)
    shuffled = tmp_path / "shuffled" / "apu04_august.csv"
    shuffled.parent.mkdir()
    shuffled.write_text("\n".join(lines[1::2] + lines[0::2]) + "\n")
    again = dict(P.iter_days(shuffled))
    for label, (parms, psd, moments) in days.items():
        pd.testing.assert_frame_equal(parms, again[label][0])
        pd.testing.assert_frame_equal(psd, again[label][1])


def test_impossible_stamp_does_not_stop_early_release(tmp_path, monkeypatch):
    lines = ["20261310120000;" + telegram(datetime(2026, 8, 1), RAIN).split(";", 1)[1]]  # month 13
    lines.append(telegram(datetime(1999, 12, 31, 23, 59, 59), RAIN))  # clock not set
    for day in range(1, 6):
        lines += _apu_day(datetime(2026, 8, day))
    (tmp_path / "apu04_august.csv").write_text("\n".join(lines) + "\n")
    held = []
    original = P._Assembler._add

    def spy(self, epoch, counts, label_id, **options):
        added = original(self, epoch, counts, label_id, **options)
        held.append(len({key // 86400 for key in self.spectra}))
        return added

    monkeypatch.setattr(P._Assembler, "_add", spy)
    days = dict(P.iter_days(tmp_path))
    assert len(days) == 5 and max(held) <= 2
    assert days["2026-08-01"][0].attrs["rejected_lines"] == 2


def test_impossible_future_stamp_does_not_close_a_file_early(tmp_path):
    lines = _apu_day(datetime(2026, 8, 1))
    lines.append(telegram(datetime(2099, 1, 1), RAIN))  # logger clock jumped
    lines += _apu_day(datetime(2026, 8, 2)) + _apu_day(datetime(2026, 8, 3))
    (tmp_path / "apu04_august.csv").write_text("\n".join(lines) + "\n")
    days = dict(P.iter_days(tmp_path, start_date="2026-08-01", end_date="2026-08-03"))
    assert {label: frames[0].attrs["telegrams"] for label, frames in days.items()} == {
        "2026-08-01": 1440, "2026-08-02": 1440, "2026-08-03": 1440,
    }


def test_date_window_skips_other_days_without_changing_the_window(tmp_path):
    lines = []
    for day in range(1, 5):
        lines += _apu_day(datetime(2026, 8, day))
    lines.insert(30, "20260801003000;not,a,telegram")  # outside the window: not decoded
    reference = tmp_path / "reference" / "apu04_august.csv"
    reference.parent.mkdir()
    reference.write_text("\n".join(lines) + "\n")
    full = dict(P.iter_days(reference))
    reversed_copy = tmp_path / "reversed" / "apu04_august.csv"
    reversed_copy.parent.mkdir()
    reversed_copy.write_text("\n".join(lines[::-1]) + "\n")
    for path in (reference, reversed_copy):
        window = dict(P.iter_days(path, start_date="2026-08-02", end_date="2026-08-03"))
        assert sorted(window) == ["2026-08-02", "2026-08-03"]
        for label, frames in window.items():
            for mine, expected in zip(frames, full[label]):
                pd.testing.assert_frame_equal(mine, expected)
            assert frames[0].attrs["rejected_lines"] == 0


def test_overlapping_ordered_files_hold_days_the_next_file_can_still_add_to(tmp_path):
    every = []
    for day in range(1, 5):
        every += _apu_day(datetime(2026, 8, day))
    split_a, split_b = 1440 + 720, 1440 + 600  # overlap on 2 Aug, 10:00-12:00
    (tmp_path / "pair").mkdir()
    (tmp_path / "pair" / "apu04_a.csv").write_text("\n".join(every[:split_a]) + "\n")
    (tmp_path / "pair" / "apu04_b.csv").write_text("\n".join(every[split_b:]) + "\n")
    (tmp_path / "one").mkdir()
    (tmp_path / "one" / "apu04_all.csv").write_text("\n".join(every) + "\n")
    expected = dict(P.iter_days(tmp_path / "one"))
    produced = dict(P.iter_days(tmp_path / "pair"))
    assert sorted(produced) == sorted(expected) == [f"2026-08-0{day}" for day in range(1, 5)]
    for label, frames in produced.items():
        for mine, reference in zip(frames, expected[label]):
            pd.testing.assert_frame_equal(mine, reference)
    assert produced["2026-08-02"][0].attrs["duplicate_telegrams"] == 120
    assert produced["2026-08-02"][0].attrs["telegrams"] == 1440


def _guard_release(monkeypatch, limit=500):
    """Fail instead of looping forever if day release stops making progress."""
    calls = {"n": 0}
    original = P._Assembler._release_day

    def guarded(self, day):
        calls["n"] += 1
        assert calls["n"] < limit, f"release loop did not finish (at {P._day_label(day)})"
        return original(self, day)

    monkeypatch.setattr(P._Assembler, "_release_day", guarded)


def test_files_inside_an_earlier_files_gap_do_not_stall_the_release(tmp_path, monkeypatch):
    _guard_release(monkeypatch)
    month = [line for day in (1, 2, 3, 15, 16) for line in _apu_day(datetime(2026, 8, day))]
    write_zip(tmp_path / "apu04_202608.zip", "apu04_202608.csv", month)
    for day in (5, 6):  # recovered later, inside the archive's outage
        (tmp_path / f"apu04_recovered_{day:02d}.csv").write_text("\n".join(_apu_day(datetime(2026, 8, day))) + "\n")
    days = {label: frames[0].attrs["telegrams"] for label, frames in P.iter_days(tmp_path)}
    assert days == {f"2026-08-{day:02d}": 1440 for day in (1, 2, 3, 5, 6, 15, 16)}


def test_mis_stamped_telegram_and_missing_day_do_not_stall_the_release(tmp_path, monkeypatch):
    _guard_release(monkeypatch)
    (tmp_path / "a.csv").write_text(
        "\n".join(_apu_day(datetime(2026, 8, 1)) + [telegram(datetime(2026, 8, 20, 12), RAIN)]) + "\n"
    )
    (tmp_path / "b.csv").write_text("\n".join(_apu_day(datetime(2026, 8, 3))) + "\n")
    days = {label: frames[0].attrs["telegrams"] for label, frames in P.iter_days(tmp_path)}
    assert days == {"2026-08-01": 1440, "2026-08-03": 1440, "2026-08-20": 1}


def test_clock_reset_stamps_are_rejected_not_turned_into_days(tmp_path, monkeypatch):
    _guard_release(monkeypatch)
    for day in (8, 9):
        (tmp_path / f"apu04_202608{day:02d}_daily.csv").write_text(
            "\n".join(_apu_day(datetime(2026, 8, day))) + "\n")
    reset = [telegram(datetime(2000, 1, 1, 0, 5, 12), RAIN), telegram(datetime(2099, 1, 1), RAIN)]
    (tmp_path / "apu04_20260810_daily.csv").write_text(
        "\n".join(reset + _apu_day(datetime(2026, 8, 10))) + "\n")
    days = dict(P.iter_days(tmp_path))
    assert {label: frames[0].attrs["telegrams"] for label, frames in days.items()} == {
        "2026-08-08": 1440, "2026-08-09": 1440, "2026-08-10": 1440,
    }
    assert days["2026-08-10"][0].attrs["rejected_lines_by_file"] == "apu04_20260810_daily.csv=2"
    assert [str(day.date()) for day in P.discover_input_dates(tmp_path)] == ["2026-08-08", "2026-08-09", "2026-08-10"]


def test_discovered_dates_are_the_days_with_telegrams(tmp_path):
    lines = _apu_day(datetime(2026, 8, 1)) + _apu_day(datetime(2026, 8, 20))
    (tmp_path / "apu04_august.csv").write_text("\n".join(lines) + "\n")
    assert [str(day.date()) for day in P.discover_input_dates(tmp_path)] == ["2026-08-01", "2026-08-20"]


def test_telegram_left_for_the_next_day_keeps_its_interval(tmp_path, caplog):
    # 10 s until 23:00, one telegram at 00:00:25, then 60 s from 01:00: with
    # its later neighbours its interval would come out as 60 s and move it
    # back into the finished day
    day9, day10 = datetime(2026, 8, 9), datetime(2026, 8, 10)
    lines = _apu_day(day9, interval=10, offset=5, end=day9 + timedelta(hours=23))
    lines.append(telegram(day10 + timedelta(seconds=25), RAIN))
    lines += _apu_day(day10, interval=60, offset=3600)
    (tmp_path / "a.csv").write_text("\n".join(lines) + "\n")
    with caplog.at_level("WARNING", logger="gv_tools"):
        days = dict(P.iter_days(tmp_path))
    assert sum(frames[0].attrs["telegrams"] for frames in days.values()) == len(lines)
    assert not [record for record in caplog.records if "after their day" in record.getMessage()]


def test_telegram_logged_twice_a_second_apart_counts_once(tmp_path):
    day = datetime(2026, 8, 10)
    lines = []
    for moment in (day + timedelta(seconds=5 + 10 * k) for k in range(8640)):
        lines += [telegram(moment, RAIN), telegram(moment + timedelta(seconds=1), RAIN)]
    (tmp_path / "a.csv").write_text("\n".join(lines) + "\n")
    parms = P.run(tmp_path)["2026-08-10"][0]
    assert parms.attrs["telegram_interval_s"] == 10
    assert parms.attrs["duplicate_telegrams"] == 8640
    assert parms.loc["2026-08-10 12:00", "Telegrams"] == 6
    assert parms.loc["2026-08-10 12:00", "Sample_Seconds"] == 60


def test_late_stamp_next_to_the_following_telegram_is_not_a_repeat(tmp_path):
    # dry 10 s data where one telegram was stamped 9 s late, 1 s before the next
    day = datetime(2026, 8, 10)
    stamps = [day + timedelta(seconds=5 + 10 * k) for k in range(8640)]
    stamps[3000] += timedelta(seconds=9)
    (tmp_path / "a.csv").write_text("\n".join(telegram(moment) for moment in stamps) + "\n")
    parms = P.run(tmp_path)["2026-08-10"][0]
    assert parms.attrs["telegrams"] == 8640
    assert parms.attrs["duplicate_telegrams"] == 0


def test_file_whose_telegrams_are_all_rejected_is_in_the_provenance(tmp_path):
    day = datetime(2026, 8, 10)
    good = _apu_day(day, interval=10, offset=5)
    shifted = [line.replace(HEADER + ",", HEADER.split(",", 1)[1] + ",", 1) for line in good]  # 8-field header
    (tmp_path / "PIERS0042_Parsivel_20260810_daily.csv").write_text("\n".join(good[:4320]) + "\n")
    (tmp_path / "PIERS0042_Parsivel_20260810_b.csv").write_text("\n".join(shifted[4320:]) + "\n")
    dataset = gv_tools.io.read_parsivel([tmp_path])
    assert dataset.attrs["rejected_lines"] == 4320
    assert dataset.attrs["rejected_lines_by_file"] == "PIERS0042_Parsivel_20260810_b.csv=4320"


def test_stamp_scan_matches_the_decoder_across_chunk_edges():
    stamps = [b"20260810120000", b"20260810120100"]
    for cut in range(0, 40):
        text = b"x" * cut + b"\n" + stamps[0] + b";1,2\n" + b"123" + stamps[1] + b";9\n" + stamps[1] + b";3"
        whole = P._stamps_before_semicolons(text)
        # feed it in pieces the way _scan does
        pieces, tail = [], b""
        for begin in range(0, len(text), 7):
            data = tail + text[begin:begin + 7]
            pieces += P._stamps_before_semicolons(data, len(tail))
            tail = data[-15:]
        assert whole == pieces == [stamps[0], stamps[1]]
    # non-ASCII digits are never a time stamp (and never crash the decoder)
    assert P.parse_telegram_line("2026081012\u00b2000;" + ",".join(["0"] * 1033)) == ([], 1)


@pytest.mark.parametrize("cadence", [10, 30, 60])
def test_interval_tolerates_late_stamps_and_loss(cadence):
    # logger stamps 0-3 s late (whole seconds) and 30 % of the telegrams lost
    rng = np.random.default_rng(cadence)
    times = cadence * np.arange(1, 6001) + np.floor(rng.uniform(0, 4, 6000))
    times = times[rng.random(times.size) > 0.3]
    intervals, source = P.telegram_intervals(times)
    assert np.all(intervals == cadence)
    assert set(source) <= {"local", "neighbour", "sequence"}


def test_rejected_lines_are_counted_once_per_file(tmp_path):
    lines = []
    for day in (10, 11, 12):
        lines += _apu_day(datetime(2026, 8, day))
    lines.insert(5, "garbage line;with;semicolons")
    lines.insert(50, "20260810120000;bad")
    source = tmp_path / "apu04_20260810_3day.csv"
    source.write_text("\n".join(lines) + "\n")
    dataset = gv_tools.io.read_parsivel([source])
    assert dataset.attrs["rejected_lines"] == 2
    assert dataset.attrs["telegrams"] == 4320


def test_raw_field_order_maps_to_diameter_and_velocity(tmp_path):
    # OTT field 93 lists the 32 diameters of velocity class 1 first, so value
    # index v * 32 + d is diameter class d at velocity class v.
    source = tmp_path / "apu04_20260810_daily.csv"
    moments = [datetime(2026, 8, 10, 12, 0, 30) + timedelta(minutes=i) for i in range(3)]
    source.write_text("\n".join(telegram(moment, {(12, 21): 7}) for moment in moments) + "\n")
    parms, psd, _ = P.run(source, full_day=False)["2026-08-10"]
    classes = P.get_parsivel_classes()
    assert np.flatnonzero(psd.iloc[0].to_numpy()) .tolist() == [12]
    assert parms["V"].iloc[0] == pytest.approx(classes.velocity[21])
    assert parms["Dmax"].iloc[0] == pytest.approx(classes.diameter[12])
