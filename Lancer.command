#!/bin/bash
# Version script (sans compilation) : double-cliquez sur ce fichier (macOS).
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 est introuvable. Installez-le depuis https://www.python.org/downloads/"
  read -n 1 -s -r -p "Appuyez sur une touche pour fermer."
  exit 1
fi
python3 -c "import pymupdf" 2>/dev/null || python3 -m pip install --user pymupdf
python3 app.py
