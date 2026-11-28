"""Comptes ouverts au public : inscription, connexion par mot de passe, vérification de l'adresse, mot de passe
oublié, Google, équipe, suppression. Chaque parcours et chaque refus ; aucun appel réseau (Google et l'envoi
d'e-mails sont simulés)."""
import base64
import dataclasses
import html
import json
import re
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import login
from voilaclip.web import limite

H = html.unescape
MDP = "un-bon-secret-2026"
AUTRE_MDP = "encore-un-autre-secret"
REGLES_DE_DEBIT = limite.REGLES     # le premier étage tel qu'il tourne en production (voir `_leger`)


@pytest.fixture(autouse=True)
def _leger(monkeypatch):
    """Hachage allégé (les tests ne mesurent pas sa robustesse), compteurs de débit et sonde Google remis à zéro.
    Le premier étage de la limitation de débit (l'intergiciel de voilaclip/web/limite.py : 40 requêtes par
    5 minutes sur /connexion et /auth/…) est levé : un test rejoue à lui seul des dizaines d'allers-retours.
    Il est remis, avec le second, dans `test_les_deux_etages_de_debit_…`."""
    from voilaclip import motdepasse
    from voilaclip.integrations import google
    from voilaclip.web import debit

    monkeypatch.setattr(limite, "REGLES", ())
    monkeypatch.setattr(motdepasse, "N", 2 ** 8)
    monkeypatch.setattr(motdepasse, "_dummy", None)
    debit.reset()
    google.probe_reset()
    yield
    debit.reset()
    google.probe_reset()


@pytest.fixture()
def boite(monkeypatch):
    """L'envoi d'e-mails est « configuré » et chaque message part dans cette liste au lieu de sortir."""
    from voilaclip import comptes, comptes_courriel

    messages: list[dict] = []
    monkeypatch.setattr(comptes, "mail_enabled", lambda: True)
    monkeypatch.setattr(comptes_courriel, "deliver", lambda message: messages.append(message) or True)
    return messages


def _reglages(monkeypatch, **valeurs):
    from voilaclip import config

    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **valeurs))


def _marque(age: float = 10) -> str:
    from voilaclip.web import inscription

    return inscription._stamp(time.time() - age)


def _inscrire(client, email="lea@sukoplay.fr", mdp=MDP, nom="Léa", **champs):
    donnees = {"email": email, "password": mdp, "nom": nom, "started": _marque(), **champs}
    return client.post("/inscription", data=donnees, follow_redirects=False)


def _connecter(client, email="lea@sukoplay.fr", mdp=MDP):
    return client.post("/connexion", data={"email": email, "password": mdp}, follow_redirects=False)


def _personne(**filtre):
    from voilaclip import db
    from voilaclip.models import User

    with db.session() as s:
        return s.query(User).filter_by(**filtre).one_or_none()


def _compte_nb() -> tuple[int, int]:
    from voilaclip import db
    from voilaclip.models import Account, User

    with db.session() as s:
        return s.query(User).count(), s.query(Account).count()


def _connecte(client) -> bool:
    return client.get("/app", follow_redirects=False).status_code == 200


def _autre(client) -> TestClient:
    """Un second navigateur sur la même application."""
    autre = TestClient(client.app, base_url="http://testserver")
    autre.headers.update({"Origin": "http://testserver"})
    return autre


def _session(client) -> dict:
    """Contenu du cookie de session : signé, mais lisible par quiconque le détient."""
    brut = (client.cookies.get("vc_session") or "").strip('"').split(".")[0]
    return json.loads(base64.b64decode(brut + "=" * (-len(brut) % 4))) if brut else {}


def _jeton(message: dict) -> str:
    return message["link"].rsplit("/", 1)[1]


def _chemin(message: dict) -> str:
    return message["link"].split("testserver", 1)[1]


def _messages(client, chemin="/connexion") -> str:
    return H(client.get(chemin).text)


# ---------------------------------------------------------------- mots de passe

def test_hachage_scrypt_versionne_et_regles():
    from voilaclip import motdepasse

    un, deux = motdepasse.hash_password(MDP), motdepasse.hash_password(MDP)
    assert un != deux and un.startswith("scrypt$1$n=") and len(un.split("$")) == 5   # sel par mot de passe
    assert MDP not in un
    assert motdepasse.verify(MDP, un) and motdepasse.verify(MDP, deux)
    assert not motdepasse.verify(MDP + "x", un) and not motdepasse.verify("", un)
    # Sans empreinte, ou avec une empreinte illisible : faux, après le même calcul (vérification factice).
    assert not motdepasse.verify(MDP, None) and not motdepasse.verify(MDP, "n'importe quoi")
    assert not motdepasse.verify(MDP, "scrypt$1$n=1073741824,r=8,p=1$AAAA$AAAA")     # paramètres absurdes refusés
    assert not motdepasse.needs_rehash(un)
    ancien = un.replace(f"n={motdepasse.N}", "n=16")
    assert motdepasse.needs_rehash(ancien) and motdepasse.needs_rehash(None)
    # Règles : 10 caractères au moins, 200 au plus, pas un mot de passe courant, pas l'adresse.
    assert motdepasse.problem("court") == "court" and motdepasse.problem("a" * 201) == "long"
    assert motdepasse.problem("Password123") == "commun" and motdepasse.problem("azertyuiop") == "commun"
    assert motdepasse.problem("aaaaaaaaaaaa") == "commun" and motdepasse.problem("abcdefghijklm") == "commun"
    assert motdepasse.problem("lea@sukoplay.fr-2026", "lea@sukoplay.fr") == "adresse"
    assert motdepasse.problem("Sukoplay-jeremy-99", "jeremy@example.org") == "adresse"
    assert motdepasse.problem(MDP, "lea@sukoplay.fr") is None


def test_parametres_reels_du_hachage():
    """Les paramètres de production (non allégés) : ceux qu'annonce le module, et un vrai calcul qui passe."""
    import importlib

    from voilaclip import motdepasse

    reel = importlib.reload(motdepasse)
    try:
        assert (reel.N, reel.R, reel.P, reel.SALT_BYTES, reel.KEY_BYTES) == (2 ** 15, 8, 3, 16, 32)
        empreinte = reel.hash_password(MDP)
        assert empreinte.startswith("scrypt$1$n=32768,r=8,p=3$") and reel.verify(MDP, empreinte)
        assert not reel.verify(MDP + "!", empreinte)
    finally:
        importlib.reload(motdepasse)


# ---------------------------------------------------------------- inscription et connexion

def test_inscription_ouverte_cree_le_compte_et_ouvre_la_session(client):
    page = client.get("/inscription")
    assert page.status_code == 200 and 'action="/inscription"' in H(page.text) and 'href="/conditions"' in H(page.text)
    assert 'href="/confidentialite"' in H(page.text) and page.headers["cache-control"] == "no-store"
    r = _inscrire(client)
    assert r.status_code == 303 and r.headers["location"] == "/app" and _connecte(client)
    lea = _personne(email="lea@sukoplay.fr")
    assert lea.password_hash.startswith("scrypt$") and MDP not in lea.password_hash
    assert lea.role == "owner" and lea.email_verified_at is None and not lea.is_admin
    from voilaclip import db
    from voilaclip.models import Account
    with db.session() as s:
        espace = s.get(Account, lea.account_id)
        assert espace.plan == "essai" and espace.settings["streamer_name"] == "Léa"
        assert timedelta(days=13) < espace.trial_ends_at - espace.created_at < timedelta(days=15)
    # Déconnexion, puis connexion par adresse et mot de passe (l'adresse n'est pas sensible à la casse).
    client.post("/auth/deconnexion")
    assert not _connecte(client)
    r = _connecter(client, "Lea@SukoPlay.fr")
    assert r.status_code == 303 and r.headers["location"] == "/app" and _connecte(client)
    # Déjà connecté : les pages d'entrée renvoient à l'application.
    assert client.get("/inscription", follow_redirects=False).headers["location"] == "/app"
    assert client.get("/connexion", follow_redirects=False).headers["location"] == "/app"


def test_connexion_meme_reponse_que_l_adresse_existe_ou_non(client):
    _inscrire(client)
    client.post("/auth/deconnexion")
    from voilaclip import db, services
    with db.session() as s:      # un compte existant sans mot de passe (arrivé par invitation)
        services.login_user(s, email="invite@sukoplay.fr", name="Invité")
    mauvais = _connecter(client, mdp="pas-le-bon-secret")
    texte_mauvais = _messages(client)
    inconnu = _connecter(client, "personne@sukoplay.fr")
    texte_inconnu = _messages(client)
    sans_mdp = _connecter(client, "invite@sukoplay.fr")
    texte_sans_mdp = _messages(client)
    for reponse in (mauvais, inconnu, sans_mdp):
        assert reponse.status_code == 303 and reponse.headers["location"] == "/connexion"
    assert "Adresse ou mot de passe incorrect" in texte_mauvais
    assert texte_mauvais == texte_inconnu == texte_sans_mdp
    assert not _connecte(client)


def test_inscription_refus(client):
    _inscrire(client)
    client.post("/auth/deconnexion")
    avant = _compte_nb()
    # Adresse déjà prise : message clair, rien de créé, le mot de passe en place n'est pas touché.
    r = _inscrire(client, mdp=AUTRE_MDP)
    assert r.status_code == 400 and "existe déjà" in H(r.text) and 'value="lea@sukoplay.fr"' in H(r.text)
    assert _connecter(client, mdp=AUTRE_MDP).headers["location"] == "/connexion"
    # Mot de passe trop court, courant, ou qui contient l'adresse ; adresse invalide.
    for mdp, attendu in (("court", "trop court"), ("azertyuiop", "trop courant"), ("x-max-sukoplay-9", "contenir")):
        r = _inscrire(client, "max@example.org" if attendu != "contenir" else "sukoplay@example.org", mdp)
        assert r.status_code == 400 and attendu in H(r.text), attendu
    assert _inscrire(client, "pas-une-adresse").status_code == 400
    assert _inscrire(client, "x@voilaclip.invalid").status_code == 400
    # Champ piège rempli, formulaire envoyé trop vite, marque d'heure absente ou inventée.
    assert _inscrire(client, "robot@example.org", website="http://spam.example").status_code == 400
    assert _inscrire(client, "robot@example.org", started=_marque(0)).status_code == 400
    assert _inscrire(client, "robot@example.org", started="").status_code == 400
    assert _inscrire(client, "robot@example.org", started=f"{int(time.time()) - 60}.{'0' * 20}").status_code == 400
    # POST sans origine, ou d'une autre origine : refusé avant tout.
    for origine in ("", "null", "https://ailleurs.example"):
        r = client.post("/inscription", data={"email": "csrf@example.org", "password": MDP, "started": _marque()},
                        headers={"Origin": origine}, follow_redirects=False)
        assert r.status_code == 403, origine
        r = client.post("/connexion", data={"email": "lea@sukoplay.fr", "password": MDP}, headers={"Origin": origine},
                        follow_redirects=False)
        assert r.status_code == 403 and not _connecte(client), origine
    assert _compte_nb() == avant


def test_inscription_limitee_par_client(client):
    for n in range(5):
        assert _inscrire(client, f"n{n}@sukoplay.fr").status_code == 303
        client.post("/auth/deconnexion")
    r = _inscrire(client, "n6@sukoplay.fr")
    assert r.status_code == 429 and "Trop de demandes" in H(r.text) and _personne(email="n6@sukoplay.fr") is None
    # Rien de ce que garde le limiteur ne contient l'adresse du client ni une adresse e-mail.
    from voilaclip.web import debit
    memoire = repr(debit._hits) + repr(debit._fails)
    assert "testclient" not in memoire and "sukoplay" not in memoire and "@" not in memoire


def test_inscription_fermee_liste_d_attente_et_plafond(client, monkeypatch):
    from voilaclip import db
    from voilaclip.models_equipe import Waitlist

    # Sur invitation (SIGNUP_MODE=invitation, ou BETA=1) : la page l'explique, rien ne se crée.
    for reglage in ({"signup_mode": "invitation"}, {"beta": True}):
        _reglages(monkeypatch, signup_mode="ouvert", beta=False)
        _reglages(monkeypatch, **reglage)
        page = client.get("/inscription")
        assert page.status_code == 200 and "sur invitation" in H(page.text) and 'name="password"' not in H(page.text)
        assert _inscrire(client).status_code == 403 and _compte_nb() == (0, 0)
        assert "Pas encore de compte" not in H(client.get("/connexion").text)
    # Liste d'attente : l'adresse est notée, une seule fois, sans compte ni mot de passe.
    _reglages(monkeypatch, signup_mode="liste", beta=False)
    page = client.get("/inscription")
    assert "Liste d'attente" in H(page.text) and 'name="password"' not in H(page.text)
    for _ in range(2):
        r = _inscrire(client, "Attente@SukoPlay.fr")
        assert r.status_code == 303 and r.headers["location"] == "/inscription?attente=1"
    assert "tu es sur la liste d'attente" in H(client.get("/inscription?attente=1").text)
    with db.session() as s:
        ligne = s.query(Waitlist).one()
        assert (ligne.email, ligne.reason) == ("attente@sukoplay.fr", "liste")
    assert _compte_nb() == (0, 0)
    # Plafond quotidien : ouvert, mais le compte du jour est atteint.
    _reglages(monkeypatch, signup_mode="ouvert", signups_per_day=1)
    assert _inscrire(client, "premier@sukoplay.fr").headers["location"] == "/app"
    client.post("/auth/deconnexion")
    assert "Beaucoup de monde" in H(client.get("/inscription").text)
    r = _inscrire(client, "second@sukoplay.fr")
    assert r.headers["location"] == "/inscription?attente=1" and _personne(email="second@sukoplay.fr") is None
    with db.session() as s:
        assert s.scalar(select(Waitlist).where(Waitlist.email == "second@sukoplay.fr")).reason == "plafond"


def test_les_deux_etages_de_debit_laissent_passer_un_parcours_normal(client, boite, monkeypatch):
    """Les deux limitations de débit ensemble, comme en production : l'intergiciel (limite.py) devant les
    routes, les compteurs par action (debit.py) dedans. Trois personnes derrière la même adresse réseau font
    chacune tout le parcours — inscription, confirmation, déconnexion, un mauvais mot de passe, connexion, mot
    de passe oublié, nouveau mot de passe — sans un seul refus. Puis le plafond de la famille « connexion »
    tombe à la 41e requête, une seule fois comptée : la route n'a pas de second plafond de volume."""
    from voilaclip.web import debit

    monkeypatch.setattr(limite, "REGLES", REGLES_DE_DEBIT)
    famille, codes = [], []

    def va(nav, methode, chemin, **options):
        r = nav.request(methode, chemin, follow_redirects=False, **options)
        codes.append(r.status_code)
        if chemin.startswith(("/connexion", "/auth/")):
            famille.append(chemin)
        return r

    for n in range(3):
        nav, adresse = _autre(client), f"personne{n}@sukoplay.fr"
        va(nav, "GET", "/connexion")
        va(nav, "GET", "/inscription")
        donnees = {"email": adresse, "password": MDP, "nom": f"Chaîne {n}", "started": _marque()}
        assert va(nav, "POST", "/inscription", data=donnees).headers["location"] == "/app"
        lien = _chemin(boite[-1])
        va(nav, "GET", lien)
        assert va(nav, "POST", lien).headers["location"] == "/app"
        va(nav, "POST", "/auth/deconnexion")
        va(nav, "GET", "/connexion")
        assert va(nav, "POST", "/connexion", data={"email": adresse, "password": "pas-le-bon"}).headers["location"] == "/connexion"
        assert va(nav, "POST", "/connexion", data={"email": adresse, "password": MDP}).headers["location"] == "/app"
        va(nav, "POST", "/auth/deconnexion")
        va(nav, "GET", "/mot-de-passe")
        assert va(nav, "POST", "/mot-de-passe", data={"email": adresse}).headers["location"] == "/mot-de-passe?envoye=1"
        lien = _chemin(boite[-1])
        va(nav, "GET", lien)
        assert va(nav, "POST", lien, data={"password": AUTRE_MDP}).headers["location"] == "/app"
        assert _connecte(nav)
    assert 429 not in codes and all(code < 400 for code in codes), codes
    assert len(famille) <= 36, len(famille)      # trois parcours complets tiennent sous le plafond de 40
    # Le plafond de l'intergiciel : 40 requêtes de la famille par client et par fenêtre, pas une de plus.
    nav = _autre(client)
    while len(famille) < 40:
        assert va(nav, "GET", "/connexion").status_code == 200
    refus = va(nav, "POST", "/connexion", data={"email": "personne0@sukoplay.fr", "password": AUTRE_MDP})
    assert refus.status_code == 429 and int(refus.headers["retry-after"]) >= 1 and not _connecte(nav)
    # Les autres familles ne sont pas touchées, et le second étage n'a rien compté en volume pour la connexion :
    # seuls ses échecs (un par personne) y ont laissé une trace, effacée ou sans attente.
    assert nav.get("/inscription").status_code == 200 and nav.get("/mot-de-passe").status_code == 200
    assert debit.wait_for("connexion-client", "testclient") == 0
    assert all(debit.wait_for("connexion-adresse-client", f"personne{n}@sukoplay.fr\x00testclient") == 0
               for n in range(3))


def test_connexion_ralentie_apres_des_echecs_repetes(client):
    _inscrire(client)
    client.post("/auth/deconnexion")
    for _ in range(5):
        assert _connecter(client, mdp="pas-le-bon-secret").headers["location"] == "/connexion"
    assert "incorrect" in _messages(client)
    # Sixième essai : refusé sans même regarder le mot de passe, fût-il le bon.
    assert _connecter(client).headers["location"] == "/connexion" and not _connecte(client)
    assert "Trop d'essais" in _messages(client)
    # Changer de navigateur n'aide pas : le couple (adresse, client) est ralenti, comme le client. L'adresse seule ne
    # l'est pas (sinon n'importe qui bloquerait la vraie personne : tests/test_securite_comptes.py).
    from voilaclip.web import debit
    assert debit.wait_for("connexion-adresse-client", "lea@sukoplay.fr\x00testclient") > 0
    assert debit.wait_for("connexion-client", "testclient") > 0
    # Une adresse inconnue est ralentie exactement de la même façon : rien ne la distingue.
    debit.reset()
    for _ in range(5):
        _connecter(client, "inconnue@sukoplay.fr", "pas-le-bon-secret")
    assert debit.wait_for("connexion-adresse-client", "inconnue@sukoplay.fr\x00testclient") > 0
    # L'attente passée, la connexion remarche et le compteur de l'adresse repart de zéro.
    debit.reset()
    assert _connecter(client).headers["location"] == "/app"
    assert debit.wait_for("connexion-adresse-client", "lea@sukoplay.fr\x00testclient") == 0


def test_attente_progressive():
    from voilaclip.web import debit

    for _ in range(4):
        debit.failed("essai", "x")
    assert debit.wait_for("essai", "x") == 0
    debit.failed("essai", "x")
    cinq = debit.wait_for("essai", "x")
    debit.failed("essai", "x")
    six = debit.wait_for("essai", "x")
    assert 0 < cinq <= 5 < six <= 10
    for _ in range(20):
        debit.failed("essai", "x")
    assert debit.wait_for("essai", "x") <= debit.FAIL_MAX
    debit.succeeded("essai", "x")
    assert debit.wait_for("essai", "x") == 0
    assert all(debit.allow("f", "y", 3, 60) for _ in range(3)) and not debit.allow("f", "y", 3, 60)


# ---------------------------------------------------------------- vérification de l'adresse

def test_adresse_non_verifiee_ne_peut_ni_importer_ni_relier_ni_inviter(client, boite, monkeypatch):
    assert _inscrire(client).headers["location"] == "/app"
    assert len(boite) == 1 and boite[0]["tag"] == "verification-adresse" and boite[0]["to"] == "lea@sukoplay.fr"
    assert "/auth/verification/cx_" in boite[0]["link"] and boite[0]["key"].startswith("voilaclip:verification:")
    # Elle visite l'application, avec le bandeau et son bouton « renvoyer le lien »…
    page = client.get("/app")
    assert page.status_code == 200 and 'id="bandeau-verification"' in H(page.text)
    assert 'action="/app/compte/verification"' in H(page.text)
    assert "à confirmer" in H(client.get("/app/compte").text)
    # … mais n'importe ni n'envoie de vidéo, ne relie aucun réseau, n'invite personne.
    r = client.post("/api/sources/import", json={"url": "https://www.twitch.tv/videos/123456789"})
    assert r.status_code == 400 and "Confirme d'abord ton adresse" in r.json()["erreur"]
    r = client.post("/api/uploads", json={"filename": "live.mp4", "size": 1000})
    assert r.status_code == 400 and "Confirme d'abord ton adresse" in r.json()["erreur"]
    for depart in ("/auth/reseau/tiktok", "/auth/youtube", "/auth/google?but=lier"):
        r = client.get(depart, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] in ("/app/compte", "/app/connexions"), depart
    from voilaclip.integrations import google, twitch
    with monkeypatch.context() as patch:
        patch.setattr(twitch, "configured", lambda: True)
        patch.setattr(google, "configured", lambda: True)
        patch.setattr(google, "login_ready", lambda wait=1.0: True)
        for depart in ("/auth/twitch", "/auth/youtube", "/auth/google?but=lier", "/auth/reseau/tiktok"):
            r = client.get(depart, follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/app/compte", depart
    r = client.post("/app/equipe/inviter", data={"nom": "Max"}, follow_redirects=False)
    assert r.headers["location"] == "/app/compte"
    from voilaclip import db
    from voilaclip.models import Connection, Invitation, Source
    with db.session() as s:
        assert s.query(Source).count() == s.query(Connection).count() == s.query(Invitation).count() == 0

    # Le lien : la page porte un bouton (ouvrir ne consomme rien), le POST vérifie, une seule fois.
    chemin = _chemin(boite[0])
    page = client.get(chemin)
    assert page.status_code == 200 and f'action="{chemin}"' in H(page.text)
    assert page.headers["referrer-policy"] == "same-origin" and page.headers["cache-control"] == "no-store"
    assert _personne(email="lea@sukoplay.fr").email_verified_at is None
    assert client.post(chemin, headers={"Origin": "null"}, follow_redirects=False).status_code == 403
    r = client.post(chemin, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    assert _personne(email="lea@sukoplay.fr").email_verified_at is not None
    page = client.get("/app")
    assert "Adresse confirmée" in H(page.text) and 'id="bandeau-verification"' not in H(page.text)
    assert client.post("/api/uploads", json={"filename": "live.mp4", "size": 1000}).status_code == 200
    # Rejeu : le lien ne sert qu'une fois.
    assert "déjà servi" in H(client.get(chemin).text)
    assert "déjà servi ou a expiré" in H(client.post(chemin).text)


def test_lien_de_verification_expire_ou_detourne(client, boite):
    from voilaclip import db
    from voilaclip.models import now
    from voilaclip.models_equipe import LoginToken

    _inscrire(client)
    chemin, jeton = _chemin(boite[0]), _jeton(boite[0])
    # Un lien de vérification n'est ni un lien de connexion, ni un lien de nouveau mot de passe.
    client.post("/auth/deconnexion")
    assert client.post(f"/auth/lien/{jeton}", follow_redirects=False).headers["location"] == "/connexion"
    assert not _connecte(client)
    r = client.post(f"/auth/mot-de-passe/{jeton}", data={"password": AUTRE_MDP}, follow_redirects=False)
    assert r.headers["location"] == "/mot-de-passe" and not _connecte(client)
    assert _connecter(client, mdp=AUTRE_MDP).headers["location"] == "/connexion"
    # Ces essais ne l'ont pas consommé. Hors session il ne confirme rien : il faut la session du compte.
    with db.session() as s:
        s.query(LoginToken).update({LoginToken.expires_at: now() - timedelta(minutes=1)})
    assert "déjà servi ou a expiré" in H(client.get(chemin).text)
    assert client.post(chemin, follow_redirects=False).headers["location"] == "/connexion"
    assert _personne(email="lea@sukoplay.fr").email_verified_at is None
    with db.session() as s:
        s.query(LoginToken).update({LoginToken.expires_at: now() + timedelta(hours=1)})
    r = client.post(chemin, follow_redirects=False)
    assert r.headers["location"] == "/connexion" and not _connecte(client)
    assert _personne(email="lea@sukoplay.fr").email_verified_at is None
    assert client.post("/auth/verification/cx_invente", follow_redirects=False).headers["location"] == "/connexion"
    assert _connecter(client).headers["location"] == "/app"
    assert client.post(chemin, follow_redirects=False).headers["location"] == "/app"
    assert _personne(email="lea@sukoplay.fr").email_verified_at is not None


def test_renvoyer_le_lien_trois_fois_par_jour(client, boite):
    _inscrire(client)
    for _ in range(3):
        assert client.post("/app/compte/verification", follow_redirects=False).headers["location"] == "/app/compte"
    assert len(boite) == 4 and len({m["link"] for m in boite}) == 4 and len({m["key"] for m in boite}) == 4
    assert "plusieurs liens aujourd" in H(client.post("/app/compte/verification").text) and len(boite) == 4
    # Le dernier lien reçu marche ; ensuite il n'y a plus rien à renvoyer.
    assert client.post(_chemin(boite[-1]), follow_redirects=False).headers["location"] == "/app"
    client.post("/app/compte/verification")
    assert len(boite) == 4


def test_sans_envoi_configure_l_adresse_est_tenue_pour_verifiee(client, monkeypatch, caplog):
    from voilaclip import comptes, comptes_courriel

    partis = []
    monkeypatch.setattr(comptes_courriel, "deliver", lambda message: partis.append(message))
    assert not comptes.mail_enabled()
    with caplog.at_level("WARNING"):
        assert _inscrire(client).headers["location"] == "/app"
    assert "tenue pour vérifiée d'office" in caplog.text and not partis
    page = client.get("/app")
    assert 'id="bandeau-verification"' not in H(page.text)
    assert client.post("/api/uploads", json={"filename": "live.mp4", "size": 1000}).status_code == 200
    # Tenue pour vérifiée, jamais MARQUÉE vérifiée : la preuve reste à faire le jour où l'envoi existe.
    assert _personne(email="lea@sukoplay.fr").email_verified_at is None
    assert "tenue pour confirmée" in H(client.get("/app/compte").text)


# ---------------------------------------------------------------- mot de passe oublié

def test_mot_de_passe_oublie_de_bout_en_bout(client, boite):
    _inscrire(client)
    boite.clear()
    ailleurs = _autre(client)
    assert _connecter(ailleurs).headers["location"] == "/app" and _connecte(ailleurs)
    client.post("/auth/deconnexion")
    page = client.get("/mot-de-passe")
    assert page.status_code == 200 and 'action="/mot-de-passe"' in H(page.text)

    # Même réponse, au caractère près, que l'adresse ait un compte ou non.
    connue = client.post("/mot-de-passe", data={"email": "Lea@sukoplay.fr"}, follow_redirects=False)
    page_connue = H(client.get(connue.headers["location"]).text)
    inconnue = client.post("/mot-de-passe", data={"email": "personne@sukoplay.fr"}, follow_redirects=False)
    page_inconnue = H(client.get(inconnue.headers["location"]).text)
    informe = client.post("/mot-de-passe", data={"email": "n'importe quoi"}, follow_redirects=False)
    assert connue.status_code == inconnue.status_code == informe.status_code == 303
    assert connue.headers["location"] == inconnue.headers["location"] == informe.headers["location"]
    assert page_connue == page_inconnue and "Si un compte existe" in page_connue
    assert len(boite) == 1 and boite[0]["tag"] == "mot-de-passe" and boite[0]["to"] == "lea@sukoplay.fr"
    assert boite[0]["key"].startswith("voilaclip:mot-de-passe:")

    chemin = _chemin(boite[0])
    page = client.get(chemin)
    assert page.status_code == 200 and f'action="{chemin}"' in H(page.text)
    assert page.headers["referrer-policy"] == "same-origin" and page.headers["cache-control"] == "no-store"
    assert client.post(chemin, data={"password": AUTRE_MDP}, headers={"Origin": "null"}).status_code == 403
    # Un mot de passe refusé ne gâche pas le lien.
    r = client.post(chemin, data={"password": "court"}, follow_redirects=False)
    assert r.status_code == 400 and "trop court" in H(r.text) and not _connecte(client)
    r = client.post(chemin, data={"password": AUTRE_MDP}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app" and _connecte(client)
    lea = _personne(email="lea@sukoplay.fr")
    assert lea.email_verified_at is not None and lea.session_epoch == 1      # adresse prouvée par le lien
    assert not _connecte(ailleurs)                                           # les autres sessions sont fermées
    client.post("/auth/deconnexion")
    assert _connecter(client).headers["location"] == "/connexion"            # l'ancien mot de passe ne vaut plus rien
    assert _connecter(_autre(client), mdp=AUTRE_MDP).headers["location"] == "/app"
    # Rejeu du lien : refusé, le mot de passe ne change plus.
    r = client.post(chemin, data={"password": "troisieme-secret-9"}, follow_redirects=False)
    assert r.headers["location"] == "/mot-de-passe" and not _connecte(client)
    assert "déjà servi ou a expiré" in H(client.get(chemin).text)
    assert _connecter(_autre(client), mdp="troisieme-secret-9").headers["location"] == "/connexion"


def test_lien_de_mot_de_passe_expire_et_limite(client, boite):
    from voilaclip import db
    from voilaclip.models import now
    from voilaclip.models_equipe import LoginToken

    _inscrire(client)
    client.post("/auth/deconnexion")
    boite.clear()
    for _ in range(4):
        client.post("/mot-de-passe", data={"email": "lea@sukoplay.fr"})
    assert len(boite) == 3                                    # trois liens par compte et par heure, pas un de plus
    chemin = _chemin(boite[0])
    with db.session() as s:
        ligne = s.scalar(select(LoginToken).where(LoginToken.purpose == "mdp").order_by(LoginToken.created_at))
        assert timedelta(minutes=29) < ligne.expires_at - ligne.created_at <= timedelta(minutes=30)
        ligne.expires_at = now() - timedelta(seconds=1)
    assert "déjà servi ou a expiré" in H(client.get(chemin).text)
    r = client.post(chemin, data={"password": AUTRE_MDP}, follow_redirects=False)
    assert r.headers["location"] == "/mot-de-passe" and not _connecte(client)
    assert _connecter(client, mdp=AUTRE_MDP).headers["location"] == "/connexion"
    # Un mot de passe changé annule les autres liens encore valables.
    assert client.post(_chemin(boite[1]), data={"password": AUTRE_MDP}, follow_redirects=False).headers["location"] == "/app"
    client.post("/auth/deconnexion")
    r = client.post(_chemin(boite[2]), data={"password": "troisieme-secret-9"}, follow_redirects=False)
    assert r.headers["location"] == "/mot-de-passe"
    # Trop de demandes d'un même client : dit clairement, sans rien révéler d'une adresse.
    for _ in range(3):
        client.post("/mot-de-passe", data={"email": "x@sukoplay.fr"})
    assert "Trop de demandes" in H(client.post("/mot-de-passe", data={"email": "x@sukoplay.fr"}).text)


def test_un_compte_arrive_par_invitation_cree_son_mot_de_passe(client, boite):
    from voilaclip import db, services

    with db.session() as s:      # comme le fondateur : une adresse, aucun mot de passe
        fondateur = services.login_user(s, email="fondateur@sukoplay.fr", name="Fondateur").id
    client.post("/mot-de-passe", data={"email": "fondateur@sukoplay.fr"})
    assert len(boite) == 1
    r = client.post(_chemin(boite[0]), data={"password": MDP}, follow_redirects=False)
    assert r.headers["location"] == "/app" and _connecte(client)
    personne = _personne(id=fondateur)
    assert personne.password_hash and personne.email_verified_at is not None
    client.post("/auth/deconnexion")
    assert _connecter(client, "fondateur@sukoplay.fr").headers["location"] == "/app"


def test_adresse_verifiee_des_administrateurs(client, boite, monkeypatch):
    """ADMIN_EMAILS n'ouvre l'administration qu'à une adresse PROUVÉE : jamais à la simple inscription."""
    _reglages(monkeypatch, admin_emails=("chef@sukoplay.fr",))
    _inscrire(client, "chef@sukoplay.fr")
    assert not _personne(email="chef@sukoplay.fr").is_admin
    client.post(_chemin(boite[0]))
    assert _personne(email="chef@sukoplay.fr").is_admin


# ---------------------------------------------------------------- page « Compte » et époque de session

def test_changer_de_mot_de_passe_ferme_les_autres_sessions(client):
    _inscrire(client)
    ailleurs = _autre(client)
    assert _connecter(ailleurs).headers["location"] == "/app"
    page = client.get("/app/compte")
    assert page.status_code == 200 and "lea@sukoplay.fr" in H(page.text) and 'name="actuel"' in H(page.text)
    # L'ancien mot de passe est exigé.
    r = client.post("/app/compte/mot-de-passe", data={"actuel": "pas-le-bon-secret", "nouveau": AUTRE_MDP},
                    follow_redirects=False)
    assert r.headers["location"] == "/app/compte" and "actuel n'est pas le bon" in H(client.get("/app/compte").text)
    assert _connecte(ailleurs)
    client.post("/app/compte/mot-de-passe", data={"actuel": MDP, "nouveau": "court"}, follow_redirects=False)
    assert "trop court" in H(client.get("/app/compte").text) and _connecte(ailleurs)
    r = client.post("/app/compte/mot-de-passe", data={"actuel": MDP, "nouveau": AUTRE_MDP}, follow_redirects=False)
    assert r.headers["location"] == "/app/compte" and "Mot de passe changé" in H(client.get("/app/compte").text)
    assert _connecte(client)                      # cette session continue
    assert not _connecte(ailleurs)                # l'autre est fermée : son époque est dépassée
    assert ailleurs.get("/api/sources").status_code == 401
    assert _connecter(ailleurs).headers["location"] == "/connexion"
    assert _connecter(ailleurs, mdp=AUTRE_MDP).headers["location"] == "/app"


def test_une_session_d_avant_l_epoque_reste_valable(client):
    """Les sessions ouvertes avant ce lot ne portent pas d'époque : elles valent l'époque 0, comme leurs comptes."""
    login(client, "Ancien")
    assert _connecte(client)
    from voilaclip import comptes, db
    from voilaclip.models import User
    with db.session() as s:
        ancien = s.scalar(select(User).where(User.name == "Ancien"))
        assert (ancien.session_epoch or 0) == 0
        comptes.close_sessions(s, ancien)
    assert not _connecte(client)


def test_personne_sans_adresse_pose_son_adresse_puis_son_mot_de_passe(client, boite, monkeypatch):
    from voilaclip import beta, db

    _reglages(monkeypatch, dev_login=False)
    with db.session() as s:
        lien = beta.create_invitation(s, "Sans adresse")
    assert client.post(lien.split("testserver", 1)[1], follow_redirects=False).headers["location"] == "/app"
    page = client.get("/app")
    assert 'id="bandeau-acces"' in H(page.text)            # entrée par un lien : aucun moyen de revenir
    compte = H(client.get("/app/compte").text)
    assert 'action="/app/compte/adresse"' in compte and 'action="/app/compte/mot-de-passe"' not in compte
    client.post("/app/compte/mot-de-passe", data={"nouveau": MDP}, follow_redirects=False)
    assert "Ajoute d'abord ton adresse" in H(client.get("/app/compte").text)
    # Une adresse déjà prise est refusée ; une adresse libre est posée, à confirmer.
    _inscrire(_autre(client), "prise@sukoplay.fr")
    boite.clear()
    assert "existe déjà" in H(client.post("/app/compte/adresse", data={"email": "prise@sukoplay.fr"}).text)
    client.post("/app/compte/adresse", data={"email": "Nouvelle@SukoPlay.fr"})
    invite = _personne(name="Sans adresse")
    assert invite.email.endswith("@voilaclip.invalid") and invite.email_verified_at is None   # déclarée, pas enregistrée
    assert len(boite) == 1 and boite[0]["to"] == "nouvelle@sukoplay.fr"
    assert 'id="adresse-en-attente"' in H(client.get("/app/compte").text)
    client.post("/app/compte/mot-de-passe", data={"nouveau": MDP}, follow_redirects=False)
    assert _personne(name="Sans adresse").password_hash is None            # pas de mot de passe sans adresse confirmée
    # Le lien reçu, ouvert depuis sa session : l'adresse est enregistrée, et confirmée du même coup.
    assert client.post(_chemin(boite[0]), follow_redirects=False).headers["location"] == "/app"
    invite = _personne(name="Sans adresse")
    assert invite.email == "nouvelle@sukoplay.fr" and invite.email_verified_at is not None
    client.post("/app/compte/adresse", data={"email": "encore@sukoplay.fr"})       # une fois posée, elle ne se change pas ici
    assert _personne(name="Sans adresse").email == "nouvelle@sukoplay.fr"
    client.post("/app/compte/mot-de-passe", data={"nouveau": MDP}, follow_redirects=False)
    assert "Mot de passe créé" in H(client.get("/app/compte").text) and _connecte(client)
    client.post("/auth/deconnexion")
    assert _connecter(client, "nouvelle@sukoplay.fr").headers["location"] == "/app"


# ---------------------------------------------------------------- suppression du compte

def test_supprimer_son_compte_seul_dans_l_espace(client, env):
    from voilaclip import comptes, db, storage
    from voilaclip.models import Account, Job, Source, User

    _inscrire(client)
    lea = _personne(email="lea@sukoplay.fr")
    assert client.post("/api/uploads", json={"filename": "live.mp4", "size": 1000}).status_code == 200
    dossier = storage.root() / "comptes" / lea.account_id
    (dossier / "x").mkdir(parents=True, exist_ok=True)
    (dossier / "x" / "short.mp4").write_bytes(b"0" * 10)
    autre_dossier = storage.root() / "comptes" / ("f" * 32)
    autre_dossier.mkdir(parents=True)
    # Sans la bonne confirmation, rien ne bouge.
    for donnees in ({}, {"password": "pas-le-bon-secret"}, {"confirmation": "lea@sukoplay.fr"}):
        r = client.post("/app/compte/supprimer", data=donnees, follow_redirects=False)
        assert r.headers["location"] == "/app/compte" and _personne(email="lea@sukoplay.fr") is not None
    assert "n'a pas été supprimé" in H(client.get("/app/compte").text)
    assert client.post("/app/compte/supprimer", data={"password": MDP}, headers={"Origin": "null"}).status_code == 403
    r = client.post("/app/compte/supprimer", data={"password": MDP}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/" and not _connecte(client)
    with db.session() as s:
        assert s.get(User, lea.id) is None and s.get(Account, lea.account_id) is None
        assert s.query(Source).count() == 0                                   # les lignes de l'espace partent avec lui
        taches = s.scalars(select(Job).where(Job.kind == "delete_account_files")).all()
        assert len(taches) == 2 and all(t.payload == {"account_id": lea.account_id} for t in taches)
    assert _connecter(client).headers["location"] == "/connexion"
    # Les fichiers partent par la tâche du worker, et seulement ceux de l'espace supprimé.
    from voilaclip import pipeline
    assert dossier.exists()
    pipeline.HANDLERS["delete_account_files"]({"account_id": lea.account_id})
    assert not dossier.exists() and autre_dossier.exists()
    # Garde-fous de la tâche : jamais un espace qui existe encore, jamais un chemin fabriqué.
    login(client, "Vivant")
    vivant = _personne(name="Vivant").account_id
    (storage.root() / "comptes" / vivant).mkdir(parents=True, exist_ok=True)
    from voilaclip import jobs
    for charge in ({"account_id": vivant}, {"account_id": "../" + "a" * 29}, {"account_id": ""}, {}):
        with pytest.raises(jobs.Permanent):
            comptes.delete_account_files(charge)
    assert (storage.root() / "comptes" / vivant).exists() and autre_dossier.exists()


def test_supprimer_son_compte_quand_l_espace_a_d_autres_membres(client):
    from voilaclip import db
    from voilaclip.models import Account, Job, User

    _inscrire(client)
    lea = _personne(email="lea@sukoplay.fr")
    with db.session() as s:
        s.add(User(account_id=lea.account_id, email="max@sukoplay.fr", name="Max", role="membre"))
    assert "restent aux autres membres" in H(client.get("/app/compte").text)
    r = client.post("/app/compte/supprimer", data={"password": MDP}, follow_redirects=False)
    assert r.headers["location"] == "/" and not _connecte(client)
    with db.session() as s:
        assert s.get(User, lea.id) is None and s.get(Account, lea.account_id) is not None
        assert s.scalar(select(User).where(User.name == "Max")).role == "owner"     # l'espace garde un propriétaire
        assert s.query(Job).filter(Job.kind == "delete_account_files").count() == 0


def test_supprimer_sans_mot_de_passe_et_avec_abonnement(client):
    from voilaclip import db
    from voilaclip.models import Account, User

    login(client, "Démo")
    demo = _personne(name="Démo")
    with db.session() as s:
        s.get(Account, demo.account_id).plan = "pro"
    # Sans mot de passe : on tape son adresse. Abonnement payant en cours : il se résilie d'abord.
    r = client.post("/app/compte/supprimer", data={"confirmation": demo.email.upper()}, follow_redirects=False)
    assert r.headers["location"] == "/app/compte" and "résilie-le d'abord" in H(client.get("/app/compte").text)
    assert _personne(name="Démo") is not None and _connecte(client)
    with db.session() as s:
        s.get(Account, demo.account_id).plan = "essai"
    assert client.post("/app/compte/supprimer", data={"confirmation": "autre@example.com"},
                       follow_redirects=False).headers["location"] == "/app/compte"
    r = client.post("/app/compte/supprimer", data={"confirmation": demo.email}, follow_redirects=False)
    assert r.headers["location"] == "/"
    with db.session() as s:
        assert s.query(User).count() == 0 and s.query(Account).count() == 0


# ---------------------------------------------------------------- Google

CLIENT_CONNEXION = "client-de-connexion.apps.example"


def _google(monkeypatch, pret=True):
    from voilaclip.integrations import google

    _reglages(monkeypatch, google_login_client_id=CLIENT_CONNEXION, google_login_client_secret="secret-connexion")
    if pret is not None:
        monkeypatch.setattr(google, "login_ready", lambda wait=1.0: pret)


def _depart(client, but="") -> dict:
    r = client.get("/auth/google" + (f"?but={but}" if but else ""), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    return {cle: valeurs[0] for cle, valeurs in parse_qs(urlparse(r.headers["location"]).query).items()}


def _jeton_identite(demande: dict, **revendications) -> str:
    corps = {"iss": "https://accounts.google.com", "aud": CLIENT_CONNEXION, "exp": time.time() + 600,
             "nonce": demande["nonce"], "sub": "g-lea", "email": "lea@sukoplay.fr", "email_verified": True,
             "name": "Léa", **revendications}
    corps = {cle: valeur for cle, valeur in corps.items() if valeur is not None}
    return "entete." + base64.urlsafe_b64encode(json.dumps(corps).encode()).decode().rstrip("=") + ".signature"


def _retour(client, monkeypatch, but="", etat=None, **revendications):
    """Aller-retour complet : départ, puis retour de Google avec le jeton d'identité que rendrait l'échange."""
    from voilaclip.integrations import google

    demande = _depart(client, but)
    recu = {}

    def echange(code, verifier):
        recu.update(code=code, verifier=verifier)
        return {"id_token": _jeton_identite(demande, **revendications)}

    monkeypatch.setattr(google, "login_exchange", echange)
    r = client.get(f"/auth/google/callback?code=le-code&state={etat or demande['state']}", follow_redirects=False)
    r.demande, r.echange = demande, recu
    return r


def test_google_la_demande_de_connexion(client, monkeypatch):
    # Sans client de connexion : ni bouton, ni départ.
    assert "/auth/google" not in H(client.get("/connexion").text)
    r = client.get("/auth/google", follow_redirects=False)
    assert r.headers["location"] == "/connexion" and "arrive très bientôt" in _messages(client)
    _google(monkeypatch)
    _reglages(monkeypatch, google_client_id="client-youtube", google_client_secret="secret-youtube")
    assert 'href="/auth/google"' in H(client.get("/connexion").text)
    assert 'href="/auth/google"' in H(client.get("/inscription").text)
    demande = _depart(client)
    assert demande["client_id"] == CLIENT_CONNEXION and demande["scope"] == "openid email profile"
    assert demande["redirect_uri"] == "http://testserver/auth/google/callback" and demande["response_type"] == "code"
    assert len(demande["state"]) >= 32 and len(demande["nonce"]) >= 32 and len(demande["code_challenge"]) == 43
    assert demande["code_challenge_method"] == "S256" and demande["prompt"] == "select_account"
    assert "access_type" not in demande and "include_granted_scopes" not in demande and "hd" not in demande
    # Le défi PKCE est bien le haché du vérificateur présenté à l'échange.
    import hashlib
    r = _retour(client, monkeypatch)
    attendu = base64.urlsafe_b64encode(hashlib.sha256(r.echange["verifier"].encode()).digest()).decode().rstrip("=")
    assert r.demande["code_challenge"] == attendu and 43 <= len(r.echange["verifier"]) <= 128


def test_google_bouton_seulement_si_google_accepte_l_adresse_de_retour(client, monkeypatch):
    from voilaclip.integrations import google

    _google(monkeypatch, pret=None)
    appels = []

    def sonde(reponse):
        def faux(client_id, redirect):
            appels.append((client_id, redirect))
            if isinstance(reponse, Exception):
                raise reponse
            return reponse
        monkeypatch.setattr(google, "_probe_fetch", faux)
        google.probe_reset()

    # Adresse de retour non déclarée : Google renvoie vers sa page d'erreur. Bouton caché, aucun départ.
    sonde((302, "https://accounts.google.com/signin/oauth/error?authError=Cg9yZWRpcmVjdF91cmk&client_id=x", ""))
    assert "/auth/google" not in H(client.get("/connexion").text)
    assert appels == [(CLIENT_CONNEXION, "http://testserver/auth/google/callback")]
    r = client.get("/auth/google", follow_redirects=False)
    assert r.headers["location"] == "/connexion" and "accounts.google.com" not in r.headers["location"]
    assert len(appels) == 1                                    # gardée en mémoire : une seule demande à Google
    sonde((400, "", "<html>Erreur 400 : redirect_uri_mismatch</html>"))
    assert "/auth/google" not in H(client.get("/connexion").text)
    # Hors ligne, ou réponse illisible : caché, et la page se rend quand même.
    sonde(OSError("réseau coupé"))
    assert client.get("/connexion").status_code == 200 and "/auth/google" not in H(client.get("/connexion").text)
    sonde((200, "", "<html>page inattendue</html>"))
    assert "/auth/google" not in H(client.get("/connexion").text)
    # Toute autre redirection : Google accepte l'adresse, le bouton paraît.
    sonde((302, "https://accounts.google.com/v3/signin/identifier?app_domain=http%3A%2F%2Ftestserver", ""))
    assert 'href="/auth/google"' in H(client.get("/connexion").text)
    assert client.get("/auth/google", follow_redirects=False).headers["location"].startswith("https://accounts.google.com/")
    # Une sonde lente ne retient jamais une page plus d'une seconde : bouton caché en attendant.
    def lente(client_id, redirect):
        time.sleep(2.5)
        return 302, "https://accounts.google.com/v3/signin/identifier", ""
    monkeypatch.setattr(google, "_probe_fetch", lente)
    google.probe_reset()
    debut = time.monotonic()
    page = client.get("/connexion")
    assert time.monotonic() - debut < 1.8 and page.status_code == 200 and "/auth/google" not in H(page.text)
    time.sleep(2.0)
    assert 'href="/auth/google"' in H(client.get("/connexion").text)      # la réponse est arrivée derrière


def test_google_nouvelle_personne_et_retours_refuses(client, monkeypatch):
    from voilaclip import web
    from voilaclip.integrations import google

    _google(monkeypatch)
    # État faux, état rejoué, état de plus de dix minutes : refus sans aucun échange avec Google.
    def interdit(code, verifier):
        raise AssertionError("aucun échange ne doit partir")
    demande = _depart(client)
    monkeypatch.setattr(google, "login_exchange", interdit)
    r = client.get("/auth/google/callback?code=c&state=un-autre-etat", follow_redirects=False)
    assert r.headers["location"] == "/connexion" and "a expiré" in _messages(client)
    r = client.get(f"/auth/google/callback?code=c&state={demande['state']}", follow_redirects=False)   # déjà retiré
    assert r.headers["location"] == "/connexion"
    demande = _depart(client)
    monkeypatch.setattr(web.auth, "OAUTH_MINUTES", -1)
    r = client.get(f"/auth/google/callback?code=c&state={demande['state']}", follow_redirects=False)
    assert r.headers["location"] == "/connexion"
    monkeypatch.setattr(web.auth, "OAUTH_MINUTES", 10)
    demande = _depart(client)
    r = client.get(f"/auth/google/callback?error=access_denied&state={demande['state']}", follow_redirects=False)
    assert r.headers["location"] == "/connexion" and "annulée" in _messages(client)
    # Jeton d'identité : destinataire, émetteur, expiration, nonce, identifiant, adresse.
    for faux in ({"aud": "client-youtube"}, {"aud": [CLIENT_CONNEXION]}, {"iss": "https://accounts.exemple.fr"},
                 {"exp": time.time() - 3600}, {"nonce": "un-autre-nonce"}, {"sub": None}, {"sub": ""},
                 {"email": None}):
        r = _retour(client, monkeypatch, **faux)
        assert r.status_code == 303 and r.headers["location"] == "/connexion", faux
        assert "indisponible" in _messages(client) and not _connecte(client), faux
    # Adresse non vérifiée par Google : refus, rien n'est créé.
    r = _retour(client, monkeypatch, email_verified=False)
    assert r.headers["location"] == "/connexion" and "pas vérifié l'adresse" in _messages(client)
    # Échange refusé ou panne : un message, jamais une page d'erreur.
    demande = _depart(client)

    def panne(code, verifier):
        raise google.GoogleError("indisponible")
    monkeypatch.setattr(google, "login_exchange", panne)
    r = client.get(f"/auth/google/callback?code=c&state={demande['state']}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/connexion" and "indisponible" in _messages(client)
    assert _compte_nb() == (0, 0)

    # Tout est bon : le compte est créé d'office, adresse vérifiée par Google, session ouverte.
    r = _retour(client, monkeypatch)
    assert r.headers["location"] == "/app" and _connecte(client) and r.echange["code"] == "le-code"
    lea = _personne(google_sub="g-lea")
    assert lea.email == "lea@sukoplay.fr" and lea.email_verified_at is not None and lea.password_hash is None
    assert set(_session(client)) <= {"uid", "ep", "sid", "flash"}   # ni état OAuth, ni nonce, ni vérificateur gardés
    # Identité connue : la même personne, même si son adresse Google a changé depuis.
    client.post("/auth/deconnexion")
    r = _retour(client, monkeypatch, email="nouvelle@sukoplay.fr")
    assert r.headers["location"] == "/app" and _personne(google_sub="g-lea").id == lea.id
    assert _compte_nb() == (1, 1)


def test_google_echange_reel_simule_au_niveau_du_transport(client, monkeypatch):
    """`login_exchange` lui-même : ce qu'il envoie à Google, et ce qu'il fait d'un refus ou d'une panne."""
    import httpx

    from voilaclip.integrations import google

    _google(monkeypatch)
    envois = []

    def poste(url, data=None, timeout=None):
        envois.append((url, data))
        return httpx.Response(200, json={"id_token": "a.b.c"})
    monkeypatch.setattr(google.httpx, "post", poste)
    assert google.login_exchange("le-code", "le-verificateur") == {"id_token": "a.b.c"}
    url, donnees = envois[0]
    assert url == "https://oauth2.googleapis.com/token" and donnees["client_id"] == CLIENT_CONNEXION
    assert donnees["code_verifier"] == "le-verificateur" and donnees["grant_type"] == "authorization_code"
    assert donnees["redirect_uri"] == "http://testserver/auth/google/callback"
    monkeypatch.setattr(google.httpx, "post", lambda *a, **k: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(google.GoogleError):
        google.login_exchange("c", "v")

    def coupe(*a, **k):
        raise httpx.ConnectError("réseau coupé")
    monkeypatch.setattr(google.httpx, "post", coupe)
    with pytest.raises(google.GoogleError):
        google.login_exchange("c", "v")


def test_google_inscriptions_fermees_refus_poli(client, monkeypatch):
    from voilaclip import db
    from voilaclip.models_equipe import Waitlist

    _google(monkeypatch)
    _reglages(monkeypatch, signup_mode="invitation")
    r = _retour(client, monkeypatch)
    assert r.headers["location"] == "/connexion" and "sur invitation" in _messages(client)
    _reglages(monkeypatch, signup_mode="liste")
    r = _retour(client, monkeypatch)
    assert r.headers["location"] == "/connexion" and "liste d'attente" in _messages(client)
    assert _compte_nb() == (0, 0)
    with db.session() as s:
        assert s.query(Waitlist).one().email == "lea@sukoplay.fr"


def test_google_prise_de_compte_prealable(client, monkeypatch, boite):
    """Quelqu'un crée un compte par mot de passe à l'adresse d'une autre personne, sans jamais la vérifier.
    Le vrai propriétaire arrive par Google : il reprend la main, l'intrus perd mot de passe et sessions."""
    _google(monkeypatch)
    intrus = client
    assert _inscrire(intrus, "lea@sukoplay.fr", "le-secret-de-l-intrus").headers["location"] == "/app"
    piege = _personne(email="lea@sukoplay.fr")
    assert piege.password_hash and piege.email_verified_at is None and _connecte(intrus)
    lea = _autre(client)
    r = _retour(lea, monkeypatch, hd="sukoplay.fr")       # Google fait autorité sur l'adresse (domaine Workspace)
    assert r.headers["location"] == "/app" and _connecte(lea)
    apres = _personne(email="lea@sukoplay.fr")
    assert apres.id == piege.id and apres.google_sub == "g-lea" and apres.email_verified_at is not None
    assert apres.password_hash is None and apres.session_epoch == 1
    assert not _connecte(intrus)                                              # sa session est fermée
    assert _connecter(intrus, "lea@sukoplay.fr", "le-secret-de-l-intrus").headers["location"] == "/connexion"
    assert intrus.post(_chemin(boite[0]), follow_redirects=False).headers["location"] == "/connexion"   # lien annulé
    assert _compte_nb() == (1, 1)


def test_google_et_compte_a_adresse_verifiee(client, monkeypatch, boite):
    """Adresse VÉRIFIÉE par son propriétaire : Google s'y rattache, et le mot de passe reste."""
    _google(monkeypatch)
    _inscrire(client)
    client.post(_chemin(boite[0]))
    client.post("/auth/deconnexion")
    r = _retour(client, monkeypatch, hd="sukoplay.fr")
    assert r.headers["location"] == "/app"
    lea = _personne(email="lea@sukoplay.fr")
    assert lea.google_sub == "g-lea" and lea.password_hash and (lea.session_epoch or 0) == 0
    client.post("/auth/deconnexion")
    assert _connecter(client).headers["location"] == "/app"
    client.post("/auth/deconnexion")
    # Une autre identité Google à la même adresse ne remplace jamais celle en place.
    r = _retour(client, monkeypatch, sub="g-autre")
    assert r.headers["location"] == "/connexion" and "existe déjà" in _messages(client)
    assert _personne(email="lea@sukoplay.fr").google_sub == "g-lea" and _compte_nb() == (1, 1)


def test_google_liaison_volontaire(client, monkeypatch):
    _google(monkeypatch)
    assert client.get("/auth/google?but=lier", follow_redirects=False).headers["location"] == \
        "/connexion?suite=/app/compte"
    login(client, "Jérémy")
    assert 'href="/auth/google?but=lier"' in H(client.get("/app/compte").text)
    r = _retour(client, monkeypatch, but="lier", sub="g-jeremy", email="jeremy@sukoplay.fr")
    assert r.headers["location"] == "/app/compte" and "Compte Google relié" in H(client.get("/app/compte").text)
    assert _personne(name="Jérémy").google_sub == "g-jeremy"
    # Le compte Google d'un autre, ou un second compte Google : refusés, rien ne change.
    client.post("/auth/deconnexion")
    login(client, "Benjamin")
    r = _retour(client, monkeypatch, but="lier", sub="g-jeremy")
    assert r.headers["location"] == "/app/compte" and "déjà relié à un autre compte" in H(client.get("/app/compte").text)
    assert _personne(name="Benjamin").google_sub is None
    client.post("/auth/deconnexion")
    login(client, "Jérémy")
    r = _retour(client, monkeypatch, but="lier", sub="g-second")
    assert "Un autre compte Google" in H(client.get("/app/compte").text)
    assert _personne(name="Jérémy").google_sub == "g-jeremy"
    # Une connexion Google lancée avec une session ouverte ne change jamais d'utilisateur.
    assert client.get("/auth/google", follow_redirects=False).headers["location"] == "/app"


def test_youtube_garde_ses_propres_cles(client, monkeypatch):
    from voilaclip.integrations import google

    login(client, "Jérémy")
    _google(monkeypatch)
    # Sans client YouTube : la liaison de la chaîne n'existe pas, même si la connexion Google est prête.
    r = client.get("/auth/youtube", follow_redirects=False)
    assert r.headers["location"] == "/app/connexions" and not google.configured()
    _reglages(monkeypatch, google_client_id="client-youtube", google_client_secret="secret-youtube")
    r = client.get("/auth/google?but=youtube", follow_redirects=False)       # ancien lien : renvoyé
    assert r.headers["location"] == "/auth/youtube"
    r = client.get("/auth/youtube", follow_redirects=False)
    demande = {c: v[0] for c, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    assert demande["client_id"] == "client-youtube" and "youtube.upload" in demande["scope"]
    assert demande["access_type"] == "offline" and CLIENT_CONNEXION not in r.headers["location"]
    # Le retour d'une liaison YouTube ne passe jamais par l'échange du client de connexion.
    vus = []
    monkeypatch.setattr(google, "login_exchange", lambda *a: vus.append("connexion") or {})
    monkeypatch.setattr(google, "exchange_code", lambda code: vus.append("youtube") or {"access_token": "j"})
    monkeypatch.setattr(google, "userinfo", lambda token: {"email": "j@example.org"})
    monkeypatch.setattr(google, "my_channel", lambda token: {"id": "UC1", "snippet": {"title": "Ma chaîne"}})
    r = client.get(f"/auth/google/callback?code=c&state={demande['state']}", follow_redirects=False)
    assert r.headers["location"] == "/app/connexions" and vus == ["youtube"]
    assert "Ma chaîne" in H(client.get("/app/connexions").text)
    # Le même identifiant pour les deux usages : YouTube est tenu pour non configuré.
    _reglages(monkeypatch, google_client_id=CLIENT_CONNEXION, google_client_secret="secret-connexion")
    assert not google.configured()
    assert client.get("/auth/youtube", follow_redirects=False).headers["location"] == "/app/connexions"


# ---------------------------------------------------------------- équipe

def test_equipe_inviter_rejoindre_retirer_quitter(client, boite):
    from voilaclip import db
    from voilaclip.models import Account, Invitation

    _inscrire(client, nom="SuKoPlay")
    client.post(_chemin(boite[0]))                    # adresse confirmée : inviter devient possible
    boite.clear()
    page = client.get("/app/equipe")
    assert page.status_code == 200 and "propriétaire" in H(page.text) and 'action="/app/equipe/inviter"' in H(page.text)
    # Invitation avec adresse : le lien s'affiche une fois, et part aussi par e-mail.
    r = client.post("/app/equipe/inviter", data={"nom": "Max", "email": "max@sukoplay.fr"}, follow_redirects=False)
    assert r.headers["location"] == "/app/equipe"
    page = H(client.get("/app/equipe").text)
    lien = boite[0]["link"]
    assert lien in page and "/invitation/inv_" in lien and "max@sukoplay.fr" in page
    assert lien not in H(client.get("/app/equipe").text) and "Invitations en attente" in H(client.get("/app/equipe").text)
    assert boite[0]["tag"] == "invitation-espace" and boite[0]["to"] == "max@sukoplay.fr"
    assert "SuKoPlay" in boite[0]["subject"] and boite[0]["key"].startswith("voilaclip:invitation:")
    chemin = lien.split("testserver", 1)[1]
    # La propriétaire clique sur son propre lien « pour voir » : il n'est PAS consommé.
    assert "Tu fais déjà partie de cet espace" in H(client.get(chemin).text)
    assert client.post(chemin, follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        assert s.query(Invitation).one().used_at is None
    # Un autre navigateur : ouvrir la page (aperçu d'une messagerie) ne consomme rien, le bouton fait entrer.
    max_ = _autre(client)
    page = max_.get(chemin)
    assert page.status_code == 200 and "SuKoPlay" in H(page.text) and f'action="{chemin}"' in H(page.text)
    assert page.headers["referrer-policy"] == "same-origin"
    assert max_.post(chemin, headers={"Origin": "null"}).status_code == 403
    assert not _connecte(max_)
    r = max_.post(chemin, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app" and _connecte(max_)
    lea, membre = _personne(email="lea@sukoplay.fr"), _personne(name="Max")
    assert membre.account_id == lea.account_id and membre.role == "membre" and membre.email.endswith("@voilaclip.invalid")
    assert "déjà servi" in _messages(_autre(client), chemin)
    # Le membre voit l'équipe, mais ne gère ni les membres ni la facturation.
    page = H(max_.get("/app/equipe").text)
    assert "Max" in page and 'action="/app/equipe/inviter"' not in page and 'action="/app/equipe/quitter"' in page
    assert max_.post("/app/equipe/inviter", data={"nom": "X"}, follow_redirects=False).headers["location"] == "/app/equipe"
    assert max_.post(f"/app/equipe/membres/{lea.id}/retirer", follow_redirects=False).status_code == 303
    assert "Seul le propriétaire" in H(max_.get("/app/equipe").text)
    for chemin_facture in ("/app/abonnement/portail", "/app/abonnement/pro"):
        assert max_.post(chemin_facture, follow_redirects=False).headers["location"] == "/app/abonnement"
        assert "Seul le propriétaire" in H(max_.get("/app/abonnement").text)
    with db.session() as s:
        assert s.query(Invitation).filter(Invitation.used_at.is_(None)).count() == 0
        assert _personne(email="lea@sukoplay.fr").account_id == lea.account_id
    # La propriétaire ne quitte pas son espace ; elle retire le membre, qui garde son compte dans un espace à lui.
    assert client.post("/app/equipe/quitter", follow_redirects=False).headers["location"] == "/app/equipe"
    r = client.post(f"/app/equipe/membres/{membre.id}/retirer", follow_redirects=False)
    assert r.headers["location"] == "/app/equipe" and "Membre retiré" in H(client.get("/app/equipe").text)
    seul = _personne(name="Max")
    assert seul.account_id != lea.account_id and seul.role == "owner" and _connecte(max_)
    # Invitation sans adresse (lien à copier), annulée ; puis une autre, acceptée, et le membre s'en va de lui-même.
    client.post("/app/equipe/inviter", data={"nom": "Zoé"})
    assert len(boite) == 1
    with db.session() as s:
        attente = s.query(Invitation).filter(Invitation.used_at.is_(None)).one()
    client.post(f"/app/equipe/invitations/{attente.id}/annuler")
    with db.session() as s:
        assert s.query(Invitation).filter(Invitation.used_at.is_(None)).count() == 0
    page = H(client.post("/app/equipe/inviter", data={"nom": "Max"}).text)
    nouveau = page.split('id="lien-invitation">', 1)[1].split("<", 1)[0].split("testserver", 1)[1]
    assert "En rejoignant" in H(max_.get(nouveau).text)                # connecté ailleurs : il quitte son espace
    assert max_.post(nouveau, follow_redirects=False).headers["location"] == "/app"
    assert _personne(name="Max").account_id == lea.account_id
    with db.session() as s:
        assert s.get(Account, seul.account_id) is None              # son espace vide a disparu
    assert max_.post("/app/equipe/quitter", follow_redirects=False).headers["location"] == "/app"
    assert _personne(name="Max").account_id != lea.account_id and _personne(name="Max").role == "owner"


def test_equipe_limites_et_adresse_deja_prise(client, boite, monkeypatch):
    from voilaclip import db
    from voilaclip.models import Invitation
    from voilaclip.web import equipe as pages

    _inscrire(client)
    client.post(_chemin(boite[0]))
    _inscrire(_autre(client), "max@sukoplay.fr")
    verification_de_max = _chemin(boite[-1])
    boite.clear()
    assert client.post("/app/equipe/inviter", data={"email": "pas une adresse"}, follow_redirects=False).status_code == 303
    assert "n'a pas l'air valide" in H(client.get("/app/equipe").text)
    # L'adresse d'un compte existant : le lien ne lui ouvre aucune session ; il se connecte, puis l'ouvre.
    client.post("/app/equipe/inviter", data={"email": "max@sukoplay.fr"})
    chemin = _chemin(boite[-1])
    inconnu = _autre(client)
    assert inconnu.post(chemin, follow_redirects=False).headers["location"] == "/connexion"
    assert not _connecte(inconnu) and "connecte-toi, puis rouvre ce lien" in _messages(inconnu)
    with db.session() as s:
        assert s.query(Invitation).one().used_at is None            # un refus ne consomme pas le lien
    assert _connecter(inconnu, "max@sukoplay.fr").headers["location"] == "/app"
    # Rejoindre une équipe demande une adresse confirmée (tests/test_securite_comptes.py) ; le lien reste valable.
    assert inconnu.post(chemin, follow_redirects=False).headers["location"] == "/app/compte"
    assert inconnu.post(verification_de_max, follow_redirects=False).headers["location"] == "/app"
    assert inconnu.post(chemin, follow_redirects=False).headers["location"] == "/app"
    assert _personne(email="max@sukoplay.fr").account_id == _personne(email="lea@sukoplay.fr").account_id
    # Plafond de personnes par espace.
    monkeypatch.setattr(pages, "MAX_PEOPLE", 2)
    assert "Trop d'invitations" in H(client.post("/app/equipe/inviter", data={"nom": "Trop"}).text)


# ---------------------------------------------------------------- e-mails et pages

def test_courriels_dans_les_six_langues(env):
    from voilaclip import comptes_courriel, i18n

    lien = "http://testserver/auth/verification/cx_le-jeton-secret"
    interdits = ("revenue", "scaleway", "openai", "zernio", "sendgrid", "mailgun", "brevo")
    sujets = set()
    for langue in i18n.LANGS:
        for sorte, extras in (("verification", {}), ("mot_de_passe", {}),
                              ("invitation", {"hote": "Léa", "espace": "SuKoPlay", "jours": 7})):
            m = comptes_courriel.build(sorte, "lea@sukoplay.fr", langue, lien, f"voilaclip:{sorte}:42", **extras)
            assert lien in m["text"] and lien in m["html"] and m["key"] == f"voilaclip:{sorte}:42"
            assert m["tag"] == comptes_courriel.TAGS[sorte] and "{" not in m["subject"] + m["text"], (langue, sorte)
            assert "VoilaClip" in m["text"] and i18n.absolute("contact", langue) in m["text"]
            assert not [mot for mot in interdits if mot in (m["subject"] + m["text"] + m["html"]).lower()]
            sujets.add(m["subject"])
    assert len(sujets) == 18                                                   # chaque langue a ses propres textes
    m = comptes_courriel.build("mot_de_passe", "lea@sukoplay.fr", "fr", lien, "c")
    assert "L'équipe VoilaClip" in m["text"]
    assert "Ne réponds pas à ce message : pour nous écrire, passe par le formulaire du site." in m["text"]
    assert "30 minutes" in m["text"] and "Salut," in m["text"]
    # Un nom saisi par quelqu'un ne devient ni un lien ni une réclame dans un e-mail signé de notre nom.
    nom = comptes_courriel.plain_name("Gagne 1000€ sur https://arnaque.example/x?y=1 !!!")
    assert nom.startswith("Gagne 1000 sur https arnaque") and len(nom) <= 40 and not set(nom) & set("/.:?=!€<>")
    m = comptes_courriel.build("invitation", "x@sukoplay.fr", "fr", lien, "c", jours=7,
                               hote=comptes_courriel.plain_name("<b>Léa</b>"), espace="A&B")
    assert "<b>" not in m["html"] and "A&amp;B" in m["html"]


def test_le_lien_d_un_courriel_n_est_jamais_journalise(env, monkeypatch, caplog):
    from voilaclip import comptes_courriel, revenueos, storage

    lien = "http://testserver/auth/mot-de-passe/cx_le-jeton-secret"
    message = comptes_courriel.build("mot_de_passe", "lea@sukoplay.fr", "fr", lien, "voilaclip:mot-de-passe:1")
    boite_essai = storage.root() / "courriels"
    with caplog.at_level("DEBUG"):
        # Hors production, sans envoi configuré : le message est rangé dans la boîte d'essai de DATA_DIR.
        assert comptes_courriel.deliver(message) is True
        fichiers = list(boite_essai.glob("*.json"))
        assert len(fichiers) == 1 and json.loads(fichiers[0].read_text(encoding="utf-8"))["link"] == lien
        # En production sans envoi configuré : rien n'est écrit nulle part, l'erreur est journalisée sans le lien.
        _reglages(monkeypatch, env="prod")
        assert comptes_courriel.deliver(message) is False and len(list(boite_essai.glob("*.json"))) == 1
        # Envoi configuré : par Revenue OS, avec la clé d'idempotence et l'étiquette ; un refus ne lève rien.
        envois = []
        _reglages(monkeypatch, env="prod", revenueos_api_key="cle", revenueos_from="bonjour@voilaclip.fr")
        monkeypatch.setattr(revenueos, "send", lambda *a: envois.append(a) or True)
        assert comptes_courriel.deliver(message) is True
        assert envois[0][0] == "lea@sukoplay.fr" and envois[0][4:] == ("voilaclip:mot-de-passe:1", "mot-de-passe")
        monkeypatch.setattr(revenueos, "send", lambda *a: False)
        assert comptes_courriel.deliver(message) is False

        def casse(*a):
            raise RuntimeError("panne")
        monkeypatch.setattr(revenueos, "send", casse)
        assert comptes_courriel.deliver(message) is False
    assert "cx_le-jeton-secret" not in caplog.text and "lea@sukoplay.fr" not in caplog.text


def test_mot_de_passe_oublie_en_production_sans_envoi(client, monkeypatch):
    _reglages(monkeypatch, env="prod", dev_login=False)
    page = client.get("/mot-de-passe")
    assert page.status_code == 200 and "pas encore disponible" in H(page.text) and 'name="email"' not in H(page.text)
    r = client.post("/mot-de-passe", data={"email": "lea@sukoplay.fr"}, follow_redirects=False)
    assert r.status_code == 303


def test_pages_des_comptes(client):
    # Aucune page qui porte un formulaire ne pose « no-referrer » (le navigateur enverrait « Origin: null »).
    for chemin in ("/connexion", "/inscription", "/mot-de-passe", "/auth/lien/cx_x", "/auth/verification/cx_x",
                   "/auth/mot-de-passe/cx_x", "/invitation/inv_x"):
        page = client.get(chemin)
        assert page.status_code == 200, chemin
        assert page.headers["referrer-policy"] == "same-origin" and page.headers["cache-control"] == "no-store", chemin
        assert "noindex" in page.headers["x-robots-tag"], chemin
    connexion = H(client.get("/connexion").text)
    for attendu in ('action="/connexion"', 'name="password"', 'href="/mot-de-passe"', 'href="/inscription"',
                    'action="/auth/dev"', 'href="/conditions"', 'href="/confidentialite"'):
        assert attendu in connexion, attendu
    assert "/auth/twitch" not in connexion and "/auth/google" not in connexion      # rien de configuré : pas de bouton
    # Pages légales : conditions d'utilisation, et bloc « comptes » de la politique de confidentialité.
    conditions = client.get("/conditions")
    assert conditions.status_code == 200 and "Conditions générales d'utilisation" in H(conditions.text)
    for attendu in ("14 jours", "Rien n'est publié sans ta validation", "supprimer ton compte", "droit français"):
        assert attendu in H(conditions.text), attendu
    assert 'href="/conditions"' in H(client.get("/").text) and "/conditions</loc>" in H(client.get("/sitemap.xml").text)
    from voilaclip import db
    from voilaclip.models import Account
    from voilaclip.web import deps
    source = (deps.WEB_DIR / "templates" / "comptes" / "conditions.html").read_text(encoding="utf-8")
    assert "À FAIRE RELIRE PAR UN JURISTE" in source
    confidentialite = (deps.WEB_DIR / "templates" / "public" / "confidentialite.html").read_text(encoding="utf-8")
    bloc = confidentialite.split("<!-- comptes: début -->", 1)[1].split("<!-- comptes: fin -->", 1)[0]
    for attendu in ("mot de passe", "hachage", "Google", "ton adresse e-mail, ton nom et l'identifiant", "Suppression"):
        assert attendu in bloc, attendu
    assert "Ton compte et ta connexion" in H(client.get("/confidentialite").text)
    # Pages de l'application : connexion exigée, puis rendues ; le lien « Compte » est dans la navigation.
    for chemin in ("/app/compte", "/app/equipe"):
        assert client.get(chemin, follow_redirects=False).headers["location"].startswith("/connexion")
    login(client, "Jérémy")
    assert 'href="/app/compte"' in H(client.get("/app").text)
    with db.session() as s:
        s.query(Account).one().name = "La Tanière de Jérémy"
    for chemin in ("/app/compte", "/app/equipe"):
        page = client.get(chemin)
        # Le nom de l'espace, pas l'objet : la coque de l'application range déjà l'espace dans `espace`.
        assert page.status_code == 200 and re.search(r"«\s*La Tanière de Jérémy\s*»", H(page.text)), chemin
        assert "object at 0x" not in page.text, chemin
    # En anglais aussi.
    client.post("/langue", data={"langue": "en", "suite": "/app/compte"})
    assert "My account" in H(client.get("/app/compte").text) and "Team" in H(client.get("/app/equipe").text)


def test_le_site_mene_a_l_inscription_et_les_pages_d_acces_suivent_la_langue(client):
    """« Essayer gratuitement » mène à /inscription, « Se connecter » à /connexion, le pied de page aux
    conditions, dans chaque langue du site. Connexion et inscription n'ont qu'une adresse : elles suivent la
    langue de la personne (cookie, sinon navigateur), en français ou en anglais."""
    from voilaclip import i18n
    from voilaclip.web import site

    assert site.essai_url("fr") == site.essai_url("de") == "/inscription" and site.connexion_url("en") == "/connexion"
    for langue in i18n.LANGS:
        for nom in ("accueil", "tarifs"):
            page = H(client.get(i18n.page_url(nom, langue)).text)
            assert 'href="/inscription" data-track="clic_cta" data-offre="essai"' in page, (langue, nom)
            assert '<a class="login" href="/connexion">' in page and 'href="/conditions"' in page, (langue, nom)
            assert page.count('href="/connexion"') == 1, (langue, nom)      # plus aucun bouton d'essai n'y mène
    attendus = {"fr": ("Créer un compte", "Créer mon compte", "14 jours pour essayer", "Se connecter"),
                "en": ("Create an account", "Create my account", "14 days to try it", "Log in")}
    for langue, (titre, bouton, atout, connexion) in attendus.items():
        navigateur = {"Accept-Language": f"{langue},de;q=0.5"}
        page = H(client.get("/inscription", headers=navigateur).text)
        assert f'<html lang="{langue}">' in page and f"<h1>{titre}</h1>" in page and bouton in page and atout in page
        assert len(page.split("<h1")) == 2 and "app.comptes." not in page and "{url_" not in page
        page = H(client.get("/connexion", headers=navigateur).text)
        assert f'<html lang="{langue}">' in page and connexion in page and "app.comptes." not in page
        assert 'href="/inscription"' in page and 'href="/mot-de-passe"' in page and "{url_" not in page
    # Sans choix, une langue du navigateur où l'application n'est pas complète (`APP_LANGS`) donne l'anglais ;
    # le choix de la personne l'emporte, dans les six langues du menu.
    devinee = "de" if "de" in i18n.APP_LANGS else "en"
    assert f'<html lang="{devinee}">' in client.get("/inscription", headers={"Accept-Language": "de"}).text
    client.post("/langue", data={"langue": "de", "suite": "/inscription"})
    page = client.get("/inscription", headers={"Accept-Language": "en"}).text
    assert '<html lang="de">' in page and page.count('class="langue-app-bouton"') == 6
    client.post("/langue", data={"langue": "fr", "suite": "/inscription"})
    assert '<html lang="fr">' in client.get("/inscription", headers={"Accept-Language": "en"}).text
    # Aucun style ni script en ligne sur ces pages (politique de sécurité du contenu), aucun logo de fournisseur.
    for chemin in ("/connexion", "/inscription", "/mot-de-passe", "/auth/verification/cx_x", "/invitation/inv_x",
                   "/auth/mot-de-passe/cx_x", "/auth/lien/cx_x"):
        page = client.get(chemin).text
        assert " style=" not in page and "<style" not in page and "onclick" not in page, chemin
        assert "<script>" not in page and "gmark" not in page, chemin


def test_l_origine_de_l_inscription_est_gardee_depuis_la_page_d_inscription(client):
    """Les boutons du site et des articles mènent à /inscription : `?depuis=` et `utm_*` y sont lus comme sur
    /connexion, et notés sur l'espace créé (jamais un identifiant de clic de régie, jamais autre chose)."""
    from voilaclip import db
    from voilaclip.models import Account

    client.get("/inscription?depuis=blog-mon-article&utm_source=youtube&utm_campaign=lancement&gclid=CLIC1&x=y")
    assert _inscrire(client).headers["location"] == "/app"
    with db.session() as s:
        origine = s.query(Account).one().settings["origine"]
    assert origine["depuis"] == "blog-mon-article" and origine["utm"] == {"utm_source": "youtube",
                                                                          "utm_campaign": "lancement"}
    assert "CLIC1" not in json.dumps(origine) and "origine" not in _session(client)


def test_la_base_est_validee_avant_la_reponse(client, monkeypatch):
    """Vu dans un vrai navigateur (scripts/essai_comptes.py) : l'écriture n'était validée qu'APRÈS l'envoi de
    la réponse et de l'e-mail ; le navigateur, qui suit aussitôt la redirection, ne trouvait pas encore son
    compte et retombait sur la connexion. Ici : au moment où l'e-mail part (tâche de fond, après la réponse),
    une AUTRE connexion à la base voit déjà le compte et le lien."""
    from voilaclip import comptes, comptes_courriel, db
    from voilaclip.models import Invitation, User
    from voilaclip.models_equipe import LoginToken

    vus = []

    def envoi(message):
        with db.session() as autre:      # une autre connexion : elle ne voit que ce qui est validé
            vus.append((message["tag"], autre.query(User).count(), autre.query(LoginToken).count(),
                        autre.query(Invitation).count(),
                        [u.session_epoch or 0 for u in autre.query(User).order_by(User.created_at)]))
        return True

    monkeypatch.setattr(comptes, "mail_enabled", lambda: True)
    monkeypatch.setattr(comptes_courriel, "deliver", envoi)
    assert _inscrire(client).headers["location"] == "/app"
    assert vus[-1][:3] == ("verification-adresse", 1, 1)
    client.post("/app/compte/verification", follow_redirects=False)
    assert vus[-1][:3] == ("verification-adresse", 1, 2)
    with db.session() as s:
        comptes.mark_verified(s.query(User).one())
    client.post("/app/equipe/inviter", data={"email": "max@sukoplay.fr"}, follow_redirects=False)
    assert vus[-1][0] == "invitation-espace" and vus[-1][3] == 1
    client.post("/auth/deconnexion")
    client.post("/mot-de-passe", data={"email": "lea@sukoplay.fr"}, follow_redirects=False)
    assert vus[-1][:3] == ("mot-de-passe", 1, 3)
    # Sans e-mail à envoyer aussi : la session ouverte par l'inscription est utilisable dès la réponse.
    monkeypatch.setattr(comptes, "mail_enabled", lambda: False)
    assert _inscrire(client, "autre@sukoplay.fr").headers["location"] == "/app" and _connecte(client)


def test_google_ferme_les_sessions_d_un_compte_jamais_verifie(client, monkeypatch):
    """Variante sans mot de passe de la prise de compte préalable : un compte ouvert par une invitation à
    l'adresse de quelqu'un. Qui a ouvert le lien y tient une session ; quand le propriétaire de l'adresse
    arrive par Google, cette session tombe et le compte n'est plus qu'à lui."""
    from voilaclip import beta, db

    _google(monkeypatch)
    with db.session() as s:
        lien = beta.create_invitation(s, "Léa", "lea@sukoplay.fr")
    intrus = client
    assert intrus.post(lien.split("testserver", 1)[1], follow_redirects=False).headers["location"] == "/app"
    assert _connecte(intrus)
    lea = _autre(client)
    assert _retour(lea, monkeypatch, hd="sukoplay.fr").headers["location"] == "/app"
    compte = _personne(email="lea@sukoplay.fr")
    assert compte.google_sub == "g-lea" and compte.email_verified_at is not None and compte.session_epoch == 1
    assert _connecte(lea) and not _connecte(intrus) and _compte_nb() == (1, 1)
    # L'intrus ne peut plus poser de mot de passe sur ce compte : sa session n'existe plus.
    r = intrus.post("/app/compte/mot-de-passe", data={"nouveau": MDP}, follow_redirects=False)
    assert r.headers["location"].startswith("/connexion") and _personne(email="lea@sukoplay.fr").password_hash is None


def test_aucune_mesure_d_audience_sur_une_page_a_lien_secret(client, monkeypatch):
    """Le script de mesure verrait l'adresse de la page, donc le jeton : il n'est jamais proposé sur ces pages.
    Seules les pages publiques déclarées portent le bandeau de consentement et le script (base.html)."""
    _reglages(monkeypatch, openpanel_client_id="client-de-mesure", openpanel_api_url="https://mesure.example")
    assert 'data-client="client-de-mesure"' in H(client.get("/tarifs").text)
    for chemin in ("/connexion", "/inscription", "/mot-de-passe", "/auth/lien/cx_x", "/auth/verification/cx_x",
                   "/auth/mot-de-passe/cx_x", "/invitation/inv_x"):
        page = H(client.get(chemin).text)
        assert "client-de-mesure" not in page and "op1.js" not in page and 'id="cookie"' not in page, chemin
