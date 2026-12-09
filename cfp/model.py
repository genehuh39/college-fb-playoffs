"""Ratings and résumé metrics.

power      predictive rating in points vs an average FBS team (capped margins, ridge least squares)
WAB        wins above benchmark: actual wins minus the wins a bubble team would expect
           against the same opponents at the same sites  (the primary selection metric)
QW         graded quality wins: each win counts by how hard it would be for the bubble team, scaled so
           beating a team as good as the #N power team at a neutral site = 1.0 (better opponents count more)
BL         bad losses (lost to a team outside power top-M, or to FCS)
composite  weighted sum of z-scores of WAB, QW-BL and power
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .fetch import FCS, Game, Team


@dataclass
class Row:
    team: Team
    wins: int = 0
    losses: int = 0
    power: float = 0.0
    power_rank: int = 0
    sos: float = 0.0           # mean opponent power rating
    wab: float = 0.0
    quality_wins: float = 0.0  # graded; a win over the reference (#25-level) team counts 1.0
    best_wins: list[tuple[str, float]] = field(default_factory=list)
    bad_losses: list[str] = field(default_factory=list)
    composite: float = 0.0
    formula_rank: int = 0
    rank: int = 0              # after committee adjustments
    adjustment: str = ""

    @property
    def record(self) -> str:
        return f"{self.wins}-{self.losses}"


def win_prob(diff: float, sigma: float) -> float:
    return 0.5 * (1 + math.erf(diff / (sigma * math.sqrt(2))))


def power_ratings(games: list[Game], team_ids: list[str], cap: float, ridge: float):
    """Solve margin ≈ r_home - r_away + hfa·(not neutral). Returns (ratings dict, hfa)."""
    ids = team_ids + [FCS]
    col = {t: i for i, t in enumerate(ids)}
    n = len(ids)
    A = np.zeros((len(games), n + 1))
    y = np.zeros(len(games))
    for k, g in enumerate(games):
        A[k, col[g.home]] += 1
        A[k, col[g.away]] -= 1
        A[k, n] = 0.0 if g.neutral else 1.0
        y[k] = max(-cap, min(cap, g.home_score - g.away_score))
    reg = np.eye(n + 1) * ridge
    reg[n, n] = 0.0  # don't shrink home-field advantage
    sol = np.linalg.solve(A.T @ A + reg, A.T @ y)
    r, hfa = sol[:n], float(sol[n])
    r -= r[: len(team_ids)].mean()  # 0 = average FBS team
    return {t: float(r[col[t]]) for t in ids}, hfa


def _z(values: list[float]) -> list[float]:
    m = sum(values) / len(values)
    sd = (sum((v - m) ** 2 for v in values) / len(values)) ** 0.5 or 1.0
    return [(v - m) / sd for v in values]


def build(teams: dict[str, Team], games: list[Game], cfg: dict):
    done = [g for g in games if g.final]
    rc, rs, w = cfg["rating"], cfg["resume"], cfg["weights"]
    power, hfa = power_ratings(done, list(teams), rc["margin_cap"], rc["ridge"])

    rows = {t: Row(team) for t, team in teams.items()}
    by_power = sorted(rows, key=lambda t: -power[t])
    for i, t in enumerate(by_power, 1):
        rows[t].power, rows[t].power_rank = power[t], i
    bench = power[by_power[rs["benchmark_rank"] - 1]]
    sigma = rc["win_prob_sigma"]
    # Difficulty of a win = chance the bubble team would lose that game at that site.
    # A win counts (difficulty / reference difficulty) ** exponent, where the reference is
    # beating the #quality_win_top team on a neutral field.
    ref = 1 - win_prob(bench - power[by_power[rs["quality_win_top"] - 1]], sigma)
    qexp = rs["quality_exponent"]

    opps: dict[str, list[float]] = {t: [] for t in rows}
    for g in done:
        for me, opp, home, won in (
            (g.home, g.away, True, g.home_score > g.away_score),
            (g.away, g.home, False, g.away_score > g.home_score),
        ):
            if me == FCS:
                continue
            row = rows[me]
            site = 0.0 if g.neutral else (hfa if home else -hfa)
            p_bench = win_prob(bench - power[opp] + site, sigma)
            row.wab += (1 if won else 0) - p_bench
            opps[me].append(power[opp])
            opp_rank = rows[opp].power_rank if opp != FCS else 999
            label = teams[opp].name if opp != FCS else (g.away_name if home else g.home_name)
            if won:
                row.wins += 1
                value = ((1 - p_bench) / ref) ** qexp
                row.quality_wins += value
                row.best_wins.append((label, value))
            else:
                row.losses += 1
                if opp_rank > rs["bad_loss_outside"]:
                    row.bad_losses.append(label)

    order = list(rows)
    for r in rows.values():
        r.sos = sum(opps[r.team.id]) / max(1, len(opps[r.team.id]))
        r.best_wins.sort(key=lambda x: -x[1])
    zw = _z([rows[t].wab for t in order])
    zq = _z([rows[t].quality_wins - len(rows[t].bad_losses) for t in order])
    zp = _z([rows[t].power for t in order])
    for i, t in enumerate(order):
        rows[t].composite = w["wab"] * zw[i] + w["quality"] * zq[i] + w["power"] * zp[i]

    ranked = sorted(rows.values(), key=lambda r: -r.composite)
    for i, r in enumerate(ranked, 1):
        r.formula_rank = r.rank = i
    return ranked, {"hfa": hfa, "benchmark": rows[by_power[rs["benchmark_rank"] - 1]], "games": len(done)}


def apply_adjustments(ranked: list[Row], adj: dict) -> list[Row]:
    """Committee discretion: bounded moves, each with a written reason."""
    limit = adj.get("max_move", 2)
    out = list(ranked)
    for a in adj.get("adjustments", []):
        name, move, reason = a.get("team"), int(a.get("move", 0)), (a.get("reason") or "").strip()
        if not reason:
            raise SystemExit(f"adjustment for {name!r} needs a written reason")
        if abs(move) > limit:
            raise SystemExit(f"adjustment for {name!r} moves {move} spots; the limit is ±{limit}")
        idx = next((i for i, r in enumerate(out) if r.team.name.lower() == str(name).lower()), None)
        if idx is None:
            raise SystemExit(f"adjustment names unknown team {name!r}")
        row = out.pop(idx)
        out.insert(max(0, min(len(out), idx - move)), row)
        row.adjustment = f"{move:+d}: {reason}"
    for i, r in enumerate(out, 1):
        r.rank = i
    return out
