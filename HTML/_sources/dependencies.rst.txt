Dependencies
============

The core installation requires NumPy, pandas, python-dateutil, and xarray.
Install optional groups for the workflows you use. The source distribution's
``pyproject.toml`` and the wheel metadata contain the version requirements.

.. list-table:: Optional dependency groups
   :header-rows: 1

   * - Extra
     - Purpose
     - Packages
   * - ``netcdf``
     - MRR files and NetCDF backends
     - h5netcdf, h5py, SciPy
   * - ``plot``
     - Matplotlib time-series figures and instrument quicklooks
     - Matplotlib
   * - ``radar``
     - Scanning-radar ingest and map projections
     - ARM Py-ART, xradar, Cartopy
   * - ``notebook``
     - Notebook execution, editing, and visualization
     - JupyterLab, IPython kernel, Matplotlib
   * - ``sounding``
     - GRIB2 profile decoding and Skew-T figures
     - MetPy, cfgrib, ecCodes, Matplotlib
   * - ``docs``
     - Local HTML documentation build
     - Sphinx, PyData Sphinx Theme, MyST Parser
   * - ``test``
     - Unit test runner
     - pytest
   * - ``all``
     - All runtime workflows and notebooks
     - ``netcdf``, ``plot``, ``radar``, ``notebook``, and ``sounding``

Use :doc:`installation` for the commands. A NetCDF4/HDF5 workflow
should have h5netcdf 1.8 or newer. For an offline installation, make the
dependency distributions available for the target Python and platform.
The GV Tools wheel contains only GV Tools.
