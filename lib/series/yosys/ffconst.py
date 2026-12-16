#!/usr/bin/env python3
"""Flip-flops that provably never leave their initial value become constants.

    ffconst.py <in.json> <out.json> [top] [--lib <verilog>]...

Yosys' opt_dff -sat proves flip-flops one at a time, so it cannot see that the
upper bits of `reg [23:0] counter = 0; ... if (counter >= 25000) counter <= 0;
else counter <= counter + 1;` stay 0: that only follows from all bits together.
Synplify finds it (sequential optimisation) and builds a 15-bit counter.

Method (Houdini): the candidates are all flip-flop bits with an init value.
Assume every candidate holds its init value, take one step and remove each
candidate that can then differ (yosys `sat`, counterexample); repeat until the
remaining set is inductive. Together with the initial state this proves the
set never changes. Clocks: `clk2fflogic` turns every flip-flop into a sampled
one whose clock is a free input, so each flip-flop may or may not take its
edge in a step: all interleavings of all clocks and asynchronous controls are
covered. Inputs are free. The proven bits get D = init (any clock enable or
reset that could change them is then dead, too); opt_dff removes them later.
Input: yosys write_json after proc/flatten/opt (no processes). The modified
design is written as JSON for read_json.
"""
import json
import re
import subprocess
import sys
import tempfile
import os

FF_TYPES = {"$dff", "$dffe", "$sdff", "$sdffe", "$sdffce", "$adff", "$adffe",
            "$aldff", "$aldffe", "$dffsr", "$dffsre", "$ff"}


def bitname(names, b):
    """a name yosys' sat accepts for net bit b: wire[index]"""
    return names[b]


def save(d, out):
    """write the JSON for read_json in a second yosys run. That run numbers its new $auto$
    names from 1 again (Yosys 0.33 has no autoidx command), so the generated names of this
    design get a suffix that new names (ending in $<number>) never have."""
    for mod in d["modules"].values():
        for key in ("cells", "netnames"):
            mod[key] = {(n + "$ffc" if n.startswith("$") else n): v for n, v in mod.get(key, {}).items()}
    json.dump(d, open(out, "w"))


def main():
    argv, libs = [], []
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--lib":
            libs.append(next(it))
        else:
            argv.append(a)
    sys.argv[1:] = argv
    # cell libraries (blackboxes) for cells the design instantiates; their outputs are free in the
    # proof (sat -ignore_unknown_cells), which over-approximates them
    rd = "".join("read_verilog -lib -specify \"%s\"\n" % l for l in libs)
    inp, out = sys.argv[1], sys.argv[2]
    d = json.load(open(inp))
    top = sys.argv[3] if len(sys.argv) > 3 else next(
        m for m, v in d["modules"].items() if v.get("attributes", {}).get("top"))
    mod = d["modules"][top]

    # net bit -> a wire[index] name (public names first) and its init value
    names, init, width = {}, {}, {}
    for nn, net in sorted(mod["netnames"].items(), key=lambda kv: (kv[0].startswith("$"), kv[0])):
        bits = net["bits"]
        width[nn] = len(bits)
        iv = net.get("attributes", {}).get("init")
        if iv is not None:
            iv = iv[::-1] if isinstance(iv, str) else format(int(iv), "0%db" % len(bits))[::-1]
        for i, b in enumerate(bits):
            if isinstance(b, int):
                names.setdefault(b, "%s[%d]" % (nn if not nn.startswith("$") else nn, i))
                if iv is not None and i < len(iv) and iv[i] in "01":
                    init.setdefault(b, iv[i])

    cand = {}           # Q bit -> (cell, index of the bit in Q)
    for cn, c in mod["cells"].items():
        if c["type"] in FF_TYPES:
            for i, b in enumerate(c["connections"]["Q"]):
                if isinstance(b, int) and b in init:
                    cand[b] = (cn, i)
    if not cand:
        save(d, out)
        print("ffconst: no flip-flops with an init value")
        return

    tmp = tempfile.mkdtemp()
    sig = lambda b: names[b]    # yosys commands split at spaces and ignore quotes: wire[index]

    rounds = 0
    while cand:
        rounds += 1
        args = " ".join("-set-at 1 %s 1'b%s -prove %s 1'b%s -show %s" % (sig(b), init[b], sig(b), init[b], sig(b))
                        for b in cand)
        script = os.path.join(tmp, "s.ys")
        with open(script, "w") as f:
            # clk2fflogic: every clock a free input; no init values: step 1 is any state with the
            # candidates at their init value (induction step, not a simulation from reset)
            f.write(rd + "read_json \"%s\"\nhierarchy -top %s\nclk2fflogic\nopt_clean\nsetattr -unset init w:*\n" % (inp, top))
            f.write("sat -ignore_unknown_cells -seq 2 -prove-skip 1 %s %s\n" % (args, top))
        r = subprocess.run(["yosys", "-s", script], capture_output=True, text=True)
        log = r.stdout + r.stderr
        if r.returncode == 0 and "SAT proof finished - no model found: SUCCESS!" in log:
            break
        if "SAT proof finished - model found: FAIL!" not in log:
            sys.exit("ffconst: unexpected yosys output\n" + log[-3000:])
        # counterexample: drop every candidate that is not at its init value in step 2. sat -show
        # prints a wire, a bit or a slice per row ("\w", "\w [3]", "\w [7:2]"), MSB first
        step2 = {}
        for line in log.splitlines():
            m = re.match(r"\s+2 (\S+)(?: \[(\d+)(?::(\d+))?\])?\s+\S+\s+\S+\s+([01x]+)$", line)
            if not m:
                continue
            w, hi, lo, v = m.groups()
            w = w[1:] if w.startswith("\\") else w
            hi = int(hi) if hi is not None else width[w] - 1
            lo = int(lo) if lo is not None else (hi if m.group(2) is not None else 0)
            for k, ch in enumerate(reversed(v)):
                step2["%s[%d]" % (w, lo + k)] = ch
        drop = {b for b in cand if step2.get(names[b], init[b]) != init[b]}
        if not drop:
            sys.exit("ffconst: proof failed but no candidate changed in the model\n" + log[-3000:])
        for b in drop:
            del cand[b]

    # independent check of the result: base case from the init values + induction (sat -tempinduct)
    if cand:
        args = " ".join("-prove %s 1'b%s" % (sig(b), init[b]) for b in cand)
        with open(script, "w") as f:
            f.write(rd + "read_json \"%s\"\nhierarchy -top %s\nclk2fflogic\nopt_clean\n" % (inp, top))
            f.write("sat -ignore_unknown_cells -tempinduct -maxsteps 2 %s %s\n" % (args, top))
        r = subprocess.run(["yosys", "-s", script], capture_output=True, text=True)
        if r.returncode != 0 or "SUCCESS" not in r.stdout:
            sys.exit("ffconst: final induction check failed\n" + (r.stdout + r.stderr)[-3000:])

    # proven: D = init
    per_cell = {}
    for b, (cn, i) in cand.items():
        mod["cells"][cn]["connections"]["D"][i] = init[b]
        per_cell.setdefault(cn, []).append(names[b])
    save(d, out)
    print("ffconst: %d flip-flop bit(s) constant (%d SAT rounds)" % (len(cand), rounds))
    for cn, ns in sorted(per_cell.items()):
        print("  " + ", ".join(sorted(ns)))


if __name__ == "__main__":
    main()
