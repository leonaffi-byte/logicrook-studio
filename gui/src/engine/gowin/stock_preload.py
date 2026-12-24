# SPDX-License-Identifier: MPL-2.0
"""Single-use OSS CAD Suite worker. Use the suite's own decoder and writer."""
from functools import lru_cache
import gc
from importlib import resources
import sys

from apycula import gowin_pack as ap

# Same path as Device.__init__. A cache miss still uses the original decoder.
# This worker never sees another build and reads the route only after commit.
ap.load_chipdb = lru_cache(maxsize=1)(ap.load_chipdb)
with resources.as_file(resources.files("apycula") / (sys.argv[2] + ".msgpack.xz")) as path:
    gc.disable()
    try:
        ap.load_chipdb(path)
        gc.freeze()
    finally:
        gc.enable()

if sys.stdin.buffer.read(1) != b"1":
    sys.exit(1)
sys.exit(ap.main())
