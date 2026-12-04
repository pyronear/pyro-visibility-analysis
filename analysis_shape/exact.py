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
    maximise  w . y_main + 0.01 w . y_other

A group k gathers the zone cells seen by exactly the same candidates with the
same baseline count b_k (0, 1 or 2+): they are interchangeable, so one variable
and a weight w_k (their number) replace them all. On a forest zone at 20 m,
227 000 cells became about 6 000 groups and each N solved in under a minute.
The other criterion breaks ties with a weight of 0.01, as coverage breaks the
greedy's ties.

On a test département, 60 candidates, 12 to 20 sites added, triangulation of
the zone came out 0 to 0.5 point above greedy plus swaps, each optimum proven.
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
    before it could prove the optimum (the list is then the best found).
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

    base = np.zeros(zone.shape, dtype=np.uint8)
    for mask in baseline_masks:
        base += mask[::step, ::step]
    base = np.minimum(base[zone], 2)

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

    main, other = (1, 2) if criterion == "couverture" else (2, 1)
    w = weights / max(weights.sum(), 1)
    gain = {main: w, other: 0.01 * w}
    nx = len(names)
    cost = -np.concatenate([np.zeros(nx), gain[1], gain[2]])
    A, eye, zero = csr_matrix(sees), identity(k, format="csr"), csr_matrix((k, k))
    constraints = [
        LinearConstraint(hstack([-A, eye, zero]), -np.inf, b),       # y1 <= b + sum x
        LinearConstraint(hstack([-A, zero, 2 * eye]), -np.inf, b),   # 2 y2 <= b + sum x
        LinearConstraint(np.r_[np.ones(nx), np.zeros(2 * k)][None], n, n),
    ]
    if max_operateurs is not None and categories is not None:
        paid = np.array([categories.get(m) not in FREE_CATEGORIES for m in names], float)
        constraints.append(
            LinearConstraint(np.r_[paid, np.zeros(2 * k)][None], 0, max_operateurs))

    start = time.time()
    result = milp(cost, constraints=constraints, bounds=Bounds(0, 1),
                  integrality=np.r_[np.ones(nx), np.zeros(k), np.ones(k)],
                  options={"time_limit": time_limit, "mip_rel_gap": 1e-4})
    if result.x is None:
        raise RuntimeError(f"exact selection failed: {result.message}")
    picked = [m for m, v in zip(names, result.x[:nx]) if v > 0.5]
    counts = b + sees @ (result.x[:nx] > 0.5)
    # Cells left out above still count when the baseline alone reaches them.
    reached = (int(weights[counts >= main].sum())
               + int((base[~useful] >= main).sum())) * step * step
    # status 0: optimal within mip_rel_gap; 1: time or iteration limit.
    print(f"      exact: {k} cell groups, step {step}, "
          f"{time.time() - start:.0f} s, {'proven optimal' if result.status == 0 else result.message}")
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
    print("exact self-check ok")
