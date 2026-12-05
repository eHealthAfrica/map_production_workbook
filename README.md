# Team Areas & Daily Settlement Plan maps (Docker)

Produces one A3 landscape PDF per vaccination team for a whole state, from the settlement DIP
workbook and your spatial layers. This is the process used for Sokoto, Yobe and Zamfara.

## Quick start

```bash
# 1. put the input files in one folder (see "Inputs")
# 2. run the launcher; it lists the inputs and asks for the state and the output storage path
./run.sh
```

Non-interactive:

```bash
./run.sh -i /path/to/input -o /path/to/output -s Yobe \
  --campaign-name "December 2026 Vaccination Campaign" \
  --campaign-round NIPDs \
  --coordination-body "National Emergency Operation Center"
```

Plain Docker, without the launcher:

```bash
docker build -t dipmaps .
docker run --rm \
  -v /path/to/input:/data/input:ro \
  -v /path/to/output:/data/output \
  dipmaps --input /data/input --output /data/output --state Yobe
```

The output storage path is always required: `run.sh` asks for it, and `run.py` asks for it (or
stops) when `--output` / `DIP_OUTPUT` is not set.

## Inputs

All inputs go in one folder. Files are found by keyword in the file name, so
`3dc10258-ward.gpkg` and `ward.gpkg` both work. Run `--list-inputs` to see what was found.

| Input | Required | File name contains | Used for |
|---|---|---|---|
| Settlement DIP workbook | yes | `.xlsx` (newest wins) | Settlements, coordinates, team, day, target population, accessibility |
| Ward boundaries | yes | `ward` | Operational ward, adjoining wards, LGA outline, in-ward check |
| Roads | no | `road` | Map context |
| Waterways | no | `waterway` | Map context |
| Water bodies | no | `waterbody` | Map context |
| Health facilities | no | `health` | Landmark symbols |
| Schools | no | `school` | Landmark symbols |
| Mosques | no | `mosque` | Landmark symbols |
| Churches | no | `church` | Landmark symbols |
| Markets | no | `market` | Landmark symbols |
| Logos | no | `logo_left.*`, `logo_right.*` | Replace the built-in header and footer logos |
| `config.json` | no | exactly `config.json` | Overrides; see `config.example.json` |

Spatial layers may cover the whole country; only features in the state are loaded. Any CRS is
accepted; maps are drawn in the UTM zone of each team.

### Workbook columns

Detected automatically (case and punctuation ignored). Map them under `"fields"` in
`config.json` if your names differ.

| Meaning | Detected from |
|---|---|
| Settlement ID | `Settlement ID` |
| State / LGA / Ward | `State`, `LGAs` or `LGA`, `Wards` or `Ward` |
| Settlement name | `Settlements` or `Settlement` |
| Latitude / Longitude | `Latitude`, `Longitude` (WGS 84 decimal degrees) |
| Under-five target | any column containing `target` |
| Accessibility | any column containing `access` (Fully Accessible / Partially Accessible / Inaccessible) |
| Planned day(s) | any column containing `day` (`Day 1`, `Day 1, 2`, ...) |
| Team number | `Team` |
| Team map ID | `Teammapid` (one map per distinct value) |

### Ward layer fields

`statename`, `lganame`, `wardname` by default; set `"ward_fields"` in `config.json` otherwise.

## Run parameters

| Option | Environment variable | Meaning |
|---|---|---|
| `--input` | `DIP_INPUT` | Input folder (default `/data/input`) |
| `--output` | `DIP_OUTPUT` | **Output storage path** (asked for if omitted) |
| `--state` | `DIP_STATE` | State to produce (asked for if omitted) |
| `--lga` | | Only this LGA |
| `--team` | | Only this team map ID (repeatable) |
| `--campaign-name` | `DIP_CAMPAIGN_NAME` | Header text, e.g. `December 2026 Vaccination Campaign` |
| `--campaign-round` | `DIP_CAMPAIGN_ROUND` | Header text, e.g. `NIPDs` |
| `--coordination-body` | `DIP_COORDINATION_BODY` | Header text |
| `--workers` | `DIP_WORKERS` | Parallel processes (default: all CPUs) |
| `--zip` | | Also write one zip of ward folders per LGA |
| `--png` | | Also write a 300 dpi PNG per team (slow, large) |
| `--keep-unlocated` | | Plot settlements that fall outside their ward instead of leaving them off |
| `--no-tracks` | | Do not draw movement tracks |
| `--no-adjoining` | | Show only the operational ward boundary |
| `--no-auto-alias` | | Do not fuzzy-match ward spellings |
| `--list-inputs` | | Show what was found in the input folder and stop |

## Outputs

```
<output>/
  <STATE>/<LGA>/<WARD>/<STATE>_<LGA>_<WARD>_Team<N>_Map.pdf   one A3 map per team
  <STATE>_Production_Register.csv    every team: status, counts, travel, visit order, issues, file
  <STATE>_QC_summary.txt             totals and issue counts
  <STATE>_ward_alias_log.csv         ward names matched by spelling, or with no boundary
  <STATE>_run_manifest.json          inputs and settings used
  <STATE>_<LGA>_Team_Maps_by_Ward.zip   only with --zip
  _runs/<STATE>/                     per-team run records (makes the run resumable)
```

Re-running the same command continues where it stopped. Delete `_runs/<STATE>` to redo a state.

## Rules the process applies

- **Settlements left off the map:** no or zero coordinates, coordinates out of range, no planned
  day, or outside the assigned ward boundary. Header and panel totals then cover mapped
  settlements only and the map says how many were left off. Teams with nothing left get no map.
- **Movement tracks are computed, not supplied.** The order is the shortest straight-line path
  through each day's settlements, chained day to day. Distances are straight-line. A visit
  sequence column in the workbook is not used yet.
- **Boundaries:** operational ward, adjoining wards and the LGA outline.
- **Accessibility:** label colour and location symbol (green / yellow / red). Missing classes
  are shown grey and flagged; nothing is inferred.
- **Insets:** up to two per map for tight clusters.
- **Ward spellings** that differ between workbook and boundary layer are matched within the
  same LGA when at least 80% similar, and logged. Check `<STATE>_ward_alias_log.csv`.
- **No basemap.** Background is your supplied layers only.
- **Team IDs with no team number** are labelled `Unassigned`. Maps with more than about 21
  settlements are hard to read on one A3 page and are counted in the QC summary.

## Performance

About 1 to 2 maps per second per CPU core. A state of 2,500 teams takes roughly 20 to 40
minutes on a 2-core machine. Memory: allow 4 GB.
