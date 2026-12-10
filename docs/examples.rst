Examples
========

The source archive contains the scripts below. Run these commands from
the extracted project directory in ``tcsh``. Replace the ``input/`` paths
with your matching files or directories.

Weather-station time series
---------------------------

The quickstart reads an AIO weather file or directory and saves an air
temperature time series. Install ``plot`` for the figure.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON examples/quickstart.py input/weather output/temperature.png

Post-processed MRRPro time-height panels
----------------------------------------

Supply an hourly directory, filename, or quoted glob matching the
post-processed MRRPro input. Install ``netcdf`` and ``plot``.
The script displays reflectivity factor, radial velocity, and spectrum
width. It adds the product's ``_mom`` or ``_spc`` suffix to the chosen
filename when required.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON examples/plot_postprocessed_mrr.py input/mrr-mom output/mrr.png \
     --maximum-height-km 3

GRIB2 Skew-T plot
-----------------

Pass a local GRIB2 pressure-profile file and choose the output image
format through its filename extension. Install the ``sounding`` extra.
The script accepts ``--latitude`` and ``--longitude`` together to choose
the nearest grid point and supports ``--no-parcel`` or ``--no-hodograph``.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON examples/plot_model_skewt.py input/profile.grib2 output/skewt.png \
     --latitude 37.94 --longitude -75.47

See :doc:`sounding` to obtain a profile through the configured provider.

RM60 precipitation quicklook
----------------------------

Run the bundled synthetic rain event, or supply a logger day directory.

.. code-block:: tcsh

   set PYTHON = ~/anaconda3/bin/python
   $PYTHON examples/plot_rm60_quicklook.py output/rm60_demo.png
   $PYTHON examples/plot_rm60_quicklook.py output/rm60.png --input input/RM60-1/2026/12/07 --unit RM60-1

See :doc:`rm60` for reporting intervals and plot options.
