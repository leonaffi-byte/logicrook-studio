// Fixture models for the tested modes only. No timing or collision model.
module OSCA #(parameter HF_CLK_DIV="8")(input HFOUTEN,HFSDSCEN, output reg HFCLKOUT);
    initial begin
        if (HF_CLK_DIV!="8") $fatal;
        HFCLKOUT=0;
        forever #5 if(HFOUTEN) HFCLKOUT=~HFCLKOUT;
    end
endmodule

module DPSC512K(input [31:0] DIA,DIB, input [13:0] ADA,ADB, input CLK,
                 input CEA,CEB,WEA,WEB,CSA,CSB,RSTA,RSTB,CEOUTA,CEOUTB,
                 input [3:0] BENA_N,BENB_N,output [31:0] DOA,output reg [31:0] DOB);
    reg [31:0] mem[0:511];
    integer i;
    initial $readmemh("init.hex",mem);
    always @(posedge CLK) begin
        if (WEB || RSTA || RSTB) $fatal;
        if (CEA && CSA && WEA)
            for(i=0;i<4;i=i+1)
                if (!BENA_N[i]) mem[ADA][8*i+:8]<=DIA[8*i+:8];
        if (CEB && CSB) DOB<=mem[ADB];
    end
endmodule

module DP16K(input [17:0] DIA,DIB,input [13:0] ADA,ADB,input CLKA,CLKB,CEA,CEB,
             input [2:0] CSA,CSB,input RSTA,RSTB,WEA,WEB,output [17:0] DOA,output reg [17:0] DOB);
    reg [17:0] mem[0:511];
    integer i;
    initial $readmemh("init.hex",mem);
    always @(posedge CLKA)
        if (WEA && CEA && &CSA)
            for(i=0;i<2;i=i+1)
                if (ADA[i]) mem[ADA[13:4]][9*i+:9]<=DIA[9*i+:9];
    always @(posedge CLKB) begin
        if(WEB) $fatal;
        if (CEB && &CSB) DOB<=RSTB ? 0 : mem[ADB[13:4]];
    end
endmodule

module PDP16K(input [35:0] DI,input [13:0] ADW,ADR,input CLKW,CLKR,CEW,CER,
              input [2:0] CSW,CSR,input RST,output reg [35:0] DO);
    reg [35:0] mem[0:511];
    integer i;
    initial $readmemh("init.hex",mem);
    always @(posedge CLKW)
        if (CEW && &CSW)
            for(i=0;i<4;i=i+1)
                if (ADW[i]) mem[ADW[13:5]][9*i+:9]<=DI[9*i+:9];
    always @(posedge CLKR)
        if (CER && &CSR) DO<=RST ? 0 : mem[ADR[13:5]];
endmodule

module PDPSC16K(input [35:0] DI,input [13:0] ADW,ADR,input CLK,CEW,CER,
                input [2:0] CSW,CSR,input RST,output [35:0] DO);
    PDP16K u(DI,ADW,ADR,CLK,CLK,CEW,CER,CSW,CSR,RST,DO);
endmodule

module tb;
    reg clk=0,pin=0;
    always #5 clk=~clk;
    always #8 pin=~pin;
    wire a,b;
    top gold(.sample(a) /*PORTS*/);
    mapped gate(.sample(b) /*PORTS*/);
    integer i;
    initial begin
        for(i=0;i<2400;i=i+1) begin
            @(negedge clk);
            if (a!==b || ^a===1'bx) $fatal(1,"cycle %d RTL %b mapped %b",i,a,b);
        end
        $display("matched 2400 cycles");
        $finish;
    end
endmodule
