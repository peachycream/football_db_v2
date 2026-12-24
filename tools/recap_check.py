"""Independent read-only fact check of a rendered recap. Shares no code with fdb.recap_* or fdb.scoring.

  python tools/recap_check.py 2026 11 output/recap/app/30590_2026_w11_0018_0024

Official scores, lineups, positions and rules come from the newest raw MFL snapshots; plays from the newest raw nflverse pbp.
The database is opened read-only, only for player_ids (exact MFL id -> gsis id; no name matching).
Compares that recount with the run's wp.csv, cues.csv and wp_summary.json. Exit 1 if any check fails.
"""
import csv
import glob
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEAGUE, TOL, MERGE_GSR = "30590", 0.05, 90.0


def newest(pattern):
    hits = sorted(p for p in glob.glob(str(ROOT / pattern)) if not p.endswith(".meta.json"))
    if not hits:
        raise SystemExit(f"no raw file matches {pattern}")
    return Path(hits[-1])


def as_list(x):
    return x if isinstance(x, list) else [x]


def rule_points(rng, pts, v):
    """One MFL rule applied to a game total. '*x' per unit, 'x/y' x per full y (positive only), 'x' flat."""
    m = re.match(r"^\s*(-?[\d.]+)-(-?[\d.]+)\s*$", rng or "")
    if m and not float(m.group(1)) <= v <= float(m.group(2)):
        return 0.0
    p = pts.strip()
    if p.startswith("*"):
        return v * float(p[1:])
    if "/" in p:
        x, y = (float(q) for q in p.split("/", 1))
        return int(v / y) * x if v > 0 and y else 0.0
    return float(p) if v else 0.0


def load_rules(doc):
    out = defaultdict(lambda: defaultdict(list))
    for block in as_list(doc["rules"]["positionRules"]):
        for r in as_list(block["rule"]):
            for pos in block["positions"].split("|"):
                out[pos][r["event"]["$t"]].append((r["range"]["$t"], r["points"]["$t"]))
    return out


def num(x):
    return float(x) if x not in (None, "", "NA") else 0.0


def play_events(p):
    """One raw pbp row -> [(gsis_id, MFL event code, units)]."""
    out = []

    def add(col, ev, units=1.0):
        if p.get(col) not in (None, "", "NA") and units:
            out.append((p[col], ev, units))

    on = lambda c: num(p.get(c)) == 1  # noqa: E731
    two = on("two_point_attempt")
    add("passer_player_id", "PY", num(p.get("passing_yards")))
    add("rusher_player_id", "RY", num(p.get("rushing_yards")))
    add("receiver_player_id", "CY", num(p.get("receiving_yards")))
    if on("pass_touchdown"):
        add("passer_player_id", "#P")
        add("receiver_player_id", "#C")
    if on("rush_touchdown"):
        add("rusher_player_id", "#R")
    if on("complete_pass"):
        add("passer_player_id", "PC")
        add("receiver_player_id", "CC")
    if on("interception"):
        add("passer_player_id", "IN")
    if on("sack"):
        add("passer_player_id", "TSK")
    if two:
        if p.get("two_point_conv_result") == "success":
            if on("pass_attempt"):
                add("passer_player_id", "P2")
                add("receiver_player_id", "C2")
            if on("rush_attempt"):
                add("rusher_player_id", "R2")
    else:
        if on("rush_attempt"):
            add("rusher_player_id", "RA")
        if on("pass_attempt") and not on("sack"):
            add("receiver_player_id", "TGT")
    if on("fumble_lost"):
        add("fumbled_1_player_id", "FLO")
    if on("return_touchdown"):
        kind = p.get("play_type")
        if on("interception"):
            add("td_player_id", "#IR")
            add("passer_player_id", "#IT")
        elif kind in ("run", "pass") and p.get("fumble_recovery_1_player_id") not in (None, "", "NA"):
            add("td_player_id", "#DR")
        else:
            add("td_player_id", {"kickoff": "#KT", "punt": "#UT", "field_goal": "#MF"}.get(kind, "?"))
    for prefix, ev, n in (("solo_tackle_", "TK", 2), ("tackle_with_assist_", "TK", 2), ("assist_tackle_", "AS", 4),
                          ("tackle_for_loss_", "TKL", 2), ("qb_hit_", "QH", 2), ("pass_defense_", "PD", 2)):
        for i in range(1, n + 1):
            add(f"{prefix}{i}_player_id", ev)
    for i in (1, 2):
        add(f"forced_fumble_player_{i}_player_id", "FF")
        add(f"half_sack_{i}_player_id", "SK", 0.5)
    add("sack_player_id", "SK")
    add("interception_player_id", "IC")
    add("safety_player_id", "SF")
    team, lost = p.get("fumble_recovery_1_team"), p.get("fumbled_1_team")
    if team not in (None, "", "NA") and lost not in (None, "", "NA") and team != lost:
        add("fumble_recovery_1_player_id", "FC")
    add("kickoff_returner_player_id", "KY", num(p.get("return_yards")))
    add("punt_returner_player_id", "UY", num(p.get("return_yards")))
    add("blocked_player_id", {"field_goal": "BLF", "punt": "BLP", "extra_point": "BLE"}.get(p.get("play_type"), "?"))
    return out


def score_plays(events, rules):
    """events: [(key, code, units)] in game order -> {key: points added}, total. Cumulative, so yardage steps post when crossed."""
    cum, by_key, total = defaultdict(float), defaultdict(float), 0.0
    for key, code, units in events:
        rl = rules.get(code)
        if not rl:
            continue
        before = sum(rule_points(r, p, cum[code]) for r, p in rl)
        cum[code] += units
        d = sum(rule_points(r, p, cum[code]) for r, p in rl) - before
        by_key[key] += d
        total += d
    return by_key, total


def count_lead_changes(pairs):
    n, prev = 0, 0
    for a, b in pairs:
        lead = (a > b) - (a < b)
        if lead and prev and lead != prev:
            n += 1
        prev = lead or prev
    return n


def raw_code(text):
    """True if a card label ends in an MFL event code ('... TGT', '... 2 plays · RA/TGT') instead of words."""
    last = text.split(" ")[-1]
    return bool(re.fullmatch(r"#?[A-Z0-9]{2,3}(/#?[A-Z0-9]{2,3})*", last)) and last not in ("TD", "II", "III")


def parse_who(who):
    """'Last, First (RA,RY) +1.35; ...' -> [(name, points)]."""
    return [(m.group(1).strip(), float(m.group(3))) for m in re.finditer(r"(?:^|; )(.+?) \(([^)]*)\) ([+-][\d.]+)", who)]


def check(season, week, run_dir):
    import pandas as pd

    run_dir = Path(run_dir)
    summary = json.loads((run_dir / "wp_summary.json").read_text(encoding="utf-8"))
    wp = list(csv.DictReader(open(run_dir / "wp.csv", encoding="utf-8")))
    cues = list(csv.DictReader(open(run_dir / "cues.csv", encoding="utf-8")))
    fa, fb = summary["a"], summary["b"]
    base = f"data/raw/mfl/{{}}/{season}/{LEAGUE}"
    wr_path = newest(base.format("weeklyResults") + f"/REG{week:02d}/*.json")
    wr = json.loads(wr_path.read_text(encoding="utf-8"))["weeklyResults"]
    teams = {}
    for m in as_list(wr.get("matchup", [])):
        for f in as_list(m["franchise"]):
            teams[f["id"]] = f
    for f in as_list(wr.get("franchise", [])):
        teams[f["id"]] = f
    official = {f: float(teams[f]["score"]) for f in (fa, fb)}
    starters = {(f, p["id"]): float(p.get("score") or 0) for f in (fa, fb) for p in as_list(teams[f]["player"]) if p.get("status") == "starter"}
    players = {p["id"]: p for p in as_list(json.loads(newest(base.format("players") + "/*.json").read_text(encoding="utf-8"))["players"]["player"])}
    rules = load_rules(json.loads(newest(base.format("rules") + "/*.json").read_text(encoding="utf-8")))
    conn = sqlite3.connect(f"file:{(ROOT / 'database' / 'fdb.db').as_posix()}?mode=ro", uri=True)
    ids = dict(conn.execute("SELECT source_id, gsis_id FROM player_ids WHERE source = 'mfl'"))
    conn.close()
    pbp = pd.read_csv(newest(f"data/raw/nflverse/pbp/{season}/*.csv.gz"), low_memory=False, dtype=str)
    pbp = pbp[(pbp["week"].astype(int) == week) & (pbp["season_type"] == "REG") & pbp["play_type"].notna() & (pbp["play_type"] != "no_play")]
    pbp = pbp.assign(_g=pbp["game_seconds_remaining"].astype(float).fillna(0), _p=pbp["play_id"].astype(float))
    pbp = pbp.sort_values(["game_id", "_g", "_p"], ascending=[True, False, True])

    events, gsr, desc = defaultdict(list), {}, {}
    for p in pbp.where(pbp.notna(), None).to_dict("records"):
        key = (p["game_id"], int(float(p["play_id"])))
        gsr[key], desc[key] = float(p["_g"]), p
        for gid, code, units in play_events(p):
            events[gid].append((key, code, units))

    mine, per_play, name_of = {}, {}, {}
    for (f, mid), _ in starters.items():
        info = players.get(mid, {})
        name_of[info.get("name", mid)] = (f, mid)
        by_key, total = score_plays(events.get(ids.get(mid), []), rules.get(info.get("position"), {}))
        mine[(f, mid)], per_play[(f, mid)] = total, by_key

    results = []

    def row(name, ok, detail, items=()):
        results.append({"check": name, "status": ok if isinstance(ok, str) else ("PASS" if ok else "FAIL"), "detail": detail, "items": list(items)})

    label = lambda k: f"{players.get(k[1], {}).get('name', k[1])} ({k[0]})"  # noqa: E731

    fin = next(c for c in cues if c["event"] == "final")
    shown = {fa: float(fin["cum_a"]), fb: float(fin["cum_b"])}
    row("Final card equals MFL official (newest snapshot)", all(abs(shown[f] - official[f]) <= 0.005 for f in (fa, fb)),
        f"shown {shown[fa]} / {shown[fb]}, official {official[fa]} / {official[fb]}; {wr_path.name}")

    sums = {f: sum(v for (t, _), v in starters.items() if t == f) for f in (fa, fb)}
    row("Official starter scores add to official team score", all(abs(sums[f] - official[f]) <= TOL for f in (fa, fb)),
        "; ".join(f"{f}: starters {sums[f]:.2f} vs team {official[f]:.2f}" for f in (fa, fb)))

    gaps = [f"{label(k)}: recount {mine[k]:.2f}, MFL {v:.2f}" for k, v in starters.items() if abs(mine[k] - v) > TOL]
    row("Player totals: my recount = MFL", not gaps, f"{len(starters) - len(gaps)} of {len(starters)} exact", gaps)

    video = defaultdict(float)
    for r in wp:
        if r["kind"] == "play":
            for nm, pts in parse_who(r["who"]):
                video[name_of.get(nm, ("?", nm))] += pts
    vgaps = [f"{label(k)}: video {video[k]:.2f}, MFL {v:.2f}" for k, v in starters.items() if abs(video[k] - v) > TOL]
    row("Player totals: video = MFL", not vgaps, f"{len(starters) - len(vgaps)} of {len(starters)} exact", vgaps)
    tgaps = {f: sum(video[k] for k in starters if k[0] == f) - official[f] for f in (fa, fb)}
    row("Running score ends at the official score (no jump at the final card)", all(abs(v) <= TOL for v in tgaps.values()),
        "; ".join(f"{f}: play-by-play total is {tgaps[f]:+.2f} off official" for f in (fa, fb)))

    plays = [r for r in wp if r["kind"] == "play"]
    seen = count_lead_changes((float(r["cum_a"]), float(r["cum_b"])) for r in plays)
    timeline = []
    for f, mid in starters:
        for key, pts in per_play[(f, mid)].items():
            timeline.append((desc[key].get("time_of_day") or "", key, f, pts))
    timeline.sort(key=lambda t: (t[0], t[1]))
    a = b = 0.0
    pairs = []
    for _, _, f, pts in timeline:
        a, b = (a + pts, b) if f == fa else (a, b + pts)
        pairs.append((round(a, 2), round(b, 2)))
    mine_n = count_lead_changes(pairs)
    row("Lead changes match the recount", seen == mine_n, f"video {seen}, recount {mine_n}")

    # callouts: locate the wp.csv play by its running totals, then check the points against my per-play points
    index = {}
    for r in plays:
        index.setdefault((f"{float(r['cum_a']):.2f}", f"{float(r['cum_b']):.2f}", f"{float(r['wp_a']):.4f}"), (r["game_id"], int(float(r["play_id"]))))
    bad, odd, shown_keys = [], [], set()
    callouts = [c for c in cues if c["event"] == "callout"]
    by_person = {" ".join(reversed(n.split(", ", 1))): k for n, k in name_of.items()}
    for c in callouts:
        at = f"{float(c['video_ts']):.1f}s {c['text']} {c['points']}"
        key = index.get((c["cum_a"], c["cum_b"], c["wp_a"]))
        who = by_person.get(c["player"])
        if not key or not who:
            bad.append(f"{at}: cannot locate play or player")
            continue
        m = re.search(r" (\d+) plays · ", c["text"])
        n = int(m.group(1)) if m else 1
        mp = per_play[who]
        if n == 1:
            keys = [key]
        else:
            keys = sorted((k for k, v in mp.items() if k[0] == key[0] and abs(v) > 1e-9 and 0 <= gsr[k] - gsr[key] <= MERGE_GSR), key=lambda k: gsr[k])[:n]
            if re.search(r"plays · .*\d-yd", c["text"]):
                odd.append(f"{at}: summed yards of {n} plays written as one play")
            for value, word in re.findall(r"(-?\d+) (pass|rush|rec) yds", c["text"]):
                col = {"pass": "passing_yards", "rush": "rushing_yards", "rec": "receiving_yards"}[word]
                id_col = {"pass": "passer_player_id", "rush": "rusher_player_id", "rec": "receiver_player_id"}[word]
                real = sum(num(desc[k].get(col)) for k in keys if desc[k].get(id_col) == ids.get(who[1]))
                if int(value) != int(round(real)):
                    bad.append(f"{at}: {word} yards in play-by-play {real:.0f}")
        shown_keys.update((who, k) for k in keys)
        got = sum(mp.get(k, 0.0) for k in keys)
        if abs(got - float(c["points"])) > TOL:
            bad.append(f"{at}: recount {got:+.2f}")
        y = re.search(r"(\d+)-yd (TD pass|rush TD|TD catch|pass|catch|run)$", c["text"])
        if y and n == 1:
            col = {"TD pass": "passing_yards", "pass": "passing_yards", "rush TD": "rushing_yards", "run": "rushing_yards"}.get(y.group(2), "receiving_yards")
            if int(y.group(1)) != int(abs(num(desc[key].get(col)))):
                bad.append(f"{at}: play-by-play yards {num(desc[key].get(col)):.0f}")
    row("Every callout's points and yards match the play", not bad, f"{len(callouts) - len(bad)} of {len(callouts)} agree", bad)
    row("Merged callout labels are unambiguous", not odd, f"{len(odd)} merged callouts", odd)

    big = sorted(((abs(v), v, k, key) for k in starters for key, v in per_play[k].items() if abs(v) >= 10), key=lambda t: -t[0])
    missed = [f"{label(k)} {v:+.2f} Q{desc[key].get('qtr')} {desc[key].get('desc', '')[:80]}" for _, v, k, key in big if (k, key) not in shown_keys]
    row("Every 10+ point play has a callout", not missed, f"{len(big) - len(missed)} of {len(big)} shown", missed)

    codes = [f"{float(c['video_ts']):.1f}s {c['text']}" for c in callouts if raw_code(c["text"])]
    row("No raw stat codes on cards", not codes, f"{len(codes)} cards", codes)

    unplaced = summary.get("unplaced_starters", [])
    scored = any(mine.get((f, m), 0) or starters.get((f, m), 0) for f, m, _ in unplaced)
    status = "FAIL" if scored else ("WARN" if unplaced else "PASS")     # a scoreless unplaced starter changes no number on screen
    row("Every starter is placed in a game (win probability)", status, f"{len(unplaced)} unplaced",
        [f"{n} ({f}): recount {mine.get((f, m), 0):.2f}, MFL {starters.get((f, m), 0):.2f}" for f, m, n in unplaced])
    return results


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    results = check(int(argv[0]), int(argv[1]), argv[2])
    for r in results:
        print(f"{r['status']:4}  {r['check']}  [{r['detail']}]")
        for item in r["items"][:12]:
            print(f"        {item}")
        if len(r["items"]) > 12:
            print(f"        ... {len(r['items']) - 12} more (see check_report.json)")
    (Path(argv[2]) / "check_report.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 1 if any(r["status"] == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
