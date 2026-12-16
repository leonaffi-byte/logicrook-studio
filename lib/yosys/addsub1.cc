// addsub1: a Yosys pass (plugin) that turns P + x - y, P + x + y and P - x + y with 1-bit x, y into one $alu:
// the later 1-bit term goes into every carry stage (B = y, or {W{y}} for -y) and the other one becomes the carry-in.
// Yosys otherwise adds the two 1-bit terms first (a LUT) and then adds the result to P: one more logic level in front
// of the carry chain, where up/down counters (FIFO levels, credit counters) have their critical path.
// Run before alumacc: synth_ice40 -run :coarse; addsub1; synth_ice40 -run coarse:
// SPDX-License-Identifier: ISC

#include "kernel/sigtools.h"
#include "kernel/yosys.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct AddSub1Pass : public Pass
{
	AddSub1Pass() : Pass("addsub1", "merge P +/- x +/- y (1-bit x, y) into one $alu with carry-in") {}

	void help() override
	{
		log("\n");
		log("    addsub1 [selection]\n");
		log("\n");
		log("Turns P + x - y, P + x + y and P - x + y, with x and y 1-bit, into one $alu cell: y on B in every\n");
		log("bit (sign-extended for -y), x as carry-in. Run before alumacc.\n");
		log("\n");
	}

	// operand of a 1-bit unsigned term, or an empty SigSpec
	static SigSpec one_bit(Cell *c, IdString port)
	{
		SigSpec s = c->getPort(port);
		if (GetSize(s) != 1 || s.is_fully_const())
			return SigSpec();
		return s;
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		log_header(design, "Executing ADDSUB1 pass.\n");
		extra_args(args, 1, design);
		int merged = 0;
		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			// users of every bit (cell inputs and module outputs)
			dict<SigBit, int> users;
			dict<SigBit, Cell *> driver;
			for (auto wire : module->wires())
				if (wire->port_output)
					for (auto bit : sigmap(wire))
						users[bit]++;
			for (auto cell : module->cells())
				for (auto &conn : cell->connections()) {
					if (cell->input(conn.first))
						for (auto bit : sigmap(conn.second))
							users[bit]++;
					if (cell->output(conn.first))
						for (auto bit : sigmap(conn.second))
							driver[bit] = cell;
				}
			pool<Cell *> removed;
			for (auto c2 : module->selected_cells()) {
				if (!c2->type.in(ID($add), ID($sub)) || removed.count(c2))
					continue;
				if (c2->getParam(ID::A_SIGNED).as_bool() || c2->getParam(ID::B_SIGNED).as_bool())
					continue;
				int w = c2->getParam(ID::Y_WIDTH).as_int();
				// c2 = T op2 y, T driven only by c1 (for $add either side may be the 1-bit term)
				for (int side = 0; side < 2; side++) {
					if (side == 1 && c2->type != ID($add))
						break;
					SigSpec y = one_bit(c2, side ? ID::A : ID::B);
					SigSpec t = sigmap(c2->getPort(side ? ID::B : ID::A));
					if (y.empty() || GetSize(t) != w || !driver.count(t[0]))
						continue;
					Cell *c1 = driver.at(t[0]);
					if (c1 == c2 || removed.count(c1) || !c1->type.in(ID($add), ID($sub)) ||
					    c1->getParam(ID::A_SIGNED).as_bool() || c1->getParam(ID::B_SIGNED).as_bool() ||
					    sigmap(c1->getPort(ID::Y)) != t)
						continue;
					bool single = true;
					for (auto bit : t)
						single &= users[bit] == 1;
					if (!single)
						continue;
					// c1 = P op1 x
					SigSpec x, p;
					for (int s1 = 0; s1 < 2 && x.empty(); s1++) {
						if (s1 == 1 && c1->type != ID($add))
							break;
						x = one_bit(c1, s1 ? ID::A : ID::B);
						p = c1->getPort(s1 ? ID::B : ID::A);
					}
					if (x.empty() || GetSize(p) > w)
						continue;
					bool sub1 = c1->type == ID($sub), sub2 = c2->type == ID($sub);
					// P + x + y: B = y, CI = x;  P + x - y: B = {w{y}}, CI = x;  P - x + y: B = {w{x}}, CI = y
					// P - x - y: B = {(w-1){1'b1}, ~x} (= -1 - x mod 2^w), CI = ~y (= 1 - y) -> P - x - y mod 2^w
					SigSpec b, ci;
					if (!sub1 && !sub2) {
						b = y;
						b.extend_u0(w);
						ci = x;
					} else if (sub1 && sub2) {
						SigSpec nx = module->Not(NEW_ID, x[0]);
						SigSpec ny = module->Not(NEW_ID, y[0]);
						b = nx;
						if (w > 1)
							b.append(SigSpec(State::S1, w - 1));
						ci = ny;
					} else if (sub2) {
						b = SigSpec(y[0], w);
						ci = x;
					} else {
						b = SigSpec(x[0], w);
						ci = y;
					}
					p.extend_u0(w);
					Cell *alu = module->addCell(NEW_ID, ID($alu));
					alu->setParam(ID::A_SIGNED, 0);
					alu->setParam(ID::B_SIGNED, 0);
					alu->setParam(ID::A_WIDTH, w);
					alu->setParam(ID::B_WIDTH, w);
					alu->setParam(ID::Y_WIDTH, w);
					alu->setPort(ID::A, p);
					alu->setPort(ID::B, b);
					alu->setPort(ID::CI, ci);
					alu->setPort(ID::BI, State::S0);
					alu->setPort(ID::X, module->addWire(NEW_ID, w));
					alu->setPort(ID::CO, module->addWire(NEW_ID, w));
					alu->setPort(ID::Y, c2->getPort(ID::Y));
					log("  %s: %s %s %s %s %s -> %s\n", log_id(module), log_signal(p), sub1 ? "-" : "+",
					    log_signal(x), sub2 ? "-" : "+", log_signal(y), log_id(alu));
					removed.insert(c1);
					removed.insert(c2);
					merged++;
					break;
				}
			}
			for (auto c : removed)
				module->remove(c);
		}
		log("Merged %d adder pairs.\n", merged);
	}
} AddSub1Pass;

PRIVATE_NAMESPACE_END
