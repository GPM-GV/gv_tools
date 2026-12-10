"""Generate deterministic, synthetic inputs for the GV Tools notebooks."""

from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def write_parsivel(directory, *, station="APU07", packet_files=False):
    """Create six minutes with six packets each, exercising all header IDs."""
    start = datetime(2025, 1, 4, 0, 0, 5)
    categories = [(0, 0, 0), (3, 61, 61), (3, 67, 68), (3, 71, 73), (3, 89, 90), (12, 0, 0)]
    rows = {}
    for minute, (count, wawa, ww) in enumerate(categories):
        counts = ["000"] * 1024
        counts[21 * 32 + 12] = f"{count:03d}"
        rate, dbz = (0.6, 21.0) if count and wawa else (0.0, -9.99)
        for second in range(0, 60, 10):
            stamp = f"{start + timedelta(minutes=minute, seconds=second):%Y%m%d%H%M%S}"
            header = f"{station},0,019,{count:05d},{rate:08.3f},{dbz:.2f},20000,{wawa:02d},{ww:02d}"
            rows[stamp] = f"{stamp};{header}," + ",".join(counts) + ",\n"
    if packet_files:
        files = []
        for stamp, row in rows.items():
            path = directory / f"{station}_Parsivel_{stamp}.csv"
            path.write_text(row, encoding="ascii")
            files.append(path)
        return files
    if station.startswith("PIERS"):
        stem = f"{station}_Parsivel_{start:%Y%m%d}_daily"
    else:
        stem = f"{station.lower()}_{start:%Y%m%d%H}"
    path = directory / f"{stem}.zip"
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr(f"{stem}.csv", "".join(rows.values()))
    return [path]


def write_mrr(directory):
    """Create two short moments-based MRRPro NetCDF inputs."""
    import numpy as np
    import xarray as xr

    height = np.arange(100, 2100, 100, dtype=float)
    fields = {
        "signal_to_noise_ratio": (12.0, "dB"),
        "reflectivity_factor": (30.0, "dBZ"),
        "radial_velocity": (5.0, "m s-1"),
        "spectrum_width": (2.0, "m s-1"),
        "spectrum_skewness": (0.8, "1"),
        "spectrum_kurtosis": (3.0, "1"),
    }
    for hour in range(2):
        start = np.datetime64(f"2025-01-04T{hour:02d}:00:00")
        times = start + np.arange(12) * np.timedelta64(5, "m")
        variation = np.sin(np.arange(12)[:, None] / 5) * np.exp(-height[None, :] / 3000)
        dataset = xr.Dataset(
            {
                "base_time": ("single_value", [start]),
                "seconds_since_epoch": ("time", times),
                "lowest_clutter_free_gate": ("single_value", [1]),
                "noise_power_profile": ("range", np.ones(height.size)),
                "latitude": ("single_value", [36.0]),
                "longitude": ("single_value", [-80.0]),
                "altitude": ("single_value", [10.0]),
                **{
                    name: (("time", "range"), amplitude * variation, {"units": units})
                    for name, (amplitude, units) in fields.items()
                },
            },
            coords={"time": times, "range": ("range", height, {"units": "m"})},
            attrs={"source": "METEK MRRPro Data", "comment": "Synthetic demonstration only"},
        )
        dataset.to_netcdf(directory / f"synthetic_mom_{hour:02d}.nc", engine="scipy")
    return directory


def write_mrr2(directory):
    """Write a small synthetic processed MRR2 product on a fixed height grid."""
    import numpy as np
    import xarray as xr

    dims = ("time", "MRR rangegate")
    heights = np.arange(100, 1100, 100)
    minutes = np.arange(12)
    profile = np.exp(-((minutes[:, None] - 6) / 4) ** 2 - heights / 1800)
    fields = {
        "MRR_H": (dims, np.broadcast_to(heights, profile.shape), {"units": "m"}),
        "MRR_Capital_Z": (dims, 12 + 20 * profile, {"units": "dBZ"}),
        "MRR_Small_z": (dims, 12 + 18 * profile, {"units": "dBZ"}),
        "MRR_RR": (dims, 8 * profile, {"units": "mm/h"}),
        "MRR_W": (dims, 2 + 3 * profile, {"units": "m/s"}),
        "MRR_LWC": (dims, 0.3 * profile, {"units": "g/m3"}),
    }
    for name in ("MRR_TF", "MRR_K", "MRR_PIA"):
        fields[name] = (dims, np.ones_like(profile))
    for name in ("MRR_F", "MRR_D", "MRR_N"):
        fields[name] = ((*dims, "MRR spectralclass"), profile[:, :, None])
    epoch = np.datetime64("2025-01-04", "s").astype(int)
    ds = xr.Dataset(fields, coords={"time": ("time", (epoch + minutes * 60).astype("int32"),
                                             {"units": "UNIX Time Stamp"})},
                    attrs={"description": "Synthetic MRR2 processed data",
                           "latitude": 36.0, "longitude": -80.0})
    path = directory / "synthetic_mrr2.nc"
    ds.to_netcdf(path, engine="scipy")
    return path


def radar_example():
    """Return ARM Py-ART's packaged NEXRAD Level-II example file."""
    from pyart.testing import NEXRAD_ARCHIVE_MSG31_FILE

    return Path(NEXRAD_ARCHIVE_MSG31_FILE).resolve()


def write_instruments(directory):
    """Create example files for the all-instrument notebook."""
    from importlib.resources import files

    from pyart.testing import CFRADIAL_RHI_FILE, NEXRAD_ARCHIVE_MSG1_FILE, SIGMET_RHI_FILE, UF_FILE

    rm_young = directory / "PIERS0042_WX_20250104_daily.csv"
    rm_young.write_text(
        "20250104060013 0 004.27 103.1 27.1 66.0 1013.7\n"
        "20250104060113 0 005.27 104.1 28.1 67.0 1013.8\n",
        encoding="ascii",
    )
    ws800 = directory / "PIERS0042_WS800_20250104_daily.csv"
    ws800.write_text(
        "Timestamp,AirTemp_Act,RelHum_Act,AbsPress_Act,WindSpd_Act,WindDir_Act,"
        "Precip_Abs,Precip_Diff,Precip_Intens,Precip_Type,GlobRad_Act\n"
        "20250104060004,25.1,87.4,1019.1,1.3,247.4,55.2,0,0,0,0\n"
        "20250104060104,25.2,86.9,1019.2,0.7,223.3,55.3,0.1,0.4,1,12\n",
        encoding="ascii",
    )
    metone = directory / "AIO_DEMO_202501.dat"
    metone.write_text(
        "01+AIntM  02+.Year  03+..Day  04+.HrMn  05+.WSpd  06+.WDir  "
        "07+DirSD  08+.Temp  09+Humid  10+.Press  15+User2\n"
        "01+0001.  02+2025.  03+0004.  04+0000.  05+001.4  06+0070.  "
        "07+023.1  08+005.6  09+071.0  10+0993.2  15+23.71\n"
        "01+0001.  02+2025.  03+0004.  04+0001.  05+002.4  06+0080.  "
        "07+024.1  08+006.6  09+072.0  10+0994.2  15+24.71\n",
        encoding="ascii",
    )
    gauge = directory / "PIERS0042_TB_20250104_daily.csv"
    gauge.write_text(
        "Station Name: PIERS0042\nLatitude/Longitude: 36.00, -80.00\n"
        "RSSI: -81\nBattery_Voltage: 12.7\n"
        + "".join(
            f"01/04/2025,06:{minute:02d}:00,TB_A_tips,{value},tips,G\n"
            for minute, value in enumerate([100, 100, 102, 105, 105])
        ),
        encoding="ascii",
    )
    dvd = directory / "V25004.drops.txt"
    dvd.write_text(
        "Synthetic 2DVD drop records\n"
        "Time and drop properties\n"
        "1 2 3.500 1.2 0.9 4.5 0.98 9500 1 2 3 4 10 20 30 40\n"
        "1 2 4.000 1.4 1.4 5.0 0.97 9400 1 2 3 4 10 20 30 40\n",
        encoding="ascii",
    )
    mrr = directory / "mrr"
    mrr.mkdir(exist_ok=True)
    return {
        "rm_young_aio": rm_young,
        "lufft_ws800": ws800,
        "metone_aio": metone,
        "gauge": gauge,
        "2dvd": dvd,
        "parsivel": write_parsivel(directory, station="PIERS0042")[0],
        "apu_parsivel": write_parsivel(directory, station="APU07")[0],
        "rm60": files("gv_tools").joinpath("data/rm60/demo.csv"),
        "mrr2": write_mrr2(directory),
        "mrr": write_mrr(mrr),
        "radar": Path(NEXRAD_ARCHIVE_MSG1_FILE),
        "sigmet": Path(SIGMET_RHI_FILE),
        "uf": Path(UF_FILE),
        "cfradial": Path(CFRADIAL_RHI_FILE),
    }
