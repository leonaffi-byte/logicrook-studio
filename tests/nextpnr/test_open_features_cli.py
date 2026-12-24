"""Exercise the newly supported IO, memory, clock and control paths via the native CLI."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


WORD, BOTH = "module top(input a,b,c, output y); ", "module top(input a,b, output c,y); "
# Different ways to write one function. Each group must give the same image on the parts that list it.
FORMS = {
    "choice": [WORD + "assign y=b?1'bz:a^c; endmodule",
               WORD + "assign y=b?1'bz:c?~a:a; endmodule",
               WORD + "assign y=c?(b?1'bz:~a):(b?1'bz:a); endmodule",
               WORD + "wire n; x u(a,c,n); assign y=b?1'bz:n; endmodule module x(input a,c, output o); assign o=a^c; endmodule"],
    "register": [WORD + "reg r; always @(posedge a) r<=b?1'bz:c; assign y=r; endmodule",
                 WORD + "reg d,e; always @(posedge a) begin d<=c; e<=~b; end assign y=e?d:1'bz; endmodule"],
    "bus": [WORD + "wire t; assign t=b?1'bz:a; assign t=b?c:1'bz; assign y=t; endmodule",
            WORD + "assign y=b?c:a; endmodule"],
    "off": [BOTH + "assign c=1'bz; assign y=a^b; endmodule"],
    "low": [BOTH + "assign c=1'b0; assign y=a^b; endmodule"],
}
REFUSED = [WORD + "notif0(y,a,b); endmodule", WORD + "wire [1:0] w={1'bz,a}; assign y=w[b]; endmodule",
           WORD + "assign y=1'b1; bufif1(y,a,b); endmodule"]
# Pins for a, b, c and y, and the groups that fit the part. "off" and "low" are built on all of them.
FLOATING = {
    "GAL16V8D-10LP": ("2 3 18 19", "choice bus"), "PAL16L8-5PC": ("2 3 18 17", "choice bus"),
    "PEEL18CV8P-10": ("2 3 18 19", "choice bus"), "XC9572XL-VQ44": ("2 3 5 19", "choice register bus"),
    "XC9572-PC84": ("2 3 4 5", "choice register bus"), "XCR3064XL-VQ44": ("2 3 5 19", "choice register bus"),
    "XC2C32A-6-VQ44": ("1 2 3 5", "choice register bus"), "ATF1502AS-10JU44": ("4 5 6 8", "choice register"),
    "5M240ZT100C5": ("2 3 4 69", "choice bus"), "XC5202-PC84": ("P38 P65 P5 P81", "choice register"),
    "XC2S50-TQ144": ("P48 P42 P38 P66", "choice"), "XC4VLX25-FF668": ("K20 K23 K24 K25", "choice"),
    "XC5VLX110T-FF1136": ("G22 H13 H19 H20", "choice"),
}


def floating(cli, tmp, pool, pending):
    """A pin must float wherever the source says z, however it is written."""
    def image(part, name, source):
        out = tmp / f"{part}-{name}"
        prefix, ext = ("", "pins") if part.startswith("5M") else ("set_io ", "pcf")
        pins, code = tmp / f"{part}-{name}.{ext}", tmp / f"{part}-{name}.v"
        pins.write_text("".join(f"{prefix}{k} {v}\n" for k, v in zip("abcy", FLOATING[part][0].split())))
        code.write_text(source + "\n")
        r = subprocess.run([cli, "build", "--native", "--device", part, "--top", "top", "--constraints", pins, code,
                            "-o", out], capture_output=True, cwd=ROOT, timeout=180)
        if r.returncode != 3:
            assert r.returncode != 0 and not list(out.rglob("design.*")), (part, name, r)
            return "refused " + r.stderr.decode(errors="replace")[-400:]
        return json.loads((out / "bitstream.json").read_bytes())["sha256"]

    def compare(part, jobs):
        done = {name: [job.result() for job in found] for name, found in jobs.items()}
        for name, found in done.items():
            assert len(set(found)) == 1 and not found[0].startswith("refused"), (part, name, found)
        assert len({found[0] for found in done.values()}) == len(done), (part, done)
        print(part, "tri-state", " ".join(done), flush=True)

    tasks = {part: {name: [pool.submit(image, part, f"{name}{i}", source) for i, source in enumerate(FORMS[name])]
                    for name in [*groups.split(), "off", "low"]} for part, (_, groups) in FLOATING.items()}
    refused = [pool.submit(image, "XC9572XL-VQ44", f"refused{i}", source) for i, source in enumerate(REFUSED)]
    for part, jobs in tasks.items():
        compare(part, jobs)
    for job in refused:
        assert job.result().startswith("refused"), job.result()


def run(cli, jobs):
    # The Certus-NX router needs much more memory, so its builds run one at a time.
    with tempfile.TemporaryDirectory(prefix="native tests ") as tmp, \
            ThreadPoolExecutor(jobs) as pool, ThreadPoolExecutor(1) as single:
        tmp = Path(tmp)
        pending = []

        def check(*args, **options):
            worker = single if args[1] == "lattice" else pool
            pending.append(worker.submit(build, *args, **options))

        def build(part, family, source, pins, top="top", reject=False):
            folder = ROOT / "results" / ("open-" + family)
            out = tmp / "-".join((part.replace("/", "_"), source, pins.stem))
            cmd = [cli, "build", "--native", "--device", part, "--top", top, "--constraints", pins,
                   folder / (source + ".v"), "-o", out]
            if family == "lattice":
                cmd += ["--seeds", "1"]
            r = subprocess.run(cmd, capture_output=True, cwd=ROOT, timeout=180)
            if reject:
                assert r.returncode not in (0, 3) and not list(out.rglob("design.*")), (part, r)
                return
            assert r.returncode == 3, (part, r.stdout[-600:], r.stderr[-600:])
            report = json.loads((out / "bitstream.json").read_bytes())
            ext = {"ep4": "rbf", "lattice": "bit", "virtex": "bit",
                   "ice65": "bin", "xc4k": "bin"}.get(family, "jed")
            image = (out / ("design." + ext)).read_bytes()
            assert report["verdict"] == "Unverified" and report["part"] == part
            assert image and report["sha256"] == hashlib.sha256(image).hexdigest()
            print(part, source, len(image), report["sha256"][:12], flush=True)

        floating(cli, tmp, pool, pending)
        data = ROOT / "results"
        check("GAL16V8ZD-12QP", "gal", "top", data / "open-gal/16v8.pcf", reject=True)
        check("GAL16V8ZD-12QP", "gal", "top", data / "open-gal/16v8-zd.pcf")
        check("PALCE16V8H-10JC/4", "gal", "top", data / "open-gal/16v8.pcf")
        bad = tmp / "wrong-clock.pcf"
        bad.write_text((data / "open-pal/16r4.pcf").read_text().replace("clk 1", "clk 3"))
        check("PAL16R4-5PC", "pal", "r4", bad, reject=True)
        check("PAL16R4-5PC", "pal", "r4", data / "open-pal/16r4.pcf")
        check("PAL20L8-5PC", "pal", "l8", data / "open-pal/20l8.pcf")
        check("XCR3064XL-VQ44", "xpla", "top", data / "open-xpla/xcr3064xl-vq44.pcf")
        check("XC9572-PC84", "pld", "top", data / "open-pld/xc9572-pc84.pcf")
        check("XC95144XV-TQ100", "pld", "top", data / "open-pld/xc95144xv-tq100.pcf")
        check("LC4064V-5TN100C", "lc4k", "wide", data / "open-lc4k/wide.pcf")
        for sample in ("bus", "expanded", "clocks", "async"):
            check("ATF1502AS-10JU44", "atf15", sample, data / "open-atf15/plcc44.pcf")
        check("LC4032V-5TN44C", "lc4k", "bus", data / "open-lc4k/t44.pcf")
        check("XC9572XL-VQ44", "pld", "top", data / "open-pld/xc9572xl-vq44.pcf")
        check("EP4CE22F17C6", "ep4", "comb_out", data / "open-ep4/switches.tsv", top="sw")
        check("EP4CE22F17C6", "ep4", "comb_wide", data / "open-ep4/all_gpio_d12.tsv")
        for part, sample in (("PLS100N", "fpla100"), ("N82S153N", "fpla153"),
                             ("PAL20RA10CNS", "ra10")):
            check(part, "spld", sample, data / f"open-spld/{sample}.pcf")
        for sample in ("counter", "ram", "ff"):
            check("ICE65L04F-LCB132C", "ice65", sample, data / "open-ice65/counter.pcf")
        for part, pins in (("XC4003E-PC84", "xc4003e"), ("XC4002XL-PC84", "xc4002xl")):
            check(part, "xc4k", "registered", data / f"open-xc4k/{pins}.pcf")
        check("XC2S15-VQ100", "virtex", "top", data / "open-virtex/xc2s15-vq100.pcf")
        check("XCV50-TQ144", "virtex", "top", data / "open-virtex/xcv50-tq144.pcf")
        pdc = tmp / "device.pdc"
        template = (data / "open-lattice/counter.pdc").read_text()
        pdc.write_text(template.replace("led[0]", "pin").replace("led[1]", "sample"))
        for sample in ("io", "tri", "init", "multi", "dsp"):
            check("LFD2NX-17-8MG121C", "lattice", sample, pdc)
        for job in pending:
            job.result()
        print(len(pending), "feature builds checked", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()
    run(args.cli.resolve(), args.jobs)
