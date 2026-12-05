#!/usr/bin/env bash
# Interactive launcher: lists the inputs, asks for the state and the OUTPUT STORAGE PATH,
# builds the image if needed and runs the production in Docker.
#
#   ./run.sh                      ask for everything
#   ./run.sh -i ./input -o /path/to/output -s Yobe [extra run.py options]
set -euo pipefail
IMAGE="${DIP_IMAGE:-dipmaps:latest}"
HERE="$(cd "$(dirname "$0")" && pwd)"
IN=""; OUT=""; STATE=""; EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    -i|--input)  IN="$2"; shift 2;;
    -o|--output) OUT="$2"; shift 2;;
    -s|--state)  STATE="$2"; shift 2;;
    *) EXTRA+=("$1"); shift;;
  esac
done

cat <<'TXT'
================================================================================
TEAM AREAS & DAILY SETTLEMENT PLAN MAPS  -  Docker launcher
================================================================================
Put these files in ONE input folder (file names only need to contain the keyword):

  REQUIRED
    *.xlsx            Settlement DIP workbook (state, LGA, ward, settlement, lat, lon,
                      under-five target, accessibility, day planned, team, team map ID)
    *ward*.gpkg       Ward boundaries with state, LGA and ward name fields

  OPTIONAL (drawn when present)
    *road*.gpkg       Roads                *waterway*.gpkg   Rivers and streams
    *waterbody*.gpkg  Lakes, reservoirs    *health*.gpkg     Health facilities
    *school*.gpkg     Schools              *mosque*.gpkg     Mosques
    *church*.gpkg     Churches             *market*.gpkg     Markets
    logo_left.png / logo_right.png         Replace the built-in logos
    config.json                            Overrides (see config.example.json)
================================================================================
TXT

command -v docker >/dev/null || { echo "Docker is not installed or not on PATH."; exit 1; }

[ -n "$IN" ] || read -r -p "Input folder [${HERE}/input]: " IN
IN="${IN:-${HERE}/input}"
[ -d "$IN" ] || { echo "Input folder not found: $IN"; exit 1; }
IN="$(cd "$IN" && pwd)"

if [ -z "$OUT" ]; then
  read -r -p "Output storage path (where maps and reports will be saved): " OUT
fi
[ -n "$OUT" ] || { echo "An output storage path is required."; exit 1; }
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Building image $IMAGE ..."; docker build -t "$IMAGE" "$HERE"
fi

if [ -z "$STATE" ]; then
  docker run --rm -v "$IN":/data/input:ro "$IMAGE" --input /data/input --list-inputs || true
  read -r -p "State to produce (as written in the workbook): " STATE
fi
[ -n "$STATE" ] || { echo "A state is required."; exit 1; }

HAS_CAMPAIGN=0
for x in "${EXTRA[@]:-}"; do case "$x" in --campaign-name*) HAS_CAMPAIGN=1;; esac; done
if [ "$HAS_CAMPAIGN" = 0 ] && [ ! -f "$IN/config.json" ] && [ -t 0 ]; then
  read -r -p "Campaign name for the header [Vaccination Campaign]: " CN
  read -r -p "Campaign round (blank to omit): " CR
  read -r -p "Coordination body (blank to omit): " CB
  [ -n "${CN:-}" ] && EXTRA+=(--campaign-name "$CN")
  [ -n "${CR:-}" ] && EXTRA+=(--campaign-round "$CR")
  [ -n "${CB:-}" ] && EXTRA+=(--coordination-body "$CB")
fi

echo
echo "Input : $IN"
echo "Output: $OUT"
echo "State : $STATE"
echo
exec docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$IN":/data/input:ro \
  -v "$OUT":/data/output \
  "$IMAGE" --input /data/input --output /data/output --state "$STATE" ${EXTRA[@]+"${EXTRA[@]}"}
