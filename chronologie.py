# -*- coding: utf-8 -*-
"""
chronologie.py — transforme les chronologies des notes Geneanet en événements GEDCOM.

Une chronologie ressemble à :
    5 janvier 1697 : Testament - Vachellerie - Paulhac-en-Margeride, Lozère, France
        Témoin : Pierre BARLIER ca 1645-1723
        Sources: Chabanel Jean Pierre ; 1665-1720 ; 3 E 488/158 page 109
    --- : Inhumation

Chaque entrée devient (ou complète) un événement de l'individu, ou de son couple pour
les mariages et contrats ; les témoins, parrains… deviennent une note de l'événement,
et la ligne « Sources: » une citation de source rattachée à l'événement.
Les lignes qui ne relèvent d'aucune entrée restent dans la note de l'individu.
"""

import re

from geneanet_common import (MONTH_ALT, add_citation, convert_place, expand_source_pieces, fr_date_to_ged,
                             norm)

HEAD_RE = re.compile(
    r"^((?:vers |avant |après |en |le |peut-être )?(?:\d{1,2}(?:er)? [a-zéèêûôîç.]+ |"
    rf"(?:{MONTH_ALT}) )?\d{{4}}"
    r"(?: \([^)]*\))?|---) : (.+?)$")
DETAIL_RE = re.compile(r"^([A-ZÀ-Ý][a-zéèêûô]+(?: [a-zéèêûô]+)?) ?: ")

INDI_TAGS = {
    "naissance": "BIRT", "baptême": "CHR", "bapteme": "CHR", "décès": "DEAT", "deces": "DEAT",
    "inhumation": "BURI", "testament": "WILL", "résidence": "RESI", "residence": "RESI",
    "recensement": "CENS", "adoption": "ADOP", "confirmation": "CONF",
    "première communion": "FCOM", "ordination": "ORDN", "naturalisation": "NATU",
}
FAM_TAGS = {"mariage": "MARR", "contrat de mariage": "MARC", "licence de mariage": "MARL",
            "publication de bans": "MARB", "bans": "MARB", "divorce": "DIV",
            "fiançailles": "ENGA", "annulation": "ANUL"}
REPEATABLE = {"RESI", "CENS", "EVEN"}
LABELS = {"WILL": "Testament", "MARC": "Contrat de mariage"}


def timeline_date(s):
    s = s.strip()
    if s == "---":
        return None
    if re.match(r"^\d{1,2}(?:er)? [a-zéèêûôîç.]+ \d{4}", s):
        return fr_date_to_ged("le " + s)
    if re.match(r"^\d{4}$", s):
        return s
    return fr_date_to_ged(s)


def parse_entries(lines):
    """-> (entrées, lignes libres). Une entrée : dict(date, type, avec, lieu, details, sources)."""
    entries, free = [], []
    cur = None
    for raw in lines:
        t = raw.strip()
        if not t:
            continue
        m = HEAD_RE.match(t)
        if m and (m.group(1) == "---" or re.search(r"[A-Za-zÀ-ÿ]", m.group(2))):
            rest = m.group(2).strip()
            avec = None
            ma = re.search(r"\s*\(avec ([^)]*)\)", rest)
            if ma:
                avec = ma.group(1).strip()
                rest = (rest[:ma.start()] + rest[ma.end():]).strip()
            typ, _, place = rest.partition(" - ")
            cur = {"date": m.group(1), "type": typ.strip(), "avec": avec,
                   "lieu": place.strip() or None, "details": [], "sources": []}
            entries.append(cur)
            continue
        if cur is None:
            free.append(t)
            continue
        if t.startswith("Sources:") or t.startswith("Source:"):
            cur["sources"].append(t.split(":", 1)[1].strip())
            cur["_last"] = "src"
        elif DETAIL_RE.match(t):
            cur["details"].append(t)
            cur["_last"] = "det"
        elif cur.get("_last") == "src" and cur["sources"]:
            sep = "" if cur["sources"][-1].endswith(("/", "-")) else " "
            cur["sources"][-1] += sep + t          # suite d'une source coupée
        else:
            cur["details"].append(t)
            cur["_last"] = "det"
    return entries, free


def apply_timeline(tree, person, lines):
    """Crée ou complète les événements de person ; retourne les lignes à garder en note."""
    entries, free = parse_entries(lines)
    leftover = list(free)
    for e in entries:
        key = norm(e["type"]).strip()
        date = timeline_date(e["date"])
        place = e["lieu"]
        done = False
        if key in FAM_TAGS:
            fam = find_family(person, e["avec"])
            if fam is not None:
                add_family_event(tree, fam, FAM_TAGS[key], date, place, e)
                done = True
        else:
            tag = INDI_TAGS.get(key)
            if tag is None:
                tag = "EVEN"
            add_person_event(tree, person, tag, date, place, e)
            done = True
        if not done:
            leftover.append(entry_text(e))
    return leftover


def entry_text(e):
    head = f"{e['date']} : {e['type']}"
    if e["avec"]:
        head += f" (avec {e['avec']})"
    if e["lieu"]:
        head += f" - {e['lieu']}"
    return "\n".join([head] + e["details"] + [f"Sources: {s}" for s in e["sources"]])


def find_family(person, avec):
    if not avec:
        return person.fams[0] if len(person.fams) == 1 else None
    who = norm(avec)
    for f in person.fams:
        other = f.wife if f.husb is person else f.husb
        if other is None:
            continue
        nm = norm(f"{other.given} {other.surname}")
        if nm == who or who in nm or nm in who or norm(other.surname) and norm(other.surname) in who \
                and norm(other.given.split()[0] if other.given else "") in who:
            return f
    return None


def event_place(tree, place, notary=None):
    if not place:
        return None
    if notary:
        # convention : le notaire en subdivision du lieu de l'acte
        parts = [p.strip() for p in place.split(",")]
        parts[0] = parts[0].rsplit(" - ", 1)[-1]
        place = notary + " - " + ", ".join(parts)
    return convert_place(place, tree.place_mode)


URL_LINE = re.compile(r"^https?://\S+$")
ARCH_LINE = re.compile(r"\bCote\b|\b(?:BMS|NMD|NMS|N;M;D)\b|\bpages?\s*\d+\s*/\s*\d+", re.I)


def citations(tree, e, tag, date, place_text):
    """Citations de l'événement. Un lien d'archives écrit dans le texte de l'événement
    complète la référence (PAGE) de la première citation, ou devient lui-même la
    citation s'il n'y a pas de source ; il est retiré de la note."""
    urls = [d.strip() for d in e["details"] if URL_LINE.match(d.strip())]
    e["details"] = [d for d in e["details"] if not URL_LINE.match(d.strip())]
    out, notary = [], None
    # références d'actes écrites dans l'événement, sans « Sources: »
    keep = []
    for d in e["details"]:
        c = tree.archive_ref(d, date, place_text) if ARCH_LINE.search(d) \
            and not DETAIL_RE.match(d) else None
        if c is not None:
            add_citation(out, c)
        else:
            keep.append(d)
    e["details"] = keep
    for s0 in e["sources"]:
        for s in expand_source_pieces(s0):
            c, n = tree.citation(s, tag, date, place_text)
            add_citation(out, c)
            notary = notary or n
    for u in urls:
        first = next((i for i, c in enumerate(out)
                      if isinstance(c, tuple) and len(c) == 3 and u not in (c[2] or "")), None)
        if first is not None:
            c = out[first]
            out[first] = (c[0], c[1], " - ".join(x for x in (c[2], u) if x))
        else:
            c, _ = tree.citation(u, tag, date, place_text)
            add_citation(out, c)
    return out, notary


def detail_note(e):
    return "\n".join(e["details"]) if e["details"] else None


def add_person_event(tree, person, tag, date, place, e):
    cits, notary = citations(tree, e, tag, date, place)
    plac = event_place(tree, place, notary)
    note = detail_note(e)
    if tag in REPEATABLE:
        label = e["type"] if tag == "EVEN" else None
        person.extra_events.append((tag, date, plac, note, cits, label))
        return
    ev = person.event(tag)
    if date and not ev["date"]:
        ev["date"] = date
    if plac and (not ev["place"] or notary):
        ev["place"] = plac
    for c in cits:
        add_citation(ev["sources"], c)
    if note:
        ev.setdefault("notes", [])
        if note not in ev["notes"]:
            ev["notes"].append(note)


def add_family_event(tree, fam, tag, date, place, e):
    cits, notary = citations(tree, e, tag, date, place)
    plac = event_place(tree, place, notary)
    note = detail_note(e)
    ev = fam.events.setdefault(tag, {"date": None, "place": None, "sources": [], "notes": []})
    if tag == "MARR" and fam.kind is None:
        fam.kind = "MARR"
    if tag == "MARR":
        if date and not fam.date:
            fam.date = date
        if plac and not fam.place:
            fam.place = plac
        target = fam.sources
    elif tag == "MARC":
        if fam.marc is None:
            fam.marc = (date, plac)
        elif plac and notary:
            fam.marc = (fam.marc[0] or date, plac)
        target = ev["sources"]
    else:
        if date and not ev["date"]:
            ev["date"] = date
        if plac and not ev["place"]:
            ev["place"] = plac
        target = ev["sources"]
    for c in cits:
        add_citation(target, c)
    if note and note not in ev["notes"]:
        ev["notes"].append(note)


# ---------------------------------------------------------------------------
# Fragments GEDCOM recopiés par Geneanet dans les notes
# ---------------------------------------------------------------------------

GED_FRAG = re.compile(r"--\s*GEDCOM \((INDI|FAM)\)\s*--")
NOTARY_SRC = re.compile(
    r"^Minutes\s+(\d{3,4})\s*[/-]\s*(\d{3,4})\s*-\s*(?:Mtre|Me|Maître|M°)\s+(\S+)\s+(.+?)"
    r"\s*-\s*(A\.?D\.?\s*\d{2,3})\s*-?\s*(.*)$")


def gedcom_fragments(tree, person, text):
    """« -- GEDCOM (INDI) -- 1 CONT a 1 CONT b » -> « a\nb » (note) ;
    « -- GEDCOM (FAM) -- 1 CONT Contrat de mariage (avec X) 1 CONT Sources: Minutes
    1681/1686 - Mtre Couret Saugues - AD 43 - 3E488/6 » -> contrat de mariage du couple,
    source « Contrat de mariage », notaire en subdivision du lieu. Retourne la note."""
    if "GEDCOM (" not in text:
        return text
    parts = GED_FRAG.split(text)
    out = [parts[0].strip()]
    for kind, body in zip(parts[1::2], parts[2::2]):
        lines = [re.sub(r"\s+", " ", x).strip()
                 for x in re.split(r"\s*\b\d CONT\b\s*", body) if x.strip()]
        if kind == "FAM":
            lines = family_fragment(tree, person, lines)
        out += lines
    return "\n".join(x for x in out if x).strip()


def find_family_loose(person, avec):
    """Nom approché (« Marie LAURENS » / « Marie LAURENT »), ou fragment recopié sur la
    fiche de la personne nommée elle-même (Geneanet le place chez les deux conjoints)."""
    from difflib import SequenceMatcher
    who = norm(avec)
    for f in person.fams:
        other = f.wife if f.husb is person else f.husb
        for q in (other, person):
            if q is None:
                continue
            nm = norm(f"{q.given} {q.surname}")
            if SequenceMatcher(None, nm, who).ratio() >= 0.85:
                return f
    return None


def family_fragment(tree, person, lines):
    left = []
    i = 0
    while i < len(lines):
        m = re.match(r"^Contrat de mariage\s*\(avec (.+?)\)\s*$", lines[i])
        if not m:
            left.append(lines[i])
            i += 1
            continue
        fam = find_family(person, m.group(1)) or find_family_loose(person, m.group(1))
        src = lines[i + 1] if i + 1 < len(lines) and lines[i + 1].startswith("Sources") else None
        i += 2 if src else 1
        if fam is None:
            left.append(f"Contrat de mariage (avec {m.group(1)})" + (f" - {src}" if src else ""))
            continue
        cit, place = None, None
        if src:
            ms = NOTARY_SRC.match(src.split(":", 1)[1].strip())
            if ms:
                y1, y2, notary, town, ad, cote = ms.groups()
                dep = re.sub(r"\D", "", ad)
                sid = tree.record("Contrat de mariage", "Deed", "Original",
                                  repo=f"AD {dep}")
                page = f"{y1}-{y2}" + (f" ; {cote.strip(' -')}" if cote.strip(" -") else "")
                cit = ("C", sid, page)
                town_place = convert_place(town, tree.place_mode)
                parts = town_place.split(",")
                if len(parts) == 6:
                    parts[5] = notary
                    place = ",".join(parts)
                    try:
                        import lieux
                        c_ = lieux.COORDS.get(town_place.lower())
                        if c_:
                            lieux.COORDS[place.lower()] = c_
                    except Exception:
                        pass
            else:
                c_, _n = tree.citation(src.split(":", 1)[1].strip(), "MARC", None, None)
                cit = c_
        ev = fam.events.setdefault("MARC", {"date": None, "place": None, "sources": [],
                                           "notes": []})
        if fam.marc is None:
            fam.marc = (None, place)
        elif place and not fam.marc[1]:
            fam.marc = (fam.marc[0], place)
        add_citation(ev["sources"], cit)
    return left
