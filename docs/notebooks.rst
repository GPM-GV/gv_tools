Notebooks
=========

The source archive keeps the notebooks in ``notebooks/``. They provide
portable demonstrations and accept user-selected data. The default
demonstrations use synthetic inputs for reproducibility. Those inputs
illustrate file decoding, output structure, and plotting.

Install the companion wheel or the extracted source with the ``all`` extra
as shown in :doc:`installation`. Start JupyterLab from the project directory
using Anaconda Python and select the GV Tools kernel in the notebook.
The default radar demonstration omits Natural Earth borders and coastlines
so it can render on a fresh installation without downloading map data.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON -m ipykernel install --user --name gv-tools --display-name 'Python (GV Tools)'
   $PYTHON -m jupyterlab

A non-interactive run can write an executed copy to a separate directory.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   mkdir -p output/notebooks
   $PYTHON -m nbconvert --to notebook --execute \
     --ExecutePreprocessor.kernel_name=gv-tools \
     --output-dir output/notebooks notebooks/check_gv_tools.ipynb

.. list-table:: Notebook workflows
   :header-rows: 1

   * - Notebook
     - Demonstration
   * - ``check_gv_tools.ipynb``
     - Instrument reader and plotting checks
   * - ``Parsivel_NASA_APU_Headers.ipynb``
     - APU native packet values and minute summaries from both SYNOP fields
   * - ``PIERS0034_Single_Packet_Daily_Ingest.ipynb``
     - PIERS packet ingest, minute header aggregation, and xarray conversion
   * - ``Ingest_WSR88D.ipynb``
     - Level II discovery, signature inspection, and ingest
   * - ``MRRPro_Postprocessed_Ingest_and_Display.ipynb``
     - Hourly collection ingest and configurable time-height panels
   * - ``Upper_Air_Sounding_Downloads.ipynb``
     - Model profile download and decoding or local profile plotting

For instrument data, set the source and output options described in each
notebook's configuration cell before running it. The upper-air notebook
requires a configured provider for the live download option. See
:doc:`sounding` for that configuration.
