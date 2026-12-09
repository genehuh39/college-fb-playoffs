# CFP résumé model

A transparent, formula-first way to pick the College Football Playoff field. It ranks every FBS team mainly by **what it accomplished**, uses a predictive rating only as a minor input, allows small and documented committee-style adjustments, and then applies the 2026-27 CFP selection rules. It also builds the field from the committee's own ranking so the two can be compared.

```bash
python3 rank.py                          # fetch latest results, print report
python3 rank.py --offline                # reuse cached data in data/
python3 rank.py --top 40 --out reports/latest.md
```

Requires Python 3.10+ and `numpy`. Data comes from ESPN's public (undocumented) JSON feeds and is cached in `data/<season>/`.

## Method

| Metric | What it is | Weight |
|---|---|---|
| **WAB** (wins above benchmark) | Actual wins minus the wins a playoff-bubble team (the #12 power-rated team) would be expected to get against the same opponents at the same sites. It rewards tough schedules and doesn't add an extra penalty for losing a conference title game to a good team. | 70% |
| **Quality** | Graded quality wins minus bad losses. A win counts by how hard it would be for the bubble team, scaled so a neutral-site win over the #25 power team = 1.0 and squared (`quality_exponent`), so tougher wins count more on a smooth curve with no cutoff. Bad losses are losses to teams outside the top 50, or to FCS. | 15% |
| **Power** | Predictive rating in points. It's ridge-regularized least squares on point margins **capped at 24**, so running up the score earns nothing. Home-field advantage is estimated from the data. | 15% |

Each metric is converted to a z-score across all FBS teams, and the composite is the weighted sum. Win probabilities use a normal model with σ = 15 points, which had the best out-of-sample fit when each week was predicted from earlier weeks only.

**Committee discretion** (`adjustments.json`): each adjustment moves one team up or down at most 2 spots and must include a written reason, for example a QB injury that explains a loss. The script refuses anything else.

## Selection rules (2026-27, `config.json → format`)

- 12 teams. The ACC, Big Ten, Big 12 and SEC champions get automatic bids.
- The highest-ranked Group of 6 team (American, C-USA, MAC, Mountain West, Pac-12, Sun Belt) gets a bid. Reporting differs on whether this team must be a conference champion. The default is `g6_requires_champion: false`; flip it to require one.
- Notre Dame gets a bid if it's ranked in the top 12.
- The remaining spots are at-large bids in rank order. Seeding goes straight by rank, so low-ranked automatic qualifiers end up at the bottom. Seeds 1–4 get byes; the first round is 5v12, 6v11, 7v10 and 8v9 at the higher seed.

Conference champions come from title-game results. If a title game is still in progress, the report marks the champion as **PROJECTED** (the higher-ranked participant). `champion_overrides` can force a champion.

## Files

- `rank.py`: command-line tool and report
- `cfp/fetch.py`: ESPN download and cache. All non-FBS opponents are pooled into one "FCS" team.
- `cfp/model.py`: power rating, WAB, quality wins and bad losses, composite score, adjustments
- `cfp/selection.py`: title games, champions, field selection, bracket
- `config.json`: every tunable knob (margin cap, benchmark rank, weights, format)
