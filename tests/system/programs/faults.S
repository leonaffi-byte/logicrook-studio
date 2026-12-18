# Stops in the way that the received byte asks for.
.include "defs.inc"
.globl _start
_start:
    li gp, SYS
    putc 'f'
1:  lw t0, CONSOLE(gp)
    bltz t0, 1b
    li t1, '1'
    beq t0, t1, illegal
    li t1, '2'
    beq t0, t1, empty_slot
    li t1, '3'
    beq t0, t1, silent_block
    li t1, '4'
    beq t0, t1, leave
    li t1, '5'
    beq t0, t1, deaf
    li t1, '6'
    beq t0, t1, misaligned
    li t1, '7'
    beq t0, t1, nowhere
    li t1, 'w'
    beq t0, t1, sleep
print:
    putc 'x'
    j print
# Read nothing for a while, then return what is left in the buffer.
sleep:
    li t2, 4000
3:  addi t2, t2, -1
    bnez t2, 3b
4:  lw t0, CONSOLE(gp)
    bltz t0, 4b
    put t0
    j 4b
illegal:
    .word 0
empty_slot:
    li t0, SYS + 0x9010
    lw t1, 0(t0)
silent_block:
    li t0, SYS + 0x1008
    sw t0, 0(t0)
leave:
    li t0, 7
    sw t0, EXIT(gp)
deaf:
    li t0, 0xffffffff
    maskirq_t0
2:  j 2b
misaligned:
    li t0, 0x101
    lw t1, 0(t0)
nowhere:
    li t0, 0x20000004
    lw t1, 0(t0)
