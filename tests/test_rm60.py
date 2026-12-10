
import numpy as np
import pandas as pd
import pytest

from gv_tools import graph, io


def test_logger_merge(tmp_path):
    directory = tmp_path / "2026/12/07"
    directory.mkdir(parents=True)
    (directory / "b.csv").write_text("time,status,x\n20261207001000,PARTIAL,NaN\n20261207000000,OK,2\n")
    (directory / "a.csv").write_text("status,x,time\nNO_DATA,,20261207001000\n")
    reports = io.read_rm60(directory)
    assert reports.time.is_monotonic_increasing
    assert reports.source_file.tolist() == ["b.csv", "a.csv", "b.csv"]
    assert reports.status.tolist() == ["OK", "NO_DATA", "PARTIAL"]
    assert reports.x.isna().tolist() == [False, True, True]
    for bad in ("time,status,x\n20261207001001,OK", "time,status,x\n202612071230,OK,0",
                "time,status,x\n20261208000000,OK,0", "time,status,other\n20261207002000,OK,1"):
        (directory / "c.csv").write_text(bad)
        with pytest.raises(ValueError, match="c.csv"):
            io.read_rm60(directory)


def test_location_line_before_logger_header(tmp_path):
    header = "time,status,x\n20261209000000,OK,1\n"
    older = tmp_path / "older.csv"
    newer = tmp_path / "newer.csv"
    older.write_text(header)
    newer.write_text("latitude=37.9,longitude=-75.5\n" + header)
    pd.testing.assert_frame_equal(io.read_rm60(older).drop(columns="source_file"),
                                  io.read_rm60(newer).drop(columns="source_file"))


def test_quicklook_native_bins_and_duplicate_reports(tmp_path):
    import matplotlib.pyplot as plt

    frame = pd.DataFrame({
        "time": pd.to_datetime(["2026-12-07 04:00:00", "2026-12-07 04:00:00", "2026-12-07 04:01:00"]),
        "dsd02_0.26-0.35mm": [-1., 8., 0.], "dsd01_0.17-0.26mm": [2., 4., np.nan],
        "precip_type_synop": [0, 62, 999], "precip_intensity_mmh": [0, 3, 0],
        "reflectivity_dBZ": [-60, 15, -60],
    })
    ds = io.rm60_dsd_dataset(frame)
    assert ds.identical(io.rm60_dsd_dataset(frame.set_index("time")))
    assert ds.sizes == {"time": 3, "drop_diameter": 2}
    np.testing.assert_allclose(ds.drop_diameter_lower, [.17, .26])
    output = tmp_path / "subdir" / "figure.png"
    fig = graph.plot_rm60_quicklook(frame, savefig=output, time_window=("04:00", "04:02"),
                                    colorbar_edges=[0, 2, 4, 10], unit="RM60-1")
    try:
        assert output.read_bytes().startswith(b"\x89PNG")
        dsd, reflectivity, intensity, types = fig.axes[:4]
        values = dsd.collections[0].get_array().reshape(2, 3)
        np.testing.assert_allclose(values[:, 0], [3., 8.])
        assert np.ma.getmaskarray(values)[:, 1].all()
        assert np.ma.is_masked(values[0, 2])
        assert not np.ma.is_masked(values[1, 2])
        np.testing.assert_allclose(reflectivity.lines[0].get_ydata(), [-60, 15, np.nan, -60])
        assert [t.get_text() for t in types.get_yticklabels()] == [
            "00  No precipitation", "62  Moderate rain", "999  Unmapped code"]
        assert types.get_shared_x_axes().joined(intensity, types)
    finally:
        plt.close(fig)
    with pytest.raises(ValueError, match="contiguous"):
        io.rm60_dsd_dataset(frame.rename(columns={"dsd02_0.26-0.35mm": "dsd02_0.27-0.35mm"}))


@pytest.mark.parametrize("input_kind", ["frame", "dataset"])
def test_accumulation_uses_logger_readings(tmp_path, input_kind):
    import matplotlib.pyplot as plt

    frame = pd.DataFrame({
        "time": pd.to_datetime(["2026-12-07 04:00:00", "2026-12-07 04:00:12",
                                "2026-12-07 04:01:00", "2026-12-07 04:01:00"]),
        "dsd01_0.17-0.26mm": [1., 2., 3., 4.],
        "precip_intensity_mmh": [2., 4., 0., 1.],
        "precip_accum_mm": [12., np.nan, 0., 0.1],
        "gauge_depth_mm": [100., 200., 300., 400.],
    })
    data = frame if input_kind == "frame" else io.rm60_dsd_dataset(frame)
    if input_kind == "dataset":
        data["gauge_depth_mm"] = ("time", frame.gauge_depth_mm.to_numpy())
    fig = graph.plot_rm60_quicklook(data, tmp_path / "native.png", show_accumulation=True)
    try:
        ax, = [ax for ax in fig.axes if ax.get_ylabel() == "Accumulated precipitation (mm)"]
        line, = ax.lines
        np.testing.assert_allclose(line.get_ydata(), [12., np.nan, np.nan, 0., 0.1])
        assert pd.Timestamp(line.get_xdata()[2]) == pd.Timestamp("2026-12-07 04:00:24")
    finally:
        plt.close(fig)

    for source, enabled in [(frame, False), (frame.drop(columns="precip_accum_mm"), True)]:
        fig = graph.plot_rm60_quicklook(source, tmp_path / "standard.png", show_accumulation=enabled)
        try:
            assert len(fig.axes) == 3  # spectrum, intensity and colorbar
        finally:
            plt.close(fig)
