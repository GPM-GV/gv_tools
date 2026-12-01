User guide
==========

Reading and saving
------------------

GV Tools decodes observations and provides instrument-specific processing and
figures. Use the returned pandas or xarray object's methods for analysis and
serialization. Supply the intended destination when saving data or figures.

Input selection
---------------

Surface-station, Parsivel, tipping-bucket, and scanning-radar readers accept
an absolute file or directory path, or an explicit sequence of those paths.
These readers search directories recursively. Select compatible inputs for
each call. AIO and Parsivel readers identify instrument files by their naming
conventions. MRR uses absolute file paths, a directory of NetCDF files, or an
absolute glob. The 2DVD reader takes one plain or archived drop file.

PIERS readers accept both consolidated ``*_daily`` products and individual
packets. AIO readers prefer daily values at a duplicate observation time.
The gauge reader drops exact duplicate records. The Parsivel reader reports
duplicate and conflicting telegrams in its provenance.

Missing versus dry
------------------

Parsivel minutes without telegrams and tipping-bucket intervals inside a
reporting gap have missing precipitation values. Zero filtered drops can
occur in a sampled Parsivel minute. Use ``telegram_count`` and
``sample_duration`` to assess coverage, and ``raw_drop_count`` to distinguish
zero raw particle detections from zero retained drops. Use the tipping-bucket
``*_flag`` columns to assess the observation intervals.

.. code-block:: python

   from pathlib import Path

   import gv_tools

   inputs = Path("input").resolve()
   frame = gv_tools.io.read_aio(inputs / "weather")
   dataset = gv_tools.io.read_mrr([
       inputs / "mrr/20261015_000000.nc",
       inputs / "mrr/20261015_010000.nc",
   ])

One PIERS day directory can be supplied separately to each instrument reader:

.. code-block:: python

   day = inputs / "piers/day"
   weather = gv_tools.io.read_aio(day)
   gauge = gv_tools.io.read_gauge(day)
   rain = gv_tools.io.read_tipping_bucket(day, tip_depth_mm=0.254)  # the gauge's gauge_tip
   parsivel = gv_tools.io.read_parsivel(day)

User-controlled data output
---------------------------

.. code-block:: python

   output = Path("output")
   output.mkdir(exist_ok=True)
   frame.to_csv(output / "aio.csv", index=False)
   dataset.to_netcdf(output / "mrr.nc")

User-controlled figures
-----------------------

Every plotting method requires a complete output filename. Plotters expose
field, range, color, sizing, labeling, and rendering options and return the
Matplotlib objects for further user customization.

.. code-block:: python

   figure, axis = gv_tools.graph.plot_instrument_timeseries(
       frame,
       fields=["air_temperature", "relative_humidity"],
       output=output / "weather.png",
       colors={"air_temperature": "firebrick", "relative_humidity": "navy"},
       figsize=(14, 5),
       dpi=200,
   )

See :doc:`supported-instruments` for the full API matrix.
