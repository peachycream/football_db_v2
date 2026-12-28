"""Analysis + redaction for captured JSON bodies. No player matching: names are display-only."""
import json
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

BUILTIN_HINTS = ["rating", "ovr", "overall", "grade", "score", "rank", "tier", "value", "projection"]
NAME_KEYS = {"name", "fullname", "full_name", "displayname", "display_name", "playername", "player_name",
             "firstname", "first_name", "lastname", "last_name", "player"}
ID_KEYS = {"id", "playerid", "player_id", "gsis_id", "gsisid", "pid", "uid", "key", "slug", "mfl_id"}
SENSITIVE = re.compile(r"(authorization|cookie|token|secret|password|passwd|api[-_]?key|apikey|session|csrf|xsrf|bearer|signature|auth)", re.I)
RANGES = [("0-1", 0, 1), ("0-10", 0, 10), ("0-100", 0, 100)]
MAX_SAMPLES = 5
EMBED_PATTERNS = [
    ("__NEXT_DATA__", re.compile(r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.S)),
    ("__NUXT_DATA__", re.compile(r'<script[^>]*id=["\']__NUXT_DATA__["\'][^>]*>(.*?)</script>', re.S)),
    ("application/ld+json", re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S)),
    ("application/json script", re.compile(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', re.S)),
]
ASSIGN_RE = re.compile(r'window\.(__[A-Za-z0-9_]+__|[A-Za-z_]*(?:STATE|DATA|Data|State)[A-Za-z_]*)\s*=\s*')


# ---------- redaction ----------
def redact_headers(h):
    return {k: ("[REDACTED]" if SENSITIVE.search(k) else v) for k, v in (h or {}).items()}


def redact_url(url):
    try:
        p = urlsplit(url)
        q = [(k, "[REDACTED]" if SENSITIVE.search(k) else v) for k, v in parse_qsl(p.query, keep_blank_values=True)]
        return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q, safe="[]"), p.fragment))
    except Exception:
        return url


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def redact_body(obj):
    if isinstance(obj, str):
        return EMAIL_RE.sub("[EMAIL]", obj)
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if SENSITIVE.search(str(k)) and not isinstance(v, (dict, list)) else redact_body(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_body(v) for v in obj]
    return obj


# ---------- helpers ----------
def tokens(key):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key))
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


def name_match(key, hint_list):
    """Return the matched hint or None. Token match, or substring match for hints >=3 chars."""
    k = str(key).lower()
    toks = tokens(key)
    for h in hint_list:
        hl = h.lower()
        if hl in toks or (len(hl) >= 3 and hl in k):
            return h
    return None


def range_tags(v):
    return [n for n, lo, hi in RANGES if lo <= v <= hi]


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def walk(obj, path="$"):
    """Yield (generalized_path, key, value) for numeric leaves; arrays collapse to []."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if is_num(v):
                yield p, k, v
            else:
                yield from walk(v, p)
    elif isinstance(obj, list):
        for v in obj[:200]:
            yield from walk(v, path + "[]")


def player_lists(obj, path="$"):
    """Arrays of >=3 dicts with repeated keys incl. a name-like and an id-like key."""
    out = []
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if len(dicts) >= 3 and len(dicts) >= 0.8 * len(obj):
            keys = {}
            for d in dicts[:200]:
                for k in d:
                    keys[k] = keys.get(k, 0) + 1
            common = {k for k, c in keys.items() if c >= 0.6 * min(len(dicts), 200)}
            low = {k.lower(): k for k in common}
            nk = [low[k] for k in low if k in NAME_KEYS]
            ik = [low[k] for k in low if k in ID_KEYS or k.endswith("_id") or k.endswith("id")]
            if nk and ik:
                out.append({"path": path + "[]", "count": len(dicts), "name_key": nk[0], "id_key": ik[0],
                            "keys": sorted(common)[:40],
                            "display_names": [str(d.get(nk[0])) for d in dicts[:3]]})
        for v in obj[:50]:
            out += player_lists(v, path + "[]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out += player_lists(v, f"{path}.{k}")
    return out


# ---------- per-body analysis ----------
def analyze_body(obj, hint):
    hints = [h.strip() for h in re.split(r"[,\s]+", hint or "") if h.strip()]
    all_hints = hints + [b for b in BUILTIN_HINTS if b not in [h.lower() for h in hints]]
    fields = {}
    for p, k, v in walk(obj):
        f = fields.setdefault(p, {"path": p, "key": k, "n": 0, "min": v, "max": v, "samples": [], "int_only": True})
        f["n"] += 1
        f["min"], f["max"] = min(f["min"], v), max(f["max"], v)
        if isinstance(v, float) and not float(v).is_integer():
            f["int_only"] = False
        if len(f["samples"]) < MAX_SAMPLES and v not in f["samples"]:
            f["samples"].append(v)
    rating_fields, numeric_fields = [], []
    for f in fields.values():
        f["ranges"] = [r for r in (range_tags(f["min"]) if f["min"] == f["max"] else
                                   [n for n, lo, hi in RANGES if lo <= f["min"] and f["max"] <= hi])]
        m = name_match(f["key"], all_hints)
        user = bool(m and m.lower() in [h.lower() for h in hints])
        f["matched"] = m
        f["user_hint"] = user
        numeric_fields.append(f)
        if m and f["ranges"] or (user and f["n"] >= 1):
            rating_fields.append(f)
    lists = player_lists(obj)
    return {"numeric_fields": numeric_fields, "rating_fields": rating_fields, "player_lists": lists}


def parse_json_text(text):
    try:
        return json.loads(text)
    except Exception:
        return None


def find_embedded(html):
    """Return list of {source, data} for JSON embedded in HTML."""
    found = []
    for label, rx in EMBED_PATTERNS:
        for m in rx.finditer(html or ""):
            d = parse_json_text(m.group(1).strip())
            if d is not None:
                found.append({"source": label, "data": d})
    dec = json.JSONDecoder()
    for m in ASSIGN_RE.finditer(html or ""):
        try:
            d, _ = dec.raw_decode(html[m.end():])
            if isinstance(d, (dict, list)):
                found.append({"source": "window." + m.group(1), "data": d})
        except Exception:
            pass
    return found


# ---------- page-level ----------
def analyze_capture(entries, html_docs, hint):
    """entries: list of dict(url, method, status, content_type, body(obj), resource_type).
    html_docs: list of html strings. Returns report dict."""
    results = []
    sources = []
    for e in entries:
        sources.append({"kind": "network", "url": e["url"], "method": e.get("method"), "status": e.get("status"),
                        "content_type": e.get("content_type"), "resource_type": e.get("resource_type"),
                        "data": e["body"]})
    seen = set()
    for html in html_docs:
        for emb in find_embedded(html):
            h = hash(json.dumps(emb["data"], sort_keys=True, default=str))
            if h in seen:
                continue
            seen.add(h)
            sources.append({"kind": "embedded", "url": emb["source"], "method": "-", "status": "-",
                            "content_type": "embedded in HTML", "resource_type": "html", "data": emb["data"]})
    for s in sources:
        a = analyze_body(s["data"], hint)
        results.append({
            "kind": s["kind"], "url": redact_url(s["url"]) if s["kind"] == "network" else s["url"],
            "method": s["method"], "status": s["status"], "content_type": s["content_type"],
            "n_numeric_paths": len(a["numeric_fields"]),
            "rating_fields": [{k: f[k] for k in ("path", "matched", "user_hint", "ranges", "min", "max", "samples", "n")}
                              for f in a["rating_fields"]],
            "numeric_fields": [{k: f[k] for k in ("path", "ranges", "min", "max", "samples", "n")}
                               for f in a["numeric_fields"][:300]],
            "player_lists": a["player_lists"],
        })
    # verdict
    rated = [r for r in results if r["rating_fields"]]
    if rated:
        # prefer sources with player lists and user hints
        rated.sort(key=lambda r: (-any(f["user_hint"] for f in r["rating_fields"]), -len(r["player_lists"]), -len(r["rating_fields"])))
        verdict = "rating present in JSON"
        detail = [{"endpoint": r["url"], "kind": r["kind"], "has_player_list": bool(r["player_lists"]),
                   "fields": r["rating_fields"][:10]} for r in rated[:10]]
        note = "Key path(s) and sample values below. Name matches are heuristic; confirm the field really is the rating."
    else:
        comp = [r for r in results if r["n_numeric_paths"] > 0 and r["player_lists"]]
        weak = [r for r in results if r["n_numeric_paths"] >= 3]
        use = comp or weak
        if use:
            verdict = "components only"
            detail = [{"endpoint": r["url"], "kind": r["kind"], "has_player_list": bool(r["player_lists"]),
                       "fields": r["numeric_fields"][:12]} for r in use[:10]]
            note = ("Numeric stat fields are present but no field name matches a rating. The rating is likely computed "
                    "client-side (check the JS bundle) or server-side from these. Try a different hint keyword.")
        else:
            verdict = "not found in JSON"
            detail = []
            note = ("No JSON with usable numeric fields. Check the JS bundle (Sources tab), or the page may be "
                    "server-rendered HTML. Also try 'Scroll', a longer extra delay, or log in via headed mode.")
    return {"verdict": verdict, "note": note, "detail": detail, "sources": results,
            "summary": {"json_responses": len(entries), "embedded_candidates": sum(1 for s in sources if s["kind"] == "embedded"),
                        "hint": hint or ""}}
