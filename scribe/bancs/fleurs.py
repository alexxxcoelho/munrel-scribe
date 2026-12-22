# -*- coding: utf-8 -*-
"""FLEURS `test` (fr_fr, en_us) : un banc de parole LUE, hors entrainement.

Pourquoi ce banc a cote de l'A/B juge : FLEURS a une reference humaine ecrite
(`raw_transcription`, ponctuee, casse normale) pour chaque phrase lue. On
peut donc mesurer sans juge si la sortie de Scribe se RAPPROCHE du texte
ecrit que l'orateur lisait, et si elle garde les nombres. Aucune unite de
FLEURS n'entre dans un melange d'entrainement : le dossier de travail est
`<work>/fleurs`, a part.

Trois temps :

  preparer <fr_fr|en_us> <dossier>
      parquet test -> WAV 16 kHz + `fleurs_<l>_jobs.jsonl` + `fleurs_<l>_ref.jsonl`.
      Puis l'ASR, avec la meme commande que pour les sources :
      asr_cohere.py transcrire fleurs_<l>_jobs.jsonl cohere_fleurs_<l>.jsonl
  entrees <dossier> <fr_fr|en_us>
      cohere + ref -> `fleurs_<l>_eval.jsonl` {id, control, dirty}, ligne de
      controle par defaut (semi-formal/prose/general), celle des A/B.
      Puis `entrainement/gen_rocm.py <modele> fleurs_<l>_eval.jsonl sorties.jsonl`.
  scorer <ref.jsonl> <sorties_A.jsonl> [<sorties_B.jsonl> ...]
      Par jeu de sorties, plus le brut Cohere comme plancher :
        SIM      similarite de caracteres (difflib) avec la reference
                 ponctuee, sur le texte tel quel. Monte si la ponctuation, la
                 casse et les chiffres rejoignent ceux de l'ecrit.
        SIM-N    la meme apres normalisation (minuscules, sans ponctuation,
                 apostrophes unifiees) : ne mesure plus que les MOTS. Si SIM
                 monte et SIM-N baisse, le modele a mieux mis en forme mais
                 change des mots.
        VALEURS  sur les phrases dont la reference porte un chiffre : tous les
                 nombres de la reference presents, aucun etranger. La reference
                 FLEURS ecrit parfois les nombres en lettres ; ces phrases-la ne
                 comptent pas (le chiffre de Scribe y serait juste, mais faux
                 pour une egalite de chaines).
"""
import collections, difflib, io, json, os, re, sys, unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "corpus"))

LANGUES = {"fr_fr": "fr", "en_us": "en"}
REPO = "google/fleurs"


def preparer(l, dossier):
    import numpy as np, soundfile as sf, pyarrow.parquet as pq
    from huggingface_hub import hf_hub_download
    import unites
    os.makedirs(os.path.join(dossier, "wav_%s" % l), exist_ok=True)
    p = hf_hub_download(REPO, "parquet-data/%s/test-00000-of-00001.parquet" % l, repo_type="dataset", local_dir=dossier)
    lang = LANGUES[l]
    with open(os.path.join(dossier, "fleurs_%s_jobs.jsonl" % l), "w", encoding="utf-8") as fj, \
         open(os.path.join(dossier, "fleurs_%s_ref.jsonl" % l), "w", encoding="utf-8") as fr:
        for k, r in enumerate(pq.read_table(p).to_pylist()):
            uid = "fleurs_%s_%d_%03d" % (l, r["id"], k)
            pcm, rate = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32", always_2d=False)
            pcm = unites.vers_16k_mono(pcm, rate)
            if len(pcm) / unites.SR > unites.MAX_S:
                continue           # chemin mono-appel de Cohere seulement
            wav = os.path.join(dossier, "wav_%s" % l, uid + ".wav")
            sf.write(wav, np.clip(pcm, -1, 1), unites.SR, subtype="PCM_16")
            fj.write(json.dumps({"id": uid, "wav": wav, "lang": lang, "duration_s": round(len(pcm) / unites.SR, 2)}) + "\n")
            fr.write(json.dumps({"id": uid, "lang": lang, "ref": r["raw_transcription"]}, ensure_ascii=False) + "\n")
    print("ok : %s" % dossier)


def entrees(dossier, l):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
    lang = LANGUES[l]
    os.environ.setdefault("SCRIBE_LANG", lang)
    import chemins
    spec = chemins.spec()
    control = spec.control_line("semi-formal", "prose", "general", lang)
    n = 0
    with open(os.path.join(dossier, "fleurs_%s_eval.jsonl" % l), "w", encoding="utf-8") as f:
        for line in open(os.path.join(dossier, "cohere_fleurs_%s.jsonl" % l), encoding="utf-8"):
            r = json.loads(line)
            if r.get("error") or not (r.get("text") or "").strip():
                continue
            f.write(json.dumps({"id": r["id"], "control": control, "dirty": r["text"].strip()}, ensure_ascii=False) + "\n")
            n += 1
    print("%d entrees" % n)


def _norm(s):
    s = unicodedata.normalize("NFC", s).lower().replace("’", "'")
    s = re.sub(r"[^\w' ]+", " ", s)
    return " ".join(s.split())


def _sim(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def scorer(ref_p, sorties):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # lance en -I
    from eval_synth import nombres
    refs = {json.loads(l)["id"]: json.loads(l)["ref"] for l in open(ref_p, encoding="utf-8")}
    jeux = []
    for p in sorties:
        rows = {}
        for l in open(p, encoding="utf-8"):
            r = json.loads(l)
            rows[r["id"]] = r
        jeux.append(([d for d in os.path.abspath(p).split(os.sep)[:-1] if d not in ("gen", "evals")][-1], rows))
    # plancher : le brut Cohere, pris dans le premier jeu (`dirty`)
    communs = set(refs)
    for _, rows in jeux:
        communs &= set(rows)
    communs = sorted(communs)
    brut = {i: {"out": jeux[0][1][i]["dirty"]} for i in communs}
    print("%d phrases communes" % len(communs))
    print("%-34s %7s %7s %12s" % ("", "SIM", "SIM-N", "VALEURS"))
    for nom, rows in [("brut Cohere", brut)] + jeux:
        s = sn = 0.0; v_ok = v_n = 0
        for i in communs:
            ref, got = refs[i], rows[i]["out"]
            s += _sim(ref, got); sn += _sim(_norm(ref), _norm(got))
            nr = nombres(ref)
            if nr:
                v_n += 1
                ng = nombres(got)
                v_ok += int(all(ng[k] >= c for k, c in nr.items()) and not (set(ng) - set(nr)))
        n = max(1, len(communs))
        print("%-34s %6.1f%% %6.1f%% %5d/%-5d" % (nom[:34], 100 * s / n, 100 * sn / n, v_ok, v_n))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "preparer":
        preparer(sys.argv[2], sys.argv[3])
    elif cmd == "entrees":
        entrees(sys.argv[2], sys.argv[3])
    elif cmd == "scorer":
        scorer(sys.argv[2], sys.argv[3:])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
