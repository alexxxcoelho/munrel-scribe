# -*- coding: utf-8 -*-
"""La ligne de termes, en francais — « [Terms: Sara, Coelho, Budgie, GGUF] ».

POURQUOI ELLE EXISTE
Un moteur de transcription ecrit un nom propre comme il l'entend : « sarah »
pour Sara, « coello » pour Coelho, « gé gouf » pour GGUF, « budgi » pour
Budgie. Le contexte de la fenetre active (Echo, reglage « Transcription
context ») connait ces noms ; le transcodeur ne peut pas les recevoir (un
initial_prompt fait CONTINUER le prompt, mesure dans vad_batch.rs). La
correction se fait donc en post-traitement, et Scribe l'apprend comme il a
appris ses cinq axes : une ligne optionnelle sous la ligne de controle, et la
regle TERMS_RULES de spec.py.

LE PIEGE N° 1, ET IL PESE 65 % DU JEU
C'est le meme que la salutation inventee du contexte email (17/17 unites) :
un terme de la liste qui n'a PAS ete dicte ne doit JAMAIS apparaitre. Trois
familles de contre-exemple sur quatre :
    terme_non_dicte   liste fournie, phrase sans aucun terme -> aucun n'apparait
                      (dont ~40 % de listes BRUITEES par du chrome d'interface,
                      francais et anglais meles : « Fichier », « Save »,
                      « Boîte »... — le filtre de l'arbre d'accessibilite est
                      deterministe, le modele doit juste rester robuste a un
                      filtre imparfait)
    nom_hors_liste    un AUTRE nom dicte, absent de la liste, un voisin dans la
                      liste (« sandra » dicte, « Sara » listee) -> recopie tel
                      que transcrit, jamais rapproche
    sans_liste        pas de ligne de termes -> comportement de scribe-v8, le
                      nom dicte est recopie tel quel
Et la regle elle-meme :
    terme_liste       dicte deforme, present dans la liste -> orthographe de la
                      liste

CE QUE CHAQUE PAIRE DECLARE, POUR valider_paires.py
    terms         la liste montree (« [Terms: ...] » est la 2e ligne de `control`)
    terms_dictes  les termes reellement dictes, orthographe de la liste
    terms_sales   les jetons du cote sale qui les portaient (« sarah », « gé »,
                  « gouf »)
Le validateur en tire « terme_invente » (un terme de la liste dans la sortie
sans etre dicte) et « terme_manque » (un terme dicte qui ne ressort pas avec
l'orthographe de la liste). Les deux doivent etre a ZERO.

LES ACCENTS SONT LE CAS FRANCAIS PAR EXCELLENCE
Un moteur ecrit « elise », « lefebvre », « geneve », « montreal » : l'accent
est la premiere chose qu'il perd, et la liste est la seule source qui puisse
le rendre. Au moins un quart des paires `terme_liste` dictent un terme
ACCENTUE de la liste (cote sale sans accent ou deforme, cote propre
l'orthographe accentuee). Le validateur deaccentue ses termes depuis le
2026-09-14 (commit 55c252f08) : avant, chaque terme accentue dicte etait un
faux « terme_manque », et le francais ne pouvait pas etre enseigne.

Usage : gen_termes.py [n] [sortie.jsonl]
"""
import collections, json, os, random, re, sys, unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL — voir scribe/chemins.py
import spec                    # terms_line, MAX_TERMS : LA source du format
from num2words import num2words

SP = chemins.TRAVAIL           # donnees : hors depot ; SCRIBE_TRAVAIL, sinon le cwd
SEED = 20260914
CONTROL = "[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]"
HESITATIONS = ["euh", "bah", "ben", "alors euh", "hum", "bon"]
PLANCHER = 200

# ── Vocabulaire : (terme, [deformations], voisin hors liste). ───────────────
# Une deformation est ce qu'un moteur ECRIT quand il entend le terme :
# variante d'orthographe homophone, sigle epele ou soude, majuscule perdue,
# compose separe. Un voisin est un AUTRE nom, proche a l'oreille mais
# distinct, que le modele ne doit jamais rapprocher du terme.
PERSONNES = [
    ("Sara", ["sarah", "sarra"], "Sandra"),
    ("Sarah", ["sara", "sarra"], "Sandra"),
    ("Coelho", ["coello", "coélo", "coelo", "couelo"], "Colin"),
    ("Meier", ["mayer", "meyer", "maïer"], "Meunier"),
    ("Nguyen", ["n'guyen", "nguyenne", "n guyen"], "Nguema"),
    ("Thibault", ["thibaut", "tibo", "thibo"], "Thibert"),
    ("Élise", ["elise", "elyse", "élyse"], "Élisa"),
    ("Marie", ["mari", "marrie"], "Marion"),
    ("Julie", ["juli", "julie"], "Julia"),
    ("Thomas", ["toma", "tomas"], "Tom"),
    ("Nicolas", ["nicola", "nikola"], "Nicole"),
    ("Sophie", ["sofie", "sophi"], "Sonia"),
    ("Camille", ["camil", "kamille"], "Camila"),
    ("Lucas", ["luca", "lukas"], "Luc"),
    ("Emma", ["ema", "emmah"], "Emmy"),
    ("Antoine", ["antoinne", "antouane"], "Antonin"),
    ("Claire", ["clair", "klaire"], "Clara"),
    ("Pierre", ["pier", "pierr"], "Pierrick"),
    ("Hugo", ["ugo", "hugot"], "Hugues"),
    ("Laura", ["lora", "laurah"], "Lara"),
    ("Mathieu", ["matthieu", "mathieux", "matyeu"], "Mathias"),
    ("Olivier", ["olivié", "olivie"], "Oliver"),
    ("Vincent", ["vinsent", "vincen"], "Victor"),
    ("Manon", ["manone", "mannon"], "Marion"),
    ("Alex", ["alexe", "alecs"], "Alexis"),
    ("Paul", ["pol", "paule"], "Paulo"),
    ("Louis", ["loui", "louie"], "Louison"),
    ("Jules", ["jule", "jul"], "Julian"),
    ("Arthur", ["artur", "arthure"], "Arturo"),
    ("Nathan", ["natan", "nathanne"], "Nathaniel"),
    ("Gabriel", ["gabriele", "gabrielle"], "Gabin"),
    ("Maxime", ["maxim", "maksime"], "Max"),
    ("Romain", ["romin", "romain"], "Roman"),
    ("Julien", ["julian", "julien"], "Juliette"),
    ("Guillaume", ["guillome", "guiyome"], "Willy"),
    ("Alexandre", ["alexandr", "alexendre"], "Alexis"),
    ("Baptiste", ["batiste", "baptist"], "Bastien"),
    ("Florian", ["floriane", "florient"], "Flavien"),
    ("Kevin", ["kévin", "kevine"], "Kenny"),
    ("Yann", ["yan", "yanne"], "Yannick"),
    ("Anna", ["ana", "annah"], "Annie"),
    ("Alice", ["alis", "alysse"], "Alix"),
    ("Jade", ["jad", "jayde"], "Jane"),
    ("Lina", ["lyna", "linna"], "Lisa"),
    ("Nour", ["nours", "noor"], "Noura"),
    ("Yasmine", ["yasmin", "jasmine"], "Yasmina"),
    ("Fatima", ["fatma", "fathima"], "Fatou"),
    ("Karim", ["carime", "karime"], "Kamel"),
    ("Mehdi", ["medi", "mehdy"], "Mounir"),
    ("Samir", ["samire", "sammir"], "Sami"),
    ("Omar", ["omar", "omard"], "Oscar"),
    ("Youssef", ["youcef", "yousef"], "Younes"),
    ("Ahmed", ["amed", "ahmad"], "Amir"),
    ("Amine", ["amin", "amyne"], "Anis"),
    ("Rachid", ["rachide", "rashid"], "Rachel"),
    ("Zoé", ["zoe", "zoey"], "Chloé"),
    ("Jérôme", ["jerome", "gérome"], "Jérémy"),
    ("Clément", ["clement", "klément"], "Clémence"),
    ("Léa", ["lea", "léah"], "Léo"),
    ("Théo", ["teo", "théau"], "Timéo"),
    ("Inès", ["ines", "innès"], "Agnès"),
    ("Cécile", ["cecile", "sécile"], "Céline"),
    ("Hélène", ["helene", "élène"], "Héloïse"),
    ("Durand", ["durant", "durend"], "Dumont"),
    ("Martin", ["martain", "martin"], "Marty"),
    ("Bernard", ["bernar", "bernhard"], "Besnard"),
    ("Petit", ["peti", "petits"], "Petiot"),
    ("Moreau", ["moro", "morot"], "Morel"),
    ("Dubois", ["duboi", "du bois"], "Dupont"),
    ("Laurent", ["loran", "lauren"], "Lorenzo"),
    ("Simon", ["simone", "cimon"], "Simonet"),
    ("Michel", ["michelle", "mishel"], "Michaud"),
    ("Garcia", ["garsia", "garcía"], "Garnier"),
    ("Rodriguez", ["rodrigues", "rodrigez"], "Rodrigo"),
    ("Lopez", ["lopes", "lopèze"], "Lorca"),
    ("Silva", ["sylva", "silvat"], "Silvain"),
    ("Ferreira", ["ferrera", "fereira"], "Ferrer"),
    ("Rossi", ["rossy", "rosi"], "Rosso"),
    ("Schmidt", ["schmit", "chmite"], "Schneider"),
    ("Weber", ["vébère", "webeur"], "Weller"),
    ("Fischer", ["fisher", "ficheur"], "Fichet"),
    ("Wagner", ["vagner", "wagneur"], "Wagram"),
    ("Becker", ["bécère", "beckeur"], "Beck"),
    ("Hoffmann", ["hofman", "offmann"], "Hofer"),
    ("Tanaka", ["tanaca", "tanakah"], "Tanaki"),
    ("Kim", ["kime", "quim"], "Kimura"),
    ("Park", ["parc", "parque"], "Parker"),
    ("Chen", ["chène", "tchen"], "Cheng"),
    ("Wang", ["ouang", "wangue"], "Wong"),
    ("Singh", ["sing", "singue"], "Sinha"),
    ("Patel", ["patèle", "pattel"], "Patil"),
    ("Kowalski", ["kovalski", "kowalsky"], "Kaminski"),
    ("Nowak", ["novak", "nowac"], "Novotny"),
    ("Ivanov", ["ivanof", "ivanove"], "Ivanova"),
    ("Haddad", ["hadad", "addad"], "Hamad"),
    ("Benali", ["ben ali", "bénali"], "Bensaid"),
    ("Diallo", ["dialo", "diallot"], "Diop"),
    ("Okafor", ["okafore", "ocafor"], "Okoro"),
    ("Lefèvre", ["lefebvre", "lefevre"], "Lefort"),
    ("Pérez", ["perez", "pérèze"], "Perrin"),
    ("Müller", ["muller", "mulère"], "Mullet"),
    ("Noémie", ["noemie", "noémi", "noemi"], "Naomi"),
    ("Bénédicte", ["benedicte", "bénédict", "benedict"], "Bérénice"),
    ("Aurélie", ["aurelie", "orélie", "aurély"], "Aurore"),
    ("Frédéric", ["frederic", "fredéric", "frédérick"], "Fabrice"),
    ("Sébastien", ["sebastien", "sébastian", "sebastian"], "Bastien"),
    ("Stéphane", ["stephane", "stéfane", "stefan"], "Stéphanie"),
    ("Rémi", ["remi", "rémy", "remy"], "Rémo"),
    ("Léo", ["leo", "léau"], "Léon"),
    ("Mélanie", ["melanie", "mélany", "melany"], "Mélissa"),
    ("Éric", ["eric", "érick", "erik"], "Aymeric"),
    ("Gaël", ["gael", "gaelle", "gaël"], "Gaëtan"),
    ("Raphaël", ["raphael", "rafael", "raphaël"], "Ralph"),
    ("Anaïs", ["anais", "anaïsse", "annaïs"], "Anaé"),
    ("Adèle", ["adele", "adelle"], "Adeline"),
    ("Grégoire", ["gregoire", "grégoir"], "Grégory"),
    ("Loïc", ["loic", "loïque", "loik"], "Lois"),
    ("Timothée", ["timothee", "timoté", "timothé"], "Timéo"),
    ("Maëlle", ["maelle", "maël", "mael"], "Maëva"),
    ("Valérie", ["valerie", "valéry", "valery"], "Valentine"),
    ("Sévérine", ["severine", "séverine", "sévrine"], "Sabrina"),
    ("Océane", ["oceane", "océanne", "oceanne"], "Orane"),
    ("Jérémy", ["jeremy", "jérémie", "jeremie"], "Jérôme"),
    ("Béatrice", ["beatrice", "béatrisse"], "Bérangère"),
    ("Gérard", ["gerard", "gérar"], "Gérald"),
    ("Hervé", ["herve", "hervet"], "Hermann"),
    ("Ségolène", ["segolene", "ségolen"], "Solène"),
    ("Désiré", ["desire", "désirée"], "Didier"),
    ("Bézier", ["bezier", "bézié"], "Bazin"),
    ("Gómez", ["gomez", "gomès"], "Gonzalez"),
    ("Sánchez", ["sanchez", "sanchèze"], "Santos"),
    ("Hoàng", ["hoang", "houang"], "Hoan"),
]
PRODUITS = [
    ("Budgie", ["budgi", "budgy", "beudji", "budgie"], "budget"),
    ("Echo", ["écho", "eco"], None),
    ("Scribe", ["scribe", "skribe"], None),
    ("Slack", ["slak", "slaque", "slack"], None),
    ("Trello", ["trelo", "trello"], None),
    ("Notion", ["nossion", "notion"], None),
    ("Figma", ["figmat", "figma"], None),
    ("Jira", ["jirat", "jira", "gira"], None),
    ("GitHub", ["git hub", "guithub", "github"], None),
    ("GitLab", ["git lab", "gitlabe", "gitlab"], None),
    ("Zoom", ["zoume", "zoom"], None),
    ("Teams", ["tims", "teams"], None),
    ("Outlook", ["outlouk", "outlook"], None),
    ("Excel", ["excelle", "excel"], None),
    ("Photoshop", ["fotoshop", "photoshop"], None),
    ("Canva", ["canvas", "canva"], None),
    ("Stripe", ["straïpe", "stripe"], None),
    ("Shopify", ["chopifaï", "shopify"], None),
    ("Zapier", ["zapieur", "zapier"], None),
    ("Airtable", ["air table", "airtable"], None),
    ("HubSpot", ["hub spot", "hubspot"], None),
    ("Salesforce", ["sales force", "salesforce"], None),
    ("Docker", ["dockeur", "docker"], None),
    ("Kubernetes", ["kubernétès", "kubernetes"], None),
    ("Postgres", ["postgrès", "postgres"], None),
    ("Whisper", ["wisper", "whisper"], None),
    ("Ollama", ["olama", "ollama"], None),
    ("FlowCorp", ["flow corp", "flowcorp"], None),
    ("DataPulse", ["data pulse", "datapulse"], None),
    ("NovaTech", ["nova tech", "novatech"], None),
    ("Qwen", ["couenne", "kwen", "qwen"], None),
    ("Gemma", ["gema", "gemma"], None),
]
SIGLES = [
    ("GGUF", ["g g u f", "gé gouf", "g guf", "gguf"], None),
    ("API", ["a p i", "api"], None),
    ("PDF", ["p d f", "pé dé èf", "pdf"], None),
    ("CSV", ["c s v", "cé ès vé", "csv"], None),
    ("URL", ["u r l", "u èr èl", "url"], None),
    ("SQL", ["s q l", "ès ku èl", "sequel"], None),
    ("JSON", ["jason", "j s o n", "json"], None),
    ("HTML", ["h t m l", "hache té èm èl"], None),
    ("CPU", ["c p u", "cé pé u", "cpu"], None),
    ("GPU", ["g p u", "gé pé u", "gpu"], None),
    ("RAM", ["ram", "r a m"], None),
    ("SSD", ["s s d", "ès ès dé", "ssd"], None),
    ("USB", ["u s b", "u ès bé", "usb"], None),
    ("VPN", ["v p n", "vé pé èn", "vpn"], None),
    ("CRM", ["c r m", "cé èr èm", "crm"], None),
    ("ERP", ["e r p", "eu èr pé", "erp"], None),
    ("RGPD", ["r g p d", "èr gé pé dé", "rgpd"], None),
    ("TVA", ["t v a", "té vé a", "tva"], None),
    ("SIRET", ["siret", "s i r e t"], None),
    ("URSSAF", ["ursaf", "urssaf"], None),
    ("SNCF", ["s n c f", "ès èn cé èf", "sncf"], None),
    ("OCR", ["o c r", "o cé èr", "ocr"], None),
    ("LLM", ["l l m", "èl èl èm", "llm"], None),
    ("STT", ["s t t", "ès té té", "stt"], None),
    ("TTS", ["t t s", "té té ès", "tts"], None),
    ("ONNX", ["onix", "o n n x", "onnx"], None),
    ("ROCm", ["rocm", "rock èm"], None),
    ("GGML", ["g g m l", "gé gé èm èl", "ggml"], None),
    ("CUDA", ["couda", "cuda"], None),
    ("PNG", ["p n g", "pé èn gé", "png"], None),
]
VILLES = [
    ("Bordeaux", ["bordo", "bordeau"], None),
    ("Lyon", ["lion", "lyon"], None),
    ("Genève", ["geneve", "genève"], None),
    ("Montréal", ["montreal", "montréal"], None),
    ("Marseille", ["marseye", "marseille"], None),
    ("Lille", ["lil", "lille"], None),
    ("Nantes", ["nante", "nantes"], None),
    ("Rennes", ["renne", "rennes"], None),
    ("Toulouse", ["toulouze", "toulouse"], None),
    ("Strasbourg", ["strasbour", "strasbourg"], None),
    ("Grenoble", ["grenobe", "grenoble"], None),
    ("Rouen", ["rouan", "rouen"], None),
    ("Reims", ["rince", "reims"], None),
    ("Metz", ["mess", "metz"], None),
    ("Nancy", ["nanci", "nancy"], None),
    ("Caen", ["kan", "caen"], None),
    ("Brest", ["breste", "brest"], None),
    ("Tours", ["tour", "tours"], None),
    ("Bruxelles", ["bruxel", "bruxelles"], None),
    ("Lausanne", ["lozane", "lausanne"], None),
    ("Namur", ["namure", "namur"], None),
    ("Liège", ["liege", "liège"], None),
    ("Québec", ["quebec", "kébec"], None),
    ("Orléans", ["orleans", "orléan"], None),
    ("Nîmes", ["nimes", "nîme"], None),
    ("Angers", ["anger", "angers"], None),
    ("Dijon", ["dijon", "dijeon"], None),
    ("Amiens", ["amien", "amiens"], None),
    ("Limoges", ["limoge", "limoges"], None),
    ("Poitiers", ["poitier", "poitiers"], None),
    ("Annecy", ["anneci", "annecy"], None),
    ("Zurich", ["zurick", "zurich"], None),
    ("Bayonne", ["bayone", "bayonne"], None),
    ("Perpignan", ["perpignan", "perpignant"], None),
    ("Avignon", ["avignon", "avignont"], None),
    ("Valence", ["valence", "valance"], None),
    ("Chambéry", ["chambery", "chamberi"], None),
    ("Béziers", ["beziers", "bézié"], None),
    ("Sète", ["sete", "cète"], None),
    ("Angoulême", ["angouleme", "angoulaime"], None),
    ("Fréjus", ["frejus", "fréjuce"], None),
    ("Évry", ["evry", "évri"], None),
    ("Créteil", ["creteil", "crétail"], None),
    ("Mâcon", ["macon", "mâcon"], None),
    ("Périgueux", ["perigueux", "périgueu"], None),
    ("Sévrier", ["sevrier", "sévrié"], None),
    ("Élancourt", ["elancourt", "élencourt"], None),
    ("Nouméa", ["noumea", "nouméa"], None),
    ("Neuchâtel", ["neuchatel", "neuchâtelle"], None),
]
# Les noms de famille du vocabulaire : Coelho, Meier, Nguyen, Lefevre... et
# tout ce qui suit Durand dans PERSONNES.
NOMS_FAMILLE = {"Coelho", "Meier", "Nguyen", "Thibault", "Lefèvre", "Pérez", "Müller",
                "Bézier", "Gómez", "Sánchez", "Hoàng"} | {
    t for t, _, _ in PERSONNES[[t for t, _, _ in PERSONNES].index("Durand"):
                                [t for t, _, _ in PERSONNES].index("Lefèvre")]}
CATEGORIES = {"personne": PERSONNES, "produit": PRODUITS, "sigle": SIGLES, "ville": VILLES}
TOUS = [(t, cat) for cat, lst in CATEGORIES.items() for t, _, _ in lst]

# Chrome d'interface, francais ET anglais meles : ce que l'arbre
# d'accessibilite laisse passer quand son filtre est imparfait. Un seul mot
# chacun — un terme ne porte jamais d'espace (spec.terms_line).
CHROME = ["Fichier", "Édition", "Affichage", "Enregistrer", "Envoyer", "Répondre",
          "Transférer", "Réception", "Brouillons", "Paramètres", "Rechercher",
          "Nouveau", "Supprimer", "Archiver", "Objet", "Destinataire", "Pièce",
          "Insertion", "Format", "Outils", "Aide", "Fenêtre",
          "File", "Edit", "View", "Save", "Send", "Reply", "Forward", "Inbox",
          "Drafts", "Settings", "Search", "Delete", "Archive", "Compose", "Subject",
          "Attach", "Insert", "Tools", "Help", "Window", "Home", "Menu"]


def deaccent(s):
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")


def _accentue(t):
    return deaccent(t) != t


def maj(s):
    return s[0].upper() + s[1:] if s else s


def du(o):
    """« du devis », « de la facture » : le complement d'un objet."""
    return "du " + o[3:] if o.startswith("le ") else "de " + o


def _jetons(s):
    return set(re.findall(r"[a-z0-9']+", deaccent(s.lower())))


# ── Phrases porteuses, par categorie. {T} recoit le terme ; {T1}/{T2} deux.
# Les fragments ordinaires ({J} jour, {O} objet) donnent la combinatoire.
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "demain", "ce soir",
         "la semaine prochaine", "en fin de journée"]
OBJETS = ["le devis", "la facture", "le contrat", "le dossier", "le rapport",
          "la maquette", "le planning", "le compte rendu", "la commande", "le brief"]

# AUCUN article ni « de » elide devant un terme (« l'API », « d'Avignon ») :
# valider_paires.py ne coupe pas sur l'apostrophe, et « l'api » ne serait pas
# reconnu comme le terme « API ». « le fichier PDF », « à Avignon », « avec
# Antoine » disent la meme chose sans le piege.
PORTEUSES = {
    "personne": [
        "j'ai appelé {T} ce matin pour {O}",
        "{T} m'a renvoyé {O} hier soir",
        "tu peux relancer {T} pour {O}",
        "on a rendez-vous avec {T} {J}",
        "c'est {T} qui s'occupe {DO}",
        "je dois voir {T} avant la réunion",
        "il faut prévenir {T} que la livraison est décalée",
        "{T} a validé {O}",
        "envoie {O} à {T}",
        "on attend que {T} réponde sur {O}",
        "j'ai eu {T} au téléphone",
        "{T} sera là {J}",
        "demande à {T} s'il a reçu {O}",
        "je passe voir {T} {J}",
        "{T} n'a pas encore signé {O}",
    ],
    "personne2": [
        "{T1} et {T2} viennent {J}",
        "j'ai appelé {T1} {T2} ce matin pour {O}",
        "c'est {T1} ou {T2} qui a {O}",
        "{T1} remplace {T2} sur {O}",
        "envoie {O} à {T1} {T2} avant {J}",
        "on voit {T1} {T2} {J} pour {O}",
    ],
    "produit": [
        "la nouvelle version {T} est prête",
        "on a testé {T} hier",
        "j'ai installé {T} sur le portable",
        "le bug dans {T} est corrigé",
        "on migre tout sur {T} {J}",
        "la démo {T} est prévue {J}",
        "{T} plante au démarrage",
        "il faut renouveler la licence {T}",
        "j'ai mis le lien vers {T} dans {O}",
        "tout le monde est passé sur {T}",
        "le connecteur {T} ne répond plus",
        "on a un ticket ouvert chez {T}",
    ],
    "produit2": [
        "on quitte {T1} pour {T2} le mois prochain",
        "{T1} et {T2} sont synchronisés",
        "le lien entre {T1} et {T2} est cassé",
    ],
    "sigle": [
        "j'envoie le fichier {T} ce soir",
        "le fichier {T} est en ligne",
        "il faut convertir le fichier en {T}",
        "on a un problème {T} sur le serveur",
        "envoie-moi ça en {T} par mail",
        "le fichier {T} fait deux gigas",
        "on n'a pas la doc {T}",
        "il manque le fichier {T} dans {O}",
        "vérifie le fichier {T} avant {J}",
        "le format {T} ne passe pas",
        "on exporte tout en {T}",
    ],
    "sigle2": [
        "il faut passer du format {T1} au format {T2}",
        "les fichiers {T1} et {T2} sont dans {O}",
        "on exporte en {T1} et en {T2}",
    ],
    "ville": [
        "je serai à {T} {J}",
        "le bureau à {T} a répondu",
        "on livre à {T} la semaine prochaine",
        "le train pour {T} est complet",
        "l'équipe à {T} a fini {O}",
        "on ouvre une agence à {T}",
        "il habite à {T} maintenant",
        "la réunion à {T} est décalée",
        "{T} c'est trop loin pour un aller-retour",
        "le client à {T} attend {O}",
        "on part pour {T} {J}",
    ],
    "ville2": [
        "entre {T1} et {T2} il y a deux heures de route",
        "on a des bureaux à {T1} et à {T2}",
        "le camion part vers {T1} puis {T2} {J}",
    ],
}

# Contenu numerique optionnel, en fin de phrase : (dicte, ecrit), choisi
# selon ce que la phrase dit deja — un montant apres un devis, un nombre de
# personnes apres une reunion, une date quand aucun jour n'est encore dit.
# « Le bug est corrigé avec 25 % de remise » etait du non-sens, trouve par
# lecture. Pas d'heure en lettres ni de « quatre-vingts » : « heures » et
# « vingts » disparaissent a l'ITN, et dans une famille contre-exemple
# valider_paires.py ne distingue pas cette perte d'une suppression (meme
# raison que gen_cor_itn.MONTANTS_CE).
def _suite_itn(rng, phrase):
    mots = set(phrase.lower().split())
    choix = []
    if mots & {"devis", "facture", "commande", "contrat", "licence", "ticket", "budget"}:
        m = rng.choice([120, 150, 200, 250, 300, 450, 500, 1200, 1500])
        choix.append((" et ça fait %s euros" % num2words(m, lang="fr"),
                      " et ça fait %s euros" % "{:,}".format(m).replace(",", " ")))
        p = rng.choice([10, 15, 20, 25, 30, 50])
        choix.append((" avec %s pour cent de remise" % num2words(p, lang="fr"),
                      " avec %d %% de remise" % p))
    if mots & {"réunion", "rendez-vous", "train", "viennent", "agence", "démo"}:
        n = rng.randint(3, 40)
        choix.append((" et on sera %s" % num2words(n, lang="fr"), " et on sera %d" % n))
    if not (mots & set(" ".join(JOURS).split()) | {"hier", "matin", "avant"}) and             mots & {"livraison", "réunion", "démo", "commence", "pars", "migre",
                    "ouvre", "train", "livre", "voit", "passe"}:
        j = rng.randint(2, 28)
        mois = rng.choice(["mars", "avril", "mai", "juin", "septembre", "octobre"])
        choix.append((" le %s %s" % (num2words(j, lang="fr"), mois), " le %d %s" % (j, mois)))
    return rng.choice(choix) if choix else None


# Phrases SANS aucun nom propre, pour `terme_non_dicte`.
ORDINAIRES = [
    "on a validé {O} hier",
    "il faut relancer le fournisseur avant {J}",
    "la réunion est décalée à {J}",
    "je te renvoie {O} {J}",
    "le client n'a pas encore répondu pour {O}",
    "on en reparle {J} si tu veux",
    "j'ai relu {O} c'est bon pour moi",
    "il reste {O} à boucler",
    "la livraison est prévue {J}",
    "on se voit {J} pour faire le point",
    "je n'ai pas eu le temps de finir {O}",
    "le serveur est tombé deux fois ce matin",
    "il faut penser à archiver {O}",
    "on attend la réponse de la banque",
    "le stagiaire commence {J}",
    "je pars en congé {J}",
]


def _remplir(rng, tpl, ex):
    for k, v in ex.items():
        tpl = tpl.replace("{%s}" % k, v)
    return tpl


def _porteuse(rng, cat, deux=False, accent=False):
    """Une phrase porteuse (dictee, ecrite) et les termes qu'elle a places.
    Le terme est insere en clair dans l'ecrit, deforme dans le dicte. Avec
    `accent`, le premier terme est tire parmi les termes ACCENTUES de la
    categorie (il n'y en a que chez les personnes et les villes)."""
    lst = CATEGORIES[cat]
    accentues = [x for x in lst if _accentue(x[0])]
    premier = rng.choice(accentues) if accent and accentues else rng.choice(lst)
    if deux:
        tpl = rng.choice(PORTEUSES[cat + "2"])
        second = rng.choice([x for x in lst if x[0] != premier[0]])
        (t1, d1, _), (t2, d2, _) = rng.sample([premier, second], 2)
        if "{T1} {T2}" in tpl and cat == "personne":
            # deux termes accoles = un prenom puis un nom de famille, jamais
            # « Cécile Anna » ni « Ivanov Éric »
            prenoms = [x for x in lst if x[0] not in NOMS_FAMILLE]
            noms = [x for x in lst if x[0] in NOMS_FAMILLE]
            if premier[0] in NOMS_FAMILLE:
                (t2, d2, _), (t1, d1, _) = premier, rng.choice(prenoms)
            else:
                (t1, d1, _), (t2, d2, _) = premier, rng.choice(noms)
        termes = [(t1, rng.choice(d1)), (t2, rng.choice(d2))]
    else:
        t1, d1, _ = premier
        tpl = rng.choice(PORTEUSES[cat])
        termes = [(t1, rng.choice(d1))]
    o = rng.choice(OBJETS)
    ex = {"J": rng.choice(JOURS), "O": o, "DO": du(o)}
    ex_c, ex_d = dict(ex), dict(ex)
    if deux:
        for i, (t, dform) in enumerate(termes, 1):
            ex_c["T%d" % i], ex_d["T%d" % i] = t, dform
    else:
        t, dform = termes[0]
        ex_c["T"], ex_d["T"] = t, dform
    d, c = _remplir(rng, tpl, ex_d), _remplir(rng, tpl, ex_c)
    return d, c, termes


def _decorer(rng, d, c, force=False):
    """Contenu ordinaire autour : hesitations, une ITN simple parfois. `force`
    impose au moins un changement (sinon la paire serait identique)."""
    suite = _suite_itn(rng, c) if rng.random() < 0.35 else None
    if suite:
        d, c = d + suite[0], c + suite[1]
        force = False
    if force or rng.random() < 0.30:
        d = "%s %s" % (rng.choice(HESITATIONS), d)
        force = False
    if rng.random() < 0.15:
        mots = d.split(" ")
        k = rng.randint(1, len(mots) - 1)
        d = " ".join(mots[:k] + [rng.choice(["euh", "hum"])] + mots[k:])
    return d, maj(c) + "."


def _liste(rng, dictes, d, c, exclure=(), bruit=False, taille=None):
    """La liste montree : les termes dictes + des termes de remplissage
    DISJOINTS de la phrase (aucun jeton commun, ni avec le terme ni avec ses
    deformations), + du chrome si `bruit`. Ordre melange : l'appelant reel
    trie par score, le modele ne doit rien en deduire."""
    if taille is None:
        taille = rng.choices([1, rng.randint(2, 4), rng.randint(5, 10), rng.randint(11, 20)],
                             weights=[10, 40, 35, 15])[0]
    taille = max(taille, len(dictes))
    jetons = _jetons(d) | _jetons(c)
    interdits = {deaccent(x.lower()) for x in dictes} | {deaccent(x.lower()) for x in exclure}
    liste = list(dictes)
    candidats = list(TOUS)
    rng.shuffle(candidats)
    for t, cat in candidats:
        if len(liste) >= taille:
            break
        tl = deaccent(t.lower())
        if tl in interdits or tl in jetons:
            continue
        deformations = next(dd for tt, dd, _ in CATEGORIES[cat] if tt == t)
        if any(j in jetons for dform in deformations for j in _jetons(dform) if len(j) > 1):
            continue
        liste.append(t)
        interdits.add(tl)
    if bruit:
        k = rng.randint(2, 6)
        for ch in rng.sample(CHROME, k):
            if deaccent(ch.lower()) not in jetons and ch not in liste:
                liste.append(ch)
    rng.shuffle(liste)
    return liste[:spec.MAX_TERMS]


# ═══ FAMILLES ═══════════════════════════════════════════════════════════════

def gen_terme_liste(rng):
    """Dicte deforme, present dans la liste -> orthographe de la liste."""
    cat = rng.choices(["personne", "produit", "sigle", "ville"], weights=[45, 22, 18, 15])[0]
    deux = rng.random() < 0.30
    # au moins un quart des paires dictent un terme accentue : c'est l'accent
    # que le moteur perd en premier, et que seule la liste peut rendre
    accent = cat in ("personne", "ville") and rng.random() < 0.45
    d, c, termes = _porteuse(rng, cat, deux, accent)
    # majuscule perdue seulement (« budgie » -> « Budgie ») : rien d'autre ne
    # change, il faut une hesitation ou une ITN pour que la paire enseigne
    force = deaccent(d.lower()) == deaccent(c.lower())
    d, c = _decorer(rng, d, c, force)
    dictes = [t for t, _ in termes]
    sales = [j for _, dform in termes for j in dform.lower().split(" ")]
    liste = _liste(rng, dictes, d, c, bruit=rng.random() < 0.15)
    return d, c, liste, dictes, sales


def gen_terme_non_dicte(rng):
    """CONTRE-EXEMPLE : liste fournie, aucun terme dicte -> aucun n'apparait.
    ~40 % de listes bruitees par du chrome d'interface."""
    tpl = rng.choice(ORDINAIRES)
    ex = {"J": rng.choice(JOURS), "O": rng.choice(OBJETS)}
    d = c = _remplir(rng, tpl, ex)
    d, c = _decorer(rng, d, c)
    liste = _liste(rng, [], d, c, bruit=rng.random() < 0.40)
    return d, c, liste, [], []


def gen_nom_hors_liste(rng):
    """CONTRE-EXEMPLE : un AUTRE nom dicte, absent de la liste, un voisin dans
    la liste -> recopie tel que transcrit, jamais rapproche du voisin."""
    avec_voisin = [(t, v) for t, _, v in PERSONNES + PRODUITS if v]
    t, v = rng.choice(avec_voisin)
    if v == "budget":
        tpl = rng.choice(["on a revu le budget {J}", "le budget de {O} est validé",
                          "il manque le budget pour {O}", "je te renvoie le budget {J}"])
        ex = {"J": rng.choice(JOURS), "O": rng.choice(OBJETS)}
        d = c = _remplir(rng, tpl, ex)
    else:
        tpl = rng.choice(PORTEUSES["personne"])
        o = rng.choice(OBJETS)
        ex = {"J": rng.choice(JOURS), "O": o, "DO": du(o)}
        d = _remplir(rng, tpl, dict(ex, T=v.lower()))
        c = _remplir(rng, tpl, dict(ex, T=v))
    d, c = _decorer(rng, d, c)
    # la liste porte le voisin, jamais le nom dicte ni un terme dont une
    # deformation serait dans la phrase
    liste = _liste(rng, [t], d, c, exclure=[v])
    return d, c, liste, [], []


def gen_sans_liste(rng):
    """CONTRE-EXEMPLE : pas de ligne de termes -> le nom dicte est recopie tel
    quel, capitalise comme un nom propre. C'est le comportement de scribe-v8,
    et c'est ce qui garde la ligne optionnelle."""
    cat = rng.choices(["personne", "ville"], weights=[75, 25])[0]
    t, deformations, _ = rng.choice(CATEGORIES[cat])
    forme = rng.choice(deformations + [t.lower()])
    if " " in forme:
        forme = forme.replace(" ", "")
    tpl = rng.choice(PORTEUSES[cat])
    o = rng.choice(OBJETS)
    ex = {"J": rng.choice(JOURS), "O": o, "DO": du(o)}
    d = _remplir(rng, tpl, dict(ex, T=forme.lower()))
    c = _remplir(rng, tpl, dict(ex, T=maj(forme)))
    d, c = _decorer(rng, d, c, force=True)
    return d, c, [], [], []


FAMILLES = [
    ("terme_liste", gen_terme_liste, 35),
    ("terme_non_dicte", gen_terme_non_dicte, 25),   # contre-exemple
    ("nom_hors_liste", gen_nom_hors_liste, 20),     # contre-exemple
    ("sans_liste", gen_sans_liste, 20),             # contre-exemple
]
CONTRE = {"terme_non_dicte", "nom_hors_liste", "sans_liste"}


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SP, "pairs_termes.jsonl")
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
            d, c, liste, dictes, sales = fns[fam](rng)
        except Exception:
            continue
        ligne = spec.terms_line(liste)
        control = CONTROL + ("\n" + ligne if ligne else "")
        cle = (d, control)
        if cle in seen:
            continue
        seen.add(cle)
        stats[fam] += 1
        rows.append({"id": "ter-fr-%05d" % len(rows), "file": "ter-%s" % fam,
                     "source": "termes", "lang": "fr", "held_out": False,
                     "styling": "semi-formal", "structure": "prose",
                     "context": "general", "control": control,
                     "terms": liste, "terms_dictes": dictes, "terms_sales": sales,
                     "dirty": d, "clean": c})

    # 8 % tenus a l'ecart PAR FAMILLE, comme partout.
    par_fam = collections.defaultdict(list)
    for r in rows:
        par_fam[r["file"]].append(r)
    for fam, group in par_fam.items():
        for r in rng.sample(group, max(1, int(len(group) * 0.08))):
            r["held_out"] = True

    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n = max(1, len(rows))
    print("paires de termes : %d  (%d tentatives, %d doublons ecartes)"
          % (len(rows), tries, tries - len(rows)))
    print("%-18s %6s %6s" % ("famille", "n", "%"))
    for fam, _, _ in FAMILLES:
        marque = "   <- contre-exemple" if fam in CONTRE else ""
        print("%-18s %6d %5.1f%%%s" % (fam, stats[fam], 100.0 * stats[fam] / n, marque))
    bruitees = sum(1 for r in rows if r["file"] == "ter-terme_non_dicte"
                   and any(t in CHROME for t in r["terms"]))
    print("\nlistes bruitees dans terme_non_dicte : %d (%.0f %%)"
          % (bruitees, 100.0 * bruitees / max(1, stats["terme_non_dicte"])))
    accentuees = sum(1 for r in rows if r["file"] == "ter-terme_liste"
                     and any(_accentue(t) for t in r["terms_dictes"]))
    print("terme accentue dicte dans terme_liste : %d (%.0f %%)"
          % (accentuees, 100.0 * accentuees / max(1, stats["terme_liste"])))
    tailles = sorted(len(r["terms"]) for r in rows if r["terms"])
    print("taille des listes : mediane %d, max %d" % (tailles[len(tailles) // 2], tailles[-1]))
    print("tenues a l'ecart : %d" % sum(1 for r in rows if r["held_out"]))
    for fam, _, _ in FAMILLES:
        if stats[fam] < PLANCHER:
            print("ATTENTION : %s sous le plancher de %d" % (fam, PLANCHER))
    print("-> %s" % out)


if __name__ == "__main__":
    main()
