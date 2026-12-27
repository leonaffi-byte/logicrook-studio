# SPDX-License-Identifier: MPL-2.0
"""bin/fpgaflow and the scripts of the flow, run as a user runs them. Small stand-ins take the place of Yosys, nextpnr and the other tools, so no toolchain is
needed: they read their arguments as the real ones do and note what they were asked to do. The readers of design.cfg are also tested on Windows (Git Bash)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the flow scripts run on Linux")


def _load_fpgaflow():
    loader = importlib.machinery.SourceFileLoader("fpgaflow_cli_scripts", str(ROOT / "bin/fpgaflow"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


FPGAFLOW = _load_fpgaflow()
BASH = next((b for b in (os.environ.get("TEST_BASH"), r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")) if b and Path(b).is_file()), None)

# ---------------------------------------------------------------------------
# 1. design.cfg: scripts/env.sh and bin/fpgaflow read it alike, and as `source` did
# ---------------------------------------------------------------------------

BASE = 'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n'
ENV_OPTS = "--from-env"  # PNR_OPTS in the environment

# a line, the value of its key
ACCEPTED = [
    ("TOP=mod_2", "mod_2"),
    ("  \tTOP='mod_2'\t#$(x) \"", "mod_2"),
    ("FREQ=50.5\t# MHz (target; note)", "50.5"),
    ("FREQ=.5", ".5"),
    ("FREQ=50.", "50."),
    ("FREQ=5e1", "5e1"),
    ("CHECK_RST=40\t# cycles", "40"),
    ("CHECK_CYCLES=100", "100"),
    ("CHECK_RST_EVERY=7", "7"),
    ("CHECK=skip", "skip"),
    ("TB=lib/tb/tb_multi_rv.v", "lib/tb/tb_multi_rv.v"),
    ("SRCS=a.v", "a.v"),
    ("SRCS='*.v rtl/b[0].v'", "*.v rtl/b[0].v"),
    ("SRCS=\"a.v\t../common/b.v /abs/c.v D:/d.v uart@9600.v ~e.v f,g=h+.v it's.v (i).v j!#%&.v gr\u00f6\u00dfe.v \udcf6.v\"",
     "a.v\t../common/b.v /abs/c.v D:/d.v uart@9600.v ~e.v f,g=h+.v it's.v (i).v j!#%&.v gr\u00f6\u00dfe.v \udcf6.v"),
    ('PNR_OPTS="--ignore-loops --slack_redist_iter 3"', "--ignore-loops --slack_redist_iter 3"),
    ('PNR_OPTS="${PNR_OPTS:-} --pcf-allow-unconstrained"', ENV_OPTS + " --pcf-allow-unconstrained"),
    ('PNR_OPTS="${PNR_OPTS:-}"', ENV_OPTS),
    ('PNR_OPTS=--one\nPNR_OPTS="${PNR_OPTS:-} --two"', "--one --two"),
    ('FLOW_CLOCKS="clk=50 u_core.clk_div=400 u_pll/clk_o=100.5 gen[0].c:1=.5"', "clk=50 u_core.clk_div=400 u_pll/clk_o=100.5 gen[0].c:1=.5"),
    ('SYNTH_EXTRA="-abc9 -dff"', "-abc9 -dff"),
    ('CHECK_IGNORE="vox_out_rxd_p led[0]"', "vox_out_rxd_p led[0]"),
    ('YOSYS_PRE="read_verilog -lib ../../tests/hardip/cells_extra.v;"\t# cells', "read_verilog -lib ../../tests/hardip/cells_extra.v;"),
    ("YOSYS_PRE='hierarchy -top top; flatten; setattr -set BEL \"X22/Y13/MULT18_0\" c:m0.m;; delete t:$dlatch ; opt'",
     'hierarchy -top top; flatten; setattr -set BEL "X22/Y13/MULT18_0" c:m0.m;; delete t:$dlatch ; opt'),
    *((f'{key}=""', "") for key in ("CLK", "FREQ", "TB", "PNR_OPTS", "FLOW_CLOCKS", "SYNTH_EXTRA", "CHECK_IGNORE", "YOSYS_PRE", "CHECK_RST")),
    *((f"{key}=", "") for key in ("SPEED", "YFAM", "PNR_OPTS")),
]
# the same, where `source` would do something else: a $ in a Verilog name, a key the flow does not know
ACCEPTED_ONLY_HERE = [
    ('TOP="a$b"', "a$b"),
    ("CLK=clk$x", "clk$x"),
    ('FLOW_CLOCKS="u_pll.$glb_clk=50"', "u_pll.$glb_clk=50"),
    ("OBJECTIVE=balanced", None),
    ("BOARD='Alchitry Cu'", None),
    ("lower_case=1", None),
    ('LD_PRELOAD="/tmp/evil.so"', None),
    ("OTHER=$(touch {canary}); touch {canary}", None),
]
REFUSED = [
    "TOP=$(touch {canary})",
    "TOP=`touch {canary}`",
    "TOP=top; touch {canary}",
    "TOP=top;touch {canary}",
    "TOP=x touch {canary}",
    "TOP= touch {canary}",
    'TOP="top"#$(touch {canary})',
    'TOP="top"$(touch {canary})',
    "\f#$(touch {canary})",
    "CLK=clk\r#$(touch {canary})",
    "TOP=top\\",
    "TOP='top",
    'TOP="top|id"',
    'TOP="a b"',
    "TOP=1top",
    "TOP=(a b)",
    "TOP=top&",
    "TOP=~",
    "TOP=",
    "TOP",
    "touch {canary}",
    "export EVIL=1",
    "PATH+=x",
    'CLK="$(touch {canary})"',
    "DEVICE=-x",
    'DEVICE="hx1k --run"',
    "FREQ=fast",
    'FREQ="50 60"',
    "FREQ=0x10",
    "FREQ=nan",
    "CHECK_RST=-1",
    "CHECK_RST=1.5",
    'TB="a\x1bb"',
    "TB=~/tb.v",
    'SRCS=""',
    'SRCS=" "',
    'SRCS="-f x.v"',
    'SRCS="a.v;exec"',
    'SRCS="a.v #b.v"',
    'SRCS="$HOME/a.v"',
    "SRCS='$a.v'",
    "SRCS='a\"b.v'",
    "SRCS='a\\b.v'",
    'SRCS="a.v \\\nb.v"',
    "SRCS=~/a.v",
    "SRCS={{a,b}}.v&",
    *(f'SRCS="a.v {f}"' for f in ("x.vpi", "x.cpp", "x.c", "x.o", "x.so", "x.v.vpi", "x", "lib.a", "x.vlt", "./v")),
    'PNR_OPTS="$PNR_OPTS --x"',
    'PNR_OPTS="${{PNR_OPTS:-$(touch {canary})}} --x"',
    'PNR_OPTS="${{PNR_OPTS:-}}--x"',
    "PNR_OPTS='${{PNR_OPTS:-}} --x'",
    'PNR_OPTS="--write /tmp/x.json"',
    'PNR_OPTS="--foo; id"',
    *(f'PNR_OPTS="{o}"' for o in ("x.py", "--seed 1 x.py", "--ignore-loops x.py", "--seed=1 x.py", "-- x.py", "-- --x.py", "- x.py", "--log --device x.py", "-l --device x.py", "--seed --log", "--log", "--on-failure=x.py", "--placer-heap-export x.py")),
    *(f'PNR_OPTS="--seed 1 {o}"' for o in ("--run x.py", "--run=x.py", "--ru x.py", "--pre-pack x.py", "--pre-pl x.py", "--post-route x.py")),
    'SYNTH_EXTRA="-abc9; exec -- id"',
    'SYNTH_EXTRA="-dff -exe id"',
    *(f'SYNTH_EXTRA="-dff {o} notes.txt"' for o in ("-blif", "-edif", "-json", "-vlog", "-script", "-o", "-f", "-a")),
    'SYNTH_EXTRA="-abc9 ../notes.txt"',
    'FLOW_CLOCKS="$(touch {canary})=50"',
    'FLOW_CLOCKS="$(id)=50"',
    'FLOW_CLOCKS="clk=fast"',
    'FLOW_CLOCKS="clk"',
    'CHECK_IGNORE="a;b"',
    'CHECK_IGNORE="led[x]"',
    *(f'YOSYS_PRE="{c}"' for c in (
        "exec -- touch {canary};", " exec -- id", "!id", "abc -exe /bin/sh", "abc9 -exe /bin/sh", "tee -o /tmp/x stat", "log -f /tmp/x", "write_file /tmp/x",
        "script x.ys", "techmap -map x.v", "read_verilog a.v; exec -- id", "read_verilog a.v ;; ; write_json x", "delete #", "; !id")),
    "YOSYS_PRE='read_verilog \"a b.v\"; opt'",
    "YOSYS_PRE='read_verilog \"a.v\"x; opt'",
]
KEYS = sorted(FPGAFLOW.CFG_FORMS)

BATCH = r"""
source "$1/scripts/env.sh" > /dev/null 2>&1; set -u; how=$2; keys=$3
while IFS= read -r d <&3; do
	unset $keys; PNR_OPTS=@ENV@
	if [ "$how" = source ]; then source "$d/design.cfg"; echo "status 0"; else read_design_cfg "$d" TOP DEVICE PACKAGE SRCS 2>&1; echo "status $?"; fi
	for k in $keys; do [ -z "${!k+x}" ] || printf '%s=%s\n' "$k" "${!k}"; done
	echo "end"
done 3< "$4"
""".replace("@ENV@", ENV_OPTS)


def bash_values(folders, how, tmp_path):
    """[(status, {key: value}, messages)] of each folder's design.cfg, by read_design_cfg or by `source`"""
    if not BASH:
        pytest.skip("bash not available")
    (tmp_path / "list").write_text("".join(d.as_posix() + "\n" for d in folders), encoding="utf-8", newline="\n")
    r = subprocess.run([BASH, "-c", BATCH, "bash", ROOT.as_posix(), how, " ".join(KEYS), (tmp_path / "list").as_posix()], capture_output=True)
    blocks = r.stdout.decode("utf-8", "surrogateescape").split("\nend\n")
    assert blocks.pop() == "" and len(blocks) == len(folders), r.stderr
    out = []
    for block in blocks:
        head, _, tail = block.partition("status ")
        status, *values = tail.split("\n")
        out.append((int(status), dict(v.split("=", 1) for v in values), head.strip("\n")))
    return out


def python_values(folder, capsys):
    try:
        cfg = FPGAFLOW.read_cfg(str(folder))
        status = 0
    except SystemExit as e:
        cfg, status = {}, e.code
    return status, cfg, capsys.readouterr().err.removeprefix("fpgaflow: ").strip("\n")


@pytest.fixture
def cases(tmp_path, monkeypatch):
    monkeypatch.setenv("PNR_OPTS", ENV_OPTS)
    canary = tmp_path / "canary"

    def make(texts):
        folders = []
        for i, text in enumerate(texts):
            folders.append(tmp_path / str(i))
            folders[-1].mkdir()
            (folders[-1] / "design.cfg").write_bytes(text.encode("utf-8", "surrogateescape"))
        return folders

    make.canary = canary
    yield make
    assert not canary.exists()


def same_message(a, b):
    """the text after the file name, which the two readers spell differently on Windows"""
    return a.rpartition("design.cfg:")[2] == b.rpartition("design.cfg:")[2]


def test_accepted_lines_have_the_value_source_gives(cases, tmp_path, capsys):
    texts = [BASE + line + "\n" for line, _ in ACCEPTED]
    here = [BASE + line.replace("{canary}", cases.canary.as_posix()) + "\n" for line, _ in ACCEPTED_ONLY_HERE]
    crlf = [t.replace("\n", "\r\n") for t in texts + here]
    bom = ["\ufeff" + t.rstrip("\n") for t in texts + here]  # as Windows editors save it, without a last line break
    folders = cases(texts + here + crlf + bom)
    ours = bash_values(folders, "read_design_cfg", tmp_path)
    lines = (ACCEPTED + ACCEPTED_ONLY_HERE) * 3
    for folder, (line, value), (status, got, message) in zip(folders, lines, ours):
        key = line.split("\n")[-1].strip().split("=")[0]
        assert status == 0, (line, message)
        assert got.get(key) == value, line
        python = python_values(folder, capsys)
        assert python[0] == 0, (line, python[2])
        assert {"PNR_OPTS": ENV_OPTS, **python[1]} == got, line
        assert same_message(python[2], message), line
        assert ("ignored: " + key in message) == (value is None), line
    for line, mine, theirs in zip(ACCEPTED, ours, bash_values(folders[: len(ACCEPTED)], "source", tmp_path)):
        assert mine[1] == theirs[1], line


def test_refused_lines_never_run_and_say_why(cases, tmp_path, capsys):
    lines = [line.replace("{canary}", cases.canary.as_posix()).replace("{{", "{").replace("}}", "}") for line in REFUSED]
    folders = cases([BASE + line + "\n" for line in lines])
    for folder, line, (status, _, message) in zip(folders, lines, bash_values(folders, "read_design_cfg", tmp_path)):
        assert status == 2, line
        python = python_values(folder, capsys)
        assert python[0] == 2, line
        assert "design.cfg" in message and same_message(python[2], message), line


def test_a_wildcard_does_not_bring_in_other_files(cases, tmp_path, capsys):
    """Icarus loads a .vpi file as a program, Verilator compiles a .cpp file"""
    folders = cases([BASE + f"SRCS='{p}'\n" for p in ("*", "*.v*", "rtl/*", "*.v", "rtl/*.[sS]?")])
    for folder in folders:
        (folder / "rtl").mkdir()
        for name in ("a.v", "b.vpi", "rtl/c.SV", "rtl/d.cpp"):
            (folder / name).write_text("")
    ours = bash_values(folders, "read_design_cfg", tmp_path)
    for folder, (status, _, message), other in zip(folders, ours, ("b.vpi", "b.vpi", "d.cpp", "", "")):
        python = python_values(folder, capsys)
        assert status == python[0] == (2 if other else 0), message
        assert same_message(python[2], message) and other in message, message


def test_every_design_of_the_repository_reads_as_source_does(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PNR_OPTS", ENV_OPTS)
    folders = sorted(p.parent for p in ROOT.glob("designs/*/design.cfg"))
    assert len(folders) > 100
    for folder, ours, theirs in zip(folders, bash_values(folders, "read_design_cfg", tmp_path), bash_values(folders, "source", tmp_path)):
        assert ours == (0, theirs[1], ""), folder
        assert {"PNR_OPTS": ENV_OPTS, **python_values(folder, capsys)[1]} == theirs[1], folder


def test_no_script_runs_design_cfg():
    """`source` or `.` on the file runs whatever a downloaded project has in it"""
    for path in [*ROOT.glob("scripts/*"), *ROOT.glob("results/*.sh"), *ROOT.glob("designs/**/*.sh"), *ROOT.glob("tests/**/*"), ROOT / "bin/fpgaflow"]:
        if path.suffix in (".sh", ".py", "") and path.is_file() and path != Path(__file__):
            text = path.read_text(encoding="utf-8", errors="replace")
            assert not re.search(r"""(^|[\s;&|("'])(source|\.)\s+["']?[^\s"']*(design\.cfg|\$c(on)?f(i)?g\b)""", text, re.M), path


# ---------------------------------------------------------------------------
# 2. the scripts themselves, on stand-ins for the tools
# ---------------------------------------------------------------------------

STAND_IN = r'''#!/usr/bin/env python3
"""yosys, nextpnr-*, icepack, ecppack, prjoxide, icetime, iverilog, vvp: note the call, write the files the options name"""
import glob, json, os, re, sys, time

tool, args = os.path.basename(sys.argv[0]), sys.argv[1:]


def note(**what):
    with open(os.environ["STAND_IN_LOG"], "a") as f:
        f.write(json.dumps({"tool": tool, "args": args, "cwd": os.getcwd(), **what}) + "\n")


def tokens(script):
    """as Yosys splits a script: at white space, a quoted name ends at a quote with white space or ; after it"""
    out, i = [], 0
    while True:
        while i < len(script) and script[i] in " \t\r\n":
            i += 1
        if i == len(script):
            return out
        end = i + 1
        if script[i] == '"':
            while end < len(script) and not (script[end - 1] == '"' and end > i + 1 and script[end] in " \t\r\n;"):
                end += 1
        while end < len(script) and script[end] not in " \t\r\n":
            end += 1
        out.append(script[i:end])
        i = end


def netlist(path, top, sources):
    text = "".join(open(s, errors="replace").read() for s in sources)
    ports = {n: {"direction": d, "bits": [i + 2]} for i, (d, n) in enumerate(re.findall(r"(input|output)\s+(?:reg\s+)?(\w+)", text))}
    nets = {n: {} for n in [*ports, *re.findall(r"// net (\S+)", text)]}
    with open(path, "w") as f:
        json.dump({"modules": {top or re.search(r"module\s+(\w+)", text)[1]: {"attributes": {"top": "1"}, "ports": ports, "cells": {}, "netnames": nets}}}, f)


def yosys(script):
    top, sources, command = None, [], []
    for t in tokens(script) + [";"]:
        command.append(t.rstrip(";"))
        if not t.endswith(";"):
            continue
        words, command = [w for w in command if w], []
        if not words:
            continue
        name, rest = words[0], [w[1:-1] if w[0] == '"' == w[-1] else w for w in words[1:]]
        if name[0] == "!" or name == "exec":
            note(ran=words)
        if "-top" in rest:
            top = rest[rest.index("-top") + 1]
        if name == "read_verilog" and "-lib" not in rest:
            for w in rest:
                if w[0] != "-":
                    found = glob.glob(w) or [w]
                    if not os.path.isfile(found[0]):
                        sys.exit("ERROR: Can't open input file `%s' for reading: No such file or directory" % w)
                    sources += found
        if "syntax error" in "".join(open(s, errors="replace").read() for s in sources):
            sys.exit("ERROR: syntax error")
        for option in ("-json", "-blif", "-edif"):
            if option in rest:
                netlist(rest[rest.index(option) + 1], top, sources)
        if name == "write_json":
            netlist(rest[0], top, sources)


note()
if tool == "yosys":
    print("Yosys 0.33 (stand-in)") if args == ["-V"] else yosys(args[args.index("-p") + 1])
elif tool.startswith("nextpnr"):
    if "--help" in args:
        sys.exit("--placer-refine-temp --ff-ofx")
    files, plain = {}, []
    for a in args:
        if plain and plain[-1] in ("--json", "--asc", "--textcfg", "--fasm", "--write", "--log", "--report", "--pcf", "--lpf", "--pdc"):
            files[plain.pop()] = a
        else:
            plain.append(a)
    if not os.path.isfile(files["--json"]):
        sys.exit("ERROR: Failed to open JSON file")
    if os.environ.get("STAND_IN_HANG"):
        time.sleep(100)
    for option, name in files.items():
        if option in ("--asc", "--textcfg", "--fasm", "--write", "--report"):
            with open(name, "w") as f:
                f.write(" ".join(plain) + "\n")
        elif option == "--log":
            with open(name, "w") as f:
                f.write("Info: Max frequency for clock 'clk': 100.00 MHz (PASS at 12.00 MHz)\n")
elif tool == "icetime":
    print("Total path delay: 10.00 ns (100.00 MHz)")
elif tool == "iverilog":
    open(args[args.index("-o") + 1], "w").close()
elif tool in ("icepack", "ecppack", "prjoxide"):
    with open(args[-2]) as f, open(args[-1], "w") as g:
        g.write(f.read())
'''
TOOLS = {"YOSYS": "yosys", "YOSYS_LATTICE": "yosys", "YOSYS_NEXUS": "yosys", "YOSYS_MACHXO": "yosys", "NEXTPNR": "nextpnr-ice40", "NEXTPNR_ECP5": "nextpnr-ecp5",
         "NEXTPNR_XO": "nextpnr-machxo2", "NEXTPNR_NEXUS": "nextpnr-nexus", "ICEPACK": "icepack", "ICETIME": "icetime", "ECPPACK": "ecppack", "PRJOXIDE": "prjoxide",
         "ICEBOX_VLOG": "icebox_vlog"}
TOP_V = "module top(input clk, input d, output reg q); always @(posedge clk) q <= d; endmodule\n"
PINS = {"pins.pcf": "set_io clk 21\nset_io d 22\nset_io q 23\nset_frequency clk 12\n"}
CFG = "TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nFREQ=12\nCLK=clk\n"
ICE40 = ["--device", "iCE40HX1K", "--package", "tq144"]


@pytest.fixture(scope="session")
def flow_root(tmp_path_factory):
    """the flow without scripts/env.local.sh, which puts the tools of this machine first. In a folder with a space: that must not matter"""
    root = tmp_path_factory.mktemp("root") / "the flow"
    shutil.copytree(ROOT / "scripts", root / "scripts", ignore=shutil.ignore_patterns("env.local.sh", "__pycache__"))
    (root / "bin").mkdir()
    shutil.copy(ROOT / "bin/fpgaflow", root / "bin")
    for d in ("lib", "tools", "tests", "designs"):
        (root / d).symlink_to(ROOT / d)
    return root


class Flow:
    def __init__(self, tmp, root):
        self.tmp, self.root, self.bin, self.log = tmp, root, tmp / "stand-ins" / "bin", tmp / "calls"
        self.bin.mkdir(parents=True)
        for name in {*TOOLS.values(), "iverilog", "vvp"}:
            (self.bin / name).write_text(STAND_IN)
            (self.bin / name).chmod(0o755)
        for cells in ("ice40", "ecp5", "lattice"):
            (tmp / "stand-ins/share/yosys" / cells).mkdir(parents=True)
            (tmp / "stand-ins/share/yosys" / cells / "cells_sim.v").write_text("")
        for d in ("home", "tmp", "p"):
            (tmp / d).mkdir()
        self.env = {**os.environ, **{k: str(self.bin / v) for k, v in TOOLS.items()}, "PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(tmp / "home"),
                    "TMPDIR": str(tmp / "tmp"), "FPGAFLOW_DB_DIR": str(tmp / "home/db"), "STAND_IN_LOG": str(self.log)}
        self.env.pop("PNR_OPTS", None)
        self.p = tmp / "p"

    def project(self, name="proj", cfg=CFG + 'SRCS="top.v"\n', **files):
        """a design folder with these files (path -> text) besides the usual ones"""
        d = self.p / name
        d.mkdir(parents=True)
        for path, text in {"design.cfg": cfg, "top.v": TOP_V, **PINS, **files}.items():
            (d / path).parent.mkdir(parents=True, exist_ok=True)
            (d / path).write_bytes(text.encode("utf-8", "surrogateescape"))
        return d

    def command(self, *args):
        return [sys.executable, "-B", str(self.root / "bin/fpgaflow"), *map(str, args)]

    def run(self, *args, cwd=None, **env):
        self.log.unlink(missing_ok=True)
        return self._done(self.command(*args), cwd, env)

    def script(self, name, *args, cwd=None, **env):
        self.log.unlink(missing_ok=True)
        return self._done(["bash", str(self.root / name), *map(str, args)], cwd, env)

    def _done(self, argv, cwd, env):
        r = subprocess.run(argv, cwd=cwd or self.p, env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=120)
        r.out = r.stdout
        return r

    def calls(self, tool=""):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [c for c in map(json.loads, lines) if c["tool"].startswith(tool)]

    def ran(self):
        """the commands a Yosys script started"""
        return [c["ran"] for c in self.calls() if "ran" in c]

    def build(self, *args, cwd=None, **env):
        """a build without checks, which must give a bitstream"""
        r = self.run("build", *args, "--seeds", "1", "--no-check", cwd=cwd, **env)
        assert r.returncode == 3 and "bitstream: " in r.out, r.out
        assert not self.ran(), self.ran()
        return r


@pytest.fixture
def flow(tmp_path, flow_root):
    return Flow(tmp_path, flow_root)


def tree(folder):
    return {str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None for p in Path(folder).rglob("*")}


# every script of the flow that reads design.cfg; the arguments after the design folder
READERS = [("scripts/build.sh", "out"), ("scripts/synth.sh", "out/design.json yosys"), ("scripts/pnr.sh", "x out"), *((f"scripts/{s}.sh", "x out") for s in (
    "check", "check_machxo", "check_nexus")), *((f"scripts/{s}.sh", "x x x out") for s in ("equiv", "equiv_ecp5", "equiv_machxo")), ("tests/hardip/equiv.sh", "x x x out"),
    ("scripts/equiv_nexus.sh", "out out/x"), *((f"scripts/{s}.sh", "out") for s in ("formal", "formal_ecp5", "formal_machxo", "formal_nexus"))]


@linux
@pytest.mark.parametrize("line", ["OTHER=1\n$(touch PWNED)", "TOP=$(touch PWNED)", 'TOP="top"#$(touch PWNED)', "\f#$(touch PWNED)", "CLK=clk\r#$(touch PWNED)", 'SYNTH_EXTRA="-blif notes.txt"'])
@pytest.mark.parametrize("script, args", READERS, ids=[s for s, _ in READERS])
def test_no_script_runs_a_line_of_design_cfg(flow, script, args, line):
    d = flow.project(cfg=CFG + f'SRCS="top.v"\n{line}\n')
    (flow.p / "out/v0").mkdir(parents=True)
    for name in ("x", "out/x", "out/v0/synth.txt"):
        (flow.p / name).write_text("x\n")
    (flow.p / "out/best.txt").write_text("v0 yosys:yosys:::1 seed 1 rc=0\n")
    r = flow.script(script, d, *args.split())
    assert r.returncode == 2 and "design.cfg:" in r.out, r.out
    assert not flow.calls()
    assert not [*flow.tmp.rglob("PWNED"), *flow.tmp.rglob("notes.txt")]


@linux
def test_a_project_of_an_earlier_version_builds(flow):
    """what `fpgaflow new` and Studio wrote, keys of the checks, Windows line ends, empty values"""
    cfg = CFG + ('SRCS="top.v"\nPNR_OPTS="${PNR_OPTS:-} --pcf-allow-unconstrained"\nOBJECTIVE=balanced\nBOARD=custom\nCHECK_CYCLES=100\nCHECK_RST_EVERY=7\n'
                 'CHECK=skip\nSYNTH_EXTRA=""\nYOSYS_PRE=""\nCHECK_IGNORE=\nTB=""\nFLOW_CLOCKS=""\n')
    for name, text in (("unix", cfg), ("windows", cfg.replace("\n", "\r\n"))):
        r = flow.build(flow.project(name, text), PNR_OPTS="--mine")
        assert r.out.count("ignored: OBJECTIVE BOARD") == 1
        (call,) = flow.calls("nextpnr")
        assert call["args"][-8:-6] == ["--mine", "--pcf-allow-unconstrained"], call
        assert (flow.p / name / "build/build.log").read_text().count("ignored: OBJECTIVE BOARD") == 1


@linux
def test_new_and_its_trial_build(flow):
    (flow.p / "top.v").write_text(TOP_V)
    (flow.p / "pins.pcf").write_text("set_io clk 21\n")
    r = flow.run("new", "made", "top.v", "pins.pcf", *ICE40, "--allow-unconstrained")
    assert r.returncode == 0, r.out
    assert 'PNR_OPTS="${PNR_OPTS:-} --pcf-allow-unconstrained"\n' in (flow.p / "made/design.cfg").read_text()
    flow.build("made")
    assert "--pcf-allow-unconstrained" in flow.calls("nextpnr")[0]["args"]


FAMILIES = {
    "ice40": ("", {}, "scripts/formal.sh", "asc"),
    "ecp5": ("FAMILY=ecp5\nDEVICE=25k\nPACKAGE=CABGA381\n", {"pins.lpf": ""}, "scripts/formal_ecp5.sh", "config"),
    "machxo2": ("FAMILY=machxo2\nDEVICE=LCMXO2-1200HC-4TG144C\nPACKAGE=TQFP144\n", {"pins.lpf": ""}, "scripts/formal_machxo.sh", "config"),
    "nexus": ("FAMILY=nexus\nDEVICE=LIFCL-40-9BG400C\nPACKAGE=CABGA400\n", {"pins.pdc": ""}, "scripts/formal_nexus.sh", "fasm"),
}


@linux
@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("line, expected", [
    ('PNR_OPTS="--in-file --report notes.txt"', ["--in-file", "--report", "notes.txt"]),  # as `source`: replaces the environment's
    ('PNR_OPTS="${PNR_OPTS:-} --in-file"', ["--in-environment", "--in-file"]),
    ("", ["--in-environment"]),
])
def test_the_formal_check_repeats_the_build_with_its_options(flow, family, line, expected):
    lines, files, formal, ext = FAMILIES[family]
    d = flow.project(cfg=CFG + f'SRCS="top.v"\n{lines}{line}\n', **files)
    (flow.p / "notes.txt").write_text("mine\n")
    env = {"PNR_OPTS": "--in-environment", "PORTFOLIO": f"{flow.bin}/yosys:yosys::--of-variant:1", "FORMAL_RERUN": "1", "EQUIV_SH": "/bin/true"}
    r = flow.script("scripts/build.sh", d, "out", **env)  # a relative folder, as developers give it
    assert r.returncode == 0, r.out
    built = [c["args"] for c in flow.calls("nextpnr") if "--help" not in c["args"]]
    (flow.p / "out/routed.json").unlink()
    r = flow.script(formal, d, "out", **env)
    again = [c["args"] for c in flow.calls("nextpnr") if "--help" not in c["args"]]
    assert "gave a different" not in r.out and "does not give" not in r.out and "nextpnr again" not in r.out, r.out
    assert len(built) == len(again) == 1
    for args in built + again:
        assert [a for a in args if a in ("--in-file", "--in-environment", "--report", "notes.txt")] == expected
        assert "--of-variant" in args
    assert (flow.p / "notes.txt").read_text() == "mine\n"  # what nextpnr writes stays in the work folder


@linux
@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("best", [
    "v0 yosys:yosys::LD_PRELOAD=./evil.so:1 seed 1 rc=0", "v0 yosys:yosys::PATH=.:1 seed 1 rc=0", "v0 yosys:yosys::--run=evil.py:1 seed 1 rc=0",
    "v0 yosys:yosys::--pre-pack=evil.py:1 seed 1 rc=0", "v0 yosys:yosys::--on-failure=evil.py:1 seed 1 rc=0", "v0 yosys:yosys::--log=/x/evil.log:1 seed 1 rc=0",
    "v0 yosys:yosys::--write:1 seed 1 rc=0", "v0 yosys:yosys::evil.py:1 seed 1 rc=0", "v0 yosys:yosys::-Levil:1 seed 1 rc=0", "../x yosys:yosys:::1 seed 1 rc=0",
    "v0 yosys:yosys:::1 seed evil.py rc=0", ""])
def test_a_build_folder_of_a_project_cannot_choose_programs(flow, family, best):
    """best.txt can come with a downloaded project. It must not set the environment of the tools or give them scripts"""
    lines, files, formal, ext = FAMILIES[family]
    d = flow.project(cfg=CFG + f'SRCS="top.v"\n{lines}', **files)
    env = {"PORTFOLIO": f"{flow.bin}/yosys:yosys::--of-variant:1", "FORMAL_RERUN": "1", "EQUIV_SH": "/bin/true"}
    r = flow.script("scripts/build.sh", d, "out", **env)
    assert r.returncode == 0, r.out
    (flow.p / "out/routed.json").unlink()
    (flow.p / "out/best.txt").write_text(best + "\n")
    r = flow.script(formal, d, "out", FORMAL_RERUN="1", EQUIV_SH="/bin/true")
    assert r.returncode == 1 and "EQUIV FAIL: refused: " in r.out, r.out
    assert not flow.calls(), flow.calls()


@linux
@pytest.mark.parametrize("family", FAMILIES)
def test_the_formal_check_takes_settings_from_the_portfolio_of_the_user(flow, family):
    """environment settings of a run are repeated when PORTFOLIO still names them, plain options always"""
    lines, files, formal, ext = FAMILIES[family]
    d = flow.project(cfg=CFG + f'SRCS="top.v"\n{lines}', **files)
    again = {"FORMAL_RERUN": "1", "EQUIV_SH": "/bin/true"}
    for pe, need in (("STAND_IN_NOTE=1,--of-variant", True), ("--of-variant,--value=0.5", False)):
        env = {**again, "PORTFOLIO": f"{flow.bin}/yosys:yosys:::1;{flow.bin}/yosys:yosys::{pe}:1"}
        r = flow.script("scripts/build.sh", d, "out", **env)
        assert r.returncode == 0, r.out
        (flow.p / "out/best.txt").write_text(f"v1 {flow.bin}/yosys:yosys::{pe}:1 seed 1 rc=0\n")
        for e in (env, again):
            (flow.p / "out/routed.json").unlink(missing_ok=True)
            r = flow.script(formal, d, "out", **e)
            calls = [c["args"] for c in flow.calls("nextpnr") if "--help" not in c["args"]]
            if need and e is again:
                assert r.returncode == 1 and "'STAND_IN_NOTE=1' is taken only from PORTFOLIO" in r.out and not calls, r.out
            else:
                assert len(calls) == 1 and "--of-variant" in calls[0] and "refused" not in r.out, r.out


@linux
def test_sources_outside_the_project_links_and_other_letters(flow):
    common = flow.p / "common"
    common.mkdir()
    names = ["../common/a.v", str(common / "b.v"), "linked.v", "rtl/d.v", "uart@9600.v", "gr\u00f6\u00dfe.v", "x~,=+[1].v", "it's.v"]
    for i, name in enumerate(["a.v", "b.v", "c.v", "d.v"]):
        (common / name).write_text(f"module m{i}; endmodule\n")
    d = flow.project(cfg=CFG + f'SRCS="top.v {" ".join(names)}"\n', **{n: "module other; endmodule\n" for n in names[4:]})
    (d / "linked.v").symlink_to(common / "c.v")
    (d / "rtl").symlink_to(common, target_is_directory=True)
    flow.build(d)
    script = flow.calls("yosys")[-1]["args"]
    assert all(n in script[script.index("-p") + 1] for n in names)
    flow.build(d, "--freq", "20")  # copies the sources into build/design
    assert (d / "build/design/gr\u00f6\u00dfe.v").is_file() and (d / "build/design/linked.v").is_file()


@linux
def test_wildcards_in_sources(flow):
    d = flow.project(cfg=CFG + 'SRCS="*.v"\n', **{"my part.v": "module part; endmodule\n"})
    flow.build(d)


@linux
@pytest.mark.parametrize("name", ["with space", "x; exec -- touch PWNED; :", "#1", 'q" ; exec -- touch PWNED ; "', "it's $HOME (1) & `id`"])
def test_folder_names(flow, name):
    d = flow.project(name)
    flow.build(d)
    assert (d / "build/design.bin").is_file()
    flow.build(d, "--freq", "20", "--out", flow.p / "out" / name)
    assert (flow.p / "out" / name / "design.bin").is_file()
    flow.build("top.v", "pins.pcf", *ICE40, "--out", "trial", cwd=d)
    r = flow.script("scripts/check.sh", d, d / "build/design.asc", d / "check")  # as far as the ports
    assert (d / "check/ports.json").is_file(), r.out
    assert not flow.ran()


@linux
def test_yosys_gets_no_file_option_from_design_cfg(flow):
    d = flow.project(cfg=CFG + 'SRCS="top.v"\nSYNTH_EXTRA="-dff -edif ../notes.txt"\n')
    r = flow.run("build", d, "--no-check")
    assert r.returncode == 2 and "SYNTH_EXTRA: " in r.out, r.out
    assert not (flow.p / "notes.txt").exists()


@linux
def test_a_clock_on_an_inner_net(flow):
    source = TOP_V + "// net u_core.clk_div\n"
    d = flow.p / "proj"
    d.mkdir()
    (d / "top.v").write_text(source)
    (d / "pins.pcf").write_text(PINS["pins.pcf"] + "set_frequency u_core.clk_div 400\nset_frequency u_pll/clk_o 50\n")
    r = flow.build("top.v", "pins.pcf", *ICE40, cwd=d)
    assert 'FLOW_CLOCKS="clk=12 u_core.clk_div=400 u_pll/clk_o=50"' in (d / "build/design/design.cfg").read_text()
    assert "clock net u_pll/clk_o is not in the netlist" in r.out and "u_core.clk_div is not in" not in r.out, r.out
    (d / "pins.pcf").write_text(PINS["pins.pcf"] + "set_frequency a;b 400\n")
    r = flow.run("build", "top.v", "pins.pcf", *ICE40, cwd=d)
    assert r.returncode == 2 and "clock name 'a;b'" in r.out, r.out


@linux
def test_memory_and_include_files_come_along(flow):
    shared = flow.p / "shared"
    shared.mkdir()
    (shared / "defs.vh").write_text("`define A 1\n")
    d = flow.p / "proj"
    d.mkdir()
    (d / "top.v").write_text(TOP_V + '// `include "common/defs.vh" $readmemh("rom data (\u00e9).hex", m) $readmemh("../shared/defs.vh", n) $readmemh("missing.hex", o)\n', encoding="utf-8")
    (d / "rom data (\u00e9).hex").write_text("00\n")
    (d / "common").symlink_to(shared, target_is_directory=True)
    (d / "pins.pcf").write_text(PINS["pins.pcf"])
    r = flow.build("top.v", "pins.pcf", *ICE40, cwd=d)
    assert (d / "build/design/common/defs.vh").is_file() and (d / "build/design/rom data (\u00e9).hex").is_file()
    assert r.out.count("is not copied") == 1 and "../shared/defs.vh" in r.out, r.out


# ---- the output folder

OWN = {"sim/tb.v": "my testbench\n", "design/notes.txt": "mine\n", "check/a": "mine\n", "formal/b.sby": "mine\n", "check_file/c": "mine\n", "syn0/d": "mine\n"}


@linux
@pytest.mark.parametrize("extra", [{}, {"flow.json": '{"check": {"state": "not run"}}'}, {"flow.json": '["steps"]', "build.log": "make: done\n"}, {"design/.fpgaflow/ports.json": "{}"}])
def test_a_folder_of_the_user_is_not_taken_for_output(flow, extra):
    d = flow.project(**OWN, **extra)
    before = tree(flow.p)
    for args, cwd in ((["top.v", "pins.pcf", *ICE40, "--out", "."], d), ([".", "--out", "."], d), ([d, "--out", d], None), ([d, "--freq", "20", "--out", d], None)):
        r = flow.run("build", *args, "--no-check", cwd=cwd)
        assert r.returncode == 2 and "holds no earlier build" in r.out, r.out
        assert tree(flow.p) == before
    other = flow.project("other")
    r = flow.run("build", other, "--out", d, "--no-check")
    assert r.returncode == 2 and "--out" in r.out, r.out
    r = flow.run("build", other, "--out", d / "top.v", "--no-check")
    assert r.returncode == 2 and "cannot use the output folder" in r.out, r.out
    assert (d / "top.v").read_text() == TOP_V and (d / "sim/tb.v").read_text() == OWN["sim/tb.v"]


@linux
def test_the_default_folder_is_not_taken_either(flow):
    d = flow.project(**{"build/" + k: v for k, v in OWN.items()})
    for args, cwd in (([d], None), ([d, "--freq", "20"], None), (["top.v", "pins.pcf", *ICE40], d)):
        r = flow.run("build", *args, "--no-check", cwd=cwd)
        assert r.returncode == 2 and "holds no earlier build" in r.out, r.out
        assert (d / "build/sim/tb.v").is_file() and (d / "build/design/notes.txt").is_file()


@linux
@pytest.mark.parametrize("name", ["design.bit", "build.log", "seeds.txt", "syn3/a", "v1/a"])
def test_a_file_with_the_name_of_a_result_is_kept(flow, name):
    flow.project(**{"build/" + name: "mine\n"})
    r = flow.run("build", "proj", "--no-check")
    assert r.returncode == 2 and "but " + name.split("/")[0] in r.out, r.out
    assert (flow.p / "proj/build" / name).read_text() == "mine\n"


@linux
def test_nothing_that_came_with_a_project_stays_in_the_build(flow):
    """a project can bring a build folder that looks like an earlier build"""
    outside = flow.p / "outside.txt"
    outside.write_text("mine\n")
    d = flow.project(**{"build/.fpgaflow-build": "", "build/v0/seeds/x.py": "", "build/v12/seeds/x.py": ""})
    for name in ("build.log", "design.bin", "seeds.txt", "best.txt", "flow.json.tmp"):
        (d / "build" / name).symlink_to(outside)
    folder = flow.p / "folder of the user"
    folder.mkdir()
    (folder / "a").write_text("mine\n")
    for name in ("check", "formal", "sim", "design", "syn0", "v0"):
        shutil.rmtree(d / "build" / name, ignore_errors=True)
        (d / "build" / name).symlink_to(folder)
    (d / "build/.fpgaflow-build").unlink()
    (d / "build/.fpgaflow-build").symlink_to(outside)
    flow.run("build", "proj", "--freq", "20")
    assert not [*d.glob("build/**/x.py")] and outside.read_text() == "mine\n"
    assert not [p for p in (d / "build").iterdir() if p.is_symlink()]
    assert [p.name for p in folder.iterdir()] == ["a"]
    for script, args in (("check.sh", ("proj", "proj/build/design.bin")), ("equiv.sh", ("proj", *["proj/build/design.bin"] * 3))):
        work = flow.p / "proj/build" / {"check.sh": "check", "equiv.sh": "equiv"}[script]
        if work.is_dir() and not work.is_symlink():
            shutil.rmtree(work)
        work.symlink_to(folder)
        flow.script("scripts/" + script, *args)
        assert (folder / "a").is_file(), script


@linux
@pytest.mark.parametrize("command, name", [
    ("check", "check.log"), ("check", "check"), ("formal", "formal.log"), ("formal", "routed.json"), ("timing", "timing.txt"), ("timing", "timing.json"), ("check", "flow.json"),
    ("sim", "sim"), ("sim", "sim/ports.json"), ("sim", "sim/tb_generated.v"), ("sim", "sim/cells_sim.v"), ("sim", "sim/rtl"), ("sim", "sim/rtl/iverilog.log"), ("sim", "sim/rtl/sim.vvp")])
def test_no_command_writes_through_a_link_in_a_build_folder(flow, command, name):
    """a project can come with a build folder"""
    d = flow.project()
    flow.build(d)
    folder, file = flow.p / "folder of the user", flow.p / "file of the user"
    folder.mkdir()
    link = d / "build" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    is_folder = name in ("check", "sim", "sim/rtl")
    file.write_bytes(link.read_bytes() if link.is_file() else b"mine\n")
    before = file.read_bytes()
    if link.is_dir():
        shutil.rmtree(link)
    link.unlink(missing_ok=True)
    link.symlink_to(folder if is_folder else file)
    r = flow.run(command, d)
    assert r.returncode == 2 and "is a link" in r.out, r.out
    assert file.read_bytes() == before and not list(folder.iterdir())


@linux
@pytest.mark.parametrize("built", [False, True])
def test_a_project_with_links_can_be_simulated(flow, built):
    """also before the first build, and with a link that is not in the way"""
    d = flow.project()
    (flow.p / "notes").write_text("mine\n")
    (d / "notes").symlink_to(flow.p / "notes")
    if built:
        flow.build(d)
        (d / "build/notes").symlink_to(flow.p / "notes")
    r = flow.run("sim", d)
    assert "is a link" not in r.out and (d / "build/sim/ports.json").is_file(), r.out


@linux
@pytest.mark.parametrize("name", [".fpgaflow", ".fpgaflow/ports.json"])
def test_constraints_writes_nothing_into_a_project(flow, name):
    d = flow.project()
    target = flow.p / "of the user"
    if name == ".fpgaflow":
        target.mkdir()
    else:
        target.write_text("mine\n")
        (d / ".fpgaflow").mkdir()
    (d / name).symlink_to(target)
    before = tree(flow.p)
    r = flow.run("constraints", d / "pins.pcf", "--design", d)
    assert r.returncode == 0, r.out
    assert tree(flow.p) == before


@linux
@pytest.mark.parametrize("script", ["check.sh", "check_machxo.sh", "check_nexus.sh", "equiv.sh", "equiv_ecp5.sh", "equiv_machxo.sh", "equiv_nexus.sh"])
def test_the_work_folder_is_beside_the_link_of_a_bitstream(flow, script):
    """the scripts delete it first: it must not be a folder beside the file the link leads to"""
    kind = script.split(".")[0].split("_")[0]
    other = flow.p / "folder of the user"
    (other / kind).mkdir(parents=True)
    (other / kind / "a").write_text("mine\n")
    (other / "x.bit").write_text("")
    d = flow.project(**{"build/" + kind + "/old": ""})
    (d / "build/design.bit").symlink_to(other / "x.bit")
    bit = "proj/build/design.bit"
    flow.script("scripts/" + script, "proj", *{"check": [bit], "equiv": [bit] * 3}[kind] if script != "equiv_nexus.sh" else ["proj/build"])
    assert (other / kind / "a").is_file()
    assert not (d / "build" / kind / "old").exists(), "the script did not get to its work folder"


@linux
def test_other_files_in_the_output_folder_are_no_problem(flow):
    flow.project(**{"build/.gitignore": "*\n", "build/log.txt": "mine\n"})
    flow.build("proj")
    flow.build("proj", "--freq", "20")
    assert (flow.p / "proj/build/log.txt").read_text() == "mine\n"


@linux
@pytest.mark.parametrize("folder", ["design", "sim", "check", "formal", "syn3"])
def test_sources_in_a_folder_the_build_deletes(flow, folder):
    """also when the output folder is that of an earlier build"""
    d = flow.project()
    flow.build(d, "--out", flow.p / "out")
    (flow.p / "out" / folder).mkdir(exist_ok=True)
    for name, text in {"top.v": TOP_V, **PINS}.items():
        (flow.p / "out" / folder / name).write_text(text)
    r = flow.run("build", f"out/{folder}/top.v", f"out/{folder}/pins.pcf", *ICE40, "--out", "out", "--no-check")
    assert r.returncode == 2 and "deletes first" in r.out, r.out
    assert (flow.p / "out" / folder / "top.v").is_file()


@linux
def test_builds_into_the_same_folder(flow):
    d = flow.project()
    for args in (["proj"], ["proj", "--freq", "20"], ["proj/top.v", "proj/pins.pcf", *ICE40]):
        for out in ([], ["--out", "new/out"], ["--out", "empty"]):
            (flow.p / "empty").mkdir(exist_ok=True)
            for _ in range(2):
                flow.build(*args, *out)
        shutil.rmtree(flow.p / "new")
        shutil.rmtree(flow.p / "empty")
    flow.build(flow.p / "build/design")  # the copy a build made is a design folder too
    # after a refusal, a failure, a simulation
    r = flow.run("build", "proj/top.v", "proj/pins.pcf", "--device", "iCE40HX1K", "--package", "sg48", "--out", "later")
    assert r.returncode == 2 and "has no package" in r.out
    (flow.p / "bad.v").write_text("module top(input clk); syntax error endmodule\n")
    r = flow.run("build", "bad.v", "proj/pins.pcf", *ICE40, "--out", "later")
    assert r.returncode == 2 and "does not read" in r.out
    r = flow.run("build", "proj", "--out", "later", ICEPACK="/bin/false")
    assert r.returncode == 4, r.out
    flow.build("proj", "--out", "later")
    (flow.p / "tb.v").write_text("module tb; endmodule\n")
    shutil.rmtree(d / "build")
    for sim, build in (([], []), (["--build", "simulated"], ["--out", "simulated"])):
        r = flow.run("sim", "proj", "--tb", "tb.v", *sim)
        assert r.returncode == 0, r.out
        flow.build("proj", *build)


@linux
@pytest.mark.parametrize("left, default_only", [
    ({"flow.json": '{"design": "/x", "device": "iCE40HX1K"}', "sim/rtl/sim.vvp": ""}, False),
    ({"syn0/design.json.log": "", "build.log": ""}, False),
    ({"syn0/cached": "", "syn0/design.json": "", "build.log": ""}, False),
    ({"design/.fpgaflow/ports.json": "{}"}, True),
    ({"sim/rtl/iverilog.log": ""}, True),
])
def test_what_earlier_versions_left_is_built_over(flow, left, default_only):
    flow.project(**{"build/" + k: v for k, v in left.items()})
    flow.build("proj", "--freq", "20")
    flow.project("again", **{"build/" + k: v for k, v in left.items()})
    if default_only:
        assert flow.run("build", "proj", "--freq", "20", "--out", "again/build").returncode == 2
    else:
        flow.build("proj", "--out", "again/build")


# ---- Ctrl+C

@linux
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)])
def test_a_stopped_build_leaves_nothing_running(flow, sig):
    flow.project()
    p = subprocess.Popen(flow.command("build", "proj", "--seeds", "3", "--jobs", "3", "--no-check"), cwd=flow.p, env={**flow.env, "STAND_IN_HANG": "1"},
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    until = time.time() + 60
    while len(flow.calls("nextpnr")) < 3 and time.time() < until:
        time.sleep(0.05)
    assert len(flow.calls("nextpnr")) == 3
    p.send_signal(sig)  # to the program alone, as when a script started it
    out, _ = p.communicate(timeout=20)
    assert p.returncode == 128 + sig and "stopped" in out and "Traceback" not in out, out

    def alive():
        found = []
        for stat in Path("/proc").glob("[0-9]*"):
            try:
                if str(flow.tmp).encode() in (stat / "environ").read_bytes() and "State:\tZ" not in (stat / "status").read_text():
                    found.append((stat / "cmdline").read_bytes())
            except OSError:
                pass
        return found

    assert not alive()
    assert not [*(flow.tmp / "tmp").iterdir()]
    flow.build("proj")  # the folder of the stopped build is still the build's
