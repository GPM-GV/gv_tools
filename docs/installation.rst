Installation on macOS and Rocky Linux
=====================================

GV Tools requires Python 3.10 or newer. Use the Anaconda Python on your
target system. The GV Tools wheel is tagged ``py3-none-any`` and installs
on macOS and Rocky Linux. Pip resolves native dependencies separately for
the Python version and architecture on each machine.

Install the wheel
-----------------

Open ``tcsh`` in the directory containing the downloaded wheel. Keep the
bracketed extras quoted so ``tcsh`` passes them to pip literally.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   set WHEEL = ./gv_tools-0.71.0-py3-none-any.whl
   $PYTHON -m pip install "${WHEEL}[all]"
   $PYTHON -m pip check
   $PYTHON -c 'import gv_tools; print(gv_tools.__version__)'
   $PYTHON -m gv_tools.cli check --include radar --include plot --include notebook --include sounding

The import prints ``0.71.0``. If the wheel is under ``dist/``, include that
directory in ``WHEEL``. Use ``"$WHEEL"`` for the core package or append a
subset such as ``[netcdf,plot]``. See :doc:`dependencies` for the extras.

Install or build from source
----------------------------

Extract the ``gv_tools-0.71.0.tar.gz`` source archive and change into its
project directory before running these commands.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON -m pip install '.[all]'
   $PYTHON -m pip check

To produce a wheel and source distribution using a local checkout, install
the build frontend and the project dependencies for the HTML manual.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON -m pip install build '.[docs]'
   $PYTHON -m sphinx -W -b html -d docs/_build/doctrees docs docs/_build/html
   rsync -a docs/_build/html/ HTML/
   $PYTHON -m build --outdir dist
   $PYTHON tools/normalize_sdist.py dist/gv_tools-0.71.0.tar.gz

The final command strips the build machine's account metadata from the
source archive before release checksums are computed.

The source archive includes the offline manual, its Sphinx sources,
examples, and notebooks. The wheel provides the importable code, calibration
and class tables, and command entry points. Inspect the manual by opening
``HTML/index.html`` in a browser.

Install checks
--------------

``pip check`` verifies the installed packages against their dependency
metadata. The GV Tools checker reports the groups it inspects and exits
with a nonzero status on an unavailable or incompatible dependency. It
checks core and NetCDF dependencies by default. Pass ``--include`` for
each additional group you want to check.

``gv-tools`` and ``gv-tools-sounding`` are installed as console commands.
The documented ``$PYTHON -m ...`` forms select the Anaconda interpreter
even when its bin directory is absent from your shell search path.
