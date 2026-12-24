# SPDX-License-Identifier: MPL-2.0
"""Windows native build benchmark. Run with CPython from the repository root.

Use --compare to alternate old and new binaries and --rounds 5 for a full run. Each invocation has its own
temporary and settings folders. CPU accounting includes descendants, even short-lived ones.
"""
import argparse
import csv
import ctypes as ct
from ctypes.wintypes import HANDLE
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
COUNTER = ["designs/counter_artix7/counter.v", "--top", "counter", "--auto-pins", "--device"]
CASES = {
    "ice40": ["designs/crc8_hx1k"],
    "ecp5": ["designs/crc8_ecp5"],
    "machxo2": ["designs/crc8_xo2"],
    "nexus": ["designs/crc8_lifcl"],
    "gowin": COUNTER + ["GW1NZ-LV1QN48C6/I5"],
    "artix7": ["designs/counter_artix7"],
    "gatemate": ["gatemate-evb"],
    "cyclonev": ["de10nano"],
    "machxo3": ["designs/acc8_xo3"],
}
# Milestones relative to the winning route. Packing, simulation and proof overlap.
MILESTONES = {"pack": "pack.log", "model": "post_pnr_v.log", "compile": "check_compile.log",
              "simulation": "check.log", "formal": "formal.log"}
FIELDS = ["round", "version", "family", "rc", "wall_ms", "cpu_ms", "peak", "processes",
          "startup_ms", "synth_ms", "route_ms", "seed_ms", *[k + "_ms" for k in MILESTONES],
          "mhz", "cells", "sha256", "check", "formal", "timing", "native", "transition", "compared", "unknown", "mismatches"]


class Accounting(ct.Structure):
    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [(n, ct.c_int64) for n in ("user", "kernel", "period_user", "period_kernel")] + [
        (n, ct.c_uint32) for n in ("faults", "total", "active", "terminated")]


def measure(cmd, folder):
    import _winapi
    import msvcrt
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = HANDLE
    job = HANDLE(kernel.CreateJobObjectW(None, None))
    if not job:
        raise ct.WinError(ct.get_last_error())
    env = os.environ | {"APPDATA": str(folder / "app"), "TEMP": str(folder), "TMP": str(folder)}
    (folder / "app").mkdir()
    info = Accounting()
    peak = 0
    try:
        with (folder / "stdout").open("wb") as log, open(os.devnull, "rb") as null:
            si = subprocess.STARTUPINFO()
            si.dwFlags = subprocess.STARTF_USESTDHANDLES
            si.hStdOutput = si.hStdError = msvcrt.get_osfhandle(log.fileno())
            si.hStdInput = msvcrt.get_osfhandle(null.fileno())
            si.lpAttributeList = {"handle_list": [si.hStdInput, si.hStdOutput]}
            for h in si.lpAttributeList["handle_list"]:
                os.set_handle_inheritable(h, True)
            epoch = time.time_ns()
            start = time.perf_counter_ns()
            # Start suspended to include the very first worker in the job.
            proc, thread, _, _ = _winapi.CreateProcess(
                None, subprocess.list2cmdline(cmd), None, None, True, 4, env, str(ROOT), si)
            try:
                if not kernel.AssignProcessToJobObject(job, HANDLE(proc)):
                    raise ct.WinError(ct.get_last_error())
                if kernel.ResumeThread(HANDLE(thread)) == -1:
                    raise ct.WinError(ct.get_last_error())
                while True:
                    done = _winapi.WaitForSingleObject(proc, 5) == 0
                    if not kernel.QueryInformationJobObject(job, 1, ct.byref(info), ct.sizeof(info), None):
                        raise ct.WinError(ct.get_last_error())
                    peak = max(peak, info.active)
                    if done:
                        break
                wall = time.perf_counter_ns() - start
                rc = _winapi.GetExitCodeProcess(proc)
            except BaseException:
                kernel.TerminateJobObject(job, 1)
                kernel.TerminateProcess(HANDLE(proc), 1)
                raise
            finally:
                _winapi.CloseHandle(thread)
                _winapi.CloseHandle(proc)
    finally:
        kernel.CloseHandle(job)
    row = dict(rc=rc, wall_ms=round(wall / 1e6, 2), cpu_ms=round((info.user + info.kernel) / 1e4, 2),
               peak=peak, processes=info.total)
    reports = list((folder / "fpgaflow_runs").glob("build_*/flow.json"))
    if not reports:
        output = (folder / "stdout").read_text(errors="replace")
        if rc == 2 and "OpenXC7 not found at" in output:
            print("Skipping Artix-7 because OpenXC7 is missing")
            row["rc"] = "skip"
        else:
            print(output[-600:])
        return row
    row["native"] = int(b"native evaluation" in (folder / "stdout").read_bytes())
    report, = reports
    data = json.loads(report.read_bytes())
    if rc == 0:
        digest = hashlib.sha256(Path(data["bitstream"]).read_bytes()).hexdigest()
        if digest != data["sha256"] or data["check"]["state"] != "pass" or data["formal"]["state"] != "pass":
            raise RuntimeError("Successful build has a damaged image or missing checks")
    if data["reused"] or data["synthesis_reused"] or data["implementation_reused"]:
        raise RuntimeError("Unexpected reuse in forced build")
    if rc == 0:
        counts = re.findall(rb"CHECK RESULT cycles=2000 compared=(\d+) unknown=(\d+) mismatches=(\d+)",
                            (report.parent / "check.log").read_bytes())
        if len(counts) != 1 or counts[0][2] != b"0":
            raise RuntimeError("Incomplete comparison or simulation mismatch")
        row["compared"], row["unknown"], row["mismatches"] = map(int, counts[0])
    if data["seeds"]:
        row["seed_ms"] = round(data["seeds"][0]["seconds"] * 1000, 2)
    row["transition"] = int("matched register" in data["formal"]["line"])
    row.update(mhz=data["timing"]["fmax"], sha256=data["sha256"],
               cells=" ".join(f"{u['name']}={u['used']}" for u in data["utilization"] if u["used"]),
               check=data["check"]["state"], formal=data["formal"]["state"], timing=data["timing"]["state"])
    stamps = {p.name: p.stat().st_mtime_ns for p in report.parent.iterdir()}
    if "synth.log" in stamps:
        row["startup_ms"] = round((stamps["src"] - epoch) / 1e6, 2)
        row["synth_ms"] = round((stamps["synth.log"] - stamps["src"]) / 1e6, 2)
    if "s1.log" in stamps and "synth.log" in stamps:
        end = stamps["s1.log"]
        row["route_ms"] = round((end - stamps["synth.log"]) / 1e6, 2)
        for key, name in MILESTONES.items():
            if name in stamps:
                row[key + "_ms"] = round((stamps[name] - end) / 1e6, 2)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path, help="the CLI to measure, or the old one with --compare")
    parser.add_argument("--compare", type=Path, help="the new CLI, recorded as after")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--families", nargs="+", choices=CASES, default=list(CASES))
    args = parser.parse_args()
    versions = [("before", args.cli)]
    if args.compare:
        versions.append(("after", args.compare))
    if args.rounds < 1:
        parser.error("at least one round is required")
    reference = {}
    failed = False
    with args.out.open("x", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, FIELDS)
        writer.writeheader()
        for r in range(args.rounds):
            for i, family in enumerate(args.families):
                for label, cli in versions[::1 if (i + r) % 2 == 0 else -1]:
                    with tempfile.TemporaryDirectory(prefix="lr-build-") as tmp:
                        project = CASES[family]
                        if family in ("gatemate", "cyclonev"):
                            # These preview targets require explicit board pin constraints.
                            src = Path(tmp) / "project"
                            subprocess.run([cli.resolve(), "boards", "--create", *project, src, "counter"],
                                           cwd=ROOT, check=True, stdout=subprocess.DEVNULL,
                                           env=os.environ | {"APPDATA": tmp, "TEMP": tmp, "TMP": tmp})
                            project = [str(src)]
                        cmd = [str(cli.resolve()), "build", *project, "--seeds", "1", "--rebuild"]
                        row = measure(cmd, Path(tmp))
                    print(r + 1, label, family, row, flush=True)
                    writer.writerow(dict(row, round=r + 1, family=family, version=label))
                    file.flush()
                    failed |= row["rc"] not in (0, "skip")
                    if row["rc"] == 0:
                        quality = tuple(row[k] for k in ("mhz", "cells", "sha256", "check", "formal", "timing",
                                                          "compared", "unknown", "mismatches"))
                        if reference.setdefault(family, quality) != quality:
                            print("Result changed:", family, label, r + 1)
                            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
