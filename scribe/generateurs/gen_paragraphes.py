# -*- coding: utf-8 -*-
"""Paragraphes francais — apprendre a couper une dictee longue, et a NE PAS
la couper.

LE TROU, RELEVE PAR ALEX LE 2026-09-06, ET JAMAIS BOUCHE EN FRANCAIS
Une dictee de plusieurs minutes ressortait en un seul bloc. L'anglais a recu
la regle et le generateur en v4/v5 (gen_paragraphes_en.py) ; scribe-v8, lui,
n'a JAMAIS vu de saut de paragraphe — ses paires synthetiques sont des phrases
isolees, ses unites SUMM-RE font 75 mots de mediane et sortent du decoupage en
une seule coulee. Ce que le modele ne voit jamais, il ne le produit jamais.
La regle est ecrite dans spec.STRUCTURE_RULES["prose"] ; ce fichier la MONTRE.

CE QUI CHANGE PAR RAPPORT A L'ANGLAIS, ET POURQUOI
  - la source est `pairs_summre.jsonl`, les paires reelles du professeur sur
    SUMM-RE. Un id d'unite est `<reunion>_<locuteur>#<rang>` (summre_units.py :
    « 004c_PAPH_013#000 »), et `file` est la REUNION (preparer_unites.py :
    meeting_id). Deux unites de la meme piste (`<reunion>_<locuteur>`) sont
    deux tranches consecutives d'une meme prise de parole ; deux unites de
    reunions differentes parlent de sujets differents. Deux locuteurs d'une
    MEME reunion parlent du meme sujet : on ne les prend jamais pour deux
    sujets, c'est pour ca que `sujets` tire par reunion et non par piste.
  - les transitions sont francaises. Les PURES (« bon », « alors », « euh
    donc », « ok ») disparaissent comme une hesitation ; les PORTEUSES
    (« ensuite », « autre chose », « sinon », « et dernier point », « aussi »,
    « par ailleurs », « au fait ») restent en tete du nouveau paragraphe avec
    une forme ecrite IMPOSEE ici, pas devinee par le modele.
  - `sans_perte` lit TABLES["fr"] de valider_paires.py.
  - 40 % des cotes sales sont SANS ponctuation de fin de phrase, comme en
    anglais : Cohere ponctue, un autre moteur ne le fera pas, et le modele
    doit entendre le changement de sujet, pas le point deja present.

DEUX FAMILLES, ET LA SECONDE COMPTE AUTANT QUE LA PREMIERE
  sujets       2 a 4 unites de REUNIONS DIFFERENTES, collees bout a bout du
               cote sale (avec parfois une transition parlee), separees par
               une LIGNE VIDE du cote propre.
  meme_sujet   contre-exemple : ce qui ne doit PAS etre coupe — une unite
               LONGUE a sujet unique, ou 2-3 unites CONSECUTIVES d'une meme
               piste. Un seul paragraphe des deux cotes.

AUCUNE FUITE : une paire tenue a l'ecart est construite EXCLUSIVEMENT a partir
d'unites elles-memes tenues a l'ecart (la reserve SUMM-RE est tiree par
reunion, §0.13). Melanger les deux pools mettrait du contenu d'evaluation dans
l'entrainement par la bande.

Usage : gen_paragraphes.py [n] [sortie.jsonl]
"""
import collections, json, os, random, re, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL — voir scribe/chemins.py

SP = chemins.TRAVAIL           # donnees : hors depot ; SCRIBE_TRAVAIL, sinon le cwd
SEED = 20260914
CONTROL = "[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]"
SOURCE = os.path.join(SP, "pairs_summre.jsonl")
MAX_MOTS = 260                 # au-dela, on retire une unite
LONG_MIN = 60                  # une unite « longue » (mediane SUMM-RE : 75 mots)
PLANCHER = 200

# Transitions PURES : des marqueurs de discours, qui disparaissent comme une
# hesitation. Elles signalent le changement de sujet sans rien affirmer.
TRANSITIONS_PURES = ["bon", "alors", "euh donc", "ok", "bon alors", "donc euh",
                     "voilà", "euh", "bon voilà", "ok alors"]

# Transitions PORTEUSES : elles restent, en tete du nouveau paragraphe, parce
# qu'elles portent du sens (« ensuite », « autre chose »). La forme ecrite est
# imposee ici, pas devinee par le modele.
TRANSITIONS_PORTEUSES = {
    "ensuite": "Ensuite,",
    "autre chose": "Autre chose :",
    "sinon": "Sinon,",
    "et dernier point": "Dernier point :",
    "dernier point": "Dernier point :",
    "aussi": "Aussi,",
    "par ailleurs": "Par ailleurs,",
    "au fait": "Au fait,",
    "et puis": "Et puis,",
    "deuxième chose": "Deuxième chose :",
}


def _mots(s):
    return len(s.split())


# UN COTE SALE SANS PONCTUATION, PARCE QUE C'EST UN REGIME REEL
# Cohere tourne avec `punctuation: true`, donc le cote sale du corpus est
# ponctue et capitalise. Le modele apprenait alors a couper AUX POINTS deja
# presents, et non a entendre un changement de sujet (mesure sur scribe-en-v4,
# cas « 15-paragraphes » : trois sujets fondus en un). On montre les DEUX
# regimes. Le point de « github.com », de « 14h30 » ou d'une abreviation est
# preserve : UNIQUEMENT la ponctuation suivie d'une espace ou d'une fin de
# chaine est retiree — retirer tous les points aveuglement fabriquait un mot
# « ie » a partir de « i.e. », que valider_paires signalait a juste titre.
def _sans_ponctuation(s):
    s = re.sub(r"\s*[.?!;:,…](?=\s|$)", "", s)
    return re.sub(r"\s+", " ", s).strip().lower()


# Mots ordinaires les plus frequents en tete d'une unite : quand la transition
# porteuse prend la tete du paragraphe, la phrase qui suivait perd sa
# majuscule SEULEMENT si son premier mot est l'un d'eux. On ne prend aucun
# risque avec un nom propre (« Marie » reste « Marie »).
ORDINAIRES = {"le", "la", "les", "l'", "un", "une", "des", "du", "de", "je",
              "j'", "tu", "il", "elle", "on", "nous", "vous", "ils", "elles",
              "c'", "c'est", "ce", "cette", "ces", "ça", "il", "y", "et",
              "mais", "donc", "en", "à", "au", "aux", "pour", "sur", "dans",
              "si", "quand", "comme", "moi", "toi", "oui", "non", "là", "ici",
              "après", "avant", "avec", "sans", "par", "pas", "plus", "tout",
              "toute", "tous", "bon", "alors", "enfin", "bref", "voilà",
              "faut", "faudrait", "y'a"}


def _minuscule_debut(s):
    premier = s.split(" ", 1)[0]
    cle = premier.lower().strip(",.")
    # une forme elidee (« l'équipe », « j'ai », « c'est ») n'est jamais un nom
    # propre en tete de phrase ; un mot-outil non plus.
    if cle in ORDINAIRES or re.match(r"^(l|j|c|d|qu|n|s|m|t)'", cle):
        return premier[0].lower() + s[1:]
    return s


def charger():
    """Les unites reelles utilisables : semi-formal / prose / general.

    Les autres portent des listes ou une mise en page d'e-mail du cote propre ;
    les coller bout a bout produirait un document dont la structure ne suit
    plus la ligne de controle."""
    rows = [json.loads(l) for l in open(SOURCE, encoding="utf-8")]
    return [r for r in rows
            if r.get("styling") == "semi-formal"
            and r.get("structure") == "prose"
            and r.get("context") == "general"
            and r.get("clean", "").strip() and r.get("dirty", "").strip()]


def sans_perte(u):
    """L'unite perd-elle un mot de contenu, ou un chiffre, entre le sale et le
    propre ?

    Le professeur reecrit legitimement (registre, negation restituee), mais la
    famille contre-exemple exige que RIEN ne disparaisse : valider_paires.py
    le verifie sur la paire ASSEMBLEE, donc on ecarte en amont les unites qui
    le feraient echouer. On reutilise ses propres fonctions et sa table
    francaise plutot que d'en reecrire une variante qui deriverait."""
    from valider_paires import TABLES, _mots as vmots, _racine, chiffres
    T = TABLES["fr"]
    md, mc = set(vmots(u["dirty"], T["outils"])), set(vmots(u["clean"], T["outils"]))
    rc = {_racine(x, T["suffixes"]) for x in mc}
    perdus = {x for x in (md - mc) - T["hesitations"] - T["nombres_mots"]
              if _racine(x, T["suffixes"]) not in rc
              and T["synonymes"].get(x) not in mc}
    if perdus:
        return False
    # meme regle que valider_paires : le decompte ne vaut que si l'entree ne
    # dicte aucun nombre en lettres, sinon l'ITN cree legitimement un chiffre.
    if not (set(vmots(u["dirty"], T["outils"])) & T["nombres_mots"]):
        return chiffres(u["dirty"]) == chiffres(u["clean"])
    return True


def _piste(u):
    """`004c_PAPH_013#007` -> `004c_PAPH_013` : la piste d'UN locuteur dans
    UNE reunion (summre_units.py)."""
    return u["id"].rsplit("#", 1)[0]


def _rang(u):
    return int(u["id"].rsplit("#", 1)[1])


def discours(units):
    """Les unites groupees par PISTE, triees par rang. Deux unites du meme
    groupe sont deux tranches consecutives d'une meme prise de parole : meme
    locuteur, meme reunion, meme sujet."""
    g = collections.defaultdict(list)
    for u in units:
        g[_piste(u)].append(u)
    for k in g:
        g[k].sort(key=_rang)
    return g


def gen_sujets(rng, pool_par_reunion):
    """2 a 4 unites de REUNIONS differentes -> autant de paragraphes."""
    k = min(rng.choice([2, 2, 3, 3, 4]), len(pool_par_reunion))
    reunions = rng.sample(list(pool_par_reunion), k)
    unites = [rng.choice(pool_par_reunion[s]) for s in reunions]
    while len(unites) > 2 and sum(_mots(u["dirty"]) for u in unites) > MAX_MOTS:
        unites.pop()
    sales, propres = [unites[0]["dirty"]], [unites[0]["clean"]]
    for u in unites[1:]:
        t = rng.random()
        if t < 0.30:                                   # transition pure
            m = rng.choice(TRANSITIONS_PURES)
            sales.append(m + " " + u["dirty"][0].lower() + u["dirty"][1:])
            propres.append(u["clean"])
        elif t < 0.60:                                 # transition porteuse
            m = rng.choice(list(TRANSITIONS_PORTEUSES))
            sales.append(m + " " + u["dirty"][0].lower() + u["dirty"][1:])
            propres.append("%s %s" % (TRANSITIONS_PORTEUSES[m],
                                      _minuscule_debut(u["clean"])))
        else:                                          # aucune transition
            sales.append(u["dirty"])
            propres.append(u["clean"])
    return " ".join(sales), "\n\n".join(propres)


def gen_meme_sujet(rng, longues, fenetres):
    """Ce qui ne doit PAS etre coupe : une unite longue, ou deux tranches
    consecutives d'une meme piste. Un seul paragraphe des deux cotes."""
    # Quand un seul des deux gisements existe, on y puise toujours : un corpus
    # ou aucune unite n'atteint LONG_MIN (ou sans fenetre consecutive) ne doit
    # pas faire tomber le generateur.
    if fenetres and (not longues or rng.random() < 0.55):
        f = rng.choice(fenetres)
        return " ".join(u["dirty"] for u in f), " ".join(u["clean"] for u in f)
    u = rng.choice(longues)
    return u["dirty"], u["clean"]


FAMILLES = [("sujets", 65), ("meme_sujet", 35)]
CONTRE = {"meme_sujet"}


def _fenetres(g):
    """Fenetres de 2 et 3 unites REELLEMENT consecutives (rangs qui se
    suivent). Un trou de rang veut dire qu'une unite a ete ecartee entre les
    deux — trop courte pour summre_units.py, ou rejetee par le QC — donc du
    contenu manque et la continuite n'est plus sure."""
    out = []
    for v in g.values():
        rangs = [_rang(u) for u in v]
        for n in (2, 3):
            for i in range(len(v) - n + 1):
                if rangs[i + n - 1] - rangs[i] == n - 1 and \
                        sum(_mots(x["dirty"]) for x in v[i:i + n]) <= MAX_MOTS:
                    out.append(v[i:i + n])
    return out


def _pools(units, propres):
    """`sujets` puise dans TOUTES les unites : ce que le professeur a reecrit
    (« quatorze heures » -> « 14h » perd le mot « heures », « quatre-vingts »
    -> « 80 » perd « vingts ») est legitime et informatif la. `meme_sujet`,
    contre-exemple, ne puise que dans les unites SANS perte : valider_paires
    y compterait « heures » comme une suppression, et il aurait raison de ne
    pas savoir faire la difference."""
    par_reunion = collections.defaultdict(list)
    for u in units:
        par_reunion[u["file"]].append(u)
    g = discours(propres)
    longues = [u for u in propres if _mots(u["dirty"]) >= LONG_MIN]
    return dict(par_reunion), _fenetres(g), longues


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SP, "pairs_paragraphes.jsonl")
    rng = random.Random(SEED)

    toutes = charger()
    propres = [u for u in toutes if sans_perte(u)]
    ecartees = len(toutes) - len(propres)

    # Deux mondes etanches : une paire tenue a l'ecart ne voit que des unites
    # tenues a l'ecart. C'est la seule facon de garder le jeu d'evaluation
    # honnete quand une paire porte plusieurs unites.
    mondes = {
        False: _pools([u for u in toutes if not u.get("held_out")],
                      [u for u in propres if not u.get("held_out")]),
        True: _pools([u for u in toutes if u.get("held_out")],
                     [u for u in propres if u.get("held_out")]),
    }

    rows, seen, stats = [], set(), collections.Counter()

    def produire(fam, tenu, part):
        """Tire jusqu'a `part` paires distinctes, ou jusqu'a epuisement de la
        combinatoire. Rend le nombre reellement produit."""
        par_reunion, fenetres, longues = mondes[tenu]
        if fam == "sujets" and len(par_reunion) < 2:
            return 0
        if fam == "meme_sujet" and not (fenetres or longues):
            return 0
        essais, faits = 0, 0
        while faits < part and essais < max(400, part * 120):
            essais += 1
            d, c = (gen_sujets(rng, par_reunion) if fam == "sujets"
                    else gen_meme_sujet(rng, longues, fenetres))
            if rng.random() < 0.40:
                d = _sans_ponctuation(d)
            if d in seen:
                continue
            seen.add(d)
            faits += 1
            stats[fam] += 1
            rows.append({"id": "par-fr-%05d" % len(rows), "file": "par-%s" % fam,
                         "source": "paragraphes", "lang": "fr", "held_out": tenu,
                         "styling": "semi-formal", "structure": "prose",
                         "context": "general", "control": CONTROL,
                         "dirty": d, "clean": c})
        return faits

    # LE CONTRE-EXEMPLE D'ABORD, ET C'EST LUI QUI FIXE LA TAILLE DU JEU.
    # `meme_sujet` est plafonne par la combinatoire du corpus (fenetres
    # consecutives, unites longues) ; `sujets` ne l'est pas du tout — les
    # reunions se combinent librement. Demander 65/35 en poids donnerait donc
    # 82/18 en sortie, et un contre-exemple famelique est exactement ce que
    # §0.19 a appris a ne pas faire. On produit le contre-exemple jusqu'a
    # epuisement, puis on cale l'autre famille sur lui.
    part_contre = dict(FAMILLES)["meme_sujet"]
    part_regle = dict(FAMILLES)["sujets"]
    obtenu = {}
    for tenu in (False, True):
        cible = int(n_total * part_contre / 100.0)
        part = int(cible * 0.08) if tenu else cible - int(cible * 0.08)
        obtenu[tenu] = produire("meme_sujet", tenu, part)
    for tenu in (False, True):
        produire("sujets", tenu, int(obtenu[tenu] * part_regle / float(part_contre)))

    rng.shuffle(rows)
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n = max(1, len(rows))
    print("paires de paragraphes : %d  (%d unites reelles, %d ecartees du contre-exemple pour perte)"
          % (len(rows), len(toutes), ecartees))
    print("%-14s %6s %6s %8s" % ("famille", "n", "%", "held_out"))
    for fam, _ in FAMILLES:
        k = stats[fam]
        h = sum(1 for r in rows if r["file"] == "par-" + fam and r["held_out"])
        marque = "   <- contre-exemple" if fam in CONTRE else ""
        print("%-14s %6d %5.1f%% %8d%s" % (fam, k, 100.0 * k / n, h, marque))
    avec = sum(1 for r in rows if "\n\n" in r["clean"])
    print("\nparagraphes multiples : %d (%.0f %%)  |  bloc unique : %d"
          % (avec, 100.0 * avec / n, len(rows) - avec))
    if rows:
        print("mots par paire (sale) : mediane %d, max %d"
              % (sorted(_mots(r["dirty"]) for r in rows)[len(rows) // 2],
                 max(_mots(r["dirty"]) for r in rows)))
    print("tenues a l'ecart : %d" % sum(1 for r in rows if r["held_out"]))
    for fam, _ in FAMILLES:
        if stats[fam] < PLANCHER:
            print("ATTENTION : %s sous le plancher de %d — elargir la matiere"
                  % (fam, PLANCHER))
    print("familles contre-exemple pour valider_paires.py : %s" % " ".join(sorted(CONTRE)))
    print("-> %s" % out)


if __name__ == "__main__":
    main()
