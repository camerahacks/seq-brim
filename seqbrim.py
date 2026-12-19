#!/usr/bin/env python3
#
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 André Costa (dphacks.com)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program (see the LICENSE file).  If not, see
# <https://www.gnu.org/licenses/>.
"""
seqbrim.py - make PrusaSlicer print each object's brim right before that
object when "Complete individual objects" (sequential printing) is on.

PrusaSlicer prints the brims of ALL objects at the start of the first object.
This script splits that brim into its separate loops, works out which object
each loop surrounds, and moves those loops to the start of their object's
first layer. Loops it cannot pin to exactly one object (a skirt around
everything, or brims that merged between objects) stay where they were.

Usage
  python3 seqbrim.py input.gcode               # rewrite the file in place
  python3 seqbrim.py input.gcode -o out.gcode  # write a new file
  python3 seqbrim.py input.gcode --dry-run     # only report what would move

As a PrusaSlicer post-processing script (Print Settings > Output options):
  "C:\\Path\\To\\python.exe" "C:\\Path\\To\\seqbrim.py";
  /usr/bin/python3 /path/to/seqbrim.py;
Files that are not sequential prints are left untouched.

Needs plain-text G-code: turn off Printer Settings > General > Binary G-code.
"""
import sys, math, re, argparse, os

VERSION = "1.0"
BRIM = "Skirt/Brim"


# ---------------------------------------------------------------- config
def read_config(lines):
    cfg = {}
    pat = re.compile(r"^;\s*([A-Za-z0-9_]+)\s*=\s*(.*)$")
    n = len(lines)
    # PrusaSlicer writes its config at the end of the file
    for i in range(n - 1, max(-1, n - 4000), -1):
        m = pat.match(lines[i])
        if m:
            cfg.setdefault(m.group(1), m.group(2).strip())
    return cfg


def num(cfg, key, default):
    v = cfg.get(key)
    if v is None:
        return default
    v = v.split(",")[0].strip().rstrip("%")
    try:
        return float(v)
    except ValueError:
        return default


class Settings:
    def __init__(self, cfg, tolerance=1.5):
        self.retract = num(cfg, "retract_length", 0.8)
        self.retract_speed = num(cfg, "retract_speed", 35) * 60
        d = num(cfg, "deretract_speed", 0)
        self.deretract_speed = (d if d > 0 else num(cfg, "retract_speed", 35)) * 60
        self.retract_before = num(cfg, "retract_before_travel", 2)
        self.lift = num(cfg, "retract_lift", 0)
        self.travel = num(cfg, "travel_speed", 150) * 60
        tz = num(cfg, "travel_speed_z", 0)
        self.travel_z = (tz if tz > 0 else 12) * 60
        self.fw = num(cfg, "use_firmware_retraction", 0) > 0
        self.brim_width = num(cfg, "brim_width", 10)
        self.brim_sep = num(cfg, "brim_separation", 0)
        self.tolerance = tolerance
        self.max_dist = self.brim_width + self.brim_sep + tolerance


# ---------------------------------------------------------------- machine state
class St:
    __slots__ = ("x", "y", "z", "e", "f", "R", "erel", "xyzrel")

    def __init__(self):
        self.x = self.y = self.z = self.e = 0.0
        self.f = 1200.0
        self.R = 0.0
        self.erel = False
        self.xyzrel = False

    def copy(self):
        s = St()
        for k in St.__slots__:
            setattr(s, k, getattr(self, k))
        return s


def code_of(line):
    i = line.find(";")
    return (line if i < 0 else line[:i]).strip()


def gparams(code):
    p = {}
    for t in code.split()[1:]:
        if len(t) > 1:
            try:
                p[t[0].upper()] = float(t[1:])
            except ValueError:
                pass
    return p


def step(st, line, retract_len):
    """Advance state by one line. Returns (kind, d) where kind is one of
    'ext', 'travel', 'retract', 'unretract', 'wipe', 'z', 'f', 'other', None."""
    c = code_of(line)
    if not c:
        return None, 0.0
    cmd = c.split(None, 1)[0].upper()
    if cmd in ("G0", "G1", "G2", "G3"):
        p = gparams(c)
        ox, oy, oz = st.x, st.y, st.z
        if "X" in p: st.x = st.x + p["X"] if st.xyzrel else p["X"]
        if "Y" in p: st.y = st.y + p["Y"] if st.xyzrel else p["Y"]
        if "Z" in p: st.z = st.z + p["Z"] if st.xyzrel else p["Z"]
        d = 0.0
        if "E" in p:
            if st.erel:
                d = p["E"]; st.e += d
            else:
                d = p["E"] - st.e; st.e = p["E"]
        if "F" in p:
            st.f = p["F"]
        moved = cmd in ("G2", "G3") or (st.x != ox or st.y != oy)
        if moved and d > 1e-9:
            return "ext", d
        if d < -1e-9:
            st.R -= d
            return ("wipe" if moved else "retract"), d
        if d > 1e-9:
            st.R = max(0.0, st.R - d)
            return "unretract", d
        if moved:
            return "travel", 0.0
        if st.z != oz:
            return "z", 0.0
        return "f", 0.0
    if cmd == "G92":
        p = gparams(c)
        if "E" in p: st.e = p["E"]
        if "X" in p: st.x = p["X"]
        if "Y" in p: st.y = p["Y"]
        if "Z" in p: st.z = p["Z"]
        if not p: st.e = 0.0
        return "other", 0.0
    if cmd == "G10":
        st.R = retract_len if retract_len > 0 else 1.0
        return "retract", 0.0
    if cmd == "G11":
        st.R = 0.0
        return "unretract", 0.0
    if cmd == "M82": st.erel = False
    elif cmd == "M83": st.erel = True
    elif cmd == "G90": st.xyzrel = False; st.erel = False
    elif cmd == "G91": st.xyzrel = True; st.erel = True
    return "other", 0.0


# ---------------------------------------------------------------- geometry
ARC_STEP = math.pi / 36  # 5 degrees between points along G2/G3 arcs


def arc_pts(code, x0, y0, x1, y1):
    """Points along a move from (x0, y0) to (x1, y1), ending at (x1, y1).
    G2/G3 arcs (I/J centre form, as PrusaSlicer writes them) are split into
    short steps; a full circle starts and ends at the same point. Any other
    move gives just its end point."""
    cmd = code.split(None, 1)[0].upper() if code else ""
    if cmd not in ("G2", "G3"):
        return [(x1, y1)]
    p = gparams(code)
    if "I" not in p and "J" not in p:
        return [(x1, y1)]
    cx = x0 + p.get("I", 0.0)
    cy = y0 + p.get("J", 0.0)
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    sweep = math.atan2(y1 - cy, x1 - cx) - a0
    if cmd == "G3":
        if sweep <= 1e-9:
            sweep += 2 * math.pi
    elif sweep >= -1e-9:
        sweep -= 2 * math.pi
    n = max(1, int(math.ceil(abs(sweep) / ARC_STEP)))
    out = []
    for k in range(1, n):
        a = a0 + sweep * k / n
        out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    out.append((x1, y1))
    return out


def hull(points):
    pts = sorted(set((round(x, 3), round(y, 3)) for x, y in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lo, hi = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 0:
            hi.pop()
        hi.append(p)
    return lo[:-1] + hi[:-1]


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def hull_dist(h, px, py):
    n = len(h)
    if n == 0:
        return float("inf")
    if n == 1:
        return math.hypot(px - h[0][0], py - h[0][1])
    inside = n >= 3
    best = float("inf")
    for i in range(n):
        ax, ay = h[i]; bx, by = h[(i + 1) % n]
        if (bx - ax) * (py - ay) - (by - ay) * (px - ax) < 0:
            inside = False
        best = min(best, seg_dist(px, py, ax, ay, bx, by))
    return 0.0 if inside else best


# ---------------------------------------------------------------- formatting
def fmt(v):
    s = "%.5f" % v
    s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    if s.startswith("0."):
        s = s[1:]
    elif s.startswith("-0."):
        s = "-" + s[2:]
    return s


E_TOKEN = re.compile(r"(\s)[Ee]-?[0-9.]+")


def set_e(code, val):
    return E_TOKEN.sub(lambda m: m.group(1) + "E" + fmt(val), code, count=1)


class Emitter:
    def __init__(self, st, s):
        self.s = st.copy()
        self.cfg = s
        self.out = []

    def w(self, line):
        self.out.append(line)

    def e_move(self, delta, speed):
        self.s.e += delta
        val = delta if self.s.erel else self.s.e
        self.w("G1 E%s F%s" % (fmt(val), fmt(speed)))
        self.s.f = speed

    def set_R(self, target):
        c, s = self.cfg, self.s
        if c.fw:
            if target > 0 and s.R <= 0:
                self.w("G10"); s.R = c.retract if c.retract > 0 else 1.0
            elif target <= 0 and s.R > 0:
                self.w("G11"); s.R = 0.0
            return
        diff = target - s.R
        if abs(diff) > 1e-6:
            self.e_move(-diff, c.retract_speed if diff > 0 else c.deretract_speed)
            s.R = target

    def goto(self, x, y, z, R):
        c, s = self.cfg, self.s
        dist = math.hypot(x - s.x, y - s.y)
        if dist > 1e-3:
            if dist >= c.retract_before and c.retract > 0 and s.R < c.retract:
                self.set_R(c.retract)
            lifted = False
            if c.lift > 0 and s.R > 0 and dist >= c.retract_before:
                s.z += c.lift
                self.w("G1 Z%s F%s" % (fmt(s.z), fmt(c.travel_z)))
                lifted = True
            self.w("G1 X%s Y%s F%s" % (fmt(x), fmt(y), fmt(c.travel)))
            s.x, s.y, s.f = x, y, c.travel
        if abs(s.z - z) > 1e-5:
            self.w("G1 Z%s F%s" % (fmt(z), fmt(c.travel_z)))
            s.z = z
            s.f = c.travel_z
        self.set_R(R)

    def chunk(self, ch):
        self.goto(ch["x0"], ch["y0"], ch["z"], 0.0)
        s = self.s
        for code, f, hasf, d, x, y in ch["moves"]:
            if not hasf and abs(s.f - f) > 1e-6:
                self.w("G1 F%s" % fmt(f))
            s.e += d
            self.w(code if s.erel else set_e(code, s.e))
            s.x, s.y, s.f = x, y, f

    def restore(self, target, move=True, f=True):
        s = self.s
        if move:
            self.goto(target.x, target.y, target.z, target.R)
        else:
            if abs(s.z - target.z) > 1e-5:
                self.w("G1 Z%s F%s" % (fmt(target.z), fmt(self.cfg.travel_z)))
                s.z = target.z
            self.set_R(target.R)
        if not s.erel and abs(s.e - target.e) > 1e-9:
            self.w("G92 E%s" % fmt(target.e))
            s.e = target.e
        if f and abs(s.f - target.f) > 1e-6:
            self.w("G1 F%s" % fmt(target.f))
            s.f = target.f


# ---------------------------------------------------------------- analysis
NAME_PATS = [
    re.compile(r"^;\s*printing object (.+?)(?: id:\d+.*)?$"),
    re.compile(r"^EXCLUDE_OBJECT_START\s+NAME=\"?([^\"\s]+)"),
    re.compile(r"^M486\s+S\d+\s+A\"?([^\"]+)"),
]


class SeqBrimError(Exception):
    pass


def analyze(lines, tolerance=1.5):
    if lines and lines[0].startswith("GCDE"):
        raise SeqBrimError("This is binary G-code (.bgcode). Turn off 'Binary G-code' in "
                           "Printer Settings > General and export again.")
    cfg = read_config(lines)
    S = Settings(cfg, tolerance)
    n = len(lines)

    # pass 1: layers and object starts
    layers = []
    pending = None
    for i, ln in enumerate(lines):
        if not ln.startswith(";"):
            continue
        if ln.startswith(";LAYER_CHANGE"):
            pending = i
        elif ln.startswith(";Z:"):
            try:
                z = float(ln[3:])
            except ValueError:
                continue
            layers.append((pending if pending is not None else i, z))
            pending = None
    if not layers:
        raise SeqBrimError("No ;LAYER_CHANGE / ;Z: markers found. Is this PrusaSlicer G-code?")
    starts = [0]
    for k in range(1, len(layers)):
        if layers[k][1] < layers[k - 1][1] - 1e-3:
            starts.append(k)
    objs = []
    for j, li in enumerate(starts):
        nxt_obj = layers[starts[j + 1]][0] if j + 1 < len(starts) else n
        fl_end = layers[li + 1][0] if li + 1 < len(layers) else n
        objs.append({"index": j, "start": layers[li][0], "end": nxt_obj,
                     "fl_end": min(fl_end, nxt_obj), "z": layers[li][1],
                     "name": None, "pts": [], "ins": None})
    for o in objs:
        for i in range(o["start"], o["end"]):
            ln = lines[i]
            if ln[:1] in (";", "E", "M"):
                for p in NAME_PATS:
                    m = p.match(ln.strip())
                    if m:
                        o["name"] = m.group(1).strip()
                        break
                if o["name"]:
                    break
        if not o["name"]:
            o["name"] = "Object %d" % (o["index"] + 1)

    result = {"settings": S, "cfg": cfg, "objects": objs, "sections": [],
              "chunks": [], "sequential": len(objs) >= 2}
    if len(objs) < 2:
        return result

    # pass 2: simulate
    st = St()
    typ, type_line, width_line, height_line = None, None, None, None
    obj_of_line = 0
    o0 = objs[0]
    sec = None
    chunk = None
    for i, ln in enumerate(lines):
        while obj_of_line + 1 < len(objs) and i >= objs[obj_of_line + 1]["start"]:
            obj_of_line += 1
        o = objs[obj_of_line]
        in_fl = o["start"] <= i < o["fl_end"]

        # section boundaries in object 0's first layer
        if sec is not None and (i >= o0["fl_end"] or (ln.startswith(";TYPE:") and ln[6:].strip() != BRIM)):
            if chunk: sec["items"].append(("chunk", chunk)); chunk = None
            sec["end"] = i
            sec["exit"] = st.copy()
            result["sections"].append(sec)
            sec = None
        if ln.startswith(";TYPE:"):
            typ = ln[6:].strip()
            type_line = ln
            if typ == BRIM and in_fl and obj_of_line == 0 and sec is None:
                sec = {"start": i, "entry": st.copy(), "items": [], "width": None}
        if ln.startswith(";WIDTH:"):
            width_line = ln
            if sec is not None and sec["width"] is None:
                sec["width"] = ln
        elif ln.startswith(";HEIGHT:"):
            height_line = ln

        before = st.copy() if (in_fl or sec is not None) else None
        kind, d = step(st, ln, S.retract)

        if sec is not None and i > sec["start"]:
            if kind == "ext":
                if chunk is None:
                    chunk = {"x0": before.x, "y0": before.y, "z": before.z, "moves": [],
                             "pts": [(before.x, before.y)], "len": 0.0, "e": 0.0}
                code = code_of(ln)
                hasf = bool(re.search(r"\s[Ff][0-9.]", " " + code))
                chunk["moves"].append((code, st.f, hasf, d, st.x, st.y))
                px, py = before.x, before.y
                for q in arc_pts(code, before.x, before.y, st.x, st.y):
                    chunk["pts"].append(q)
                    chunk["len"] += math.hypot(q[0] - px, q[1] - py)
                    px, py = q
                chunk["e"] += d
            elif kind in ("travel", "retract", "unretract", "wipe", "z") or \
                    (kind == "other" and code_of(ln).upper().startswith(("G92", "G10", "G11"))):
                if chunk: sec["items"].append(("chunk", chunk)); chunk = None
            elif kind == "f":
                pass
            else:
                s = ln.strip()
                if s.startswith((";WIDTH:", ";HEIGHT:", ";WIPE_START", ";WIPE_END", ";TYPE:")) or not s:
                    pass
                elif code_of(ln).upper().split()[:1] == ["M73"]:
                    # progress update: it stays at the start and does not split the loop
                    sec["items"].append(("line", ln))
                else:
                    if chunk:
                        sec["items"].append(("chunk", chunk)); chunk = None
                    sec["items"].append(("line", ln))
            continue

        if in_fl and kind == "ext" and typ != BRIM:
            o["pts"].append((before.x, before.y))
            o["pts"].extend(arc_pts(code_of(ln), before.x, before.y, st.x, st.y))
            if o["ins"] is None:
                o["ins"] = {"line": i, "state": before, "type": type_line,
                            "width": width_line, "height": height_line}
    if sec is not None:
        if chunk: sec["items"].append(("chunk", chunk))
        sec["end"] = n
        sec["exit"] = st.copy()
        result["sections"].append(sec)

    # does the line after each section start with a travel?
    for sec in result["sections"]:
        s2 = sec["exit"].copy()
        sec["next_travel"] = False
        for j in range(sec["end"], min(n, sec["end"] + 400)):
            kind, _ = step(s2, lines[j], S.retract)
            if kind in ("travel",):
                sec["next_travel"] = True; break
            if kind in ("ext", "wipe"):
                break

    # classify chunks
    hulls = [hull(o["pts"]) for o in objs]
    for o, h in zip(objs, hulls):
        o["hull"] = h
    for sec in result["sections"]:
        for kind, it in sec["items"]:
            if kind != "chunk":
                continue
            pts = it["pts"]
            step_n = max(1, len(pts) // 200)
            sample = pts[::step_n] + [pts[-1]]
            owner, worst = None, 0.0
            for (px, py) in sample:
                best_k, best_d = None, float("inf")
                for k, h in enumerate(hulls):
                    if not h:
                        continue
                    dd = hull_dist(h, px, py)
                    if dd < best_d:
                        best_k, best_d = k, dd
                if owner is None:
                    owner = best_k
                if best_k != owner:
                    owner = -1
                    break
                worst = max(worst, best_d)
            if owner is None or owner < 0 or worst > S.max_dist:
                it["owner"] = None
            else:
                it["owner"] = owner
            result["chunks"].append(it)
    return result


# ---------------------------------------------------------------- rewrite
def rewrite(lines, A):
    S = A["settings"]
    objs = A["objects"]
    per_obj = {k: [] for k in range(len(objs))}
    width = None
    for sec in A["sections"]:
        width = width or sec["width"]
        for kind, it in sec["items"]:
            if kind == "chunk" and it["owner"]:
                per_obj[it["owner"]].append(it)
    moved = sum(len(v) for v in per_obj.values())
    if moved == 0:
        return None
    # chunks that already belong to object 0 and sit at its start stay in place
    sec_at = {s["start"]: s for s in A["sections"]}
    ins_at = {}
    for k, o in enumerate(objs):
        if per_obj[k]:
            if o["ins"] is None:
                raise SeqBrimError("Could not find where %s starts printing." % o["name"])
            ins_at[o["ins"]["line"]] = k

    out = []
    i, n = 0, len(lines)
    tag = "; seqbrim %s:" % VERSION
    while i < n:
        if i in sec_at:
            sec = sec_at[i]
            out.append(lines[i])  # the ;TYPE:Skirt/Brim line
            if sec["width"]:
                out.append(sec["width"])
            out.append(tag + " brim loops for later objects were moved out of here")
            em = Emitter(sec["entry"], S)
            for kind, it in sec["items"]:
                if kind == "line":
                    em.w(it)
                elif not it["owner"]:
                    em.chunk(it)  # skirt, shared loops and object 1's own brim stay
            em.restore(sec["exit"], move=not sec["next_travel"])
            out.extend(em.out)
            i = sec["end"]
            continue
        if i in ins_at:
            k = ins_at[i]
            o = objs[k]
            ins = o["ins"]
            out.append(tag + " brim for %s" % o["name"])
            out.append(";TYPE:" + BRIM)
            if width:
                out.append(width)
            em = Emitter(ins["state"], S)
            for ch in per_obj[k]:
                em.chunk(ch)
            em.restore(ins["state"], move=True)
            out.extend(em.out)
            out.append(tag + " end of brim for %s" % o["name"])
            for key in ("type", "width", "height"):
                if ins[key]:
                    out.append(ins[key])
        out.append(lines[i])
        i += 1
    return out


def report(A):
    objs = A["objects"]
    rows = []
    for k, o in enumerate(objs):
        ch = [c for c in A["chunks"] if c.get("owner") == k]
        rows.append((o["name"], len(ch), sum(c["e"] for c in ch)))
    kept = [c for c in A["chunks"] if c.get("owner") is None]
    return rows, kept


def process_text(text, tolerance=1.5):
    lines = text.split("\n")
    trailing = lines and lines[-1] == ""
    if trailing:
        lines.pop()
    lines = [l[:-1] if l.endswith("\r") else l for l in lines]
    A = analyze(lines, tolerance)
    if not A["sequential"]:
        return None, A
    out = rewrite(lines, A)
    if out is None:
        return None, A
    return "\n".join(out) + ("\n" if trailing else ""), A


def main(argv=None):
    ap = argparse.ArgumentParser(description="Print each object's brim right before that object "
                                             "in sequential PrusaSlicer G-code.")
    ap.add_argument("input")
    ap.add_argument("-o", "--output", help="write here instead of rewriting the input in place")
    ap.add_argument("--tolerance", type=float, default=1.5,
                    help="extra mm beyond brim width a loop may sit from its object (default 1.5)")
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    a = ap.parse_args(argv)

    with open(a.input, "rb") as fh:
        raw = fh.read()
    if raw[:4] == b"GCDE":
        print("seqbrim: binary G-code is not supported. Turn off Printer Settings > General > "
              "Binary G-code.", file=sys.stderr)
        return 1
    text = raw.decode("utf-8", errors="surrogateescape")
    try:
        new, A = process_text(text, a.tolerance)
    except SeqBrimError as e:
        print("seqbrim: %s" % e, file=sys.stderr)
        return 1
    if not A["sequential"]:
        print("seqbrim: only one object start found (not a sequential print). File left unchanged.")
        return 0
    rows, kept = report(A)
    for name, nch, e in rows:
        print("  %-30s %3d brim loops  %7.1f mm filament" % (name[:30], nch, e))
    if kept:
        print("  %-30s %3d loop%s (skirt or shared brim) left at the start"
              % ("not moved", len(kept), "" if len(kept) == 1 else "s"))
    if new is None:
        print("seqbrim: nothing to move. File left unchanged.")
        return 0
    if a.dry_run:
        return 0
    dest = a.output or a.input
    with open(dest, "wb") as fh:
        fh.write(new.encode("utf-8", errors="surrogateescape"))
    print("seqbrim: wrote %s" % dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
