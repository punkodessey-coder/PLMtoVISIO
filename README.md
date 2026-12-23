# PLMtoVISIO

Windows desktop diagram editor with an editable vector canvas, local PLM catalogue/link browser, 3D projection workflow and VSDX/SVG export. Microsoft Visio is not required to run the application.

## Run from source
- Install 64-bit Python 3.11.
- Run `pip install -r requirements.txt`.
- Run `python main.py`.

## Current capabilities
- Canvas with selection, move, resize, rectangle, ellipse, line and text tools.
- Grid, zoom, fit-to-page, project save/open (`.plmv`).
- Local CSV catalogue and saved PLM card links.
- STL/OBJ/PLY/GLB mesh projection to editable 2D line segments.
- STEP/IGES conversion through a locally installed FreeCAD command-line executable.
- VSDX and SVG export.

## Союз-PLM integration
A live server-side search connector is not configured yet. The local catalogue supports CSV records (`name,designation,url`) and direct links. A real authenticated integration needs the deployed Союз-PLM version, approved API/SDK access, and authentication details; credentials must not be committed to this repository.

## Windows build
GitHub Actions workflow **Windows 11 build** runs on relevant pushes to `main` and can be launched manually from Actions. The resulting `PLMtoVISIO-Windows-x64.zip` is published as a workflow artifact.
