# Clock Edge

The LogicRook Studio mark is a rook containing a clock pulse. Use the complete logo with lettering for the project page, and the symbol alone for small controls.

| Surface | Full logo | Symbol |
|---|---|---|
| Light background | [Logo](logo-light.svg) | [Symbol](mark-light.svg) |
| Dark background | [Logo](logo-dark.svg) | [Symbol](mark-dark.svg) |
| Single ink | | [Ink](mark-ink.svg) or [white](mark-white.svg) |

The lettering is outlined Inter. The typeface [license](../fonts/Inter-OFL.txt) is included in the repository. The desktop icon uses the dark-background symbol on a navy tile.

## Regenerating resources

Edit the source SVGs above and keep the symbol in both wordmarks consistent. From the repository root, install the optional renderer in a Python environment and run the following commands.

```sh
python -m pip install resvg-py==0.5.0
python scripts/build_icons.py
python scripts/build_icons.py --check
```

Commit the exports alongside the source SVGs. Ordinary Cargo builds use the checked-in resources. Windows uses windres with the GNU toolchain or rc.exe with MSVC. Linux desktop installation uses app.png and macOS packaging uses app.icns. Regenerate the screenshots and [offline handbook](../../../docs/guide/maintain.md) after changing application artwork.
