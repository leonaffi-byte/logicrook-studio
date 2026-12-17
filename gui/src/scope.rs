// SPDX-License-Identifier: MPL-2.0
//! FFS1 is one framed, little-endian, 256-sample capture over UART.
use crate::workspace::{generate_project_files, BoardPreset, ProjectLang, ProjectTemplate};
use std::fmt::Write;

pub mod client;
pub mod instrument;
pub mod protocol;
pub mod settings;
pub mod signals;

pub const FRAME_LEN: usize = 267;

pub fn to_vcd(frame: &[u8]) -> Result<String, String> {
    if frame.len() != FRAME_LEN || !frame.starts_with(b"FFS1") {
        return Err("Expected a single 267-byte FFS1 capture.".into());
    }
    if frame.iter().fold(0, |a, x| a ^ x) != 0 {
        return Err("Capture checksum mismatch.".into());
    }
    let period = u32::from_le_bytes(frame[6..10].try_into().unwrap()) as u64;
    if period == 0 || frame[5] > 1 {
        return Err("Unsupported period or status in capture.".into());
    }
    let mut out=String::from("$timescale 1ps $end\n$scope module scope $end\n$var wire 8 d probes [7:0] $end\n$var wire 1 t trigger $end\n$var wire 1 o overrun $end\n");
    for bit in 0..8 {
        writeln!(out, "$var wire 1 p{bit} probe_{bit} $end").unwrap();
    }
    out += "$upscope $end\n$enddefinitions $end\n";
    for (i, byte) in frame[10..266].iter().enumerate() {
        writeln!(
            out,
            "#{}\nb{byte:08b} d\n{}t",
            i as u64 * period,
            u8::from(i == frame[4] as usize)
        )
        .unwrap();
        if i == 0 {
            writeln!(out, "{}o", frame[5]).unwrap();
        }
        for bit in 0..8 {
            writeln!(out, "{}p{bit}", (byte >> bit) & 1).unwrap();
        }
    }
    writeln!(out, "#{}\n0t", 256 * period).unwrap();
    Ok(out)
}

pub fn project(board: &BoardPreset, top_name: &str) -> Result<Vec<(String, String)>, String> {
    if top_name.eq_ignore_ascii_case("ff_scope") {
        return Err(
            "Choose a project name other than ff_scope, which names the capture module.".into(),
        );
    }
    if board.uart_tx.is_none() {
        return Err("Select a board with a mapped UART TX.".into());
    }
    let target = board.target();
    let mut files = generate_project_files(
        top_name,
        &target,
        ProjectTemplate::UartHello,
        ProjectLang::Verilog,
    );
    let n = target.led_count();
    let div = (board.clk_mhz * 1e6 / 115200.).round() as u32;
    let period = (1e6 / board.clk_mhz).round() as u32;
    let (negative, pair, buffer) = if board.clk_n.is_some() {
        (
            ", clk_n",
            ".clk_n(~clk),",
            "wire sample_clk;\n    IBUFDS clock_input(.I(clk),.IB(clk_n),.O(sample_clk));",
        )
    } else {
        ("", "", "wire sample_clk=clk;")
    };
    let invert = if board.led_active_low { "~" } else { "" };
    let top = format!(
        r#"// Target: {name}. UART 115200 8N1. Edit the sample bus and trigger below.
module {top_name} #(parameter integer CLKS_PER_BIT={div})(
    input wire clk{negative}, output wire [{hi}:0] led, output wire uart_tx
);
    {buffer}
    reg [3:0] power_on=0;
    wire rst=~&power_on;
    reg [7:0] counter;
    reg arm;
    wire busy,overrun;
    always @(posedge sample_clk) begin
        if (rst) begin
            power_on <= power_on + 1'b1;
            counter <= 0;
            arm <= 1;
        end else begin
            counter <= counter + 1'b1;
            arm <= 0;
        end
    end
    wire [{hi}:0] activity=counter;
    assign led={invert}activity;
    ff_scope #(.PRE(64),.PERIOD_PS({period}),.CLKS_PER_BIT(CLKS_PER_BIT)) analyzer(
        .clk(sample_clk),.rst(rst),.arm(arm),
        .probes(counter),.trigger_mask(8'hff),.trigger_value(8'h50),
        .uart_tx(uart_tx),.busy(busy),.overrun(overrun)
    );
endmodule
"#,
        name = board.name,
        hi = n - 1
    );
    let bench = format!(
        r#"module tb_{top_name};
    reg clk=0;
    always #5 clk=~clk;
    wire tx;
    wire [{hi}:0] led;
    {top_name} #(.CLKS_PER_BIT(8)) dut(.clk(clk),{pair}.led(led),.uart_tx(tx));
    integer i,k;
    reg [7:0] data,check=0;
    initial begin
        for (i=0;i<267;i=i+1) begin
            @(negedge tx);
            repeat(4) @(posedge clk);
            if (tx !== 0) $fatal(1,"UART start");
            for (k=0;k<8;k=k+1) begin
                repeat(8) @(posedge clk);
                data[k]=tx;
            end
            repeat(8) @(posedge clk);
            if (tx !== 1) $fatal(1,"UART stop");
            if (i>=10 && i<266 && data !== ((i-10+16)&255)) $fatal(1,"Sample %d",i);
            check=check^data;
            $display("FFS:%02x",data);
        end
        if (check !== 0) $fatal(1,"Checksum failed");
        $display("PASS");
        $finish;
    end
    initial #300000 $fatal(1,"Timeout");
endmodule
"#,
        hi = n - 1
    );
    files.retain(|(name, _)| !name.ends_with(".v"));
    files.push((format!("{top_name}.v"), top));
    files.push((format!("tb_{top_name}.v"), bench));
    files.push((
        "ff_scope.v".into(),
        include_str!("../../lib/debug/ff_scope.v").into(),
    ));
    Ok(files)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn packet_validation_and_waveform() {
        let mut packet = [0u8; FRAME_LEN];
        packet[..4].copy_from_slice(b"FFS1");
        packet[4] = 64;
        packet[5] = 1;
        packet[6..10].copy_from_slice(&10000_u32.to_le_bytes());
        packet[74] = 0x50;
        packet[266] = packet[..266].iter().fold(0, |a, b| a ^ b);
        let vcd = to_vcd(&packet).unwrap();
        assert!(vcd.contains("#640000\nb01010000 d\n1t"));
        let trace = crate::waveform::parse_vcd_str(&vcd, None).unwrap();
        assert_eq!(trace.value_at(0, 640000), "01010000");
        assert_eq!(trace.value_at(1, 640000), "1");
        assert_eq!(trace.value_at(2, 0), "1");
        assert!(to_vcd(&packet[..266]).is_err());
        packet[12] ^= 1;
        assert!(to_vcd(&packet).is_err());
    }
}
