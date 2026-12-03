from fractions import Fraction

import pytest

from graph_algorithms.simplex import maximize


def fractions(*values: int | str) -> list[Fraction]:
    return [Fraction(value) for value in values]


def test_maximum_at_a_vertex_of_the_feasible_region():
    # max 3x + 2y with x + y <= 4, x + 3y <= 6, x <= 3: reached at (3, 1).
    rows = [fractions(1, 1), fractions(1, 3), fractions(1, 0)]

    assert maximize(fractions(3, 2), rows, fractions(4, 6, 3)) == 11


def test_maximum_is_exact_with_fractional_vertices():
    # max x + y with 2x + y <= 1, x + 2y <= 1: reached at (1/3, 1/3).
    rows = [fractions(2, 1), fractions(1, 2)]

    assert maximize(fractions(1, 1), rows, fractions(1, 1)) == Fraction(2, 3)


def test_degenerate_program_terminates():
    # Every constraint passes through the origin except the box; Bland's rule avoids cycling.
    rows = [
        fractions(1, -1, 0),
        fractions(-1, 1, 0),
        fractions(0, 1, -1),
        *[fractions(*(int(i == j) for j in range(3))) for i in range(3)],
    ]

    assert maximize(fractions(1, 1, 1), rows, fractions(0, 0, 0, 1, 1, 1)) == 3


def test_origin_is_optimal_when_every_direction_loses():
    assert maximize(fractions(-1, -2), [fractions(1, 1)], fractions(5)) == 0


def test_unbounded_program_is_rejected():
    with pytest.raises(ValueError, match="unbounded"):
        maximize(fractions(1), [fractions(-1)], fractions(0))


def test_negative_limits_are_rejected():
    with pytest.raises(ValueError, match="non-negative"):
        maximize(fractions(1), [fractions(1)], fractions(-1))
