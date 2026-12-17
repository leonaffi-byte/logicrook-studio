"""Regenerate the subset WOFF2 web fonts from the application fonts.

Needs fonttools and brotli (pip install fonttools brotli). Run this after the
fonts in gui/assets/fonts change, then commit website/src/fonts. The website
build itself only copies the committed files.
"""
from pathlib import Path

from fontTools import subset

project = Path(__file__).resolve().parent
source = project.parent / "gui/assets/fonts"
target = project / "src/fonts"
target.mkdir(exist_ok=True)

# Basic Latin, Latin-1, general punctuation, arrows, minus and the euro sign.
RANGE = "U+0020-007E,U+00A0-00FF,U+2010-2027,U+2030-203A,U+20AC,U+2190-2193,U+2212,U+2264-2265"
# HDL operators such as <= and != must stay as typed, so the code font drops its ligatures.
FEATURES = {"Inter-Regular": "kern,calt,ccmp,locl,mark,mkmk", "Inter-SemiBold": "kern,calt,ccmp,locl,mark,mkmk",
            "JetBrainsMono-Regular": "ccmp,locl,mark,mkmk"}

for name, features in FEATURES.items():
    out = target / f"{name}.woff2"
    subset.main([str(source / f"{name}.ttf"), f"--unicodes={RANGE}", f"--layout-features={features}",
                 "--flavor=woff2", "--no-hinting", "--desubroutinize", f"--output-file={out}"])
    print(out.name, out.stat().st_size, "bytes")
