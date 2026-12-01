#!/bin/tcsh -f
set SCRIPT = "$0"
if ("$SCRIPT" !~ /*) set SCRIPT = "$cwd/$SCRIPT"
set PACKAGE_DIR = "$SCRIPT:h"
set PYTHON = "$HOME/anaconda3/bin/python"
set WHEEL = "$PACKAGE_DIR/dist/gv_tools-0.71.0-py3-none-any.whl"
set EXTRAS = ""

if ($#argv > 2) then
    echo 'Usage: tcsh INSTALL.tcsh [wheel-file [extras]]'
    exit 2
endif
if ($#argv >= 1) then
    set WHEEL = "$argv[1]"
endif
if ($#argv == 2) then
    set EXTRAS = "[$argv[2]]"
endif

if (! -x "$PYTHON") then
    echo "Anaconda Python is missing: $PYTHON"
    exit 1
endif

if (! -e "$WHEEL") then
    echo "Missing release wheel: $WHEEL"
    exit 1
endif
"$PYTHON" -m pip install --upgrade "${WHEEL}${EXTRAS}"
if ($status != 0) exit 1
"$PYTHON" -c 'import gv_tools; print(gv_tools.__version__)'
