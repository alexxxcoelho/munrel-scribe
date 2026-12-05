#!/usr/bin/env bash
# Pendant macOS de juge.ps1 : le professeur/juge de MunrelScribe sur
# llama-server (le binaire Metal que LM Studio embarque), port 8899, sans
# jeton. C'est ce que `munrel scribe prepare` interroge par défaut.
#
#   scripts/juge.sh demarrer                 # gemma-12b-qat (même professeur que Windows)
#   scripts/juge.sh demarrer qwen-27b        # Qwen3.8-27B déjà présent sur ce Mac
#   scripts/juge.sh arreter
#   scripts/juge.sh etat
#
# Ajouter un modèle : le télécharger dans LM Studio, puis l'inscrire dans
# catalogue() ci-dessous (chemin relatif à ~/.lmstudio/models).
set -euo pipefail

PORT=8899
CONTEXTE=32768
FILS=4
MODELS="$HOME/.lmstudio/models"
LOG="/tmp/munrel-juge.log"
PIDFILE="/tmp/munrel-juge.pid"

# bash 3.2 de macOS : pas de tableau associatif, un case fait l'affaire.
MODELES_CONNUS="gemma-12b-qat qwen-27b qwen-4b"
catalogue() {
  case "$1" in
    gemma-12b-qat) echo 'lmstudio-community/gemma-4-12B-it-QAT-GGUF/gemma-4-12B-it-QAT-Q4_0.gguf' ;;
    qwen-27b)      echo 'lmstudio-community/Qwen3.8-27B-GGUF/Qwen3.8-27B-Q4_K_M.gguf' ;;
    qwen-4b)       echo 'lmstudio-community/Qwen3-4B-Instruct-2507-GGUF/Qwen3-4B-Instruct-2507-Q4_K_M.gguf' ;;
    *) echo '' ;;
  esac
}

# Le plus récent backend Metal de LM Studio plutôt qu'un numéro qui périme.
llama_server() {
  ls -d "$HOME"/.lmstudio/extensions/backends/llama.cpp-mac-arm64-apple-metal-*/ 2>/dev/null \
    | sort -V | tail -n 1 | sed 's#/$#/llama-server#'
}

etat() {
  if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    echo "professeur en écoute sur 127.0.0.1:$PORT"
    curl -fsS "http://127.0.0.1:$PORT/v1/models" | sed 's/.*"id":"\([^"]*\)".*/  modèle : \1/'
  else
    echo "rien n'écoute sur 127.0.0.1:$PORT"
    return 1
  fi
}

demarrer() {
  local modele="${1:-gemma-12b-qat}"
  local rel; rel="$(catalogue "$modele")"
  [[ -n "$rel" ]] || { echo "modèle inconnu : $modele (connus : $MODELES_CONNUS)" >&2; exit 2; }
  local gguf="$MODELS/$rel"
  [[ -f "$gguf" ]] || { echo "GGUF absent : $gguf — téléchargez-le dans LM Studio" >&2; exit 2; }
  local bin; bin="$(llama_server)"
  [[ -x "$bin" ]] || { echo "llama-server introuvable dans ~/.lmstudio/extensions/backends" >&2; exit 2; }
  if etat >/dev/null 2>&1; then echo "déjà démarré"; etat; return 0; fi
  echo "démarrage de $modele sur :$PORT (journal : $LOG)"
  nohup "$bin" --model "$gguf" --alias "$modele" --host 127.0.0.1 --port "$PORT" \
    --ctx-size "$CONTEXTE" --n-gpu-layers 999 --parallel "$FILS" --jinja --no-webui \
    --flash-attn on >"$LOG" 2>&1 &
  echo $! >"$PIDFILE"
  for _ in $(seq 1 120); do
    if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then etat; return 0; fi
    sleep 1
  done
  echo "le serveur ne répond pas après 120 s — voir $LOG" >&2
  exit 1
}

arreter() {
  # Seulement le serveur qui tient NOTRE port : l'app Echo lance ses propres
  # llama-server (Scribe) sur des ports aléatoires.
  local pid; pid="$(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -z "$pid" ]]; then echo "rien à arrêter sur :$PORT"; return 0; fi
  if [[ "$(ps -o comm= -p "$pid")" != *llama-server* ]]; then
    echo "le port $PORT est tenu par '$(ps -o comm= -p "$pid")' (pid $pid), pas par llama-server — rien fait" >&2
    exit 1
  fi
  kill "$pid" && rm -f "$PIDFILE" && echo "arrêté (pid $pid)"
}

case "${1:-}" in
  demarrer) demarrer "${2:-}" ;;
  arreter) arreter ;;
  etat) etat ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
