# -*- coding: utf-8 -*-
"""Extraction des lignes d'un PDF « arbre Geneanet » (page web imprimée,
fiches détaillées avec chronologie en deux colonnes).

Les polices Type3 de ces PDF codent certains signes dans la zone privée
Unicode : on les remet en clair.
"""
import re

PUA = {
    "": "(", "": ")", "": "[", "": "]",
    "": "\u2013", "": ":", "": " ", "": "~",
    "": "", "\x91": "", "\xa0": " ",
}
DATE_COL_X = 108          # (ancien seuil fixe, conservé pour compatibilité)
CONTENT_MIN_X = 60        # le texte de la chronologie commence toujours au-delà
LABEL_RE = re.compile(r"^(?:.{0,45}?\d{3,4}[^:]{0,14}\s*:|-{2,}\s*:|\(.{0,40}\)\s*:"
                      r"|(?:le )?\d{1,2}(?:er)? \S+ an [IVXL]+)\s*$")


def is_label(t):
    """Étiquette de la colonne des dates : « 12 avril 1753 : », « --- : »,
    « le 6 ventôse an XIII » (date républicaine sur deux lignes)."""
    t = t.strip()
    return bool(LABEL_RE.match(t)) and not t.lower().startswith(("note", "sources"))


def fix_mojibake(s):
    """« SÃ©bille » -> « Sébille » (texte UTF-8 relu en Latin-1 par Geneanet)."""
    if "Ã" not in s and "Â" not in s:
        return s

    def repl(m):
        try:
            return m.group(0).encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            try:
                return m.group(0).encode("latin-1").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                return m.group(0)
    return re.sub(r"[ÃÂ][\x80-\xbfŒœŠšŸŽž"
                  r"ƒˆ˜–—‘-„†-•"
                  r"…‰‹›€™ ]", repl, s)


def clean(t):
    t = fix_mojibake(t)
    for k, v in PUA.items():
        t = t.replace(k, v)
    t = t.replace("\u02bc", "\u2019")          # ʼ -> ’
    return re.sub(r"[ \t]+$", "", t)


def page_lines(page):
    out = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            chars = [c for s in l["spans"] for c in s["chars"]]
            if not chars:
                continue
            t = clean("".join(c["c"] for c in chars))
            if not t.strip():
                continue
            size = l["spans"][0]["size"]
            out.append({"x": round(l["bbox"][0], 1), "y": round(l["bbox"][1], 1),
                        "size": round(size, 1), "text": t})
    # Fusion des fragments d'une même ligne (même y à ±2 pt), dans l'ordre des x
    out.sort(key=lambda r: r["y"])
    groups = []
    for r in out:
        if groups and abs(groups[-1][0]["y"] - r["y"]) < 2:
            groups[-1].append(r)
        else:
            groups.append([r])
    merged = []
    for g in groups:
        g.sort(key=lambda r: r["x"])
        cur = None
        for r in g:
            if cur is not None and not (r["x"] > cur["x"] + 10 and is_label(cur["text"])):
                cur["text"] = cur["text"].rstrip() + " " + r["text"].lstrip()
            else:
                cur = dict(r)
                merged.append(cur)
    merged.sort(key=lambda r: (r["y"], r["x"]))
    return merged


def document_lines(pdf_path):
    import pymupdf
    doc = pymupdf.open(pdf_path)
    allines = []
    for pn, page in enumerate(doc):
        lines = page_lines(page)
        for r in lines:
            r["page"] = pn + 1
        allines.extend(lines)
    return allines
