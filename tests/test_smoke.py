from ortools.sat.python import cp_model

import shaadi


def test_package_imports():
    assert shaadi.__version__


def test_cpsat_is_deterministic_on_a_toy_model():
    """Same model, same seed, single worker -> same solution every time."""
    def solve():
        m = cp_model.CpModel()
        x = [m.NewBoolVar(f"x{i}") for i in range(12)]
        m.Add(sum(x) == 6)
        m.Maximize(sum((i * 7 % 5) * v for i, v in enumerate(x)))
        s = cp_model.CpSolver()
        s.parameters.num_workers = 1
        s.parameters.random_seed = 1
        s.parameters.max_deterministic_time = 5
        assert s.Solve(m) == cp_model.OPTIMAL
        return tuple(s.Value(v) for v in x)

    assert len({solve() for _ in range(5)}) == 1
