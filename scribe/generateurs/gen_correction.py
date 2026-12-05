# -*- coding: utf-8 -*-
"""Auto-corrections du locuteur — generateur deterministe.

LE PROBLEME
La spec du format demande de « trancher les auto-corrections en gardant la valeur
retenue par le locuteur » (spec.py:132). Le modele ne le fait pas :

    SALE    ... vendredi non pardon jeudi on a rendez-vous ...
    ATTENDU ... jeudi, on a rendez-vous ...
    OBTENU  ... vendredi, non pardon, jeudi, on a rendez-vous ...

Il ponctue l'hesitation au lieu de la resoudre. La cause n'est pas la taille du
modele : le recensement (§0.8) compte 13 auto-corrections dans TOUT le corpus,
soit 0,16 pour 1 000 mots. L'ITN, lui, est passe de 10 % a 100 % avec 9 203
exemples synthetiques. Meme cause, meme remede.

LE PIEGE, ET POURQUOI LES CONTRE-EXEMPLES PESENT 40 %
« non », « enfin » et « plutôt » sont, en francais parle, bien plus souvent des
marqueurs de discours que des marqueurs de correction :

    « non, c'est vrai que... »      -> « non » repond, il ne corrige rien
    « enfin bref, on verra »        -> « enfin » ponctue, il ne corrige rien
    « c'est plutôt cher »           -> « plutôt » compare, il ne corrige rien
    « jeudi et vendredi »           -> deux valeurs, toutes deux gardees

Un modele entraine uniquement sur des corrections apprendrait « supprime ce qui
precede non/enfin/plutôt » et couperait du contenu valide. C'est exactement le
biais que les familles `deja_chiffres` et `sans_nombre` ont evite pour l'ITN :
« sans les deux derniers blocs, on remplacerait un biais par un autre ».

PHASE 3 (2026-09-14). Deux ajouts, memes noms de famille que gen_correction_en.py :
  - `pronom_sujet`, contre-exemple : « Ça coûte 250 euros » ressortait
    « Coûte 250 euros » (§0.21) — le pronom sujet en tete, entoure
    d'hesitations, doit rester ;
  - `registre_casual` / `registre_semi_casual` / `registre_formel` (D-G,
    acceptee) : la meme correction tranchee, rendue dans le registre que la
    ligne de controle demande. ~15 % du jeu, mesure a part.

Usage : gen_correction.py [n] [sortie.jsonl]
"""
import collections, json, os, random, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL — voir scribe/chemins.py

SP = chemins.TRAVAIL           # donnees : hors depot ; SCRIBE_TRAVAIL, sinon le cwd
SEED = 20260902
CONTROL = "[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]"
HESITATIONS = ["euh ", "bah ", "ben ", "alors euh ", "hum ", ""]

try:
    from num2words import num2words
except ImportError:                                      # pragma: no cover
    num2words = None

# ── Vocabulaire, pour la variete combinatoire ───────────────────────────────
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]
PRENOMS = ["Marie", "Julie", "Thomas", "Nicolas", "Sophie", "Camille", "Lucas",
           "Emma", "Antoine", "Claire", "Pierre", "Sarah", "Hugo", "Laura",
           "Mathieu", "Inès", "Olivier", "Chloé", "Vincent", "Manon"]
VILLES = ["Lyon", "Villeurbanne", "Marseille", "Aix", "Nantes", "Rennes",
          "Bordeaux", "Toulouse", "Lille", "Grenoble", "Nice", "Strasbourg",
          "Montpellier", "Annecy", "Dijon", "Reims"]
LIEUX = ["au bureau", "à la maison", "au restaurant", "chez toi", "chez moi",
         "à l'agence", "en salle deux", "au premier étage", "à la gare",
         "dans le hall", "au café d'en bas", "en visio"]

# Le GENRE voyage avec le nom : sans lui on ecrit « la maquette est plutôt
# cher », et 6 000 paires de francais fautif apprennent le francais fautif.
OBJETS_G = [("le dossier", "m"), ("le devis", "m"), ("le contrat", "m"),
            ("la facture", "f"), ("le rapport", "m"),
            ("la présentation", "f"), ("le compte rendu", "m"),
            ("la maquette", "f"), ("le planning", "m"), ("la commande", "f"),
            ("le brief", "m"), ("la note", "f")]
OBJETS = [o for o, _ in OBJETS_G]
GENRE = dict(OBJETS_G)

VERBES_ENVOI = ["envoyer", "transmettre", "faire suivre", "renvoyer", "partager"]

# (masculin, feminin). Les adverbes « tot »/« tard » ont ete retires : ce ne
# sont pas des adjectifs, ils ne s'accordent pas et faussaient les gabarits.
ADJ_G = [("cher", "chère"), ("long", "longue"),
         ("compliqué", "compliquée"), ("urgent", "urgente"),
         ("clair", "claire"), ("lourd", "lourde"), ("simple", "simple"),
         ("rapide", "rapide"), ("prêt", "prête"),
         ("complet", "complète")]


def adj(rng, objet):
    """L'adjectif accorde avec l'objet passe."""
    m, f = rng.choice(ADJ_G)
    return f if GENRE.get(objet) == "f" else m


DEBUTS = ["je te confirme que", "je pense que", "on avait dit que",
          "il me semble que", "j'ai noté que", "on s'était dit que",
          "je te disais que", "de mémoire"]

# ── Marqueurs de correction, par famille ────────────────────────────────────
M_PARDON = ["non pardon", "pardon", "non pardon non", "excuse-moi", "non excuse-moi"]
M_ENFIN = ["enfin", "enfin non", "enfin plutôt"]
M_PLUTOT = ["ou plutôt", "ou alors plutôt", "plutôt"]
M_VEUX_DIRE = ["je veux dire", "enfin je veux dire", "je voulais dire",
               "c'est-à-dire"]
M_NON_SEC = ["non", "non non"]


def maj(s):
    return s[0].upper() + s[1:] if s else s


def _remplace(rng, liste, sauf):
    """Un element different de `sauf` — sinon la correction ne corrige rien."""
    autres = [x for x in liste if x != sauf]
    return rng.choice(autres)


# ═══ FAMILLES DE CORRECTION : le modele doit TRANCHER ══════════════════════

def gen_pardon(rng):
    """« vendredi non pardon jeudi » -> « jeudi »"""
    forme = rng.choice(["jour", "prenom", "ville", "lieu", "objet"])
    m = rng.choice(M_PARDON)
    debut = rng.choice(DEBUTS)
    if forme == "jour":
        a = rng.choice(JOURS); b = _remplace(rng, JOURS, a)
        d = "%s on se voit %s %s %s" % (debut, a, m, b)
        c = "%s on se voit %s." % (maj(debut), b)
    elif forme == "prenom":
        a = rng.choice(PRENOMS); b = _remplace(rng, PRENOMS, a)
        d = "%s c'est %s qui s'en occupe %s %s" % (debut, a, m, b)
        c = "%s c'est %s qui s'en occupe." % (maj(debut), b)
    elif forme == "ville":
        a = rng.choice(VILLES); b = _remplace(rng, VILLES, a)
        d = "la réunion est à %s %s a %s" % (a, m, b)
        c = "La réunion est à %s." % b
    elif forme == "lieu":
        a = rng.choice(LIEUX); b = _remplace(rng, LIEUX, a)
        d = "on se retrouve %s %s %s" % (a, m, b)
        c = "On se retrouve %s." % b
    else:
        a = rng.choice(OBJETS); b = _remplace(rng, OBJETS, a)
        # UN SEUL tirage, reutilise des deux cotes. Tirer deux fois faisait
        # changer le verbe entre l'entree et la sortie — des paires qui
        # apprennent litteralement au modele a remplacer les verbes.
        v = rng.choice(VERBES_ENVOI)
        d = "il faut %s %s %s %s" % (v, a, m, b)
        c = "Il faut %s %s." % (v, b)
    return d, c


def gen_enfin(rng):
    """« a Lyon enfin a Villeurbanne » -> « a Villeurbanne »"""
    m = rng.choice(M_ENFIN)
    if rng.random() < 0.5:
        a = rng.choice(VILLES); b = _remplace(rng, VILLES, a)
        d = "c'est à %s %s à %s" % (a, m, b)
        c = "C'est à %s." % b
    else:
        a = rng.choice(OBJETS); b = _remplace(rng, OBJETS, a)
        d = "j'ai relu %s %s %s" % (a, m, b)
        c = "J'ai relu %s." % b
    return d, c


def gen_plutot(rng):
    """« mardi ou plutôt mercredi » -> « mercredi »"""
    m = rng.choice(M_PLUTOT)
    if rng.random() < 0.5:
        a = rng.choice(JOURS); b = _remplace(rng, JOURS, a)
        d = "on cale ça %s %s %s" % (a, m, b)
        c = "On cale ça %s." % b
    else:
        a = rng.choice(LIEUX); b = _remplace(rng, LIEUX, a)
        d = "je te propose %s %s %s" % (a, m, b)
        c = "Je te propose %s." % b
    return d, c


def gen_veux_dire(rng):
    """« Marie je veux dire Julie » -> « Julie »"""
    m = rng.choice(M_VEUX_DIRE)
    a = rng.choice(PRENOMS); b = _remplace(rng, PRENOMS, a)
    tpl = rng.choice([
        ("il faut prévenir %s %s %s", "Il faut prévenir %s."),
        ("c'est %s qui a le dossier %s %s", "C'est %s qui a le dossier."),
        ("j'en ai parlé à %s %s %s", "J'en ai parlé à %s."),
    ])
    return tpl[0] % (a, m, b), tpl[1] % b


def gen_non_sec(rng):
    """« a dix heures non a onze heures » -> « a 11h »"""
    m = rng.choice(M_NON_SEC)
    forme = rng.choice(["heure", "jour", "lieu", "prenom", "objet"])
    if forme == "heure" and num2words:
        ha = rng.randint(8, 19); hb = _remplace(rng, list(range(8, 20)), ha)
        mn = rng.choice([0, 0, 15, 30, 45])
        d = "le rendez-vous est à %s heures %s a %s heures%s" % (
            num2words(ha, lang="fr"), m, num2words(hb, lang="fr"),
            "" if not mn else " " + num2words(mn, lang="fr"))
        c = "Le rendez-vous est à %dh%s." % (hb, "" if not mn else "%02d" % mn)
    elif forme == "jour":
        a = rng.choice(JOURS); b = _remplace(rng, JOURS, a)
        v = rng.choice(["je passe", "on livre", "je rappelle", "il arrive",
                        "on demarre", "je rends %s" % rng.choice(OBJETS)])
        d = "%s %s %s %s" % (v, a, m, b); c = "%s %s." % (maj(v), b)
    elif forme == "lieu":
        a = rng.choice(LIEUX); b = _remplace(rng, LIEUX, a)
        d = "c'est %s %s %s" % (a, m, b); c = "C'est %s." % b
    elif forme == "prenom":
        a = rng.choice(PRENOMS); b = _remplace(rng, PRENOMS, a)
        d = "demande à %s %s à %s" % (a, m, b); c = "Demande à %s." % b
    else:
        a = rng.choice(OBJETS); b = _remplace(rng, OBJETS, a)
        d = "il me faut %s %s %s" % (a, m, b); c = "Il me faut %s." % b
    return d, c


def gen_nombre(rng):
    """« trois cents non trois cent cinquante euros » -> « 350 euros »

    Cette famille fait travailler DEUX competences a la fois : trancher la
    correction et normaliser le nombre. Elle renforce l'ITN au lieu de lui
    faire concurrence."""
    if not num2words:
        raise RuntimeError("num2words requis")
    m = rng.choice(M_NON_SEC + M_PARDON[:2])
    forme = rng.choice(["montant", "quantite", "pourcent"])
    if forme == "montant":
        a = rng.choice([100, 150, 200, 250, 300, 500, 800, 1200, 1500, 2000])
        b = a + rng.choice([50, 100, 150, 200, 500])
        d = "le devis est à %s euros %s %s euros" % (
            num2words(a, lang="fr"), m, num2words(b, lang="fr"))
        c = "Le devis est à %s euros." % ("{:,}".format(b).replace(",", " "))
    elif forme == "quantite":
        a = rng.randint(2, 40); b = _remplace(rng, [x for x in range(2, 41)], a)
        d = "il en faut %s %s %s" % (num2words(a, lang="fr"), m,
                                     num2words(b, lang="fr"))
        c = "Il en faut %d." % b
    else:
        a = rng.choice([10, 15, 20, 25, 30, 40, 50])
        b = _remplace(rng, [10, 15, 20, 25, 30, 40, 50, 60, 70], a)
        d = "on est à %s pour cent %s %s pour cent" % (
            num2words(a, lang="fr"), m, num2words(b, lang="fr"))
        c = "On est à %d %%." % b
    return d, c


# Verbes transitifs, pour composer des groupes verbaux varies : c'est la
# combinatoire, pas le poids, qui fixe le nombre de paires distinctes qu'une
# famille peut produire. VERBES x OBJETS x gabarits = quelques milliers.
VERBES_ACTION = ["relire", "valider", "boucler", "reprendre", "corriger",
                 "envoyer", "chiffrer", "classer", "signer", "archiver",
                 "revoir", "préparer"]


def gen_faux_depart(rng):
    """« je vais... on va y aller » -> « on va y aller »

    Pas de marqueur : c'est la reprise seule qui signale l'abandon. Le modele
    doit couper l'amorce, pas la ponctuer."""
    v = "%s %s" % (rng.choice(VERBES_ACTION), rng.choice(OBJETS))
    tpl = rng.choice([
        ("je vais je vais pas %s on va le faire", "On va le faire."),
        ("il faudrait qu'on qu'on puisse %s", "Il faudrait qu'on puisse %s."),
        ("on pourrait on devrait plutôt %s", "On devrait plutôt %s."),
        ("je te je t'envoie de quoi %s", "Je t'envoie de quoi %s."),
        ("faut que je faut qu'on puisse %s", "Il faut qu'on puisse %s."),
        ("j'ai commencé à j'ai fini de %s", "J'ai fini de %s."),
        ("on avait on s'était dit de %s", "On s'était dit de %s."),
    ])
    if tpl[0].count("%s") == 0:
        return tpl[0], tpl[1]
    return tpl[0] % v, tpl[1] % v


# ═══ CONTRE-EXEMPLES : le modele ne doit RIEN supprimer ════════════════════

def gen_non_reponse(rng):
    """« non c'est vrai que ... » — « non » repond, il ne corrige pas."""
    # La combinatoire, pas le poids, fixe le plafond d'une famille : cinq
    # phrases figees plafonnaient a 129 paires. Ici chaque gabarit tire ses
    # propres fentes, ce qui multiplie les variantes par plusieurs centaines.
    _o1 = rng.choice(OBJETS)
    _o2 = rng.choice(OBJETS)
    suite = rng.choice([
        "c'est vrai que %s est un peu %s" % (_o1, adj(rng, _o1)),
        "je ne crois pas que ce soit possible %s" % rng.choice(LIEUX),
        "on n'a pas encore reçu %s" % rng.choice(OBJETS),
        "ce n'est pas ce qu'on avait dit %s" % rng.choice(JOURS),
        "je préfère qu'on en reparle %s" % rng.choice(JOURS),
        "%s n'est pas encore %s" % (_o2, adj(rng, _o2)),
        "on ne sera pas %s %s" % (rng.choice(LIEUX), rng.choice(JOURS)),
        "je n'ai pas eu %s de %s" % (rng.choice(OBJETS), rng.choice(PRENOMS)),
        "ce n'est pas %s qui s'en occupe" % rng.choice(PRENOMS),
        "on ne peut pas %s %s avant %s" % (rng.choice(VERBES_ACTION),
                                           rng.choice(OBJETS), rng.choice(JOURS)),
        "%s ne veut pas %s %s" % (rng.choice(PRENOMS), rng.choice(VERBES_ACTION),
                                  rng.choice(OBJETS)),
        "je ne serai pas a %s %s" % (rng.choice(VILLES), rng.choice(JOURS)),
    ])
    d = "non %s" % suite
    c = "Non, %s." % suite
    return d, c


def gen_enfin_discursif(rng):
    """« enfin bref », « enfin voila » — ponctuation, pas correction."""
    forme = rng.choice(["bref", "voila", "tu vois", "quoi"])
    corps = rng.choice([
        "on verra %s" % rng.choice(JOURS),
        "%s est presque pret" % rng.choice(OBJETS),
        "il faut avancer sur %s" % rng.choice(OBJETS),
        "on se retrouve %s" % rng.choice(LIEUX),
    ])
    if rng.random() < 0.5:
        d, c = "%s enfin %s" % (corps, forme), "%s, enfin %s." % (maj(corps), forme)
    else:
        d, c = "enfin %s %s" % (forme, corps), "Enfin %s, %s." % (forme, corps)
    return d, c


def gen_double_valeur(rng):
    """« jeudi et vendredi » — deux valeurs legitimes, toutes deux gardees."""
    forme = rng.choice(["jours", "prenoms", "villes", "objets"])
    if forme == "jours":
        a = rng.choice(JOURS); b = _remplace(rng, JOURS, a)
        d = "je suis dispo %s et %s" % (a, b); c = "Je suis dispo %s et %s." % (a, b)
    elif forme == "prenoms":
        a = rng.choice(PRENOMS); b = _remplace(rng, PRENOMS, a)
        d = "c'est %s et %s qui s'en occupent" % (a, b)
        c = "C'est %s et %s qui s'en occupent." % (a, b)
    elif forme == "villes":
        a = rng.choice(VILLES); b = _remplace(rng, VILLES, a)
        d = "on a des bureaux a %s et a %s" % (a, b)
        c = "On a des bureaux a %s et a %s." % (a, b)
    else:
        a = rng.choice(OBJETS); b = _remplace(rng, OBJETS, a)
        d = "il me faut %s et %s" % (a, b); c = "Il me faut %s et %s." % (a, b)
    return d, c


def gen_plutot_comparatif(rng):
    """« c'est plutôt cher » — « plutôt » compare, il ne corrige pas."""
    _o = rng.choice(OBJETS)
    a = adj(rng, _o)
    corps = rng.choice([
        "%s est plutôt %s" % (_o, a),
        "je suis plutôt %s pour %s" % (rng.choice(["d'accord", "réservé", "favorable"]),
                                       rng.choice(OBJETS)),
        "c'est plutôt %s comme solution" % a,
        "on est plutôt %s sur le planning" % rng.choice(["en avance", "en retard",
                                                         "dans les temps"]),
        "%s est plutôt du genre à %s %s" % (rng.choice(PRENOMS),
                                            rng.choice(VERBES_ACTION),
                                            rng.choice(OBJETS)),
        "je passerais plutôt %s qu'à %s" % (rng.choice(LIEUX), rng.choice(LIEUX)),
        "%s serait plutôt dispo %s" % (rng.choice(PRENOMS), rng.choice(JOURS)),
        "on ira plutôt à %s qu'à %s" % (rng.choice(VILLES), rng.choice(VILLES)),
        "%s me paraît plutôt %s" % (rng.choice(OBJETS), a),
        "il vaut plutôt %s %s %s" % (rng.choice(VERBES_ACTION), rng.choice(OBJETS),
                                     rng.choice(JOURS)),
    ])
    return corps, maj(corps) + "."


def gen_pronom_sujet(rng):
    """CONTRE-EXEMPLE : le pronom sujet en tete de phrase RESTE.

    Mesure sur scribe-v6 puis v8 (notes d'entrainement §0.21) : « Ça coûte 250 euros »
    ressortait « Coûte 250 euros » — le compte de suppressions du modele etait
    au-dessus de la base, et c'est un pronom court en tete qui sautait. Rien
    dans le jeu ne montrait qu'un premier mot de deux ou trois lettres est du
    contenu : les hesitations en tete (« euh », « bah ») disparaissent, et un
    pronom leur ressemble. Ici les hesitations sont AUTOUR du pronom, avant et
    apres, pour que ce soit le pronom, et non l'hesitation, qui soit teste.
    L'ITN reste appliquee : c'est le pronom qu'on protege, pas la phrase."""
    if not num2words:
        raise RuntimeError("num2words requis")
    # Pas de « quatre-vingts » ni d'heure en lettres : « vingts » et « heures »
    # disparaissent legitimement a l'ITN, mais dans une famille contre-exemple
    # valider_paires.py ne distingue pas cette perte d'une suppression — meme
    # raison que MONTANTS_CE et f_heure_ecrite dans gen_cor_itn.py. L'heure
    # est donc deja ecrite (« 14h »), la forme que l'ASR produit reellement.
    n_eur = rng.choice([120, 150, 200, 250, 300, 450, 500, 800, 1200, 1500])
    n_pers = rng.randint(2, 40)
    h = "%dh" % rng.randint(8, 19)
    o = rng.choice(OBJETS)
    p = rng.choice(PRENOMS)
    j = rng.choice(JOURS)
    v = rng.choice(VERBES_ACTION)
    lieu = rng.choice(LIEUX)
    eur = "{:,}".format(n_eur).replace(",", " ")
    # « de » s'elide devant une voyelle : « d'Antoine », jamais « de Antoine »
    de_p = ("d'%s" if p[0] in "AEIOUH" else "de %s") % p
    d, c = rng.choice([
        ("ça coûte %s euros" % num2words(n_eur, lang="fr"), "Ça coûte %s euros." % eur),
        ("ça fait %s euros au total" % num2words(n_eur, lang="fr"),
         "Ça fait %s euros au total." % eur),
        ("ça se passe %s %s" % (lieu, j), "Ça se passe %s %s." % (lieu, j)),
        ("ça dépend %s" % de_p.lower(), "Ça dépend %s." % de_p),
        ("il faut %s %s" % (v, o), "Il faut %s %s." % (v, o)),
        ("il faut %s personnes pour ça" % num2words(n_pers, lang="fr"),
         "Il faut %d personnes pour ça." % n_pers),
        ("il reste %s à %s" % (o, v), "Il reste %s à %s." % (o, v)),
        ("il y a %s personnes" % num2words(n_pers, lang="fr"), "Il y a %d personnes." % n_pers),
        ("on se voit %s à %s" % (j, h), "On se voit %s à %s." % (j, h)),
        ("on se voit %s" % j, "On se voit %s." % j),
        ("on part %s %s" % (j, lieu), "On part %s %s." % (j, lieu)),
        ("on a %s euros de budget" % num2words(n_eur, lang="fr"),
         "On a %s euros de budget." % eur),
        ("c'est %s qui s'en occupe" % p, "C'est %s qui s'en occupe." % p),
        ("c'est %s euros" % num2words(n_eur, lang="fr"), "C'est %s euros." % eur),
        ("c'est %s" % lieu, "C'est %s." % lieu),
        ("je passe %s à %s" % (j, h), "Je passe %s à %s." % (j, h)),
        ("je dois %s %s" % (v, o), "Je dois %s %s." % (v, o)),
        ("elle arrive à %s" % h, "Elle arrive à %s." % h),
        ("elle veut %s %s" % (v, o), "Elle veut %s %s." % (v, o)),
        ("ils livrent %s" % j, "Ils livrent %s." % j),
        ("tu peux %s %s" % (v, o), "Tu peux %s %s." % (v, o)),
        ("nous avons %s euros" % num2words(n_eur, lang="fr"), "Nous avons %s euros." % eur),
        ("il est déjà %s" % h, "Il est déjà %s." % h),
    ])
    # Hesitations AUTOUR du pronom : avant, entre le pronom et le verbe, en
    # queue. Au moins une, pour que la paire ait quelque chose a retirer.
    avant = rng.choice(["euh ", "bah ", "alors euh ", "hum ", "ben ", "bon ", ""])
    milieu = rng.choice([" euh", " hum", ""]) if rng.random() < 0.5 else ""
    apres = rng.choice([" hein", " euh", ""]) if rng.random() < 0.35 else ""
    if not (avant or milieu or apres):
        avant = "euh "
    pronom, reste = d.split(" ", 1)
    return "%s%s%s %s%s" % (avant, pronom, milieu, reste, apres), c


# ═══ REGISTRES (D-G, acceptee le 2026-09-14) ═══════════════════════════════
# L'axe Styling etait fige a semi-formal depuis le 2026-09-03 ; il est ouvert
# ici a ~15 % du jeu, mesure a part. La correction reste tranchee dans TOUS
# les registres ; ce qui change est le rendu : `casual` et `semi-casual`
# gardent la tournure parlee (« ouais », « y'a », « faut »), la minuscule
# initiale, et n'ont pas de point final ; `formal` restitue « il y a », le
# « ne » de negation, et lisse les familiarites (« bagnole » -> « voiture »).
# Le francais garde ses ELISIONS dans tous les registres (« c'est », jamais
# « cest ») : spec.STYLING_RULES le dit, valider_paires.py le verifie.
#
# LIMITE, ET ELLE EST DANS LE VALIDATEUR : « t'as » -> « tu as », « on » ->
# « nous » (avec la conjugaison qui suit, « on part » -> « nous partons ») et
# la restitution du « ne » elide (« c'est pas » -> « ce n'est pas », « j'ai
# pas » -> « je n'ai pas », « y'a pas » -> « il n'y a pas ») sont dans
# STYLING_RULES["formal"] mais valider_paires.py les compte comme une
# invention : « as », « partons », « n'est », « n'ai », « n'y » n'ont aucune
# racine commune avec le cote sale (le jeton garde son apostrophe). Le
# registre formel se limite donc a ce que le validateur laisse passer — « il
# y a », « je ne sais pas », « il faut », « oui », « voiture », « travail » —
# et la limite est consignee dans le rapport de phase, pas contournee.
#
# Chaque gabarit porte DEUX formes ecrites : la parlee (casual, semi-casual)
# et la soutenue (formal). La correction {a} {m} {b} est dans les deux.
GABARITS_REGISTRE = [
    ("jour", "ouais on se voit {a} {m} {b}", "ouais on se voit {b}",
     "Oui, on se voit {b}."),
    ("jour", "on prend la bagnole {a} {m} {b} pour aller {l}",
     "on prend la bagnole {b} pour aller {l}", "On prend la voiture {b} pour aller {l}."),
    ("jour", "je suis dispo {a} {m} {b} si tu veux", "je suis dispo {b} si tu veux",
     "Je suis disponible {b} si tu veux."),
    ("jour", "y'a la réunion {a} {m} {b} faut pas l'oublier",
     "y'a la réunion {b} faut pas l'oublier", "Il y a la réunion {b}, il ne faut pas l'oublier."),
    ("jour", "je sais pas si {p} est là {a} {m} {b}", "je sais pas si {p} est là {b}",
     "Je ne sais pas si {p} est là {b}."),
    ("prenom", "je crois pas que ce soit {a} {m} {b} qui s'en occupe",
     "je crois pas que ce soit {b} qui s'en occupe",
     "Je ne crois pas que ce soit {b} qui s'en occupe."),
    ("prenom", "ouais {a} {m} {b} a fini son boulot sur {o}", "ouais {b} a fini son boulot sur {o}",
     "Oui, {b} a fini son travail sur {o}."),
    ("prenom", "y'a {a} {m} {b} qui passe {j}", "y'a {b} qui passe {j}",
     "Il y a {b} qui passe {j}."),
    ("prenom", "faut demander à {a} {m} {b} pour {o}", "faut demander à {b} pour {o}",
     "Il faut demander à {b} pour {o}."),
    ("objet", "faut relire {a} {m} {b} avant {j}", "faut relire {b} avant {j}",
     "Il faut relire {b} avant {j}."),
    ("objet", "je suis pas arrivé à {v} {a} {m} {b}", "je suis pas arrivé à {v} {b}",
     "Je ne suis pas arrivé à {v} {b}."),
    ("objet", "y'a un truc à voir sur {a} {m} {b}", "y'a un truc à voir sur {b}",
     "Il y a une chose à voir sur {b}."),
    ("objet", "ouais {p} veut {v} {a} {m} {b} ce soir", "ouais {p} veut {v} {b} ce soir",
     "Oui, {p} veut {v} {b} ce soir."),
    ("objet", "je pense pas qu'on ait fini {a} {m} {b}", "je pense pas qu'on ait fini {b}",
     "Je ne pense pas qu'on ait fini {b}."),
    ("lieu", "on se retrouve {a} {m} {b} c'est plus simple", "on se retrouve {b} c'est plus simple",
     "On se retrouve {b}, c'est plus simple."),
    ("lieu", "ouais on mange {a} {m} {b} {j}", "ouais on mange {b} {j}",
     "Oui, on mange {b} {j}."),
    ("lieu", "y'a trop de monde {a} {m} {b} du coup on verra", "y'a trop de monde {b} du coup on verra",
     "Il y a trop de monde {b}, du coup on verra."),
    ("ville", "je suis pas à {a} {m} à {b} cette semaine", "je suis pas à {b} cette semaine",
     "Je ne suis pas à {b} cette semaine."),
    ("ville", "ouais {p} est en poste à {a} {m} à {b} maintenant", "ouais {p} est en poste à {b} maintenant",
     "Oui, {p} est en poste à {b} maintenant."),
    ("ville", "ouais le client est à {a} {m} à {b} c'est tout près", "ouais le client est à {b} c'est tout près",
     "Oui, le client est à {b}, c'est tout près."),
]
SOURCES_REGISTRE = {"jour": JOURS, "prenom": PRENOMS, "objet": OBJETS,
                    "lieu": LIEUX, "ville": VILLES}


def _registre(rng, styling):
    """Une correction tranchee, rendue dans le registre demande."""
    src, d_tpl, c_parle, c_soutenu = rng.choice(GABARITS_REGISTRE)
    a = rng.choice(SOURCES_REGISTRE[src])
    b = _remplace(rng, SOURCES_REGISTRE[src], a)
    m = rng.choice(M_PARDON[:2] + M_NON_SEC + M_ENFIN[:1] + M_PLUTOT[:1] + M_VEUX_DIRE[:1])
    ex = {"a": a, "b": b, "m": m, "p": rng.choice(PRENOMS), "o": rng.choice(OBJETS),
          "j": rng.choice(JOURS), "l": rng.choice(LIEUX), "v": rng.choice(VERBES_ACTION)}
    d = d_tpl.format(**ex)
    if styling == "formal":
        c = c_soutenu.format(**ex)
        return d, c[0].upper() + c[1:]
    # casual et semi-casual : tournure parlee, minuscule initiale (les noms
    # propres gardent la leur), pas de point final
    return d, c_parle.format(**ex)


def gen_registre_casual(rng):
    return _registre(rng, "casual")


def gen_registre_semi_casual(rng):
    return _registre(rng, "semi-casual")


def gen_registre_formel(rng):
    return _registre(rng, "formal")


REGISTRE_PAR_FAMILLE = {"registre_casual": "casual", "registre_semi_casual": "semi-casual",
                        "registre_formel": "formal"}


FAMILLES = [
    # trancher
    ("pardon", gen_pardon, 15),
    ("enfin", gen_enfin, 11),
    ("plutot", gen_plutot, 9),
    ("veux_dire", gen_veux_dire, 8),
    ("non_sec", gen_non_sec, 10),
    ("nombre", gen_nombre, 12),
    ("faux_depart", gen_faux_depart, 8),
    # ne rien supprimer — 27 % du jeu, et c'est deliberé
    ("non_reponse", gen_non_reponse, 13),
    ("enfin_discursif", gen_enfin_discursif, 7),
    ("double_valeur", gen_double_valeur, 7),
    ("plutot_comparatif", gen_plutot_comparatif, 8),
    # phase 3 (2026-09-14) — memes noms que gen_correction_en.py
    ("pronom_sujet", gen_pronom_sujet, 8),           # contre-exemple
    # registres (D-G) : ~15 % du jeu, mesures a part
    ("registre_casual", gen_registre_casual, 6),
    ("registre_semi_casual", gen_registre_semi_casual, 6),
    ("registre_formel", gen_registre_formel, 7),
]
CONTRE = {"non_reponse", "enfin_discursif", "double_valeur", "plutot_comparatif",
          "pronom_sujet"}


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 6000
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SP, "pairs_correction.jsonl")
    rng = random.Random(SEED)
    noms = [f[0] for f in FAMILLES]
    poids = [f[2] for f in FAMILLES]
    fns = {f[0]: f[1] for f in FAMILLES}

    seen, rows, stats = set(), [], collections.Counter()
    tries = 0
    while len(rows) < n_total and tries < n_total * 60:
        tries += 1
        fam = rng.choices(noms, weights=poids)[0]
        try:
            dirty, clean = fns[fam](rng)
        except Exception:
            continue
        if dirty in seen:
            continue
        seen.add(dirty)
        # Le cote sale doit ressembler a de l'ASR : une hesitation de temps en
        # temps, qui disparait en sortie comme partout ailleurs.
        if rng.random() < 0.20:
            h = rng.choice(HESITATIONS)
            if h:
                dirty = h + dirty
        stats[fam] += 1
        styling = REGISTRE_PAR_FAMILLE.get(fam, "semi-formal")
        rows.append({"id": "cor-%05d" % len(rows), "file": "cor-%s" % fam,
                     "source": "correction", "lang": "fr", "held_out": False,
                     "styling": styling, "structure": "prose",
                     "context": "general",
                     "control": CONTROL.replace("semi-formal", styling),
                     "dirty": dirty, "clean": clean})

    # 8 % tenus a l'ecart PAR FAMILLE. Un decoupage par fichier emporterait des
    # familles entieres : elles n'ont que onze valeurs de `file` distinctes.
    par_fam = collections.defaultdict(list)
    for r in rows:
        par_fam[r["file"]].append(r)
    for fam, group in par_fam.items():
        for r in rng.sample(group, max(1, int(len(group) * 0.08))):
            r["held_out"] = True

    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    tranche = sum(stats[n] for n, _, _ in FAMILLES if n not in CONTRE)
    print("paires d'auto-correction : %d  (%d tentatives, %d doublons ecartes)"
          % (len(rows), tries, tries - len(rows)))
    print("%-20s %6s %6s" % ("famille", "n", "%"))
    for fam, _, _ in FAMILLES:
        marque = "   <- contre-exemple" if fam in CONTRE else ""
        print("%-20s %6d %5.1f%%%s" % (fam, stats[fam],
                                       100.0 * stats[fam] / max(1, len(rows)), marque))
    print("\ntrancher : %d (%.0f %%) | ne rien supprimer : %d (%.0f %%)"
          % (tranche, 100.0 * tranche / max(1, len(rows)),
             len(rows) - tranche, 100.0 * (len(rows) - tranche) / max(1, len(rows))))
    print("tenues a l'ecart : %d" % sum(1 for r in rows if r["held_out"]))
    print("-> %s" % out)


if __name__ == "__main__":
    main()
