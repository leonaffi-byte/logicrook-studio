"""Generate the board index offline from the same catalogs as LogicRook Studio."""
import argparse
import csv
import json
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "boards"


def read(path):
    with path.open(encoding="utf-8", newline="") as src:
        if path.suffix == ".tsv":
            # Repository search syntax uses literal quotes around board aliases.
            return list(csv.DictReader(src, delimiter="\t", quoting=csv.QUOTE_NONE))
        return list(csv.DictReader(src))


def pending(key):
    if key.startswith("de"):
        return "Intel/Altera flow needed"
    if key in {"nexys2", "nexys3", "mojo", "basys2"}:
        return "Older Spartan flow needed"
    if key == "pocket":
        return "Pocket integration and device support needed"
    return "UltraScale+ flow needed"


def generate():
    survey = read(ROOT / "lib/board_survey.tsv")
    profiles = read(ROOT / "lib/boards.tsv")
    panels = read(ROOT / "lib/virtual_boards.tsv")
    io = {}
    for row in read(ROOT / "lib/virtual_io.tsv"):
        for key in row["profiles"].split(","):
            assert key not in io
            io[key] = row
    assert len(survey) >= 50 and len({r["board"] for r in survey}) == len(survey)
    assert survey == sorted(survey, key=lambda r: (-int(r["repositories"]), r["board"]))
    by_id = {r["id"]: r for r in profiles}
    panel_ids = {r["id"] for r in panels}
    assert len(by_id) == len(profiles) and len(panel_ids) == len(panels)
    assert panel_ids.isdisjoint(by_id) and io.keys() <= by_id.keys() | panel_ids
    assert all(p["flow"] == "simulation" and p["board"] == p["id"] for p in panels)
    boards = {r["board"] for r in profiles}
    assert boards <= {r["board"] for r in survey}
    top = survey[:50]
    assert panel_ids == {r["board"] for r in top} - boards
    matched = len(top) - len(panels)
    builds = read(OUT / "builds.csv")
    verified = [p for p in profiles if p["flow"] not in ("gatemate", "cyclonev")]
    cv = read(ROOT / "results/cyclonev/builds.csv")
    experimental = {p["device"] for p in profiles if p["flow"] == "cyclonev"}
    assert {(r["part"],r["template"]) for r in cv} == {(k,t) for k in experimental for t in ("blinky","counter","pwm")}
    assert all(r["rtl"] == r["post_route"] == r["formal"] == "pass" for r in cv)
    preview = read(ROOT / "results/gatemate/builds.csv")
    assert {p["id"] for p in profiles if p["flow"]=="gatemate"} == {"gatemate-evb"}
    assert {r["template"] for r in preview} == {"blinky", "counter", "pwm"}
    assert all(r["rtl"] == r["post_route"] == r["formal"] == "pass" for r in preview)
    assert len(preview) == 3 and len(cv) == 3 * len(experimental)
    for family, board, clocks, rows in (("gatemate", "gatemate-evb", 66048, preview),
                                        ("cyclonev", "de10standard", 262656, cv)):
        evidence = json.loads((ROOT / "results" / family / "pwm.json").read_bytes())
        image, = [r for r in rows if r["template"] == "pwm" and r["part"] == by_id[board]["device"]]
        assert evidence["board"] == board and evidence["comparison"] == "pass"
        assert evidence["clocks"] == clocks and evidence["observed_transitions"] >= 8
        assert evidence["image_sha256"] == image["sha256"]
    cases = {(p["id"], "blinky") for p in verified}
    cases |= {(p["id"], "uart") for p in verified if p["uart_tx"] != "-"}
    captures = read(ROOT / "results/scope/uart.csv")
    assert len(captures) == len({r["board"] for r in captures})
    assert {r["board"] for r in captures} == {key for key, name in cases if name == "uart"}
    for capture in captures:
        assert capture["mhz"] == by_id[capture["board"]]["mhz"]
        assert capture["rtl"] == "pass" and capture["packet_bytes"] == "267"
        assert capture["receiver_baud"] == "115200"
        assert int(capture["clocks_per_bit"]) == int(float(capture["mhz"]) * 1e6 / 115200 + 0.5)
    assert len(cases) == len(builds)
    assert {(r["id"], r["template"]) for r in builds} == cases
    extra = []
    variants = {r["id"] for r in profiles if r["clock_n"] != "-" or r["board"] == "microzed"}
    for language in ("vhdl", "systemverilog"):
        check = read(OUT / f"{language}.csv")
        selected = {(k, t) for k, t in cases if k in variants}
        assert len(check) == len(selected) and {(r["id"], r["template"]) for r in check} == selected
        extra.extend(check)
    for r in builds + extra:
        profile = by_id[r["id"]]
        assert r["simulation"] == r["formal"] == "pass"
        assert r["clock"] == profile["mhz"] and r["package"].lower() == profile["package"].lower()
        assert profile["device"].lower().startswith(r["device"].lower())
        assert float(r["estimated_mhz"]) >= float(r["clock"])
        assert len(r["image"]) == len(r["pins"]) == 64
    date = top[0]["observed_utc"][:10]
    lines = [f"""# Board survey and virtual boards

The {date} survey identified 50 frequently mentioned board lines. **All 50 have virtual panels.** Of those, {matched} also have a build preset and {len(panels)} are simulation only. Across the full catalog, Studio offers **{len(profiles)+len(panels)} named panels**, including {len(profiles)} build presets for {len(boards)} board lines and the simulation-only profiles. The generic virtual FPGA is an extra simulator option, outside the popularity ranking.

## How we ranked boards

We queried [GitHub repository search](https://docs.github.com/en/rest/search/search#search-repositories) for {len(survey)} board lines drawn from hobby, educational and development kits. See [the complete snapshot](../../lib/board_survey.tsv) for queries, UTC timestamps and counts. Each query searches public non-fork repository names, descriptions and topics. Results are sorted by descending repository count, with ties broken by board key. KC705 and ZC702 tied at the cutoff. Click a number for the live query, which can change.

This estimates visibility in public projects. Sales, active users, private projects and boards outside the sample are unknown. Teaching assignments can raise counts. Aliases, variants and ambiguous names can overlap or be missed. One repository can mention multiple boards. Profile coverage means at least one listed configuration of that board line.

## Top 50

| Rank | Board line | Repositories | Build presets or simulation only |
|---:|---|---:|---|"""]
    for rank, item in enumerate(top, 1):
        key = item["board"]
        ids = ", ".join(f"[{p['id']}](#{p['id']})" for p in profiles if p["board"] == key)
        if not ids:
            ids = f"[Simulate](#{key}) / {pending(key)}"
        url = "https://github.com/search?" + urlencode(dict(q=item["query"], type="repositories"))
        lines.append(f"| {rank} | {item['name']} | [{item['repositories']}]({url}) | {ids} |")
    lines.append("""
## Simulation only

Click **Simulate** in New project under Top 50 or use the Virtual FPGA picker. These [panel models](../../lib/virtual_boards.tsv) cannot create hardware projects. External clocks and processor-generated clocks are ideal inputs. Q labels denote logical probes. The links identify the sources used for the modeled signals. For Basys 2 see also the [JP4 settings](https://digilent.com/reference/_media/basys2/basys2_rm.pdf?rev=1440716164#page=3).

| Board and reference | MHz | Outputs | Modeled I/O |
|---|---:|---:|---|""")
    for p in panels:
        lines.append(f'| <a id="{p["id"]}"></a>[{p["name"]}]({p["source"]}) | '
                     f'{p["mhz"]} | {len(p["leds"].split(","))} | {p["summary"]} |')
    lines.append(f"""
## All presets

Choose **Virtual FPGA** from the start screen, then choose a board. See the [simulation tutorial](../../docs/guide/simulation.md) and [CLI guide](../../docs/guide/cli.md). Each link below opens a pinned upstream mapping. The [physical presets](../../lib/boards.tsv) cover the clock, LEDs and optional UART TX. Additional controls in [the panel table](../../lib/virtual_io.tsv) apply to simulation. Counts refer to modeled lines. An RGB LED uses three lines. A dash means this panel omits that control.

| ID | Board and source | MHz | LED lines | Switches | Buttons | Digits | TX pin |
|---|---|---:|---:|---:|---:|---:|---|""")
    for p in sorted(profiles, key=lambda x: x["name"].lower()):
        key = p["id"]
        def count(field):
            value = io.get(key, {}).get(field, "-")
            return "-" if value == "-" else len(value.split(","))
        lines.append(f'| <a id="{key}"></a>{key} | [{p["name"]}]({p["source"]}) | {p["mhz"]} | '
                     f'{len(p["leds"].split(","))} | {count("switches")} | {count("buttons")} | '
                     f'{count("anodes")} | {p["uart_tx"]} |')
    lines.append(f"""
## Validation and limits

The [build record](builds.csv) covers {len(verified)} Blinky projects and {len(builds)-len(verified)} UART projects using seed 1. Each passed the generated simulation and formal checks and met the requested clock in the tool report. The table records the SHA-256 of the constraints and bitstream for this run. Estimates depend on backend and device data. **No physical board was tested.** Verify revision, jumper settings, bank voltages and pin assignments before programming. Zynq support here covers programmable logic only. For the [logic analyzer](../scope/README.md), the {len(captures)} UART presets also passed an independent receiver test in RTL simulation at 115,200 baud.

The [GateMate EVB](../gatemate/README.md) and [Cyclone V](../cyclonev/README.md) previews cover another {len(experimental)+1} presets. Each of the {len(preview)+len(cv)} Blinky, counter and PWM projects passed its RTL test, ran three routing seeds and passed 2,000 cycles of routed simulation and formal equivalence on the selected route. Extended PWM tests checked output transitions on [GateMate EVB](../gatemate/pwm.json) and [DE10-Standard](../cyclonev/pwm.json).

We also built the five profiles below from [SystemVerilog](systemverilog.csv) and [VHDL](vhdl.csv), covering {len(extra)} additional implementations. The VHDL projects use a small Verilog input-buffer wrapper for differential clocks.

- KC705 uses a 200 MHz pair on AD12 and AD11. Its LED banks use different standards. See [AMD UG810](https://docs.amd.com/api/khub/documents/g0YC14NTyJ_D9ZQTSmzzWg/content#page=29).
- ZC706 uses the programmable user clock on AF14 and AG14 at its 156.25 MHz power-up setting. Check the actual oscillator configuration against [AMD UG954](https://docs.amd.com/api/khub/documents/m4fPXowvxKd5JZRfe046WQ/content#page=37). This preset does not use the 200 MHz system clock.
- Red Pitaya STEMlab 125-14 uses the 125 MHz pair on U18 and U19. Simulation supplies ideal complementary inputs. It cannot test termination, skew or input levels.
- MicroZed 7010 and 7020 require [Viktor Nikolov's Rev.4 carrier](https://github.com/viktor-nikolov/MicroZed-carrier-board/tree/0dd0b815d4a9cd19bb2844d35ede2a7a61338a63). The 50 MHz oscillator, LEDs, buttons and USB serial port are on that carrier. The module alone and other carriers have different wiring.
- OrangeCrab 0.1 and 0.2 use different RGB pins. UPduino v3 requires the oscillator connection. The UP5K breakout uses the 12 MHz clock option. EBAZ4205 assumes a clock on N18.
- Tang Primer 20K uses four LEDs starting at N16 to avoid configuration pins. The [LiteX mapping](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/sipeed_tang_primer_20k.py) supplies UART TX. Check your carrier before use.
- The panels simulate HDL and selected digital I/O. The optional 256-byte RAM model does not simulate board DDR. Electrical behavior, CPUs and onboard cables are outside the simulation. Button and switch polarity follows the panel table. Check it against the schematic for your revision.

## Reproduce the checks

Install the required device packs and toolchains, including Icarus Verilog, Gowin and OpenXC7. Run from the repository root. Choose a fresh work folder on a disk with room for all builds. Audit mode reads those same outputs again. The Markdown generator runs offline.

    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work board-run --jobs 4
    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work board-run --audit
    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work vhdl-run --language vhdl --boards kc705 zc706 redpitaya microzed10-v4 microzed20-v4
    python tests/nextpnr/check_board_projects.py --cli gui/target/release/fpgaflow.exe --work sv-run --language systemverilog --boards kc705 zc706 redpitaya microzed10-v4 microzed20-v4
    cargo test --manifest-path gui/Cargo.toml --bin fpgaflow-studio virtual_fpga:: -- --include-ignored
    python scripts/report_boards.py --check

Run both language-specific commands again with --audit. Review each builds.csv and copy it to results/boards as builds.csv, vhdl.csv or systemverilog.csv. Run the generator without the check flag. Keep [license notices](../../THIRD_PARTY_LICENSES.md) and source URLs in sync.
""")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    page = OUT / "README.md"
    content = generate()
    if parser.parse_args().check:
        if content != page.read_text(encoding="utf-8"):
            raise SystemExit("Stale board index. Run scripts/report_boards.py")
    else:
        page.write_bytes(content.encode())
