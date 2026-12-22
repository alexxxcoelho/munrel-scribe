# -*- coding: utf-8 -*-
"""AMI, micros-casques (IHM) : des reunions spontanees en anglais.

Le registre qui manque le plus au mix anglais (VoxPopuli seul : parole
parlementaire preparee). Chaque ligne du parquet est un segment d'UN
locuteur, avec son propre extrait audio et ses bornes dans la reunion
(`begin_time`, `end_time`). Les lignes sont melangees dans les shards et une
reunion peut s'etaler sur plusieurs : d'ou trois passes.

  1. metadonnees seules (sans audio) de tous les splits : segments regroupes
     par (reunion, locuteur), tries dans le temps, coupes en unites par
     `unites.couper` sur les VRAIS horodatages (un silence > 3 s ferme l'unite) ;
  2. audio : seuls les extraits membres d'une unite sont ecrits sur disque ;
  3. assemblage : extraits recolles avec 0,25 s de silence, comme
     `voxpopuli.py` (les pauses reelles entre segments ne sont pas dans
     l'audio fourni).

Mise de cote par reunion (`meeting_id`), jamais par locuteur ni par segment.
La transcription AMI (majuscules, sans ponctuation) ne sert qu'au QC.

  SCRIBE_TRAVAIL=<work>/poc-en/ami python scribe/corpus/ami.py
"""
import collections, io, json, os, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins
import unites

REPO, CONFIG, SOURCE = "edinburghcstr/ami", "ihm", "ami"
PAUSE_S = 0.25


def main():
    import numpy as np, soundfile as sf, pyarrow.parquet as pq
    from huggingface_hub import HfApi, hf_hub_download
    sp = chemins.TRAVAIL
    cache = os.path.join(sp, "parquet"); clips = os.path.join(sp, "clips")
    os.makedirs(clips, exist_ok=True)
    shards = sorted(f for f in HfApi().list_repo_files(REPO, repo_type="dataset")
                    if f.startswith(CONFIG + "/") and f.endswith(".parquet"))
    t0 = time.time(); stats = collections.Counter()

    # 1. metadonnees
    segs = collections.defaultdict(list)
    for rf in shards:
        p = hf_hub_download(REPO, rf, repo_type="dataset", local_dir=cache)
        cols = ["meeting_id", "audio_id", "text", "begin_time", "end_time", "speaker_id"]
        for r in pq.read_table(p, columns=cols).to_pylist():
            if r["text"].strip():
                segs[(r["meeting_id"], r["speaker_id"])].append(
                    (r["begin_time"], r["end_time"], r["text"], r["audio_id"]))
    unites_par_loc, utiles = {}, set()
    for k, ss in segs.items():
        ss.sort()
        us, rebuts = unites.couper(ss)
        stats.update(rebuts)
        unites_par_loc[k] = us
        for u in us:
            utiles.update(u["membres"])
    print("passe 1 : %d locuteurs-reunions, %d unites, %d extraits utiles, %.0f s"
          % (len(segs), sum(len(v) for v in unites_par_loc.values()), len(utiles), time.time() - t0), flush=True)

    # 2. audio des seuls extraits utiles
    for rf in shards:
        p = hf_hub_download(REPO, rf, repo_type="dataset", local_dir=cache)
        for lot in pq.ParquetFile(p).iter_batches(batch_size=256, columns=["audio_id", "audio"]):
            for r in lot.to_pylist():
                if r["audio_id"] not in utiles:
                    continue
                dst = os.path.join(clips, r["audio_id"] + ".npy")
                if not os.path.exists(dst):
                    pcm, rate = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32", always_2d=False)
                    np.save(dst, unites.vers_16k_mono(pcm, rate))
        os.remove(p)
    print("passe 2 : extraits ecrits, %.0f s" % (time.time() - t0), flush=True)

    # 3. assemblage
    ec = unites.Ecrivain(sp, SOURCE, "en")
    pause = np.zeros(int(PAUSE_S * unites.SR), dtype=np.float32)
    for (reunion, loc), us in sorted(unites_par_loc.items()):
        tenue = unites.est_tenue(reunion, SOURCE)
        for k, u in enumerate(us):
            morceaux = []
            for m in u["membres"]:
                morceaux += [np.load(os.path.join(clips, m + ".npy")), pause]
            pad = np.zeros(int(unites.PAD_S * unites.SR), dtype=np.float32)
            pcm = np.concatenate([pad] + morceaux[:-1] + [pad])
            if len(pcm) / unites.SR > unites.MAX_S:
                stats["assemblee > 30 s"] += 1; continue
            ec.ecrire_clip("%s_%s#%03d" % (reunion, loc, k), pcm, u, reunion, loc, tenue)
            stats["unites"] += 1
    ec.fermer()
    shutil.rmtree(clips)
    print("TOTAL %s, %.0f s" % (dict(stats), time.time() - t0))


if __name__ == "__main__":
    main()
