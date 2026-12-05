# -*- coding: utf-8 -*-
"""
gedcom_tools.py — lecture/écriture GEDCOM générique, recherche des doublons entre
deux fichiers et fusion.

Principes de la fusion :
  * le fichier A est le fichier principal : en cas de divergence, ses données priment
    (la divergence est signalée dans le rapport et, en option, dans une note) ;
  * pour chaque paire de doublons validée, l'individu de B est fondu dans celui de A :
    on ajoute ce que A n'a pas (événements, dates, lieux, sources, notes, professions…) ;
  * les familles de B qui deviennent identiques à une famille de A (mêmes conjoints,
    ou un conjoint commun et un enfant commun) sont fusionnées ;
  * les sources, dépôts, médias et notes de B identiques à ceux de A sont réutilisés ;
  * tout le reste de B est ajouté avec des identifiants renumérotés.
Toutes les balises, y compris propriétaires (Heredis : _FNA, _SEC, _QUAL…), sont conservées.
"""

import copy
import re

from calendrier import gregorian_equivalent
import unicodedata
from collections import defaultdict

# ---------------------------------------------------------------------------
# Lecture / écriture
# ---------------------------------------------------------------------------

LINE_RE = re.compile(r"^\s*(\d+)\s+(?:(@[^@\s]+@)\s+)?(\S+)(?: (.*))?$")


class Node:
    __slots__ = ("xref", "tag", "value", "children")

    def __init__(self, tag, value="", xref=None, children=None):
        self.xref = xref
        self.tag = tag
        self.value = value or ""
        self.children = children if children is not None else []

    def first(self, tag):
        for c in self.children:
            if c.tag == tag:
                return c
        return None

    def all(self, tag):
        return [c for c in self.children if c.tag == tag]

    def val(self, tag, default=""):
        c = self.first(tag)
        return c.value if c is not None else default

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


def decode_gedcom(data):
    """Bytes -> texte. UTF-8 (avec ou sans BOM), sinon Windows-1252."""
    if isinstance(data, str):
        return data, []
    warnings = []
    for enc in ("utf-8-sig",):
        try:
            return data.decode(enc), warnings
        except UnicodeDecodeError:
            pass
    head = data[:3000].decode("latin-1", "replace")
    if re.search(r"1 CHAR ANSEL", head):
        warnings.append("Fichier en codage ANSEL : les caractères accentués peuvent être "
                        "mal convertis. Réexportez-le en UTF-8 si possible.")
    return data.decode("cp1252", "replace"), warnings


def parse_gedcom(text):
    records = []
    stack = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        m = LINE_RE.match(raw.rstrip("\r\n"))
        if not m:
            continue
        level = int(m.group(1))
        node = Node(m.group(3), m.group(4) or "", m.group(2))
        if level == 0:
            records.append(node)
            stack = [node]
            continue
        while len(stack) > level:
            stack.pop()
        if not stack:
            continue
        stack[-1].children.append(node)
        stack.append(node)
    return records


def write_gedcom(records):
    out = []

    def emit(node, level):
        parts = [str(level)]
        if node.xref:
            parts.append(node.xref)
        parts.append(node.tag)
        line = " ".join(parts)
        if node.value != "":
            line += " " + node.value
        out.append(line)
        for c in node.children:
            emit(c, level + 1)

    for r in records:
        emit(r, 0)
    return "\r\n".join(out) + "\r\n"


def full_text(node):
    """Valeur d'un nœud avec ses CONT / CONC."""
    s = node.value
    for c in node.children:
        if c.tag == "CONC":
            s += c.value
        elif c.tag == "CONT":
            s += "\n" + c.value
    return s


# ---------------------------------------------------------------------------
# Normalisation des noms, dates, lieux
# ---------------------------------------------------------------------------

def strip_accents(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def norm(s):
    s = strip_accents(s).lower()
    s = re.sub(r"[\"'’`.,()\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


PARTICLES = {"de", "du", "des", "d", "la", "le", "les", "von", "van", "di", "da"}


def phon(word):
    """Code phonétique simplifié pour le français (Gignac = Ginhac, Alfonse = Alphonse)."""
    w = norm(word).replace(" ", "")
    if not w:
        return ""
    rules = [
        (r"ph", "f"), (r"gn", "n"), (r"nh", "n"), (r"qu", "k"), (r"ck", "k"),
        (r"c(?=[eiy])", "s"), (r"c", "k"), (r"q", "k"), (r"g(?=[eiy])", "j"),
        (r"h", ""), (r"y", "i"), (r"w", "v"), (r"z", "s"),
        (r"eau|au", "o"), (r"ai|ei", "e"), (r"ou", "u"), (r"th", "t"),
        (r"(.)\1+", r"\1"),
    ]
    for pat, rep in rules:
        w = re.sub(pat, rep, w)
    w = re.sub(r"(?<=.)[stxdz]$", "", w)      # finales muettes
    w = re.sub(r"(?<=.)e$", "", w)
    return w


def surname_key(surname):
    toks = [t for t in norm(surname).split() if t not in PARTICLES]
    return phon("".join(toks)) if toks else ""


def given_tokens(given):
    return [phon(t) for t in norm(given).split() if t and t != "?"]


MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7,
          "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}
MONTHS_FR = ["", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.",
             "oct.", "nov.", "déc."]
QUALIF_FR = {"ABT": "vers", "CAL": "vers", "EST": "vers", "BEF": "avant", "AFT": "après",
             "BET": "entre", "FROM": "de", "TO": "à", "INT": ""}


def date_interval(d):
    """Intervalle d'années plausible : 'AFT 1906' -> (1906, 9999), 'ABT 1743' -> (1740, 1746)."""
    if not d:
        return None
    t = gregorian_equivalent(d).upper().strip()
    ys = [int(y) for y in re.findall(r"\b(\d{3,4})\b", t)]
    if not ys:
        return None
    if t.startswith("BET") or t.startswith("FROM"):
        return (min(ys), max(ys))
    if t.startswith("AFT"):
        return (ys[0], 9999)
    if t.startswith("BEF") or t.startswith("TO"):
        return (0, ys[0])
    if re.match(r"^(ABT|CAL|EST)\b", t):
        return (ys[0] - 3, ys[0] + 3)
    return (ys[0], ys[0])


def parse_date(d):
    """-> (année ou None, (a, m, j) si date exacte sans qualificatif, sinon None)."""
    if not d:
        return None, None
    t = gregorian_equivalent(d).upper().strip()
    qual = bool(re.match(r"^(ABT|CAL|EST|BEF|AFT|BET|FROM|TO|INT)\b", t)) or t.startswith("(")
    m = re.search(r"\b(\d{3,4})\b", t)
    year = int(m.group(1)) if m else None
    m2 = re.match(r"^(\d{1,2}) ([A-Z]{3}) (\d{3,4})$", t)
    exact = None
    if m2 and not qual and m2.group(2) in MONTHS:
        exact = (int(m2.group(3)), MONTHS[m2.group(2)], int(m2.group(1)))
    return year, exact


def date_fr(d):
    if not d:
        return ""
    words = []
    for w in d.split():
        if w.upper() in QUALIF_FR:
            words.append(QUALIF_FR[w.upper()])
        elif w.upper() in MONTHS:
            words.append(MONTHS_FR[MONTHS[w.upper()]])
        elif w.upper() == "AND":
            words.append("et")
        else:
            words.append(w)
    return " ".join(x for x in words if x)


def commune(place):
    """Commune d'un lieu, quel que soit le format (Heredis ou Geneanet)."""
    if not place:
        return ""
    first = place.split(",")[0]
    if " - " in first:
        first = first.rsplit(" - ", 1)[1]
    return norm(first)


# ---------------------------------------------------------------------------
# Résumé des individus
# ---------------------------------------------------------------------------

class GedFile:
    def __init__(self, text):
        self.records = parse_gedcom(text)
        self.by_id = {r.xref: r for r in self.records if r.xref}
        self.indis = [r for r in self.records if r.tag == "INDI"]
        self.fams = {r.xref: r for r in self.records if r.tag == "FAM"}
        self._summ = {}

    def name_of(self, indi):
        n = indi.first("NAME")
        if n is None:
            return "", ""
        v = n.value
        m = re.match(r"^(.*?)/(.*?)/(.*)$", v)
        if m:
            given = (m.group(1) + " " + m.group(3)).strip()
            surname = m.group(2).strip()
        else:
            given, surname = v.strip(), ""
        given = n.val("GIVN") or given
        surname = n.val("SURN") or surname
        if n.val("SPFX") and not surname.lower().startswith(n.val("SPFX").lower()):
            surname = n.val("SPFX") + " " + surname
        given = re.sub(r"[\"“”]", "", given)
        return re.sub(r"\s+", " ", given).strip(), surname.strip()

    def event(self, indi, tags):
        for tag in tags:
            e = indi.first(tag)
            if e is not None:
                return e.val("DATE"), e.val("PLAC")
        return "", ""

    def summary(self, xref):
        if xref in self._summ:
            return self._summ[xref]
        indi = self.by_id[xref]
        given, surname = self.name_of(indi)
        bd, bp = self.event(indi, ("BIRT", "CHR", "BAPM"))
        dd, dp = self.event(indi, ("DEAT", "BURI"))
        parents, spouses = [], []
        for fc in indi.all("FAMC"):
            fam = self.fams.get(fc.value)
            if fam is None:
                continue
            for role in ("HUSB", "WIFE"):
                p = fam.first(role)
                if p is not None and p.value in self.by_id:
                    parents.append((role, p.value))
        for fs in indi.all("FAMS"):
            fam = self.fams.get(fs.value)
            if fam is None:
                continue
            for role in ("HUSB", "WIFE"):
                p = fam.first(role)
                if p is not None and p.value != xref and p.value in self.by_id:
                    spouses.append(p.value)
        s = {
            "id": xref, "given": given, "surname": surname,
            "sex": indi.val("SEX", "U")[:1].upper() or "U",
            "birth": bd, "birth_place": bp, "death": dd, "death_place": dp,
            "parents": parents, "spouses": spouses,
            "skey": surname_key(surname), "gtok": given_tokens(given),
        }
        s["byear"], s["bexact"] = parse_date(bd)
        s["dyear"], s["dexact"] = parse_date(dd)
        self._summ[xref] = s
        return s

    def label(self, xref):
        s = self.summary(xref)
        return f"{s['given']} {s['surname']}".strip()

    @staticmethod
    def pretty_place(p):
        return ", ".join(x.strip() for x in (p or "").split(",") if x.strip())

    def display(self, xref):
        s = self.summary(xref)
        fa = [self.label(p) for r, p in s["parents"] if r == "HUSB"]
        mo = [self.label(p) for r, p in s["parents"] if r == "WIFE"]
        return {
            "id": xref, "nom": f"{s['given']} {s['surname']}".strip() or "(sans nom)",
            "sexe": s["sex"],
            "naissance": ", ".join(x for x in (date_fr(s["birth"]), self.pretty_place(s["birth_place"])) if x),
            "deces": ", ".join(x for x in (date_fr(s["death"]), self.pretty_place(s["death_place"])) if x),
            "pere": fa[0] if fa else "", "mere": mo[0] if mo else "",
            "conjoints": [self.label(x) for x in s["spouses"]],
        }


# ---------------------------------------------------------------------------
# Recherche des doublons
# ---------------------------------------------------------------------------

def same_person_name(sa, sb):
    if not sa["skey"] or sa["skey"] != sb["skey"]:
        return False
    return bool(set(sa["gtok"]) & set(sb["gtok"]))


def compare_dates(da, db, pts):
    """da, db : dates GEDCOM. pts = (identique, même année, compatible/±2 ans, ±5 ans, incompatible)."""
    ia, ib = date_interval(da), date_interval(db)
    if not ia or not ib:
        return 0, None
    ya, ea = parse_date(da)
    yb, eb = parse_date(db)
    point_a, point_b = ia[0] == ia[1], ib[0] == ib[1]
    if ea and eb:
        if ea == eb:
            return pts[0], "identique"
        if ya == yb:
            return pts[1] // 2, "même année, jour différent"
        dy = abs(ya - yb)       # deux dates complètes d'années différentes : indice fort
        return (-10 if dy <= 1 else pts[4]), f"dates complètes différentes ({dy} an(s) d'écart)"
    if point_a and point_b:
        if ya == yb:
            return pts[1], "même année"
        dy = abs(ya - yb)
    else:
        if ia[0] <= ib[1] and ib[0] <= ia[1]:
            return pts[2], "compatible"
        dy = max(ia[0] - ib[1], ib[0] - ia[1])
    if dy <= 2:
        return pts[2], f"écart de {dy} an(s)"
    if dy <= 5:
        return pts[3], f"écart de {dy} ans"
    return pts[4], f"écart de {dy} ans"


def score_pair(ga, xa, gb, xb):
    sa, sb = ga.summary(xa), gb.summary(xb)
    if sa["sex"] in "MF" and sb["sex"] in "MF" and sa["sex"] != sb["sex"]:
        return None
    if not sa["skey"] or sa["skey"] != sb["skey"]:
        return None
    reasons = []
    score = 30 if norm(sa["surname"]) == norm(sb["surname"]) else 24
    reasons.append("nom identique" if score == 30 else "nom proche")
    ta, tb = sa["gtok"], sb["gtok"]
    common = set(ta) & set(tb)
    if not ta or not tb or not common:
        return None
    if set(ta) == set(tb):
        score += 25
        reasons.append("prénoms identiques")
    elif set(ta) <= set(tb) or set(tb) <= set(ta):
        score += 18
        reasons.append("prénoms compatibles")
    else:
        score += 6
        reasons.append("prénoms en partie différents")
    evidence = 0
    pts, why = compare_dates(sa["birth"], sb["birth"], (25, 18, 10, -15, -35))
    if why:
        score += pts
        reasons.append("naissance : " + why)
        evidence += pts > 0
    pts, why = compare_dates(sa["death"], sb["death"], (15, 10, 5, 2, -25))
    if why:
        score += pts
        reasons.append("décès : " + why)
        evidence += pts > 0
    ca, cb = commune(sa["birth_place"]), commune(sb["birth_place"])
    if ca and cb and ca == cb:
        score += 5
        reasons.append("même lieu de naissance")
    for role, lab in (("HUSB", "père"), ("WIFE", "mère")):
        pa = [p for r, p in sa["parents"] if r == role]
        pb = [p for r, p in sb["parents"] if r == role]
        if pa and pb:
            if same_person_name(ga.summary(pa[0]), gb.summary(pb[0])):
                score += 10
                reasons.append(lab + " concordant")
                evidence += 1
            else:
                score -= 10
                reasons.append(lab + " différent")
    if sa["spouses"] and sb["spouses"]:
        if any(same_person_name(ga.summary(x), gb.summary(y))
               for x in sa["spouses"] for y in sb["spouses"]):
            score += 10
            reasons.append("conjoint concordant")
            evidence += 1
    if not evidence:
        score = min(score, 50)          # uniquement le nom : jamais présélectionné
    return max(0, min(100, score)), reasons


def find_duplicates(text_a, text_b, min_score=45, auto_score=75):
    ga, gb = GedFile(text_a), GedFile(text_b)
    index = defaultdict(list)
    for r in gb.indis:
        s = gb.summary(r.xref)
        if s["skey"]:
            index[s["skey"]].append(r.xref)
    cands = []
    for r in ga.indis:
        sa = ga.summary(r.xref)
        for xb in index.get(sa["skey"], []):
            res = score_pair(ga, r.xref, gb, xb)
            if res and res[0] >= min_score:
                cands.append({"a": r.xref, "b": xb, "score": res[0], "raisons": res[1]})
    cands.sort(key=lambda c: -c["score"])
    used_a, used_b = set(), set()
    for c in cands:
        c["auto"] = False
        if c["score"] >= auto_score and c["a"] not in used_a and c["b"] not in used_b:
            c["auto"] = True
            used_a.add(c["a"])
            used_b.add(c["b"])
    for c in cands:
        c["A"] = ga.display(c["a"])
        c["B"] = gb.display(c["b"])
    return {"candidats": cands, "nb_a": len(ga.indis), "nb_b": len(gb.indis)}


# ---------------------------------------------------------------------------
# Fusion
# ---------------------------------------------------------------------------

INDI_SINGLE = {"BIRT", "CHR", "BAPM", "DEAT", "BURI", "CREM", "SEX"}
FAM_SINGLE = {"MARR", "DIV", "ANUL", "ENGA", "MARC", "MARL", "MARS", "HUSB", "WIFE"}
ADMIN = {"CHAN", "_CREA", "RIN", "_UID", "_GUID", "AFN", "RFN", "REFN", "_UPD"}
LINKS = {"FAMC", "FAMS", "CHIL", "HUSB", "WIFE"}


def is_pointer(v):
    return bool(v) and v.startswith("@") and v.endswith("@") and not v.startswith("@#")


def node_key(n):
    """Clé de comparaison d'un sous-arbre (pour éviter les doublons exacts)."""
    return (n.tag, n.value.strip(), tuple(node_key(c) for c in n.children
                                         if c.tag not in ("CHAN", "_CREA")))


class Merger:
    def __init__(self, text_a, text_b, name_b="B", conflict_notes=True, name_variants=True):
        self.a = parse_gedcom(text_a)
        self.b = parse_gedcom(text_b)
        self.name_b = name_b
        self.conflict_notes = conflict_notes
        self.name_variants = name_variants
        self.report = {"individus_fusionnes": 0, "familles_fusionnees": 0,
                       "sources_reutilisees": 0, "ajoutes": defaultdict(int),
                       "divergences": [], "precisions": []}

    # -- identifiants -----------------------------------------------------
    def renumber_b(self):
        used = {r.xref for r in self.a if r.xref}
        mapping = {}
        for r in self.b:
            if not r.xref:
                continue
            inner = r.xref.strip("@")
            new = r.xref if r.xref not in used else f"@{inner}B@"
            k = 2
            while new in used:
                new = f"@{inner}B{k}@"
                k += 1
            used.add(new)
            mapping[r.xref] = new
        self.replace_pointers(self.b, mapping, rename_records=True)
        return mapping

    @staticmethod
    def replace_pointers(records, mapping, rename_records=False):
        for r in records:
            if rename_records and r.xref in mapping:
                r.xref = mapping[r.xref]
            for n in r.walk():
                if n is not r and is_pointer(n.value) and n.value in mapping:
                    n.value = mapping[n.value]

    # -- fusion de deux enregistrements ------------------------------------
    @staticmethod
    def date_rank(d):
        t = d.upper().strip()
        if re.match(r"^\d{1,2} [A-Z]{3} \d{3,4}$", t):
            return 3
        if re.match(r"^[A-Z]{3} \d{3,4}$", t):
            return 2
        if re.match(r"^\d{3,4}$", t):
            return 1
        return 0

    def merge_event(self, ea, eb, owner_label, what):
        da, db = ea.first("DATE"), eb.first("DATE")
        if db is not None and db.value.strip():
            if da is None or not da.value.strip():
                if da is not None:
                    ea.children.remove(da)
                ea.children.insert(0, copy.deepcopy(db))
            elif da.value.strip().upper() != db.value.strip().upper():
                ia, ib = date_interval(da.value), date_interval(db.value)
                ra, rb = self.date_rank(da.value), self.date_rank(db.value)
                overlap = bool(ia and ib and ia[0] <= ib[1] and ib[0] <= ia[1])
                if overlap and not (ra == 3 and rb == 3):
                    if rb > ra:          # B plus précis et compatible : on complète A
                        self.report["precisions"].append(
                            {"qui": owner_label, "evenement": what, "avant": da.value,
                             "apres": db.value})
                        da.value = db.value
                else:
                    self.conflict(owner_label, what, "date", da.value, db.value)
        pa, pb = ea.first("PLAC"), eb.first("PLAC")
        if pb is not None:
            if pa is None:
                ea.children.append(copy.deepcopy(pb))
            elif commune(pa.value) != commune(pb.value):
                self.conflict(owner_label, what, "lieu", pa.value, pb.value)
        keys = {node_key(c) for c in ea.children}
        for c in eb.children:
            if c.tag in ("DATE", "PLAC"):
                continue
            if c.tag == "SOUR" and any(x.tag == "SOUR" and x.value == c.value for x in ea.children):
                continue
            if node_key(c) not in keys:
                ea.children.append(copy.deepcopy(c))

    def conflict(self, owner, what, field, va, vb):
        fmt = date_fr if field == "date" else GedFile.pretty_place
        va, vb = fmt(va), fmt(vb)
        self.report["divergences"].append(
            {"qui": owner, "evenement": what, "champ": field, "A": va, "B": vb})
        self._pending_notes.append(f"{what} : {field} « {vb} » dans {self.name_b} "
                                   f"(conservé : « {va} »)")

    def merge_records(self, ra, rb, single, label):
        self._pending_notes = []
        names_a = {norm(n.value.replace("/", " ")) for n in ra.all("NAME")}
        keys_a = {node_key(c) for c in ra.children}
        for c in rb.children:
            tag = c.tag
            if tag in ADMIN:
                continue
            if tag == "NAME":
                if self.name_variants and norm(c.value.replace("/", " ")) not in names_a:
                    ra.children.append(copy.deepcopy(c))
                    names_a.add(norm(c.value.replace("/", " ")))
                continue
            if tag in LINKS:
                if tag in ("HUSB", "WIFE") and ra.first(tag) is not None:
                    continue
                if not any(x.tag == tag and x.value == c.value for x in ra.children):
                    ra.children.append(copy.deepcopy(c))
                continue
            if tag == "SEX":
                sa = ra.first("SEX")
                if sa is None:
                    ra.children.append(copy.deepcopy(c))
                elif sa.value in ("", "U"):
                    sa.value = c.value
                continue
            if tag in single:
                ea = ra.first(tag)
                if ea is None:
                    ra.children.append(copy.deepcopy(c))
                else:
                    self.merge_event(ea, c, label, EVENT_FR.get(tag, tag))
                continue
            if tag in ("SOUR", "OBJE", "NOTE") and is_pointer(c.value):
                if any(x.tag == tag and x.value == c.value for x in ra.children):
                    continue
            if node_key(c) not in keys_a:
                ra.children.append(copy.deepcopy(c))
                keys_a.add(node_key(c))
        if self._pending_notes and self.conflict_notes:
            txt = "Fusion GEDCOM – divergences :\n" + "\n".join(self._pending_notes)
            note = Node("NOTE", "")
            first, *rest = txt.split("\n")
            note.value = first
            note.children = [Node("CONT", x) for x in rest]
            ra.children.append(note)

    # -- fusion complète ---------------------------------------------------
    def run(self, pairs):
        b_map = self.renumber_b()
        a_ids = {r.xref: r for r in self.a if r.xref}
        b_ids = {r.xref: r for r in self.b if r.xref}

        # 1. individus
        indi_map = {}
        for xa, xb in pairs:
            nb = b_map.get(xb)
            if xa in a_ids and nb in b_ids and nb not in indi_map:
                indi_map[nb] = xa
        for nb, xa in indi_map.items():
            ra, rb = a_ids[xa], b_ids[nb]
            label = self.indi_label(ra)
            self.merge_records(ra, rb, INDI_SINGLE, label)
            self.report["individus_fusionnes"] += 1
        self.replace_pointers(self.a + self.b, indi_map)
        self.b = [r for r in self.b if r.xref not in indi_map]

        # 2. familles devenues identiques
        fam_map = self.match_families()
        for nb, xa in fam_map.items():
            ra, rb = a_ids[xa], {r.xref: r for r in self.b}[nb]
            self.merge_records(ra, rb, FAM_SINGLE, "Famille " + self.fam_label(ra, a_ids))
            self.report["familles_fusionnees"] += 1
        self.replace_pointers(self.a + self.b, fam_map)
        self.b = [r for r in self.b if r.xref not in fam_map]

        # 3. sources, dépôts, médias, notes identiques
        other_map = self.match_others()
        self.replace_pointers(self.a + self.b, other_map)
        self.b = [r for r in self.b if r.xref not in other_map]
        self.report["sources_reutilisees"] = len(other_map)

        # 4. nettoyage des liens
        self.b = [r for r in self.b if r.tag not in ("HEAD", "TRLR", "SUBM", "SUBN")]
        merged = [r for r in self.a if r.tag != "TRLR"]
        for r in self.b:
            self.report["ajoutes"][r.tag] += 1
        merged += self.b
        self.fix_links(merged)
        head = next((r for r in merged if r.tag == "HEAD"), None)
        if head is not None:
            ch = head.first("CHAR")
            if ch is None:
                head.children.append(Node("CHAR", "UTF-8"))
            else:
                ch.value = "UTF-8"
        merged.append(Node("TRLR"))
        self.report["ajoutes"] = dict(self.report["ajoutes"])
        self.report["total_individus"] = sum(1 for r in merged if r.tag == "INDI")
        self.report["total_familles"] = sum(1 for r in merged if r.tag == "FAM")
        return write_gedcom(merged), self.report

    def indi_label(self, r):
        n = r.first("NAME")
        name = (re.sub(r"\s+", " ", n.value.replace("/", " ").replace('"', "")).strip()
                if n is not None else r.xref)
        b = r.first("BIRT")
        y = parse_date(b.val("DATE"))[0] if b is not None else None
        return f"{name} ({y})" if y else name

    def fam_label(self, fam, ids):
        parts = []
        for role in ("HUSB", "WIFE"):
            p = fam.first(role)
            if p is not None and p.value in ids:
                parts.append(self.indi_label(ids[p.value]))
        return " × ".join(parts) or fam.xref

    def match_families(self):
        a_fams = [r for r in self.a if r.tag == "FAM"]
        by_pair, by_spouse = {}, defaultdict(list)
        for f in a_fams:
            h, w = f.val("HUSB") or None, f.val("WIFE") or None
            by_pair[(h, w)] = f
            for s in (h, w):
                if s:
                    by_spouse[s].append(f)
        fam_map = {}
        for fb in [r for r in self.b if r.tag == "FAM"]:
            h, w = fb.val("HUSB") or None, fb.val("WIFE") or None
            target = None
            if h and w and (h, w) in by_pair:
                target = by_pair[(h, w)]
            else:
                kids_b = {c.value for c in fb.all("CHIL")}
                for s in (h, w):
                    if not s:
                        continue
                    for fa in by_spouse.get(s, []):
                        other_a = fa.val("WIFE") if fa.val("HUSB") == s else fa.val("HUSB")
                        other_b = w if s == h else h
                        kids_a = {c.value for c in fa.all("CHIL")}
                        if (not other_a or not other_b or other_a == other_b) and kids_a & kids_b:
                            target = fa
                            break
                    if target is not None:
                        break
            if target is not None:
                fam_map[fb.xref] = target.xref
        return fam_map

    def match_others(self):
        def key(r):
            if r.tag == "SOUR":
                t = r.first("TITL")
                return ("SOUR", norm(full_text(t)) if t is not None else None)
            if r.tag == "REPO":
                return ("REPO", norm(r.val("NAME")) or None)
            if r.tag == "OBJE":
                f = r.first("FILE")
                return ("OBJE", f.value.strip() if f is not None else None)
            if r.tag == "NOTE":
                return ("NOTE", norm(full_text(r)) or None)
            return (r.tag, None)
        index = {}
        for r in self.a:
            k = key(r)
            if k[1] and r.xref:
                index.setdefault(k, r.xref)
        mapping = {}
        for r in self.b:
            k = key(r)
            if k[1] and k in index and r.xref:
                mapping[r.xref] = index[k]
        return mapping

    @staticmethod
    def fix_links(records):
        ids = {r.xref: r for r in records if r.xref}
        # supprime les liens vers des enregistrements disparus et les doublons de liens
        for r in records:
            seen = set()
            keep = []
            for c in r.children:
                if c.tag in LINKS:
                    if c.value not in ids or (c.tag, c.value) in seen:
                        continue
                    seen.add((c.tag, c.value))
                keep.append(c)
            r.children = keep
        # liens réciproques famille <-> individus
        for f in [r for r in records if r.tag == "FAM"]:
            for c in f.children:
                if c.tag in ("HUSB", "WIFE", "CHIL") and c.value in ids:
                    p = ids[c.value]
                    back = "FAMS" if c.tag != "CHIL" else "FAMC"
                    if not any(x.tag == back and x.value == f.xref for x in p.children):
                        p.children.append(Node(back, f.xref))
        for p in [r for r in records if r.tag == "INDI"]:
            for c in p.children:
                if c.tag in ("FAMC", "FAMS") and c.value in ids:
                    f = ids[c.value]
                    if c.tag == "FAMC":
                        if not any(x.tag == "CHIL" and x.value == p.xref for x in f.children):
                            f.children.append(Node("CHIL", p.xref))
                    else:
                        if not any(x.tag in ("HUSB", "WIFE") and x.value == p.xref
                                   for x in f.children):
                            role = "WIFE" if p.val("SEX") == "F" else "HUSB"
                            if f.first(role) is None:
                                f.children.insert(0, Node(role, p.xref))


EVENT_FR = {"BIRT": "Naissance", "CHR": "Baptême", "BAPM": "Baptême", "DEAT": "Décès",
            "BURI": "Inhumation", "CREM": "Crémation", "MARR": "Mariage", "DIV": "Divorce",
            "MARC": "Contrat de mariage", "ENGA": "Fiançailles", "ANUL": "Annulation"}


def merge_gedcoms(text_a, text_b, pairs, name_b="fichier B", conflict_notes=True,
                  name_variants=True):
    m = Merger(text_a, text_b, name_b, conflict_notes, name_variants)
    return m.run(pairs)
