#!/usr/bin/env python3
"""Team Areas & Daily Settlement Plan map - reusable A3 landscape producer.

Usage: make_team_map.py CONFIG.json TEAM_MAP_ID OUT_DIR
Everything state-specific comes from the config and the workbook; nothing is hardcoded.
"""
import sys, json, re, math, datetime, warnings
import numpy as np, pandas as pd, geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import FancyBboxPatch, Rectangle, Circle, Polygon as MplPoly
from matplotlib.path import Path
from matplotlib.transforms import ScaledTranslation
from matplotlib.offsetbox import AnnotationBbox, VPacker, TextArea
from shapely.geometry import box, Point
from PIL import Image

warnings.filterwarnings("ignore")
from matplotlib import font_manager as _fm
import glob as _glob
for _f in _glob.glob("/usr/share/fonts/**/Inter*.*tf", recursive=True) + _glob.glob("/usr/local/share/fonts/**/Inter*.*tf", recursive=True):
    try:
        _fm.fontManager.addfont(_f)
    except Exception:
        pass
plt.rcParams["font.family"] = ["Inter", "DejaVu Sans"]
plt.rcParams["pdf.fonttype"] = 42

PW, PH = 420.0, 297.0                      # A3 landscape, mm
MAP = (8.0, 27.0, 298.0, 233.0)            # map frame x, y, w, h (mm)
COL = (312.0, 100.0)                       # right column x, w (mm)
NAVY, INK, MUTE, RULE = "#131c2e", "#111827", "#6b7280", "#d9dce1"
GREEN_BAR = "#0b6b3a"
DAY_COL = {1: "#1d4ed8", 2: "#d97706", 3: "#6d28d9", 4: "#0f766e", 5: "#be185d", 6: "#475569", 7: "#92400e"}
ACC = {"fully accessible": ("#19e619", "o", "Fully accessible"),
       "partially accessible": ("#ffe500", "s", "Partially accessible"),
       "inaccessible": ("#ff2d2d", "^", "Inaccessible")}
POI = {"health": "Health facility", "school": "School", "mosque": "Mosque", "church": "Church", "market": "Market"}
ROAD = {"Major Road": ("#b9893c", 2.6, "#f6d98a", 1.6, "Major road"),
        "Tertiary Road": ("#a9a294", 1.9, "#ffffff", 1.1, "Tertiary road"),
        "Residential Road": ("#c9c4b8", 0.7, None, 0, "Local road / track")}
mm = lambda v: v / 25.4 * 72               # mm -> points
norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())


def parse_days(v):
    return sorted({int(x) for x in re.findall(r"\d+", str(v))})


def day_text(days):
    if len(days) == 1:
        return f"Day {days[0]}"
    if days == list(range(days[0], days[-1] + 1)):
        return f"Days {days[0]}–{days[-1]}"
    return "Days " + ", ".join(map(str, days))


def day_short(days):
    if len(days) == 1:
        return str(days[0])
    if days == list(range(days[0], days[-1] + 1)):
        return f"{days[0]}–{days[-1]}"
    return ",".join(map(str, days))


# ---------------------------------------------------------------- data
def load_workbook(cfg):
    F = cfg["fields"]
    return pd.read_excel(cfg["workbook"], sheet_name=cfg["sheet"], dtype={F["team"]: str})


def load_context(cfg):
    """Load the workbook and all layers once (WGS84) for batch production."""
    ctx = {"df": load_workbook(cfg), "layers": {}}
    st = ctx["df"][ctx["df"][cfg["fields"]["state"]].map(norm) == norm(cfg["state"])]
    F = cfg["fields"]
    ok = st[(st[F["lat"]] != 0) & (st[F["lon"]] != 0)]
    bb = (ok[F["lon"]].min() - 0.3, ok[F["lat"]].min() - 0.3, ok[F["lon"]].max() + 0.3, ok[F["lat"]].max() + 0.3)
    wc = cfg["layers"]["ward"]
    W = gpd.read_file(wc["path"])
    ctx["W"] = W[W[wc["state_field"]].map(norm) == norm(cfg["state"])]
    for k, lc in cfg["layers"].items():
        if k == "ward":
            continue
        try:
            g = gpd.read_file(lc["path"], bbox=bb)
            g = g[~g.geometry.is_empty & g.geometry.notna()].reset_index(drop=True)
            g.sindex
            ctx["layers"][k] = g
        except Exception as e:
            ctx["layers"][k] = e
    return ctx


def load_team(cfg, team_id, ctx=None):
    F = cfg["fields"]
    df = ctx["df"] if ctx else load_workbook(cfg)
    t = df[df[F["team_map_id"]] == team_id].copy()
    if t.empty:
        raise ValueError(f"Team {team_id} not found in workbook")
    t = t.rename(columns={v: k for k, v in F.items() if v})
    t["team"] = [v if isinstance(v, str) and v.strip() and v.lower() != "nan" else (str(m).rsplit("_", 1)[-1].strip() or "Unassigned") for v, m in zip(t["team"], t["team_map_id"])]
    t["days"] = t["day"].map(parse_days)
    t["acc_key"] = t["access"].astype(str).str.strip().str.lower()
    t["row_order"] = range(len(t))
    return t


def utm_epsg(lon, lat):
    return (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1


def read_layer(path, bbox_ll, crs, cols=None):
    g = gpd.read_file(path, bbox=bbox_ll, columns=cols)
    g = g[~g.geometry.is_empty & g.geometry.notna()]
    return g.to_crs(crs)


# ---------------------------------------------------------------- symbols
def flag_path():
    v = [(-0.25, -1), (-0.25, 1), (0.9, 0.55), (-0.05, 0.1), (-0.05, -1), (-0.25, -1)]
    return Path(v, [1, 2, 2, 2, 2, 79])


def crescent_path():
    o = Path.unit_circle()
    i = Path.unit_circle()
    iv = i.vertices * 0.78 + np.array([0.38, 0.12])
    return Path(np.vstack([o.vertices, iv[::-1]]), np.concatenate([o.codes, i.codes]))


def church_path():
    v = [(-0.9, -1), (-0.9, 0.0), (-0.2, 0.45), (-0.2, 0.7), (-0.45, 0.7), (-0.45, 0.95), (-0.2, 0.95), (-0.2, 1.3),
         (0.2, 1.3), (0.2, 0.95), (0.45, 0.95), (0.45, 0.7), (0.2, 0.7), (0.2, 0.45), (0.9, 0.0), (0.9, -1), (-0.9, -1)]
    return Path(v, [1] + [2] * 15 + [79])


def draw_poi(ax, xs, ys, kind, size=9.0, z=6, tr=None):
    kw = dict(linestyle="none", zorder=z, clip_on=True)
    if tr is not None:
        kw["transform"] = tr
    if kind == "health":
        ax.plot(xs, ys, marker="o", ms=size, mfc="white", mec="#c81e3a", mew=1.5, **kw)
        ax.plot(xs, ys, marker="P", ms=size * 0.62, mfc="#c81e3a", mec="none", **kw)
    elif kind == "school":
        ax.plot(xs, ys, marker=flag_path(), ms=size * 1.15, mfc="#7c3aed", mec="white", mew=0.5, **kw)
    elif kind == "mosque":
        ax.plot(xs, ys, marker=crescent_path(), ms=size * 0.95, mfc="#0f8a5f", mec="white", mew=0.4, **kw)
    elif kind == "church":
        ax.plot(xs, ys, marker=church_path(), ms=size * 1.1, mfc="#8b5cf6", mec="white", mew=0.5, **kw)
    elif kind == "market":
        ax.plot(xs, ys, marker="D", ms=size * 0.85, mfc="#8a6a2f", mec="white", mew=0.6, **kw)
        ax.plot(xs, ys, marker="_", ms=size * 0.55, mec="white", mew=1.6, **kw)


def draw_day_marker(ax, x, y, days, ms=17.5, z=20, tr=None, fs=8.5):
    tr = tr or ax.transData
    kw = dict(linestyle="none", transform=tr, zorder=z, clip_on=False)
    ax.plot([x], [y], marker="o", ms=ms + 3.0, mfc="white", mec="none", **kw)
    if len(days) == 1:
        ax.plot([x], [y], marker="o", ms=ms, mfc=DAY_COL.get(days[0], "#334155"), mec="none", **kw)
    else:
        n = len(days)
        for i, d in enumerate(days):
            a0 = 90 - (i + 1) * 360 / n
            ax.plot([x], [y], marker=Path.wedge(a0, a0 + 360 / n), ms=ms, mfc=DAY_COL.get(d, "#334155"), mec="none", **kw)
        ax.plot([x], [y], marker="o", ms=ms * 0.66, mfc=INK, mec="none", **kw)
    s = day_short(days)
    ax.text(x, y, s, transform=tr, ha="center", va="center_baseline", color="white", weight="bold",
            fontsize=fs if len(s) == 1 else fs * (0.74 if len(s) <= 3 else 0.5), zorder=z + 1, clip_on=False)


def draw_access(ax, x, y, key, ms=7.5, z=22, tr=None):
    c, m, _ = ACC.get(key, ("#9ca3af", "X", ""))
    ax.plot([x], [y], marker=m, ms=ms if m != "s" else ms * 0.9, mfc=c, mec="black", mew=0.9, linestyle="none",
            transform=tr or ax.transData, zorder=z, clip_on=False)


# ---------------------------------------------------------------- routing (computed, straight line)
def group_key(days):
    return (days[0], len(days), tuple(days))


def _group_paths(D, idx):
    """Best open path through idx for each (first, last) pair. Exact for <=7 points, 2-opt heuristic above."""
    import itertools
    n = len(idx)
    if n == 1:
        return {(idx[0], idx[0]): (0.0, [idx[0]])}
    out = {}
    if n <= 7:
        for perm in itertools.permutations(idx):
            c = sum(D[perm[i]][perm[i + 1]] for i in range(n - 1))
            k = (perm[0], perm[-1])
            if k not in out or c < out[k][0]:
                out[k] = (c, list(perm))
        return out
    for s0 in idx:
        path = [s0]; rem = [i for i in idx if i != s0]
        while rem:
            j = min(rem, key=lambda k: D[path[-1]][k]); path.append(j); rem.remove(j)
        improved = True
        while improved:
            improved = False
            for a in range(1, n - 1):
                for b in range(a + 1, n):
                    new = path[:a] + path[a:b + 1][::-1] + path[b + 1:]
                    if sum(D[new[i]][new[i + 1]] for i in range(n - 1)) + 1e-9 < sum(D[path[i]][path[i + 1]] for i in range(n - 1)):
                        path, improved = new, True
        c = sum(D[path[i]][path[i + 1]] for i in range(n - 1))
        k = (path[0], path[-1])
        if k not in out or c < out[k][0]:
            out[k] = (c, path)
    return out


def compute_route(xs, ys, days_list):
    """Shortest straight-line path visiting each day group in day order, chained from day to day."""
    n = len(xs)
    D = [[math.hypot(xs[i] - xs[j], ys[i] - ys[j]) for j in range(n)] for i in range(n)]
    groups = {}
    for i, d in enumerate(days_list):
        groups.setdefault(group_key(d), []).append(i)
    best = None
    for k in sorted(groups):
        gp = _group_paths(D, groups[k]); nb = {}
        for (f, l), (c, path) in gp.items():
            if best is None:
                cand = (c, path)
            else:
                pl, (pc, pp) = min(best.items(), key=lambda kv: kv[1][0] + D[kv[0]][f])
                cand = (pc + D[pl][f] + c, pp + path)
            if l not in nb or cand[0] < nb[l][0]:
                nb[l] = cand
        best = nb
    total, path = min(best.values(), key=lambda v: v[0])
    legs = [(path[i], path[i + 1], D[path[i]][path[i + 1]] / 1000.0) for i in range(len(path) - 1)]
    return path, legs


def draw_tracks(ax, fig, legs, pxmm, label_min_mm=9.0, labels=True):
    """legs: (x0, y0, x1, y1, km, colour). Returns pixel rects of distance pills."""
    from matplotlib.patches import FancyArrowPatch
    rects = []; RAD = 0.07
    for x0, y0, x1, y1, km, col in legs:
        p0 = ax.transData.transform((x0, y0)); p1 = ax.transData.transform((x1, y1))
        Lpx = math.hypot(*(p1 - p0))
        if Lpx < 2.2 * pxmm:
            continue
        for lw, c, z, ls in ((4.2, "white", 14, "-"), (2.0, col, 15, (0, (3.2, 1.8)))):
            ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), connectionstyle=f"arc3,rad={RAD}", arrowstyle="-|>" if c != "white" else "-",
                                         mutation_scale=11, lw=lw, color=c, linestyle=ls, shrinkA=5, shrinkB=7, zorder=z, alpha=0.95 if c != "white" else 0.75))
        if labels and Lpx >= label_min_mm * pxmm:
            cx = (p0[0] + p1[0]) / 2 + RAD * (p1[1] - p0[1]); cy = (p0[1] + p1[1]) / 2 - RAD * (p1[0] - p0[0])
            mx, my = 0.25 * p0[0] + 0.5 * cx + 0.25 * p1[0], 0.25 * p0[1] + 0.5 * cy + 0.25 * p1[1]
            dx, dy = ax.transData.inverted().transform((mx, my))
            ax.text(dx, dy, f"{km:.1f} km", ha="center", va="center", fontsize=6.6, weight="bold", color=col, zorder=24, clip_on=True,
                    bbox=dict(boxstyle="round,pad=0.32,rounding_size=0.8", fc="white", ec=col, lw=1.1))
            rects.append((mx - 6.5 * pxmm, my - 2.4 * pxmm, mx + 6.5 * pxmm, my + 2.4 * pxmm))
    return rects


def endpoint_tag(ax, x, y, txt):
    ax.annotate(txt, (x, y), xytext=(-7.5, -17), textcoords="offset points", ha="center", va="center", color="white", fontsize=5.6, weight="bold",
                zorder=27, bbox=dict(boxstyle="round,pad=0.35,rounding_size=0.5", fc=INK, ec="none"), annotation_clip=True)


# ---------------------------------------------------------------- label placement
def overlap(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0]); h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def seg_hits(p, q, r):
    x0, y0, x1, y1 = r
    for t in np.linspace(0.15, 1, 12):
        x, y = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    return False


class Placer:
    """Greedy leader-label placement in display pixels."""
    def __init__(self, ax, fig):
        self.ax, self.fig = ax, fig
        self.r = fig.canvas.get_renderer()
        self.bb = ax.get_window_extent(self.r).extents
        self.hard, self.soft, self.placed = [], [], []
        self.px = fig.dpi / 25.4

    def measure(self, lines):
        w = h = 0
        for s, fs in lines:
            t = self.fig.text(0, 0, s, fontsize=fs, weight="bold")
            e = t.get_window_extent(self.r); t.remove()
            w = max(w, e.width); h += e.height
        pad = 1.5 * self.px
        return w + 2 * pad, h + 2 * pad + 0.9 * self.px * (len(lines) - 1)

    def place(self, pt, lines, dists=(9, 13, 18, 25, 33, 42)):
        w, h = self.measure(lines)
        best = None
        for d in dists:
            for ang in (45, 135, 315, 225, 0, 180, 90, 270, 20, 160, 340, 200, 70, 110, 290, 250):
                a = math.radians(ang); D = d * self.px
                cx = pt[0] + math.cos(a) * (D + w / 2 * abs(math.cos(a)))
                cy = pt[1] + math.sin(a) * (D + h / 2 * abs(math.sin(a)))
                r = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                m = 1.2 * self.px
                if r[0] < self.bb[0] + m or r[1] < self.bb[1] + m or r[2] > self.bb[2] - m or r[3] > self.bb[3] - m:
                    continue
                cost = d * 0.6
                cost += sum(1e6 for o in self.hard if overlap(r, o) > 0)
                cost += sum(1e5 for o in self.placed if overlap(r, o) > 0)
                cost += sum(2e3 for o in self.soft if overlap(r, o) > 0)
                cost += sum(300 for o in self.soft + self.placed if seg_hits(pt, (cx, cy), o))
                if best is None or cost < best[0]:
                    best = (cost, r, (cx, cy))
            if best and best[0] < 50:
                break
        if best is None:
            best = (0, (pt[0], pt[1], pt[0] + w, pt[1] + h), (pt[0] + w / 2, pt[1] + h / 2))
        self.placed.append(best[1])
        off = ((best[2][0] - pt[0]) / self.fig.dpi * 72, (best[2][1] - pt[1]) / self.fig.dpi * 72)
        return off, best[0]


def settlement_label(ax, x, y, name, sub, colour, off, fs=8.6):
    stroke = [pe.withStroke(linewidth=1.9, foreground="#0b0f17")]
    kids = [TextArea(name, textprops=dict(color=colour, fontsize=fs, weight="bold", path_effects=stroke)),
            TextArea(sub, textprops=dict(color=colour, fontsize=fs * 0.8, weight="bold", path_effects=stroke))]
    ab = AnnotationBbox(VPacker(children=kids, align="left", pad=0, sep=1.2), (x, y), xybox=off,
                        xycoords="data", boxcoords="offset points", box_alignment=(0.5, 0.5), pad=0.28,
                        bboxprops=dict(fc="#6b7280", ec="#1f2937", lw=0.8, alpha=0.93),
                        arrowprops=dict(arrowstyle="-", color="#1f2937", lw=0.9, shrinkA=0, shrinkB=3))
    ab.set_zorder(30); ax.add_artist(ab)


# ---------------------------------------------------------------- map drawing
def draw_context(ax, L, ward, ext, inset=False, extra=None):
    x0, y0, x1, y1 = ext
    frame = box(x0, y0, x1, y1)
    ax.set_facecolor("#fbfaf5")
    outside = frame.difference(ward)
    if not outside.is_empty:
        gpd.GeoSeries([outside]).plot(ax=ax, color="#e9e6dc", zorder=1)
    if "waterbody" in L and len(L["waterbody"]):
        L["waterbody"].plot(ax=ax, color="#cfe4f5", edgecolor="#7fb2d9", linewidth=0.6, zorder=2)
    if "waterway" in L and len(L["waterway"]):
        L["waterway"].plot(ax=ax, color="#6fa8d6", linewidth=1.1, zorder=2)
    if "road" in L and len(L["road"]):
        r = L["road"]
        for cls in ("Residential Road", "Tertiary Road", "Major Road"):
            sub = r[r["cls"] == cls]
            if not len(sub):
                continue
            cas, cw, fil, fw, _ = ROAD[cls]
            sub.plot(ax=ax, color=cas, linewidth=cw, zorder=3, capstyle="round")
            if fil:
                sub.plot(ax=ax, color=fil, linewidth=fw, zorder=3.5, capstyle="round")
    if extra:
        if len(extra["adj"]):
            a = extra["adj"][extra["adj"].intersects(frame)]
            if len(a):
                a.boundary.plot(ax=ax, color="#8b9099", linewidth=0.9, zorder=3.8)
        if extra.get("lga") is not None:
            lb = extra["lga"].boundary.intersection(frame.buffer((x1 - x0) * 0.02))
            if not lb.is_empty:
                gpd.GeoSeries([lb]).plot(ax=ax, color="#0b0f17", linewidth=2.8, zorder=4.05)
    gpd.GeoSeries([ward.boundary]).plot(ax=ax, color="#ffffff", linewidth=4.2, zorder=4, alpha=0.8)
    gpd.GeoSeries([ward.boundary]).plot(ax=ax, color="#1f2937", linewidth=1.5, zorder=4.1)
    for k in POI:
        if k in L and len(L[k]):
            draw_poi(ax, L[k].geometry.x.values, L[k].geometry.y.values, k, size=10 if not inset else 11)
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    ax.set_xticks([]); ax.set_yticks([]); ax.set_xlabel(""); ax.set_ylabel("")


def fit_extent(xs, ys, aspect, pad_frac, min_half):
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    hw, hh = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    p = max(hw, hh) * pad_frac
    hw, hh = max(hw + p, min_half), max(hh + p, min_half / aspect)
    if hw / hh < aspect:
        hw = hh * aspect
    else:
        hh = hw / aspect
    return [cx - hw, cy - hh, cx + hw, cy + hh]


def clusters(xs, ys, thr):
    n = len(xs); lab = list(range(n))
    def find(i):
        while lab[i] != i:
            i = lab[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            if math.hypot(xs[i] - xs[j], ys[i] - ys[j]) < thr:
                lab[find(i)] = find(j)
    g = {}
    for i in range(n):
        g.setdefault(find(i), []).append(i)
    return sorted([v for v in g.values() if len(v) > 1], key=len, reverse=True)


def nice_bar(max_m):
    for v in (40000, 20000, 10000, 8000, 4000, 2000, 1000, 800, 400, 200, 100, 40, 20):
        if v <= max_m:
            return v
    return 10


# ---------------------------------------------------------------- page
def build(cfg, team_id, out_dir, ctx=None, png=True, fig_dpi=200):
    t = load_team(cfg, team_id, ctx)
    state, lga, ward_name, team_no = t["state"].iloc[0], t["lga"].iloc[0], t["ward"].iloc[0], t["team"].iloc[0]
    issues = []
    bad = t["lat"].isna() | t["lon"].isna() | (t["lat"] == 0) | (t["lon"] == 0)
    rng = ~bad & ~(t["lat"].between(-90, 90) & t["lon"].between(-180, 180))
    if rng.any():
        issues.append(f"{rng.sum()} settlement(s) with out-of-range coordinates not mapped: " + ", ".join(t.loc[rng, "settlement"].astype(str)))
        bad = bad | rng
    noday = t["days"].map(len) == 0
    if noday.any():
        issues.append(f"{noday.sum()} settlement(s) with no planned day not mapped: " + ", ".join(t.loc[noday, "settlement"].astype(str)))
        bad = bad | noday
    n_workbook, tp_workbook = len(t), int(t["tp"].sum())
    excl_rule = cfg.get("exclude_unlocated", False)
    if bad.any():
        issues.append(f"{bad.sum()} settlement(s) with missing/zero coordinates not mapped: " + ", ".join(t.loc[bad, "settlement"].astype(str)))
    if bad.all():
        return dict(team=team_id, status="NO MAP - no settlement with valid coordinates and planned day", n_workbook=n_workbook, n=0, tp_workbook=tp_workbook, tp=0, issues=issues,
                    state=t["state"].iloc[0], lga=t["lga"].iloc[0], ward=t["ward"].iloc[0], team_no=t["team"].iloc[0])
    unk = ~t["acc_key"].isin(ACC)
    if unk.any():
        issues.append(f"{unk.sum()} settlement(s) with missing/unrecognised accessibility (label left grey)")
    m = t[~bad].copy()
    epsg = utm_epsg(m["lon"].median(), m["lat"].median())
    pts = gpd.GeoDataFrame(m, geometry=gpd.points_from_xy(m["lon"], m["lat"]), crs=4326).to_crs(epsg)
    pts["x"], pts["y"] = pts.geometry.x, pts.geometry.y

    wc = cfg["layers"]["ward"]
    W = ctx["W"] if ctx else gpd.read_file(wc["path"])
    W = W[W[wc["state_field"]].map(norm) == norm(state)]
    key = norm(lga) + "|" + norm(ward_name)
    key = cfg.get("ward_name_aliases", {}).get(key, key)
    Wk = W[(W[wc["lga_field"]].map(norm) + "|" + W[wc["ward_field"]].map(norm)) == key]
    if Wk.empty:
        raise ValueError(f"No ward boundary for {lga}/{ward_name}")
    ward = Wk.to_crs(epsg).geometry.unary_union
    Wp = W.to_crs(epsg)
    wkey = Wp[wc["lga_field"]].map(norm) + "|" + Wp[wc["ward_field"]].map(norm)
    show_adj = cfg.get("show_adjoining", False)
    extra = None
    if show_adj:
        lga_key = key.split("|")[0]
        extra = dict(adj=Wp[wkey != key], lga=Wp[Wp[wc["lga_field"]].map(norm) == lga_key].geometry.unary_union)
    pts["in_ward"] = pts.within(ward)
    if (~pts["in_ward"]).any():
        issues.append(f"{(~pts['in_ward']).sum()} settlement(s) fall outside the {ward_name} ward boundary" + (" and were not mapped: " if excl_rule else ": ") + ", ".join(pts.loc[~pts['in_ward'], 'settlement'].astype(str)))
    if excl_rule:
        pts = pts[pts["in_ward"]].copy()
        if pts.empty:
            return dict(team=team_id, status="NO MAP - no settlement inside the ward boundary", n_workbook=n_workbook, n=0, tp_workbook=tp_workbook, tp=0, issues=issues,
                        state=state, lga=lga, ward=ward_name, team_no=team_no)
        t = t[t["settlement_id"].isin(pts["settlement_id"]) & ~bad].copy()
        t = t.loc[pts.index]
    n_dropped = n_workbook - len(t)
    same = pts.duplicated(["x", "y"], keep=False).sum()
    if same:
        issues.append(f"{same} settlements share identical coordinates; their symbols overlap")

    aspect = MAP[2] / MAP[3]
    scale_ppm = None
    insets = []
    for pad in (0.16, 0.24, 0.34, 0.46, 0.6):
        ext = fit_extent(pts["x"], pts["y"], aspect, pad, 1500)
        mpm = (ext[2] - ext[0]) / MAP[2]                       # metres per page-mm
        cl = clusters(pts["x"].values, pts["y"].values, 8.5 * mpm)
        cl = cl[:2]
        IW, IH = (92.0, 74.0) if max([len(c) for c in cl] or [0]) <= 5 else (124.0, 98.0)
        corners = {"TR": (MAP[2] - IW - 3, MAP[3] - IH - 3), "TL": (3, MAP[3] - IH - 3), "BR": (MAP[2] - IW - 3, 3), "BL": (3, 3)}
        used, insets, ok = set(), [], True
        px = (pts["x"].values - ext[0]) / mpm; py = (pts["y"].values - ext[1]) / mpm
        for ci, idx in enumerate(cl):
            best = None
            for nm, (cx, cy) in corners.items():
                if nm in used:
                    continue
                hit = sum(1 for a, b in zip(px, py) if cx - 14 <= a <= cx + IW + 14 and cy - 12 <= b <= cy + IH + 12)
                d = math.hypot(px[idx].mean() - (cx + IW / 2), py[idx].mean() - (cy + IH / 2))
                sc = hit * 1e4 + d
                if best is None or sc < best[0]:
                    best = (sc, nm, cx, cy, hit)
            if best[4] > 0:
                ok = False
            used.add(best[1])
            insets.append(dict(idx=idx, corner=best[1], rect=(best[2], best[3], IW, IH), tag="AB"[ci]))
        if ok:
            break
    all_cl = clusters(pts["x"].values, pts["y"].values, 8.5 * mpm)
    if len(all_cl) > 2:
        issues.append(f"{len(all_cl) - 2} additional dense cluster(s) not given an inset; check label legibility")
    in_inset = {i: ins["tag"] for ins in insets for i in ins["idx"]}
    routing = cfg.get("routing") == "shortest_path"
    path, legs, travel = [], [], {}
    if routing:
        _r = pts.reset_index(drop=True)
        path, legs = compute_route(_r["x"].tolist(), _r["y"].tolist(), _r["days"].tolist())
        for a, b, km in legs:
            kk = tuple(_r["days"].iloc[b]); travel[kk] = travel.get(kk, 0.0) + km
    travel_total = sum(km for _, _, km in legs)

    # context layers, filtered to the frame
    ll = gpd.GeoSeries([box(*ext)], crs=epsg).to_crs(4326).total_bounds
    L, missing = {}, []
    for k, lc in cfg["layers"].items():
        if k == "ward":
            continue
        try:
            if ctx:
                src = ctx["layers"][k]
                if isinstance(src, Exception):
                    raise src
                g = src.iloc[src.sindex.query(box(*ll))].to_crs(epsg)
            else:
                g = read_layer(lc["path"], tuple(ll), epsg)
            g = g[g.intersects(box(*ext))].copy()
            if k == "road":
                cf = lc.get("class_field")
                g["cls"] = g[cf].where(g[cf].isin(ROAD), "Residential Road") if cf and cf in g.columns else "Residential Road"
            L[k] = g
        except Exception as e:
            missing.append(k); issues.append(f"Layer '{k}' unavailable: {e}")

    fig = plt.figure(figsize=(PW / 25.4, PH / 25.4), dpi=fig_dpi)
    R = lambda x, y, w, h: [x / PW, y / PH, w / PW, h / PH]
    page = fig.add_axes([0, 0, 1, 1]); page.set_xlim(0, PW); page.set_ylim(0, PH); page.axis("off"); page.set_zorder(0)
    page.add_patch(Rectangle((0, PH - 2.2), PW, 2.2, fc=GREEN_BAR, ec="none"))

    # ---- header
    def logo(path, x, y, h, anchor="left"):
        try:
            im = Image.open(path); w = h * im.width / im.height
            a = fig.add_axes(R(x if anchor == "left" else x - w, y, w, h)); a.imshow(im, interpolation="none"); a.axis("off")
        except Exception:
            issues.append(f"Logo not found: {path}")
    logo(cfg.get("logo_left", ""), 9, 265.5, 23)
    page.plot([38, 38], [265.5, 288], color=GREEN_BAR, lw=1.2)
    page.text(42, 286.2, "VACCINATION CAMPAIGN  ·  DAILY IMPLEMENTATION PLAN MAP", color=GREEN_BAR, fontsize=8.6, weight="bold", va="center")
    page.text(41.6, 278.6, "Team Areas & Daily Settlement Plan", color=INK, fontsize=23, weight="heavy", va="center")
    page.text(42, 271.3, f"{state} State  |  {lga} LGA  |  {ward_name} Ward", color=INK, fontsize=11.5, weight="semibold", va="center")
    camp = "  |  ".join(x for x in (cfg.get("campaign_name"), cfg.get("campaign_round"), cfg.get("coordination_body")) if x)
    page.text(42, 266.6, camp, color="#4b5563", fontsize=8.8, va="center")

    active = sorted({d for ds in t["days"] for d in ds})
    tp_total = int(t["tp"].sum())
    page.add_patch(FancyBboxPatch((362, 266.5), 50, 19.5, boxstyle="round,pad=0,rounding_size=1.6", fc=NAVY, ec="none"))
    page.text(387, 281.6, "T E A M", color="#cbd5e1", fontsize=8, weight="bold", ha="center", va="center")
    page.text(387, 273.6, str(team_no), color="white", fontsize=29 if len(str(team_no)) <= 5 else max(11, 29 * 5.2 / len(str(team_no))), weight="heavy", ha="center", va="center")
    page.text(357, 278.6, rf"$\bf{{{len(t)}}}$ settlement{'s' if len(t) != 1 else ''}  ·  $\bf{{{len(active)}}}$ active day{'s' if len(active) != 1 else ''}",
              color="#374151", fontsize=9, ha="right", va="center")
    _tt = rf"Total TP $\bf{{{tp_total:,}}}$".replace(",", "{,}") + (rf"  ·  Travel $\bf{{{travel_total:.1f}\ km}}$" if routing else "")
    page.text(357, 274.0, _tt, color="#374151", fontsize=9, ha="right", va="center")
    if n_dropped:
        page.text(357, 269.6, f"{n_dropped} settlement{'s' if n_dropped != 1 else ''} not mapped (no valid location); totals cover mapped settlements only",
                  color="#b91c1c", fontsize=6.6, ha="right", va="center")

    # ---- main map
    ax = fig.add_axes(R(*MAP)); ax.set_zorder(2)
    draw_context(ax, L, ward, ext, extra=extra)
    for s in ax.spines.values():
        s.set_linewidth(1.4); s.set_color("#111111")
    vis = ward.intersection(box(*ext))
    if not vis.is_empty:
        rp = vis.representative_point()
        ax.text(rp.x, rp.y, "  ".join(" ".join(w) for w in f"{ward_name} WARD".upper().split()), color="#8b8f97", fontsize=12, weight="bold",
                ha="center", va="center", zorder=5, path_effects=[pe.withStroke(linewidth=2.5, foreground="#fbfaf5")])
    fig.canvas.draw()
    P = Placer(ax, fig)
    pxmm = P.px
    ax0 = P.bb

    def rect_px(xmm, ymm, wmm, hmm):
        return (ax0[0] + xmm * pxmm, ax0[1] + ymm * pxmm, ax0[0] + (xmm + wmm) * pxmm, ax0[1] + (ymm + hmm) * pxmm)
    for ins in insets:
        P.hard.append(rect_px(*ins["rect"]))
    na_corner = next(c for c in ("TL", "TR", "BL", "BR") if c not in {i["corner"] for i in insets})
    NW, NH = 15, 21
    npos = {"TL": (3, MAP[3] - NH - 3), "TR": (MAP[2] - NW - 3, MAP[3] - NH - 3), "BL": (3, 8), "BR": (MAP[2] - NW - 3, 8)}[na_corner]
    P.hard.append(rect_px(npos[0], npos[1], NW, NH))
    P.hard.append(rect_px(MAP[2] - 150, 0, 150, 4.5))
    if extra is not None:
        fr_ = box(*ext)
        blocks = [i["rect"] for i in insets] + [(npos[0], npos[1], NW, NH)]
        for _, wr in extra["adj"][extra["adj"].intersects(fr_)].iterrows():
            v = wr.geometry.intersection(fr_.buffer(-(ext[2] - ext[0]) * 0.04))
            if v.is_empty or v.area < 0.03 * fr_.area:
                continue
            if v.geom_type != "Polygon":
                v = max(getattr(v, "geoms", [v]), key=lambda g_: g_.area)
            rp_ = v.representative_point(); mx_, my_ = (rp_.x - ext[0]) / mpm, (rp_.y - ext[1]) / mpm
            if any(bx - 22 <= mx_ <= bx + bw + 22 and by - 5 <= my_ <= by + bh + 5 for bx, by, bw, bh in blocks):
                continue
            ax.text(rp_.x, rp_.y, "  ".join(" ".join(w_) for w_ in f"{wr[wc['ward_field']]} WARD".upper().split()), color="#8f939b", fontsize=8.6, weight="bold",
                    ha="center", va="center", zorder=5, clip_on=True, path_effects=[pe.withStroke(linewidth=2.2, foreground="#e9e6dc")])

    disp = ax.transData.transform(np.c_[pts["x"].values, pts["y"].values])
    DOFF = (-2.7, 2.7)                                           # day marker offset from true point (mm)
    lone = [i for i in range(len(pts)) if i not in in_inset]
    for i in lone:
        cx, cy = disp[i][0] + DOFF[0] * pxmm, disp[i][1] + DOFF[1] * pxmm
        P.soft.append((cx - 3.6 * pxmm, cy - 3.6 * pxmm, cx + 3.6 * pxmm, cy + 3.6 * pxmm))
        P.soft.append((disp[i][0] - 1.6 * pxmm, disp[i][1] - 1.6 * pxmm, disp[i][0] + 1.6 * pxmm, disp[i][1] + 1.6 * pxmm))
    for ins in insets:
        c = disp[ins["idx"]].mean(axis=0)
        rad = max(4.5 * pxmm, np.hypot(*(disp[ins["idx"]] - c).T).max() + 2.6 * pxmm)
        ins["c_px"], ins["rad_px"] = c, rad
        P.soft.append((c[0] - rad, c[1] - rad, c[0] + rad, c[1] + rad))

    dtr = ax.transData + ScaledTranslation(DOFF[0] / 25.4, DOFF[1] / 25.4, fig.dpi_scale_trans)
    rows = pts.reset_index(drop=True)
    leg_col = lambda b: DAY_COL.get(rows["days"].iloc[b][0], INK)
    if routing and legs:
        P.soft += draw_tracks(ax, fig, [(rows.x[a], rows.y[a], rows.x[b], rows.y[b], km, leg_col(b)) for a, b, km in legs], pxmm)
        for node, tag in ((path[0], "START"), (path[-1], "END")):
            if node not in in_inset and len(path) > 1:
                endpoint_tag(ax, rows.x[node], rows.y[node], tag)
                P.soft.append((disp[node][0] - 7.5 * pxmm, disp[node][1] - 8 * pxmm, disp[node][0] + 2.5 * pxmm, disp[node][1] - 3.5 * pxmm))
    for i in lone:
        r = rows.iloc[i]
        draw_day_marker(ax, r.x, r.y, r.days, tr=dtr)
        draw_access(ax, r.x, r.y, r.acc_key)
    order = sorted(lone, key=lambda i: -sum(1 for j in lone if np.hypot(*(disp[i] - disp[j])) < 40 * pxmm))
    for i in order:
        r = rows.iloc[i]
        lines = [(r.settlement, 8.6), (f"{day_text(r.days)} · TP {int(r.tp)}", 6.9)]
        off, cost = P.place(tuple(disp[i]), lines)
        if cost >= 1e5:
            issues.append(f"Label for '{r.settlement}' overlaps another label; review placement")
        settlement_label(ax, r.x, r.y, r.settlement, lines[1][0], ACC.get(r.acc_key, ("#e5e7eb",))[0], off)

    for ins in insets:
        c = ax.transData.inverted().transform(ins["c_px"])
        rad_pt = ins["rad_px"] / fig.dpi * 72
        ax.add_patch(Circle(c, ins["rad_px"] / pxmm * mpm, fc=(1, 1, 1, 0.6), ec="#111111", lw=1.1, ls=(0, (3, 2)), zorder=18))
        for i in ins["idx"]:
            r = rows.iloc[i]
            ax.plot([r.x], [r.y], marker="o", ms=5.2, mfc=DAY_COL.get(r.days[0], INK) if len(r.days) == 1 else INK, mec="white", mew=0.7, linestyle="none", zorder=19)
        txt = f"Area {ins['tag']} · {len(ins['idx'])} settlements · see inset"
        off, _ = P.place(tuple(ins["c_px"]), [(txt, 7.6)], dists=(max(8, ins["rad_px"] / pxmm + 3), 14, 20, 28))
        ax.annotate(txt, c, xytext=off, textcoords="offset points", ha="center", va="center", color="white", fontsize=7.6, weight="bold", zorder=31,
                    bbox=dict(boxstyle="round,pad=0.45,rounding_size=0.9", fc=NAVY, ec="none"),
                    arrowprops=dict(arrowstyle="-", color=NAVY, lw=1.0, shrinkB=rad_pt))

    # north arrow
    na = fig.add_axes(R(MAP[0] + npos[0], MAP[1] + npos[1], NW, NH)); na.set_zorder(40)
    na.set_xlim(0, NW); na.set_ylim(0, NH); na.set_xticks([]); na.set_yticks([]); na.set_facecolor("white")
    for s in na.spines.values():
        s.set_color("#9ca3af"); s.set_linewidth(0.8)
    na.add_patch(MplPoly([(7.5, 18.5), (3.6, 8.3), (7.5, 10.3)], fc="white", ec=INK, lw=1.2))
    na.add_patch(MplPoly([(7.5, 18.5), (11.4, 8.3), (7.5, 10.3)], fc=INK, ec=INK, lw=1.2))
    na.text(7.5, 4.2, "N", ha="center", va="center", fontsize=10.5, weight="bold", color=INK)
    ax.text(0.995, 0.006, cfg.get("basemap_note", ""), transform=ax.transAxes, ha="right", va="bottom", fontsize=5.6, color="#4b5563", zorder=35,
            bbox=dict(fc="white", ec="none", alpha=0.8, pad=1.5))

    # ---- insets
    for ins in insets:
        ix, iy, iw, ih = ins["rect"]; TB = 6.0
        fr = fig.add_axes(R(MAP[0] + ix, MAP[1] + iy, iw, ih)); fr.set_zorder(45)
        fr.set_xlim(0, iw); fr.set_ylim(0, ih); fr.set_xticks([]); fr.set_yticks([]); fr.set_facecolor("white")
        for s in fr.spines.values():
            s.set_color(NAVY); s.set_linewidth(2.0)
        fr.add_patch(Rectangle((0, ih - TB), iw, TB, fc=NAVY, ec="none"))
        fr.text(2.5, ih - TB / 2, f"INSET {ins['tag']}  ·  DETAIL", color="white", fontsize=8.2, weight="bold", va="center")
        fr.text(iw - 2.5, ih - TB / 2, f"{len(ins['idx'])} settlements", color="white", fontsize=7.6, weight="bold", va="center", ha="right")
        ia = fig.add_axes(R(MAP[0] + ix + 0.7, MAP[1] + iy + 0.7, iw - 1.4, ih - TB - 0.7)); ia.set_zorder(46)
        sub = rows.iloc[ins["idx"]]
        iext = fit_extent(sub["x"], sub["y"], (iw - 1.4) / (ih - TB - 0.7), 1.25, 260)
        Li = {k: v[v.intersects(box(*iext))] for k, v in L.items()}
        draw_context(ia, Li, ward, iext, inset=True, extra=extra)
        for s in ia.spines.values():
            s.set_visible(False)
        fig.canvas.draw()
        Pi = Placer(ia, fig)
        di = ia.transData.transform(np.c_[sub["x"].values, sub["y"].values])
        bl = Pi.bb
        Pi.hard.append((bl[0], bl[1], bl[0] + 30 * pxmm, bl[1] + 9 * pxmm))
        for d in di:
            cx, cy = d[0] + DOFF[0] * pxmm, d[1] + DOFF[1] * pxmm
            Pi.soft.append((cx - 3.6 * pxmm, cy - 3.6 * pxmm, cx + 3.6 * pxmm, cy + 3.6 * pxmm))
            Pi.soft.append((d[0] - 1.6 * pxmm, d[1] - 1.6 * pxmm, d[0] + 1.6 * pxmm, d[1] + 1.6 * pxmm))
        itr = ia.transData + ScaledTranslation(DOFF[0] / 25.4, DOFF[1] / 25.4, fig.dpi_scale_trans)
        if routing and legs:
            mem = set(ins["idx"])
            il = [(rows.x[a], rows.y[a], rows.x[b], rows.y[b], km, leg_col(b)) for a, b, km in legs if a in mem and b in mem]
            ol = [(rows.x[a], rows.y[a], rows.x[b], rows.y[b], km, leg_col(b)) for a, b, km in legs if (a in mem) != (b in mem)]
            draw_tracks(ia, fig, ol, pxmm, labels=False)
            Pi.soft += draw_tracks(ia, fig, il, pxmm, label_min_mm=12.0)
            for node, tag in ((path[0], "START"), (path[-1], "END")):
                if node in mem and len(path) > 1:
                    endpoint_tag(ia, rows.x[node], rows.y[node], tag)
                    dn = ia.transData.transform((rows.x[node], rows.y[node]))
                    Pi.soft.append((dn[0] - 7.5 * pxmm, dn[1] - 8 * pxmm, dn[0] + 2.5 * pxmm, dn[1] - 3.5 * pxmm))
        for (_, r), d in zip(sub.iterrows(), di):
            draw_day_marker(ia, r.x, r.y, r.days, tr=itr)
            draw_access(ia, r.x, r.y, r.acc_key)
        for (_, r), d in zip(sub.iterrows(), di):
            lines = [(r.settlement, 8.6), (f"{day_text(r.days)} · TP {int(r.tp)}", 6.9)]
            off, cost = Pi.place(tuple(d), lines, dists=(7, 10, 14, 19, 25))
            if cost >= 1e5:
                issues.append(f"Inset {ins['tag']}: label for '{r.settlement}' overlaps another label; review")
            settlement_label(ia, r.x, r.y, r.settlement, lines[1][0], ACC.get(r.acc_key, ("#e5e7eb",))[0], off)
        impm = (iext[2] - iext[0]) / (iw - 1.4)
        bl_m = nice_bar(22 * impm)
        bx0 = iext[0] + 3 * impm; by0 = iext[1] + 5.2 * impm
        ia.plot([bx0, bx0 + bl_m], [by0, by0], color=INK, lw=2.6, solid_capstyle="butt", zorder=40)
        ia.text(bx0, by0 - 1.2 * impm, f"{bl_m} m" if bl_m < 1000 else f"{bl_m / 1000:g} km", fontsize=6.8, color=INK, va="top", zorder=40)

    # ---- right column: daily plan
    groups = {}
    for _, r in t.sort_values("row_order").iterrows():
        groups.setdefault(tuple(r.days), []).append(r)
    gkeys = sorted(groups, key=lambda k: (k[0], len(k), k))
    present_poi = [k for k in POI if k in L and len(L[k])]
    present_road = [c for c in ("Major Road", "Tertiary Road", "Residential Road") if "road" in L and (L["road"]["cls"] == c).any()]
    has_ww = "waterway" in L and len(L["waterway"]) > 0
    has_wb = "waterbody" in L and len(L["waterbody"]) > 0
    multi = any(len(k) > 1 for k in gkeys)
    fr2 = box(*ext)
    has_adj = bool(extra is not None and extra["adj"].intersects(fr2).any())
    has_lga = bool(extra is not None and extra["lga"].boundary.intersects(fr2))
    left_n = 1 + len(active) + (1 if multi else 0) + (1 if insets else 0) + (2 if routing else 0) + 0.3
    left_n += (1.3 + len(present_road) + has_ww + has_wb) if (present_road or has_ww or has_wb) else 0
    right_n = 1 + 3 + 1 + 1.6 + ((1.3 + len(present_poi)) if present_poi else 0) + 1.3 + 1 + has_adj + has_lga
    LR = 4.9
    leg_h = 9 + max(left_n, right_n) * LR + 2
    sc_h = 26.0
    top = MAP[1] + MAP[3]
    avail = MAP[3] - leg_h - sc_h - 8
    n_rows = len(t) + len(gkeys) * 1.15
    rh = min(4.6, (avail - 12 - len(gkeys) * 2.2) / n_rows)
    fs = 8.0 * min(1, rh / 4.3)
    dp_h = 12 + n_rows * rh + len(gkeys) * 2.2
    cx0, cw = COL

    def panel(y, h):
        page.add_patch(FancyBboxPatch((cx0, y), cw, h, boxstyle="round,pad=0,rounding_size=1.2", fc="white", ec=RULE, lw=1.0))
    y = top - dp_h; panel(y, dp_h)
    yy = top - 5
    page.text(cx0 + 3.5, yy, "DAILY MOVEMENT PLAN", fontsize=8.6, weight="bold", color=INK, va="center")
    page.text(cx0 + cw - 3.5, yy, "Settlement · TP", fontsize=7, color=MUTE, va="center", ha="right")
    yy -= 4.2; page.plot([cx0 + 3.5, cx0 + cw - 3.5], [yy, yy], color=RULE, lw=0.8)
    yy -= 1.2
    for gi, k in enumerate(gkeys):
        g = groups[k]; gh = (len(g) + 1.15) * rh
        mcx, mcy = cx0 + 9.5, yy - min(gh / 2, 5.2)
        col = DAY_COL.get(k[0], INK) if len(k) == 1 else INK
        page.plot([mcx], [mcy + 0.6], marker="o", ms=17, mfc="white", mec=col, mew=1.3, linestyle="none")
        draw_day_marker(page, mcx, mcy + 0.6, list(k), ms=13.5, z=5, fs=7.6)
        page.text(mcx, mcy - 4.6, day_text(list(k)).upper(), fontsize=5.6, weight="bold", color=col, ha="center", va="center")
        for j, r in enumerate(g):
            ry = yy - (j + 0.6) * rh
            page.text(cx0 + 20, ry, r.settlement, fontsize=fs, color=INK, va="center")
            page.text(cx0 + cw - 3.5, ry, f"{int(r.tp):,}", fontsize=fs, color=INK, va="center", ha="right")
        ry = yy - (len(g) + 0.62) * rh
        page.text(cx0 + 20, ry, (f"\u2192 {travel.get(k, 0.0):.1f} km travel" if routing else f"{len(g)} settlement{'s' if len(g) != 1 else ''}"), fontsize=fs * 0.86, color=MUTE, va="center")
        page.text(cx0 + cw - 3.5, ry, f"TP {int(sum(r.tp for r in g)):,}", fontsize=fs * 0.95, weight="bold", color=INK, va="center", ha="right")
        yy -= gh + 1.1
        if gi < len(gkeys) - 1:
            page.plot([cx0 + 3.5, cx0 + cw - 3.5], [yy, yy], color="#eceef1", lw=0.8)
        yy -= 1.1

    # ---- legend
    y = top - dp_h - 4 - leg_h; panel(y, leg_h)
    ly = y + leg_h - 5
    page.text(cx0 + 3.5, ly, "LEGEND", fontsize=8.6, weight="bold", color=INK, va="center")
    head = lambda x, yv, s: page.text(x, yv, s, fontsize=6.6, weight="bold", color="#4b5563", va="center")
    item = lambda x, yv, s: page.text(x + 9, yv, s, fontsize=7.4, color=INK, va="center")
    xl, xr = cx0 + 3.5, cx0 + 53
    yl = ly - 6
    head(xl, yl, "TEAM PLAN"); yl -= LR
    for d in active:
        draw_day_marker(page, xl + 3, yl, [d], ms=10, z=5, fs=6); item(xl, yl, f"Day {d} settlement"); yl -= LR
    if multi:
        ex = next(k for k in gkeys if len(k) > 1)
        draw_day_marker(page, xl + 3, yl, list(ex), ms=10.5, z=5, fs=6.4); item(xl, yl, "Multi-day settlement"); yl -= LR
    if insets:
        page.add_patch(Circle((xl + 3, yl), 1.9, fc="white", ec=INK, lw=1.0, ls=(0, (2, 1.5))))
        item(xl, yl, "Cluster – see inset"); yl -= LR
    if routing:
        page.plot([xl + 0.3, xl + 6.2], [yl, yl], color=DAY_COL[1], lw=1.9, linestyle=(0, (3.2, 1.8))); item(xl, yl, "Movement track & direction"); yl -= LR
        page.text(xl + 3.2, yl, "km", fontsize=4.6, weight="bold", color=DAY_COL[1], ha="center", va="center",
                  bbox=dict(boxstyle="round,pad=0.3,rounding_size=0.8", fc="white", ec=DAY_COL[1], lw=0.9))
        item(xl, yl, "Leg distance (straight line)"); yl -= LR
    yl -= LR * 0.3
    if present_road or has_ww or has_wb:
        head(xl, yl, "ROADS & WATER"); yl -= LR
        for c in present_road:
            cas, cwd, fil, fw, lab = ROAD[c]
            page.plot([xl + 0.5, xl + 6], [yl, yl], color=cas, lw=cwd, solid_capstyle="round")
            if fil:
                page.plot([xl + 0.5, xl + 6], [yl, yl], color=fil, lw=fw, solid_capstyle="round")
            item(xl, yl, lab); yl -= LR
        if has_ww:
            page.plot([xl + 0.5, xl + 6], [yl, yl], color="#6fa8d6", lw=1.3); item(xl, yl, "Waterway"); yl -= LR
        if has_wb:
            page.add_patch(Rectangle((xl + 0.5, yl - 1.4), 5.5, 2.8, fc="#cfe4f5", ec="#7fb2d9", lw=0.6)); item(xl, yl, "Water body"); yl -= LR
    yr = ly - 6
    head(xr, yr, "SETTLEMENT ACCESS"); yr -= LR
    for kk, (c, mk, lab) in ACC.items():
        page.plot([xr + 3], [yr], marker=mk, ms=8.5, mfc=c, mec="black", mew=0.9, linestyle="none"); item(xr, yr, lab); yr -= LR
    if (~rows["acc_key"].isin(ACC)).any():
        page.plot([xr + 3], [yr], marker="X", ms=8, mfc="#9ca3af", mec="black", mew=0.9, linestyle="none"); item(xr, yr, "Not classified in workbook"); yr -= LR
    page.text(xr, yr + 1.2, "Symbol marks the settlement location;\nlabel text colour shows the same status", fontsize=5.6, color=MUTE, va="top", linespacing=1.25)
    yr -= LR * 1.6
    if present_poi:
        head(xr, yr, "SERVICES & LANDMARKS"); yr -= LR
        for k in present_poi:
            draw_poi(page, [xr + 3], [yr], k, size=8.5, z=5); item(xr, yr, POI[k]); yr -= LR
        yr -= LR * 0.3
    head(xr, yr, "BOUNDARIES"); yr -= LR
    if has_lga:
        page.plot([xr + 0.3, xr + 6], [yr, yr], color="#0b0f17", lw=2.6); item(xr, yr, "LGA"); yr -= LR
    page.plot([xr + 0.3, xr + 6], [yr, yr], color="#1f2937", lw=1.4); item(xr, yr, "Ward boundary" if show_adj else "Operational ward boundary"); yr -= LR
    if has_adj:
        page.add_patch(Rectangle((xr + 0.3, yr - 1.5), 5.7, 3.0, fc="#e9e6dc", ec="#8b9099", lw=0.8)); item(xr, yr, "Adjoining ward"); yr -= LR

    # ---- scale box
    y2 = y - 4 - sc_h; panel(y2, sc_h)
    bar_m = nice_bar(62 * mpm); seg = bar_m / 4; bx = cx0 + 6; by = y2 + sc_h - 7
    for i in range(4):
        page.add_patch(Rectangle((bx + i * seg / mpm, by), seg / mpm, 1.8, fc=INK if i % 2 == 0 else "white", ec=INK, lw=0.8))
    for i in range(5):
        v = i * seg
        lab = (f"{v / 1000:g}" if bar_m >= 1000 else f"{v:g}") + ((" km" if bar_m >= 1000 else " m") if i == 4 else "")
        page.text(bx + i * seg / mpm, by - 2.6, lab, fontsize=6.8, color=INK, ha="center" if i < 4 else "left", va="center")
    page.plot([cx0 + 3.5, cx0 + cw - 3.5], [by - 5.6, by - 5.6], color="#eceef1", lw=0.8)
    scale_n = int(round(mpm * 1000, -3))
    page.text(cx0 + 3.5, by - 8.6, f"Scale ≈ 1:{scale_n:,} at A3", fontsize=6.8, color="#374151", va="center")
    page.text(cx0 + 3.5, by - 12.4, f"Map projection: WGS 1984 / UTM zone {epsg % 100}{'N' if epsg < 32700 else 'S'} (EPSG:{epsg})", fontsize=6.2, color="#374151", va="center")
    page.text(cx0 + 3.5, by - 15.8, "Source coordinates: GCS WGS 1984 (EPSG:4326)", fontsize=6.2, color="#374151", va="center")

    # ---- footer
    page.plot([8, 412], [22.5, 22.5], color=RULE, lw=0.8)
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=1)))
    import textwrap
    ds = cfg["data_sources"]
    used = [ds["settlements"], ds["ward"]]
    if any(k in L and len(L[k]) for k in POI):
        used.append(ds["poi"])
    if "road" in L and len(L["road"]):
        used.append(ds["road"])
    if has_ww or has_wb:
        used.append(ds["water"])
    src = textwrap.fill("Data sources: " + "; ".join(used), 92)
    page.text(8, 19.6, src + f"\nProduction date: {now:%d %b %Y %H:%M} WAT", fontsize=5.9, color=INK, va="top", linespacing=1.4)
    seq_txt = ("Movement tracks and distances are indicative straight-line guides between settlements in day order; actual routes and travel distances may differ."
               if cfg["fields"].get("sequence") else
               "No visit sequence was supplied: movement tracks show a computed shortest straight-line order through each day's settlements, as a guide only; actual routes and travel distances will differ."
               if routing else
               "No settlement visit sequence was supplied, so no movement tracks or travel distances are shown; settlements are listed in workbook order, which is not a visit order.")
    disc = ("This special-use map was produced to support immunisation field operation planning. It is designed for vaccination team assignment planning and is not a topographic map. "
            "Settlement names, target populations, accessibility and day assignments come from the supplied operational workbook; points of interest, roads and water features come from the supplied operational datasets. "
            "Boundaries and names are for reference only and should not be considered authoritative. " + seq_txt)
    page.text(118, 19.6, textwrap.fill(disc, 205), fontsize=5.7, color="#4b5563", va="top", linespacing=1.4)
    logo(cfg.get("logo_right", ""), 412, 7.5, 11.5, anchor="right")

    # ---- outputs
    import os
    clean = lambda s: re.sub(r"[^A-Za-z0-9]+", "_", str(s)).strip("_").upper()
    d = os.path.join(out_dir, clean(state), clean(lga), clean(ward_name)); os.makedirs(d, exist_ok=True)
    stem = f"{clean(state)}_{clean(lga)}_{clean(ward_name)}_Team{team_no}_Map"
    fig.savefig(os.path.join(d, stem + ".pdf"), dpi=300)
    if png:
        fig.savefig(os.path.join(d, stem + ".png"), dpi=300)
    plt.close(fig)
    if not cfg["fields"].get("sequence") and not routing:
        issues.append("No visit-sequence field in workbook: movement tracks, leg distances and travel totals omitted")
    rec = pts.drop(columns="geometry")[["settlement_id", "settlement", "lat", "lon", "tp", "access", "day", "in_ward"]].copy()
    rec["in_inset"] = [in_inset.get(i, "") for i in range(len(rec))]
    return dict(status="MAP PRODUCED", n_workbook=n_workbook, tp_workbook=tp_workbook, dropped=n_dropped,
                travel_km=round(travel_total, 2), route=[str(rows["settlement"].iloc[i]) for i in path],
                stem=stem, dir=d, team=team_id, state=state, lga=lga, ward=ward_name, team_no=team_no, n=len(t), plotted=len(pts), days=active,
                tp=tp_total, epsg=epsg, scale=scale_n, insets=[(i["tag"], len(i["idx"]), i["corner"]) for i in insets],
                layers={k: len(v) for k, v in L.items()}, issues=issues, rec=rec,
                day_tp={day_text(list(k)): int(sum(r.tp for r in g)) for k, g in groups.items()})


if __name__ == "__main__":
    cfg = json.load(open(sys.argv[1]))
    res = build(cfg, sys.argv[2], sys.argv[3])
    rec = res.pop("rec"); rec.to_csv(f"{res['dir']}/{res['stem']}_reconciliation.csv", index=False)
    json.dump(res, open(f"{res['dir']}/{res['stem']}_run.json", "w"), indent=1, default=str)
    print(json.dumps(res, indent=1, default=str))
