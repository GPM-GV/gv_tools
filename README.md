# GV Tools 0.72.0

GV Tools reads NASA GPM Ground Validation weather-station, gauge,
disdrometer, and radar data. Readers return pandas DataFrames, xarray
Datasets, or Py-ART Radar objects. The package also includes instrument
quicklooks, model sounding downloads, and Skew-T/log-P plots.

## Install on macOS or Rocky Linux

Use Anaconda Python 3.10 or newer. The same pure-Python wheel installs on
both systems. Optional libraries are resolved for the active Python and
platform. Run these commands in `tcsh` from the project directory. The GitHub checkout, tagged source downloads,
and Python source distribution each include the wheel in `dist/`.

```tcsh
set PYTHON = ~/anaconda3/bin/python
set WHEEL = ./dist/gv_tools-0.72.0-py3-none-any.whl
$PYTHON -m pip install "${WHEEL}[all]"
$PYTHON -m pip check
$PYTHON -c 'import gv_tools; print(gv_tools.__version__)'
$PYTHON -m gv_tools.cli check --include radar --include plot --include notebook --include sounding
```

The version check should print `0.72.0`. From a directory containing the
downloaded wheel, set `WHEEL` to `./gv_tools-0.72.0-py3-none-any.whl`.
For file readers without optional features, install `"$WHEEL"`. Combine only
the extras you need, such as `"${WHEEL}[netcdf,plot]"` for MRR time-height
plots. See the manual for source installation, extras, notebook execution,
and rebuilding the HTML documentation.

## Read and plot data

```python
from pathlib import Path

import gv_tools

inputs = Path("input").resolve()
weather = gv_tools.io.read_aio(inputs / "weather")
parsivel = gv_tools.io.read_parsivel(inputs / "parsivel", include_header=True)

gv_tools.graph.plot_instrument_timeseries(
    weather, ["air_temperature", "relative_humidity"],
    "output/weather.png",
)
gv_tools.graph.plot_parsivel_quicklook(parsivel, "output/parsivel.png")
```

The Parsivel example uses nine-field NASA packet headers. For the original
three-field APU layout, use `spectrum_offset=3` and omit `include_header`.
The default sensor filter excludes OTT status 2 or 3 from the measurements
and keeps the affected minutes in the time series. Pass `max_sensor_status=3`
to include the measurements. Save output with the returned object's own
methods, such as `to_csv` or `to_netcdf`.

Weather readers cover R.M. Young and Met One all-in-one stations and Lufft
WS800. Precipitation readers cover PIERS tipping buckets, OTT Parsivel and
Parsivel2, and individual 2DVD drops. Radar readers cover MRR2 and MRRPro
profiles, plus NEXRAD Level II, SIGMET/IRIS, Universal Format, and CF/Radial
scanning volumes. Upper-air utilities support RAP, HRRR, NAM, and GFS
operational model profiles.

Open [HTML/index.html](HTML/index.html) for the full offline manual, including
scientific assumptions, input requirements, the API reference, and runnable
notebook and example instructions. To run the instrument demonstration from
the project directory on either platform, execute these commands in `tcsh`.

```tcsh
set PYTHON = ~/anaconda3/bin/python
$PYTHON -m ipykernel install --user --name gv-tools --display-name 'Python (GV Tools)'
mkdir -p output/notebooks
$PYTHON -m nbconvert --to notebook --execute --ExecutePreprocessor.kernel_name=gv-tools --ExecutePreprocessor.timeout=180 --output-dir output/notebooks notebooks/check_gv_tools.ipynb
```

See [RELEASE_NOTES.md](RELEASE_NOTES.md)
for release changes. Example and notebook files are in the source archive.
