"""Download and cache FBS teams, game results and CFP rankings from ESPN's public JSON feeds."""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SITE = "https://site.api.espn.com/apis/site/v2/sports/football/college-football"
STANDINGS = "https://site.api.espn.com/apis/v2/sports/football/college-football/standings"
FCS = "FCS"  # every non-FBS opponent is pooled into one pseudo-team


@dataclass
class Team:
    id: str
    name: str
    conf: str       # conference abbreviation, e.g. "sec"
    conf_name: str  # e.g. "Southeastern Conference"


@dataclass
class Game:
    id: str
    week: int
    date: str
    final: bool
    status: str
    home: str  # team id, or FCS
    away: str
    home_score: int
    away_score: int
    neutral: bool
    note: str  # e.g. "Big Ten Championship"
    home_name: str
    away_name: str


def _get(url: str, cache: Path, offline: bool) -> dict:
    if offline:
        if not cache.exists():
            raise SystemExit(f"--offline but no cached copy of {cache}")
        return json.loads(cache.read_text())
    req = urllib.request.Request(url, headers={"User-Agent": "cfp-model/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            break
        except Exception:
            if attempt == 2:
                if cache.exists():
                    print(f"  ! fetch failed, using cached {cache.name}")
                    return json.loads(cache.read_text())
                raise
            time.sleep(1.5)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data))
    return data


def _teams(standings: dict) -> dict[str, Team]:
    teams: dict[str, Team] = {}

    def walk(node: dict, conf: str, conf_name: str) -> None:
        for e in node.get("standings", {}).get("entries", []):
            t = e["team"]
            teams[t["id"]] = Team(t["id"], t.get("location") or t["shortDisplayName"], conf, conf_name)
        for child in node.get("children", []):
            walk(child, conf, conf_name)

    for conf in standings["children"]:
        walk(conf, conf["abbreviation"], conf["name"])
    return teams


def load_season(season: int, data_dir: Path, offline: bool = False):
    d = data_dir / str(season)
    teams = _teams(_get(f"{STANDINGS}?group=80&season={season}", d / "standings.json", offline))

    first = _get(f"{SITE}/scoreboard?groups=80&seasontype=2&week=1&dates={season}&limit=400",
                 d / "week01.json", offline)
    reg = next(c for c in first["leagues"][0]["calendar"] if c["label"] == "Regular Season")
    weeks = [int(e["value"]) for e in reg["entries"]]

    games: list[Game] = []
    for w in weeks:
        sb = first if w == 1 else _get(
            f"{SITE}/scoreboard?groups=80&seasontype=2&week={w}&dates={season}&limit=400",
            d / f"week{w:02d}.json", offline)
        for ev in sb.get("events", []):
            c = ev["competitions"][0]
            side = {x["homeAway"]: x for x in c["competitors"]}
            h, a = side["home"], side["away"]
            hid = h["team"]["id"] if h["team"]["id"] in teams else FCS
            aid = a["team"]["id"] if a["team"]["id"] in teams else FCS
            if hid == FCS and aid == FCS:
                continue
            st = ev["status"]["type"]
            games.append(Game(
                id=ev["id"], week=w, date=ev["date"],
                final=st["name"] == "STATUS_FINAL", status=st["description"],
                home=hid, away=aid,
                home_score=int(h.get("score") or 0), away_score=int(a.get("score") or 0),
                neutral=bool(c.get("neutralSite")),
                note=(c.get("notes") or [{}])[0].get("headline", ""),
                home_name=h["team"].get("location") or h["team"]["displayName"],
                away_name=a["team"].get("location") or a["team"]["displayName"],
            ))
    # the same game can appear in two weekly feeds; keep one copy
    games = list({g.id: g for g in games}.values())

    rk = _get(f"{SITE}/rankings?season={season}", d / "rankings.json", offline)
    cfp = next((r for r in rk.get("rankings", []) if "Playoff" in r.get("name", "")), None)
    committee = None
    if cfp:
        committee = {
            "label": cfp.get("headline") or cfp["name"],
            # "tournament" = the official 12 seeds (published on selection day in place of the top 25)
            "is_seeding": cfp.get("type") == "tournament",
            "date": cfp.get("date", "")[:10],
            "order": [x["team"]["id"] for x in sorted(cfp["ranks"], key=lambda x: x["current"])],
        }
    return teams, games, committee
