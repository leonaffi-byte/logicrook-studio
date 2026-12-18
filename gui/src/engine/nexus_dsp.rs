// SPDX-License-Identifier: MPL-2.0
//! Recover a Nexus MULT18X18 only when its seven packed components form
//! the dedicated, unshifted product path used by nextpnr. Reconstruct it
//! from the routed signals alone. The SAT comparison still has to prove
//! every external input, clock, reset and enable against synthesis.
use serde_json::{json, Map, Value};
use std::collections::{HashMap, HashSet};

pub(super) fn width(port: &str) -> Option<usize> {
    match port {
        "A" | "B" => Some(18),
        "Z" => Some(36),
        "CLK" | "CEA" | "CEB" | "CEOUT" | "RSTA" | "RSTB" | "RSTOUT" | "SIGNEDA" | "SIGNEDB" => {
            Some(1)
        }
        _ => None,
    }
}

// All eleven input ports and the product bus must be present on both
// sides. In particular a missing clock cannot disappear from the miter.
pub(super) fn complete(cell: &Value) -> bool {
    let Some(pins) = cell["connections"].as_object() else {
        return false;
    };
    pins.len() == 12
        && pins.iter().all(|(pin, signals)| {
            let direction = if pin == "Z" { "output" } else { "input" };
            cell["port_directions"][pin] == direction
                && width(pin)
                    .is_some_and(|w| signals.as_array().is_some_and(|bits| bits.len() == w))
        })
}

struct Nets {
    uses: HashMap<u64, usize>,
    zero: HashSet<u64>,
}

impl Nets {
    fn new(module: &Value) -> Option<Self> {
        let mut uses = HashMap::new();
        let mut drivers = HashMap::<u64, usize>::new();
        let mut zero = HashSet::new();
        for port in module["ports"].as_object()?.values() {
            for id in port["bits"].as_array()?.iter().filter_map(Value::as_u64) {
                *uses.entry(id).or_default() += 1;
                if port["direction"] != "output" {
                    *drivers.entry(id).or_default() += 1;
                }
            }
        }
        for cell in module["cells"].as_object()?.values() {
            for (pin, bits) in cell["connections"].as_object()? {
                for id in bits.as_array()?.iter().filter_map(Value::as_u64) {
                    *uses.entry(id).or_default() += 1;
                    if cell["port_directions"][pin] != "input" {
                        *drivers.entry(id).or_default() += 1;
                    }
                    if pin == "F"
                        && cell["type"] == "OXIDE_COMB"
                        && cell["port_directions"][pin] == "output"
                        && cell["parameters"].as_object()?.len() == 1
                        && cell["parameters"]["INIT"] == "00000000000000000000000000000000"
                    {
                        zero.insert(id);
                    }
                }
            }
        }
        zero.retain(|id| drivers.get(id) == Some(&1));
        Some(Self { uses, zero })
    }
}

// Consume pins and configuration as we validate them. An unknown setting
// or a remaining connected pin prevents the entire group from being folded.
struct Core {
    params: Map<String, Value>,
    pins: Map<String, Value>,
    dirs: Map<String, Value>,
}

impl Core {
    fn read(cell: &Value, kind: &str) -> Option<Self> {
        (cell["type"] == kind).then_some(())?;
        Some(Self {
            params: cell["parameters"].as_object()?.clone(),
            pins: cell["connections"].as_object()?.clone(),
            dirs: cell["port_directions"].as_object()?.clone(),
        })
    }

    fn finish(self) -> Option<()> {
        (self.params.is_empty()
            && self
                .pins
                .values()
                .all(|v| v.as_array().is_some_and(Vec::is_empty)))
        .then_some(())
    }

    fn require(&mut self, settings: &[(&str, &str)]) -> Option<()> {
        for &(key, expected) in settings {
            let param = self.params.remove(key)?;
            let value = param.as_str()?;
            // JSON encodes a literal single-bit string with a trailing space.
            if value != expected
                && !(matches!(expected, "0" | "1") && value.strip_suffix(' ') == Some(expected))
            {
                return None;
            }
        }
        Some(())
    }

    fn pin(&mut self, name: &str, direction: &str) -> Option<Value> {
        (self.dirs.remove(name)? == direction).then_some(())?;
        let pin = self.pins.remove(name)?;
        let [bit] = pin.as_array()?.as_slice() else {
            return None;
        };
        bit.as_u64()?;
        Some(bit.clone())
    }

    fn input(&mut self, name: &str) -> Option<Value> {
        if let Some(mux) = self.params.remove(&format!("{name}MUX")) {
            (self.dirs.remove(name)? == "input" && self.pins.remove(name)?.as_array()?.is_empty())
                .then_some(())?;
            return match mux.as_str()? {
                "0" | "0 " => Some(json!("0")),
                "1" | "1 " => Some(json!("1")),
                _ => None,
            };
        }
        self.pin(name, "input")
    }

    fn grounded(&mut self, name: &str, nets: &Nets) -> Option<()> {
        let v = self.input(name)?;
        (v == "0" || v.as_u64().is_some_and(|id| nets.zero.contains(&id))).then_some(())
    }

    fn link(&mut self, output: &str, to: &mut Core, input: &str, nets: &Nets) -> Option<()> {
        let bit = self.pin(output, "output")?;
        // A third user, including a top-level port, would observe a signal
        // that is private to the model and so cannot be discarded.
        (bit == to.pin(input, "input")? && nets.uses.get(&bit.as_u64()?) == Some(&2)).then_some(())
    }

    fn bus(
        &mut self,
        out: &str,
        to: &mut Core,
        input: &str,
        count: usize,
        nets: &Nets,
    ) -> Option<()> {
        for i in 0..count {
            self.link(&format!("{out}{i}"), to, &format!("{input}{i}"), nets)?;
        }
        Some(())
    }
}

// Two nine-bit slices make up each operand. The register controls and
// pipeline settings must agree across both halves.
fn combine(mut cores: [Core; 7], nets: &Nets) -> Option<Value> {
    let mut pins = json!({});
    let mut params = json!({});
    let clk = cores[0].pin("CLK", "input")?;
    pins["CLK"] = json!([clk]);
    let reset = cores[0].params.get("RESET")?.clone();
    if !matches!(reset.as_str()?, "SYNC" | "ASYNC") {
        return None;
    }
    params["RESETMODE"] = reset.clone();
    for (i, cell) in cores[..6].iter_mut().enumerate() {
        if i > 0 && cell.pin("CLK", "input")? != clk {
            return None;
        }
        cell.require(&[("GSR", "DISABLED"), ("RESET", reset.as_str()?)])?;
    }
    for (idx, reg, mode, ce, rst, src) in [
        (0, "REGINPUTA", "REGBYPSA1", "CEA", "RSTA", "A"),
        (2, "REGINPUTB", "REGBYPSBR0", "CEB", "RSTB", "B"),
        (4, "REGOUTPUT", "REGBYPS", "CEP", "RSTP", "OUT"),
    ] {
        let mut pair = cores[idx..idx + 2].iter_mut();
        let lo = pair.next()?;
        let hi = pair.next()?;
        let setting = lo.params.remove(mode)?;
        if !matches!(setting.as_str()?, "BYPASS" | "REGISTER") || hi.params.remove(mode)? != setting
        {
            return None;
        }
        params[reg] = setting;
        for (name, key) in [(ce, format!("CE{src}")), (rst, format!("RST{src}"))] {
            let bit = lo.input(name)?;
            (bit == hi.input(name)?).then_some(())?;
            pins[key] = json!([bit]);
        }
    }

    let [mut al, mut ah, mut bl, mut bh, zl, zh, mut product] = cores;
    product.require(&[
        ("MULT18X18", "ENABLED"),
        ("ROUNDBIT", "ROUND_TO_BIT0"),
        ("ROUNDHALFUP", "DISABLED"),
        ("ROUNDRTZI", "ROUND_TO_ZERO"),
        ("SFTEN", "DISABLED"),
        ("SFTCTRL0MUX", "1"),
        ("SFTCTRL1MUX", "1"),
        ("SFTCTRL2MUX", "1"),
        ("SFTCTRL3MUX", "1"),
    ])?;
    product.grounded("ROUNDEN", nets)?;
    al.grounded("ASIGNED", nets)?;
    bl.grounded("BSIGNED", nets)?;
    pins["SIGNEDA"] = json!([ah.input("ASIGNED")?]);
    pins["SIGNEDB"] = json!([bh.input("BSIGNED")?]);

    // Dedicated shift, carry and sign wiring generated by auto_cascade_group.
    al.bus("AR", &mut ah, "AS1", 9, nets)?;
    al.link("ARSIGNED", &mut ah, "ASSIGNED1", nets)?;
    bl.bus("BRSO", &mut bh, "BRS1", 9, nets)?;
    bl.link("BRSOSGND", &mut bh, "BRSS1", nets)?;
    bl.link("PRCASOUT", &mut bh, "PRCASIN", nets)?;
    bh.bus("BLSO", &mut bl, "BLS1", 9, nets)?;
    bh.link("BLSOSGND", &mut bl, "BLSS1", nets)?;
    ah.link("AOSIGNED", &mut product, "ARHSIGN", nets)?;
    ah.link("BOSIGNED", &mut product, "BRHSIGN", nets)?;

    let (mut a, mut b, mut z) = (Vec::new(), Vec::new(), Vec::new());
    for (offset, half, mut m, mut pre, mut reg) in [(0, "L", al, bl, zl), (18, "H", ah, bh, zh)] {
        m.require(&[
            ("ASIGNED_OPERAND_EN", "DISABLED"),
            ("BYPASS_MULT9", "USED"),
            ("CEPMUX", "1"),
            ("REGBYPSA2", "BYPASS"),
            ("REGBYPSB", "BYPASS"),
            ("RSTPMUX", "0"),
            ("SHIFTA", "DISABLED"),
            ("SIGNEDSTATIC_EN", "DISABLED"),
            ("SR_18BITSHIFT_EN", "DISABLED"),
        ])?;
        pre.require(&[
            ("BYPASS_PREADD9", "BYPASS"),
            ("CECLMUX", "1"),
            ("CSIGNED", "DISABLED"),
            ("OPC", "INPUT_B_AS_PREADDER_OPERAND"),
            ("PREADDCAS_EN", "DISABLED"),
            ("REGBYPSBL", "REGISTER"),
            ("REGBYPSBR1", "BYPASS"),
            ("RSTCLMUX", "0"),
            ("SHIFTBL", "BYPASS"),
            ("SHIFTBR", "REGISTER"),
            ("SIGNEDSTATIC_EN", "DISABLED"),
            ("SR_18BITSHIFT_EN", "DISABLED"),
            ("SUBSTRACT_EN", "SUBTRACTION"),
        ])?;
        for i in 0..10 {
            pre.grounded(&format!("C{i}"), nets)?;
        }
        for i in 0..9 {
            a.push(m.input(&format!("A{i}"))?);
            b.push(pre.input(&format!("B{i}"))?);
        }
        pre.bus("BR", &mut m, "BR", 9, nets)?;
        pre.link("BRSIGNED", &mut m, "BRSIGNED", nets)?;
        m.bus("AO", &mut product, &format!("AR{half}"), 9, nets)?;
        m.bus("BO", &mut product, &format!("BR{half}"), 9, nets)?;
        m.bus("P18", &mut product, &format!("P{half}18"), 20, nets)?;
        for i in 0..18 {
            product.link(
                &format!("P36{}", i + offset),
                &mut reg,
                &format!("PM{i}"),
                nets,
            )?;
            z.push(reg.pin(&format!("PP{i}"), "output")?);
        }
        m.finish()?;
        pre.finish()?;
        reg.finish()?;
    }
    product.finish()?;
    pins["A"] = json!(a);
    pins["B"] = json!(b);
    pins["Z"] = json!(z);
    let mut dirs = json!({});
    for (pin, bits) in pins.as_object()? {
        (bits.as_array()?.len() == width(pin)?).then_some(())?;
        dirs[pin] = json!(if pin == "Z" { "output" } else { "input" });
    }
    Some(json!({"type":"MULT18X18","hide_name":0,"parameters":params,
                "connections":pins,"port_directions":dirs,"attributes":{}}))
}

const PARTS: [(&str, &str); 7] = [
    ("MULT9_CORE", "x0_z2"),
    ("MULT9_CORE", "x0_z3"),
    ("PREADD9_CORE", "x0_z0"),
    ("PREADD9_CORE", "x0_z1"),
    ("REG18_CORE", "x2_z0"),
    ("REG18_CORE", "x2_z1"),
    ("MULT18_CORE", "x0_z4"),
];

pub(super) fn convert(module: &mut Value) -> Option<usize> {
    let nets = Nets::new(module)?;
    let cells = module["cells"].as_object_mut()?;
    let mut replacements = Vec::new();
    for (name, cell) in cells.iter().filter(|(_, c)| c["type"] == "MULT18_CORE") {
        let base = name.strip_suffix("/MULT18_CORE_x0_z4")?;
        if cells.contains_key(base) || cell["parameters"]["MULT18X18"] != "ENABLED" {
            return None;
        }
        let parts = PARTS
            .iter()
            .map(|(kind, pos)| Core::read(cells.get(&format!("{base}/{kind}_{pos}"))?, kind))
            .collect::<Option<Vec<_>>>()?;
        replacements.push((base.to_owned(), combine(parts.try_into().ok()?, &nets)?));
    }
    // Leave unsupported and mixed clusters intact. Never partially mutate
    // the verification copy on an unsuccessful conversion.
    let count = replacements.len();
    let physical = cells
        .values()
        .filter(|c| PARTS.iter().any(|(kind, _)| c["type"] == *kind))
        .count();
    if count == 0 || physical != count * PARTS.len() {
        return None;
    }
    for (base, product) in replacements {
        for (kind, pos) in PARTS {
            cells.remove(&format!("{base}/{kind}_{pos}"));
        }
        cells.insert(base, product);
    }
    Some(count)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::core::{read_devices, EXIT_OK};
    use crate::engine::*;

    #[test]
    fn a_control_requires_one_pin_or_a_supported_tie() {
        for (mux, bits, expected) in [
            (None, json!([3]), Some(json!(3))),
            (Some("1 "), json!([]), Some(json!("1"))),
            (Some("0 "), json!([]), Some(json!("0"))),
            (Some("0 "), json!([3]), None),
            (Some("INV"), json!([]), None),
            (None, json!([]), None),
        ] {
            let mut data = json!({"type":"REG18_CORE","connections":{"CEP":bits},
                "parameters":{},"port_directions":{"CEP":"input"}});
            if let Some(sel) = mux {
                data["parameters"]["CEPMUX"] = json!(sel);
            }
            assert_eq!(
                Core::read(&data, "REG18_CORE").unwrap().input("CEP"),
                expected
            );
        }
    }

    #[test]
    #[ignore = "requires native Nexus synthesis, routing, packing and simulation"]
    fn fir_rejects_damaged_groups_and_proves_external_connections() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let req = BuildRequest {
            force_rebuild: true,
            root: root.into(),
            wsl_distro: None,
            design_dir: Some(root.join("designs/fir_lifcl")),
            custom_files: vec![],
            device: "LIFCL-40-9BG400C".into(),
            package: "CABGA400".into(),
            top: "fir".into(),
            freq: 40.0,
            objective: Default::default(),
            effort: "default".into(),
            seeds: 1,
            route_top: None,
            sim: "auto".into(),
            auto_pins: false,
            allow_unconstrained: false,
            no_check: false,
            no_formal: false,
            scope: None, ..Default::default()
        };
        let (tx, rx) = mpsc::channel();
        run_native_build(
            &tc,
            &read_devices(root),
            req,
            tx.clone(),
            || {},
            Arc::default(),
            Arc::default(),
        );
        let (code, report) = rx
            .try_iter()
            .find_map(|e| match e {
                BuildEvent::Done(code, Some(report)) => Some((code, report)),
                _ => None,
            })
            .unwrap();
        assert_eq!(code, EXIT_OK, "{report:?}");
        assert_eq!(report.check_state, "pass");
        assert!(
            report.formal_line.contains("8 matching hard blocks"),
            "{}",
            report.formal_line
        );
        let dir = &report.out_dir;
        let raw = read_netlist(&dir.join("post_pnr.json")).unwrap();
        let packed = &raw["modules"]["top"];
        let base = packed["cells"]
            .as_object()
            .unwrap()
            .keys()
            .filter_map(|key| key.strip_suffix("/MULT18_CORE_x0_z4"))
            .last()
            .unwrap();
        assert_eq!(convert(&mut packed.clone()), Some(8));
        let prefix = format!("{base}/");
        let product = format!("{prefix}MULT18_CORE_x0_z4");
        let pre = format!("{prefix}PREADD9_CORE_x0_z0");
        let reg = format!("{prefix}REG18_CORE_x2_z0");
        let mul = format!("{prefix}MULT9_CORE_x0_z2");
        for (name, field, key, value) in [
            (
                &product,
                "connections",
                "ARH0",
                packed["cells"][&product]["connections"]["ARH1"].clone(),
            ),
            (&product, "parameters", "SFTEN", json!("ENABLED")),
            (&pre, "parameters", "BYPASS_PREADD9", json!("USED")),
            (
                &pre,
                "connections",
                "C0",
                packed["cells"][&pre]["connections"]["B0"].clone(),
            ),
            (&reg, "connections", "CLK", json!([3])),
            (&reg, "parameters", "REGBYPS", json!("BYPASS")),
            (&mul, "parameters", "UNSUPPORTED", json!("1")),
        ] {
            let mut broken = packed.clone();
            broken["cells"][name][field][key] = value;
            let before = broken.clone();
            assert!(convert(&mut broken).is_none(), "{name} {key}");
            assert_eq!(broken, before, "partial conversion");
        }
        let mut leak = packed.clone();
        leak["ports"]["leak"] =
            json!({"direction":"output","bits":packed["cells"][&reg]["connections"]["PM0"]});
        assert!(convert(&mut leak).is_none());

        let gate = read_netlist(&dir.join("post_route.json")).unwrap();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let lib = simulation_models("nexus", "lifcl", "")
            .replace("io_stubs.v", "-DFPGAFLOW_FORMAL io_stubs.v");
        for pin in ["A", "SIGNEDB", "CLK", "CEOUT"] {
            let mut altered = gate.clone();
            let cell = &mut altered["modules"]["top"]["cells"][base];
            assert!(complete(cell));
            cell["connections"][pin][0] = json!("0");
            assert!(
                transition::prove(
                    &tc,
                    &ctx,
                    dir,
                    "fir",
                    &lib,
                    &altered.to_string(),
                    Duration::from_secs(20)
                )
                .ok()
                .unwrap()
                .is_none(),
                "{pin}"
            );
            let log = fs::read_to_string(dir.join("transition.log")).unwrap();
            assert!(
                log.contains("proof did fail") || log.contains("model found: FAIL"),
                "{pin}"
            );
        }
    }
}
