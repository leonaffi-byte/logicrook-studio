// SPDX-License-Identifier: MPL-2.0
//! Additional vendor-free implementation targets. Keep the whitelist separate
//! from the broader synthesis and vendor catalogs. Never infer a pinout.
use super::*;
use std::sync::OnceLock;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Flow {
    Certus,
    Virtex7,
    Spartan,
    CoolRunner,
    GreenPak,
    Max,
    Cyclone10,
    Cyclone4,
    Gal,
    Pal,
    Xpla,
    Pld,
    Lc4k,
    Atf15,
    Atf1508,
    MaxV,
    Ice65,
    Xc4k,
    Virtex,
    Virtex4,
    Virtex5,
    Spld,
    Spartan3,
    Virtex2,
    Virtex6,
    VirtexV7,
    Spartan6,
}

impl Flow {
    pub fn linux(self) -> bool {
        matches!(
            self,
            Self::GreenPak | Self::Max | Self::Cyclone10 | Self::Atf1508
        )
    }

    /// Drivers with data sheet delays. They accept an optional clock target
    /// and export nothing when the estimate misses it.
    pub fn timed(self) -> bool {
        self.clock_flag().is_some()
    }

    pub(super) fn clock_flag(self) -> Option<&'static str> {
        match self {
            Self::Pld | Self::Xpla | Self::Lc4k | Self::CoolRunner => Some("--mhz"),
            Self::Max | Self::MaxV => Some("--freq"),
            _ => None,
        }
    }

    /// Drivers that import scripts/open_gal.py and its helpers.
    fn uses_gal(self) -> bool {
        matches!(
            self,
            Self::Gal
                | Self::Pal
                | Self::Spld
                | Self::Pld
                | Self::Xpla
                | Self::Lc4k
                | Self::Atf15
                | Self::Atf1508
                | Self::MaxV
                | Self::Virtex
                | Self::Spartan3
                | Self::Virtex2
                | Self::CoolRunner
        )
    }

    pub(super) fn name(self) -> &'static str {
        match self {
            Self::Certus => "Oxide Certus-NX",
            Self::Virtex7 => "OpenXC7 Virtex-7",
            Self::Gal => "LogicRook GAL",
            Self::Pal => "LogicRook PAL",
            Self::Xpla => "LogicRook XPLA3",
            Self::Pld => "LogicRook XC9500",
            Self::Lc4k => "LogicRook ispMACH 4000",
            Self::Atf15 => "LogicRook ATF15xx",
            Self::Atf1508 => "LogicRook ATF1508",
            Self::MaxV => "LogicRook MAX II and MAX V",
            Self::Ice65 => "LogicRook iCE65",
            Self::Xc4k => "LogicRook classic Xilinx",
            Self::Virtex => "LogicRook Virtex",
            Self::Virtex4 => "LogicRook Virtex-4",
            Self::Virtex5 => "LogicRook Virtex-5",
            Self::Virtex6 => "LogicRook Virtex-6",
            Self::VirtexV7 => "LogicRook Virtex-7",
            Self::Spartan6 => "LogicRook Spartan-6",
            Self::Spld => "LogicRook small PLD",
            Self::Spartan3 => "LogicRook Spartan-3",
            Self::Virtex2 => "LogicRook Virtex-II",
            Self::Cyclone4 => "Open Cyclone IV E",
            Self::Spartan => "Silinx",
            Self::CoolRunner => "LogicRook CoolRunner-II",
            Self::GreenPak => "OpenFPGA GreenPAK4",
            Self::Max => "Open MAX",
            Self::Cyclone10 => "Open Cyclone 10 LP",
        }
    }

    pub(super) fn scope(self) -> &'static str {
        match self {
            Self::Certus => {
                "Shared-die routing and frame readback. Check binned resource and timing limits."
            }
            Self::Cyclone4 => "DE0-Nano, up to ten LABs. Measured pin groups, combinational outputs and rising-edge R8 clocks. No timing analysis.",
            Self::Virtex7 => {
                "Combinational logic or up to two independent differential IBUFDS clocks. Timing uses the -2 model for all grades."
            }
            Self::Gal => "GAL mode. Pin-constrained logic and D registers. Check dedicated enable and power-down pins. Data sheet timing where the grade is listed.",
            Self::Pal => "Fixed active-low PAL outputs. Check the register bank's dedicated active-low output enable. Data sheet timing where the grade is listed.",
            Self::Spld => "Small PAL, XOR and asynchronous PAL, PEEL and FPLA fuse maps. JEDEC readback. Data sheet timing where the grade is listed.",
            Self::Xpla => "Experimental XPLA3. Physical pad constraints and JEDEC readback. Data sheet timing estimates.",
            Self::Pld => "Experimental XC9500 family. Physical pad constraints and JEDEC readback. Data sheet timing estimates.",
            Self::Lc4k => "Experimental ispMACH logic and buried registers. Rising-edge global clocks. Data sheet timing estimates. Check electrical settings.",
            Self::Atf15 => "Experimental AS-series logic, up to three clock and edge combinations, bidirectional pads and buried logic. JTAG reserved. Data sheet timing where the grade is listed.",
            Self::Atf1508 => "Linux/WSL. Experimental MAX mapping and ATF1508 JEDEC readback. Data sheet timing where the grade is listed.",
            Self::MaxV => "Experimental MAX II and MAX V logic. Image readback and simulation. Handbook timing estimates.",
            Self::Virtex => "Experimental Spartan-II, Spartan-IIE and Virtex logic. LVTTL pads, no block RAM or DLL. Image readback proof. No timing analysis.",
            Self::Virtex4 | Self::Virtex5 => "Designs of up to 6,000 cells with two clocks. All pads use LVCMOS25, or LVCMOS33 with set_io -io_std. Block RAM and multipliers. Image readback. No timing analysis.",
            Self::Virtex6 => "Designs of up to 6,000 cells with two clocks. All pads use LVCMOS25. Block RAM and multipliers. Image readback. No timing analysis.",
            Self::Spartan6 => "Designs of up to 6,000 cells with up to 16 clocks. All pads use LVCMOS33, or LVCMOS25 with set_io -io_std. Drive strength assumes a VCCAUX of 2.5 V. Block RAM and multipliers. Image readback. No timing analysis.",
            Self::VirtexV7 => "Designs of up to 6,000 cells with two clocks. All pads use LVCMOS18, or LVCMOS25 and LVCMOS33 on HR pads with set_io -io_std. Block RAM and multipliers. Image readback. No timing analysis.",
            Self::Xc4k => "Experimental XC2000 to XC5200, XC4000XL and Spartan-XL logic. Raw serial image with readback proof. No routed timing.",
            Self::Ice65 => "Experimental iCE65 logic, carry chains, block RAM and bidirectional pads. SRAM image readback. No timing analysis.",
            Self::Spartan => "Experimental Silinx routing. Some packages have partial I/O coverage. XC timing estimates only. No automotive qualification.",
            Self::Spartan3 => "Experimental Spartan-3, 3A, 3AN and 3A DSP logic, block RAM and multipliers. Pads use LVCMOS33, or LVCMOS25 with set_io -io_std. Image readback proof. No timing analysis.",
            Self::Virtex2 => "Experimental Virtex-II and Virtex-II Pro logic, block RAM and multipliers. Pads use LVCMOS33, or LVCMOS25 with set_io -io_std. No processor or transceiver. Image readback proof. No timing analysis.",
            Self::CoolRunner => "Experimental CoolRunner-II. Pads use LVCMOS18 unless set_io -io_std says otherwise. JEDEC readback. Data sheet timing estimates.",
            Self::GreenPak => "Linux/WSL. Indexed ASCII image. Check analog configuration and pin voltages separately.",
            Self::Max => "Linux/WSL. MAX logic and bidirectional I/O. Data sheet timing for most grades.",
            Self::Cyclone10 => "Linux/WSL. Experimental 10CL016YU256 routing. See pin and logic limits.",
        }
    }

    pub(super) fn evidence(self) -> &'static str {
        match self {
            Self::Certus => "results/open-lattice/README.md",
            Self::Virtex7 => "results/open-xc7/README.md",
            Self::Cyclone4 => "results/open-ep4/README.md",
            Self::Spartan => "results/open-spartan/README.md",
            Self::Gal => "results/open-gal/README.md",
            Self::Pal => "results/open-pal/README.md",
            Self::Xpla => "results/open-xpla/README.md",
            Self::Pld => "results/open-pld/README.md",
            Self::Lc4k => "results/open-lc4k/README.md",
            Self::Atf15 | Self::Atf1508 => "results/open-atf15/README.md",
            Self::MaxV => "results/open-maxv/README.md",
            Self::Ice65 => "results/open-ice65/README.md",
            Self::Xc4k => "results/open-xc4k/README.md",
            Self::Virtex => "results/open-virtex/README.md",
            Self::Virtex4 => "results/open-virtex4/README.md",
            Self::Virtex5 => "results/open-virtex5/README.md",
            Self::Virtex6 => "results/open-virtex6/README.md",
            Self::VirtexV7 => "results/open-virtex7/README.md",
            Self::Spartan6 => "results/open-spartan6/README.md",
            Self::Spld => "results/open-spld/README.md",
            Self::Spartan3 => "results/open-spartan3/README.md",
            Self::Virtex2 => "results/open-virtex2/README.md",
            Self::CoolRunner => "results/open-xc2c/README.md",
            Self::GreenPak => "results/openfpga/README.md",
            Self::Max | Self::Cyclone10 => "results/open-intel/README.md",
        }
    }

    /// Bind a driver's evidence to the image before offering either for export.
    pub(super) fn checked_notices(
        self,
        out: &Path,
        part: &str,
        digest: &str,
        req: &Request,
        prom_sha256: Option<&str>,
    ) -> Result<Vec<String>, Error> {
        let (file, target) = match self {
            Self::CoolRunner
            | Self::GreenPak
            | Self::Gal
            | Self::Pal
            | Self::Xpla
            | Self::Pld
            | Self::Lc4k
            | Self::Atf15
            | Self::Atf1508
            | Self::Ice65
            | Self::Xc4k
            | Self::Virtex
            | Self::Virtex4
            | Self::Virtex5
            | Self::Virtex6
            | Self::VirtexV7
            | Self::Spartan6
            | Self::Spartan3
            | Self::Virtex2
            | Self::Spld => ("summary.json", "part"),
            Self::Cyclone4 | Self::MaxV => ("summary.json", "device"),
            Self::Cyclone10 | Self::Max => ("design.json", "device"),
            Self::Certus => ("certus.json", "device"),
            Self::Virtex7 => ("readback.json", "part"),
            Self::Spartan => ("result.json", "part"),
        };
        let bad = || {
            Error(
                EXIT_BUILD_FAILED,
                format!(
                    "Invalid or mismatched {} report for {part} ({file})",
                    self.name()
                ),
            )
        };
        let r: serde_json::Value =
            serde_json::from_slice(&fs::read(out.join(file))?).map_err(|_| bad())?;
        let hash = if self == Self::Spartan {
            "bitstream_sha256"
        } else {
            "sha256"
        };
        if !r[target]
            .as_str()
            .is_some_and(|s| s.eq_ignore_ascii_case(part))
            || r[hash] != digest
        {
            return Err(bad());
        }
        let number = |key: &str| r[key].as_u64().ok_or_else(bad);
        let mut notes = vec![self.scope().to_owned()];
        let detail = match self {
            Self::GreenPak => format!("Image logic comparison — {}", r["equivalence"].as_str().ok_or_else(bad)?),
            Self::MaxV => {
                if r["readback"]["proof"] != "passed" { return Err(bad()); }
                let n = r["readback"]["vectors"].as_u64().filter(|&n| n > 0).ok_or_else(bad)?;
                format!("Decoded logic proof passed. Compared {n} simulation vectors. Used {} logic cells.", number("logic_cells")?)
            }
            Self::Virtex | Self::Spartan3 | Self::Virtex2 => {
                let pads = r["io_standard"].as_str().filter(|s| s.starts_with("LV")).ok_or_else(bad)?;
                let blocks = if self == Self::Virtex {
                    String::new()
                } else {
                    format!(". Hard blocks: {} RAM and {} multiplier", number("block_rams")?, number("multipliers")?)
                };
                format!("Compared {} functions in the decoded image with synthesis. Used {} LUTs and {} registers{blocks}. Pads use {pads}. Check the bank voltages.", number("functions_checked")?, number("luts")?, number("registers")?)
            }
            Self::Virtex4 | Self::Virtex5 | Self::Virtex6 | Self::VirtexV7 | Self::Spartan6 => {
                let standard = r["iostandard"].as_str().filter(|s| matches!(*s, "LVCMOS18" | "LVCMOS25" | "LVCMOS33")).ok_or_else(bad)?;
                format!(
                    "Traced {} routing switches in the decoded image and compared its functions with synthesis. Hard blocks: {} RAM and {} multiplier. \
                     All pads use {standard} 12 mA slow. Check the bank voltages.",
                    number("switches")?, number("block_rams")?, number("multipliers")?
                )
            }
            Self::Xc4k => {
                if r["verified"] != true { return Err(bad()); }
                format!("Proved the decoded image against synthesis. Used {} LUTs and {} registers.", number("luts")?, number("registers")?)
            }
            Self::Ice65 => format!("Compared the decoded image with synthesis. Used {} logic cells and {} block RAMs.", number("logic_cells")?, number("ram_blocks")?),
            Self::Pld | Self::Xpla | Self::Lc4k | Self::CoolRunner => format!("Checked {} fuses and {} local macrocell combinations.", number("fuses")?, number("combinations")?),
            Self::Gal | Self::Pal | Self::Spld | Self::Atf15 | Self::Atf1508 => format!("Checked {} fuses and {} input and state combinations.", number("fuses")?, number("combinations")?),
            Self::Max => format!("Compared {} simulation vectors. Used {} of {} macrocells, including {} tri-state pins.", number("vectors")?, number("macrocells")?, number("macrocells_total")?, number("tristate_pins")?),
            Self::Cyclone4 => {
                if r["register_step"] != "SAT passed" { return Err(bad()); }
                format!("SAT comparison passed. Used {} logic elements and {} carry chains.", number("logic_elements")?, number("carry_chains")?)
            }
            Self::Cyclone10 => {
                if r["source_proof"] != "Yosys equiv" || r["certificate"] != "c10lp strict" { return Err(bad()); }
                format!("Equivalence passed. Checked {} frame CRCs and simulated {} cycles.", number("crc_frames")?, number("simulated_cycles")?)
            }
            Self::Virtex7 => format!("Matched {} set bits in frame readback.", number("bits_compared")?),
            Self::Certus => format!("Selected placement seed {}.", number("selected_seed")?),
            Self::Spartan => {
                let opts = &req.spartan;
                if r["exported"] != true || r["timing_met"] != true
                    || r["startup_clk"] != opts.clock() || r["effort"] != opts.effort()
                    || r["opt_goal"] != opts.goal() || r["top"] != req.top
                    || r["prom_bin_sha256"].as_str() != prom_sha256
                    || (opts.prom_bin && r["prom_bin_file"] != "design.bin")
                    || (!opts.prom_bin && out.join("design.bin").exists())
                { return Err(bad()); }
                let checks = r["crc_checks"].as_array().ok_or_else(bad)?;
                if checks.is_empty() || checks.iter().any(|c| !c["computed"].is_u64() || c["computed"] != c["expected"]) { return Err(bad()); }
                let seed = r["seed_search"]["selected_seed"].as_u64().ok_or_else(bad)?;
                let first = u64::from(opts.seed.unwrap_or(1));
                let tried = r["seed_search"]["tried_seeds"].as_u64().ok_or_else(bad)?;
                if !(1..=8).contains(&tried)
                    || req.seeds.is_some_and(|n| u64::from(n) != tried)
                    || !(first..first + tried).contains(&seed)
                { return Err(bad()); }
                if opts.prom_bin {
                    notes.push("design.bin contains the raw configuration payload from design.bit.".into());
                }
                format!("Selected placement seed {seed} from {tried} attempts. Matched {} CRCs. Startup clock is {}.", checks.len(), opts.clock())
            }
        };
        notes.push(detail);
        let timing = &r["timing"];
        let target = req.mhz.trim().parse::<f64>().ok();
        if self.timed() && target.is_some() {
            let checked = [&timing["target_mhz"], &r["target_mhz"]];
            if !checked.iter().any(|v| v.as_f64() == target) || !timing.is_object() {
                return Err(bad());
            }
        }
        if self.timed() && timing["speed_grade"].is_string() {
            let grade = timing["speed_grade"].as_str().ok_or_else(bad)?;
            let source = timing["source"]["document"].as_str().unwrap_or("data sheet");
            notes.push(if timing["speed_grade_assumed"] == true {
                format!("The part code has no speed grade. Timing assumes the slowest listed grade {grade} from {source}.")
            } else {
                format!("Timing uses worst-case delays for grade {grade} from {source}.")
            });
        } else if timing["available"] == true || matches!(self, Self::Max | Self::MaxV) {
            if let Some(source) = timing["source"].as_str() {
                notes.push(format!("Timing uses worst-case delays from {source}."));
            }
        }
        if let Some(mhz) = r["estimated_mhz"]
            .as_f64()
            .or_else(|| r["seed_search"]["best_max_freq_mhz"].as_f64())
        {
            notes.push(if timing["scope"] == "logic only" {
                format!("Logic delays alone allow {mhz:.2} MHz. Routing and I/O delays are not modeled, so the real limit is lower.")
            } else {
                format!("Estimated maximum frequency {mhz:.2} MHz. Review the timing report.")
            });
        }
        Ok(notes)
    }

    pub(super) fn stage(
        self,
        lib: &Path,
        scripts: &Path,
    ) -> std::io::Result<(&'static str, &'static str)> {
        macro_rules! data {
            ($file:literal) => {
                fs::write(
                    lib.join($file),
                    include_bytes!(concat!("../../../../lib/", $file)),
                )?
            };
        }
        macro_rules! driver {
            ($file:literal) => {
                ($file, include_str!(concat!("../../../../scripts/", $file)))
            };
        }
        let (name, code) = driver!("open_tristate.py");
        fs::write(scripts.join(name), code)?;
        if self.timed() || self == Self::GreenPak {
            data!("open_cpld_timing.tsv");
            let (name, code) = driver!("open_cpld_timing.py");
            fs::write(scripts.join(name), code)?;
        }
        if self.uses_gal() {
            data!("open_gal.tsv");
            for (name, code) in [
                driver!("open_gal.py"),
                driver!("open_gal_pins.py"),
                driver!("open_spld_timing.py"),
            ] {
                fs::write(scripts.join(name), code)?;
            }
        }
        Ok(match self {
            Self::Certus => {
                data!("open_lattice.tsv");
                data!("radiant_parts.tsv");
                driver!("open_lattice.py")
            }
            Self::Gal => driver!("open_gal.py"),
            Self::Spld => {
                data!("open_spld.tsv");
                driver!("open_spld.py")
            }
            Self::Atf1508 => {
                data!("open_atf1508.tsv");
                data!("open_atf1508_lock.tsv");
                data!("open_intel_max_lock.tsv");
                data!("open_intel_max_parts.tsv");
                data!("open_intel_max_timing.tsv");
                let (name, code) = driver!("open_intel_max.py");
                fs::write(scripts.join(name), code)?;
                driver!("open_atf1508.py")
            }
            Self::Pal => {
                data!("open_pal.tsv");
                driver!("open_pal.py")
            }
            Self::Xpla => {
                data!("open_xpla.tsv");
                data!("open_xpla.json.gz");
                let (name, code) = driver!("open_pld.py");
                fs::write(scripts.join(name), code)?;
                driver!("open_xpla.py")
            }
            Self::CoolRunner => {
                data!("open_xc2c.json.gz");
                data!("open_xc2c_prims.v");
                for (name, code) in [driver!("open_pld.py"), driver!("open_xpla.py")] {
                    fs::write(scripts.join(name), code)?;
                }
                driver!("open_xc2c.py")
            }
            Self::Pld => {
                data!("open_pld.tsv");
                data!("open_pld.json.gz");
                driver!("open_pld.py")
            }
            Self::Lc4k => {
                data!("open_lc4k.tsv");
                driver!("open_lc4k.py")
            }
            Self::Atf15 => {
                data!("open_atf15.tsv");
                data!("open_atf15.json.gz");
                driver!("open_atf15.py")
            }
            Self::MaxV => {
                data!("open_maxv.tsv");
                data!("open_maxv_pins.tsv");
                data!("open_maxv_240z.tsv");
                data!("open_maxv_570z.tsv");
                data!("open_maxv_1270z.tsv");
                data!("open_maxv_2210z.tsv");
                let (name, code) = driver!("open_maxv_image.py");
                fs::write(scripts.join(name), code)?;
                driver!("open_maxv.py")
            }
            Self::Virtex | Self::Spartan3 | Self::Virtex2 => {
                // Spartan-3 shares the Virtex packer, router and checker, and Virtex-II builds on Spartan-3.
                for (name, code) in [
                    driver!("open_virtex_grid.py"),
                    driver!("open_virtex_decode.py"),
                    driver!("open_virtex_check.py"),
                    driver!("open_virtex_pack.py"),
                    driver!("open_virtex_route.py"),
                ] {
                    fs::write(scripts.join(name), code)?;
                }
                if self == Self::Virtex {
                    data!("open_virtex.tsv");
                    data!("open_virtex.json.gz");
                    driver!("open_virtex.py")
                } else {
                    data!("open_spartan3.tsv");
                    data!("open_spartan3.json.gz");
                    if self == Self::Virtex2 {
                        data!("open_virtex2.tsv");
                        data!("open_virtex2.json.gz");
                        for (name, code) in [
                            driver!("open_spartan3.py"),
                            driver!("open_virtex2_blocks.py"),
                            driver!("open_virtex2_codec.py"),
                            driver!("open_virtex2_decode.py"),
                            driver!("open_virtex2_grid.py"),
                        ] {
                            fs::write(scripts.join(name), code)?;
                        }
                    }
                    for (name, code) in [
                        driver!("open_virtex.py"),
                        driver!("open_spartan3_blocks.py"),
                        driver!("open_spartan3_grid.py"),
                        driver!("open_spartan3_decode.py"),
                        driver!("open_spartan3_route.py"),
                    ] {
                        fs::write(scripts.join(name), code)?;
                    }
                    if self == Self::Spartan3 {
                        driver!("open_spartan3.py")
                    } else {
                        driver!("open_virtex2.py")
                    }
                }
            }
            Self::Virtex4 | Self::Virtex5 => {
                // The Virtex-4 driver shares the Virtex-5 mapper and router.
                data!("open_virtex5.json.gz");
                for (name, code) in [
                    driver!("open_virtex5_codec.py"),
                    driver!("open_virtex5_route.py"),
                    driver!("open_virtex5_check.py"),
                    driver!("open_virtex5_blocks.py"),
                    driver!("open_virtex5.py"),
                ] {
                    fs::write(scripts.join(name), code)?;
                }
                if self == Self::Virtex5 {
                    driver!("open_virtex5.py")
                } else {
                    data!("open_virtex4.json.gz");
                    let (name, code) = driver!("open_virtex4_codec.py");
                    fs::write(scripts.join(name), code)?;
                    driver!("open_virtex4.py")
                }
            }
            Self::Spartan6 => {
                data!("open_spartan6.json.gz");
                for (name, code) in [
                    driver!("open_spartan6_blocks.py"),
                    driver!("open_spartan6_check.py"),
                    driver!("open_spartan6_codec.py"),
                    driver!("open_spartan6_pack.py"),
                    driver!("open_spartan6_route.py"),
                ] {
                    fs::write(scripts.join(name), code)?;
                }
                driver!("open_spartan6.py")
            }
            Self::Virtex6 | Self::VirtexV7 => {
                // The Virtex-7 driver shares the Virtex-6 mapper and router.
                data!("open_virtex6.json.gz");
                for (name, code) in [
                    driver!("open_virtex6_codec.py"),
                    driver!("open_virtex6_route.py"),
                    driver!("open_virtex6_check.py"),
                    driver!("open_virtex5_blocks.py"),
                ] {
                    fs::write(scripts.join(name), code)?;
                }
                if self == Self::Virtex6 {
                    driver!("open_virtex6.py")
                } else {
                    data!("open_virtex7.json.gz");
                    for (name, code) in [
                        driver!("open_virtex6.py"),
                        driver!("open_virtex7_codec.py"),
                        driver!("open_virtex7_route.py"),
                        driver!("open_virtex7_check.py"),
                    ] {
                        fs::write(scripts.join(name), code)?;
                    }
                    driver!("open_virtex7.py")
                }
            }
            Self::Xc4k => {
                data!("open_xc4k.tsv");
                data!("open_xc4k.json.gz");
                for (name, code) in [
                    driver!("open_xc4k_fabric.py"),
                    driver!("open_xc4k_2000.py"),
                    driver!("open_xc4k_3000.py"),
                    driver!("open_xc4k_4000.py"),
                    driver!("open_xc4k_decode.py"),
                ] {
                    fs::write(scripts.join(name), code)?;
                }
                driver!("open_xc4k.py")
            }
            Self::Ice65 => {
                data!("open_ice65.tsv");
                data!("open_ice65.json.gz");
                for (name, code) in [
                    driver!("open_ice65_image.py"),
                    driver!("open_ice65_route.py"),
                    driver!("open_ice65_verify.py"),
                ] {
                    fs::write(scripts.join(name), code)?;
                }
                driver!("open_ice65.py")
            }
            Self::Virtex7 => {
                data!("open_xc7.tsv");
                data!("open_xc7_pins.tsv");
                driver!("open_xc7.py")
            }
            Self::Cyclone4 => {
                data!("open_ep4.tsv");
                driver!("open_ep4.py")
            }
            Self::Spartan => {
                data!("open_spartan.tsv");
                data!("open_spartan_pins.tsv");
                data!("open_spartan_unbonded.json.gz");
                driver!("open_experimental_spartan.py")
            }
            Self::GreenPak => {
                data!("coolrunner2.tsv");
                driver!("openfpga_build.py")
            }
            Self::Max | Self::Cyclone10 => {
                let (name, code) = if self == Self::Max {
                    data!("open_intel_max_lock.tsv");
                    data!("open_intel_max_parts.tsv");
                    data!("open_intel_max_timing.tsv");
                    driver!("open_intel_max.py")
                } else {
                    data!("open_intel_lock.tsv");
                    data!("open_intel_parts.tsv");
                    data!("open_intel_pins.tsv");
                    driver!("open_intel.py")
                };
                fs::write(scripts.join(name), code)?;
                driver!("run_open_intel.py")
            }
        })
    }

    pub(super) fn configure(self, cmd: &mut Command, req: &Request) -> Result<(), Error> {
        let tc = || crate::core::locate_repo_root().and_then(|root| NativeToolchain::detect(&root));
        if matches!(
            self,
            Self::Gal | Self::Pal | Self::Spld | Self::Pld | Self::Xpla | Self::Atf15 | Self::Ice65 | Self::Xc4k | Self::Virtex | Self::Virtex4 | Self::Virtex5 | Self::Virtex6 | Self::VirtexV7
                | Self::Spartan6 | Self::Spartan3 | Self::Virtex2 | Self::CoolRunner
        ) {
            let synth = if let Some(prefix) = req.tool.as_ref() {
                find_exe(
                    &std::path::absolute(prefix)?.join("bin"),
                    &["fpgaflow-synth", "yosys"],
                )
            } else {
                tc().and_then(|tools| tools.synth)
            }
            .ok_or_else(|| "Install the native Yosys toolchain.".to_string())?;
            cmd.arg("--yosys").arg(synth);
            return Ok(());
        }
        let installed = |key: &str, name: &str| {
            override_path(key).or_else(|| {
                if cfg!(windows) {
                    override_path("LOCALAPPDATA").map(|dir| dir.join("LogicRook").join(name))
                } else {
                    override_path("HOME").map(|dir| dir.join(".local/share/logicrook").join(name))
                }
            })
        };
        let path = req
            .tool
            .clone()
            .or_else(|| match self {
                Self::Certus | Self::MaxV => tc().map(|tools| tools.root),
                Self::Spartan => installed("FPGAFLOW_SILINX", "silinx"),
                Self::Virtex7 => installed("FPGAFLOW_OPEN_V7", "open-v7"),
                Self::Lc4k => installed("FPGAFLOW_LC4K", "lc4k"),
                Self::Cyclone4 => installed("FPGAFLOW_OPEN_EP4", "open-ep4"),
                _ => None,
            })
            .ok_or_else(|| {
                format!(
                    "Supply the installed {} folder via --tool. See {}.",
                    self.name(),
                    self.evidence()
                )
            })?;
        cmd.arg("--toolchain").arg(std::path::absolute(path)?);
        if matches!(self, Self::Virtex7 | Self::Cyclone4 | Self::Lc4k | Self::Spartan) {
            if let Some(yosys) = tc().and_then(|tools| tools.synth) {
                cmd.arg("--yosys").arg(yosys);
            } else if !matches!(self, Self::Virtex7 | Self::Spartan) {
                return Err("Install the native Yosys toolchain.".to_string().into());
            }
        }
        Ok(())
    }
}

struct Entry {
    family: &'static str,
    backend: Backend,
    codes: Vec<String>,
}

fn catalog() -> &'static BTreeMap<String, Entry> {
    static TABLE: OnceLock<BTreeMap<String, Entry>> = OnceLock::new();
    TABLE.get_or_init(|| {
        let mut table = BTreeMap::new();
        let mut add = |device: &str, family, backend, code: &str| {
            let entry = table.entry(device.to_owned()).or_insert_with(|| Entry {
                family,
                backend,
                codes: vec![],
            });
            entry.codes.push(code.to_owned());
        };
        for code in EOS_PARTS {
            add("EOS-S3", "", Backend::QuickLogic, code);
        }
        for model in ["LFD2NX-9", "LFD2NX-17", "LFD2NX-28"] {
            for code in radiant_codes(model).split(',').filter(|c| !c.is_empty()) {
                add(model, "", Backend::Open(Flow::Certus), code);
            }
        }
        for (text, flow, family) in [
            (
                include_str!("../../../../lib/open_spartan.tsv"),
                Flow::Spartan,
                "",
            ),
            (
                include_str!("../../../../lib/open_ep4.tsv"),
                Flow::Cyclone4,
                "",
            ),
            (
                include_str!("../../../../lib/open_xc7.tsv"),
                Flow::Virtex7,
                "",
            ),
            (
                include_str!("../../../../lib/open_atf1508.tsv"),
                Flow::Atf1508,
                "Atmel ATF15xx",
            ),
            (
                include_str!("../../../../lib/open_lc4k.tsv"),
                Flow::Lc4k,
                "Lattice ispMACH 4000",
            ),
            (
                include_str!("../../../../lib/open_atf15.tsv"),
                Flow::Atf15,
                "Atmel ATF15xx",
            ),
        ] {
            for line in text.lines().skip(1) {
                let mut fields = line.split('\t');
                let model = fields.next().unwrap();
                // Qualified parts have no separate synthesis-only entry.
                let family = match model {
                    "XQ7VX485T" => "Virtex-7",
                    m if m.starts_with("XA3S") => "Spartan-3E",
                    m if m.starts_with("XA6S") => "Spartan-6",
                    _ => family,
                };
                add(model, family, Backend::Open(flow), fields.next().unwrap());
            }
        }
        for (table, flow) in [
            (include_str!("../../../../lib/open_maxv.tsv"), Flow::MaxV),
            (include_str!("../../../../lib/open_pld.tsv"), Flow::Pld),
            (include_str!("../../../../lib/open_xpla.tsv"), Flow::Xpla),
            (include_str!("../../../../lib/open_xc2c.tsv"), Flow::CoolRunner),
            (include_str!("../../../../lib/open_pal.tsv"), Flow::Pal),
            (include_str!("../../../../lib/open_spld.tsv"), Flow::Spld),
            (include_str!("../../../../lib/open_ice65.tsv"), Flow::Ice65),
            (include_str!("../../../../lib/open_xc4k.tsv"), Flow::Xc4k),
        ] {
            for line in table.lines().skip(1) {
                let mut fields = line.split('\t');
                let family = fields.next().unwrap();
                let device = fields.next().unwrap();
                // The XC4000 tables use database names for the Spartan parts.
                let family = match family {
                    "SPARTANXL" => "Spartan-XL",
                    "XC4000EX" if device.ends_with("XL") => "XC4000XL",
                    "XC4000E" if device.starts_with("XCS") => "Spartan",
                    _ => family,
                };
                add(
                    device,
                    family,
                    Backend::Open(flow),
                    fields.next().unwrap(),
                );
            }
        }
        // These models have synthesis entries already, except the automotive, defense and low-power ones. Only add the parts.
        for (table, flow) in [
            (include_str!("../../../../lib/open_virtex.tsv"), Flow::Virtex),
            (include_str!("../../../../lib/open_virtex4.tsv"), Flow::Virtex4),
            (include_str!("../../../../lib/open_virtex5.tsv"), Flow::Virtex5),
            (include_str!("../../../../lib/open_virtex6.tsv"), Flow::Virtex6),
            (include_str!("../../../../lib/open_virtex7.tsv"), Flow::VirtexV7),
            (include_str!("../../../../lib/open_spartan6.tsv"), Flow::Spartan6),
            (include_str!("../../../../lib/open_spartan3.tsv"), Flow::Spartan3),
            (include_str!("../../../../lib/open_virtex2.tsv"), Flow::Virtex2),
        ] {
            for line in table.lines().skip(1) {
                let mut fields = line.split('\t');
                let family = fields.next().unwrap();
                let model = fields.next().unwrap();
                let low_power = matches!(flow, Flow::Virtex6 | Flow::Spartan6) && model.ends_with('L');
                let family = if model.starts_with("XA") || model.starts_with("XQ6") || model.starts_with("XQ7") || low_power { family } else { "" };
                add(model, family, Backend::Open(flow), fields.next().unwrap());
            }
        }
        for line in include_str!("../../../../lib/open_gal.tsv").lines().skip(1) {
            let mut fields = line.split('\t');
            let model = fields.next().unwrap();
            let code = fields.next().unwrap();
            add(
                model,
                if model.starts_with("ATF") {
                    "Atmel ATF"
                } else if model.starts_with("PALCE") {
                    "AMD PALCE"
                } else {
                    "Lattice GAL"
                },
                Backend::Open(Flow::Gal),
                code,
            );
        }
        for model in ["SLG46140V", "SLG46620V", "SLG46621V"] {
            add(model, "GreenPAK4", Backend::Open(Flow::GreenPak), model);
        }
        for (text, flow) in [
            (
                include_str!("../../../../lib/open_intel_max_parts.tsv"),
                Flow::Max,
            ),
            (
                include_str!("../../../../lib/open_intel_parts.tsv"),
                Flow::Cyclone10,
            ),
        ] {
            for line in text
                .lines()
                .filter(|s| !s.starts_with('#') && !s.is_empty())
                .skip(1)
            {
                let mut fields = line.split('\t');
                let code = fields.next().unwrap();
                let family = fields.next().unwrap();
                let model = fields.next().unwrap();
                add(
                    model,
                    if flow == Flow::Max { family } else { "" },
                    Backend::Open(flow),
                    code,
                );
            }
        }
        table
    })
}

impl Backend {
    pub fn native_for_device(row: &DeviceRow) -> Option<Self> {
        if !matches!(row.flow.as_str(), "synth" | "open") {
            return None;
        }
        catalog().get(&row.device).map(|e| e.backend)
    }

    pub fn native_codes(row: &DeviceRow) -> &'static [String] {
        catalog().get(&row.device).map_or(&[], |e| &e.codes)
    }

    pub fn linux(self) -> bool {
        self == Self::QuickLogic || matches!(self, Self::Open(f) if f.linux())
    }
}

pub fn extend(rows: &mut Vec<DeviceRow>) -> Result<(), String> {
    for (device, entry) in catalog() {
        if entry.family.is_empty() {
            let row = rows
                .iter_mut()
                .find(|r| r.flow == "synth" && r.device == *device)
                .ok_or_else(|| format!("Missing synthesis model for {device}"))?;
            for code in &entry.codes {
                if !row.aliases.contains(code) {
                    row.aliases.push(code.clone());
                }
            }
            continue;
        }
        rows.push(DeviceRow {
            family: entry.family.to_owned(),
            device: device.clone(),
            aliases: entry
                .codes
                .iter()
                .filter(|c| *c != device)
                .cloned()
                .collect(),
            flow: "open".into(),
            yfam: String::new(),
            status: "native".into(),
            build: "yes".into(),
            check: "no".into(),
            formal: "no".into(),
            timer: "no".into(),
            limits: entry.backend.scope().into(),
            evidence: entry.backend.evidence().into(),
            nextpnr: String::new(),
            die: String::new(),
            packages: vec![],
            timing_source: String::new(),
            blocked_on: String::new(),
            speed: String::new(),
            tried: String::new(),
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A driver runs from a private folder. Every local module it imports
    /// must be written there too, or it fails only on the user's machine.
    #[test]
    fn staged_drivers_include_every_local_import() {
        let known: std::collections::BTreeSet<String> =
            fs::read_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../scripts"))
                .unwrap()
                .filter_map(|e| e.unwrap().file_name().into_string().ok())
                .filter_map(|n| n.strip_suffix(".py").map(str::to_owned))
                .collect();
        let mut flows: Vec<Flow> = vec![];
        for entry in catalog().values() {
            if let Backend::Open(flow) = entry.backend {
                if !flows.contains(&flow) {
                    flows.push(flow);
                }
            }
        }
        assert_eq!(flows.len(), 27, "{flows:?}");
        for flow in flows {
            let dir = std::env::temp_dir().join(format!("lr-stage-{}-{flow:?}", std::process::id()));
            let (lib, scripts) = (dir.join("lib"), dir.join("scripts"));
            fs::create_dir_all(&lib).unwrap();
            fs::create_dir(&scripts).unwrap();
            let (name, code) = flow.stage(&lib, &scripts).unwrap();
            fs::write(scripts.join(name), code).unwrap();
            for file in fs::read_dir(&scripts).unwrap() {
                let file = file.unwrap().path();
                for line in fs::read_to_string(&file).unwrap().lines() {
                    let line = line.trim_start();
                    let names = if let Some(rest) = line.strip_prefix("import ") {
                        rest
                    } else if let Some((module, _)) = line
                        .strip_prefix("from ")
                        .and_then(|rest| rest.split_once(" import "))
                    {
                        module
                    } else {
                        continue;
                    };
                    for module in names.split(',').filter_map(|m| m.split_whitespace().next()) {
                        assert!(
                            !known.contains(module)
                                || scripts.join(format!("{module}.py")).is_file(),
                            "{flow:?}: {} imports {module}",
                            file.display()
                        );
                    }
                }
            }
            fs::remove_dir_all(&dir).unwrap();
        }
    }
}
