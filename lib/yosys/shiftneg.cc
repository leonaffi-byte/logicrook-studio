// shiftneg: a Yosys pass (plugin) that turns $shift(A, -x) with a non-negative x into $shl(A, x).
// The Verilog front end writes a dynamic bit select, a[i] <= d, as a shift of d and of a mask by -(i - lsb): a signed
// $shift whose amount comes from a $neg. Nothing removes the negation, so i goes through a carry chain (or LUTs)
// before it reaches the decoder: on a 16-bit shift register FIFO one more stretch of logic on the critical path.
// For x >= 0, $shift(A, -x) shifts left by x, which is $shl(A, x) by definition.
// Run after opt_expr (which folds the front end's i - 0) and before alumacc: synth_ice40 -run :coarse; opt_expr;
// wreduce; shiftneg; synth_ice40 -run coarse:
// SPDX-License-Identifier: ISC

#include "kernel/sigtools.h"
#include "kernel/yosys.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct ShiftNegPass : public Pass
{
	ShiftNegPass() : Pass("shiftneg", "turn $shift(A, -x), x >= 0, into $shl(A, x)") {}

	void help() override
	{
		log("\n");
		log("    shiftneg [selection]\n");
		log("\n");
		log("Replaces every $shift with a signed amount driven by a $neg of a value known to be\n");
		log("non-negative (zero-extended, or signed with a constant 0 as its top bit) by $shl of that value.\n");
		log("The $neg is left for opt_clean.\n");
		log("\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		log_header(design, "Executing SHIFTNEG pass.\n");
		extra_args(args, 1, design);
		int replaced = 0;
		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			dict<SigBit, Cell *> neg_of;
			for (auto cell : module->cells())
				if (cell->type == ID($neg))
					for (auto bit : sigmap(cell->getPort(ID::Y)))
						neg_of[bit] = cell;
			std::vector<Cell *> shifts;
			for (auto cell : module->selected_cells())
				if (cell->type == ID($shift) && cell->getParam(ID::B_SIGNED).as_bool())
					shifts.push_back(cell);
			for (auto cell : shifts) {
				SigSpec b = sigmap(cell->getPort(ID::B));
				if (!neg_of.count(b[0]))
					continue;
				Cell *neg = neg_of.at(b[0]);
				// the amount must be the whole output of the $neg
				if (sigmap(neg->getPort(ID::Y)) != b)
					continue;
				SigSpec x = sigmap(neg->getPort(ID::A));
				if (GetSize(x) == 0)
					continue;
				// a signed operand must have a constant 0 on top, an unsigned one is non-negative anyway
				if (neg->getParam(ID::A_SIGNED).as_bool() && x[GetSize(x) - 1] != State::S0)
					continue;
				while (GetSize(x) > 0 && x[GetSize(x) - 1] == State::S0)
					x.remove(GetSize(x) - 1);
				// -x must fit the signed amount, otherwise the shift's direction is not what it looks like
				if (GetSize(x) == 0 || GetSize(x) >= GetSize(b))
					continue;
				log("  %s: %s by -%s -> $shl\n", log_id(module), log_id(cell), log_signal(x));
				Cell *shl = module->addCell(NEW_ID, ID($shl));
				shl->setParam(ID::A_SIGNED, cell->getParam(ID::A_SIGNED));
				shl->setParam(ID::B_SIGNED, 0);
				shl->setParam(ID::A_WIDTH, cell->getParam(ID::A_WIDTH));
				shl->setParam(ID::B_WIDTH, GetSize(x));
				shl->setParam(ID::Y_WIDTH, cell->getParam(ID::Y_WIDTH));
				shl->setPort(ID::A, cell->getPort(ID::A));
				shl->setPort(ID::B, x);
				shl->setPort(ID::Y, cell->getPort(ID::Y));
				module->remove(cell);
				replaced++;
			}
		}
		log("Replaced %d shifts.\n", replaced);
	}
} ShiftNegPass;

PRIVATE_NAMESPACE_END
