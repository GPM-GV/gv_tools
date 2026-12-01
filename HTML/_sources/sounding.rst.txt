Model soundings and Skew-T plots
================================

The sounding utility downloads pressure-level subsets from a configured
NOAA-compatible GRIB filter service, such as NOAA's NOMADS service. RAP
and HRRR use hourly cycles. NAM and GFS use cycles at 00, 06, 12, and 18 UTC.
HRRR requests use the CONUS product. Availability and the
run's supported forecast hours depend on the provider and model. The
operational service typically retains recent runs. RAP is the supported
successor to RUC.

Configure the service location as ``GV_TOOLS_SOUNDING_BASE_URL`` or pass
``base_url=`` in Python or ``--base-url`` on the command line. Enter the
provider's HTTPS GRIB filter base URL when prompted. Use the directory
containing the model-specific filter scripts. The environment variable
can also be set by your normal configuration process.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   echo 'Enter the GRIB filter base URL:'
   setenv GV_TOOLS_SOUNDING_BASE_URL "$<"
   $PYTHON -m gv_tools.util.upper_air_cli 37.94 -75.47 \
     --model rap --latest --output-dir output/soundings

Select one request mode. ``--latest`` searches backward for a cycle with
data. ``--time`` selects one initialization time. ``--start`` with ``--end``
selects cycles within an inclusive UTC range. ``--forecast-hour`` defaults
to zero for an analysis. Dates given to the Python API without timezone
information are interpreted as UTC. The CLI prints the saved GRIB2 paths.
The Python function returns a list of :class:`gv_tools.util.DownloadedSounding` objects
with path, cycle, and file details. Reusing an existing download is the
default. Enable replacement explicitly with ``--overwrite`` or
``overwrite=True``.

To read a GRIB2 file already on disk, install ``sounding`` and pass its
filename to :func:`gv_tools.util.load_model_profile`. The loader selects
the nearest grid point to the supplied coordinate pair, decodes the
isobaric fields, and forms a ``SoundingProfile``. Dew point uses available
specific humidity, with relative humidity as the fallback. Relative
humidity is interpreted using GRIB units when provided. When the GRIB
field contains geopotential, the loader divides by standard gravity to
obtain geopotential height in metres. Supported
grid-relative winds are rotated to east and north components using the
GRIB projection metadata. Missing or incomplete pressure levels are
discarded. The default drops levels at or below surface pressure when that
pressure is available and inserts a surface level when sufficient fields
exist. ``below_ground="keep"`` retains the isobaric levels.

.. code-block:: python

   from gv_tools.util import load_model_profile, plot_skewt

   profile = load_model_profile(
       "input/model-profile.grib2", latitude=37.94, longitude=-75.47,
   )
   figure = plot_skewt(profile, "output/skewt.png", parcel=True, hodograph=True)
   print(figure.gv_tools_sounding_diagnostics)

The plot shows pressure, temperature, dew point, wind barbs, reference
adiabats, and mixing ratio lines. The optional parcel begins at the first
profile level. MetPy computes CAPE and CIN when parcel plotting is enabled.
The optional hodograph shows wind components and speed. The example
notebook includes a local profile for reproducible offline plotting.
