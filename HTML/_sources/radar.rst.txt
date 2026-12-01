Scanning radar
==============

Use :func:`gv_tools.io.inspect_radar` to see the file family and reader
selected from its signature. Use :func:`gv_tools.io.read_radar` to read the
volume. Each returns one object for one selected file or a list for multiple
files. Supply an absolute path to a file or directory, or a sequence of
these. When working with a directory, provide only scanning radar volumes.

.. list-table:: Scanning-radar routing
   :header-rows: 1

   * - File contents
     - Default ARM Py-ART reader
   * - Archive II NEXRAD / WSR-88D
     - ``read_nexrad_archive``
   * - SIGMET / IRIS such as NASA ``np1`` volumes
     - ``read_sigmet``
   * - CF/Radial NetCDF such as NPOL1 volumes
     - ``read_cfradial``
   * - Universal Format (UF)
     - ``read_uf``

Gzip, bzip2, and single-file ZIP containers are supported. The NetCDF
signature selects the CF/Radial reader, which validates its contents during
ingest. Pass Py-ART keyword options through ``read_radar``. For IRIS or
CF/Radial, ``XRADAR=True`` reads an xradar DataTree and converts it to a
Py-ART Radar object. NEXRAD Level II and UF use Py-ART with a warning when
``XRADAR=True`` is requested. The xradar route ignores the Py-ART-specific
``file_field_names`` option and emits a warning.

.. code-block:: python

   from pathlib import Path

   import gv_tools

   source = Path("input/radar-volume").resolve()
   print(gv_tools.io.inspect_radar(source))
   radar = gv_tools.io.read_radar(source)
   print(radar.fields.keys())
   gv_tools.graph.plot_radar_ppi_quicklook(radar, "output/ppi.png", sweep=0)

Use ``plot_radar_ppi_quicklook`` for the horizontal sweep display and
``plot_radar_rhi_quicklook`` for the vertical range-height display. Select
the sweep and field or use each plot's defaults. See :doc:`api/graph` for
color scales, display ranges, map options, and figure keywords. RHI titles
use the circular mean azimuth of the plotted rays. For a PPI without
Natural Earth feature downloads, pass both ``add_map_features=False``
and ``add_borders=False``. The ingest notebook also covers local-file
discovery.
