GV Tools
========

GV Tools reads NASA GPM Ground Validation instrument data into pandas,
xarray, and Py-ART objects. It provides instrument quicklooks, Parsivel
drop-size distributions and moments, tipping-bucket rainfall, scanning
radar plots, and operational model profiles and Skew-T plots.

.. code-block:: python

   from pathlib import Path

   import gv_tools

   parsivel = gv_tools.io.read_parsivel(Path("input/parsivel").resolve())

.. toctree::
   :maxdepth: 2

   installation
   dependencies
   userguide
   supported-instruments
   parsivel
   rm60
   mrr
   radar
   sounding
   notebooks
   examples
   api/index
   architecture
   metadata

Indices
-------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
