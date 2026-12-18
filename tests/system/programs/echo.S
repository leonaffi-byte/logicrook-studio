# Says ready, then returns every byte.
.include "defs.inc"
.globl _start
_start:
    li gp, SYS
    putc 'r'
    putc 'e'
    putc 'a'
    putc 'd'
    putc 'y'
    putc 13
    putc 10
1:  lw t0, CONSOLE(gp)
    bltz t0, 1b
    put t0
    j 1b
