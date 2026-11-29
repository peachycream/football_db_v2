"""Phase 18e: storyboard + render of the championship recap video (PHASE18_SPEC.md). Reads the DB through recap_wp (read-only);
writes only under output/recap/<league>_<season>_w<week>/.

  python -m fdb recap --league 30590 --season 2026 --week 11 --a 0013 --b 0014 [--preview] [--minutes 6] [--min-callout-pts 2.0]

Look follows C:\\Users\\k-ble\\Desktop\\NFL_Elite_Video\\make_*.py: 1920x1080, 30 fps, Segoe UI / Bahnschrift, flat dark panels, gold accent;
team colours from config/franchise_colors.toml (the second team uses `alt` when the two primaries are too close); logos from
NFL_Elite_Video\\logos where one exists (else a colour chip with the abbreviation). 5% safe margins for CapCut overlays.
Time: play windows are linear in compressed time; gaps collapse to a 1.5 s labelled transition; each window break is a stacked-build
cutaway. Pacing: a callout holds >= 3.0 s (4.5 s when WP swings >= 10 points); plays under --min-callout-pts fold into the line, and
small plays by one player within 90 s of game clock merge. The final card shows MFL's official scores.
"""
import bisect
import csv
import math
import re
import shutil
import subprocess
import tomllib
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config, recap_wp

W, H, FPS = 1920, 1080, 30
MX, MY = int(W * 0.05), int(H * 0.05)            # 5% safe margins
VIDEO_DIR = Path(r"C:\Users\k-ble\Desktop\NFL_Elite_Video")
FB, FR, FH = r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\bahnschrift.ttf"
BG, PANEL, LINE = (4, 4, 6), (16, 17, 22), (60, 62, 72)
WHITE, GREY, GOLD, RED = (255, 255, 255), (190, 194, 204), (255, 196, 70), (232, 62, 62)
INTRO, TRANS, CUT, FINAL = 4.0, 1.5, 6.0, 6.0
HOLD, HOLD_EMPH, EMPH_PP, MERGE_GSR, MAX_CARDS = 3.0, 4.5, 10.0, 90.0, 5
CHART = (MX, 215, 1340, H - MY - 40)             # x0, y0, x1, y1
FEED_X, CARD_W, CARD_H, CARD_GAP = 1384, W - MX - 1384, 110, 12


@lru_cache(maxsize=64)
def font(path, size):
    return ImageFont.truetype(path, int(size))


def fit(draw, text, path, size, maxw):
    while size > 12 and draw.textlength(text, font=font(path, size)) > maxw:
        size -= 2
    return font(path, size)


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def ease(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def person(name):
    """'Last, First' as MFL writes it -> 'First Last' (display only)."""
    if name and ", " in name:
        last, first = name.split(", ", 1)
        return f"{first} {last}"
    return name or "?"


def surname(name):
    return (name.split(", ", 1)[0] if name and ", " in name else (name or "?")).replace(" Jr.", "").replace(" Sr.", "")


# ------------------------------------------------------------------------------------------------ labels
def yds(ev, code):
    u = ev.get(code)
    return f"{int(round(abs(u)))}" if u is not None else "?"


def play_label(ev):
    """MFL events of one player on one play -> the broadcast phrase (display only)."""
    e = set(ev)
    if "#P" in e: return f"{yds(ev, 'PY')}-yd TD pass"
    if "#R" in e: return f"{yds(ev, 'RY')}-yd rush TD"
    if "#C" in e: return f"{yds(ev, 'CY')}-yd TD catch"
    for code, text in (("#IR", "interception return TD"), ("#DR", "fumble return TD"), ("#KT", "kick return TD"), ("#UT", "punt return TD"),
                       ("#MF", "missed-FG return TD"), ("#BF", "blocked-FG return TD"), ("#BP", "blocked-punt return TD"), ("#FR", "fumble return TD"),
                       ("SF", "safety"), ("P2", "2-pt conversion"), ("R2", "2-pt conversion"), ("C2", "2-pt conversion")):
        if code in e: return text
    if "IC" in e: return "interception"
    if "#IT" in e: return "pick-six thrown"
    if "IN" in e: return "interception thrown"
    if "FLO" in e or "FLS" in e: return "fumble lost"
    if "SK" in e: return "half sack" if ev.get("SK", 1) < 1 else "sack"
    if "FF" in e: return "forced fumble"
    if "FC" in e: return "fumble recovery"
    if e & {"BLF", "BLP", "BLE"}: return "blocked kick"
    if "KY" in e: return f"{yds(ev, 'KY')}-yd kick return"
    if "UY" in e: return f"{yds(ev, 'UY')}-yd punt return"
    if "PY" in e: return f"{yds(ev, 'PY')}-yd pass"
    if "CY" in e: return f"{yds(ev, 'CY')}-yd catch"
    if "RY" in e: return f"{yds(ev, 'RY')}-yd run"
    if "TKL" in e: return "tackle for loss"
    if "PD" in e: return "pass defended"
    if "QH" in e: return "QB hit"
    if e & {"TK", "AS"}: return "tackle"
    if "TSK" in e: return "sacked"
    if "CC" in e: return "catch"
    return "/".join(sorted(e))


# ------------------------------------------------------------------------------------------------ data
def franchise_meta(conn, league, season, fa, fb):
    toml = (config.ROOT / "config" / "franchise_colors.toml").read_text(encoding="utf-8")
    colors = {}
    for blk in re.split(r"\[\[color\]\]", toml)[1:]:
        m = dict(re.findall(r'(\w+) = "([^"]*)"', blk))
        if m.get("league_id") == league:
            colors[m["franchise_id"]] = (m.get("color"), m.get("alt"))
    out = {}
    for f in (fa, fb):
        r = conn.execute("SELECT name, abbrev FROM core_mfl_franchises WHERE league_id = ? AND season = ? AND id = ?", (league, season, f)).fetchone()
        c, alt = colors.get(f, ("#9AA0A6", "#E8E8E8"))
        out[f] = {"id": f, "name": r["name"], "abbr": r["abbrev"], "color": hexrgb(c), "alt": hexrgb(alt) if alt else None}
    a, b = out[fa], out[fb]
    if sum((x - y) ** 2 for x, y in zip(a["color"], b["color"])) ** 0.5 < 90 and b["alt"]:   # primaries too close: second team uses alt
        b["color"] = b["alt"]
    for m in out.values():
        m["logo"] = None
        for stem in (m["abbr"].lower(), {"was": "wsh", "lvr": "lv", "las": "lv"}.get(m["abbr"].lower(), "")):
            p = VIDEO_DIR / "logos" / f"{stem}.png"
            if stem and p.exists():
                m["logo"] = p
                break
    return out


def window_label(win):
    day, hm = (win["kickoff_et"].split(" ") + ["", ""])[:2]
    part = win["slot"].split(" ")[-1].upper()
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
        h, m = (int(x) for x in hm.split(":")[:2])
        return f"{d.strftime('%a').upper()} {part} · {(h % 12) or 12}:{m:02d} {'PM' if h >= 12 else 'AM'} ET"
    except ValueError:
        return win["slot"].upper()


class Story:
    """Everything the frames and cue files need, computed once."""

    def __init__(self, rows, summary, meta, fa, fb, minutes, min_pts):
        self.rows, self.s, self.meta, self.fa, self.fb = rows, summary, meta, fa, fb
        self.wins = sorted(summary["windows"], key=lambda w: w["t0"])
        n = len(self.wins)
        total = minutes * 60.0
        self.play_total = total - INTRO - (n - 1) * TRANS - n * CUT - FINAL
        if self.play_total < 30:
            raise SystemExit(f"--minutes {minutes} leaves {self.play_total:.0f}s for play; raise it")
        dur = [w["t1"] - w["t0"] for w in self.wins]
        self.scale = self.play_total / sum(dur)
        self.segs, v, p = [{"kind": "intro", "v0": 0.0, "v1": INTRO, "win": None, "p0": 0.0}], INTRO, 0.0
        for i, w in enumerate(self.wins):
            if i:
                self.segs.append({"kind": "trans", "v0": v, "v1": v + TRANS, "win": i, "p0": p}); v += TRANS
            d = dur[i] * self.scale
            self.segs.append({"kind": "play", "v0": v, "v1": v + d, "win": i, "p0": p}); v += d; p += d
            self.segs.append({"kind": "cut", "v0": v, "v1": v + CUT, "win": i, "p0": p}); v += CUT
        self.segs.append({"kind": "final", "v0": v, "v1": v + FINAL, "win": None, "p0": p})
        self.total = v + FINAL
        self.win_seg = {s["win"]: s for s in self.segs if s["kind"] == "play"}
        # states: every row with its video time
        self.states = []
        for r in rows:
            vt = self.vt(r["t"], r)
            self.states.append({**r, "vt": vt})
        self.states.sort(key=lambda s: s["vt"])
        self.svt = [s["vt"] for s in self.states]
        self.ymax = max(100.0, math.ceil(max(max(s["cum_a"], s["cum_b"]) for s in self.states) / 100.0) * 100.0)
        self._callouts(min_pts)

    def vt(self, t, row):
        if row["kind"] == "pregame":
            return 0.0
        if row["kind"] == "final":
            return self.segs[-1]["v0"]
        for i, w in enumerate(self.wins):
            sg = self.win_seg[i]
            if row["kind"] == "window_end" and row["who"] == w["slot"]:
                return sg["v1"]
        best = None
        for i, w in enumerate(self.wins):
            if w["t0"] - 1 <= t <= w["t1"] + 1:
                best = i
                break
        if best is None:
            best = min(range(len(self.wins)), key=lambda i: min(abs(t - self.wins[i]["t0"]), abs(t - self.wins[i]["t1"])))
        w, sg = self.wins[best], self.win_seg[best]
        return sg["v0"] + max(0.0, min(w["t1"] - w["t0"], t - w["t0"])) * self.scale

    def seg_at(self, v):
        for s in self.segs:
            if v < s["v1"]:
                return s
        return self.segs[-1]

    def state_at(self, v):
        i = bisect.bisect_right(self.svt, v) - 1
        return self.states[max(0, i)]

    def pv(self, v):
        s = self.seg_at(v)
        return s["p0"] + ((v - s["v0"]) if s["kind"] == "play" else 0.0)

    # ---- callouts
    def _callouts(self, min_pts):
        fa = self.fa
        raw, pend, led = [], {}, 0
        prev_lead = 0
        plays = [s for s in self.states if s["kind"] == "play"]
        for s in plays:
            lead = (s["cum_a"] > s["cum_b"]) - (s["cum_a"] < s["cum_b"])
            s["lead_change"] = bool(lead and prev_lead and lead != prev_lead)
            prev_lead = lead or prev_lead
        for s in plays:
            for part in s["parts"]:
                key = (s["game_id"], part["mfl_id"], part["f"])
                p = pend.get(key)
                if p and abs(p["gsr0"] - s["gsr"]) > MERGE_GSR:
                    self._flush(raw, p, min_pts)
                    p = pend.pop(key)
                    p = None
                if abs(part["pts"]) >= min_pts:
                    if p:
                        self._flush(raw, p, min_pts)
                        pend.pop(key, None)
                    raw.append(self._card(s, part, part["pts"], play_label(part["events"]), 1))
                else:
                    if p is None:
                        p = pend[key] = {"gsr0": s["gsr"], "pts": 0.0, "n": 0, "state": s, "part": part, "events": {}}
                    p["pts"] += part["pts"]
                    p["n"] += 1
                    p["state"] = s
                    for e, u in part["events"].items():
                        p["events"][e] = p["events"].get(e, 0.0) + u
        for p in list(pend.values()):
            self._flush(raw, p, min_pts)
        raw.sort(key=lambda c: (c["vt0"], -abs(c["pts"])))
        # schedule: >= HOLD each, at most MAX_CARDS on screen; a late start is pushed, a card that would run past its window is dropped
        self.callouts, self.dropped, active = [], 0, []
        for c in raw:
            seg = self.win_seg[self.win_of(c["vt0"])]
            hold = HOLD_EMPH if c["emph"] else HOLD
            st = c["vt0"]
            active = [e for e in active if e > st]
            if len(active) >= MAX_CARDS:
                st = sorted(active)[len(active) - MAX_CARDS]
            if st + hold > seg["v1"] + 0.5:
                self.dropped += 1
                continue
            c["vt"], c["hold"] = st, hold
            active = [e for e in active if e > st] + [st + hold]
            self.callouts.append(c)

    def win_of(self, v):
        for s in self.segs:
            if s["kind"] == "play" and v <= s["v1"] + 1e-6:
                return s["win"]
        return len(self.wins) - 1

    def _card(self, s, part, pts, label, n):
        m = self.meta[part["f"]]
        swing = s["swing"] * 100.0
        return {"vt0": s["vt"], "f": part["f"], "abbr": m["abbr"], "name": person(part["name"]), "label": label if n == 1 else f"{n} plays · {label}",
                "pts": pts, "swing_pp": swing, "emph": abs(swing) >= EMPH_PP, "lead_change": s.get("lead_change", False),
                "cum_a": s["cum_a"], "cum_b": s["cum_b"], "wp_a": s["wp_a"], "t": s["t"], "game_id": s["game_id"], "n": n}

    def _flush(self, raw, p, min_pts):
        if p["n"] > 1 and abs(p["pts"]) >= min_pts:
            raw.append(self._card(p["state"], p["part"], p["pts"], play_label(p["events"]), p["n"]))


# ------------------------------------------------------------------------------------------------ drawing
class Painter:
    def __init__(self, story, label_a, label_b):
        self.S, self.fa, self.fb = story, story.fa, story.fb
        self.A, self.B = story.meta[story.fa], story.meta[story.fb]
        self.title = (label_a, label_b)
        self.logos = {f: self._logo(story.meta[f]) for f in (story.fa, story.fb)}
        self.base = self._base()

    def _logo(self, m, size=84):
        im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((0, 0, size - 1, size - 1), fill=(242, 244, 248, 255) if m["logo"] else m["color"] + (255,))
        if m["logo"]:
            lg = Image.open(m["logo"]).convert("RGBA")
            lg.thumbnail((int(size * 0.74), int(size * 0.74)))
            im.alpha_composite(lg, ((size - lg.width) // 2, (size - lg.height) // 2))
        else:
            d.text((size / 2, size / 2), m["abbr"], font=font(FH, 28), fill=WHITE, anchor="mm")
        return im

    def _bug_static(self, img, d):
        d.rectangle((0, 0, W, 8), fill=GOLD)
        d.rounded_rectangle((MX, MY, W - MX, MY + 130), 16, fill=PANEL, outline=LINE, width=2)
        for m, side in ((self.A, 0), (self.B, 1)):
            x = MX + 20 if side == 0 else W - MX - 20 - 84
            img.paste(self.logos[m["id"]], (x, MY + 23), self.logos[m["id"]])
            d.rectangle((MX, MY + 10, MX + 8, MY + 120), fill=self.A["color"]) if side == 0 else d.rectangle((W - MX - 8, MY + 10, W - MX, MY + 120), fill=self.B["color"])
            nm = self.title[side]
            f = fit(d, nm, FB, 30, 262)
            if side == 0:
                d.text((MX + 124, MY + 34), nm, font=f, fill=WHITE, anchor="lm")
                d.text((MX + 124, MY + 70), m["abbr"], font=font(FR, 22), fill=GREY, anchor="lm")
            else:
                d.text((W - MX - 124, MY + 34), nm, font=f, fill=WHITE, anchor="rm")
                d.text((W - MX - 124, MY + 70), m["abbr"], font=font(FR, 22), fill=GREY, anchor="rm")

    def _base(self):
        S = self.S
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        self._bug_static(img, d)
        x0, y0, x1, y1 = CHART
        d.rounded_rectangle((x0 - 20, y0 - 14, x1 + 24, y1 + 44), 14, fill=PANEL)
        for k in range(0, int(S.ymax) + 1, 100):
            y = y1 - (y1 - y0) * k / S.ymax
            d.line((x0 + 56, y, x1, y), fill=LINE, width=1)
            d.text((x0 + 46, y), f"{k}", font=font(FR, 20), fill=GREY, anchor="rm")
        for i, sg in enumerate(s for s in S.segs if s["kind"] == "play"):
            xa = self.px(sg["p0"])
            xb = self.px(sg["p0"] + (sg["v1"] - sg["v0"]))
            if i:
                d.line((xa, y0, xa, y1), fill=LINE, width=2)
            d.text(((xa + xb) / 2, y1 + 22), window_label(S.wins[sg["win"]]).split(" · ")[0], font=font(FB, 19), fill=GREY, anchor="mm")
        d.text((FEED_X, 190), "SCORING PLAYS", font=font(FB, 20), fill=GREY, anchor="ls")
        return img

    def px(self, p):
        x0, _, x1, _ = CHART
        return (x0 + 62) + (x1 - x0 - 90) * p / self.S.play_total

    def py(self, v):
        _, y0, _, y1 = CHART
        return y1 - (y1 - y0) * v / self.S.ymax

    # ---- scorebug dynamic
    def bug(self, d, v):
        S = self.S
        st = S.state_at(v)
        seg = S.seg_at(v)
        cum_a, cum_b = st["cum_a"], st["cum_b"]
        d.text((MX + 360 + 40, MY + 58), f"{cum_a:,.1f}", font=font(FH, 72), fill=self.A["color"], anchor="lm")
        d.text((W - MX - 360 - 40, MY + 58), f"{cum_b:,.1f}", font=font(FH, 72), fill=self.B["color"], anchor="rm")
        wa = st["wp_a"]
        pa = int(round(100 * wa))
        ago = S.state_at(max(0.0, v - 10.0))
        dl = int(round(100 * (st["wp_a"] - ago["wp_a"])))
        cx, cy = W // 2, MY + 52
        ta, tb = f"{self.A['abbr']} {pa}%", f"{100 - pa}% {self.B['abbr']}"
        f = font(FH, 44)
        wa_, wb_ = d.textlength(ta, font=f), d.textlength(tb, font=f)
        d.text((cx - 70 - (22 if dl else 0), cy), ta, font=f, fill=WHITE, anchor="rm")
        if dl:
            up = dl > 0
            col = (80, 210, 120) if up else RED
            x = cx - 52
            d.polygon([(x, cy + 10), (x + 22, cy + 10), (x + 11, cy - 10)] if up else [(x, cy - 10), (x + 22, cy - 10), (x + 11, cy + 10)], fill=col)
            d.text((x + 28, cy), f"{abs(dl)}", font=font(FH, 28), fill=col, anchor="lm")
        d.text((cx + 70, cy), tb, font=f, fill=WHITE, anchor="lm")
        d.text((cx, cy), "|", font=font(FR, 40), fill=LINE, anchor="mm")
        bw = 560
        d.rectangle((cx - bw / 2, MY + 92, cx + bw / 2, MY + 104), fill=LINE)
        d.rectangle((cx - bw / 2, MY + 92, cx - bw / 2 + bw * wa, MY + 104), fill=self.A["color"])
        d.rectangle((cx - bw / 2 + bw * wa, MY + 92, cx + bw / 2, MY + 104), fill=self.B["color"])
        lab = "PREGAME" if seg["kind"] == "intro" else ("FINAL" if seg["kind"] == "final" else window_label(S.wins[seg["win"]]))
        d.text((cx, MY + 118), lab, font=font(FB, 17), fill=GREY, anchor="mm")

    # ---- play frame
    def play(self, v):
        S = self.S
        img = self.base.copy()
        d = ImageDraw.Draw(img)
        x0, y0, x1, y1 = CHART
        pcur = S.pv(v)
        pts_a, pts_b = [(self.px(0), self.py(0))], [(self.px(0), self.py(0))]
        for s in S.states:
            if s["kind"] != "play" or s["vt"] > v:
                continue
            x = self.px(S.pv(s["vt"]))
            pts_a.append((x, self.py(s["cum_a"])))
            pts_b.append((x, self.py(s["cum_b"])))
        st = S.state_at(v)
        pts_a.append((self.px(pcur), self.py(st["cum_a"])))
        pts_b.append((self.px(pcur), self.py(st["cum_b"])))
        for pts, col in ((pts_b, self.B["color"]), (pts_a, self.A["color"])):
            if len(pts) > 1:
                d.line(pts, fill=col, width=6, joint="curve")
            x, y = pts[-1]
            d.ellipse((x - 11, y - 11, x + 11, y + 11), fill=col, outline=WHITE, width=3)
        for lc in (s for s in S.states if s["kind"] == "play" and s.get("lead_change") and 0 <= v - s["vt"] < 1.6):
            u = (v - lc["vt"]) / 1.6
            r = 14 + 40 * ease(u)
            x = self.px(pcur)
            y = self.py(st["cum_a"] if lc["cum_a"] > lc["cum_b"] else st["cum_b"])
            d.ellipse((x - r, y - r, x + r, y + r), outline=GOLD, width=max(2, int(6 * (1 - u))))
        self.bug(d, v)
        self.feed(img, d, v)
        return img

    def feed(self, img, d, v):
        act = [c for c in self.S.callouts if c["vt"] <= v < c["vt"] + c["hold"]]
        act.sort(key=lambda c: -c["vt"])
        for i, c in enumerate(act[:MAX_CARDS]):
            slide = 1 - ease((v - c["vt"]) / 0.25)
            fade = ease((c["vt"] + c["hold"] - v) / 0.3)
            if fade < 0.02:
                continue
            x, y = FEED_X + 60 * slide, 200 + i * (CARD_H + CARD_GAP)
            m = self.S.meta[c["f"]]
            card = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
            cd = ImageDraw.Draw(card)
            cd.rounded_rectangle((0, 0, CARD_W - 1, CARD_H - 1), 12, fill=PANEL + (255,), outline=(GOLD if c["emph"] or c["lead_change"] else LINE) + (255,),
                                 width=4 if (c["emph"] or c["lead_change"]) else 2)
            cd.rectangle((0, 8, 8, CARD_H - 9), fill=m["color"])
            cd.text((26, 32), c["name"], font=fit(cd, c["name"], FB, 30, CARD_W - 190), fill=WHITE, anchor="lm")
            cd.text((26, 70), c["label"], font=fit(cd, c["label"], FR, 24, CARD_W - 190), fill=GREY, anchor="lm")
            cd.text((CARD_W - 20, 38), f"{c['pts']:+.1f}", font=font(FH, 46), fill=m["color"], anchor="rm")
            tag = "LEAD CHANGE" if c["lead_change"] else (f"WP {c['swing_pp']:+.0f}" if c["emph"] else "")
            if tag:
                cd.text((CARD_W - 20, 84), tag, font=font(FB, 18), fill=GOLD, anchor="rm")
            if fade < 1:
                card.putalpha(card.getchannel("A").point(lambda a: int(a * fade)))
            img.paste(card, (int(x), int(y)), card)

    # ---- other segments
    def plain(self):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        self._bug_static(img, d)
        return img, d

    def trans(self, v):
        seg = self.S.seg_at(v)
        img, d = self.plain()
        self.bug(d, v)
        u = ease((v - seg["v0"]) / 0.3)
        d.text((W // 2, H // 2 - 20), window_label(self.S.wins[seg["win"]]), font=font(FH, int(70 + 8 * u)), fill=WHITE, anchor="mm")
        d.text((W // 2, H // 2 + 60), "NEXT WINDOW", font=font(FB, 26), fill=GOLD, anchor="mm")
        return img

    def cut(self, v):
        S = self.S
        seg = S.seg_at(v)
        i = seg["win"]
        img, d = self.plain()
        self.bug(d, v)
        u = ease((v - seg["v0"]) / (CUT * 0.65))
        end_v = S.win_seg[i]["v1"]
        prev_v = S.win_seg[i - 1]["v1"] if i else 0.0
        cur = self.contrib(end_v)
        prv = self.contrib(prev_v) if i else {}
        d.text((W // 2, 232), f"END OF {window_label(S.wins[i]).split(' · ')[0]}", font=font(FH, 40), fill=WHITE, anchor="mm")
        top, base = 300, H - MY - 70
        scale = (base - top) / S.ymax
        for side, m in ((0, self.A), (1, self.B)):
            cx = 560 if side == 0 else 1360
            players = {k: (prv.get(k, (0, "", 0))[0] * (1 - u) + c[0] * u) for k, c in cur.items() if c[2] == m["id"]}
            order = sorted(players.items(), key=lambda kv: -kv[1])
            y = base
            for j, (k, pts) in enumerate(order):
                if pts <= 0.05:
                    continue
                h = pts * scale
                shade = tuple(int(c * (0.55 + 0.45 * ((j % 3) / 2))) for c in m["color"])
                d.rectangle((cx - 130, y - h, cx + 130, y), fill=shade, outline=BG, width=2)
                if h >= 30:
                    d.text((cx, y - h / 2), f"{cur[k][1]}  {pts:.1f}", font=font(FB, 22 if h < 60 else 26), fill=WHITE, anchor="mm")
                y -= h
            tot = sum(p for p in players.values())
            d.text((cx, max(top - 20, y - 36)), f"{tot:,.1f}", font=font(FH, 54), fill=m["color"], anchor="mm")
            d.text((cx, base + 36), m["abbr"], font=font(FB, 28), fill=GREY, anchor="mm")
        return img

    def contrib(self, v):
        """player -> (points through video time v, surname, franchise) for the starters of both teams."""
        out = {}
        for s in self.S.states:
            if s["kind"] != "play" or s["vt"] > v + 1e-6:
                continue
            for p in s["parts"]:
                k = (p["f"], p["mfl_id"])
                o = out.get(k, (0.0, surname(p["name"]), p["f"]))
                out[k] = (o[0] + p["pts"], o[1], p["f"])
        return out

    def intro(self, v):
        img, d = self.plain()
        self.bug(d, v)
        S = self.S
        league = S.s.get("league_name", "")
        d.text((W // 2, 330), league.upper(), font=font(FB, 34), fill=GOLD, anchor="mm")
        d.text((W // 2, 400), S.s.get("round_label", ""), font=font(FH, 84), fill=WHITE, anchor="mm")
        for side, m in ((0, self.A), (1, self.B)):
            cx = 560 if side == 0 else 1360
            d.text((cx, 560), self.title[side], font=fit(d, self.title[side], FB, 48, 620), fill=m["color"], anchor="mm")
        d.text((W // 2, 560), "vs", font=font(FR, 36), fill=GREY, anchor="mm")
        p = S.s["pregame"]
        d.text((W // 2, 680), f"Pregame win probability  {self.A['abbr']} {100 * p['wp_a']:.0f}%  ·  {self.B['abbr']} {100 * p['wp_b']:.0f}%",
               font=font(FR, 30), fill=GREY, anchor="mm")
        return img

    def final(self, v):
        S = self.S
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, 8), fill=GOLD)
        fin = S.s["final"]
        ma, mb = fin["mfl_a"], fin["mfl_b"]
        d.text((W // 2, 300), "FINAL · OFFICIAL MFL SCORES", font=font(FB, 36), fill=GOLD, anchor="mm")
        for side, m, sc, other in ((0, self.A, ma, mb), (1, self.B, mb, ma)):
            cx = 520 if side == 0 else 1400
            win = sc > other
            d.rounded_rectangle((cx - 330, 380, cx + 330, 770), 20, fill=PANEL, outline=GOLD if win else LINE, width=6 if win else 2)
            lg = self.logos[m["id"]]
            img.paste(lg, (cx - 42, 400), lg)
            d.text((cx, 530), self.title[side], font=fit(d, self.title[side], FB, 40, 600), fill=WHITE, anchor="mm")
            d.text((cx, 650), f"{sc:,.2f}", font=font(FH, 120), fill=m["color"], anchor="mm")
            if win:
                d.text((cx, 724), "WINNER", font=font(FB, 28), fill=GOLD, anchor="mm")
        d.text((W // 2, 860), f"margin {abs(ma - mb):,.2f}", font=font(FR, 32), fill=GREY, anchor="mm")
        return img

    def frame(self, v):
        k = self.S.seg_at(v)["kind"]
        return {"intro": self.intro, "play": self.play, "cut": self.cut, "trans": self.trans, "final": self.final}[k](v)


# ------------------------------------------------------------------------------------------------ outputs
def srt_ts(x):
    ms = int(round(x * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def narration(S):
    """(video_ts, hold_s, text) for every callout and window break, ~2.5 words per second of hold."""
    out = []
    for c in S.callouts:
        budget = int(c["hold"] * 2.5)
        lead = c["cum_a"] - c["cum_b"]
        who = S.meta[S.fa if lead >= 0 else S.fb]["abbr"]
        first = f"{c['name']} {c['label'].split(' · ')[-1]}, {c['pts']:+.1f} for {c['abbr']}."
        second = f" {who} up {abs(lead):.0f}." if abs(lead) >= 0.5 else " All square."
        t = first if len(first.split()) + len(second.split()) > budget else first + second
        out.append((c["vt"], c["hold"], " ".join(t.split()[:max(budget, 4)])))
    for i, w in enumerate(S.wins):
        st = [s for s in S.states if s["kind"] == "window_end" and s["who"] == w["slot"]][0]
        sg = S.segs[[j for j, s in enumerate(S.segs) if s["kind"] == "cut" and s["win"] == i][0]]
        a, b = S.meta[S.fa]["abbr"], S.meta[S.fb]["abbr"]
        out.append((sg["v0"], CUT, f"End of {window_label(w).split(' · ')[0].title()}: {a} {st['cum_a']:.0f}, {b} {st['cum_b']:.0f}. "
                                   f"{a} win probability {100 * st['wp_a']:.0f} percent."))
    out.sort()
    return out


def write_cues(S, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "cues.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["video_ts", "event", "player", "points", "cum_a", "cum_b", "wp_a", "text"])
        for c in S.callouts:
            w.writerow([f"{c['vt']:.2f}", "callout", c["name"], f"{c['pts']:+.2f}", f"{c['cum_a']:.2f}", f"{c['cum_b']:.2f}", f"{c['wp_a']:.4f}",
                        f"{c['name']} {c['label']}"])
        for i, wn in enumerate(S.wins):
            st = [s for s in S.states if s["kind"] == "window_end" and s["who"] == wn["slot"]][0]
            sg = [s for s in S.segs if s["kind"] == "cut" and s["win"] == i][0]
            w.writerow([f"{sg['v0']:.2f}", "window_break", "", "", f"{st['cum_a']:.2f}", f"{st['cum_b']:.2f}", f"{st['wp_a']:.4f}", window_label(wn)])
        fin = S.s["final"]
        w.writerow([f"{S.segs[-1]['v0']:.2f}", "final", "", "", fin["mfl_a"], fin["mfl_b"], f"{fin['wp_a']:.4f}", "FINAL official MFL scores"])
    rows = sorted(S.callouts, key=lambda c: c["vt"])
    with open(out_dir / "cues.srt", "w", encoding="utf-8") as f:
        for i, c in enumerate(rows, 1):
            f.write(f"{i}\n{srt_ts(c['vt'])} --> {srt_ts(c['vt'] + c['hold'])}\n{c['name']} {c['label']}  {c['pts']:+.1f}\n\n")
    lines = ["# Narration draft (about 2.5 words per second of on-screen hold)\n"]
    for ts, hold, text in narration(S):
        lines.append(f"- [{int(ts // 60)}:{ts % 60:05.2f}] ({hold:.1f}s) {text}")
    (out_dir / "narration_draft.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def keyframes(P, out_dir):
    kd = out_dir / "keyframes"
    kd.mkdir(parents=True, exist_ok=True)
    S = P.S
    shots = [("00_intro", 2.0)]
    for i in range(len(S.wins)):
        sg = S.win_seg[i]
        shots.append((f"{i + 1:02d}a_window{i + 1}_mid", sg["v0"] + 0.6 * (sg["v1"] - sg["v0"])))
        cg = [s for s in S.segs if s["kind"] == "cut" and s["win"] == i][0]
        shots.append((f"{i + 1:02d}b_break{i + 1}", cg["v1"] - 0.3))
    shots.append(("99_final", S.total - 1.0))
    for name, v in shots:
        P.frame(v).save(kd / f"{name}.png")
    return [n for n, _ in shots]


def render_mp4(P, out_mp4):
    ff = shutil.which("ffmpeg")
    if not ff:
        raise SystemExit("ffmpeg is not on PATH")
    n = int(round(P.S.total * FPS))
    cmd = [ff, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4)]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for k in range(n):
        pr.stdin.write(P.frame(k / FPS).tobytes())
        if k % (n // 10 or 1) == 0:
            print(f"  frame {k}/{n}", flush=True)
    pr.stdin.close()
    pr.wait()
    return n


def run(league, season, week, fa, fb, preview=False, minutes=6.0, min_pts=2.0, out=None):
    conn = recap_wp.connect_ro()
    rows, summary = recap_wp.run(league, season, week, fa, fb, conn=conn)
    meta = franchise_meta(conn, league, season, fa, fb)
    lg = conn.execute("SELECT name, endWeek FROM core_mfl_league WHERE league_id = ? AND season = ?", (league, season)).fetchone()
    summary["league_name"] = lg["name"]
    summary["round_label"] = "CHAMPIONSHIP" if week == lg["endWeek"] else f"WEEK {week}"
    S = Story(rows, summary, meta, fa, fb, minutes, min_pts)
    out_dir = Path(out) if out else config.ROOT / "output" / "recap" / f"{league}_{season}_w{week}"
    out_dir.mkdir(parents=True, exist_ok=True)
    recap_wp.write(rows, summary, out_dir)
    P = Painter(S, meta[fa]["name"], meta[fb]["name"])
    write_cues(S, out_dir)
    shots = keyframes(P, out_dir)
    fin = summary["final"]
    report = {"callouts": len(S.callouts), "dropped": S.dropped, "total_s": round(S.total, 2), "windows": len(S.wins), "keyframes": shots,
              "final_matches_mfl": abs(fin["cum_a"] - fin["mfl_a"]) <= 0.05 and abs(fin["cum_b"] - fin["mfl_b"]) <= 0.05}
    if not preview:
        n = render_mp4(P, out_dir / f"recap_{league}_{season}_w{week}.mp4")
        report["frames"] = n
    conn.close()
    return report, out_dir
