# -*- coding: utf-8 -*-
"""YODAS-granary (fr, en) : de la parole YouTube, enorme et tres inegale.

80 Go en francais (2 216 fichiers `asr_only`), 11 To en anglais : on ne lit
qu'un ECHANTILLON de fichiers tires au hasard avec une graine fixe, et le tri
mecanique puis le QC font le reste (prompt du round : « triage strict »).

Chaque ligne est un enonce d'une video (`original_audio_id`) a une position
(`original_audio_offset`), avec une transcription AUTOMATIQUE (`text`) qui ne
sert qu'au controle qualite. Les enonces d'une meme video, tries par
position, sont coupes en unites par `unites.couper` sur leurs vrais temps
(un trou de plus de 3 s ferme l'unite) puis recolles avec 0,25 s de silence.

Limite assumee : YODAS ne dit pas QUI parle. Une unite de 20 a 150 mots
d'une meme video et sans trou de plus de 3 s vient presque toujours d'une
seule voix, mais ce n'est pas garanti comme pour les corpus annotes.

Mise de cote par video.

  SCRIBE_TRAVAIL=<work>/poc-fr/yodas python scribe/corpus/yodas.py fr 60
"""
import collections, io, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins
import unites

REPO = "espnet/yodas-granary"
SEED = 20261204
PAUSE_S = 0.25


def main():
    lang, n_fichiers = sys.argv[1], int(sys.argv[2])
    import numpy as np, soundfile as sf, pyarrow.parquet as pq
    from huggingface_hub import HfApi, hf_hub_download
    sp = chemins.TRAVAIL
    source = "yodas_%s" % lang
    cache = os.path.join(sp, "parquet")
    tous = sorted(f.path for f in HfApi().list_repo_tree(REPO, repo_type="dataset", path_in_repo="data", recursive=True)
                  if f.path.endswith(".parquet") and "/asr_only/" in f.path and f.path.split("/")[1].startswith(lang))
    choisis = random.Random(SEED).sample(tous, min(n_fichiers, len(tous)))
    ec = unites.Ecrivain(sp, source, lang)
    stats = collections.Counter()
    t0 = time.time()
    pause = np.zeros(int(PAUSE_S * unites.SR), dtype=np.float32)
    pad = np.zeros(int(unites.PAD_S * unites.SR), dtype=np.float32)
    print("%s : %d fichiers tires sur %d" % (source, len(choisis), len(tous)), flush=True)
    for fi, rf in enumerate(choisis):
        p = hf_hub_download(REPO, rf, repo_type="dataset", local_dir=cache)
        par_video = collections.defaultdict(list)
        for lot in pq.ParquetFile(p).iter_batches(batch_size=256):
            for r in lot.to_pylist():
                txt = (r.get("text") or "").strip()
                if not txt or (r.get("lang") and str(r["lang"]).strip("<>") != lang):
                    stats["sans texte / autre langue"] += 1; continue
                a = r["audio"]
                pcm, rate = sf.read(io.BytesIO(a["bytes"]), dtype="float32", always_2d=False)
                debut = float(r.get("original_audio_offset") or 0.0)
                par_video[r["original_audio_id"]].append(
                    (debut, debut + len(pcm) / rate, txt, r["utt_id"], unites.vers_16k_mono(pcm, rate)))
        for video, enonces in par_video.items():
            enonces.sort(key=lambda e: e[0])
            audio = {e[3]: e[4] for e in enonces}
            us, rebuts = unites.couper([e[:4] for e in enonces])
            stats.update(rebuts)
            tenue = unites.est_tenue(video, source)
            for k, u in enumerate(us):
                morceaux = []
                for m in u["membres"]:
                    morceaux += [audio[m], pause]
                pcm = np.concatenate([pad] + morceaux[:-1] + [pad])
                if len(pcm) / unites.SR > unites.MAX_S:
                    stats["assemblee > 30 s"] += 1; continue
                ec.ecrire_clip("%s#%03d" % (video, k), pcm, u, video, video, tenue)
                stats["unites"] += 1
        os.remove(p)
        print("  [%d/%d] %d unites, %.0f s" % (fi + 1, len(choisis), stats["unites"], time.time() - t0), flush=True)
    ec.fermer()
    print("TOTAL %s" % dict(stats))


if __name__ == "__main__":
    main()
