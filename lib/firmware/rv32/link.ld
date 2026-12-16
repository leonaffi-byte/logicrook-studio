ENTRY(boot)
SECTIONS {
    . = 0;
    .text : { KEEP(*(.entry)) *(.text*) *(.rodata*) *(.srodata*) }
    ASSERT(SIZEOF(.text) <= 1024, "firmware exceeds 1 KiB ROM")
    .data : { *(.data*) *(.sdata*) *(.bss*) *(.sbss*) *(COMMON) }
    ASSERT(SIZEOF(.data) == 0, "no startup copy or zeroing, use stack or explicit RAM addresses")
    /DISCARD/ : { *(.comment*) *(.riscv.attributes) *(.eh_frame*) }
}
