// cells_extra_bb.v: ECP5 cells Yosys does not list (cells_bb.v), as black boxes. scripts/synth.sh reads it only when a source names one
// and does not define it. Ports and parameters as nextpnr-ecp5 and Trellis know them.

// SEDGA: soft error detection. SED_CLK_FREQ one of 2.4, 4.8, 9.7, 19.4, 38.8, 62.0 (Trellis fuzzer 105-sedga); nextpnr takes 2.4 with a warning when unset
(* blackbox *)
module SEDGA(input SEDENABLE, SEDSTART, SEDFRCERR, output SEDDONE, SEDINPROG, SEDERR);
	parameter SED_CLK_FREQ = "2.4";
	parameter CHECKALWAYS = "DISABLED";
endmodule
