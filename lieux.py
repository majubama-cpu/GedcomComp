# -*- coding: utf-8 -*-
"""
lieux.py — complète les lieux français : nom officiel de la commune, code postal,
département, région, pays, et coordonnées (centre de la commune).

Données embarquées (data/) :
- communes_fr.tsv.gz : communes actuelles, déléguées et associées (découpage
  administratif Etalab), code postal, département, latitude et longitude du centre
  de la commune (calculé à partir des contours communaux) ;
- departements_fr.json : nom du département et région actuelle.
"""

import csv
import gzip
import io
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = getattr(sys, "_MEIPASS", HERE)
DATA = os.path.join(BASE, "data")

# Anciens noms de départements -> code actuel
OLD_DEPTS = {
    "seineinferieure": "76", "bassesalpes": "04", "charenteinferieure": "17",
    "cotesdunord": "22", "loireinferieure": "44", "basespyrenees": "64",
    "bassespyrenees": "64", "seineetoise": "78", "seine": "75", "meurthe": "54",
    "moselle": "57", "hautrhin": "68", "basrhin": "67", "corse": "2A", "vendee": "85",
    "seineetmarne": "77", "territoiredebelfort": "90",
}

_DB = None


def key(s):
    """Clé de comparaison : sans accents, sans tirets ni espaces, « St » = « Saint »."""
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"\bste?s?\b\.?", lambda m: {"st": "saint", "ste": "sainte",
                                              "sts": "saints", "stes": "saintes"}
               .get(m.group(0).rstrip("."), m.group(0)), s)
    return re.sub(r"[^a-z0-9]", "", s)


class _Db:
    def __init__(self):
        self.by_name_dep = defaultdict(list)
        self.by_name = defaultdict(list)
        with open(os.path.join(DATA, "departements_fr.json"), encoding="utf-8") as fh:
            self.deps = json.load(fh)
        self.dep_by_key = {key(v["nom"]): k for k, v in self.deps.items()}
        self.dep_by_key.update({k2: v for k2, v in OLD_DEPTS.items()
                                if k2 not in self.dep_by_key})
        self.regions = {key(v["region"]) for v in self.deps.values()}
        with gzip.open(os.path.join(DATA, "communes_fr.tsv.gz"), "rt",
                       encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                k = key(row["nom"])
                self.by_name_dep[(k, row["dep"])].append(row)
                self.by_name[k].append(row)
        self.keys_by_dep = defaultdict(list)
        for (k, dep) in self.by_name_dep:
            self.keys_by_dep[dep].append(k)


def db():
    global _DB
    if _DB is None:
        _DB = _Db()
    return _DB


# Lieux résolus pendant la conversion : chaîne du lieu (minuscules) -> (lat, lon)
COORDS = {}
_dep_context = Counter()


def reset():
    COORDS.clear()
    _dep_context.clear()


def dep_code(name):
    if not name:
        return None
    d = db()
    k = key(name)
    if k in d.dep_by_key:
        return d.dep_by_key[k]
    if re.fullmatch(r"\d{2,3}|2[AB]", name.strip(), re.I):
        return name.strip().upper()
    return None


def _pick(rows):
    """Préfère la commune actuelle à une commune déléguée homonyme du même lieu."""
    if len(rows) == 1:
        return rows[0]
    actu = [r for r in rows if r["type"] == "A"]
    if len(actu) == 1:
        return actu[0]
    return None


def find_commune(town, dep=None):
    """-> ligne de la commune, ou None."""
    d = db()
    k = key(town)
    if not k:
        return None
    if dep:
        rows = d.by_name_dep.get((k, dep), [])
        if rows:
            return _pick(rows)
        # faute de frappe (« La Besseyre-Saint-Marie ») : nom très proche dans le département
        import difflib
        keys = d.keys_by_dep.get(dep, [])
        close = difflib.get_close_matches(k, keys, n=2, cutoff=0.9)
        if len(close) == 1 or (len(close) == 2 and difflib.SequenceMatcher(
                None, k, close[0]).ratio() - difflib.SequenceMatcher(None, k, close[1]).ratio() > 0.04):
            return _pick(d.by_name_dep[(close[0], dep)])
        return None
    rows = d.by_name.get(k, [])
    if not rows:
        return None
    deps = {r["dep"] for r in rows}
    if len(deps) == 1:
        return _pick(rows)
    # homonymes : on garde le département le plus présent dans l'arbre
    ranked = sorted(deps, key=lambda c: -_dep_context[c])
    if _dep_context[ranked[0]] and _dep_context[ranked[0]] > _dep_context[ranked[1]]:
        return _pick([r for r in rows if r["dep"] == ranked[0]])
    return None


def find_at_start(text, dep=None):
    """Commune écrite en tête d'un texte (« La Besseyre Saint Mary 1737 1788 - 6 E 28 ») :
    -> (commune, suite du texte) ou (None, None). Le plus long nom reconnu l'emporte."""
    first, _, after = text.partition(" - ")
    words = first.split()
    for n in range(min(len(words), 7), 0, -1):
        cand = " ".join(words[:n])
        if re.search(r"\d", cand):
            continue
        row = find_commune(cand, dep)
        if row is not None:
            rest = " ".join(words[n:])
            rest = " - ".join(x for x in (rest, after) if x)
            return row, rest.strip(" -")
    return None, None


def find_in_text(text, dep=None):
    """Commune citée en fin de texte (« église des frères mineurs de Saint-Chély ») :
    -> (commune, reste) ou (None, None)."""
    words = text.split()
    for i in range(1, len(words)):
        cand = " ".join(words[i:])
        row = find_commune(cand, dep)
        if row is not None:
            rest = " ".join(words[:i])
            rest = re.sub(r"\s+(?:de|du|des|d'|à|a)$", "", rest).strip(" ,-")
            return row, rest
    return None, None


def enrich(town, cp="", dept="", region="", country="", sub=""):
    """Complète un lieu découpé. Retourne (town, cp, dept, region, country, sub, coords)."""
    town, cp, dept, region, country, sub = [(x or "").strip() for x in
                                            (town, cp, dept, region, country, sub)]
    if country and key(country) not in ("france", "fr"):
        return town, cp, dept, region, country, sub, None
    if key(country) == "fr":
        country = "France"
    d = db()
    if region and not dept and key(region) not in d.regions and dep_code(region):
        dept, region = region, ""
    dc = dep_code(dept)
    if dept and not dc and key(dept) in d.regions:
        region, dept = dept, ""
    row = find_commune(town, dc)
    if row is None and town:
        row2, rest = find_in_text(town, dc)
        if row2 is not None:
            row = row2
            sub = ", ".join(x for x in (town, sub) if x)    # texte d'origine gardé
    if row is None and not dc:
        return town, cp, dept, region, country, sub, None
    if row is not None:
        dc = row["dep"]
        town = row["nom"]
        cp = cp or row["cp"]
        _dep_context[dc] += 1
    info = d.deps.get(dc, {})
    dept = info.get("nom", dept)
    region = region or info.get("region", "")      # la région écrite dans le PDF est gardée
    country = "France" if not country else country
    coords = None
    if row is not None and row["lat"]:
        coords = (float(row["lat"]), float(row["lon"]))
    return town, cp, dept, region, country, sub, coords


def split_free(p):
    """« Hontès-Haut - La Besseyre-Saint-Mary, Haute-Loire » ou
    « Saint-Chély-d'Apcher - Lozère » -> (town, dept, sub)."""
    parts = [x.strip() for x in p.split(",")]
    sub = ""
    town = parts[0]
    dept = parts[1] if len(parts) > 1 else ""
    if " - " in town:
        a, b = town.rsplit(" - ", 1)
        if not dept and dep_code(b):
            town, dept = a, b
            if " - " in town:
                sub, town = town.rsplit(" - ", 1)
        else:
            sub, town = a, b
    return town, dept, sub


def lat_lon_lines(level, coords):
    lat, lon = coords
    return [f"{level} MAP",
            f"{level + 1} LATI {'N' if lat >= 0 else 'S'}{abs(lat):.5f}",
            f"{level + 1} LONG {'E' if lon >= 0 else 'W'}{abs(lon):.5f}"]
