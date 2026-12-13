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


ITALIC_RUNS = []          # textes en italique (titres) du dernier PDF lu


def _italic_fonts(doc):
    """Polices de l'italique : celles des rubriques « Sources : » et « dont: » (toujours en
    italique chez Geneanet), moins celles du texte courant (« né », « décédé »…)."""
    it, regular = set(), set()
    kw = re.compile(r"\b(?:née?|décédée?|baptisée?|inhumée?|Parents|janvier|février|mars|"
                    r"avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)\b")
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = line["spans"]
                t = "".join(s["text"] for s in spans).strip()
                if re.match(r"^Sources:", t):        # sources de la chronologie
                    for s in spans:
                        if s["text"].strip(" :"):
                            it.add(s["font"])
                pos = 0
                for s in spans:
                    for m in kw.finditer(s["text"]):
                        regular.add(s["font"])
                    pos += len(s["text"])
    if not it:
        return set()
    # les polices « Type3 » sont découpées par lots de caractères : on garde, en plus,
    # les lots voisins (espaces, ponctuation) qui n'apparaissent jamais dans le texte courant
    return it - regular


def _collect_italic(doc):
    ITALIC_RUNS.clear()
    fonts = _italic_fonts(doc)
    if not fonts:
        return
    run = ""
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = line["spans"]
                t = "".join(s["text"] for s in spans).strip()
                if re.match(r"^(?:Sources ?:|\.\.\.|[a-zé, ]*:)", t):
                    if run.strip():
                        ITALIC_RUNS.append(run)
                    run = ""
                    continue
                for s in spans:
                    txt = s["text"]
                    italic = s["font"] in fonts or (run and not txt.strip(" ,-'")
                                                    and txt.strip() in ("", ",", "-", "'"))
                    if italic:
                        run += txt
                    elif run.strip():
                        ITALIC_RUNS.append(run)
                        run = ""
                    else:
                        run = ""
                run += " " if run else ""
    if run.strip():
        ITALIC_RUNS.append(run)


def _norm_ws(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip(" ,")


def is_italic(seg):
    """Le segment est-il écrit en italique (titre) dans le PDF ?"""
    seg = _norm_ws(seg)
    if not seg or not ITALIC_RUNS:
        return False
    for r in ITALIC_RUNS:
        r = ", " + _norm_ws(r) + ", "
        if (", " + seg + ", ") in r or (", " + seg + ",") in r:
            return True
    return False


def split_titles(segs_text):
    """« Comte de Beaufort, Seigneur de …, Chevalier » -> (titres en tête, reste)."""
    parts = [p for p in re.split(r",\s*", segs_text)]
    k = 0
    title = []
    while k < len(parts):
        cand = ", ".join(title + [parts[k]])
        if is_italic(cand):
            title.append(parts[k])
            k += 1
        else:
            break
    return ", ".join(title).strip(" ,"), ", ".join(parts[k:]).strip(" ,")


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
    try:
        _collect_italic(doc)
    except Exception:
        ITALIC_RUNS.clear()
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
    if not any(t for _, t in result):
        raise ValueError(
            "Ce PDF ne contient pas de texte, seulement des images des pages (il a sans doute "
            "été réimprimé ou « enregistré en PDF » depuis un navigateur ou Aperçu). "
            "Utilisez le fichier PDF tel que Geneanet l'a téléchargé.")
    return result, footer


def pdf_to_lines(pdf_path):
    """Comme pdf_positioned_lines, mais l'abscisse est convertie en « colonnes » de texte
    (≈ 3,5 pt par caractère) à partir de la marge réelle : les titres « Génération N »
    sont en colonne 1 (export Geneanet comme page web imprimée)."""
    lines, footer = pdf_positioned_lines(pdf_path)
    gx = [round(x, 1) for x, t in lines if re.match(r"^Génération \d+$", t)]
    base = max(set(gx), key=gx.count) if gx else 32.9
    out = []
    for x, t in lines:
        out.append((max(0, 1 + int(round((x - base) / 3.5))) if t else 0, t))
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
REPUB = r"(?:le )?\d{1,2}(?:er)? [a-zéèêûôîç]+ an [IVXL]+(?: \([^)]*\))?"
DATE_RE_TXT = (rf"(?:{REPUB}|entre {SIMPLE_DATE} et {SIMPLE_DATE}"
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


REPUB_MONTHS = {
    "vendémiaire": "VEND", "vendemiaire": "VEND", "brumaire": "BRUM", "frimaire": "FRIM",
    "nivôse": "NIVO", "nivose": "NIVO", "pluviôse": "PLUV", "pluviose": "PLUV",
    "ventôse": "VENT", "ventose": "VENT", "germinal": "GERM", "floréal": "FLOR",
    "floreal": "FLOR", "prairial": "PRAI", "messidor": "MESS", "thermidor": "THER",
    "fructidor": "FRUC",
}


def roman_to_int(r):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50}
    n = 0
    for i, c in enumerate(r):
        v = vals[c]
        n += -v if i + 1 < len(r) and vals[r[i + 1]] > v else v
    return n


def republican_date(t):
    """« le 6 ventôse an XIII (25 février 1805) » -> « @#DFRENCH R@ 6 VENT 13 »
    (la date grégorienne entre parenthèses n'est pas reprise). Préfixes vers/avant/après."""
    t = re.sub(r"\s*\([^)]*\)\s*$", "", t.strip())
    m = re.match(r"^(?:(vers|avant|après|en|le) )?(?:le )?(?:(\d{1,2})(?:er)? )?"
                 r"(?:([a-zéèêûôîç]+)|(?:jour|jours) complémentaires?|sans-?culottides?) "
                 r"(?:de l')?an ([IVXL]+)$", t, re.I)
    if not m:
        m2 = re.match(r"^(?:(vers|avant|après|en) )?l?'?an ([IVXL]+)$", t)
        if not m2:
            return None
        q, y = m2.group(1), roman_to_int(m2.group(2))
        pre = {"vers": "ABT ", "avant": "BEF ", "après": "AFT "}.get(q, "")
        return f"{pre}@#DFRENCH R@ {y}"
    q, day, mon, yr = m.groups()
    if mon:
        code = REPUB_MONTHS.get(mon.lower())
        if code is None:
            return None
    else:
        code = "COMP"
    pre = {"vers": "ABT ", "avant": "BEF ", "après": "AFT "}.get(q or "", "")
    parts = [p for p in (day, code, str(roman_to_int(yr.upper()))) if p]
    return f"{pre}@#DFRENCH R@ " + " ".join(parts)


def fr_date_to_ged(txt):
    if not txt:
        return None
    t = txt.strip()
    rep = republican_date(t)
    if rep:                                          # calendrier républicain conservé
        return rep
    m = re.match(r"^(?:le )?\d{1,2}(?:er)? ([a-zéèêûôîç]+) an [IVXL]+(?: \(([^)]*)\))?$", t)
    if m and m.group(1) not in MONTHS:               # mois républicain inconnu
        if m.group(2):
            g = fr_date_to_ged(m.group(2))
            if g and not g.startswith("("):
                return g
        return f"({t})"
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
    en = english_date(t)                                # « June 3, 1941 »
    if en:
        return en
    return f"({t})"


EN_MONTHS = {"january": "JAN", "february": "FEB", "march": "MAR", "april": "APR", "may": "MAY",
             "june": "JUN", "july": "JUL", "august": "AUG", "september": "SEP",
             "october": "OCT", "november": "NOV", "december": "DEC", "jan": "JAN", "feb": "FEB",
             "mar": "MAR", "apr": "APR", "jun": "JUN", "jul": "JUL", "aug": "AUG", "sep": "SEP",
             "sept": "SEP", "oct": "OCT", "nov": "NOV", "dec": "DEC"}


def english_date(t):
    """« June 3, 1941 », « 3 June 1941 », « June 1941 » -> date GEDCOM."""
    s = t.lower().replace(".", "").strip()
    m = re.match(r"^([a-z]+) (\d{1,2}),? (\d{4})$", s)
    if m and m.group(1) in EN_MONTHS:
        return f"{int(m.group(2))} {EN_MONTHS[m.group(1)]} {m.group(3)}"
    m = re.match(r"^(\d{1,2}) ([a-z]+),? (\d{4})$", s)
    if m and m.group(2) in EN_MONTHS:
        return f"{int(m.group(1))} {EN_MONTHS[m.group(2)]} {m.group(3)}"
    m = re.match(r"^([a-z]+),? (\d{4})$", s)
    if m and m.group(1) in EN_MONTHS:
        return f"{EN_MONTHS[m.group(1)]} {m.group(2)}"
    return None


def year_of(ged_date):
    if not ged_date:
        return None
    from calendrier import gregorian_equivalent
    ged_date = gregorian_equivalent(ged_date)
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


def _country_split(part):
    """« France » -> ("France", "") ; « FR La Clauze » -> ("FR", "La Clauze") ; sinon None."""
    low = part.lower().strip(" .")
    if low in COUNTRIES:
        return part.strip(" ."), ""
    for c in sorted(COUNTRIES, key=len, reverse=True):
        if low.startswith(c + " ") and part[len(c) + 1:len(c) + 2].isupper():
            return part[:len(c)], part[len(c) + 1:].strip()
    return None


def _town_sub(town):
    """« Hontès-Haut - La Besseyre » / « (Bugeac) Grèzes » -> (commune, lieu-dit)."""
    m = re.match(r"^\(([^)]+)\)\s*(.+)$", town)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    if " - " in town:
        sub, t = town.rsplit(" - ", 1)
        return t.strip(), sub.strip()
    return town, ""


def _split_place(p):
    """Découpe un lieu Geneanet -> (town, cp, dept, region, country, sub) ou None."""
    parts = [x.strip() for x in p.split(",") if x.strip()]
    if not parts:
        return None
    ci, country, extra = None, "", ""
    for k in range(len(parts) - 1, 0, -1):
        cs = _country_split(parts[k])
        if cs:
            ci, (country, extra) = k, cs
            break
    if ci is not None:
        before, after = parts[:ci], parts[ci + 1:] + ([extra] if extra else [])
        town, sub = _town_sub(before[0])
        others = before[1:]
        try:
            import lieux
            if not others and lieux.key(town) in lieux.db().regions:
                return "", "", "", town, country, ", ".join(after)    # région seule
            if not others and lieux.key(town) in lieux.db().dep_by_key:
                return "", "", town, "", country, ", ".join(after)    # département seul
        except Exception:
            pass
        code = next((x for x in others if re.match(r"^[A-Z0-9]?\d[A-Z0-9 \-]{2,8}$", x)
                     and re.search(r"\d{4}", x)), "")
        rest = [x for x in others if x != code]
        dept = rest[0] if rest else ""
        region = rest[1] if len(rest) > 1 else ""
        extra = []
        try:
            import lieux
            d_ = lieux.db()
            isdep = lambda x: lieux.key(x) in d_.dep_by_key or bool(lieux.dep_code(x))
            isreg = lambda x: lieux.key(x) in d_.regions
            if any(isdep(x) or isreg(x) for x in rest) and not (rest and isdep(rest[0])):
                # « Esquibien, Kerscao, 29770, Finistère, Bretagne » : lieu-dit avant le code
                dept = next((x for x in rest if isdep(x)), "")
                region = next((x for x in rest if isreg(x)), "")
                extra = [x for x in rest if x not in (dept, region)]
        except Exception:
            pass
        sub = ", ".join(x for x in [sub] + extra + after if x)
        return town, code, dept, region, country, sub
    if len(parts) <= 3:
        # « Lieu-dit - Commune, Département » sans pays, ou « Commune - Département »
        try:
            import lieux
        except Exception:
            return None
        code = next((x for x in parts[1:] if re.fullmatch(r"\d{5}", x)), "")
        rest = [x for x in parts if x != code]
        town, dept, sub = lieux.split_free(", ".join(rest))
        if town.startswith("("):
            town, sub2 = _town_sub(town)
            sub = ", ".join(x for x in (sub2, sub) if x)
        region = rest[2] if len(rest) == 3 else ""
        return town, code, dept, region, "", sub
    return None


def convert_place(p, mode):
    """Lieu au format Heredis « Commune,Code postal,Département,Région,Pays,Subdivision ».
    Les communes françaises reconnues sont complétées (code postal, département, région,
    pays) et leurs coordonnées notées pour l'écriture du GEDCOM."""
    p = p.strip()
    if mode == "geneanet":
        return p
    sp = _split_place(p)
    if sp is None:
        return p
    town, code, dept, region, country, sub = sp
    coords = None
    known = bool(country)
    try:
        import lieux
        town, code, dept, region, country, sub, coords = lieux.enrich(
            town, code, dept, region, country, sub)
        known = known or bool(country)
    except Exception:
        pass
    if not known:
        return p
    out = ",".join([town, code, dept, region, country, sub])
    if coords:
        try:
            import lieux
            lieux.COORDS[out.lower()] = coords
        except Exception:
            pass
    return out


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
        self.marc = None          # contrat de mariage : (date, lieu)
        self.events = {}          # autres événements du couple : tag -> {date, place, sources, notes}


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
        self.source_records = OrderedDict()   # id -> {titre, type, medi} (sources structurées)
        self.upper_country = True     # pays en capitales (FRANCE)
        self.title_surnames = True    # noms en minuscules accentuées (Ollier)
        self.repos = OrderedDict()    # nom du dépôt -> id (R1…)
        self.coords = True            # latitude / longitude des communes reconnues
        try:
            import lieux
            lieux.reset()
        except Exception:
            pass
        self.master_source = True     # source « Export Geneanet » sur chaque individu
        self.religious_before_1793 = False   # MARR avant 1793 : TYPE Religious marriage

    # -- personnes ---------------------------------------------------------
    def new_person(self):
        self._next_pid = getattr(self, "_next_pid", 0) + 1
        p = Person(f"I{self._next_pid}")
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
        self._next_fid = getattr(self, "_next_fid", 0) + 1
        f = Family(f"F{self._next_fid}")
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
    def record(self, title, typ="Deed", medi="Numerisation", **extra):
        """Source structurée (une par titre) ; retourne son identifiant.
        extra : abbr, repo (nom du dépôt), caln, note — complètent la fiche existante."""
        for sid, r in self.source_records.items():
            if r["titre"] == title:
                for k, v in extra.items():
                    if v and not r.get(k):
                        r[k] = v
                if typ and not r.get("type"):
                    r["type"] = typ
                if medi and not r.get("medi"):
                    r["medi"] = medi
                return sid
        sid = f"S{len(self.sources) + len(self.source_records) + 1}"
        self.source_records[sid] = {"titre": title, "type": typ, "medi": medi}
        self.source_records[sid].update({k: v for k, v in extra.items() if v})
        return sid

    def repo(self, name):
        if name not in self.repos:
            self.repos[name] = f"R{len(self.repos) + 1}"
        return self.repos[name]

    def citation(self, text, tag, date, place):
        """Citation d'une source rattachée à un événement. -> (citation, notaire ou None).
        - lien d'archives seul : « Registres paroissiaux de <commune> », lien en PAGE ;
        - acte notarié « Notaire ; 1665-1720 ; cote » : source « Testament »… , cote en PAGE ;
        - autre texte : source décrite par ce texte."""
        t = re.sub(r"\s+", " ", text or "").strip(" -,")
        if not t:
            return None, None
        if re.match(r"^https?://\S+(?: page \S+)?$", t):
            com = commune_of(place)
            if not com:
                return ("C", self.record("Archives en ligne", "Deed", "Numerisation"), t), None
            return ("C", self.register_record(com, date, place_dep(place)), t), None
        st = self.struct_source(t, tag, date, place)
        if st is not None:
            return st, None
        reg = self.archive_initials(t, tag, date, place) or self.archive_register(t, date, place) \
            or self.bare_act_ref(t, date, place)
        if reg is not None:
            if tag == "CENS" and reg[1] in self.source_records and \
                    self.source_records[reg[1]]["titre"].startswith("Registres"):
                com = re.sub(r"^Registres .*? (?:de |d'|du |des )", "", self.source_records[reg[1]]["titre"])
                rec = self.source_records[reg[1]]
                reg = ("C", self.record(f"Recensements {de_(com)}", "Deed", "Numerisation",
                                        abbr="Recensements", repo=rec.get("repo")), reg[2])
            return reg, None
        m = re.match(r"^([^;]+);\s*(\d{3,4}\s*-\s*\d{3,4})\s*;\s*(.+)$", t)
        if m:
            notary = format_notary(m.group(1))
            label = {"WILL": "Testament", "MARC": "Contrat de mariage"}.get(tag, "Acte notarié")
            page = f"{m.group(2).replace(' ', '')} ; {m.group(3).strip()}"
            return ("C", self.record(label, "Deed", "Original"), page), notary
        # texte libre : « AD 43 - La Besseyre-Saint-Mary - 1737/1788 - BMS - 6E28/1-B -
        # page 98/421 » -> source = le registre, PAGE = la référence dans le registre
        title, page = split_source_ref(t)
        if page or re.match(r"^(?:AD\b|AM\b|Archives)", title):
            return ("C", self.record(title, "Deed", "Numerisation"), page), None
        return ("C", self.record(title, None, None), ""), None

    def register_record(self, commune, date, dep=None, years=None):
        """Source « Registres paroissiaux de <commune> » (ou d'état civil après 1792),
        dépôt « AD <département> »."""
        y = year_of(date)
        if y is None and years:
            y = years[1]
        if y and y < 1793:
            title = f"Registres paroissiaux {de_(commune)}"
        elif y:
            title = f"Registres d'état civil {de_(commune)}"
        else:
            title = f"Registres paroissiaux et d'état civil {de_(commune)}"
        repo = f"AD {dep}" if dep else None
        return self.record(title, "Deed", "Numerisation", abbr="Registres", repo=repo)

    # sigles d'archives départementales sans numéro (« ADN » = Nord)
    AD_INITIALS = {"ADN": "59", "ADPDC": "62", "ADPC": "62", "ADS": None, "ADA": None}

    def archive_initials(self, t, tag, date, place):
        """« ADN NMD(1848-1871) page 462 acte 23 - F » -> source « Registres d'état civil de
        <commune de l'événement> », dépôt AD 59, PAGE « NMD(1848-1871) page 462 acte 23 »
        (le « - I » / « - F » final de Geneanet — fiche individu / famille — est retiré)."""
        m = re.match(r"^(AD[A-Z]{1,4})\s+(.+)$", t)
        if not m or m.group(1) not in self.AD_INITIALS:
            return None
        dep = place_dep(place) or self.AD_INITIALS[m.group(1)]
        com = None
        try:
            import lieux
            town = (place or "").split(",")[0].strip()
            row = lieux.find_commune(town, dep) if town else None
            com = row["nom"] if row else None
        except Exception:
            pass
        page = re.sub(r"\s+-\s+[IF]\s*\.?$", "", m.group(2)).strip()
        ys = re.search(r"\((1[5-9]\d\d)\s*-\s*(1[5-9]\d\d)\)", page)
        years = (int(ys.group(1)), int(ys.group(2))) if ys else None
        if not com:                     # lieu sans commune (« Nord-Pas-de-Calais, FRANCE »)
            return ("C", self.record("Registres d'état civil", "Deed", "Numerisation",
                                     abbr="Registres", repo=f"AD {dep}" if dep else None), page)
        return ("C", self.register_record(com, date, dep, years), page)

    def struct_source(self, t, tag, date, place):
        """Source Heredis complète (titre, cote, relevé, date, lien, transcription, dépôt,
        page) -> source « Registres … de <commune> » (dépôt AD xx), PAGE « cote page »,
        transcription en DATA/TEXT, titre de l'acte et auteur du relevé en NOTE."""
        m = STRUCT_SRC.fullmatch(fix_dashes(re.sub(r"\s+", " ", t).strip(" -")))
        if not m:
            return None
        g = {k: (v or "").strip() for k, v in m.groupdict().items()}
        depot = re.sub(r"^A\.?D\.?\s*", "", g["depot"]).strip()
        dep = AD_NAMES.get(depot.lower()) or (depot if re.fullmatch(r"\d{2,3}|2[AB]", depot) else None)
        try:
            import lieux
            dep = dep or lieux.dep_code(depot)
        except Exception:
            pass
        com = commune_of(place)
        row = None
        try:
            import lieux
            # commune de l'acte lue dans la transcription (« … de la commune d'Anzin, … »,
            # « maire de Raismes ») : un acte de mariage cité pour une naissance n'est pas
            # dans les registres de la commune de naissance
            for mm in re.finditer(r"(?:commune|maire|mairie|paroisse)\s+(?:de\s+|d['’]\s*)", g["texte"]):
                r2, _ = lieux.find_at_start(g["texte"][mm.end():mm.end() + 60], dep)
                if r2 is not None:
                    row = r2
                    break
            if row is None and com:
                row = lieux.find_commune(com, dep or place_dep(place))
        except Exception:
            row = None
        ys = re.search(r"\((1[5-9]\d\d)\s*-\s*(1[5-9]\d\d)\)", g["cote"])
        years = (int(ys.group(1)), int(ys.group(2))) if ys else None
        repo = f"AD {dep}" if dep else g["depot"]
        if row is not None:
            sid = self.register_record(row["nom"], date, row["dep"], years)
        else:
            sid = self.record(g["titre"], "Deed", "Numerisation", repo=repo)
        page = " ".join(x for x in (g["cote"], g["page"]) if x)
        note = g["titre"] + (f" (relevé : {g['auteur']})" if g["auteur"] else "")
        return {"sid": sid, "page": page, "note": note, "data": g["texte"],
                "data_date": fr_date_to_ged(g["date"]) or g["date"]}

    BARE_REF = re.compile(r"^(?:actes?|page|p\.|folio|f°|vue|n°)\b", re.I)

    def bare_act_ref(self, t, date, place):
        """« Acte N° 24 page 5 » (référence seule, sans dépôt ni registre) -> source
        « Registres … de <commune de l'événement> », référence en PAGE."""
        if not self.BARE_REF.match(t):
            return None
        com = commune_of(place)
        try:
            import lieux
            row = lieux.find_commune(com, place_dep(place)) if com else None
        except Exception:
            row = None
        if row is None:
            return None
        return ("C", self.register_record(row["nom"], date, row["dep"], None), t.strip(" .;"))

    def archive_register(self, t, date, place):
        """« AD 43 - La Besseyre-Saint-Mary - 1637/1788 - BME - 6E28/1-B page 113/421 »
        -> ("C", source « Registres paroissiaux de La Besseyre-Saint-Mary »,
        PAGE « 1637/1788 - BME - 6E28/1-B page 113/421 »)."""
        m = re.match(r"^A\.?D\.?(?:\s*(\d{2,3}|2[AB]))?\s*(?:-\s*)?(.+)$", t)
        if not m:
            return None
        try:
            import lieux
        except Exception:
            return None
        dep = (m.group(1) or "").upper() or place_dep(place)
        row, rest = lieux.find_at_start(m.group(2).strip(), dep)
        if row is None and m.group(1):
            row, rest = lieux.find_at_start(m.group(2).strip(), None)
        if row is None:
            return None
        ys = re.search(r"\b(1[5-9]\d\d)\s*[/ -]\s*(1[5-9]\d\d)\b", rest or "")
        years = (int(ys.group(1)), int(ys.group(2))) if ys else None
        sid = self.register_record(row["nom"], date, row["dep"], years)
        return ("C", sid, re.sub(r"\s+-\s+[IF]\s*\.?$", "", rest or "").strip())

    def archive_ref(self, t, date, place):
        """Référence d'acte écrite sans « AD » (« Grèzes 1807-1826 NMD Cote 6 E 116/3-A
        Page 40/225 », « Période 1735-1802 BMS Cote E-dépôt 226/1 ») : source « Registres …
        de <commune> » (commune en tête du texte, sinon celle de l'événement), texte en PAGE."""
        t = re.sub(r"\s+", " ", t).strip(" ;,-")
        reg = self.archive_initials(t, None, date, place) or self.archive_register(t, date, place)
        if reg is not None:
            return reg
        try:
            import lieux
        except Exception:
            return None
        dep = place_dep(place)
        row, rest = lieux.find_at_start(t, dep)
        if row is not None:
            page = (rest or "").strip(" ;,-")
            com, dep = row["nom"], row["dep"]
        else:
            com = commune_of(place)
            page = re.sub(r"^Période\s+", "", t)
        if not com:
            return None
        ys = re.search(r"\b(1[5-9]\d\d)\s*[/ -]\s*(1[5-9]\d\d)\b", page)
        years = (int(ys.group(1)), int(ys.group(2))) if ys else None
        if not com:                     # lieu sans commune (« Nord-Pas-de-Calais, FRANCE »)
            return ("C", self.record("Registres d'état civil", "Deed", "Numerisation",
                                     abbr="Registres", repo=f"AD {dep}" if dep else None), page)
        return ("C", self.register_record(com, date, dep, years), page)

    def source(self, text):
        key = re.sub(r"\s+", " ", text).strip(" -,")
        text = text.strip(" -,\n")
        if key not in self.source_keys:
            sid = f"S{len(self.sources) + len(self.source_records) + 1}"
            self.source_keys[key] = sid
            self.sources[text] = sid
        return self.source_keys[key]


REF_WORD = re.compile(r"(?:\b(?:\d+(?:e|er|ère|ème)|premier|première|dernier|dernière|"
                      r"avant-dernier|avant-dernière)\s+)?"
                      r"\b(?:pages?|vues?|folios?|f°|actes?|n°|p\.)(?=\W|\d|$)", re.I)


def de_(name):
    """« de Esquibien » -> « d'Esquibien » ; « de Le Puy » -> « du Puy »."""
    if re.match(r"^[AEIOUYÉÈÊÂÎÔœŒ]", name or "", re.I) and not re.match(r"^(?:Y[^aeiou])", name or ""):
        return "d'" + name
    m = re.match(r"^(Le|Les)\s+(.+)$", name or "")
    if m:
        return ("du " if m.group(1) == "Le" else "des ") + m.group(2)
    return "de " + name


def split_source_ref(t):
    """-> (titre de la source, référence dans la source)."""
    t = t.strip(" -")
    segs = t.split(" - ")
    for k, seg in enumerate(segs):
        m = REF_WORD.search(seg)
        if not m:
            continue
        head = seg[:m.start()].strip(" -")
        title = " - ".join(segs[:k] + ([head] if head else [])).strip(" -")
        page = " - ".join([seg[m.start():]] + segs[k + 1:]).strip(" -")
        # titre trop pauvre (« 1752 », « 1828 Roussel Antoine ») : on garde le texte entier
        if title and len(re.findall(r"[A-Za-zÀ-ÿ]{3,}", title)) >= 2 \
                and not re.match(r"^\d{4}\b", title):
            return title, page
        return t, ""
    return t, ""


# Source Heredis publiée par Geneanet :
# « Titre - Cote - Auteur - 26 MAR 1799 - https://… - Transcription - AD Nord - N° p37/634 - Auteur »
STRUCT_SRC = re.compile(
    r"(?P<titre>[^-][^\n]*?) - (?P<cote>[^\n]*?) - (?P<auteur>[^-\n]+?) - "
    r"(?P<date>\d{1,2} [A-Z]{3} \d{4}) - (?P<url>https?://\S+) - (?P<texte>.*?)"
    r" ?- (?P<depot>A\.?D\.? [^-]+?) - (?P<page>[^-]+?) -\s?(?P<auteur2>[^-]+?)(?= - |\s*$)",
    re.S)
AD_NAMES = {"nord": "59", "pas-de-calais": "62", "haute-loire": "43", "aisne": "02",
            "somme": "80", "marne": "51"}


def fix_dashes(t):
    """« (1816-1827) -Christian » (tiret recollé au retour à la ligne) -> « - Christian »."""
    return re.sub(r"(?<= )-(?=[^\s\d-])", "- ", t)


def split_struct_sources(text):
    """Plusieurs sources structurées à la suite (« … - Christian François - Acte de … ») ->
    une par source ; un texte non structuré est rendu tel quel."""
    t = fix_dashes(re.sub(r"\s+", " ", text or "").strip(" -"))
    found = [m.group(0).strip() for m in STRUCT_SRC.finditer(t)]
    return found or [text]


def expand_source_pieces(text):
    """Une source contenant plusieurs liens donne une citation par lien ; un lien coupé
    par la mise en page est recollé ; « page 6 » reste attaché à son lien."""
    t = re.sub(r"\s+", " ", text or "").strip(" -,")
    if not t.startswith("http") or t.count("http") < 1:
        return [text]
    chunks = [c.strip() for c in re.split(r"\s+(?=https?://)", t) if c.strip()]
    out = []
    for ch in chunks:
        m = re.match(r"^(https?://\S+)\s+(page\s+\S+)$", ch)
        if m:
            out.append(m.group(1) + " " + m.group(2))
        elif re.match(r"^https?://", ch):
            out.append(ch.replace(" ", ""))
        else:
            out.append(ch)
    return out


def place_dep(place):
    """Code du département d'un lieu (Heredis ou Geneanet), ou None."""
    if not place:
        return None
    try:
        import lieux
    except Exception:
        return None
    parts = [x.strip() for x in place.split(",")]
    for x in parts[1:]:
        if re.fullmatch(r"\d{5}", x):
            continue
        d = lieux.dep_code(x)
        if d:
            return d
    town = parts[0].rsplit(" - ", 1)[-1]
    row = lieux.find_commune(town)
    return row["dep"] if row else None


def add_citation(dst, cit):
    """Ajoute une citation sans doublon : même source et référence identique ou plus
    courte (« page 113/421 » contre « page 113/421 - https://… ») -> on garde la plus complète."""
    if cit is None:
        return
    key = lambda x: re.sub(r"\s+", "", (x or "").split(" - http")[0])
    url = lambda x: (re.search(r"https?://\S+", x or "") or [None])[0]
    if isinstance(cit, dict) or isinstance(cit, tuple) and len(cit) == 3:
        sid = cit["sid"] if isinstance(cit, dict) else cit[1]
        pg = cit["page"] if isinstance(cit, dict) else cit[2]
        for i, o in enumerate(dst):
            if not (isinstance(o, dict) and isinstance(cit, (tuple, dict))
                    or isinstance(cit, dict) and isinstance(o, tuple) and len(o) == 3):
                continue
            osid = o["sid"] if isinstance(o, dict) else o[1]
            opg = o["page"] if isinstance(o, dict) else o[2]
            if osid != sid or not key(pg) or key(pg) != key(opg):
                continue
            # même acte : on garde la citation complète (transcription) et le lien d'archives
            keep = o if isinstance(o, dict) else cit
            other = cit if keep is o else o
            keep = dict(keep)
            opage = other["page"] if isinstance(other, dict) else other[2]
            if url(opage) and not url(keep["page"]):
                keep["page"] = keep["page"] + " - " + url(opage)
            dst[i] = keep
            return
    if isinstance(cit, tuple) and len(cit) == 3:
        for i, o in enumerate(dst):
            if isinstance(o, tuple) and len(o) == 3 and o[1] == cit[1]:
                a, b = (o[2] or ""), (cit[2] or "")
                if a == b or (b and a.startswith(b)):
                    return
                if a and b.startswith(a):
                    dst[i] = cit
                    return
    if cit not in dst:
        dst.append(cit)


def commune_of(place):
    """Commune d'un lieu, au format Heredis (1er champ) ou Geneanet (« Lieu-dit - Commune, … »)."""
    if not place:
        return ""
    first = place.split(",")[0].strip()
    town = first.rsplit(" - ", 1)[-1].strip()
    try:                                   # nom officiel de la commune si elle est connue
        import lieux
        parts = [x.strip() for x in place.split(",")]
        dep = None
        for x in parts[1:]:
            dep = lieux.dep_code(x)
            if dep:
                break
        row = lieux.find_commune(town, dep)
        if row is not None:
            return row["nom"]
    except Exception:
        pass
    return town


def format_notary(raw):
    """« Chabanel Jean Pierre » / « Chabanel, Jean-Pierre » -> « Chabanel Jean-Pierre »."""
    s = re.sub(r"\s+", " ", raw.replace(",", " ")).strip()
    toks = s.split(" ")
    if len(toks) >= 3:
        return toks[0] + " " + "-".join(toks[1:])
    return s


PARTICLES_LOW = {"de", "du", "des", "d'", "la", "le", "les", "van", "von", "der", "di", "da", "del"}


def title_case_surname(s):
    """« PUISSAN DESLANDES » -> « Puissan Deslandes », « DE LA BILHERIE » -> « de La Bilherie »."""
    if not s or not re.search(r"[A-ZÀ-Ý]{2}", s):
        return s
    out = []
    for i, w in enumerate(s.split(" ")):
        lw = w.lower()
        if w != w.upper() and not re.match(r"^(?:[dDlL]')?[A-ZÀ-Ý]{2,}", w) \
                and lw not in ("de", "du", "des"):
            out.append(w)                 # mot déjà en minuscules : « de la »
            continue
        if i == 0 and lw in ("de", "du", "des") or lw in ("de", "du", "des", "d'"):
            out.append(lw)
            continue
        if lw.startswith("d'") and len(lw) > 2:
            out.append("d'" + lw[2:3].upper() + lw[3:])
            continue
        out.append("-".join(p[:1].upper() + p[1:] for p in lw.split("-")))
    return " ".join(out)


# ---------------------------------------------------------------------------
# 6. Analyse des descriptions de personnes
# ---------------------------------------------------------------------------

SURNAME_TOKEN = re.compile(r"^(?:[dD]'|[lL]')?[A-ZÀ-Ý?][A-ZÀ-Ý'?\-]*$")
ROMAN_RE = re.compile(r"^(?:I{1,3}|IV|VI{0,3}|IX|XI{0,3}|XIV|XV|Ier|Ire)$")
NAME_PARTICLE_RE = re.compile(r"^(?:de|du|des|la|le|les|d'|De|Du|Des|DE|DU|DES)$")
EVENT_KW = re.compile(r"(?:(?<=^)|(?<=[ ,]))(né\(e\)|née|né|baptisé\(e\)|baptisée|baptisé|décédé\(e\)|décédée|décédé|inhumé\(e\)|inhumée|inhumé)(?=[ ,.]|$)")
EVT_TAG = {"né": "BIRT", "née": "BIRT", "né(e)": "BIRT", "baptisé": "CHR", "baptisée": "CHR",
           "baptisé(e)": "CHR", "décédé": "DEAT", "décédée": "DEAT", "décédé(e)": "DEAT",
           "inhumé": "BURI", "inhumée": "BURI", "inhumé(e)": "BURI"}
UNION_SPLIT = re.compile(r"\.\s+(?=(?:Mariée?|Relation|Avec|Contrat de mariage)\b)")
UNION_RE = re.compile(
    rf"^(?:(?P<kw>Mariée?|Relation|Contrat de mariage)(?: \((?P<num>\d+)\))?"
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
    # numéros dynastiques (« Guérin VIII d'APCHIER », « Jean IV ») : partie du prénom
    while k < len(toks) and ROMAN_RE.match(toks[k]):
        k += 1
    if k == len(toks):
        return name, ""
    # particules avant le nom (« Blanche de la RODDE », « Jean IV De CHASTEL ») et noms
    # composés avec particule (« Guillaume II ROGER de BEAUFORT ») : mots en capitales et
    # particules forment le nom
    j = k
    while j > 1 and (NAME_PARTICLE_RE.match(toks[j - 1]) or (
            SURNAME_TOKEN.match(toks[j - 1]) and len(toks[j - 1]) > 1
            and not ROMAN_RE.match(toks[j - 1]))):
        j -= 1
        if not NAME_PARTICLE_RE.match(toks[j]):
            k = j
    while k > 1 and NAME_PARTICLE_RE.match(toks[k - 1]):
        k -= 1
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
    "france", "fr", "canada", "italie", "italy", "espagne", "spain", "belgique", "belgium", "suisse",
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


def split_name_auto(name):
    """Nom en capitales si possible ; sinon (« Antoine Ginhac ») le dernier mot, s'il n'est
    pas un prénom connu, est le nom de famille."""
    g, sn = split_name(name)
    if sn:
        return g, sn
    toks = name.strip().split()
    if len(toks) >= 2 and toks[-1][:1].isupper():
        try:
            from prenoms import is_first_name
            if is_first_name(toks[-1]):
                return g, sn
        except Exception:
            pass
        return split_name_free(name)
    return g, sn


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


def split_place_free(seg, strict=False):
    """Lieu en texte libre : jusqu'au pays s'il est reconnu (la suite est une profession),
    sinon tout le segment. strict : sans pays reconnu, le segment est une profession."""
    seg = seg.strip(" .,")
    if not seg:
        return None, ""
    parts = [p.strip() for p in seg.split(",") if p.strip()]
    idx = None
    for k, p in enumerate(parts):
        if k >= 1 and _country_split(p):
            idx = k
    if idx is not None:
        place, rest = parts[:idx + 1], parts[idx + 1:]
        # lieu-dit écrit après le pays : « France, Le Moulin de Coleau »
        while rest and re.match(r"^(?:Le|La|Les|L')\s?[A-ZÀ-Ý]", rest[0]):
            place.append(rest.pop(0))
        return ", ".join(place), ", ".join(rest)
    # sans pays : département français reconnu (« Lieu-dit - Commune, Haute-Loire »),
    # ou commune française reconnue (« Paulhac-en-Margeride »)
    try:
        import lieux
        for k in range(len(parts) - 1, -1, -1):
            if k >= 1 and lieux.dep_code(parts[k].strip(" .")):
                return ", ".join(parts[:k + 1]), ", ".join(parts[k + 1:])
        town, dept, _sub = lieux.split_free(parts[0])
        if lieux.find_commune(town, lieux.dep_code(dept)) is not None \
                or (dept and lieux.dep_code(dept)):
            return parts[0], ", ".join(parts[1:])
    except Exception:
        pass
    if strict:
        return None, seg
    if not re.search(r"[A-ZÀ-Ý]", seg):          # tout en minuscules : profession
        return None, seg
    return seg, ""


SPACED_PLACE = re.compile(
    r"(?P<pre>[^\W\d][\w'’-]*)?[ ,]*\b(?P<cp>\d{5})\b[ ,]+(?P<mid>[^()\d]+?)[ ,]+"
    r"(?P<country>France|FRANCE)\b")
# « …, 29028, Finistère, Bretagne, décédée » : pays absent après la région
NO_COUNTRY = re.compile(r"\b(?P<cp>\d{5}),\s*(?P<dept>[^,()\d]+?),\s*(?P<reg>[^,()\d]+?)"
                        r"(?=\s*(?:,|\(|\.?\s*$))(?!,\s*(?:France|FRANCE)\b)")


def normalize_spaced_places(text):
    """« Kerscao 29770 Finistère Bretagne France » -> « Kerscao, 29770, Finistère, Bretagne,
    France » : lieux saisis sans virgules entre code postal, département et région."""
    try:
        import lieux
        d = lieux.db()
    except Exception:
        return text

    def fix(m):
        mid = re.sub(r"\s*,\s*", " ", m.group("mid")).split()
        dept, region = None, None
        for k in range(len(mid), 0, -1):
            cand = " ".join(mid[:k])
            if lieux.key(cand) in d.dep_by_key or lieux.dep_code(cand):
                dept, region = cand, " ".join(mid[k:])
                break
        if dept is None:
            if lieux.key(" ".join(mid)) in d.regions:
                dept, region = "", " ".join(mid)
            else:
                return m.group(0)
        if region and lieux.key(region) not in d.regions:
            return m.group(0)
        pre = m.group("pre")
        out = (pre + ", " if pre else "") + m.group("cp")
        out += "".join(", " + x for x in (dept, region) if x)
        return out + ", " + m.group("country")

    text = SPACED_PLACE.sub(fix, text)

    def add_country(m):
        if (lieux.key(m.group("dept")) in d.dep_by_key or lieux.dep_code(m.group("dept"))) \
                and lieux.key(m.group("reg")) in d.regions:
            return m.group(0) + ", France"
        return m.group(0)

    return NO_COUNTRY.sub(add_country, text)


def parse_core(text, free_names=False, lone_given=False, surname_required=False,
               mixed=False):
    """Analyse « Nom, [titre ,] né …, décédé …, profession[, fils de …] ».
    free_names : noms et lieux écrits librement (sans capitales).
    lone_given : un mot seul (« Jean ») est un prénom. Retourne un dict."""
    text = normalize_spaced_places(text)
    res = {"given": "", "surname": "", "titles": [], "events": [], "occus": [],
           "parents": None, "voir": None, "sosa_parents": None, "sex": "U"}
    t = text.strip()
    # « Guillaume COURTAY (COURTAI), né … » : autre graphie du nom en capitales
    ma = re.match(r"^([^,(]*?\b[A-ZÀ-Ý][A-ZÀ-Ý'’ -]+)\s*\(([A-ZÀ-Ý][A-ZÀ-Ý'’ -]+)\)\s*(?=,|$)", t)
    if ma:
        res["alt_surnames"] = [title_case_surname(x.strip())
                               for x in re.split(r"\s*[/;]\s*|\s+ou\s+", ma.group(2)) if x.strip()]
        t = ma.group(1) + t[ma.end():]
    m = re.search(r"\s*Voir (\d+)\.?\s*$", t)
    if m:
        res["voir"] = int(m.group(1))
        t = t[:m.start()].rstrip()
    m = re.search(r"\s*Parents: (\d+) et (\d+)\.?\s*$", t)
    if m:
        res["sosa_parents"] = (int(m.group(1)), int(m.group(2)))
        t = t[:m.start()].rstrip()
    t = re.sub(r",?\s*voir ci-dessus\.?\s*$", "", t)        # renvoi vers une autre branche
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
    if mixed and not free_names and not res["surname"]:
        # document aux noms écrits sans capitales (« Antoine Ginhac »)
        if surname_required and len(name.split()) >= 2:
            res["given"], res["surname"] = split_name_free(name)   # sosa, conjoint
        else:
            res["given"], res["surname"] = split_name_auto(name)
    if free_names and not res["surname"]:
        if lone_given and len(name.split()) == 1:
            res["given"], res["surname"] = name, ""
        else:
            res["given"], res["surname"] = split_name_free(name)
    # titre / alias : « …, Abbé Joseph Pascal , né … »
    m = re.match(r"^([^,]+?) ,\s*(.*)$", rest)
    if m and not EVENT_KW.match(m.group(1)):
        res["titles"].append(m.group(1).strip())
        rest = m.group(2)
    # surnom « alias … » placé avant les titres ou les événements
    ma = re.match(r"^alias\s+([^,]+?)\s*(?:,\s*|$)(.*)$", rest)
    if ma and not EVENT_KW.match(ma.group(1)):
        res["nicks"] = [ma.group(1).strip()]
        rest = ma.group(2)
    # événements
    kws = list(EVENT_KW.finditer(rest))
    if kws:
        if kws[0].start() > 0:
            pre = rest[:kws[0].start()].strip(" ,")
            tt, pre = split_titles(pre)
            if tt:
                res["titles"].append(tt)
            ma = re.match(r"^alias\s+(.+)$", pre)
            if ma:
                res["nicks"] = [ma.group(1).strip(" ,")]      # « alias Appelé parfois Jean »
            elif pre:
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
            seg = re.sub(r"\s*\((?:peut-être )?à l'âge [^)]*\)\s*", " ", seg).strip()
            seg = seg.lstrip(",").strip()
            leftover = ""
            if seg:
                mp = PLACE_RE.match(seg)
                segs_ = [x.strip() for x in seg.split(",")]
                if mp and any(_country_split(x) for x in segs_[1:]) \
                        and not _country_split(mp.group(1).split(",")[-1].strip()):
                    mp = None          # « Grèzes, 43170, HAUTE-LOIRE, Auvergne, FR La Clauze »
                if mp:
                    place = mp.group(1)
                    leftover = seg[mp.end():].strip(" ,")
                else:
                    place, leftover = split_place_free(seg, strict=not free_names)
            res["events"].append((tag, date, place))
            if leftover and idx == len(kws) - 1:
                tt, rest_occ = split_titles(leftover)
                if tt and not rest_occ:
                    res["titles"].append(tt)
                    leftover = ""
                for o in re.split(r"\s*;\s*", leftover):
                    if o:
                        res["occus"].append(o)
            elif leftover:
                res["occus"].append(leftover)
    else:
        if rest:
            tt, rest = split_titles(rest)
            if tt:
                res["titles"].append(tt)
            if rest:
                res["occus"].append(rest)
    # prénoms saisis en minuscules (« marie », « jean-louis ») : majuscule initiale
    if res["given"] and re.search(r"(?:^|[ -])[a-zàâäéèêëîïôöûüç]", res["given"]):
        res["given"] = re.sub(r"(?:^|(?<=[ -]))([a-zàâäéèêëîïôöûüç])(?=[a-zàâäéèêëîïôöûüç])",
                              lambda x: x.group(1).upper(), res["given"])
    return res


def split_parents(txt):
    """'Jean NOM 1840-1909 et Marie NOM2 †1806 (voir 45)' -> [(nom, dates, voir), ...]"""
    DATES = r"(?:ca )?/?\d{3,4}/?-(?:(?:ca )?/?\d{3,4}/?)?|†/?\d{0,4}/?|(?:ca )?\d{3,4}"
    item = rf"(.+?)(?: ({DATES}))?(?: \(voir (\d+)\))?"
    out = []
    # plusieurs « et » possibles (« Seigneur de Villeret, de Fraissinet et de la Fargette
    # †1666 et Jeanne AMARGIER ») : on coupe devant un prénom, de préférence après des dates
    cands = []
    for mm in re.finditer(r" et ", txt):
        left, right = txt[:mm.start()], txt[mm.end():]
        if not re.match(r"^[A-ZÀ-Ý?]", right):
            continue
        m1, m2 = re.match(rf"^{item}$", left), re.match(rf"^{item}$", right)
        if m1 and m2:
            cands.append((0 if m1.group(2) else 1, mm.start(), m1, m2))
    if cands:
        cands.sort(key=lambda c: (c[0], c[1]))
        _, _, m1, m2 = cands[0]
        out = [m1.groups(), m2.groups()]
    else:
        m = re.match(rf"^{item}$", txt)
        if m:
            out = [m.groups()]
    # « Jacques de LANGLADE, Seigneur de Villeret » : le titre ne fait pas partie du nom
    out = [(n.split(", ")[0] if n else n, d, v) for n, d, v in out]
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


QUAL_LINES = ["QUAY 3", "_QUAL", "_SOUR O", "_INFO P", "_EVID D"]


def cite_lines(level, cit):
    """Citation : identifiant simple, ("C", id, page), ou dict {sid, page, note, data},
    avec qualité au format Heredis."""
    if isinstance(cit, dict):
        out = [f"{level} SOUR @{cit['sid']}@"]
        if cit.get("note"):
            out += ged_lines(level + 1, "NOTE", cit["note"])
        if cit.get("data"):
            out += [f"{level + 1} DATA"]
            if cit.get("data_date"):
                out.append(f"{level + 2} DATE {cit['data_date']}")
            out += ged_lines(level + 2, "TEXT", cit["data"])
        if cit.get("page"):
            out += ged_lines(level + 1, "PAGE", cit["page"])
        out += [f"{level + 1} QUAY 3", f"{level + 1} _QUAL", f"{level + 2} _SOUR O",
                f"{level + 2} _INFO P", f"{level + 2} _EVID D"]
        return out
    if isinstance(cit, tuple):
        _, sid, page = cit
        out = [f"{level} SOUR @{sid}@"]
        if page:
            out += ged_lines(level + 1, "PAGE", page)
        out += [f"{level + 1} QUAY 3", f"{level + 1} _QUAL", f"{level + 2} _SOUR O",
                f"{level + 2} _INFO P", f"{level + 2} _EVID D"]
        return out
    return [f"{level} SOUR @{cit}@"]


def output_place(tree, place):
    """Pays en capitales si demandé (dernier champ non vide avant la subdivision)."""
    if not place or not getattr(tree, "upper_country", False):
        return place
    parts = place.split(",")
    if len(parts) == 6:
        parts[4] = parts[4].upper()
    elif parts and parts[-1].strip().lower() in COUNTRIES:
        parts[-1] = parts[-1].upper()
    return ",".join(parts)


def merge_duplicate_parents(tree):
    """Une même personne citée deux fois avec « fille de X et Y » : les deux couples
    de parents identiques n'en font qu'un."""
    def nm(q):
        return (norm(q.given), norm(q.surname)) if q is not None else None
    for p in list(tree.persons):
        if len(p.famc) < 2:
            continue
        keep = p.famc[0]
        for f in list(p.famc[1:]):
            if nm(f.husb) != nm(keep.husb) or nm(f.wife) != nm(keep.wife):
                continue
            for c in list(f.children):
                if c not in keep.children:
                    keep.children.append(c)
                if f in c.famc:
                    c.famc.remove(f)
                if keep not in c.famc:
                    c.famc.append(keep)
            for role in ("husb", "wife"):
                q, k = getattr(f, role), getattr(keep, role)
                if q is None or q is k:
                    continue
                if f in q.fams:
                    q.fams.remove(f)
                if not q.fams and not q.famc and k is not None:
                    tree.merge_into(k, q)
            if f in tree.families:
                tree.families.remove(f)


def is_placeholder(p):
    """Parent inconnu (« ? ? », « ?? ?? ») ou « Personne masquée » : Geneanet crée ces
    fiches pour former un couple ; elles n'apportent aucune information."""
    full = f"{p.given or ''} {p.surname or ''}".strip()
    return (not full or re.fullmatch(r"[?\s]+", full) is not None
            or norm(full) in ("personne masquee", "personne masquee masquee"))


def drop_placeholders(tree):
    """Retire les parents inconnus et les personnes masquées. Le couple garde l'autre
    parent s'il a des enfants ; sinon il disparaît."""
    gone = [p for p in tree.persons if is_placeholder(p)]
    if not gone:
        return 0
    gone_set = set(id(p) for p in gone)
    linked = set(id(p) for p in tree.persons if p.famc or p.fams)
    for f in list(tree.families):
        for role in ("husb", "wife"):
            q = getattr(f, role)
            if q is not None and id(q) in gone_set:
                setattr(f, role, None)
        f.children = [c for c in f.children if id(c) not in gone_set]
        if not f.children and (f.husb is None or f.wife is None):
            for q in (f.husb, f.wife):
                if q is not None and f in q.fams:
                    q.fams.remove(f)
            tree.families.remove(f)
    orphans = []
    for p in tree.persons:
        had = id(p) in linked
        p.famc = [f for f in p.famc if f in tree.families]
        p.fams = [f for f in p.fams if f in tree.families]
        if had and not p.famc and not p.fams and id(p) not in gone_set:
            orphans.append(p)          # conjoint d'une personne masquée, sans enfant
    gone += orphans
    for p in gone:
        tree.persons.remove(p)
        for k, v in list(tree.by_sosa.items()):
            if v is p:
                del tree.by_sosa[k]
    # fratrie dont les deux parents sont inconnus (fratrie germaine) : on garde le lien
    # par un père « ? » qui porte le nom de famille des enfants
    from collections import Counter
    next_id = max([int(q.id[1:]) for q in tree.persons if q.id[1:].isdigit()] or [0]) + 1
    for f in tree.families:
        if f.husb is None and f.wife is None and f.children:
            names = Counter(c.surname for c in f.children if c.surname)
            father = Person(f"I{next_id}")
            next_id += 1
            father.given = "?"
            father.surname = names.most_common(1)[0][0] if names else "?"
            father.sex = "M"
            tree.persons.append(father)
            f.husb = father
            father.fams.append(f)
    return len(gone)


TIME_LINE = re.compile(r"^\s*Heure\s*:\s*(\d{1,2})[:h](\d{2})\b\s*(.*)$")


def event_time(notes):
    """« Heure: 07:00 » dans la note d'un événement -> ("07:00", notes sans cette ligne).
    Les transcriptions d'actes (« Heure : 10 », sans minutes) ne sont pas touchées."""
    found, out = None, []
    for n in notes or ():
        lines = []
        for line in str(n).split("\n"):
            m = TIME_LINE.match(line)
            hm = f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 else None
            if hm and found in (None, hm):          # même heure lue chez les deux conjoints
                found = hm
                if m.group(3).strip():
                    lines.append(m.group(3).strip())
                continue
            lines.append(line)
        txt = "\n".join(lines).strip()
        if txt:
            out.append(txt)
    return found, out


def split_occupations(o):
    """« verrier 1860-usinier 1894-journalier 1903 » -> [(verrier, 1860), (usinier, 1894), …] ;
    « Journalière- Ménagère » -> [(Journalière, None), (Ménagère, None)]."""
    o = (o or "").strip()
    dated = re.findall(r"([^\d-][^\d]*?)\s+(1[5-9]\d\d|20\d\d)\s*(?:-|$)", o)
    if len(dated) >= 2 and re.fullmatch(r"(?:[^\d-][^\d]*?\s+(?:1[5-9]\d\d|20\d\d)\s*-?\s*)+", o):
        return [(v.strip(" -"), y) for v, y in dated]
    parts = [x.strip() for x in re.split(r"(?<=\w)-\s+(?=[A-ZÀ-Ý])", o) if x.strip()]
    if len(parts) > 1:
        return [(x, None) for x in parts]
    return [(o, None)]


def build_gedcom(tree, title, footer, place_mode):
    """Retourne le texte GEDCOM 5.5.1 (sans numérotation Sosa ni REFN)."""
    drop_placeholders(tree)
    L = []
    L += ["0 HEAD", "1 SOUR geneanet_pdf2ged", "2 NAME Conversion PDF Geneanet vers GEDCOM",
          "2 VERS 2.1", "1 SUBM @U1@", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED",
          "1 CHAR UTF-8"]
    if place_mode == "heredis":
        L += ["1 PLAC", "2 FORM Town, Area code, County, Region, Country, Subdivision"]
    note = title or ""
    if footer:
        note += ("\n" if note else "") + footer
    if note:
        L += ged_lines(1, "NOTE", note)

    master = tree.source(footer or title or "Export PDF Geneanet") \
        if getattr(tree, "master_source", True) else None
    surname = (lambda s: title_case_surname(s)) if getattr(tree, "title_surnames", False) \
        else (lambda s: s)

    def event_lines(level, tag, date, place, sources, value=None, notes=(), typ=None):
        out = []
        if not date and not place and not sources and not notes:
            # Événement vide (ni date, ni lieu, ni note, ni source) : supprimé.
            return out
        time_, notes = event_time(notes) if date else (None, notes)
        if not date and not place and not sources and not notes:
            return out
        out.append(f"{level} {tag}" + (f" {value}" if value else ""))
        for t_ in ([typ] if isinstance(typ, str) else (typ or [])):
            out += ged_lines(level + 1, "TYPE", t_)
        if date:
            out.append(f"{level + 1} DATE {date}")
            if time_:
                out.append(f"{level + 2} TIME {time_}")
        if place:
            out += ged_lines(level + 1, "PLAC", output_place(tree, place))
            if getattr(tree, "coords", True):
                try:
                    import lieux
                    c_ = lieux.COORDS.get(place.lower())
                    if c_:
                        out += lieux.lat_lon_lines(level + 2, c_)
                except Exception:
                    pass
        for cit in sources:
            out += cite_lines(level + 1, cit)
        for n in notes:
            out += ged_lines(level + 1, "NOTE", n)
        return out

    for p in tree.persons:
        L.append(f"0 @{p.id}@ INDI")
        sn = surname(p.surname)
        L.append(f"1 NAME {p.given} /{sn}/".replace("  ", " "))
        if getattr(p, "npfx", None):
            L += ged_lines(2, "NPFX", p.npfx)
        if p.given:
            L.append(f"2 GIVN {p.given}")
        if sn:
            L.append(f"2 SURN {sn}")
        for nick in getattr(p, "nicks", []):
            L += ged_lines(2, "NICK", nick)
        for alt in getattr(p, "alt_surnames", []):
            if alt and alt != sn:
                L.append(f"1 NAME {p.given} /{alt}/".replace("  ", " "))
                L.append("2 TYPE aka")
                if p.given:
                    L.append(f"2 GIVN {p.given}")
                L.append(f"2 SURN {alt}")
        L.append(f"1 SEX {p.sex}")
        for t in p.titles:
            L += ged_lines(1, "TITL", t)
        for o in p.occus:
            for val, yr in split_occupations(o):
                L += ged_lines(1, "OCCU", val)
                if yr:
                    L.append(f"2 DATE {yr}")
        for lab in getattr(p, "labels", []):
            L += ged_lines(1, "_ETI", lab)
        for target, rela, anote in getattr(p, "assos", []):
            L += [f"1 ASSO @{target.id}@", "2 TYPE INDI"]
            if rela:
                L += [f"2 RELA {rela}", f"2 ROLE {rela}"]
            if anote:
                L += ged_lines(2, "NOTE", anote)
        for tag, ev in p.events.items():
            L += event_lines(1, tag, ev["date"], ev["place"], ev["sources"],
                             notes=ev.get("notes", ()))
        for item in p.extra_events:
            if isinstance(item, dict):
                L += event_lines(1, item["tag"], item.get("date"), item.get("place"),
                                 item.get("sources", []), value=item.get("value"),
                                 notes=item.get("notes", []), typ=item.get("types"))
                continue
            tag, date, place, enote = item[:4]
            cits = item[4] if len(item) > 4 else []
            label = item[5] if len(item) > 5 else None
            L += event_lines(1, tag, date, place, cits, notes=[enote] if enote else [], typ=label)
        for f in p.famc:
            L.append(f"1 FAMC @{f.id}@")
        for f in p.fams:
            L.append(f"1 FAMS @{f.id}@")
        for tn in p.text_notes:
            L += ged_lines(1, "NOTE", tn)
        for kind, sid in p.notes:
            L += cite_lines(1, sid)
        if master:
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
        marr_notes = f.events.get("MARR", {}).get("notes", [])
        if f.kind == "MARR" or (f.kind is None and (f.date or f.place)):
            mtype = None
            if getattr(tree, "religious_before_1793", False):
                y_ = year_of(f.date) if f.date else None
                if y_ and y_ < 1793:
                    mtype = "Religious marriage"
            L += event_lines(1, "MARR", f.date, f.place, f.sources, notes=marr_notes,
                             typ=mtype)
        elif f.kind == "REL":
            L += event_lines(1, "EVEN", f.date, f.place, f.sources, notes=marr_notes,
                             typ="Relation")
        else:
            for cit in f.sources:
                L += cite_lines(1, cit)
        if f.marc:
            mev = f.events.get("MARC", {})
            L += event_lines(1, "MARC", f.marc[0], f.marc[1], mev.get("sources", []),
                             notes=mev.get("notes", []))
        for tag, ev in f.events.items():
            if tag in ("MARR", "MARC"):
                continue
            L += event_lines(1, tag, ev["date"], ev["place"], ev["sources"],
                             notes=ev.get("notes", []))
        for item in getattr(f, "extra_events", []):
            L += event_lines(1, item["tag"], item.get("date"), item.get("place"),
                             item.get("sources", []), notes=item.get("notes", []),
                             typ=item.get("types"))
        for tn in f.text_notes:
            L += ged_lines(1, "NOTE", tn)

    L += ["0 @U1@ SUBM", "1 NAME geneanet_pdf2ged"]
    for sid, r in tree.source_records.items():
        L += [f"0 @{sid}@ SOUR", "1 QUAY 3"]
        L += ged_lines(1, "TITL", r["titre"])
        if r.get("abbr"):
            L += ged_lines(1, "ABBR", r["abbr"])
        if r.get("type"):
            L.append(f"1 TYPE {r['type']}")
        L.append(f"1 REPO @{tree.repo(r['repo'])}@" if r.get("repo") else "1 REPO")
        L += ged_lines(2, "CALN", r.get("caln") or "")
        if r.get("medi"):
            L.append(f"3 MEDI {r['medi']}")
        if r.get("note"):
            L += ged_lines(1, "NOTE", r["note"])
    for text, sid in tree.sources.items():
        L.append(f"0 @{sid}@ SOUR")
        flat = re.sub(r"\s+", " ", text).strip()
        title_ = re.split(r" (?:Document|Dépôt) : ", flat, maxsplit=1)[0].strip(" -")
        title_ = title_ if len(title_) <= 240 else title_[:237].rstrip() + "…"
        L += ged_lines(1, "TITL", title_)
        if "\n" in text or len(flat) > 240:
            L += ged_lines(1, "TEXT", text)
    for name, rid in tree.repos.items():
        L += [f"0 @{rid}@ REPO"] + ged_lines(1, "NAME", name)
    L.append("0 TRLR")
    return "\r\n".join(L) + "\r\n"


def apply_union_event(fam, kw, date, place, place_mode):
    """Date et lieu d'une union selon son mot-clé : mariage, relation, ou contrat de mariage."""
    if kw == "Contrat de mariage":
        if fam.marc is None:
            fam.marc = (fr_date_to_ged(date) if date else None,
                        convert_place(place, place_mode) if place else None)
        return
    fam.kind = fam.kind or ("MARR" if kw and kw.startswith("Mari") else
                            "REL" if kw == "Relation" else None)
    if date and not fam.date:
        fam.date = fr_date_to_ged(date)
    if place and not fam.place:
        fam.place = convert_place(place, place_mode)
