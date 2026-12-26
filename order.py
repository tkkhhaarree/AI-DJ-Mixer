"""Order songs the way a DJ might, using simple rules on our analysis.

Every possible transition A -> B gets a cost (lower = smoother):
  - tempo:  how far apart the BPMs are (DJs stretch up to about 6%),
            plus an extra cost for slowing down (sets tend to build)
  - key:    distance on the Camelot wheel (same, +-1 or relative = free)
  - energy: how big the jump in energy score is

Then a local search looks for the order with the lowest total cost.

The script also checks the rules against Armin's real order: how his order
scores compared with random shuffles, and how close our order is to his.

Run:  .venv\\Scripts\\python order.py
"""

import csv
import json
import random
from pathlib import Path

ROOT = Path(__file__).parent
TRACKLIST = ROOT / "data" / "tracklists" / "asot_ibiza_2026.csv"
CACHE_FILE = ROOT / "cache" / "analysis.json"

MAX_STRETCH_PCT = 6.0  # tempo change a DJ can hide by stretching
DROP_FREE_PCT = 1.0  # slowing down by less than this costs nothing extra
W_TEMPO = 1.0
W_TEMPO_DROP = 4.0
W_KEY = 1.0
W_ENERGY = 1.0
SEARCH_RESTARTS = 20
SEARCH_STEPS = 20000
RANDOM_BASELINES = 2000
SEED = 1


def parse_camelot(code: str) -> tuple[int, str]:
    return int(code[:-1]), code[-1]


def key_cost(a: str, b: str) -> float:
    """0 for the classic harmonic moves, 0.5 for a near miss, 1 for a clash."""
    (na, la), (nb, lb) = parse_camelot(a), parse_camelot(b)
    steps = min((nb - na) % 12, (na - nb) % 12)
    if la == lb:
        if steps <= 1:  # same key or one step round the wheel
            return 0.0
        if steps == 2:  # "energy boost" move, used but riskier
            return 0.5
    else:
        if steps == 0:  # relative major/minor (8A <-> 8B)
            return 0.0
        if steps == 1:  # diagonal move
            return 0.5
    return 1.0


def tempo_cost(a: float, b: float) -> float:
    pct = (b - a) / a * 100
    cost = min((abs(pct) / MAX_STRETCH_PCT) ** 2, 4.0)
    if pct < -DROP_FREE_PCT:
        cost += W_TEMPO_DROP * (-pct - DROP_FREE_PCT) / MAX_STRETCH_PCT
    return cost


def transition_cost(a: dict, b: dict) -> float:
    return (
        W_TEMPO * tempo_cost(a["bpm"], b["bpm"])
        + W_KEY * key_cost(a["camelot"], b["camelot"])
        + W_ENERGY * abs(b["energy"] - a["energy"])
    )


def order_cost(order: list[int], cost: list[list[float]]) -> float:
    return sum(cost[a][b] for a, b in zip(order, order[1:]))


def search(cost: list[list[float]], rng: random.Random) -> list[int]:
    """Greedy start plus random moves (move one song / reverse a stretch),
    keeping any move that doesn't make the total worse. Several restarts."""
    n = len(cost)
    best, best_cost = None, float("inf")
    for _ in range(SEARCH_RESTARTS):
        # greedy: start somewhere, always go to the cheapest unused song
        order = [rng.randrange(n)]
        left = set(range(n)) - {order[0]}
        while left:
            nxt = min(left, key=lambda j: cost[order[-1]][j])
            order.append(nxt)
            left.remove(nxt)
        current = order_cost(order, cost)
        for _ in range(SEARCH_STEPS):
            i, j = sorted(rng.sample(range(n), 2))
            cand = order[:]
            if rng.random() < 0.5:
                cand[i : j + 1] = reversed(cand[i : j + 1])
            else:
                cand.insert(j, cand.pop(i))
            c = order_cost(cand, cost)
            if c <= current:
                order, current = cand, c
        if current < best_cost:
            best, best_cost = order, current
    return best


def adjacent_pairs(order: list[int]) -> set[frozenset]:
    return {frozenset(p) for p in zip(order, order[1:])}


def spearman(order_a: list[int], order_b: list[int]) -> float:
    """Rank correlation of positions: 1 = same order, -1 = reversed."""
    n = len(order_a)
    pos_b = {s: i for i, s in enumerate(order_b)}
    d2 = sum((i - pos_b[s]) ** 2 for i, s in enumerate(order_a))
    return 1 - 6 * d2 / (n * (n * n - 1))


def describe(order: list[int], songs: list[dict], cost: list[list[float]]) -> None:
    print(f"{'set#':>4} {'bpm':>6} {'key':>4} {'energy':>6} {'cost':>5}  track")
    for k, i in enumerate(order):
        s = songs[i]
        c = f"{cost[order[k - 1]][i]:5.2f}" if k else "    -"
        print(f"{s['position']:>4} {s['bpm']:6.1f} {s['camelot']:>4} {s['energy']:6.2f} {c}  {s['artist']} – {s['title']}")


def main() -> None:
    analysis = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    with TRACKLIST.open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["file"]]
    songs = [{**r, **analysis[r["file"]]} for r in rows]  # in Armin's order
    n = len(songs)
    cost = [[transition_cost(a, b) if a is not b else 0.0 for b in songs] for a in songs]
    rng = random.Random(SEED)

    armin = list(range(n))
    armin_cost = order_cost(armin, cost)
    shuffles = []
    for _ in range(RANDOM_BASELINES):
        o = armin[:]
        rng.shuffle(o)
        shuffles.append(order_cost(o, cost))
    shuffles.sort()
    better_than = sum(c > armin_cost for c in shuffles) / len(shuffles)

    ours = search(cost, rng)
    ours_cost = order_cost(ours, cost)
    rho = spearman(armin, ours)
    shared = len(adjacent_pairs(armin) & adjacent_pairs(ours))

    # how often Armin's own transitions follow each rule
    steps = list(zip(songs, songs[1:]))
    in_tempo = sum(abs(b["bpm"] - a["bpm"]) / a["bpm"] * 100 <= MAX_STRETCH_PCT for a, b in steps)
    key_ok = sum(key_cost(a["camelot"], b["camelot"]) == 0 for a, b in steps)
    key_near = sum(key_cost(a["camelot"], b["camelot"]) == 0.5 for a, b in steps)

    print("=== Our order ===")
    describe(ours, songs, cost)
    print()
    print(f"songs: {n}, transitions: {n - 1}")
    print(f"total cost  ours: {ours_cost:.2f}   Armin: {armin_cost:.2f}   "
          f"random: median {shuffles[len(shuffles) // 2]:.2f}, best {shuffles[0]:.2f}")
    print(f"Armin's order beats {better_than:.1%} of {RANDOM_BASELINES} random shuffles")
    print(f"similarity to Armin  Spearman rho: {rho:+.2f}   "
          f"shared neighbour pairs: {shared}/{n - 1}")
    print(f"Armin's transitions  tempo within {MAX_STRETCH_PCT:.0f}%: {in_tempo}/{n - 1}   "
          f"key compatible: {key_ok}/{n - 1}   key near miss: {key_near}/{n - 1}")


if __name__ == "__main__":
    main()
