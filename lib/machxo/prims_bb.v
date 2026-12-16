// prims_bb.v (ISC): blackboxes of MachXO2 / XO3 / XO3D primitives that Yosys' cells_bb_xo2.v leaves out, read by scripts/synth.sh
// for FAMILY=machxo2 so that a design can instantiate them; nextpnr-machxo2 (patches/nextpnr-machxo2) packs them. Ports as the
// primitives' documented names. Their behaviour for the check is in lib/machxo/prims_sim.v.
(* blackbox *) module IDDRXE(input D, SCLK, RST, output Q0, Q1); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module ODDRXE(input D0, D1, SCLK, RST, output Q); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module IDDRX2E(input D, SCLK, ECLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module ODDRX2E(input D0, D1, D2, D3, SCLK, ECLK, RST, output Q); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module IDDRX4B(input D, SCLK, ECLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3, Q4, Q5, Q6, Q7); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module ODDRX4B(input D0, D1, D2, D3, D4, D5, D6, D7, SCLK, ECLK, RST, output Q); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module IDDRX71A(input D, SCLK, ECLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3, Q4, Q5, Q6); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module ODDRX71A(input D0, D1, D2, D3, D4, D5, D6, SCLK, ECLK, RST, output Q); parameter GSR = "ENABLED"; endmodule
(* blackbox *) module DELAYE(input A, output Z); parameter DEL_MODE = "USER_DEFINED"; parameter DEL_VALUE = 0; endmodule
(* blackbox *) module DQSDLLC(input CLK, RST, UDDCNTLN, FREEZE, output LOCK, DQSDEL);	// DQSDEL: one dedicated wire to the DLLDELC / DQS cells of its side
	parameter DEL_ADJ = "PLUS"; parameter DEL_VAL = 0; parameter LOCK_SENSITIVITY = "LOW"; parameter FORCE_MAX_DELAY = "NO"; parameter GSR = "ENABLED";
endmodule
// SEDSTDBY: an input, from the oscillator's SEDSTDBY (the vendor flow refuses any other driver); SEDCLKOUT: the SED clock, JF5 of the
// SED's CIB tile in the vendor flow's builds (libtrellis 0009 adds its bel pin)
(* blackbox *) module SEDFA(input SEDENABLE, SEDSTART, SEDFRCERR, SEDSTDBY, output SEDDONE, SEDINPROG, SEDERR, SEDCLKOUT, AUTODONE);
	parameter SED_CLK_FREQ = "2.08"; parameter CHECKALWAYS = "DISABLED"; parameter DEV_DENSITY = "1200L";
endmodule
(* blackbox *) module JTAGF(input TCK, TMS, TDI, JTDO1, JTDO2, output TDO, JTCK, JRTI1, JRTI2, JTDI, JSHIFT, JUPDATE, JRSTN, JCE1, JCE2);
	parameter ER1 = "ENABLED"; parameter ER2 = "ENABLED";
endmodule
(* blackbox *) module PCNTR(input CLK, USERTIMEOUT, USERSTDBY, CLRFLAG, CFGSTDBY, CFGWAKE, output STDBY, SFLAG, STOP);
	parameter STDBYOPT = "USER_CFG"; parameter TIMEOUT = "BYPASS"; parameter WAKEUP = "USER"; parameter POROFF = "FALSE"; parameter BGOFF = "FALSE";
endmodule
(* blackbox *) module XO2_LATCH(input E, D, output Q); parameter ENMUX = "EN"; endmodule
(* blackbox *) module PLLREFCS(input CLK0, CLK1, SEL, output PLLCSOUT); endmodule
(* blackbox *) module DLLDELC(input CLKI, DQSDEL, output CLKO); parameter DEL_ADJ = "PLUS"; parameter DEL_VAL = 0; endmodule
// EFB (MachXO2 / XO3) and EFBB (MachXO3D, with the tamper pins): ports as the libtrellis bel, parameters as the vendor flow takes them
// (names and defaults from the vendor flow's own probes of 2026-11-16; defaults are the cell's when unset)
(* blackbox *) module EFB(input WBCLKI, WBRSTI, WBCYCI, WBSTBI, WBWEI, WBADRI0, WBADRI1, WBADRI2, WBADRI3, WBADRI4, WBADRI5, WBADRI6, WBADRI7, WBDATI0, WBDATI1, WBDATI2, WBDATI3, WBDATI4, WBDATI5, WBDATI6, WBDATI7, PLL0DATI0, PLL0DATI1, PLL0DATI2, PLL0DATI3, PLL0DATI4, PLL0DATI5, PLL0DATI6, PLL0DATI7, PLL0ACKI, PLL1DATI0, PLL1DATI1, PLL1DATI2, PLL1DATI3, PLL1DATI4, PLL1DATI5, PLL1DATI6, PLL1DATI7, PLL1ACKI, I2C1SCLI, I2C1SDAI, I2C2SCLI, I2C2SDAI, SPISCKI, SPIMISOI, SPIMOSII, SPISCSN, TCCLKI, TCRSTN, TCIC, UFMSN,
	output WBDATO0, WBDATO1, WBDATO2, WBDATO3, WBDATO4, WBDATO5, WBDATO6, WBDATO7, WBACKO, PLLCLKO, PLLRSTO, PLL0STBO, PLL1STBO, PLLWEO, PLLADRO0, PLLADRO1, PLLADRO2, PLLADRO3, PLLADRO4, PLLDATO0, PLLDATO1, PLLDATO2, PLLDATO3, PLLDATO4, PLLDATO5, PLLDATO6, PLLDATO7, I2C1SCLO, I2C1SCLOEN, I2C1SDAO, I2C1SDAOEN, I2C2SCLO, I2C2SCLOEN, I2C2SDAO, I2C2SDAOEN, I2C1IRQO, I2C2IRQO, SPISCKO, SPISCKEN, SPIMISOO, SPIMISOEN, SPIMOSIO, SPIMOSIEN, SPIMCSN0, SPIMCSN1, SPIMCSN2, SPIMCSN3, SPIMCSN4, SPIMCSN5, SPIMCSN6, SPIMCSN7, SPICSNEN, SPIIRQO, TCINT, TCOC, WBCUFMIRQ, CFGWAKE, CFGSTDBY);
	parameter EFB_I2C1 = "DISABLED";
	parameter EFB_I2C2 = "DISABLED";
	parameter EFB_SPI = "DISABLED";
	parameter EFB_TC = "DISABLED";
	parameter EFB_TC_PORTMODE = "NO_WB";
	parameter EFB_UFM = "DISABLED";
	parameter EFB_WB_CLK_FREQ = "50.0";
	parameter DEV_DENSITY = "1200L";
	parameter GSR = "ENABLED";
	parameter I2C1_ADDRESSING = "7BIT";
	parameter I2C1_SLAVE_ADDR = "0b1000001";
	parameter I2C1_BUS_PERF = "100kHz";
	parameter I2C1_CLK_DIVIDER = 1;
	parameter I2C1_GEN_CALL = "DISABLED";
	parameter I2C1_WAKEUP = "DISABLED";
	parameter I2C2_ADDRESSING = "7BIT";
	parameter I2C2_SLAVE_ADDR = "0b1000010";
	parameter I2C2_BUS_PERF = "100kHz";
	parameter I2C2_CLK_DIVIDER = 1;
	parameter I2C2_GEN_CALL = "DISABLED";
	parameter I2C2_WAKEUP = "DISABLED";
	parameter SPI_MODE = "SLAVE";
	parameter SPI_CLK_DIVIDER = 1;
	parameter SPI_LSB_FIRST = "DISABLED";
	parameter SPI_CLK_INV = "DISABLED";
	parameter SPI_PHASE_ADJ = "DISABLED";
	parameter SPI_SLAVE_HANDSHAKE = "DISABLED";
	parameter SPI_INTR_TXRDY = "DISABLED";
	parameter SPI_INTR_RXRDY = "DISABLED";
	parameter SPI_INTR_TXOVR = "DISABLED";
	parameter SPI_INTR_RXOVR = "DISABLED";
	parameter SPI_WAKEUP = "DISABLED";
	parameter TC_MODE = "CTCM";
	parameter TC_SCLK_SEL = "PCLOCK";
	parameter TC_CCLK_SEL = 1;
	parameter TC_TOP_SET = 65535;
	parameter TC_OCR_SET = 32767;
	parameter TC_OC_MODE = "TOGGLE";
	parameter TC_RESETN = "ENABLED";
	parameter TC_TOP_SEL = "ON";
	parameter TC_OV_INT = "OFF";
	parameter TC_OCR_INT = "OFF";
	parameter TC_ICR_INT = "OFF";
	parameter TC_OVERFLOW = "DISABLED";
	parameter TC_ICAPTURE = "DISABLED";
	parameter UFM_INIT_PAGES = 0;
	parameter UFM_INIT_START_PAGE = 0;
	parameter UFM_INIT_ALL_ZEROS = "ENABLED";
	parameter UFM_INIT_FILE_NAME = "NONE";
	parameter UFM_INIT_FILE_FORMAT = "HEX";
endmodule
(* blackbox *) module EFBB(input WBCLKI, WBRSTI, WBCYCI, WBSTBI, WBWEI, WBADRI0, WBADRI1, WBADRI2, WBADRI3, WBADRI4, WBADRI5, WBADRI6, WBADRI7, WBDATI0, WBDATI1, WBDATI2, WBDATI3, WBDATI4, WBDATI5, WBDATI6, WBDATI7, PLL0DATI0, PLL0DATI1, PLL0DATI2, PLL0DATI3, PLL0DATI4, PLL0DATI5, PLL0DATI6, PLL0DATI7, PLL0ACKI, PLL1DATI0, PLL1DATI1, PLL1DATI2, PLL1DATI3, PLL1DATI4, PLL1DATI5, PLL1DATI6, PLL1DATI7, PLL1ACKI, I2C1SCLI, I2C1SDAI, I2C2SCLI, I2C2SDAI, SPISCKI, SPIMISOI, SPIMOSII, SPISCSN, TCCLKI, TCRSTN, TCIC, UFMSN, TAMPERDETEN, TAMPERLOCKSRC, TAMPERDETCLK,
	output WBDATO0, WBDATO1, WBDATO2, WBDATO3, WBDATO4, WBDATO5, WBDATO6, WBDATO7, WBACKO, PLLCLKO, PLLRSTO, PLL0STBO, PLL1STBO, PLLWEO, PLLADRO0, PLLADRO1, PLLADRO2, PLLADRO3, PLLADRO4, PLLDATO0, PLLDATO1, PLLDATO2, PLLDATO3, PLLDATO4, PLLDATO5, PLLDATO6, PLLDATO7, I2C1SCLO, I2C1SCLOEN, I2C1SDAO, I2C1SDAOEN, I2C2SCLO, I2C2SCLOEN, I2C2SDAO, I2C2SDAOEN, I2C1IRQO, I2C2IRQO, SPISCKO, SPISCKEN, SPIMISOO, SPIMISOEN, SPIMOSIO, SPIMOSIEN, SPIMCSN0, SPIMCSN1, SPIMCSN2, SPIMCSN3, SPIMCSN4, SPIMCSN5, SPIMCSN6, SPIMCSN7, SPICSNEN, SPIIRQO, TCINT, TCOC, WBCUFMIRQ, CFGWAKE, CFGSTDBY, TAMPERDET, TAMPERTYPE0, TAMPERTYPE1, TAMPERSRC0, TAMPERSRC1);
	parameter EFB_I2C1 = "DISABLED";
	parameter EFB_I2C2 = "DISABLED";
	parameter EFB_SPI = "DISABLED";
	parameter EFB_TC = "DISABLED";
	parameter EFB_TC_PORTMODE = "NO_WB";
	parameter EFB_UFM = "DISABLED";
	parameter EFB_WB_CLK_FREQ = "50.0";
	parameter DEV_DENSITY = "1200L";
	parameter GSR = "ENABLED";
	parameter I2C1_ADDRESSING = "7BIT";
	parameter I2C1_SLAVE_ADDR = "0b1000001";
	parameter I2C1_BUS_PERF = "100kHz";
	parameter I2C1_CLK_DIVIDER = 1;
	parameter I2C1_GEN_CALL = "DISABLED";
	parameter I2C1_WAKEUP = "DISABLED";
	parameter I2C2_ADDRESSING = "7BIT";
	parameter I2C2_SLAVE_ADDR = "0b1000010";
	parameter I2C2_BUS_PERF = "100kHz";
	parameter I2C2_CLK_DIVIDER = 1;
	parameter I2C2_GEN_CALL = "DISABLED";
	parameter I2C2_WAKEUP = "DISABLED";
	parameter SPI_MODE = "SLAVE";
	parameter SPI_CLK_DIVIDER = 1;
	parameter SPI_LSB_FIRST = "DISABLED";
	parameter SPI_CLK_INV = "DISABLED";
	parameter SPI_PHASE_ADJ = "DISABLED";
	parameter SPI_SLAVE_HANDSHAKE = "DISABLED";
	parameter SPI_INTR_TXRDY = "DISABLED";
	parameter SPI_INTR_RXRDY = "DISABLED";
	parameter SPI_INTR_TXOVR = "DISABLED";
	parameter SPI_INTR_RXOVR = "DISABLED";
	parameter SPI_WAKEUP = "DISABLED";
	parameter TC_MODE = "CTCM";
	parameter TC_SCLK_SEL = "PCLOCK";
	parameter TC_CCLK_SEL = 1;
	parameter TC_TOP_SET = 65535;
	parameter TC_OCR_SET = 32767;
	parameter TC_OC_MODE = "TOGGLE";
	parameter TC_RESETN = "ENABLED";
	parameter TC_TOP_SEL = "ON";
	parameter TC_OV_INT = "OFF";
	parameter TC_OCR_INT = "OFF";
	parameter TC_ICR_INT = "OFF";
	parameter TC_OVERFLOW = "DISABLED";
	parameter TC_ICAPTURE = "DISABLED";
	parameter UFM_INIT_PAGES = 0;
	parameter UFM_INIT_START_PAGE = 0;
	parameter UFM_INIT_ALL_ZEROS = "ENABLED";
	parameter UFM_INIT_FILE_NAME = "NONE";
	parameter UFM_INIT_FILE_FORMAT = "HEX";
endmodule
