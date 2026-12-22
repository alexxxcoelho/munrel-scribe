# -*- coding: utf-8 -*-
"""File d'entrainement LOCAL du round « donnees reelles » (2026-12).

Idee d'Alex : ne pas attendre que toutes les sources soient passees par le
professeur. Le goulot est GLM (a distance), pas le GPU : des que les paires
d'une source sont pretes et que l'ASR a libere le GPU, on entraine
« melange publie + cette source » pendant que GLM avance sur la suivante.
Quand toutes les sources d'une langue sont faites, un dernier run « melange
publie + toutes les sources ». Une variable par run : les donnees.

Pour chaque run, dans `<work>/runs/<run>/`, chaque etape laisse un temoin
`.fait_<etape>` et la file reprend la ou elle s'est arretee :

  paires    pairs_<src>.jsonl -> paires propres : lignes signalees par
            pii_scan ECARTEES (jamais reecrites), `source` pose, `held_out`
            exige sur chaque paire (sans lui, le jeu A/B partirait a
            l'entrainement)
  melange   melanger.py : melange publie + paires propres
  train     train.py --epochs 2 --batch 4 (profil nano, reglages publies)
  gguf      check_use_cache.py, puis convert_hf_to_gguf + Q4_K_M (b10816)
  evals     eval_synth (familles synthetiques), eval_itn, puis generations
            (gen_rocm) sur l'A/B historique de 80, les jeux de 40 de CHAQUE
            source deja prete, FLEURS et les cas reels ; FLEURS note.
            Les memes generations du build publie sont faites une fois par
            langue (`runs/publie-<l>`), pour l'A/B. Le juge (jev_ab) passe a
            part, quand la cle OpenRouter est la.

  SCRIBE_TRAVAIL_RACINE=~/scribe-travail python scribe/entrainement/file_reel.py
"""
import glob, json, os, re, subprocess, sys, time

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))       # scribe/
T = os.path.expanduser(os.environ.get("SCRIBE_TRAVAIL_RACINE", "~/scribe-travail"))
PY = os.path.join(T, "venv", "bin", "python")
LLAMA = os.path.join(T, "llamacpp")
RUNS = os.path.join(T, "runs")
DATA = os.path.join(T, "data")

# Ordre = celui de la file des chaines GLM (~/scribe-travail/file_chaines.sh).
SOURCES = [
    ("summre_train", "poc-fr/summre_train", "fr"),
    ("cfpp", "poc-fr/cfpp", "fr"),
    ("tcof", "poc-fr/tcof", "fr"),
    ("yodas_fr", "poc-fr/yodas", "fr"),
    ("ami", "poc-en/ami", "en"),
    ("eslo", "poc-fr/eslo", "fr"),
    ("voxpopuli_fr_train", "poc-fr/vox_train", "fr"),
    ("voxpopuli_en_train", "poc-en/vox_train", "en"),
]
# Runs combines demandes en cours de route (Alex, 2026-12-04 : « combiner
# tout ce qu'on a et voir »). Passent AVANT les sources, des que les leurs
# sont pretes ; une seule file = un seul entrainement a la fois sur le GPU.
COMBINES = [
    ("reel-fr-combi4", "fr", ["summre_train", "cfpp", "tcof", "yodas_fr"]),
    # memes sources, cibles aux nombres reecrits (2026-12-21) : seule
    # difference avec reel-fr-combi4, donc mesure propre de la correction.
    ("reel-fr-combi4-nombres", "fr", ["summre_train", "cfpp", "tcof", "yodas_fr"]),
    # melange synthetique v2 (2026-12-21 soir, apres lecture des cas reels) :
    # « 1er » au lieu de « 1 » dans itn/compo/cor_itn, + gen_heures (moins le
    # quart, deux heures dans une phrase) + gen_fidelite (negations orales,
    # « non » garde, signatures). Les deux meilleurs candidats du jour, rejoues.
    ("reel-fr-vox-v2", "fr", ["voxpopuli_fr_train"], "v2"),
    ("reel-fr-tout-v2", "fr", ["summre_train", "cfpp", "tcof", "yodas_fr", "eslo",
                               "voxpopuli_fr_train"], "v2"),
]
MIX = {"fr":os.path.join(DATA, "mix", "pairs_mix.jsonl"),
       "en": os.path.join(DATA, "mix", "pairs_mix_en.jsonl"),
       ("fr", "v2"): os.path.join(DATA, "mix", "pairs_mix_v2.jsonl")}
PUBLIE = {"fr": os.path.join(T, "builds", "publie-nano-fr"),
          "en": os.path.join(T, "builds", "publie-nano-en")}
FAMILLES = ["compo", "cor_itn", "correction", "forme", "itn", "paragraphes", "termes",
            "heures", "fidelite"]   # les deux dernieres : francais seulement (fichier absent en anglais, saute)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def lancer(cmd, cwd=None, env=None, sortie=None):
    # Un seul cache HF pour tous les runs : sans lui, chaque script poserait
    # HF_HOME a cote de son SCRIBE_TRAVAIL et retelechargerait la base.
    e = dict(os.environ, HF_HOME=os.path.join(T, "hf"), TOKENIZERS_PARALLELISM="false", **(env or {}))
    log("$", " ".join(cmd)[:200])
    with open(sortie, "a", encoding="utf-8") if sortie else open(os.devnull, "w") as f:
        r = subprocess.run(cmd, cwd=cwd, env=e, stdout=f if sortie else None, stderr=subprocess.STDOUT if sortie else None)
    if r.returncode:
        raise RuntimeError("echec (%d) : %s" % (r.returncode, " ".join(cmd)[:200]))


def etape(run_dir, nom, fn):
    temoin = os.path.join(run_dir, ".fait_" + nom)
    if os.path.exists(temoin):
        return
    log("[%s] %s" % (os.path.basename(run_dir), nom))
    fn()
    open(temoin, "w").close()


def gpu_libre():
    """L'ASR (Cohere sur Vulkan) et un llama-server ne doivent pas partager le
    GPU avec l'entrainement (prompt du round)."""
    r = subprocess.run(["pgrep", "-f", "asr_cohere.py transcrire|llama-server"], capture_output=True)
    return r.returncode != 0


def source_prete(src, dossier):
    d = os.path.join(T, dossier)
    lg = os.path.join(T, "logs", "chaine_%s.log" % src)
    return (os.path.exists(lg) and re.search(r"### \S+ %s : FIN" % re.escape(src), open(lg, encoding="utf-8").read())
            and os.path.exists(os.path.join(d, "pairs_%s.jsonl" % src)))


# ── etapes ──────────────────────────────────────────────────────────────────

def paires_propres(src, dossier, dst):
    d = os.path.join(T, dossier)
    pairs = os.path.join(d, "pairs_%s.jsonl" % src)
    # pii_scan lit la ligne JSON entiere : sur VoxPopuli, l'identifiant de
    # seance (`20090112-0900`) passait pour un telephone et TOUTES les paires
    # tombaient. On ne lui donne que le texte, ligne pour ligne.
    textes = dst + ".textes.jsonl"
    with open(textes, "w", encoding="utf-8") as f:
        for l in open(pairs, encoding="utf-8"):
            r = json.loads(l)
            f.write(json.dumps({"dirty": r.get("dirty", ""), "clean": r.get("clean", "")}, ensure_ascii=False) + "\n")
    rapport = subprocess.run([PY, "-I", os.path.join(RACINE, "pipeline", "pii_scan.py"), textes,
                              "--noms", os.path.join(RACINE, "pipeline", "noms_bannis.txt")],
                             capture_output=True, text=True).stdout
    os.remove(textes)
    signalees = {int(m.group(1)) for m in re.finditer(r"^.*?:(\d+)\s", rapport, re.M)}
    n = garde = 0
    with open(dst, "w", encoding="utf-8") as f:
        for i, l in enumerate(open(pairs, encoding="utf-8"), 1):
            n += 1
            if i in signalees:
                continue
            r = json.loads(l)
            if "held_out" not in r:
                raise RuntimeError("%s:%d sans held_out — le jeu A/B fuirait" % (pairs, i))
            r["source"] = src
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            garde += 1
    with open(dst + ".pii.txt", "w", encoding="utf-8") as f:
        f.write(rapport)
    log("  %s : %d paires, %d ecartees par pii_scan, %d gardees" % (src, n, len(signalees), garde))


def evals(modele, lang, out, sources_pretes):
    """Generations et scores d'un modele (dossier HF) dans `out`."""
    os.makedirs(out, exist_ok=True)
    env = {"SCRIBE_TRAVAIL": out, "SCRIBE_LANG": lang}
    suf = "" if lang == "fr" else "_en"
    journal = os.path.join(out, "evals.log")
    for fam in FAMILLES:
        p = os.path.join(DATA, lang, "pairs", "pairs_%s%s.jsonl" % (fam, suf))
        if os.path.exists(p) and not glob.glob(os.path.join(out, "evalsynth_*_pairs_%s%s.json" % (fam, suf))):
            lancer([PY, "-I", os.path.join(RACINE, "bancs", "eval_synth.py"), modele, p], env=env, sortie=journal)
    itn = os.path.join(out, "pairs_itn.jsonl")
    if not os.path.exists(itn):
        os.symlink(os.path.join(DATA, lang, "pairs", "pairs_itn%s.jsonl" % suf), itn)
    if not glob.glob(os.path.join(out, "eval_itn_*.json")):
        lancer([PY, "-I", os.path.join(RACINE, "bancs", "eval_itn.py"), modele], env=env, sortie=journal)
    jeux = {"ab80": os.path.join(DATA, lang, "corpus", "eval_set_%s.jsonl" % lang),
            "fleurs": os.path.join(T, "fleurs", "fleurs_%s_eval.jsonl" % ("fr_fr" if lang == "fr" else "en_us"))}
    for src, dossier, l in SOURCES:
        if l == lang and src in sources_pretes:
            jeux["ab40_" + src] = os.path.join(T, dossier, "eval_set_%s.jsonl" % src)
    for p in sorted(glob.glob(os.path.join(RACINE, "bancs", "cas_reels", "*_%s.jsonl" % lang))):
        jeux["cas_" + os.path.basename(p)[:-6]] = p
    gen = os.path.join(out, "gen")
    os.makedirs(gen, exist_ok=True)
    for nom, p in jeux.items():
        dst = os.path.join(gen, nom + ".jsonl")
        if os.path.exists(p) and not os.path.exists(dst):
            lancer([PY, "-I", os.path.join(RACINE, "entrainement", "gen_rocm.py"), modele, p, dst + ".part"], env=env, sortie=journal)
            os.replace(dst + ".part", dst)


def scorer_fleurs(lang, publie_out, out):
    l = "fr_fr" if lang == "fr" else "en_us"
    with open(os.path.join(out, "fleurs.txt"), "w", encoding="utf-8") as f:
        subprocess.run([PY, "-I", os.path.join(RACINE, "bancs", "fleurs.py"), "scorer",
                        os.path.join(T, "fleurs", "fleurs_%s_ref.jsonl" % l),
                        os.path.join(publie_out, "gen", "fleurs.jsonl"), os.path.join(out, "gen", "fleurs.jsonl")],
                       stdout=f, stderr=subprocess.STDOUT)


def run(nom, lang, sources, sources_pretes, variante=None):
    rd = os.path.join(RUNS, nom)
    os.makedirs(rd, exist_ok=True)
    propres = []
    for src, dossier, _ in sources:
        p = os.path.join(rd, "pairs_%s_propres.jsonl" % src)
        etape(rd, "paires_" + src, lambda src=src, dossier=dossier, p=p: paires_propres(src, dossier, p))
        propres.append(p)
    mix = os.path.join(rd, "mix.jsonl")
    etape(rd, "melange", lambda: lancer(
        [PY, "-I", os.path.join(RACINE, "pipeline", "melanger.py"), mix,
         MIX[(lang, variante)] if variante else MIX[lang]] + propres,
        env={"SCRIBE_TRAVAIL": rd}, sortie=os.path.join(rd, "melange.log")))
    modele = os.path.join(rd, "modele")

    def entrainer():
        while not gpu_libre():
            log("  GPU occupe (ASR ou llama-server), j'attends")
            time.sleep(300)
        lancer([PY, "-I", os.path.join(RACINE, "entrainement", "train.py"), "--pairs", mix, "--out", modele,
                "--epochs", "2", "--batch", "4"], env={"SCRIBE_TRAVAIL": rd, "SCRIBE_LANG": lang},
               sortie=os.path.join(rd, "train.log"))
    etape(rd, "train", entrainer)

    def gguf():
        lancer([PY, "-I", os.path.join(RACINE, "entrainement", "check_use_cache.py"), modele], sortie=os.path.join(rd, "gguf.log"))
        bf16 = os.path.join(rd, "modele-bf16.gguf")
        lancer([PY, os.path.join(LLAMA, "convert_hf_to_gguf.py"), modele, "--outtype", "bf16", "--outfile", bf16],
               env={"PYTHONPATH": os.path.join(LLAMA, "gguf-py")}, sortie=os.path.join(rd, "gguf.log"))
        lancer([os.path.join(LLAMA, "build", "bin", "llama-quantize"), bf16, os.path.join(rd, "%s-Q4_K_M.gguf" % nom), "Q4_K_M"],
               sortie=os.path.join(rd, "gguf.log"))
        os.remove(bf16)
    etape(rd, "gguf", gguf)

    publie_out = os.path.join(RUNS, "publie-" + lang)
    etape(rd, "evals", lambda: (evals(PUBLIE[lang], lang, publie_out, sources_pretes),
                                evals(modele, lang, os.path.join(rd, "evals"), sources_pretes),
                                scorer_fleurs(lang, publie_out, os.path.join(rd, "evals"))))
    log("[%s] FINI" % nom)


def main():
    os.makedirs(RUNS, exist_ok=True)
    for l in ("fr", "en"):
        f = os.path.join(T, "fleurs", "fleurs_%s_eval.jsonl" % ("fr_fr" if l == "fr" else "en_us"))
        if not os.path.exists(f):
            lancer([PY, "-I", os.path.join(RACINE, "bancs", "fleurs.py"), "entrees", os.path.join(T, "fleurs"),
                    "fr_fr" if l == "fr" else "en_us"], env={"SCRIBE_LANG": l})
    faits, en_echec = set(), set()
    while True:
        pretes = {s for s, d, _ in SOURCES if source_prete(s, d)}
        a_faire = [(c[0], c[2], c[1]) for c in COMBINES
                   if set(c[2]) <= pretes and c[0] not in faits | en_echec]
        variantes = {c[0]: c[3] for c in COMBINES if len(c) > 3}
        a_faire += [(s, d, l) for s, d, l in SOURCES if s in pretes and s not in faits | en_echec]
        for lang in ("fr", "en"):
            toutes = [x for x in SOURCES if x[2] == lang]
            if all(s in faits for s, _, _ in toutes) and "tout_" + lang not in faits | en_echec:
                a_faire.append(("tout_" + lang, None, lang))
        if not a_faire:
            if all(s in faits | en_echec for s, _, _ in SOURCES) and {"tout_fr", "tout_en"} <= faits | en_echec:
                log("FIN", "echecs :", sorted(en_echec) or "aucun")
                return
            time.sleep(300)
            continue
        s, d, l = a_faire[0]
        try:
            if isinstance(d, list):
                run(s, l, [x for x in SOURCES if x[0] in d], pretes, variantes.get(s))
            elif d is None:
                run("reel-%s-tout" % l, l, [x for x in SOURCES if x[2] == l], pretes)
            else:
                run("reel-%s-%s" % (l, s), l, [(s, d, l)], pretes)
            faits.add(s)
        except Exception as e:
            log("ECHEC %s : %s" % (s, e))
            en_echec.add(s)


if __name__ == "__main__":
    main()
