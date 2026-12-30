# Optimize Gowin designs (`Minimum area` and `Fast build`)

Go beyond Lesson 1002 on a Sipeed Tang Nano 20K: install the optional Gowin area router, compare `Performance`, `Minimum area` and `Fast build` on a 4-tap signed FIR filter, and inspect arithmetic/DSP packing.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:50.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Commands referenced

```powershell
# 1. Install the accelerated packer, both Gowin routers (Performance and Minimum area / Fast build),
#    and the GW2A-18C die database required for MULT18X18 Fmax timing estimates on Tang Nano 20K
python scripts/build_gowin_packer.py --suite $env:FPGAFLOW_GOWIN
python scripts/build_gowin_router.py --jobs 4
python scripts/build_gowin_router.py --area --jobs 4
python scripts/build_gowin_databases.py --die GW2A-18C
fpgaflow doctor

# 2. Simulate the FIR filter and top wrapper
fpgaflow sim gowin_fir

# 3. Compare all three Gowin objectives on the same Tang Nano 20K project and CST
fpgaflow build gowin_fir --seeds 1 --objective performance  -o gw-perf
fpgaflow build gowin_fir --seeds 1 --objective minimum-area -o gw-area
fpgaflow build gowin_fir --seeds 1 --objective fast-build   -o gw-fast
Select-String "Paired .* arithmetic sums" gw-area/best.log,gw-fast/best.log
```

## Steps

1. **Install the Gowin packer, routers and die database for multiplier timing**

   In Lesson 1002 we built a Tang Nano 9K counter with OSS CAD Suite using the default **Performance** objective. Because this lesson optimizes a 4-tap FIR filter with `MULT18X18` multipliers on a Tang Nano 20K (`GW2AR-18C`), install the accelerated packer (`build_gowin_packer.py --suite $env:FPGAFLOW_GOWIN`), both LogicRook Gowin routers (`build_gowin_router.py` for **Performance**, and `build_gowin_router.py --area` for **Minimum area** and **Fast build**), and the matching die database with `python scripts/build_gowin_databases.py --die GW2A-18C` (`GW2AR-18C` uses the `GW2A-18C` die database). Run `fpgaflow doctor` to confirm **Minimum area available**. Without the die multiplier database and matching routers, a multiplier design can still build an image, but the main Fmax estimate stays blank and reports **Not fully verified**.

2. **Open the Tang Nano 20K 4-tap FIR filter starter**

   Open `start/gowin_fir`. It targets the Sipeed Tang Nano 20K (`GW2AR-18C:GW2AR-LV18QN88C8/I7`, `QFN88`, 27 MHz) with clock on pin `4` and six active-low LEDs on pins `15` through `20` in `pins.cst`. Inside `fir_mac.v`, `fir_core` runs four 16-bit signed multipliers into a 36-bit carry-chain accumulator, driven by an internal LFSR so the design fits the board's pins cleanly.

3. **Run the self-checking testbench first**

   Press **F5** to run `tb_fir_mac.v`. The testbench checks `fir_core` against an exact signed impulse and negative step response, and checks `fir_mac` for clean active-low LED outputs after power-on reset.

4. **Measure the Performance baseline**

   In `start/gowin_fir/design.cfg`, `OBJECTIVE` is set to `performance`. Press **Ctrl+B** (or run `fpgaflow build`) and note the **LUT4**, **ALU**, **DFF**, multiplier count and estimated Fmax in **Reports**.

5. **Switch to Minimum area to pack registers with arithmetic cells**

   In **Build settings → Objective**, switch to **Minimum area** (`OBJECTIVE=minimum-area` in `finish/gowin_fir/design.cfg`) and rebuild. Minimum area maps to four-input LUTs with ABC9 area recovery and places compatible flip-flops right next to arithmetic ALU cells, eliminating pass-through LUT4s — look for `Paired ... arithmetic sums` in `best.log`.

6. **Try Fast build for quicker edit-and-test cycles**

   Switch **Objective** to **Fast build** (`fast-build`). It keeps the same four-input mapping and arithmetic register packing, skips the final ABC9 `&mfs` pass, and tries Router2 with alternate weights on eligible multiplier designs — automatically retrying with Router1 if timing or clock routing misses.

7. **Compare in History and check GW5A-25A DSP mapping**

   Open **Reports → History** to compare LUT4s, flip-flops, estimated Fmax and build time side by side — all three builds keep the same simulation and formal checks. On newer GW5A-25A parts with the multiplier timing database installed, all three objectives also map eligible 16-bit signed products onto `MULTALU27X18` DSP blocks. As with Lesson 1002, verify timing and electrical settings before loading a `.fs` image onto hardware.
