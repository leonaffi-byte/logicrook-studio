# SPDX-License-Identifier: MPL-2.0
"""Exercise both GateMate targets and the A1 EVB direction restrictions."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def feature_projects(cli, work, family):
    """Create fresh projects for the regular CLI and the Rust fault replay."""
    gm = family == "gatemate"
    work.mkdir(parents=True, exist_ok=True)
    cases = ["ram20", "ram40", "ram8", "gpio", "pll"] if gm else ["m10k", "mlab", "clocks"]
    cases += ["product", "tristate", "bidir"]
    for case in cases:
        name = f"{family}-{case}"
        project = work / (name + "-src")
        project.mkdir()
        device = "CCGM1A1" if gm else "5CEBA2F17C6"
        package = "FBGA324" if gm else "F17"
        (project / "design.cfg").write_text(
            f"DEVICE={device}\nPACKAGE={package}\nTOP=demo\nCLK=clk\nFREQ=10\nBOARD=custom\n")
        sites = ["SB_A8", "EB_B0"] + [f"EB_B{i}" for i in range(1, 9)] + ["EA_A0"]
        balls = "A10 A12 A13 A14 A15 A3 A4 A5 A7 A8 C10".split()
        ports = ["clk", "d"] + [f"led[{i}]" for i in range(8)]
        decl = "output reg [7:0] led"
        body = "reg [17:0] c=0;\nalways @(posedge clk) c<={c[16:0],d};\n"
        if case == "gpio":
            sites = [b + "_" + side + str(i) for b in "EA EB WA WB WC NA NB SA SB".split()
                     for side in "AB" for i in range(9)]
            sites.remove("SB_A6")
            sites.insert(0, "SB_A6")
            ports = ["clk", "d"] + [f"q[{i}]" for i in range(160)]
            decl = "output reg [159:0] q=0"
            body = "always @(posedge clk) q<={q[158:0],d};\n"
        elif case == "pll":
            decl += "=0"
            body = ('wire sys;\nCC_PLL #(.REF_CLK("10.0"), .OUT_CLK("50.0"), .PERF_MD("SPEED"),\n'
                    '    .LOCK_REQ(0), .CI_FILTER_CONST(2), .CP_FILTER_CONST(4)) pll(\n'
                    "    .CLK_REF(clk), .CLK_FEEDBACK(1'b0), .USR_CLK_REF(1'b0),\n"
                    "    .USR_LOCKED_STDY_RST(1'b0), .CLK0(sys));\n"
                    "always @(posedge sys) led<={led[6:0],d};\n")
        elif case == "product":
            decl += "=0"
            body += "wire [17:0] prod=c[8:0]*c[17:9];\nalways @(posedge clk) led<=prod[12:5];\n"
        elif case == "clocks":
            body += "always @(posedge d) led<=c[7:0];\n"
        elif case in ("tristate", "bidir"):
            decl = "output wire [7:0] led"
            body += "assign led=c[12]?c[7:0]:8'bz;\n"
            if case == "bidir":
                decl = "inout wire [7:0] led,output reg q"
                body += "always @(posedge clk) q<=^led;\n"
                ports.append("q")
        else:
            a = {"ram8": 11, "ram20": 11, "ram40": 12, "m10k": 10, "mlab": 5}[case]
            w = 8 if case in ("ram8", "mlab") else 10
            body += f"reg [{w-1}:0] m [0:{2**a-1}];\n"
            if case != "mlab":
                body += f"integer i;\ninitial for(i=0;i<{2**a};i=i+1) m[i]=(i*191)^(i>>3);\n"
            body += f"always @(posedge clk) if(c[15]) m[c[{a-1}:0]]<=c[17:{18-w}];\n"
            body += ("always @* " if case == "mlab" else "always @(posedge clk) ") + f"led<=m[c[{a}:1]];\n"
        (project / "demo.v").write_text(f"module demo(input clk,d, {decl});\n{body}endmodule\n")
        if gm:
            options = {}
            if case == "gpio":
                options = {"clk": " | SCHMITT_TRIGGER=false | PULLUP=true", "d": " | PULLDOWN=true",
                           "q[0]": " | SLEW=FAST | DRIVE=9", "q[1]": " | SLEW=SLOW | DRIVE=6"}
            if case == "tristate":
                sites[0] = "SB_A7"
            if case == "bidir":
                sites[0] = "SB_A5"
            (project / "demo.ccf").write_text("".join(
                f'Net "{p}" Loc = "IO_{site}"{options.get(p, "")};\n' for p, site in zip(ports, sites)))
        else:
            (project / "demo.qsf").write_text("".join(
                f"set_location_assignment PIN_{b} -to {p}\n" for p, b in zip(ports, balls)))
        out = work / name
        run = subprocess.run([cli, "build", project, "--seeds", "1", "--rebuild", "-o", out],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if run.returncode:
            raise RuntimeError(run.stdout.decode(errors="replace"))
        report = json.loads((out / "flow.json").read_text())
        data = (out / ("design.bit" if gm else "design.rbf")).read_bytes()
        if (report["check"]["state"] != "pass" or report["formal"]["state"] != "pass"
                or report["sha256"] != hashlib.sha256(data).hexdigest()):
            raise ValueError(report)
        cells = json.loads((out / "post_pnr.json").read_text())["modules"]["top"]["cells"]
        types = [c["type"] for c in cells.values()]
        required = {"pll": "PLL", "ram8": "RAM", "ram20": "RAM", "ram40": "RAM", "mlab": "MISTRAL_MLAB", "m10k": "MISTRAL_M10K",
                    "gpio": "IOSEL", "clocks": "MISTRAL_CLKBUF", "tristate": "CPE_TOBUF" if gm else "MISTRAL_IO",
                    "bidir": "CPE_IOBUF" if gm else "MISTRAL_IO"}
        if case == "product":
            if not any("multipli" in n and "logic" in n.lower() or "-nomult" in n for n in report["notes"]):
                raise ValueError("No multiplier mapping note")
        elif types.count(required[case]) < {"gpio": 162, "clocks": 2}.get(case, 1):
            raise ValueError(f"{name}: expected {required[case]}")
        if case.startswith("ram"):
            ram = next(c for c in cells.values() if c["type"] == "RAM")
            if ram["parameters"]["RAM_cfg_sram_mode"] != ("00" if case == "ram40" else "01"):
                raise ValueError("Unexpected GateMate RAM size")
        print(f'{case},{device},{report["timing"]["fmax"]},pass,pass,{len(data)},{report["sha256"]}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--features", type=Path, help="Run extended projects in a fresh directory")
    args = parser.parse_args()
    cli = args.cli.resolve()
    if args.features:
        print("case,device,mhz,simulation,formal,bytes,sha256")
        return feature_projects(cli, args.features, "gatemate")
    rows = csv.writer(sys.stdout, lineterminator="\n")
    rows.writerow(["device", "mapping", "mhz", "simulation", "formal", "bytes", "sha256"])
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "counter"

        def run(*args, refuse=False):
            r = subprocess.run([cli, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if refuse:
                if not r.returncode or b"CCGM1A1 site IO_WC_A2" not in r.stdout:
                    raise RuntimeError(r.stdout.decode(errors="replace"))
            elif r.returncode:
                raise RuntimeError(r.stdout.decode(errors="replace"))

        def build(device, mapping, refuse=False):
            out = Path(tmp) / (device + mapping)
            run("build", project, "--device", device, "--seeds", "1", "--rebuild",
                "-o", out, refuse=refuse)
            if refuse:
                if (out / "design.bit").exists():
                    raise ValueError("Refused A1 build exported an image")
                return
            data = (out / "design.bit").read_bytes()
            report = json.loads((out / "flow.json").read_text())
            if (report["part"] != device or report["package"] != "FBGA324"
                    or hashlib.sha256(data).hexdigest() != report["sha256"]
                    or report["check"]["state"] != "pass" or report["formal"]["state"] != "pass"
                    or report["timing"]["state"] != "met"):
                raise ValueError(report)
            if device == "CCGM1A2" and not any("both CCGM1A2 configuration paths" in line
                                             for line in report["notes"]):
                raise ValueError("Missing dual-die bitstream checks")
            rows.writerow([device, mapping, report["timing"]["fmax"], report["check"]["state"],
                           report["formal"]["state"], len(data), report["sha256"]])

        run("boards", "--create", "gatemate-evb", project, "counter")
        build("CCGM1A1", "EB")
        build("CCGM1A2", "EB")
        pins = project / "demo.ccf"
        ccf = pins.read_text()
        for i, site in enumerate(["WC_A2", "NB_A3", "SA_A0", "EA_B8"], 5):
            ccf = ccf.replace(f"EB_B{i}", site)
        pins.write_text(ccf)
        build("CCGM1A2", "split")
        build("CCGM1A1", "split", refuse=True)


if __name__ == "__main__":
    main()
