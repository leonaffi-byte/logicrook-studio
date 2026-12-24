// SPDX-License-Identifier: MPL-2.0
//! Inductive proof by checking the entire transition function, combinationally.
//! A wire name only proposes a pairing. Accept it only if it is bijective and
//! the initial state, clock polarities, clock functions, next state and outputs
//! all agree for *every* assignment of the current state and primary inputs.
//! Unsupported primitives or an inconclusive SAT query use the general prover.
use super::*;
use serde_json::json;

struct Register {
    data: Value,
    clock: Value,
    rising: bool,
    initial: Option<bool>,
    reset: Option<AsyncReset>,
}

struct AsyncReset {
    signal: Value,
    active_high: bool,
    value: bool,
}

impl Register {
    fn reset_config(&self) -> Option<(bool, bool)> {
        self.reset.as_ref().map(|r| (r.active_high, r.value))
    }
}

fn binary_bit(v: &Value) -> Option<bool> {
    match v.as_str()?.trim_start_matches('0') {
        "" if !v.as_str()?.is_empty() => Some(false),
        "1" => Some(true),
        _ => None,
    }
}

fn only(v: &Value) -> Option<&Value> {
    let [bit] = v.as_array()?.as_slice() else {
        return None;
    };
    Some(bit)
}

fn registers(module: &Value) -> Option<BTreeMap<u64, Register>> {
    let mut regs = BTreeMap::new();
    for cell in module["cells"].as_object()?.values() {
        let kind = cell["type"].as_str()?;
        if kind == "$scopeinfo" {
            continue;
        }
        let pins = &cell["connections"];
        for bits in pins.as_object()?.values() {
            if bits
                .as_array()?
                .iter()
                .any(|b| b.as_u64().is_none() && b != "0" && b != "1")
            {
                return None;
            }
        }
        match kind {
            "$and" | "$or" | "$not" | "$xor" | "$xnor" | "$mux" | "$logic_and" | "$logic_or"
            | "$logic_not" | "$reduce_and" | "$reduce_or" | "$reduce_xor" | "$reduce_bool"
            // Keep arithmetic and the logical right shifts used for ALM
            // lookup tables in the SAT miter, with both operands and all
            // width and signedness parameters. Do not accept $shiftx,
            // which can introduce unknown bits for out-of-range indices.
            | "$eq" | "$ne" | "$mul" | "$add" | "$shr" => continue,
            "$dff" if pins.as_object()?.len() == 3 => {}
            "$adff" if pins.as_object()?.len() == 4 && binary_bit(&cell["parameters"]["WIDTH"])? => {}
            _ => return None,
        }
        let reg = Register {
            data: only(&pins["D"])?.clone(),
            clock: only(&pins["CLK"])?.clone(),
            rising: binary_bit(&cell["parameters"]["CLK_POLARITY"])?,
            initial: None,
            reset: if kind == "$adff" {
                Some(AsyncReset {
                    signal: only(&pins["ARST"])?.clone(),
                    active_high: binary_bit(&cell["parameters"]["ARST_POLARITY"])?,
                    value: binary_bit(&cell["parameters"]["ARST_VALUE"])?,
                })
            } else {
                None
            },
        };
        if regs.insert(only(&pins["Q"])?.as_u64()?, reg).is_some() {
            return None;
        }
    }
    for wire in module["netnames"].as_object()?.values() {
        if let Some(v) = wire["attributes"].get("init") {
            let r = regs.get_mut(&only(&wire["bits"])?.as_u64()?)?;
            let init = binary_bit(v)?;
            if r.initial.replace(init).is_some_and(|prev| prev != init) {
                return None;
            }
        }
    }
    if regs.values().any(|r| r.initial.is_none()) {
        return None;
    }
    Some(regs)
}

// A design can have no register. A matched memory then holds the only state,
// with its inputs and outputs exposed as miter ports, or there is no state.
fn cut(modules: &mut Value) -> Option<usize> {
    let a = &modules["gold"];
    let b = &modules["gate"];
    let ga = registers(a)?;
    let gb = registers(b)?;
    if ga.len() != gb.len() || a["ports"].as_object()?.len() != b["ports"].as_object()?.len() {
        return None;
    }
    let mut matches = Vec::new();
    let mut outputs = 0;
    for category in ["ports", "netnames"] {
        let ports = category == "ports";
        for (name, x) in a[category].as_object()? {
            let y = &b[category][name];
            if ports {
                if !matches!(x["direction"].as_str()?, "input" | "output")
                    || x["direction"] != y["direction"]
                    || x["bits"].as_array()?.len() != y["bits"].as_array()?.len()
                    || x["offset"] != y["offset"]
                    || x["upto"] != y["upto"]
                {
                    return None;
                }
                if x["direction"] == "output" {
                    outputs += x["bits"].as_array()?.len();
                }
            }
            if y.is_null() {
                continue;
            }
            for (i, (xb, yb)) in x["bits"]
                .as_array()?
                .iter()
                .zip(y["bits"].as_array()?)
                .enumerate()
            {
                if ports
                    && [xb, yb]
                        .iter()
                        .any(|b| b.as_u64().is_none() && **b != "0" && **b != "1")
                {
                    return None;
                }
                if let (Some(u), Some(v)) = (xb.as_u64(), yb.as_u64()) {
                    if ga.contains_key(&u) && gb.contains_key(&v) {
                        // The router can permute LUT inputs. Prefer the output of a
                        // register to a shorter alias on a sink pin. Names propose
                        // pairs only. SAT still checks every clock and next state.
                        let rank = if ports {
                            0
                        } else if name.ends_with(".Q") {
                            1
                        } else {
                            2
                        };
                        matches.push((rank, name.len(), name, i, u, v));
                    }
                }
            }
        }
    }
    if outputs == 0 {
        return None;
    }
    matches.sort_unstable();
    let (mut left, mut right) = (HashSet::new(), HashSet::new());
    let mut pairs = Vec::new();
    for (_, _, _, _, u, v) in matches {
        if left.contains(&u) || right.contains(&v) {
            continue;
        }
        left.insert(u);
        right.insert(v);
        if ga[&u].rising != gb[&v].rising
            || ga[&u].initial != gb[&v].initial
            || ga[&u].reset_config() != gb[&v].reset_config()
        {
            return None;
        }
        pairs.push([u, v]);
    }
    if pairs.len() != ga.len() {
        return None;
    }
    for (side, (top, regs)) in [("gold", ga), ("gate", gb)].into_iter().enumerate() {
        let m = &mut modules[top];
        m["cells"].as_object_mut()?.retain(|_, c| {
            c["type"] != "$dff" && c["type"] != "$adff" && c["type"] != "$scopeinfo"
        });
        for (i, pair) in pairs.iter().enumerate() {
            let q = pair[side];
            let r = &regs[&q];
            for (kind, bit) in [
                ("q", json!(q)),
                ("d", r.data.clone()),
                ("clk", r.clock.clone()),
            ]
            .into_iter()
            .chain(r.reset.as_ref().map(|reset| ("arst", reset.signal.clone())))
            {
                // Prove the asynchronous control independently of the data
                // and clock. Never mask a mismatching D input during reset.
                let name = format!("__fpga_state_{i}_{kind}");
                if m["netnames"].get(&name).is_some() || m["ports"].get(&name).is_some() {
                    return None;
                }
                let direction = if kind == "q" { "input" } else { "output" };
                m["ports"][&name] = json!({"direction":direction,"bits":[bit]});
                m["netnames"][&name] = json!({"hide_name":0,"bits":[bit],"attributes":{}});
            }
        }
        // Connectivity is entirely by bit id. Leave only port names, omitting
        // the often very large source-location and internal-alias tables.
        let names = m["ports"]
            .as_object()?
            .keys()
            .cloned()
            .collect::<HashSet<_>>();
        m["netnames"]
            .as_object_mut()?
            .retain(|name, _| names.contains(name));
        for cell in m["cells"].as_object_mut()?.values_mut() {
            // This private JSON is read only by Yosys. The remaining
            // primitives are built-ins with known pin directions. Keep
            // every cell name, type, parameter and connection intact.
            let fields = cell.as_object_mut()?;
            fields.remove("attributes");
            fields.remove("hide_name");
            fields.remove("port_directions");
        }
        // The state inputs must stay free for the SAT check.
        for net in m["netnames"].as_object_mut()?.values_mut() {
            if let Some(attrs) = net["attributes"].as_object_mut() {
                attrs.remove("init");
            }
        }
    }
    Some(pairs.len())
}

const PIPE_LIMIT: usize = 16 * 1024 * 1024;

// Check the combined input size before loading a spill file or allocating
// the two parsed designs.
impl Captured {
    fn len(&self) -> Option<u64> {
        match self {
            Self::Bytes(v) => Some(v.len() as u64),
            Self::File(file) => Some(fs::metadata(&file.0).ok()?.len()),
        }
    }

    fn parse(self) -> Option<Value> {
        let bytes = match self {
            Self::Bytes(v) => v,
            Self::File(file) => fs::read(&file.0).ok()?,
        };
        serde_json::from_slice(&bytes).ok()
    }
}

pub(super) fn prove<R: Fn()>(
    tc: &NativeToolchain,
    ctx: &Ctx<'_, R>,
    out: &Path,
    top: &str,
    lib: &str,
    post: &str,
    limit: Duration,
) -> Result<Option<StepResult>, Stop> {
    let Some(exe) = tc.synth.as_ref() else {
        return Ok(None);
    };
    let start = Instant::now();
    let Some((blocks, memories)) = hard_blocks::prepare(out, top, post, lib) else {
        return Ok(None);
    };
    let (original, routed) = if blocks > 0 || memories > 0 {
        ("transition_gold.json", "transition_gate.json")
    } else {
        ("synth_formal.json", "post_route.json")
    };
    // Prepare the two independent designs under one deadline. The SAT miter
    // still consumes both complete sets of state and output obligations.
    // Bound concurrent Yosys memory use on large designs and smaller hosts.
    let modest = [original, routed]
        .iter()
        .all(|file| fs::metadata(out.join(file)).is_ok_and(|m| m.len() <= 16 * 1024 * 1024));
    let parallel = modest && std::thread::available_parallelism().is_ok_and(|n| n.get() >= 4);
    let cancel = ctx.cancel;
    let stopped = || cancel.load(Ordering::Relaxed);
    let prepare = |script: &str, file: &str| -> Result<Option<Captured>, Stop> {
        if modest {
            let Some(remaining) = limit.checked_sub(start.elapsed()) else {
                return Ok(None);
            };
            let mut cmd = tc.standalone_cmd(exe);
            cmd.current_dir(out).args(["-q", "-p", script]);
            let (data, rx) = mpsc::channel();
            let io = ToolIo::Capture {
                limit: PIPE_LIMIT,
                spill_dir: out.to_owned(),
                data,
            };
            let result = run_proc_inner(cmd, io, &stopped, Some(remaining), &mut |_| {});
            if result.end == ProcEnd::Cancelled {
                return Err(Stop::Cancelled);
            }
            if result.success() {
                if let Ok(result) = rx.try_recv() {
                    if result.len().is_some_and(|len| len > 0) {
                        return Ok(Some(result));
                    }
                }
            }
        }
        // Large input, failed process or incomplete transfer. A fresh
        // invocation writes directly to disk under the original deadline.
        let Some(remaining) = limit.checked_sub(start.elapsed()) else {
            return Ok(None);
        };
        let mut cmd = tc.standalone_cmd(exe);
        cmd.current_dir(out)
            .args(["-q", "-p", &format!("{script} {file}")]);
        let result = run_quiet(cmd, Some(cancel), Some(remaining));
        if result.end == ProcEnd::Cancelled {
            return Err(Stop::Cancelled);
        }
        Ok(result.success().then(|| Captured::File(CaptureFile(out.join(file)))))
    };
    let load = |gold: Captured, gate: Captured| -> Option<Value> {
        let size = gold.len()?.checked_add(gate.len()?)?;
        if size > 192 * 1024 * 1024 {
            return None;
        }
        // Parse independently only when both source buffers fit the same
        // memory budget as the two concurrent normalization jobs.
        let (mut a, mut b) = if parallel && size <= 32 * 1024 * 1024 {
            std::thread::scope(|scope| {
                let left = scope.spawn(|| gold.parse());
                let right = gate.parse();
                Some((left.join().ok()??, right?))
            })?
        } else {
            (gold.parse()?, gate.parse()?)
        };
        // Yosys retains unused library declarations (e.g. DP16KD).
        // Only import the two flattened tops. registers() rejects any
        // remaining cell outside the supported Boolean and DFF primitives.
        let modules = a.get_mut("modules")?.as_object_mut()?;
        let top = modules.remove("gold")?;
        modules.clear();
        modules.insert("gold".into(), top);
        modules.insert("gate".into(), b.get_mut("modules")?.get_mut("gate")?.take());
        Some(a)
    };
    let normalize_pair = |normalize: &str| -> Result<Option<(Value, usize)>, Stop> {
        // A failed attempt must not leave behind half of the next pair.
        for file in ["normalized_gold.json", "normalized_gate.json"] {
            if let Err(err) = fs::remove_file(out.join(file)) {
                if err.kind() != std::io::ErrorKind::NotFound {
                    return Ok(None);
                }
            }
        }
        // Only the two fully normalized tops enter the miter. Skip
        // serializing the unused primitive library for each proof.
        let gold = format!("read_json {original}; design -stash s; design -copy-from s -as gold {top}; {lib}; hierarchy -top gold; {normalize}; select gold; write_json -selected");
        let gate = format!("read_json {routed}; hierarchy -auto-top; rename -top gate; design -stash p; design -copy-from p -as gate gate; {lib}; hierarchy -top gate; {normalize}; select gate; write_json -selected");
        let gold = || prepare(&gold, "normalized_gold.json");
        let gate = || prepare(&gate, "normalized_gate.json");
        let (left, right) = if parallel {
            std::thread::scope(|scope| -> Result<_, Stop> {
                let left = scope.spawn(gold);
                let right = gate()?;
                Ok((left.join().unwrap_or(Ok(None))?, right))
            })?
        } else {
            let Some(left) = gold()? else { return Ok(None) };
            (Some(left), gate()?)
        };
        let (Some(left), Some(right)) = (left, right) else {
            return Ok(None);
        };
        if ctx.cancelled() {
            return Ok(None);
        }
        let Some(mut netlist) = load(left, right) else {
            return Ok(None);
        };
        let Some(n) = cut(&mut netlist["modules"]) else {
            return Ok(None);
        };
        Ok(Some((netlist, n)))
    };

    // A single expression pass usually suffices on Trellis and Nexus.
    // iCE40 LUT feedback can require repeated folding before check -assert.
    // Keep the original flops for state pairing instead of absorbing their
    // enables and resets and then undoing that transformation with dffunmap.
    // Preserve all aliases of register outputs (%a) before purging temporary
    // wires. Pairing, initialization and the SAT obligations are unchanged.
    let fold = if post.contains("TRELLIS_COMB") || post.contains("OXIDE_COMB") {
        "opt_expr -full -keepdc; opt_clean"
    } else if post.contains("ICESTORM_LC") {
        "opt -full -keepdc -noff"
    } else {
        "opt -full -keepdc; dffunmap; opt_clean"
    };
    // A different carry decomposition can expose an unused register
    // on just one side. Preserve Q before the first opt_clean so both
    // sides must still prove that register's entire transition function.
    let protect = if lib.contains("+/xilinx/cells_sim.v") {
        "setattr -set keep 1 t:$dff t:$adff %u %co1 w:* %i %a;"
    } else {
        ""
    };
    let compact = |steps: &str| {
        format!("proc; flatten -noscopeinfo; {protect} {steps}; splitnets; setattr -set keep 1 t:$dff t:$adff %u %co1 w:* %i %a; clean -purge; check -assert; setattr -unset src -unset hdlname")
    };
    let mut pair = normalize_pair(&compact(fold))?;
    if pair.is_none()
        && lib.contains("+/xilinx/cells_sim.v")
        && !ctx.cancelled()
        && start.elapsed() < limit
    {
        // Different LUT decompositions can make opt_merge coalesce
        // registers on just one side. Retry from the original pair
        // without merging flops. Keep all state and clock obligations.
        pair = normalize_pair(&compact(
            "opt_expr -full -keepdc; opt_clean; dffunmap; opt_clean",
        ))?;
    }
    let pair = match pair {
        Some(pair) => Some(pair),
        None if !ctx.cancelled() && start.elapsed() < limit => {
            // Retry with all aliases and full normalization for designs that
            // cannot be matched or have unsupported intermediate primitives.
            normalize_pair("proc; flatten; opt -full -keepdc; dffunmap; opt_clean; splitnets; check -assert; setattr -unset src -unset hdlname")?
        }
        None => None,
    };
    let Some((netlist, n)) = pair else {
        return Ok(None);
    };
    let Some(comb) = serde_json::to_vec(&netlist).ok() else {
        return Ok(None);
    };
    drop(netlist);
    let input = if modest && comb.len() <= 2 * PIPE_LIMIT {
        Some(Arc::new(comb))
    } else {
        if fs::write(out.join("transition_comb.json"), comb).is_err() {
            return Ok(None);
        }
        None
    };
    let Some(remaining) = limit.checked_sub(start.elapsed()) else {
        return Ok(None);
    };
    // The two LUT models may group the same decisions into different
    // vector muxes. Expose their individual bits so opt can share logic
    // across the miter. Flatten explicitly: miter -flatten also runs an
    // expression pass before the muxes have been split.
    // Wide transition comparisons can leave tens of thousands of differently
    // grouped muxes after opt. ABC's ifraig merges equivalent AIG nodes with
    // SAT, before the final trigger proof. Both cell and port bits were
    // checked for binary values before cutting the state. Keep the exact same
    // primary inputs, state inputs, clocks, resets and output obligations.
    // A remapped circuit can have quite different LUT trees on the
    // two sides. On 7-series the ABC startup cost exceeds the saving on
    // small counters. Keep the existing direct proof for those designs.
    let remap_sweep = n < 1024
        && blocks == 0
        && memories == 0
        && (lib.contains("+/gowin/cells_sim.v") || (n >= 256 && lib.contains("+/xilinx/cells_sim.v")))
        && out.join("route_input.json").is_file();
    let sweep = n >= 1024 || remap_sweep;
    let run = |quiet: bool, sweep: bool, budget| -> Result<Option<ProcOutcome>, Stop> {
        // Keep per-cell dumps out of MAX_CAPTURE. Both structural checks
        // and SAT remain visible, and warnings trigger a verbose replay.
        let prefix = if quiet { "tee -q " } else { "" };
        let mut check = if sweep {
            objective::synthesis_command(tc, exe, out)
        } else {
            tc.standalone_cmd(exe)
        };
        // Within a Yosys inline ABC script a semicolon separates commands.
        // A comma would make ifraig an argument of strash instead.
        let reduce = if sweep && remap_sweep {
            // Give ABC enough conflicts per node to merge wider XOR cones.
            // The outer deadline still covers both the sweep and the proof.
            "tee -q simplemap; abc -g AND -script +strash;ifraig,-C,20000; opt_clean; "
        } else if sweep {
            "tee -q simplemap; abc -g AND -script +strash;ifraig; opt_clean; "
        } else {
            ""
        };
        // The JSON frontend accepts stdin through the CLI's "-f json -".
        // Keep the same bytes for a verbose replay after warnings.
        let read = if input.is_some() {
            ""
        } else {
            "read_json transition_comb.json; "
        };
        let script = format!(
            "{read}check -assert; \
             miter -equiv gold gate miter; hierarchy -top miter; flatten -wb; \
             {prefix}simplemap t:$mux; {prefix}opt -full -keepdc -noff; \
             {reduce}check -assert; sat -verify -prove trigger 0 -set-def-inputs miter"
        );
        check.current_dir(out);
        if let Some(bytes) = &input {
            check.args(["-f", "json", "-", "-p", &script]);
            let (sent, rx) = mpsc::channel();
            let io = ToolIo::Feed {
                bytes: Arc::clone(bytes),
                sent,
            };
            let result = run_proc_inner(check, io, &stopped, Some(budget), &mut |_| {});
            if result.end == ProcEnd::Cancelled {
                return Err(Stop::Cancelled);
            }
            Ok(rx.try_recv().ok().map(|()| result))
        } else {
            check.args(["-p", &script]);
            ctx.run(check, Some(budget)).map(Some)
        }
    };
    let Some(mut proof) = run(true, sweep, remaining)? else {
        return Ok(None);
    };
    let warnings = proof
        .output
        .lines()
        .any(|line| line.starts_with("Warnings:"));
    let counterexample = proof
        .output
        .contains("SAT proof finished - model found: FAIL!");
    if (proof.success() && warnings) || (sweep && !proof.success() && !counterexample) {
        // A missing ABC binary, unsupported script or warning must not
        // bypass the proof. Try the original miter under the same deadline.
        let Some(remaining) = limit.checked_sub(start.elapsed()) else {
            return Ok(None);
        };
        let Some(replay) = run(false, false, remaining)? else {
            return Ok(None);
        };
        proof = replay;
    }
    let proven = proof.success()
        && proof
            .output
            .lines()
            .any(|line| line.trim() == "SAT proof finished - no model found: SUCCESS!");
    if !proven {
        let _ = fs::write(out.join("transition.log"), proof.output);
        return Ok(None);
    }
    let _ = fs::write(out.join("formal.log"), proof.output);
    let plural = |count| if count == 1 { "" } else { "s" };
    let mut ip = if blocks == 0 {
        String::new()
    } else {
        format!(
            ", {blocks} matching hard block{} with equivalent inputs",
            plural(blocks)
        )
    };
    if memories > 0 {
        ip.push_str(&format!(
            ", {memories} distributed RAM{} with matching initialization and equivalent inputs",
            plural(memories)
        ));
    }
    if n == 0 && blocks == 0 && memories == 0 {
        return Ok(Some(StepResult {
            state: "pass",
            line: "Formal: equivalent outputs for all inputs (SAT)".into(),
            note: None,
        }));
    }
    Ok(Some(StepResult {
        state: "pass",
        line: format!(
            "Formal: equivalent outputs, clocks and next state for all inputs and states ({n} matched register{}{ip}, SAT)",
            plural(n)
        ),
        note: None,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Value {
        let m = json!({
            "ports":{"q":{"direction":"output","bits":[4]},"clk":{"direction":"input","bits":[2]},"d":{"direction":"input","bits":[3]}},
            "netnames":{"state":{"bits":[4],"attributes":{"init":"0"}},"q":{"bits":[4]}},
            "cells":{"ff":{"type":"$dff","parameters":{"CLK_POLARITY":"1"},"connections":{"Q":[4],"CLK":[2],"D":[3]}}}
        });
        json!({"gold":m,"gate":m})
    }

    #[test]
    fn all_state_and_primary_outputs_are_compared() {
        let mut pair = fixture();
        assert_eq!(cut(&mut pair), Some(1));
        for top in ["gold", "gate"] {
            let ports = &pair[top]["ports"];
            assert_eq!(
                ports["__fpga_state_0_q"],
                json!({"bits":[4],"direction":"input"})
            );
            assert_eq!(
                ports["__fpga_state_0_d"],
                json!({"bits":[3],"direction":"output"})
            );
            assert_eq!(
                ports["__fpga_state_0_clk"],
                json!({"bits":[2],"direction":"output"})
            );
            assert_eq!(ports["q"]["bits"], json!([4]));
        }
    }

    #[test]
    fn async_reset_must_match_and_become_a_proof_output() {
        let mut template = fixture();
        for side in ["gold", "gate"] {
            let ff = &mut template[side]["cells"]["ff"];
            ff["type"] = json!("$adff");
            ff["connections"]["ARST"] = json!([3]);
            ff["parameters"]["WIDTH"] = json!("1");
            ff["parameters"]["ARST_POLARITY"] = json!("0");
            ff["parameters"]["ARST_VALUE"] = json!("1");
        }
        for (param, bad) in [("ARST_POLARITY", "1"), ("ARST_VALUE", "0"), ("WIDTH", "10")] {
            let mut test = template.clone();
            test["gate"]["cells"]["ff"]["parameters"][param] = json!(bad);
            assert_eq!(cut(&mut test), None);
        }
        template["gate"]["cells"]["ff"]["connections"]["ARST"] = json!([2]);
        assert_eq!(cut(&mut template), Some(1));
        for (side, pin) in [("gold", 3), ("gate", 2)] {
            assert_eq!(
                template[side]["ports"]["__fpga_state_0_arst"],
                json!({"direction":"output","bits":[pin]})
            );
            assert!(template[side]["cells"].as_object().unwrap().is_empty());
        }
    }

    #[test]
    fn swapped_lut_pin_aliases_do_not_steal_register_outputs() {
        let mut pair = fixture();
        for (side, a, b) in [("gold", 5, 6), ("gate", 9, 8)] {
            let m = &mut pair[side];
            for (name, q, d) in [("first", a, 3), ("second", b, a)] {
                let mut cell = m["cells"]["ff"].clone();
                cell["connections"]["D"] = json!([d]);
                cell["connections"]["Q"] = json!([q]);
                m["cells"][name] = cell;
                m["netnames"][format!("gen.{name}_TRELLIS_FF.Q")] =
                    json!({"bits":[q],"attributes":{"init":"0"}});
            }
            // Only this sink pin has an alias on both sides. Taking it first
            // would leave the second register without an available partner.
            m["netnames"]["lut.A"] = json!({"bits":[if side == "gold" { a } else { b }]});
        }
        let mut incompatible = pair.clone();
        incompatible["gate"]["netnames"]["gen.second_TRELLIS_FF.Q"]["attributes"]["init"] =
            json!("1");
        assert_eq!(cut(&mut incompatible), None);
        assert_eq!(cut(&mut pair), Some(3));
        for (side, a, b) in [("gold", 5, 6), ("gate", 9, 8)] {
            let ports = &pair[side]["ports"];
            assert_eq!(ports["__fpga_state_0_q"]["bits"], json!([4]));
            assert_eq!(ports["__fpga_state_1_q"]["bits"], json!([a]));
            assert_eq!(ports["__fpga_state_2_q"]["bits"], json!([b]));
            assert_eq!(ports["__fpga_state_2_d"]["bits"], json!([a]));
            assert_eq!(ports["__fpga_state_2_clk"]["bits"], json!([2]));
        }
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_rejects_changed_async_reset() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("async_proof_test").unwrap();
        fs::write(dir.join("empty.v"), "// no primitives\n").unwrap();
        for (reset, expected) in [("rst", true), ("other", false)] {
            for (name, signal) in [("synth_formal", "rst"), ("post_route", reset)] {
                let rtl = format!("module top(input clk, rst, other, d, output reg y=0); always @(posedge clk or posedge {signal}) if ({signal}) y <= 0; else y <= d; endmodule\n");
                fs::write(dir.join("top.v"), rtl).unwrap();
                let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
                cmd.current_dir(&dir).args([
                    "-q",
                    "-p",
                    &format!("read_verilog top.v; proc; write_json {name}.json"),
                ]);
                assert!(run_quiet(cmd, None, Some(Duration::from_secs(15))).success());
            }
            let r = prove(
                &tc,
                &ctx,
                &dir,
                "top",
                "read_verilog empty.v",
                "",
                Duration::from_secs(15),
            )
            .ok()
            .unwrap();
            assert_eq!(r.is_some(), expected, "reset={reset}");
        }
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_rejects_changed_adder_or_alm_table() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx { tx: &tx, repaint: &|| {}, cancel: &AtomicBool::new(false) };
        let dir = new_run_dir("alm_transition").unwrap();
        fs::write(dir.join("empty.v"), "// no primitives").unwrap();
        for (table, addend, expected) in [("692b", "d", true), ("692a", "d", false), ("692b", "~d", false)] {
            for (file, mask, rhs) in [("synth_formal", "692b", "d"), ("post_route", table, addend)] {
                let rtl = format!("module top(input clk, input [3:0] a, d, output reg q=0);
                    wire l = 16'h{mask} >> a;
                    wire [3:0] sum = a + {rhs};
                    always @(posedge clk) q <= q ^ sum[3] ^ l;
                    endmodule");
                fs::write(dir.join("top.v"), rtl).unwrap();
                let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
                cmd.current_dir(&dir).args(["-q", "-p",
                    &format!("read_verilog top.v; proc; splitnets; write_json {file}.json")]);
                assert!(run_quiet(cmd, None, Some(Duration::from_secs(15))).success());
            }
            let proof = prove(&tc, &ctx, &dir, "top", "read_verilog empty.v", "", Duration::from_secs(15))
                .ok().unwrap();
            assert_eq!(proof.is_some(), expected, "{table} {addend}");
        }
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn arithmetic_and_logical_shifts_stay_in_the_transition_proof() {
        for op in ["$add", "$shr", "$shiftx"] {
            let mut pair = fixture();
            let logic = json!({
                "type": op,
                "parameters": {"A_SIGNED":"0","B_SIGNED":"0","A_WIDTH":"1","B_WIDTH":"1","Y_WIDTH":"1"},
                "connections": {"A":[3],"B":[4],"Y":[5]}
            });
            for side in ["gold", "gate"] {
                pair[side]["cells"]["logic"] = logic.clone();
                pair[side]["cells"]["ff"]["connections"]["D"] = json!([5]);
            }
            let mut unknown = pair.clone();
            unknown["gate"]["cells"]["logic"]["connections"]["B"] = json!(["x"]);
            assert_eq!(cut(&mut unknown), None);
            if op == "$shiftx" {
                assert_eq!(cut(&mut pair), None);
                continue;
            }
            assert_eq!(cut(&mut pair), Some(1));
            for side in ["gold", "gate"] {
                assert_eq!(pair[side]["cells"]["logic"], logic);
                assert_eq!(pair[side]["ports"]["__fpga_state_0_d"]["bits"], json!([5]));
            }
        }
    }

    #[test]
    fn private_proof_json_preserves_primitive_semantics() {
        let mut pair = fixture();
        let logic = json!({
            "type": "$not",
            "parameters": {"A_SIGNED": "0", "A_WIDTH": "1", "Y_WIDTH": "1"},
            "connections": {"A": [3], "Y": [5]}
        });
        for top in ["gold", "gate"] {
            let module = &mut pair[top];
            module["cells"]["inv"] = logic.clone();
            module["cells"]["inv"]["port_directions"] = json!({"A":"input", "Y":"output"});
            module["cells"]["inv"]["hide_name"] = json!(1);
            module["cells"]["ff"]["connections"]["D"] = json!([5]);
        }
        assert_eq!(cut(&mut pair), Some(1));
        for top in ["gold", "gate"] {
            let module = &pair[top];
            assert_eq!(module["cells"]["inv"], logic);
            assert_eq!(module["ports"]["__fpga_state_0_d"]["bits"], json!([5]));
        }
    }

    #[test]
    fn a_design_without_registers_compares_its_outputs() {
        let m = json!({
            "ports":{"y":{"direction":"output","bits":[4]},"a":{"direction":"input","bits":[3]}},
            "netnames":{"y":{"bits":[4]},"a":{"bits":[3]}},
            "cells":{"n":{"type":"$not","parameters":{},"connections":{"A":[3],"Y":[4]}}}
        });
        let mut pair = json!({"gold":m,"gate":m});
        assert_eq!(cut(&mut pair), Some(0));
        assert_eq!(pair["gate"]["ports"], m["ports"]);
        // A register on one side only is a difference.
        let mut other = fixture();
        other["gold"]["cells"] = json!({});
        other["gold"]["netnames"]["state"]["attributes"] = json!({});
        assert_eq!(cut(&mut other), None);
    }

    #[test]
    fn incomplete_or_incompatible_pairings_are_ineligible() {
        for (path, value) in [
            ("/gate/cells/ff/parameters/CLK_POLARITY", json!("0")),
            ("/gate/netnames/state/attributes/init", json!("1")),
            ("/gate/netnames/state/attributes/init", json!("x")),
            ("/gate/cells/ff/type", json!("$adff")),
            ("/gate/cells/ff/connections/Q", json!([8])),
            ("/gate/cells/ff/connections/D", json!(["x"])),
            ("/gate/ports/q/direction", json!("inout")),
            ("/gate/ports/q/bits", json!([])),
        ] {
            let mut pair = fixture();
            *pair.pointer_mut(path).unwrap() = value;
            assert_eq!(cut(&mut pair), None, "{path}");
        }
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_detects_changed_ecp5_write_enable() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("ebr_proof").unwrap();
        fs::write(dir.join("empty.v"), "module unused(input x); endmodule\n").unwrap();
        let mut gold = fixture()["gold"].clone();
        gold["netnames"]["clk"] = json!({"bits":[2],"hide_name":0,"attributes":{}});
        gold["netnames"]["d"] = json!({"bits":[3],"hide_name":0,"attributes":{}});
        gold["cells"]["ff"]["parameters"]["WIDTH"] = json!(format!("{:032b}", 1));
        let mut gate = gold.clone();
        let mut ram = ecp5_ram::fixture();
        for (pin, bits) in ram["connections"].as_object_mut().unwrap() {
            // The fixture gives each RAM output a distinct net above ID 4.
            if !pin.starts_with("DO") {
                *bits = match pin.as_str() {
                    "CLKA" | "CLKB" => json!([2]),
                    "WEA" => json!([3]),
                    "CEA" | "CEB" => json!(["1"]),
                    _ => json!(["0"]),
                };
            }
        }
        gate["cells"]["ram"] = ecp5_ram::convert(&ram, true).unwrap().0;
        gold["cells"]["ram"] = ram;
        fs::write(
            dir.join("synth_formal.json"),
            json!({"modules":{"top":gold}}).to_string(),
        )
        .unwrap();
        for (enable, ok) in [(json!([3]), true), (json!(["0"]), false)] {
            gate["cells"]["ram"]["connections"]["WEA"] = enable;
            let result = prove(
                &tc,
                &ctx,
                &dir,
                "top",
                "read_verilog empty.v",
                &json!({"modules":{"top":gate}}).to_string(),
                Duration::from_secs(15),
            )
            .ok()
            .unwrap();
            assert_eq!(result.is_some(), ok);
            if !ok {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_detects_changed_ice40_memory_write_address() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("proof_test").unwrap();
        fs::write(
            dir.join("empty.v"),
            "(* blackbox *) module unused(input x); endmodule\n",
        )
        .unwrap();
        let mut gold = fixture()["gold"].clone();
        gold["netnames"]["clk"] = json!({"bits":[2],"hide_name":0,"attributes":{}});
        gold["netnames"]["d"] = json!({"bits":[3],"hide_name":0,"attributes":{}});
        gold["cells"]["ff"]["parameters"]["WIDTH"] = json!(format!("{:032b}", 1));
        let mut gate = gold.clone();
        let mut original = json!({"type":"SB_RAM40_4K", "parameters":{},
            "connections":{}, "port_directions":{}});
        let mut packed = json!({"type":"ICESTORM_RAM", "parameters":{"NEG_CLK_R":"0","NEG_CLK_W":"0"},
            "connections":{}, "port_directions":{}});
        for (pin, width) in [
            ("RCLK", 1),
            ("WCLK", 1),
            ("RE", 1),
            ("WE", 1),
            ("RCLKE", 1),
            ("WCLKE", 1),
            ("WADDR", 11),
            ("RADDR", 11),
            ("WDATA", 16),
            ("MASK", 16),
            ("RDATA", 16),
        ] {
            let direction = if pin == "RDATA" { "output" } else { "input" };
            let mut bits = Vec::new();
            for i in 0..width {
                let key = if width == 1 {
                    pin.to_owned()
                } else {
                    format!("{pin}_{i}")
                };
                let bit = match pin {
                    "RDATA" => json!(5 + i),
                    "WADDR" if i == 3 => json!(3),
                    "RCLK" | "WCLK" => json!(2),
                    "MASK" => json!("0"),
                    _ => json!("1"),
                };
                packed["connections"][&key] = json!([bit]);
                packed["port_directions"][&key] = json!(direction);
                bits.push(bit);
            }
            original["connections"][pin] = Value::Array(bits);
            original["port_directions"][pin] = json!(direction);
        }
        gold["cells"]["mem"] = original;
        gate["cells"]["mem_RAM"] = packed;
        fs::write(
            dir.join("synth_formal.json"),
            json!({"modules":{"top":gold}}).to_string(),
        )
        .unwrap();
        for (address, ok) in [(json!([3]), true), (json!(["0"]), false)] {
            gate["cells"]["mem_RAM"]["connections"]["WADDR_3"] = address;
            let result = prove(
                &tc,
                &ctx,
                &dir,
                "top",
                "read_verilog empty.v",
                &json!({"modules":{"top":gate}}).to_string(),
                Duration::from_secs(15),
            )
            .ok()
            .unwrap();
            assert_eq!(result.is_some(), ok);
            if !ok {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_detects_swapped_dsp_cascade_bits() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("proof_test").unwrap();
        fs::write(
            dir.join("empty.v"),
            "(* blackbox *) module unused(input x); endmodule\n",
        )
        .unwrap();
        let mut top = fixture()["gold"].clone();
        top["netnames"]["d"] = json!({"bits":[3],"hide_name":0,"attributes":{}});
        top["netnames"]["clk"] = json!({"bits":[2],"hide_name":0,"attributes":{}});
        top["cells"]["ff"]["parameters"]["WIDTH"] = json!(format!("{:032b}", 1));
        let bus = |n: u32| json!((n..n + 48).collect::<Vec<_>>());
        for (name, source) in [("first", true), ("second", false)] {
            let mut cell = json!({"type":"DSP48E1", "parameters":{
                "USE_DPORT":"FALSE","USE_MULT":"MULTIPLY","USE_SIMD":"ONE48",
                "A_INPUT":"DIRECT","B_INPUT":"DIRECT","AREG":"0","BREG":"0",
                "PREG":if source { "0" } else { "1" },"MREG":"0","CREG":"0",
                "ADREG":"0","DREG":"0","ALUMODEREG":"0","INMODEREG":"0",
                "OPMODEREG":"0","CARRYINSELREG":"0","CARRYINREG":"0"},
                "connections":{"CLK":[2],"RSTP":["0"],"CEP":["1"]},
                "port_directions":{"CLK":"input","RSTP":"input","CEP":"input"}});
            for (pin, width) in [
                ("A", 30),
                ("ACIN", 30),
                ("B", 18),
                ("BCIN", 18),
                ("C", 48),
                ("D", 25),
                ("PCIN", 48),
                ("OPMODE", 7),
                ("INMODE", 5),
                ("CARRYIN", 1),
                ("CARRYINSEL", 3),
                ("ALUMODE", 4),
            ] {
                cell["connections"][pin] = json!(vec!["0"; width]);
                cell["port_directions"][pin] = json!("input");
            }
            cell["connections"]["P"] = bus(if source { 100 } else { 200 });
            cell["port_directions"]["P"] = json!("output");
            if source {
                cell["connections"]["PCOUT"] = bus(300);
                cell["port_directions"]["PCOUT"] = json!("output");
            } else {
                cell["connections"]["PCIN"] = bus(300);
            }
            top["cells"][name] = cell;
        }
        let mut netlist = json!({"modules":{"top":top}});
        fs::write(dir.join("synth_formal.json"), netlist.to_string()).unwrap();
        for swapped in [false, true] {
            if swapped {
                netlist["modules"]["top"]["cells"]["second"]["connections"]["PCIN"]
                    .as_array_mut()
                    .unwrap()
                    .swap(0, 47);
            }
            let result = prove(
                &tc,
                &ctx,
                &dir,
                "top",
                "read_verilog empty.v",
                &netlist.to_string(),
                Duration::from_secs(15),
            )
            .ok()
            .unwrap();
            assert_eq!(result.is_some(), !swapped);
            if swapped {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_detects_changed_multiplier_pin() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("proof_test").unwrap();
        fs::write(
            dir.join("empty.v"),
            "(* blackbox *) module unused(input x); endmodule\n",
        )
        .unwrap();
        let mut top = fixture()["gold"].clone();
        top["netnames"]["d"] = json!({"bits":[3],"hide_name":0,"attributes":{}});
        top["netnames"]["clk"] = json!({"bits":[2],"hide_name":0,"attributes":{}});
        top["netnames"]["product"] = json!({"bits":[5],"hide_name":0,"attributes":{}});
        top["cells"]["ff"]["parameters"]["WIDTH"] = json!(format!("{:032b}", 1));
        top["cells"]["ff"]["connections"]["D"] = json!([5]);
        top["cells"]["mul"] = json!({"type":"MULT18X18D","parameters":{},
            "port_directions":{"A0":"input","P0":"output"},"connections":{"A0":[3],"P0":[5]}});
        let mut netlist = json!({"modules":{"top":top}});
        fs::write(dir.join("synth_formal.json"), netlist.to_string()).unwrap();
        for (pin, ok) in [(json!([3]), true), (json!(["0"]), false)] {
            netlist["modules"]["top"]["cells"]["mul"]["connections"]["A0"] = pin;
            let result = prove(
                &tc,
                &ctx,
                &dir,
                "top",
                "read_verilog empty.v",
                &netlist.to_string(),
                Duration::from_secs(10),
            )
            .ok()
            .unwrap();
            assert_eq!(result.is_some(), ok);
            if !ok {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool and Xilinx simulation library"]
    fn sat_proof_keeps_registers_when_xilinx_lut_logic_groups_differ() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("xc7_paired_ff").unwrap();
        let limit = Duration::from_secs(15);
        let write = |file: &str, expr: &str| {
            let rtl = format!(
                "module top(input clk, a, b, output reg first = 0, output reg second = 0); \
                 reg unused = 0; always @(posedge clk) unused <= ~unused; \
                 always @(posedge clk) first <= a ^ b; \
                 always @(posedge clk) second <= {expr}; endmodule\n"
            );
            fs::write(dir.join("ff.v"), rtl).unwrap();
            let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
            cmd.current_dir(&dir).args([
                "-q",
                "-p",
                &format!("read_verilog ff.v; proc; write_json {file}.json"),
            ]);
            assert!(run_quiet(cmd, None, Some(limit)).success());
        };
        // The two routed registers can merge. The synthesis side uses
        // distinct structures. The second case flips one product term.
        write("post_route", "a ^ b");
        for (expr, expected) in [("(a & ~b) | (~a & b)", true), ("(a & b) | (~a & b)", false)] {
            write("synth_formal", expr);
            let result = prove(
                &tc,
                &ctx,
                &dir,
                "top",
                "read_verilog -defer -overwrite +/xilinx/cells_sim.v",
                "",
                limit,
            )
            .ok()
            .unwrap();
            assert_eq!(result.is_some(), expected);
            if let Some(result) = result {
                assert!(
                    result.line.contains("3 matched registers"),
                    "{}",
                    result.line
                );
            } else {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_checks_product_sign_and_operands() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("product_proof").unwrap();
        let limit = Duration::from_secs(15);
        fs::write(dir.join("empty.v"), "// no primitives\n").unwrap();
        let write = |file: &str, expr: &str| {
            let rtl = format!(
                "module top(input clk, input [3:0] a, b, output reg q = 0); \
                 wire [7:0] product = {expr}; always @(posedge clk) q <= ^product; endmodule\n"
            );
            fs::write(dir.join("top.v"), rtl).unwrap();
            let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
            cmd.current_dir(&dir).args([
                "-q",
                "-p",
                &format!("read_verilog top.v; proc; write_json {file}.json"),
            ]);
            assert!(run_quiet(cmd, None, Some(limit)).success());
        };
        write("synth_formal", "$signed(a) * $signed(b)");
        for (product, expected) in [
            ("$signed(a) * $signed(b)", true),
            ("a * b", false),
            ("$signed(a) * $signed({b[0], b[3:1]})", false),
        ] {
            write("post_route", product);
            let result = prove(&tc, &ctx, &dir, "top", "read_verilog empty.v", "", limit)
                .ok()
                .unwrap();
            assert_eq!(result.is_some(), expected);
            if !expected {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_compares_all_bits_of_regrouped_muxes() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("mux_proof").unwrap();
        let limit = Duration::from_secs(15);
        fs::write(dir.join("empty.v"), "// no primitives\n").unwrap();
        let write = |file: &str, expr: &str| {
            let rtl = format!(
                "module top(input clk, s, input [7:0] a, b, output reg q = 0); \
                 wire [7:0] selected = {expr}; \
                 always @(posedge clk) q <= ^selected; endmodule\n"
            );
            fs::write(dir.join("top.v"), rtl).unwrap();
            let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
            cmd.current_dir(&dir).args([
                "-q",
                "-p",
                &format!("read_verilog top.v; proc; write_json {file}.json"),
            ]);
            assert!(run_quiet(cmd, None, Some(limit)).success());
        };
        write("synth_formal", "s ? a : b");
        // The wrong high bit affects only the next state when s is set.
        for (high, expected) in [("a[7:4]", true), ("{a[6], a[6:4]}", false)] {
            write(
                "post_route",
                &format!("{{s ? {high} : b[7:4], s ? a[3:0] : b[3:0]}}"),
            );
            let result = prove(&tc, &ctx, &dir, "top", "read_verilog empty.v", "", limit)
                .ok()
                .unwrap();
            assert_eq!(result.is_some(), expected);
            if !expected {
                let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool and ABC"]
    fn large_transition_proof_checks_data_clock_reset_and_output() {
        exercise_sweep(2048, None);
    }

    #[test]
    #[ignore = "requires bundled synthesis tool and ABC"]
    fn gowin_parity_proof_checks_data_clock_reset_and_output() {
        exercise_sweep(128, Some("gowin"));
    }

    #[test]
    #[ignore = "requires bundled synthesis tool and ABC"]
    fn series7_remap_proof_checks_data_clock_reset_and_output() {
        exercise_sweep(256, Some("xilinx"));
    }

    fn exercise_sweep(width: usize, family: Option<&str>) {
        let last = width - 1;
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("abc_proof").unwrap();
        let limit = Duration::from_secs(30);
        fs::write(dir.join("empty.v"), "// no primitives\n").unwrap();
        let library = if let Some(family) = family {
            fs::write(dir.join("route_input.json"), "{}").unwrap();
            format!("read_verilog -defer -overwrite +/{family}/cells_sim.v")
        } else {
            "read_verilog empty.v".into()
        };
        let write = |name: &str, data: &str, clk: &str, rst: &str, output: &str| {
            // The two sides encode XOR differently. Each mutation affects
            // just the final bit among the matched scalar flip-flops.
            let code = format!(
                r#"module top(input clk, rst, other, input [{last}:0] a, b, output [{last}:0] y);
                    genvar i;
                    generate for (i = 0; i < {width}; i = i+1) begin: bits
                        reg q = 0;
                        wire c = (i == {last}) ? {clk} : clk;
                        wire r = (i == {last}) ? {rst} : rst;
                        always @(posedge c or posedge r)
                            if (r) q <= 0;
                            else q <= {data};
                        assign y[i] = (i == {last}) ? {output} : q;
                    end endgenerate
                endmodule"#
            );
            fs::write(dir.join("top.v"), code).unwrap();
            let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
            cmd.current_dir(&dir).args([
                "-q",
                "-p",
                &format!("read_verilog top.v; proc; write_json {name}.json"),
            ]);
            assert!(run_quiet(cmd, None, Some(limit)).success());
        };
        write("synth_formal", "a[i] ^ b[i]", "clk", "rst", "q");
        let xor = "a[i] ? ~b[i] : b[i]";
        let changed = format!("(a[i] ? ~b[i] : b[i]) ^ (i == {last})");
        for (data, clock, reset, output, expect) in [
            (xor, "clk", "rst", "q", true),
            (changed.as_str(), "clk", "rst", "q", false),
            (xor, "other", "rst", "q", false),
            (xor, "clk", "other", "q", false),
            (xor, "clk", "rst", "~q", false),
        ] {
            write("post_route", data, clock, reset, output);
            let r = prove(&tc, &ctx, &dir, "top", &library, "", limit)
                .ok()
                .unwrap();
            assert_eq!(r.is_some(), expect, "{data} {clock} {reset} {output}");
            let filename = if expect {
                "formal.log"
            } else {
                "transition.log"
            };
            let log = fs::read_to_string(dir.join(filename)).unwrap();
            assert!(log.contains("ABC: + ifraig"), "ABC sweep missing");
            assert_eq!(log.contains("ABC: + ifraig -C 20000"), family.is_some());
            if !expect {
                assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
            }
            fs::remove_file(dir.join(filename)).unwrap();
        }
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_proof_detects_wrong_data_clock_and_output() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("proof_test").unwrap();
        fs::write(dir.join("empty.v"), "// no primitives\n").unwrap();
        for (d, clk, y, expect) in [
            ("d", "clk", "q", true),
            ("~d", "clk", "q", false),
            ("d", "other", "q", false),
            ("d", "clk", "~q", false),
        ] {
            for (name, data, clock, output) in
                [("synth_formal", "d", "clk", "q"), ("post_route", d, clk, y)]
            {
                let code=format!("module top(input clk, other, d, output y); reg q = 0; always @(posedge {clock}) q <= {data}; assign y = {output}; endmodule\n");
                fs::write(dir.join("top.v"), code).unwrap();
                let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
                cmd.current_dir(&dir).args([
                    "-q",
                    "-p",
                    &format!("read_verilog top.v; proc; write_json {name}.json"),
                ]);
                assert!(run_quiet(cmd, None, Some(Duration::from_secs(15))).success());
            }
            // Exercise all compact normalization strategies against the
            // same valid pair and three independent circuit mutations.
            for family_marker in ["ICESTORM_LC", "TRELLIS_COMB", ""] {
                let r = prove(
                    &tc,
                    &ctx,
                    &dir,
                    "top",
                    "read_verilog empty.v",
                    family_marker,
                    Duration::from_secs(15),
                )
                .ok()
                .unwrap();
                assert_eq!(
                    r.is_some(),
                    expect,
                    "model={family_marker} D={d} CLK={clk} Y={y}"
                );
                for name in [
                    "normalized_gold.json",
                    "normalized_gate.json",
                    "transition_comb.json",
                ] {
                    assert!(
                        !dir.join(name).exists(),
                        "unexpected disk transfer of {name}"
                    );
                }
                if !expect {
                    let log = fs::read_to_string(dir.join("transition.log")).unwrap();
                    assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
                    fs::remove_file(dir.join("transition.log")).unwrap();
                }
            }
        }
        let _ = fs::remove_dir_all(&dir);
    }
}
