"""/wheel/ : IDP matchup wheel. Reads mart_* views only (fdb/wheel.py) and writes nothing.

A radial heat map: one spoke per offense, one ring per measure, coloured by rank (green = best for the
defender). Picking a team shows its IDPs' matchup for that week as bars.
"""
import json
import sqlite3

from flask import Blueprint, Response, request

from fdb import config, wheel

from .shell import page_shell

bp = Blueprint("wheel", __name__)
PATH = "/wheel/"


@bp.route("/api/wheel/data")
def api_data():
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, timeout=10)
    try:
        weeks = [int(w) for w in (request.args.get("weeks") or "").split(",") if w.isdigit()]
        data = wheel.build(conn, request.args.get("season", type=int), weeks, request.args.get("matchup", type=int),
                           request.args.get("source", "pff"))
    except Exception as e:      # a missing view (migration 068 not applied) must say so, not 500 blank
        return Response(json.dumps({"error": f"{type(e).__name__}: {e}"}), status=500, mimetype="application/json")
    finally:
        conn.close()
    return Response(json.dumps(data), mimetype="application/json")


BODY = """
<style>
body.wh-light{--bg:#eef1f7;--surf-1:#ffffff;--surf-2:#ffffff;--surf-3:#e6e9f2;--edge:#c9cfdd;--edge-soft:#dde1ea;--tx:#111522;--tx-mut:#4a5268;--tx-dim:#656d84;--accent:#007a55;--good:#0b7a2a;--bad:#c4001a}
.wh-bar{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:12px}
.wh-bar label{font-size:.7rem;letter-spacing:1px;text-transform:uppercase;display:flex;flex-direction:column;gap:4px}
.wh-bar button,.wh-bar select,#weeks button{background:var(--surf-2);color:var(--tx);border:1px solid var(--edge);border-radius:6px;padding:6px 10px;cursor:pointer}
#weeks{display:flex;gap:5px;flex-wrap:wrap;margin-bottom:14px;align-items:center}
#weeks button.on{background:#19c8ff;border-color:#19c8ff;color:#000;font-weight:800}
.wh-grid{display:flex;gap:18px;flex-wrap:wrap;align-items:flex-start}
.wh-card{background:var(--surf-2);border:1px solid var(--edge);border-radius:10px;padding:14px}
#wheel{flex:1 1 640px;max-width:980px}
#wheel.wh-gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(520px,1fr));gap:18px;max-width:none}
#side{flex:1 1 320px;max-width:440px}
.wh-ex{border-radius:18px;padding:10px}
.wh-ex>a{display:block;font-weight:800;padding:4px 8px 10px;color:#fff;text-shadow:0 0 4px #000}
svg.wheel{width:100%;height:auto;display:block}
.wh-bar a{color:#19c8ff;padding:6px 0}
.spoke{cursor:pointer}
.wh-row{display:grid;grid-template-columns:100px 1fr;gap:10px;align-items:start;margin:10px 0;font-size:.8rem}
.wh-track{position:relative;height:28px}
.wh-fill{position:absolute;inset:0 auto 0 0;border-radius:4px}
.wh-num{position:relative;display:inline-block;line-height:28px;padding:0 8px;font-weight:800;color:#fff;text-shadow:0 0 4px #000,0 0 4px #000}
/* fit: fit() sets --fit to the space left under the controls */
.content{padding-top:10px !important;padding-bottom:6px !important}
.wh-bar{margin-bottom:8px}
.wh-weeks{display:flex;gap:10px;align-items:center;margin-bottom:8px;font-size:.7rem;letter-spacing:1px;text-transform:uppercase}
#weeks{margin-bottom:0}
.wh-grid{flex-wrap:nowrap;gap:12px}
#wheel{flex:0 0 auto}
#wheel .wh-ex{padding:6px}
#wheel svg.wheel{width:var(--fit,640px);height:var(--fit,640px)}
#side{flex:1 1 280px;max-width:460px;max-height:calc(var(--fit,640px) + 12px);overflow:auto}
#side .wh-card{padding:8px 12px}
#side .wh-card+.wh-card{margin-top:8px !important}
#side h3{font-size:.95rem}
#side p{margin-top:3px !important;font-size:.8rem}
.wh-row{margin:3px 0;grid-template-columns:84px 1fr}
.wh-track{height:19px}
.wh-num{line-height:19px}
.wh-row svg,#side .wh-card>svg{height:18px;display:block}
.wh-trend{display:flex;gap:8px;align-items:center}
.wh-trend svg{flex:1}
.wh-trend small{white-space:nowrap}
@media(max-width:820px){.wh-grid{flex-wrap:wrap}#side{max-height:none;max-width:none}}
</style>
<div class="wh-bar">
 <label>Year<select id="season"></select></label>
 <label>Matchup week<select id="matchup"></select></label>
 <label>IDP team<select id="team"></select></label>
 <label>Order the wheel by<select id="sort"></select></label>
 <label>Theme<button id="mode" type="button" role="switch">☾ Dark</button></label>
 <label>Export<button id="png" type="button">⬇ PNG</button></label>
</div>
<div class="wh-weeks"><span>Weeks of data</span><div id="weeks"></div></div>
<div class="wh-grid"><div id="wheel">Loading…</div><div id="side"></div></div>
<script src="/static/wheel.js"></script>
<script>start();</script>
"""


@bp.route(PATH)
def page():
    return page_shell("IDP Wheel", BODY, active=PATH)
