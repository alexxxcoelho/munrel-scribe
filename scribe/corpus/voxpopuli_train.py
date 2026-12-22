# -*- coding: utf-8 -*-
"""VoxPopuli `train`, en et fr : la meme matiere que `voxpopuli.py`, en flux.

`voxpopuli.py` charge `test` + `validation` en memoire (2 Go d'audio). Le
`train` fait 30 shards en anglais et 13 en francais : on le lit shard par
shard, et on ne garde jamais plus d'un shard decode a la fois.

Ce qui est repris de `voxpopuli.py` :
  - un audio_id `<session>_<horodatage>_<index>` : les enonces d'un meme
    `<session>_<horodatage>` sont les decoupes consecutives d'UN discours d'UN
    orateur ; on les recolle dans l'ordre de l'index ;
  - 0,25 s de silence entre deux enonces recolles (l'alignement force a rogne
    les respirations ; bord a bord, deux mots jamais voisins se souderaient) ;
  - `normalized_text` / `raw_text` comme reference de controle qualite.

Ce qui change, pour le round « donnees reelles » :
  - unites de 20 a 150 mots et de 30 s AU PLUS (chemin mono-appel de Cohere,
    voir `asr_cohere.py`), au lieu de 35 mots / 60 s ;
  - mise de cote par session par hachage (`unites.est_tenue`) ;
  - en anglais, toute session du jeu A/B historique (`vox_eval_sessions.json`)
    est EXCLUE : le `train` partage des seances pleinieres avec `test`, et un
    meme discours ne doit pas apprendre ce que l'A/B mesure.
  - un discours coupe entre deux shards est traite en deux morceaux : rare,
    et sans consequence sur la mise de cote, qui est par session.

  SCRIBE_TRAVAIL=<work>/poc-en/vox_train python scribe/corpus/voxpopuli_train.py en [exclues.json]
"""
import collections, io, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins
import unites

REPO = "facebook/voxpopuli"
PAUSE_S = 0.25


def main():
    lang = sys.argv[1]
    exclues = set(json.load(open(sys.argv[2]))) if len(sys.argv) > 2 else set()
    import numpy as np, soundfile as sf, pyarrow.parquet as pq
    from huggingface_hub import HfApi, hf_hub_download
    sp = chemins.TRAVAIL
    source = "voxpopuli_%s_train" % lang
    cache = os.path.join(sp, "parquet")
    shards = sorted(f for f in HfApi().list_repo_files(REPO, repo_type="dataset")
                    if f.startswith("%s/train-" % lang))
    ec = unites.Ecrivain(sp, source, lang)
    stats = collections.Counter()
    t0 = time.time()
    print("%s : %d shards, %d sessions exclues" % (source, len(shards), len(exclues)), flush=True)
    for si, rf in enumerate(shards):
        p = hf_hub_download(REPO, rf, repo_type="dataset", local_dir=cache)
        par_disc = collections.defaultdict(list)
        f = pq.ParquetFile(p)
        for lot in f.iter_batches(batch_size=256):
            for r in lot.to_pylist():
                parts = r["audio_id"].rsplit("_", 1)
                if len(parts) != 2 or not parts[1].isdigit():
                    stats["audio_id illisible"] += 1; continue
                disc, idx = parts[0], int(parts[1])
                session = disc.split("_")[0]
                if session in exclues:
                    stats["session de l'A/B historique"] += 1; continue
                txt = (r.get("raw_text") or r.get("normalized_text") or "").strip()
                if not txt:
                    stats["sans texte"] += 1; continue
                a = r["audio"]
                if a.get("array") is not None:
                    pcm, rate = np.asarray(a["array"], dtype=np.float32), a["sampling_rate"]
                else:
                    pcm, rate = sf.read(io.BytesIO(a["bytes"]), dtype="float32", always_2d=False)
                par_disc[disc].append((idx, txt, unites.vers_16k_mono(pcm, rate)))
        for disc, enonces in par_disc.items():
            enonces.sort(key=lambda e: e[0])
            # Discours recolle : segments (debut, fin, texte) sur une piste continue.
            # Les shards de `train` MELANGENT les enonces : un discours est
            # eparpille sur tous les shards, et ceux d'un shard ne se suivent
            # pas. Un trou dans les index (enonce dans un autre shard, ou
            # absent du jeu) ferme le morceau : chaque suite d'enonces
            # CONSECUTIFS est une piste a part, et l'identifiant porte l'index
            # du premier enonce, unique quel que soit le shard.
            suites = []
            for e in enonces:
                if suites and e[0] == suites[-1][-1][0] + 1:
                    suites[-1].append(e)
                else:
                    suites.append([e])
            session = disc.split("_")[0]
            tenue = unites.est_tenue(session, source)
            for suite in suites:
                segs, morceaux, t = [], [], 0.0
                for _, txt, pcm in suite:
                    segs.append((t, t + len(pcm) / unites.SR, txt))
                    morceaux += [pcm, np.zeros(int(PAUSE_S * unites.SR), dtype=np.float32)]
                    t += len(pcm) / unites.SR + PAUSE_S
                piste = np.concatenate(morceaux)
                # chaque enonce est une prise distincte de l'alignement : c'est
                # le seuil de mots / de duree qui ferme l'unite.
                us, rebuts = unites.couper(segs, max_gap=PAUSE_S + 0.01)
                stats.update(rebuts)
                for k, u in enumerate(us):
                    ec.ecrire("%s@%d#%03d" % (disc, suite[0][0], k), piste, u, session, disc, tenue)
                    stats["unites"] += 1
        os.remove(p)
        print("  [%d/%d] %d unites, %.0f s" % (si + 1, len(shards), stats["unites"], time.time() - t0), flush=True)
    ec.fermer()
    print("TOTAL %s" % dict(stats))


if __name__ == "__main__":
    main()
