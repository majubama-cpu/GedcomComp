# -*- coding: utf-8 -*-
"""
pdf_descendance.py — convertit un export PDF Geneanet « Descendants de … »
(arborescence indentée) en GEDCOM 5.5.1.

Structure reconnue (chaque génération est décalée vers la droite) :
    Prénom NOM, né …, décédé …, profession.
       Note : …                      (notes, chronologie, témoins…)
       Sources : naissance: …, union 1: …
    Marié le …, lieu, avec Prénom NOM, né …   (ou « Avec … », « Relation avec … »)
       Note : … / Sources : …        (du conjoint)
    (témoins: …)                     (note de l'union)
    ... dont :
              Enfant 1 …
              Enfant 2 …
"""

import re
from difflib import SequenceMatcher

from prenoms import infer_sexes, is_first_name
from chronologie import apply_timeline
from gedcom_tools import phon
from geneanet_common import (split_struct_sources, 
    NAME_PARTICLES, UNION_RE, add_citation, Tree, apply_union_event, build_gedcom, expand_source_pieces, norm, convert_place, fr_date_to_ged, join_lines, parse_core,
    pdf_positioned_lines, split_name,
)

PERSON_TAIL = re.compile(r"^(?:\.?$|,\s(?:née?|né\(e\)|décédée?|décédé\(e\)|baptisée?|baptisé\(e\)|inhumée?|inhumé\(e\))(?:\b|(?<=\))|$)|,\s[^,]+ ,\s)")
UNION_START = re.compile(r"^(?:Mariée?|Relation|Avec|Contrat de mariage)\b")
DONT_RE = re.compile(r"^(?:\.\.\. )?dont ?:\s*$|^\.\.\. dont ?:")
FAMNOTE_RE = re.compile(r"^\((?:\s|t[ée]moins?\b|https?://|.*\)\s*\.?\s*$)", re.I)
NOT_PERSON = re.compile(r"^(?:Mariée?|Relation|Avec|Note|Sources?|Témoin|Mentionnée?|Déclarant|Total)\b")
TIMELINE_RE = re.compile(
    r"^((?:vers |avant |après |en )?(?:\d{1,2}(?:er)? [a-zéèêûôîç]+ )?\d{4}) : ([A-Za-zÀ-ÿ ]+?)"
    r"(?: \(avec [^)]*\))?(?: - (.+))?$")
SRC_KEY = r"(?:naissance|baptême|décès|inhumation|union(?: \d+)?|profession|personne|famille)"
SRC_HEAD = re.compile(rf"(?:^|,\s+)((?:{SRC_KEY})(?:,\s*{SRC_KEY})*):\s*")
TOL = 8   # tolérance d'indentation, en points (les générations sont espacées d'environ 25 pt)
MASKED_RE = re.compile(r"^Personne masquée(?:\.|\s+dont\s?:)?$")
DONT_END_RE = re.compile(r"\s*\bdont\s?:\s*$")
FREE_TOKEN = re.compile(r"^(?:[A-ZÀ-Ý(][\w'’().\-]*|d'[A-ZÀ-Ý][\w'’\-]*|"
                        r"de|du|des|la|le|les|van|von|der|den|di|da|del|dit|dite|y)$")
STRONG_TAIL = re.compile(r"^,\s(?:né\(e\)|décédé\(e\)|baptisé\(e\)|inhumé\(e\)|née?|décédée?|baptisée?|inhumée?)(?:\b|(?<=\))|$)")


def person_start_strength(t, free=False):
    """0 : pas un début de personne ; 1 : début possible (« Nom. ») ; 2 : début certain."""
    if MASKED_RE.match(t):
        return 2
    if NOT_PERSON.match(t) or ":" in t.split(",")[0].replace("dont :", ""):
        return 0
    t2 = DONT_END_RE.sub(".", t)
    m = re.match(r"^([^,]+?)(?=,\s|\.$|$)", t2)
    if not m:
        return 0
    name = m.group(1).rstrip(".").strip()
    tail = t2[len(m.group(1)):]
    if len(name) > 80:
        return 0
    given, surname = split_name(name)
    if surname and given:                       # NOM en capitales : style classique
        return 2 if PERSON_TAIL.match(tail) else 0
    if not free:
        return 0
    toks = name.split()
    if re.search(r"\d", name):
        return 0
    if STRONG_TAIL.match(tail):
        # « Marie, née le … », « Cécile grenier, née … », « (Ondoyé), né(e) … »
        if re.match(r"^[A-ZÀ-Ý(?]", name) and all(re.match(r"^[\w'’().?\-\"“”]+$", x) for x in toks):
            return 2
        return 0
    if len(toks) == 1 and is_first_name(toks[0]) and re.match(r"^\.?$", tail):
        return 1                               # « Arthur. » : enfant cité par son seul prénom
    if len(toks) < 2 or not all(FREE_TOKEN.match(x) for x in toks):
        return 0
    if re.match(r"^\.?$", tail) or re.match(r"^,\s[^,]+ ,\s", tail):
        return 1
    return 0


def is_person_start(t, free=False):
    return person_start_strength(t, free) > 0


def timeline_date(s):
    s = s.strip()
    if re.match(r"^\d{1,2}(?:er)? [a-zéèêûôîç]+ \d{4}$", s):
        return fr_date_to_ged("le " + s)
    if re.match(r"^\d{4}$", s):
        return s
    return fr_date_to_ged(s)


class Ctx:
    def __init__(self, indent, person):
        self.indent = indent
        self.person = person
        self.fam = None
        self.unions = []
        self.dont = False
        self.child_indent = None


class DescBuilder:
    def __init__(self, tree, include_notes=True, free_names=False):
        self.t = tree
        self.include_notes = include_notes
        self.free = free_names
        self.stack = []
        self.open = None           # phrase en cours : [type, indent, [lignes], ctx, famille parente]
        self.annexes = []          # [(sujet, ("person", ctx) | ("spouse", fam), [lignes])]
        self.unknown = []

    # ------------------------------------------------------------------
    def find_ctx(self, indent):
        for k in range(len(self.stack) - 1, -1, -1):
            if abs(self.stack[k].indent - indent) <= TOL:
                return k
        return None

    def start_annex(self, subject, info):
        self.annexes.append((subject, info, []))

    def add_annex(self, text):
        if not self.annexes:
            return
        self.annexes[-1][2].append(text)

    # ------------------------------------------------------------------
    def open_complete(self):
        """La phrase en cours est-elle terminée (point final ou « dont : ») ?"""
        if not self.open:
            return True
        last = self.open[2][-1].rstrip()
        return last.endswith(".") or last.endswith(":")

    def feed(self, indent, t):
        if not t:
            self.close_open()
            return
        strength = person_start_strength(t, self.free)
        if strength and not self.open_complete():
            if strength == 1:
                strength = 0                   # « Nova Scotia. » : suite de la phrase
            elif self.free:
                first = re.match(r"^([^,]+?)(?=,\s)", t)
                word = first.group(1).strip().split() if first else []
                if not word or not is_first_name(word[0]):
                    strength = 0               # « Canada, inhumée … », « United States, … »
        if self.open and abs(indent - self.open[1]) <= TOL and \
                re.search(r"(?:\bavec|,)\s*$", self.open[2][-1]):
            self.open[2].append(t)             # phrase coupée après « avec » ou une virgule
            return
        is_start = (DONT_END_RE.search(t) and t.startswith("...")) or DONT_RE.match(t) \
            or UNION_START.match(t) or FAMNOTE_RE.match(t) or strength \
            or t.startswith("Note") or t.startswith("Sources")
        if self.open and abs(indent - self.open[1]) <= TOL and not is_start:
            self.open[2].append(t)
            return
        self.close_open()

        if DONT_RE.match(t):
            k = self.find_ctx(indent)
            if k is None:
                self.add_annex(t)
                return
            del self.stack[k + 1:]
            self.open_children(self.stack[k])
            return
        if UNION_START.match(t) or FAMNOTE_RE.match(t):
            k = self.find_ctx(indent)
            if k is not None:
                del self.stack[k + 1:]
                kind = "union" if UNION_START.match(t) else "famnote"
                self.open = [kind, indent, [t], self.stack[k], None]
                return
        if strength:
            parent = self.place_person(indent)
            if parent is not False:
                self.open = ["person", indent, [t], None, parent]
                return
        self.add_annex(t)

    def open_children(self, ctx):
        ctx.dont = True
        ctx.child_indent = None
        if ctx.fam is None:
            p = ctx.person
            ctx.fam = self.t.family(p if p.sex != "F" else None, p if p.sex == "F" else None)

    def place_person(self, indent):
        """Retourne le Ctx parent (None pour la racine) ou False si la ligne est une annexe."""
        if not self.stack:
            return None
        for k in range(len(self.stack) - 1, -1, -1):
            ctx = self.stack[k]
            if ctx.dont and ctx.child_indent is not None and abs(indent - ctx.child_indent) <= TOL:
                del self.stack[k + 1:]
                return ctx
            if ctx.dont and ctx.child_indent is None and indent > ctx.indent + TOL + 2:
                del self.stack[k + 1:]
                ctx.child_indent = indent
                return ctx
            if indent > ctx.indent + TOL:
                return False          # plus à droite que la personne courante : texte annexe
        return False

    def close_open(self):
        if not self.open:
            return
        kind, indent, parts, ctx, parent = self.open
        self.open = None
        text = join_lines(parts)
        ends_dont = bool(DONT_END_RE.search(text))
        if ends_dont:
            text = DONT_END_RE.sub("", text).rstrip(" ,") + "."
        if kind == "person":
            self.add_person(indent, text, parent)
            if ends_dont:
                self.open_children(self.stack[-1])
        elif kind == "union":
            self.add_union(ctx, text)
            if ends_dont:
                self.open_children(ctx)
        elif kind == "famnote":
            note = text.rstrip(". ").strip("()").strip()
            # « (témoins: ) » vide : rien à noter
            if ctx.fam is not None and self.include_notes and \
                    not re.match(r"^témoins?\s*:\s*$", note):
                ctx.fam.text_notes.append(note)
            if ends_dont:
                self.open_children(ctx)

    # ------------------------------------------------------------------
    def make_person(self, core, sex_default="U"):
        p = self.t.new_person()
        p.given, p.surname = core["given"], core["surname"]
        p.given, nick = clean_given(p.given)
        if nick:
            core.setdefault("nicks", []).append(nick)
        p.sex = core["sex"] if core["sex"] != "U" else sex_default
        p.titles = list(core["titles"])
        p.occus = list(core["occus"])
        p.nicks = list(core.get("nicks", []))
        p.alt_surnames = list(core.get("alt_surnames", []))
        for tag, date, place in core["events"]:
            ev = p.event(tag)
            if date and not ev["date"]:
                ev["date"] = fr_date_to_ged(date)
            if place and not ev["place"]:
                ev["place"] = convert_place(place, self.t.place_mode)
        same = self.t.find_same(p)
        if same is not None and same is not p:
            return self.t.merge_into(same, p)
        self.t.register(p)
        return p

    @staticmethod
    def masked_core(sex="U"):
        return {"given": "Personne masquée", "surname": "", "titles": [], "events": [],
                "occus": [], "parents": None, "voir": None, "sosa_parents": None, "sex": sex}

    def fix_child_name(self, core, parent):
        """Enfant écrit sans nom (« Marie », « Euchariste Evariste ») : il prend le nom du père
        (à défaut de la mère). Si le nom du père figure dans le nom (« Marie Rivard-Loranger »,
        « Marie Olivine Tousignant Dit Lapointe »), le découpage se fait à cet endroit."""
        fam = parent.fam
        if fam is None:
            return
        father = fam.husb if fam.husb is not None and fam.husb.given != "Personne masquée" else None
        family_name = father.surname if father else (fam.wife.surname if fam.wife else "")
        name = re.sub(r"\s+", " ", core.get("name", "")).strip()
        if not name or not family_name or split_name(name)[1]:
            return                                  # NOM en capitales : déjà découpé
        toks = name.split()
        fam_parts = [x for x in re.split(r"[\s\-]+", family_name) if len(x) > 2]
        fam_keys = {phon(x) for x in fam_parts}

        def close(word):                  # même nom, à l'orthographe près (Rumbolt / Rumboldt)
            return phon(word) in fam_keys or any(
                SequenceMatcher(None, norm(word), norm(f)).ratio() >= 0.8 for f in fam_parts)

        for j in range(1, len(toks)):
            parts = [x for x in re.split(r"-", toks[j].strip("()\"“”")) if x]
            if any(close(p) for p in parts):
                while j > 1 and toks[j - 1].lower().strip(".") in NAME_PARTICLES:
                    j -= 1                     # « Mc Lean », « de La Fontaine »
                core["given"], core["surname"] = " ".join(toks[:j]), " ".join(toks[j:])
                return
        if father is None and len(toks) > 1 and not is_first_name(toks[-1]):
            return                     # père inconnu : on garde le nom écrit (« Henri Lebine Maillet »)
        core["given"], core["surname"] = name, family_name

    def add_person(self, indent, text, parent):
        if MASKED_RE.match(text):
            p = self.make_person(self.masked_core())
            p.text_notes.append("Personne masquée sur Geneanet (personne vivante ou protégée).")
        else:
            core = parse_core(text, self.free)
            if self.free and parent is not None:
                self.fix_child_name(core, parent)
            p = self.make_person(core)
        ctx = Ctx(indent, p)
        if parent is not None and parent.fam is not None:
            self.t.add_child(parent.fam, p)
        self.stack.append(ctx)
        self.start_annex(p, ("person", ctx))

    def add_union(self, ctx, text):
        person = ctx.person
        # « … France ( Témoins : Paul Danzé 42 ans … ) . » collé à la fin de l'union
        mw = re.search(r"\s*\(\s*(T[ée]moins?\b[^()]*)\)\s*\.?\s*$", text)
        fam_note = None
        if mw:
            fam_note = re.sub(r"\s+", " ", mw.group(1)).strip()
            text = text[:mw.start()]
        m = UNION_RE.match(text.rstrip(". "))
        if not m:
            self.unknown.append("union : " + text[:120])
            return
        kw = m.group("kw")
        if person.sex == "U" and kw in ("Marié", "Mariée"):
            person.sex = "F" if kw == "Mariée" else "M"
        if re.match(r"^(?:X|\?)(?: (?:X|\?))?\.?$", m.group("spouse").strip()):
            sp_core = {"given": "", "surname": "", "events": [], "sex": "U", "titles": [],
                       "occus": [], "parents": None}
        elif MASKED_RE.match(m.group("spouse").strip()):
            sp_core = self.masked_core()
        else:
            sp_core = parse_core(m.group("spouse"), self.free)
        if sp_core["sex"] == "U":
            sp_core["sex"] = {"M": "F", "F": "M"}.get(person.sex, "U")
        spouse = None
        if not (sp_core["given"] in ("", "?") and sp_core["surname"] in ("", "?")
                and not sp_core["events"]):
            spouse = self.make_person(sp_core, sp_core["sex"])
            if sp_core["given"] == "Personne masquée" and not sp_core["surname"]:
                spouse.text_notes.append("Personne masquée sur Geneanet (personne vivante ou protégée).")
        if spouse is not None:
            fam = self.t.couple(person, spouse)
        else:
            fam = self.t.family(person if person.sex != "F" else None,
                                person if person.sex == "F" else None, create=True)
        apply_union_event(fam, kw, m.group("date"), m.group("place"), self.t.place_mode)
        if fam_note and self.include_notes:
            fam.text_notes.append(fam_note)
        ctx.fam = fam
        ctx.unions.append(fam)
        ctx.dont = False
        ctx.child_indent = None
        if spouse is not None:
            self.start_annex(spouse, ("spouse", fam))
        else:
            self.start_annex(person, ("person", ctx))

    # ------------------------------------------------------------------
    def finish(self):
        self.close_open()
        for subject, info, lines in self.annexes:
            if subject not in self.t.persons:
                continue
            self.process_annex(subject, info, lines)

    def process_annex(self, person, info, lines):
        if not lines:
            return
        src_idx = next((k for k, l in enumerate(lines) if l.startswith("Sources :")), None)
        note_lines = lines if src_idx is None else lines[:src_idx]
        src_lines = [] if src_idx is None else lines[src_idx:]
        # notes et chronologie
        clean = []
        for l in note_lines:
            if l.startswith("Note :"):
                l = l[len("Note :"):].strip()
                if not l:
                    continue
            clean.append(l)
        # chronologie -> événements sourcés ; le reste reste en note
        clean = apply_timeline(self.t, person, clean)
        kept = []
        for l in clean:
            m = re.match(r"^Nom Pr[ée]fixe\s*:\s*(.+)$", l)
            if m:
                person.npfx = m.group(1).strip()          # « Madame », « Monsieur »
                continue
            m = re.match(r"^Profession\s*:\s*(.+)$", l)
            if m and m.group(1).strip() in person.occus:
                continue                                  # déjà en OCCU
            kept.append(l)
        clean = kept
        if clean and self.include_notes:
            note = "\n".join(clean).strip()
            if note and note not in person.text_notes:
                person.text_notes.append(note)
        # sources
        if src_lines:
            text = "\n".join(src_lines)[len("Sources :"):].strip()
            hits = list(SRC_HEAD.finditer(text))
            if not hits:
                self.unknown.append("sources : " + text[:80])
            for k, h in enumerate(hits):
                end = hits[k + 1].start() if k + 1 < len(hits) else len(text)
                body = re.sub(r"^-\s*", "", text[h.end():end].strip()).strip(" ,")
                if not body:
                    continue
                pieces = [x.strip(" ,\n") for x in
                          re.split(r"\n-\s+(?=\d{4} \S|Geneanet\b|&)", body) if x.strip(" ,\n")]
                for piece in pieces:
                    for st in split_struct_sources(piece):
                        for sub in expand_source_pieces(st):
                            self.cite(person, info, h.group(1), sub)

    def cite(self, person, info, keys, piece):
        for k in re.split(r",\s*", keys):
            k = k.strip()
            if k in ("naissance", "baptême", "décès", "inhumation"):
                tag = {"naissance": "BIRT", "baptême": "CHR", "décès": "DEAT",
                       "inhumation": "BURI"}[k]
                ev = person.event(tag)
                cit, _ = self.t.citation(piece, tag, ev["date"], ev["place"])
                add_citation(ev["sources"], cit)
            elif k.startswith("union"):
                m = re.match(r"union(?: (\d+))?", k)
                n = int(m.group(1)) if m.group(1) else 1
                if info[0] == "spouse":
                    fam = info[1]
                else:
                    unions = info[1].unions
                    fam = unions[n - 1] if 0 < n <= len(unions) else (unions[0] if unions else None)
                if fam is not None:
                    cit, _ = self.t.citation(piece, "MARR", fam.date, fam.place)
                    add_citation(fam.sources, cit)
            else:
                cit, _ = self.t.citation(piece, None, None, None)
                if cit is not None and ("SRC", cit) not in person.notes:
                    person.notes.append(("SRC", cit))


def detect_free_names(lines):
    """Vrai si les noms ne sont pas écrits en capitales (style de certains arbres Geneanet)."""
    for _, t in lines:
        if not t or t.startswith("Descendants de") or t.startswith("Jusqu"):
            continue
        t = re.sub(r"(?<=\w) \*(?= |$)", "", t)
        m = re.match(r"^([^,]+?)(?=,\s|\.$|$)", t)
        name = m.group(1).rstrip(".") if m else ""
        return not split_name(name)[1]
    return False


def clean_given(given):
    """« Judicaêl (Julien) -clet » -> (« Judicaêl-Clet », « Julien ») ;
    « Marie -Catherine », « Jean - Yves » -> « Marie-Catherine », « Jean-Yves »."""
    nick = None
    m = re.search(r"\s*\(([^()]+)\)\s*", given or "")
    if m:
        nick = m.group(1).strip()
        given = (given[:m.start()] + " " + given[m.end():]).strip()
    given = re.sub(r"\s*-\s*", "-", given or "")
    given = re.sub(r"-([a-zàâäéèêëîïôöûüç])", lambda x: "-" + x.group(1).upper(), given)
    return re.sub(r"\s+", " ", given).strip(), nick


INLINE_UNION = re.compile(r"(?<=[.)])\s+(?=(?:Mariée?|Relation|Contrat de mariage)(?:\s|$))")


def split_inline_unions(lines):
    """« … décédé. Marié le 3 février 1825, … avec X » sur une même ligne : l'union est
    remise sur sa propre ligne, comme dans la mise en page habituelle."""
    out = []
    for indent, t in lines:
        # « Jacques Christophe * ÉVRARD » : astérisque Geneanet devant le nom, retirée
        t = re.sub(r"(?<=\w) \*(?= |$)", "", t or "")
        parts = INLINE_UNION.split(t) if t and not t.startswith(("Note", "Sources")) else [t]
        for k, p in enumerate(parts):
            out.append((indent, p.strip() if k else p.rstrip()))
    return out


def convert(pdf_path, place_mode="heredis", include_notes=True):
    """PDF de descendance -> (texte GEDCOM, statistiques, passages non reconnus)."""
    lines, footer = pdf_positioned_lines(pdf_path)
    title = next((re.sub(r"(?<=\w) \*(?= |$)", "", t) for _, t in lines if t.startswith("Descendants de")), None)
    tree = Tree(place_mode)
    free = detect_free_names(lines)
    b = DescBuilder(tree, include_notes, free)
    started = False
    for indent, t in split_inline_unions(lines):
        if not started:
            # on saute l'en-tête (« Descendants de … », « Jusqu'à la … génération »)
            if t.startswith("Descendants de") or t.startswith("Jusqu'à") or not t:
                continue
            started = True
        if t.startswith("Total:") or (t == "." and b.open is None):
            continue                        # « Total: 8 personnes … » en fin de document
        b.feed(indent, t)
    b.finish()
    sexes = infer_sexes(tree)
    if not tree.persons:
        raise ValueError("Aucun individu trouvé : ce PDF n'est pas une descendance Geneanet, "
                         "ou sa mise en page n'est pas reconnue.")
    ged = build_gedcom(tree, title, footer, place_mode)
    stats = {"individus": len(tree.persons),
             "familles": len([f for f in tree.families if f.husb or f.wife]),
             "sources": len(tree.sources) + len(tree.source_records), "titre": title or "", "sexes_deduits": sexes}
    return ged, stats, b.unknown
