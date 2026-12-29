"""Animate one NFL play from FTN charting + nflverse play-by-play.

FTN is charting, not tracking: who was on the field, the formation, each route type, motion, coverage matchups,
air yards and the result are charted. Exact spots and speeds are drawn from those, so they are estimates.
Every player is joined by gsis_id.

    python -m fdb.play_anim --game 2026_11_MIN_SF --play 1033 --out play.mp4
"""
import argparse
import sqlite3
import subprocess

from PIL import Image, ImageDraw, ImageFont

from . import config

W, H, FPS = 1920, 1080, 30
PX = 19.8                                   # pixels per yard
LEFT = int((W - 53.33 * PX) / 2)
SNAP, THROW, CATCH, END, TOTAL = 1.4, 2.7, 3.25, 4.1, 5.6
TEAM = dict(ARI="#97233F", ATL="#A71930", BAL="#241773", BUF="#00338D", CAR="#0085CA", CHI="#0B162A", CIN="#FB4F14",
            CLE="#311D00", DAL="#003594", DEN="#FB4F14", DET="#0076B6", GB="#203731", HOU="#03202F", IND="#002C5F",
            JAX="#006778", KC="#E31837", LA="#003594", LAC="#0080C6", LV="#2B2B2B", MIA="#008E97", MIN="#4F2683",
            NE="#002244", NO="#9F8958", NYG="#0B2265", NYJ="#125740", PHI="#004C54", PIT="#C9A227", SEA="#002244",
            SF="#AA0000", TB="#D50A0A", TEN="#4B92DB", WAS="#5A1414")


def font(size):
    return ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", size)


def load(conn, game_id, play_id):
    conn.row_factory = sqlite3.Row
    one = lambda sql, *a: conn.execute(sql, a).fetchone()
    p = one("SELECT * FROM core_pbp WHERE game_id=? AND play_id=?", game_id, play_id)
    ch = one("SELECT * FROM core_nflverse_ftn_charting WHERE nflverse_game_id=? AND nflverse_play_id=?", game_id, play_id)
    if not p or not ch:
        raise SystemExit(f"no play or no FTN charting for {game_id} {play_id}")
    pid = int(ch["ftn_play_id"])
    plays = one("SELECT * FROM core_ftn_plays WHERE pid=?", pid)
    part = one("SELECT * FROM core_ftn_participation WHERE pid=?", pid)
    all22 = one("SELECT * FROM core_ftn_all22 WHERE playId=?", pid)
    if not (plays and part and all22 and part["form"]):
        raise SystemExit(f"FTN has not finished charting {game_id} {play_id}")
    who = {r["gsis_id"]: (r["jersey_number"], r["last_name"]) for r in conn.execute(
        "SELECT gsis_id, jersey_number, last_name FROM core_rosters_weekly WHERE season=? AND week=? AND team IN (?,?)",
        (p["season"], p["week"], p["home_team"], p["away_team"]))}
    return p, ch, plays, part, all22, who


def route(code, x, y, inside):
    """Points of a generic route from (x, y); upfield is -y, `inside` is the direction of the ball."""
    n = int(code.split()[0]) if code else 3
    i = inside
    shape = {0: [(1 * i, 1)], 1: [(0, -2), (5 * i, -6)], 2: [(0, -4), (-5 * i, -5)], 3: [(0, -7), (1 * i, -5.5)],
             4: [(0, -12), (-6 * i, -12)], 5: [(0, -9), (1 * i, -10), (7 * i, -10)], 6: [(0, -9), (-5 * i, -14)],
             7: [(0, -9), (6 * i, -16)], 8: [(0, -1), (10 * i, -4)], 9: [(0, -22)],
             10: [(-5 * i, 0), (-10 * i, -3)], 11: [(-3 * i, -1), (3 * i, -4)], 12: [(-7 * i, 0), (-8 * i, -15)]}[n]
    return [(x, y)] + [(x + dx, y + dy) for dx, dy in shape]


TACKLE_COLS = ("sack_player_id", "half_sack_1_player_id", "half_sack_2_player_id", "tackle_for_loss_1_player_id",
               "tackle_for_loss_2_player_id", "solo_tackle_1_player_id", "solo_tackle_2_player_id",
               "tackle_with_assist_1_player_id", "tackle_with_assist_2_player_id", "assist_tackle_1_player_id",
               "assist_tackle_2_player_id", "assist_tackle_3_player_id", "assist_tackle_4_player_id")


def tacklers(p, plays, on_field):
    """gsis ids of the defenders credited on the play, in credit order."""
    ids = [p[c] for c in TACKLE_COLS] + [plays[c] for c in ("sk1", "sk2", "ptck1", "ptck2", "rtck1", "rtck2")]
    return [i for i in dict.fromkeys(ids) if i in on_field]


def clampx(x):
    return min(51.8, max(1.5, x))


def build(p, ch, plays, part, all22, who):
    los, gain = float(p["yardline_100"]), float(p["yards_gained"] or 0)
    mid = {"L": 23.6, "R": 29.7}.get(ch["starting_hash"], 26.67)
    gun = ch["qb_location"] == "S" or p["shotgun"] in (1, "1")
    qb = (mid, los + (5.5 if gun else 1.5))
    left, right = (int(v) for v in part["form"].split("X"))
    skill = [i for i in range(1, 6) if part[f"skp{i}"]]
    lside, rside = skill[:left], skill[len(skill) - right:] if right else []
    backs = [i for i in skill if i not in lside and i not in rside]
    spot = {}
    for side, idx, d in (("L", lside, -1), ("R", list(reversed(rside)), 1)):
        tight = 0
        for k, i in enumerate(idx):          # outside in
            if (part[f"skp{i}_pos"] or "").endswith("TE"):
                tight += 1
                spot[i] = (mid + d * (3.4 + 1.8 * tight), los + 0.8)
            else:
                spot[i] = (clampx(mid + d * (19 - 6 * k)), los + 0.8 + (k % 2))
    for k, i in enumerate(backs):
        off = 0 if len(backs) == 1 and not gun else (-2.8 if k % 2 == 0 else 2.8) * (1 + k // 2 * 0.6)
        spot[i] = (mid + off if gun or len(backs) > 1 else mid, qb[1] + (0 if gun else 2.0 + 2 * k))

    targeted = next((i for i in skill if part[f"skp{i}"] == plays["trg"]), None)
    runner = plays["bc"]
    complete = bool(plays["comp"])
    air = float(plays["dot"] if plays["dot"] is not None else p["air_yards"] or 0)
    end_y = min(los - gain, -1.5) if p["touchdown"] in (1, "1") and (complete or runner) else los - gain
    catch_x = {"SL": 10, "ML": 18, "SM": 26.67, "DM": 26.67, "DL": 11, "SR": 43, "MR": 35, "DR": 42}.get(plays["loc"])

    off, deff = [], []
    for i in skill:
        x, y = spot[i]
        inside = 1 if x < mid else -1
        code, role = part[f"route{i}"], part[f"skp{i}_role"]
        path = route(code, x, y, inside) if code else [(x, y), (x, y + (1.2 if role == "PPRO" else -3))]
        is_target = i == targeted
        if is_target:
            cx = clampx(catch_x if catch_x is not None else path[-1][0])
            cy = los - air
            n = int(code.split()[0]) if code else 3
            stem = [(x, cy + 1)] if n in (1, 2, 4, 5, 8) else []
            path = [(x, y)] + stem + ([(x + (cx - x) * 0.2, cy)] if stem else []) + [(cx, cy)]
        path = [(clampx(a), max(-9, b)) for a, b in path]
        motion = part[f"mot{i}"]
        off.append(dict(id=part[f"skp{i}"], start=(x, y), path=path, target=is_target, route=code, i=i,
                        motion=(clampx(x + 6 * inside), y + 0.6) if motion else None, line=role not in ("PPRO", "SCBL")))
    off.append(dict(id=part["qb"], start=qb, path=[qb, (qb[0], qb[1] + 2.0)], qb=True))
    known = {o["id"] for o in off}
    five = [(all22[f"off{i}Pos"], all22[f"off{i}Id"]) for i in range(1, 12) if all22[f"off{i}Id"] not in known][:5]
    tackles, guards, rest_ = ([g for q, g in five if q == "T"], [g for q, g in five if q == "G"],
                              [g for q, g in five if q not in ("T", "G")])
    oline = tackles[:1] + guards[:1] + rest_ + guards[1:] + tackles[1:]
    if len(oline) != 5:
        oline = [g for _, g in five]
    for k, gid in enumerate(oline):
        x = mid + (k - 2) * 1.8
        off.append(dict(id=gid, start=(x, los + 0.9), path=[(x, los + 0.9), (mid + (k - 2) * 2.3, los + 2.6)],
                        center=k == 2))

    covered = {}
    for o in off:
        if "i" not in o:
            continue
        gid = part[f"def{o['i']}"]
        if not gid:
            continue
        cush = part[f"cushion{o['i']}"]
        x, y = o["start"]
        depth = float(cush) if cush is not None else max(3.0, min(7.0, los - 0.5))
        covered[gid] = dict(id=gid, start=(x + 0.8, max(-8, los - depth)), man=o)
    deff += list(covered.values())
    rest = [(all22[f"def{i}Id"], all22[f"def{i}Pos"]) for i in range(1, 12) if all22[f"def{i}Id"] not in covered]
    line = [g for g, pos in rest if pos in ("DE", "NT", "DT", "DL")]
    lbs = [g for g, pos in rest if pos in ("OLB", "ILB", "LB", "MLB")]
    dbs = [g for g, pos in rest if g not in line and g not in lbs]
    rushers = int(ch["n_pass_rushers"] or 4)
    made = tacklers(p, plays, {all22[f"def{i}Id"] for i in range(1, 12)})
    if p["sack"] in (1, "1"):
        line += [g for g in lbs + dbs if g in made]
    line += [g for g in lbs if g not in line][:max(0, rushers - len(line))]
    lbs = [g for g in lbs if g not in line]
    dbs = [g for g in dbs if g not in line]
    for k, g in enumerate(line):
        x = mid + (k - (len(line) - 1) / 2) * 2.4
        deff.append(dict(id=g, rush=True, start=(x, los - 0.9), path=[(x, los - 0.9), (x * 0.7 + mid * 0.3, qb[1] - 1.2)]))
    for group, depth, gap in ((lbs, 4.5, 6), (dbs, 11, 16)):
        for k, g in enumerate(group):
            x = clampx(mid + (k - (len(group) - 1) / 2) * gap)
            y = max(-8, los - depth)
            deff.append(dict(id=g, start=(x, y), path=[(x, y), (x, max(-8, y - 3))]))

    carrier = next((o for o in off if o["id"] == (plays["trg"] if not runner else runner)), None)
    if runner and carrier:
        x, y = carrier["start"]
        carrier["path"] = [(x, y), (qb[0], qb[1]), (mid + {"L": -4, "R": 4}.get((plays["dir"] or "M")[0], 1), los),
                           (mid, end_y)]
        carrier["target"] = True
    if p["sack"] in (1, "1"):
        q = next(o for o in off if o.get("qb"))
        spot_y = los - gain
        q["path"] = [q["start"], (mid, spot_y)]
        carrier = q
        end_y = spot_y
        for k, d in enumerate(deff[len(covered):len(covered) + rushers]):
            d["path"] = [d["start"], (mid + (k % 3 - 1) * 0.9, spot_y - 0.4 - 0.5 * (k // 3))]
    thief = None
    if plays["ints"] and carrier:
        thief = next((d for d in deff if d["id"] == p["interception_player_id"]), None)
    if thief:                       # the interceptor meets the throw, then runs it back toward the offense's own goal
        spot_at = carrier["path"][-1]
        back = (spot_at[0], spot_at[1] + float(p["return_yards"] or 0))
        stop = {p[c] for c in TACKLE_COLS}
        thief = dict(id=thief["id"], at=spot_at, back=back, yards=int(p["return_yards"] or 0),
                     tacklers=[o["id"] for o in off if o["id"] in stop])
    return dict(thief=thief, los=los, first=los - float(p["ydstogo"] or 0), off=off, deff=deff, carrier=carrier, run=bool(runner),
                complete=complete, end_y=end_y, air=air, who=who,
                tacklers=made, td=p["touchdown"] in (1, "1"), pick=bool(plays["ints"]), sack=p["sack"] in (1, "1"), gain=gain)


def along(path, u):
    u = min(1.0, max(0.0, u))
    seg = [((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(path, path[1:])]
    d = u * sum(seg)
    for (a, b), s in zip(zip(path, path[1:]), seg):
        if d <= s and s:
            return a[0] + (b[0] - a[0]) * d / s, a[1] + (b[1] - a[1]) * d / s
        d -= s
    return path[-1]


def mix(a, b, u):
    u = min(1.0, max(0.0, u))
    return a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u


def number(S, gsis_id):
    n = S["who"].get(gsis_id, (None, None))[0]
    return "" if n is None else str(int(n))          # jersey 0 is a real number


def positions(S, t):
    pos = {}
    run_end = END if not S["run"] else CATCH
    for o in S["off"]:
        if t < SNAP:
            pos[o["id"]] = mix(o["motion"], o["start"], (t - 0.2) / (SNAP - 0.3)) if o.get("motion") else o["start"]
        elif o is S["carrier"] and not S["run"]:
            p = along(o["path"], (t - SNAP) / (CATCH - SNAP))
            if t > CATCH and S["complete"]:
                x, y = o["path"][-1]
                p = mix((x, y), (x + (1.0 if y > S["end_y"] else 0), S["end_y"]), (t - CATCH) / (END - CATCH))
            pos[o["id"]] = p
        else:
            dur = (run_end if S["run"] else CATCH + 0.3) - SNAP
            pos[o["id"]] = along(o["path"], (t - SNAP) / dur)
    for d in S["deff"]:
        if t < SNAP:
            pos[d["id"]] = d["start"]
        elif "man" in d:          # trail the man he was charted covering
            tx, ty = positions_off(S, d["man"], t - 0.22)
            pos[d["id"]] = mix(d["start"], (tx + 0.9, ty - 1.0), (t - SNAP) / 0.9)
        else:
            p = along(d["path"], (t - SNAP) / (CATCH - SNAP))
            if t > CATCH and S["carrier"] and not d.get("rush"):          # pursue
                p = mix(p, pos[S["carrier"]["id"]], min(1.0, (t - CATCH) / (END - CATCH)) * 0.25)
            pos[d["id"]] = p
    th = S.get("thief")
    if th and S["deff"] and t >= SNAP:
        u = min(1.0, (t - SNAP) / (CATCH - SNAP))
        pos[th["id"]] = mix(pos[th["id"]], th["at"], u * u)
        if t > CATCH:
            run_u = min(1.0, (t - CATCH) / (END - CATCH))
            pos[th["id"]] = mix(th["at"], th["back"], run_u)
            for g in th["tacklers"]:
                pos[g] = mix(pos[g], (pos[th["id"]][0] + 1.2, pos[th["id"]][1] + 0.5), run_u)
    if S.get("tacklers") and S["carrier"] and S["deff"] and t >= SNAP:
        bx, by = pos[S["carrier"]["id"]]
        start, stop = (SNAP + 0.3, CATCH) if S["sack"] else (CATCH - 0.3, END)
        u = min(1.0, max(0.0, (t - start) / (stop - start)))
        for d in S["deff"]:
            if d["id"] in S["tacklers"]:
                k = S["tacklers"].index(d["id"])
                dx, dy = ((-1.2, -0.5), (1.2, -0.5), (0.0, 1.3), (0.0, -1.5))[k % 4]
                pos[d["id"]] = mix(pos[d["id"]], (bx + dx, by + dy), u * u * (3 - 2 * u))
            else:
                x, y = pos[d["id"]]
                gap = ((x - bx) ** 2 + (y - by) ** 2) ** 0.5
                if gap < 3.0:
                    ux, uy = ((x - bx) / gap, (y - by) / gap) if gap > 0.01 else (0.0, -1.0)
                    pos[d["id"]] = mix((x, y), (bx + ux * 3.0, by + uy * 3.0), u)
    return pos


def positions_off(S, o, t):
    return positions(dict(S, deff=[]), max(0.0, t))[o["id"]]


def frame(S, p, base, t):
    img = base.copy()
    d = ImageDraw.Draw(img)
    top = S["top"]
    xy = lambda pt: (LEFT + pt[0] * PX, 240 + (pt[1] - top) * PX)
    pos = positions(S, t)

    for o in S["off"]:
        if "i" in o and o["line"]:
            pts = [xy(q) for q in (along(o["path"], k / 60) for k in range(61))]
            col = "#E8D25A" if o["target"] else "#B9C7BC"
            for k in range(0, 60, 2):
                d.line([pts[k], pts[k + 1]], fill=col, width=3)

    def dot(pt, color, text, ring):
        x, y = xy(pt)
        if ring:
            d.ellipse((x - 20, y - 20, x + 20, y + 20), outline="#E8D25A", width=3)
        d.ellipse((x - 12, y - 12, x + 12, y + 12), fill=color, outline="white", width=2)
        d.text((x, y), text, font=font(13), fill="white", anchor="mm")

    num = lambda o: number(S, o["id"])
    for o in S["off"]:
        dot(pos[o["id"]], TEAM.get(p["posteam"], "#AA0000"), num(o), o is S["carrier"] and not (S["thief"] and t >= CATCH))
    for o in S["deff"]:
        picked = bool(S["thief"]) and t >= CATCH and o["id"] == S["thief"]["id"]
        dot(pos[o["id"]], TEAM.get(p["defteam"], "#4F2683"), num(o), picked)

    qb = next(o for o in S["off"] if o.get("qb"))
    ball, lift = None, 0
    if t < SNAP:
        ball = (next(o for o in S["off"] if o.get("center"))["start"])
    elif S["run"]:
        ball = pos[S["carrier"]["id"]] if t > SNAP + 0.45 else pos[qb["id"]]
    elif S["sack"] or t < THROW or not S["carrier"]:
        ball = pos[qb["id"]]
    elif t < CATCH:
        u = (t - THROW) / (CATCH - THROW)
        ball, lift = mix(positions(S, THROW)[qb["id"]], positions(S, CATCH)[S["carrier"]["id"]], u), 4 * u * (1 - u)
    elif S["thief"]:
        ball = pos[S["thief"]["id"]]
    else:
        ball = pos[S["carrier"]["id"]] if S["complete"] else S["carrier"]["path"][-1]
    x, y = xy(ball)
    y += 16 - lift * 40
    d.ellipse((x - 6, y - 9, x + 6, y + 9), fill="#8B4A23", outline="white", width=2)

    label, fill = "Snap" if t >= SNAP - 0.3 else "Pre-snap", "#1D1B24"
    r = S["carrier"]["route"].split(" - ")[-1] if S["carrier"] and S["carrier"].get("route") else ""
    catcher = f"#{num(S['carrier'])} {S['who'].get(S['carrier']['id'], (None, ''))[1]}" if S["carrier"] else ""
    if S["run"]:
        if t >= SNAP + 0.45:
            label = f"Handoff to {catcher}"
    elif S["carrier"] and t >= THROW:
        label = f"Throw — {S['air']:.0f} air yds" + (f" · {r}" if r else "")
        if S["sack"]:
            label = "Pressure"
        elif t >= CATCH:
            label = f"Caught by {catcher}" if S["complete"] else ("Intercepted" if S["pick"] else "Incomplete")
    if t >= END - 0.2:
        if S["td"]:
            label, fill = "TOUCHDOWN", "#A855D8"
        elif S["sack"]:
            label = f"Sack · {S['gain']:.0f} yds"
        elif S["complete"] or S["run"]:
            label = f"{S['gain']:+.0f} yds"
    if t >= END - 0.2 and not S["td"] and S["tacklers"]:
        label += " \u00b7 " + ", ".join(f"#{number(S, g)} {S['who'][g][1]}" for g in S["tacklers"])
    if S["thief"] and t >= CATCH:
        g = S["thief"]["id"]
        label = f"Intercepted by #{number(S, g)} {S['who'][g][1]}" + (f" \u00b7 returned {S['thief']['yards']} yds" if t >= END - 0.2 else "")
    tw = d.textlength(label, font=font(19))
    d.rounded_rectangle((405, 14, 425 + tw + 12, 46), 6, fill=fill)
    d.text((421, 30), label, font=font(19), fill="white", anchor="lm")
    return img


def background(S, p):
    img = Image.new("RGB", (W, H), "#000000")
    d = ImageDraw.Draw(img)
    x0, x1 = LEFT, LEFT + 53.33 * PX
    top = S["top"]
    Y = lambda yd: 240 + (yd - top) * PX
    d.rounded_rectangle((x0 - 36, 2, x1 + 36, H - 4), 12, fill="#223D28")
    for yd in range(int(top) - 12, int(top) + 45):
        a, b = max(42, Y(yd)), min(H - 6, Y(yd + 1))
        if b > a and -10 <= yd < 100:
            d.rectangle((x0, a, x1, b), fill="#3A6340" if (yd // 5) % 2 == 0 else "#365E3C")
    if Y(100) < H - 6:
        d.rectangle((x0, Y(100), x1, min(H - 6, Y(110))), fill=TEAM.get(p["posteam"], "#AA0000"))
    if Y(0) > 42:
        d.rectangle((x0, max(42, Y(-10)), x1, Y(0)), fill=TEAM.get(p["defteam"], "#4F2683"))
        d.text(((x0 + x1) / 2, (max(42, Y(-10)) + Y(0)) / 2), p["defteam"], font=font(88), fill="#E6E2EE", anchor="mm")
    for yd in range(0, 100):
        y = Y(yd)
        if not 42 <= y <= H - 6:
            continue
        if yd % 5 == 0:
            d.line((x0, y, x1, y), fill="#E4EBE4", width=4 if yd == 0 else 2)
        else:
            for hx in (x0 + 14, x0 + 23.6 * PX, x0 + 29.7 * PX, x1 - 26):
                d.line((hx, y, hx + 12, y), fill="#C9D6CB", width=2)
        if yd and yd % 10 == 0:
            for side, ang in ((12, -90), (41.3, 90)):
                t = Image.new("RGBA", (70, 40), (0, 0, 0, 0))
                ImageDraw.Draw(t).text((35, 20), str(min(yd, 100 - yd)), font=font(32), fill="#D8E2D9", anchor="mm")
                t = t.rotate(ang, expand=True)
                img.paste(t, (int(x0 + side * PX) - 20, int(y) - 35), t)
    d.line((x0, Y(S["los"]), x1, Y(S["los"])), fill="#6FA0E8", width=5)
    if S["first"] > 0:
        d.line((x0, Y(S["first"]), x1, Y(S["first"])), fill="#E8D25A", width=5)
    d.rectangle((x0, 42, x1, H - 6), outline="#E4EBE4", width=3)
    note = "Charted formation + play-by-play"
    d.rounded_rectangle((x1 - 290, H - 44, x1 + 24, H - 14), 6, fill="#1D1B24")
    d.text((x1 - 133, H - 29), note, font=font(16), fill="#B8B4C4", anchor="mm")
    return img


class Anim:
    """one play, drawn frame by frame; the camera follows the ball downfield."""

    def __init__(self, conn, game_id, play_id):
        args = load(conn, game_id, play_id)
        self.p, self.S = args[0], build(*args)
        self.top0 = max(0.0, self.S["los"] - 25) if self.S["los"] > 30 else 0.0
        self.top1 = max(0.0, min(self.top0, self.S["end_y"] - 10))
        self._bg = (None, None)

    def frame(self, t):
        u = min(1.0, max(0.0, (t - THROW) / (END - THROW)))
        self.S["top"] = round(self.top0 + (self.top1 - self.top0) * u * u * (3 - 2 * u), 2)
        if self._bg[0] != self.S["top"]:
            self._bg = (self.S["top"], background(self.S, self.p))
        return frame(self.S, self.p, self._bg[1], min(t, TOTAL))

    def panel(self, t):
        """the field panel alone, without the black side bars."""
        return self.frame(t).crop((LEFT - 36, 0, W - LEFT + 36, H))


def render(anim, out):
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", out],
                            stdin=subprocess.PIPE)
    for n in range(int(TOTAL * FPS)):
        proc.stdin.write(anim.frame(n / FPS).tobytes())
    proc.stdin.close()
    if proc.wait():
        raise SystemExit("ffmpeg failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", required=True)
    ap.add_argument("--play", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    conn = sqlite3.connect(f"file:{(config.ROOT / 'database' / 'fdb.db').as_posix()}?mode=ro", uri=True)
    render(Anim(conn, a.game, a.play), a.out)
    print(a.out)


if __name__ == "__main__":
    main()
