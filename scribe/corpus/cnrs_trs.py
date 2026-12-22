# -*- coding: utf-8 -*-
"""Entretiens CNRS (Ortolang) : CFPP2000, ESLO (+ ESLO-MD), TCOF -> unites.

Trois corpus d'entretiens et de conversations spontanees, tous annotes avec
Transcriber (`.trs`, lu par `transcriber.py`). Ce script ne fait que trouver,
pour chaque enregistrement, son audio et sa transcription, puis passe la main
a `unites.couper` : un locuteur, 20-150 mots, 30 s au plus, mise de cote par
ENREGISTREMENT (un entretien entier tombe d'un cote ou de l'autre).

  cfpp   datasets-CNRS/CFPP : CFPP.zip extrait, record-N/<nom>.mp3 + .trs.
         Alignement AU TOUR : un tour de 46 s n'a aucun horodatage interne ;
         ~18 % de la parole est dans des tours > 30 s, perdus (mesure du
         2026-12-04 : 6 537 unites restent).
  eslo   BrunoHays/ESLO (684 mp4 + .trs) PLUS les seuls enregistrements
         d'ESLO-MD absents de BrunoHays : 77 des 79 d'ESLO-MD y sont deja.
         Les compter deux fois mettrait le meme entretien a l'entrainement
         ET dans le jeu A/B.
  tcof   datasets-CNRS/TCOF : Adultes.zip et Enfants.zip extraits. Dans
         `Enfants`, seuls les adultes restent (`mineurs_tcof`, age de la fiche).

Les transcriptions humaines ne servent qu'au controle qualite (`ref_text`).
Les noms de locuteurs des `.trs` (parfois de vrais noms) ne sont PAS
recopies : `speaker_id` est l'identifiant `spkN` dans l'enregistrement.

  SCRIBE_TRAVAIL=<work>/poc-fr/cfpp python scribe/corpus/cnrs_trs.py cfpp <dossier source>
"""
import collections, glob, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins
import transcriber, unites


def lire_audio(chemin):
    """mp3 / mp4 / wav -> float32 16 kHz mono. PyAV embarque ses codecs :
    la machine d'entrainement n'a pas de ffmpeg systeme."""
    import av, numpy as np
    with av.open(chemin) as c:
        flux = c.streams.audio[0]
        rate = flux.rate
        morceaux = []
        for trame in c.decode(flux):
            a = trame.to_ndarray()
            if a.dtype.kind == "i":
                a = a.astype(np.float32) / float(np.iinfo(a.dtype).max)
            if trame.format.is_planar:
                a = a.mean(axis=0)
            else:
                a = a.reshape(-1, len(trame.layout.channels)).mean(axis=1)
            morceaux.append(a.astype(np.float32))
    return unites.vers_16k_mono(np.concatenate(morceaux), rate)


def _par_racine(fichiers):
    return {re.sub(r"\.[^.]+$", "", os.path.basename(f)).upper(): f for f in fichiers}


def enregistrements(corpus, src):
    """-> [(session_id, trs, audio)]"""
    if corpus == "cfpp":
        out = []
        for trs in sorted(glob.glob(os.path.join(src, "record-*", "*.trs"))):
            audio = glob.glob(os.path.join(os.path.dirname(trs), "*.mp3"))
            if audio:
                out.append((os.path.basename(os.path.dirname(trs)), trs, audio[0]))
        return out
    if corpus == "eslo":
        trs = _par_racine(glob.glob(os.path.join(src, "eslo", "transcripts_deduplicated_*", "*.trs")))
        audio = _par_racine(glob.glob(os.path.join(src, "eslo", "audio", "*")))
        md_trs = _par_racine(glob.glob(os.path.join(src, "eslo_md", "data", "Transcriptions", "*.trs")))
        md_audio = _par_racine(glob.glob(os.path.join(src, "eslo_md", "data", "Audio", "*")))
        # Les .trs ESLO s'appellent <enregistrement>_C : on rapproche sur l'enregistrement.
        def cle(k): return re.sub(r"_C$", "", k)
        out, vus = [], set()
        for k, t in sorted(trs.items()):
            a = audio.get(cle(k))
            if a:
                out.append((cle(k), t, a)); vus.add(cle(k))
        for k, t in sorted(md_trs.items()):
            a = md_audio.get(cle(k))
            if a and cle(k) not in vus:
                out.append((cle(k), t, a)); vus.add(cle(k))
        return out
    if corpus == "tcof":
        trs = _par_racine(glob.glob(os.path.join(src, "**", "*.trs"), recursive=True))
        audio = _par_racine([f for f in glob.glob(os.path.join(src, "**", "*"), recursive=True)
                             if re.search(r"\.(wav|mp3|mp4|flac|ogg)$", f, re.I)])
        return [(k, t, audio[k]) for k, t in sorted(trs.items()) if k in audio]
    raise SystemExit("corpus inconnu : %s" % corpus)


def mineurs_tcof(trs):
    """Noms des locuteurs mineurs d'apres la fiche TCOF (.xml a cote du .trs).

    TCOF `Enfants` melange l'adulte qui mene l'echange et un enfant de 2 a
    7 ans : le prompt du round demande d'ecarter les tours d'enfants en bas
    age. La fiche donne l'age (`20-30` pour un adulte, `3.3.2` pour un enfant
    de 3 ans 3 mois) sous le meme identifiant que le `name` du .trs. Un age
    illisible ou absent est traite comme mineur : on prefere perdre un adulte
    que garder un enfant."""
    import xml.etree.ElementTree as ET
    fiche = os.path.join(os.path.dirname(trs), re.sub(r"(_Anon)?\.trs$", "", os.path.basename(trs)) + ".xml")
    if not os.path.exists(fiche):
        cands = glob.glob(os.path.join(os.path.dirname(trs), "*.xml"))
        if not cands:
            return None          # pas de fiche : l'appelant decide
        fiche = cands[0]
    out = set()
    for loc in ET.parse(fiche).getroot().iter("locuteur"):
        ident = loc.get("identifiant")
        if not ident:
            continue
        m = re.match(r"\s*(\d+)", loc.findtext("age") or "")
        if not m or int(m.group(1)) < 18:
            out.add(ident.strip().lower())
    return out


def main():
    corpus, src = sys.argv[1], sys.argv[2]
    recs = enregistrements(corpus, src)
    ec = unites.Ecrivain(chemins.TRAVAIL, corpus, "fr")
    stats = collections.Counter()
    t0 = time.time()
    print("%s : %d enregistrements apparies" % (corpus, len(recs)), flush=True)
    faits = {i.split("/", 1)[0] for i in ec.deja}
    for n, (session, trs, audio) in enumerate(recs, 1):
        if session in faits:          # reprise : l'enregistrement est deja coupe
            stats["deja"] += 1
            continue
        try:
            par_loc, noms, st = transcriber.lire(trs)
            if corpus == "tcof" and "/Enfants/" in trs:
                mineurs = mineurs_tcof(trs)
                if mineurs is None:
                    stats["enfants sans fiche"] += 1
                    continue
                for spk in list(par_loc):
                    if (noms.get(spk) or "").strip().lower() in mineurs or not noms.get(spk):
                        stats["locuteurs mineurs ecartes"] += 1
                        del par_loc[spk]
            pcm = lire_audio(audio)
        except Exception as e:
            stats["illisible"] += 1
            print("  ! %s : %s" % (session, e), flush=True)
            continue
        stats.update({"tours a plusieurs voix": st["tours a plusieurs voix"]})
        tenue = unites.est_tenue(session, corpus)
        for spk, segs in par_loc.items():
            us, rebuts = unites.couper(segs)
            stats.update(rebuts)
            for k, u in enumerate(us):
                ec.ecrire("%s/%s#%03d" % (session, spk, k), pcm, u, session, "%s/%s" % (session, spk), tenue)
                stats["unites"] += 1
        stats["enregistrements"] += 1
        if n % 10 == 0:
            print("  [%d/%d] %d unites, %.0f s" % (n, len(recs), stats["unites"], time.time() - t0), flush=True)
    ec.fermer()
    print("TOTAL %s" % dict(stats))


if __name__ == "__main__":
    main()
