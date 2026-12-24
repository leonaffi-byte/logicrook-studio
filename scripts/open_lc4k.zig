// Fixed data-only interface to Zig-LC4k. The front end never compiles user text.
// Run in a private directory. Read "netlist", emit "image.jed", then decode
// the saved JEDEC back to physical pad / feedback equations on stderr.
const std = @import("std");
const lc = @import("lc4k");
const print = std.debug.print;
const Tokens = std.mem.TokenIterator(u8, .any);
const Alloc = std.mem.Allocator;

fn token(t: *Tokens) ![]const u8 {
    return t.next() orelse error.Truncated;
}
fn count(t: *Tokens) !usize {
    return std.fmt.parseUnsigned(usize, try token(t), 10);
}
fn same(a: []const u8, b: []const u8) bool {
    return std.mem.eql(u8, a, b);
}
fn check(errors: anytype) !void {
    if (errors.len > 0) {
        for (errors[0..@min(8, errors.len)]) |e| print("{s}: {s}\n", .{ @errorName(e.err), e.details });
        return error.ConfigurationFailed;
    }
}

fn pad(comptime C: type, id: []const u8) !C.Pin {
    for (&C.all_pins) |p| if (p.info.signal_index != null and same(p.info.id, id)) return p;
    return error.UnknownPad;
}

fn term(comptime C: type, alloc: Alloc, t: *Tokens) !C.PT {
    const factors = try alloc.alloc(C.F, try count(t));
    for (factors) |*f| {
        const s = try token(t);
        if (s.len < 3) return error.InvalidLiteral;
        const p = try pad(C, s[2..]);
        const sig = switch (s[1]) {
            'p' => p.pad(),
            'q' => if (p.info.mc() != null) p.fb() else return error.NoFeedback,
            else => return error.InvalidSource,
        };
        f.* = switch (s[0]) {
            '+' => .{ .when_high = sig },
            '-' => .{ .when_low = sig },
            else => return error.InvalidSign,
        };
    }
    return .{ .factors = factors };
}

fn describe(comptime C: type, pt: C.PT) !void {
    print(" [", .{});
    for (pt.factors) |f| {
        switch (f) {
            .always => {},
            .never => print(" 0", .{}),
            .when_high, .when_low => |sig| {
                const sign: u8 = if (f == .when_high) '+' else '-';
                for (&C.all_pins) |p| {
                    if (p.info.signal_index == null) continue;
                    if (p.pad() == sig) {
                        print(" {c}p{s}", .{ sign, p.info.id });
                        break;
                    }
                    if (p.info.mc() != null and p.fb() == sig) {
                        print(" {c}q{s}", .{ sign, p.info.id });
                        break;
                    }
                } else return error.UnknownFeedback;
            },
        }
    }
    print(" ]", .{});
}

fn readback(comptime C: type, chip: *const C) !void {
    for (&C.all_pins) |p| {
        const ref = p.info.mc() orelse continue;
        const m = chip.mc_const(ref);
        if (m.output.oe == .input_only and m.func == .combinational) continue;
        var clock: []const u8 = "-";
        if (m.func == .d_ff) {
            const reg = m.func.d_ff;
            const g = &chip.glb[ref.glb];
            if (reg.init_state != 0 or reg.async_source != .none or reg.ce != .always_active or
                reg.init_source != .shared_pt_init or !g.shared_pt_init.is_never()) return error.RegisterControl;
            const index: usize = switch (reg.clock) {
                .bclock0 => if (g.bclock0 == .clk0_pos) 0 else return error.Clock,
                .bclock1 => if (g.bclock1 == .clk1_pos) 1 else return error.Clock,
                .bclock2 => if (g.bclock2 == .clk2_pos) 2 else return error.Clock,
                .bclock3 => if (g.bclock3 == .clk3_pos) 3 else return error.Clock,
                else => return error.Clock,
            };
            for (&C.clock_pins) |cp| {
                if (cp.info.func.clock == index) {
                    clock = cp.info.id;
                    break;
                }
            } else return error.Clock;
        } else if (m.func != .combinational) return error.Storage;
        if (m.output.oe != .input_only and m.output.output_routing().to_absolute(ref) != p.fb()) return error.OutputRoute;
        if (C.Device.family != .zero_power_enhanced and m.output.routing != .same_as_oe and m.output.routing != .self) return error.Bypass;
        print("pad {s} {s} {s}", .{ p.info.id, clock, @tagName(m.output.oe) });
        switch (m.output.oe) {
            .input_only, .output_only => {},
            .from_orm_active_high => try describe(C, m.pt4_oe orelse return error.NoEnable),
            else => return error.UnexpectedOE,
        }
        switch (m.logic) {
            .sum => |s| {
                print(" {s}", .{@tagName(s.polarity)});
                for (s.sum) |pt| try describe(C, pt);
            },
            .pt0 => |s| {
                print(" {s}", .{@tagName(s.polarity)});
                try describe(C, s.pt);
            },
            else => return error.Logic,
        }
        print("\n", .{});
    }
}

fn build(comptime C: type, init: std.process.Init, t: *Tokens) !void {
    const alloc = init.arena.allocator();
    var chip = C{};
    while (t.next()) |id| {
        const p = try pad(C, id);
        const m = chip.mc(p.info.mc() orelse return error.NoMacrocell);
        const clk = try token(t);
        if (!same(clk, "-")) {
            const cp = try pad(C, clk);
            if (cp.info.func != .clock) return error.NoClock;
            m.func = .{ .d_ff = .{ .clock = switch (cp.info.func.clock) {
                0 => .bclock0,
                1 => .bclock1,
                2 => .bclock2,
                3 => .bclock3,
                else => return error.NoClock,
            } } };
        }
        switch (try count(t)) {
            0 => m.output.oe = .input_only,
            1 => m.output.oe = .output_only,
            2 => {
                m.output.oe = .from_orm_active_high;
                m.pt4_oe = try term(C, alloc, t);
            },
            else => return error.Enable,
        }
        const invert = try count(t);
        const terms = try alloc.alloc(C.PT, try count(t));
        for (terms) |*pt| pt.* = try term(C, alloc, t);
        m.logic = .{ .sum = .{ .sum = terms, .polarity = if (invert == 1) .negative else .positive } };
    }
    const result = try chip.assemble(alloc, .{});
    try check(result.errors.items);
    try C.write_jed_file(init.io, result.jedec, "image.jed", .{});
    const saved = try C.parse_jed_file(init.io, "image.jed", alloc);
    const decoded = try C.disassemble(alloc, saved);
    try check(decoded.errors.items);
    try readback(C, &decoded.config);
}

pub fn main(init: std.process.Init) !void {
    const contents = try std.Io.Dir.cwd().readFileAlloc(init.io, "netlist", init.arena.allocator(), .limited(1_000_000));
    var t = std.mem.tokenizeAny(u8, contents, " \t\r\n");
    const name = try token(&t);
    @setEvalBranchQuota(100_000);
    inline for (@typeInfo(lc.Device_Type).@"enum".field_names) |field| {
        if (comptime std.mem.indexOf(u8, field, "BMC") == null) {
            if (same(name, field)) return build(lc.Chip_Config(@field(lc.Device_Type, field)), init, &t);
        }
    }
    return error.UnknownDevice;
}
