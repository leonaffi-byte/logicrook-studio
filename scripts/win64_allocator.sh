#!/usr/bin/env bash
# Sourced by the MinGW builder. Compile the allocator once and link it into
# just the C++ drivers. ABC, the simulators and the Python bindings retain
# their normal allocators.
build_win64_allocator() {
    local src="$1" obj="$2"
    mkdir -p "$obj"
    gcc -O3 -DNDEBUG -Wno-attributes -I"$src/include" -c "$src/src/static.c" -o "$obj/mi.o"
    # The upstream C++ new/delete definitions belong in one translation unit.
    g++ -std=c++17 -O3 -DNDEBUG -I"$src/include" -x c++ -c - -o "$obj/new.o" \
        <<< '#include <mimalloc-new-delete.h>'
}

link_win64_allocator() {
    local tree="$1" target="$2"
    # Only the builder's private CMake copy is modified. Use CMake's path
    # handling for the object directory, including builds in paths with spaces.
    printf '\nset(fpga_driver "%s")\n' "$target" >> "$tree/CMakeLists.txt"
    cat >> "$tree/CMakeLists.txt" <<'CMAKE'
target_sources(${fpga_driver} PRIVATE "${FPGA_HEAP_DIR}/new.o" "${FPGA_HEAP_DIR}/mi.o")
target_link_options(${fpga_driver} PRIVATE -static-libstdc++)
CMAKE
}

check_win64_allocator() {
    # C++ objects must use the same new/delete across the driver, its STL
    # and Boost. Reject a build that imported a separate C++ runtime.
    local imports
    imports="$(objdump -p "$1")" || return 1
    if grep -Ei 'DLL Name: .*(libstdc\+\+|libboost_|libfmt)' <<< "$imports"; then
        echo "$1: unexpected shared C++ runtime with mimalloc" >&2
        return 1
    fi
}
