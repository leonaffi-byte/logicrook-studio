// SPDX-License-Identifier: MPL-2.0
//! Attaches the capture core to an elaborated copy of a design. The user's sources are not edited.

use super::settings::Settings;
use super::signals::Design;
use std::collections::BTreeMap;
use std::fmt::Write;

/// The files `insert_script` reads next to the design.
pub const WRAPPER_FILE: &str = "ff_scope_top.v";
pub const CORE_FILE: &str = "ff_live_scope.v";
pub const CORE_SOURCE: &str = include_str!("../../../lib/debug/ff_live_scope.v");

/// Vendor models are needed for port directions, but must not reach the exported design.
const DROP_MODELS: &str = "delete =A:blackbox=1 =A:whitebox=1";

fn read_models(flow: &str) -> Result<&'static str, String> {
    match flow {
        "ice40" => Ok("read_verilog -lib +/ice40/cells_sim.v"),
        "ecp5" => Ok("read_verilog -lib +/lattice/cells_sim_ecp5.v +/lattice/cells_bb_ecp5.v"),
        _ => Err("The live analyzer supports iCE40 and ECP5 in this version.".into()),
    }
}

pub fn check_family(flow: &str) -> Result<(), String> {
    read_models(flow).map(|_| ())
}

/// `change` can edit the design while it still has its hierarchy.
fn elaborate(read_cmd: &str, top_opt: &str, flow: &str, change: &str) -> Result<String, String> {
    // The synthesis flows reject latches in the same way.
    Ok(format!("{read_cmd}; {}; {top_opt}; proc -latches error; {change}flatten", read_models(flow)?))
}

pub fn elaborate_script(read_cmd: &str, top_opt: &str, flow: &str, json: &str) -> Result<String, String> {
    Ok(format!("{}; {DROP_MODELS}; write_json {json}", elaborate(read_cmd, top_opt, flow, "")?))
}

/// User ports whose pins the analyzer uses instead.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Taken {
    pub inputs: Vec<String>,
    pub outputs: Vec<String>,
}

/// The serial line of the analyzer.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Serial {
    /// Ports of its own, on pins that the design may have used.
    Own(Taken),
    /// The line of a system. Each side waits until the other has finished a frame.
    Joined,
}

const LINK_PORTS: [&str; 2] = ["uart_rx", "uart_tx"];

/// Shares the line of a system that runs on the capture clock and has the chosen pins. Otherwise
/// the analyzer needs pins of its own.
pub fn serial(design: &Design, port_pins: &BTreeMap<String, String>, s: &Settings) -> Result<Serial, String> {
    let uart = s.pins()?;
    let on = |port: &str, pin: &str| port_pins.get(port).is_some_and(|p| p.eq_ignore_ascii_case(pin));
    if can_join(design, s) && on("uart_rx", &uart.rx) && on("uart_tx", &uart.tx) {
        return Ok(Serial::Joined);
    }
    taken_ports(design, port_pins, s).map(Serial::Own)
}

/// Whether the design has the serial link of a system, on the capture clock.
pub fn can_join(design: &Design, s: &Settings) -> bool {
    let net = |name: &str| design.find(name).ok().and_then(|signal| signal.nets[0]);
    design.has_link && net("ff_link.clk").is_some() && net("ff_link.clk") == net(&s.clock)
        && LINK_PORTS.iter().all(|name| design.ports.iter().any(|p| p.name == *name && p.msb == p.lsb))
}

/// `port_pins` is the constraint file: port or port bit, then pin.
fn taken_ports(design: &Design, port_pins: &BTreeMap<String, String>, s: &Settings) -> Result<Taken, String> {
    let uart = s.pins()?;
    let mut taken = Taken::default();
    let mut users = Vec::new();
    for (name, pin) in port_pins {
        let Some(pin) = [&uart.tx, &uart.rx].into_iter().find(|p| p.eq_ignore_ascii_case(pin)) else { continue };
        let base = name.split('[').next().unwrap_or(name);
        let Some(port) = design.ports.iter().find(|p| p.name == *name || p.name == base) else { continue };
        let refuse = |why: &str| Err(format!("The analyzer needs pin {pin}, but {name} uses it{why}. Choose other UART pins."));
        if port.msb != port.lsb {
            return refuse(" and is part of a bus");
        }
        if port.name == s.clock {
            return refuse(" and is the capture clock");
        }
        let list = match port.direction.as_str() {
            "input" => &mut taken.inputs,
            "output" => &mut taken.outputs,
            _ => return refuse(" in both directions"),
        };
        list.push(port.name.clone());
        users.push(format!("{name} on pin {pin}"));
    }
    if !s.take_uart && !users.is_empty() {
        return Err(format!(
            "The analyzer needs pins that the design uses: {}. \
             Let the analyzer take over the design's UART (take_uart), or choose other UART pins.",
            users.join(", ")
        ));
    }
    Ok(taken)
}

/// Checks the clock and every probe. Returns warnings about probes from another clock domain.
pub fn check_probes(design: &Design, s: &Settings) -> Result<Vec<String>, String> {
    let clock = design.find(&s.clock).map_err(|e| format!("Capture clock: {e}"))?;
    if clock.width != 1 {
        return Err(format!("The capture clock must be one bit. {} has {}.", s.clock, clock.width));
    }
    let Some(clock_net) = clock.nets[0] else {
        return Err(format!("The capture clock {} is constant.", s.clock));
    };
    let mut warnings = Vec::new();
    for p in &s.probes {
        let signal = design.find(&p.name)?;
        let (high, low) = signal.raw_slice(p.msb, p.lsb)?;
        let other = signal.nets[low as usize..=high as usize].iter().flatten()
            .filter_map(|n| design.clock_of.get(n))
            .find(|c| **c != clock_net);
        if let Some(other) = other {
            let other = design.net_names.get(other).map_or("another clock", String::as_str);
            warnings.push(format!(
                "{} changes on {other}, not on the capture clock {}. Its captured values can be wrong.",
                p.name, s.clock
            ));
        }
    }
    Ok(warnings)
}

/// The new top module. It keeps the user's module name and ports, so constraints still apply.
pub fn wrapper(design: &Design, s: &Settings, serial: &Serial, clks_per_bit: u32) -> Result<String, String> {
    if !(8..=65_535).contains(&clks_per_bit) {
        return Err(format!("Unsupported UART divider {clks_per_bit}."));
    }
    let map = s.map(&design.top);
    let (mut ports, mut pins) = (String::new(), String::new());
    let joined = *serial == Serial::Joined;
    let none = Taken::default();
    let taken = if let Serial::Own(taken) = serial { taken } else { &none };
    for p in &design.ports {
        if taken.inputs.contains(&p.name) {
            // An idle UART line is high.
            let _ = writeln!(pins, "        .\\{} (1'b1),", p.name);
        } else if taken.outputs.contains(&p.name) {
            let _ = writeln!(pins, "        .\\{} (),", p.name);
        } else {
            let range = if p.msb == 0 && p.lsb == 0 { String::new() } else { format!("[{}:{}] ", p.msb, p.lsb) };
            let _ = writeln!(ports, "    {} wire {range}\\{} ,", p.direction, p.name);
            if joined && p.name == "uart_tx" {
                let _ = writeln!(pins, "        .\\uart_tx (ff_scope_system_tx),");
            } else {
                let _ = writeln!(pins, "        .\\{0} (\\{0} ),", p.name);
            }
        }
    }
    let (rx, line) = if joined {
        // The last port has a comma too many.
        ports.truncate(ports.trim_end().len() - 1);
        pins += "        .ff_scope_hold(ff_scope_busy),\n        .ff_scope_busy(ff_scope_hold),\n";
        ("\\uart_rx ", "    wire ff_scope_tx, ff_scope_system_tx, ff_scope_hold, ff_scope_busy;\n    \
            assign \\uart_tx  = ff_scope_system_tx & ff_scope_tx;\n")
    } else {
        ports += "    output wire ff_scope_tx,\n    input wire ff_scope_rx";
        ("ff_scope_rx", "    wire ff_scope_hold = 1'b0;\n    wire ff_scope_busy;\n")
    };
    Ok(format!(
        "// Generated by LogicRook Studio. The design with the live analyzer attached.\n\
module \\{top} (
{ports}
);
{line}    wire ff_scope_clk;
    wire [{high}:0] ff_scope_probe;
    ff_scope_user ff_scope_dut (
{pins}        .ff_scope_clk(ff_scope_clk),
        .ff_scope_probe(ff_scope_probe)
    );
    ff_live_scope #(
        .WIDTH({width}),
        .DEPTH_LOG2({depth}),
        .CLKS_PER_BIT({clks_per_bit}),
        .PERIOD_PS(32'd{period}),
        .MAP_HASH(64'h{hash:016x})
    ) ff_scope_core (
        .clk(ff_scope_clk),
        .rx({rx}),
        .probes(ff_scope_probe),
        .tx(ff_scope_tx),
        .hold(ff_scope_hold),
        .busy(ff_scope_busy)
    );
endmodule
",
        top = design.top,
        high = map.width() - 1,
        width = map.width(),
        depth = map.depth.ilog2(),
        period = map.period_ps,
        hash = u64::from_le_bytes(map.hash()),
    ))
}

pub enum Target<'a> {
    Rtlil(&'a str),
    Verilog(&'a str),
}

/// Elaborates the design again, brings out the clock and the probes, and puts `WRAPPER_FILE`
/// and `CORE_FILE` around it.
pub fn insert_script(read_cmd: &str, top_opt: &str, flow: &str, design: &Design, s: &Settings, serial: &Serial, out: Target) -> Result<String, String> {
    let (inside, busy) = match serial {
        Serial::Own(_) => (String::new(), ""),
        // Flattening replaces the constant input of the link by its value, so it is connected first.
        Serial::Joined => (format!("cd {}; add -input ff_scope_hold 1; connect -port ff_link hold ff_scope_hold; cd ..; ", design.top),
            "add -output ff_scope_busy 1; connect -set ff_scope_busy \\ff_link.busy; "),
    };
    let elaborated = elaborate(read_cmd, top_opt, flow, &inside)?;
    check_probes(design, s)?;
    // The first probe occupies the lowest bits, and a concatenation starts with the highest.
    let mut slices = Vec::new();
    for p in s.probes.iter().rev() {
        let signal = design.find(&p.name)?;
        let (high, low) = signal.raw_slice(p.msb, p.lsb)?;
        slices.push(if high - low + 1 == signal.width {
            format!("\\{}", p.name)
        } else {
            format!("\\{}[{high}:{low}]", p.name)
        });
    }
    let write = match out {
        Target::Rtlil(path) => format!("write_rtlil {path}"),
        Target::Verilog(path) => format!("write_verilog -noattr {path}"),
    };
    Ok(format!(
        "{elaborated}; rename -top ff_scope_user; cd ff_scope_user; \
         add -output ff_scope_clk 1; add -output ff_scope_probe {width}; \
         connect -set ff_scope_clk \\{clock}; connect -set ff_scope_probe {probes}; {busy}cd ..; \
         setattr -mod -unset top ff_scope_user; read_verilog {WRAPPER_FILE} {CORE_FILE}; \
         hierarchy -check -top {top}; proc; {DROP_MODELS}; {write}",
        width = s.width(),
        clock = s.clock,
        probes = slices.join(","),
        top = design.top,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::{new_run_dir, NativeToolchain};
    use crate::scope::settings::{Probe, UartPins};
    use crate::scope::signals::{parse_design, tests::sample};
    use serde_json::json;
    use std::{fs, path::{Path, PathBuf}, process::Command};

    fn probe(name: &str, msb: i64, lsb: i64) -> Probe {
        Probe { name: name.into(), msb, lsb, trigger: "x".repeat(msb.abs_diff(lsb) as usize + 1) }
    }

    fn settings(clock: &str, probes: Vec<Probe>) -> Settings {
        Settings {
            version: 1,
            board: None,
            pins: Some(UartPins { tx: "B12".into(), rx: "B10".into(), io: "LVCMOS33".into() }),
            clock: clock.into(),
            clock_hz: 12_000_000,
            depth: 256,
            pre: 0,
            take_uart: false,
            probes,
        }
    }

    fn pins(list: &[(&str, &str)]) -> BTreeMap<String, String> {
        list.iter().map(|(a, b)| (a.to_string(), b.to_string())).collect()
    }

    fn design() -> Design {
        parse_design(&sample(), false).unwrap()
    }

    #[test]
    fn uart_conflict() {
        let d = design();
        let mut s = settings("clk", vec![probe("led", 3, 0)]);
        assert_eq!(taken_ports(&d, &pins(&[("clk", "J3"), ("uart_tx", "A1")]), &s).unwrap(), Taken::default());
        let used = pins(&[("uart_tx", "b12"), ("uart_rx", "B10")]);
        let err = taken_ports(&d, &used, &s).unwrap_err();
        assert!(err.contains("uart_tx") && err.contains("B12"), "{err}");
        s.take_uart = true;
        let taken = taken_ports(&d, &used, &s).unwrap();
        assert_eq!(taken.outputs, ["uart_tx"]);
        assert_eq!(taken.inputs, ["uart_rx"]);
        for (port, why) in [("led[2]", "led[2]"), ("sda", "sda"), ("clk", "clk")] {
            for take in [false, true] {
                s.take_uart = take;
                let err = taken_ports(&d, &pins(&[(port, "B12")]), &s).unwrap_err();
                assert!(err.contains(why), "{err}");
            }
        }
    }

    #[test]
    fn probes_are_checked() {
        let d = design();
        let check = |clock: &str, probes| check_probes(&d, &settings(clock, probes));
        assert!(check("clk", vec![probe("hi", 7, 4), probe("core.mem_valid", 0, 0)]).unwrap().is_empty());
        // Another name of the same clock is the same clock.
        assert!(check("core.clk", vec![probe("hi", 7, 4)]).unwrap().is_empty());
        assert!(check("clk", vec![probe("core.mem_vald", 0, 0)]).unwrap_err().contains("core.mem_valid"));
        assert!(check("clk", vec![probe("hi", 12, 9)]).unwrap_err().contains("11 to 4"));
        assert!(check("clock", vec![probe("hi", 7, 4)]).unwrap_err().contains("clock"));
        assert!(check("led", vec![probe("hi", 7, 4)]).unwrap_err().contains("one bit"));
        assert!(check("core.mem_ready", vec![probe("hi", 7, 4)]).unwrap_err().contains("constant"));
    }

    #[test]
    fn other_clock_warns() {
        let warnings = check_probes(&design(), &settings("clk", vec![probe("other", 0, 0), probe("hi", 7, 4)])).unwrap();
        assert_eq!(warnings.len(), 1);
        assert!(warnings[0].contains("other") && warnings[0].contains("clk2") && warnings[0].contains("clk."), "{warnings:?}");
    }

    #[test]
    fn scripts_refuse_other_families() {
        let expected = "The live analyzer supports iCE40 and ECP5 in this version.";
        for flow in ["gowin", "machxo2", "nexus", "artix7", ""] {
            assert_eq!(elaborate_script("read_verilog a.v", "hierarchy -auto-top", flow, "o.json").unwrap_err(), expected);
            let s = settings("clk", vec![probe("hi", 7, 4)]);
            assert_eq!(insert_script("r", "h", flow, &design(), &s, &Serial::Joined, Target::Rtlil("o.il")).unwrap_err(), expected);
        }
    }

    /// A design with the serial link of a system.
    fn system_design() -> Design {
        let mut v = sample();
        let top = &mut v["modules"]["demo"];
        top["cells"]["ff_link"] = json!({"type": "$scopeinfo", "attributes": {"module": "$paramod\\ff_system_link\\MEMORY_KB=8"}});
        top["netnames"]["ff_link.clk"] = top["netnames"]["clk"].clone();
        for (i, name) in ["ff_link.hold", "ff_link.busy"].into_iter().enumerate() {
            top["netnames"][name] = json!({"bits": [900 + i], "attributes": {}});
        }
        parse_design(&v, false).unwrap()
    }

    #[test]
    fn joined_wrapper() {
        let d = system_design();
        let used = pins(&[("uart_tx", "B12"), ("uart_rx", "B10")]);
        let s = settings("clk", vec![probe("hi", 7, 4)]);
        let joined = serial(&d, &used, &s).unwrap();
        assert_eq!(joined, Serial::Joined);
        assert_eq!(serial(&d, &used, &settings("core.clk", vec![])).unwrap(), Serial::Joined);
        let text = wrapper(&d, &s, &joined, 104).unwrap();
        let header = &text[..text.find(");").unwrap()];
        assert!(!header.contains("ff_scope") && header.contains("output wire \\uart_tx ") && header.contains("input wire \\uart_rx "), "{text}");
        assert!(text.contains("assign \\uart_tx  = ff_scope_system_tx & ff_scope_tx;") && text.contains(".rx(\\uart_rx )"), "{text}");
        let script = insert_script("r", "h", "ice40", &d, &s, &joined, Target::Rtlil("o.il")).unwrap();
        assert!(script.contains("connect -port ff_link hold"), "{script}");

        // Another clock, other pins, or no link: today's rules.
        let refused = |d: &Design, used: &BTreeMap<String, String>, s: &Settings| serial(d, used, s).unwrap_err();
        assert!(refused(&d, &used, &settings("clk2", vec![])).contains("take_uart"));
        assert!(refused(&design(), &used, &s).contains("take_uart"));
        assert!(refused(&d, &pins(&[("uart_tx", "B10"), ("uart_rx", "B12")]), &s).contains("take_uart"));
        assert_eq!(serial(&d, &pins(&[("uart_tx", "A1"), ("uart_rx", "A2")]), &s).unwrap(), Serial::Own(Taken::default()));
        let mut take = s.clone();
        take.take_uart = true;
        assert_eq!(serial(&d, &used, &take).unwrap(), Serial::Joined);
    }

    #[test]
    fn wrapper_removes_taken_ports() {
        let s = settings("clk", vec![probe("hi", 7, 4)]);
        let taken = Serial::Own(Taken { inputs: vec!["uart_rx".into()], outputs: vec!["uart_tx".into()] });
        let text = wrapper(&design(), &s, &taken, 104).unwrap();
        let header = &text[..text.find(");").unwrap()];
        assert!(!header.contains("uart_"), "{text}");
        assert!(header.contains("inout wire \\sda ") && header.contains("output wire [3:0] \\led "), "{text}");
        assert!(text.contains(".\\uart_rx (1'b1)") && text.contains(".\\uart_tx ()"), "{text}");
        assert!(wrapper(&design(), &s, &taken, 7).is_err());
    }

    // ---- With the real tools

    struct Bench {
        tc: NativeToolchain,
        dir: PathBuf,
    }

    impl Bench {
        fn new() -> Self {
            let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
            Self { tc: NativeToolchain::detect(root).unwrap(), dir: new_run_dir("scope_insert").unwrap() }
        }

        fn write(&self, name: &str, text: &str) {
            fs::write(self.dir.join(name), text).unwrap();
        }

        fn run(&self, mut cmd: Command) -> String {
            let out = cmd.current_dir(&self.dir).output().unwrap();
            let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
            assert!(out.status.success(), "{text}");
            text
        }

        fn yosys(&self, script: &str) -> String {
            let mut cmd = self.tc.cmd(self.tc.synth.as_ref().unwrap());
            cmd.args(["-q", "-p", script]);
            self.run(cmd)
        }

        fn insert(&self, read: &str, top: &str, vhdl: bool, s: &Settings, out: Target) -> Design {
            let top = format!("hierarchy -top {top}");
            self.yosys(&elaborate_script(read, &top, "ice40", "signals.json").unwrap());
            let json = serde_json::from_slice(&fs::read(self.dir.join("signals.json")).unwrap()).unwrap();
            let design = parse_design(&json, vhdl).unwrap();
            check_probes(&design, s).unwrap();
            self.write(WRAPPER_FILE, &wrapper(&design, s, &Serial::Own(Taken::default()), s.clks_per_bit().unwrap()).unwrap());
            self.write(CORE_FILE, CORE_SOURCE);
            self.yosys(&insert_script(read, &top, "ice40", &design, s, &Serial::Own(Taken::default()), out).unwrap());
            design
        }

        fn simulate(&self, files: &[&str]) {
            let mut cmd = self.tc.cmd(self.tc.iverilog.as_ref().unwrap());
            cmd.args(["-g2012", "-s", "tb", "-o", "t.vvp"]).args(files);
            self.run(cmd);
            let mut cmd = self.tc.cmd(self.tc.vvp.as_ref().unwrap());
            cmd.args(["-n", "t.vvp"]);
            let text = self.run(cmd);
            assert!(text.contains("PASS"), "{text}");
        }
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn processor_is_unchanged() {
        let b = Bench::new();
        let board = crate::workspace::BOARD_PRESETS.iter().find(|b| b.id == "ice40hx8k").unwrap();
        for name in ["lab", "original"] {
            for (file, text) in crate::workspace::processor_project(board, name).unwrap() {
                if file.ends_with(".v") {
                    b.write(&file, &text);
                }
            }
        }
        let s = settings("core.clk", vec![probe("core.cpu_state", 6, 0), probe("core.mem_valid", 0, 0)]);
        b.insert("read_verilog boot_image.v picorv32.v lab.v", "lab", false, &s, Target::Verilog("debug.v"));
        b.write("tb.v", r#"
module tb;
    reg clk=0;
    always #5 clk=~clk;
    wire [7:0] led_a, led_b;
    wire tx_a, tx_b, scope_tx;
    original a(.clk(clk),.led(led_a),.uart_tx(tx_a));
    lab b(.clk(clk),.led(led_b),.uart_tx(tx_b),.ff_scope_tx(scope_tx),.ff_scope_rx(1'b1));
    integer i, changes=0;
    reg [7:0] last=0;
    initial begin
        for (i=0;i<20000;i=i+1) begin
            @(negedge clk);
            if ({led_a,tx_a}!==({led_b,tx_b})) $fatal(1,"user outputs differ in cycle %0d",i);
            if (a.resetn && i>30 && b.ff_scope_probe!=={a.core.mem_valid,a.core.cpu_state[6:0]})
                $fatal(1,"probes differ in cycle %0d",i);
            if (b.ff_scope_probe!==last) changes=changes+1;
            last=b.ff_scope_probe;
        end
        if (changes<100) $fatal(1,"the probes never move");
        $display("PASS");
        $finish;
    end
endmodule
"#);
        b.simulate(&["tb.v", "debug.v", "original.v", "boot_image.v", "picorv32.v"]);
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn probe_bits_match_the_source() {
        let b = Bench::new();
        let source = r#"
module leaf(input c, input d, output reg q=0);
    wire dead = d ^ q;
    always @(posedge c) q<=d;
endmodule
module NAME(input clk, input d, output [1:0] q, output flag);
    reg [11:4] hi=0;
    reg [0:7] up=0;
    always @(posedge clk) begin hi<=hi+8'd29; up<=up+8'd3; end
    assign flag=&{hi,up};
    genvar i;
    generate for (i=0;i<2;i=i+1) begin: lane
        leaf u(.c(clk),.d(d^hi[4+i]),.q(q[i]));
    end endgenerate
endmodule
"#;
        b.write("bits.v", &source.replace("NAME", "bits"));
        b.write("original.v", &source.replace("NAME", "original"));
        let s = settings("clk", vec![
            probe("hi", 7, 4), probe("up", 0, 3), probe("lane[1].u.dead", 0, 0), probe("hi", 11, 11),
            probe("up", 7, 7), probe("hi", 10, 9),
        ]);
        b.insert("read_verilog bits.v", "bits", false, &s, Target::Verilog("debug.v"));
        b.write("tb.v", r#"
module tb;
    reg clk=0, d=0;
    always #5 clk=~clk;
    always @(negedge clk) d<=$random;
    wire [1:0] q_a, q_b;
    wire flag_a, flag_b;
    original a(.clk(clk),.d(d),.q(q_a),.flag(flag_a));
    bits b(.clk(clk),.d(d),.q(q_b),.flag(flag_b),.ff_scope_tx(),.ff_scope_rx(1'b1));
    initial begin
        repeat(1000) begin
            @(posedge clk); #2;
            if ({q_a,flag_a}!=={q_b,flag_b}) $fatal(1,"outputs differ");
            if (b.ff_scope_probe!=={a.hi[10:9],a.up[7],a.hi[11],a.lane[1].u.dead,a.up[0:3],a.hi[7:4]}) $fatal(1,"probes differ");
        end
        $display("PASS");
        $finish;
    end
endmodule
"#);
        b.simulate(&["tb.v", "debug.v", "original.v"]);
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn vhdl_signals_keep_their_names() {
        let b = Bench::new();
        b.write("count.vhd", "library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n\
            entity count is port (clk : in std_logic; q : out std_logic); end entity;\n\
            architecture rtl of count is\n signal cnt : unsigned(7 downto 0) := (others => '0');\nbegin\n\
            process (clk) begin if rising_edge(clk) then cnt <= cnt + 1; end if; end process;\n\
            q <= cnt(7);\nend architecture;\n");
        let mut cmd = b.tc.cmd(b.tc.ghdl.as_ref().unwrap());
        cmd.args(["--synth", "--std=08", "--out=verilog", "count.vhd", "-e", "count"]).current_dir(&b.dir);
        let out = cmd.output().unwrap();
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        fs::write(b.dir.join("count.v"), out.stdout).unwrap();
        let s = settings("clk", vec![probe("cnt", 7, 0)]);
        let design = b.insert("read_verilog count.v", "count", true, &s, Target::Verilog("debug.v"));
        assert_eq!(design.signals.iter().map(|s| s.name.as_str()).collect::<Vec<_>>(), ["clk", "cnt", "q"]);
        assert_eq!(design.find("cnt").unwrap().clock.as_deref(), Some("clk"));
        b.write("tb.v", r#"
module tb;
    reg clk=0;
    always #5 clk=~clk;
    wire q;
    reg [7:0] expected=0;
    always @(posedge clk) expected<=expected+1'b1;
    count b(.clk(clk),.q(q),.ff_scope_tx(),.ff_scope_rx(1'b1));
    initial begin
        repeat(600) begin
            @(negedge clk);
            if (b.ff_scope_probe!==expected || q!==expected[7]) $fatal(1,"counter differs");
        end
        $display("PASS");
        $finish;
    end
endmodule
"#);
        b.simulate(&["tb.v", "debug.v"]);
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn pll_clock_survives_export() {
        let b = Bench::new();
        b.write("pll.v", r#"
module pll(input clk, output [3:0] led, inout pad);
    wire pclk;
    SB_PLL40_CORE #(.FEEDBACK_PATH("SIMPLE"),.DIVR(0),.DIVF(63),.DIVQ(5),.FILTER_RANGE(1))
        core(.REFERENCECLK(clk),.PLLOUTCORE(pclk),.RESETB(1'b1),.BYPASS(1'b0));
    reg [7:0] n=0;
    always @(posedge pclk) n<=n+1'b1;
    assign led=n[7:4];
    assign pad=n[7] ? 1'b0 : 1'bz;
endmodule
"#);
        let mut s = settings("pclk", vec![probe("n", 7, 0)]);
        s.clock_hz = 24_000_000;
        let design = b.insert("read_verilog pll.v", "pll", false, &s, Target::Rtlil("debug.il"));
        assert_eq!(design.find("n").unwrap().clock.as_deref(), Some("pclk"));
        b.yosys("read_rtlil debug.il; hierarchy -top pll; synth_ice40 -device hx -top pll -run :coarse; \
                 synth_ice40 -device hx -top pll -run coarse: -abc9 -dff; write_json synth.json");
        let json: serde_json::Value = serde_json::from_slice(&fs::read(b.dir.join("synth.json")).unwrap()).unwrap();
        let top = &json["modules"]["pll"];
        let count = |t: &str| top["cells"].as_object().unwrap().values().filter(|c| c["type"] == t).count();
        assert_eq!(count("SB_PLL40_CORE"), 1);
        assert!(count("SB_RAM40_4K") >= 1);
        let ports: Vec<_> = top["ports"].as_object().unwrap().keys().cloned().collect();
        assert_eq!(ports.len(), 5, "{ports:?}");
    }
}
