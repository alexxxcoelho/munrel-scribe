# -*- coding: utf-8 -*-
"""SUMM-RE `train` : le meme domaine que les builds publies, d'autres reunions.

Les builds `scribe-v*` n'utilisent que `dev` + `test`, transcrits a la main.
Le `train` (150 shards, 68 Go) est transcrit AUTOMATIQUEMENT par Whisper :
`summre.py` l'ecartait pour cette raison, a juste titre tant qu'on cherchait
une verite. Ici la transcription Whisper ne sert qu'au controle qualite
(`ref_text`, meme role que `asr_whisper` cote dev/test, cf. `qc_pass.py`),
jamais de cible : la cible vient du professeur, le cote brut de Cohere.

Ce qui change par rapport a `summre.py` + `summre_units.py` :
  - les pistes entieres ne sont pas ecrites (84 h de dev/test faisaient
    deja 10 Go de WAV) : on coupe les unites directement depuis le parquet ;
  - unites de 20 a 150 mots et de 30 s au plus (`unites.py`) ;
  - on lit un shard sur PAS (defaut 10) plutot que les N premiers : les
    shards sont tries par reunion, et les premiers ne donneraient qu'une
    poignee de locuteurs. C'est la diversite qu'on vient chercher.

Ce qui ne change pas : la diaphonie. Chaque piste est le micro d'UN
participant ; Whisper a pu y transcrire les autres. `triage_units.py` et
`qc_pass.py` passent avant le professeur, comme pour dev/test.

  SCRIBE_TRAVAIL=<work>/poc-fr/summre_train python scribe/corpus/summre_train.py [pas=10]
"""
import io, json, os, sys, time, collections

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins
from summre import shard_list, fetch
import unites

SOURCE = "summre_train"


def main():
    pas = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    import numpy as np, soundfile as sf
    import pyarrow.parquet as pq

    sp = chemins.TRAVAIL
    cache = os.path.join(sp, "parquet"); os.makedirs(cache, exist_ok=True)
    ec = unites.Ecrivain(sp, SOURCE, "fr")
    shards = shard_list("train")[::pas]
    stats = collections.Counter()
    sessions = collections.Counter()
    t0 = time.time()
    print("%d shards sur %d (un sur %d)" % (len(shards), len(shard_list("train")), pas), flush=True)
    for si, rf in enumerate(shards):
        dst = os.path.join(cache, os.path.basename(rf))
        fetch(rf, dst)
        for r in pq.read_table(dst).to_pylist():
            data, rate = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32", always_2d=False)
            pcm = unites.vers_16k_mono(data, rate)
            segs = [(s["start"], s["end"], s["transcript"]) for s in (r.get("segments") or [])]
            us, rebuts = unites.couper(segs)
            stats.update(rebuts)
            tenue = unites.est_tenue(r["meeting_id"], SOURCE)
            for k, u in enumerate(us):
                uid = "%s#%03d" % (r["audio_id"], k)
                ec.ecrire(uid, pcm, u, r["meeting_id"], r["speaker_id"], tenue,
                          {"track": r["audio_id"], "meeting_id": r["meeting_id"]})
            stats["pistes"] += 1; stats["unites"] += len(us)
            sessions[r["meeting_id"]] += len(us)
        os.remove(dst)
        print("  [%d/%d] %d pistes, %d reunions, %d unites, %.0f s"
              % (si + 1, len(shards), stats["pistes"], len(sessions), stats["unites"], time.time() - t0), flush=True)
    ec.fermer()
    tenues = sum(1 for m in sessions if unites.est_tenue(m, SOURCE))
    print("TOTAL %s ; reunions tenues a l'ecart : %d / %d" % (dict(stats), tenues, len(sessions)))


if __name__ == "__main__":
    main()
