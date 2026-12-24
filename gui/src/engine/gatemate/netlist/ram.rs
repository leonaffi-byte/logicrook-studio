// SPDX-License-Identifier: MPL-2.0
//! Inverse of nextpnr pack_bram.cc for synchronous A-write/B-read RAM.
//! Accept one half in either position, or a full-width block. Do not
//! guess the identity of two independently packed memories.
use serde_json::{json, Value};

pub(super) fn decode(name: &str, raw: &Value) -> Option<(String, Value)> {
    let mut params = raw["parameters"].as_object()?.clone();
    let split = match params.remove("RAM_cfg_sram_mode")?.as_str()? {
        "01" => true,
        "00" => false,
        _ => return None,
    };
    let half = usize::from(split && params.contains_key("RAM_cfg_input_config_a1"));
    let n = if split { 20 } else { 40 };
    let key = if split {
        name.strip_suffix("$full")?
    } else {
        name
    };
    let (width, code) = match params
        .get(&format!("RAM_cfg_input_config_a{half}"))?
        .as_str()?
    {
        "011" => (5, "011"),
        "100" => (10, "100"),
        "101" => (20, "101"),
        "110" if !split => (40, "110"),
        _ => return None,
    };
    let mut expected = json!({"RAM_MODE":"TDP","A_WR_MODE":"WRITE_THROUGH","B_WR_MODE":"WRITE_THROUGH",
        "A_CLK_INV":"0","B_CLK_INV":"0","A_RD_WIDTH":"0".repeat(32),"B_WR_WIDTH":"0".repeat(32),
        "A_WR_WIDTH":format!("{width:032b}"),"B_RD_WIDTH":format!("{width:032b}")});
    if !split {
        for (k, v) in expected.as_object()? {
            if params.remove(k)?.ne(v) {
                return None;
            }
        }
    }
    for (k, v) in [
        ("ecc_enable", "00"),
        ("cascade_enable", "00"),
        ("sram_delay", "000101"),
        ("forward_a_addr", "00000000"),
        ("forward_b_addr", "00000000"),
    ] {
        if params.remove(&format!("RAM_cfg_{k}"))? != v {
            return None;
        }
    }
    for port in ["a", "b"] {
        let id = format!("{port}{half}");
        for (k, v) in [
            (format!("forward_{id}_clk"), "00100011"),
            (format!("forward_{id}_en"), "00010011"),
            (
                format!("forward_{id}_we"),
                if port == "a" { "00000000" } else { "00000011" },
            ),
            (
                format!("input_config_{id}"),
                if port == "a" { code } else { "000" },
            ),
            (
                format!("output_config_{id}"),
                if port == "b" { code } else { "000" },
            ),
            (format!("{id}_writemode"), "1"),
            (format!("{id}_set_outputreg"), "0"),
            (format!("inversion_{id}"), "000"),
        ] {
            if params.remove(&format!("RAM_cfg_{k}"))? != v {
                return None;
            }
        }
        if !split
            && (params.remove(&format!("RAM_cfg_forward_{port}1_clk"))? != "00100011"
                || params.remove(&format!("RAM_cfg_{port}1_set_outputreg"))? != "0")
        {
            return None;
        }
    }
    // Each packed row alternates 40 high-half bits with 40 low-half
    // bits. The higher numbered INIT holds the most significant 160.
    for i in 0..if split { 64 } else { 128 } {
        let mut word = String::new();
        for j in (0..if split { 2 } else { 1 }).rev() {
            let row = params.remove(&format!("INIT_{:02X}", if split { 2 * i + j } else { i }))?;
            let bits = row.as_str()?;
            if bits.len() != 320 || !bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
                return None;
            }
            if split {
                for k in (0..320).step_by(80) {
                    let pos = k + 40 * (1 - half);
                    word.push_str(&bits[pos..pos + 40]);
                    let unused = k + 40 * half;
                    if bits[unused..unused + 40].contains('1') {
                        return None;
                    }
                }
            } else {
                word.push_str(bits);
            }
        }
        expected[format!("INIT_{i:02X}")] = json!(word);
    }
    if !params.is_empty() {
        return None;
    }
    let mut wires = raw["connections"].as_object()?.clone();
    let mut dirs = json!({});
    let mut pins = json!({});
    for (src, dst, len) in [
        (format!("ADDRA{half}"), "A_ADDR", 16),
        (format!("ADDRB{half}"), "B_ADDR", 16),
        ("CLOCK1".into(), "A_CLK", 1),
        ("GLWEA".into(), "A_WE", 1),
        ("WEA".into(), "A_BM", n),
        ("WEB".into(), "B_BM", n),
        ("DIA".into(), "A_DI", n),
        ("DIB".into(), "B_DI", n),
        ("DOA".into(), "A_DO", n),
        ("DOB".into(), "B_DO", n),
    ] {
        let dir = if dst.ends_with("_DO") {
            "output"
        } else {
            "input"
        };
        let value = wires.remove(&src)?;
        let bits = value.as_array()?;
        if raw["port_directions"][&src] != dir
            || bits.len() != len
            || !bits.iter().all(Value::is_u64)
        {
            return None;
        }
        pins[dst] = value;
        dirs[dst] = json!(dir);
    }
    if wires
        .values()
        .any(|v| !v.as_array().is_some_and(Vec::is_empty))
    {
        return None;
    }
    pins["B_CLK"] = pins["A_CLK"].clone();
    for k in ["A_EN", "B_EN", "B_CLK", "B_WE"] {
        dirs[k] = json!("input");
    }
    pins["A_EN"] = json!(["1"]);
    pins["B_EN"] = json!(["1"]);
    pins["B_WE"] = json!(["0"]);
    Some((
        key.into(),
        json!({"type":if split {"CC_BRAM_20K"} else {"CC_BRAM_40K"},
        "parameters":expected,"connections":pins,"port_directions":dirs,"hide_name":0,"attributes":{}}),
    ))
}

// The bundled cells_sim declares the same memory as zero-initialized and
// initialized via INIT parameters. Yosys rejects nonzero contents. Emit a
// word array for the strictly checked subset instead of a 40960-bit mux.
pub(super) fn models() -> String {
    let mut text = String::new();
    for n in [20, 40] {
        let rows = n * 1024 / 320;
        text+=&format!("module CC_BRAM_{n}K #(parameter RAM_MODE=0, A_WR_MODE=0, B_WR_MODE=0, A_CLK_INV=0, B_CLK_INV=0, A_RD_WIDTH=0, B_WR_WIDTH=0, A_WR_WIDTH=10, B_RD_WIDTH=10");
        for i in 0..rows {
            text += &format!(", parameter [319:0] INIT_{i:02X}=0");
        }
        let contents = (0..rows)
            .rev()
            .map(|i| format!("INIT_{i:02X}"))
            .collect::<Vec<_>>()
            .join(",");
        let addr = if n == 20 { "{a[15:7],a[5:0]}" } else { "a" };
        text += &format!(
            r#")(
input A_CLK,B_CLK,A_WE,B_WE,A_EN,B_EN, input [15:0] A_ADDR,B_ADDR,
input [{n}-1:0] A_DI,B_DI,A_BM,B_BM, output [{n}-1:0] A_DO,B_DO);
localparam W=A_WR_WIDTH, DEPTH={n}*1024/W;
localparam [{n}*1024-1:0] contents={{{contents}}};
function integer address(input [15:0] a);
    address = {addr} >> $clog2(W);
endfunction
reg [W-1:0] mem [0:DEPTH-1];
reg [W-1:0] qa=0,qb=0;
integer i;
initial for(i=0;i<DEPTH;i=i+1) mem[i]=contents[i*W +: W];
wire [W-1:0] mask=A_BM[W-1:0];
wire [W-1:0] merged=(mem[address(A_ADDR)] & ~mask) | (A_DI[W-1:0] & mask);
always @(posedge A_CLK) if(A_EN) begin
    if(A_WE) mem[address(A_ADDR)] <= merged;
    qa <= A_WE ? merged : mem[address(A_ADDR)];
end
always @(posedge B_CLK) if(B_EN) qb <= mem[address(B_ADDR)];
assign A_DO=qa;
assign B_DO=qb;
endmodule
"#
        );
    }
    text
}
