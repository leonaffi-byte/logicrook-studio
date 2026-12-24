# NanoXplore with nxpython

The optional [nxpython adapter](../../scripts/build_nanoxplore.py) runs a Verilog design through a separately installed and licensed NXmap or Impulse. **This is an unverified integration.** The development machine had no nxpython, so no NanoXplore bitstream has been built or loaded into a device.

## Devices

| Device | Variant passed to `setVariantName` | Status |
|---|---|---|
| `NX1H35AS` | `NG-MEDIUM` | Experimental |
| `NX1H140ATSP` | `NG-LARGE` | Experimental |
| `NX2H540TSC` | `NG-ULTRA` | Experimental |
| `NX1H35S` | None documented | Refused |
| `NX2H300TSA` | None documented | Refused |

The three variant names come from the [NXpython specification](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/176652309/NXpython%2Bspecification) and are unchanged in the [Impulse 23.3 edition](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/298197647). NanoXplore ties each to a part on its [NG-MEDIUM](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/11075592), [NG-LARGE](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/11272201) and [NG-ULTRA](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/9961482) pages.

- **NX1H35S.** The [NG-MEDIUM configuration guide](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/33456135) applies only to NX1H35AS and sends NX1H35S users to a separate guide. We found no statement that one `NG-MEDIUM` image suits both.
- **NX2H300TSA.** The [Impulse 23.3 release notes](https://nanoxplore-wiki.atlassian.net/wiki/spaces/NAN/pages/318996595) add ULTRA300 support, but the specification does not give the string to pass to `setVariantName`.

The variant selects the die. The API pages we read have no package or speed grade argument, so check that every location is bonded out in your package.

## Constraints

Constraints are one JSON file with exactly three keys. This shows the format for the [example counter](../quartus/counter.v). The locations are borrowed from the script in the specification and do not describe your board.

```json
{
  "banks": {
    "IOB12": {"voltage": "2.5"},
    "IOB01": {"voltage": "2.5"}
  },
  "pads": {
    "clk": {"bank": "IOB12", "location": "IOB12_D09P", "standard": "LVCMOS"},
    "led[0]": {"bank": "IOB01", "location": "IOB01_D05P", "standard": "LVCMOS", "drive": "2mA"},
    "led[1]": {"bank": "IOB01", "location": "IOB01_D05N", "standard": "LVCMOS", "drive": "2mA"}
  },
  "clocks": [{"port": "clk", "name": "clk", "period_ps": 40000}]
}
```

- **Pads.** NXmap places unassigned ports at random, so the adapter requires an entry for every port bit. `bank`, `location` and `standard` are required. Optional keys are `drive`, `weakTermination`, `slewRate`, `termination`, `terminationReference`, `inputDelayOn`, `inputDelayLine`, `outputDelayOn`, `outputDelayLine`, `differential` and `turbo`. Omitted settings take the tool's defaults, including a pull-up on `weakTermination`.
- **Banks.** `bank` must name an entry in `banks`. It is an adapter check and is not passed to nxpython. The adapter cannot tell whether a location really belongs to that bank.
- **Differential pairs.** Assign the P location only.
- **Clocks.** Periods are whole picoseconds on scalar input ports. Use `[]` for a design without clocks. Generated clocks and SDC files are not supported.

## Build

Yosys or `fpgaflow-synth` is needed to read the port list. Use `--yosys PATH` if it is not on PATH. `--prepare-only` checks the inputs without nxpython.

```sh
python scripts/build_nanoxplore.py --device NX1H35AS --top top --source results/quartus/counter.v --constraints pins.json --out nx-run --nxpython /opt/NanoXplore/impulse/VERSION/bin/nxpython
```

Repeat `--source` for several `.v` files. `--out` must be a new directory. VHDL, SystemVerilog, include files, memory initialization files, vendor IP and embedded eFPGA variants are outside this flow.

The generated `work/build.py` runs synthesis, placement, routing, worst-case timing analysis and `generateBitstream`. The adapter copies the image to `design.nxb` only if the variant reads back correctly, each step succeeds, the error count is zero and the file is not empty. Logs are `ports.log` and `nxpython.log`. Other tool output stays in `work`.

A successful exit does not mean timing was met. Read the timing report. The adapter does not parse the `.nxb` format, check the device recorded in it, or program hardware.

## Tests

`python tests/nextpnr/test_nanoxplore.py` runs [offline checks](../../tests/nextpnr/test_nanoxplore.py) against a stand-in `nxmap` module that records calls. They show the adapter's behavior, not that the real tool accepts the script. Set `NANOXPLORE_TEST_YOSYS` to a Yosys executable to include a real port check.
