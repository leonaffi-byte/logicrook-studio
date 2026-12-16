/* 1 KB block RAM at address 0, stack at the top (picorv32 STACKADDR = 0x400) */
MEMORY { ram (rwx) : ORIGIN = 0, LENGTH = 0x300 }
SECTIONS {
	.text : { *(.text.start) *(.text*) *(.rodata*) *(.srodata*) } > ram
	.data : { *(.data*) *(.sdata*) } > ram
	.bss : { *(.bss*) *(.sbss*) *(COMMON) } > ram
}
