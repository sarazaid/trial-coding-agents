"""Captures d'écran de n'importe quelle page, avec les données de démonstration (recette visuelle).

    python -m scripts.captures --sortie DOSSIER --nom NOM [options] chemin [chemin…]
    python -m scripts.captures --sortie DOSSIER --nom avant --toutes
    python -m scripts.captures --sortie DOSSIER --nom vide --compte "Nouveau compte" /app /app/liens
    python -m scripts.captures --sortie DOSSIER --nom x --public / /tarifs --attendu-404 /page-inconnue
    python -m scripts.captures --sortie DOSSIER --nom admin-vide --base-vide --compte "Admin démo" /admin /admin/videos
    python -m scripts.captures --sortie DOSSIER --nom en --langue en /app/reglages /app/liens

Crée une base SQLite et un DATA_DIR jetables sous `.cache/captures/`, y pose scripts/seed_demo.py, lance
l'application sur un port libre (aucune clé externe : rien ne sort de la machine), capture chaque chemin à
chaque largeur (1440×900 de bureau, 390×844 de mobile) en pleine page, puis arrête le serveur par son PID.
Fichiers : `<nom>-<chemin>-<largeur>.jpg` dans --sortie. Pour chaque page : code HTTP, hauteur, redirection,
« DÉBORDEMENT HORIZONTAL », erreurs de console. Code de sortie 1 si une page répond 400 ou plus.

Par défaut la session est celle de la connexion de développement (compte « Démo ») ; `--public` s'en passe.
`--langue` choisit la langue comme le fait le menu des langues (POST /langue : application, connexion, inscription).
Dans un chemin, `{repère}` désigne un objet de démonstration : {reperes}.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import unicodedata
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from scripts import seed_demo

RACINE = Path(__file__).resolve().parent.parent
HAUTEUR_MAX = 7000
MOBILE_JUSQUA = 500   # largeur en dessous de laquelle le navigateur se présente comme un téléphone

# Toutes les pages, d'après les routes de voilaclip/web/public.py, auth.py et appui.py. Une page nouvelle
# s'ajoute ici : tests/test_seed_demo.py refuse une route GET qui ne figure dans aucune de ces listes.
PAGES_PUBLIQUES = (
    "/", "/streamers-twitch", "/youtube-shorts", "/tiktok-reels", "/detection-moments-forts", "/montage-shorts",
    "/posts-et-publication", "/jeux", "/tarifs", "/contact", "/mentions-legales", "/confidentialite", "/blog",
    "/blog/{article}", "/connexion", "/inscription", "/mot-de-passe", "/conditions",
    # Versions anglaises (les autres langues retombent sur l'anglais tant qu'elles ne sont pas traduites).
    "/en", "/en/twitch-streamers", "/en/youtube-shorts", "/en/tiktok-reels", "/en/highlight-detection",
    "/en/short-editing", "/en/posts-and-publishing", "/en/games", "/en/pricing", "/en/contact",
    "/p/{partage}", "/p/{partage_selection}",   # pages publiques des liens de partage (un short, une sélection)
    "/dev/film",   # démonstration du bloc du film (public/_film.html), fermée en production
    # « Signaler un contenu » (lot « créatif ») : ses six langues.
    "/signaler-un-contenu", "/en/report-content", "/es/denunciar-contenido", "/de/inhalt-melden",
    "/it/segnala-contenuto", "/pt/denunciar-conteudo",
    # Le faire soi-même avec Claude Code, ou avec VoilaClip (lot « comparatif ») : français et anglais.
    "/faire-ses-shorts-soi-meme", "/en/make-your-own-shorts",
)
PAGES_APPLICATION = (
    "/app", "/app/videos", "/app/sources/{source}", "/app/sources/{source_analyse}", "/app/sources/{source_echec}",
    "/app/shorts/{short}", "/app/shorts/{short_publie}", "/app/shorts/{short_echec}", "/app/shorts/{short_valide}",
    "/app/shorts/{short_programme}", "/app/shorts/{short_echec_publication}", "/app/tableau-de-bord",
    "/app/calendrier", "/app/publications", "/app/liens", "/app/connexions", "/app/reglages", "/app/abonnement",
    "/app/partages",
    "/app/bibliotheque",
    "/app/compte", "/app/equipe",
    "/app/conseils",
    # Publication assistée de Snapchat et de Reddit (voilaclip/assiste.py) : l'onglet « À la main » d'un short.
    "/app/shorts/{short}?reseau=snapchat", "/app/shorts/{short}?reseau=reddit",
)
# Tableau de bord d'administration : ouvert avec « Admin démo » (scripts/seed_admin.py), 404 pour tout autre.
PAGES_ADMIN = (
    "/admin", "/admin/videos", "/admin/detection", "/admin/humeurs", "/admin/audience", "/admin/couts",
    "/admin/espaces", "/admin/espaces/{espace}", "/admin/demandes", "/admin/sante", "/admin/annotation",
    "/admin/annotation/{source}",
    "/admin/croissance",
    "/admin/blog", "/admin/blog/{article}",
    "/admin/signalements", "/admin/espaces/{espace}/bibliotheque",   # lot « créatif » : signalements et retrait
    "/admin/liens",   # liens suivis : liste et coupure (lot « entrées », audit du 16/11)
    "/admin/prospection",   # prospection des streamers (lot « prospection », 20/11)
    # Onglet « Ambassadeur » (lot « ambassadeur », 21/11) : ambassadeurs et administrateurs seulement, 404 pour tout autre.
    "/app/ambassadeur", "/app/ambassadeur?pour={ambassadeur}", "/app/ambassadeur/communautes/{communaute}",
    "/app/ambassadeur/pilotage",
)
PAGES_INTROUVABLES = ("/page-introuvable",)   # la page 404 fait partie du site
# Routes GET qui ne sont pas des pages à capturer : API, fichiers, allers-retours OAuth, fichiers des moteurs.
HORS_PAGES = ("/api/", "/auth/", "/webhooks/", "/media/", "/l/", "/public/", "/static", "/invitation/",
              "/sante", "/sitemap.xml", "/robots.txt", "/llms.txt", "/{key}.txt", "/admin/media/",
              "/p/{jeton}/",   # fichiers d'un lien de partage (vidéo, miniature)
              # Lot « créatif » : fichiers de la bibliothèque (espace, administration), choix d'un espace (renvoi).
              "/app/bibliotheque/{media_id}/", "/admin/bibliotheque/", "/admin/signalements/",
              # Lot « réseaux » : écrans qui ne s'ouvrent qu'avec le service de publication réglé et un compte relié
              # (sinon un renvoi vers « Comptes reliés ») ; testés par tests/test_reseaux_nouveaux.py.
              "/app/connexions/telegram", "/app/connexions/bluesky", "/app/connexions/{conn_id}/")

# Variables vidées dans l'application lancée : aucun service extérieur n'est joignable.
CLES_EXTERNES = (
    "OPENAI_BASE_URL", "OPENAI_API_KEY", "TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "TWITCH_EVENTSUB_SECRET",
    "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_LOGIN_CLIENT_ID", "GOOGLE_LOGIN_CLIENT_SECRET",
    "ZERNIO_API_KEY", "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET",
    "REVENUEOS_API_KEY", "REVENUEOS_FROM", "REVENUEOS_SYNC_KEY", "CONTACT_BACKEND_URL", "ANALYTICS_SRC",
    "ADMIN_API_TOKEN", "STREAMING_ERP_KEY", "INDEXNOW_KEY", "LIVE_HOST", "LIVE_HOOK_SECRET", "SECRET_KEY",
    "TOKENS_KEY", "OPENPANEL_CLIENT_ID", "OPENPANEL_API_URL",
    "YOUTUBE_API_KEY", "REVENUEOS_PROSPECTION_KEY", "REVENUEOS_COLD_DOMAIN",   # prospection : rien ne part
    # Stockage objet : les captures rangent leurs données fictives sur le disque jetable, jamais dans un bucket.
    "S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_PREFIXE",
)
# Arrête les minuteries de la page avant la mesure : une page qui se recharge seule (« Mes vidéos » interroge
# l'état des vidéos toutes les 3 s) changerait sinon sous la capture.
GEL = "() => { const n = setTimeout(() => {}, 0); for (let i = 0; i <= n; i++) { clearTimeout(i); clearInterval(i); } }"
# Fait défiler la page une fois : images paresseuses et contenus révélés au défilement sont chargés.
DEFILEMENT = """async (max) => {
  const h = Math.min(document.documentElement.scrollHeight, max);
  for (let y = 0; y < h; y += Math.max(300, window.innerHeight * 0.8)) {
    window.scrollTo(0, y); await new Promise((r) => setTimeout(r, 40));
  }
  window.scrollTo(0, 0); await new Promise((r) => setTimeout(r, 60));
}"""
# Attend les vidéos de la page, puis que le disque d'attente de leurs commandes natives s'efface.
VIDEOS = """async () => {
  const videos = [...document.querySelectorAll("video")].filter((v) => v.currentSrc || v.src);
  if (!videos.length) return;
  await Promise.all(videos.map((v) => (v.readyState >= 2 || v.error) ? null : new Promise((fin) => {
    v.addEventListener("loadeddata", fin, { once: true }); v.addEventListener("error", fin, { once: true });
    setTimeout(fin, 4000);
  })));
  await new Promise((fin) => setTimeout(fin, 900));
}"""
MESURE = """() => ({
  hauteur: Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0),
  large: document.documentElement.scrollWidth, visible: document.documentElement.clientWidth })"""


class Indisponible(RuntimeError):
    """L'application de démonstration n'a pas pu être lancée (le message dit pourquoi)."""


def reperes() -> str:
    return ", ".join("{" + nom + "}" for nom in seed_demo.REPERES)


def resoudre(chemin: str) -> str:
    """Remplace les repères `{source}`, `{short}`, `{article}`… par les identifiants de démonstration."""
    for nom, valeur in seed_demo.REPERES.items():
        chemin = chemin.replace("{" + nom + "}", valeur)
    return chemin


def slug(chemin: str) -> str:
    """« / » → accueil ; « /app/shorts/{short} » → app-shorts-short ; un identifiant de 32 caractères
    hexadécimaux est réduit à ses 8 premiers."""
    texte = re.sub(r"(?<![0-9a-f])([0-9a-f]{8})[0-9a-f]{24}(?![0-9a-f])", r"\1", chemin.lower())
    texte = "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", texte).strip("-")[:80] or "accueil"


# ---------------------------------------------------------------- l'application de démonstration

def _port_libre() -> int:
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def _repond(base: str) -> bool:
    """/sante répond 200 (sans passer par un éventuel mandataire du poste)."""
    ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with ouvreur.open(f"{base}/sante", timeout=2) as reponse:
            return reponse.status == 200
    except OSError:
        return False


def _fin(journal: Path, lignes: int = 40) -> str:
    try:
        return "\n".join(journal.read_text(encoding="utf-8", errors="replace").splitlines()[-lignes:])
    except OSError:
        return ""


def _arreter(serveur: subprocess.Popen | None) -> None:
    """Arrête le serveur lancé ici, par son PID : jamais par son nom (d'autres tournent sur la machine)."""
    if serveur is None or serveur.poll() is not None:
        return
    serveur.terminate()
    try:
        serveur.wait(timeout=10)
    except subprocess.TimeoutExpired:
        serveur.kill()
        serveur.wait(timeout=10)


@contextmanager
def application(nom: str = "essai", extras: dict[str, str] | None = None, *,
                vide: bool = False) -> Iterator[tuple[str, Path]]:
    """Lance l'application sur une base jetable remplie par scripts/seed_demo.py ; rend son adresse et le
    journal du serveur. À la sortie (même sur une erreur) le serveur est arrêté et le dossier supprimé.
    `vide` : la base ne reçoit que l'administrateur de démonstration (scripts/seed_admin.py --seul), pour
    voir les écrans de /admin sans aucune donnée."""
    dossier = RACINE / ".cache" / "captures" / f"{nom}-{os.getpid()}"
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True)
    base = f"http://127.0.0.1:{_port_libre()}"
    env = dict(os.environ)
    env.update(dict.fromkeys(CLES_EXTERNES, ""))
    env.update(VOILACLIP_ENV="dev", DEV_LOGIN="1", BETA="0", BASE_URL=base, TRANSCRIBE_BACKEND="none", STOCKAGE="local",
               DATABASE_URL=f"sqlite:///{(dossier / 'demo.db').as_posix()}", DATA_DIR=str(dossier / "data"),
               PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    env.update(extras or {})
    journal = dossier / "serveur.log"
    serveur: subprocess.Popen | None = None
    try:
        # --admin : la matière de /admin (d'autres espaces, « Admin démo ») ; les comptes « Démo » et vide n'en changent pas.
        commande = ["scripts.seed_admin", "--seul"] if vide else ["scripts.seed_demo", "--admin"]
        graine = subprocess.run([sys.executable, "-m", *commande], cwd=RACINE, env=env, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", check=False)
        if graine.returncode != 0:
            raise Indisponible(f"données de démonstration non posées (code {graine.returncode}) :\n"
                               f"{graine.stderr[-3000:]}")
        print(graine.stdout.strip(), flush=True)
        with journal.open("w", encoding="utf-8") as sortie:
            serveur = subprocess.Popen([sys.executable, "-m", "uvicorn", "voilaclip.web.app:app", "--host",
                                        "127.0.0.1", "--port", base.rsplit(":", 1)[1], "--log-level", "warning"],
                                       cwd=RACINE, env=env, stdout=sortie, stderr=subprocess.STDOUT)
        limite = time.monotonic() + 90
        while not _repond(base):
            if serveur.poll() is not None or time.monotonic() > limite:
                raise Indisponible(f"l'application n'a pas démarré sur {base} :\n{_fin(journal)}")
            time.sleep(0.25)
        print(f"Application lancée sur {base} (PID {serveur.pid})", flush=True)
        yield base, journal
    finally:
        _arreter(serveur)
        shutil.rmtree(dossier, ignore_errors=True)


# ---------------------------------------------------------------- les captures

def session(navigateur, base: str, largeur: int, theme: str = "clair", compte: str | None = None,
            langue: str = ""):
    """Un contexte de navigateur à cette largeur, connecté au compte donné (None : visiteur sans session).
    `langue` : la langue choisie par le menu des langues (cookie, et compte s'il y en a un)."""
    mobile = largeur <= MOBILE_JUSQUA
    contexte = navigateur.new_context(
        viewport={"width": largeur, "height": 844 if mobile else 900}, device_scale_factor=1, is_mobile=mobile,
        has_touch=mobile, color_scheme="dark" if theme == "sombre" else "light", locale="fr-FR",
        timezone_id="Europe/Paris")
    if compte is not None:
        # Le contrôle d'origine de voilaclip/web/app.py exige l'en-tête Origin sur tout POST.
        reponse = contexte.request.post(f"{base}/auth/dev", form={"name": compte}, headers={"Origin": base},
                                        max_redirects=0)
        if reponse.status != 303:
            contexte.close()
            raise Indisponible(f"connexion de développement refusée pour « {compte} » (code {reponse.status})")
    if langue:
        reponse = contexte.request.post(f"{base}/langue", form={"langue": langue, "suite": "/"},
                                        headers={"Origin": base}, max_redirects=0)
        if reponse.status != 303:
            contexte.close()
            raise Indisponible(f"choix de la langue « {langue} » refusé (code {reponse.status})")
    return contexte


def _patienter(page, delai: int = 8000) -> None:
    """Attend que le réseau se taise, sans en faire une condition : une page qui interroge le serveur en
    continu est capturée quand même."""
    from playwright.sync_api import TimeoutError as Delai

    try:
        page.wait_for_load_state("networkidle", timeout=delai)
    except Delai:
        pass


def _capturer(page, base: str, chemin: str, fichier: Path, largeur: int, attendu: int | None) -> dict:
    """Ouvre la page, la mesure, écrit la capture. Rend ce qu'il faut afficher et si la page est en faute."""
    adresse = base + resoudre(chemin)
    erreurs: list[str] = []

    def console(message) -> None:
        ou = (message.location or {}).get("url", "")
        if message.type == "error" and ou != adresse:   # le code de la page elle-même est déjà affiché
            erreurs.append(f"{message.text}{f' ({ou})' if ou and ou not in message.text else ''}")

    def exception(erreur) -> None:
        erreurs.append(f"exception JavaScript : {erreur}")

    page.on("console", console)
    page.on("pageerror", exception)
    resultat = {"code": None, "notes": [], "erreurs": erreurs, "faute": True, "fichier": None}
    try:
        reponse = page.goto(adresse, wait_until="load", timeout=45000)
        resultat["code"] = reponse.status if reponse is not None else None
        for essai in range(3):
            try:
                _patienter(page)
                page.evaluate(GEL)
                page.evaluate(DEFILEMENT, HAUTEUR_MAX)
                _patienter(page, 4000)
                page.evaluate("() => document.fonts.ready.then(() => true)")
                page.evaluate(VIDEOS)
                mesure = page.evaluate(MESURE)
                deborde = mesure["large"] > mesure["visible"]
                # Un débordement se voit sur l'image : on capture jusqu'à deux largeurs d'écran.
                large = min(mesure["large"], 2 * largeur) if deborde else largeur
                page.screenshot(path=str(fichier), full_page=True, type="jpeg", quality=75, animations="disabled",
                                caret="hide", clip={"x": 0, "y": 0, "width": large,
                                                    "height": min(mesure["hauteur"], HAUTEUR_MAX)})
                break
            except Exception as exc:   # la page a navigué sous la capture : on recommence
                texte = str(exc).lower()
                if essai == 2 or not ("navigat" in texte or "context" in texte):
                    raise
                page.wait_for_load_state("load", timeout=15000)
        resultat["fichier"] = fichier.name
        coupe = f", coupée à {HAUTEUR_MAX}" if mesure["hauteur"] > HAUTEUR_MAX else ""
        resultat["notes"].append(f"hauteur {mesure['hauteur']} px{coupe}")
        arrivee = page.url[len(base):] or "/"
        if arrivee.split("#")[0] != resoudre(chemin).split("#")[0]:
            resultat["notes"].append(f"redirigée vers {arrivee}")
        if deborde:
            resultat["notes"].append(f"DÉBORDEMENT HORIZONTAL ({mesure['large']} px pour {mesure['visible']})")
    except Exception as exc:   # noqa: BLE001 - une page en panne n'arrête pas les suivantes
        resultat["notes"].append(f"capture impossible : {str(exc).splitlines()[0][:200]}")
    finally:
        page.remove_listener("console", console)
        page.remove_listener("pageerror", exception)
    code = resultat["code"]
    if attendu is None:
        resultat["faute"] = code is None or code >= 400 or resultat["fichier"] is None
    else:
        resultat["faute"] = code != attendu or resultat["fichier"] is None
        if code != attendu:
            resultat["notes"].append(f"{attendu} attendu")
    return resultat


def capturer(base: str, sortie: Path, nom: str, lots: list[dict], largeurs: list[int], theme: str,
             langue: str = "") -> list[dict]:
    """Capture chaque lot (marque, compte, chemins, introuvables) à chaque largeur ; affiche une ligne par page."""
    from playwright.sync_api import sync_playwright

    resultats = []
    with sync_playwright() as p:
        navigateur = p.chromium.launch()
        try:
            for lot in lots:
                etiquette = f"{nom}-{lot['marque']}" if lot["marque"] else nom
                qui = f"compte « {lot['compte']} »" if lot["compte"] else "sans session"
                print(f"— {qui}{' (fichiers « ' + etiquette + '-… »)' if lot['marque'] else ''}", flush=True)
                for largeur in largeurs:
                    contexte = session(navigateur, base, largeur, theme, lot["compte"], langue)
                    page = contexte.new_page()
                    cibles = [(c, None) for c in lot["chemins"]] + [(c, 404) for c in lot["introuvables"]]
                    for chemin, attendu in cibles:
                        fichier = sortie / f"{etiquette}-{slug(chemin)}-{largeur}.jpg"
                        r = _capturer(page, base, chemin, fichier, largeur, attendu)
                        resultats.append(r)
                        print(f"{'ÉCHEC ' if r['faute'] else ''}[{r['code'] or '—'}] {chemin} · {largeur} px → "
                              f"{r['fichier'] or 'aucune image'} · {' · '.join(r['notes'])}", flush=True)
                        for erreur in r["erreurs"][:8]:
                            print(f"      console : {erreur[:300]}", flush=True)
                    contexte.close()
        finally:
            navigateur.close()
    return resultats


def _lots(args) -> list[dict]:
    """Ce qu'il faut capturer : marque du nom de fichier, compte (None : sans session), chemins, chemins en 404."""
    def lot(compte: str | None, chemins, introuvables=(), marque: str = "") -> dict:
        return {"marque": marque, "compte": compte, "chemins": list(chemins), "introuvables": list(introuvables)}

    lots = []
    if args.chemins or args.attendus_404:
        lots.append(lot(None if args.public else args.compte, args.chemins, args.attendus_404))
    if args.toutes:
        lots.append(lot(None, PAGES_PUBLIQUES, PAGES_INTROUVABLES))
        sans_objet = [c for c in PAGES_APPLICATION if "{" not in c]
        if not args.public and args.compte == seed_demo.NOM_DEMO:
            lots += [lot(seed_demo.NOM_DEMO, PAGES_APPLICATION), lot(seed_demo.NOM_VIDE, sans_objet, marque="vide"),
                     lot(seed_demo.NOM_ADMIN, PAGES_ADMIN, marque="admin")]
        elif not args.public:   # un autre compte ne possède pas les objets de démonstration
            lots.append(lot(args.compte, sans_objet))
    return lots


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").replace("{reperes}", reperes()),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("chemins", nargs="*", metavar="chemin", help="chemins à capturer, par exemple / /tarifs /app")
    ap.add_argument("--sortie", required=True, help="dossier où écrire les images")
    ap.add_argument("--nom", required=True, help="préfixe des fichiers (lettres, chiffres, point, tiret, souligné)")
    ap.add_argument("--public", action="store_true", help="sans session (visiteur du site)")
    ap.add_argument("--compte", default=seed_demo.NOM_DEMO,
                    help=f"nom de la connexion de développement (défaut « {seed_demo.NOM_DEMO} » ; "
                         f"« {seed_demo.NOM_VIDE} » : le compte vide)")
    ap.add_argument("--largeurs", default="1440,390", help="largeurs séparées par des virgules (défaut 1440,390)")
    ap.add_argument("--theme", choices=("clair", "sombre"), default="clair", help="prefers-color-scheme du navigateur")
    ap.add_argument("--toutes", action="store_true",
                    help="toutes les pages : site public sans session, application avec « Démo », puis avec le "
                         "compte vide (fichiers « <nom>-vide-… ») ; avec --public, le site public seulement")
    ap.add_argument("--attendu-404", nargs="+", default=[], dest="attendus_404", metavar="chemin",
                    help="chemins qui doivent répondre 404 (capturés, sans faire échouer la commande)")
    ap.add_argument("--base-vide", action="store_true", dest="base_vide",
                    help=f"base sans aucune donnée, avec le seul administrateur « {seed_demo.NOM_ADMIN} » "
                         "(écrans vides de /admin ; les repères {…} n'y existent pas)")
    ap.add_argument("--langue", default="", choices=("", "fr", "en", "es", "de", "it", "pt"),
                    help="langue choisie par le menu des langues avant les captures (défaut : celle du compte, "
                         "sinon le français du navigateur)")
    ap.add_argument("--env", action="append", default=[], metavar="CLÉ=VALEUR",
                    help="variable d'environnement de l'application lancée (répétable), par exemple BETA=1")
    args = ap.parse_intermixed_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", args.nom):
        ap.error("--nom : lettres, chiffres, point, tiret et souligné seulement")
    try:
        largeurs = [int(valeur) for valeur in args.largeurs.split(",") if valeur.strip()]
    except ValueError:
        ap.error("--largeurs : des nombres séparés par des virgules")
    if not largeurs or min(largeurs) < 240 or max(largeurs) > 3840:
        ap.error("--largeurs : entre 240 et 3840")
    if any("=" not in e for e in args.env):
        ap.error("--env : CLÉ=VALEUR")
    lots = _lots(args)
    if not lots:
        ap.error("donne au moins un chemin, ou --toutes")
    for chemin in (c for lot in lots for c in (*lot["chemins"], *lot["introuvables"])):
        if not chemin.startswith("/") or "{" in resoudre(chemin):
            ap.error(f"chemin invalide : {chemin} (il commence par / ; repères connus : {reperes()})")

    def interrompre(_signal, _cadre) -> None:   # un SIGTERM passe par les « finally » : le serveur est arrêté
        raise KeyboardInterrupt

    for nom_du_signal in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, nom_du_signal):
            signal.signal(getattr(signal, nom_du_signal), interrompre)
    sortie = Path(args.sortie).resolve()
    sortie.mkdir(parents=True, exist_ok=True)
    debut = time.monotonic()
    try:
        with application(args.nom, dict(e.split("=", 1) for e in args.env), vide=args.base_vide) as (base, journal):
            resultats = capturer(base, sortie, args.nom, lots, largeurs, args.theme, args.langue)
            serveur_dit = _fin(journal, 60) if any((r["code"] or 0) >= 500 for r in resultats) else ""
    except KeyboardInterrupt:
        print("Interrompu.", file=sys.stderr)
        return 130
    except ImportError as exc:
        print(f"Playwright manque ici ({exc}) : lance les captures sur la machine de développement.", file=sys.stderr)
        return 3
    except Indisponible as exc:
        print(f"Captures impossibles : {exc}", file=sys.stderr)
        return 3

    fautes = sum(1 for r in resultats if r["faute"])
    debordements = sum(1 for r in resultats if any("DÉBORDEMENT" in note for note in r["notes"]))
    bavardes = sum(1 for r in resultats if r["erreurs"])
    images = sum(1 for r in resultats if r["fichier"])
    print(f"{images} image(s) dans {sortie} en {time.monotonic() - debut:.0f} s · {fautes} page(s) en échec · "
          f"{debordements} débordement(s) horizontal(aux) · {bavardes} page(s) avec des erreurs de console", flush=True)
    if serveur_dit:
        print(f"Journal du serveur (fin) :\n{serveur_dit}", flush=True)
    return 1 if fautes else 0


if __name__ == "__main__":
    sys.exit(main())
