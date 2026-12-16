# reset entry for the benchmark firmware: picorv32 sets sp (STACKADDR) itself
	.section .text.start
	.global _start
_start:
	call main
1:	j 1b
