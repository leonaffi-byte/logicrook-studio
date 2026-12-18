# Interrupts, byte lanes and reset values. Prints one letter for each passed step.
.include "defs.inc"
.globl _start
_start:
    j main
    .balign 16
# s7 counts calls. s8 to s11 belong to the handler.
handler:
    addi s7, s7, 1
    lw s8, PENDING(gp)
    lw s9, ENABLE(gp)
    and s8, s8, s9
    andi s9, s8, 1
    beqz s9, 1f
    lw s9, TIME(gp)
    li s10, 0x10000000
    add s9, s9, s10
    sw s9, TIMER(gp)
1:  andi s9, s8, 2
    beqz s9, 2f
    sw zero, 4(tp)
2:  srli s9, s8, 16
    beqz s9, 3f
    lw s9, CONSOLE(gp)
    addi s9, s9, 1
    put s9
3:  retirq
main:
    li gp, SYS
    li tp, SYS + 0x1000
    li s7, 0
    li s0, '?'
    lw t0, 0(tp)
    bnez t0, fail
    lw t0, ENABLE(gp)
    bnez t0, fail
    putc 'R'
    li t0, 0xfffffff7
    maskirq_t0
    # one timer interrupt
    lw t0, TIME(gp)
    addi t0, t0, 1000
    sw t0, TIMER(gp)
    li t0, 1
    sw t0, ENABLE(gp)
    li t1, 1000
1:  addi t1, t1, -1
    bnez t1, 1b
    li t0, 1
    bne s7, t0, fail
    putc 't'
    # a masked timer
    sw zero, ENABLE(gp)
    lw t0, TIME(gp)
    sw t0, TIMER(gp)
    li t1, 100
1:  addi t1, t1, -1
    bnez t1, 1b
    li t0, 1
    bne s7, t0, fail
    lw t0, PENDING(gp)
    andi t0, t0, 1
    beqz t0, fail
    putc 'm'
    # one block interrupt
    li t0, 2
    sw t0, ENABLE(gp)
    li t0, 1
    sw t0, 4(tp)
    li t1, 100
1:  addi t1, t1, -1
    bnez t1, 1b
    li t0, 2
    bne s7, t0, fail
    putc 's'
    # stores of one and two bytes, in memory and in a block
    la a0, scratch
    call lanes
    mv a0, tp
    call lanes
    putc 'b'
    # a slow block
    li t0, 0x5a
    sw t0, 12(tp)
    lw t1, 12(tp)
    bne t0, t1, fail
    putc 'w'
    li t0, 0x10000
    sw t0, ENABLE(gp)
    putc 10
1:  j 1b
lanes:
    li t0, 0x11223344
    sw t0, 0(a0)
    li t1, 0xaa
    sb t1, 1(a0)
    lw t0, 0(a0)
    li t2, 0x1122aa44
    bne t0, t2, fail
    li t1, 0xbbcc
    sh t1, 2(a0)
    lw t0, 0(a0)
    li t2, 0xbbccaa44
    bne t0, t2, fail
    lbu t0, 3(a0)
    li t2, 0xbb
    bne t0, t2, fail
    lhu t0, 0(a0)
    li t2, 0xaa44
    bne t0, t2, fail
    ret
fail:
    put s0
1:  j 1b
    .balign 4
scratch:
    .word 0
