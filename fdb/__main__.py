"""python -m fdb <command>. Dry-run by default for anything that writes core tables."""
import argparse
import json
import sys

from . import db, loader as fw, rebuild, schedule, weekly
from .loaders import LOADERS, get


def _conn():
    c = db.connect()
    db.apply_schema(c)
    return c


def cmd_fetch(a):
    conn, ld = _conn(), get(a.loader)
    rc = 0
    for p in fw.fetch_partitions(conn, ld, a.season):
        try:
            rec, fetched = fw.fetch(conn, ld, p, refetch=a.refetch)
        except Exception as e:  # one refused partition (MFL 429) must not hide the others
            print(f"FAILED  {ld.source}/{ld.endpoint}/{p}: {type(e).__name__}: {e}")
            rc = 1
            continue
        print(f"{'fetched' if fetched else 'cached '} {rec.path} rows={rec.row_count} final={rec.is_final}")
    return rc


def cmd_load(a):
    conn, ld = _conn(), get(a.loader)
    rc = 0
    for sc in fw.scopes(conn, ld, a.season):
        if fw.raw_for(ld, sc) is None:
            print(f"{sc.label}: no raw file (not fetched yet)")
            rc = 1
            continue
        res = fw.load(conn, ld, sc, apply=a.apply)
        state = "APPLIED" if res["applied"] else ("FAILED" if res["failures"] else "dry-run ok")
        print(f"{sc.label}: {state} rows={res['rows']}" + (f"  {res['failures']}" if res["failures"] else ""))
        if res["new_fields"]:
            print(f"  warning: new source fields {res['new_fields']}")
        rc = rc or bool(res["failures"])
    if a.apply and fw.sync_snapshots(conn, ld):
        print("removed core rows of snapshots whose raw file was pruned")
    if not a.apply:
        print("(dry run: nothing written; pass --apply)")
    return rc


def cmd_update(a):
    rc = cmd_fetch(a)
    return cmd_load(a) or rc  # load whatever was fetched, even if some partitions were refused


def cmd_weeks(a):
    conn = _conn()
    season = a.season or schedule.current_season(conn)
    wk = schedule.completed_weeks(conn, season)
    print(json.dumps({"season": season, "closed": schedule.season_is_closed(conn, season),
                      "completed_weeks": [f"{t} {w}" for t, w in wk]}, indent=2))
    return 0


def cmd_check(a):
    conn, rc = _conn(), 0
    for lid in (a.loader or sorted(LOADERS)):
        ld = get(lid)
        sc = fw.scopes(conn, ld)
        if not sc:
            print(f"{lid}: no scopes loaded"); continue
        ok, before, after = fw.check_idempotent(conn, ld, sc[-1])
        print(f"{lid} {sc[-1].label}: {'IDEMPOTENT' if ok else 'CHANGED ON RE-RUN'}")
        rc = rc or not ok
    return rc


def cmd_identity(a):
    from . import identity
    r = identity.build(_conn(), apply=a.apply)
    print(json.dumps(r, indent=2))
    if not a.apply:
        print("(dry run: nothing written; pass --apply)")
    return 1 if r["failures"] else 0


def cmd_reconcile(a):
    from . import reconcile
    conn, rc = _conn(), 0
    for season in a.season:
        for name, val, ok in reconcile.run(conn, season):
            print(f"{'ok  ' if ok else 'FAIL'} {name}: {val}")
            rc = rc or not ok
    return rc


def cmd_card(a):
    from . import card_render
    conn = _conn()
    try:
        path, card = card_render.render_to_file(conn, a.league, a.season, a.week, a.home, a.away, a.out, a.mode)
    except card_render.RenderError as e:
        print(f"card: {e}")
        return 1
    finally:
        conn.close()
    pk = card["pick"] or {}
    print(f"{path}  ({card['away']['name']} at {card['home']['name']}, {card['league_name']} {card['season']} week {card['week']}, "
          f"{card['state']}{', FEATURED' if card['featured'] else ''}; ranked on {pk.get('basis')})")
    print("rendered only; nothing was posted")
    return 0


def cmd_matchup_refresh(a):
    from . import matchup_refresh
    conn = _conn()
    try:
        return matchup_refresh.run(conn, a.league)
    finally:
        conn.close()


def cmd_live_refresh(a):
    from . import matchup_refresh
    conn = _conn()
    try:
        return matchup_refresh.run(conn, a.league, live=True)
    finally:
        conn.close()


def cmd_post(a):
    from . import discord_post
    conn = _conn()
    try:
        return discord_post.run(conn, a.mode, a.league, send_it=a.send, yes=a.yes, repost=a.repost,
                                ignore_weekly_status=a.ignore_weekly_status, allow_no_projection=a.allow_no_projection,
                                game=a.game)
    finally:
        conn.close()


def cmd_choices(a):
    from . import matchup_choices
    pairs = []
    for g in a.include or []:
        pair = matchup_choices.parse_pair(g)
        if pair is None:
            print(f"choices: --include wants two franchise ids like 0024:0023, got {g!r}")
            return 1
        pairs.append(pair)
    conn = _conn()
    try:
        return matchup_choices.run(conn, a.league, n=a.n, include=pairs)
    finally:
        conn.close()


def cmd_recap(a):
    from . import recap_render, recap_wp
    fa, fb = a.a, a.b
    if not (fa and fb):
        conn = recap_wp.connect_ro()
        ids = [r[0] for r in conn.execute("SELECT DISTINCT id FROM core_mfl_weekly_results WHERE league_id = ? AND season = ? AND week = ? ORDER BY id",
                                          (a.league, a.season, a.week))]
        conn.close()
        if len(ids) != 2:
            print(f"week has {len(ids)} franchises, not a single head-to-head: pass --a and --b")
            return 2
        fa, fb = ids
    rep, out = recap_render.run(a.league, a.season, a.week, fa, fb, preview=a.preview, minutes=a.minutes, min_pts=a.min_callout_pts, out=a.out)
    print(json.dumps(rep, indent=1))
    print("written to", out)
    return 0 if rep["final_matches_mfl"] else 1


def cmd_alerts(a):
    from . import alerts
    if a.test_push:
        return alerts.test_push()
    conn = _conn()
    try:
        if a.watch:
            return alerts.watch(conn, send=a.send, poll_s=a.poll_seconds, horizon_h=a.horizon_hours)
        return alerts.run(conn, do_refresh=a.refresh, send=a.send, seed=a.seed)
    finally:
        conn.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["parity-ownership"]:  # its own parser: argparse REMAINDER drops leading --options
        from . import parity
        return parity.main(argv[1:])
    p = argparse.ArgumentParser(prog="fdb")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, h in (("fetch", cmd_fetch, "fetch raw for a loader"),
                        ("load", cmd_load, "load core rows from raw (dry-run unless --apply)"),
                        ("update", cmd_update, "fetch then load")):
        s = sub.add_parser(name, help=h)
        s.add_argument("loader")
        s.add_argument("--season", type=int, nargs="*", help="narrow the framework's scopes to these seasons")
        s.add_argument("--apply", action="store_true")
        s.add_argument("--refetch", action="store_true", help="ignore a usable cached raw file")
        s.set_defaults(fn=fn)
    s = sub.add_parser("identity", help="rebuild players / player_ids / identity_quarantine")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_identity)
    s = sub.add_parser("reconcile", help="cross-source agreement checks")
    s.add_argument("--season", type=int, nargs="+", required=True)
    s.set_defaults(fn=cmd_reconcile)
    s = sub.add_parser("weeks", help="completed weeks per the schedule")
    s.add_argument("--season", type=int)
    s.set_defaults(fn=cmd_weeks)
    s = sub.add_parser("check", help="idempotency: reload the latest scope and compare hashes")
    s.add_argument("--loader", nargs="*")
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("card", help="render the Matchup of the Week card to a PNG (data/cards/); posts nothing")
    s.add_argument("--league")
    s.add_argument("--season", type=int)
    s.add_argument("--week", type=int)
    s.add_argument("--home")
    s.add_argument("--away")
    s.add_argument("--mode", choices=("recap", "preview", "live"), help="what a job asks for: recap = the latest week with results "
                   "loaded, preview = the next week that has not kicked off (each with its featured game); refuses if not ready")
    s.add_argument("--out", help="write here instead of data/cards/")
    s.set_defaults(fn=cmd_card)
    s = sub.add_parser("matchup-refresh", help="re-fetch the next week's pairings, lineups and projections, rebuild the card data, and "
                       "say whether a recap and a preview are ready (for a late-set lineup or a Thursday refresh). Posts nothing")
    s.add_argument("--league", default="30590")
    s.set_defaults(fn=cmd_matchup_refresh)
    s = sub.add_parser("live-refresh", help="fetch MFL's live scores for the week in progress and rebuild the card data, so "
                       "`fdb post --mode live` can post the 'so far' card. Posts nothing")
    s.add_argument("--league", default="30590")
    s.set_defaults(fn=cmd_live_refresh)
    s = sub.add_parser("post", help="post the Matchup of the Week card to Discord (league 30590 only, MANUAL). Dry run by default: "
                       "renders the card and says what would be sent; nothing is sent without --send")
    s.add_argument("--mode", choices=("recap", "preview", "live"), required=True,
                   help="live = the 'so far' card of the week in progress (run `fdb live-refresh` first)")
    s.add_argument("--league", default="30590")
    s.add_argument("--send", action="store_true", help="actually post (asks to confirm unless --yes)")
    s.add_argument("--yes", action="store_true", help="skip the confirmation prompt (with --send)")
    s.add_argument("--repost", action="store_true", help="post again for a week already posted (or one whose attempt never finished)")
    s.add_argument("--ignore-weekly-status", action="store_true", help="post even though the last weekly run failed or is stale")
    s.add_argument("--game", help="post this game instead of the picker's top one, as two franchise ids (0024:0023, either order); "
                   "see `fdb choices`")
    s.add_argument("--allow-no-projection", action="store_true", help="post a preview that has no pre-kickoff projection")
    s.set_defaults(fn=cmd_post)
    s = sub.add_parser("choices", help="the Wednesday choice: the picker's best games for the next week with pros and cons, "
                       "written to data/cards/. Read only")
    s.add_argument("--league", default="30590")
    s.add_argument("--n", type=int, default=5, help="how many of the picker's top games to list")
    s.add_argument("--include", action="append", help="also list this game, as two franchise ids (0024:0023); repeatable")
    s.set_defaults(fn=cmd_choices)
    s = sub.add_parser("alerts", help="status changes for MY rostered players (Phase 12). Dry run by default: no network, "
                       "no writes, nothing sent")
    s.add_argument("--refresh", action="store_true", help="re-fetch the NFL and MFL injury feeds first (network reads)")
    s.add_argument("--seed", action="store_true", help="record the current statuses as the baseline; sends nothing")
    s.add_argument("--send", action="store_true", help="push the changes to ntfy (needs NTFY_TOPIC in .env) and record them")
    s.add_argument("--watch", action="store_true", help="poll ESPN every --poll-seconds inside each game's window (2 h before kickoff "
                   "until kickoff), exit when no window opens within --horizon-hours; with --send it also pushes the 15-minute final check")
    s.add_argument("--poll-seconds", type=int, default=120)
    s.add_argument("--horizon-hours", type=float, default=14)
    s.add_argument("--test-push", action="store_true", help="send ONE test notification and nothing else")
    s.set_defaults(fn=cmd_alerts)
    s = sub.add_parser("recap", help="championship recap video: storyboard, cue files and MP4 under output/recap/ (read-only on the DB)")
    s.add_argument("--league", required=True)
    s.add_argument("--season", type=int, required=True)
    s.add_argument("--week", type=int, required=True)
    s.add_argument("--a", help="franchise id (default: the two franchises of a single-game week)")
    s.add_argument("--b")
    s.add_argument("--preview", action="store_true", help="keyframes, cues and narration only; no MP4")
    s.add_argument("--minutes", type=float, default=6.0)
    s.add_argument("--min-callout-pts", type=float, default=2.0)
    s.add_argument("--out")
    s.set_defaults(fn=cmd_recap)
    sub.add_parser("parity-ownership", help="Phase 3 gate: /ownership/ owners vs the v1 oracle (see fdb/parity.py)")
    sub.add_parser("rebuild", help="rebuild the DB from data/raw with the network disabled").set_defaults(fn=lambda a: rebuild.run())
    s = sub.add_parser("weekly", help="the scheduled job")
    s.add_argument("--test-alert", action="store_true")
    s.set_defaults(fn=lambda a: weekly.test_alert() if a.test_alert else weekly.run())
    sub.add_parser("hash", help="content hash of the database").set_defaults(
        fn=lambda a: print(db.content_hash(_conn())) or 0)
    a = p.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
