#!/usr/bin/env bash
# Une source de parole reelle, des unites aux paires : le circuit de
# TRAINING.md §2-§4, identique pour toutes les sources du round « donnees
# reelles » (2026-12). Chaque etape reprend la ou elle s'est arretee.
#
#   scripts/chaine_source.sh <dossier> <source> <fr|en>
#
# Le dossier contient <source>_unit_jobs.jsonl et <source>_unit_ref.jsonl,
# ecrits par le script corpus de la source (scribe/corpus/<source>.py).
#
# Fournisseur : z.ai (GLM-5.3-Flash) pour le QC, le professeur et l'arbitrage,
# decision d'Alex du 2026-12-04, apres banc (accord QC avec Gemma 87 %, kappa
# 0,69 ; professeur a zero valeur inventee). Pour revenir a Gemma local :
# QC_PROVIDER=llamacpp POC_PROVIDER=llamacpp et un llama-server sur :8899.
set -euo pipefail

DOSSIER=$1; SRC=$2; LANGUE=$3
RACINE=$(cd "$(dirname "$0")/.." && pwd)
S=$RACINE/scribe
PY=${SCRIBE_PY:-python}
ASR_PY=${SCRIBE_ASR_PY:-$PY}
export SCRIBE_TRAVAIL=$DOSSIER SCRIBE_LANG=$LANGUE
export QC_PROVIDER=${QC_PROVIDER:-zai} POC_PROVIDER=${POC_PROVIDER:-zai}
cd "$DOSSIER"

etape() { echo "### $(date +%T) $SRC : $*"; }

# Echantillon (round « donnees reelles », decision d'Alex : 100 000 unites en
# tout pour le premier essai) : si `<source>_unit_jobs_ech.jsonl` existe
# (scribe/corpus/echantillonner.py), seules ces unites sont transcrites puis
# traitees, et la sortie Cohere est filtree sur elles.
JOBS=${SRC}_unit_jobs.jsonl
COH=cohere_${SRC}.jsonl
[ -f "${SRC}_unit_jobs_ech.jsonl" ] && JOBS=${SRC}_unit_jobs_ech.jsonl

etape "ASR Cohere ($JOBS)"
"$ASR_PY" -I -u "$S/corpus/asr_cohere.py" transcrire "$JOBS" "cohere_${SRC}.jsonl" 2>&1 \
  | grep -vE "ggml|^cohere|radv|vulkan|load_backend" || true
if [ "$JOBS" != "${SRC}_unit_jobs.jsonl" ]; then
  COH=cohere_${SRC}_ech.jsonl
  "$PY" -I - "$JOBS" "cohere_${SRC}.jsonl" "$COH" <<'EOF'
import json, sys
ids = {json.loads(l)["id"] for l in open(sys.argv[1], encoding="utf-8")}
with open(sys.argv[3], "w", encoding="utf-8") as f:
    for l in open(sys.argv[2], encoding="utf-8"):
        if json.loads(l)["id"] in ids:
            f.write(l)
EOF
fi

etape "triage"
"$PY" -I "$S/corpus/triage_units.py" "$COH" "${SRC}_unit_ref.jsonl" "$SRC"
"$PY" -I - "$SRC" "$COH" <<'EOF'
import json, sys
s, coh = sys.argv[1], sys.argv[2]
garder = set(json.load(open(s + "_units_clear.json"))) | set(json.load(open(s + "_units_doubt.json")))
with open(s + "_qc_in_all.jsonl", "w", encoding="utf-8") as f:
    for l in open(coh, encoding="utf-8"):
        if json.loads(l)["id"] in garder:
            f.write(l)
EOF

etape "QC ($QC_PROVIDER)"
"$PY" -I -u "$S/pipeline/qc_pass.py" "${SRC}_qc_in_all.jsonl" "${SRC}_unit_ref.jsonl" "qc_${SRC}.jsonl" | tail -6

etape "preparer_unites (jeu A/B de 40)"
"$PY" -I "$S/pipeline/preparer_unites.py" "$COH" "qc_${SRC}.jsonl" "${SRC}_unit_ref.jsonl" \
  "units_${SRC}.jsonl" "eval_set_${SRC}.jsonl" "$SRC" 40

etape "professeur + filtre + arbitrage ($POC_PROVIDER)"
"$PY" -I -u "$S/pipeline/teach.py" "units_${SRC}.jsonl" "pairs_${SRC}.jsonl" | grep -vE "^\s+[0-9]+/" | tail -8

etape "valider_paires"
"$PY" -I "$S/pipeline/valider_paires.py" "pairs_${SRC}.jsonl" --lang "$LANGUE" | tail -15 || true

etape "pii_scan"
"$PY" -I "$S/pipeline/pii_scan.py" --noms "$S/pipeline/noms_bannis.txt" "pairs_${SRC}.jsonl" > "pii_${SRC}.txt" 2>&1 || true
tail -1 "pii_${SRC}.txt"
etape "FIN"
