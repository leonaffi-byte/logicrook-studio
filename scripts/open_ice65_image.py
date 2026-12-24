# SPDX-License-Identifier: MPL-2.0
"""SiliconBlue bank serialization and strict image readback, MSB first."""
from binascii import crc_hqx
from collections import defaultdict


def require(ok, message):
    if not ok:
        raise ValueError(message)


def word(value):
    return value.to_bytes(2, "big")


class Geometry:
    def __init__(self, chip):
        self.x, self.y = chip["x"], chip["y"]
        self.columns = [18 if x in (0, self.x-1) else 42 if x in chip["bram"] else 54
                        for x in range(self.x)]
        self.offset = [sum(self.columns[:min(i, self.x-1-i)]) for i in range(self.x)]
        self.width = sum(self.columns[:self.x//2]) + 2
        self.height = self.y * 8
        self.rwidth = (self.y-2)*4

    def pack(self, tiles, clocks, ram):
        main = [bytearray(self.width*self.height//8) for _ in range(4)]
        bram = [bytearray(self.rwidth*32) for _ in range(4)]

        def put(buf, i):
            buf[i//8] |= 128 >> (i % 8)

        for (x, y), bits in tiles.items():
            bank = 2*(x >= self.x//2) + (y >= self.y//2)
            for bit in bits:
                f, b = divmod(bit, 64)
                require(f < 16 and b < self.columns[x], "Tile bit outside geometry")
                row = 16*y+f if not bank & 1 else 16*(self.y-y)-1-f
                col = self.offset[x] + (b if bank < 2 else self.columns[x]-1-b)
                put(main[bank], row*self.width+col)
        for bank, f, b in clocks:
            row = self.height-16 + (15-f if bank else f)
            put(main[bank], (row+1)*self.width-2+b)
        for (bank, frame, bit) in ram:
            put(bram[bank], frame*self.rwidth+bit)
        data = bytearray.fromhex("7eaa997e5100010592002062")
        data += word(self.width-1) + b"\x72" + word(self.height) + b"\x82\0\0"
        for bank, buf in enumerate(main):
            data += bytes([17, bank, 1, 1]) + buf + b"\0\0"
        data += b"\x62" + word(self.rwidth-1) + b"\x72\0\x80"
        for bank, buf in enumerate(bram):
            data += bytes([17, bank])
            for row in (0, 128):
                data += b"\x82" + word(row) + b"\x01\x03"
                data += buf[row*self.rwidth//8:(row+128)*self.rwidth//8] + b"\0\0"
        data += b"\x22"
        data += word(crc_hqx(data[8:], 65535)) + b"\x01\x06\0"
        return bytes(data)

    def unpack(self, data):
        """Parse commands, including bank boundaries, without consulting the route."""
        require(data[:8] == bytes.fromhex("7eaa997e51000105"), "Bad preamble or speed")
        pos = 8
        tiles, clocks, ram = defaultdict(set), set(), set()
        columns = [(x, bit) for x, width in enumerate(self.columns[:self.x//2])
                   for bit in range(width)]

        def take(size):
            nonlocal pos
            pos += size
            require(pos <= len(data), "Truncated image")
            return data[pos-size:pos]

        def command(op, value):
            require(take(1)[0] == op and int.from_bytes(take(op & 15), "big") == value,
                    f"Unexpected command/operand at byte {pos}")

        def payload(width, height):
            for index, byte in enumerate(take(width*height//8)):
                while byte:
                    shift = byte.bit_length()-1
                    yield divmod(index*8+7-shift, width)
                    byte ^= 1 << shift
            require(take(2) == bytes(2), "Bad bank trailer")

        command(0x92, 32)
        command(0x62, self.width-1)
        command(0x72, self.height)
        command(0x82, 0)
        for bank in range(4):
            command(0x11, bank)
            command(1, 1)
            for row, col in payload(self.width, self.height):
                if col >= len(columns):
                    require(bank < 2 and row >= self.height-16, "Unexpected non-tile bit")
                    clocks.add((bank, (15-row%16) if bank else row%16, col-len(columns)))
                    continue
                x, b = columns[col]
                if bank >= 2:
                    x = self.x-1-x
                    b = self.columns[x]-1-b
                y, f = divmod(row, 16)
                if bank % 2:
                    y, f = self.y-1-y, 15-f
                tiles[x, y].add(f*64+b)
        command(0x62, self.rwidth-1)
        command(0x72, 128)
        for bank in range(4):
            command(0x11, bank)
            for start in (0, 128):
                command(0x82, start)
                command(1, 3)
                for row, col in payload(self.rwidth, 128):
                    ram.add((bank, start+row, col))
        require(take(1) == b"\x22" and crc_hqx(data[8:pos], 65535) == int.from_bytes(take(2), "big"),
                "Incorrect configuration CRC")
        require(take(3) == b"\x01\x06\0" and pos == len(data), "Missing wakeup or extra bytes")
        return tiles, clocks, ram
