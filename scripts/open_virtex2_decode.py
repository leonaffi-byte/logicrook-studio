# SPDX-License-Identifier: MPL-2.0
"""Recover Virtex-II pad functions and their driving logic from configuration frames."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_spartan3_decode import Image3, Index3
from open_virtex_decode import need


class Image(Image3):
    def __init__(self, grid, frames):
        self.grid, self.frames, self.db, self.loose = grid, frames, grid.db, None
        self.classes = {k: Index3(grid.db["tiles"][k]) for k in {t.kind for t in grid.tiles}}
        self.values, self.touched, self.cells, self.queue, self.pads = {}, {}, {}, [], {}
        self.found, self.inputs, self.settings, self.memory = {}, set(), {}, set()
        self.inverted = {w % grid.count for index in self.classes.values() for w in index.invert}
        self.logic = {(t.col, t.row): t for t in grid.tiles if t.kind == "CLB"}
        self.place = grid.pads
        self.pad_of = {(id(ioi), logic): name for name, (_, _, ioi, logic) in self.place.items()}
        for name in self.place:
            self.outputs(name)
        while self.queue:
            name, build, *rest = self.queue.pop()
            self.cells[name] = build(*rest)

    def start(self, tile, bel):
        if self.attribute(tile, bel, "CYINIT") == "BX":
            return self.input(tile, bel, "BX")
        number = int(bel[6])
        below = tile if number & 1 else self.logic.get((tile.col, tile.row - 1))
        need(below, f"{tile} {bel}: no slice below the carry input")
        return self.carry(below, f"SLICE[{number ^ 1}]", "G")

    def wide(self, tile, bel, kind):
        if kind == "F5":
            return super().wide(tile, bel, kind)
        number = int(bel[6])
        other = self.logic.get((tile.col, tile.row + 1)) if number == 3 else tile
        need(other, "wide multiplexer reaches outside the array")
        a, b, inner = [(0, 1, "F5"), (0, 2, "FX"), (2, 3, "F5"), (1, 1, "FX")][number]
        first, second = (self.later(f"X{t.col}Y{t.row}.SLICE[{k}].{inner}", self.wide, t, f"SLICE[{k}]", inner)
                         for t, k in ((tile, a), (other, b)))
        return "MUXF6", {"own": first, "other": second, "S": self.input(tile, bel, "BY")}

    def memory_half(self, tile, bel, half):
        # Unlike Spartan-3, every slice has the RAM controls.
        writes = not self.attribute(tile, bel, "FF_SR_ENABLE")
        modes = {h: self.attribute(tile, bel, h + "_RAM_ENABLE") for h in "FG"}
        if writes or any(modes.values()):
            self.memory.add(f"X{tile.col}Y{tile.row}.{bel}")
        return bool(modes[half] or writes)

    def slice_output(self, tile, bel, pin):
        if pin in ("XB", "YB"):
            half = "F" if pin == "XB" else "G"
            need(self.attribute(tile, bel, pin + "MUX") == half + "CY", "unsupported shift output")
        if pin == "Y" and self.attribute(tile, bel, "GYMUX") == "SOPOUT":
            return self.sop(tile, bel)
        return super().slice_output(tile, bel, pin)

    def sop(self, tile, bel):
        return self.later(f"X{tile.col}Y{tile.row}.{bel}.SOPOUT", self.orcy, tile, bel)

    def orcy(self, tile, bel):
        # ORCY travels horizontally across RAM columns but stops at a processor.
        previous = "0"
        if self.attribute(tile, bel, "SOPEXTSEL") == "SOPIN":
            index, col = int(bel[6]), tile.col
            if index < 2:
                col -= 1
                while col in self.grid.ram:
                    col -= 1
            other = self.logic.get((col, tile.row))
            need(other, "sum-of-products chain outside the array")
            previous = self.sop(other, f"SLICE[{index ^ 2}]")
        return "ORCY", {"CI": self.carry(tile, bel, "G"), "I": previous}

    def leftovers(self):
        # Each null image was checked to have exactly zero in every frame, including
        # hard blocks. Clear only bits explained by the traced netlist.
        rest = list(self.frames)
        for tile in self.grid.tiles:
            if id(tile) in self.touched:
                self.grid.write(tile, self.grid.read(tile, rest) & ~self.touched[id(tile)], rest)
        return [(i, value) for i, value in enumerate(rest) if value]
