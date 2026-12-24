// SPDX-License-Identifier: MPL-2.0
//! Translate the selected GateMate logic and routing cells to CC primitives
//! for Yosys. The bitstream path retains the unmodified nextpnr output.
//! See himbaechel/uarch/gatemate/{pack_cpe,gatemate,bitstream}.cc.
//! Consume every configuration field and every connected pin. Other modes
//! must remain unverified rather than inheriting a convenient default.
use serde_json::{json, Map, Value};
mod pll;
mod ram;
use std::path::Path;

type Object = Map<String, Value>;
struct Cell {
    params: Object,
    inputs: Object,
    outputs: Object,
}
impl Cell {
    fn read(c: &mut Value) -> Option<Self> {
        let mut cell = Self {
            params: c["parameters"].as_object()?.clone(),
            inputs: Object::new(),
            outputs: Object::new(),
        };
        for (pin, bits) in c["connections"].as_object()? {
            if bits.as_array()?.is_empty() {
                continue;
            }
            if bits.as_array()?.len() != 1 || !bits[0].is_u64() {
                return None;
            }
            let pins = match c["port_directions"][pin].as_str()? {
                "input" => &mut cell.inputs,
                "output" => &mut cell.outputs,
                _ => return None,
            };
            pins.insert(pin.clone(), bits[0].clone());
        }
        Some(cell)
    }
    fn param(&mut self, key: &str, expected: &str) -> Option<()> {
        (self.params.remove(key)? == expected).then_some(())
    }
    fn number(&mut self, key: &str, width: usize) -> Option<usize> {
        let p = self.params.remove(key)?;
        let s = p.as_str()?;
        if s.len() != width || !s.bytes().all(|c| c == b'0' || c == b'1') {
            return None;
        }
        usize::from_str_radix(s, 2).ok()
    }
    fn input(&mut self, key: &str) -> Option<Value> {
        self.inputs.remove(key)
    }
    fn output(&mut self, key: &str) -> Option<Value> {
        self.outputs.remove(key)
    }
    fn consumed(&self) -> bool {
        self.params.is_empty() && self.inputs.is_empty() && self.outputs.is_empty()
    }
}

struct Logic {
    next: u64,
    cells: Object,
}
impl Logic {
    fn wire(&mut self) -> Option<Value> {
        self.next = self.next.checked_add(1)?;
        Some(json!(self.next))
    }
    fn add(
        &mut self,
        ty: &str,
        params: Value,
        inputs: &[(&str, Value)],
        outputs: &[(&str, Value)],
    ) -> Option<()> {
        let mut pins = json!({});
        let mut dirs = json!({});
        for (dir, ports) in [("input", inputs), ("output", outputs)] {
            for (name, bit) in ports {
                pins[*name] = json!([bit]);
                dirs[*name] = json!(dir);
            }
        }
        let new = json!({"type":ty,"hide_name":1,"parameters":params,"attributes":{},
            "connections":pins,"port_directions":dirs});
        self.cells
            .insert(format!("$ff_route_{}", self.cells.len()), new)
            .is_none()
            .then_some(())
    }
    fn connect(&mut self, src: Value, dst: Value) -> Option<()> {
        self.add(
            "CC_LUT1",
            json!({"INIT":"10"}),
            &[("I0", src)],
            &[("O", dst)],
        )
    }
    fn pass(&mut self, c: &mut Cell, a: &str, q: &str) -> Option<()> {
        self.connect(c.input(a)?, c.output(q)?)
    }

    // An absent pin is safe only when its LUT output is independent of it.
    fn lut(&mut self, init: usize, a: Option<Value>, b: Option<Value>) -> Option<Value> {
        for (missing, mask) in [(a.is_none(), 1), (b.is_none(), 2)] {
            if missing && (0..4).any(|i| ((init >> i) ^ (init >> (i ^ mask))) & 1 != 0) {
                return None;
            }
        }
        let y = self.wire()?;
        self.add(
            "CC_LUT2",
            json!({"INIT":format!("{init:04b}")}),
            &[
                ("I0", a.unwrap_or(json!("0"))),
                ("I1", b.unwrap_or(json!("0"))),
            ],
            &[("O", y.clone())],
        )?;
        Some(y)
    }
    // A lower half has local IN1..IN4, but its muxes are I3/I4. A full
    // adder has IN1..IN8 and uses the four muxes in order.
    fn leaf(&mut self, c: &mut Cell, index: usize, lower: bool) -> Option<Value> {
        let init = c.number(&format!("INIT_L0{index}"), 4)?;
        let mux = index + if lower { 3 } else { 1 };
        let key = format!("C_I{mux}");
        let a = c.input(&format!("IN{}", 2 * index + 1));
        let b = if c.params.contains_key(&key) {
            c.param(&key, "1")?;
            Some(c.input(["", "PINY1", "CINX", "PINY1", "PINX"][mux])?)
        } else {
            c.input(&format!("IN{}", 2 * index + 2))
        };
        self.lut(init, a, b)
    }
    fn tree(&mut self, c: &mut Cell) -> Option<()> {
        let lower = c.number("L2T4_UPPER", 1)? == 0;
        if c.params.contains_key("C_FUNCTION") {
            // Termination of an arithmetic chain brings carry to OUT.
            if !lower {
                return None;
            }
            c.param("C_FUNCTION", "101")?;
            for k in ["INIT_L00", "INIT_L01"] {
                c.param(k, "0000")?;
            }
            for k in ["INIT_L10", "INIT_L20"] {
                c.param(k, "1100")?;
            }
            return self.pass(c, "CINY1", "OUT");
        }
        let a = self.leaf(c, 0, lower)?;
        let b = self.leaf(c, 1, lower)?;
        let mut y = self.lut(c.number("INIT_L10", 4)?, Some(a), Some(b))?;
        if lower {
            y = self.lut(c.number("INIT_L20", 4)?, c.input("COMBIN"), Some(y))?;
        }
        self.connect(y, c.output("OUT")?)
    }
    fn adder(&mut self, c: &mut Cell, double: bool) -> Option<()> {
        c.param("C_FUNCTION", if double { "010" } else { "001" })?;
        c.param("INIT_L10", "0110")?;
        c.param("INIT_L11", "0110")?;
        c.param("INIT_L20", if double { "1100" } else { "0110" })?;
        if !double {
            c.param("INIT_L02", "0000")?;
            c.param("INIT_L03", "0000")?;
        }
        let mut carry = c.input("CINY1")?;
        let stages = if double { 2 } else { 1 };
        for i in 0..stages {
            // The merged lower carry stage drives OUT1 from L02/L03.
            // Its carry feeds L00/L01 at OUT2. A single adder uses L00/L01.
            let index = if double && i == 0 { 2 } else { 0 };
            let a = self.leaf(c, index, false)?;
            let b = self.leaf(c, index + 1, false)?;
            let sum = c.output(&format!("OUT{}", i + 1)).or_else(|| self.wire())?;
            let co = if i + 1 == stages {
                c.output("COUTY1")
            } else {
                None
            }
            .or_else(|| self.wire())?;
            self.add(
                "CC_ADDF",
                json!({}),
                &[("A", a), ("B", b), ("CI", carry)],
                &[("S", sum), ("CO", co.clone())],
            )?;
            carry = co;
        }
        Some(())
    }
    fn lines(&mut self, c: &mut Cell) -> Option<()> {
        // Peppercorn die.py CPLINES muxes. C and P use opposite OUT1/OUT2
        // selections. Y2 has the same polarity as X, opposite to Y1.
        let mut sources = Object::new();
        // P and C share the selection bit for each axis.
        let mut selectors = std::collections::BTreeMap::new();
        for group in ["P", "C"] {
            let mut select = None;
            for axis in ["X", "Y1", "Y2"] {
                let Some(dst) = c.output(&format!("{group}OUT{axis}")) else {
                    continue;
                };
                let source = if c.number(&format!("C_{group}{axis}_I"), 1)? == 0 {
                    format!("{group}IN{axis}")
                } else {
                    if select.is_none() {
                        select = Some(c.number(&format!("C_SEL_{group}"), 1)?);
                    }
                    if !selectors.contains_key(axis) {
                        selectors.insert(axis, c.number(&format!("C_SEL{axis}"), 1)? == 1);
                    }
                    let sel = selectors[axis];
                    match select? {
                        0 => {
                            if sel ^ (group == "C") ^ (axis == "Y1") {
                                "OUT1".to_string()
                            } else {
                                "OUT2".to_string()
                            }
                        }
                        1 if sel && axis == "X" => {
                            let y = c.number("C_Y12", 1)? + 1;
                            format!("{group}INY{y}")
                        }
                        1 if sel => format!("{group}INX"),
                        _ => return None,
                    }
                };
                if !sources.contains_key(&source) {
                    sources.insert(source.clone(), c.input(&source)?);
                }
                self.connect(sources[&source].clone(), dst)?;
            }
        }
        Some(())
    }
    fn decode(&mut self, ty: &str, mut c: Cell) -> Option<()> {
        match ty {
            "CPE_L2T4" => self.tree(&mut c)?,
            "CPE_ADDF" | "CPE_ADDF2" => self.adder(&mut c, ty == "CPE_ADDF2")?,
            "CPE_CPLINES" => self.lines(&mut c)?,
            "CPE_FF" => {
                c.param("C_CPE_CLK", "10")?;
                c.param("C_CPE_SET", "11")?;
                c.param("C_CPE_RES", "11")?;
                let init = if !c.params.contains_key("FF_INIT") {
                    "x"
                } else {
                    match c.number("FF_INIT", 2)? {
                        2 => "0",
                        3 => "1",
                        _ => return None,
                    }
                };
                let (en, inv) = match c.number("C_CPE_EN", 2)? {
                    3 => (json!("1"), "0"),
                    2 => (c.input("EN")?, "0"),
                    1 => (c.input("EN")?, "1"),
                    _ => return None,
                };
                self.add(
                    "CC_DFF",
                    json!({"INIT":init,"CLK_INV":"0","EN_INV":inv,"SR_INV":"0","SR_VAL":"0"}),
                    &[
                        ("D", c.input("DIN")?),
                        ("CLK", c.input("CLK")?),
                        ("EN", en),
                        ("SR", json!("0")),
                    ],
                    &[("Q", c.output("DOUT")?)],
                )?;
            }
            "CPE_BRIDGE" => {
                c.param("C_BR", "1")?;
                let source = format!("IN{}", c.number("C_SN", 3)? + 1);
                self.pass(&mut c, &source, "MUXOUT")?;
            }
            "CPE_RAMI" => {
                c.param("C_RAM_I", "1")?;
                self.pass(&mut c, "RAM_I", "OUT")?;
            }
            "CPE_RAMO" => {
                c.param("C_RAM_O", "1")?;
                self.pass(&mut c, "I", "RAM_O")?;
            }
            // Nothing reads an unused input.
            "CPE_IBUF" if !c.outputs.contains_key("Y") => { c.input("I")?; }
            "CPE_IBUF" => self.pass(&mut c, "I", "Y")?,
            "CPE_TOBUF" => self.add(
                "CC_TOBUF",
                json!({}),
                &[("A", c.input("A")?), ("T", c.input("T")?)],
                &[("O", c.output("O")?)],
            )?,
            "CPE_OBUF" => self.pass(&mut c, "A", "O")?,
            "CLKIN" => {
                let source = c.number("REF0", 3)?;
                if source > 3 {
                    return None;
                }
                c.param("REF0_INV", "0")?;
                self.pass(&mut c, &format!("CLK{source}"), "CLK_REF0")?;
            }
            "GLBOUT" => {
                let source = match c.number("GLB0_CFG", 3)? {
                    0 => "CLK_REF_OUT0",
                    4 => "CLK0_0",
                    _ => return None,
                };
                c.param("GLB0_EN", "1")?;
                self.pass(&mut c, source, "GLB0")?;
            }
            "IOSEL" => {
                let input = c.params.contains_key("INPUT_ENABLE");
                let output =
                    c.params.contains_key("OUT_SIGNAL") || c.params.contains_key("OUT23_14_SEL");
                if !input && !output {
                    return None;
                }
                if input {
                    c.param("DELAY_IBF", "0000000000000001")?;
                    c.param("INPUT_ENABLE", "1")?;
                    for k in ["SCHMITT_TRIGGER", "PULLUP", "PULLDOWN"] {
                        if c.params.contains_key(k) {
                            c.number(k, 1)?;
                        }
                    }
                    // An unused input has neither net. The pad keeps its settings.
                    if c.inputs.contains_key("GPIO_IN") || c.outputs.contains_key("IN1") {
                        self.pass(&mut c, "GPIO_IN", "IN1")?;
                    }
                }
                if output {
                    c.param("DELAY_OBF", "0000000000000001")?;
                    if c.params.contains_key("DRIVE") {
                        c.number("DRIVE", 2)?;
                    }
                    c.number("SLEW", 1)?;

                    c.param("OE_ENABLE", "1")?;
                    if c.params.contains_key("OE_SIGNAL") {
                        c.param("OE_SIGNAL", "10")?;
                        // pack_io.cc inverts the fixed OUT3 driver. The
                        // CC primitive exposes active-high disable T.
                        self.add(
                            "CC_LUT1",
                            json!({"INIT":"01"}),
                            &[("I0", c.input("OUT3")?)],
                            &[("O", c.output("GPIO_EN")?)],
                        )?;
                    } else if input {
                        return None;
                    }
                    if c.params.contains_key("OUT_SIGNAL") {
                        c.param("OUT_SIGNAL", "1")?;
                        self.pass(&mut c, "OUT1", "GPIO_OUT")?;
                    } else {
                        let value = c.number("OUT23_14_SEL", 1)?;
                        self.connect(json!(value.to_string()), c.output("GPIO_OUT")?)?;
                    }
                }
            }
            _ => return None,
        }
        c.consumed().then_some(())
    }
}
// Inverse of Peppercorn die.py get_io_name. nextpnr offsets both axes
// by two. Each die spans 134 rows. A2 mirrors its reference clock.
fn locations(site: &str, a2: bool) -> Option<Vec<String>> {
    let (bank, pad) = site.strip_prefix("IO_")?.split_once('_')?;
    let [side @ (b'A' | b'B'), n @ b'0'..=b'8'] = *pad.as_bytes() else {
        return None;
    };
    let offset = 4 * (n - b'0') + 2 * u8::from(side == b'B');
    let (x, y) = match bank {
        "WA" => (7 + offset, 0),
        "WB" => (59 + offset, 0),
        "WC" => (103 + offset, 0),
        "EA" => (59 + offset, 133),
        "EB" => (103 + offset, 133),
        "SA" => (0, 27 + offset),
        "SB" => (0, 71 + offset),
        "NA" => (165, 27 + offset),
        "NB" => (165, 71 + offset),
        _ => return None,
    };
    let y = u16::from(y);
    let mut sites = vec![];
    if !a2 || !matches!(bank, "EA" | "EB") {
        sites.push(format!("X{x}Y{y}"));
    }
    if a2 && matches!(bank, "EA" | "EB" | "SB") {
        sites.push(format!("X{x}Y{}", y + 134));
    }
    Some(sites)
}

/// Compares every pad with the CCF. Returns the inputs that nothing reads.
fn check_io(top: &Value, c: &super::ParsedConstraints, a2: bool) -> Option<Vec<String>> {
    let cells = top["cells"].as_object()?;
    let mut pads = std::collections::HashMap::new();
    let mut ios = std::collections::HashMap::new();
    for cell in cells.values() {
        let pins = &cell["connections"];
        let bel = cell["attributes"]["NEXTPNR_BEL"].as_str();
        let (external, internal) = match cell["type"].as_str()? {
            "CPE_IBUF" => ("I", "Y"),
            "CPE_IOBUF" => ("IO", "A"),
            "CPE_OBUF" | "CPE_TOBUF" => ("O", "A"),
            "IOSEL" => {
                if ios.insert(bel?.strip_suffix("/IOSEL")?, cell).is_some() {
                    return None;
                }
                continue;
            }
            _ => continue,
        };
        let input = internal == "Y";
        let inner = pins[internal].as_array()?;
        let inner = match inner.first() {
            None if input => None,
            bit => Some(bit?.as_u64()?),
        };
        let pair = (pins[external][0].as_u64()?, inner, input);
        if pads.insert(bel?.strip_suffix("/GPIO")?, pair).is_some() {
            return None;
        }
    }
    let mut unused = Vec::new();
    for (name, site) in &c.pins {
        let (port, i) = match name.split_once('[') {
            Some((base, index)) => (base, index.strip_suffix(']')?.parse::<usize>().ok()?),
            None => (name.as_str(), 0),
        };
        let id = top["ports"][port]["bits"][i].as_u64()?;
        // One pin can have a pad on each die.
        let mut read = false;
        for loc in locations(site, a2)? {
            let (external, internal, input) = pads.remove(loc.as_str())?;
            let io = ios.remove(loc.as_str())?;
            let pin = if input { "GPIO_IN" } else { "GPIO_OUT" };
            let bits = io["connections"][pin].as_array()?;
            if external != id || bits.first().map(Value::as_u64) != internal.map(Some) {
                return None;
            }
            read |= internal.is_some();
            for (k, v) in c.ccf_io.get(name).into_iter().flatten() {
                let expected = match v.as_str() {
                    "3" => "00",
                    "6" => "01",
                    "9" => "10",
                    "12" => "11",
                    "true" | "slow" => "1",
                    "false" | "fast" => "0",
                    _ => return None,
                };
                if io["parameters"][k] != expected {
                    return None;
                }
            }
        }
        if !read {
            unused.push(name.clone());
        }
    }
    (pads.is_empty() && ios.is_empty()).then_some(unused)
}

fn unused_note(names: &[String]) -> Option<String> {
    let list = names.iter().take(8).map(String::as_str).collect::<Vec<_>>().join(", ");
    let (word, verb) = if names.len() == 1 { ("input", "pin keeps its") } else { ("inputs", "pins keep their") };
    let more = names.len().saturating_sub(8);
    let more = if more > 0 { format!(" and {more} more") } else { String::new() };
    (!names.is_empty()).then(|| format!("Nothing in the design reads {word} {list}{more}. The {verb} place and settings from the CCF."))
}

pub(in crate::engine) fn prepare(
    raw: &[u8],
    dir: &Path,
    constraints: &super::ParsedConstraints,
    device: &str,
    pll_clock: Option<&str>,
    notes: &mut Vec<String>,
) -> Result<String, String> {
    let mut data: Value = serde_json::from_slice(raw).map_err(|e| e.to_string())?;
    let top = &mut data["modules"]["top"];
    let unused = check_io(top, constraints, device == "CCGM1A2")
        .ok_or("Routed GateMate pads or electrical settings disagree with CCF")?;
    notes.extend(unused_note(&unused));
    let has_pll = top["cells"]
        .as_object()
        .is_some_and(|cells| cells.values().any(|c| c["type"] == "PLL"));
    if has_pll
        && (device != "CCGM1A1" || pll_clock.and_then(|clk| pll::reference(top, clk)).is_none())
    {
        return Err(
            "PLL checks require a single A1 PLL0 driven by the 10 MHz project clock on IO_SB_A8"
                .into(),
        );
    }
    let cells = top["cells"]
        .as_object_mut()
        .ok_or("Missing GateMate cells")?;
    let mut original = std::mem::take(cells);
    let next = original
        .values()
        .filter_map(|c| c["connections"].as_object())
        .flat_map(|p| p.values())
        .chain(
            ["netnames", "ports"]
                .iter()
                .filter_map(|key| top[*key].as_object())
                .flat_map(|items| items.values())
                .map(|net| &net["bits"]),
        )
        .filter_map(Value::as_array)
        .flatten()
        .filter_map(Value::as_u64)
        .max()
        .ok_or("Empty GateMate netlist")?;
    let mut logic = Logic {
        next,
        cells: Object::new(),
    };
    for (name, raw_cell) in original.iter_mut() {
        let ty = raw_cell["type"].as_str().unwrap_or("").to_owned();
        if ty == "PLL" {
            let cell =
                pll::decode(raw_cell).ok_or("Unknown GateMate PLL mode, divider or wiring")?;
            if logic.cells.insert(name.clone(), cell).is_some() {
                return Err("PLL name collision".into());
            }
            std::fs::write(dir.join("gatemate_pll.v"), include_str!("pll.v"))
                .map_err(|e| e.to_string())?;
            continue;
        }
        if ty == "CPE_IOBUF" {
            if raw_cell["parameters"] != json!({})
                || raw_cell["port_directions"]
                    != json!({"A":"input","T":"input","IO":"inout","Y":"output"})
                || raw_cell["connections"].as_object().map(|m| m.len()) != Some(4)
                || ["A", "T", "IO", "Y"].iter().any(|pin| {
                    let v = &raw_cell["connections"][*pin];
                    // Nothing has to read the pad.
                    let open = *pin == "Y" && *v == json!([]);
                    !open && (v.as_array().map(Vec::len) != Some(1) || !v[0].is_u64())
                })
            {
                return Err("Invalid CPE_IOBUF".into());
            }
            raw_cell["type"] = json!("CC_IOBUF");
            if logic.cells.insert(name.clone(), raw_cell.take()).is_some() {
                return Err("I/O name collision".into());
            }
            continue;
        }
        if ty == "RAM" {
            let (key, cell) = ram::decode(name, raw_cell)
                .ok_or_else(|| format!("Unsupported GateMate RAM mode or wiring for {name}"))?;
            if logic.cells.insert(key, cell).is_some() {
                return Err("RAM name collision".into());
            }
            continue;
        }
        let before = logic.cells.len();
        Cell::read(raw_cell)
            .and_then(|c| logic.decode(&ty, c))
            .ok_or_else(|| {
                format!("Unsupported GateMate cell configuration or wiring for {name} ({ty})")
            })?;
        if ty == "CPE_FF" && (has_pll || raw_cell["parameters"].get("FF_INIT").is_none()) {
            let ff = logic
                .cells
                .remove(&format!("$ff_route_{before}"))
                .ok_or("Missing FF")?;
            if logic.cells.insert(name.clone(), ff).is_some() {
                return Err("FF name collision".into());
            }
        }
    }
    if logic
        .cells
        .values()
        .any(|c| matches!(c["type"].as_str(), Some("CC_BRAM_20K" | "CC_BRAM_40K")))
    {
        std::fs::write(dir.join("gatemate_ram.v"), ram::models()).map_err(|e| e.to_string())?;
    }
    if logic
        .cells
        .keys()
        .any(|key| top["netnames"].get(key).is_some())
    {
        return Err("Conflicting GateMate net name".into());
    }
    top["cells"] = Value::Object(logic.cells);
    super::super::tie_unrouted_inputs(data, &dir.join("post_route.json"), false, true)
        .map(|(_, s)| s)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn empty() -> Logic {
        Logic {
            next: 24,
            cells: Object::new(),
        }
    }
    fn adder() -> Cell {
        let mut c = json!({
            "parameters":{"C_FUNCTION":"010","INIT_L00":"0000","INIT_L01":"1100",
                "INIT_L02":"1111","INIT_L03":"1100","INIT_L10":"0110","INIT_L11":"0110","INIT_L20":"1100"},
            "port_directions":{"IN4":"input","IN8":"input","CINY1":"input",
                "OUT1":"output","OUT2":"output","COUTY1":"output"},
            "connections":{"IN4":[4],"IN8":[8],"CINY1":[9],"OUT1":[12],"OUT2":[13],"COUTY1":[14]}
        });
        Cell::read(&mut c).unwrap()
    }

    #[test]
    fn lower_operand_drives_first_sum_and_carry_feeds_second() {
        let mut net = empty();
        net.decode("CPE_ADDF2", adder()).unwrap();
        let first = &net.cells["$ff_route_2"]["connections"];
        let second = &net.cells["$ff_route_5"]["connections"];
        assert_eq!(first["B"], net.cells["$ff_route_1"]["connections"]["O"]);
        assert_eq!(net.cells["$ff_route_1"]["connections"]["I1"], json!([8]));
        assert_eq!(net.cells["$ff_route_4"]["connections"]["I1"], json!([4]));
        assert_eq!(first["S"], json!([12]));
        assert_eq!(first["CO"], second["CI"]);
        assert_eq!(second["S"], json!([13]));
        assert_eq!(second["CO"], json!([14]));
        let mut broken = adder();
        broken.inputs.remove("IN8");
        assert!(empty().decode("CPE_ADDF2", broken).is_none());
        let mut unknown = adder();
        unknown.params.insert("unknown".into(), json!("1"));
        assert!(empty().decode("CPE_ADDF2", unknown).is_none());
    }

    /// Two inputs on the pins that the CCF asks for. Nothing reads the second.
    fn pads(a2: bool) -> (Value, super::super::ParsedConstraints) {
        let mut constraints = super::super::ParsedConstraints::default();
        constraints.pins.insert("d".into(), "IO_SB_A8".into());
        constraints.pins.insert("spare".into(), "IO_EB_A1".into());
        constraints.ccf_io.insert("spare".into(), [("PULLUP".to_string(), "true".to_string())].into());
        let mut cells = Object::new();
        for (name, site, bit, inner) in [("d", "IO_SB_A8", 2, json!([4])), ("spare", "IO_EB_A1", 3, json!([]))] {
            for loc in locations(site, a2).unwrap() {
                cells.insert(format!("{name}{loc}"), json!({"type": "CPE_IBUF", "attributes": {"NEXTPNR_BEL": format!("{loc}/GPIO")},
                    "parameters": {}, "port_directions": {"I": "input", "Y": "output"}, "connections": {"I": [bit], "Y": inner}}));
                cells.insert(format!("{name}{loc}$iosel"), json!({"type": "IOSEL", "attributes": {"NEXTPNR_BEL": format!("{loc}/IOSEL")},
                    "parameters": {"INPUT_ENABLE": "1", "DELAY_IBF": "0000000000000001", "PULLUP": "1"},
                    "port_directions": {"GPIO_IN": "input", "IN1": "output"},
                    "connections": {"GPIO_IN": inner, "IN1": if name == "d" { json!([5]) } else { json!([]) }}}));
            }
        }
        let ports = json!({"d": {"direction": "input", "bits": [2]}, "spare": {"direction": "input", "bits": [3]}});
        (json!({"ports": ports, "cells": cells}), constraints)
    }

    #[test]
    fn unused_inputs_keep_their_pads_and_settings() {
        for a2 in [false, true] {
            let (top, constraints) = pads(a2);
            let check = |top: &Value| check_io(top, &constraints, a2);
            assert_eq!(check(&top), Some(vec!["spare".to_string()]));
            for (_, cell) in top["cells"].as_object().unwrap() {
                let mut cell = cell.clone();
                let ty = cell["type"].as_str().unwrap().to_string();
                assert!(empty().decode(&ty, Cell::read(&mut cell).unwrap()).is_some(), "{cell}");
            }
            let spare = top["cells"].as_object().unwrap().keys().find(|k| k.starts_with("spare") && k.ends_with("$iosel")).unwrap();
            // Another place, setting or net is still a difference.
            for (path, value) in [
                (format!("/cells/{spare}/parameters/PULLUP"), json!("0")),
                (format!("/cells/{spare}/attributes/NEXTPNR_BEL"), json!("X1Y1/IOSEL")),
                (format!("/cells/{spare}/connections/GPIO_IN"), json!([9])),
                (format!("/cells/{}/connections/I", spare.trim_end_matches("$iosel")), json!([2])),
            ] {
                let mut wrong = top.clone();
                *wrong.pointer_mut(&path).unwrap() = value;
                assert_eq!(check(&wrong), None, "{path}");
            }
            let mut cell = top["cells"][spare].clone();
            cell["connections"]["IN1"] = json!([9]);
            assert!(empty().decode("IOSEL", Cell::read(&mut cell).unwrap()).is_none(), "logic reads a pad without a net");
        }
        let names = |n: usize| (0..n).map(|i| format!("s[{i}]")).collect::<Vec<_>>();
        assert_eq!(unused_note(&[]), None);
        assert_eq!(unused_note(&names(1)).unwrap(),
            "Nothing in the design reads input s[0]. The pin keeps its place and settings from the CCF.");
        assert!(unused_note(&names(10)).unwrap().contains("inputs s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7] and 2 more. The pins keep their"));
    }

    #[test]
    fn unused_lut_inputs_must_be_observationally_irrelevant() {
        for init in 0..16 {
            let a = empty().lut(init, None, Some(json!(2))).is_some();
            let b = empty().lut(init, Some(json!(2)), None).is_some();
            assert_eq!(a, matches!(init, 0 | 3 | 12 | 15));
            assert_eq!(b, matches!(init, 0 | 5 | 10 | 15));
            assert_eq!(
                empty().lut(init, None, None).is_some(),
                matches!(init, 0 | 15)
            );
        }
    }
}
