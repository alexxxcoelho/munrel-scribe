"""Ecran des modeles de base candidats pour le prochain fine-tune de Scribe.

Pas d'entrainement : chaque GGUF passe sur le llama-server embarque de Dictate
(celui que l'app livrerait), avec le meme prompt few-shot, sur les cas reels
ecrits a la main (`cas_reels/*.jsonl`, format {id, control, dirty, attendu}).
Le Scribe-Nano publie passe aussi, avec SON format (prompt systeme + ligne de
controle) : c'est la barre fine-tunee, pas un concurrent a armes egales.

Ce que l'ecran dit de fiable : memoire, vitesse de prefill/decodage, et si
l'architecture tourne sur le runtime epingle. Ce qu'il dit de grossier : la
qualite (un modele de base en few-shot n'est pas un modele fine-tune). Il sert
a eliminer, jamais a choisir.

    python3 ecran_bases.py <dossier_gguf> <sortie_dir> [--runtime <llama-server>]
"""
import argparse
import difflib
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
CAS = os.path.join(ICI, "cas_reels")
RUNTIME = os.path.join(ICI, "../../../munrel-echo/src-tauri/resources/scribe-runtime/llama-server")
PORT = 8931

# Prompt systeme du runtime (libs/munrel-scribe-runtime), pour le Nano seulement.
SYSTEM_PROMPT = (
    "You are a text normalizer for speech-to-text transcripts. The input begins with a "
    "control line specifying the styling, structure, and context settings; clean the "
    "transcript to match those settings and output only the cleaned text."
)

CONSIGNE = (
    "Each input is a raw speech-to-text transcript preceded by a control line. "
    "Rewrite it as clean written text that follows the control line: fix punctuation "
    "and casing, drop fillers and false starts, keep the last correction, write numbers, "
    "dates, amounts and units in digits, keep every fact. Output only the cleaned text.\n\n"
)

# Exemples few-shot : retires du score, fixes, un par famille de piege.
SHOTS = {
    "fr": ["final_fr:4-cor-itn", "email_fr:e5", "regr_fr:r1", "terms_fr:t1"],
    "en": ["final_en:4-cor-itn", "email_en:e5-complet", "regr_en:r1", "terms_en:t1-deformes"],
}


def charger():
    cas = []
    for chemin in sorted(glob.glob(os.path.join(CAS, "*.jsonl"))):
        fichier = os.path.basename(chemin)[:-6]
        lang = fichier.rsplit("_", 1)[1]
        for ligne in open(chemin, encoding="utf-8"):
            if ligne.strip():
                c = json.loads(ligne)
                c["cle"], c["lang"] = "%s:%s" % (fichier, c["id"]), lang
                cas.append(c)
    return cas


def choisir_shots(cas):
    """Les SHOTS nommes s'ils existent, sinon le premier cas de chaque fichier."""
    par_cle = {c["cle"]: c for c in cas}
    shots = {}
    for lang in ("fr", "en"):
        voulus = [par_cle[k] for k in SHOTS[lang] if k in par_cle]
        if len(voulus) < 3:
            vus, voulus = set(), []
            for c in cas:
                f = c["cle"].split(":")[0]
                if c["lang"] == lang and f not in vus and c["attendu"]:
                    vus.add(f)
                    voulus.append(c)
        shots[lang] = voulus[:4]
    return shots


def bloc(c, sortie=None):
    s = "### Input\n%s\n%s\n### Output\n" % (c["control"], c["dirty"])
    return s + (sortie + "\n\n" if sortie is not None else "")


def prompt_fewshot(c, shots):
    return CONSIGNE + "".join(bloc(s, s["attendu"]) for s in shots[c["lang"]]) + bloc(c)


def post(chemin, corps, delai=180):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, chemin),
                                 data=json.dumps(corps).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.loads(r.read())


def attendre_pret(proc, delai=180):
    t0 = time.time()
    while time.time() - t0 < delai:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % PORT, timeout=2) as r:
                if json.loads(r.read()).get("status") == "ok":
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def rss_mo(pid):
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout
    return round(int(out.strip() or 0) / 1024)


NOMBRE = re.compile(r"\d[\d.,'  ]*")


def nombres(t):
    return sorted(re.sub(r"[.,'  ]", "", n) for n in NOMBRE.findall(t))


def noter(attendu, sortie):
    a, s = attendu.strip(), sortie.strip()
    ref_n = nombres(a)
    return {
        "exact": a == s,
        "ratio": round(difflib.SequenceMatcher(None, a, s).ratio(), 3),
        # Valeurs numeriques : memes chiffres, quel que soit le formatage.
        "nombres_ok": (nombres(s) == ref_n) if ref_n else None,
        "longueur": round(len(s) / max(1, len(a)), 2) if a else (0.0 if not s else 9.9),
    }


def messages_fewshot(c, shots):
    """Les memes exemples, en tours de chat : le format juste pour un modele Instruct."""
    m = [{"role": "system", "content": CONSIGNE.strip()}]
    for s in shots[c["lang"]]:
        m += [{"role": "user", "content": "%s\n%s" % (s["control"], s["dirty"])},
              {"role": "assistant", "content": s["attendu"]}]
    return m + [{"role": "user", "content": "%s\n%s" % (c["control"], c["dirty"])}]


def generer(c, shots, natif, chat=False):
    n_max = int(len(c["dirty"]) / 3 * 1.5) + 48
    if chat:
        d = post("/v1/chat/completions", {"messages": messages_fewshot(c, shots), "temperature": 0.0,
                                          "top_k": 1, "max_tokens": n_max})
        return d["choices"][0]["message"]["content"], d.get("timings", {})
    if natif:
        d = post("/v1/chat/completions", {
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": "%s\n%s" % (c["control"], c["dirty"])}],
            "temperature": 0.0, "top_k": 1, "max_tokens": n_max,
            "chat_template_kwargs": {"enable_thinking": False}})
        return d["choices"][0]["message"]["content"], d.get("timings", {})
    d = post("/completion", {"prompt": prompt_fewshot(c, shots), "temperature": 0.0, "top_k": 1,
                             "n_predict": n_max, "stop": ["\n###", "\n\n\n", "### Input"],
                             "cache_prompt": True})
    return d["content"], d.get("timings", {})


def passer(gguf, runtime, cas, shots, sortie_dir, chat=False):
    nom = os.path.basename(gguf)[:-5] + ("-chat" if chat else "")
    natif = "MunrelScribe" in nom
    lang_seule = "-fr-" in nom and "fr" or "-en-" in nom and "en" or None
    log = open(os.path.join(sortie_dir, nom + ".server.log"), "w")
    proc = subprocess.Popen([runtime, "-m", gguf, "--jinja", "--port", str(PORT), "-ngl", "99", "-c", "4096",
                             "-np", "1", "--no-webui"], stdout=log, stderr=subprocess.STDOUT)
    res = {"modele": nom, "taille_mo": round(os.path.getsize(gguf) / 1e6), "natif": natif}
    try:
        t0 = time.time()
        if not attendre_pret(proc):
            res["erreur"] = "le runtime ne charge pas ce modele (voir %s.server.log)" % nom
            return res
        res["chargement_s"] = round(time.time() - t0, 1)
        lignes, pre, dec, murs = [], [], [], []
        cles_shots = {s["cle"] for l in shots.values() for s in l}
        for c in cas:
            if c["cle"] in cles_shots or (lang_seule and c["lang"] != lang_seule):
                continue
            t = time.time()
            try:
                txt, tm = generer(c, shots, natif, chat)
            except Exception as e:  # une requete qui casse ne tue pas l'ecran
                txt, tm = "<<ERREUR %s>>" % e, {}
            mur = time.time() - t
            note = noter(c["attendu"], txt)
            lignes.append(dict(cle=c["cle"], lang=c["lang"], dirty=c["dirty"], attendu=c["attendu"],
                               sortie=txt.strip(), mur_s=round(mur, 3), **note))
            if tm:
                pre.append(tm.get("prompt_per_second", 0))
                dec.append(tm.get("predicted_per_second", 0))
            murs.append(mur)
        res["rss_mo"] = rss_mo(proc.pid)
        with open(os.path.join(sortie_dir, nom + ".jsonl"), "w", encoding="utf-8") as f:
            for l in lignes:
                f.write(json.dumps(l, ensure_ascii=False) + "\n")
        mid = lambda v: round(sorted(v)[len(v) // 2], 1) if v else None
        for lang in ("fr", "en"):
            sous = [l for l in lignes if l["lang"] == lang]
            if not sous:
                continue
            nb = [l["nombres_ok"] for l in sous if l["nombres_ok"] is not None]
            res[lang] = {"n": len(sous),
                         "exact": sum(l["exact"] for l in sous),
                         "ratio_moy": round(sum(l["ratio"] for l in sous) / len(sous), 3),
                         "nombres_ok": "%d/%d" % (sum(nb), len(nb)),
                         "derive": sum(1 for l in sous if l["longueur"] > 1.6 or l["longueur"] < 0.5)}
        res["prefill_tok_s"], res["decode_tok_s"] = mid(pre), mid(dec)
        res["mur_median_s"] = round(sorted(murs)[len(murs) // 2], 3) if murs else None
        return res
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("modeles", nargs="+", help="dossiers ou fichiers .gguf")
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--runtime", default=os.path.normpath(RUNTIME))
    ap.add_argument("--chat", action="store_true", help="few-shot en tours de chat (modeles Instruct)")
    a = ap.parse_args()
    os.makedirs(a.sortie, exist_ok=True)
    ggufs = []
    for m in a.modeles:
        ggufs += sorted(glob.glob(os.path.join(m, "*.gguf"))) if os.path.isdir(m) else [m]
    cas = charger()
    shots = choisir_shots(cas)
    print("shots :", {k: [s["cle"] for s in v] for k, v in shots.items()}, file=sys.stderr)
    resume = []
    for g in ggufs:
        print("-> %s" % os.path.basename(g), file=sys.stderr, flush=True)
        r = passer(g, a.runtime, cas, shots, a.sortie, a.chat)
        print("   %s" % json.dumps(r, ensure_ascii=False), file=sys.stderr, flush=True)
        resume.append(r)
        json.dump(resume, open(os.path.join(a.sortie, "resume%s.json" % ("-chat" if a.chat else "")), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
