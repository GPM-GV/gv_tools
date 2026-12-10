Notebooks
=========

The source archive keeps the notebooks in ``notebooks/``. They provide
portable demonstrations and accept user-selected data. Several demonstrations use synthetic inputs. The RM60 notebook reads
the selected logger date and time period from a mounted archive.

Install the companion wheel or the extracted source with the ``all`` extra
as shown in :doc:`installation`. Start JupyterLab from the project directory
using Anaconda Python and select the GV Tools kernel in the notebook.
The default radar demonstration omits Natural Earth borders and coastlines
so it can render on a fresh installation without downloading map data.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON -m ipykernel install --user --name gv-tools --display-name 'Python (GV Tools)'
   $PYTHON -m jupyterlab

To save a presentation copy with the daily figures embedded, execute the notebook
from the package directory.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   mkdir -p ../Output/notebooks
   $PYTHON -m nbconvert --to notebook --execute \
     --ExecutePreprocessor.kernel_name=gv-tools \
     --output-dir ../Output/notebooks notebooks/check_gv_tools.ipynb

.. list-table:: Notebook workflows
   :header-rows: 1

   * - Notebook
     - Demonstration
   * - ``check_gv_tools.ipynb``
     - Ingest and plot archive data in an independent cell for each instrument
   * - ``Parsivel_NASA_APU_Headers.ipynb``
     - APU native packet values and minute summaries from both SYNOP fields
   * - ``PIERS0034_Single_Packet_Daily_Ingest.ipynb``
     - PIERS packet ingest, minute header aggregation, and xarray conversion
   * - ``RM60_Ingest_and_Quicklook.ipynb``
     - Vaisala logger CSV ingest, native DSD classes, and a four-panel quicklook
   * - ``Ingest_WSR88D.ipynb``
     - Level II discovery, signature inspection, and ingest
   * - ``MRRPro_Postprocessed_Ingest_and_Display.ipynb``
     - Hourly collection ingest and configurable time-height panels
   * - ``Upper_Air_Sounding_Downloads.ipynb``
     - Model profile download and decoding or local profile plotting

Run the setup cell once, then run any instrument cell or the complete demo.
Set the archive mount in the setup cell or use
``setenv GV_TOOLS_ARCHIVE_ROOT /path/to/distro`` in tcsh before launching JupyterLab. The macOS default is
``/Volumes/PRF_Data/distro``. Each cell sets its station, inclusive date bounds,
and daily time window (start included, end excluded). Either date can be
``None`` for an open bound. Figures go to ``Output/check_gv_tools/YYYY-MM-DD``
in the workspace above the package.

Edit each ``day.plot(...)`` call to customize the figure. All plots support
a title, figure dimensions in inches and PNG resolution in dpi. The cells
show the options for wind roses, weather traces, tip counters, disdrometer
spectra, drop scatterplots, radar time–height panels and scanning-radar
color scales. The demo uses December 7, 2026 where the station has coverage.
The Met One and 2DVD cells use earlier archive dates. The scanning-radar cell
uses a CF/Radial volume included with ARM Py-ART.
The dedicated RM60 notebook writes to the workspace's ``Output/RM60/YYYY-MM-DD``.

For instrument data, set the source and output options described in each
notebook's configuration cell before running it. The upper-air notebook
requires a configured provider for the live download option. See
:doc:`sounding` for that configuration.
