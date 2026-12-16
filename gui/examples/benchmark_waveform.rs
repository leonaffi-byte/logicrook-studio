// SPDX-License-Identifier: MPL-2.0
//! Synthetic trace for comparing parser and checksum throughput between builds.
use fpgaflow_studio::{chipdb::sha256_hex, waveform::parse_vcd_str};
use std::{fmt::Write, hint::black_box, time::Instant};

/// Measure steady-state layout and painting without a GPU or native window.
fn redraw_benchmark() {
    use eframe::egui;
    use fpgaflow_studio::{theme, waveform::WaveformViewer};
    for count in [32, 1_000, 10_000, 100_000] {
        let mut text = String::from("$timescale 1ns $end\n$scope module tb $end\n");
        for i in 0..count {
            writeln!(&mut text, "$var wire 1 w{i} pin_{i} $end").unwrap();
        }
        text.push_str("$upscope $end\n$enddefinitions $end\n#0\n");
        for i in 0..count {
            writeln!(&mut text, "0w{i}").unwrap();
        }
        text.push_str("#1000\n");
        let mut viewer = WaveformViewer::default();
        viewer.data = Some(parse_vcd_str(&text, None).unwrap());
        viewer.visible_indices = (0..count).collect();
        viewer.show_browser = false;
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut samples = Vec::new();
        for frame in 0..36 {
            viewer.cursor_t1 = 25 * frame;
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(
                    egui::Pos2::ZERO,
                    egui::vec2(1440.0, 900.0),
                )),
                ..Default::default()
            };
            let start = Instant::now();
            let output = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| viewer.ui(ui));
            });
            if frame >= 5 {
                samples.push(start.elapsed());
                assert!(output.shapes.iter().any(|shape| matches!(
                    &shape.shape, egui::Shape::Text(t) if t.galley.text() == "pin_0"
                )));
                assert!(output.shapes.len() < 1000);
            }
        }
        samples.sort_unstable();
        println!("{count} signals, median redraw {:?}", samples[15]);
    }
}

fn main() {
    if std::env::args().any(|s| s == "--redraw") {
        return redraw_benchmark();
    }
    let mut text = String::from(
        "$timescale 1ns $end\n$scope module test $end\n$var wire 1 ! clk $end\n\
         $var wire 32 A data $end\n$var wire 8 B addr $end\n$upscope $end\n$enddefinitions $end\n",
    );
    for n in 0..250_000u32 {
        writeln!(
            &mut text,
            "#{} {}! b{:b} A b{:b} B",
            n,
            n & 1,
            n.wrapping_mul(1664525),
            n % 256
        )
        .unwrap();
    }
    let mut checksums = [0; 5];
    let mut parses = [0; 5];
    for i in 0..5 {
        let start = Instant::now();
        let digest = sha256_hex(black_box(text.as_bytes()));
        checksums[i] = start.elapsed().as_micros();
        assert_eq!(
            digest,
            "2b737c523ba3f9ec7078296a74798716a713f2a9e6a3c60fb68c69cc3bba8cdb"
        );
        let start = Instant::now();
        let trace = parse_vcd_str(black_box(&text), None).unwrap();
        parses[i] = start.elapsed().as_micros();
        assert_eq!(trace.waves.iter().map(|w| w.len()).sum::<usize>(), 750_000);
    }
    checksums.sort_unstable();
    parses.sort_unstable();
    println!(
        "{} bytes, 750000 changes, median of 5 runs, SHA-256 {:.2} ms, parse {:.2} ms",
        text.len(),
        checksums[2] as f64 / 1000.0,
        parses[2] as f64 / 1000.0
    );
}
