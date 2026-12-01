"""Readers for METEK Micro Rain Radar products."""

from __future__ import annotations

from collections.abc import Sequence
from glob import glob
from io import BytesIO
from pathlib import Path
import re
from typing import Any
import warnings
from zipfile import BadZipFile, ZipFile

import numpy as np
import xarray as xr


_MRR2_VARIABLES = frozenset(
    {
        "MRR_H",
        "MRR_TF",
        "MRR_F",
        "MRR_D",
        "MRR_N",
        "MRR_K",
        "MRR_Capital_Z",
        "MRR_Small_z",
        "MRR_PIA",
        "MRR_RR",
        "MRR_LWC",
        "MRR_W",
    }
)
_MRRPRO_VARIABLES = frozenset(
    {
        "Za",
        "Z",
        "Zea",
        "Ze",
        "RR",
        "LWC",
        "PIA",
        "VEL",
        "WIDTH",
        "SNR",
        "spectrum_raw",
        "N",
        "D",
        "range",
        "time",
    }
)
_MRRPRO_POSTPROCESSED_VARIABLES = frozenset(
    {
        "reflectivity_factor",
        "radial_velocity",
        "spectrum_width",
        "spectrum_skewness",
        "spectrum_kurtosis",
        "signal_to_noise_ratio",
        "range",
        "time",
    }
)
_HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"
_POSTPROCESSED_SPECTRAL_VARIABLES = frozenset(
    {"spectrum_Doppler_velocity", "precipitation_mask", "reflectivity_spectral_density"}
)
_PIERS0030_LATITUDE = 27.713017
_PIERS0030_LONGITUDE = -97.318275
# TAMU-CC, TAMUCC (also joined to a date, as in MRRPro_TAMUCC20230822) or the
# university's name, which is written with a hyphen or an en dash.
_TAMUCC_NAME = re.compile(
    r"(?<![a-z])tamu[-\u2010-\u2014_ ]?cc(?![a-z])|"
    r"\btexas a\s*&\s*m university\s*[-\u2010-\u2014, ]+\s*corpus christi\b",
    re.IGNORECASE,
)


_H5NETCDF_MESSAGE = (
    "reading NetCDF-4/HDF5 MRR files with this xarray needs h5netcdf>=1.8 "
    "(xarray 2026.9 calls Variable.filters(), added in h5netcdf 1.8); upgrade with "
    "python -m pip install --upgrade 'h5netcdf>=1.8'"
)


def _is_h5netcdf_too_old(exc: BaseException) -> bool:
    return isinstance(exc, AttributeError) and "filters" in str(exc)


def _open_dataset(source, **options: Any) -> xr.Dataset:
    try:
        return xr.open_dataset(source, **options)
    except AttributeError as exc:
        if _is_h5netcdf_too_old(exc):
            raise ImportError(_H5NETCDF_MESSAGE) from exc
        raise


def _open_zipped_netcdf(source: Path, **options: Any) -> xr.Dataset:
    """Open and eagerly load the single NetCDF payload in *source*."""
    try:
        with ZipFile(source) as archive:
            members = [
                member
                for member in archive.infolist()
                if not member.is_dir()
                and not member.filename.startswith("__MACOSX/")
                and member.filename.lower().endswith((".nc", ".cdf", ".netcdf"))
            ]
            if len(members) != 1:
                raise ValueError(
                    "an MRR ZIP archive must contain exactly one NetCDF file; "
                    f"found {len(members)}"
                )
            payload = archive.read(members[0])
    except BadZipFile as exc:
        raise ValueError(f"invalid MRR ZIP archive: {source}") from exc

    default_engine = "h5netcdf" if payload.startswith(_HDF5_SIGNATURE) else "scipy"
    engine = options.pop("engine", default_engine)
    try:
        with _open_dataset(BytesIO(payload), engine=engine, **options) as opened:
            return opened.load()
    except AttributeError as exc:
        if _is_h5netcdf_too_old(exc):
            raise ImportError(_H5NETCDF_MESSAGE) from exc
        raise
    except (ImportError, ModuleNotFoundError) as exc:
        if str(exc) == _H5NETCDF_MESSAGE:
            raise
        if default_engine == "h5netcdf":
            raise ImportError(
                "zipped MRRPro ingest requires h5netcdf and h5py; install "
                "GV Tools with the 'netcdf' extra"
            ) from exc
        raise


def _identify_model(dataset: xr.Dataset) -> str:
    variables = frozenset(dataset.variables)
    if _MRR2_VARIABLES <= variables:
        return "MRR2"
    if _MRRPRO_VARIABLES <= variables:
        title = str(dataset.attrs.get("title", ""))
        conventions = str(dataset.attrs.get("Conventions", ""))
        if "MRR Pro" in title or conventions.casefold().startswith("cf/radial"):
            return "MRRPro"
    if _MRRPRO_POSTPROCESSED_VARIABLES <= variables:
        source = str(dataset.attrs.get("source", ""))
        if "MRRPro" in source:
            return "MRRPro"

    missing_mrr2 = sorted(_MRR2_VARIABLES.difference(variables))
    missing_mrrpro = sorted(_MRRPRO_VARIABLES.difference(variables))
    missing_postprocessed = sorted(_MRRPRO_POSTPROCESSED_VARIABLES.difference(variables))
    raise ValueError(
        "unsupported MRR product: file matches neither the MRR2 processed-data "
        f"schema (missing {', '.join(missing_mrr2[:3])}) nor the MRRPro "
        f"CF/Radial schema (missing {', '.join(missing_mrrpro[:3])}) nor the "
        "post-processed MRRPro schema "
        f"(missing {', '.join(missing_postprocessed[:3])})"
    )


def _resolve_mrr_files(source: str | Path | Sequence[str | Path]) -> list[Path]:
    """Resolve one file, a directory, a glob, or a sequence to MRR inputs."""
    if isinstance(source, (str, Path)):
        text = str(Path(source).expanduser())
        if any(character in text for character in "*?["):
            files = [Path(match) for match in sorted(glob(text))]
        else:
            path = Path(text)
            files = sorted(path.glob("*.nc")) if path.is_dir() else [path]
    else:
        files = [Path(item).expanduser() for item in source]

    if not files:
        raise FileNotFoundError(f"no MRR input files matched: {source}")
    for file in files:
        if not file.is_absolute():
            raise ValueError(f"MRR input filename must be fully qualified: {file}")
        if not file.is_file():
            raise FileNotFoundError(f"MRR input is not a file: {file}")
    return files


def _read_mrr_file(source: Path, **open_dataset_options: Any) -> xr.Dataset:
    """Open and identify one MRR product."""
    if source.suffix.casefold() == ".zip":
        dataset = _open_zipped_netcdf(source, **open_dataset_options)
    else:
        dataset = _open_dataset(source, **open_dataset_options)

    try:
        model = _identify_model(dataset)
        if model == "MRR2":
            dataset = _decode_unix_time(dataset)
        dataset.attrs["mrr_model"] = model
        if _MRRPRO_POSTPROCESSED_VARIABLES <= frozenset(dataset.variables):
            dataset = _normalize_postprocessed_metadata(dataset, source)
        elif model == "MRRPro":
            dataset.attrs.update(
                mrr_product="original",
                mrr_product_code="org",
                processing_method="Original MRRPro",
                processing_method_code="org",
            )
        return dataset
    except Exception:
        dataset.close()
        raise


def _is_tamucc_product(dataset: xr.Dataset, source: Path) -> bool:
    if any(part.casefold() in {"tamu-cc", "tamucc"} for part in source.parent.parts):
        return True
    identity = (
        source.name,
        str(dataset.attrs.get("location", "")),
        str(dataset.attrs.get("site_id", "")),
    )
    return any(_TAMUCC_NAME.search(value) for value in identity)


def _set_scalar_geolocation(dataset: xr.Dataset, name: str, value: float) -> None:
    attrs = {
        "standard_name": name,
        "long_name": "Latitude" if name == "latitude" else "Longitude",
        "units": "degrees_north" if name == "latitude" else "degrees_east",
    }
    if name in dataset:
        variable = dataset[name]
        dataset[name] = xr.full_like(variable, value, dtype=float)
        dataset[name].attrs.update(attrs)
    else:
        dataset[name] = xr.DataArray(value, attrs=attrs)


def _normalize_postprocessed_metadata(dataset: xr.Dataset, source: Path) -> xr.Dataset:
    """Identify the Williams retrieval method and normalize known site metadata."""
    variables = frozenset(dataset.variables)
    if (
        _POSTPROCESSED_SPECTRAL_VARIABLES <= variables
        or "_spc_" in source.name.casefold()
        or "nc_files_c01_spc" in {part.casefold() for part in source.parent.parts}
    ):
        method_code = "spc"
        method_name = "Spectral"
        product = "post_processed_spectra"
    else:
        method_code = "mom"
        method_name = "Method of Moments"
        product = "post_processed_moments"

    dataset.attrs.update(
        mrr_product=product,
        mrr_product_code=method_code,
        processing_method=method_name,
        processing_method_code=method_code,
    )

    if _is_tamucc_product(dataset, source):
        _set_scalar_geolocation(dataset, "latitude", _PIERS0030_LATITUDE)
        _set_scalar_geolocation(dataset, "longitude", _PIERS0030_LONGITUDE)
        dataset.attrs.update(
            site_id="PIERS0030",
            latitude=_PIERS0030_LATITUDE,
            longitude=_PIERS0030_LONGITUDE,
            geospatial_lat_min=_PIERS0030_LATITUDE,
            geospatial_lat_max=_PIERS0030_LATITUDE,
            geospatial_lon_min=_PIERS0030_LONGITUDE,
            geospatial_lon_max=_PIERS0030_LONGITUDE,
            geospatial_bounds_crs="EPSG:4326",
            geolocation_source="Collocated PIERS0030 tipping-bucket station",
        )
    return dataset


def _valid_geolocation(dataset: xr.Dataset, name: str) -> bool:
    lower, upper = (-90.0, 90.0) if name == "latitude" else (-180.0, 360.0)
    values = [dataset.attrs.get(name)]
    if name in dataset:
        values.append(dataset[name].values)
    for value in values:
        try:
            angles = np.asarray(value, dtype=float)
        except (TypeError, ValueError):
            continue
        if ((angles >= lower) & (angles <= upper)).any():
            return True
    return False


def _warn_missing_geolocation(dataset: xr.Dataset) -> None:
    missing = [
        name for name in ("latitude", "longitude") if not _valid_geolocation(dataset, name)
    ]
    if missing:
        warnings.warn(
            "MRR dataset has no valid " + " or ".join(missing) + " metadata",
            UserWarning,
            stacklevel=2,
        )


def _decode_unix_time(dataset: xr.Dataset) -> xr.Dataset:
    """Decode the non-CF ``UNIX Time Stamp`` coordinate used by MRR2."""
    if "time" not in dataset.coords:
        raise ValueError("invalid MRR2 product: missing time coordinate")

    time = dataset.coords["time"]
    if str(time.attrs.get("units", "")).casefold() != "unix time stamp":
        return dataset

    values = np.asarray(time.values, dtype=np.float64)
    fill_value = time.encoding.get("_FillValue", time.attrs.get("_FillValue", -9999))
    valid = np.isfinite(values) & (values != fill_value)
    decoded = np.full(values.shape, np.datetime64("NaT"), dtype="datetime64[ms]")
    # Round to milliseconds instead of truncating fractional seconds.
    decoded[valid] = np.round(values[valid] * 1000.0).astype(np.int64).astype("datetime64[ms]")
    decoded_dataset = dataset.assign_coords(time=(time.dims, decoded.astype("datetime64[ns]")))
    decoded_dataset.set_close(dataset.close)
    decoded_dataset.coords["time"].attrs.update(
        standard_name="time", long_name="Time (UTC)", timezone="UTC"
    )
    return decoded_dataset


def _check_doppler_velocity_axes(datasets: Sequence[xr.Dataset], sources: Sequence[Path]) -> None:
    """Reject Doppler axes that could be lost during concatenation."""
    name = "spectrum_Doppler_velocity"
    reference = datasets[0].variables.get(name)
    for dataset, source in zip(datasets[1:], sources[1:]):
        axis = dataset.variables.get(name)
        if axis is None and reference is None:
            continue
        # A time-dependent axis is concatenated alongside each spectrum.
        if (
            axis is None
            or reference is None
            or axis.dims != reference.dims
            or axis.attrs.get("units") != reference.attrs.get("units")
            or ("time" not in axis.dims and not axis.equals(reference))
        ):
            raise ValueError(
                f"MRR inputs contain incompatible {name} axes: {sources[0].name} and {source.name}"
            )


def read_mrr(
    file: str | Path | Sequence[str | Path], **open_dataset_options: Any
) -> xr.Dataset:
    """Read one or more MRR2 or MRRPro products into an xarray Dataset.

    ``file`` may be a NetCDF/ZIP file, a directory of ``*.nc`` files, a glob,
    or a sequence of files. Multiple files are loaded and concatenated in
    chronological order along ``time``. Post-processed spectra must have
    compatible Doppler velocity axes. Options are forwarded to
    :func:`xarray.open_dataset`.
    MRR2's non-CF Unix timestamp is converted to ``datetime64[ns]`` in UTC;
    MRRPro's CF time coordinate is decoded by xarray. The detected instrument
    model is recorded in the dataset attribute ``mrr_model``.
    """
    sources = _resolve_mrr_files(file)
    if len(sources) == 1:
        dataset = _read_mrr_file(sources[0], **open_dataset_options)
        _warn_missing_geolocation(dataset)
        return dataset

    datasets = []
    try:
        for source in sources:
            opened = _read_mrr_file(source, **open_dataset_options)
            try:
                datasets.append(opened.load())
            finally:
                opened.close()
        models = {dataset.attrs["mrr_model"] for dataset in datasets}
        if len(models) != 1:
            raise ValueError(f"MRR inputs contain mixed instrument models: {sorted(models)}")
        methods = {
            dataset.attrs.get("processing_method_code")
            for dataset in datasets
            if dataset.attrs.get("processing_method_code") is not None
        }
        if len(methods) > 1:
            raise ValueError(
                "MRR inputs contain mixed post-processing methods: "
                f"{sorted(methods)}"
            )
        _check_doppler_velocity_axes(datasets, sources)
        combined = xr.concat(
            datasets,
            dim="time",
            data_vars="minimal",
            coords="minimal",
            compat="override",
            join="exact",
            combine_attrs="override",
        ).sortby("time")
        time_index = combined.indexes["time"]
        if time_index.has_duplicates:
            combined = combined.isel(time=~time_index.duplicated(keep="first"))
        combined.attrs["mrr_source_file_count"] = len(sources)
        combined.attrs["mrr_source_files"] = ",".join(source.name for source in sources)
        _warn_missing_geolocation(combined)
        return combined
    except Exception:
        for dataset in datasets:
            dataset.close()
        raise
