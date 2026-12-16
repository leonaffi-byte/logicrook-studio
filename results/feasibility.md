# Feasibility of the remaining Lattice families (plan steps 5-9, 2026-11-01)

One note per family: what the open databases hold, what nextpnr and Yosys have, the effort, what blocks it. "Measured" means counted here,
in the trees installed for this work: Project Trellis a31ff70 (2026-10-12), Project Oxide ea3fe12 (2026-07-19), Yosys 0.70, nextpnr 9691ce8c.
Effort figures are my estimates, not measurements. No fuzzing was done and no vendor tool was run for these notes.

**Licence question: open.** No vendor licence text was read: the owner has not given permission. Whether a vendor tool's licence allows
new fuzzing with it is not answered here, for any family. Every step that says "new fuzzing" below depends on that answer. What is quoted
is only what Lattice says on public web pages, and those pages are not the licence.

| Step | Family | Bits in an open database | nextpnr | Yosys | Timing | Tool for new fuzzing | Effort (estimate) |
|---|---|---|---|---|---|---|---|
| 5 | MachXO (LCMXO) | **none** (grid and IO only) | listed, cannot import | no | none | vendor tool (console session) | months |
| 6 | iCE40 LM4K | yes (IceStorm chip database) | no device | not tried (`synth_ice40 -device` has hx, lp, u) | none | iCEcube2 (timing only) | weeks, after permission |
| 7 | CertusPro-NX | started: 56 tile types | no | no | none | Radiant, subscription | months |
| 7 | MachXO5-NX | none found | no | no | none | Radiant, part of the family free | months |
| 8 | MachXO4 | none found | no | no | none | Radiant | months or more |
| 9 | LatticeXP2, LatticeECP2, CrossLink | none found | no | no | none | vendor tool | months each |

## Also unsupported, inside step 3: the two small MachXO2 dies

The plan counts all of MachXO2 as having a database. Measured, LCMXO2-256 and LCMXO2-640 do not, in any useful sense:

| Die | Tile types with no bits | Tiles of those types | Clocked design |
|---|---|---|---|
| LCMXO2-256 | 30 of 41 | 43 of 88 | fails, no DCC |
| LCMXO2-640 | 34 of 46 | 72 of 171 | fails, no DCC |
| the other 11 MachXO2, 3, 3D dies | 10 to 12 of 58 to 76 | 26 to 69 of 322 to 1750 | builds |

The empty types on these two include the centre tiles, IO tiles and, on the 640, its EBR tiles; on the other dies the empty types are mostly dummy and centre-spine tiles, which may have no bits to find (not proven).
Trellis creates DCC bels only on `CENTER_EBR_CIB*` tiles, which these two dies do not have, so nextpnr stops with `no BELs remaining to implement cell type 'DCCA'` on any design with a clock. Of the MachXO2 `fuzzer.py` files, 1 names these parts, against 53 for the 1200 and 23 for the 2000.

So these two parts need new fuzzing like step 5, with the same vendor-tool and licence blockers. The device names import and only a clockless design builds on the 256 (`tristate` probe); even that fails routing on the 640. A bitstream from the 256 build has had no check at all. Effort: weeks to months per die (my estimate), less than step 5 if MachXO2's fuzzers carry over, which is untested.

## Step 5: MachXO (LCMXO256, 640, 1200, 2280)

The plan's "Trellis database exists" is wrong in the sense that matters. Measured: the MachXO part of the Trellis database has tile grids and
IO data for the 4 devices, and 71 tile types with **no configuration bits at all** (0 mux, 0 enum, 0 word, 0 fixed; MachXO2 has 8048 mux, 2563 enum,
154 word, 4329 fixed in 142 tile types). No timing database. Trellis has fuzzers for MachXO2, 3 and 3D (54 in MachXO2), none for MachXO.

nextpnr-machxo2 names the parts (256X, 640X, 1200X, 2280X), but they cannot be imported: `facade_import.py` line 296, `KeyError: 'MachXO'`, because
Trellis has no speed grades for the family. Patching that would give a device with routing nothing can configure, so I did not try. Yosys
`synth_lattice` has no MachXO family.

Open work: fuzzers from zero, with no evidence yet of how much of MachXO2's can be reused, and a timing database.
Needs the vendor tool in a console session (its licence refuses a remote session), and the licence answer. Lattice's licensing page lists MachXO as free in
its tools: https://www.latticesemi.com/en/Support/Licensing. Worth doing only if the owner's board turns out to be one of these parts, which is why
its part number matters first.

## Step 6: iCE40 LM4K

As the plan says, with what could be counted here: the installed IceStorm has `chipdb-lm4k.txt` (17.7 MB, `.device lm4k 26 22`, 551 tile entries) and icepack is there,
but there is no `timings_lm4k.txt` beside the other parts' timing files and nothing in nextpnr's iCE40 architecture files names it. No bitstream was built for it.

Open work: add the device to nextpnr (the chip database format is shared, so small) and a Yosys choice; the timing file is the hard part, and its source would
be iCEcube2's `ice40LM4K.lib`, a Lattice file I must not read without permission. Without it, an LM4K flow could only give bitstreams with no timing figure.
Blocker: that permission. Web search found nothing newer on open LM4K timing.

## Step 7: CertusPro-NX and MachXO5-NX

**CertusPro-NX.** Measured in Project Oxide: one device, LFCPNX-100, 56 tile types (2.3 MB; LIFCL has 199 tile types, 6.0 MB), 12 fuzzers against 50 for LIFCL, no timing, no IP
data. Last fuzzer commits for it are from 2021-07. nextpnr-nexus builds LIFCL only, and the Yosys `synth_lattice` families stop at `lifcl`, `lfd2nx`.
Open work: finish the fuzzers (block RAM, DSP, IO, PLL, and the IP blocks), timing, then the nextpnr and Yosys ends. Lattice's licensing page lists it under Radiant Subscription, not the
free tier: https://www.latticesemi.com/en/Support/Licensing. So besides the licence question it costs money, and Radiant is not installed here.
The Oxide README itself calls this "early investigations": https://github.com/gatecat/prjoxide.

**MachXO5-NX.** No open database or fork found. It is described publicly as a 28 nm FD-SOI Nexus part, so Oxide's approach should carry over (inferred; nothing measured). The
licensing page lists LFMXO5-25, -35, -65 as free in Radiant; -35T, -55T, -65T, -100T need a subscription; others such as -15D say to contact support. A free part would be
the place to start. Needs Radiant, the licence answer, new fuzzing for each die.
## Step 8: MachXO4

No open tool or database found. Public sources: non-volatile 65 nm, 896 to 9400 LUTs, PFUs of 4 slices, HC and HE variants, Radiant only, a free licence tier:
https://www.digikey.ca/en/product-highlight/l/lattice/machxo4-fpga-family, https://www.mouser.ca/lattice-machxo4-fpgas.
Lattice ships a migration tool from MachXO2 and 3:
https://www.latticesemi.com/Products/DesignSoftwareAndIP/IntellectualProperty/IPCore/Migration-Tool-for-MachXO4. That suggests an XO3-like architecture, which would mean the Trellis structure could be reused.
This is an inference only: the bitstream format under Radiant could be entirely different, and no sample was looked at. A first experiment with Radiant (a few small bitstreams, compared to XO3 tiles) would settle it in days;
until then the effort is unknown. Blockers: Radiant not installed, licence question.

## Step 9: LatticeXP2, LatticeECP2, CrossLink (LIF-MD6000)

No open database found for any of the three: Trellis and Oxide have none (both device lists checked here), and web search found none. Fuzzers from zero for each, on older architectures, plus timing, nextpnr and Yosys ends. The licensing page lists
LFE2 and LIF-MD as free in its tools and "LatticeXP" (XP2 is not named on that page; the plan's fact list names it): https://www.latticesemi.com/en/Support/Licensing. Same console session and licence question as step 5.
Published reverse-engineering work on the related ECP3 exists: https://rd.springer.com/content/pdf/10.1007/978-3-030-04537-1_6.pdf. Low demand and no board here: I would leave these last, or leave them out.

## Step 10, for completeness

Certus-N2 is Nexus 2 on TSMC 16 nm FinFET (https://www.latticesemi.com/About/Newsroom/PressReleases/2024/Lattice-Advances-Low-Power-FPGA-Leadership); it and Avant are subscription parts in Radiant on the licensing page, though an older
Radiant page disagrees with it on Avant LAV-AT-E. ECP3 (LFE3) is listed as subscription too. No open tools found for them.

## What Lattice states publicly (not the licence texts)

- Which device needs which licence: https://www.latticesemi.com/en/Support/Licensing; free licences: https://www.latticesemi.com/en/Support/free-software-license.
- Node-locked licences and Remote Desktop: https://www.latticesemi.com/en/Support/AnswerDatabase/6/2/625. Recorded for the owner's information only; nothing was tried here.
- In 2020 a clause about "reverse engineering a bitstream format or other signaling protocol" appeared in the Propel SDK licence and was withdrawn, according to Hackaday about 8 hours after its article:
  https://hackaday.com/2020/06/05/lattice-semiconductor-targets-bitstream-reverse-engineering-in-latest-propel-sdk-license. This is second-hand, about another product, and says nothing about what the vendor tools' licences allow today.
