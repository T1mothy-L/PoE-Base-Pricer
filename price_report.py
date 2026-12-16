"""Tiered price report for the latest tracker run, with bucket moves since the run before.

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
TIERS = [("S", 0.9), ("A", 0.5), ("B", 0.2), ("C", 0.0)]
NO_LISTINGS = "-"


def d(div):
    """Divines to 2 places, rounded down so a price never displays above its tier."""
    return f"{math.floor(div * 100) / 100:.2f}d"


def tier_of(div):
    for i, (_, lo) in enumerate(TIERS):
        if div >= lo:
            return i
    return len(TIERS) - 1


def _local(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()


def _load_run(con, run_id):
    rate = con.execute("SELECT rate_divine_to_exalt FROM runs WHERE run_id=?", (run_id,)).fetchone()[0]
    rows = {}
    for base, ilvl, ex, n in con.execute(
        "SELECT DISTINCT base, min_ilvl, median_exalts, num_listings FROM item_prices WHERE run_id=?", (run_id,)
    ):
        rows[(base, ilvl)] = (ex, n, ex / rate if ex is not None and rate else None)
    return rate, rows


def build_report(db_path, league=None):
    con = sqlite3.connect(db_path)
    if league is None:
        row = con.execute("SELECT league FROM runs ORDER BY run_id DESC LIMIT 1").fetchone()
        if row is None:
            return "No runs in prices.db yet.\n"
        league = row[0]
    runs = con.execute(
        "SELECT run_id, timestamp FROM runs WHERE league=? ORDER BY run_id DESC LIMIT 2", (league,)
    ).fetchall()
    if not runs:
        return f"No runs for league '{league}'.\n"

    cur_id, cur_ts = runs[0]
    rate, cur = _load_run(con, cur_id)
    prev = None
    if len(runs) > 1:
        prev_id, prev_ts = runs[1]
        _, prev = _load_run(con, prev_id)
    con.close()

    def name(key):
        base, ilvl = key
        return f"{base} (i{ilvl})"

    width = max([len(name(k)) for k in cur] + [24]) + 2
    out = [f"{league}, run at {_local(cur_ts):%Y-%m-%d %H:%M}, 1 div = {rate:.1f} ex"]
    out.append(f"Compared with the run at {_local(prev_ts):%Y-%m-%d %H:%M}" if prev else "No earlier run in this league to compare with")
    out.append("")

    priced = sorted(((k, v) for k, v in cur.items() if v[2] is not None), key=lambda kv: -kv[1][2])
    for i, (label, _) in enumerate(TIERS):
        rows = [(k, v) for k, v in priced if tier_of(v[2]) == i]
        lo = TIERS[i][1]
        rng = f">= {lo:g}d" if lo > 0 else f"< {TIERS[i - 1][1]:g}d"
        out.append(f"{label}  {rng}  ({len(rows)})")
        for k, (ex, n, div) in rows:
            out.append(f"  {name(k):<{width}}{d(div):>7} {ex:>8.1f} ex {n:>6} listings")
        if not rows:
            out.append("  none")
        out.append("")
    empty = sorted(name(k) for k, v in cur.items() if v[2] is None)
    if empty:
        out.append(f"{NO_LISTINGS}  no listings  ({len(empty)})")
        out += [f"  {n}" for n in empty]
        out.append("")

    out.append("Moves since last run")
    if not prev:
        out.append("  nothing to compare with yet")
        return "\n".join(out) + "\n"

    def bucket(div):
        return NO_LISTINGS if div is None else TIERS[tier_of(div)][0]

    order = [t[0] for t in TIERS] + [NO_LISTINGS]
    moves = []
    for k, (ex, n, div) in cur.items():
        if k not in prev:
            continue
        pdiv = prev[k][2]
        b, pb = bucket(div), bucket(pdiv)
        if b != pb:
            up = order.index(b) < order.index(pb)
            moves.append((k, pb, b, pdiv, div, up))
    if not moves:
        out.append("  no bucket changes")
    for k, pb, b, pdiv, div, up in sorted(moves, key=lambda m: (not m[5], order.index(m[2]), m[0])):
        prices = f"{d(pdiv) if pdiv is not None else 'none'} -> {d(div) if div is not None else 'none'}"
        out.append(f"  {'↑' if up else '↓'} {name(k):<{width}}{pb} -> {b}   ({prices})")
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
