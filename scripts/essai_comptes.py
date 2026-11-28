"""Essai de bout en bout des comptes dans un VRAI navigateur (Chromium, Playwright).

    python -m scripts.essai_comptes [--sortie DOSSIER]

Lance l'application sur un port libre (base jetable, comme scripts/captures.py) et déroule, en cliquant comme
une personne : inscription → e-mail de vérification → déconnexion → connexion par mot de passe → mot de passe
oublié → nouveau mot de passe → invitation d'équipe acceptée par un SECOND navigateur → suppression des comptes.

Aucun e-mail ne sort de la machine : l'envoi est « configuré » vers un faux service local, lancé ici, qui
range chaque message reçu (adresses d'un sous-domaine qui n'existe pas). C'est ce genre d'essai qui voit ce
que les tests ne voient pas : un formulaire dont le navigateur envoie « Origin: null », un cookie qui ne
revient pas, un bouton qui ne mène nulle part. Code de sortie 1 si une étape échoue ; avec --sortie, une
capture d'écran de la page fautive y est écrite.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from scripts import captures

ADRESSE = "lea@essai-comptes.voilaclip.fr"      # sous-domaine sans boîte : rien n'y est jamais envoyé pour de vrai
MDP, NOUVEAU_MDP = "un-secret-de-recette-2026", "un-autre-secret-de-recette"
ATTENTE = 15000


class Echec(RuntimeError):
    pass


class _FauxEnvoi(BaseHTTPRequestHandler):
    """Faux service d'envoi : accepte `POST /v1/mail/transactional` et garde le message."""

    recus: ClassVar[list[dict]] = []

    def do_POST(self):   # nom imposé par http.server
        corps = self.rfile.read(int(self.headers.get("content-length") or 0))
        try:
            message = json.loads(corps)
        except ValueError:
            message = {}
        message["cle"] = self.headers.get("Idempotency-Key", "")
        _FauxEnvoi.recus.append(message)
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *args):
        pass


def _dernier_lien(sorte: str, depuis: int) -> str:
    """Le lien du dernier message de cette étiquette reçu par le faux service (attend jusqu'à 10 s)."""
    limite = time.monotonic() + 10
    while time.monotonic() < limite:
        for message in reversed(_FauxEnvoi.recus[depuis:]):
            if sorte in (message.get("tags") or []):
                trouve = re.search(r"https?://\S+", message.get("text", ""))
                if trouve:
                    return trouve.group(0)
        time.sleep(0.2)
    raise Echec(f"aucun e-mail « {sorte} » reçu par le faux service d'envoi")


class Essai:
    def __init__(self, base: str, sortie: Path | None, photos: bool = False):
        self.base, self.sortie, self.etapes, self.photos = base, sortie, 0, photos and sortie is not None
        self.refus: list[str] = []
        self.voulu = False     # vrai le temps d'un envoi dont on ATTEND un refus (mot de passe trop court…)

    def surveiller(self, page, qui: str) -> None:
        """Note tout ce qu'un vrai navigateur signalerait : réponse 4xx/5xx inattendue, erreur JavaScript."""
        def reponse(r):
            if r.status >= 400 and "/static/" not in r.url and not self.voulu:
                self.refus.append(f"{qui} : {r.status} {r.request.method} {r.url.replace(self.base, '')}")
        page.on("response", reponse)
        page.on("pageerror", lambda e: self.refus.append(f"{qui} : exception JavaScript : {e}"))

    def photo(self, page, nom: str) -> None:
        """Avec --photos : l'écran tel que la personne le voit à cette étape (pleine page), dans --sortie."""
        if self.photos:
            self.sortie.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(self.sortie / f"essai-{nom}.jpg"), full_page=True, type="jpeg", quality=72)

    def ok(self, texte: str) -> None:
        self.etapes += 1
        print(f"  ✓ {self.etapes:>2}. {texte}", flush=True)

    def attendre(self, page, chemin: str) -> None:
        try:
            page.wait_for_url(lambda url: url.replace(self.base, "").split("?")[0] == chemin, timeout=ATTENTE)
        except Exception as exc:
            raise Echec(f"attendu {chemin}, la page est restée sur {page.url.replace(self.base, '')} "
                        f"— {self.message(page)}") from exc

    @staticmethod
    def message(page) -> str:
        textes = [t.strip() for t in page.locator(".flash").all_inner_texts()]
        return " | ".join(t for t in textes if t) or "(aucun message)"

    def exige(self, condition: bool, texte: str, page=None) -> None:
        if not condition:
            raise Echec(texte + (f" — page {page.url.replace(self.base, '')} : {self.message(page)}" if page else ""))

    def envoyer(self, page, selecteur: str, voulu: bool = False) -> None:
        """Clique sur le bouton d'un formulaire et attend la page qui suit (redirections comprises)."""
        self.voulu = voulu
        try:
            with page.expect_navigation(wait_until="load", timeout=ATTENTE):
                page.locator(selecteur).first.click()
        finally:
            self.voulu = False

    def deconnecter(self, page) -> None:
        self.envoyer(page, 'form[action="/auth/deconnexion"] button')
        self.attendre(page, "/")


def derouler(essai: Essai, navigateur) -> None:
    base = essai.base
    lea_ctx = navigateur.new_context(locale="fr-FR", viewport={"width": 1280, "height": 900})
    lea = lea_ctx.new_page()
    essai.surveiller(lea, "Léa")

    # 1. Inscription : une personne met plus de deux secondes à remplir un formulaire.
    lea.goto(f"{base}/connexion")
    lea.get_by_role("link", name="Créer un compte").click()
    essai.attendre(lea, "/inscription")
    lea.fill("#i-email", ADRESSE)
    lea.fill("#i-mdp", MDP)
    lea.fill("#i-nom", "Léa de la recette")
    lea.wait_for_timeout(2600)
    recus = len(_FauxEnvoi.recus)
    essai.envoyer(lea, "#inscription button[type=submit]")
    essai.attendre(lea, "/app")
    essai.exige("Bienvenue" in essai.message(lea), "message de bienvenue absent", lea)
    essai.ok("inscription par adresse et mot de passe : session ouverte, arrivée sur /app")

    # 2. Adresse à confirmer : bandeau, import refusé, puis le lien reçu par e-mail.
    essai.exige(lea.locator("#bandeau-verification").count() == 1, "bandeau « confirme ton adresse » absent", lea)
    essai.photo(lea, "app-bandeau")
    essai.voulu = True      # ce refus est attendu
    refus = lea.evaluate("""async () => {
        const r = await fetch("/api/uploads", {method: "POST", headers: {"content-type": "application/json"},
                                               body: JSON.stringify({filename: "live.mp4", size: 1000})});
        return [r.status, (await r.json()).erreur || ""]; }""")
    essai.exige(refus[0] == 400 and "Confirme" in refus[1], f"import non refusé avant vérification : {refus}")
    essai.voulu = False
    lien = _dernier_lien("verification-adresse", recus)
    essai.exige(lien.startswith(f"{base}/auth/verification/cx_"), f"lien de vérification inattendu : {lien[:60]}")
    lea.goto(lien)
    essai.photo(lea, "verification")
    essai.envoyer(lea, "#verification button[type=submit]")
    essai.attendre(lea, "/app")
    essai.exige("Adresse confirmée" in essai.message(lea), "confirmation non annoncée", lea)
    essai.exige(lea.locator("#bandeau-verification").count() == 0, "le bandeau est resté après la confirmation", lea)
    lea.goto(lien)
    essai.exige(lea.locator("#verification").count() == 0, "le lien de vérification resservirait", lea)
    essai.ok("e-mail de vérification reçu, lien ouvert, bouton cliqué : adresse confirmée, lien à usage unique")

    # 3. Déconnexion, puis connexion par mot de passe (un mauvais d'abord).
    lea.goto(f"{base}/app")
    essai.deconnecter(lea)
    lea.goto(f"{base}/app")
    essai.attendre(lea, "/connexion")
    lea.fill("#c-email", ADRESSE)
    lea.fill("#c-mdp", "pas-le-bon-secret")
    essai.envoyer(lea, "#connexion-mdp button[type=submit]")
    essai.attendre(lea, "/connexion")
    essai.exige("incorrect" in essai.message(lea), "mauvais mot de passe non signalé", lea)
    lea.fill("#c-email", ADRESSE)
    lea.fill("#c-mdp", MDP)
    essai.envoyer(lea, "#connexion-mdp button[type=submit]")
    essai.attendre(lea, "/app")
    essai.ok("déconnexion, mauvais mot de passe refusé, puis connexion par adresse et mot de passe")

    # 4. Mot de passe oublié.
    essai.deconnecter(lea)
    lea.goto(f"{base}/connexion")
    lea.get_by_role("link", name="Mot de passe oublié").click()
    essai.attendre(lea, "/mot-de-passe")
    recus = len(_FauxEnvoi.recus)
    lea.fill("#o-email", ADRESSE)
    essai.envoyer(lea, "#oubli button[type=submit]")
    essai.attendre(lea, "/mot-de-passe")
    essai.exige("Si un compte existe" in essai.message(lea), "réponse du mot de passe oublié absente", lea)
    lien = _dernier_lien("mot-de-passe", recus)
    essai.exige(lien.startswith(f"{base}/auth/mot-de-passe/cx_"), f"lien de mot de passe inattendu : {lien[:60]}")
    lea.goto(lien)
    lea.fill("#n-mdp", "court")
    lea.evaluate("document.querySelector('#n-mdp').removeAttribute('minlength')")   # le serveur doit refuser seul
    essai.envoyer(lea, "#nouveau-mdp button[type=submit]", voulu=True)
    lea.wait_for_selector(".flash--erreur", timeout=ATTENTE)
    essai.exige("trop court" in essai.message(lea), "mot de passe trop court accepté", lea)
    essai.photo(lea, "nouveau-mot-de-passe")
    lea.fill("#n-mdp", NOUVEAU_MDP)
    essai.envoyer(lea, "#nouveau-mdp button[type=submit]")
    essai.attendre(lea, "/app")
    essai.ok("mot de passe oublié : e-mail reçu, mot de passe faible refusé, nouveau mot de passe, session ouverte")

    # 5. L'ancien mot de passe ne vaut plus rien, le nouveau entre.
    essai.deconnecter(lea)
    for mot, attendu in ((MDP, "/connexion"), (NOUVEAU_MDP, "/app")):
        lea.goto(f"{base}/connexion")
        lea.fill("#c-email", ADRESSE)
        lea.fill("#c-mdp", mot)
        essai.envoyer(lea, "#connexion-mdp button[type=submit]")
        essai.attendre(lea, attendu)
    essai.ok("l'ancien mot de passe est refusé, le nouveau ouvre la session")

    # 6. Équipe : Léa invite, un second navigateur accepte.
    lea.goto(f"{base}/app/compte")
    essai.exige(lea.locator("#adresse .st--ok").count() >= 1, "la page Compte ne dit pas l'adresse confirmée", lea)
    essai.photo(lea, "compte")
    lea.get_by_role("link", name="Voir l'équipe").click()
    essai.attendre(lea, "/app/equipe")
    lea.fill("#e-nom", "Max")
    essai.envoyer(lea, "#inviter button[type=submit]")
    lea.wait_for_selector("#lien-invitation", timeout=ATTENTE)
    invitation = lea.inner_text("#lien-invitation").strip()
    essai.photo(lea, "equipe-lien")
    essai.exige(invitation.startswith(f"{base}/invitation/inv_"), f"lien d'invitation inattendu : {invitation[:60]}")
    lea.goto(invitation)          # Léa clique sur son propre lien « pour voir » : il ne doit pas être consommé
    essai.exige(lea.locator("#invitation").count() == 0 and "déjà partie" in essai.message(lea),
                "la personne qui invite pourrait consommer son propre lien", lea)
    max_ctx = navigateur.new_context(locale="fr-FR", viewport={"width": 390, "height": 844}, is_mobile=True,
                                     has_touch=True)
    max_ = max_ctx.new_page()
    essai.surveiller(max_, "Max")
    max_.goto(invitation)
    max_.reload()                 # ouvrir la page deux fois (aperçu d'une messagerie) ne consomme rien
    essai.exige("Léa de la recette" in max_.inner_text("main"), "la page d'invitation ne nomme pas l'espace", max_)
    essai.photo(max_, "invitation-mobile")
    essai.envoyer(max_, "#invitation button[type=submit]")
    essai.attendre(max_, "/app")
    essai.exige("Bienvenue dans l'espace" in essai.message(max_), "message d'arrivée dans l'espace absent", max_)
    max_.goto(f"{base}/app/equipe")
    lignes = max_.locator("#membres tr").count() - 1
    essai.exige(lignes == 2, f"{lignes} membre(s) vus par l'invité, 2 attendus", max_)
    essai.photo(max_, "equipe-mobile")
    essai.exige(max_.locator("#inviter").count() == 0 and max_.locator("#quitter").count() == 1,
                "un membre invité peut gérer les membres", max_)
    lea.goto(f"{base}/app/equipe")
    essai.exige(lea.locator("#membres tr").count() - 1 == 2, "la propriétaire ne voit pas le nouveau membre", lea)
    autre = navigateur.new_context(locale="fr-FR").new_page()
    autre.goto(invitation)
    essai.exige(autre.locator("#invitation").count() == 0, "le lien d'invitation resservirait", autre)
    essai.ok("invitation créée, non consommée par celle qui invite, acceptée par un second navigateur (mobile)")

    # 7. L'invité pose son adresse et son mot de passe, puis supprime son compte.
    max_.goto(f"{base}/app/compte")
    recus = len(_FauxEnvoi.recus)
    max_.fill("#a-email", "max@essai-comptes.voilaclip.fr")
    essai.envoyer(max_, 'form[action="/app/compte/adresse"] button')
    essai.attendre(max_, "/app/compte")
    essai.exige(max_.locator("#adresse-en-attente").count() == 1, "l'adresse déclarée n'est pas dite en attente", max_)
    essai.photo(max_, "compte-mobile")
    max_.goto(_dernier_lien("verification-adresse", recus))     # déclarée : enregistrée une fois le lien confirmé
    essai.envoyer(max_, "#verification button[type=submit]")
    essai.attendre(max_, "/app")
    max_.goto(f"{base}/app/compte")
    essai.exige(max_.locator("#adresse .st--ok").count() >= 1, "l'adresse confirmée de l'invité n'est pas enregistrée", max_)
    max_.fill("#m-nouveau", MDP)
    essai.envoyer(max_, 'form[action="/app/compte/mot-de-passe"] button')
    essai.attendre(max_, "/app/compte")
    essai.exige("Mot de passe créé" in essai.message(max_), "mot de passe de l'invité non créé", max_)
    max_.fill("#s-mdp", MDP)
    essai.envoyer(max_, 'form[action="/app/compte/supprimer"] button')
    essai.attendre(max_, "/")
    max_.goto(f"{base}/app")
    essai.attendre(max_, "/connexion")
    lea.goto(f"{base}/app/equipe")
    essai.exige(lea.locator("#membres tr").count() - 1 == 1, "le compte supprimé est encore dans l'équipe", lea)
    essai.ok("l'invité pose adresse et mot de passe, supprime son compte ; l'espace reste à sa propriétaire")

    # 8. Changer de mot de passe ferme les autres sessions (un troisième navigateur connecté en parallèle).
    tiers = navigateur.new_context(locale="fr-FR").new_page()
    tiers.goto(f"{base}/connexion")
    tiers.fill("#c-email", ADRESSE)
    tiers.fill("#c-mdp", NOUVEAU_MDP)
    essai.envoyer(tiers, "#connexion-mdp button[type=submit]")
    essai.attendre(tiers, "/app")
    lea.goto(f"{base}/app/compte")
    lea.fill("#m-actuel", NOUVEAU_MDP)
    lea.fill("#m-nouveau", MDP)
    essai.envoyer(lea, 'form[action="/app/compte/mot-de-passe"] button')
    essai.attendre(lea, "/app/compte")
    essai.exige("Mot de passe changé" in essai.message(lea), "changement de mot de passe non confirmé", lea)
    tiers.goto(f"{base}/app")
    essai.attendre(tiers, "/connexion")
    lea.goto(f"{base}/app")
    essai.attendre(lea, "/app")
    essai.ok("changer de mot de passe ferme l'autre session ouverte, pas celle qui change")

    # 9. Léa, seule dans son espace, supprime son compte : l'espace part avec elle, son mot de passe ne vaut plus rien.
    lea.goto(f"{base}/app/compte")
    lea.fill("#s-mdp", "pas-le-bon-secret")
    essai.envoyer(lea, 'form[action="/app/compte/supprimer"] button')
    essai.attendre(lea, "/app/compte")
    essai.exige("pas été supprimé" in essai.message(lea), "mauvaise confirmation de suppression non signalée", lea)
    lea.fill("#s-mdp", MDP)
    essai.envoyer(lea, 'form[action="/app/compte/supprimer"] button')
    essai.attendre(lea, "/")
    lea.goto(f"{base}/connexion")
    lea.fill("#c-email", ADRESSE)
    lea.fill("#c-mdp", MDP)
    essai.envoyer(lea, "#connexion-mdp button[type=submit]")
    essai.attendre(lea, "/connexion")
    essai.exige("incorrect" in essai.message(lea), "le compte supprimé se connecte encore", lea)
    essai.ok("seule dans son espace, Léa supprime son compte : espace supprimé, connexion refusée ensuite")

    essai.exige(not essai.refus, "réponses en erreur vues par le navigateur : " + " ; ".join(essai.refus))
    essai.ok("aucune réponse 4xx/5xx ni erreur JavaScript pendant tout le parcours")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sortie", default="", help="dossier où écrire une capture de la page fautive en cas d'échec")
    ap.add_argument("--photos", action="store_true",
                    help="avec --sortie : garde une image des écrans clés (bandeau, compte, équipe, invitation…)")
    ap.add_argument("--base", default="", metavar="DATABASE_URL",
                    help="base à utiliser à la place de la base SQLite jetable (une base Postgres VIDE et jetable)")
    args = ap.parse_args(argv)
    sortie = Path(args.sortie) if args.sortie else None
    from playwright.sync_api import Error as ErreurNavigateur
    from playwright.sync_api import sync_playwright

    faux = ThreadingHTTPServer(("127.0.0.1", 0), _FauxEnvoi)
    threading.Thread(target=faux.serve_forever, daemon=True).start()
    extras = {"REVENUEOS_BASE_URL": f"http://127.0.0.1:{faux.server_address[1]}", "REVENUEOS_API_KEY": "essai-local",
              "REVENUEOS_FROM": "essai@essai-comptes.voilaclip.fr", "SIGNUP_MODE": "ouvert"}
    if args.base:
        extras["DATABASE_URL"] = args.base
    code = 0
    try:
        with captures.application("essai-comptes", extras) as (base, journal), sync_playwright() as p:
            navigateur = p.chromium.launch()
            essai = Essai(base, sortie, args.photos)
            try:
                derouler(essai, navigateur)
                print(f"Essai des comptes : {essai.etapes} étapes réussies, {len(_FauxEnvoi.recus)} e-mail(s) "
                      "reçu(s) par le faux service d'envoi, aucun envoi réel.")
            except (Echec, ErreurNavigateur) as exc:   # une étape en échec : laquelle, et la fin du journal
                code = 1
                print(f"  ✗ ÉCHEC après {essai.etapes} étape(s) : {exc}", flush=True)
                if sortie is not None:
                    sortie.mkdir(parents=True, exist_ok=True)
                    for n, contexte in enumerate(navigateur.contexts):
                        for page in contexte.pages:
                            page.screenshot(path=str(sortie / f"essai-comptes-echec-{n}.png"), full_page=True)
                print(captures._fin(journal, 30))
            finally:
                navigateur.close()
    except captures.Indisponible as exc:
        print(exc)
        code = 2
    finally:
        faux.shutdown()
    return code


if __name__ == "__main__":
    sys.exit(main())
