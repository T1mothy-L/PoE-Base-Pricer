"""Bucketed price report for the latest tracker run, with bucket moves since the run before.

Buckets are sticky so the filter doesn't need editing every time a thin market
wobbles. Each base keeps a current bucket, replayed from every run of the league
in prices.db:

  * Up moves are immediate, on the first run where the price clears the higher
    bucket's cutoff by UP_MARGIN (10%). A base can jump several buckets at once.
    A base with no listings that gets listed again goes straight to its bucket.
  * Down moves need DOWN_RUNS (2) runs in a row where the price is more than
    DOWN_MARGIN (15%) below the current bucket's cutoff, or has no listings.
    It then drops to wherever the latest price puts it.
  * Anything else leaves the bucket alone.

Prices shown are always the latest run's real prices; only the bucket holds.
A base sitting in a higher bucket than its latest price is marked (holding).

The tracker calls write_report() after every run, writing report.txt. Run this
file directly to rebuild the report from prices.db at any time:

    python price_report.py                 # latest league in prices.db
    python price_report.py --league "Conquerors of Wraeclast" --out report.txt
"""

import argparse
import math
import sqlite3
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

# (bucket, lower bound in divines), highest first. Anything below the last
# bound falls into the final bucket. A base with no listings is in bucket "-".
TIERS = [("S", 0.9), ("A", 0.5), ("B", 0.1), ("C", 0.0)]
NO_LISTINGS = "-"
NONE_IDX = len(TIERS)  # index used for "-"

UP_MARGIN = 0.10    # must clear a higher cutoff by this much to move up
DOWN_MARGIN = 0.15  # must fall this far below the current cutoff to count as a drop
DOWN_RUNS = 2       # consecutive dropped runs needed to move down


def d(div):
    """Divines to 2 places, rounded down so a price never displays above its tier."""
    return f"{math.floor(div * 100) / 100:.2f}d"


def tier_of(div):
    """Raw bucket index for a price in divines (None = no listings)."""
    if div is None:
        return NONE_IDX
    for i, (_, lo) in enumerate(TIERS):
        if div >= lo:
            return i
    return len(TIERS) - 1


def label(idx):
    return NO_LISTINGS if idx == NONE_IDX else TIERS[idx][0]


def step(state, div):
    """Advance one base's (bucket, dropped_runs) state by one run's price."""
    raw = tier_of(div)
    if state is None:
        return (raw, 0)
    cur, dropped = state
    if cur == NONE_IDX:                      # relisted: straight to its bucket
        return (raw, 0)
    if div is not None and raw < cur:        # possible up move
        ups = [i for i in range(raw, cur) if div >= round(TIERS[i][1] * (1 + UP_MARGIN), 9)]
        return (min(ups), 0) if ups else (cur, 0)
    floor = TIERS[cur][1]
    is_drop = div is None or (floor > 0 and div < round(floor * (1 - DOWN_MARGIN), 9))
    if not is_drop:
        return (cur, 0)
    dropped += 1
    if dropped >= DOWN_RUNS:
        return (raw, 0)
    return (cur, dropped)


def _local(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()


def build_report(db_path, league=None):
    con = sqlite3.connect(db_path)
    if league is None:
        row = con.execute("SELECT league FROM runs ORDER BY run_id DESC LIMIT 1").fetchone()
        if row is None:
            return "No runs in prices.db yet.\n"
        league = row[0]
    runs = con.execute(
        "SELECT run_id, timestamp, rate_divine_to_exalt FROM runs WHERE league=? ORDER BY run_id", (league,)
    ).fetchall()
    if not runs:
        return f"No runs for league '{league}'.\n"

    # Replay every run of the league to get each base's current bucket, and its
    # bucket as of the previous run for the moves list.
    state, prev_state, cur = {}, {}, {}
    for i, (run_id, ts, rate) in enumerate(runs):
        rows = {}
        for base, ilvl, ex, n in con.execute(
            "SELECT DISTINCT base, min_ilvl, median_exalts, num_listings FROM item_prices WHERE run_id=?", (run_id,)
        ):
            rows[(base, ilvl)] = (ex, n, ex / rate if ex is not None and rate else None)
        if i == len(runs) - 1:
            prev_state = dict(state)
            cur = rows
        for key, (ex, n, div) in rows.items():
            state[key] = step(state.get(key), div)
    con.close()

    cur_ts, rate = runs[-1][1], runs[-1][2]
    prev_ts = runs[-2][1] if len(runs) > 1 else None

    def name(key):
        base, ilvl = key
        return f"{base} (i{ilvl})"

    width = max([len(name(k)) for k in cur] + [24]) + 2
    out = [f"{league}, run at {_local(cur_ts):%Y-%m-%d %H:%M}, 1 div = {rate:.1f} ex"]
    out.append(f"Compared with the run at {_local(prev_ts):%Y-%m-%d %H:%M}" if prev_ts else "No earlier run in this league to compare with")
    out.append(f"Buckets move up at +{UP_MARGIN:.0%} past a cutoff, and down after {DOWN_RUNS} runs "
               f"more than {DOWN_MARGIN:.0%} under it")
    out.append("")

    def sort_key(kv):
        div = kv[1][2]
        return -(div if div is not None else -1)

    for i, (lab, lo) in enumerate(TIERS):
        rows = sorted(((k, v) for k, v in cur.items() if state[k][0] == i), key=sort_key)
        rng = f">= {lo:g}d" if lo > 0 else f"< {TIERS[i - 1][1]:g}d"
        out.append(f"{lab}  {rng}  ({len(rows)})")
        for k, (ex, n, div) in rows:
            hold = "  (holding)" if tier_of(div) > i else ""
            if div is None:
                out.append(f"  {name(k):<{width}}{'none':>7} {'':>8}    {n:>6} listings{hold}")
            else:
                out.append(f"  {name(k):<{width}}{d(div):>7} {ex:>8.1f} ex {n:>6} listings{hold}")
        if not rows:
            out.append("  none")
        out.append("")
    empty = sorted(name(k) for k in cur if state[k][0] == NONE_IDX)
    if empty:
        out.append(f"{NO_LISTINGS}  no listings  ({len(empty)})")
        out += [f"  {n}" for n in empty]
        out.append("")

    out.append("Moves since last run")
    order = list(range(NONE_IDX + 1))
    moves = []
    for k, (ex, n, div) in cur.items():
        if k not in prev_state:
            continue
        pb, b = prev_state[k][0], state[k][0]
        if pb != b:
            moves.append((k, pb, b, div, b < pb))
    if not moves:
        out.append("  no bucket changes")
    for k, pb, b, div, up in sorted(moves, key=lambda m: (not m[4], order.index(m[2]), m[0])):
        now = d(div) if div is not None else "none"
        out.append(f"  {'↑' if up else '↓'} {name(k):<{width}}{label(pb)} -> {label(b)}   (now {now})")
    return "\n".join(out) + "\n"


def write_report(db_path, league, path):
    Path(path).write_text(build_report(db_path, league), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(HERE / "prices.db"))
    ap.add_argument("--league")
    ap.add_argument("--out", default=str(HERE / "report.txt"))
    args = ap.parse_args()
    write_report(args.db, args.league, args.out)
    print(Path(args.out).read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
