// Black boxes for synthesis (Yosys read_verilog -lib) of hard IP cells the Yosys iCE40 library lacks. Ports and
// parameters as iCEcube2 accepts them in instances (found by building with it).
(* blackbox *) module SB_IR400_DRV #(parameter IR400_CURRENT = "0b00000000", parameter CURRENT_MODE = "0b0")
	(input CURREN, IRLEDEN, IRPWM, output IRLED);
endmodule
(* blackbox *) module SB_IR500_DRV #(parameter IR500_CURRENT = "0b000000000000", parameter CURRENT_MODE = "0b0")
	(input CURREN, IRLEDEN, IRPWM, output IRLED1, IRLED2);
endmodule
(* blackbox *) module SB_BARCODE_DRV #(parameter BARCODE_CURRENT = "0b0000", parameter CURRENT_MODE = "0b0")
	(input CURREN, BARCODEEN, BARCODEPWM, output BARCODE);
endmodule
(* blackbox *) module SB_IR_DRV #(parameter IR_CURRENT = "0b0000000000", parameter CURRENT_MODE = "0b0")
	(input IRPU, IRLEDEN, IRPWM, output IRLED);
endmodule
// the iCE5LP's SMCCLK of IceStorm's chip database; the name of the primitive is this project's, no open source gives one
(* blackbox *) module SB_SMCCLK (output CLK);
endmodule
(* blackbox *) module SB_I2C_FIFO #(parameter I2C_SLAVE_ADDR = "0b1111100001")
	(input CLKI, CSI, WEI, STBI, ADRI3, ADRI2, ADRI1, ADRI0,
	DATI9, DATI8, DATI7, DATI6, DATI5, DATI4, DATI3, DATI2, DATI1, DATI0, SCLI, SDAI, FIFORST,
	output DATO9, DATO8, DATO7, DATO6, DATO5, DATO4, DATO3, DATO2, DATO1, DATO0, ACKO, I2CIRQ, I2CWKUP,
	SCLO, SCLOE, SDAO, SDAOE, SRWO, TXFIFOAEMPTY, TXFIFOEMPTY, TXFIFOFULL, RXFIFOAFULL, RXFIFOFULL,
	RXFIFOEMPTY, MRDCMPL);
endmodule
(* blackbox *) module SB_IR_IP
	(input CLKI, CSI, WEI, EXE, LEARN, IRIN, DENI, ADRI3, ADRI2, ADRI1, ADRI0,
	WDATA7, WDATA6, WDATA5, WDATA4, WDATA3, WDATA2, WDATA1, WDATA0,
	output IROUT, BUSY, DRDY, ERR, RDATA7, RDATA6, RDATA5, RDATA4, RDATA3, RDATA2, RDATA1, RDATA0);
endmodule
