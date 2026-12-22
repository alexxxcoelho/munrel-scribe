# -*- coding: utf-8 -*-
"""Ce que toutes les sources de parole reelle partagent, ecrit une fois.

Round « donnees reelles » (2026-12) : six sources francaises et trois
anglaises arrivent par des formats differents (parquet, zip de .trs, .wav +
.TextGrid), mais elles doivent toutes sortir sous LA MEME forme, celle que
`asr_cohere.py`, `triage_units.py`, `qc_pass.py` et `preparer_unites.py`
lisent deja :

  <source>_unit_jobs.jsonl   {id, wav, lang, duration_s}
  <source>_unit_ref.jsonl    {id, ref_text, lang, session_id, speaker_id,
                              words, held_out, source}

Les regles qui en font des unites « de dictee », et pourquoi :

  - 20 a 150 mots, UN SEUL locuteur : la taille d'une dictee (prompt du round).
  - 30 s d'audio AU PLUS, marge comprise : sous ce seuil le test Rust ne fait
    qu'un seul appel a Cohere, et c'est cet appel que `asr_cohere.py` reproduit
    a l'identique. Au-dela, il faudrait le planificateur de coutures, non porte.
  - coupure sur les silences de plus de 3 s : un silence long, c'est une autre
    prise.
  - mise de cote PAR SESSION (reunion, entretien, seance), jamais par piste ni
    par unite : 10 % des sessions, decidees par hachage (`est_tenue`), AVANT
    toute transcription. C'est la qu'on puise le jeu A/B de 40 unites par source.

La transcription humaine (ou automatique, pour SUMM-RE `train`) va dans
`ref_text` et ne sert QU'AU controle qualite, jamais de cible.
"""
import hashlib, json, os

SR = 16000
MIN_MOTS, MAX_MOTS = 20, 150
MAX_S = 30.0
PAD_S = 0.25
MAX_GAP_S = 3.0
PART_TENUE = 0.10


def vers_16k_mono(pcm, rate):
    """Meme filtre polyphase que summre.py : un passe-bas avant decimation."""
    import numpy as np
    from math import gcd
    from scipy.signal import resample_poly
    pcm = np.asarray(pcm)
    if pcm.ndim > 1:
        pcm = pcm.mean(axis=1)
    if int(rate) == SR:
        return pcm.astype(np.float32)
    g = gcd(int(rate), SR)
    return resample_poly(pcm.astype(np.float64), SR // g, int(rate) // g).astype(np.float32)


def nb_mots(texte):
    return len(texte.split())


def couper(segments, min_mots=MIN_MOTS, max_mots=MAX_MOTS, max_s=MAX_S, max_gap=MAX_GAP_S, pad=PAD_S):
    """Regroupe des segments (start, end, texte[, cle]) d'UN locuteur en unites.

    -> (unites, rebuts) ; une unite = {start, end, text, words}. Un segment
    seul plus long que `max_s` ne peut entrer dans aucune unite : il est
    compte dans les rebuts plutot que coupe au hasard dans la parole."""
    unites, rebuts = [], {"segment > 30 s": 0, "unite < 20 mots": 0}
    buf = []

    def vider():
        if not buf:
            return
        w = sum(nb_mots(s[2]) for s in buf)
        if w >= min_mots:
            unites.append({"start": buf[0][0], "end": buf[-1][1], "words": w,
                           "text": " ".join(s[2].strip() for s in buf),
                           # cles des segments membres (AMI : un extrait audio par segment)
                           "membres": [s[3] for s in buf if len(s) > 3]})
        else:
            rebuts["unite < 20 mots"] += 1
        buf.clear()

    for seg in segments:
        a, b, t = seg[:3]
        n = nb_mots(t)
        if not n:
            continue
        if (b - a) + 2 * pad > max_s:
            vider(); rebuts["segment > 30 s"] += 1
            continue
        if buf:
            trop_long = (b - buf[0][0]) + 2 * pad > max_s
            trop_de_mots = sum(nb_mots(s[2]) for s in buf) + n > max_mots
            if trop_long or trop_de_mots or a - buf[-1][1] > max_gap:
                vider()
        buf.append(seg)
    vider()
    return unites, rebuts


def est_tenue(session_id, source, part=PART_TENUE):
    """Mise de cote par session, decidee par hachage et non par tirage.

    Les sources arrivent en flux (shards, archives) : on ne connait pas la
    liste des sessions avant de les avoir lues. Un hachage du couple
    (source, session) donne la meme reponse quel que soit l'ordre de lecture,
    a la reprise comme au premier passage, et ~10 % des sessions."""
    h = hashlib.sha1(("%s/%s" % (source, session_id)).encode("utf-8")).digest()
    return int.from_bytes(h[:4], "big") / 2 ** 32 < part


class Ecrivain:
    """Ecrit les jobs, les references et les WAV d'une source, en reprise."""

    def __init__(self, dossier, source, lang):
        import soundfile  # noqa: F401  (echoue tot si absent)
        self.dossier, self.source, self.lang = dossier, source, lang
        self.wav_dir = os.path.join(dossier, "%s_units_wav" % source)
        os.makedirs(self.wav_dir, exist_ok=True)
        self.jobs_p = os.path.join(dossier, "%s_unit_jobs.jsonl" % source)
        self.ref_p = os.path.join(dossier, "%s_unit_ref.jsonl" % source)
        self.deja = set()
        if os.path.exists(self.ref_p):
            self.deja = {json.loads(l)["id"] for l in open(self.ref_p, encoding="utf-8")}
        self.jobs = open(self.jobs_p, "a", encoding="utf-8")
        self.refs = open(self.ref_p, "a", encoding="utf-8")
        self.n = 0

    def ecrire(self, uid, pcm16k, unite, session_id, speaker_id, held_out, extra=None):
        import numpy as np, soundfile as sf
        if uid in self.deja:
            return
        a = max(0, int((unite["start"] - PAD_S) * SR))
        b = min(len(pcm16k), int((unite["end"] + PAD_S) * SR))
        if b - a < SR:
            return
        wav = os.path.join(self.wav_dir, uid.replace("#", "_").replace("/", "_") + ".wav")
        sf.write(wav, np.clip(pcm16k[a:b], -1.0, 1.0), SR, subtype="PCM_16")
        self.jobs.write(json.dumps({"id": uid, "wav": wav, "lang": self.lang,
                                    "duration_s": round((b - a) / SR, 2)}, ensure_ascii=False) + "\n")
        ref = {"id": uid, "ref_text": unite["text"], "lang": self.lang, "source": self.source,
               "session_id": session_id, "speaker_id": speaker_id,
               "words": unite["words"], "held_out": bool(held_out)}
        ref.update(extra or {})
        self.refs.write(json.dumps(ref, ensure_ascii=False) + "\n")
        self.deja.add(uid); self.n += 1

    def ecrire_clip(self, uid, pcm16k, unite, session_id, speaker_id, held_out, extra=None):
        """Comme `ecrire`, pour une unite deja assemblee (extraits recolles)."""
        u = dict(unite, start=PAD_S, end=len(pcm16k) / SR - PAD_S)
        self.ecrire(uid, pcm16k, u, session_id, speaker_id, held_out, extra)

    def fermer(self):
        self.jobs.close(); self.refs.close()
