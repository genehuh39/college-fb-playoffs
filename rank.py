#!/usr/bin/env python3
"""Rank FBS teams by résumé, select a 12-team CFP field, and compare it to the committee.

    python3 rank.py                     # fetch latest data, print report
    python3 rank.py --offline           # reuse cached data in data/
    python3 rank.py --top 30 --out reports/latest.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from cfp.fetch import load_season
from cfp.model import apply_adjustments, build
from cfp.selection import bracket, champions, select_field, title_games

ROOT = Path(__file__).parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", type=int)
    ap.add_argument("--offline", action="store_true", help="use cached data only")
    ap.add_argument("--top", type=int, default=25, help="rows in the ranking table")
    ap.add_argument("--out", type=Path, help="also write the report to this markdown file")
    ap.add_argument("--config", type=Path, default=ROOT / "config.json")
    ap.add_argument("--adjustments", type=Path, default=ROOT / "adjustments.json")
    a = ap.parse_args()

    cfg = json.loads(a.config.read_text())
    adj = json.loads(a.adjustments.read_text())
    season = a.season or cfg["season"]

    teams, games, committee = load_season(season, ROOT / "data", a.offline)
    ranked, meta = build(teams, games, cfg)
    ranked = apply_adjustments(ranked, adj)
    order = [r.team.id for r in ranked]
    rows = {r.team.id: r for r in ranked}

    tgs = title_games(teams, games)
    overrides = {k: v for k, v in cfg.get("champion_overrides", {}).items() if not k.startswith("_")}
    champs = champions(order, teams, tgs, overrides)
    field = select_field(order, teams, champs, cfg["format"])

    cfp_rank = {}
    if committee:
        cfp_rank = {t: i for i, t in enumerate(committee["order"], 1)}

    out: list[str] = []
    p = out.append
    pending = [g for g in games if not g.final and g.week <= max(x.week for x in games if x.final)]
    p(f"# {season} CFP résumé model")
    p("")
    p(f"- {meta['games']} completed games · home-field advantage {meta['hfa']:.1f} pts · "
      f"benchmark (bubble) team: {meta['benchmark'].team.name} (#{cfg['resume']['benchmark_rank']} power, "
      f"{meta['benchmark'].power:+.1f})")
    if pending:
        p(f"- **Not yet final:** " + "; ".join(f"{g.away_name} @ {g.home_name} ({g.status.lower()})" for g in pending)
          + " — rerun once they finish.")
    if committee:
        p(f"- Committee column: {committee['label']} ({committee['date']})")
    p("")

    p("## Ranking")
    p("")
    cfp_col = "CFP seed" if committee and committee.get("is_seeding") else "CFP"
    p(f"| Rk | Team | Conf | Rec | WAB | QW | BL | Power (rk) | SOS | Score | {cfp_col} |")
    p("|---:|---|---|---|---:|---:|---:|---|---:|---:|---:|")
    for r in ranked[: a.top]:
        c = cfp_rank.get(r.team.id)
        p(f"| {r.rank} | {r.team.name} | {r.team.conf} | {r.record} | {r.wab:+.2f} | {r.quality_wins:.1f} | "
          f"{len(r.bad_losses)} | {r.power:+.1f} ({r.power_rank}) | {r.sos:+.1f} | {r.composite:.2f} | "
          f"{c if c else '—'} |")
    adjusted = [r for r in ranked if r.adjustment]
    if adjusted:
        p("")
        p("Committee adjustments: " + "; ".join(f"{r.team.name} {r.adjustment}" for r in adjusted))
    p("")
    p("WAB = wins above what the bubble team would win vs. the same schedule. "
      f"QW = graded quality wins (a neutral-site win over the #{cfg['resume']['quality_win_top']} power team = 1.0; "
      "tougher wins count more, on a smooth curve); "
      f"BL = losses to teams outside power top-{cfg['resume']['bad_loss_outside']} or FCS.")
    p("")

    p("## Conference champions")
    p("")
    for conf, (tid, how) in sorted(champs.items(), key=lambda kv: rows[kv[1][0]].rank):
        p(f"- **{teams[tid].conf_name}**: {teams[tid].name} (#{rows[tid].rank}) — {how}")
    p("")

    def field_table(fld, rank_label, ranked_n=None):
        p(f"| Seed | Team | Rec | {rank_label} | Bid |")
        p("|---:|---|---|---:|---|")
        for seed, tid, rk, how in fld:
            bye = " · bye" if seed <= cfg["format"]["byes"] else ""
            shown = "NR" if ranked_n and rk > ranked_n else rk
            p(f"| {seed} | {teams[tid].name} | {rows[tid].record} | {shown} | {how}{bye} |")
        p("")
        seeds = {s: t for s, t, _, _ in fld}
        p("First round: " + " · ".join(f"#{away} {teams[seeds[away]].name} at #{host} {teams[seeds[host]].name}"
                                       for host, away in bracket(fld)))
        p("")

    p("## Model's field")
    p("")
    field_table(field, "Model rk")

    if committee:
        if committee.get("is_seeding"):
            c_field = [(i, t, i, "official seed") for i, t in enumerate(committee["order"], 1)]
            actual = {t: s for s, t, _, _ in c_field}
            model_seed = {t: s for s, t, _, _ in field}
            p(f"## Model vs. actual CFP seeds ({committee['date']})")
            p("")
            p("| Actual seed | Team | Model seed | Δ | Model rk | WAB | Power rk |")
            p("|---:|---|---:|---:|---:|---:|---:|")
            for s, t, _, _ in c_field:
                m = model_seed.get(t)
                delta = f"{s - m:+d}" if m else "—"
                r = rows[t]
                p(f"| {s} | {teams[t].name} | {m or 'out'} | {delta} | {r.rank} | {r.wab:+.2f} | {r.power_rank} |")
            both = [t for t in actual if t in model_seed]
            exact = sum(actual[t] == model_seed[t] for t in both)
            mad = sum(abs(actual[t] - model_seed[t]) for t in both) / max(1, len(both))
            p("")
            p(f"{len(both)}/{len(c_field)} teams match · {exact} exact seeds · mean seed difference {mad:.1f} · "
              "Δ > 0 means the committee seeded the team lower than the model.")
            p("")
            seeds = {s: t for s, t, _, _ in c_field}
            p("Actual first round: " + " · ".join(
                f"#{away} {teams[seeds[away]].name} at #{host} {teams[seeds[host]].name}"
                for host, away in bracket(c_field)))
            p("")
        else:
            # Committee ranks only 25; anyone below is ordered by the model so auto-bids can still be placed.
            c_order = committee["order"] + [t for t in order if t not in cfp_rank]
            c_champs = champions(c_order, teams, tgs, overrides)
            c_field = select_field(c_order, teams, c_champs, cfg["format"])
            p(f"## Field using the committee's ranking ({committee['date']})")
            p("")
            p("Same rules and title-game results, applied to the committee's latest top 25.")
            p("")
            field_table(c_field, "CFP rk", ranked_n=len(committee["order"]))

        mine = {t for _, t, _, _ in field}
        theirs = {t for _, t, _, _ in c_field}
        p("## Differences")
        p("")
        for t in sorted(mine - theirs, key=lambda t: rows[t].rank):
            r = rows[t]
            p(f"- **In for the model, out for the committee: {r.team.name}** ({r.record}, model #{r.rank}, "
              f"CFP #{cfp_rank.get(t, 'NR')}) — WAB {r.wab:+.2f}, QW {r.quality_wins:.1f}, best wins: "
              + ", ".join(f"{n} ({v:.1f})" for n, v in r.best_wins[:3]))
        for t in sorted(theirs - mine, key=lambda t: cfp_rank.get(t, 99)):
            r = rows[t]
            p(f"- **In for the committee, out for the model: {r.team.name}** ({r.record}, CFP #{cfp_rank.get(t, 'NR')}, "
              f"model #{r.rank}) — WAB {r.wab:+.2f}"
              + (f", bad losses: {', '.join(r.bad_losses)}" if r.bad_losses else ""))
        if mine == theirs:
            p("- Same 12 teams; only seeding differs." if [t for _, t, _, _ in field] != [t for _, t, _, _ in c_field]
              else "- Identical field and seeding.")
        p("")

    report = "\n".join(out)
    print(report)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(report + "\n")
        print(f"\n(saved to {a.out})")


if __name__ == "__main__":
    main()
