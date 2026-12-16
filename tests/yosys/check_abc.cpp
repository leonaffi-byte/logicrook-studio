// Regression test for the ABC submodule used by the Windows backend.
// Compile with the same ABC_NAMESPACE and platform flags as libyosys-abc.
#include "opt/dar/darInt.h"
#include "sat/bsat/satSolver.h"

ABC_NAMESPACE_USING_NAMESPACE

static void check(bool ok, const char *what, int index)
{
    if (!ok) {
        fprintf(stderr, "%s failed at %d\n", what, index);
        exit(1);
    }
}

static void check_tables(const char *output)
{
    unsigned short *canon;
    char *phase, *permutation;
    unsigned char *classes;
    Dar_Truth4VarNPN(&canon, &phase, &permutation, &classes);
    const int count = 1 << 16;
    FILE *file = fopen(output, "wb");
    check(file != nullptr, "open", 0);
    check(fwrite(canon, sizeof(*canon), count, file) == count, "canonical functions", 0);
    check(fwrite(phase, 1, count, file) == count, "phases", 0);
    check(fwrite(permutation, 1, count, file) == count, "permutations", 0);
    check(fwrite(classes, 1, count, file) == count, "classes", 0);
    check(fclose(file) == 0, "close", 0);
    ABC_FREE(canon);
    ABC_FREE(phase);
    ABC_FREE(permutation);
    ABC_FREE(classes);
}

// Each clause x[i-1] -> x[i] grows the solver by one variable. Check both
// outcomes with assumptions, then check the model after crossing each limit.
static void check_chain(sat_solver *s, int n)
{
    sat_solver_setnvars(s, 1);
    for (int i = 1; i < n; ++i) {
        lit edge[] = {toLitCond(i - 1, 1), toLitCond(i, 0)};
        check(sat_solver_addclause(s, edge, edge + 2), "implication", i);
    }
    lit assumptions[] = {toLitCond(0, 0), toLitCond(n - 1, 1)};
    check(sat_solver_solve(s, assumptions, assumptions + 2, 0, 0, 0, 0) == l_False, "UNSAT", n);
    check(sat_solver_solve(s, assumptions, assumptions + 1, 0, 0, 0, 0) == l_True, "SAT", n);
    for (int i = 0; i < n; ++i)
        check(sat_solver_var_value(s, i) == 1, "model", i);
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "Usage: check_abc OUTPUT.bin\n");
        return 2;
    }
    check_tables(argv[1]);
    sat_solver *solver = sat_solver_new();
    const int sizes[] = {4096, 4097, 8194, 65537, 131100, 23, 50001};
    for (int n : sizes) {
        check_chain(solver, n);
        sat_solver_restart(solver);
    }
    sat_solver_delete(solver);
    return 0;
}
