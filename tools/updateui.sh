#!/bin/bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set -x

pyuic6  $SCRIPT_DIR/../qt/ElPartsMain.ui -o ElParts.py
pyuic6  $SCRIPT_DIR/../qt/AppsPathSetup.ui -o ElAppPathWnd.py
pyuic6  $SCRIPT_DIR/../qt/ElLogWnd.ui -o ElLogWnd.py
pyuic6  $SCRIPT_DIR/../qt/ElHdrEditWnd.ui -o ElHdrEditWnd.py
pyuic6  $SCRIPT_DIR/../qt/ElPluginsWnd.ui -o ElPluginsWnd.py
pyuic6  $SCRIPT_DIR/../qt/ElUnitsWnd.ui -o ElUnitsWnd.py
pyuic6  $SCRIPT_DIR/../qt/ElMarketsWnd.ui -o ElMarketsWnd.py
pyuic6  $SCRIPT_DIR/../qt/ElOrderWnd.ui -o ElOrderWnd.py
#pyuic5  qt/ElPartAddDialog.ui -o ElPartAddDialog.py
#pyuic5  qt/ElPartHeaders.ui -o ElPartHeaders.py
#pyuic5  qt/ElAddTypeDlg.ui -o ElAddTypeDlg.py

pyside6-rcc  $SCRIPT_DIR/../qt/resources.qrc -o $SCRIPT_DIR/../resources.pyx
cat $SCRIPT_DIR/../resources.pyx | sed 's/PySide6/PyQt6/' > $SCRIPT_DIR/../resources.py
