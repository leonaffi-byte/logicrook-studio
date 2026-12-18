// SPDX-License-Identifier: MPL-2.0
//! Verilog, testbench, C header and linker script of a system.

use super::config::*;
use crate::engine::NativeToolchain;
use crate::scope::settings::{hex, BAUD};
use crate::scope::signals::UserPort;
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fmt::Write, path::Path, sync::atomic::AtomicBool};

/// Holds the two hashes. Every build refreshes it, so it is not part of the source hash.
pub const ID_FILE: &str = "ff_system_id.v";
const CHECKSUM: &str = "Checksum: ";
const PORTS: &str = "Ports of the blocks: ";
/// The testbench looks for expected text in a window of this many bytes.
const WINDOW: usize = 256;
/// Clocks per serial bit in simulation. The real divider would be far too slow.
const SIMULATED_BIT: u32 = 8;

const CORE: &str = include_str!("../../../lib/system/ff_system_core.v");
const LINK: &str = include_str!("../../../lib/system/ff_system_link.v");
const CPU: &str = include_str!("../../../designs/rv32i_ecp5/picorv32.v");
const GPIO: &str = include_str!("../../../lib/system/ff_system_gpio.v");
const UART: &str = include_str!("../../../lib/system/ff_system_uart.v");
const SPI: &str = include_str!("../../../lib/system/ff_system_spi.v");
const I2C: &str = include_str!("../../../lib/system/ff_system_i2c.v");
const PWM: &str = include_str!("../../../lib/system/ff_system_pwm.v");
const START: &str = include_str!("../../../lib/system/firmware/start.S");
const RUNTIME_H: &str = include_str!("../../../lib/system/firmware/runtime.h");
const RUNTIME_C: &str = include_str!("../../../lib/system/firmware/runtime.c");
/// Library files that only some systems need.
pub(super) const OPTIONAL: [&str; 5] =
    ["ff_system_gpio.v", "ff_system_uart.v", "ff_system_spi.v", "ff_system_i2c.v", "ff_system_pwm.v"];

/// The bus, clock and reset ports that every block has: name, direction, width.
const BUS: &[(&str, &str, i64)] = &[
    ("clk", "input", 1), ("rst", "input", 1), ("wb_cyc", "input", 1), ("wb_stb", "input", 1), ("wb_we", "input", 1),
    ("wb_adr", "input", 12), ("wb_sel", "input", 4), ("wb_dat_w", "input", 32), ("wb_dat_r", "output", 32),
    ("wb_ack", "output", 1),
];

/// What a custom block adds to the bus ports.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct BlockPorts {
    pub pins: Vec<UserPort>,
    pub irq: bool,
}

/// The ports of each custom block, by its name in the system.
pub type Blocks = BTreeMap<String, BlockPorts>;

fn port(name: &str, direction: &str, width: u32) -> UserPort {
    UserPort { name: name.into(), direction: direction.into(), msb: width as i64 - 1, lsb: 0 }
}

pub(super) fn width(p: &UserPort) -> i64 {
    p.msb.abs_diff(p.lsb) as i64 + 1
}

/// Checks the ports of a custom block's module. `name` is the block's name in the system.
pub fn check_block(name: &str, ports: &[UserPort]) -> Result<BlockPorts, String> {
    for (wanted, direction, bits) in BUS {
        let Some(p) = ports.iter().find(|p| p.name == *wanted) else {
            return Err(format!("{name}: the module has no port {wanted}. It needs {direction} {wanted} with {bits} bits."));
        };
        if p.direction != *direction || p.msb != bits - 1 || p.lsb != 0 {
            return Err(format!("{name}: port {wanted} must be {direction} [{}:0], not {} [{}:{}].", bits - 1, p.direction, p.msb, p.lsb));
        }
    }
    let mut out = BlockPorts::default();
    for p in ports.iter().filter(|p| BUS.iter().all(|(name, ..)| p.name != *name)) {
        if p.name == "irq" {
            if p.direction != "output" || width(p) != 1 {
                return Err(format!("{name}: port irq must be a 1-bit output."));
            }
            out.irq = true;
        } else if p.name.starts_with("wb_") {
            return Err(format!("{name}: port {} is not part of the bus. Names that start with wb_ are reserved.", p.name));
        } else if !crate::engine::valid_identifier(&p.name) || p.name.contains('$') {
            return Err(format!("{name}: port {} needs a plain name.", p.name));
        } else {
            out.pins.push(p.clone());
        }
    }
    Ok(out)
}

/// Reads the ports of a block's module in the project folder.
pub fn read_block(
    tc: &NativeToolchain, project: &Path, name: &str, file: &str, module: &str, cancel: &AtomicBool,
) -> Result<BlockPorts, String> {
    let ports = crate::engine::module_ports(tc, project, file, module, cancel).map_err(|e| format!("{name}: {e}"))?;
    check_block(name, &ports)
}

impl Peripheral {
    /// The pins of this block, named as in its module.
    pub fn pins(&self, blocks: &Blocks) -> Result<Vec<UserPort>, String> {
        Ok(match &self.kind {
            Kind::Gpio { width } if self.board_leds.is_some() => vec![port("out", "output", *width)],
            Kind::Gpio { width } => vec![port("pins", "inout", *width)],
            Kind::Uart => vec![port("rx", "input", 1), port("tx", "output", 1)],
            Kind::Spi => vec![port("sck", "output", 1), port("mosi", "output", 1), port("miso", "input", 1), port("cs_n", "output", 1)],
            Kind::I2c => vec![port("scl", "inout", 1), port("sda", "inout", 1)],
            Kind::Pwm { channels, .. } => vec![port("pins", "output", *channels)],
            Kind::Custom { .. } => blocks.get(&self.name)
                .ok_or_else(|| format!("{}: the ports of its module are not known.", self.name))?.pins.clone(),
        })
    }

    /// The level of an input with nothing connected: high for serial lines, else low.
    fn idles_high(&self) -> bool {
        matches!(self.kind, Kind::Uart | Kind::Spi | Kind::I2c)
    }
}

/// A port of the generated top module that belongs to a block.
#[derive(Clone, Debug)]
pub struct Pin {
    /// The name of the block in the system.
    pub block: String,
    /// `<block>_<port>`, with the range of the block's port.
    pub port: UserPort,
    pub leds: bool,
    /// Level while nothing is connected, for simulation.
    pub idle: bool,
}

/// Names in the top module, its testbench and the virtual board that a pin would also have.
const PIN_NAMES_IN_USE: &[&str] = &["uart_rx", "uart_tx", "expect_text", "waiting_for", "gpio_in", "send_byte", "rx_byte"];

/// The pins of all blocks, in slot order.
pub fn pins(s: &System, blocks: &Blocks) -> Result<Vec<Pin>, String> {
    let leds = s.board()?.target().led_count() as i64;
    let mut out: Vec<Pin> = Vec::new();
    for p in s.by_slot() {
        let own = p.pins(blocks)?;
        if let Some(name) = &p.board_leds {
            let Some(found) = own.iter().find(|o| o.name == *name) else {
                return Err(format!("{}: the module has no port {name} for the board's LEDs.", p.name));
            };
            if found.direction != "output" || width(found) > leds {
                return Err(format!("{}: port {name} must be an output of at most {leds} bits to drive the board's LEDs.", p.name));
            }
        }
        for o in own {
            let name = format!("{}_{}", p.name, o.name);
            if let Some(other) = out.iter().find(|q| q.port.name == name) {
                return Err(format!("Two blocks need a pin named {}, the second is {}. Rename one.", other.port.name, p.name));
            }
            if PIN_NAMES_IN_USE.contains(&name.as_str()) || name.starts_with("wb_") || s.peripherals.iter().any(|q| q.name == name) {
                return Err(format!("The pin {name} of {} has the name of another part of the system. Rename one.", p.name));
            }
            out.push(Pin { block: p.name.clone(), leds: p.board_leds.as_ref() == Some(&o.name), idle: p.idles_high(), port: UserPort { name, ..o } });
        }
    }
    Ok(out)
}

/// All ports of the generated top module.
pub fn top_ports(pins: &[Pin]) -> Vec<UserPort> {
    [port("clk", "input", 1), port("uart_rx", "input", 1), port("uart_tx", "output", 1)].into_iter()
        .chain(pins.iter().map(|p| p.port.clone())).collect()
}

fn range(p: &UserPort) -> String {
    if p.msb == 0 && p.lsb == 0 { String::new() } else { format!("[{}:{}] ", p.msb, p.lsb) }
}

/// SHA-256 of a generated file without its checksum line. `lines` drops `\r`.
fn checksum(text: &str) -> String {
    let body = text.lines().filter(|l| !l.contains(CHECKSUM)).collect::<Vec<_>>().join("\n");
    hex(Sha256::digest(body)[..8].try_into().expect("SHA-256 is 32 bytes"))
}

/// Puts the notice and checksum in front of a generated file.
fn sealed(name: &str, note: &str, body: &str) -> String {
    let (open, close) = if name.ends_with(".ld") { ("/* ", " */") } else { ("// ", "") };
    let mut head = format!("{open}Generated by LogicRook Studio from {FILE}. Change that file, not this one.{close}\n");
    for line in note.lines() {
        let _ = writeln!(head, "{open}{line}{close}");
    }
    let rest = format!("\n{}\n", body.replace("\r\n", "\n").trim_end());
    let sum = checksum(&format!("{head}{rest}"));
    format!("{head}{open}{CHECKSUM}{sum}{close}\n{rest}")
}

/// Whether a file still carries the checksum it was generated with.
pub(super) fn is_sealed(text: &str) -> bool {
    let stored = text.lines().take(8).find_map(|l| l.split_once(CHECKSUM)).map(|(_, sum)| sum.trim_end_matches("*/").trim());
    stored.is_some_and(|sum| sum == checksum(text))
}

/// Whether a file came from Studio, also if it was changed since.
pub fn is_generated(text: &str) -> bool {
    text.lines().take(8).any(|l| l.contains(CHECKSUM))
}

/// The block ports named in the header of a generated top module.
pub(super) fn ports_in(top: &str) -> Vec<String> {
    top.lines().take(8).find_map(|l| l.split_once(PORTS))
        .map(|(_, names)| names.split_whitespace().map(str::to_string).collect()).unwrap_or_default()
}

/// The ISC licence text at the end of every library file.
fn licence() -> &'static str {
    &GPIO[GPIO.find("// SPDX-License-Identifier: ISC").expect("library licence")..]
}

/// Refuses a top module name that the generated files cannot use.
pub fn check_project_name(name: &str, s: &System) -> Result<(), String> {
    let low = name.to_ascii_lowercase();
    if !crate::engine::valid_identifier(name) || name.contains('$') || crate::engine::is_keyword(name)
        || low.starts_with("ff_") || low == "picorv32" || crate::engine::is_tb_name(name) {
        return Err(format!("A system cannot use \"{name}\" as its top module. Choose another name."));
    }
    for p in &s.peripherals {
        if let Kind::Custom { file, module, .. } = &p.kind {
            let lower = file.to_ascii_lowercase();
            if *module == name || lower == format!("{low}.v") || lower == format!("{low}.sv") {
                return Err(format!("{}: {module} in {file} clashes with the generated top module {name}. Rename one.", p.name));
            }
            if module.starts_with("ff_") || module == "picorv32" || lower.starts_with("ff_system") || lower == "picorv32.v" {
                return Err(format!("{}: {module} in {file} clashes with a library module. Rename it.", p.name));
            }
            if crate::engine::is_tb_name(file) {
                return Err(format!("{}: {file} has the name of a testbench, and builds leave testbenches out. Choose another name.", p.name));
            }
        }
    }
    Ok(())
}

/// Every generated file except `ff_system_id.v`, in a fixed order.
pub fn generate(project: &str, s: &System, blocks: &Blocks) -> Result<Vec<(String, String)>, String> {
    s.validate()?;
    check_project_name(project, s)?;
    let pins = pins(s, blocks)?;
    let names = pins.iter().map(|p| p.port.name.as_str()).collect::<Vec<_>>().join(" ");
    let mut files = vec![
        (format!("{project}.v"), format!("{PORTS}{names}"), top(project, s, blocks, &pins)?),
        (format!("tb_{project}.v"), String::new(), testbench(project, s, &pins)),
    ];
    let mut library = |name: &str, text: &str| files.push((name.into(), String::new(), text.into()));
    library("ff_system_core.v", CORE);
    library("ff_system_link.v", LINK);
    library("picorv32.v", CPU);
    for (i, text) in [GPIO, UART, SPI, I2C, PWM].into_iter().enumerate() {
        let used = s.peripherals.iter().any(|p| match p.kind {
            Kind::Gpio { .. } => i == 0,
            Kind::Uart => i == 1,
            Kind::Spi => i == 2,
            Kind::I2c => i == 3,
            Kind::Pwm { .. } => i == 4,
            Kind::Custom { .. } => false,
        });
        if used {
            library(OPTIONAL[i], text);
        }
    }
    Ok(files.into_iter().map(|(name, note, body)| { let text = sealed(&name, &note, &body); (name, text) })
        .chain(firmware_files(s)).collect())
}

/// The generated files that a program is compiled with.
pub fn firmware_files(s: &System) -> Vec<(String, String)> {
    let (header, script) = (header(s), linker_script(s));
    [("system.h", header.as_str()), ("link.ld", &script), ("start.S", START), ("runtime.h", RUNTIME_H), ("runtime.c", RUNTIME_C)]
        .map(|(name, text)| { let name = format!("firmware/{name}"); let text = sealed(&name, "", text); (name, text) }).into()
}

/// `ff_system_id.v` for these hardware sources.
pub fn id_file(s: &System, sources: [u8; 8]) -> String {
    let number = |bytes: [u8; 8]| format!("64'h{:016x}", u64::from_le_bytes(bytes));
    sealed(ID_FILE, "The loader compares these numbers with the project. Every build refreshes them.", &format!(
        "module ff_system_id(output wire [63:0] interface_hash, output wire [63:0] source_hash);\n    \
         assign interface_hash={};\n    assign source_hash={};\nendmodule\n\n{}",
        number(s.interface_hash()), number(sources), licence()))
}

pub fn clocks_per_bit(s: &System) -> u64 {
    (s.clock_hz + BAUD / 2) / BAUD
}

fn top(project: &str, s: &System, blocks: &Blocks, pins: &[Pin]) -> Result<String, String> {
    let ports = top_ports(pins).iter()
        .map(|p| format!("    {} wire {}{}", p.direction, range(p), p.name)).collect::<Vec<_>>().join(",\n");
    let mut v = format!(r#"module {project} #(
    parameter integer CLKS_PER_BIT={bit}
)(
{ports}
);
    // Block RAM is not ready right after configuration, so everything waits 1024 clocks.
    reg [9:0] ff_started=0;
    wire ff_rst=~&ff_started;
    always @(posedge clk) if (ff_rst) ff_started <= ff_started+1'b1;

    wire ff_stop, ff_write, ff_exited, ff_trapped, ff_faulted;
    wire [15:2] ff_address;
    wire [31:0] ff_write_data, ff_read_data, ff_cpu_address;
    wire [7:0] ff_exit_code, ff_text_out, ff_text_in;
    wire ff_text_out_valid, ff_text_out_ready, ff_text_in_valid;
    wire [63:0] ff_interface, ff_sources;
    ff_system_id ff_id(.interface_hash(ff_interface),.source_hash(ff_sources));
    ff_system_link #(.CLKS_PER_BIT(CLKS_PER_BIT),.MEMORY_KB({memory}),.CLOCK_HZ(32'd{clock})) ff_link(
        .clk(clk),.rst(ff_rst),.rx(uart_rx),.hold(1'b0),.tx(uart_tx),.busy(),
        .interface_hash(ff_interface),.source_hash(ff_sources),
        .stop(ff_stop),.mem_write(ff_write),.mem_addr(ff_address),.mem_wdata(ff_write_data),.mem_rdata(ff_read_data),
        .exited(ff_exited),.trapped(ff_trapped),.faulted(ff_faulted),.exit_code(ff_exit_code),.cpu_addr(ff_cpu_address),
        .text_out(ff_text_out),.text_out_valid(ff_text_out_valid),.text_out_ready(ff_text_out_ready),
        .text_in(ff_text_in),.text_in_valid(ff_text_in_valid));

    wire wb_rst, wb_cyc, wb_we;
    wire [15:1] wb_stb, wb_ack, irq;
    wire [11:0] wb_adr;
    wire [3:0] wb_sel;
    wire [31:0] wb_dat_w;
    wire [15*32-1:0] wb_dat_r;
    ff_system_core #(.MEMORY_KB({memory}),.CLOCK_HZ(32'd{clock}),.MUL_DIV({mul}),.FAST_SHIFT({shift}),
        .PROGRAM("firmware.hex")) ff_core(
        .clk(clk),.rst(ff_rst),.stop(ff_stop),
        .mem_write(ff_write),.mem_addr(ff_address),.mem_wdata(ff_write_data),.mem_rdata(ff_read_data),
        .exited(ff_exited),.trapped(ff_trapped),.faulted(ff_faulted),.exit_code(ff_exit_code),.cpu_addr(ff_cpu_address),
        .text_out(ff_text_out),.text_out_valid(ff_text_out_valid),.text_out_ready(ff_text_out_ready),
        .text_in(ff_text_in),.text_in_valid(ff_text_in_valid),
        .wb_rst(wb_rst),.wb_cyc(wb_cyc),.wb_stb(wb_stb),.wb_we(wb_we),.wb_adr(wb_adr),.wb_sel(wb_sel),
        .wb_dat_w(wb_dat_w),.wb_dat_r(wb_dat_r),.wb_ack(wb_ack),.irq(irq));
"#, bit = clocks_per_bit(s), memory = s.memory_kb, clock = s.clock_hz, mul = u8::from(s.cpu.mul_div),
        shift = u8::from(s.cpu.fast_shift));
    let lane = |slot: u8| (32 * slot as u32 - 1, 32 * (slot as u32 - 1));
    for p in s.by_slot() {
        let (slot, name, (high, low)) = (p.slot, &p.name, lane(p.slot));
        let (module, parameters) = match &p.kind {
            Kind::Gpio { width } => ("ff_system_gpio", format!(" #(.WIDTH({width}),.LEDS({}))", u8::from(p.board_leds.is_some()))),
            Kind::Uart => ("ff_system_uart", format!(" #(.DIVIDER(16'd{}))", clocks_per_bit(s))),
            Kind::Spi => ("ff_system_spi", String::new()),
            Kind::I2c => ("ff_system_i2c", format!(" #(.QUARTER(16'd{}))", s.clock_hz.div_ceil(400_000))),
            Kind::Pwm { channels, bits } => ("ff_system_pwm", format!(" #(.CHANNELS({channels}),.BITS({bits}))")),
            Kind::Custom { module, .. } => (module.as_str(), String::new()),
        };
        let mut connections = p.pins(blocks)?.iter().map(|o| format!(".{0}({name}_{0})", o.name)).collect::<Vec<_>>();
        if let Kind::Gpio { .. } = p.kind {
            connections.push(if p.board_leds.is_some() { ".pins()" } else { ".out()" }.into());
        }
        let irq = blocks.get(name).is_none_or(|b| b.irq);
        if irq {
            connections.insert(0, format!(".irq(irq[{slot}])"));
        }
        let connections = connections.iter().map(|c| format!(",{c}")).collect::<String>();
        let _ = write!(v, r#"
    // {label} at 0x{base:08x}
    {module}{parameters} {name}(
        .clk(clk),.rst(wb_rst),.wb_cyc(wb_cyc),.wb_stb(wb_stb[{slot}]),.wb_we(wb_we),.wb_adr(wb_adr),.wb_sel(wb_sel),
        .wb_dat_w(wb_dat_w),.wb_dat_r(wb_dat_r[{high}:{low}]),.wb_ack(wb_ack[{slot}]){connections});
"#, label = p.kind.label(), base = p.base());
        if !irq {
            let _ = writeln!(v, "    assign irq[{slot}]=1'b0;");
        }
    }
    v += "\n    // An access to an empty slot stops the program.\n";
    for slot in (1..SLOTS).filter(|slot| s.peripherals.iter().all(|p| p.slot != *slot)) {
        let (high, low) = lane(slot);
        let _ = writeln!(v, "    assign wb_ack[{slot}]=1'b0, irq[{slot}]=1'b0, wb_dat_r[{high}:{low}]=32'd0;");
    }
    let _ = write!(v, "endmodule\n\n{}", licence());
    Ok(v)
}

/// Text for a Verilog string that is only shown to people.
fn shown(text: &str) -> String {
    text.chars().map(|c| if c == ' ' || c.is_ascii_graphic() && !"\"\\%".contains(c) { c } else { '.' }).take(60).collect()
}

/// Verilog that declares the pins of the blocks and gives unused ones their idle level.
pub fn idle_wires(pins: &[Pin]) -> String {
    let mut wires = String::new();
    for Pin { port: p, idle, .. } in pins {
        let _ = writeln!(wires, "    wire {}{};", range(p), p.name);
        let (name, bits, high) = (&p.name, width(p), u8::from(*idle));
        match p.direction.as_str() {
            "input" => { let _ = writeln!(wires, "    assign {name}={{{bits}{{1'b{high}}}}};"); }
            "inout" => {
                let pull = if *idle { "pullup" } else { "pulldown" };
                for i in p.msb.min(p.lsb)..=p.msb.max(p.lsb) {
                    let bit = if range(p).is_empty() { String::new() } else { format!("[{i}]") };
                    let _ = writeln!(wires, "    {pull}({name}{bit});");
                }
            }
            _ => {}
        }
    }
    wires
}

/// The pins in the port list of an instance, after other ports.
pub fn connections(pins: &[Pin]) -> String {
    pins.iter().map(|p| format!(",.{0}({0})", p.port.name)).collect()
}

fn testbench(project: &str, s: &System, pins: &[Pin]) -> String {
    let (wires, connections) = (idle_wires(pins), connections(pins));
    let mut steps = String::new();
    for step in &s.test {
        match step {
            TestStep::Expect(text) => {
                let bytes = text.bytes().map(|b| format!("{b:02x}")).collect::<String>();
                let _ = writeln!(steps, "        expect_text({},{}'h{bytes},\"{}\");", text.len(), 8 * text.len(), shown(text));
            }
            TestStep::Send(text) => {
                for byte in text.bytes() {
                    let _ = writeln!(steps, "        send(8'h{byte:02x});");
                }
            }
        }
    }
    if s.test.is_empty() {
        let _ = write!(steps, "        // {FILE} has no test steps.\n        repeat (200000) @(posedge clk);\n        \
            $display(\"\\nPASS: the program ran for 200000 clocks without a fault\");\n");
    } else {
        steps += "        $display(\"\\nPASS: every expected text appeared\");\n";
    }
    format!(r#"`timescale 1ns/1ps
// Runs firmware.hex, prints its text and follows the test steps of {FILE}. Prints PASS or stops
// with $fatal. The serial line is much faster than on the board.
module tb_{project};
    localparam integer BIT={SIMULATED_BIT};
    parameter integer LIMIT=5000000;
    reg clk=0;
    always #{half:.3} clk=~clk;
    reg rx=1;
    wire tx;
{wires}    {project} #(.CLKS_PER_BIT(BIT)) dut(.clk(clk),.uart_rx(rx),.uart_tx(tx){connections});

    // The last {WINDOW} bytes of console text, the newest in the low end.
    reg [8*{WINDOW}-1:0] recent=0, waiting_for=0;
    reg [7:0] got;
    integer clocks=0, k;
    event text;
    always begin
        @(negedge tx);
        repeat (BIT/2) @(posedge clk);
        for (k=0;k<8;k=k+1) begin
            repeat (BIT) @(posedge clk);
            got[k]=tx;
        end
        repeat (BIT) @(posedge clk);
        if (tx!==1'b1) $fatal(1,"FAIL: the console sent a broken byte");
        $write("%c",got);
        recent={{recent[8*{WINDOW}-9:0],got}};
        -> text;
    end

    always @(posedge clk) begin
        clocks <= clocks+1;
        if (dut.ff_core.trapped===1'b1) $fatal(1,"\nFAIL: the program stopped with a trap near address %h",dut.ff_core.cpu_addr);
        if (dut.ff_core.faulted===1'b1) $fatal(1,"\nFAIL: the program stopped at an access to %h. Nothing answers there.",dut.ff_core.cpu_addr);
        if (dut.ff_core.exited===1'b1) begin
            if (dut.ff_core.exit_code!==8'd0) $fatal(1,"\nFAIL: the program ended with code %0d",dut.ff_core.exit_code);
            $display("\nPASS: the program ended with code 0");
            $finish;
        end
        if (clocks==LIMIT) $fatal(1,"\nFAIL: waited for \"%0s\" for %0d clocks",waiting_for,LIMIT);
    end

    // Waits until the text is anywhere in what came since the last expected text.
    task expect_text(input integer length, input [8*{WINDOW}-1:0] wanted, input [8*{WINDOW}-1:0] name);
        integer i;
        reg found;
        reg [8*{WINDOW}-1:0] mask;
        begin
            waiting_for=name;
            mask=~({{8*{WINDOW}{{1'b1}}}}<<(8*length));
            found=0;
            while (!found) begin
                for (i=0;i<={WINDOW}-length && !found;i=i+1) if (((recent>>(8*i)) & mask)===wanted) begin
                    found=1;
                    recent=recent & ~({{8*{WINDOW}{{1'b1}}}}<<(8*i));
                end
                if (!found) @(text);
            end
        end
    endtask

    task send(input [7:0] value);
        integer i;
        begin
            @(posedge clk) rx<=0;
            for (i=0;i<8;i=i+1) begin
                repeat (BIT) @(posedge clk);
                rx<=value[i];
            end
            repeat (BIT) @(posedge clk);
            rx<=1;
            repeat (2*BIT) @(posedge clk);
        end
    endtask

    initial begin
        $dumpfile("wave.vcd");
        $dumplimit(100000000);
        $dumpvars(2,dut);
{steps}        $finish;
    end
endmodule

{licence}"#, half = 500_000_000.0 / s.clock_hz as f64, licence = licence())
}

/// The registers of slot 0.
pub const SYSTEM_REGISTERS: &[(&str, u32, Access)] = &[
    ("clock_hz", 0x00, Access::Read), ("console", 0x04, Access::ReadWrite), ("time_lo", 0x08, Access::Read),
    ("time_hi", 0x0C, Access::Read), ("timer_at", 0x10, Access::ReadWrite), ("irq_enable", 0x14, Access::ReadWrite),
    ("irq_pending", 0x18, Access::Read), ("exit", 0x1C, Access::Write),
];

fn header(s: &System) -> String {
    let mut h = format!("#ifndef SYSTEM_H\n#define SYSTEM_H\n#include <stdint.h>\n#include \"runtime.h\"\n\n\
        #define CLOCK_HZ {}u\n#define MEMORY_BYTES {}u\n", s.clock_hz, s.memory_kb * 1024);
    let mut block = |name: &str, what: &str, slot: u8, registers: &[Register]| {
        let upper = name.to_ascii_uppercase();
        let base = SLOT_BASE + slot as u32 * SLOT_SIZE;
        let _ = write!(h, "\n// {name}: {what}\n#define {upper}_SLOT {slot}\n#define {upper}_BASE 0x{base:08x}u\n");
        for Register { name: register, offset, access } in registers {
            let (constant, note) = match access {
                Access::Read => ("const ", "read"),
                Access::Write => ("", "write"),
                Access::ReadWrite => ("", "read, write"),
            };
            let place = format!("{upper}_{}", register.to_ascii_uppercase());
            let _ = writeln!(h, "#define {place} (*({constant}volatile uint32_t *)0x{:08x}u) // {note}", base + offset);
            if *access != Access::Write {
                let _ = writeln!(h, "static inline uint32_t {name}_{register}_read(void) {{ return {place}; }}");
            }
            if *access != Access::Read {
                let _ = writeln!(h, "static inline void {name}_{register}_write(uint32_t value) {{ {place} = value; }}");
            }
        }
    };
    let own = SYSTEM_REGISTERS.iter()
        .map(|(name, offset, access)| Register { name: name.to_string(), offset: *offset, access: *access }).collect::<Vec<_>>();
    block("system", "console, time and interrupts", 0, &own);
    for p in s.by_slot() {
        block(&p.name, p.kind.label(), p.slot, &p.kind.registers());
    }
    let _ = write!(h, "\n#endif\n\n{}", licence());
    h
}

fn linker_script(s: &System) -> String {
    let licence = licence().lines().map(|l| format!("/* {} */\n", l.trim_start_matches('/').trim())).collect::<String>();
    format!(r#"ENTRY(_start)
SECTIONS {{
    . = 0;
    .text : {{ KEEP(*(.start)) *(.text .text.*) }}
    .rodata : {{ . = ALIGN(4); *(.rodata .rodata.* .srodata .srodata.*) }}
    .data : {{ . = ALIGN(4); *(.data .data.* .sdata .sdata.*) . = ALIGN(4); }}
    _bss_start = .;
    .bss (NOLOAD) : {{ *(.sbss .sbss.* .bss .bss.* COMMON) . = ALIGN(4); }}
    _bss_end = .;
    _stack_top = {};
    /DISCARD/ : {{ *(.riscv.attributes) *(.note .note.*) *(.comment) *(.eh_frame) }}
}}

{licence}"#, s.memory_kb * 1024)
}

/// A working block for the user to change: four registers, an interrupt and one output.
pub fn block_template(name: &str) -> String {
    format!(r#"// {name}: your hardware block. The processor sees four registers of 32 bits:
//   0x0 value     read and write. Its low 8 bits drive the output
//   0x4 limit     read and write. An interrupt is requested once count reaches it. 0 is off
//   0x8 count     read. Counts clocks while it runs
//   0xC control   read and write. Bit 0 lets count run, writing bit 1 restarts it
// Names and offsets for C come from the register table on the System page. Keep both the same.
module {name}(
    input wire clk,
    input wire rst,
    // The bus. Every block needs these ports, with these names and widths.
    input wire wb_cyc,
    input wire wb_stb,
    input wire wb_we,
    input wire [11:0] wb_adr,
    input wire [3:0] wb_sel,
    input wire [31:0] wb_dat_w,
    output reg [31:0] wb_dat_r,
    output reg wb_ack,
    // Optional: an interrupt request, high until its cause is gone.
    output reg irq,
    // Your own ports become pins of the FPGA, named <block>_<port>.
    output wire [7:0] out
);
    reg [31:0] value=0, limit, count;
    reg run;

    // True for one clock per access. Answer within 256 clocks, or the program stops.
    wire access=wb_cyc && wb_stb && !wb_ack;
    integer i;
    always @(posedge clk) begin
        wb_ack <= access && !rst;
        case (wb_adr[11:2])
            0: wb_dat_r <= value;
            1: wb_dat_r <= limit;
            2: wb_dat_r <= count;
            3: wb_dat_r <= {{31'd0,run}};
            // ADD READS HERE
            default: wb_dat_r <= 32'd0;
        endcase

        if (rst) begin
            value <= 0;
            limit <= 0;
            count <= 0;
            run <= 0;
            irq <= 0;
        end else begin
            // ADD YOUR LOGIC HERE
            if (run) count <= count+1'b1;
            irq <= limit!=0 && count>=limit;

            // wb_sel has one bit per byte, so that C can also write single bytes.
            if (access && wb_we) for (i=0;i<4;i=i+1) if (wb_sel[i]) case (wb_adr[11:2])
                0: value[8*i +: 8] <= wb_dat_w[8*i +: 8];
                1: limit[8*i +: 8] <= wb_dat_w[8*i +: 8];
                3: if (i==0) begin
                    run <= wb_dat_w[0];
                    if (wb_dat_w[1]) count <= 0;
                end
                // ADD WRITES HERE
                default: ;
            endcase
        end
    end
    assign out=value[7:0];
endmodule
"#)
}

/// The registers of `block_template`.
pub fn template_registers() -> Vec<Register> {
    use Access::*;
    [("value", ReadWrite), ("limit", ReadWrite), ("count", Read), ("control", ReadWrite)].into_iter().zip((0..).step_by(4))
        .map(|((name, access), offset)| Register { name: name.into(), offset, access }).collect()
}
