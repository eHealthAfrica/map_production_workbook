#!/usr/bin/env python3
"""Team Areas & Daily Settlement Plan maps - state-wide production runner.

Reads one settlement DIP workbook plus spatial layers from an input folder and writes one
A3 landscape PDF per team to   <output>/<STATE>/<LGA>/<WARD>/<STATE>_<LGA>_<WARD>_Team<N>_Map.pdf
together with a production register and QC files.

Run with --help for all options. Anything not given on the command line is asked for
when the program is attached to a terminal.
"""
import argparse, collections, difflib, glob, json, multiprocessing as mp, os, re, sys, time, traceback, zipfile

import pandas as pd
import geopandas as gpd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_team_map as M

HERE = os.path.dirname(os.path.abspath(__file__))
norm = M.norm

# ----------------------------------------------------------------------------- inputs
# key: (required, file-name patterns, what it is used for)
INPUTS = collections.OrderedDict([
    ("workbook",  (True,  ["*dip*.xlsx", "*settlement*.xlsx", "*.xlsx"], "Settlement DIP workbook: settlements, coordinates, team, day, target population, accessibility")),
    ("ward",      (True,  ["*ward*.gpkg", "*ward*.shp"],                 "Ward boundary polygons with state, LGA and ward name fields")),
    ("road",      (False, ["*road*.gpkg", "*road*.shp"],                 "Road lines (map context)")),
    ("waterway",  (False, ["*waterway*.gpkg", "*river*.gpkg"],           "River and stream lines (map context)")),
    ("waterbody", (False, ["*waterbody*.gpkg", "*water_body*.gpkg"],     "Lake and reservoir polygons (map context)")),
    ("health",    (False, ["*health*.gpkg"],                             "Health facility points")),
    ("school",    (False, ["*school*.gpkg"],                             "School points")),
    ("mosque",    (False, ["*mosque*.gpkg"],                             "Mosque points")),
    ("church",    (False, ["*church*.gpkg"],                             "Church points")),
    ("market",    (False, ["*market*.gpkg"],                             "Market points")),
    ("logo_left", (False, ["logo_left.*"],                               "Header logo (optional; built-in logo used if absent)")),
    ("logo_right", (False, ["logo_right.*"],                             "Footer logo (optional; built-in logo used if absent)")),
])

# workbook column detection: operational meaning -> matcher on the normalised column name
FIELD_RULES = collections.OrderedDict([
    ("settlement_id", lambda c: c in ("settlementid", "settlementguid", "id")),
    ("state",         lambda c: c in ("state", "statename")),
    ("lga",           lambda c: c in ("lga", "lgas", "lganame")),
    ("ward",          lambda c: c in ("ward", "wards", "wardname")),
    ("settlement",    lambda c: c in ("settlement", "settlements", "settlementname")),
    ("lat",           lambda c: c in ("latitude", "lat", "y")),
    ("lon",           lambda c: c in ("longitude", "lon", "long", "lng", "x")),
    ("tp",            lambda c: "target" in c),
    ("access",        lambda c: "access" in c),
    ("day",           lambda c: "day" in c),
    ("team",          lambda c: c in ("team", "teamno", "teamnumber")),
    ("team_map_id",   lambda c: c in ("teammapid", "teammap", "teamid")),
])
WARD_FIELD_RULES = {"state_field": ("statename", "state", "adm1"), "lga_field": ("lganame", "lga", "adm2"), "ward_field": ("wardname", "ward", "adm3")}

DEFAULT_SOURCES = {
    "settlements": "Settlement DIP workbook",
    "ward": "ward boundaries: supplied operational ward layer",
    "poi": "points of interest: supplied operational layers",
    "road": "roads: supplied road layer",
    "water": "water features: supplied water layers",
}


def say(msg=""):
    print(msg, flush=True)


def ask(prompt, default=None):
    if not sys.stdin.isatty():
        return default
    v = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return v or default


def discover(input_dir, overrides):
    found = {}
    for key, (_, patterns, _) in INPUTS.items():
        if overrides.get(key):
            p = overrides[key]
            found[key] = p if os.path.isabs(p) else os.path.join(input_dir, p)
            continue
        for pat in patterns:
            hits = sorted(h for h in glob.glob(os.path.join(input_dir, "**", pat), recursive=True) if not os.path.basename(h).startswith("~$"))
            ci = [h for h in glob.glob(os.path.join(input_dir, "**", "*"), recursive=True)
                  if re.fullmatch(pat.replace(".", r"\.").replace("*", ".*"), os.path.basename(h), flags=re.I)]
            hits = sorted(set(hits) | set(ci))
            if hits:
                found[key] = max(hits, key=os.path.getmtime) if key == "workbook" else hits[0]
                break
    return found


def print_inputs(found):
    say("\nINPUTS")
    say("-" * 100)
    for key, (required, patterns, purpose) in INPUTS.items():
        status = found.get(key) or ("MISSING (required)" if required else "not supplied (optional)")
        say(f"  {key:<11}{'required' if required else 'optional':<10}{purpose}")
        say(f"  {'':<11}{'':<10}-> {status}")
    say("-" * 100)


def detect_fields(columns, overrides):
    fields = {}
    for key, rule in FIELD_RULES.items():
        if overrides.get(key):
            fields[key] = overrides[key]; continue
        hit = [c for c in columns if rule(norm(c))]
        fields[key] = hit[0] if hit else None
    fields["sequence"] = None      # a supplied visit sequence is not used; routes are computed (see README)
    return fields


def detect_ward_fields(columns, overrides):
    out = {}
    for key, names in WARD_FIELD_RULES.items():
        if overrides.get(key):
            out[key] = overrides[key]; continue
        hit = [c for c in columns if norm(c) in names]
        out[key] = hit[0] if hit else None
    return out


# ----------------------------------------------------------------------------- worker
CFG, CTX, OUT, RUNS, PNG = None, None, None, None, False


def work(team):
    f = os.path.join(RUNS, re.sub(r"[^A-Za-z0-9_.-]+", "_", team) + ".json")
    try:
        r = M.build(CFG, team, OUT, ctx=CTX, png=PNG, fig_dpi=100)
        r.pop("rec", None)
    except Exception as e:
        r = dict(team=team, status="FAILED", issues=[repr(e), traceback.format_exc()[-800:]])
    json.dump(r, open(f, "w"), default=str)
    return r["status"]


def main():
    global CFG, CTX, OUT, RUNS, PNG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=os.environ.get("DIP_INPUT", "/data/input"), help="folder holding the workbook and spatial layers")
    ap.add_argument("--output", default=os.environ.get("DIP_OUTPUT"), help="folder where maps and reports are stored (asked for if omitted)")
    ap.add_argument("--state", default=os.environ.get("DIP_STATE"), help="state to produce, as written in the workbook (asked for if omitted)")
    ap.add_argument("--lga", help="only this LGA (optional)")
    ap.add_argument("--team", action="append", help="only this team map ID; repeatable (optional)")
    ap.add_argument("--config", help="JSON file with overrides (default: config.json in the input folder if present)")
    ap.add_argument("--campaign-name", default=os.environ.get("DIP_CAMPAIGN_NAME"))
    ap.add_argument("--campaign-round", default=os.environ.get("DIP_CAMPAIGN_ROUND"))
    ap.add_argument("--coordination-body", default=os.environ.get("DIP_COORDINATION_BODY"))
    ap.add_argument("--workers", type=int, default=int(os.environ.get("DIP_WORKERS", max(1, (os.cpu_count() or 2) - 0))))
    ap.add_argument("--png", action="store_true", help="also write a 300 dpi PNG per team (slow, large)")
    ap.add_argument("--zip", action="store_true", help="also write one zip of ward folders per LGA")
    ap.add_argument("--keep-unlocated", action="store_true", help="plot settlements that fall outside their ward instead of leaving them off")
    ap.add_argument("--no-tracks", action="store_true", help="do not draw computed movement tracks")
    ap.add_argument("--no-adjoining", action="store_true", help="show only the operational ward boundary")
    ap.add_argument("--no-auto-alias", action="store_true", help="do not fuzzy-match ward names that differ between workbook and boundary layer")
    ap.add_argument("--list-inputs", action="store_true", help="show what was found in the input folder and stop")
    a = ap.parse_args()

    say("=" * 100)
    say("TEAM AREAS & DAILY SETTLEMENT PLAN MAPS")
    say("=" * 100)
    if not os.path.isdir(a.input):
        sys.exit(f"Input folder not found: {a.input}")

    cfg_path = a.config or os.path.join(a.input, "config.json")
    user = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
    if user:
        say(f"Using overrides from {cfg_path}")

    found = discover(a.input, user.get("files", {}))
    print_inputs(found)
    missing = [k for k, (req, _, _) in INPUTS.items() if req and k not in found]
    if missing:
        sys.exit("Cannot continue; required input missing: " + ", ".join(missing))
    if a.list_inputs:
        return

    # ---- workbook
    t0 = time.time()
    say("\nReading workbook ...")
    sheet = user.get("sheet", 0)
    df = pd.read_excel(found["workbook"], sheet_name=sheet)
    fields = detect_fields(list(df.columns), user.get("fields", {}))
    say("\nWORKBOOK FIELD MAPPING")
    for k, v in fields.items():
        say(f"  {k:<14}-> {v if v else '(not found)'}")
    need = [k for k in FIELD_RULES if not fields.get(k)]
    if need:
        sys.exit("Cannot continue; workbook columns not found for: " + ", ".join(need) + '. Map them under "fields" in config.json.')

    states = sorted(df[fields["state"]].dropna().astype(str).str.strip().unique())
    state = a.state or user.get("state")
    if not state:
        say("\nStates in workbook: " + ", ".join(states))
        state = ask("State to produce")
    if not state or norm(state) not in {norm(s) for s in states}:
        sys.exit(f"State '{state}' is not in the workbook. Available: " + ", ".join(states))
    state = next(s for s in states if norm(s) == norm(state))

    out = a.output or user.get("output") or ask("Output storage path", "/data/output")
    if not out:
        sys.exit("No output storage path given. Pass --output or set DIP_OUTPUT.")
    os.makedirs(out, exist_ok=True)
    probe = os.path.join(out, ".write_test")
    try:
        open(probe, "w").close(); os.remove(probe)
    except OSError as e:
        sys.exit(f"Output path is not writable: {out} ({e})")

    # ---- config for the map builder
    wcols = list(gpd.read_file(found["ward"], rows=1).columns)
    wf = detect_ward_fields(wcols, user.get("ward_fields", {}))
    if not all(wf.values()):
        sys.exit(f"Ward layer needs state, LGA and ward name fields; found {wf}. Map them under \"ward_fields\" in config.json.")
    layers = {"ward": dict(path=found["ward"], **wf)}
    for k in ("road", "waterway", "waterbody", "health", "school", "mosque", "church", "market"):
        if k in found:
            layers[k] = {"path": found[k]}
    if "road" in layers:
        layers["road"]["class_field"] = user.get("road_class_field", "Classifica")
    sheet_name = pd.ExcelFile(found["workbook"]).sheet_names[sheet] if isinstance(sheet, int) else sheet
    cfg = dict(
        state=state, workbook=found["workbook"], sheet=sheet, fields=fields, layers=layers,
        campaign_name=a.campaign_name or user.get("campaign_name") or "Vaccination Campaign",
        campaign_round=a.campaign_round or user.get("campaign_round") or "",
        coordination_body=a.coordination_body or user.get("coordination_body") or "",
        organisation=user.get("organisation", "eHealth Africa"),
        logo_left=found.get("logo_left", os.path.join(HERE, "assets", "logo_left.png")),
        logo_right=found.get("logo_right", os.path.join(HERE, "assets", "logo_eha.png")),
        data_sources={**DEFAULT_SOURCES, "settlements": f"Settlement DIP workbook ({sheet_name})", **user.get("data_sources", {})},
        basemap_note=user.get("basemap_note", "No basemap: background drawn from supplied layers only."),
        exclude_unlocated=not a.keep_unlocated, routing=None if a.no_tracks else "shortest_path",
        show_adjoining=not a.no_adjoining, ward_name_aliases=dict(user.get("ward_name_aliases", {})),
    )

    say(f"\nLoading spatial layers for {state} ...")
    ctx = M.load_context(cfg)
    for k, v in ctx["layers"].items():
        say(f"  {k:<10}{'unavailable: ' + str(v) if isinstance(v, Exception) else f'{len(v):,} features in state extent'}")
    F = fields
    st = ctx["df"][ctx["df"][F["state"]].map(norm) == norm(state)]
    W = ctx["W"]
    if W.empty:
        sys.exit(f"The ward layer has no wards for state '{state}'.")

    # ---- ward name reconciliation
    gk = {norm(l) + "|" + norm(w): (l, w) for l, w in zip(W[wf["lga_field"]], W[wf["ward_field"]])}
    xk = {norm(l) + "|" + norm(w): (l, w) for l, w in zip(st[F["lga"]], st[F["ward"]])}
    alias_log = []
    for k in sorted(set(xk) - set(gk)):
        if k in cfg["ward_name_aliases"]:
            alias_log.append((xk[k][0], xk[k][1], cfg["ward_name_aliases"][k], "config")); continue
        cand = [g for g in gk if g.split("|")[0] == k.split("|")[0] and g not in xk]
        m = difflib.get_close_matches(k, cand, n=1, cutoff=0.8) if not a.no_auto_alias else []
        if m:
            cfg["ward_name_aliases"][k] = m[0]
            alias_log.append((xk[k][0], xk[k][1], gk[m[0]][1], "auto (spelling match)"))
        else:
            alias_log.append((xk[k][0], xk[k][1], "", "NO BOUNDARY FOUND - teams in this ward will fail"))
    say(f"\nWards: {len(xk)} in workbook, {len(set(xk) & set(gk))} matched by name, {len(alias_log)} needing an alias")
    for r in alias_log:
        say(f"  {r[0]} / {r[1]}  ->  {r[2] or '?'}   [{r[3]}]")
    pd.DataFrame(alias_log, columns=["LGA", "Ward_in_workbook", "Ward_in_boundary_layer", "How"]).to_csv(os.path.join(out, f"{M_clean(state)}_ward_alias_log.csv"), index=False)

    # ---- team list
    if a.lga:
        st = st[st[F["lga"]].map(norm) == norm(a.lga)]
    teams = sorted(st[F["team_map_id"]].dropna().astype(str).unique())
    if a.team:
        teams = [t for t in teams if t in set(a.team)]
    if not teams:
        sys.exit("No teams match the selection.")
    RUNS = os.path.join(out, "_runs", M_clean(state)); os.makedirs(RUNS, exist_ok=True)
    todo = [t for t in teams if not os.path.exists(os.path.join(RUNS, re.sub(r"[^A-Za-z0-9_.-]+", "_", t) + ".json"))]

    say("\nRUN PLAN")
    say(f"  State            {state}")
    say(f"  Scope            {a.lga + ' LGA' if a.lga else 'whole state'}; {len(teams):,} team maps ({len(teams) - len(todo):,} already done, {len(todo):,} to produce)")
    say(f"  Header line      {' | '.join(x for x in (cfg['campaign_name'], cfg['campaign_round'], cfg['coordination_body']) if x)}")
    say(f"  Movement tracks  {'computed shortest straight-line path per day' if cfg['routing'] else 'off'}")
    say(f"  Boundaries       {'LGA + adjoining wards + operational ward' if cfg['show_adjoining'] else 'operational ward only'}")
    say(f"  Unlocated        {'left off the map (no coordinates / outside ward / no day)' if cfg['exclude_unlocated'] else 'out-of-ward settlements plotted as supplied'}")
    say(f"  Workers          {a.workers}")
    say(f"  OUTPUT PATH      {os.path.abspath(out)}")
    json.dump(dict(inputs=found, config={k: v for k, v in cfg.items()}, teams=len(teams)), open(os.path.join(out, f"{M_clean(state)}_run_manifest.json"), "w"), indent=1, default=str)

    CFG, CTX, OUT, PNG = cfg, ctx, out, a.png
    done = 0; t1 = time.time()
    if todo:
        say("\nProducing maps ...")
        with mp.get_context("fork").Pool(a.workers) as pool:
            for _ in pool.imap_unordered(work, todo, chunksize=4):
                done += 1
                if done % 100 == 0 or done == len(todo):
                    rate = done / max(time.time() - t1, 1e-6)
                    say(f"  {done:,}/{len(todo):,}  ({rate:.1f} maps/s, about {max(0, (len(todo) - done) / rate / 60):.0f} min left)")

    # ---- register + QC
    R = []
    for t in teams:
        f = os.path.join(RUNS, re.sub(r"[^A-Za-z0-9_.-]+", "_", t) + ".json")
        if os.path.exists(f):
            R.append(json.load(open(f)))
    rows = []
    for r in sorted(R, key=lambda r: (str(r.get("lga")), str(r.get("ward")), str(r.get("team_no")).zfill(8))):
        ok = r["status"] == "MAP PRODUCED"
        rows.append(dict(State=r.get("state", state), LGA=r.get("lga", ""), Ward=r.get("ward", ""), Team=r.get("team_no", ""), TeamMapID=r["team"], Status=r["status"],
                         Settlements_workbook=r.get("n_workbook", ""), Settlements_mapped=r.get("n", 0),
                         Settlements_not_mapped=(r.get("n_workbook", 0) or 0) - (r.get("n", 0) or 0),
                         TP_workbook=r.get("tp_workbook", ""), TP_mapped=r.get("tp", 0), Active_days=len(r.get("days", [])),
                         Travel_km_straight_line=r.get("travel_km", ""), Insets=len(r.get("insets", [])),
                         Scale=("1:%d" % r["scale"]) if r.get("scale") else "",
                         File=os.path.relpath(os.path.join(r["dir"], r["stem"] + ".pdf"), out) if ok else "",
                         Computed_visit_order=" > ".join(r.get("route", [])), Issues=" | ".join(r.get("issues", []))))
    reg = pd.DataFrame(rows)
    reg_path = os.path.join(out, f"{M_clean(state)}_Production_Register.csv")
    reg.to_csv(reg_path, index=False)

    def cnt(key):
        return sum(int(m.group(1)) for r in R for i in r.get("issues", []) for m in [re.match(r"(\d+)", i)] if m and key in i)
    okr = [r for r in R if r["status"] == "MAP PRODUCED"]
    status = collections.Counter(r["status"] for r in R)
    lines = [f"{state} - Team Areas & Daily Settlement Plan maps - QC summary", "",
             f"Team maps in scope:            {len(teams):,}",
             f"Maps produced:                 {len(okr):,}"] + \
            [f"{k + ':':<31}{v:,}" for k, v in status.items() if k != "MAP PRODUCED"] + \
            [f"Settlements in workbook:       {sum(r.get('n_workbook', 0) or 0 for r in R):,}",
             f"Settlements mapped:            {sum(r['n'] for r in okr):,}",
             f"  not mapped, no coordinates:  {cnt('missing/zero'):,}",
             f"  not mapped, out of range:    {cnt('out-of-range'):,}",
             f"  not mapped, no planned day:  {cnt('no planned day'):,}",
             f"  outside assigned ward:       {cnt('fall outside'):,}",
             f"Target population in workbook: {sum(r.get('tp_workbook', 0) or 0 for r in R):,}",
             f"Target population mapped:      {sum(r['tp'] for r in okr):,}",
             f"Maps with settlements left off:{sum(1 for r in okr if r.get('dropped')):>6,}",
             f"Maps with more than 21 settlements (hard to read on A3): {sum(1 for r in okr if r['n'] > 21)}",
             "", "Issue types (maps affected):"]
    iss = collections.Counter(re.sub(r"\d+", "N", i.split(":")[0])[:70] for r in R for i in r.get("issues", []) if r["status"] != "FAILED")
    lines += [f"  {v:>5}  {k}" for k, v in iss.most_common()]
    failed = [r for r in R if r["status"] == "FAILED"]
    if failed:
        lines += ["", "FAILED teams:"] + [f"  {r['team']}: {r['issues'][0][:160]}" for r in failed]
    qc_path = os.path.join(out, f"{M_clean(state)}_QC_summary.txt")
    open(qc_path, "w").write("\n".join(lines) + "\n")

    if a.zip:
        say("\nZipping ward folders per LGA ...")
        root = os.path.join(out, M_clean(state))
        for lga in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            with zipfile.ZipFile(os.path.join(out, f"{M_clean(state)}_{lga}_Team_Maps_by_Ward.zip"), "w", zipfile.ZIP_DEFLATED) as z:
                for dp, _, fs in os.walk(os.path.join(root, lga)):
                    for f in sorted(fs):
                        if f.endswith(".pdf"):
                            z.write(os.path.join(dp, f), os.path.relpath(os.path.join(dp, f), out))

    say("\n" + "\n".join(lines))
    say("\nOUTPUTS")
    say(f"  Maps      {os.path.join(os.path.abspath(out), M_clean(state))}/<LGA>/<WARD>/*.pdf")
    say(f"  Register  {reg_path}")
    say(f"  QC        {qc_path}")
    say(f"  Total time {(time.time() - t0) / 60:.1f} min")
    if failed:
        sys.exit(2)


def M_clean(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(s)).strip("_").upper()


if __name__ == "__main__":
    main()
