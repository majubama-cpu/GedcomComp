# -*- coding: utf-8 -*-
"""
geneanet_common.py — éléments communs aux convertisseurs PDF Geneanet -> GEDCOM :
extraction du texte, dates, lieux, modèle (personnes, familles, sources),
analyse des descriptions et écriture GEDCOM 5.5.1.
"""

import re
import unicodedata
from collections import OrderedDict

# ---------------------------------------------------------------------------
# 1. Extraction du texte
# ---------------------------------------------------------------------------

FOOTER_RE = re.compile(r"^\s*Export proposé par Geneanet")


def pdf_positioned_lines(pdf_path):
    """Lignes du PDF avec leur abscisse en points (PyMuPDF, sans outil externe).
    Une ligne vide ("") est insérée entre deux paragraphes. Retourne ([(x, texte)], pied)."""
    try:
        import pymupdf
    except ImportError:                        # anciennes versions
        import fitz as pymupdf
    try:
        doc = pymupdf.open(pdf_path)
    except Exception as exc:
        raise RuntimeError(f"Lecture du PDF impossible : {exc}")
    result, footer = [], None
    for page in doc:
        rows = []
        data = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
        for block in data["blocks"]:
            for line in block.get("lines", []):
                t = "".join(span["text"] for span in line["spans"])
                if t.strip():
                    rows.append([line["bbox"][1], line["bbox"][0], t])
        rows.sort()
        merged = []
        for y, x, t in rows:                       # fusionne les morceaux d'une même ligne
            if merged and abs(merged[-1][0] - y) < 2:
                if x >= merged[-1][1]:
                    merged[-1][2] += " " + t
                else:
                    merged[-1][1], merged[-1][2] = x, t + " " + merged[-1][2]
            else:
                merged.append([y, x, t])
        prev_y = None
        for y, x, t in merged:
            t = re.sub(r"\s+", " ", t).strip()
            if FOOTER_RE.match(t):
                if footer is None:
                    footer = re.sub(r"\s+\d+/\d+\s*$", "", t).strip()
                continue
            if prev_y is not None and y - prev_y > 14:
                result.append((x, ""))
            result.append((x, t))
            prev_y = y
    doc.close()
    return result, footer


def pdf_to_lines(pdf_path):
    """Comme pdf_positioned_lines, mais l'abscisse est convertie en « colonnes »
    de texte (marge ≈ 28 pt, ≈ 3,5 pt par caractère) pour l'analyse des ascendances."""
    lines, footer = pdf_positioned_lines(pdf_path)
    out = []
    for x, t in lines:
        out.append((max(0, int(round((x - 28.0) / 3.5))) if t else 0, t))
    return out, footer


def join_lines(parts):
    """Recolle des lignes coupées par la mise en page."""
    s = ""
    for p in parts:
        if not s:
            s = p
        elif s.endswith("-") and not s.endswith(" -") and not re.match(r"^(et|avec)\b", p):
            s += p
        else:
            s += " " + p
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------------------
# 3. Dates
# ---------------------------------------------------------------------------

MONTHS = {
    "janvier": "JAN", "février": "FEB", "fevrier": "FEB", "mars": "MAR", "avril": "APR",
    "mai": "MAY", "juin": "JUN", "juillet": "JUL", "août": "AUG", "aout": "AUG",
    "septembre": "SEP", "octobre": "OCT", "novembre": "NOV", "décembre": "DEC",
    "decembre": "DEC",
    # abréviations (pages web Geneanet : « 8 févr 1796 »)
    "janv.": "JAN", "janv": "JAN", "févr.": "FEB", "févr": "FEB", "fevr": "FEB",
    "avr.": "APR", "avr": "APR", "juil.": "JUL", "juil": "JUL", "sept.": "SEP",
    "sept": "SEP", "oct.": "OCT", "oct": "OCT", "nov.": "NOV", "nov": "NOV",
    "déc.": "DEC", "déc": "DEC", "dec": "DEC",
}
MONTH_ALT = "|".join(re.escape(m) for m in sorted(MONTHS, key=len, reverse=True))
SIMPLE_DATE = rf"(?:le )?(?:\d{{1,2}}(?:er)? )?(?:(?:{MONTH_ALT}) )?\d{{3,4}}"
DATE_RE_TXT = (rf"(?:entre {SIMPLE_DATE} et {SIMPLE_DATE}"
               rf"|(?:vers|avant|après|en|le|peut-être en|peut-être le|peut-être) {SIMPLE_DATE}"
               rf"|le \d{{1,2}}(?:er)? (?:{MONTH_ALT}) \d{{3,4}})")
DATE_RE = re.compile(DATE_RE_TXT)


def simple_date(s):
    s = s.strip()
    s = re.sub(r"^le ", "", s)
    m = re.match(rf"^(?:(\d{{1,2}})(?:er)? )?(?:({MONTH_ALT}) )?(\d{{3,4}})$", s)
    if not m:
        return None
    d, mo, y = m.groups()
    out = []
    if d:
        out.append(str(int(d)))
    if mo:
        out.append(MONTHS[mo])
    out.append(y)
    return " ".join(out)


def fr_date_to_ged(txt):
    if not txt:
        return None
    t = txt.strip()
    if t.startswith("(") and t.endswith(")"):
        inner = fr_date_to_ged(t[1:-1].strip())       # « (8 févr 1796) »
        return inner if inner and not inner.startswith("(") else t
    m = re.match(rf"^entre ({SIMPLE_DATE}) et ({SIMPLE_DATE})$", t)
    if m:
        a, b = simple_date(m.group(1)), simple_date(m.group(2))
        if a and b:
            return f"BET {a} AND {b}"
    m = re.match(r"^(vers|avant|après|en|le|peut-être en|peut-être le|peut-être) (.+)$", t)
    if m:
        q, rest = m.groups()
        d = simple_date(rest)
        if d:
            prefix = {"vers": "ABT ", "avant": "BEF ", "après": "AFT ", "en": "", "le": "",
                      "peut-être en": "EST ", "peut-être le": "EST ", "peut-être": "EST "}[q]
            return prefix + d
    d = simple_date(t)                                  # « 8 févr 1796 »
    if d:
        return d
    return f"({t})"


def year_of(ged_date):
    if not ged_date:
        return None
    m = re.search(r"(\d{3,4})", ged_date)
    return int(m.group(1)) if m else None


def short_dates(txt):
    """Dates abrégées des parents : '1840-1909', '†1806', 'ca 1540-', '1733-1792/', '†/1789'."""
    birt = deat = None
    if not txt:
        return birt, deat
    t = txt.strip()

    def one(s):
        s = s.strip()
        if not s:
            return None
        about = s.startswith("ca ")
        s = s[3:] if about else s
        m = re.match(r"^(/)?(\d{3,4})(/)?$", s)
        if not m:
            return None
        before, y, after = m.groups()
        if about:
            return "ABT " + y
        if before:
            return "BEF " + y
        if after:
            return "AFT " + y
        return y

    if t.startswith("†"):
        deat = one(t[1:]) or "Y"
        return birt, deat
    if "-" in t:
        a, b = t.split("-", 1)
        birt, deat = one(a), one(b)
        return birt, deat
    return one(t), None


# ---------------------------------------------------------------------------
# 4. Lieux
# ---------------------------------------------------------------------------

PLACE_RE = re.compile(r"^(.+?, [A-ZÀ-Ý][A-ZÀ-Ý' \-]{2,})(?=,|$)")


def convert_place(p, mode):
    p = p.strip()
    if mode == "geneanet":
        return p
    parts = [x.strip() for x in p.split(",")]
    if len(parts) == 5 and (parts[1] == "" or re.match(r"^[A-Z0-9][A-Z0-9 \-]{1,9}$", parts[1])
                            and re.search(r"\d", parts[1])):
        town, code, dept, region, country = parts
        sub = ""
        if " - " in town:
            sub, town = town.rsplit(" - ", 1)
        return ",".join([town, code, dept, region, country, sub])
    return p


# ---------------------------------------------------------------------------
# 5. Modèle
# ---------------------------------------------------------------------------

def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip().lower()


class Person:
    def __init__(self, pid):
        self.id = pid
        self.sosa = None
        self.other_sosas = []
        self.given = ""
        self.surname = ""
        self.sex = "U"
        self.titles = []
        self.occus = []
        self.events = OrderedDict()   # tag -> dict(date, place, sources)
        self.famc = []
        self.fams = []
        self.notes = []           # citations de sources au niveau de l'individu
        self.text_notes = []      # notes textuelles
        self.extra_events = []    # événements répétables : (tag, date, place, note)

    def event(self, tag):
        if tag not in self.events:
            self.events[tag] = {"date": None, "place": None, "sources": []}
        return self.events[tag]

    def birth_year(self):
        e = self.events.get("BIRT")
        return year_of(e["date"]) if e else None


class Family:
    def __init__(self, fid):
        self.id = fid
        self.husb = None
        self.wife = None
        self.children = []
        self.kind = None          # 'MARR', 'REL' ou None (union simple)
        self.date = None
        self.place = None
        self.sources = []
        self.text_notes = []


class Tree:
    def __init__(self, place_mode):
        self.place_mode = place_mode
        self.persons = []
        self.families = []
        self.by_sosa = {}
        self.registry = {}            # (nom normalisé, année de naissance) -> Person
        self.fam_index = {}
        self.sources = OrderedDict()  # texte -> id
        self.source_keys = {}         # texte normalisé -> id

    # -- personnes ---------------------------------------------------------
    def new_person(self):
        p = Person(f"I{len(self.persons) + 1}")
        self.persons.append(p)
        return p

    @staticmethod
    def year_key(p):
        """Année de naissance, ou à défaut année de décès, pour repérer les doublons."""
        y = p.birth_year()
        if y:
            return y
        e = p.events.get("DEAT")
        d = year_of(e["date"]) if e else None
        return ("D", d) if d else None

    @staticmethod
    def exact_dates(p):
        out = {}
        for tag in ("BIRT", "DEAT"):
            e = p.events.get(tag)
            if e and e["date"] and re.match(r"^\d{1,2} [A-Z]{3} \d{3,4}$", e["date"]):
                out[tag] = e["date"]
        return out

    def register(self, p):
        y = self.year_key(p)
        if y and p.given and p.given != "?":
            lst = self.registry.setdefault((norm(p.given), norm(p.surname), y), [])
            if p not in lst:
                lst.append(p)

    def find_same(self, p):
        """Même nom, même année, et dates complètes compatibles."""
        y = self.year_key(p)
        if not y or not p.given or p.given == "?":
            return None
        mine = self.exact_dates(p)
        for cand in self.registry.get((norm(p.given), norm(p.surname), y), []):
            if cand is p or cand not in self.persons:
                continue
            other = self.exact_dates(cand)
            if all(other[t] == mine[t] for t in mine if t in other):
                return cand
        return None

    def merge_into(self, target, src):
        """Complète target avec les données de src (src est abandonné)."""
        for tag, ev in src.events.items():
            te = target.event(tag)
            for k in ("date", "place"):
                if not te[k] and ev[k]:
                    te[k] = ev[k]
            for s in ev["sources"]:
                if s not in te["sources"]:
                    te["sources"].append(s)
        for o in src.occus:
            if o not in target.occus:
                target.occus.append(o)
        for t in src.titles:
            if t not in target.titles:
                target.titles.append(t)
        if target.sex == "U":
            target.sex = src.sex
        self.persons.remove(src)
        return target

    # -- familles ----------------------------------------------------------
    def family(self, husb, wife, create=True):
        key = (husb.id if husb else None, wife.id if wife else None)
        if key in self.fam_index and None not in key:
            return self.fam_index[key]
        if not create:
            return None
        f = Family(f"F{len(self.families) + 1}")
        f.husb, f.wife = husb, wife
        self.families.append(f)
        if None not in key:
            self.fam_index[key] = f
        for sp in (husb, wife):
            if sp and f not in sp.fams:
                sp.fams.append(f)
        return f

    def add_child(self, fam, child):
        if child not in fam.children:
            fam.children.append(child)
        if fam not in child.famc:
            child.famc.append(fam)

    def couple(self, a, b):
        """Famille de deux personnes en respectant les sexes."""
        if a.sex == "F" or b.sex == "M":
            a, b = b, a
        return self.family(a, b)

    # -- sources -----------------------------------------------------------
    def source(self, text):
        key = re.sub(r"\s+", " ", text).strip(" -,")
        text = text.strip(" -,\n")
        if key not in self.source_keys:
            sid = f"S{len(self.sources) + 1}"
            self.source_keys[key] = sid
            self.sources[text] = sid
        return self.source_keys[key]


# ---------------------------------------------------------------------------
# 6. Analyse des descriptions de personnes
# ---------------------------------------------------------------------------

SURNAME_TOKEN = re.compile(r"^[A-ZÀ-Ý?][A-ZÀ-Ý'?\-]*$")
EVENT_KW = re.compile(r"(?:(?<=^)|(?<=[ ,]))(né\(e\)|née|né|baptisé\(e\)|baptisée|baptisé|décédé\(e\)|décédée|décédé|inhumé\(e\)|inhumée|inhumé)(?=[ ,.]|$)")
EVT_TAG = {"né": "BIRT", "née": "BIRT", "né(e)": "BIRT", "baptisé": "BAPM", "baptisée": "BAPM",
           "baptisé(e)": "BAPM", "décédé": "DEAT", "décédée": "DEAT", "décédé(e)": "DEAT",
           "inhumé": "BURI", "inhumée": "BURI", "inhumé(e)": "BURI"}
UNION_SPLIT = re.compile(r"\.\s+(?=(?:Mariée?|Relation|Avec)\b)")
UNION_RE = re.compile(
    rf"^(?:(?P<kw>Mariée?|Relation)(?: \((?P<num>\d+)\))?"
    rf"(?: (?P<date>{DATE_RE_TXT}|\([^)]*\d{{3,4}}[^)]*\)))?"
    rf"(?:, (?P<place>.+?))?,? avec|Avec) (?P<spouse>.+)$")


def split_name(name):
    name = name.strip()
    toks = name.split()
    if not toks:
        return "", ""
    k = len(toks)
    while k > 0 and SURNAME_TOKEN.match(toks[k - 1]) and (len(toks[k - 1]) > 1 or toks[k - 1] == "?"):
        k -= 1
    if k == len(toks):          # aucun nom en capitales : seulement des prénoms
        return name, ""
    if k == 0 and len(toks) >= 2 and toks[0] == "?":
        return "?", " ".join(toks[1:])
    if k == 0:
        return "", " ".join(toks)
    return " ".join(toks[:k]), " ".join(toks[k:])


def sex_from_text(txt):
    if re.search(r"\b(née|décédée|baptisée|inhumée|Mariée|fille de)\b", txt):
        return "F"
    if re.search(r"\b(né|décédé|baptisé|inhumé|Marié|fils de)\b", txt):
        return "M"
    return "U"


NAME_PARTICLES = {"de", "du", "des", "d'", "la", "le", "les", "mc", "mac", "van", "von", "der",
                  "den", "dit", "dite", "di", "da", "del", "della", "st", "ste", "saint", "sainte"}
COUNTRIES = {
    "france", "canada", "italie", "italy", "espagne", "spain", "belgique", "belgium", "suisse",
    "switzerland", "allemagne", "germany", "angleterre", "england", "ecosse", "écosse",
    "scotland", "irlande", "ireland", "pays de galles", "wales", "royaume-uni", "united kingdom",
    "uk", "usa", "u.s.a.", "etats-unis", "états-unis", "united states",
    "united states of america", "algerie", "algérie", "algeria", "maroc", "morocco", "tunisie",
    "pologne", "poland", "russie", "russia", "pays-bas", "netherlands", "luxembourg",
    "portugal", "autriche", "austria", "australie", "australia", "argentine", "argentina",
    "bresil", "brésil", "brazil", "mexique", "mexico", "chili", "chile", "uruguay",
    "nouvelle-zelande", "new zealand", "afrique du sud", "south africa", "hongrie", "hungary",
    "roumanie", "romania", "grece", "grèce", "greece", "turquie", "turkey", "liban",
    "lebanon", "egypte", "égypte", "egypt", "danemark", "denmark", "suede", "suède",
    "sweden", "norvege", "norvège", "norway", "finlande", "finland", "ukraine", "lituanie",
    "lithuania", "lettonie", "latvia", "tchequie", "tchéquie", "czech republic", "slovaquie",
    "croatie", "serbie", "monaco", "andorre", "andorra", "madagascar", "senegal", "sénégal",
    "vietnam", "viet nam", "indochine", "inde", "india", "chine", "china", "japon", "japan",
}


def split_name_free(name):
    """Nom écrit sans capitales (« Marie Louise Baillargeon Dit Bocage ») :
    le nom est le dernier mot, avec les particules qui le précèdent."""
    toks = name.strip().split()
    if len(toks) < 2:
        return "", name.strip()
    i = len(toks) - 1
    while i > 1 and toks[i - 1].lower().strip(".") in NAME_PARTICLES:
        i -= 1
        if toks[i].lower() in ("dit", "dite") and i > 1:
            i -= 1
    return " ".join(toks[:i]), " ".join(toks[i:])


def split_place_free(seg):
    """Lieu en texte libre : jusqu'au pays s'il est reconnu (la suite est une profession),
    sinon tout le segment."""
    seg = seg.strip(" .,")
    if not seg:
        return None, ""
    parts = [p.strip() for p in seg.split(",")]
    idx = None
    for k, p in enumerate(parts):
        if p.lower().strip(" .") in COUNTRIES:
            idx = k
    if idx is not None and idx < len(parts) - 1:
        return ", ".join(parts[:idx + 1]), ", ".join(parts[idx + 1:])
    if not re.search(r"[A-ZÀ-Ý]", seg):          # tout en minuscules : profession
        return None, seg
    return seg, ""


def parse_core(text, free_names=False):
    """Analyse « Nom, [titre ,] né …, décédé …, profession[, fils de …] ».
    free_names : noms et lieux écrits librement (sans capitales). Retourne un dict."""
    res = {"given": "", "surname": "", "titles": [], "events": [], "occus": [],
           "parents": None, "voir": None, "sosa_parents": None, "sex": "U"}
    t = text.strip()
    m = re.search(r"\s*Voir (\d+)\.?\s*$", t)
    if m:
        res["voir"] = int(m.group(1))
        t = t[:m.start()].rstrip()
    m = re.search(r"\s*Parents: (\d+) et (\d+)\.?\s*$", t)
    if m:
        res["sosa_parents"] = (int(m.group(1)), int(m.group(2)))
        t = t[:m.start()].rstrip()
    t = t.rstrip(". ").strip()
    m = re.search(r",? (fils|fille) de (.+)$", t)
    if m:
        res["parents"] = m.group(2).strip()
        res["sex"] = "M" if m.group(1) == "fils" else "F"
        t = t[:m.start()].strip()
    # nom
    m = re.match(r"^([^,]+?)(?:,|$)(.*)$", t)
    name, rest = m.group(1).strip(), m.group(2).strip()
    res["name"] = name
    res["given"], res["surname"] = split_name(name)
    if free_names and not res["surname"]:
        res["given"], res["surname"] = split_name_free(name)
    # titre / alias : « …, Abbé Joseph Pascal , né … »
    m = re.match(r"^([^,]+?) ,\s*(.*)$", rest)
    if m and not EVENT_KW.match(m.group(1)):
        res["titles"].append(m.group(1).strip())
        rest = m.group(2)
    # événements
    kws = list(EVENT_KW.finditer(rest))
    if kws:
        if kws[0].start() > 0:
            pre = rest[:kws[0].start()].strip(" ,")
            if pre:
                res["occus"].append(pre)
        for idx, km in enumerate(kws):
            end = kws[idx + 1].start() if idx + 1 < len(kws) else len(rest)
            seg = rest[km.end():end].strip()
            seg = seg.rstrip(",").strip()
            tag = EVT_TAG[km.group(1)]
            if res["sex"] == "U" and not km.group(1).endswith("(e)"):
                res["sex"] = "F" if km.group(1).endswith("ée") else "M"
            date = place = None
            md = DATE_RE.match(seg)
            if md:
                date = md.group(0)
                seg = seg[md.end():]
            else:
                mp_ = re.match(r"^\(([^()]*\d{3,4}[^()]*)\)", seg)   # « (June 3, 1941) »
                if mp_:
                    date = "(" + mp_.group(1).strip() + ")"
                    seg = seg[mp_.end():]
            seg = re.sub(r"\s*\(à l'âge [^)]*\)\s*", " ", seg).strip()
            seg = seg.lstrip(",").strip()
            leftover = ""
            if seg:
                mp = PLACE_RE.match(seg)
                if mp:
                    place = mp.group(1)
                    leftover = seg[mp.end():].strip(" ,")
                elif free_names:
                    place, leftover = split_place_free(seg)
                else:
                    leftover = seg
            res["events"].append((tag, date, place))
            if leftover and idx == len(kws) - 1:
                for o in re.split(r"\s*;\s*", leftover):
                    if o:
                        res["occus"].append(o)
            elif leftover:
                res["occus"].append(leftover)
    else:
        if rest:
            res["occus"].append(rest)
    return res


def split_parents(txt):
    """'Jean NOM 1840-1909 et Marie NOM2 †1806 (voir 45)' -> [(nom, dates, voir), ...]"""
    DATES = r"(?:ca )?/?\d{3,4}/?-(?:(?:ca )?/?\d{3,4}/?)?|†/?\d{0,4}/?|(?:ca )?\d{3,4}"
    item = rf"(.+?)(?: ({DATES}))?(?: \(voir (\d+)\))?"
    m = re.match(rf"^{item} et {item}$", txt)
    out = []
    if m:
        g = m.groups()
        out = [(g[0], g[1], g[2]), (g[3], g[4], g[5])]
    else:
        m = re.match(rf"^{item}$", txt)
        if m:
            out = [m.groups()]
    return out


# ---------------------------------------------------------------------------
# 8. Écriture GEDCOM
# ---------------------------------------------------------------------------

def ged_lines(level, tag, value=""):
    """Gère CONT (sauts de ligne) et CONC (lignes longues)."""
    out = []
    value = "" if value is None else str(value)
    first = True
    for li in value.split("\n"):
        chunks = [li[i:i + 200] for i in range(0, len(li), 200)] or [""]
        for ci, ch in enumerate(chunks):
            if first:
                out.append(f"{level} {tag} {ch}".rstrip())
                first = False
            elif ci == 0:
                out.append(f"{level + 1} CONT {ch}".rstrip())
            else:
                out.append(f"{level + 1} CONC {ch}".rstrip())
    return out


def build_gedcom(tree, title, footer, place_mode):
    """Retourne le texte GEDCOM 5.5.1 (sans numérotation Sosa ni REFN)."""
    L = []
    L += ["0 HEAD", "1 SOUR geneanet_pdf2ged", "2 NAME Conversion PDF Geneanet vers GEDCOM",
          "2 VERS 2.0", "1 SUBM @U1@", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED",
          "1 CHAR UTF-8"]
    if place_mode == "heredis":
        L += ["1 PLAC", "2 FORM Town, Area code, County, Region, Country, Subdivision"]
    note = title or ""
    if footer:
        note += ("\n" if note else "") + footer
    if note:
        L += ged_lines(1, "NOTE", note)

    master = tree.source(footer or title or "Export PDF Geneanet")

    def event_lines(level, tag, date, place, sources, value=None):
        out = []
        if not date and not place and not sources:
            out.append(f"{level} {tag} {value or 'Y'}")
            return out
        out.append(f"{level} {tag}" + (f" {value}" if value else ""))
        if date:
            out.append(f"{level + 1} DATE {date}")
        if place:
            out += ged_lines(level + 1, "PLAC", place)
        for sid in sources:
            out.append(f"{level + 1} SOUR @{sid}@")
        return out

    for p in tree.persons:
        L.append(f"0 @{p.id}@ INDI")
        L.append(f"1 NAME {p.given} /{p.surname}/".replace("  ", " "))
        if p.given:
            L.append(f"2 GIVN {p.given}")
        if p.surname:
            L.append(f"2 SURN {p.surname}")
        L.append(f"1 SEX {p.sex}")
        for t in p.titles:
            L += ged_lines(1, "TITL", t)
        for o in p.occus:
            L += ged_lines(1, "OCCU", o)
        for tag, ev in p.events.items():
            L += event_lines(1, tag, ev["date"], ev["place"], ev["sources"])
        for tag, date, place, enote in p.extra_events:
            L += event_lines(1, tag, date, place, [])
            if enote:
                L += ged_lines(2, "NOTE", enote)
        for f in p.famc:
            L.append(f"1 FAMC @{f.id}@")
        for f in p.fams:
            L.append(f"1 FAMS @{f.id}@")
        for tn in p.text_notes:
            L += ged_lines(1, "NOTE", tn)
        for kind, sid in p.notes:
            L.append(f"1 SOUR @{sid}@")
        L.append(f"1 SOUR @{master}@")

    for f in tree.families:
        if not f.husb and not f.wife and not f.children:
            continue
        L.append(f"0 @{f.id}@ FAM")
        if f.husb:
            L.append(f"1 HUSB @{f.husb.id}@")
        if f.wife:
            L.append(f"1 WIFE @{f.wife.id}@")
        for c in f.children:
            L.append(f"1 CHIL @{c.id}@")
        if f.kind == "MARR" or (f.kind is None and (f.date or f.place)):
            L += event_lines(1, "MARR", f.date, f.place, f.sources)
        elif f.kind == "REL":
            L.append("1 EVEN")
            L.append("2 TYPE Relation")
            if f.date:
                L.append(f"2 DATE {f.date}")
            if f.place:
                L += ged_lines(2, "PLAC", f.place)
            for sid in f.sources:
                L.append(f"2 SOUR @{sid}@")
        else:
            for sid in f.sources:
                L.append(f"1 SOUR @{sid}@")
        for tn in f.text_notes:
            L += ged_lines(1, "NOTE", tn)

    L += ["0 @U1@ SUBM", "1 NAME geneanet_pdf2ged"]
    for text, sid in tree.sources.items():
        L.append(f"0 @{sid}@ SOUR")
        flat = re.sub(r"\s+", " ", text).strip()
        title_ = re.split(r" (?:Document|Dépôt) : ", flat, maxsplit=1)[0].strip(" -")
        title_ = title_ if len(title_) <= 240 else title_[:237].rstrip() + "…"
        L += ged_lines(1, "TITL", title_)
        if "\n" in text or len(flat) > 240:
            L += ged_lines(1, "TEXT", text)
    L.append("0 TRLR")
    return "\r\n".join(L) + "\r\n"
