// SPDX-License-Identifier: MPL-2.0
//! Shared Cyclone V and GateMate memory proof. Equal initial contents and
//! equal input traces imply the same memory state by induction. Give both
//! sides the same unconstrained read data and prove every memory input as
//! an additional observable, including write masks and the clocks.
use super::super::{transition, Ctx, NativeToolchain, StepResult, Stop};
use serde_json::{json, Value};
use std::{fs, path::Path, time::Duration};

const TYPES: [&str; 5] = [
    "CC_PLL",
    "MISTRAL_M10K",
    "MISTRAL_MLAB",
    "CC_BRAM_20K",
    "CC_BRAM_40K",
];
pub(in crate::engine) fn needed(post: &str) -> bool {
    TYPES
        .iter()
        .any(|ty| post.contains(&format!(r#""type":"{ty}""#)))
}

// Count occurrences, including top-level aliases and the driving output.
// A bit with exactly one occurrence has no consumers or other drivers.
fn occurrences(top: &Value) -> Option<std::collections::HashMap<u64, usize>> {
    let mut uses = std::collections::HashMap::new();
    let mut count = |bits: &Value| -> Option<()> {
        for id in bits.as_array()?.iter().filter_map(Value::as_u64) {
            *uses.entry(id).or_default() += 1;
        }
        Some(())
    };
    for cell in top["cells"].as_object()?.values() {
        for bits in cell["connections"].as_object()?.values() {
            count(bits)?;
        }
    }
    for port in top["ports"].as_object()?.values() {
        count(&port["bits"])?;
    }
    Some(uses)
}

// A byte-wide store can occupy a ten-bit word. A gold mask bit
// hardwired low makes its corresponding data input irrelevant, provided
// the routed mask is still proved equal on every cycle.
fn masked_data(gold: &Value, gate: &mut Value) -> Option<()> {
    let mut counts = None;
    for (name, cell) in gold["cells"].as_object()? {
        if !matches!(cell["type"].as_str()?, "CC_BRAM_20K" | "CC_BRAM_40K") {
            continue;
        }
        if counts.is_none() {
            counts = Some((occurrences(gold)?, occurrences(gate)?));
        }
        let (gold_uses, gate_uses) = counts.as_ref()?;
        let other = gate["cells"].get_mut(name)?;
        if other["type"] != cell["type"] || other["parameters"] != cell["parameters"] {
            return None;
        }
        let mask = cell["connections"]["A_BM"].as_array()?;
        let data = other["connections"]["A_DI"].as_array()?;
        if mask.len() != data.len() {
            return None;
        }
        for (i, m) in mask.iter().enumerate() {
            if m != "0" {
                continue;
            }
            other["connections"]["A_DI"][i] = json!("0");
            // pack_bram disconnects WEA alongside unconnected DIA.
            // Ignore only completely unobserved, equal-width padding.
            let unused = |c: &Value, uses: &std::collections::HashMap<u64, usize>| {
                ["A_DO", "B_DO"].iter().all(|pin| {
                    c["connections"][*pin][i]
                        .as_u64()
                        .and_then(|n| uses.get(&n))
                        == Some(&1)
                })
            };
            if cell["parameters"]["A_WR_WIDTH"] == cell["parameters"]["B_RD_WIDTH"]
                && unused(cell, gold_uses)
                && unused(other, gate_uses)
            {
                other["connections"]["A_BM"][i] = json!("0");
            }
        }
    }
    Some(())
}

fn extract(top: &mut Value) -> Option<Vec<(String, Value, Value)>> {
    let mut blocks = Vec::new();
    let pll = top["cells"]
        .as_object()?
        .values()
        .any(|cell| cell["type"] == "CC_PLL");
    let cells = top["cells"].as_object_mut()?;
    for (name, c) in cells.iter() {
        if TYPES.contains(&c["type"].as_str()?)
            || (c["type"] == "CC_DFF" && (pll || c["parameters"]["INIT"] == "x"))
        {
            blocks.push((name.clone(), c["type"].clone(), c["parameters"].clone()));
        }
    }

    for (index, (name, ty, p)) in blocks.iter().enumerate() {
        let cell = top["cells"].as_object_mut()?.remove(name)?;
        for (pin, wires) in cell["connections"].as_object()? {
            let dir = match cell["port_directions"][pin].as_str()? {
                "input" => "output",
                "output" => "input",
                _ => return None,
            };
            let mut bits = wires.as_array()?.clone();
            if ty.as_str()?.starts_with("CC_BRAM") {
                // Only the A-write/B-read profile enters this proof.
                if p["A_RD_WIDTH"] != "0".repeat(32) || p["B_WR_WIDTH"] != "0".repeat(32) {
                    return None;
                }
                let width = usize::from_str_radix(p["A_WR_WIDTH"].as_str()?, 2).ok()?;
                match pin.as_str() {
                    "A_DI" | "A_BM" => {
                        bits.truncate(width);
                        if pin == "A_DI" {
                            for (i, b) in bits.iter_mut().enumerate() {
                                if cell["connections"]["A_BM"][i] == "0" {
                                    *b = json!("0");
                                }
                            }
                        }
                    }
                    "B_DI" | "B_BM" => continue,
                    _ => (),
                }
            }
            if bits.is_empty() || bits.iter().any(|v| !v.is_u64() && v != "0" && v != "1") {
                return None;
            }
            let port = format!("lr_ram_{index}_{pin}");
            if top["netnames"].get(&port).is_some()
                || top["ports"]
                    .as_object_mut()?
                    .insert(port, json!({"direction":dir,"bits":bits}))
                    .is_some()
            {
                return None;
            }
        }
    }
    Some(blocks)
}

fn prepare(out: &Path, dir: &Path, top: &str, post: &str) -> Option<(usize, bool)> {
    let mut gold: Value =
        serde_json::from_slice(&fs::read(out.join("synth_formal.json")).ok()?).ok()?;
    let mut gate: Value = serde_json::from_str(post).ok()?;
    masked_data(&gold["modules"][top], &mut gate["modules"]["top"])?;

    let pads = super::pad::split(&mut gold["modules"][top])?;
    if pads != super::pad::split(&mut gate["modules"]["top"])? {
        return None;
    }
    let a = extract(&mut gold["modules"][top])?;
    let b = extract(&mut gate["modules"]["top"])?;
    if a != b || (a.is_empty() && pads.is_empty()) {
        return None;
    }
    let combinational = [&gold["modules"][top], &gate["modules"]["top"]]
        .iter()
        .all(|m| {
            m["cells"].as_object().is_some_and(|cells| {
                cells
                    .values()
                    .all(|c| !matches!(c["type"].as_str(), Some("MISTRAL_FF" | "CC_DFF")))
            })
        });
    fs::create_dir(dir).ok()?;
    for (file, data) in [("synth_formal.json", gold), ("post_route.json", gate)] {
        fs::write(dir.join(file), serde_json::to_vec(&data).ok()?).ok()?;
    }
    Some((
        a.iter()
            .filter(|(_, ty, _)| ty != "CC_DFF" && ty != "CC_PLL")
            .count(),
        combinational,
    ))
}

pub(in crate::engine) fn prove<R: Fn()>(
    tc: &NativeToolchain,
    ctx: &Ctx<'_, R>,
    out: &Path,
    top: &str,
    lib: &str,
    post: &str,
    limit: Duration,
) -> Result<Option<StepResult>, Stop> {
    let dir = out.join("ram_proof");
    let unproven = || {
        Some(StepResult {
            state: "unproven",
            line: "Formal: block configuration or input equivalence not proven".into(),
            note: None,
        })
    };
    let Some((count, combinational)) = prepare(out, &dir, top, post) else {
        return Ok(unproven());
    };
    let lib = lib
        .replace("; read_verilog -defer -overwrite cyclonev_ram.v", "")
        .replace(" gatemate_ram.v", "");
    // If cutting the matched blocks left no registers, the general
    // transition checker intentionally declines the empty state vector.
    // Prove the remaining combinational obligations with a direct miter.
    let mut result = if combinational {
        None
    } else {
        transition::prove(tc, ctx, &dir, top, &lib, "", limit)?
    };
    if combinational && !ctx.cancelled() {
        let Some(exe) = tc.synth.as_ref() else {
            return Ok(unproven());
        };
        let script=format!("read_json synth_formal.json; design -stash s; design -copy-from s -as gold {top}; {lib}; hierarchy -check -top gold; proc; flatten; opt -full -keepdc; check -assert; design -stash g; read_json post_route.json; hierarchy -auto-top; rename -top gate; design -stash p; design -copy-from p -as gate gate; {lib}; hierarchy -check -top gate; proc; flatten; opt -full -keepdc; check -assert; design -copy-from g -as gold gold; miter -equiv gold gate miter; hierarchy -top miter; flatten; opt -full -keepdc; check -assert; sat -verify -set-def-inputs -prove trigger 0 miter");
        let mut cmd = tc.standalone_cmd(exe);
        cmd.current_dir(&dir).args(["-p", &script]);
        let proof = ctx.run(cmd, Some(limit))?;
        let _ = fs::write(dir.join("formal.log"), &proof.output);
        if proof.success()
            && proof
                .output
                .contains("SAT proof finished - no model found: SUCCESS!")
        {
            result=Some(StepResult{state:"pass",line:"Formal: equivalent outputs and matched block inputs for all inputs and states (SAT)".into(),note:None});
        }
    }
    if let Ok(log) = fs::read(dir.join("formal.log")) {
        let _ = fs::write(out.join("formal.log"), log);
    }
    match result {
        Some(mut step) => {
            if step.state == "pass" {
                if count > 0 {
                    step.line+=&format!(", RAM blocks checked for matching modes, initialization and inputs ({count})");
                }
                if post.contains(r#""type":"CC_PLL""#) {
                    step.line += ", including static 5x PLL settings and reference input";
                }
                if super::pad::needed(post) {
                    step.line += ", including pad data and output enables";
                }
            }
            Ok(Some(step))
        }
        None => Ok(unproven()),
    }
}
