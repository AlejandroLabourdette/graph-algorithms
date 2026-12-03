"""Exact simplex method for small linear programs, in rational arithmetic."""

from fractions import Fraction


def maximize(
    objective: list[Fraction], rows: list[list[Fraction]], limits: list[Fraction]
) -> Fraction:
    """Maximum of `objective . x` subject to `rows . x <= limits` and `x >= 0`.

    Every limit must be non-negative, so that `x = 0` is a feasible starting point, and the
    program must be bounded. Bland's rule (the lowest index enters and leaves) guarantees that
    the method terminates.
    """
    if any(limit < 0 for limit in limits):
        raise ValueError("limits must be non-negative")
    variables, constraints = len(objective), len(rows)
    # One row per constraint with a slack variable, then the objective row; the last column holds
    # the right-hand side and, in the objective row, the value reached so far.
    tableau = [
        [*map(Fraction, row), *(Fraction(int(i == j)) for j in range(constraints)), Fraction(limit)]
        for i, (row, limit) in enumerate(zip(rows, limits, strict=True))
    ]
    tableau.append([*(-Fraction(c) for c in objective), *[Fraction(0)] * (constraints + 1)])
    basis = list(range(variables, variables + constraints))

    while True:
        costs = tableau[-1]
        entering = next((j for j in range(len(costs) - 1) if costs[j] < 0), None)
        if entering is None:
            return tableau[-1][-1]
        candidates = [
            (tableau[i][-1] / tableau[i][entering], basis[i], i)
            for i in range(constraints)
            if tableau[i][entering] > 0
        ]
        if not candidates:
            raise ValueError("the linear program is unbounded")
        _, _, leaving = min(candidates)

        pivot_row = tableau[leaving]
        pivot = pivot_row[entering]
        tableau[leaving] = pivot_row = [value / pivot for value in pivot_row]
        for i, row in enumerate(tableau):
            if i != leaving and row[entering] != 0:
                factor = row[entering]
                tableau[i] = [value - factor * p for value, p in zip(row, pivot_row, strict=True)]
        basis[leaving] = entering
