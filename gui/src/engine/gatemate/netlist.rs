// SPDX-License-Identifier: MPL-2.0
//! Translate the selected GateMate logic and routing cells to CC primitives
//! for Yosys. The bitstream path retains the unmodified nextpnr output.
//! See himbaechel/uarch/gatemate/{pack_cpe,gatemate,bitstream}.cc.
//! Consume every configuration field and every connected pin. Other modes
//! must remain unverified rather than inheriting a convenient default.
use serde_json::{json, Map, Value};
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
        // The C and P paths use opposite OUT1/OUT2 selections. X and Y1
        // also have opposite polarities. Both paths can share one input.
        let mut sources = Object::new();
        for group in ["P", "C"] {
            let mut select = None;
            for axis in ["X", "Y1"] {
                let Some(dst) = c.output(&format!("{group}OUT{axis}")) else {
                    continue;
                };
                let source = if c.number(&format!("C_{group}{axis}_I"), 1)? == 0 {
                    format!("{group}IN{axis}")
                } else {
                    if select.is_none() {
                        select = Some(c.number(&format!("C_SEL_{group}"), 1)?);
                    }
                    let sel = c.number(&format!("C_SEL{axis}"), 1)? == 1;
                    match select? {
                        0 => {
                            if sel ^ (group == "C") ^ (axis == "Y1") {
                                "OUT1".to_string()
                            } else {
                                "OUT2".to_string()
                            }
                        }
                        1 if group == "P" && axis == "Y1" && sel => "PINX".to_string(),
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
                let init = match c.number("FF_INIT", 2)? {
                    2 => "0",
                    3 => "1",
                    _ => return None,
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
            "CPE_RAMO" => {
                c.param("C_RAM_O", "1")?;
                self.pass(&mut c, "I", "RAM_O")?;
            }
            "CPE_IBUF" => self.pass(&mut c, "I", "Y")?,
            "CPE_OBUF" => self.pass(&mut c, "A", "O")?,
            "CLKIN" => {
                c.param("REF0", "000")?;
                c.param("REF0_INV", "0")?;
                self.pass(&mut c, "CLK0", "CLK_REF0")?;
            }
            "GLBOUT" => {
                c.param("GLB0_CFG", "000")?;
                c.param("GLB0_EN", "1")?;
                self.pass(&mut c, "CLK_REF_OUT0", "GLB0")?;
            }
            "IOSEL" if c.params.contains_key("INPUT_ENABLE") => {
                c.param("DELAY_IBF", "0000000000000001")?;
                c.param("INPUT_ENABLE", "1")?;
                c.param("SCHMITT_TRIGGER", "1")?;
                self.pass(&mut c, "GPIO_IN", "IN1")?;
            }
            "IOSEL" => {
                c.param("DELAY_OBF", "0000000000000001")?;
                for key in ["OUT_SIGNAL", "OE_ENABLE", "SLEW"] {
                    c.param(key, "1")?;
                }
                self.pass(&mut c, "OUT1", "GPIO_OUT")?;
            }
            _ => return None,
        }
        c.consumed().then_some(())
    }
}
pub(in crate::engine) fn prepare(raw: &[u8], dir: &Path) -> Result<String, String> {
    let mut data: Value = serde_json::from_slice(raw).map_err(|e| e.to_string())?;
    let top = &mut data["modules"]["top"];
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
        Cell::read(raw_cell)
            .and_then(|c| logic.decode(&ty, c))
            .ok_or_else(|| {
                format!("Unsupported GateMate cell configuration or wiring for {name} ({ty})")
            })?;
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
