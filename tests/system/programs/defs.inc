# Registers of the system core and the processor's own interrupt instructions.
.equ SYS, 0x10000000
.equ CONSOLE, 0x04
.equ TIME, 0x08
.equ TIMER, 0x10
.equ ENABLE, 0x14
.equ PENDING, 0x18
.equ EXIT, 0x1c
.macro retirq
    .word 0x0400000b
.endm
# maskirq zero, t0
.macro maskirq_t0
    .word 0x0602800b
.endm
.macro put reg
    sw \reg, CONSOLE(gp)
.endm
.macro putc char
    li t6, \char
    put t6
.endm
