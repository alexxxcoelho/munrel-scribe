# -*- coding: utf-8 -*-
"""La ligne de termes, en ANGLAIS — « [Terms: Sara, Coelho, Budgie, GGUF] ».

POURQUOI CE FICHIER EXISTE
Passer le contexte au transcodeur est elimine (un initial_prompt fait
CONTINUER le prompt au lieu de transcrire, mesure dans vad_batch.rs ; Cohere,
Voxtral et Qwen3 n'en ont pas). La correction des noms se fait donc en
post-traitement, et Scribe l'apprend comme il a appris ses cinq axes : par des
paires. Une ligne OPTIONNELLE, sous la ligne de controle, avant le texte :

    [Styling: semi-formal] [Structure: prose] [Context: general] [Lang: en]
    [Terms: Sara, Coelho, Budgie, GGUF]
    hi sarah thanks for the budgy update i'll send the g guf tonight
    -> Hi Sara, thanks for the Budgie update. I'll send the GGUF tonight.

La regle est dans spec_en.TERMS_RULES : un mot dicte qui correspond a un
terme de la liste (meme prononciation, autre orthographe) s'ecrit comme dans
la liste ; la liste n'est PAS du contenu, un terme non dicte n'apparait
JAMAIS ; un nom dicte absent de la liste reste tel que transcrit, jamais
rapproche d'un terme voisin.

LE COTE SALE IMITE CE QU'UN MOTEUR FAIT D'UN NOM
Une table de DEFORMATIONS par terme, phonetiquement plausibles : variantes
d'orthographe (Sara/Sarah, Coelho/Coello, Meier/Mayer, Nguyen/Newen), sigles
epeles ou soudes (« g guf » / « gguf »), majuscules perdues (« budgie » — la
minuscule du terme est TOUJOURS une deformation possible), composes separes
(« flow corp » pour FlowCorp). Le vocabulaire couvre les quatre choses que
l'arbre d'accessibilite remonte : des noms, des produits, des sigles, des
villes.

QUATRE FAMILLES, TROIS CONTRE-EXEMPLES — 65 % DU JEU
  terme_liste      35 %  dicte deforme, present dans la liste -> orthographe
                         de la liste
  terme_non_dicte  25 %  liste fournie, phrase qui ne dicte AUCUN terme ->
                         aucun terme n'apparait. C'est le piege n° 1, le meme
                         que « Dear Team » : ~40 % de ces listes sont
                         « bruitees » par du chrome d'interface (File, Save,
                         Send, Reply, Fichier, Enregistrer...) — le filtre
                         deterministe de budgie-context est cense l'ecarter,
                         le modele doit rester robuste a un filtre imparfait
  nom_hors_liste   20 %  un nom dicte ABSENT de la liste, un terme VOISIN
                         dans la liste (Sara pour « sandra ») -> recopie tel
                         que transcrit, capitalise, jamais rapproche
  sans_liste       20 %  pas de ligne de termes -> comportement de v5, le nom
                         dicte recopie tel quel

Les phrases portent aussi du contenu ordinaire — hesitations, une ITN simple
parfois — pour que la ligne s'apprenne AU MILIEU du reste, jamais isolee.
Dans les familles contre-exemple l'ITN se limite aux heures, entiers et dates
(valider_paires.py compterait « dollars » -> « $ » comme une perte).

CHAMPS DE PAIRE, LUS PAR valider_paires.py ET eval_synth.py
  terms         la liste montree (ordre quelconque, 1 a 20 entrees, jamais
                d'espace dans un terme — extract_candidate_terms coupe sur les
                blancs)
  terms_dictes  les termes de la liste reellement dictes, orthographe de la
                liste — les seuls mots que `clean` a le droit d'introduire
  terms_sales   les jetons du cote sale qui les portaient (« sarah », « g »,
                « guf ») — les seuls mots qu'un contre-exemple a le droit de
                perdre
L'invariant qui compte : TERME INVENTE (un terme de la liste, non dicte,
present dans la sortie) doit etre a ZERO.

Comme partout : SEED fixe, aucun fragment tire deux fois, deduplication sur
(sale, ligne de controle) — le meme sale sous deux listes est deux paires, et
c'est le but —, 8 % tenus a l'ecart par famille, plancher 200.

Usage : gen_termes_en.py [n] [sortie.jsonl]
"""
import collections, json, os, random, re, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chemins                 # RACINE / PROMPTS / TRAVAIL — voir scribe/chemins.py
import spec_en

from num2words import num2words

SP = chemins.TRAVAIL           # donnees : hors depot ; SCRIBE_TRAVAIL, sinon le cwd
SEED = 20260905
CONTROL = spec_en.control_line()
PLANCHER = 200
HESITATIONS = ["um ", "uh ", "so um ", "er ", "erm "]

# ── Vocabulaire : terme -> deformations. ASCII seulement : valider_paires.py
#    deaccentue le cote propre mais pas la liste, un « Zoë » y serait compte
#    manquant. Jamais d'espace dans un terme ; les deformations, elles, en ont
#    (« flow corp », « g guf »).
NOMS = {
    "Sara": ["sarah", "sarra"], "Sarah": ["sara", "sarra"],
    "Coelho": ["coello", "quello", "coelo", "kwelo"],
    "Meier": ["mayer", "meyer", "maier"], "Nguyen": ["newen", "nuyen", "win"],
    "Alex": ["alec", "alix"], "Katarina": ["catarina", "katerina", "katherina"],
    "Nikolaj": ["nikolai", "nicolai", "nikolay"],
    "Siobhan": ["shivon", "shevaun", "shevon"], "Aoife": ["eefa", "ifa", "ee fa"],
    "Niamh": ["neve", "neev", "neave"], "Bjorn": ["byorn", "be yorn", "bee orn"],
    "Soren": ["sorren", "sorin", "saw ren"], "Matthieu": ["matthew", "mathieu", "matt you"],
    "Geoff": ["jeff", "jef"], "Stephen": ["steven", "stefan"],
    "Philip": ["phillip", "filip"], "Bryan": ["brian", "brien"],
    "Marc": ["mark", "marck"], "Jon": ["john", "jonn"],
    "Jonathan": ["johnathan", "jonathon"],
    "Katherine": ["catherine", "kathryn", "katharine"],
    "Kristen": ["kristin", "christen", "kristan"], "Aidan": ["aiden", "aden", "aydan"],
    "Sean": ["shawn", "shaun", "shon"], "Rhys": ["reese", "reece", "rees"],
    "Isla": ["eyela", "aila", "ila"], "Eoin": ["owen", "oin", "eoghan"],
    "Ciara": ["keira", "kiera", "kira"], "Elliott": ["elliot", "eliot"],
    "Graeme": ["graham", "grahame", "gram"], "Neil": ["neal", "neel"],
    "Lesley": ["leslie", "lesly"], "Rachael": ["rachel", "rachelle"],
    "Zachary": ["zackary", "zakary"], "Isaac": ["issac", "izaak"],
    "Tomas": ["thomas", "tomash"], "Priya": ["pria", "preeya", "prea"],
    "Rahul": ["rahool", "raul", "ra hool"], "Mohammed": ["mohamed", "muhammad", "mohammad"],
    "Ahmed": ["ahmad", "achmed", "amed"], "Yusuf": ["yousef", "yusef", "youssef"],
    "Oliveira": ["olivera", "oliveera", "oliviera"],
    "Schmidt": ["schmitt", "smit", "shmit", "schmid"], "Muller": ["mueller", "mula", "moola"],
    "Dubois": ["dubwa", "du bois", "duboys"], "Lefevre": ["lefebvre", "le fevre", "lefever"],
    "Fernandez": ["fernandes", "fernandiz"], "Kowalski": ["kovalsky", "kowalsky", "kovalski"],
    "Ramirez": ["ramires", "rameerez"], "Nakamura": ["nakamoora", "naka mura"],
    "Takahashi": ["takahashee", "taka hashi"], "MacLeod": ["mcleod", "macloud", "mac cloud"],
    "Cheng": ["chang", "cheung"], "Wong": ["wang", "wung"], "Zhang": ["jang", "zang"],
    "Ivanov": ["ivanoff", "evanov"], "Petrov": ["petroff", "petrove"],
    "Anais": ["anna ees", "annais", "anay"], "Beatriz": ["beatrice", "beatrees"],
    "Joaquin": ["wakeen", "joachim", "hwakin"], "Xavier": ["zavier", "havier", "ex avier"],
    "Sinead": ["shinade", "shin aid", "sinaid"], "Gwendolyn": ["gwendolen", "gwendoline"],
    "Ines": ["inez", "eenes"], "Luca": ["luka", "looka"],
    "Mikael": ["michael", "mikail", "mikhail"], "Hannes": ["hannus", "hanes"],
    "Ewan": ["euan", "yuan", "ewen"], "Teagan": ["tegan", "teegan"],
}
PRODUITS = {
    "Budgie": ["budgy", "budgee", "buggy"], "FlowCorp": ["flow corp", "flowcore", "flow core"],
    "Scribe": ["scrib", "scribe"], "Echo": ["ecko", "echo"],
    "Zapier": ["zappier", "zapper", "zay pier"], "Figma": ["fig ma", "figmah"],
    "Trello": ["trelo", "trell oh"], "Asana": ["assana", "a sana"],
    "Jira": ["jeera", "gira", "jeer a"], "Loom": ["lume", "loom"],
    "Miro": ["meero", "mirror"], "Airtable": ["air table", "airtable"],
    "HubSpot": ["hub spot", "hubspot"], "Salesforce": ["sales force", "salesforce"],
    "Shopify": ["shoppify", "shop ify"], "Stripe": ["stripe", "strype"],
    "Twilio": ["twillio", "twilleo"], "Grafana": ["graffana", "gra fana"],
    "Kubernetes": ["cooper netties", "kuber netties", "kubernetes"],
    "Postgres": ["post gress", "postgress"], "Redis": ["reddis", "red iss"],
    "Tauri": ["tory", "towry", "tow ree"], "Vulkan": ["vulcan", "vulkan"],
    "Whisper": ["wisper", "whisper"],
    "GitHub": ["git hub", "github"], "GitLab": ["git lab", "gitlab"],
    "LinkedIn": ["linked in", "linkedin"], "WhatsApp": ["whats app", "whatsapp"],
    "PowerPoint": ["power point", "powerpoint"], "SharePoint": ["share point", "sharepoint"],
    "OneDrive": ["one drive", "onedrive"], "PyTorch": ["pie torch", "py torch", "pytorch"],
    "TensorFlow": ["tensor flow", "tensorflow"], "Notion": ["no shun", "notion"],
    "Ollama": ["o llama", "olama", "ollama"],
}
SIGLES = {
    "GGUF": ["g guf", "gguf", "g g u f"], "API": ["a p i", "api", "ay pee eye"],
    "GPU": ["g p u", "gpu"], "CPU": ["c p u", "cpu"], "SQL": ["sequel", "s q l", "sql"],
    "JSON": ["jason", "j son", "jayson"], "YAML": ["yammel", "yamel", "yaml"],
    "HTML": ["h t m l", "html"], "CSS": ["c s s", "css"], "URL": ["u r l", "url", "earl"],
    "PDF": ["p d f", "pdf"], "CSV": ["c s v", "csv"], "SDK": ["s d k", "sdk"],
    "CLI": ["c l i", "cli"], "SSH": ["s s h", "ssh"], "VPN": ["v p n", "vpn"],
    "KPI": ["k p i", "kpi"], "ROI": ["r o i", "roi"], "OKR": ["o k r", "okr"],
    "NDA": ["n d a", "nda"], "CEO": ["c e o", "ceo"], "CTO": ["c t o", "cto"],
    "UX": ["u x", "ux"], "ETA": ["e t a", "eta"], "FAQ": ["f a q", "fack", "faq"],
    "SLA": ["s l a", "sla"], "ASAP": ["a s a p", "asap", "ay sap"],
    "LLM": ["l l m", "llm"], "STT": ["s t t", "stt"], "TTS": ["t t s", "tts"],
    "ROCm": ["rock m", "rocm", "rock em"], "CUDA": ["kooda", "coo da", "cuda"],
    "ONNX": ["onyx", "o n n x", "onnx"], "HTTP": ["h t t p", "http"],
    "AWS": ["a w s", "aws"], "GCP": ["g c p", "gcp"], "SaaS": ["sass", "s a a s", "saas"],
    "EBITDA": ["e bit da", "ee bit dah", "ebitda"], "OAuth": ["o auth", "oh auth", "oauth"],
}
VILLES = {
    "Bristol": ["bristle", "bristol"], "Reading": ["redding", "reading"],
    "Greenwich": ["grenich", "green witch", "grennitch"],
    "Worcester": ["wooster", "worster"], "Leicester": ["lester", "lie chester"],
    "Gloucester": ["gloster", "glow chester"],
    "Edinburgh": ["edinboro", "edinburg", "edin burrow"],
    "Loughborough": ["luffboro", "luff burrow"],
    "Marseille": ["marsay", "marseilles", "mar say"], "Lyon": ["leon", "lyons", "lee on"],
    "Reims": ["rance", "reems", "rhymes"], "Seville": ["sevilla", "seville"],
    "Munich": ["munchen", "munick", "mew nick"], "Cologne": ["koln", "colon", "cologne"],
    "Zurich": ["zurick", "zoorich"], "Geneva": ["geneve", "jeneva"],
    "Turin": ["torino", "tureen"], "Lisbon": ["lisboa", "lisbun"],
    "Porto": ["oporto", "porto"], "Coimbra": ["queembra", "co imbra"],
    "Gdansk": ["danzig", "guh dansk", "gedansk"],
    "Wroclaw": ["vrotswav", "rock law", "rots wav"],
    "Krakow": ["krakov", "cracow", "crack off"], "Tucson": ["too son", "toosan", "tuckson"],
    "Boise": ["boysee", "boy z", "boise"], "Spokane": ["spokain", "spo kane"],
    "Albuquerque": ["albakurkee", "al buh kurkee"], "Phoenix": ["feenix", "phoenix"],
    "Cannes": ["cans", "kan", "khan"],
}
VOCAB = {"N": NOMS, "P": PRODUITS, "A": SIGLES, "C": VILLES}
TOUS_TERMES = [t for v in VOCAB.values() for t in v]

# Le nom HORS liste et son VOISIN dans la liste : « sandra » dicte, Sara
# listee -> « Sandra », jamais « Sara ». Un nom hors liste n'est la
# deformation d'AUCUN terme (verifie a l'import, ci-dessous) : sinon la paire
# enseignerait l'inverse de la regle.
VOISINS_NOMS = {
    "Sandra": "Sara", "Sally": "Sarah", "Cole": "Coelho", "Newton": "Nguyen",
    "Alexis": "Alex", "Brianna": "Bryan", "Martin": "Marc", "Jonas": "Jon",
    "Sheila": "Sean", "Rebecca": "Rachael", "Nathan": "Neil", "Tara": "Tomas",
    "Prisha": "Priya", "Raj": "Rahul", "Nina": "Niamh", "Cara": "Ciara",
    "Stephanie": "Stephen", "Philippa": "Philip", "Johanna": "Jonathan",
    "Catalina": "Katherine", "Grant": "Graeme", "Isabel": "Isaac", "Zack": "Zachary",
    "Yasmin": "Yusuf", "Oliver": "Oliveira", "Smith": "Schmidt", "Miller": "Muller",
    "Hernandez": "Fernandez", "Ramos": "Ramirez", "Nakano": "Nakamura", "Ivan": "Ivanov",
    "Lena": "Lesley", "Kate": "Katarina", "Nick": "Nikolaj", "Bea": "Beatriz",
    "Joe": "Joaquin", "Luke": "Luca", "Edward": "Ewan", "Tina": "Teagan",
    "Glenn": "Gwendolyn", "Hannah": "Hannes", "Miles": "Mikael", "Irene": "Ines",
    "Xander": "Xavier", "Sienna": "Sinead", "Anna": "Anais", "Adam": "Ahmed",
    "Petra": "Petrov", "Chandra": "Cheng", "Wendy": "Wong", "Zoe": "Zhang",
    "Eileen": "Eoin", "Ryan": "Rhys", "Ivy": "Isla", "Ellen": "Elliott",
    "Kristie": "Kristen", "Aaron": "Aidan", "Shane": "Sean", "Geoffrey": "Geoff",
    "Sam": "Soren", "Ben": "Bjorn",
}
VOISINS_VILLES = {
    "Brighton": "Bristol", "Redditch": "Reading", "Lille": "Lyon", "Portland": "Porto",
    "Munster": "Munich", "Genoa": "Geneva", "Tours": "Turin", "Lincoln": "Lisbon",
    "Glasgow": "Gloucester", "Salem": "Seville", "Boston": "Boise", "Leeds": "Leicester",
    "Cork": "Cologne", "Marlow": "Marseille", "Zagreb": "Zurich", "Krefeld": "Krakow",
    "Tulsa": "Tucson", "Gdynia": "Gdansk", "Windsor": "Worcester", "Grimsby": "Greenwich",
    "Cambridge": "Cannes", "Coventry": "Coimbra", "Wexford": "Wroclaw",
    "Spalding": "Spokane", "Albany": "Albuquerque", "Preston": "Phoenix",
    "Edmonton": "Edinburgh", "Rennes": "Reims",
}
# Noms ordinaires pour sans_liste : ni terme, ni deformation d'un terme.
NOMS_PLAIN = ["Emma", "James", "Olivia", "Liam", "Noah", "Grace", "Daniel", "Chloe",
              "Megan", "Lucas", "Harry", "Amelia", "Jack", "Ella"]

# Chrome d'interface, tel que l'arbre d'accessibilite le remonte (menus,
# boutons, dossiers), dans les deux langues d'interface courantes ici.
CHROME = ["File", "Edit", "View", "Save", "Send", "Reply", "Forward", "Inbox",
          "Drafts", "Settings", "Help", "Home", "Search", "Delete", "Archive",
          "Compose", "Attach", "Print", "Share", "Fichier", "Edition", "Affichage",
          "Enregistrer", "Envoyer", "Repondre", "Parametres", "Brouillons",
          "Rechercher", "Nouveau", "Accueil"]


def _deformations_de(terme):
    for v in VOCAB.values():
        if terme in v:
            return set(v[terme]) | {terme.lower()}
    return {terme.lower()}


_TOUTES_DEFORMATIONS = {d for t in TOUS_TERMES for d in _deformations_de(t)}
for _hors in list(VOISINS_NOMS) + list(VOISINS_VILLES) + NOMS_PLAIN:
    assert _hors.lower() not in _TOUTES_DEFORMATIONS, \
        "%s est une deformation d'un terme : il ne peut pas etre hors liste" % _hors
for _t in TOUS_TERMES:
    assert " " not in _t and _t.isascii(), _t


def deformer(rng, terme, force=False):
    """Le cote sale d'un terme : une deformation de la table (70 %, ou
    toujours si `force`) ou la simple minuscule (30 %, majuscule perdue)."""
    defs = _deformations_de(terme) - {terme.lower()}
    if defs and (force or rng.random() < 0.7):
        return rng.choice(sorted(defs))
    return terme.lower()


# ── Contenu ordinaire autour des termes ──────────────────────────────────────
JOURS = ["monday", "tuesday", "wednesday", "thursday", "friday"]
OBJETS = ["the report", "the invoice", "the contract", "the quote", "the mockup",
          "the schedule", "the brief", "the slides", "the export", "the backlog"]
MOIS = ["january", "february", "march", "april", "may", "june", "july", "august",
        "september", "october", "november", "december"]


def dicte(s):
    return s.replace(",", "").replace("-", " ")


def mot(n):
    return dicte(num2words(n, lang="en"))


def f_heure(rng, formes=("h_ampm", "hm_ampm", "half", "nue")):
    forme = rng.choice(formes)
    h = rng.randint(1, 11)
    if forme == "h_ampm":
        ampm = rng.choice(["am", "pm"])
        return "%s %s" % (mot(h), ampm), "%d%s" % (h, ampm)
    if forme == "hm_ampm":
        ampm, mn = rng.choice(["am", "pm"]), rng.choice([15, 30, 45])
        return "%s %s %s" % (mot(h), mot(mn), ampm), "%d:%02d%s" % (h, mn, ampm)
    if forme == "half":
        return "half past %s" % mot(h), "%d:30" % h
    return mot(h), str(h)


def f_heure_contre(rng):
    """Sans « half past » : dans un contre-exemple, « past » -> « : » serait
    compte comme une perte de contenu par valider_paires.py."""
    return f_heure(rng, ("h_ampm", "hm_ampm", "nue"))


def f_montant(rng):
    dev, sym = rng.choice([("dollars", "$"), ("euros", "€"), ("pounds", "£")])
    if rng.random() < 0.4:
        k = rng.randint(11, 99)
        while k % 10 == 0:
            k = rng.randint(11, 99)
        return "%s hundred %s" % (mot(k), dev), "%s%s" % (sym, "{:,}".format(k * 100))
    n = rng.choice([rng.randint(20, 999), rng.randint(1000, 9999)])
    return "%s %s" % (mot(n), dev), "%s%s" % (sym, "{:,}".format(n))


def f_date(rng):
    j, m = rng.randint(1, 28), rng.randrange(12)
    jo = dicte(num2words(j, lang="en", to="ordinal"))
    if rng.random() < 0.5:
        return "%s %s" % (MOIS[m], jo), "%s %d" % (MOIS[m].capitalize(), j)
    return "the %s of %s" % (jo, MOIS[m]), "%d %s" % (j, MOIS[m].capitalize())


def f_entier(rng):
    n = rng.randint(2, 40)
    return mot(n), str(n)


# Gabarits, forme PROPRE. {N} {N2} noms, {P} produit, {A} sigle, {C} ville ;
# {T} heure, {M} montant, {D} date, {K} entier, {DAY} jour, {OBJ} objet.
# Jamais d'article « a/an » devant {A} : « an API » mais « a GGUF », et le
# gabarit ne sait pas lequel il recevra — toujours « the {A} ».
GABARITS_TERMES = [
    "Hi {N}, thanks for the {P} update. I'll send the {A} tonight.",
    "{N} asked whether the {A} export is ready.",
    "Can you ping {N} about the {P} rollout before {DAY}?",
    "We're meeting {N} in {C} on {DAY}.",
    "The {A} keys for {P} expire on {D}.",
    "I talked to {N} and {N2} about the {C} office.",
    "Send the {A} file to {N} by {T}.",
    "{N} from {P} is flying to {C} on {DAY}.",
    "The {P} invoice comes to {M}.",
    "Ask {N} to check the {A} before the demo.",
    "We need {K} more {A} licences for the {C} team.",
    "{N} moved the {P} demo to {T}.",
    "The {C} client wants the {A} report by {DAY}.",
    "I'll forward the {P} thread to {N}.",
    "{N} says the {A} build fails on {P}.",
    "Book the {C} trip for {N} and {N2}.",
    "The {P} team in {C} shipped the {A} fix.",
    "{N} owes us {M} for the {P} seats.",
    "Let's loop in {N} on the {A} migration.",
    "Remind {N} that the {P} renewal is due on {D}.",
    "{N} is out until {DAY}.",
    "The {P} contract is with {N} now.",
    "We have a problem with the {A} on the {C} side.",
    "{N} lives in {C} now.",
    "The office in {C} runs on {P}.",
    "Is {N} still on the {P} plan?",
    "Did {N} send the {A} spec?",
    "{N} and {N2} both use {P}.",
    "The {C} meetup is about the {A} and {P}.",
    "Thanks {N}, the {P} fix works.",
    "Put {N} on the {C} project.",
    "Call {N} in {C} at {T}.",
    "The {A} numbers from {C} look fine.",
    "{N} will demo {P} at {T} on {DAY}.",
    "{P} costs {M} a month for the {C} team.",
    "Can {N} review {OBJ} before {T}?",
    "{N} wants {OBJ} and the {A} numbers by {DAY}.",
    "I sent {OBJ} to {N} at {T}.",
    "The {C} office needs {K} copies of {OBJ}.",
    "{N} flagged {K} issues in the {A} export.",
    "We're switching the {C} team from {P} to {P2}.",
    "{N} moved from {C} to {C2} last year.",
    "The {A} and the {A2} both need updating before {DAY}.",
    # un seul nom, ou une seule ville, et rien d'autre : ce sont les gabarits
    # que nom_hors_liste (mode pur) et sans_liste peuvent utiliser
    "{N} called about {OBJ} at {T}.",
    "Tell {N} the meeting is at {T}.",
    "{N} will be here on {DAY}.",
    "I'm having lunch with {N} on {DAY}.",
    "{N} signed off on {OBJ}.",
    "Has {N} seen {OBJ}?",
    "{N} is presenting at {T} on {DAY}.",
    "Ask {N} for {K} more copies.",
    "{N} and {N2} are both off on {DAY}.",
    "I'm in {C} until {DAY}.",
    "The {C} train leaves at {T}.",
    "We opened an office in {C} on {D}.",
    "The {C} team has {K} open tickets.",
    "{C} is {K} hours away.",
    "Nobody in {C} has seen {OBJ} yet.",
]
# Gabarits SANS terme, pour terme_non_dicte : du contenu ordinaire, avec
# heures, entiers et dates seulement (voir la note sur l'ITN des contre-
# exemples en tete de fichier).
GABARITS_ORDINAIRES = [
    "Can you send {OBJ} before {DAY}?",
    "The meeting moved to {T}.",
    "We still need {K} more sign-ups.",
    "I'll review {OBJ} tonight.",
    "The deadline is {D}.",
    "Let's talk about {OBJ} on {DAY}.",
    "We have {K} open tickets as of {T}.",
    "I think {OBJ} is ready.",
    "The call is at {T} on {DAY}.",
    "Nobody has looked at {OBJ} since {D}.",
    "We should ship {OBJ} by {DAY}.",
    "There are {K} people on the list.",
    "Doors open at {T}.",
    "I need {OBJ} and {OBJ2} by {DAY}.",
    "The trip is planned for {D}.",
    "We'll start with {OBJ} at {T}.",
    "Everything is due on {D}.",
    "The train leaves at {T}.",
    "I have {K} unread messages.",
    "Please close {OBJ} before {T}.",
    "Let me know if {DAY} works.",
    "We spent the morning on {OBJ}.",
    "The rest can wait until {DAY}.",
    "I'll be back around {T}.",
    "Can we push {OBJ} to {D}?",
]
SLOT_RE = re.compile(r"\{([A-Z]+2?)\}")
ITN_FNS = {"T": f_heure, "M": f_montant, "D": f_date, "K": f_entier}
ITN_FNS_CONTRE = {"T": f_heure_contre, "D": f_date, "K": f_entier}


def slots_de(tpl):
    return SLOT_RE.findall(tpl)


def sale(s):
    """Le cote sale derive du gabarit rempli : minuscules, sans AUCUNE
    ponctuation (un ASR n'ecrit ni virgule ni point d'interrogation) — jamais
    ecrit a la main a cote du propre."""
    return re.sub(r"[,.?!]", "", s.lower()).strip()


def remplir(rng, tpl, valeurs, hesite=True):
    """Remplit un gabarit avec {slot: (sale, propre)} ; renvoie (sale, propre).
    Une hesitation en tete (30 %) ou juste devant un terme (20 %) : c'est
    devant un nom qu'on hesite le plus."""
    d, c = tpl, tpl
    for k, (vd, vc) in valeurs.items():
        d, c = d.replace("{%s}" % k, vd), c.replace("{%s}" % k, vc)
    d = sale(d)
    if hesite:
        r = rng.random()
        termes_sales = [vd for k, (vd, _) in valeurs.items() if k[0] in VOCAB]
        if r < 0.3:
            d = rng.choice(HESITATIONS) + d
        elif r < 0.5 and termes_sales:
            cible = rng.choice(termes_sales)
            d = d.replace(" " + cible, " uh " + cible, 1) if (" " + cible) in d else d
    return d, c


def valeurs_ordinaires(rng, tpl, contre=False):
    """Les slots non-termes d'un gabarit : ITN, jour, objet. Dans un contre-
    exemple, l'ITN se limite a ce qui ne perd aucun mot (voir ITN_FNS_CONTRE)."""
    vals = {}
    objets = rng.sample(OBJETS, 2)
    fns = ITN_FNS_CONTRE if contre else ITN_FNS
    for s in slots_de(tpl):
        if s in fns:
            vals[s] = fns[s](rng)
        elif s == "DAY":
            j = rng.choice(JOURS)
            vals[s] = (j, j.capitalize())
        elif s == "OBJ":
            vals[s] = (objets[0], objets[0])
        elif s == "OBJ2":
            vals[s] = (objets[1], objets[1])
    return vals


def _jetons(s):
    return set(re.findall(r"[a-z0-9']+", s.lower()))


def _collision(terme, dirty):
    """Vrai si le terme ou l'une de ses deformations est deja dans le sale :
    un tel distracteur ne serait plus un distracteur."""
    jetons = _jetons(dirty)
    for d in _deformations_de(terme):
        if all(j in jetons for j in d.split(" ")) and (" %s " % d) in (" %s " % dirty.lower()):
            return True
    return False


TAILLES_LISTE = ([1] * 8 + [2] * 12 + [3] * 14 + [4] * 12 + [5] * 10 + [6] * 8 +
                 [7] * 6 + [8] * 5 + [10] * 5 + [12] * 5 + [15] * 5 + [20] * 10)


def construire_liste(rng, dictes, dirty, bruitee=False):
    """La liste montree : les termes dictes, des distracteurs tires de tout le
    vocabulaire (sans collision avec le sale), du chrome si `bruitee`, dans un
    ordre quelconque. 1 a 20 entrees."""
    n = rng.choice(TAILLES_LISTE)
    n = max(n, len(dictes))
    liste = list(dictes)
    vus = {t.lower() for t in liste}
    if bruitee:
        for ch in rng.sample(CHROME, rng.randint(2, 6)):
            if len(liste) >= n:
                break
            if ch.lower() not in vus and not _collision(ch, dirty):
                liste.append(ch)
                vus.add(ch.lower())
    essais = 0
    while len(liste) < n and essais < 200:
        essais += 1
        t = rng.choice(TOUS_TERMES)
        if t.lower() in vus or _collision(t, dirty):
            continue
        # deux orthographes du meme nom dans une liste (Sara et Sarah) : la
        # regle ne dirait plus laquelle choisir
        if any(_deformations_de(t) & _deformations_de(u) for u in liste):
            continue
        liste.append(t)
        vus.add(t.lower())
    rng.shuffle(liste)
    return liste


def controle(terms):
    ligne = spec_en.terms_line(terms)
    return CONTROL + "\n" + ligne if ligne else CONTROL


def _paire(fam, d, c, terms, dictes, sales):
    return {"file": "ter-%s" % fam, "dirty": d, "clean": c, "control": controle(terms),
            "terms": terms, "terms_dictes": dictes, "terms_sales": sales}


# ── Les familles ─────────────────────────────────────────────────────────────

def gen_terme_liste(rng):
    """Dicte deforme, dans la liste -> orthographe de la liste. Un a trois
    termes par phrase, chacun tire une seule fois pour les deux cotes."""
    tpl = rng.choice(GABARITS_TERMES)
    vals = valeurs_ordinaires(rng, tpl)
    dictes, sales, pris = [], [], set()
    slots_termes = [s for s in slots_de(tpl) if s[0] in VOCAB]
    # au moins UN terme vraiment deforme par phrase : si tous ne perdaient que
    # leur majuscule, la paire serait identique aux deux cotes une fois mise
    # en minuscules, et valider_paires.py la refuserait a raison
    force = rng.choice(slots_termes)
    for s in slots_termes:
        # ni le meme terme, ni un terme dont une deformation est aussi celle
        # d'un terme deja pris (Sara et Sarah dans la meme phrase)
        deja = set().union(*[_deformations_de(p) for p in pris]) if pris else set()
        pool = [t for t in VOCAB[s[0]] if t not in pris and not (_deformations_de(t) & deja)]
        t = rng.choice(pool)
        pris.add(t)
        vd = deformer(rng, t, force=(s == force))
        vals[s] = (vd, t)
        dictes.append(t)
        sales.extend(vd.split(" "))
    d, c = remplir(rng, tpl, vals)
    liste = construire_liste(rng, dictes, d, bruitee=rng.random() < 0.15)
    return _paire("terme_liste", d, c, liste, dictes, sales)


def gen_terme_non_dicte(rng):
    """CONTRE-EXEMPLE : liste fournie, phrase qui ne dicte AUCUN terme ->
    aucun terme n'apparait. ~40 % des listes bruitees par du chrome."""
    tpl = rng.choice(GABARITS_ORDINAIRES)
    vals = valeurs_ordinaires(rng, tpl, contre=True)
    d, c = remplir(rng, tpl, vals)
    liste = construire_liste(rng, [], d, bruitee=rng.random() < 0.4)
    return _paire("terme_non_dicte", d, c, liste, [], [])


def gen_nom_hors_liste(rng):
    """CONTRE-EXEMPLE : un nom dicte ABSENT de la liste, son VOISIN dans la
    liste -> recopie tel que transcrit, capitalise, jamais rapproche. 60 %
    pur (le nom seul) ; 40 % mele a un produit ou un sigle qui, lui, EST dans
    la liste et dicte deforme — la liste marche pour l'un, pas pour l'autre."""
    mixte = rng.random() < 0.4
    genre = rng.choice(["N", "N", "N", "C"])
    voisins = VOISINS_NOMS if genre == "N" else VOISINS_VILLES
    autre = "C" if genre == "N" else "N"
    cands = [t for t in GABARITS_TERMES
             if genre in slots_de(t) and "%s2" % genre not in slots_de(t)
             and autre not in slots_de(t) and "%s2" % autre not in slots_de(t)
             and "M" not in slots_de(t)
             and (mixte == any(s in ("P", "A") for s in slots_de(t)))]
    if not cands:
        raise ValueError("aucun gabarit")
    tpl = rng.choice(cands)
    vals = valeurs_ordinaires(rng, tpl, contre=True)
    hors = rng.choice(sorted(voisins))
    vals[genre] = (hors.lower(), hors)
    dictes, sales, pris = [], [], {voisins[hors]}
    for s in slots_de(tpl):
        if s[0] in ("P", "A"):
            pool = [t for t in VOCAB[s[0]] if t not in pris]
            t = rng.choice(pool)
            pris.add(t)
            vd = deformer(rng, t)
            vals[s] = (vd, t)
            dictes.append(t)
            sales.extend(vd.split(" "))
    d, c = remplir(rng, tpl, vals)
    liste = construire_liste(rng, [voisins[hors]] + dictes, d, bruitee=rng.random() < 0.15)
    return _paire("nom_hors_liste", d, c, liste, dictes, sales)


def gen_sans_liste(rng):
    """CONTRE-EXEMPLE : pas de ligne de termes -> comportement de v5, le nom
    dicte recopie tel quel, capitalise. Pas de produit ni de sigle : sans
    liste, « g guf » n'a aucune raison de devenir GGUF."""
    genre = rng.choice(["N", "N", "N", "C"])
    autre = "C" if genre == "N" else "N"
    cands = [t for t in GABARITS_TERMES
             if genre in slots_de(t) and "M" not in slots_de(t)
             and not any(s[0] in ("P", "A") or s[0] == autre for s in slots_de(t))]
    tpl = rng.choice(cands)
    vals = valeurs_ordinaires(rng, tpl, contre=True)
    pool = (sorted(VOISINS_NOMS) + NOMS_PLAIN) if genre == "N" else sorted(VOISINS_VILLES)
    noms = rng.sample(pool, 2)
    vals[genre] = (noms[0].lower(), noms[0])
    if "%s2" % genre in slots_de(tpl):
        vals["%s2" % genre] = (noms[1].lower(), noms[1])
    d, c = remplir(rng, tpl, vals)
    return _paire("sans_liste", d, c, [], [], [])


FAMILLES = [
    ("terme_liste", gen_terme_liste, 35),
    ("terme_non_dicte", gen_terme_non_dicte, 25),      # contre-exemple
    ("nom_hors_liste", gen_nom_hors_liste, 20),        # contre-exemple
    ("sans_liste", gen_sans_liste, 20),                # contre-exemple
]
CONTRE = {"terme_non_dicte", "nom_hors_liste", "sans_liste"}


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SP, "pairs_termes_en.jsonl")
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
            r = fns[fam](rng)
        except (ValueError, IndexError):
            continue
        cle = (r["dirty"], r["control"])
        if cle in seen:
            continue
        seen.add(cle)
        stats[fam] += 1
        r.update({"id": "ter-en-%05d" % len(rows), "source": "termes", "lang": "en",
                  "held_out": False, "styling": "semi-formal", "structure": "prose",
                  "context": "general"})
        rows.append(r)

    # 8 % tenus a l'ecart PAR FAMILLE : c'est l'axe `terms`, avec son compteur
    # « terme invente » (eval_synth.py), mesure a part des cinq autres.
    par_fam = collections.defaultdict(list)
    for r in rows:
        par_fam[r["file"]].append(r)
    for fam, group in par_fam.items():
        for r in rng.sample(group, max(1, int(len(group) * 0.08))):
            r["held_out"] = True

    ordre = ["id", "file", "source", "lang", "held_out", "styling", "structure",
             "context", "control", "dirty", "clean", "terms", "terms_dictes", "terms_sales"]
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({k: r[k] for k in ordre}, ensure_ascii=False) + "\n")

    n = len(rows)
    contre_n = sum(stats[f] for f in noms if f in CONTRE)
    bruitees = sum(1 for r in rows if r["file"] == "ter-terme_non_dicte"
                   and any(t in CHROME for t in r["terms"]))
    print("paires de termes (EN) : %d  (%d tentatives, %d doublons ecartes)"
          % (n, tries, tries - n))
    print("%-18s %6s %6s" % ("famille", "n", "%"))
    sous = []
    for fam, _, _ in FAMILLES:
        marque = "   <- contre-exemple" if fam in CONTRE else ""
        print("%-18s %6d %5.1f%%%s" % (fam, stats[fam], 100.0 * stats[fam] / max(1, n), marque))
        if stats[fam] < PLANCHER:
            sous.append(fam)
    print("\ncontre-exemples : %d (%.1f %%) | listes bruitees de chrome : %d (%.1f %% des terme_non_dicte)"
          % (contre_n, 100.0 * contre_n / max(1, n), bruitees,
             100.0 * bruitees / max(1, stats["terme_non_dicte"])))
    tailles = collections.Counter(len(r["terms"]) for r in rows if r["terms"])
    print("taille des listes : %s" % ", ".join("%d:%d" % kv for kv in sorted(tailles.items())))
    print("tenues a l'ecart : %d" % sum(1 for r in rows if r["held_out"]))
    print("-> %s" % out)
    if sous:
        print("\nATTENTION : famille(s) sous le plancher de %d — elargir les "
              "gabarits ou le vocabulaire : %s" % (PLANCHER, ", ".join(sous)))
        return 1
    print("familles contre-exemple pour valider_paires.py : %s" % " ".join(sorted(CONTRE)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
