# -*- coding: utf-8 -*-
"""Cote brut des paires : Cohere Transcribe, hors Windows et sans Cargo.

POURQUOI CE FICHIER EXISTE. Les `cohere_units_*.jsonl` des builds publies
sortent de `libs/munrel-stt-v2/tests/poc_scribe_corpus.rs`, un test Cargo qui
ne compile que sous Windows (`#![cfg(target_os = "windows")]`). Sur la machine
Linux d'entrainement, et pour un agent a qui Cargo est interdit, il faut un
autre chemin vers LE MEME moteur : sinon les paires apprennent a corriger les
erreurs d'un ASR que Munrel ne livre pas.

CE QUI EST REPRODUIT, a l'identique du test Rust :
  - le moteur : transcribe.cpp 0.5.2 (la roue PyPI `transcribe-cpp==0.5.2`,
    meme version que `patches/transcribe-cpp-sys-0.5.2`), backend Vulkan, le
    GGUF `cohere-transcribe-03-2026-Q8_0.gguf` ;
  - les options de `TranscribeCppRuntime::transcribe` : tache `transcribe`,
    horodatage `auto`, langue imposee PAR UNITE, `pnc` / `itn` par defaut ;
  - le texte : `transcript.text.trim()` redecoupe en mots et rejoint par une
    espace (`spread_untimed_words` puis `join(" ")`) ;
  - la porte Silero : un segment dont moins de 4 % des fenetres de 512
    echantillons depassent 0,5 de probabilite de parole n'est pas decode ;
  - la lecture WAV : PCM 16 bits divise par 32 767 (`i16::MAX`), pas 32 768.

CE QUI NE L'EST PAS, et pourquoi. Le planificateur long-form
(`long_form.rs`, 1 400 lignes de coutures) n'est pas porte : une unite de
plus de 30 s est REFUSEE ici, avec une erreur, au lieu d'etre decoupee d'une
facon qui differerait de l'app. Les scripts corpus coupent donc a 30 s au
plus ; sur une unite de cette taille le test Rust ne fait qu'un seul appel,
et c'est cet appel-la qui est reproduit.

VERIFICATION AVANT USAGE (prompt du round, §1). `verifier` rejoue des unites
deja presentes dans un `cohere_units_*.jsonl` et compare, a la ponctuation et
a la casse pres. Si l'ecart est significatif, on s'arrete : un ASR different
invaliderait tout le round.

  python scribe/corpus/asr_cohere.py transcrire jobs.jsonl sortie.jsonl
  python scribe/corpus/asr_cohere.py verifier   jobs.jsonl cohere_units_fr.jsonl rapport.json

Les modeles se trouvent dans SCRIBE_ASR_MODELES (dossier contenant le GGUF
Cohere et `silero_vad.onnx`).
"""
import json, os, re, sys, time, unicodedata

SR = 16000
MAX_SAMPLES = 30 * SR              # COHERE_TRANSCRIBE.max_decode_samples
VAD_WINDOW = 512                   # SILERO_WINDOW_SAMPLES
VAD_CONTEXT = 64
MIN_SPEECH_FRACTION = 0.04
SPEECH_PROBABILITY = 0.5
MODELE = os.environ.get("SCRIBE_ASR_GGUF", "cohere-transcribe-03-2026-Q8_0.gguf")


def dossier_modeles():
    d = os.environ.get("SCRIBE_ASR_MODELES")
    if not d or not os.path.isdir(d):
        sys.exit("SCRIBE_ASR_MODELES doit designer le dossier du GGUF Cohere et de silero_vad.onnx")
    return d


class Silero:
    """`silero.rs` en Python : 64 echantillons de contexte, etat [2,1,128]."""

    def __init__(self, chemin):
        import numpy as np, onnxruntime as ort
        o = ort.SessionOptions(); o.intra_op_num_threads = 1; o.inter_op_num_threads = 1
        self.np = np
        self.s = ort.InferenceSession(chemin, sess_options=o, providers=["CPUExecutionProvider"])

    def fraction_parole(self, pcm):
        np = self.np
        state = np.zeros((2, 1, 128), dtype=np.float32)
        ctx = np.zeros(VAD_CONTEXT, dtype=np.float32)
        sr = np.array(SR, dtype=np.int64)
        fen = parole = 0
        for i in range(0, len(pcm) - VAD_WINDOW + 1, VAD_WINDOW):
            x = np.concatenate([ctx, pcm[i:i + VAD_WINDOW]]).astype(np.float32)
            ctx = x[-VAD_CONTEXT:]
            out, state = self.s.run(None, {"input": x[None, :], "state": state, "sr": sr})
            fen += 1
            if float(out.reshape(-1)[0]) >= SPEECH_PROBABILITY:
                parole += 1
        return parole / fen if fen else 0.0


class Cohere:
    def __init__(self):
        import transcribe_cpp
        d = dossier_modeles()
        self.tc = transcribe_cpp
        t = time.time()
        self.model = transcribe_cpp.Model(os.path.join(d, MODELE))
        self.session = self.model.session()
        self.vad = Silero(os.path.join(d, "silero_vad.onnx"))
        self.load_s = time.time() - t

    def transcrire(self, pcm, lang):
        """-> (texte, segments_ignores_silence, erreur). `pcm` : float32 16 kHz mono."""
        import numpy as np
        pcm = np.nan_to_num(np.asarray(pcm, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        if len(pcm) > MAX_SAMPLES:
            return "", 0, "unite de %.1f s > 30 s : decoupe long-form non portee" % (len(pcm) / SR)
        if self.vad.fraction_parole(pcm) < MIN_SPEECH_FRACTION:
            return "", 1, ""
        try:
            r = self.session.run(pcm, task="transcribe", language=lang, timestamps="auto")
            texte = r.text
        except (self.tc.OutputRepetition, self.tc.OutputTruncated) as e:
            p = getattr(e, "partial_result", None)
            if p is None:
                return "", 0, str(e)
            texte = p.text
        except self.tc.TranscribeError as e:
            return "", 0, str(e)
        return " ".join(texte.split()), 0, ""


def lire_wav(chemin):
    """`read_wav_16k_mono` : refuse tout ce qui n'est pas 16 kHz mono."""
    import numpy as np, soundfile as sf
    info = sf.info(chemin)
    assert info.samplerate == SR and info.channels == 1, "%s : %d Hz, %d canaux" % (chemin, info.samplerate, info.channels)
    if info.subtype.startswith("PCM_16"):
        return sf.read(chemin, dtype="int16")[0].astype(np.float32) / 32767.0
    return sf.read(chemin, dtype="float32")[0]


def ligne(uid, lang, secondes, dec_s, texte, sautes, err):
    mots = len(texte.split())
    return {"id": uid, "lang": lang, "audio_seconds": round(secondes, 2),
            "decode_seconds": round(dec_s, 2), "rtf": round(dec_s / max(secondes, 1e-9), 4),
            "chunks": 1 if texte or sautes else 0, "chunks_skipped_silent": sautes,
            "seams": [], "words_dropped_at_boundaries": 0, "words": mots,
            "is_empty": mots == 0, "error": err, "text": texte, "asr": "transcribe-cpp-py-0.5.2"}


def transcrire_jobs(jobs_path, out_path):
    jobs = [json.loads(l) for l in open(jobs_path, encoding="utf-8") if l.strip()]
    deja = set()
    if os.path.exists(out_path):
        deja = {json.loads(l)["id"] for l in open(out_path, encoding="utf-8") if l.strip()}
    asr = Cohere()
    print("modele charge en %.1f s ; %d unites, %d deja faites" % (asr.load_s, len(jobs), len(deja)), flush=True)
    t0, n = time.time(), 0
    with open(out_path, "a", encoding="utf-8") as out:
        for j in jobs:
            if j["id"] in deja:
                continue
            pcm = lire_wav(j["wav"])
            t = time.time()
            texte, sautes, err = asr.transcrire(pcm, j["lang"])
            out.write(json.dumps(ligne(j["id"], j["lang"], len(pcm) / SR, time.time() - t,
                                       texte, sautes, err), ensure_ascii=False) + "\n")
            out.flush(); n += 1
            if n % 200 == 0:
                print("  %d/%d  %.0f s" % (n + len(deja), len(jobs), time.time() - t0), flush=True)
    print("fini : %d unites en %.0f s" % (n, time.time() - t0))


def normaliser(s):
    s = unicodedata.normalize("NFC", s.lower()).replace("’", "'")
    s = re.sub(r"[^\w' ]+", " ", s)
    return s.split()


def distance_mots(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def verifier(jobs_path, ref_path, rapport_path):
    """Rejoue les jobs et compare aux sorties publiees, a la ponctuation pres."""
    ref = {}
    for l in open(ref_path, encoding="utf-8"):
        r = json.loads(l); ref[r["id"]] = r["text"]
    jobs = [json.loads(l) for l in open(jobs_path, encoding="utf-8") if l.strip()]
    asr = Cohere()
    lignes, err_tot, mots_tot, identiques, exacts = [], 0, 0, 0, 0
    for j in jobs:
        texte, _, err = asr.transcrire(lire_wav(j["wav"]), j["lang"])
        a, b = normaliser(ref[j["id"]]), normaliser(texte)
        d = distance_mots(a, b)
        err_tot += d; mots_tot += len(a)
        identiques += d == 0; exacts += texte == ref[j["id"]]
        lignes.append({"id": j["id"], "distance": d, "mots": len(a), "publie": ref[j["id"]],
                       "linux": texte, "erreur": err})
        print("%-28s  d=%-3d %s" % (j["id"], d, "" if d == 0 else "\n   publie: %s\n   linux : %s" % (ref[j["id"]], texte)), flush=True)
    synth = {"unites": len(jobs), "identiques_a_la_ponctuation_pres": identiques,
             "identiques_au_caractere": exacts, "wer_entre_les_deux": round(err_tot / max(1, mots_tot), 4)}
    json.dump({"synthese": synth, "unites": lignes}, open(rapport_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(json.dumps(synth, ensure_ascii=False))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "transcrire" and len(sys.argv) == 4:
        transcrire_jobs(sys.argv[2], sys.argv[3])
    elif cmd == "verifier" and len(sys.argv) == 5:
        verifier(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
