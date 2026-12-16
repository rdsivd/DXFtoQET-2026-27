<<<<<<< HEAD
# DXF → QElectroTech Converter (Python/PySide6)

## Status
This is a **first functional implementation / beta**, not a validated replacement
for the original C++ application. It has not been tested in the target QET version.

## Install
Python 3.10+ required, on Windows or Linux:

    python -m venv .venv
    # Windows: .venv\Scripts\activate
    # Linux: source .venv/bin/activate
    python -m pip install -e '.[test]'
    python -m dxfqet.main

Run tests:

    python -m pytest -q

Build a distributable binary on the corresponding OS using scripts/build_windows.bat
or scripts/build_linux.sh. PyInstaller builds are OS-specific and are not prebuilt here.

## Included
- Multi-file and folder batch queue; optional recursive folder scan.
- Nested DXF INSERT handling, MINSERT, translation, rotation, scaling and mirroring
  via ezdxf virtual entities, with depth and circular reference guards.
- Normalized 2D geometry and QET `.elmt` XML export.
- Interactive pan/zoom preview in DXF and QET coordinate modes.
- Progress bar, per-file warnings, error isolation, persistent log export.
- Unit tests for QET XML and generated nested-block DXF fixtures.

## Known limitations / pending work
- Actual compatibility with the **specific QElectroTech elements commit** supplied
  by the user has NOT been verified. The exporter uses common documented QET XML
  primitives. Test the resulting files in the installed QET editor before production.
- No terminals, electrical metadata or dynamic text are inferred from DXF.
- No support for external XREF file resolution, complex dynamic block evaluation,
  dimensions, hatches, images, or all advanced DXF entities. Warnings are emitted.
- Curve approximations are polygonal; text alignment, font, width and rotation
  are not faithfully preserved. Preview is geometry-based, not QET-renderer-based.
- Preview does not yet have layer toggles, hotspot editing or true side-by-side comparison.
- Batch outputs with duplicate filenames from different folders are rejected.
- The UI is Dutch; errors originating from ezdxf may be English.
- Build scripts and nested DXF integration tests require dependencies to be installed.
- The existing Qt C++ code has not been completely ported; this is a new implementation.

## Reference
https://github.com/qelectrotech/qelectrotech-elements/tree/c74a97a96baf055309b4976e2c2ce9506f621cb5/10_electric/10_allpole
=======
# DXFtoQET-2026-27

Program converts dxf files into QET elmt files

Pre versionfor converting dxf project files to qet project files

<img width="1256" height="865" alt="image" src="https://github.com/user-attachments/assets/16187511-7b60-401a-b104-566ecd39a39b" />
>>>>>>> origin/main
