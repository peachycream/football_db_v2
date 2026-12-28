import json
import os
import threading
import time
import uuid

from flask import Flask, request, jsonify, render_template_string, send_file, abort

from analyze import analyze_capture, redact_url
from capture import live_capture, parse_har

BASE = os.path.dirname(os.path.abspath(__file__))
CAPS = os.path.join(BASE, "captures")
os.makedirs(CAPS, exist_ok=True)
app = Flask(__name__)
JOBS = {}


def run_job(jid, params):
    job = JOBS[jid]
    log = lambda m: job["log"].append(m)
    try:
        if params["mode"] == "har":
            job["status"] = "analyzing"
            entries, htmls = parse_har(params["har_bytes"])
            source = "HAR: " + params["har_name"]
        else:
            job["status"] = "capturing"
            waiter = None
            if params["manual"] and not params["headless"]:
                def waiter():
                    job["status"] = "waiting"
                    job["event"].wait(timeout=900)
                    job["status"] = "capturing"
            entries, htmls = live_capture(params["url"], params["headless"], params["delay"], params["scroll"], waiter, log)
            source = redact_url(params["url"])
        job["status"] = "analyzing"
        report = analyze_capture(entries, htmls, params["hint"])
        report["source"] = source
        report["generated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        stem = time.strftime("%Y%m%d_%H%M%S") + "_" + jid[:6]
        with open(os.path.join(CAPS, stem + "_raw.json"), "w", encoding="utf8") as f:
            json.dump({"source": source, "responses": entries, "html_docs_count": len(htmls)}, f, indent=1)
        with open(os.path.join(CAPS, stem + "_report.json"), "w", encoding="utf8") as f:
            json.dump(report, f, indent=1)
        job["report"], job["stem"], job["status"] = report, stem, "done"
    except Exception as e:
        job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"


@app.route("/")
def index():
    return render_template_string(PAGE)


@app.route("/start", methods=["POST"])
def start():
    f = request.form
    har = request.files.get("har")
    jid = uuid.uuid4().hex
    params = {"hint": f.get("hint", ""), "headless": f.get("headed") != "on", "manual": f.get("manual") == "on",
              "scroll": f.get("scroll") == "on"}
    try:
        params["delay"] = float(f.get("delay") or 3)
    except ValueError:
        params["delay"] = 3.0
    if har and har.filename:
        params.update(mode="har", har_bytes=har.read(), har_name=har.filename)
    elif f.get("url", "").strip().lower().startswith(("http://", "https://")):
        params.update(mode="live", url=f["url"].strip())
    else:
        return jsonify(error="Enter an http(s) URL or upload a HAR file."), 400
    JOBS[jid] = {"status": "queued", "log": [], "event": threading.Event()}
    threading.Thread(target=run_job, args=(jid, params), daemon=True).start()
    return jsonify(id=jid)


@app.route("/status/<jid>")
def status(jid):
    j = JOBS.get(jid) or abort(404)
    out = {"status": j["status"], "log": j["log"], "error": j.get("error")}
    if j["status"] == "done":
        out["report"], out["stem"] = j["report"], j["stem"]
    return jsonify(out)


@app.route("/continue/<jid>", methods=["POST"])
def cont(jid):
    (JOBS.get(jid) or abort(404))["event"].set()
    return jsonify(ok=True)


@app.route("/download/<stem>/<kind>")
def download(stem, kind):
    if kind not in ("report", "raw") or not stem.replace("_", "").isalnum():
        abort(404)
    p = os.path.join(CAPS, f"{stem}_{kind}.json")
    if not os.path.exists(p):
        abort(404)
    return send_file(p, as_attachment=True)


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>JSON Probe</title>
<style>
body{font:14px system-ui,sans-serif;margin:24px;max-width:1200px;color:#222}
input[type=text],input[type=number]{padding:6px;margin:2px}
.row{margin:8px 0}.warn{background:#fff7e0;border:1px solid #e6c200;padding:8px;border-radius:4px;margin:10px 0}
button{padding:7px 14px;cursor:pointer}table{border-collapse:collapse;width:100%;margin-top:8px}
td,th{border:1px solid #ccc;padding:4px 6px;text-align:left;vertical-align:top;font-size:13px}th{background:#f3f3f3}
.v{font-size:18px;font-weight:bold;padding:10px;border-radius:4px;margin:12px 0}
.v.r{background:#d9f5d9}.v.c{background:#fff0c2}.v.n{background:#fbdcdc}code{background:#f3f3f3;padding:1px 3px}
</style></head><body>
<h2>JSON Probe</h2>
<div class="warn">You are responsible for having permission to analyze any site you load here (check its terms and robots.txt). Standalone helper; not part of the football_db_v2 pipeline.</div>
<form id="f">
<div class="row">URL <input type="text" name="url" size="70" placeholder="https://..."> Rating keyword hint <input type="text" name="hint" placeholder="ovr, grade, score"></div>
<div class="row">Or HAR file <input type="file" name="har" accept=".har,.json"></div>
<div class="row">Extra delay (s) <input type="number" name="delay" value="3" step="0.5" min="0" style="width:70px">
<label><input type="checkbox" name="scroll"> scroll to trigger lazy loads</label>
<label><input type="checkbox" name="headed"> headed (visible browser)</label>
<label><input type="checkbox" name="manual"> pause for manual login (headed only)</label></div>
<button type="submit">Run</button> <button type="button" id="cont" style="display:none">Continue after login</button>
</form>
<div id="status" class="row"></div><div id="out"></div>
<script>
const $=s=>document.querySelector(s);let jid=null,timer=null;
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
$('#f').onsubmit=async e=>{e.preventDefault();$('#out').innerHTML='';$('#status').textContent='starting...';
 const r=await fetch('/start',{method:'POST',body:new FormData($('#f'))});const j=await r.json();
 if(!r.ok){$('#status').textContent=j.error;return}jid=j.id;timer=setInterval(poll,1000)};
$('#cont').onclick=()=>fetch('/continue/'+jid,{method:'POST'});
async function poll(){const j=await (await fetch('/status/'+jid)).json();
 $('#status').textContent='Status: '+j.status+(j.log.length?' ('+j.log[j.log.length-1]+')':'');
 $('#cont').style.display=j.status==='waiting'?'inline':'none';
 if(j.status==='error'){clearInterval(timer);$('#status').textContent='Error: '+j.error}
 if(j.status==='done'){clearInterval(timer);$('#status').textContent='Done';render(j.report,j.stem)}}
function fl(f){return `<code>${esc(f.path)}</code> [${f.min}..${f.max}] ${f.ranges.join('/')}${f.matched?' match:'+esc(f.matched):''} e.g. ${f.samples.map(esc).join(', ')}`}
function render(r,stem){const c=r.verdict.startsWith('rating')?'r':r.verdict.startsWith('comp')?'c':'n';
 let h=`<div class="v ${c}">${esc(r.verdict)}</div><p>${esc(r.note)}</p>
 <p>Source: ${esc(r.source)} &middot; JSON responses: ${r.summary.json_responses} &middot; embedded candidates: ${r.summary.embedded_candidates}
 &middot; <a href="/download/${stem}/report">download report</a> &middot; <a href="/download/${stem}/raw">download raw capture</a></p>`;
 if(r.detail.length){h+='<h3>Evidence</h3><table><tr><th>Endpoint</th><th>Kind</th><th>Player list</th><th>Fields (key path, range, samples)</th></tr>';
  for(const d of r.detail)h+=`<tr><td>${esc(d.endpoint)}</td><td>${d.kind}</td><td>${d.has_player_list?'yes':'no'}</td><td>${d.fields.map(fl).join('<br>')}</td></tr>`;h+='</table>'}
 h+='<h3>All JSON sources</h3><table><tr><th>Method</th><th>Status</th><th>URL / source</th><th>Numeric paths</th><th>Rating-like</th><th>Player lists (display names only)</th></tr>';
 for(const s of r.sources)h+=`<tr><td>${esc(s.method)}</td><td>${esc(s.status)}</td><td>${esc(s.url)}</td><td>${s.n_numeric_paths}</td><td>${s.rating_fields.length}</td><td>${s.player_lists.map(p=>esc(p.path)+' ('+p.count+') '+p.display_names.map(esc).join(', ')).join('<br>')}</td></tr>`;
 $('#out').innerHTML=h+'</table>'}
</script></body></html>"""

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5057, debug=False, threaded=True)
