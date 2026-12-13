# -*- coding: utf-8 -*-
"""
pdf_ascendance.py — convertit un export PDF Geneanet « Ascendants de … »
(liste numérotée Sosa avec frères et sœurs) en GEDCOM 5.5.1.
"""

import re

from prenoms import infer_sexes
from chronologie import apply_timeline, gedcom_fragments
from geneanet_common import (
    DATE_RE_TXT, UNION_RE, UNION_SPLIT, Tree, apply_union_event, build_gedcom, convert_place,
    expand_source_pieces, norm,
    fr_date_to_ged, join_lines, parse_core, pdf_to_lines, short_dates, split_name,
    split_name_free, merge_duplicate_parents, MONTH_ALT, add_citation,
    split_parents,
)

# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 2. Découpage en blocs
# ---------------------------------------------------------------------------

GEN_RE = re.compile(r"^Génération (\d+)$")
SOSA_RE = re.compile(r"^(\d{1,3}(?: \d{3})*) ([A-ZÀ-Ý?].*)$")
CHILD_RE = re.compile(r"^([a-z]{1,2})\. (\S.*)$")
IMPLEX_RE = re.compile(r"^(\d{1,3}(?: \d{3})*): voir (\d{1,3}(?: \d{3})*)\.?$")


NOTE_LINE = re.compile(r"^(?:Note :|--- : |(?:vers |avant |après |en |le )?(?:\d{1,2}(?:er)? "
                       rf"[a-zéèêûôîç.]+ |(?:{MONTH_ALT}) )?\d{{4}} : [A-ZÀ-Ý])")


def is_structural(t):
    """Début de bloc : génération, sosa, enfant, ligne « … »."""
    return bool(GEN_RE.match(t) or t.startswith("...") or CHILD_RE.match(t)
                or SOSA_RE.match(t) or IMPLEX_RE.match(t))


def segment(lines):
    """Retourne une liste de blocs : (type, données)."""
    blocks = []
    gen = 0
    i, n = 0, len(lines)

    def sosa_ok(num):
        return gen > 0 and 2 ** (gen - 1) <= num < 2 ** gen

    while i < n:
        ind, t = lines[i]
        if not t:
            i += 1
            continue
        if t.startswith("Sources :"):
            s_lines = []
            first = t[len("Sources :"):].strip()
            if first:
                s_lines.append(first)
            src_ind = ind
            i += 1
            while i < n:
                ind2, t2 = lines[i]
                if t2:
                    if ind2 < 3 and (ind2 < src_ind or is_structural(t2)):
                        break
                    if t2.startswith("Note :") or t2.startswith("Sources :"):
                        break
                else:
                    nxt = next(((a, b) for a, b in lines[i + 1:] if b), None)
                    if nxt is None or nxt[0] < max(3, src_ind) or is_structural(nxt[1]):
                        break
                s_lines.append(t2)
                i += 1
            while s_lines and not s_lines[-1]:
                s_lines.pop()
            blocks.append(("sources", s_lines))
            continue
        if t.startswith("Note :") or t == "Note" or (ind >= 3 and NOTE_LINE.match(t)):
            n_lines = []
            first = t[len("Note :"):].strip() if t.startswith("Note") else t
            if first:
                n_lines.append(first)
            ind = min(ind, 3)
            i += 1
            while i < n:
                ind2, t2 = lines[i]
                if t2 and (ind2 < max(2, ind) or is_structural(t2) or t2.startswith("Sources :")
                           or t2.startswith("Note :")):
                    break
                n_lines.append(t2)
                i += 1
            while n_lines and not n_lines[-1]:
                n_lines.pop()
            blocks.append(("note", [x for x in n_lines if x]))
            continue
        m = GEN_RE.match(t)
        if m and ind <= 2:
            gen = int(m.group(1))
            blocks.append(("gen", gen))
            i += 1
            continue
        if ind <= 2 and t.startswith("..."):
            parts = [t]
            i += 1
            while not re.search(r"(\.\.\.|:)$", parts[-1]) and i < n and lines[i][1]:
                parts.append(lines[i][1])
                i += 1
            blocks.append(("marker", join_lines(parts)))
            continue
        m = IMPLEX_RE.match(t)
        if m and ind <= 2:
            blocks.append(("implex", (int(m.group(1).replace(" ", "")),
                                      int(m.group(2).replace(" ", "")))))
            i += 1
            continue
        m = CHILD_RE.match(t)
        if m and ind <= 4:                # « i. », « j. » : lettre étroite, un peu décalée
            parts = [m.group(2)]
            i += 1
            while i < n:
                ind2, t2 = lines[i]
                if not t2 or ind2 < 3 or t2.startswith("Sources :") or NOTE_LINE.match(t2) \
                        or (ind2 <= 4 and CHILD_RE.match(t2)):
                    break
                parts.append(t2)
                i += 1
            blocks.append(("child", (m.group(1), join_lines(parts))))
            continue
        m = SOSA_RE.match(t)
        if m and ind <= 2 and sosa_ok(int(m.group(1).replace(" ", ""))):
            parts = [m.group(2)]
            num = int(m.group(1).replace(" ", ""))
            i += 1
            while i < n:
                ind2, t2 = lines[i]
                if not t2 or ind2 > 2:
                    break
                if t2.startswith("...") or GEN_RE.match(t2) or CHILD_RE.match(t2):
                    break
                m2 = SOSA_RE.match(t2)
                if m2 and parts[-1].endswith(".") and sosa_ok(int(m2.group(1).replace(" ", ""))):
                    break
                parts.append(t2)
                i += 1
            blocks.append(("sosa", (num, join_lines(parts))))
            continue
        # Ligne orpheline en retrait (texte de note sans en-tête) : bloc de note
        if ind >= 3:
            n_lines = [t]
            i += 1
            while i < n:
                ind2, t2 = lines[i]
                if t2 and (ind2 < 3 or is_structural(t2) or t2.startswith("Sources :")
                           or t2.startswith("Note :")):
                    break
                n_lines.append(t2)
                i += 1
            blocks.append(("note", [x for x in n_lines if x]))
            continue
        # Ligne orpheline : on la rattache au bloc précédent
        if blocks and blocks[-1][0] in ("sosa", "child"):
            typ, (k, txt) = blocks[-1]
            blocks[-1] = (typ, (k, join_lines([txt, t])))
        i += 1
    return blocks


# ---------------------------------------------------------------------------
# 7. Construction de l'arbre
# ---------------------------------------------------------------------------

class Builder:
    def __init__(self, tree, include_notes=True, free_names=False):
        self.include_notes = include_notes
        self.free_names = free_names      # noms écrits sans capitales (« Jean Detz »)
        self.mixed = False                # noms sans capitales, lieux à la Geneanet
        self.pending_marc = None
        self.t = tree
        self.cur_husb = None      # sosa pair courant
        self.cur_wife = None
        self.pending_marker = None
        self.cur_fam = None       # famille dont on lit les enfants
        self.cur_child_father = None
        self.last = None          # (personne, liste des familles d'union) pour les sources
        self.extra_unions = {}    # sosa -> [(num, famille)]
        self.deferred = []        # (sosa du mari, texte de source) en attente de la famille
        self.pending_family_cites = []   # (famille, texte) : cités une fois la famille complète
        self.pending_notes = []          # (personne, lignes de note)
        self.unknown = []

    # -- personnes ---------------------------------------------------------
    def get_sosa(self, num):
        """Personne sosa num (créée vide si elle n'a pas encore été lue)."""
        p = self.t.by_sosa.get(num)
        if p is None:
            p = self.t.new_person()
            p.sosa = num
            self.t.by_sosa[num] = p
        return p

    def apply_core(self, p, core, sex_default="U"):
        if core["given"] or core["surname"]:
            p.given = p.given or core["given"]
            p.surname = p.surname or core["surname"]
        if p.sex == "U":
            p.sex = core["sex"] if core["sex"] != "U" else sex_default
        for tg in core["titles"]:
            if tg not in p.titles:
                p.titles.append(tg)
        for nk in core.get("nicks", []):
            if nk not in getattr(p, "nicks", []):
                p.nicks = getattr(p, "nicks", []) + [nk]
        for al in core.get("alt_surnames", []):
            if al not in getattr(p, "alt_surnames", []):
                p.alt_surnames = getattr(p, "alt_surnames", []) + [al]
        for o in core["occus"]:
            if o not in p.occus:
                p.occus.append(o)
        for tag, date, place in core["events"]:
            ev = p.event(tag)
            if date and not ev["date"]:
                ev["date"] = fr_date_to_ged(date)
            if place and not ev["place"]:
                ev["place"] = convert_place(place, self.t.place_mode)

    @staticmethod
    def parents_differ(person, parents_txt):
        """Vrai si person a déjà des parents connus et qu'aucun ne correspond à « fils de … »."""
        if not parents_txt or not person.famc:
            return False
        wanted = []
        for name, _dates, _voir in split_parents(parents_txt):
            g, s = split_name(name)
            if not s:
                g, s = split_name_free(name)
            if s and s != "?":
                wanted.append((norm(g).split(" ")[0] if g else "", norm(s)))
        if not wanted:
            return False
        for f in person.famc:
            for par in (f.husb, f.wife):
                if par is None:
                    continue
                for g, s in wanted:
                    if norm(par.surname) == s and (not g or norm(par.given).split(" ")[0] == g):
                        return False
        return True

    def make_person(self, core, sex_default="U", default_surname="", parent_fam=None,
                    parents_txt=None):
        p = self.t.new_person()
        self.apply_core(p, core, sex_default)
        if not p.surname and default_surname:
            p.surname = default_surname
        same = self.t.find_same(p)
        if same is not None and parent_fam is not None and same.famc \
                and parent_fam not in same.famc:
            same = None            # homonyme d'une autre famille : ce n'est pas la même personne
        if same is not None and self.parents_differ(same, parents_txt):
            same = None            # homonyme dont les parents cités sont différents
        if same is not None and same is not p:
            self.t.merge_into(same, p)
            return same
        self.t.register(p)
        return p

    def split(self, name):
        given, surname = split_name(name)
        if self.mixed and not surname and len(name.split()) >= 2:
            given, surname = split_name_free(name)     # parent : a forcément un nom
        if self.free_names and not surname:
            given, surname = split_name_free(name)
        return given, surname

    def person_from_short(self, name, dates, sex):
        given, surname = self.split(name)
        if given in ("", "?") and surname in ("", "?"):
            return None
        b, d = short_dates(dates)
        core = {"given": given, "surname": surname, "titles": [], "occus": [], "sex": sex,
                "events": []}
        p = self.t.new_person()
        self.apply_core(p, core, sex)
        if b:
            p.event("BIRT")["date"] = b
        if d:
            p.event("DEAT")["date"] = None if d == "Y" else d
        same = self.t.find_same(p)
        if same is not None and same is not p:
            return self.t.merge_into(same, p)
        self.t.register(p)
        return p

    def attach_parents(self, person, parents_txt):
        if not parents_txt:
            return
        items = split_parents(parents_txt)
        if not items:
            self.unknown.append("parents : " + parents_txt)
            return
        father = mother = None
        for idx, (name, dates, voir) in enumerate(items):
            sex = "M" if idx == 0 else "F"
            if voir:
                par = self.get_sosa(int(voir))
                if par.sex == "U":
                    par.sex = sex
            else:
                par = self.person_from_short(name, dates, sex)
            if idx == 0:
                father = par
            else:
                mother = par
        if father or mother:
            fam = None
            if father is not None and mother is None:
                # « fils de Pierre ALBARET » : la famille du père seul, si elle existe déjà
                fam = next((f for f in father.fams if f.wife is None), None)
            if fam is None:
                fam = self.t.family(father, mother)
            self.t.add_child(fam, person)

    def parse_unions(self, person, union_txts):
        fams = []
        for ut in union_txts:
            ut = ut.strip().rstrip(".")
            m = UNION_RE.match(ut)
            if not m:
                self.unknown.append("union : " + ut)
                continue
            sp_core = parse_core(m.group("spouse"), free_names=self.free_names,
                                 lone_given=self.free_names, surname_required=True,
                                 mixed=self.mixed)
            if sp_core["sex"] == "U":
                sp_core["sex"] = {"M": "F", "F": "M"}.get(person.sex, "U")
            if (sp_core["given"] in ("", "?") and sp_core["surname"] in ("", "?")
                    and not sp_core["events"]):
                spouse = None
            else:
                spouse = self.make_person(sp_core, sp_core["sex"], parents_txt=sp_core["parents"])
                self.attach_parents(spouse, sp_core["parents"])
            if spouse:
                fam = self.t.couple(person, spouse)
            else:
                fam = self.t.family(person if person.sex != "F" else None,
                                    person if person.sex == "F" else None)
            apply_union_event(fam, m.group("kw"), m.group("date"), m.group("place"),
                              self.t.place_mode)
            num = int(m.group("num")) if m.group("num") else None
            fams.append((num, fam))
        return fams

    def split_text(self, text):
        # « … Laboureur. Contrat de mariage le 1er février 1690, Lieu » : contrat du couple
        # (un contrat « avec X » est en revanche une union à part entière)
        self.pending_marc = None
        parts = UNION_SPLIT.split(text)
        unions = []
        for u in parts[1:]:
            m = re.match(rf"^Contrat de mariage(?: ({DATE_RE_TXT}))?(?:, ([^.]+?))?\.?\s*$", u)
            if m and " avec " not in u:
                self.pending_marc = (m.group(1), m.group(2))
            else:
                unions.append(u)
        return parts[0], unions

    # -- blocs ---------------------------------------------------------------
    def on_sosa(self, num, text):
        main, unions = self.split_text(text)
        core = parse_core(main, free_names=self.free_names, lone_given=self.free_names,
                          surname_required=True, mixed=self.mixed)
        sex_default = "M" if num % 2 == 0 else ("F" if num > 1 else "U")
        if num > 1:
            core["sex"] = sex_default
        p = self.get_sosa(num)
        if self.pending_marc:
            p.marc = self.pending_marc
        self.apply_core(p, core, sex_default)
        self.t.register(p)
        if core["parents"]:
            self.attach_parents(p, core["parents"])
        extra = self.parse_unions(p, unions)
        self.extra_unions[num] = extra
        if num % 2 == 0 or num == 1:
            self.husb_only_fam = None
            self.cur_husb, self.cur_wife = p, None
            self.pending_marker = None
            fam_list = []
        else:
            self.cur_wife = p
            if self.cur_husb is None or self.cur_husb.sosa != num - 1:
                self.cur_husb = None
            solo = getattr(self, "husb_only_fam", None)
            if solo is not None and solo.husb is self.cur_husb and solo.wife is None \
                    and self.cur_husb is not None:
                # le père avait déjà sa liste d'enfants : la mère complète cette famille
                solo.wife = p
                if solo not in p.fams:
                    p.fams.append(solo)
                self.t.fam_index[(self.cur_husb.id, p.id)] = solo
            self.husb_only_fam = None
            fam = self.main_family()
            fam_list = [fam]
            for hs, piece in [d for d in self.deferred if d[0] == num - 1]:
                self.pending_family_cites.append((fam, piece))
            self.deferred = [d for d in self.deferred if d[0] != num - 1]
        self.last = (p, fam_list, extra, True)
        self.cur_fam = None

    def main_family(self):
        h, w = self.cur_husb, self.cur_wife
        fam = self.t.family(h, w)
        mk = self.pending_marker
        if mk and mk.startswith("... Contrat de mariage"):
            m = re.match(rf"^\.\.\. Contrat de mariage(?: ({DATE_RE_TXT}))?(?:, (.+?))?(?:,? avec)?\.\.\.$", mk)
            if m and fam.marc is None:
                fam.marc = (fr_date_to_ged(m.group(1)) if m.group(1) else None,
                            convert_place(m.group(2), self.t.place_mode) if m.group(2) else None)
            mk = None
        if mk:
            m = re.match(rf"^\.\.\. (Mariée?|Relation|Avec)(?: \((\d+)\))?"
                         rf"(?: ({DATE_RE_TXT}))?(?:, (.+?))?(?:,? avec)?\.\.\.$", mk)
            if m:
                kw, _, date, place = m.groups()
                fam.kind = fam.kind or ("MARR" if kw.startswith("Mari") else
                                        "REL" if kw == "Relation" else None)
                if date and not fam.date:
                    fam.date = fr_date_to_ged(date)
                if place and not fam.place:
                    fam.place = convert_place(place, self.t.place_mode)
            else:
                self.unknown.append("marqueur : " + mk)
        return fam

    def on_marker(self, text):
        # « ... (témoins: …), dont: », « ... ( (Fonds Andriveau…) …. dont: » :
        # la fratrie commence, le texte qui précède est une note de l'union
        m = re.match(r"^\.\.\.\s*(.*?)[,.]?\s*dont\s?:$", text)
        if m and m.group(1).strip() and not re.match(r"^dont\b", m.group(1)):
            note = m.group(1).strip().strip("()").strip()
            note = re.sub(r"^\(\s*", "", note)
            self.on_marker("... dont:")
            fam = self.cur_fam
            if fam is not None and note and self.include_notes and note not in fam.text_notes:
                fam.text_notes.append(note)
            return
        if text.startswith("... dont"):
            m = (re.match(r"^\.\.\. dont (\d+)-\(X(\d+)\):$", text)
                 or re.match(r"^\.\.\. dont (\d+)X(\d+):?$", text))
            if m:
                num, k = int(m.group(1)), int(m.group(2))
                self.cur_fam = self.other_family(num, k)
            else:
                if self.cur_wife is not None or self.cur_husb is not None:
                    self.cur_fam = self.main_family() if self.cur_wife is None else \
                        self.t.family(self.cur_husb, self.cur_wife)
                    if self.cur_wife is None:
                        self.husb_only_fam = self.cur_fam
            fam = self.cur_fam
            self.cur_child_father = fam.husb if fam else None
            return
        self.pending_marker = text

    def other_family(self, num, k):
        p = self.t.by_sosa.get(num)
        extra = self.extra_unions.get(num, [])
        fam = None
        for n_, f in extra:
            if n_ == k:
                fam = f
        if fam is None and extra:
            fam = extra[0][1]
        if fam is None and p is not None:
            fam = self.t.family(p if p.sex != "F" else None, p if p.sex == "F" else None)
        return fam

    def on_child(self, letter, text):
        main, unions = self.split_text(text)
        core = parse_core(main, free_names=self.free_names, lone_given=self.free_names,
                          mixed=self.mixed)
        fam = self.cur_fam
        if core["voir"] and core["voir"] in self.t.by_sosa:
            child = self.t.by_sosa[core["voir"]]
        else:
            father = self.cur_child_father
            surname = father.surname if father else (
                fam.wife.surname if fam and fam.wife else "")
            child = self.make_person(core, core["sex"], surname, parent_fam=fam)
        if fam is not None:
            self.t.add_child(fam, child)
        extra = self.parse_unions(child, unions)
        self.last = (child, [], extra, False)

    def on_note(self, n_lines):
        if not self.last or not n_lines:
            return
        # traitée en fin de lecture, quand toutes les familles existent
        self.pending_notes.append((self.last[0], n_lines))

    def finish_notes(self):
        for person, n_lines in self.pending_notes:
            if person not in self.t.persons:
                continue
            # chronologie -> événements sourcés ; le reste reste en note
            leftover = apply_timeline(self.t, person, n_lines)
            note = gedcom_fragments(self.t, person, "\n".join(leftover).strip())
            if self.include_notes:
                if note and note not in person.text_notes:
                    person.text_notes.append(note)

    def on_sources(self, s_lines):
        if not self.last:
            return
        person, main_fams, extra, is_sosa = self.last
        text = "\n".join(s_lines).strip()
        # découpe « naissance, décès: …, union 2: … »
        key = r"(?:naissance|baptême|décès|inhumation|union(?: \d+)?|profession|personne|famille)"
        pat = re.compile(rf"(?:^|,\s+)((?:{key})(?:,\s*{key})*):\s*")
        hits = list(pat.finditer(text))
        if not hits:
            self.unknown.append("sources : " + text[:80])
            return
        for idx, h in enumerate(hits):
            end = hits[idx + 1].start() if idx + 1 < len(hits) else len(text)
            body = text[h.end():end].strip()
            body = re.sub(r"^-\s*", "", body).strip(" ,")
            if not body:
                continue
            # plusieurs citations dans un même champ : « \n- 1779 Acte… », « \n- Geneanet… »
            pieces = [x.strip(" ,\n") for x in
                      re.split(r"\n-\s+(?=\d{4} \S|Geneanet\b|&)", body) if x.strip(" ,\n")]
            for piece in pieces:
                for sub in expand_source_pieces(piece):
                    self.cite(person, main_fams, extra, is_sosa, h.group(1), sub)

    def cite(self, person, main_fams, extra, is_sosa, keys, piece):
        """Rattache la source « piece » aux événements nommés par keys (naissance, union…)."""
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
                n_ = int(m.group(1)) if m.group(1) else None
                fam = self.pick_union(person, main_fams, extra, is_sosa, n_)
                if isinstance(fam, tuple):
                    self.deferred.append((fam[1], piece))
                elif fam is not None:
                    self.cite_family(fam, piece)
            else:
                cit, _ = self.t.citation(piece, None, None, None)
                if cit is not None and ("SRC", cit) not in person.notes:
                    person.notes.append(("SRC", cit))

    def cite_family(self, fam, piece):
        cit, _ = self.t.citation(piece, "MARR", fam.date, fam.place)
        add_citation(fam.sources, cit)

    def pick_union(self, person, main_fams, extra, is_sosa, n_):
        if is_sosa:
            for num, f in extra:
                if n_ is not None and num == n_:
                    return f
            if main_fams:
                return main_fams[0]
            # homme sosa : la famille principale n'existe qu'après lecture de l'épouse
            if person.sosa and person.sosa % 2 == 0:
                return ("DEFER", person.sosa)
            return extra[0][1] if extra else None
        idx = (n_ or 1) - 1
        if 0 <= idx < len(extra):
            return extra[idx][1]
        return extra[0][1] if extra else None


def names_without_capitals(blocks):
    """Vrai si la plupart des Sosa ont un nom écrit sans capitales (« Antoine Ginhac »)."""
    total = caps = 0
    for typ, data in blocks:
        if typ == "sosa":
            name = data[1].split(",")[0].split(".")[0]
            total += 1
            if split_name(name)[1]:
                caps += 1
    return total >= 3 and caps < 0.7 * total


def build(blocks, tree, include_notes=True):
    b = Builder(tree, include_notes)
    b.mixed = names_without_capitals(blocks)
    for typ, data in blocks:
        if typ == "sosa":
            b.on_sosa(*data)
        elif typ == "marker":
            b.on_marker(data)
        elif typ == "child":
            b.on_child(*data)
        elif typ == "sources":
            b.on_sources(data)
        elif typ == "note":
            b.on_note(data)
        elif typ == "implex":
            num, same = data
            p = tree.by_sosa.get(same)
            if p is not None:
                tree.by_sosa[num] = p
                p.other_sosas.append(num)
    # sources d'union lues sur le mari : citées maintenant que date et lieu sont connus
    for fam, piece in b.pending_family_cites:
        b.cite_family(fam, piece)
    # contrat de mariage lu dans la ligne d'un sosa : sur la famille du couple
    for f in tree.families:
        for sp in (f.husb, f.wife):
            marc = getattr(sp, "marc", None) if sp is not None else None
            if marc and f.marc is None and f.husb is not None and f.wife is not None:
                date, place = marc
                f.marc = (fr_date_to_ged(date) if date else None,
                          convert_place(place, tree.place_mode) if place else None)
    # rattachement systématique de chaque sosa à ses parents 2n / 2n+1
    for num, p in list(tree.by_sosa.items()):
        fa, mo = tree.by_sosa.get(2 * num), tree.by_sosa.get(2 * num + 1)
        if fa or mo:
            fam = None
            if fa is not None and mo is None:      # parent seul : on réutilise sa famille
                fam = next((f for f in fa.fams if f.wife is None), None)
            elif mo is not None and fa is None:
                fam = next((f for f in mo.fams if f.husb is None), None)
            if fam is None:
                fam = tree.family(fa, mo)
            if p not in fam.children:
                # évite un doublon si l'enfant est déjà rattaché à ce couple
                tree.add_child(fam, p)
    b.finish_notes()
    merge_duplicate_parents(tree)
    return b



def convert(pdf_path, place_mode="heredis", include_notes=True):
    """PDF d'ascendance -> (texte GEDCOM, statistiques, passages non reconnus)."""
    lines, footer = pdf_to_lines(pdf_path)
    title = next((t for _, t in lines if t.startswith("Ascendants de")), None)
    blocks = segment(lines)
    if not any(t == "sosa" for t, _ in blocks):
        raise ValueError("Aucun individu numéroté (Sosa) trouvé : ce PDF n'est pas une "
                         "ascendance Geneanet, ou sa mise en page n'est pas reconnue.")
    tree = Tree(place_mode)
    b = build(blocks, tree, include_notes)
    sexes = infer_sexes(tree)
    ged = build_gedcom(tree, title, footer, place_mode)
    stats = {"individus": len(tree.persons),
             "familles": len([f for f in tree.families if f.husb or f.wife]),
             "sources": len(tree.sources) + len(tree.source_records), "titre": title or "", "sexes_deduits": sexes}
    return ged, stats, b.unknown
