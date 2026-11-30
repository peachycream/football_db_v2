"""/recap/ : build the championship-style recap video for any matchup of league 30590.

Pick season, week and matchup, then Preview (a few seconds: keyframes, win-probability curve, cue files) or Render
(about 5 minutes: the MP4). The page lists only what the marts hold: weeks come from mart_recap_play_points and
matchups from mart_matchup_card (rule 10: apps read mart_* only). The picture itself is made by `python -m fdb recap`,
run as a subprocess exactly as you would run it by hand; this page writes only files under output/recap/app/ and
touches no database table. One job runs at a time. League 30590 only: the colours and the per-play points table exist
for no other league yet."""
import html
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode

from flask import Blueprint, abort, jsonify, redirect, request, send_from_directory

from fdb import config, matchup_card as mc

from .shell import page_shell

bp = Blueprint("recap", __name__)
PATH = "/recap/"
LEAGUE = "30590"
OUT_ROOT = config.ROOT / "output" / "recap" / "app"
KEY_RE = re.compile(r"^\d+_\d{4}_w\d+_\d{4}_\d{4}$")
DEFAULT_MINUTES, DEFAULT_MIN_PTS = 6.0, 2.0
_JOBS = {}                 # key -> {"proc", "mode", "started"}
_LOCK = threading.Lock()


# ------------------------------------------------------------------------------------------- helpers
def _db():
    conn = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _e(x):
    return html.escape("" if x is None else str(x))


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float(v, lo, hi, default):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, x))


def _url(**kw):
    return PATH + "?" + urlencode({k: v for k, v in kw.items() if v not in (None, "")})


def key_for(season, week, a, b):
    return f"{LEAGUE}_{season}_w{week}_{a}_{b}"


def command(season, week, a, b, preview, minutes, min_pts, out_dir):
    """The exact `fdb recap` command line for this choice (argument list, never a shell string)."""
    cmd = [sys.executable, "-m", "fdb", "recap", "--league", LEAGUE, "--season", str(season), "--week", str(week),
           "--a", a, "--b", b, "--minutes", str(minutes), "--min-callout-pts", str(min_pts), "--out", str(out_dir)]
    return cmd + (["--preview"] if preview else [])


def recap_seasons(conn):
    return [r[0] for r in conn.execute("SELECT DISTINCT season FROM mart_recap_play_points WHERE league_id = ? ORDER BY season DESC", (LEAGUE,))]


def recap_weeks(conn, season):
    return [r[0] for r in conn.execute("SELECT DISTINCT week FROM mart_recap_play_points WHERE league_id = ? AND season = ? ORDER BY week DESC",
                                       (LEAGUE, season))]


def game_ids(g):
    """(A, B) = (away, home): the broadcast order, so the road team is on the left of the video."""
    return g["away_id"], g["home_id"]


# ------------------------------------------------------------------------------------------- jobs
def _job_file(key):
    return OUT_ROOT / key / "job.json"


def _write_job(key, **kw):
    p = _job_file(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    cur = {}
    if p.exists():
        try:
            cur = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            cur = {}
    cur.update(kw)
    p.write_text(json.dumps(cur), encoding="utf-8")


def running_key():
    with _LOCK:
        for k, j in _JOBS.items():
            if j["proc"].poll() is None:
                return k
    return None


def start_job(season, week, a, b, preview, minutes, min_pts):
    """Start `fdb recap` for this matchup in the background. Returns (key, None) or (None, reason)."""
    key = key_for(season, week, a, b)
    out_dir = OUT_ROOT / key
    with _LOCK:
        for k, j in _JOBS.items():
            if j["proc"].poll() is None:
                return None, f"another job is still running ({k}); one at a time"
        out_dir.mkdir(parents=True, exist_ok=True)
        log = open(out_dir / "run.log", "w", encoding="utf-8")
        proc = subprocess.Popen(command(season, week, a, b, preview, minutes, min_pts, out_dir), cwd=str(config.ROOT),
                                stdout=log, stderr=subprocess.STDOUT)
        _JOBS[key] = {"proc": proc, "mode": "preview" if preview else "render", "started": time.time()}
        _write_job(key, mode="preview" if preview else "render", status="running", started=time.time(), finished=None, exit=None,
                   minutes=minutes, min_pts=min_pts)

    def watch():
        code = proc.wait()
        log.close()
        _write_job(key, status="done" if code in (0, 1) else "failed", finished=time.time(), exit=code)

    threading.Thread(target=watch, daemon=True).start()
    return key, None


def job_status(key):
    p = _job_file(key)
    info = {}
    if p.exists():
        try:
            info = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            info = {}
    live = _JOBS.get(key)
    if info.get("status") == "running" and not (live and live["proc"].poll() is None):
        info["status"] = "interrupted"                 # the app restarted while it ran
    info.setdefault("status", "none")
    d = OUT_ROOT / key
    info["keyframes"] = sorted(x.name for x in (d / "keyframes").glob("*.png")) if (d / "keyframes").exists() else []
    info["mp4"] = next((x.name for x in d.glob("recap_*.mp4")), None) if d.exists() else None
    info["elapsed"] = round(time.time() - info["started"]) if info.get("status") == "running" and info.get("started") else None
    return info


def summary_of(key):
    p = OUT_ROOT / key / "wp_summary.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------- page
PAGE_CSS = """
<style>
.rc-wrap{display:flex;gap:24px;flex-wrap:wrap;align-items:flex-start}
.rc-side{width:340px;max-width:100%}
.rc-main{flex:1 1 480px;min-width:0}
.rc-h{font-size:.7rem;letter-spacing:.08em;color:var(--tx-mut);margin:14px 0 6px;font-weight:700}
.rc-chips a,.rc-chips span{display:inline-block;padding:3px 9px;margin:0 4px 4px 0;border:1px solid var(--edge);border-radius:99px;color:var(--tx);text-decoration:none;font-size:.78rem}
.rc-chips a.on,.rc-chips span.on{border-color:var(--accent);color:var(--accent);font-weight:700}
.rc-game{display:block;padding:8px 10px;border:1px solid var(--edge);border-radius:8px;margin-bottom:6px;color:var(--tx);text-decoration:none;font-size:.8rem}
.rc-game.on{border-color:var(--accent);background:var(--surf-2)}
.rc-game small{display:block;color:var(--tx-mut);margin-top:2px}
.rc-form label{display:block;font-size:.78rem;color:var(--tx-mut);margin:8px 0 3px}
.rc-form input[type=number]{width:90px;padding:4px 6px;background:var(--surf-2);color:var(--tx);border:1px solid var(--edge);border-radius:6px}
.rc-btns{margin-top:12px;display:flex;gap:8px;flex-wrap:wrap}
.rc-btns button{padding:8px 14px;border-radius:8px;border:1px solid var(--accent);background:transparent;color:var(--accent);font-weight:700;cursor:pointer}
.rc-btns button.pri{background:var(--accent);color:#000}
.rc-btns button:disabled{opacity:.4;cursor:not-allowed}
.rc-status{border:1px solid var(--edge);border-left:3px solid var(--accent);padding:10px 14px;border-radius:6px;margin-bottom:14px;font-size:.85rem}
.rc-status.bad{border-left-color:#e83e3e}
.rc-kf{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;margin-top:10px}
.rc-kf a{display:block;border:1px solid var(--edge);border-radius:8px;overflow:hidden;color:var(--tx-mut);text-decoration:none;font-size:.7rem}
.rc-kf img{display:block;width:100%}
.rc-kf span{display:block;padding:4px 8px}
.rc-main video{width:100%;max-width:960px;border-radius:8px;border:1px solid var(--edge);background:#000}
.rc-files a{margin-right:14px;font-size:.8rem}
.rc-note{font-size:.75rem;color:var(--tx-mut);margin-top:14px;max-width:760px}
</style>
"""


def _resolve(conn):
    ss = recap_seasons(conn)
    if not ss:
        return None, None, [], None
    season = _int(request.args.get("season"))
    season = season if season in ss else ss[0]
    ws = recap_weeks(conn, season)
    week = _int(request.args.get("week"))
    week = week if week in ws else ws[0]
    return ss, season, ws, week


@bp.route(PATH)
def page():
    conn = _db()
    try:
        ss, season, ws, week = _resolve(conn)
        if ss is None:
            return page_shell("Recap video", '<div class="alert">No recap data yet. The weekly job builds <code>mart_recap_play_points</code> '
                              "(run <code>fdb weekly</code>).</div>", active=PATH)
        gs = mc.games(conn, LEAGUE, season, week)
        h, a = request.args.get("home"), request.args.get("away")
        pick = next((g for g in gs if g["home_id"] == h and g["away_id"] == a), gs[0] if gs else None)
        league_name = mc.league_name(conn, LEAGUE)
    finally:
        conn.close()
    minutes = _float(request.args.get("minutes"), 3.0, 12.0, DEFAULT_MINUTES)
    min_pts = _float(request.args.get("min_pts"), 0.0, 30.0, DEFAULT_MIN_PTS)
    s_chips = "".join(f'<a class="{"on" if s == season else ""}" href="{_e(_url(season=s))}">{s}</a>' for s in ss)
    w_chips = "".join(f'<a class="{"on" if w == week else ""}" href="{_e(_url(season=season, week=w))}">{w}</a>' for w in ws)
    rows = ""
    for g in gs:
        on = pick is not None and g["home_id"] == pick["home_id"] and g["away_id"] == pick["away_id"]
        score = f' &middot; {g["away_score"]:,.2f} to {g["home_score"]:,.2f}' if g["state"] == "FINAL" and g["home_score"] is not None else ""
        rows += (f'<a class="rc-game {"on" if on else ""}" href="{_e(_url(season=season, week=week, home=g["home_id"], away=g["away_id"], minutes=minutes, min_pts=min_pts))}">'
                 f'<b>{_e(g["away_name"])}</b> at <b>{_e(g["home_name"])}</b>'
                 f'<small>{_e(g["state"])}{score}</small></a>')
    busy = running_key()
    form = ""
    if pick:
        form = (f'<form class="rc-form" method="post" action="{PATH}run">'
                f'<input type="hidden" name="season" value="{season}"><input type="hidden" name="week" value="{week}">'
                f'<input type="hidden" name="home" value="{_e(pick["home_id"])}"><input type="hidden" name="away" value="{_e(pick["away_id"])}">'
                f'<label>Length in minutes before the 25% play speed-up (the video comes out shorter)</label>'
                f'<input type="number" name="minutes" min="3" max="12" step="0.5" value="{minutes:g}">'
                f'<label>Smallest play shown as a callout, points</label>'
                f'<input type="number" name="min_pts" min="0" max="30" step="0.5" value="{min_pts:g}">'
                f'<div class="rc-btns"><button name="mode" value="preview" {"disabled" if busy else ""}>Preview (seconds)</button>'
                f'<button class="pri" name="mode" value="render" {"disabled" if busy else ""}>Render video (about 5 min)</button></div></form>')
    side = (f'<div class="rc-side"><div class="rc-h">LEAGUE</div><div class="rc-chips"><span class="on">{_e(league_name)}</span></div>'
            f'<div class="rc-h">SEASON</div><div class="rc-chips">{s_chips}</div>'
            f'<div class="rc-h">WEEK (weeks with play-by-play points)</div><div class="rc-chips">{w_chips}</div>'
            f'{form}<div class="rc-h">{len(gs)} MATCHUPS</div>{rows}</div>')
    if pick is None:
        main = '<div class="alert">No matchups for this week.</div>'
    else:
        a_id, b_id = game_ids(pick)
        key = key_for(season, week, a_id, b_id)
        main = _main(key, pick, season, week)
    note = ('<div class="rc-note">League 30590 only: team colours and the per-play points table exist for no other league yet. '
            "A render needs the week's play-by-play, lineups and results loaded. Files land under <code>output\\recap\\app\\</code> "
            "and are not committed. The left team in the video is the road team.</div>")
    poll = ('<script>setInterval(function(){fetch("/api/recap/status?key=" + KEY).then(function(r){return r.json()}).then(function(s){'
            'if(s.status!=="running"){location.reload()}})},3000)</script>')
    status = job_status(key_for(season, week, *game_ids(pick))) if pick else {}
    script = poll.replace("KEY", json.dumps(key_for(season, week, *game_ids(pick)))) if status.get("status") == "running" else ""
    return page_shell("Recap video", PAGE_CSS + f'<div class="rc-wrap">{side}<div class="rc-main">{main}{note}</div></div>{script}', active=PATH)


def _main(key, g, season, week):
    st = job_status(key)
    title = f'<h2 style="margin:0 0 10px">{_e(g["away_name"])} <span style="color:var(--tx-mut)">at</span> {_e(g["home_name"])} &middot; week {week}, {season}</h2>'
    status = st["status"]
    msg = request.args.get("msg")
    box = ""
    if msg == "busy":
        box += '<div class="rc-status bad">Another job is still running. One at a time; wait for it to finish.</div>'
    if status == "running":
        box += f'<div class="rc-status"><b>{_e(st.get("mode", "")).capitalize()} running</b> &middot; {st.get("elapsed") or 0} s so far. This page refreshes itself when it finishes.</div>'
    elif status == "failed":
        box += (f'<div class="rc-status bad"><b>The last run failed</b> (exit {_e(st.get("exit"))}). '
                f'<a href="{PATH}file/{_e(key)}/run.log">log</a></div>')
    elif status == "interrupted":
        box += '<div class="rc-status bad">The last run was interrupted (the app restarted). Run it again.</div>'
    elif status == "done":
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.get("finished") or 0))
        warn = (' <b>Rebuilt totals differ from MFL by more than 0.05</b> (the video still shows MFL\'s number).' if st.get("exit") == 1 else "")
        box += f'<div class="rc-status"><b>{_e(st.get("mode", "")).capitalize()} finished</b> {when}.{warn}</div>'
    if status == "none":
        return title + '<div class="rc-status">Nothing built for this matchup yet. Choose Preview (seconds) or Render video (about 5 minutes).</div>'
    out = title + box
    sm = summary_of(key)
    if sm and status != "running":
        fin = sm.get("final", {})
        out += (f'<div style="margin-bottom:10px;font-size:.9rem">Official MFL: <b>{_e(g["away_name"])}</b> {fin.get("mfl_a", 0):,.2f} &middot; '
                f'<b>{_e(g["home_name"])}</b> {fin.get("mfl_b", 0):,.2f}</div>')
    if st["mp4"] and status != "running":
        out += (f'<video controls preload="metadata" src="{PATH}file/{_e(key)}/{_e(st["mp4"])}"></video>'
                f'<div class="rc-files" style="margin:8px 0"><a href="{PATH}file/{_e(key)}/{_e(st["mp4"])}" download>Download MP4</a></div>')
    if status != "running":
        files = "".join(f'<a href="{PATH}file/{_e(key)}/{n}">{n}</a>' for n in ("cues.srt", "cues.csv", "narration_draft.md", "wp_summary.json", "wp.csv")
                        if (OUT_ROOT / key / n).exists())
        if files:
            out += f'<div class="rc-files">{files}</div>'
        if (OUT_ROOT / key / "wp_curve.png").exists():
            out += f'<div class="rc-h">WIN-PROBABILITY CURVE</div><img src="{PATH}file/{_e(key)}/wp_curve.png" style="max-width:100%;border-radius:8px">'
        if st["keyframes"]:
            kf = "".join(f'<a href="{PATH}file/{_e(key)}/keyframes/{_e(n)}"><img src="{PATH}file/{_e(key)}/keyframes/{_e(n)}" loading="lazy"><span>{_e(n[:-4])}</span></a>'
                         for n in st["keyframes"])
            out += f'<div class="rc-h">KEYFRAMES</div><div class="rc-kf">{kf}</div>'
    return out


@bp.route(PATH + "run", methods=["POST"])
def run():
    conn = _db()
    try:
        season, week = _int(request.form.get("season")), _int(request.form.get("week"))
        if season not in recap_seasons(conn) or week not in recap_weeks(conn, season):
            abort(400, "no recap data for that season/week")
        gs = mc.games(conn, LEAGUE, season, week)
    finally:
        conn.close()
    h, a = request.form.get("home"), request.form.get("away")
    if not any(g["home_id"] == h and g["away_id"] == a for g in gs):
        abort(400, "that matchup is not in this week")
    mode = request.form.get("mode")
    if mode not in ("preview", "render"):
        abort(400, "mode must be preview or render")
    minutes = _float(request.form.get("minutes"), 3.0, 12.0, DEFAULT_MINUTES)
    min_pts = _float(request.form.get("min_pts"), 0.0, 30.0, DEFAULT_MIN_PTS)
    key, why = start_job(season, week, a, h, mode == "preview", minutes, min_pts)
    return redirect(_url(season=season, week=week, home=h, away=a, minutes=minutes, min_pts=min_pts, msg=None if key else "busy"), code=303)


@bp.route("/api/recap/status")
def api_status():
    key = request.args.get("key", "")
    if not KEY_RE.match(key):
        return jsonify({"error": "bad key"}), 400
    return jsonify(job_status(key))


@bp.route(PATH + "file/<key>/<path:rest>")
def files(key, rest):
    if not KEY_RE.match(key) or not (OUT_ROOT / key).is_dir():
        abort(404)
    resp = send_from_directory(str(OUT_ROOT / key), rest, conditional=True)
    resp.headers["Cache-Control"] = "no-cache"
    return resp
