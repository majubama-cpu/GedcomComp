# -*- coding: utf-8 -*-
"""
pdf_arbre.py — ascendance Geneanet imprimée depuis la page « Arbre » (fiches détaillées).

Particularités de ce format :
- noms écrits sans capitales (« Jean Detz ») ;
- chronologie en deux colonnes : dates à gauche, événements à droite, avec pour chaque
  événement : type, lieu, description, participants (Présent, Autre, Témoin…), puis
  « Sources: Titre - Abréviation - Type - Dépôt – Cote – Support », note de citation,
  texte de l'acte et référence (PAGE) en fin de bloc ;
- blocs « Sources : » propres à la personne (naissance, baptême, décès, union N) ;
- notes Heredis (« _ETI: Article Espérance », « Relie avec: … »).
"""

import re

from prenoms import infer_sexes
from pdf_arbre_lines import CONTENT_MIN_X, document_lines, is_label
from pdf_ascendance import Builder
from geneanet_common import (
    Tree, build_gedcom, convert_place, merge_duplicate_parents, fr_date_to_ged, norm, split_name, split_name_free,
    year_of,
)

# ---------------------------------------------------------------------------
# Reconnaissance des lignes
# ---------------------------------------------------------------------------

DATE_WORDS = r"(?:vers|avant|après|apres|entre|en|le|ca|calculé|estimé|peut-être)"
DATECOL_RE = re.compile(r"^(?P<d>[^:]{1,45}?\d{3,4}[^:]{0,12}?)\s*:\s*(?P<rest>.*)$")
SOSA_RE = re.compile(r"^(\d{1,3}(?: \d{3})*) ([^\d\s:].*)$")
IMPLEX_RE = re.compile(r"^(\d{1,3}(?: \d{3})*)\s*:\s*voir (\d{1,3}(?: \d{3})*)\.?$")
CHILD_RE = re.compile(r"^([a-z])\.? ([A-ZÀ-Ý?].*)$")
PARENTS_CONT_RE = re.compile(r"^\d[\d ]* et \d[\d ]*\.?$"
                             r"|^\d[\d ]* (?:ans?|mois|jours?|semaines?)\b")
GEN_RE = re.compile(r"^Génération \d+$")
HEADER_RE = re.compile(
    r"^(?:Naissance|Baptême|Décès|Inhumation|Sépulture|Mariage|Contrat de mariage|Relation|"
    r"Émancipation|Testament|Résidence|Recensement|Divorce|Fiançailles|Publication des bans|"
    r"Evenement|Événement|Profession|Notarial act|Confirmation|Première communion)"
    r"(?:\s*\(avec [^)]*\))?(?:\s+-\s+.+)?$")
ROLE_RE = re.compile(
    r"^(Présente?|Autre|Témoin|Mentionnée?|Parrain|Marraine|Déclarante?|Officiant|"
    r"Informateur|Informatrice|Héritière?|Acquéreur|Vendeu(?:r|se)|Bénéficiaire|"
    r"Créancière?|Débiteur|Débitrice|Tuteur|Tutrice|Curateur|Curatrice|Notaire|"
    r"Père|Mère|Époux|Épouse|Conjointe?|Enfant|Invitée?)\s*:\s*(.*)$")
SEP_RE = re.compile(r"^;{2,}\s*$")          # séparateur note de citation / texte de l'acte
JUNK_RE = re.compile(r"^(?:[\\*;:•\s]|disc|decimal|Symbol|<br>)*$|;;")
MEDI = {"original", "numerisation", "numérisation", "other", "autre", "photocopie",
        "microfilm", "copie", "transcription", "internet", "photo", "photographie",
        "livre", "book", "numérique"}
SRC_TYPES = {"administrative document", "deed", "book", "census", "church register",
             "civil register", "notarial deed", "newspaper", "letter", "photograph",
             "website", "oral", "military record", "manuscript", "interview", "document",
             "acte", "registre", "journal", "livre", "site internet"}
SRC_KEY = r"(?:naissance|baptême|décès|inhumation|union(?: \d+)?|mariage|profession|personne|famille)"
SRC_ITEM_RE = re.compile(rf"^,?\s*((?:{SRC_KEY})(?:,\s*{SRC_KEY})*)\s*:\s*(.*)$")

EVENT_TAGS = {
    "naissance": "BIRT", "baptême": "CHR", "bapteme": "CHR", "décès": "DEAT", "deces": "DEAT",
    "inhumation": "BURI", "sépulture": "BURI", "crémation": "CREM", "testament": "WILL",
    "résidence": "RESI", "residence": "RESI", "recensement": "CENS", "adoption": "ADOP",
    "confirmation": "CONF", "première communion": "FCOM", "ordination": "ORDN",
    "naturalisation": "NATU", "émigration": "EMIG", "immigration": "IMMI",
    "diplôme": "GRAD", "retraite": "RETI", "evenement": "EVEN", "événement": "EVEN",
}
FAMILY_TAGS = {
    "mariage": "MARR", "contrat de mariage": "MARC", "divorce": "DIV",
    "fiançailles": "ENGA", "publication des bans": "MARB", "bans": "MARB",
    "licence de mariage": "MARL", "séparation": "DIVF",
}
CORE_TAGS = {"BIRT", "CHR", "DEAT", "BURI"}


def is_date_label(d):
    d = d.strip()
    if len(d) > 45 or not re.search(r"\d{3,4}", d):
        return False
    if re.search(r",|n°|\bpage|\bacte|\bAD\b|https?:", d):
        return False
    return not d.lower().startswith(("note", "sources"))


def join_text(lines):
    """Recolle les lignes coupées par la mise en page ; « \\ » en fin de ligne (saut de
    ligne de la note Heredis d'origine) redevient un vrai saut de ligne."""
    out = ""
    for li in lines:
        li = li.rstrip()
        if not li:
            continue
        if not out:
            out = li
        elif out.endswith("\n"):
            out += li
        elif re.search(r"[A-Za-zÀ-ÿ]-$", out) or out.endswith("://") or out.endswith("/"):
            out += li
        else:
            out += " " + li
        if out.endswith("\\"):
            out = out[:-1].rstrip() + "\n"
    out = re.sub(r"[ \t]+\n", "\n", out)
    return out.strip()


def join_lines_keep(lines):
    """Lignes courtes d'une note de source (« Baptêmes 1628-1669… ») : une par ligne,
    sauf la suite d'une ligne coupée (qui commence par un chiffre ou une minuscule)."""
    out = ""
    for li in lines:
        li = li.strip().rstrip("\\").strip()
        if not li:
            continue
        if out and (li[0].isdigit() or li[0].islower()):
            out += " " + li
        else:
            out += ("\n" if out else "") + li
    return out


def plain(s):
    """Texte final : tirets typographiques remplacés, espaces normalisées."""
    s = (s or "").replace("–", "-")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


WEEKDAY_RE = re.compile(r"\s\((?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\)")


def person_text(s):
    """Paragraphe d'une personne : sans les jours de la semaine « (dimanche) »."""
    s = WEEKDAY_RE.sub("", plain(s))
    return re.sub(r"\s+([.,])", r"\1", s)


# ---------------------------------------------------------------------------
# 1. Lignes -> flux de blocs
# ---------------------------------------------------------------------------

def label_date(t):
    """Texte de l'étiquette -> date (None pour « --- »)."""
    t = t.strip().rstrip(":").strip()
    if re.match(r"^-+$", t):
        return ""
    return t                               # date républicaine gardée telle quelle


def pair_dates(lines):
    """Rattache chaque date de la colonne de gauche à l'événement situé à sa hauteur.
    La largeur de cette colonne varie d'une chronologie à l'autre."""
    by_page = {}
    for i, r in enumerate(lines):
        by_page.setdefault(r["page"], []).append(i)
    drop = set()
    for i, r in enumerate(lines):
        if i in drop or r["x"] >= 115 or "tl_date" in r:
            continue
        t = r["text"]
        m = DATECOL_RE.match(t) or re.match(r"^(?P<d>-{2,})\s*:\s*(?P<rest>.+)$", t)
        if m and m.group("rest").strip() and (is_date_label(m.group("d"))
                                              or m.group("d").startswith("--")) \
                and r["x"] > 22:
            # date et événement sur la même ligne
            r["tl_date"] = label_date(m.group("d"))
            r["text"] = m.group("rest").strip()
            r["x"] = max(r["x"], CONTENT_MIN_X + 1)
            continue
        if not is_label(t):
            continue
        y0 = r["y"]
        label = t
        if not t.rstrip().endswith(":"):
            # date républicaine : « le 6 ventôse an XIII » puis « (25 février 1805) : »
            nxt = [j for j in by_page[r["page"]] if j != i and lines[j]["x"] < 115
                   and 0 < lines[j]["y"] - y0 < 14 and is_label(lines[j]["text"])]
            if not nxt:
                continue
            label = t + " " + lines[nxt[0]]["text"]
            drop.add(nxt[0])
        best = None
        for j in by_page[r["page"]]:
            o = lines[j]
            if j != i and o["x"] > r["x"] + 10 \
                    and abs(o["y"] - y0) < 3 and "tl_date" not in o:
                if best is None or abs(o["y"] - y0) < abs(lines[best]["y"] - y0):
                    best = j
        if best is not None:
            lines[best]["tl_date"] = label_date(label)
            drop.add(i)
    return [r for i, r in enumerate(lines) if i not in drop]


def stream(lines):
    """-> liste de blocs (type, données)."""
    lines = pair_dates(lines)
    blocks = []
    i, n = 0, len(lines)
    title = None
    started = False

    def structural(r):
        t = r["text"]
        if "tl_date" in r:
            return True
        if r["x"] >= CONTENT_MIN_X:
            return False
        if r["size"] < 6.5 and HEADER_RE.match(t):
            return True
        return bool(GEN_RE.match(t) or t.startswith("...") or t.startswith("Note :")
                    or t.startswith("Sources :")
                    or SOSA_RE.match(t) and r["x"] < 26 and not PARENTS_CONT_RE.match(t)
                    or IMPLEX_RE.match(t) and r["x"] < 26
                    or CHILD_RE.match(t) and 19.5 < r["x"] < 30)

    while i < n:
        r = lines[i]
        t = r["text"]
        if r["size"] >= 12 or (r["page"] == 1 and r["y"] < 45
                               and t.startswith(("Ascendants de", "Descendants de"))):
            if title is None and t.startswith(("Ascendants de", "Descendants de")):
                title = t
            i += 1
            continue
        if GEN_RE.match(t):
            started = True
            i += 1
            continue
        if not started:
            i += 1
            continue
        if "tl_date" in r:
            ev = [t]
            date = r["tl_date"]
            x_min = min(r["x"], CONTENT_MIN_X) - 3
            i += 1
            while i < n and not structural(lines[i]) and lines[i]["x"] >= x_min:
                ev.append(lines[i]["text"])
                i += 1
            blocks.append(("event", (date, ev)))
            continue
        if r["size"] < 6.5 and HEADER_RE.match(t):
            # chronologie sans aucune date : l'en-tête est en petits caractères
            ev = [t]
            i += 1
            while i < n and not structural(lines[i]) and not (
                    lines[i]["size"] < 6.5 and HEADER_RE.match(lines[i]["text"])):
                ev.append(lines[i]["text"])
                i += 1
            blocks.append(("event", ("", ev)))
            continue
        if r["x"] < 26 and IMPLEX_RE.match(t):
            m = IMPLEX_RE.match(t)
            blocks.append(("implex", (int(m.group(1).replace(" ", "")),
                                      int(m.group(2).replace(" ", "")))))
            i += 1
            continue
        if r["x"] < 26 and SOSA_RE.match(t) and not t.startswith("...") \
                and not PARENTS_CONT_RE.match(t):
            m = SOSA_RE.match(t)
            buf = [m.group(2)]
            i += 1
            while i < n and not structural(lines[i]) and lines[i]["x"] < CONTENT_MIN_X:
                buf.append(lines[i]["text"])
                i += 1
            blocks.append(("sosa", (int(m.group(1).replace(" ", "")), join_text(buf))))
            continue
        if 19.5 < r["x"] < 30 and CHILD_RE.match(t):
            m = CHILD_RE.match(t)
            buf = [m.group(2)]
            i += 1
            while i < n and not structural(lines[i]) and lines[i]["x"] < CONTENT_MIN_X:
                buf.append(lines[i]["text"])
                i += 1
            blocks.append(("child", (m.group(1), join_text(buf))))
            continue
        if t.startswith("..."):
            buf = [t]
            i += 1
            while not re.search(r"(\.\.\.|:|\dX\d)$", " ".join(buf)) and i < n \
                    and not structural(lines[i]) and lines[i]["x"] < CONTENT_MIN_X:
                buf.append(lines[i]["text"])
                i += 1
            blocks.append(("marker", join_text(buf)))
            continue
        if t.startswith("Note :"):
            x0 = r["x"]
            buf = [t[len("Note :"):].strip()]
            i += 1
            while i < n and not structural(lines[i]) and abs(lines[i]["x"] - x0) < 2:
                buf.append(lines[i]["text"])
                i += 1
            blocks.append(("pnote", join_text(buf)))
            continue
        if t.startswith("Sources :"):
            x0 = r["x"]
            buf = []
            first = t[len("Sources :"):].strip()
            if first:
                buf.append(first)
            i += 1
            while i < n and not structural(lines[i]) and abs(lines[i]["x"] - x0) < 2:
                buf.append(lines[i]["text"])
                i += 1
            blocks.append(("psources", buf))
            continue
        blocks.append(("unknown", t))
        i += 1
    return title, blocks


# ---------------------------------------------------------------------------
# 2. Sources
# ---------------------------------------------------------------------------

def split_page(text):
    """« … texte - Référence - cote » -> (texte, référence). La référence est après le
    premier « - » qui suit le dernier saut de ligne (dans les 300 derniers caractères)."""
    t = text.rstrip()
    if not t:
        return "", ""
    nl = t.rfind("\n")
    start = max(nl + 1, len(t) - 300)
    tail = t[start:]
    if tail.lstrip().startswith("- "):
        k = start + tail.find("- ")
        return t[:k].rstrip(" -\n"), t[k + 2:].strip()
    k = tail.find(" - ")
    if k < 0:
        return t.rstrip(" -"), ""
    k += start
    return t[:k].rstrip(" -\n"), t[k + 3:].strip()


def parse_descriptor(head):
    """« Titre - Abrév. - Type - Dépôt – Cote – Support » -> dict (+ suite éventuelle)."""
    h = head.strip()
    dash_end = bool(re.search(r"\s-$", h))
    h = re.sub(r"\s+-$", "", h).strip()
    parts = [p.strip() for p in re.split(r"\s+–(?:\s+|$)", h)]
    main, fields = parts[0], [p for p in parts[1:]]
    while fields and not fields[-1]:
        fields.pop()
    segs = [s.strip() for s in main.split(" - ") if s.strip()]
    d = {"titre": segs[0] if segs else main, "abbr": None, "type": None, "repo": None,
         "caln": None, "medi": None, "rest": None}
    mids = segs[1:]
    if mids and mids[-1].lower() not in SRC_TYPES and len(mids) >= 1:
        d["repo"] = mids.pop()
    for s in mids:
        if s.lower() in SRC_TYPES:
            d["type"] = s
        elif d["abbr"] is None:
            d["abbr"] = s
    if fields:
        last = re.sub(r"\s+-$", "", fields[-1]).strip()
        if last.lower() in MEDI:
            d["medi"] = last
            if len(fields) >= 2:
                d["caln"] = fields[0]
        else:
            d["rest"] = " – ".join(fields)      # note de la source, puis référence
    return d, dash_end


class SourceReader:
    def __init__(self, tree, known_titles):
        self.t = tree
        self.known = known_titles

    def record(self, d):
        medi = {"numerisation": "Numerisation", "numérisation": "Numerisation",
                "original": "Original"}.get((d.get("medi") or "").lower(), d.get("medi"))
        return self.t.record(plain(d["titre"]), d.get("type"), medi, abbr=d.get("abbr"),
                             repo=d.get("repo"), caln=d.get("caln"), note=d.get("note"))

    def items(self, lines):
        """Découpe un bloc « Sources: » en citations (plusieurs sources « - Titre … »)."""
        lines = [li for li in lines]
        if not lines:
            return []
        first = re.sub(r"^Sources\s*:\s*", "", lines[0]).strip()
        rest = lines[1:]
        if first:
            return [[first] + rest]
        out, cur = [], None
        for li in rest:
            s = li.strip()
            if s.startswith("- ") and (cur is None or any(
                    s[2:].startswith(k) for k in self.known)):
                cur = [s[2:]]
                out.append(cur)
            elif cur is not None:
                cur.append(li)
        return out

    def citation(self, item):
        """item : lignes d'une citation -> dict(sid, page, note, data)."""
        head = item[0]
        k = 1
        # le descripteur peut continuer : « Marne AD – » / « Original - » / « 11 B – »
        while k < len(item) and (head.rstrip().endswith("–") or
                                 re.sub(r"\s+-$", "", item[k].strip()).lower() in MEDI):
            head = head.rstrip() + " " + item[k].strip()
            k += 1
        d, dash_end = parse_descriptor(head)
        body = item[k:]
        note = data = page = ""
        if d.get("rest") is not None:
            # « Dépôt – note de la source… – référence » : la note court jusqu'au « – »
            srcnote = [d["rest"]]
            j = 0
            tail_page = None
            if " – " in d["rest"]:
                a, b_ = d["rest"].split(" – ", 1)
                srcnote, tail_page = [a], [b_]
            else:
                while j < len(body) and body[j].strip() != "Note":
                    if " – " in body[j]:
                        a, b_ = body[j].split(" – ", 1)
                        srcnote.append(a)
                        tail_page = [b_]
                        j += 1
                        break
                    srcnote.append(body[j])
                    j += 1
            d["note"] = plain(join_lines_keep(srcnote))
            if tail_page is not None:
                page_lines = tail_page + [li for li in body[j:] if li.strip() != "Note"]
                if j < len(body) and body[j].strip() == "Note":
                    page_lines = tail_page
                    body = body[j:]
                else:
                    body = []
                page = join_text(page_lines)
            else:
                body = body[j:]
        if body and body[0].strip() == "Note":
            body = body[1:]
            while body and (JUNK_RE.search(body[0].strip()) or body[0].strip() in ("\\",)):
                body = body[1:]
            junk = next((x for x, li in enumerate(body) if SEP_RE.match(li.strip())), None)
            if junk is not None:
                note = join_text(body[:junk])
                rest = body[junk:]
                while rest and (JUNK_RE.search(rest[0].strip()) or rest[0].strip() in ("-", "\\")):
                    rest = rest[1:]
                data, page2 = split_page(join_text(rest))
                page = page or page2
            else:
                note, page2 = split_page(join_text(body))
                page = page or page2
        elif body:
            if body[0].strip() == "-":
                body = body[1:]
            txt = join_text(body)
            if dash_end or body and not txt.startswith("- "):
                data, page2 = split_page(txt)
            else:
                data, page2 = "", txt[2:].strip() if txt.startswith("- ") else txt
            page = page or page2
        sid = self.record(d)
        cit = {"sid": sid, "page": plain(page).rstrip(" -") + (" - " if plain(page).endswith(" -") else ""),
               "note": plain(note).rstrip(" -").strip(), "data": plain(data).strip()}
        cit["page"] = plain(page)
        if cit["data"] and not re.search(r"\w", cit["data"]):
            cit["data"] = ""
        return cit


# ---------------------------------------------------------------------------
# 3. Construction
# ---------------------------------------------------------------------------

def parse_role_name(txt):
    """« Jean Detz ca 1638-/1716 » -> (prénom, nom, naissance, décès)."""
    t = txt.strip().replace("–", "-")
    t = re.sub(r"\((\d[\d\s/.\-~]*)\)", r"\1", t).replace("~", "").strip()
    m = re.match(r"^(.*?)\s+(?:ca\s+)?(?:/?(\d{3,4})/?)?(?:-(?:/?(\d{3,4})/?)?)?"
                 r"(?:\.\.\d{3,4})?\s*$", t)
    name, b, d = t, None, None
    if m and (m.group(2) or m.group(3)):
        name, b, d = m.group(1), m.group(2), m.group(3)
    g, s = split_name(name)
    if not s:
        g, s = split_name_free(name)
    return g, s, (int(b) if b else None), (int(d) if d else None)


class ArbreBuilder:
    def __init__(self, tree, include_notes=True):
        self.t = tree
        self.b = Builder(tree, include_notes, free_names=True)
        self.include_notes = include_notes
        self.pending = []          # (personne, type, données) traités en fin de lecture
        self.unknown = []
        self.persons_info = {}     # id -> (personne, est_sosa)

    def current(self):
        return self.b.last[0] if self.b.last else None

    def run(self, blocks, known_titles):
        self.src = SourceReader(self.t, known_titles)
        for typ, data in blocks:
            if typ == "sosa":
                num, text = data
                self.b.on_sosa(num, person_text(text))
            elif typ == "marker":
                self.b.on_marker(plain(data))
            elif typ == "child":
                letter, text = data
                self.b.on_child(letter, person_text(text))
            elif typ in ("pnote", "psources", "event"):
                p = self.current()
                if p is not None:
                    self.pending.append((p, typ, data, self.b.last))
            elif typ == "implex":
                num, other = data
                q = self.t.by_sosa.get(other)
                if q is not None:
                    self.t.by_sosa[num] = q
                    q.other_sosas.append(num)
            elif typ == "unknown":
                self.unknown.append(data)
            if typ in ("sosa", "child") and self.b.last:
                pass
        # rattachement des sosas à leurs parents (comme l'ascendance classique)
        for num, p in list(self.t.by_sosa.items()):
            fa, mo = self.t.by_sosa.get(2 * num), self.t.by_sosa.get(2 * num + 1)
            if fa or mo:
                fam = self.t.family(fa, mo)
                if p not in fam.children:
                    self.t.add_child(fam, p)
        for p, typ, data, last in self.pending:
            if p not in self.t.persons:
                continue
            if typ == "pnote":
                self.on_pnote(p, data)
            elif typ == "psources":
                self.on_psources(p, data, last)
            elif typ == "event":
                self.on_event(p, *data)
        self.resolve_links()
        self.merge_duplicate_parents()

    def merge_duplicate_parents(self):
        merge_duplicate_parents(self.t)

    # -- notes de la personne ------------------------------------------------
    def on_pnote(self, p, text):
        t = plain(text)
        fam_part = None
        if "-- GEDCOM" in t:
            t, fam_part = t.split("-- GEDCOM", 1)
            t = t.strip()
        for m in re.finditer(r"_ETI\s*:?\s*(.+?)(?=\s+_[A-Z]{3,}\s*:|$)", t):
            lab = m.group(1).strip()
            if lab and lab not in getattr(p, "labels", []):
                p.labels = getattr(p, "labels", []) + [lab]
        t = re.sub(r"_ETI\s*:?\s*.+?(?=\s+_[A-Z]{3,}\s*:|$)", "", t).strip()
        m = re.match(r"^Relie avec\s*:\s*(.+?),\s*([^,]+?)\s*,\s*(.*)$", t)
        if m:
            p.pending_assos = getattr(p, "pending_assos", []) + [
                (m.group(1).strip(), m.group(2).strip(), m.group(3).strip())]
            t = ""
        if t and self.include_notes and t not in p.text_notes:
            p.text_notes.append(t)

    # -- sources propres à la personne ---------------------------------------
    def union_family(self, p, n, last):
        _, main_fams, extra, is_sosa = last if last else (p, [], [], False)
        for num, f in extra:
            if n is not None and num == n:
                return f
        if p.sosa:
            partner = self.t.by_sosa.get(p.sosa + 1 if p.sosa % 2 == 0 else p.sosa - 1) \
                if p.sosa > 1 else None
            for f in p.fams:
                if partner is not None and partner in (f.husb, f.wife):
                    return f
        idx = (n or 1) - 1
        if extra and 0 <= idx < len(extra):
            return extra[idx][1]
        return p.fams[0] if p.fams else None

    def on_psources(self, p, lines, last):
        # « naissance: …, union: …, décès, inhumation: … » : rubriques sur une ou plusieurs lignes
        text = "\n".join(lines)
        item_re = re.compile(rf"(?:^|,\s+|\n)(?P<k>(?:{SRC_KEY})(?:,\s*(?:{SRC_KEY}))*)\s*:\s*")
        marks = list(item_re.finditer(text))
        items = []
        for n_, m in enumerate(marks):
            end = marks[n_ + 1].start() if n_ + 1 < len(marks) else len(text)
            body = text[m.end():end].strip().strip(",").strip()
            items.append([m.group("k"), [li for li in body.split("\n") if li.strip()]])
        for keys, body in items:
            cit = self.src.citation(body)
            for k in re.split(r",\s*", keys):
                k = k.strip()
                tag = EVENT_TAGS.get(k)
                if tag in CORE_TAGS:
                    ev = p.event(tag)
                    if cit not in ev["sources"]:
                        ev["sources"].append(cit)
                elif k.startswith("union") or k == "mariage":
                    m = re.match(r"union(?: (\d+))?", k)
                    n_ = int(m.group(1)) if m and m.group(1) else None
                    f = self.union_family(p, n_, last)
                    if f is not None and cit not in f.sources:
                        f.sources.append(cit)
                else:
                    if ("SRC", cit) not in p.notes:
                        p.notes.append(("SRC", cit))

    # -- événements de la chronologie ----------------------------------------
    def on_event(self, p, date_txt, lines):
        header = lines[0]
        body = lines[1:]
        # type / lieu
        typ, place = header, None
        mh = re.match(r"^(?P<t>(?:Naissance|Baptême|Décès|Inhumation|Sépulture|Mariage|"
                      r"Contrat de mariage|Relation|Émancipation|Testament|Résidence|"
                      r"Recensement|Divorce|Fiançailles|Publication des bans|Evenement|"
                      r"Événement|Profession)(?:\s*\(avec [^)]*\))?)\s+-\s+(?P<p>.+)$", header)
        segs = header.split(" - ")
        if mh:
            typ, place = mh.group("t").strip(), mh.group("p").strip()
        elif len(segs) >= 2 and "," in segs[-1]:
            place = segs[-1].strip()
            typ = " - ".join(segs[:-1]).strip()
        avec = None
        m = re.search(r"\s*\(avec (.+?)\)\s*$", typ)
        if m:
            avec = m.group(1).strip()
            typ = typ[:m.start()].strip()
        types = [typ]
        # sous-type d'un acte notarié (« Vente », « Echange »…)
        if typ.lower() == "notarial act" and body and len(body[0].split()) <= 5 \
                and not re.search(r"[.:;]$", body[0].strip()) \
                and not body[0].startswith("Sources") and not ROLE_RE.match(body[0]):
            types.append(body[0].strip())
            body = body[1:]
        # description, participants, sources
        desc, roles, src = [], [], []
        k = 0
        while k < len(body) and not body[k].startswith("Sources"):
            mr = ROLE_RE.match(body[k].strip())
            if mr:
                roles.append((mr.group(1), mr.group(2)))
            elif roles and not body[k].startswith("Sources"):
                # texte après les participants : on le garde en description
                desc.append(body[k])
            else:
                desc.append(body[k])
            k += 1
        src = body[k:]
        notes = []
        d = plain(join_text(desc))
        if d:
            notes.append(d)
        wit = [plain(w) for r_, w in roles if not r_.lower().startswith("mentionn")]
        ment = [plain(w) for r_, w in roles if r_.lower().startswith("mentionn")]
        if wit or ment:
            txt = ""
            if wit:
                txt = "Témoins:\n" + "\n".join(wit)
            if ment:
                txt += ("\n" if txt else "") + "Mentionnés:\n" + "\n".join(ment)
            notes.append(txt)
        cits = []
        if src:
            for item in self.src.items(src):
                cits.append(self.src.citation(item))
        date = fr_date_to_ged(date_txt) if date_txt else None
        place_c = convert_place(place, self.t.place_mode) if place else None
        low = typ.lower()
        ev = {"tag": None, "types": [], "date": date, "place": place_c, "sources": cits,
              "notes": notes, "roles": roles}
        fam_tag = FAMILY_TAGS.get(low)
        if avec or fam_tag:
            fam = self.find_family(p, avec)
            if fam is not None:
                self.add_family_event(fam, fam_tag or "EVEN", ev,
                                      [] if fam_tag else [t for t in types if t.lower() not in ("evenement", "événement")])
                self.propagate(ev, p, types, fam_tag)
                return
        tag = EVENT_TAGS.get(low)
        if tag in CORE_TAGS:
            core = p.event(tag)
            if date and not core["date"]:
                core["date"] = date
            if place_c and not core["place"]:
                core["place"] = place_c
            self.add_cits(core["sources"], cits)
            if notes:
                core.setdefault("notes", [])
                for n_ in notes:
                    if n_ not in core["notes"]:
                        core["notes"].append(n_)
            return
        if tag is None:
            tag = "EVEN"
        ev["tag"] = tag
        ev["types"] = [t for t in types if t.lower() not in ("evenement", "événement")] \
            if tag == "EVEN" else types[1:]
        self.add_person_event(p, ev)
        self.propagate(ev, p, types, None)

    @staticmethod
    def same_event(a, b):
        """Même événement : même type, date, lieu et mêmes références de sources."""
        def refs(e):
            return [(c.get("sid"), c.get("page")) if isinstance(c, dict) else c
                    for c in e.get("sources", [])]
        ra, rb = refs(a), refs(b)
        return (a["tag"] == b["tag"] and a.get("date") == b.get("date")
                and a.get("types") == b.get("types") and a.get("place") == b.get("place")
                and (set(rb) <= set(ra) or set(ra) <= set(rb)))

    @staticmethod
    def add_cits(dst, cits):
        have = {(c.get("sid"), c.get("page")) if isinstance(c, dict) else c for c in dst}
        for c in cits:
            k = (c.get("sid"), c.get("page")) if isinstance(c, dict) else c
            if k not in have:
                dst.append(c)
                have.add(k)

    def add_person_event(self, p, ev):
        for o in p.extra_events:
            if isinstance(o, dict) and self.same_event(o, ev):
                self.add_cits(o["sources"], ev["sources"])
                for n_ in ev["notes"]:
                    if n_ not in o["notes"]:
                        o["notes"].append(n_)
                return o
        e = dict(ev)
        e["sources"] = list(ev["sources"])
        e["notes"] = list(ev["notes"])
        p.extra_events.append(e)
        return e

    def add_family_event(self, fam, tag, ev, types):
        if tag == "MARR":
            fam.kind = fam.kind or "MARR"
            if ev["date"] and not fam.date:
                fam.date = ev["date"]
            if ev["place"] and not fam.place:
                fam.place = ev["place"]
            self.add_cits(fam.sources, ev["sources"])
            m = fam.events.setdefault("MARR", {"date": None, "place": None, "sources": [],
                                               "notes": []})
            for n_ in ev["notes"]:
                if n_ not in m["notes"]:
                    m["notes"].append(n_)
            return
        if tag == "MARC" and fam.marc is None:
            fam.marc = (ev["date"], ev["place"])
            m = fam.events.setdefault("MARC", {"date": None, "place": None, "sources": [],
                                               "notes": []})
            m["sources"] += [c for c in ev["sources"] if c not in m["sources"]]
            m["notes"] += [n_ for n_ in ev["notes"] if n_ not in m["notes"]]
            return
        if not hasattr(fam, "extra_events"):
            fam.extra_events = []
        e = dict(ev, tag=tag, types=types)
        for o in fam.extra_events:
            if self.same_event(o, e):
                self.add_cits(o["sources"], e["sources"])
                o["notes"] += [n_ for n_ in e["notes"] if n_ not in o["notes"]]
                return
        e["sources"], e["notes"] = list(ev["sources"]), list(ev["notes"])
        fam.extra_events.append(e)

    def find_family(self, p, avec):
        if not p.fams:
            return None
        if not avec:
            return p.fams[0]
        g, s, _, _ = parse_role_name(avec)
        for f in p.fams:
            sp = f.wife if f.husb is p else f.husb
            if sp is not None and norm(sp.given) == norm(g) and norm(sp.surname) == norm(s):
                return f
        for f in p.fams:
            sp = f.wife if f.husb is p else f.husb
            if sp is not None and norm(sp.given).split(" ")[0] == norm(g).split(" ")[0]:
                return f
        return None

    def find_person(self, txt):
        g, s, b, d = parse_role_name(txt)
        cands = [q for q in self.t.persons
                 if norm(q.given) == norm(g) and norm(q.surname) == norm(s)]
        if b or d:
            def ok(q):
                by = q.birth_year() or year_of((q.events.get("CHR") or {}).get("date"))
                dy = year_of((q.events.get("DEAT") or {}).get("date"))
                return (not b or not by or by == b) and (not d or not dy or dy == d)
            cands = [q for q in cands if ok(q)]
        return cands[0] if len(cands) == 1 else None

    def propagate(self, ev, owner, types, fam_tag):
        """Événement partagé : on le reporte sur les participants présents dans l'arbre
        (sauf les simples mentions)."""
        for role, who in ev.get("roles", []):
            if role.lower().startswith("mentionn"):
                continue
            q = self.find_person(who)
            if q is None or q is owner:
                continue
            e = dict(ev)
            e["tag"] = ev["tag"] or "EVEN"
            if ev["tag"] is None:
                e["types"] = [t for t in types if t.lower() not in ("evenement", "événement")]
            self.add_person_event(q, e)

    def resolve_links(self):
        for p in self.t.persons:
            for who, rela, note in getattr(p, "pending_assos", []):
                q = self.find_person(who)
                if q is not None:
                    p.assos = getattr(p, "assos", []) + [(q, rela, note)]
                elif self.include_notes:
                    p.text_notes.append(f"Relié avec {who} ({rela}) {note}".strip())
            for e in p.extra_events:
                if isinstance(e, dict):
                    e.pop("roles", None)


# ---------------------------------------------------------------------------
# 4. Point d'entrée
# ---------------------------------------------------------------------------

def detect(pdf_path):
    """Vrai si le PDF est une page « Arbre » à sources Heredis structurées (chronologie en
    deux colonnes, « Sources: Titre - Type - Dépôt – Cote – Support », notes de citation).
    Les pages sans ces sources détaillées restent traitées par pdf_ascendance."""
    try:
        lines = document_lines(pdf_path)
    except Exception:
        return False
    labels = structured = 0
    for r in lines[:3000]:
        t = r["text"].strip()
        if r["x"] < 115 and is_label(t) and t.endswith(":"):
            labels += 1
        if t == "Note" or SEP_RE.match(t) or (t.startswith("Sources:") and "\u2013" in t):
            structured += 1
    return labels >= 3 and structured >= 3


def convert(pdf_path, place_mode="heredis", include_notes=True):
    lines = document_lines(pdf_path)
    title, blocks = stream(lines)
    if not any(t == "sosa" for t, _ in blocks):
        raise ValueError("Aucun individu numéroté (Sosa) trouvé dans cette page d'arbre.")
    known = set()
    for r in lines:
        m = re.match(r"^Sources\s*:\s*(.+?)\s+-\s", r["text"])
        if m:
            known.add(m.group(1).strip())
    tree = Tree(place_mode)
    tree.master_source = False
    tree.religious_before_1793 = True
    ab = ArbreBuilder(tree, include_notes)
    ab.run(blocks, known)
    sexes = infer_sexes(tree)
    ged = build_gedcom(tree, title, None, place_mode)
    stats = {"individus": len(tree.persons),
             "familles": len([f for f in tree.families if f.husb or f.wife]),
             "sources": len(tree.sources) + len(tree.source_records), "titre": title or "",
             "sexes_deduits": sexes}
    return ged, stats, ab.unknown + ab.b.unknown
