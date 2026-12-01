MRR2 and MRRPro ingest
======================

MRR2 and MRRPro have their own Micro Rain Radar ingest regime because vertically profiling
radar products differ from both surface instruments and scanning radar
volumes. Use :func:`gv_tools.io.read_mrr` for MRR data. The result is always an
``xarray.Dataset`` that preserves the product's time, range, spectral, and
derived-variable dimensions.

Supported products
------------------

``read_mrr`` detects the instrument generation from dataset contents rather
than the filename:

``MRR2``
   METEK processed-data NetCDF containing the ``MRR_*`` variables, including
   rain rate, liquid-water content, reflectivity, velocity, spectra, and
   range-gate information. The non-CF ``UNIX Time Stamp`` coordinate is
   converted to UTC ``datetime64[ns]``.

``MRRPro``
   CF/Radial NetCDF4/HDF5 containing the MRRPro moment, spectrum, range, and
   time variables, or C. Williams' post-processed hourly moment files with
   reflectivity, radial velocity, spectrum width, skewness, kurtosis, and
   signal-to-noise ratio. Time coordinates are decoded by xarray.

C. Williams post-processing methods
-----------------------------------

The reader records the two C. Williams post-processing streams with
separate dataset metadata.

``nc_files_c01_mom``
   Method of Moments. The dataset attributes contain
   ``processing_method="Method of Moments"``, ``processing_method_code="mom"``,
   and ``mrr_product="post_processed_moments"``.

``nc_files_c01_spc``
   Spectral processing. The dataset attributes contain
   ``processing_method="Spectral"``, ``processing_method_code="spc"``, and
   ``mrr_product="post_processed_spectra"``. Spectral products also retain the
   Doppler-velocity, precipitation-mask, and reflectivity-spectral-density
   variables and their ``spectral_bins`` dimension.

Native files produced directly by the MRRPro are labeled
``processing_method="Original MRRPro"``, ``processing_method_code="org"``,
``mrr_product="original"``, and ``mrr_product_code="org"``. MOM and SPC
datasets similarly carry ``mrr_product_code="mom"`` or ``"spc"``. Use this
compact code in derived filenames so all three sources remain distinguishable,
for example ``TAMUCC_MRRPro_20230822_mom.nc`` and
``TAMUCC_MRRPro_20230822_spc.nc``. The packaged notebook and plotting example
add the code automatically to their NetCDF and figure output names.

A collection should represent one instrument and site. The reader checks
the MRR model, processing method, indexed dimensions other than time, and
the physical axes of static Doppler spectra before concatenation.

Recognized TAMU-CC products use the collocated PIERS0030 station as their
geolocation reference. Its position is 27.713017° N, 97.318275° W.
These coordinates are written
to the ``latitude`` and ``longitude`` variables and global attributes, along
with ``site_id="PIERS0030"``, WGS84 geospatial bounds, and a
``geolocation_source`` provenance attribute. Other sites are not overridden.
The reader emits a ``UserWarning`` whenever valid latitude or longitude
metadata cannot be found.

The detected generation is recorded as ``dataset.attrs["mrr_model"]`` with a
value of ``"MRR2"`` or ``"MRRPro"``. Files that match neither schema are
rejected with a message describing representative missing variables.

Files, directories, globs, and ZIP archives
-------------------------------------------

The input may be a NetCDF file or a ZIP archive containing exactly one
``.nc``, ``.cdf``, or ``.netcdf`` member. ZIP content is loaded eagerly so the
returned dataset remains usable after the archive is closed. For ZIP
members, the reader defaults to SciPy for NetCDF3 or ``h5netcdf`` for
NetCDF4/HDF5. Plain files use xarray's engine selection unless specified.

A directory of ``*.nc`` files, an absolute glob, or a sequence of absolute
filenames can read an hourly collection into one in-memory dataset.
All paths must be absolute. A directory match is nonrecursive. The reader
concatenates files along ``time``, sorts the records by time, and retains
the first of any exact timestamp duplicates. The attributes
``mrr_source_file_count`` and ``mrr_source_files`` record the size and input
basenames. This workflow uses eager loading.

Install the ``netcdf`` extra for the NetCDF readers and ``plot`` for
time-height quicklooks. See :doc:`installation` for commands.

Examples
--------

.. code-block:: python

   from pathlib import Path

   import gv_tools

   inputs = Path("input/mrr").resolve()

   mrr2 = gv_tools.io.read_mrr(inputs / "mrr2/0722.ave.nc.zip")
   print(mrr2.attrs["mrr_model"])  # MRR2
   print(mrr2.MRR_RR)

   mrrpro = gv_tools.io.read_mrr(inputs / "mrrpro/20260722_070000.nc")
   print(mrrpro.attrs["mrr_model"])  # MRRPro
   print(mrrpro.RR)

   postprocessed = gv_tools.io.read_mrr(inputs / "nc_files_c01_mom")
   print(postprocessed.reflectivity_factor)
   print(postprocessed.attrs["processing_method"])  # Method of Moments
   print(postprocessed.attrs["mrr_product_code"])   # mom
   print(postprocessed.attrs["latitude"], postprocessed.attrs["longitude"])

   spectral = gv_tools.io.read_mrr(inputs / "nc_files_c01_spc")
   print(spectral.attrs["processing_method"])  # Spectral
   print(spectral.attrs["mrr_product_code"])   # spc

Time-height quicklooks
----------------------

MRR2 and MRRPro use different variable names, so
``plot_mrr_time_height_quicklook`` takes an explicit list of fields. Each field
is drawn in its own row in a shared-time, single-column figure::

   gv_tools.graph.plot_mrr_time_height_quicklook(
       mrr2,
       ["MRR_Capital_Z", "MRR_RR", "MRR_LWC", "MRR_W"],
       output="../output/MRR2-01_2026-10-11_time-height.png",
       cmaps={
           "MRR_Capital_Z": "turbo",
           "MRR_RR": "turbo",
           "MRR_LWC": "viridis",
           "MRR_W": "coolwarm",
       },
       colorbar_bounds={
           "MRR_Capital_Z": (-10, 40),
           "MRR_RR": (0, 20),
           "MRR_LWC": (0, 3),
           "MRR_W": (-8, 2),
       },
       height_range_km=(0, 3),
   )

   gv_tools.graph.plot_mrr_time_height_quicklook(
       mrrpro,
       ["Ze", "VEL", "WIDTH", "RR"],
       output="../output/MRRPro-04_2026-10-11_time-height.png",
   )

   gv_tools.graph.plot_mrr_time_height_quicklook(
       postprocessed,
       ["reflectivity_factor", "radial_velocity", "spectrum_width"],
       output="../output/MRRPro-04_2026-10-11_moments.png",
       cmaps={
           "reflectivity_factor": "turbo",
           "radial_velocity": "coolwarm",
           "spectrum_width": "viridis",
       },
       height_range_km=(0, 3),
   )

Colormaps and colorbar bounds may be one setting for every panel or mappings
keyed by field name. Field labels, height and time ranges, colorbar location,
grid, title, figure size, DPI, and output path are also configurable. Invalid
or missing samples are white. MRR2 height is taken from ``MRR_H``; MRRPro
height is taken from its ``range`` coordinate. The quicklook requires a
fixed height grid. If the MRR2 gate heights change with time, split the
source by grid or explicitly regrid before plotting.

Options accepted by :func:`xarray.open_dataset` may be passed through when a
specific engine or decoding behavior is required:

.. code-block:: python

   dataset = gv_tools.io.read_mrr(inputs / "product.nc", decode_times=True)

Resource handling
-----------------

Uncompressed NetCDF results retain xarray's file-backed behavior. Close them
explicitly or use a context manager when finished. ZIP results are loaded into
memory and do not retain the archive handle.

Use :func:`gv_tools.io.read_radar` for scanning volumes. See :doc:`radar`.
