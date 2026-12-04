"""Exact selection of N camera sites, as an integer linear programme.

The greedy (`selection.greedy_pick`) adds, at each step, the site that adds the
most right now. For triangulation that is myopic: two middling sites that see
the same valley together can beat the best single site plus any other, and the
greedy never weighs that pair. This module solves the same question exactly —
which N sites, added to the baseline, maximise the zone area seen by at least
one (coverage) or two (triangulation) cameras — with the HiGHS solver shipped
in scipy. It is the backup coverage problem of the location literature (Hogan
& ReVelle, 1986).

    x_i  = 1 if site i is picked (binary), sum x_i = N
    y1_k = group k seen by >= 1 camera:     y1_k <= b_k + sum_{i sees k} x_i
    y2_k = group k seen by >= 2 (binary): 2 y2_k <= b_k + sum_{i sees k} x_i
    maximise  w . y_main + w . y_other / (sum w + 1)

A group k gathers the zone cells seen by exactly the same candidates with the
same baseline count b_k (0, 1 or 2+): they are interchangeable, so one variable
and a weight w_k (their number) replace them all. On a forest zone at 20 m,
227 000 cells became about 6 000 groups and each N solved in under a minute.
The other criterion only breaks ties, as coverage breaks the greedy's ties: all
its cells together weigh less than one cell of the main criterion.

On a test département, 56 candidates and 4 sites in place, triangulation of a
forest zone came out 13 to 16 points above the greedy for 4 to 12 added sites,
under 1 point from 14 on; coverage, 0.2 point at most. Each optimum proven.
"""

import time

import numpy as np

from analysis_shape.selection import CRITERIA, FREE_CATEGORIES, WindowedMask

# ponytail: above ~2 M zone cells the grouping and the solve slow down; the
# zone is subsampled to stay under it. A pool of thousands of candidates
# (a whole ANFR register) is out of reach: shortlist it with the greedy first.
MAX_CELLS = 2_000_000


def _full(mask, shape):
    """A candidate mask as a full boolean array of the zone grid."""
    if not isinstance(mask, WindowedMask):
        return mask
    full = np.zeros(shape, dtype=bool)
    full[mask.rows, mask.cols] = mask.data
    return full


def exact_pick(candidates, zone_mask, n, baseline_masks=(), criterion="couverture",
               categories=None, max_operateurs=None, time_limit=600, step=None):
    """The n candidates that, added to the baseline, maximise `criterion`.

    `candidates` maps a name to a boolean mask (full or WindowedMask) on the
    zone grid. Returns (names, cells_reached, proven): names in candidate order;
    cells_reached under `criterion`, on the subsampled grid but scaled back to
    full-grid cells; proven is False when the time limit stopped the solver
    before it could prove the optimum to 0.01 % (the list is then the best
    found). Fewer than n names come back when the cap allows fewer,
    or when fewer add anything.
    `step` subsamples the grid (every step-th row and column); by default the
    smallest step keeping the zone under MAX_CELLS.
    """
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csr_matrix, hstack, identity

    if criterion not in CRITERIA:
        raise ValueError(f"criterion must be one of {CRITERIA}, got {criterion!r}")
    if step is None:
        step = max(1, int(np.ceil(np.sqrt(zone_mask.sum() / MAX_CELLS))))
    zone = zone_mask[::step, ::step]
    names = list(candidates)
    n = min(int(n), len(names))
    capped = max_operateurs is not None and categories is not None
    if capped:
        paid = np.array([categories.get(m) not in FREE_CATEGORIES for m in names], float)
        # Asking for more sites than the cap allows would make the model
        # infeasible: return fewer, as the greedy does.
        n = min(n, int(len(names) - paid.sum()) + max_operateurs)
    main = 1 if criterion == "couverture" else 2

    base = np.zeros(zone.shape, dtype=np.uint8)
    for mask in baseline_masks:
        base += mask[::step, ::step]
    base = np.minimum(base[zone], 2)
    if n <= 0:
        return [], int((base >= main).sum()) * step * step, True

    # One bit per candidate, per zone cell: 8× smaller than a boolean matrix.
    bits = np.zeros((int(zone.sum()), (len(names) + 7) // 8), dtype=np.uint8)
    for i, name in enumerate(names):
        seen = _full(candidates[name], zone_mask.shape)[::step, ::step][zone]
        bits[seen, i // 8] |= np.uint8(1 << (7 - i % 8))
    # Cells no candidate sees score the same whatever the pick: leave them out.
    useful = bits.any(axis=1)
    rows = np.column_stack([base[useful], bits[useful]])
    groups, weights = np.unique(rows, axis=0, return_counts=True)
    sees = np.unpackbits(groups[:, 1:], axis=1, count=len(names)).astype(float)
    b = groups[:, 0].astype(float)
    k = len(groups)

    # Lexicographic: the other criterion, all cells together, weighs less than
    # one cell of the main one, so it only ever breaks ties.
    gain = {main: weights.astype(float), 3 - main: weights / (weights.sum() + 1)}
    nx = len(names)
    cost = -np.concatenate([np.zeros(nx), gain[1], gain[2]])
    A, eye, zero = csr_matrix(sees), identity(k, format="csr"), csr_matrix((k, k))
    constraints = [
        LinearConstraint(hstack([-A, eye, zero]), -np.inf, b),       # y1 <= b + sum x
        LinearConstraint(hstack([-A, zero, 2 * eye]), -np.inf, b),   # 2 y2 <= b + sum x
        LinearConstraint(np.r_[np.ones(nx), np.zeros(2 * k)][None], n, n),
    ]
    if capped:
        constraints.append(
            LinearConstraint(np.r_[paid, np.zeros(2 * k)][None], 0, max_operateurs))

    start = time.time()
    result = milp(cost, constraints=constraints, bounds=Bounds(0, 1),
                  integrality=np.r_[np.ones(nx), np.zeros(k), np.ones(k)],
                  options={"time_limit": time_limit, "mip_rel_gap": 1e-4})
    if result.x is None:
        raise RuntimeError(f"exact selection failed: {result.message}")
    x = result.x[:nx] > 0.5

    def score(x):
        counts = b + sees @ x
        return weights[counts >= 1].sum(), weights[counts >= 2].sum()

    # The model picks exactly n: a site that adds nothing, on either criterion,
    # can fill the quota. Drop it, as the greedy stops rather than pad its list.
    best = score(x)
    for i in np.flatnonzero(x):
        x[i] = False
        x[i] = score(x) != best
    picked = [m for m, keep in zip(names, x) if keep]
    counts = b + sees @ x
    # Cells left out above still count when the baseline alone reaches them.
    reached = (int(weights[counts >= main].sum())
               + int((base[~useful] >= main).sum())) * step * step
    # status 0: optimal within mip_rel_gap (0.01 %); 1: time or iteration limit.
    print(f"      exact: {k} cell groups, step {step}, {time.time() - start:.0f} s, "
          f"{'optimal (to 0.01 %)' if result.status == 0 else result.message}")
    return picked, reached, result.status == 0


if __name__ == "__main__":
    # Self-check against brute force on a small random instance, with and
    # without a baseline and a cap: the exact pick must match the best
    # combination on the main criterion, and never fall below the greedy.
    from itertools import combinations

    from analysis_shape.selection import greedy_pick

    rng = np.random.default_rng(0)
    zone = np.zeros((40, 50), dtype=bool)
    zone[5:35, 5:45] = True
    masks = {f"s{i}": rng.random(zone.shape) < 0.25 for i in range(9)}
    cats = {f"s{i}": "public" if i % 2 else "operateur" for i in range(9)}

    def score(sel, baseline, threshold):
        c = sum((masks[s] for s in sel), np.zeros(zone.shape, int)) + sum(baseline, 0)
        return int(((c >= threshold) & zone).sum())

    for baseline in ([], [rng.random(zone.shape) < 0.3]):
        for criterion, threshold in (("couverture", 1), ("triangulation", 2)):
            for cap in (None, 1):
                pool = [c for c in combinations(masks, 3)
                        if cap is None or sum(cats[s] == "operateur" for s in c) <= cap]
                best = max(score(c, baseline, threshold) for c in pool)
                sel, reached, proven = exact_pick(
                    masks, zone, 3, baseline, criterion,
                    categories=cats, max_operateurs=cap, step=1)
                assert proven and len(sel) == 3, (criterion, cap, sel)
                assert score(sel, baseline, threshold) == best == reached, (criterion, cap)
                greedy = [m for m, _, _ in greedy_pick(
                    masks, zone, baseline, picks=3, criterion=criterion,
                    categories=cats, max_operateurs=cap)]
                assert score(greedy, baseline, threshold) <= best
    # The tie-break must never cost a cell of the main criterion: A and C see
    # the same 200 cells, B one other cell; A+B covers 201, A+C only 200.
    z = np.ones((1, 201), dtype=bool)
    a, bb = z.copy(), z.copy()
    a[0, 200] = False
    bb[0, :200] = False
    sel, reached, _ = exact_pick({"A": a, "B": bb, "C": a.copy()}, z, 2, step=1)
    assert reached == 201 and "B" in sel, sel
    # A cap leaving fewer selectable sites than asked returns fewer, no error.
    sel, _, _ = exact_pick({"pub": a, "op": bb}, z, 2, categories={"pub": "public"},
                           max_operateurs=0, step=1)
    assert sel == ["pub"], sel
    # A site that adds nothing is not picked to fill the quota.
    sel, _, _ = exact_pick({"A": a, "E": np.zeros_like(z)}, z, 2, step=1)
    assert sel == ["A"], sel
    # An empty pool returns the baseline alone.
    assert exact_pick({}, z, 3, [a], step=1) == ([], 200, True)
    print("exact self-check ok")
