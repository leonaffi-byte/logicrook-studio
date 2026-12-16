# IceStorm patches

The standalone builders and `scripts/install_deps.sh` use `scripts/fetch_sources.sh` to apply
these in order after `patches/ul1k/icestorm-ul1k.patch`.

| Patch | What | Source |
|---|---|---|
| 0001-lm4k-timing | `icefuzz/timings_lm4k.txt`, the iCE40LM1K/2K/4K timing, and icetime `-d lm1k/lm2k/lm4k` (chip database `lm4k`) | Project Combine's open iCE40 database (0BSD or Apache-2.0), speed class of the LM parts, converted by `tools/pc2ice.py` in the layout of `timings_lp8k.txt` |
| 0002-u4k-ir-drv | iCE5LP `IR_DRV` extra cell in icebox's u4k table: enable, 10 current bits, `IRLEDEN`/`IRPWM` inputs, pad (21, 21, 0) | Project Combine's database (ice40t04 `IR_DRV`), coordinates mapped with the RGB and LED current drivers IceStorm already has; the bits match an iCEcube2 build on CM36 (`designs/hip_irdrv_*`) |
| 0003-index-active-nets | Read the chip database in blocks and defer indexing net segments until the programmed switches identify the connected nets. The delay tables and path analysis stay unchanged. | LogicRook |

How far to trust it: the converter rebuilds all eight existing IceStorm timing files from the same database with 0.00 % error
on every value it maps, including the three it was not fitted on (u4k, up5k, ul1k), which share the LM parts' derating. The LM class lists one pad bank type;
the one `IO_PAD` line LP8K takes from its second type uses it. Not
checked against iCEcube2's timer or on hardware.
