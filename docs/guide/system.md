# System builder

A system is a small computer inside the FPGA: a RISC-V processor, memory, a console and the hardware blocks that you add. You write the program in C and your own blocks in Verilog. Studio connects them and gives every register a name in C. A changed program loads over the serial line in seconds, without a new FPGA build.

It works with the **HX8K Breakout** and the **ULX3S**. No physical board has been used to test it. The routed netlists of both boards ran complete sessions [in simulation](../../results/system/README.md).

## Build your first system
<!-- topics: system boards panel -->

The example fades eight LEDs in a Verilog block. A C program sets the speed and listens to the keyboard. It comes with a compiled program, so this part needs only Icarus Verilog and the native toolchain.

1. Press **Ctrl+N**. Choose **Lattice HX8K Breakout** and **System**, name the project lab_system and select **Create project**. Studio opens the **System** page. You find it later under **Design → System**.
2. Look at the **Hardware** table. Slot 0 holds the console and the timer. Slot 1 holds `fade`, the block in fade.v. Select it to see its two registers.
3. Under the console choose **Virtual board** and press **Connect**. After a few seconds the console shows `Fade speed 4. Press + or - to change it.`
4. Click the input line and type `+`. The program answers `Fade speed 5`. Each key goes to the program at once.
5. Press **Show board** to see the LEDs.

The virtual board simulates every clock of the processor. It is in slow motion: one second of the real board takes minutes, so LEDs and long delays are slow. Text and loading are fast enough to work with.

## Change the C program
<!-- topics: system processors -->

This part needs a C compiler for RISC-V. Studio uses the first one it finds. To pick another, press **Choose compiler** in the Program card.

| System | Install |
|---|---|
| Windows | `winget install LLVM.LLVM`, or unpack the xPack GNU RISC-V Embedded GCC and choose its riscv-none-elf-gcc.exe |
| macOS | `brew install llvm lld`. Apple's own clang cannot compile for RISC-V. |
| Debian, Ubuntu | `sudo apt install clang lld`, or `sudo apt install gcc-riscv64-unknown-elf` |

Press **Find compiler** after the installation. Then try it.

1. Open **main.c** from the Program card and change the text `Fade speed ` to `Hello. Fade speed `.
2. Press **Load**. Studio saves and compiles the program, sends it to the running board and starts it. The console shows the new text.
3. Remove a semicolon and press **Load** again. The error appears under **Problems**. Click it to go to the line. The board keeps the old program. Put the semicolon back.

The program consists of every .c and .S file in the **firmware** folder. A loaded program is lost at power-off. The FPGA then starts the program that its bitstream holds. Press **Build FPGA** to put the new program into the bitstream.

The example also has a test for **F5** that waits for `Fade speed 4`. When your program prints something else, change the [test steps](#describe-a-system-as-text) too.

## Add a register
<!-- topics: system editor -->

Let the hardware count how often the program sets the speed.

1. Select `fade` in the Hardware table and press **Register**. Enter the name `writes`, keep the offset 0x8 and choose **read** access. `FADE_WRITES` now exists in C.
2. Open **fade.v**. Add the register to the declaration, give it a place in the read table, and count the writes.

```verilog
    reg [7:0] speed=0, level=0, writes=0;
```

```verilog
            2: wb_dat_r <= {24'd0,writes};
```

```verilog
        if (rst) writes <= 0;
        else if (access && wb_we && wb_adr[11:2]==0) writes <= writes+1'b1;
```

The second line goes below the line for `level`. The third part goes above `position <=`.

3. In **main.c**, add two lines to `show`, below `print_dec(speed);`.

```c
    print(", writes ");
    print_dec(FADE_WRITES);
```

4. Save the files. The Program card now says that the hardware changed. Press **Disconnect**, then **Connect**. The virtual board starts the new hardware and prints `Hello. Fade speed 4, writes 1`.
5. Press **Build FPGA**. Studio builds the bitstream, simulates the routed circuit and runs the formal check, like any other build.

The register table and the Verilog file are separate. Studio does not compare their names and offsets, so change both.

## Use a real board
<!-- topics: system program boards -->

Physical operation is unverified. Read [hardware workflow and limits](delivery.md#hardware-workflow-and-limits) first.

1. Press **Build FPGA** and load the image on the **Program** page.
2. On the System page choose the serial port of the board and press **Connect**. The line runs at 115200 baud. Studio checks that the image belongs to this project.
3. Use the console and **Load** as on the virtual board.

Only one program can open the port. Close other terminals first. To watch the registers of your block while the program runs, add [the analyzer](simulation.md#look-inside-a-running-design). It shares the serial line with the console, and the System page stays connected.

A program from another system is refused. It would use addresses that the hardware does not have.

## Add hardware blocks
<!-- topics: system ip pins -->

Press **Add peripheral** on the System page. A system has up to 15 blocks. Every block keeps its address when you remove another one.

| Block | What it does | Pins |
|---|---|---|
| GPIO | 1 to 32 pins that the program reads and sets. Records edges. | `pins` |
| PWM | 1 to 8 outputs with 8 to 16 bits, for brightness, speed or tone | `pins` |
| UART | Another serial port, 8 data bits, no parity, 1 stop bit | `rx`, `tx` |
| SPI | Master for one device, 8 bits at a time | `sck`, `mosi`, `miso`, `cs_n` |
| I2C | Master, one byte per command | `scl`, `sda` |
| Custom | Your own Verilog module | Its ports that are not part of the bus |

**Board LEDs** connects one output to the LEDs of the board. Every other pin gets the name of its block, for example `fan_pins`. Press **Choose pins** to place them on the [Constraints page](design.md#assign-ports-to-pins). Check the schematic of the board for free pins and their voltage. I2C needs pull-up resistors on both lines.

When you remove a block or make it narrower, the lines of the pins that you chose stay in the constraint file as comments that start with `# unused:`. They become active again when the pin returns and nothing else uses its place.

### Write your own block

Choose **Custom** and **New file**. The new file works at once and has a comment at each place to edit. An existing module also works if it has these ports, with these names and widths.

| Port | Direction and width | Meaning |
|---|---|---|
| `clk`, `rst` | input | The clock of the system. `rst` is high at the start, and while the program is stopped or loaded. |
| `wb_cyc`, `wb_stb` | input | Both are high during an access to this block, until it answers. |
| `wb_we` | input | High for a write |
| `wb_adr` | input [11:0] | Offset of the register in bytes |
| `wb_sel` | input [3:0] | One bit per byte of a write |
| `wb_dat_w` | input [31:0] | The value that the program writes |
| `wb_dat_r` | output [31:0] | The value that the program reads, valid with `wb_ack` |
| `wb_ack` | output | The answer, high for one clock |
| `irq` | output, optional | An interrupt request. Keep it high until its cause is gone. |

This is the Wishbone B4 classic bus. Answer within 256 clocks, or the program stops with a fault. All blocks run on the clock of the system. Bring signals from another clock over with two registers first.

## Registers and C helpers
<!-- topics: system processors -->

`system.h` has a name for every register, such as `FADE_SPEED`, and for the base address and slot of every block, such as `FADE_BASE` and `FADE_SLOT`. Block N starts at `0x10000000 + N * 0x1000`. Memory starts at 0.

| Offset | System register | Meaning |
|---|---|---|
| 0x00 | `SYSTEM_CLOCK_HZ` | Clock frequency in Hz |
| 0x04 | `SYSTEM_CONSOLE` | A write sends a byte and waits if needed. A read takes a typed byte, or sets bit 31 if there is none. |
| 0x08, 0x0C | `SYSTEM_TIME_LO`, `SYSTEM_TIME_HI` | Clocks since the program started. Read the low word first. |
| 0x10 | `SYSTEM_TIMER_AT` | Requests an interrupt once the low word of the time reaches this value |
| 0x14, 0x18 | `SYSTEM_IRQ_ENABLE`, `SYSTEM_IRQ_PENDING` | Bit 0 is the timer, bits 1 to 15 are the blocks, bit 16 is the console. |
| 0x1C | `SYSTEM_EXIT` | Ends the program with this code |

| Block | Registers from offset 0 |
|---|---|
| GPIO | `out`, `in`, `dir` (1 drives the pin), `rise` and `fall` (edges to record), `events` (recorded edges, write 1 to clear) |
| PWM | `period` in clocks, then `level0` to `level7` with the clocks per period that the output is high. `wrapped` at 0x24 is set at the start of a period. |
| UART | `data`, `status`, `divider` (clocks per bit), `irq_on` |
| SPI | `data`, `status`, `control` |
| I2C | `data`, `command`, `status`, `quarter` (clocks per quarter of a bit) |

`runtime.h` has names for the bits of the UART, SPI and I2C registers, and these helpers.

| Helper | Use |
|---|---|
| `print`, `print_char`, `print_dec`, `print_hex` | Write to the console |
| `key()` | The next typed byte, or -1 |
| `clocks()`, `delay_ms(ms)` | Time |
| `on_interrupt(source, handler)` | Calls the handler while the source requests an interrupt. The handler must remove the cause. Sources are `TIMER_INTERRUPT`, the slot of a block, or `CONSOLE_INTERRUPT`. |
| `sys_exit(code)` | Ends the program. Returning from `main` does the same. |
| `memcpy`, `memmove`, `memset`, `memcmp` | As in the C library |

There is no `printf`, `malloc` or floating point. Program, variables and stack share the memory of the system. Turn on **Multiply and divide** or **Fast shifts** if the program needs them often. Both use more logic.

## Describe a system as text
<!-- topics: system projects cli simulation -->

The System page saves **system.json** in the project folder. The [command line](cli.md#build-and-load-a-system) reads the same file.

```json
{
  "version": 1,
  "board": "ice40hx8k",
  "clock_hz": 12000000,
  "memory_kb": 8,
  "cpu": { "mul_div": false, "fast_shift": false },
  "peripherals": [
    {
      "slot": 1, "name": "fade", "board_leds": "leds",
      "type": "custom", "file": "fade.v", "module": "fade",
      "registers": [
        { "name": "speed", "offset": 0, "access": "read_write" },
        { "name": "level", "offset": 4, "access": "read" }
      ]
    },
    { "slot": 2, "name": "fan", "type": "pwm", "channels": 1, "bits": 8 }
  ],
  "test": [
    { "expect": "Fade speed 4" },
    { "send": "+" },
    { "expect": "Fade speed 5" }
  ]
}
```

| Entry | Meaning |
|---|---|
| `board`, `clock_hz` | `ice40hx8k` at 12000000 or `ulx3s` at 25000000 |
| `memory_kb` | 4, 8 or 12 on the HX8K. 4, 8, 16, 32 or 64 on the ULX3S. |
| `slot` | 1 to 15. It sets the address. |
| `name` | Lower-case letters, digits and `_`. It becomes the prefix in C and of the pins. |
| `board_leds` | The output that drives the LEDs of the board. One block can have them. |
| `type` | `gpio` with `width`, `pwm` with `channels` and `bits`, `uart`, `spi`, `i2c`, or `custom` with `file`, `module` and `registers` |
| `access` | `read`, `write` or `read_write` |
| `test` | What the simulation types and which text it expects, in this order. Without it, the simulation runs the program for 200000 clocks and checks for faults. |

Studio generates the top module, its testbench, the linker script, `system.h` and the startup code from this file. Do not edit them. If you did, Studio asks before it replaces them, and your version can stay as a copy with the ending **.edited**. fade.v, main.c and other files that you add are yours and are never replaced.

## Fix a problem
<!-- topics: system setup -->

| Message or symptom | What to do |
|---|---|
| No C compiler for RISC-V was found | Install one as shown in [Change the C program](#change-the-c-program), then press **Find compiler**. The compiled example also runs without one. |
| The compiler has no linker: ld.lld is missing | Install `lld` as well, or choose a RISC-V GCC. |
| The program needs more bytes than the system has | Choose more memory, then build and load the FPGA again. Or make the program smaller. |
| Only a few bytes of memory are left for the stack | The same. A large local array or deep recursion can overwrite variables. |
| `printf` is used but not defined | Use `print`, `print_dec` and `print_hex`. |
| Another system. Build and program the FPGA first | The image on the board has other blocks, registers or memory. Build this project and load its image. On the virtual board, connect again. |
| The program stopped at an access to an address. Nothing answers there. | Compare the address with the Hardware table. A wrong pointer or a block that does not raise `wb_ack` causes this. |
| The program stopped near an address at an instruction that the processor cannot run | Often a misaligned pointer, an overwritten return address or a full stack |
| A file has the name of a testbench | Builds leave out files named tb_*, *_tb, test_* and *_test. Choose another name for the block's file. |
| A name is reserved | The generated files use it themselves, for example `irq`, `clk` and names that start with `wb_` or `ff_`. Choose another name. |
| Generated files were changed by hand | Keep a copy or replace them. Put your own code in other files. |
| The FPGA is too small | Use fewer blocks, or turn off **Multiply and divide** and **Fast shifts**. |
| No text after **Connect** | Check the port and that the image is loaded. Press **Restart** to see the first lines again. |
