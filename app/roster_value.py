"""/roster-value/ : year-end keep-or-cut table (PHASE19_SPEC.md). Reads mart_roster_value* / mart_player_week / mart_roster_ownership only.

One league-season at a time (my franchise). The stored counts are cached per (league, season, database file time); the verdict
thresholds arrive as query parameters, so the one implementation of the verdict is `fdb.roster_value.verdict` (the page only draws).
"""
import json
import sqlite3
import threading

from flask import Blueprint, Response, abort, request

from fdb import config, roster_value

from .shell import page_shell

bp = Blueprint("roster_value", __name__)
PATH = "/roster-value/"
_cache, _lock = {}, threading.Lock()


def _db():
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _mtime():
    try:
        return config.DB_PATH.stat().st_mtime
    except OSError:
        return 0


def settings_from(args) -> dict:
    """Query string -> verdict settings, each clamped to a sane range (a bad value falls back to the default)."""
    d = roster_value.DEFAULTS

    def num(key, lo, hi, cast=float):
        try:
            v = cast(args.get(key, d[key]))
        except (TypeError, ValueError):
            return d[key]
        return min(hi, max(lo, v))
    st = {"core": num("core", 0, 1), "situational": num("situational", 0, 1), "min_weeks": num("min_weeks", 1, 20, int),
          "hold_age": num("hold_age", 18, 40), "hold_years": num("hold_years", 0, 10, int),
          "basis": args.get("basis") if args.get("basis") in ("active", "impact") else d["basis"]}
    st["by_league"] = {}
    try:                                         # per-league cutoffs: {"<league_id>": {"core": x, "situational": y}}, clamped like the globals
        raw = json.loads(args.get("cutoffs") or "{}")
        for lid, c in (raw.items() if isinstance(raw, dict) else []):
            if isinstance(c, dict):
                core = min(1.0, max(0.0, float(c.get("core", st["core"]))))
                sit = min(core, min(1.0, max(0.0, float(c.get("situational", st["situational"])))))
                st["by_league"][str(lid)] = {"core": core, "situational": sit}
    except (TypeError, ValueError):
        st["by_league"] = {}
    if st["situational"] > st["core"]:
        st["situational"] = st["core"]
    return st


def base(league, season):
    key = (league, season, _mtime())
    with _lock:
        if key in _cache:
            return _cache[key]
    conn = _db()
    try:
        data = roster_value.payload(conn, league, season)
    finally:
        conn.close()
    with _lock:
        for k in [k for k in _cache if k[:2] == (league, season)]:
            del _cache[k]
        _cache[key] = data
    return data


@bp.route("/api/roster-value/data")
def api_data():
    league = request.args.get("league", "")
    season = request.args.get("season", type=int)
    try:
        data = base(league, season)
    except Exception as e:                      # migration 063 not applied must say so, not 500 blank
        return Response(json.dumps({"error": f"{type(e).__name__}: {e}"}), status=500, mimetype="application/json")
    if "error" in data:
        return Response(json.dumps(data), status=404, mimetype="application/json")
    return Response(json.dumps(roster_value.apply_settings(data, settings_from(request.args))), mimetype="application/json")


@bp.route(PATH)
def page():
    conn = _db()
    try:
        options = roster_value.seasons_and_leagues(conn)
    except sqlite3.Error:
        options = []
    finally:
        conn.close()
    boot = json.dumps({"options": options, "defaults": roster_value.DEFAULTS})
    return page_shell("Roster Value", PAGE.replace("__BOOT__", boot), active=PATH)


PAGE = r"""
<style>
.rv h1{font-size:1.25rem;font-weight:800;letter-spacing:.5px}
.rv .sub{color:var(--tx-mut);font-size:.82rem;margin:.25rem 0 1rem;max-width:980px;line-height:1.45}
.rv .bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:12px}
.rv select,.rv input{background:var(--surf-3);color:var(--tx);border:1px solid var(--edge);border-radius:8px;padding:7px 10px;font:inherit;font-size:.85rem}
.rv input[type=number]{width:74px}
.rv label{font-size:.74rem;color:var(--tx-mut);display:flex;flex-direction:column;gap:3px}
.rv .chip{background:var(--surf-3);color:var(--tx-mut);border:1px solid var(--edge);border-radius:999px;padding:5px 12px;font-size:.78rem;cursor:pointer;user-select:none}
.rv .chip.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:700}
.rv .card{background:var(--surf-1);border:1px solid var(--edge);border-radius:12px;padding:14px 16px;margin-bottom:14px}
.rv .set{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-end}
.rv .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:14px}
.rv .kpi{background:var(--surf-1);border:1px solid var(--edge);border-radius:12px;padding:10px 14px}
.rv .kpi b{display:block;font-size:1.3rem;margin-top:2px}
.rv .kpi span{color:var(--tx-mut);font-size:.7rem;text-transform:uppercase;letter-spacing:.7px}
.rv table{width:100%;border-collapse:collapse;font-size:.82rem}
.rv th{background:var(--surf-2);text-align:left;padding:8px;font-size:.66rem;text-transform:uppercase;letter-spacing:.6px;color:var(--tx-mut);cursor:pointer;white-space:nowrap;position:sticky;top:0}
.rv th.on{color:var(--accent)}
.rv td{padding:7px 8px;border-bottom:1px solid var(--edge-soft);white-space:nowrap;vertical-align:middle}
.rv td.n,.rv th.n{text-align:right}
.rv tr.pl{cursor:pointer}.rv tr.pl:hover td{background:var(--surf-2)}
.rv .nm{font-weight:700}.rv .meta{color:var(--tx-dim);font-size:.72rem;margin-left:6px}
.rv .pos{display:inline-block;min-width:30px;text-align:center;border-radius:6px;padding:1px 6px;font-size:.7rem;font-weight:800;color:#0a0e1a}
.rv .v{font-size:.7rem;font-weight:800;border-radius:6px;padding:2px 8px}
.rv .v.Core{background:rgb(var(--good-rgb)/.16);color:var(--good)}
.rv .v.Situational{background:rgb(var(--info-rgb)/.16);color:var(--info)}
.rv .v.Clogger{background:rgb(var(--bad-rgb)/.16);color:var(--bad)}
.rv .v.Hold{background:rgb(var(--mid-rgb)/.18);color:var(--mid)}
.rv .v.Short{background:var(--surf-3);color:var(--tx-dim)}
.rv .up{color:var(--good);font-weight:800}.rv .down{color:var(--bad);font-weight:800}.rv .flat{color:var(--tx-dim)}
.rv .gone{color:var(--tx-dim);font-size:.7rem}
.rv .bar2{display:inline-block;height:8px;border-radius:4px;background:var(--surf-3);width:70px;vertical-align:middle;margin-right:6px;overflow:hidden}
.rv .bar2 i{display:block;height:100%;background:var(--accent)}
.rv .det td{background:var(--surf-2);padding:14px 18px;white-space:normal}
.rv .strip{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 10px}
.rv .wk{border-radius:8px;padding:5px 7px;min-width:62px;text-align:center;font-size:.72rem;border:1px solid var(--edge);background:var(--surf-3);color:var(--tx-dim)}
.rv .wk b{display:block;font-size:.82rem;color:var(--tx)}
.rv .wk.imp{background:rgb(var(--good-rgb)/.16);border-color:var(--good)}
.rv .wk.stNo{background:rgb(var(--mid-rgb)/.14);border-color:var(--mid)}
.rv .wk.miss{background:rgb(var(--bad-rgb)/.16);border-color:var(--bad)}
.rv .leg{display:flex;gap:14px;flex-wrap:wrap;font-size:.74rem;color:var(--tx-mut);margin:4px 0 10px}
.rv .leg i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.rv .alert{background:rgb(var(--bad-rgb)/.12);border:1px solid var(--bad);border-radius:10px;padding:12px 14px}
.rv .note{color:var(--tx-mut);font-size:.76rem;line-height:1.5;margin-top:10px}
</style>
<div class="rv" id="rv">
  <h1>ROSTER VALUE</h1>
  <div class="sub">Who made my best lineup better, and who only held a roster spot. <b>Lineup impact</b> = the best lineup the league's slot rules
    allow with a player, minus the best lineup without him, week by week (regular season, the weeks MFL reported a game for my team).
    It is hindsight: a player who is only useful in one lucky week shows impact that week.</div>
  <div class="bar" id="top"></div>
  <div class="card"><div class="set" id="set"></div></div>
  <div class="kpis" id="kpis"></div>
  <div class="bar" id="filters"></div>
  <div class="card" style="padding:0;overflow-x:auto"><table><thead id="head"></thead><tbody id="body"></tbody></table></div>
  <div class="note" id="note"></div>
</div>
<script>
(function(){
const BOOT=__BOOT__;
const POSC={QB:'var(--qb)',RB:'var(--rb)',WR:'var(--wr)',TE:'var(--te)',DT:'var(--dt)',DE:'var(--dl)',LB:'var(--lb)',CB:'var(--db)',S:'var(--s)'};
const COLS=[['mfl_name','Player',0],['position','Pos',0],['slot_now','Now',0],['weeks_rostered','Wks',1],['weeks_started','Started',1],
  ['weeks_in_best','In best',1],['weeks_lineup_impact','Impact wks',1],['sum_lineup_impact_pts','Impact pts',1],['sum_pts_started','Pts started',1],
  ['sum_pts_benched','Pts benched',1],['rate','Rate',1],['snap_l4','Snap L4 vs season',1],['tgt_season','Tgt share',1],['verdict','Verdict',0]];
const ORDER={Core:0,Situational:1,Hold:2,Clogger:3,'Short stint':4};
let D=null,S={league:null,season:null,sort:'rate',dir:-1,pos:'ALL',v:'ALL',nowOnly:true,q:'',open:null,st:Object.assign({},BOOT.defaults)};
const $=s=>document.querySelector(s);
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const f1=v=>v==null?'–':Number(v).toFixed(1);
const pc=v=>v==null?'–':(v*100).toFixed(0)+'%';
function chip(label,on,fn){const e=document.createElement('span');e.className='chip'+(on?' on':'');e.textContent=label;e.onclick=fn;return e}
const LS='rv_cutoffs_v1';
function cut(){try{return JSON.parse(localStorage.getItem(LS)||'{}')||{}}catch(e){return {}}}
function myCut(){const c=cut()[S.league]||{};return {core:c.core!=null?c.core:BOOT.defaults.core,situational:c.situational!=null?c.situational:BOOT.defaults.situational}}
function setCut(k,v){const m=cut();const c=Object.assign(myCut(),m[S.league]||{});c[k]=v;m[S.league]=c;try{localStorage.setItem(LS,JSON.stringify(m))}catch(e){}}
function qs(){const s=S.st;return 'league='+S.league+'&season='+S.season+'&min_weeks='+s.min_weeks+
  '&hold_age='+s.hold_age+'&hold_years='+s.hold_years+'&basis='+s.basis+'&cutoffs='+encodeURIComponent(JSON.stringify(cut()))}
let timer=null;
function load(){
  $('#body').innerHTML='<tr><td colspan="14" style="padding:30px;text-align:center;color:var(--tx-mut)">Loading…</td></tr>';
  fetch('/api/roster-value/data?'+qs()).then(r=>r.json()).then(d=>{
    if(d.error){$('#body').innerHTML='<tr><td colspan="14"><div class="alert">'+esc(d.error)+(d.error.includes('no such')?' - apply schema/063 (fdb migrate), then run the roster_value.build step.':'')+'</div></td></tr>';return}
    D=d;const sc=$('#starters');if(sc){const k=d.starters;sc.textContent=k?('This league starts '+k.count+' ('+k.offense+' offense, '+k.idp+' IDP). Cutoffs are saved per league in this browser.'):'Starter count unavailable. Cutoffs are saved per league in this browser.'}
    draw();
  }).catch(e=>{$('#body').innerHTML='<tr><td colspan="14"><div class="alert">'+esc(e)+'</div></td></tr>'});
}
function later(){clearTimeout(timer);timer=setTimeout(load,350)}
function top(){
  const t=$('#top');t.innerHTML='';
  const ls=document.createElement('select');
  const leagues=[...new Map(BOOT.options.map(o=>[o.league_id,o.name])).entries()];
  leagues.forEach(([id,n])=>{const o=document.createElement('option');o.value=id;o.textContent=n+' ('+id+')';if(id==S.league)o.selected=true;ls.appendChild(o)});
  const ss=document.createElement('select');
  const fill=()=>{ss.innerHTML='';BOOT.options.filter(o=>o.league_id==S.league).forEach(o=>{const e=document.createElement('option');e.value=o.season;
    e.textContent=o.season+' (through wk '+o.last_week+', '+o.weeks+' games)';if(o.season==S.season)e.selected=true;ss.appendChild(e)})};
  fill();
  ls.onchange=()=>{S.league=ls.value;S.season=BOOT.options.find(o=>o.league_id==S.league).season;S.open=null;fill();settings();load()};
  ss.onchange=()=>{S.season=+ss.value;S.open=null;load()};
  t.appendChild(ls);t.appendChild(ss);
}
function settings(){
  const e=$('#set');e.innerHTML='';
  const num=(k,label,step,mult)=>{const l=document.createElement('label');l.textContent=label;const i=document.createElement('input');i.type='number';i.step=step;
    const per=k=='core'||k=='situational';
    i.value=per?Math.round(myCut()[k]*100):S.st[k];
    i.onchange=()=>{if(per)setCut(k,(+i.value)/100);else S.st[k]=+i.value;later()};l.appendChild(i);e.appendChild(l)};
  num('core','Core at or above (%)',5,1);num('situational','Situational at or above (%)',5,1);
  const sc=document.createElement('div');sc.id='starters';sc.className='note';sc.style.margin='0 0 6px';sc.textContent='This league: cutoffs saved per league in this browser';e.appendChild(sc);
  num('min_weeks','Fewer weeks than this = short stint',1,0);
  num('hold_age','Hold: age at most',1,0);num('hold_years','Hold: drafted within (years)',1,0);
  const l=document.createElement('label');l.textContent='Rate counts';const s=document.createElement('select');
  [['active','weeks started or lineup impact'],['impact','weeks with lineup impact only']].forEach(([v,t])=>{const o=document.createElement('option');o.value=v;o.textContent=t;if(S.st.basis==v)o.selected=true;s.appendChild(o)});
  s.onchange=()=>{S.st.basis=s.value;load()};l.appendChild(s);e.appendChild(l);
  const r=document.createElement('button');r.textContent='Reset';r.className='chip';r.onclick=()=>{S.st=Object.assign({},BOOT.defaults);const m=cut();delete m[S.league];try{localStorage.setItem(LS,JSON.stringify(m))}catch(x){}settings();load()};e.appendChild(r);
}
function visible(){
  return D.players.filter(p=>(S.pos=='ALL'||p.position==S.pos)&&(S.v=='ALL'||(S.v=='Cut list'?p.verdict=='Clogger':p.verdict==S.v))
    &&(!S.nowOnly||!D.has_roster_now||p.slot_now)&&(!S.q||(p.mfl_name||'').toLowerCase().includes(S.q.toLowerCase())));
}
function key(p){const k=S.sort;if(k=='verdict')return ORDER[p.verdict];if(k=='snap_l4')return (p.snap_l4==null||p.snap_season==null)?null:p.snap_l4-p.snap_season;const v=p[k];return v==null?null:(typeof v=='string'?v.toLowerCase():v)}
function draw(){
  const t=D.totals;const tl={};D.players.filter(p=>!S.nowOnly||!D.has_roster_now||p.slot_now).forEach(p=>{tl[p.verdict]=(tl[p.verdict]||0)+1});
  $('#kpis').innerHTML=[['My points started',f1(t.actual)],['Best possible lineups',f1(t.best)],['Left on the bench',f1(t.best-t.actual)],
    ['Core',tl.Core||0],['Situational',tl.Situational||0],['Clogger (cut list)',tl.Clogger||0],['Hold',tl.Hold||0]]
    .map(([a,b])=>'<div class="kpi"><span>'+a+'</span><b>'+b+'</b></div>').join('');
  const f=$('#filters');f.innerHTML='';
  ['ALL','QB','RB','WR','TE','DT','DE','LB','CB','S'].forEach(p=>f.appendChild(chip(p,S.pos==p,()=>{S.pos=p;draw()})));
  const sep=document.createElement('span');sep.style.width='14px';f.appendChild(sep);
  ['ALL','Core','Situational','Clogger','Hold','Short stint','Cut list'].forEach(v=>f.appendChild(chip(v,S.v==v,()=>{S.v=v;draw()})));
  if(D.has_roster_now){f.appendChild(chip('Current roster only',S.nowOnly,()=>{S.nowOnly=!S.nowOnly;draw()}))}
  const q=document.createElement('input');q.type='text';q.placeholder='Search player';q.value=S.q;q.oninput=()=>{S.q=q.value;rows()};f.appendChild(q);
  $('#head').innerHTML='<tr>'+COLS.map(([k,l,n])=>'<th data-k="'+k+'" class="'+(n?'n ':'')+(S.sort==k?'on':'')+'">'+l+(S.sort==k?(S.dir<0?' ▼':' ▲'):'')+'</th>').join('')+'</tr>';
  document.querySelectorAll('#head th').forEach(h=>h.onclick=()=>{const k=h.dataset.k;if(S.sort==k)S.dir*=-1;else{S.sort=k;S.dir=(k=='mfl_name'||k=='position'||k=='verdict')?1:-1}draw()});
  $('#note').innerHTML='Rate = '+(D.settings.basis=='active'?'weeks started or with lineup impact':'weeks with lineup impact')+' / weeks rostered. Verdict bands: Core ≥ '+pc(D.settings.core)+
    ', Situational ≥ '+pc(D.settings.situational)+', below that Clogger, or Hold when he is young or recently drafted (age ≤ '+D.settings.hold_age+' or drafted within '+D.settings.hold_years+
    ' seasons). "Now" is the live roster slot' + (D.has_roster_now?'.':' (not available for this season).')+
    ' Snap and target shares are team-snap weighted over the same weeks; Snap L4 compares the last four weeks with the season.';
  rows();
}
function trend(p){
  if(p.snap_season==null)return '–';
  const d=p.snap_l4==null?null:p.snap_l4-p.snap_season;
  const a=d==null?'':(d>0.05?'<span class="up">▲</span>':d<-0.05?'<span class="down">▼</span>':'<span class="flat">■</span>');
  return pc(p.snap_l4)+' vs '+pc(p.snap_season)+' '+a;
}
function rows(){
  const list=visible().sort((a,b)=>{const x=key(a),y=key(b);if(x==null&&y==null)return 0;if(x==null)return 1;if(y==null)return -1;return (x<y?-1:x>y?1:0)*S.dir});
  const tb=$('#body');tb.innerHTML='';
  if(!list.length){tb.innerHTML='<tr><td colspan="14" style="padding:24px;text-align:center;color:var(--tx-mut)">No players match.</td></tr>';return}
  list.forEach(p=>{
    const tr=document.createElement('tr');tr.className='pl';
    const now=D.has_roster_now?(p.slot_now?(p.slot_now=='roster'?'Roster':p.slot_now.toUpperCase()):'<span class="gone">dropped</span>'):'–';
    tr.innerHTML='<td><span class="nm">'+esc(p.mfl_name||p.mfl_id)+'</span><span class="meta">'+esc(p.mfl_team||'')+(p.age?' · '+p.age.toFixed(1):'')+'</span></td>'+
      '<td><span class="pos" style="background:'+(POSC[p.position]||'var(--surf-3)')+'">'+esc(p.position)+'</span></td><td>'+now+'</td>'+
      '<td class="n">'+p.weeks_rostered+'</td><td class="n">'+p.weeks_started+'</td><td class="n">'+p.weeks_in_best+'</td><td class="n">'+p.weeks_lineup_impact+'</td>'+
      '<td class="n">'+f1(p.sum_lineup_impact_pts)+'</td><td class="n">'+f1(p.sum_pts_started)+'</td><td class="n">'+f1(p.sum_pts_benched)+'</td>'+
      '<td class="n"><span class="bar2"><i style="width:'+Math.round(p.rate*100)+'%"></i></span>'+pc(p.rate)+'</td><td class="n">'+trend(p)+'</td>'+
      '<td class="n">'+(p.tgt_season==null?'–':pc(p.tgt_l4)+' vs '+pc(p.tgt_season))+'</td>'+
      '<td><span class="v '+p.verdict.split(' ')[0]+'">'+p.verdict+'</span></td>';
    tr.onclick=()=>{S.open=S.open==p.mfl_id?null:p.mfl_id;rows()};
    tb.appendChild(tr);
    if(S.open==p.mfl_id){const d=document.createElement('tr');d.className='det';const td=document.createElement('td');td.colSpan=14;td.innerHTML=detail(p);d.appendChild(td);tb.appendChild(d)}
  });
}
function detail(p){
  const cells=p.weeks.map(w=>{
    const cls=w.impact>0?(w.status=='starter'?'imp':'miss'):(w.status=='starter'?'stNo':'');
    return '<div class="wk '+cls+'">Wk '+w.week+'<b>'+f1(w.score)+'</b>'+(w.status=='starter'?'started':'bench')+(w.impact>0?'<br>+'+f1(w.impact):(w.in_best?'<br>in best':''))+'</div>'}).join('');
  const ben=p.weeks_benched_in_best;
  return '<div class="leg"><span><i style="background:rgb(var(--good-rgb)/.5)"></i>started and needed</span><span><i style="background:rgb(var(--mid-rgb)/.5)"></i>started, best lineup did not need him</span>'+
    '<span><i style="background:rgb(var(--bad-rgb)/.5)"></i>benched but in the best lineup</span><span><i style="background:var(--surf-3)"></i>benched, not needed</span></div>'+
    '<div class="strip">'+cells+'</div>'+
    '<div>'+esc(p.mfl_name)+': started '+p.weeks_started+' of '+p.weeks_rostered+' weeks; in the best lineup '+p.weeks_in_best+'; benched while in the best lineup '+ben+'; '+
    'lineup impact '+f1(p.sum_lineup_impact_pts)+' pts over '+p.weeks_lineup_impact+' weeks.'+
    (p.snap_season!=null?' Snap share '+pc(p.snap_season)+' on the season, '+pc(p.snap_l4)+' over the last four.':'')+
    (p.draft_year?' Drafted '+p.draft_year+(p.draft_round?' (round '+p.draft_round+')':'')+'.':'')+'</div>';
}
if(!BOOT.options.length){$('#body').innerHTML='<tr><td colspan="14"><div class="alert">No roster value rows yet - apply schema/063 and run the roster_value.build step.</div></td></tr>'}
else{S.league=BOOT.options[0].league_id;S.season=BOOT.options[0].season;top();settings();load()}
})();
</script>
"""
