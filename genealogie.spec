# -*- mode: python ; coding: utf-8 -*-
# Recette PyInstaller : pyinstaller genealogie.spec
import sys

NAME = "Genealogie-GEDCOM"

a = Analysis(
    ["app.py"],
    pathex=[],
    datas=[("static", "static"), ("data", "data")],
    hiddenimports=["pymupdf", "pdf_arbre", "pdf_arbre_lines", "lieux", "calendrier", "chronologie", "prenoms"],
    excludes=["tkinter", "matplotlib", "numpy", "PIL", "scipy", "pandas", "lxml",
              "fontTools", "yaml", "python_calamine", "chardet", "charset_normalizer"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=NAME,
    console=False,          # pas de fenêtre de terminal
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=NAME + ".app",
        bundle_identifier="fr.genealogie.gedcom",
        info_plist={
            "CFBundleDisplayName": "Généalogie GEDCOM",
            "CFBundleShortVersionString": "1.5",
            "NSHighResolutionCapable": True,
            # application « d'arrière-plan » : elle ouvre le navigateur et ne garde pas
            # d'icône dans le Dock ; on la quitte avec le bouton « Quitter » de la page.
            "LSUIElement": True,
        },
    )
