SECTIONS { . = 0; .text : { *(.text*) } /DISCARD/ : { *(.riscv.attributes) *(.note*) *(.comment) } }
