// seqbrim core: JS port of seqbrim.py (keep the two in step)
//
// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 André Costa (dphacks.com)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program (see the LICENSE file).  If not, see
// <https://www.gnu.org/licenses/>.
const SEQBRIM = (() => {
  const VERSION = "1.0", BRIM = "Skirt/Brim";
  class SeqBrimError extends Error {}

  function readConfig(lines) {
    const cfg = {}, pat = /^;\s*([A-Za-z0-9_]+)\s*=\s*(.*)$/;
    const n = lines.length;
    for (let i = n - 1; i > Math.max(-1, n - 4000); i--) {
      const m = pat.exec(lines[i]);
      if (m && !(m[1] in cfg)) cfg[m[1]] = m[2].trim();
    }
    return cfg;
  }
  function num(cfg, key, def) {
    let v = cfg[key];
    if (v == null) return def;
    v = v.split(",")[0].trim().replace(/%+$/, "");
    const x = Number(v);
    return v === "" || isNaN(x) ? def : x;
  }
  function settings(cfg, tolerance) {
    const S = {};
    S.retract = num(cfg, "retract_length", 0.8);
    S.retract_speed = num(cfg, "retract_speed", 35) * 60;
    const d = num(cfg, "deretract_speed", 0);
    S.deretract_speed = (d > 0 ? d : num(cfg, "retract_speed", 35)) * 60;
    S.retract_before = num(cfg, "retract_before_travel", 2);
    S.lift = num(cfg, "retract_lift", 0);
    S.travel = num(cfg, "travel_speed", 150) * 60;
    const tz = num(cfg, "travel_speed_z", 0);
    S.travel_z = (tz > 0 ? tz : 12) * 60;
    S.fw = num(cfg, "use_firmware_retraction", 0) > 0;
    S.brim_width = num(cfg, "brim_width", 10);
    S.brim_sep = num(cfg, "brim_separation", 0);
    S.tolerance = tolerance;
    S.max_dist = S.brim_width + S.brim_sep + tolerance;
    return S;
  }
  const newSt = () => ({ x: 0, y: 0, z: 0, e: 0, f: 1200, R: 0, erel: false, xyzrel: false });
  const copy = s => ({ ...s });
  function codeOf(line) {
    const i = line.indexOf(";");
    return (i < 0 ? line : line.slice(0, i)).trim();
  }
  function gparams(code) {
    const p = {}, t = code.split(/\s+/);
    for (let k = 1; k < t.length; k++) {
      const s = t[k];
      if (s.length > 1) {
        const v = Number(s.slice(1));
        if (!isNaN(v)) p[s[0].toUpperCase()] = v;
      }
    }
    return p;
  }
  function step(st, line, rl) {
    const c = codeOf(line);
    if (!c) return [null, 0];
    const cmd = c.split(/\s+/, 1)[0].toUpperCase();
    if (cmd === "G0" || cmd === "G1" || cmd === "G2" || cmd === "G3") {
      const p = gparams(c), ox = st.x, oy = st.y, oz = st.z;
      if ("X" in p) st.x = st.xyzrel ? st.x + p.X : p.X;
      if ("Y" in p) st.y = st.xyzrel ? st.y + p.Y : p.Y;
      if ("Z" in p) st.z = st.xyzrel ? st.z + p.Z : p.Z;
      let d = 0;
      if ("E" in p) {
        if (st.erel) { d = p.E; st.e += d; } else { d = p.E - st.e; st.e = p.E; }
      }
      if ("F" in p) st.f = p.F;
      const moved = cmd === "G2" || cmd === "G3" || st.x !== ox || st.y !== oy;
      if (moved && d > 1e-9) return ["ext", d];
      if (d < -1e-9) { st.R -= d; return [moved ? "wipe" : "retract", d]; }
      if (d > 1e-9) { st.R = Math.max(0, st.R - d); return ["unretract", d]; }
      if (moved) return ["travel", 0];
      if (st.z !== oz) return ["z", 0];
      return ["f", 0];
    }
    if (cmd === "G92") {
      const p = gparams(c);
      if ("E" in p) st.e = p.E;
      if ("X" in p) st.x = p.X;
      if ("Y" in p) st.y = p.Y;
      if ("Z" in p) st.z = p.Z;
      if (!Object.keys(p).length) st.e = 0;
      return ["other", 0];
    }
    if (cmd === "G10") { st.R = rl > 0 ? rl : 1; return ["retract", 0]; }
    if (cmd === "G11") { st.R = 0; return ["unretract", 0]; }
    if (cmd === "M82") st.erel = false;
    else if (cmd === "M83") st.erel = true;
    else if (cmd === "G90") { st.xyzrel = false; st.erel = false; }
    else if (cmd === "G91") { st.xyzrel = true; st.erel = true; }
    return ["other", 0];
  }

  const ARC_STEP = Math.PI / 36; // 5 degrees between points along G2/G3 arcs
  function arcPts(code, x0, y0, x1, y1) {
    const cmd = code ? code.split(/\s+/, 1)[0].toUpperCase() : "";
    if (cmd !== "G2" && cmd !== "G3") return [[x1, y1]];
    const p = gparams(code);
    if (!("I" in p) && !("J" in p)) return [[x1, y1]];
    const cx = x0 + ("I" in p ? p.I : 0), cy = y0 + ("J" in p ? p.J : 0);
    const r = Math.hypot(x0 - cx, y0 - cy), a0 = Math.atan2(y0 - cy, x0 - cx);
    let sweep = Math.atan2(y1 - cy, x1 - cx) - a0;
    if (cmd === "G3") { if (sweep <= 1e-9) sweep += 2 * Math.PI; }
    else if (sweep >= -1e-9) sweep -= 2 * Math.PI;
    const n = Math.max(1, Math.ceil(Math.abs(sweep) / ARC_STEP)), out = [];
    for (let k = 1; k < n; k++) {
      const a = a0 + sweep * k / n;
      out.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
    }
    out.push([x1, y1]);
    return out;
  }

  function hull(points) {
    const seen = new Set(), pts = [];
    for (const [x, y] of points) {
      const a = Math.round(x * 1000) / 1000, b = Math.round(y * 1000) / 1000, k = a + "," + b;
      if (!seen.has(k)) { seen.add(k); pts.push([a, b]); }
    }
    pts.sort((p, q) => p[0] - q[0] || p[1] - q[1]);
    if (pts.length <= 2) return pts;
    const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lo = [], hi = [];
    for (const p of pts) { while (lo.length >= 2 && cross(lo[lo.length - 2], lo[lo.length - 1], p) <= 0) lo.pop(); lo.push(p); }
    for (let i = pts.length - 1; i >= 0; i--) { const p = pts[i]; while (hi.length >= 2 && cross(hi[hi.length - 2], hi[hi.length - 1], p) <= 0) hi.pop(); hi.push(p); }
    return lo.slice(0, -1).concat(hi.slice(0, -1));
  }
  function segDist(px, py, ax, ay, bx, by) {
    const dx = bx - ax, dy = by - ay, L = dx * dx + dy * dy;
    const t = L === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L));
    return Math.hypot(px - ax - t * dx, py - ay - t * dy);
  }
  function hullDist(h, px, py) {
    const n = h.length;
    if (!n) return Infinity;
    if (n === 1) return Math.hypot(px - h[0][0], py - h[0][1]);
    let inside = n >= 3, best = Infinity;
    for (let i = 0; i < n; i++) {
      const [ax, ay] = h[i], [bx, by] = h[(i + 1) % n];
      if ((bx - ax) * (py - ay) - (by - ay) * (px - ax) < 0) inside = false;
      best = Math.min(best, segDist(px, py, ax, ay, bx, by));
    }
    return inside ? 0 : best;
  }
  function fmt(v) {
    let s = v.toFixed(5).replace(/0+$/, "").replace(/\.$/, "");
    if (s === "-0" || s === "") s = "0";
    if (s.startsWith("0.")) s = s.slice(1);
    else if (s.startsWith("-0.")) s = "-" + s.slice(2);
    return s;
  }
  const setE = (code, val) => code.replace(/(\s)[Ee]-?[0-9.]+/, (m, sp) => sp + "E" + fmt(val));

  class Emitter {
    constructor(st, S) { this.s = copy(st); this.c = S; this.out = []; }
    w(l) { this.out.push(l); }
    eMove(delta, speed) {
      const s = this.s; s.e += delta;
      this.w("G1 E" + fmt(s.erel ? delta : s.e) + " F" + fmt(speed)); s.f = speed;
    }
    setR(target) {
      const c = this.c, s = this.s;
      if (c.fw) {
        if (target > 0 && s.R <= 0) { this.w("G10"); s.R = c.retract > 0 ? c.retract : 1; }
        else if (target <= 0 && s.R > 0) { this.w("G11"); s.R = 0; }
        return;
      }
      const diff = target - s.R;
      if (Math.abs(diff) > 1e-6) { this.eMove(-diff, diff > 0 ? c.retract_speed : c.deretract_speed); s.R = target; }
    }
    goto(x, y, z, R) {
      const c = this.c, s = this.s, dist = Math.hypot(x - s.x, y - s.y);
      if (dist > 1e-3) {
        if (dist >= c.retract_before && c.retract > 0 && s.R < c.retract) this.setR(c.retract);
        if (c.lift > 0 && s.R > 0 && dist >= c.retract_before) {
          s.z += c.lift; this.w("G1 Z" + fmt(s.z) + " F" + fmt(c.travel_z));
        }
        this.w("G1 X" + fmt(x) + " Y" + fmt(y) + " F" + fmt(c.travel));
        s.x = x; s.y = y; s.f = c.travel;
      }
      if (Math.abs(s.z - z) > 1e-5) { this.w("G1 Z" + fmt(z) + " F" + fmt(c.travel_z)); s.z = z; s.f = c.travel_z; }
      this.setR(R);
    }
    chunk(ch) {
      this.goto(ch.x0, ch.y0, ch.z, 0);
      const s = this.s;
      for (const [code, f, hasf, d, x, y] of ch.moves) {
        if (!hasf && Math.abs(s.f - f) > 1e-6) this.w("G1 F" + fmt(f));
        s.e += d;
        this.w(s.erel ? code : setE(code, s.e));
        s.x = x; s.y = y; s.f = f;
      }
    }
    restore(t, move = true) {
      const s = this.s;
      if (move) this.goto(t.x, t.y, t.z, t.R);
      else {
        if (Math.abs(s.z - t.z) > 1e-5) { this.w("G1 Z" + fmt(t.z) + " F" + fmt(this.c.travel_z)); s.z = t.z; }
        this.setR(t.R);
      }
      if (!s.erel && Math.abs(s.e - t.e) > 1e-9) { this.w("G92 E" + fmt(t.e)); s.e = t.e; }
      if (Math.abs(s.f - t.f) > 1e-6) { this.w("G1 F" + fmt(t.f)); s.f = t.f; }
    }
  }

  const NAME_PATS = [
    /^;\s*printing object (.+?)(?: id:\d+.*)?$/,
    /^EXCLUDE_OBJECT_START\s+NAME="?([^"\s]+)/,
    /^M486\s+S\d+\s+A"?([^"]+)/,
  ];
  const SKIP_COMMENT = [";WIDTH:", ";HEIGHT:", ";WIPE_START", ";WIPE_END", ";TYPE:"];

  function analyze(lines, tolerance = 1.5) {
    if (lines.length && lines[0].startsWith("GCDE"))
      throw new SeqBrimError("This is binary G-code (.bgcode). Turn off Binary G-code in Printer Settings > General and export again.");
    const cfg = readConfig(lines), S = settings(cfg, tolerance), n = lines.length;
    const layers = [];
    let pending = null;
    for (let i = 0; i < n; i++) {
      const ln = lines[i];
      if (ln[0] !== ";") continue;
      if (ln.startsWith(";LAYER_CHANGE")) pending = i;
      else if (ln.startsWith(";Z:")) {
        const z = Number(ln.slice(3).trim());
        if (ln.slice(3).trim() === "" || isNaN(z)) continue;
        layers.push([pending !== null ? pending : i, z]); pending = null;
      }
    }
    if (!layers.length) throw new SeqBrimError("No ;LAYER_CHANGE / ;Z: markers found. Is this PrusaSlicer G-code?");
    const starts = [0];
    for (let k = 1; k < layers.length; k++) if (layers[k][1] < layers[k - 1][1] - 1e-3) starts.push(k);
    const objs = starts.map((li, j) => {
      const nxt = j + 1 < starts.length ? layers[starts[j + 1]][0] : n;
      const fl = li + 1 < layers.length ? layers[li + 1][0] : n;
      return { index: j, start: layers[li][0], end: nxt, fl_end: Math.min(fl, nxt), z: layers[li][1], name: null, pts: [], ins: null };
    });
    for (const o of objs) {
      for (let i = o.start; i < o.end && !o.name; i++) {
        const ln = lines[i], c0 = ln[0];
        if (c0 === ";" || c0 === "E" || c0 === "M") {
          const t = ln.trim();
          for (const p of NAME_PATS) { const m = p.exec(t); if (m) { o.name = m[1].trim(); break; } }
        }
      }
      if (!o.name) o.name = "Object " + (o.index + 1);
    }
    const A = { settings: S, cfg, objects: objs, sections: [], chunks: [], sequential: objs.length >= 2 };
    if (objs.length < 2) return A;

    const st = newSt();
    let typ = null, typeLine = null, widthLine = null, heightLine = null, oi = 0, sec = null, chunk = null;
    const o0 = objs[0];
    const push = () => { if (chunk) { sec.items.push(["chunk", chunk]); chunk = null; } };
    for (let i = 0; i < n; i++) {
      const ln = lines[i];
      while (oi + 1 < objs.length && i >= objs[oi + 1].start) oi++;
      const o = objs[oi], inFl = o.start <= i && i < o.fl_end;
      if (sec && (i >= o0.fl_end || (ln.startsWith(";TYPE:") && ln.slice(6).trim() !== BRIM))) {
        push(); sec.end = i; sec.exit = copy(st); A.sections.push(sec); sec = null;
      }
      if (ln.startsWith(";TYPE:")) {
        typ = ln.slice(6).trim(); typeLine = ln;
        if (typ === BRIM && inFl && oi === 0 && !sec) sec = { start: i, entry: copy(st), items: [], width: null };
      }
      if (ln.startsWith(";WIDTH:")) { widthLine = ln; if (sec && sec.width === null) sec.width = ln; }
      else if (ln.startsWith(";HEIGHT:")) heightLine = ln;

      const before = inFl || sec ? copy(st) : null;
      const [kind, d] = step(st, ln, S.retract);

      if (sec && i > sec.start) {
        if (kind === "ext") {
          if (!chunk) chunk = { x0: before.x, y0: before.y, z: before.z, moves: [], pts: [[before.x, before.y]], len: 0, e: 0 };
          const code = codeOf(ln), hasf = /\s[Ff][0-9.]/.test(" " + code);
          chunk.moves.push([code, st.f, hasf, d, st.x, st.y]);
          let px = before.x, py = before.y;
          for (const q of arcPts(code, before.x, before.y, st.x, st.y)) {
            chunk.pts.push(q);
            chunk.len += Math.hypot(q[0] - px, q[1] - py);
            px = q[0]; py = q[1];
          }
          chunk.e += d;
        } else if (kind === "travel" || kind === "retract" || kind === "unretract" || kind === "wipe" || kind === "z" ||
          (kind === "other" && /^(G92|G10|G11)/.test(codeOf(ln).toUpperCase()))) {
          push();
        } else if (kind === "f") {
        } else {
          const s = ln.trim();
          if (!s || SKIP_COMMENT.some(p => s.startsWith(p))) {
          } else if (codeOf(ln).split(/\s+/, 1)[0].toUpperCase() === "M73") {
            // progress update: it stays at the start and does not split the loop
            sec.items.push(["line", ln]);
          } else { push(); sec.items.push(["line", ln]); }
        }
        continue;
      }
      if (inFl && kind === "ext" && typ !== BRIM) {
        o.pts.push([before.x, before.y], ...arcPts(codeOf(ln), before.x, before.y, st.x, st.y));
        if (!o.ins) o.ins = { line: i, state: before, type: typeLine, width: widthLine, height: heightLine };
      }
    }
    if (sec) { push(); sec.end = n; sec.exit = copy(st); A.sections.push(sec); }

    for (const s of A.sections) {
      const s2 = copy(s.exit);
      s.next_travel = false;
      for (let j = s.end; j < Math.min(n, s.end + 400); j++) {
        const [k] = step(s2, lines[j], S.retract);
        if (k === "travel") { s.next_travel = true; break; }
        if (k === "ext" || k === "wipe") break;
      }
    }
    const hulls = objs.map(o => hull(o.pts));
    objs.forEach((o, k) => (o.hull = hulls[k]));
    for (const s of A.sections) for (const [kind, it] of s.items) {
      if (kind !== "chunk") continue;
      const pts = it.pts, sn = Math.max(1, Math.floor(pts.length / 200));
      const sample = [];
      for (let q = 0; q < pts.length; q += sn) sample.push(pts[q]);
      sample.push(pts[pts.length - 1]);
      let owner = null, worst = 0;
      for (const [px, py] of sample) {
        let bk = null, bd = Infinity;
        hulls.forEach((h, k) => { if (!h.length) return; const dd = hullDist(h, px, py); if (dd < bd) { bk = k; bd = dd; } });
        if (owner === null) owner = bk;
        if (bk !== owner) { owner = -1; break; }
        worst = Math.max(worst, bd);
      }
      it.owner = owner === null || owner < 0 || worst > S.max_dist ? null : owner;
      A.chunks.push(it);
    }
    return A;
  }

  function rewrite(lines, A) {
    const S = A.settings, objs = A.objects, per = objs.map(() => []);
    let width = null;
    for (const s of A.sections) {
      width = width || s.width;
      for (const [k, it] of s.items) if (k === "chunk" && it.owner) per[it.owner].push(it);
    }
    if (!per.some(v => v.length)) return null;
    const secAt = new Map(A.sections.map(s => [s.start, s])), insAt = new Map();
    objs.forEach((o, k) => {
      if (per[k].length) {
        if (!o.ins) throw new SeqBrimError("Could not find where " + o.name + " starts printing.");
        insAt.set(o.ins.line, k);
      }
    });
    const out = [], n = lines.length, tag = "; seqbrim " + VERSION + ":";
    let i = 0;
    while (i < n) {
      if (secAt.has(i)) {
        const s = secAt.get(i);
        out.push(lines[i]);
        if (s.width) out.push(s.width);
        out.push(tag + " brim loops for later objects were moved out of here");
        const em = new Emitter(s.entry, S);
        for (const [k, it] of s.items) {
          if (k === "line") em.w(it);
          else if (!it.owner) em.chunk(it);
        }
        em.restore(s.exit, !s.next_travel);
        for (const l of em.out) out.push(l);
        i = s.end;
        continue;
      }
      if (insAt.has(i)) {
        const k = insAt.get(i), o = objs[k], ins = o.ins;
        out.push(tag + " brim for " + o.name, ";TYPE:" + BRIM);
        if (width) out.push(width);
        const em = new Emitter(ins.state, S);
        for (const ch of per[k]) em.chunk(ch);
        em.restore(ins.state, true);
        for (const l of em.out) out.push(l);
        out.push(tag + " end of brim for " + o.name);
        for (const key of ["type", "width", "height"]) if (ins[key]) out.push(ins[key]);
      }
      out.push(lines[i]);
      i++;
    }
    return out;
  }

  function processText(text, tolerance = 1.5) {
    let lines = text.split("\n");
    const trailing = lines.length && lines[lines.length - 1] === "";
    if (trailing) lines.pop();
    lines = lines.map(l => (l.endsWith("\r") ? l.slice(0, -1) : l));
    const A = analyze(lines, tolerance);
    if (!A.sequential) return { out: null, A };
    const out = rewrite(lines, A);
    return { out: out ? out.join("\n") + (trailing ? "\n" : "") : null, A };
  }
  return { processText, SeqBrimError, VERSION };
})();
if (typeof module !== "undefined") module.exports = SEQBRIM;
