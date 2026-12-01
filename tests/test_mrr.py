import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pytest
import xarray as xr

from gv_tools import read_mrr


MRR2_VARIABLES = {
    "MRR_H": (("time", "MRR rangegate"), [[100.0, 200.0]]),
    "MRR_TF": (("time", "MRR rangegate"), [[1.0, 1.0]]),
    "MRR_F": (("time", "MRR rangegate", "MRR spectralclass"), [[[1.0], [2.0]]]),
    "MRR_D": (("time", "MRR rangegate", "MRR spectralclass"), [[[1.0], [2.0]]]),
    "MRR_N": (("time", "MRR rangegate", "MRR spectralclass"), [[[1.0], [2.0]]]),
    "MRR_K": (("time", "MRR rangegate"), [[1.0, 2.0]]),
    "MRR_Capital_Z": (("time", "MRR rangegate"), [[1.0, 2.0]]),
    "MRR_Small_z": (("time", "MRR rangegate"), [[1.0, 2.0]]),
    "MRR_PIA": (("time", "MRR rangegate"), [[1.0, 2.0]]),
    "MRR_RR": (("time", "MRR rangegate"), [[1.0, 2.0]]),
    "MRR_LWC": (("time", "MRR rangegate"), [[1.0, 2.0]]),
    "MRR_W": (("time", "MRR rangegate"), [[1.0, 2.0]]),
}


def _write_mrr2(path):
    dataset = xr.Dataset(
        MRR2_VARIABLES,
        coords={
            "time": ("time", np.array([1784678401], dtype="int32"), {"units": "UNIX Time Stamp"}),
            "MRR rangegate": (("time", "MRR rangegate"), [[100.0, 200.0]]),
            "MRR spectralclass": [0],
        },
        attrs={"description": "MRR Averaged or Processed Data"},
    )
    dataset.to_netcdf(path, engine="scipy")


def test_reads_mrr2_netcdf_and_decodes_time(tmp_path):
    source = tmp_path / "sample.nc"
    _write_mrr2(source)

    result = read_mrr(source)

    assert isinstance(result, xr.Dataset)
    assert result.sizes == {"time": 1, "MRR rangegate": 2, "MRR spectralclass": 1}
    assert result.time.dtype == np.dtype("datetime64[ns]")
    assert result.time.values[0] == np.datetime64("2026-07-22T00:00:01")
    assert result.attrs["mrr_model"] == "MRR2"
    result.close()


def test_mrr2_time_decoding_preserves_file_close_callback(tmp_path, monkeypatch):
    import gv_tools.mrr as mrr_module

    source = tmp_path / "sample.nc"
    source.touch()
    opened = xr.Dataset(
        MRR2_VARIABLES,
        coords={"time": ("time", [1], {"units": "UNIX Time Stamp"})},
        attrs={"latitude": 0, "longitude": 0},
    )
    closed = []
    opened.set_close(lambda: closed.append(True))
    monkeypatch.setattr(mrr_module, "_open_dataset", lambda path, **options: opened)
    with read_mrr(source) as result:
        assert result.time.values[0] == np.datetime64("1970-01-01T00:00:01")
        assert not closed
    assert closed == [True]


def test_reads_mrr2_zip_without_retaining_archive_handle(tmp_path):
    netcdf = tmp_path / "sample.nc"
    archive = tmp_path / "sample.nc.zip"
    _write_mrr2(netcdf)
    with ZipFile(archive, "w", ZIP_DEFLATED) as output:
        output.write(netcdf, "sample.nc")

    result = read_mrr(archive)
    archive.unlink()

    assert result.MRR_RR.values.tolist() == [[1.0, 2.0]]


def test_rejects_non_mrr2_product(tmp_path):
    source = tmp_path / "other.nc"
    xr.Dataset({"rain_rate": ("time", [1.0])}).to_netcdf(source, engine="scipy")

    with pytest.raises(ValueError, match="matches neither"):
        read_mrr(source)


def test_reads_mrrpro_netcdf4_zip(tmp_path):
    pytest.importorskip("h5netcdf")
    netcdf = tmp_path / "mrrpro.nc"
    archive = tmp_path / "mrrpro.nc.zip"
    time = np.array([1784703600.0, 1784703660.0])
    shape = (2, 2)
    spectrum_shape = (2, 2, 1)
    dataset = xr.Dataset(
        {
            "Za": (("time", "range"), np.ones(shape, dtype="float32")),
            "Z": (("time", "range"), np.ones(shape)),
            "Zea": (("time", "range"), np.ones(shape)),
            "Ze": (("time", "range"), np.ones(shape)),
            "RR": (("time", "range"), np.ones(shape)),
            "LWC": (("time", "range"), np.ones(shape)),
            "PIA": (("time", "range"), np.ones(shape)),
            "VEL": (("time", "range"), np.ones(shape, dtype="float32")),
            "WIDTH": (("time", "range"), np.ones(shape)),
            "SNR": (("time", "range"), np.ones(shape, dtype="float32")),
            "spectrum_raw": (("time", "n_spectra", "spectrum_n_samples"), np.ones(spectrum_shape)),
            "N": (("time", "n_spectra", "spectrum_n_samples"), np.ones(spectrum_shape)),
            "D": (("n_spectra", "spectrum_n_samples"), np.ones((2, 1))),
        },
        coords={
            "time": ("time", time, {"units": "seconds since 1970-01-01T00:00:00Z"}),
            "range": ("range", [0.0, 35.0]),
        },
        attrs={"Conventions": "CF/Radial", "title": "METEK MRR Pro 1.2.5 Data"},
    )
    dataset.to_netcdf(netcdf, engine="h5netcdf")
    with ZipFile(archive, "w", ZIP_DEFLATED) as output:
        output.write(netcdf, "mrrpro.nc")

    result = read_mrr(archive)

    assert result.attrs["mrr_model"] == "MRRPro"
    assert result.attrs["mrr_product"] == "original"
    assert result.attrs["mrr_product_code"] == "org"
    assert result.attrs["processing_method"] == "Original MRRPro"
    assert result.attrs["processing_method_code"] == "org"
    assert result.time.dtype == np.dtype("datetime64[ns]")
    assert result.RR.shape == shape


def _write_postprocessed_mrrpro(
    path, start, *, method="mom", location=None, geolocation=True,
    range_gates=(5.0, 40.0, 75.0), doppler_axis=(-1.0, 1.0),
):
    times = np.array([start, start + np.timedelta64(10, "s")])
    shape = (2, 3)
    dataset = xr.Dataset(
        {
            "base_time": ("single_value", [start]),
            "seconds_since_epoch": ("time", times),
            "altitude": ("single_value", [10.0]),
            "calibration_constant": ("single_value", [0.0]),
            "lowest_clutter_free_gate": ("single_value", [4.0]),
            "noise_power_profile": ("range", np.ones(3, dtype="float32")),
            "signal_to_noise_ratio": (("time", "range"), np.ones(shape)),
            "reflectivity_factor": (("time", "range"), np.ones(shape)),
            "radial_velocity": (("time", "range"), np.ones(shape)),
            "spectrum_width": (("time", "range"), np.ones(shape)),
            "spectrum_skewness": (("time", "range"), np.ones(shape)),
            "spectrum_kurtosis": (("time", "range"), np.ones(shape)),
        },
        coords={"time": times, "range": list(range_gates)},
        attrs={
            "source": "METEK MRRPro Data",
            "history": "synthetic MRRPro test product",
        },
    )
    if geolocation:
        dataset["latitude"] = ("single_value", [27.71])
        dataset["longitude"] = ("single_value", [-97.32])
    if location is not None:
        dataset.attrs["location"] = location
    if method == "spc":
        spectral_shape = (2, 3, 2)
        dataset = dataset.assign_coords(spectral_bins=[0, 1])
        doppler_axis = np.asarray(doppler_axis)
        axis_dims = ("time", "spectral_bins") if doppler_axis.ndim == 2 else ("spectral_bins",)
        dataset["spectrum_Doppler_velocity"] = (axis_dims, doppler_axis)
        dataset["precipitation_mask"] = (("time", "range"), np.ones(shape))
        dataset["reflectivity_spectral_density"] = (
            ("time", "range", "spectral_bins"), np.ones(spectral_shape)
        )
    dataset.to_netcdf(path, engine="scipy")


@pytest.mark.parametrize("input_kind", ["directory", "glob", "sequence"])
def test_reads_postprocessed_mrrpro_collection(tmp_path, input_kind):
    _write_postprocessed_mrrpro(tmp_path / "hour_01.nc", np.datetime64("2023-08-22T01:00:00"))
    _write_postprocessed_mrrpro(tmp_path / "hour_00.nc", np.datetime64("2023-08-22T00:00:00"))
    sources = {
        "directory": tmp_path,
        "glob": str(tmp_path / "*.nc"),
        "sequence": [tmp_path / "hour_01.nc", tmp_path / "hour_00.nc"],
    }

    result = read_mrr(sources[input_kind])

    assert result.attrs["mrr_model"] == "MRRPro"
    assert result.attrs["mrr_product"] == "post_processed_moments"
    assert result.attrs["mrr_product_code"] == "mom"
    assert result.attrs["processing_method"] == "Method of Moments"
    assert result.attrs["processing_method_code"] == "mom"
    assert result.attrs["mrr_source_file_count"] == 2
    assert result.sizes == {"single_value": 1, "time": 4, "range": 3}
    assert result.time.values[0] == np.datetime64("2023-08-22T00:00:00")
    assert result.time.values[-1] == np.datetime64("2023-08-22T01:00:10")
    assert result.reflectivity_factor.shape == (4, 3)


def test_distinguishes_spectral_postprocessing(tmp_path):
    source = tmp_path / "TAMUCC_c01_spc_20230822_00.nc"
    _write_postprocessed_mrrpro(
        source,
        np.datetime64("2023-08-22T00:00:00"),
        method="spc",
        location="Texas A&M University, Corpus Christi, TX",
    )

    result = read_mrr(source)

    assert result.attrs["mrr_product"] == "post_processed_spectra"
    assert result.attrs["mrr_product_code"] == "spc"
    assert result.attrs["processing_method"] == "Spectral"
    assert result.attrs["processing_method_code"] == "spc"
    assert "reflectivity_spectral_density" in result


def test_applies_piers0030_geolocation_to_tamucc_postprocessing(tmp_path):
    source = tmp_path / "TAMUCC_c01_mom_20230822_00.nc"
    _write_postprocessed_mrrpro(
        source,
        np.datetime64("2023-08-22T00:00:00"),
        location="Texas A&M University, Corpus Christi, TX",
    )

    result = read_mrr(source)

    assert result.latitude.item() == pytest.approx(27.713017)
    assert result.longitude.item() == pytest.approx(-97.318275)
    assert result.latitude.attrs["units"] == "degrees_north"
    assert result.longitude.attrs["units"] == "degrees_east"
    assert result.attrs["site_id"] == "PIERS0030"
    assert result.attrs["latitude"] == pytest.approx(27.713017)
    assert result.attrs["longitude"] == pytest.approx(-97.318275)
    assert result.attrs["geolocation_source"].startswith("Collocated PIERS0030")


def test_warns_when_geolocation_is_unavailable(tmp_path):
    source = tmp_path / "other_site_mom.nc"
    _write_postprocessed_mrrpro(
        source, np.datetime64("2023-08-22T00:00:00"), geolocation=False
    )

    with pytest.warns(UserWarning, match="no valid latitude or longitude"):
        result = read_mrr(source)

    assert "latitude" not in result
    assert "longitude" not in result


def test_mrr_product_parent_directory_is_matched_by_complete_name(tmp_path):
    unrelated = tmp_path / "not_tamucc_archive"
    unrelated.mkdir()
    source = unrelated / "sample.nc"
    _write_postprocessed_mrrpro(
        source, np.datetime64("2023-08-22"), location="Another site, Corpus Christi, TX"
    )
    with read_mrr(source) as result:
        assert result.latitude.item() == pytest.approx(27.71)
        assert "site_id" not in result.attrs

    site = tmp_path / "TAMU-CC"
    site.mkdir()
    source = site / "sample.nc"
    _write_postprocessed_mrrpro(source, np.datetime64("2023-08-22"))
    with read_mrr(source) as result:
        assert result.attrs["site_id"] == "PIERS0030"


@pytest.mark.parametrize(
    ("name", "location"),
    [
        ("sample.nc", "Texas A&M University-Corpus Christi"),
        ("sample.nc", "Texas A&M University\u2013Corpus Christi, TX"),
        ("MRRPro_TAMUCC20230822.nc", ""),
    ],
)
def test_tamucc_is_recognised_in_its_written_forms(tmp_path, name, location):
    source = tmp_path / name
    _write_postprocessed_mrrpro(source, np.datetime64("2023-08-22"), geolocation=False, location=location)
    with read_mrr(source) as result:
        assert result.attrs["site_id"] == "PIERS0030"
        assert result.latitude.item() == pytest.approx(27.713017)


def test_warns_when_mrr_geolocation_is_out_of_range(tmp_path):
    source = tmp_path / "sample.nc"
    _write_postprocessed_mrrpro(source, np.datetime64("2023-08-22"), geolocation=False)
    with xr.open_dataset(source) as opened:
        dataset = opened.load()
    dataset.attrs.update(latitude=-9999, longitude=9999)
    dataset.to_netcdf(source, engine="scipy")
    with pytest.warns(UserWarning, match="no valid latitude or longitude"):
        read_mrr(source).close()


def test_mrr_collection_requires_matching_range_gates(tmp_path):
    first, second = tmp_path / "first.nc", tmp_path / "second.nc"
    _write_postprocessed_mrrpro(first, np.datetime64("2023-08-22T00:00:00"))
    _write_postprocessed_mrrpro(
        second, np.datetime64("2023-08-22T01:00:00"), range_gates=(5.0, 39.0, 75.0)
    )
    with pytest.raises(ValueError, match=r"join='exact'.*range"):
        read_mrr([first, second])


def test_mrr_collection_checks_static_doppler_axis_values(tmp_path):
    first, second = tmp_path / "first.nc", tmp_path / "second.nc"
    _write_postprocessed_mrrpro(first, np.datetime64("2023-08-22T00:00:00"), method="spc")
    _write_postprocessed_mrrpro(second, np.datetime64("2023-08-22T01:00:00"), method="spc")
    with read_mrr([first, second]) as result:
        np.testing.assert_array_equal(result.spectrum_Doppler_velocity.values, (-1.0, 1.0))
        assert result.sizes["time"] == 4

    _write_postprocessed_mrrpro(
        second, np.datetime64("2023-08-22T01:00:00"), method="spc", doppler_axis=(-2.0, 2.0)
    )
    with pytest.raises(ValueError, match=r"incompatible spectrum_Doppler_velocity.*first\.nc.*second\.nc"):
        read_mrr([first, second])


def test_mrr_collection_preserves_time_dependent_doppler_axes(tmp_path):
    first, second = tmp_path / "first.nc", tmp_path / "second.nc"
    first_axis = [(-1.0, 1.0), (-2.0, 2.0)]
    second_axis = [(-3.0, 3.0), (-4.0, 4.0)]
    _write_postprocessed_mrrpro(
        first, np.datetime64("2023-08-22T00:00:00"), method="spc", doppler_axis=first_axis
    )
    _write_postprocessed_mrrpro(
        second, np.datetime64("2023-08-22T01:00:00"), method="spc", doppler_axis=second_axis
    )
    with read_mrr([second, first]) as result:
        np.testing.assert_array_equal(result.spectrum_Doppler_velocity.values, first_axis + second_axis)


def test_rejects_mixed_postprocessing_methods(tmp_path):
    mom = tmp_path / "TAMUCC_c01_mom_20230822_00.nc"
    spc = tmp_path / "TAMUCC_c01_spc_20230822_01.nc"
    location = "Texas A&M University, Corpus Christi, TX"
    _write_postprocessed_mrrpro(
        mom, np.datetime64("2023-08-22T00:00:00"), method="mom", location=location
    )
    _write_postprocessed_mrrpro(
        spc, np.datetime64("2023-08-22T01:00:00"), method="spc", location=location
    )

    with pytest.raises(ValueError, match="mixed post-processing methods"):
        read_mrr([mom, spc])


def test_reads_real_postprocessed_mrrpro_day_when_available():
    configured = os.environ.get("GV_TOOLS_TEST_MRR_MOM_DIR")
    if not configured:
        pytest.skip("set GV_TOOLS_TEST_MRR_MOM_DIR to the reference moment day")
    source = Path(configured).expanduser().resolve()

    result = read_mrr(source)

    assert result.attrs["mrr_model"] == "MRRPro"
    assert result.attrs["mrr_product"] == "post_processed_moments"
    assert result.attrs["processing_method"] == "Method of Moments"
    assert result.attrs["site_id"] == "PIERS0030"
    assert result.latitude.item() == pytest.approx(27.713017)
    assert result.longitude.item() == pytest.approx(-97.318275)
    assert result.attrs["mrr_source_file_count"] == 24
    assert result.sizes["time"] == 8640
    assert result.sizes["range"] == 256
    assert result.time.values[0].astype("datetime64[s]") == np.datetime64("2023-08-22T00:00:00")
    assert result.time.values[-1].astype("datetime64[s]") == np.datetime64("2023-08-22T23:59:50")


def test_reads_real_spectral_mrrpro_file_when_available():
    configured = os.environ.get("GV_TOOLS_TEST_MRR_SPC_DIR")
    if not configured:
        pytest.skip("set GV_TOOLS_TEST_MRR_SPC_DIR to the reference spectral day")
    directory = Path(configured).expanduser().resolve()
    sources = sorted(directory.glob("*.nc"))
    assert sources, "expected reference spectral NetCDF files"

    result = read_mrr(sources[0])

    assert result.attrs["mrr_product"] == "post_processed_spectra"
    assert result.attrs["processing_method"] == "Spectral"
    assert result.attrs["processing_method_code"] == "spc"
    assert result.attrs["site_id"] == "PIERS0030"
    assert result.latitude.item() == pytest.approx(27.713017)
    assert result.longitude.item() == pytest.approx(-97.318275)
    assert result.sizes["spectral_bins"] == 96
    assert "reflectivity_spectral_density" in result


def test_old_h5netcdf_gets_an_actionable_error(tmp_path, monkeypatch):
    import gv_tools.mrr as mrr_module

    source = tmp_path / "mrrpro.nc"
    source.write_bytes(b"\x89HDF\r\n\x1a\n")

    def fail(*args, **kwargs):
        raise AttributeError("'Variable' object has no attribute 'filters'")

    monkeypatch.setattr(mrr_module.xr, "open_dataset", fail)
    with pytest.raises(ImportError, match="h5netcdf>=1.8"):
        read_mrr(source)


def test_multi_file_provenance_has_no_directories(tmp_path):
    first, second = tmp_path / "a.nc", tmp_path / "b.nc"
    _write_mrr2(first)
    _write_mrr2(second)
    result = read_mrr([first, second])
    assert result.attrs["mrr_source_files"] == "a.nc,b.nc"
