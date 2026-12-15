"""Find bases that were expensive, or had stretches of being expensive, in prices.db.

Each snapshot's price is converted to divines using that run's own divine rate,
so the threshold means the same thing early and late in a league.

Usage:
    python analyze_bases.py                      # 0.5d, 20+ listings, latest league
    python analyze_bases.py --min-div 1 --min-listings 30
    python analyze_bases.py --league "Runes of Aldur" --csv hot_bases.csv
    python analyze_bases.py --all                # include one-run blips
"""

import argparse
import csv
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(db, league):
    con = sqlite3.connect(db)
    if league is None:
        row = con.execute("SELECT league FROM runs ORDER BY run_id DESC LIMIT 1").fetchone()
        if row is None:
            raise SystemExit("No runs in database.")
        league = row[0]

    runs = {}
    last_rate = None
    for run_id, ts, rate in con.execute(
        "SELECT run_id, timestamp, rate_divine_to_exalt FROM runs WHERE league = ? ORDER BY run_id",
        (league,),
    ):
        # A few runs are missing the divine rate; carry the previous one forward.
        if rate is not None:
            last_rate = rate
        if last_rate is not None:
            runs[run_id] = (parse_ts(ts), last_rate)

    # DISTINCT because a base listed twice in items.json gets written twice per run.
    series = defaultdict(list)
    for run_id, base, ilvl, ex, n in con.execute(
        "SELECT DISTINCT run_id, base, min_ilvl, median_exalts, num_listings FROM item_prices"
    ):
        if run_id in runs and ex is not None:
            ts, rate = runs[run_id]
            series[(base, ilvl)].append((run_id, ts, ex / rate, n))
    con.close()
    return league, len(runs), series


def analyze(series, min_div, min_listings):
    out = []
    for (base, ilvl), rows in series.items():
        rows = sorted(r for r in rows if r[3] >= min_listings)
        if not rows:
            continue
        hot = [r for r in rows if r[2] >= min_div]
        if not hot:
            continue

        # Streaks of consecutive observed snapshots at or above the threshold.
        streaks, cur = [], []
        for r in rows:
            if r[2] >= min_div:
                cur.append(r)
            elif cur:
                streaks.append(cur)
                cur = []
        if cur:
            streaks.append(cur)
        longest = max(streaks, key=lambda s: (s[-1][1] - s[0][1], len(s)))

        out.append({
            "base": base,
            "ilvl": ilvl,
            "runs_hot": len(hot),
            "runs_total": len(rows),
            "pct_hot": round(100 * len(hot) / len(rows)),
            "peak_div": round(max(r[2] for r in hot), 2),
            "median_div_when_hot": round(median(r[2] for r in hot), 2),
            "overall_median_div": round(median(r[2] for r in rows), 2),
            "first_hot": hot[0][1].strftime("%Y-%m-%d"),
            "last_hot": hot[-1][1].strftime("%Y-%m-%d"),
            "longest_from": longest[0][1].strftime("%Y-%m-%d %H:%M"),
            "longest_to": longest[-1][1].strftime("%Y-%m-%d %H:%M"),
            "longest_runs": len(longest),
            "median_listings_when_hot": int(median(r[3] for r in hot)),
        })
    out.sort(key=lambda d: (d["runs_hot"], d["peak_div"]), reverse=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(HERE / "prices.db"))
    ap.add_argument("--league", help="defaults to the league of the most recent run")
    ap.add_argument("--min-div", type=float, default=0.5, help="price threshold in divines (default 0.5)")
    ap.add_argument("--min-listings", type=int, default=20,
                    help="ignore snapshots with fewer listings than this (default 20)")
    ap.add_argument("--min-runs", type=int, default=4,
                    help="hide bases hot in fewer runs than this (default 4)")
    ap.add_argument("--all", action="store_true", help="show everything, same as --min-runs 1")
    ap.add_argument("--csv", help="also write the full table to this CSV path")
    args = ap.parse_args()

    league, nruns, series = load(args.db, args.league)
    rows = analyze(series, args.min_div, args.min_listings)
    min_runs = 1 if args.all else args.min_runs
    shown = [r for r in rows if r["runs_hot"] >= min_runs]

    print(f"{league}: {nruns} runs, threshold {args.min_div}d, "
          f"{args.min_listings}+ listings, hot in {min_runs}+ runs\n")
    hdr = f"{'base':<24}{'ilvl':>5}{'hot':>6}{'%':>5}{'peak':>7}{'med hot':>9}{'overall':>9}{'lst':>6}  longest stretch"
    print(hdr)
    print("-" * len(hdr) + "-" * 30)
    for r in shown:
        print(f"{r['base']:<24}{r['ilvl']:>5}{r['runs_hot']:>6}{r['pct_hot']:>5}{r['peak_div']:>7.2f}"
              f"{r['median_div_when_hot']:>9.2f}{r['overall_median_div']:>9.2f}{r['median_listings_when_hot']:>6}"
              f"  {r['longest_from']} to {r['longest_to']} ({r['longest_runs']} runs)")
    if len(shown) < len(rows):
        print(f"\n{len(rows) - len(shown)} more with fewer than {min_runs} hot runs (use --all to show)")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["base"])
            w.writeheader()
            w.writerows(rows)
        print(f"\nWrote {len(rows)} rows to {args.csv}")


if __name__ == "__main__":
    main()
