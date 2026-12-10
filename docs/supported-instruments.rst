Supported instruments and methods
=================================

GV Tools returns instrument files as pandas, xarray, or Py-ART objects.
See :doc:`userguide` for each reader's path conventions.

For PIERS platforms, consolidated ``*_daily`` files and individual packets
can be supplied together. A PIERS day directory may contain multiple
instrument types. Each surface-instrument reader selects its own file family.

.. list-table:: Instrument support
   :header-rows: 1

   * - Instrument / format
     - Reader
     - Return value
   * - R.M. Young All-in-One weather station
     - ``gv_tools.io.read_aio``
     - pandas DataFrame; xarray Dataset with ``XARRAY=True``
   * - OTT HydroMet Lufft WS800
     - ``gv_tools.io.read_aio`` or ``gv_tools.io.read_ws800_full``
     - pandas DataFrame; xarray Dataset with ``XARRAY=True``
   * - Met One All-in-One weather station
     - ``gv_tools.io.read_aio`` (``read_metone`` compatibility wrapper)
     - pandas DataFrame; xarray Dataset with ``XARRAY=True``
   * - OTT Parsivel / Parsivel2 (APU and PIERS archives)
     - ``gv_tools.io.read_parsivel``
     - xarray Dataset
   * - Vaisala RM60
     - ``gv_tools.io.read_rm60`` (see :doc:`rm60`)
     - pandas DataFrame with native logger columns
   * - PIERS tipping-bucket rain gauge packets
     - ``gv_tools.io.read_gauge`` (records as logged) and
       ``gv_tools.io.read_tipping_bucket`` (tips, depth, rate)
     - pandas DataFrame
   * - Micro Rain Radar MRR2 and MRRPro
     - ``gv_tools.io.read_mrr``
     - xarray Dataset
   * - Radar: NEXRAD Level II, SIGMET/IRIS, Universal Format, CF/Radial
     - ``gv_tools.io.read_radar``
     - Py-ART Radar, or a list for multiple files
   * - Two-Dimensional Video Disdrometer drop files
     - ``gv_tools.io.read_2dvd``
     - pandas DataFrame
   * - RAP, HRRR, NAM, and GFS model soundings
     - ``gv_tools.util.download_model_soundings`` and ``load_model_profile``
     - downloaded file metadata and a ``SoundingProfile``

All-in-one weather stations
---------------------------

``read_aio`` accepts R.M. Young ``PIERS####_WX_*.csv``, Lufft WS800
``PIERS####_WS800_*.csv``, and Met One ``AIO_SITE_YYYYMM.dat`` files.
Read one instrument family and site per call. Use ``read_aio_raw`` to
inspect decoded observations and source accounting before normalization.
The public normalized fields include ``air_temperature`` (°C),
``relative_humidity`` (%), ``air_pressure`` (hPa), ``wind_speed`` (m s-1)
and ``wind_from_direction`` (degrees clockwise from north). Fields depend
on the instrument and the input file. ``read_ws800_full`` retains WS800
diagnostic and configuration fields alongside normalized observations.
The full reader checks the values under native ``MixingRatio_*`` and
``RelPress_*`` labels for known PIERS logger layouts. It can relabel these
fields as specific enthalpy (kJ kg-1) and air density (kg m-3). Use files
with a single logger layout per collection.

Pass a source ``timezone`` for local clock data, or provide
``InstrumentMetadata``. Supply an appropriate ``site_id`` for the deployment
when reading a site other than the reader's default. Normalized adapter
times are UTC. Unresolvable clock times during daylight-saving transitions
are excluded from normalized data. Met One ``2400`` records use midnight
of the following day.

Parsivel processing choices
---------------------------

``read_parsivel`` and ``read_parsivel_raw`` accept ``start_date``/``end_date``
(UTC days), ``classes`` (``"ott"`` default, or ``"legacy"``), ``fall_speed``
(``"measured"`` default, or ``"theoretical"``), ``velocity_filter`` (0.5),
``max_diameter_mm`` (10), ``telegram_interval_s`` (inferred per telegram),
``time_binning`` (``"centre"`` default, or ``"stamp"``), ``strict_fields``,
``spectrum_offset`` (9), ``include_spectrum``, ``include_header``,
``synop_unknown_drop_threshold``, and ``max_sensor_status`` (1: NASA
APU/PIERS telegrams whose sensor reports no usable measurement are left
out). See :doc:`parsivel` for the physical formulas, quality diagnostics,
sensor status, and precipitation IDs.

Tipping buckets
---------------

``read_tipping_bucket(source, tip_depth_mm=...)`` differences the cumulative
``TB_*_tips`` counters and returns ``*_tips``, ``*_depth_mm``,
``*_rate_mm_h`` and ``*_flag`` per interval. The default interval is one
minute. Use the gauge's calibrated depth per tip. To inspect the input
records, call ``read_gauge`` with ``return_metadata=True`` to get both
the observations and packet metadata. Use ``tipping_bucket_rain`` to
derive rainfall from observations you already loaded.

* A decrease can be a counter reset (the new value counts the tips since
  it, flag 1), a dip (bad records until the counter is back at its old level
  within three records: a dropout to 0, a stale value) or a spike (the record
  before was bad). Each reading implies a rain rate; a reading that needs
  more than ``max_rate_mm_h`` (with an allowance for bursts) is impossible.
  A small drop (to more than half the old level) takes the calmest reading;
  a drop to less than half the old level stays a reset unless the reset
  would need a rate more than three times the dip's plus two tips per
  report. Removed records get flag 16.
* A dropout longer than three records is recognised when the counter jumps
  back to its old level: the records since the drop are removed and the
  tips count from the old level.
* A drop on the last record cannot be confirmed by a later one, and a jump
  no rain can make is a re-based counter: their tips are NaN (flag 1).
* With ``counter_max`` a decrease is a wrap-around only when the implied
  tips are plausible.
* If the logger clears the counter on a schedule (every packet, say), pass
  ``glitch_window=0``: every drop is then a reset. With small counts, resets
  and dropouts can look alike. A reset with no observed counter decrease
  cannot be inferred from a counter sequence alone.
* A report covers the time since the previous report and is put in the
  minute whose centre it covers, so a report stamped 06:01:00 fills 06:00.
* Minutes no report covers -- before the first report, inside gaps longer
  than 2.5 x the usual spacing (flag 2), and inside a report spanning several
  minutes in which tips fell (flag 8, tips in its last minute, rate NaN) --
  are missing. Tips already counted in a minute such a report makes
  unknown move to its last minute, so no tip is lost. A multi-minute report
  without tips makes all its minutes 0.
* Rates above ``max_rate_mm_h`` (300) are flagged (4) and their depth and
  rate set to NaN.

``counter="incremental"`` handles loggers that report tips per record.
The columns ending in ``_flag`` are bitmasks. The DataFrame attributes
record the flag meanings and processing counts. Inspect gaps, resets,
and removed counter glitches before aggregating across longer periods.

Two-Dimensional Video Disdrometer
---------------------------------

Use ``gv_tools.io.read_2dvd`` for a single ``VYYDDD.drops.txt`` file, or a
ZIP, TGZ, or TAR.GZ archive with exactly one matching drop file. The
filename supplies the day of year, the two-digit year defaults to
2000–2099, and ``date=`` can disambiguate the century. The first two
lines are headers. The row order and subsecond timestamps are preserved,
along with measured velocity, reported diameter, volume, sampling area,
axis ratio, and camera fields. Times are timezone-naive because the
source does not encode the timezone. This reader returns individual
reports. Users supply any calibration, scientific filtering, or
drop-size-distribution calculation.

Raw-reader variants
-------------------

``read_aio_raw`` and ``read_parsivel_raw`` retain the decoder's raw product
containers. ``discover_aio``, ``discover_metone``, and ``discover_parsivel``
report dates without creating outputs. ``inspect_radar`` reports the detected
radar route without reading the volume.

Plotting methods
----------------

Every plotting call requires an output filename supplied by the user. The path may
be absolute or relative to the current working directory.
Plotters create the parent directory for the selected output file.

* ``gv_tools.graph.plot_instrument_timeseries`` — selected columns or data
  variables plotted against an instrument time coordinate
* ``gv_tools.graph.plot_aio_quicklook`` — weather-station time series and
  wind rose
* ``gv_tools.graph.plot_aio_wind_rose`` — wind speed and direction frequency
  with a separate calm fraction
* ``gv_tools.graph.plot_ws800_full_quicklook`` — panels selected from the
  common observations and available full WS800 fields
* ``gv_tools.graph.plot_parsivel_quicklook`` — UTC day with DSD, dBZ, rain
  rate, LWC, number concentration, and drop count
* ``gv_tools.graph.plot_rm60_quicklook`` — logger-day DSD, reflectivity, intensity and SYNOP type
* ``gv_tools.graph.plot_mrr_time_height_quicklook`` — selected time-height
  fields from an MRR dataset
* ``gv_tools.graph.plot_radar_ppi_quicklook`` — mapped PPI sweep
* ``gv_tools.graph.plot_radar_rhi_quicklook`` — range-height radar sweep
* ``gv_tools.util.plot_skewt`` — vertical temperature and dew point with
  wind barbs, parcel diagnostics, and hodograph options

Output ownership
----------------

For CSV, NetCDF, Parquet, or Zarr export, use the returned pandas or xarray
object's methods, such as
``frame.to_csv(...)``, ``frame.to_parquet(...)``, ``dataset.to_netcdf(...)``,
or ``dataset.to_zarr(...)``.
