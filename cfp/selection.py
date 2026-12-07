"""Conference champions, field selection and seeding under the 2026-27 CFP rules."""
from __future__ import annotations

from dataclasses import dataclass

from .fetch import FCS, Game, Team


@dataclass
class TitleGame:
    conf: str
    teams: tuple[str, str]
    winner: str | None  # None while the game is unplayed / in progress
    status: str


def title_games(teams: dict[str, Team], games: list[Game]) -> dict[str, TitleGame]:
    out: dict[str, TitleGame] = {}
    for g in games:
        if "Championship" not in g.note or FCS in (g.home, g.away):
            continue
        conf = teams[g.home].conf
        if conf != teams[g.away].conf or conf == "ind":
            continue
        winner = None
        if g.final:
            winner = g.home if g.home_score > g.away_score else g.away
        out[conf] = TitleGame(conf, (g.home, g.away), winner, g.status)
    return out


def champions(order: list[str], teams: dict[str, Team], tgs: dict[str, TitleGame], overrides: dict):
    """conf -> (team id, note). Unplayed title games are projected to the higher-ranked participant."""
    pos = {t: i for i, t in enumerate(order)}
    by_name = {t.name.lower(): t.id for t in teams.values()}
    out = {}
    for conf, tg in tgs.items():
        if conf in overrides:
            out[conf] = (by_name[overrides[conf].lower()], "override")
        elif tg.winner:
            out[conf] = (tg.winner, "won title game")
        else:
            proj = min(tg.teams, key=lambda t: pos.get(t, 10**6))
            out[conf] = (proj, f"PROJECTED — title game {tg.status.lower()}")
    for conf, name in overrides.items():
        if not conf.startswith("_") and conf not in out:
            out[conf] = (by_name[name.lower()], "override")
    return out


def select_field(order: list[str], teams: dict[str, Team], champs: dict, fmt: dict):
    """Return [(seed, team id, rank, how)] for a full ranking `order` (best first)."""
    pos = {t: i + 1 for i, t in enumerate(order)}
    picks: dict[str, str] = {}

    for conf in fmt["power_conferences"]:
        if conf in champs:
            picks[champs[conf][0]] = f"auto: {conf.upper()} champion"

    g6 = set(fmt["g6_conferences"])
    if fmt["g6_requires_champion"]:
        pool = [champs[c][0] for c in g6 if c in champs]
    else:
        pool = [t for t in order if teams[t].conf in g6]
    if pool:
        best = min(pool, key=lambda t: pos[t])
        picks.setdefault(best, "auto: top Group of 6")

    nd = next((t.id for t in teams.values() if t.name == "Notre Dame"), None)
    if nd and pos.get(nd, 999) <= fmt["notre_dame_top_n"]:
        picks.setdefault(nd, "auto: Notre Dame (top 12)")

    for t in order:
        if len(picks) >= fmt["field_size"]:
            break
        picks.setdefault(t, "at-large")

    seeded = sorted(picks, key=lambda t: pos[t])  # straight seeding; low-ranked autos fall to the bottom
    return [(i, t, pos[t], picks[t]) for i, t in enumerate(seeded, 1)]


def bracket(field: list) -> list[tuple[int, int]]:
    """First-round pairings (higher seed hosts); seeds 1-4 have byes."""
    n = len(field)
    return [(s, n + 5 - s) for s in range(5, 5 + (n - 4) // 2)]
