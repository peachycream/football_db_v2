"""Phase 18e: storyboard + render of the championship recap video (PHASE18_SPEC.md). Reads the DB through recap_wp (read-only);
writes only under output/recap/<league>_<season>_w<week>/.

  python -m fdb recap --league 30590 --season 2026 --week 11 --a 0013 --b 0014 [--preview] [--minutes 6] [--min-callout-pts 2.0]

Look follows C:\\Users\\k-ble\\Desktop\\NFL_Elite_Video\\make_*.py: 1920x1080, 30 fps, Segoe UI / Bahnschrift, flat dark panels, gold accent;
team colours from config/franchise_colors.toml (the second team uses `alt` when the two primaries are too close); logos from
NFL_Elite_Video\\logos where one exists (else a colour chip with the abbreviation). 5% safe margins for CapCut overlays.
Time: play windows are linear in compressed time; gaps collapse to a 1.5 s labelled transition; each window break is a stacked-build
cutaway. Pacing: a callout holds >= 2.4 s (3.6 s when WP swings >= 10 points); plays under --min-callout-pts fold into the line, and
small plays by one player within 90 s of game clock merge. The final card shows MFL's official scores.
"""
import bisect
import csv
import math
import random
import re
import shutil
import subprocess
import tomllib
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, recap_wp

W, H, FPS = 1920, 1080, 30
MX, MY = int(W * 0.05), int(H * 0.05)            # 5% safe margins
VIDEO_DIR = Path(r"C:\Users\k-ble\Desktop\NFL_Elite_Video")
FB, FR, FH = r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\bahnschrift.ttf"
BG, PANEL, LINE = (4, 4, 6), (16, 17, 22), (60, 62, 72)
WHITE, GREY, GOLD, RED = (255, 255, 255), (190, 194, 204), (255, 196, 70), (232, 62, 62)
INTRO, TRANS, CUT, FINAL = 4.0, 1.5, 6.0, 6.0
PLAY_SPEED = 1.25                                 # race lines / win-prob bar run 25% faster; video = --minutes less the saved time
HOLD, HOLD_EMPH, EMPH_PP, MERGE_GSR, MAX_CARDS = 2.4, 3.6, 10.0, 90.0, 5   # 25% faster than 3.0 / 4.5
BIG_PTS = 10.0                                    # a play this big (or a swing / lead change) always gets its card
FINISH_HOLD = 5.0                                 # the last window holds at least this long, so the finish can be read
FEED_Y = 222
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
    if "TGT" in e: return "target"
    if "RA" in e: return "carry"
    if "PC" in e: return "completion"
    return "scoring play"


def merged_label(ev, n):
    """Several small plays on one card: totals named as totals, never as one play's yardage."""
    yards = [f"{int(round(ev[c]))} {word} yds" for c, word in (("PY", "pass"), ("RY", "rush"), ("CY", "rec"), ("KY", "kick ret"), ("UY", "punt ret")) if ev.get(c)]
    words = [word for codes, word in ((("TK", "AS"), "tackles"), (("TKL",), "for loss"), (("SK",), "sacks"), (("QH",), "QB hits"),
                                      (("PD",), "passes defended"), (("CC",), "catches"), (("RA",), "carries"), (("TGT",), "targets"))
             if any(c in ev for c in codes)]
    return f"{n} plays · " + ", ".join((yards or words)[:2] or ["combined"])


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
        clean = re.sub(r"<[^>]+>", "", r["name"]).strip()           # MFL names can carry HTML
        out[f] = {"id": f, "name": clean, "abbr": r["abbrev"], "color": hexrgb(c), "alt": hexrgb(alt) if alt else None}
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
        self.play_total = (total - INTRO - (n - 1) * TRANS - n * CUT - FINAL) / PLAY_SPEED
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
        for sg in self.win_seg.values():
            sg["d"] = sg["v1"] - sg["v0"]             # seconds the lines move; a tail added below holds them still
        self._callouts(min_pts)
        self._add_tails()

    def _add_tails(self):
        """Lengthen each window so its big cards finish on screen; everything after moves later by the same amount."""
        last = len(self.wins) - 1
        tails = []
        for i in range(last + 1):
            ends = [c["vt"] + c["hold"] for c in self.callouts if c["big"] and c["win"] == i]
            need = max(0.0, max(ends, default=0.0) - self.win_seg[i]["v1"])
            tails.append(max(need, FINISH_HOLD) if i == last else need)
        old_end = [self.win_seg[i]["v1"] for i in range(last + 1)]
        for st in self.states:
            st["vt"] += sum(t for end, t in zip(old_end, tails) if st["vt"] > end + 1e-6)
        for c in self.callouts:
            off = sum(tails[:c["win"]])
            c["vt"] += off
            c["vt0"] += off
        off = 0.0
        for sg in self.segs:
            sg["v0"] += off
            if sg["kind"] == "play":
                off += tails[sg["win"]]
            sg["v1"] += off
        self.total += off
        self.svt = [s["vt"] for s in self.states]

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
        return s["p0"] + (min(v - s["v0"], s["d"]) if s["kind"] == "play" else 0.0)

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
                if abs(part["pts"]) >= min(min_pts, BIG_PTS):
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
            c["win"] = self.win_of(c["vt0"])
            seg = self.win_seg[c["win"]]
            c["big"] = c["emph"] or c["lead_change"] or abs(c["pts"]) >= BIG_PTS
            hold = HOLD_EMPH if c["emph"] else HOLD
            st = c["vt0"]
            active = [e for e in active if e > st]
            if len(active) >= MAX_CARDS and not c["big"]:    # a big card lands on time; the feed pushes the oldest off
                st = sorted(active)[len(active) - MAX_CARDS]
            if not c["big"] and st + hold > seg["v1"] + 0.5:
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
        return {"vt0": s["vt"], "f": part["f"], "abbr": m["abbr"], "name": person(part["name"]), "label": label,
                "pts": pts, "swing_pp": swing, "emph": abs(swing) >= EMPH_PP, "lead_change": s.get("lead_change", False),
                "cum_a": s["cum_a"], "cum_b": s["cum_b"], "wp_a": s["wp_a"], "t": s["t"], "game_id": s["game_id"], "n": n}

    def _flush(self, raw, p, min_pts):
        if p["n"] > 1 and abs(p["pts"]) >= min_pts:
            raw.append(self._card(p["state"], p["part"], p["pts"], merged_label(p["events"], p["n"]), p["n"]))


# ------------------------------------------------------------------------------------------------ drawing
class Painter:
    def __init__(self, story, label_a, label_b):
        self.S, self.fa, self.fb = story, story.fa, story.fb
        self.A, self.B = story.meta[story.fa], story.meta[story.fb]
        self.title = (label_a, label_b)
        self.logos = {f: self._logo(story.meta[f]) for f in (story.fa, story.fb)}
        self.big = {f: self._logo(story.meta[f], 230) for f in (story.fa, story.fb)}
        self.mid = {f: self._logo(story.meta[f], 140) for f in (story.fa, story.fb)}
        self._glow_bg = {}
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
            d.text((size / 2, size / 2), m["abbr"], font=font(FH, int(size * 0.33)), fill=WHITE, anchor="mm")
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
            xb = self.px(sg["p0"] + sg["d"])
            if i:
                d.line((xa, y0, xa, y1), fill=LINE, width=2)
            d.text(((xa + xb) / 2, y1 + 22), window_label(S.wins[sg["win"]]).split(" · ")[0], font=font(FB, 19), fill=GREY, anchor="mm")
        d.text((FEED_X, FEED_Y - 14), "SCORING PLAYS", font=font(FB, 20), fill=GREY, anchor="ls")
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
        wa = self.wp_disp(v)                        # rolls between plays instead of jumping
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
        if not dl:                                   # the swing arrow takes the divider's place
            d.text((cx, cy), "|", font=font(FR, 40), fill=LINE, anchor="mm")
        bw = 560
        bx0, split = cx - bw / 2, cx - bw / 2 + bw * wa
        d.rounded_rectangle((bx0, MY + 90, cx + bw / 2, MY + 106), 8, fill=self.B["color"])
        d.rounded_rectangle((bx0, MY + 90, max(bx0 + 16, split), MY + 106), 8, fill=self.A["color"])
        for r, k in ((21, 0.10), (16, 0.22), (11, 0.45)):   # glowing marker
            d.ellipse((split - r, MY + 98 - r, split + r, MY + 98 + r), fill=tuple(int(a + (b - a) * k) for a, b in zip(PANEL, WHITE)))
        d.ellipse((split - 7, MY + 91, split + 7, MY + 105), fill=WHITE)
        d.text((cx, MY + 15), "WIN PROBABILITY", font=font(FB, 15), fill=GREY, anchor="mm")
        lab = "PREGAME" if seg["kind"] == "intro" else ("FINAL" if seg["kind"] == "final" else window_label(S.wins[seg["win"]]))
        d.text((cx, MY + 118), lab, font=font(FB, 17), fill=GREY, anchor="mm")

    def wp_disp(self, v):
        S = self.S
        i = max(0, bisect.bisect_right(S.svt, v) - 1)
        st = S.states[i]
        prev = S.states[i - 1]["wp_a"] if i else st["wp_a"]
        return prev + (st["wp_a"] - prev) * ease((v - st["vt"]) / 0.7)

    def glow(self, img, series):
        """soft area fill + glow under each race line, drawn at half resolution then blurred."""
        bx = (CHART[0] - 20, CHART[1] - 14, CHART[2] + 24, CHART[3] + 44)
        k = 2
        sz = ((bx[2] - bx[0]) // k, (bx[3] - bx[1]) // k)
        base_y = (self.py(0) - bx[1]) / k
        for pts, col in series:
            if len(pts) < 2:
                continue
            layer = Image.new("RGBA", sz, tuple(col) + (0,))
            ld = ImageDraw.Draw(layer)
            q = [((x - bx[0]) / k, (y - bx[1]) / k) for x, y in pts]
            ld.polygon(q + [(q[-1][0], base_y), (q[0][0], base_y)], fill=tuple(col) + (20,))
            ld.line(q, fill=tuple(col) + (235,), width=7, joint="curve")
            x, y = q[-1]
            ld.ellipse((x - 12, y - 12, x + 12, y + 12), fill=tuple(col) + (255,))
            layer = layer.filter(ImageFilter.GaussianBlur(6)).resize((bx[2] - bx[0], bx[3] - bx[1]), Image.BILINEAR)
            img.paste(layer, bx[:2], layer)

    def banners(self, img, v):
        """full-frame colour flash and a big banner on 10+ point win-probability swings; LEAD CHANGE banner on a lead change."""
        S = self.S
        x0, y0, x1, y1 = CHART
        big = [c for c in S.callouts if c["emph"] and 0 <= v - c["vt"] < 2.6]
        for c in big:
            t = v - c["vt"]
            if t < 0.5:
                tint = Image.new("RGB", (W, H), S.meta[c["f"]]["color"])
                img = Image.blend(img, tint, 0.24 * (1 - t / 0.5) ** 2)
        lead = [s for s in S.states if s["kind"] == "play" and s.get("lead_change") and 0 <= v - s["vt"] < 2.2]
        y = y0 + 6
        cx = (x0 + x1) // 2 + 20
        for s in lead[-1:]:
            t = v - s["vt"]
            m = self.A if s["cum_a"] > s["cum_b"] else self.B
            card = Image.new("RGBA", (560, 86), (0, 0, 0, 0))
            cd = ImageDraw.Draw(card)
            tint = tuple(int(a + (b - a) * 0.30) for a, b in zip(PANEL, m["color"]))
            cd.rounded_rectangle((0, 0, 559, 85), 18, fill=tint + (244,), outline=m["color"] + (255,), width=5)
            cd.rounded_rectangle((0, 0, 14, 85), 7, fill=m["color"] + (255,))
            lg = self.logos[m["id"]].resize((64, 64))
            card.alpha_composite(lg, (26, 11))
            cd.text((108, 26), "LEAD CHANGE", font=font(FB, 22), fill=m["color"], anchor="lm")
            cd.text((108, 58), f"{m['abbr']} TAKE THE LEAD", font=font(FH, 34), fill=WHITE, anchor="lm")
            img = self._pop(img, card, cx - 280, y, t, 2.2)
            y += 98
        for c in big[-1:]:
            t = v - c["vt"]
            m = S.meta[c["f"]]
            card = Image.new("RGBA", (780, 120), (0, 0, 0, 0))
            cd = ImageDraw.Draw(card)
            cd.rounded_rectangle((0, 0, 779, 119), 20, fill=PANEL + (242,), outline=m["color"] + (255,), width=5)
            card.alpha_composite(self.logos[c["f"]], (18, 18))
            cd.text((120, 40), c["name"], font=fit(cd, c["name"], FB, 40, 440), fill=WHITE, anchor="lm")
            cd.text((120, 88), c["label"], font=fit(cd, c["label"], FR, 28, 440), fill=GREY, anchor="lm")
            cd.text((762, 44), f"{c['pts']:+.1f}", font=font(FH, 66), fill=m["color"], anchor="rm")
            cd.text((762, 96), f"WIN PROB {c['swing_pp']:+.0f}", font=font(FB, 22), fill=GOLD, anchor="rm")
            img = self._pop(img, card, cx - 390, y, t, 2.6)
        return img

    @staticmethod
    def _pop(img, card, x, y, t, total):
        a = ease(t / 0.2) * ease((total - t) / 0.4)
        if a < 0.02:
            return img
        if a < 1:
            card.putalpha(card.getchannel("A").point(lambda q: int(q * a)))
        img.paste(card, (int(x), int(y - 24 * (1 - ease(t / 0.25)))), card)
        return img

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
        series = ((pts_b, self.B["color"]), (pts_a, self.A["color"]))
        self.glow(img, series)
        d = ImageDraw.Draw(img)
        for pts, col in series:
            if len(pts) > 1:
                d.line(pts, fill=col, width=7, joint="curve")
            x, y = pts[-1]
            r = 11 + 2 * math.sin(v * 6)
            d.ellipse((x - r, y - r, x + r, y + r), fill=WHITE, outline=col, width=4)
        for c in S.callouts:                          # pulse ring on the line when a scoring play lands
            t = v - c["vt"]
            if c["pts"] > 0 and 0 <= t < 0.8:
                u = t / 0.8
                x = self.px(pcur)
                y = self.py(st["cum_a"] if c["f"] == self.fa else st["cum_b"])
                r = 14 + 36 * ease(u)
                d.ellipse((x - r, y - r, x + r, y + r), outline=S.meta[c["f"]]["color"], width=max(2, int(6 * (1 - u))))
        for lc in (s for s in S.states if s["kind"] == "play" and s.get("lead_change") and 0 <= v - s["vt"] < 1.6):
            u = (v - lc["vt"]) / 1.6
            r = 14 + 40 * ease(u)
            x = self.px(pcur)
            y = self.py(st["cum_a"] if lc["cum_a"] > lc["cum_b"] else st["cum_b"])
            d.ellipse((x - r, y - r, x + r, y + r), outline=GOLD, width=max(2, int(6 * (1 - u))))
        img = self.banners(img, v)
        d = ImageDraw.Draw(img)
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
            x, y = FEED_X + 60 * slide, FEED_Y + i * (CARD_H + CARD_GAP)
            m = self.S.meta[c["f"]]
            card = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
            cd = ImageDraw.Draw(card)
            edge = m["color"] if c["lead_change"] else (GOLD if c["emph"] else LINE)
            cd.rounded_rectangle((0, 0, CARD_W - 1, CARD_H - 1), 12, fill=PANEL + (255,), outline=tuple(edge) + (255,),
                                 width=4 if (c["emph"] or c["lead_change"]) else 2)
            cd.rectangle((0, 8, 8, CARD_H - 9), fill=m["color"])
            cd.text((26, 32), c["name"], font=fit(cd, c["name"], FB, 30, CARD_W - 190), fill=WHITE, anchor="lm")
            cd.text((26, 70), c["label"], font=fit(cd, c["label"], FR, 24, CARD_W - 190), fill=GREY, anchor="lm")
            cd.text((CARD_W - 20, 38), f"{c['pts']:+.1f}", font=font(FH, 46), fill=m["color"], anchor="rm")
            tag = "LEAD CHANGE" if c["lead_change"] else (f"WP {c['swing_pp']:+.0f}" if c["emph"] else "")
            if tag:
                cd.text((CARD_W - 20, 84), tag, font=font(FB, 18), fill=m["color"] if c["lead_change"] else GOLD, anchor="rm")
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

    @staticmethod
    def back(u):
        """ease-out with a small overshoot, so bars settle with a bounce."""
        u = max(0.0, min(1.0, u))
        c1 = 1.0
        return 1 + (c1 + 1) * (u - 1) ** 3 + c1 * (u - 1) ** 2

    def cut(self, v):
        S = self.S
        seg = S.seg_at(v)
        i = seg["win"]
        t = v - seg["v0"]
        fa = self.fade_to_bg
        img = self.backdrop("cut", [(560, 700, 560, self.A["color"], 0.30), (1360, 700, 560, self.B["color"], 0.30)])
        d = ImageDraw.Draw(img)
        self._bug_static(img, d)
        self.bug(d, v)
        end_v = S.win_seg[i]["v1"]
        prev_v = S.win_seg[i - 1]["v1"] if i else 0.0
        cur = self.contrib(end_v)
        prv = self.contrib(prev_v) if i else {}
        ta = ease(t / 0.35)
        d.text((W // 2, 226 + int(16 * (1 - ta))), f"END OF {window_label(S.wins[i]).split(' · ')[0]}", font=font(FH, 44), fill=fa(WHITE, ta), anchor="mm")
        top, base = 330, H - MY - 70
        scale = (base - top) / S.ymax
        totals = {}
        for side, m in ((0, self.A), (1, self.B)):
            cx = 560 if side == 0 else 1360
            mine = {k: c for k, c in cur.items() if c[2] == m["id"]}
            order = sorted(mine.items(), key=lambda kv: -kv[1][0])          # stack order fixed by final points, so nothing jumps
            n = max(1, len(order))
            d.line((cx - 170, base + 2, cx + 170, base + 2), fill=LINE, width=2)
            y, tot, tot0 = base, 0.0, 0.0
            for j, (k, c) in enumerate(order):
                g = self.back((t / (CUT * 0.7) - 0.30 * j / n) / 0.62)       # staggered rise with overshoot
                p0 = prv.get(k, (0.0, "", 0))[0]
                pts = max(0.0, p0 + (c[0] - p0) * g)
                tot += pts
                tot0 += p0
                if pts <= 0.05:
                    continue
                h = pts * scale
                shade = tuple(int(q * (0.55 + 0.45 * ((j % 3) / 2))) for q in m["color"])
                d.rectangle((cx - 130, y - h, cx + 130, y), fill=shade, outline=BG, width=2)
                if h >= 30 and g > 0.7:
                    d.text((cx, y - h / 2), f"{c[1]}  {pts:.1f}", font=font(FB, 22 if h < 60 else 26), fill=fa(WHITE, min(1.0, (g - 0.7) / 0.3)), anchor="mm")
                y -= h
            c_tot = sum(c[0] for c in mine.values()) - tot0
            totals[side] = tot
            d.text((cx, max(top - 30, y - 38)), f"{tot:,.1f}", font=font(FH, 56), fill=m["color"], anchor="mm")
            lx = cx - 130 - 32 - 84 if side == 0 else cx + 130 + 32
            img.paste(self.logos[m["id"]], (lx, base - 84), self.logos[m["id"]])
            d.text((cx, base + 38), f"{m['abbr']}  ·  +{c_tot:,.1f} this window", font=font(FB, 24), fill=GREY, anchor="mm")
        la = ease((t - CUT * 0.62) / 0.5)                                       # leader badge once the bars settle
        if la > 0.02:
            gap = totals[0] - totals[1]
            lead_m = self.A if gap > 0 else self.B
            txt = "ALL SQUARE" if abs(gap) < 0.05 else f"{lead_m['abbr']} LEAD BY {abs(gap):,.1f}"
            col = GOLD if abs(gap) < 0.05 else lead_m["color"]
            f = font(FH, 34)
            tw = d.textlength(txt, font=f)
            d.rounded_rectangle((W // 2 - tw / 2 - 30, 268, W // 2 + tw / 2 + 30, 316), 24, fill=fa(PANEL, la), outline=fa(col, la), width=3)
            d.text((W // 2, 292), txt, font=f, fill=fa(col, la), anchor="mm")
            if abs(gap) >= 0.05:                                                # crown above the leader's logo
                side = 0 if gap > 0 else 1
                cx = 560 if side == 0 else 1360
                lx = (cx - 130 - 32 - 84 if side == 0 else cx + 130 + 32) + 42
                cy = base - 84 - 10 - int(10 * (1 - la))
                d.polygon([(lx - 26, cy), (lx - 26, cy - 24), (lx - 13, cy - 12), (lx, cy - 30), (lx + 13, cy - 12), (lx + 26, cy - 24), (lx + 26, cy)], fill=fa(GOLD, la))
        return img

    def contrib(self, v):
        key = round(v, 4)
        cache = self.__dict__.setdefault("_contrib_cache", {})
        if key not in cache:
            cache[key] = self._contrib(v)
        return cache[key]

    def _contrib(self, v):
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

    def backdrop(self, key, spots):
        """dark background with soft colour glows, built once: spots = [(x, y, radius, colour, strength)]."""
        if key not in self._glow_bg:
            import numpy as np
            arr = np.zeros((H, W, 3), dtype=np.float32) + np.array(BG, dtype=np.float32)
            yy, xx = np.mgrid[0:H, 0:W]
            for x, y, r, col, k in spots:
                a = np.clip(1 - np.sqrt((xx - x) ** 2 + (yy - y) ** 2) / r, 0, 1) ** 2 * k
                arr += a[..., None] * (np.array(col, dtype=np.float32) - arr)
            self._glow_bg[key] = Image.fromarray(arr.clip(0, 255).astype("uint8"))
        return self._glow_bg[key].copy()

    @staticmethod
    def fade_to_bg(col, a):
        return tuple(int(b + (c - b) * a) for b, c in zip(BG, col))

    @staticmethod
    def with_alpha(im, a):
        if a >= 0.999:
            return im
        im = im.copy()
        im.putalpha(im.getchannel("A").point(lambda q: int(q * a)))
        return im

    def intro(self, v):
        S = self.S
        t = v
        img = self.backdrop("intro", [(560, 540, 520, self.A["color"], 0.42), (1360, 540, 520, self.B["color"], 0.42)])
        d = ImageDraw.Draw(img)
        self._bug_static(img, d)
        self.bug(d, v)
        fa = self.fade_to_bg
        a1, a2 = ease((t - 0.1) / 0.5), ease((t - 0.3) / 0.5)
        d.text((W // 2, 300), S.s.get("league_name", "").upper(), font=font(FB, 34), fill=fa(GOLD, a1), anchor="mm")
        d.text((W // 2, 372), S.s.get("round_label", ""), font=font(FH, int(84 + 10 * (1 - a2))), fill=fa(WHITE, a2), anchor="mm")
        for side, m in ((0, self.A), (1, self.B)):
            cx = 560 if side == 0 else 1360
            u = ease((t - 0.4) / 0.8)
            lg = self.with_alpha(self.big[m["id"]], u)
            x = cx - 115 + (-1 if side == 0 else 1) * 420 * (1 - u)
            img.paste(lg, (int(x), 440), lg)
            d.text((cx, 710), self.title[side], font=fit(d, self.title[side], FB, 46, 620), fill=fa(m["color"], ease((t - 1.1) / 0.5)), anchor="mm")
        vs = ease((t - 0.9) / 0.35)
        d.text((W // 2, 555), "vs", font=font(FB, int(36 + 36 * (1 - vs))), fill=fa(GREY, vs), anchor="mm")
        p = S.s["pregame"]
        ab = ease((t - 1.5) / 0.5)
        fill = 0.5 + (p["wp_a"] - 0.5) * ease((t - 1.8) / 1.0)
        bw, by = 900, 850
        d.text((W // 2, by - 52), "PREGAME WIN PROBABILITY", font=font(FB, 22), fill=fa(GREY, ab), anchor="mm")
        d.text((W // 2 - bw // 2, by - 24), f"{self.A['abbr']} {100 * fill:.0f}%", font=font(FH, 40), fill=fa(WHITE, ab), anchor="lm")
        d.text((W // 2 + bw // 2, by - 24), f"{100 * (1 - fill):.0f}% {self.B['abbr']}", font=font(FH, 40), fill=fa(WHITE, ab), anchor="rm")
        x0 = W // 2 - bw // 2
        d.rounded_rectangle((x0, by, x0 + bw, by + 22), 11, fill=fa(self.B["color"], ab))
        d.rounded_rectangle((x0, by, max(x0 + 22, x0 + bw * fill), by + 22), 11, fill=fa(self.A["color"], ab))
        sp = x0 + bw * fill
        d.ellipse((sp - 13, by + 11 - 13, sp + 13, by + 11 + 13), fill=fa(WHITE, ab))
        return img

    def confetti(self, img, t, cols):
        d = ImageDraw.Draw(img)
        for burst, t0 in enumerate((0.3, 2.2)):
            rnd = random.Random(11 + burst)
            for i in range(110):
                left = i % 2 == 0
                ang = math.radians(rnd.uniform(-82, -52)) if left else math.radians(rnd.uniform(-128, -98))
                sp = rnd.uniform(900, 1750)
                tt = t - t0 - rnd.uniform(0, 0.35)
                col = cols[rnd.randrange(len(cols))]
                w, h, spin = rnd.uniform(9, 17), rnd.uniform(16, 28), rnd.uniform(-9, 9)
                if tt < 0:
                    continue
                x = (60 if left else W - 60) + math.cos(ang) * sp * tt * (1 - 0.28 * tt)
                y = (H - 60) + math.sin(ang) * sp * tt + 1100 * tt * tt * 0.5
                if not (-40 < x < W + 40 and -40 < y < H + 40):
                    continue
                th = spin * tt
                sq = abs(math.cos(th * 1.7)) * 0.8 + 0.2        # tumble: width squashes
                pts = [(-w * sq / 2, -h / 2), (w * sq / 2, -h / 2), (w * sq / 2, h / 2), (-w * sq / 2, h / 2)]
                d.polygon([(x + px * math.cos(th) - py * math.sin(th), y + px * math.sin(th) + py * math.cos(th)) for px, py in pts], fill=col)

    def final(self, v):
        S = self.S
        seg = S.seg_at(v)
        t = v - seg["v0"]
        fin = S.s["final"]
        ma, mb = fin["mfl_a"], fin["mfl_b"]
        win_m = self.A if ma > mb else self.B
        img = self.backdrop(("final", win_m["id"]), [(560 if win_m is self.A else 1360, 560, 760, win_m["color"], 0.5)])
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, 8), fill=GOLD)
        fa = self.fade_to_bg
        d.text((W // 2, 250), "FINAL · OFFICIAL MFL SCORES", font=font(FB, 36), fill=fa(GOLD, ease(t / 0.4)), anchor="mm")
        cnt = ease((t - 0.3) / 1.5)                        # scores count up to the official figures
        for side, m, sc, other in ((0, self.A, ma, mb), (1, self.B, mb, ma)):
            cx = 520 if side == 0 else 1400
            win = sc > other
            pop = ease((t - 0.1 - 0.15 * side) / 0.5)
            top = 330 + int(40 * (1 - pop))
            if win:
                for k in range(5, 0, -1):                  # glow around the winner's card
                    g = fa(m["color"], 0.10 * (6 - k))
                    d.rounded_rectangle((cx - 330 - 5 * k, top - 5 * k, cx + 330 + 5 * k, top + 440 + 5 * k), 20 + 5 * k, outline=g, width=5)
            d.rounded_rectangle((cx - 330, top, cx + 330, top + 440), 20, fill=PANEL, outline=m["color"] if win else LINE, width=7 if win else 2)
            lg = self.mid[m["id"]]
            img.paste(lg, (cx - 70, top + 24), lg)
            d.text((cx, top + 196), self.title[side], font=fit(d, self.title[side], FB, 40, 600), fill=WHITE, anchor="mm")
            d.text((cx, top + 292), f"{sc * cnt:,.2f}", font=font(FH, 120), fill=m["color"], anchor="mm")
            if win:
                d.rounded_rectangle((cx - 110, top + 360, cx + 110, top + 412), 26, fill=m["color"])
                d.text((cx, top + 386), "WINNER", font=font(FB, 30), fill=(10, 10, 14), anchor="mm")
        d.text((W // 2, 880), f"margin {abs(ma - mb) * cnt:,.2f}", font=font(FR, 32), fill=fa(GREY, ease((t - 0.8) / 0.5)), anchor="mm")
        self.confetti(img, t, [win_m["color"], win_m["color"], GOLD, WHITE, (255, 255, 255)])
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
    shots = [("00_intro", 1.2), ("00b_intro_end", 3.7)]
    for i in range(len(S.wins)):
        sg = S.win_seg[i]
        shots.append((f"{i + 1:02d}a_window{i + 1}_mid", sg["v0"] + 0.6 * (sg["v1"] - sg["v0"])))
        cg = [s for s in S.segs if s["kind"] == "cut" and s["win"] == i][0]
        shots.append((f"{i + 1:02d}b_break{i + 1}", cg["v1"] - 0.3))
    shots.append(("98_final_early", S.segs[-1]["v0"] + 1.0))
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
