"""/wheel2/ : IDP wheel, version 2. Your IDPs ranked by form and snaps under each league's MFL rules.

The ranking is fdb/idp_start.py's start score and uses NO opponent information: none of the six matchup stats
passed the pre-set backtest (analysis/wheel_v2/results.md). The wheel is shown underneath as background only.
Reads mart_* views (through fdb) and writes nothing.
"""
import json
import sqlite3

from flask import Blueprint, Response

from fdb import config
from fdb.idp_start import load_injuries

from .idp_start import LEAGUES, league_list
from .shell import page_shell

bp = Blueprint("wheel2", __name__)
PATH = "/wheel2/"


def _db():
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


@bp.route("/api/wheel2/injuries")
def injuries():
    conn = _db()
    try:
        merged = load_injuries(conn)
    except sqlite3.Error as e:
        return Response(json.dumps({"error": str(e)}), status=500, mimetype="application/json")
    finally:
        conn.close()
    return Response(json.dumps(merged), mimetype="application/json")


@bp.route(PATH)
def page():
    conn = _db()
    try:
        leagues = [x for x in league_list(conn) if x["id"] in LEAGUES]
    finally:
        conn.close()
    return page_shell("IDP Wheel v2", BODY.replace("__LEAGUES__", json.dumps(leagues)), active=PATH)


BODY = r"""
<style>
.v2 select{background:var(--surf-2);color:var(--tx);border:1px solid var(--edge);border-radius:6px;padding:6px 10px}
.v2 .warn{border:1px solid var(--mid);border-radius:10px;padding:10px 14px;margin:10px 0;font-size:.85rem;line-height:1.5}
.v2 .card{background:var(--surf-1);border:1px solid var(--edge);border-radius:10px;padding:12px;margin-bottom:12px}
.v2 table{width:100%;border-collapse:collapse;font-size:.82rem}
.v2 th,.v2 td{padding:5px 8px;border-bottom:1px solid var(--edge);text-align:right}
.v2 th:nth-child(-n+3),.v2 td:nth-child(-n+3){text-align:left}
.v2 tr.start td{background:rgb(var(--good-rgb) / .12)}
.v2 .bg{color:var(--tx-mut);font-style:italic}
.v2 .tag{font-size:.7rem;border:1px solid var(--bad);color:var(--bad);border-radius:4px;padding:0 5px;margin-left:5px}
.v2 summary{cursor:pointer;font-weight:800}
#bgwheel svg{width:min(100%,760px);height:auto;display:block;margin:10px auto}
</style>
<div class="v2">
 <label>League <select id="league"></select></label>
 <div class="warn"><b>Ranked on form and snaps only.</b> Six opponent stats were tested on 2021–2025 and none passed
 (best gain 0.16% against a 2% mark). The opponent column is background, not a reason to start or sit anyone.</div>
 <div id="out">Loading…</div>
 <details class="card"><summary>Background: matchup wheel (did not predict in testing)</summary><div id="bgwheel"></div></details>
</div>
<script src="/static/wheel.js"></script>
<script>
(async()=>{
const L=__LEAGUES__, el=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const n1=v=>v==null?'–':v.toFixed(1), pc=v=>v==null?'–':Math.round(v*100)+'%';
setMode(MODE);
el('#league').innerHTML=L.map(l=>'<option value="'+l.id+'">'+esc(l.name)+'</option>').join('');
const inj=await (await fetch('/api/wheel2/injuries')).json();
const wheels={};
async function load(){
  el('#out').textContent='Loading…';
  const d=await (await fetch('/api/idp/data?league='+el('#league').value)).json();
  if(d.error){el('#out').textContent=d.error;return}
  const w=wheels[d.asof]||(wheels[d.asof]=await (await fetch('/api/wheel/data?source=nflverse&season='+d.season+'&matchup='+d.asof)).json());
  D=w; sortKey='LB'; el('#bgwheel').innerHTML=wheelSVG('broadcast');
  // the league's lineup: each position's minimum first, then flex; never a player on bye, ruled out, or on an IR / taxi slot
  const slot={}, taken={}, R=d.lineup_rules;
  const parked={INJURED_RESERVE:'your IR slot',TAXI_SQUAD:'taxi'};
  const sidelined=p=>!!(inj[p.gsis_id]?.out||parked[p.owner.slot]);
  const fit=d.players.filter(p=>p.owner.status==='mine'&&p.proj!=null&&!p.bye&&!sidelined(p)).sort((a,b)=>b.proj-a.proj);
  const put=(p,as)=>{slot[p.gsis_id]=as;taken[p.pos]=(taken[p.pos]||0)+1};
  Object.entries(R.slots).forEach(([pos,[mn]])=>fit.filter(p=>p.pos===pos).slice(0,mn).forEach(p=>put(p,pos)));
  let flex=R.flex||0;
  fit.forEach(p=>{const s=R.slots[p.pos];if(flex>0&&!slot[p.gsis_id]&&s&&s[1]>s[0]&&(taken[p.pos]||0)<s[1]){put(p,'FLEX');flex--}});
  const group={DT:'DL',DE:'DL',LB:'LB',CB:'CB',S:'S'};
  const row=(p,i)=>{const opp=w.opponents[p.team], T=w.teams[opp], h=inj[p.gsis_id];
    const flag=(p.bye?'BYE':p.missed_last?'missed last game':'')+(h&&h.status!=='Active'?' '+h.status:'')+(parked[p.owner.slot]?' · '+parked[p.owner.slot]:'');
    return '<tr class="'+(slot[p.gsis_id]?'start':'')+'"><td>'+(slot[p.gsis_id]?'START '+slot[p.gsis_id]:i+1)+'</td><td title="'+esc(h&&h.note)+'">'+esc(p.name)+(flag.trim()?'<span class="tag">'+esc(flag.trim())+'</span>':'')+'</td><td>'+p.pos+' · '+p.team+'</td>'+
      '<td><b>'+n1(p.bye?null:p.proj)+'</b></td><td>'+n1(p.p20)+' – '+n1(p.p80)+'</td><td>'+n1(p.ppg)+'</td><td>'+n1(p.last3_ppg)+'</td><td>'+pc(p.snap_last3)+(p.trend==='up'?' ▲':p.trend==='down'?' ▼':'')+'</td><td>'+p.games+'</td>'+
      '<td class="bg">'+(opp?esc(opp)+' · '+n1(T&&T.values[group[p.pos]]):'no game')+'</td></tr>'};
  const head='<tr><th></th><th>Player</th><th>Pos · team</th><th>Projected</th><th>Usual range</th><th>Per game</th><th>Last 3</th><th>Snaps, last 3</th><th>Games</th><th class="bg">Opp · tackles/g to position</th></tr>';
  const by=(a,b)=>(a.bye-b.bye)||((b.proj??-1)-(a.proj??-1));
  const mine=d.players.filter(p=>p.owner.status==='mine').sort(by);
  const free=d.players.filter(p=>p.owner.status==='free'&&p.in_pool&&!p.bye&&p.proj!=null&&!sidelined(p)).sort(by).slice(0,10);
  const b=d.backtest&&d.backtest.methods;
  const pulled=Object.values(inj).find(i=>i.pulled)?.pulled.slice(0,10);
  el('#out').innerHTML='<div class="card"><h3>Your IDPs · week '+d.asof+'</h3><table>'+head+mine.map(row).join('')+'</table></div>'+
    '<div class="card"><h3>Best available</h3><table>'+head+free.map(row).join('')+'</table></div>'+
    (b?'<div class="card"><h3>How good is the projection?</h3><table><tr><th>2026, predicting each week from earlier ones</th><th></th><th></th><th>Average miss (points)</th><th>Rank agreement</th></tr>'+
      [['start_score','This projection'],['season_ppg','Season average'],['last3_ppg','Last 3 average']].map(([k,l])=>'<tr><td>'+l+'</td><td></td><td></td><td>'+b[k].mae.toFixed(2)+'</td><td>'+b[k].spearman_pooled.toFixed(3)+'</td></tr>').join('')+'</table></div>':'')+
    '<p class="bg">Stats through week '+d.through_week+'. Scores use this league\'s MFL rules on nflverse counts. In the opponent column, LB includes outside linebackers. Injury report pulled '+(pulled||'unknown')+'; check it again before kickoff.</p>';
}
el('#league').onchange=load; load();
})();
</script>
"""
