Installation on macOS and Rocky Linux
=====================================

GV Tools requires Python 3.10 or newer. Use the Anaconda Python on your
target system. The GV Tools wheel is tagged ``py3-none-any`` and installs
on macOS and Rocky Linux. Pip resolves native dependencies separately for
the Python version and architecture on each machine.

Install the wheel
-----------------

Open ``tcsh`` at the root of the checkout or extracted source archive. Keep the
bracketed extras quoted so ``tcsh`` passes them to pip literally.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   set WHEEL = ./dist/gv_tools-0.74.0-py3-none-any.whl
   $PYTHON -m pip install "${WHEEL}[all]"
   $PYTHON -m pip check
   $PYTHON -c 'import gv_tools; print(gv_tools.__version__)'
   $PYTHON -m gv_tools.cli check --include radar --include plot --include notebook --include sounding

The import prints ``0.74.0``. For a standalone wheel download, set ``WHEEL`` to its
path. Use ``"$WHEEL"`` for the core package or append a subset such as ``[netcdf,plot]``. See :doc:`dependencies` for the extras.

Install or build from source
----------------------------

Extract ``gv_tools-0.74.0.zip`` or ``gv_tools-0.74.0.tar.gz`` and change into its
project directory before running these commands.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON -m pip install '.[all]'
   $PYTHON -m pip check

To produce a wheel and source distribution using a local checkout, install
the build frontend and the project dependencies for the HTML manual.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON -m pip install build wheel 'setuptools>=68' '.[docs]'
   $PYTHON -m sphinx -W -b html -d docs/_build/doctrees docs docs/_build/html
   rsync -a docs/_build/html/ HTML/
   $PYTHON tools/build_release.py
   $PYTHON tools/build_release.py --check

The release builder creates the wheel first, embeds it in the source
tarball and ZIP, removes archive owner information, and writes SHA-256 checksums for all three artifacts.
The final command verifies the distribution files against the project tree.

The source archive includes the release wheel in ``dist/``, the test suite,
the offline manual and its Sphinx sources, examples, and notebooks. The wheel
provides the importable code, calibration and class tables, and command entry
points. Inspect the manual by opening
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
