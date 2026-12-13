#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
app.py — Application locale « PDF Geneanet → GEDCOM, comparaison et fusion ».

Lancement :  python3 app.py        (ou double-clic sur « Lancer.command » sous macOS)
L'application s'ouvre dans le navigateur (http://127.0.0.1:8765). Rien n'est envoyé
sur Internet : tout est traité sur l'ordinateur.

Version compilée (PyInstaller) : l'application s'arrête d'elle-même quelques minutes
après la fermeture de l'onglet, ou avec le bouton « Quitter ».
Prérequis pour la version script : Python 3.8+ et le module pymupdf (pip install pymupdf).
"""

import base64
import json
import os
import socket
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = getattr(sys, "_MEIPASS", HERE)          # dossier des ressources (version compilée)
FROZEN = getattr(sys, "frozen", False)
sys.path.insert(0, HERE)

import gedcom_tools          # noqa: E402
import pdf_arbre
import pdf_ascendance        # noqa: E402
import pdf_descendance       # noqa: E402
from geneanet_common import pdf_to_lines   # noqa: E402

VERSION = "1.5"
APP_ID = "genealogie-gedcom"
IDLE_LIMIT = int(os.environ.get("GENEA_IDLE", "300"))   # secondes sans signe de vie de la page avant arrêt
ACTIVITY = {"last": time.time(), "busy": 0}
SERVER = {}


def detect_pdf_kind(path):
    """Lit le titre du PDF : 'ascendance', 'descendance' ou None."""
    try:
        lines, _ = pdf_to_lines(path)
    except Exception:
        return None
    for _, t in lines[:10]:
        if t.startswith("Ascendants de"):
            return "ascendance"
        if t.startswith("Descendants de"):
            return "descendance"
    return None


def api_convert(data):
    raw = base64.b64decode(data["pdf"])
    kind = data.get("type")
    if kind not in ("ascendance", "descendance"):
        raise ValueError("Indiquez s'il s'agit d'une ascendance ou d'une descendance.")
    lieux = data.get("lieux", "heredis")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "export.pdf")
        with open(path, "wb") as fh:
            fh.write(raw)
        detected = detect_pdf_kind(path)
        warnings = []
        if detected and detected != kind:
            raise ValueError(f"Le titre du PDF indique une {detected}, alors que vous avez "
                             f"répondu « {kind} ». Vérifiez votre réponse à la question.")
        if kind == "ascendance" and pdf_arbre.detect(path):
            # page « Arbre » détaillée (chronologie, sources et actes complets)
            ged, stats, unknown = pdf_arbre.convert(
                path, lieux, include_notes=bool(data.get("notes", True)))
        elif kind == "ascendance":
            ged, stats, unknown = pdf_ascendance.convert(
                path, lieux, include_notes=bool(data.get("notes", True)))
        else:
            ged, stats, unknown = pdf_descendance.convert(
                path, lieux, include_notes=bool(data.get("notes", True)))
    if unknown:
        warnings.append(f"{len(unknown)} passage(s) non reconnu(s) :")
        warnings += ["• " + u for u in unknown[:30]]
    base = os.path.splitext(data.get("filename") or "export")[0]
    return {"ged": ged, "stats": stats, "warnings": warnings, "filename": base + ".ged"}


def decode_ged(b64):
    text, warnings = gedcom_tools.decode_gedcom(base64.b64decode(b64))
    if "0 HEAD" not in text[:2000] and "0 INDI" not in text and " INDI" not in text:
        raise ValueError("Ce fichier ne ressemble pas à un GEDCOM.")
    return text, warnings


def api_compare(data):
    ta, wa = decode_ged(data["a"])
    tb, wb = decode_ged(data["b"])
    res = gedcom_tools.find_duplicates(ta, tb, min_score=int(data.get("min_score", 45)))
    res["warnings"] = wa + wb
    return res


def api_merge(data):
    ta, _ = decode_ged(data["a"])
    tb, _ = decode_ged(data["b"])
    pairs = [tuple(p) for p in data.get("pairs", [])]
    ged, report = gedcom_tools.merge_gedcoms(
        ta, tb, pairs, name_b=data.get("b_name") or "fichier B",
        conflict_notes=bool(data.get("conflict_notes", True)),
        name_variants=bool(data.get("name_variants", True)))
    return {"ged": ged, "report": report}


def api_status(_data):
    return {"app": APP_ID, "version": VERSION, "python": sys.version.split()[0],
            "compile": FROZEN}


def api_ping(_data):
    return {"ok": True}


def api_quit(_data):
    def stop():
        SERVER["httpd"].shutdown()
        win = SERVER.get("window")
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
    threading.Timer(0.5, stop).start()
    return {"ok": True}


class WindowApi:
    """Fonctions appelées par la page quand elle est affichée dans la fenêtre de l'application
    (pas de téléchargement possible comme dans un navigateur : boîte « Enregistrer sous »)."""

    def save_file(self, text, name):
        import webview
        win = SERVER.get("window")
        kind = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        res = win.create_file_dialog(kind, save_filename=name or "fichier.ged")
        if not res:
            return {"ok": False}
        path = res if isinstance(res, str) else res[0]
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return {"ok": True, "path": path}


ROUTES = {"/api/convert": api_convert, "/api/compare": api_compare,
          "/api/merge": api_merge, "/api/status": api_status,
          "/api/ping": api_ping, "/api/quit": api_quit}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(BASE, "static", "index.html"), "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        elif self.path == "/api/status":
            self.send_json(api_status({}))
        else:
            self.send_error(404)

    def do_POST(self):
        fn = ROUTES.get(self.path)
        if fn is None:
            self.send_error(404)
            return
        ACTIVITY["last"] = time.time()
        ACTIVITY["busy"] += 1
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            self.send_json(fn(data))
        except (ValueError, RuntimeError, KeyError) as exc:
            self.send_json({"error": str(exc)}, 400)
        except Exception as exc:   # erreur inattendue : on la montre pour pouvoir la signaler
            traceback.print_exc()
            self.send_json({"error": f"Erreur interne : {exc}"}, 500)
        finally:
            ACTIVITY["busy"] -= 1
            ACTIVITY["last"] = time.time()


def free_port(preferred=8765):
    for port in [preferred] + list(range(8766, 8800)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


def already_running(port=8765):
    """Si l'application tourne déjà, on rouvre simplement la page."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=0.7) as r:
            return json.loads(r.read()).get("app") == APP_ID
    except Exception:
        return False


def watchdog():
    while True:
        time.sleep(min(15, max(1, IDLE_LIMIT // 4)))
        if ACTIVITY["busy"] == 0 and time.time() - ACTIVITY["last"] > IDLE_LIMIT:
            SERVER["httpd"].shutdown()
            return


def main():
    if already_running():
        if "--navigateur" in sys.argv:
            webbrowser.open("http://127.0.0.1:8765/")
        return
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    SERVER["httpd"] = server
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Application lancée : {url}")
    print("Laissez cette fenêtre ouverte pendant l'utilisation ; Ctrl+C pour arrêter.")
    if "--navigateur" not in sys.argv and "--no-browser" not in sys.argv:
        try:
            import webview                       # fenêtre propre à l'application
        except Exception:
            webview = None
        if webview is not None:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            SERVER["window"] = webview.create_window(
                "Généalogie GEDCOM", url, js_api=WindowApi(), width=1100, height=820,
                min_size=(800, 600))
            try:
                webview.start()                  # rend la main quand la fenêtre est fermée
                server.shutdown()
                server.server_close()
                return
            except Exception as e:               # pas d'affichage possible : navigateur
                print("Fenêtre impossible, ouverture dans le navigateur :", e)
                SERVER.pop("window", None)
                if FROZEN:
                    threading.Thread(target=watchdog, daemon=True).start()
                webbrowser.open(url)
                try:
                    while SERVER["httpd"] is server and server.socket.fileno() != -1:
                        time.sleep(1)
                        if getattr(server, "_BaseServer__shutdown_request", False):
                            break
                except KeyboardInterrupt:
                    server.shutdown()
                server.server_close()
                return
    if FROZEN or "--auto-exit" in sys.argv:
        threading.Thread(target=watchdog, daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.")
    server.server_close()


if __name__ == "__main__":
    main()
