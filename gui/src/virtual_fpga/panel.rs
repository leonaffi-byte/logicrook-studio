// SPDX-License-Identifier: MPL-2.0
//! Electrical pin values go to the DUT. The UI shows pressed and illuminated states.
use super::{workspace::BoardPreset, DEMO};

#[derive(Clone)]
pub(super) struct Panel {
    pub board: Option<BoardPreset>,
    pub leds: Vec<&'static str>,
    pub switches: Vec<&'static str>,
    pub buttons: Vec<&'static str>,
    pub labels: Vec<&'static str>,
    pub segments: Vec<&'static str>,
    pub anodes: Vec<&'static str>,
    pub rgb: &'static str,
}

fn pins(s: &'static str) -> Vec<&'static str> {
    s.split(',').filter(|p| *p != "-").collect()
}

pub(super) fn low_mask(pins: &[&str]) -> u16 {
    pins.iter().enumerate().fold(0, |mask, (bit, pin)| {
        mask | (u16::from(pin.starts_with('!')) << bit)
    })
}

impl Panel {
    pub fn new(board: Option<BoardPreset>) -> Self {
        let mut p = Self {
            board,
            leds: Vec::new(),
            switches: Vec::new(),
            buttons: Vec::new(),
            labels: Vec::new(),
            segments: Vec::new(),
            anodes: Vec::new(),
            rgb: "",
        };
        let Some(b) = board else {
            p.leds = vec![""; 8];
            p.switches = vec![""; 8];
            p.buttons = vec![""; 2];
            return p;
        };
        p.leds = pins(b.leds);
        for line in include_str!("../../../lib/virtual_io.tsv").lines().skip(1) {
            let mut fields = line.split('\t');
            if fields.next().unwrap().split(',').any(|id| id == b.id) {
                p.switches = pins(fields.next().unwrap());
                p.buttons = pins(fields.next().unwrap());
                p.labels = pins(fields.next().unwrap());
                p.segments = pins(fields.next().unwrap());
                p.anodes = pins(fields.next().unwrap());
                p.rgb = fields.next().unwrap();
                break;
            }
        }
        p
    }
    pub fn name(&self) -> &'static str {
        self.board.map_or("Generic FPGA", |b| b.name)
    }
    pub fn id(&self) -> &'static str {
        self.board.map_or("generic", |b| b.id)
    }
    pub fn low(&self) -> bool {
        self.board.is_some_and(|b| b.led_active_low)
    }
    pub fn mhz(&self) -> f64 {
        self.board.map_or(100., |b| b.clk_mhz)
    }

    // A single list defines the starter, port hints and simulator adapter.
    pub fn ports(&self) -> Vec<(&'static str, usize, bool)> {
        let mut ports = vec![("clk", 1, false)];
        if self.board.is_none() {
            ports.push(("rst", 1, false));
        }
        for (name, pins, out) in [
            ("sw", &self.switches, false),
            ("btn", &self.buttons, false),
            ("led", &self.leds, true),
            ("seg", &self.segments, true),
            ("an", &self.anodes, true),
        ] {
            if !pins.is_empty() {
                ports.push((name, pins.len(), out));
            }
        }
        ports
    }

    pub fn demo(&self) -> String {
        let Some(b) = self.board else {
            return DEMO.into();
        };
        let port_list = self
            .ports()
            .iter()
            .map(|(name, n, output)| {
                let dir = if *output { "output" } else { "input" };
                let range = if *name == "clk" {
                    String::new()
                } else {
                    format!("[{}:0] ", n - 1)
                };
                format!("    {dir} wire {range}{name}")
            })
            .collect::<Vec<_>>()
            .join(",\n");
        let width = self.leds.len();
        let hi = width - 1;
        let mut code = format!("// {}   {} MHz   clk on {}\n// One count per clock for interactive playback.\nmodule virtual_top(\n{port_list}\n);\n    reg [{hi}:0] count = 0;\n", b.name, b.clk_mhz, b.clk_pin);
        if b.flow == "simulation" {
            code.insert_str(0, &format!("// Simulation only. {}\n", b.summary));
        }
        let n = self.buttons.len();
        if n != 0 {
            code += &format!(
                "    wire [{}:0] pressed = btn ^ {n}'h{:x};\n",
                n - 1,
                low_mask(&self.buttons)
            );
        }
        code += "    always @(posedge clk) begin\n";
        if n != 0 {
            code += "        if (pressed[0]) count <= 0;\n        else ";
        } else {
            code += "        ";
        }
        if n > 1 {
            code += "if (!pressed[1]) ";
        }
        code += "count <= count + 1'b1;\n    end\n";
        let n = self.switches.len();
        let mut data = "count".to_owned();
        if n != 0 {
            code += &format!(
                "    wire [{}:0] toggles = sw ^ {n}'h{:x};\n",
                n - 1,
                low_mask(&self.switches)
            );
            data += " ^ toggles";
            if n > width {
                data += &format!("[{hi}:0]");
            }
        }
        code += &format!(
            "    wire [{hi}:0] value = {data};\n    assign led = {}value;\n",
            if self.low() { "~" } else { "" }
        );
        if !self.anodes.is_empty() {
            code += &format!("    // Active-low anodes and segments. Show the low hex digit.\n    assign an = {}'b{}0;\n", self.anodes.len(), "1".repeat(self.anodes.len()-1));
            code += "    reg [6:0] glyph;\n    always @* begin\n        case (value[3:0])\n";
            for (i, glyph) in [
                0x40, 0x79, 0x24, 0x30, 0x19, 0x12, 0x02, 0x78, 0x00, 0x10, 0x08, 0x03, 0x46, 0x21,
                0x06, 0x0e,
            ]
            .iter()
            .enumerate()
            {
                code += &format!("            4'h{i:x}: glyph = 7'h{glyph:02x};\n");
            }
            code += "            default: glyph = 7'h7f;\n        endcase\n    end\n    assign seg = glyph;\n";
        }
        code + "endmodule\n"
    }

    #[cfg(test)]
    pub fn bench(&self, starter: bool) -> String {
        self.instrument(starter.then_some("demo"), false, false)
    }

    pub fn instrument(&self, top: Option<&str>, uart: bool, record: bool) -> String {
        let starter = top.is_some();
        let (dut, reset) = if let Some(name) = top {
            let negative = if self.board.is_some_and(|b| b.clk_n.is_some()) {
                ".clk_n(~clk),"
            } else {
                ""
            };
            (format!("{name} dut(.clk(clk),{negative}.led(led));"), "")
        } else {
            let connections = self
                .ports()
                .iter()
                .map(|(name, n, _)| {
                    if *name == "btn" || *name == "sw" {
                        format!(".{name}({name}[{}:0])", n - 1)
                    } else {
                        format!(".{name}({name})")
                    }
                })
                .collect::<Vec<_>>()
                .join(",");
            (
                format!("virtual_top dut({connections});"),
                if self.board.is_none() {
                    "cycle; rst=0;"
                } else {
                    ""
                },
            )
        };
        self.render(
            &dut,
            reset,
            !starter,
            starter && uart,
            record,
            starter && self.board.is_some_and(|b| b.clk_n.is_some()),
        )
    }

    pub fn render(
        &self,
        dut: &str,
        reset: &str,
        scan: bool,
        uart: bool,
        record: bool,
        differential: bool,
    ) -> String {
        let width = self.leds.len();
        let half = 500.0 / self.mhz();
        let trace = if record {
            r#"$dumpfile("capture.vcd"); $dumplimit(16777216); $dumpvars(0,dut);"#
        } else {
            ""
        };
        let flush = if record { "$dumpflush;" } else { "" };
        // The generated 8N1 example supplies its clocks per bit as a parameter.
        // Sample the center of each data bit, then verify the stop bit.
        let monitor = if uart {
            r#"
    initial forever begin
        @(negedge dut.uart_tx);
        repeat (dut.CLKS_PER_BIT / 2) @(posedge clk);
        if (dut.uart_tx === 1'b0) begin
            repeat (8) begin
                repeat (dut.CLKS_PER_BIT) @(posedge clk);
                rx_byte = {dut.uart_tx,rx_byte[7:1]};
            end
            repeat (dut.CLKS_PER_BIT) @(posedge clk);
            if (dut.uart_tx === 1'b1) $display("UART:%02x",rx_byte);
            else $display("UART:3f");
        end
    end"#
        } else {
            ""
        };
        let input_model = if differential {
            include_str!("../engine/artix7/ibufds.v")
        } else {
            ""
        };
        let digits = self.anodes.len();
        let display = if digits == 0 || !scan {
            String::new()
        } else {
            format!("wire [6:0] seg;\n    wire [{}:0] an;\n    integer i;\n    always @(negedge clk) begin\n        for (i=0; i<{digits}; i=i+1)\n            if (!an[i]) display[7*i +: 7] = ~seg;\n    end", digits-1)
        };
        // Report the last scan of each digit within the current clock batch.
        format!(
            r#"`timescale 1ns/1ps
module fpgaflow_panel;
    reg clk = 0, rst = 1;
    reg [7:0] gpio_in = 0;
    integer send_byte = -1;
    reg [15:0] sw = 0, btn = 0;
    wire [{hi}:0] led;
    wire [{hi}:0] lit = {invert}led;
    wire [15:0] lights = lit;
    reg [55:0] display = 0;
    {display}
    {dut}
    reg [7:0] rx_byte;
    {monitor}
    integer steps;
    task cycle;
        begin #{half:.6} clk=1; #{half:.6} clk=0; end
    endtask
    initial begin
        {trace}
        {reset}
        #0.001;
        while ($fscanf(32'h80000000, "%d %d %d %d %d",steps,sw,btn,gpio_in,send_byte)==5) begin
            if (steps>0) display=0;
            repeat (steps) begin
                cycle;
                send_byte <= -1;
            end
            #0.001;
            $display("FPGAFlow:%016b%056b", lights, display);
            {flush}
            $fflush();
        end
        $finish;
    end
endmodule
{input_model}
"#,
            hi = width - 1,
            invert = if self.low() { "~" } else { "" }
        )
    }
}
