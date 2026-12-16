# Portable IP library

**The exported HDL uses the [ISC license](../../lib/ip/LICENSE).** You can use the 100 cores and the three pipelined variants in commercial hardware. Keep the copyright and permission notice when copying the code. LogicRook Studio and its generator implementation use [MPL 2.0](../../LICENSE).

Open **IP catalog** in Studio or run the CLI. See [how to configure and use a core](../../docs/guide/design.md#add-a-core-or-a-memory-image).

    fpgaflow ip
    fpgaflow ip timing
    fpgaflow ip --export signed_product my-multiplier
    fpgaflow ip --export-all library

Each of the 100 names below exports a distinct Verilog module. The first eight use Studio's parameter editor. The others are source templates. Configure clocks, resets, widths and rates for your circuit. Check assumptions about input synchrony, latency, overflow and backpressure in the source.

## Measurements

[Simulation and generic synthesis](checks.csv) records the SHA-256 of each tested module. Measurements made before the inline ISC notice was added retain their original hashes. The report builder verifies the exact notice and checks the measured RTL byte for byte. [Family mapping](mapping.csv) lists primitive counts for standalone Yosys synthesis for iCE40, ECP5, GW1N and Xilinx 7-series. These are technology mapping results before placement. LUTs, carry cells, DSPs and memories have different capacities on different families. Counts cannot establish a speedup, timing closure or operation on hardware.

For example, the default dual-port RAM uses one SB_RAM40_4K on iCE40, one DP16KD on ECP5, one DPX9B on GW1N and one RAMB18E1 on 7-series. A blank cell list for rgb565_expand means the tool implemented the bit replication as direct wiring. The iCE40 pass targets the generic family and does not enable device-specific DSP options.

Icarus runs directed tests on the exported Verilog. Tests include known CRC check values, negative arithmetic, reset sequences and serial loopback. Some timing parameters are shortened for simulation. Yosys uses the exported defaults. Tests cover selected inputs and configurations. Simulate the actual circuit and verify the target reports before deployment.

### Repeat the checks

Run these commands from the repository root with Icarus, vvp and Yosys on the path. The recorded mapping uses Yosys 0.71+243, revision f67048a5f. The family script records raw cell types and leaves out top-level pads where supported.

    python tests/ip/check_catalog.py --cli gui/target/release/fpgaflow.exe --report checks.csv
    python tests/ip/map_catalog.py --cli gui/target/release/fpgaflow.exe --report mapping.csv
    python scripts/report_ip.py --cli gui/target/release/fpgaflow.exe --check

Compare the new CSVs with the committed files. When updating the catalog, review the measurements, replace the two files in results/ip and regenerate the directory without the check flag.

## Routed comparisons

Three cores offer an extra pipeline stage. Select the implementation above its preview or run the command below. The population counter variant adds a clock input. Adjust the receiving circuit's valid signal for the extra cycle. Use one implementation at a time because they share a module name.

    fpgaflow ip --export-pipelined fir_smoother piped-fir

The [route records](routed.csv) compare 24 designs over three seeds each. Each test uses identical board constraints, an input shift register and a registered LED output that folds every result bit into the board's LED bus. Each version accepts a sample every clock. Clock estimates are the median post-route Fmax of the whole harness over seeds 1 to 3. Latency counts registers inside the core. The listed area comes from the selected implementation and includes the harness. The CSV includes separate carry, ALU, register, DSP and I/O counts where reported. Compare within each row only.

| Target | Core | Stages | Median MHz | Change | Area unit | Area |
|---|---|---|---|---:|---|---|
| ice40hx8k | [population_count](../../lib/ip/pipelined/population_count.v) | 0 to 1 | 118.1 to 182.5 | +54.5% | ICESTORM_LC | 59 to 69 |
| ice40hx8k | [fir_smoother](../../lib/ip/pipelined/fir_smoother.v) | 1 to 2 | 141.84 to 234.03 | +65.0% | ICESTORM_LC | 110 to 109 |
| ice40hx8k | [signed_product](../../lib/ip/pipelined/signed_product.v) | 2 to 3 | 58.65 to 82.17 | +40.1% | ICESTORM_LC | 835 to 748 |
| ulx3s | [population_count](../../lib/ip/pipelined/population_count.v) | 0 to 1 | 176.96 to 217.25 | +22.8% | TRELLIS_COMB | 35 to 46 |
| ulx3s | [fir_smoother](../../lib/ip/pipelined/fir_smoother.v) | 1 to 2 | 239.87 to 309.21 | +28.9% | TRELLIS_COMB | 67 to 55 |
| ulx3s | [signed_product](../../lib/ip/pipelined/signed_product.v) | 2 to 3 | 143.55 to 140.31 | -2.3% | TRELLIS_COMB | 11 to 39 |
| tang9 | [population_count](../../lib/ip/pipelined/population_count.v) | 0 to 1 | 110.83 to 135.98 | +22.7% | LUT4 | 64 to 86 |
| tang9 | [fir_smoother](../../lib/ip/pipelined/fir_smoother.v) | 1 to 2 | 142.13 to 191.64 | +34.8% | LUT4 | 112 to 77 |
| tang9 | [signed_product](../../lib/ip/pipelined/signed_product.v) | 2 to 3 | 187.44 to 157.21 | -16.1% | LUT4 | 118 to 145 |
| basys3 | [population_count](../../lib/ip/pipelined/population_count.v) | 0 to 1 | 251.26 to 372.3 | +48.2% | LUT_SITES | 22 to 31 |
| basys3 | [fir_smoother](../../lib/ip/pipelined/fir_smoother.v) | 1 to 2 | 288.6 to 299.04 | +3.6% | LUT_SITES | 37 to 42 |
| basys3 | [signed_product](../../lib/ip/pipelined/signed_product.v) | 2 to 3 | 369.14 to 217.39 | -41.1% | LUT_SITES | 11 to 39 |

Both the population counter and FIR benefited from the extra register in these runs. Splitting the product improved the HX8K result. The default product ran faster on the other three targets. On Basys 3 the split product occupied two DSP48E1 blocks and the original occupied one. Always measure the integrated design before switching.

Each implementation passes a separate 2048-sample Icarus scoreboard including signed extremes, a restart and a deterministic sequence. LogicRook also compares the routed design against RTL and checks formal equivalence of the implementation. These results are estimates for the exact board targets. No board measurements are included.

    python tests/ip/route_catalog.py --cli gui/target/release/fpgaflow.exe --work ip-routes
    python tests/ip/route_catalog.py --cli gui/target/release/fpgaflow.exe --work ip-routes --audit

Use a new work directory for each measurement. The audit rechecks the sources, bitstream hashes, seed coverage and simulation. Copy the audited routed.csv into results/ip and run the report generator again.

## Configurable (8)

| Module | Function |
|---|---|
| [debouncer](../../gui/src/wizards.rs) | Synchronizes a switch input, filters bounce, flags edges. |
| [dp_ram](../../gui/src/wizards.rs) | One write port, one registered read port. Maps to block RAM. |
| [i2c_master](../../gui/src/wizards.rs) | Single-byte write or read with ACK checking. |
| [pwm](../../gui/src/wizards.rs) | Multi-channel PWM with 0–100 % duty control. |
| [reset_sync](../../gui/src/wizards.rs) | Asserts asynchronously, releases synchronously. |
| [spi_master](../../gui/src/wizards.rs) | SPI modes 0–3, MSB first, programmable clock divider. |
| [sync_fifo](../../gui/src/wizards.rs) | Single-clock FIFO with full, empty and fill count. |
| [uart](../../gui/src/wizards.rs) | 8N1 transmitter and receiver with framing-error detection. |

## Coding (14)

| Module | Function |
|---|---|
| [ascii_hex](../../lib/ip/ascii_hex.v) | Decode one ASCII hex digit. Flag invalid characters. |
| [crc16](../../lib/ip/crc16.v) | CRC-16/IBM-3740 byte update. Seed 0xffff. Final XOR 0x0. |
| [crc32](../../lib/ip/crc32.v) | CRC-32/ISO-HDLC byte update. Seed 0xffffffff. Final XOR 0xffffffff. |
| [crc8](../../lib/ip/crc8.v) | CRC-8/SMBUS byte update. Seed 0x0. Final XOR 0x0. |
| [fletcher_sum](../../lib/ip/fletcher_sum.v) | Fletcher-16 byte update with two modulo-255 sums. Initialize both to zero. |
| [gray_to_binary](../../lib/ip/gray_to_binary.v) | Decode a 16-bit reflected Gray word with a parallel prefix XOR. |
| [hamming_decode](../../lib/ip/hamming_decode.v) | Correct one error in Hamming (7,4). Multiple errors can be miscorrected. |
| [hamming_encode](../../lib/ip/hamming_encode.v) | Hamming (7,4) with even parity in positions 1, 2 and 4. |
| [hex_ascii](../../lib/ip/hex_ascii.v) | Encode a nibble as a printable decimal or hexadecimal digit. |
| [internet_checksum](../../lib/ip/internet_checksum.v) | Fold a network-order word into a running ones-complement sum. Complement the last sum for the checksum. |
| [manchester_encoder](../../lib/ip/manchester_encoder.v) | Encode one bit per two half-bit enables. A one is a low-to-high transition. |
| [nrzi_decoder](../../lib/ip/nrzi_decoder.v) | Decode one NRZI sample per enable. A transition is zero. Assume line starts low. |
| [nrzi_encoder](../../lib/ip/nrzi_encoder.v) | NRZI line coding. Toggle on zero and hold on one at each enable. |
| [prbs7](../../lib/ip/prbs7.v) | Pseudo-random sequence with polynomial x^7 + x^6 + 1 and nonzero reset seed. |

## DSP (15)

| Module | Function |
|---|---|
| [cic_decimator](../../lib/ip/cic_decimator.v) | Two-stage CIC decimator by four. Unnormalized DC gain 16. Outputs valid every fourth clock. |
| [dc_blocker](../../lib/ip/dc_blocker.v) | Signed DC blocker. Subtract the previous input and feed back 255/256 of the last output. |
| [fir_smoother](../../lib/ip/fir_smoother.v) | Signed three-tap low-pass FIR with weights 1, 2, 1 and gain normalization. |
| [first_difference](../../lib/ip/first_difference.v) | First difference with an extra sign bit for transitions across zero. |
| [hysteresis](../../lib/ip/hysteresis.v) | Set at the high threshold and clear at the low threshold. Use lower < upper. |
| [iq_power](../../lib/ip/iq_power.v) | Instantaneous squared magnitude of signed quadrature inputs. |
| [leaky_integrator](../../lib/ip/leaky_integrator.v) | Single-pole low-pass filter with coefficient 1/8. Signed arithmetic rounds down. |
| [moving_average](../../lib/ip/moving_average.v) | Four-sample moving average with zero history on reset. Unsigned samples. |
| [peak_detector](../../lib/ip/peak_detector.v) | Keep the largest unsigned sample since clear. Clear includes the current sample. |
| [phase_accumulator](../../lib/ip/phase_accumulator.v) | 24-bit direct digital synthesis phase accumulator with a wrap strobe. |
| [pulse_density_dac](../../lib/ip/pulse_density_dac.v) | First-order pulse-density modulator for unsigned 12-bit samples. |
| [sample_hold](../../lib/ip/sample_hold.v) | Track a 16-bit input on enabled clocks, hold the previous value otherwise. |
| [triangle_wave](../../lib/ip/triangle_wave.v) | Fold a 16-bit phase word into a symmetric unsigned triangle wave. |
| [window_energy](../../lib/ip/window_energy.v) | Accumulate squares of signed samples over a window including the end strobe. Modulo 40 bits. |
| [zero_crossing](../../lib/ip/zero_crossing.v) | Flag positive and negative sign transitions. Zero counts as positive. |

## Math (17)

| Module | Function |
|---|---|
| [absolute_magnitude](../../lib/ip/absolute_magnitude.v) | Unsigned magnitude and sign of a signed 16-bit sample, including -32768. |
| [bcd_to_binary](../../lib/ip/bcd_to_binary.v) | Decode three packed decimal digits. Check valid before accepting output. |
| [binary_to_bcd](../../lib/ip/binary_to_bcd.v) | Convert an unsigned byte to three packed BCD digits with shift and add three. |
| [complex_product](../../lib/ip/complex_product.v) | Registered full-precision product of two signed complex samples. |
| [integer_sqrt](../../lib/ip/integer_sqrt.v) | Floor square root of an unsigned 16-bit integer using eight radix-two stages. |
| [leading_zeros](../../lib/ip/leading_zeros.v) | Count zeros before the most significant set bit. Return 16 on zero. |
| [linear_interpolation](../../lib/ip/linear_interpolation.v) | Blend unsigned bytes with a weight from 0 to 256. Round to nearest. |
| [median_three](../../lib/ip/median_three.v) | Reject an outlier by selecting the median of three unsigned samples. |
| [multiply_accumulate](../../lib/ip/multiply_accumulate.v) | Accumulate signed products modulo 40 bits. Clear starts a fresh sum. |
| [population_count](../../lib/ip/population_count.v) | Count set bits in a 16-bit word using a tree of pairwise sums. |
| [q15_multiplier](../../lib/ip/q15_multiplier.v) | Multiply signed Q1.15 values. Truncate low bits and saturate positive one. |
| [saturating_add](../../lib/ip/saturating_add.v) | Signed 16-bit sum clipped to the representable range. |
| [saturating_subtract](../../lib/ip/saturating_subtract.v) | Unsigned difference with underflow indication and a floor of zero. |
| [signed_clamp](../../lib/ip/signed_clamp.v) | Clamp a signed sample between inclusive limits. Supply lower <= upper. |
| [signed_product](../../lib/ip/signed_product.v) | Register two signed inputs and their full-width product. Check DSP mapping after routing. |
| [unsigned_divider](../../lib/ip/unsigned_divider.v) | Restoring division in eight clocks. Start only when idle. Zero divisor raises error and done. |
| [vector_dot](../../lib/ip/vector_dot.v) | Signed dot product of two three-component vectors with full guard bits. |

## Peripherals (10)

| Module | Function |
|---|---|
| [bcd_stopwatch](../../lib/ip/bcd_stopwatch.v) | Count hundredths, seconds and minutes as six packed BCD digits. Drive tick at 100 Hz. |
| [button_repeat](../../lib/ip/button_repeat.v) | Generate an initial press and repeated events after four held tick intervals. Use a debounced input. |
| [digit_scanner](../../lib/ip/digit_scanner.v) | Scan four packed hexadecimal digits with active-low anodes. Add a segment decoder after digit. |
| [quadrature_decoder](../../lib/ip/quadrature_decoder.v) | Decode synchronized A/B encoder phases. Count all edges and flag two-bit jumps. |
| [rgb_luma](../../lib/ip/rgb_luma.v) | Full-range grayscale with integer weights 77, 150 and 29. Round to nearest. |
| [rgb_pwm](../../lib/ip/rgb_pwm.v) | Three synchronized 8-bit PWM channels. Output bit zero is red. |
| [rgb565_expand](../../lib/ip/rgb565_expand.v) | Expand RGB565 to RGB888 by replicating channel MSBs into low bits. |
| [servo_pulse](../../lib/ip/servo_pulse.v) | One 20 ms frame per 20000 microsecond enables. Set width_us in microseconds and hold per frame. |
| [seven_segment](../../lib/ip/seven_segment.v) | Decode a hexadecimal nibble into active-low segments A through G, A at bit zero. |
| [vga_timing](../../lib/ip/vga_timing.v) | 640 by 480 raster. Supply a 25.175 MHz pixel clock. Sync pulses are active low. |

## Registers (8)

| Module | Function |
|---|---|
| [address_decoder](../../lib/ip/address_decoder.v) | Decode a 4 KiB aligned window. Word index selects a register. Require aligned accesses. |
| [atomic_snapshot](../../lib/ip/atomic_snapshot.v) | Capture a 64-bit timebase atomically and read either half on a later clock. |
| [barrel_rotator](../../lib/ip/barrel_rotator.v) | Rotate 32 bits left or right by a variable amount with wraparound. |
| [bus_timeout](../../lib/ip/bus_timeout.v) | Raise an error on the fourth consecutive unanswered request. Drop request to rearm. |
| [byte_write_register](../../lib/ip/byte_write_register.v) | 32-bit register with independent byte write enables. |
| [irq_controller](../../lib/ip/irq_controller.v) | Eight sticky interrupt causes with masking. New events win over clear. IRQ updates on the same edge as pending. |
| [register_file](../../lib/ip/register_file.v) | Four 16-bit registers. Synchronous read with write forwarding on collisions. |
| [trigger_capture](../../lib/ip/trigger_capture.v) | Arm a single-shot probe. The first matching sample freezes until rearmed. |

## Streams (14)

| Module | Function |
|---|---|
| [byte_packer](../../lib/ip/byte_packer.v) | Pack pairs of valid input bytes into a little-endian word. No output backpressure. |
| [byte_unpacker](../../lib/ip/byte_unpacker.v) | Emit low byte then high byte on successive clocks. Load only when busy is low. |
| [deserializer](../../lib/ip/deserializer.v) | Collect eight enabled bits MSB first. Pulse valid on the eighth bit. |
| [elastic_buffer](../../lib/ip/elastic_buffer.v) | One-entry ready/valid register. Output data remains stable during a stall. |
| [frame_marker](../../lib/ip/frame_marker.v) | Mark the end of each group of four accepted transfers. |
| [packet_length](../../lib/ip/packet_length.v) | Count accepted bytes including the final transfer. Wrap at 65536. |
| [priority_encoder](../../lib/ip/priority_encoder.v) | One-hot grant and binary index for the lowest active request. |
| [round_robin](../../lib/ip/round_robin.v) | Four-client rotating priority. Each clock with requests consumes one grant. |
| [serializer](../../lib/ip/serializer.v) | Emit a byte MSB first starting on load. A new load restarts transmission. |
| [stream_delay](../../lib/ip/stream_delay.v) | Delay bytes and their valid strobes by three register stages. |
| [stream_demux](../../lib/ip/stream_demux.v) | Route one ready/valid stream to one of two destinations. Hold route until transfer. |
| [stream_mux](../../lib/ip/stream_mux.v) | Two-input ready/valid selector. Hold select_in stable until transfer. |
| [sync_word_detector](../../lib/ip/sync_word_detector.v) | Find overlapping big-endian 16-bit sync words in a valid byte stream. |
| [token_bucket](../../lib/ip/token_bucket.v) | Credit limiter. Each idle refill grants one credit up to 15. A simultaneous refill can pass a request. |

## Timing (14)

| Module | Function |
|---|---|
| [clock_enable](../../lib/ip/clock_enable.v) | Make a single-cycle tick without creating a second clock. Set DIVIDE to a positive integer. |
| [countdown](../../lib/ip/countdown.v) | Load a countdown. Emit a one-clock pulse on the transition to zero. |
| [edge_events](../../lib/ip/edge_events.v) | One-clock rising and falling flags for a synchronous input. |
| [event_latch](../../lib/ip/event_latch.v) | Sticky event flag. New events take priority over acknowledgment. |
| [event_period](../../lib/ip/event_period.v) | Measure clocks between event strobes. Ignore the first strobe. Saturate long intervals. |
| [fractional_tick](../../lib/ip/fractional_tick.v) | Fractional enable with average tick rate equal to clock times increment / 65536. |
| [frequency_counter](../../lib/ip/frequency_counter.v) | Count synchronous strobes in each measurement window including its last clock. |
| [gray_counter](../../lib/ip/gray_counter.v) | Registered Gray sequence for an 8-bit modulo counter. Enable advances one code. |
| [interval_timer](../../lib/ip/interval_timer.v) | Tick every period clocks while enabled. Zero disables and clears phase. |
| [pulse_stretcher](../../lib/ip/pulse_stretcher.v) | Retriggerable pulse. A trigger holds the output high for four clocks. |
| [pulse_width](../../lib/ip/pulse_width.v) | Report the length of a completed high pulse in clocks. Saturate at 65535. |
| [reset_delay](../../lib/ip/reset_delay.v) | Assert reset until the clock has been locked for four consecutive samples. |
| [sync_level](../../lib/ip/sync_level.v) | Synchronize a single level signal to the destination clock. Use a handshake or FIFO for a bus. |
| [watchdog_timer](../../lib/ip/watchdog_timer.v) | Raise timeout after limit consecutive enabled clocks without a kick. Zero disables. |
