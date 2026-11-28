"""Sécurité : chaque défaut corrigé a ici le test qui le prouvait (il échouait avant la correction)."""
import os

import pytest
from conftest import login


def _envoi(client, contenu: bytes = b"abcdef") -> tuple[str, str, str]:
    """Envoie un petit fichier avec la session en cours ; rend (source, chemin relatif, compte)."""
    from voilaclip import db
    from voilaclip.models import Source

    sid = client.post("/api/uploads", json={"filename": "live.mp4", "size": len(contenu)}).json()["id"]
    assert client.put(f"/api/uploads/{sid}?offset=0", content=contenu).json()["received"] == len(contenu)
    with db.session() as s:
        src = s.get(Source, sid)
        return sid, src.file_path, src.account_id


# ---------------------------------------------------------------- 1. fichiers d'un autre compte

def test_media_ne_sert_jamais_le_fichier_d_un_autre_compte(client):
    from voilaclip import storage

    login(client, "Victime")
    _, chemin_a, compte_a = _envoi(client, b"secret-de-A")
    client.post("/auth/deconnexion")
    login(client, "Curieux")
    sid_b, chemin_b, compte_b = _envoi(client, b"fichier-de-B")
    assert compte_a != compte_b
    suite_a = chemin_a.split("/", 2)[2]          # <source>/source.mp4, sous comptes/<A>/

    # Un lien symbolique posé dans le dossier de B vers le fichier de A (fichier de travail détourné).
    lien = storage.root() / "comptes" / compte_b / sid_b / "lien.mp4"
    os.symlink(storage.root() / chemin_a, lien)
    dehors = storage.root().parent / "hors-donnees.txt"
    dehors.write_bytes(b"hors du dossier de donnees")
    os.symlink(dehors, storage.root() / "comptes" / compte_b / sid_b / "dehors.mp4")

    attaques = [
        f"comptes/{compte_b}/%2e%2e/{compte_a}/{suite_a}",             # « .. » encodé : le serveur le décode
        f"comptes/{compte_b}/{sid_b}/%2e%2e/%2e%2e/{compte_a}/{suite_a}",
        f"comptes/{compte_b}/..%2f{compte_a}/{suite_a}",               # séparateur encodé
        f"comptes/{compte_b}/%252e%252e/{compte_a}/{suite_a}",         # encodé deux fois
        f"comptes/{compte_b}/..%5c{compte_a}%5c{suite_a}",             # séparateurs Windows
        f"comptes/{compte_b}/{sid_b}/lien.mp4",                        # lien symbolique vers A
        f"comptes/{compte_b}/{sid_b}/dehors.mp4",                      # lien symbolique hors des données
        f"comptes/{compte_b}/{sid_b}/source.mp4%00.jpg",               # octet nul
        f"comptes/{compte_b}/%2e%2e/%2e%2e/%2e%2e/hors-donnees.txt",   # sortie de la racine
        f"comptes/{compte_b}//{sid_b}/source.mp4",                     # segment vide
        chemin_a,                                                      # demande directe
    ]
    for attaque in attaques:
        reponse = client.get(f"/media/{attaque}")
        assert reponse.status_code == 404, attaque
        assert b"secret-de-A" not in reponse.content and b"hors du dossier" not in reponse.content, attaque
    # Son propre fichier reste servi.
    assert client.get(f"/media/{chemin_b}").content == b"fichier-de-B"


def test_chemin_d_un_compte_verifie_sur_le_chemin_resolu(env):
    from voilaclip import storage

    dossier = storage.source_dir("compteA", "src1")
    (dossier / "source.mp4").write_bytes(b"a")
    storage.source_dir("compteB", "src2")
    assert storage.account_file("compteA", "comptes/compteA/src1/source.mp4") == (dossier / "source.mp4").resolve()
    for mauvais in ("comptes/compteB/../compteA/src1/source.mp4", "comptes/compteA/src1/source.mp4",
                    "comptes/compteB/src2/../../compteA/src1/source.mp4", "comptes/compteB", "comptes/compteB/",
                    "/comptes/compteB/src2/x", "comptes/compteB/src2/x\x00", "comptes\\compteB\\src2\\x",
                    "comptes/compteB/src2/%2e%2e/x", "comptes/compteB/./src2/x", "live/chemin/x.mp4", "", "voilaclip.db"):
        with pytest.raises(ValueError):
            storage.account_file("compteB", mauvais)
    # Le propriétaire se lit sur le chemin résolu, jamais sur le texte reçu.
    assert storage.owner_of("comptes/compteB/../compteA/src1/source.mp4") == "compteA"
    assert storage.owner_of("comptes/compteB/../../ailleurs") is None
    assert storage.owner_of("comptes/compteA/src1/source.mp4") == "compteA"


def test_un_envoi_n_ecrit_jamais_dans_le_dossier_d_un_autre_compte(client):
    from voilaclip import db, services, storage
    from voilaclip.models import Source

    login(client, "Victime")
    _, chemin_a, _ = _envoi(client, b"origine")
    client.post("/auth/deconnexion")
    login(client, "Curieux")
    sid_b = client.post("/api/uploads", json={"filename": "live.mp4", "size": 6}).json()["id"]
    with db.session() as s:                     # ligne corrompue : le chemin pointe chez un autre compte
        src = s.get(Source, sid_b)
        compte_b, src.file_path = src.account_id, chemin_a
    reponse = client.put(f"/api/uploads/{sid_b}?offset=0", content=b"ECRASE")
    assert reponse.status_code == 409
    assert (storage.root() / chemin_a).read_bytes() == b"origine"
    with db.session() as s, pytest.raises(services.Refused):
        services.append_chunk(s, compte_b, sid_b, 0, b"ECRASE")
    assert (storage.root() / chemin_a).read_bytes() == b"origine"


# ---------------------------------------------------------------- 2. lien d'invitation à usage unique

def test_un_lien_d_invitation_utilise_n_ouvre_plus_jamais_de_session(client):
    from voilaclip import beta, db
    from voilaclip.models import User

    with db.session() as s:
        lien = beta.create_invitation(s, "Jérémy", "jeremy@example.com")
    chemin = lien.split("testserver", 1)[1]
    assert client.get(chemin).status_code == 200     # ouvrir la page ne consomme rien : seul le bouton (POST) entre
    assert client.get("/app", follow_redirects=False).status_code == 303
    premier = client.post(chemin, follow_redirects=False)
    assert premier.status_code == 303 and premier.headers["location"] == "/app"   # premier usage : inchangé
    assert client.get("/app").status_code == 200
    with db.session() as s:
        assert s.query(User).filter(User.email == "jeremy@example.com").count() == 1

    # Rouvert après déconnexion, puis depuis un autre navigateur : jamais de session, un message clair.
    client.post("/auth/deconnexion")
    for _ in range(2):
        encore = client.post(chemin, follow_redirects=False)
        assert encore.status_code == 303 and encore.headers["location"] == "/connexion"
        assert client.get("/app", follow_redirects=False).status_code == 303
        page = client.get("/connexion").text
        assert "déjà servi" in page and "connecte-toi" in page
        client.cookies.clear()
    with db.session() as s:
        assert s.query(User).count() == 1
        with pytest.raises(beta.InvitationError, match="déjà servi"):
            beta.redeem(s, chemin.rsplit("/", 1)[1])


# ---------------------------------------------------------------- 3. rattachement par adresse non vérifiée

def _etat(reponse) -> str:
    from urllib.parse import parse_qs, urlparse

    return parse_qs(urlparse(reponse.headers["location"]).query)["state"][0]


def _retour_google(client, monkeypatch, infos: dict):
    """Aller-retour Google complet, fournisseur simulé : rend la réponse du retour. Le jeton d'identité est
    celui que rendrait l'échange du code (sa signature n'est pas lue : voilaclip/integrations/google.py)."""
    import base64
    import dataclasses
    import json
    import time
    from urllib.parse import parse_qs, urlparse

    from voilaclip import config
    from voilaclip.integrations import google

    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, google_login_client_id="client-de-connexion", google_login_client_secret="secret"))
    monkeypatch.setattr(google, "login_ready", lambda wait=1.0: True)
    depart = client.get("/auth/google", follow_redirects=False)
    demande = parse_qs(urlparse(depart.headers["location"]).query)
    revendications = {"iss": "https://accounts.google.com", "aud": "client-de-connexion", "exp": time.time() + 600,
                      "nonce": demande["nonce"][0], **infos}
    charge = base64.urlsafe_b64encode(json.dumps(revendications).encode()).decode().rstrip("=")
    monkeypatch.setattr(google, "login_exchange", lambda code, verifier: {"id_token": f"e.{charge}.s"})
    return client.get(f"/auth/google/callback?code=c&state={demande['state'][0]}", follow_redirects=False)


def _retour_twitch(client, monkeypatch, profil: dict):
    from voilaclip.integrations import twitch

    monkeypatch.setattr(twitch, "configured", lambda: True)
    monkeypatch.setattr(twitch, "exchange_code", lambda code: {"access_token": "jeton-twitch", "expires_in": 3600})
    monkeypatch.setattr(twitch, "get_user", lambda token: profil)
    depart = client.get("/auth/twitch", follow_redirects=False)
    return client.get(f"/auth/twitch/callback?code=c&state={_etat(depart)}", follow_redirects=False)


def _utilisateur(**filtre):
    from voilaclip import db
    from voilaclip.models import User

    with db.session() as s:
        return s.query(User).filter_by(**filtre).one_or_none()


def _connecte(client) -> bool:
    return client.get("/app", follow_redirects=False).status_code == 200


def _session(client) -> dict:
    """Contenu du cookie de session : signé, mais lisible par quiconque le détient."""
    import base64
    import json

    brut = (client.cookies.get("vc_session") or "").strip('"').split(".")[0]
    return json.loads(base64.b64decode(brut + "=" * (-len(brut) % 4))) if brut else {}


def test_google_ne_rattache_que_sur_adresse_verifiee(client, monkeypatch):
    from voilaclip import db, services
    from voilaclip.models import User

    with db.session() as s:      # compte arrivé par invitation : une adresse, aucune identité de fournisseur
        victime = services.login_user(s, email="victime@example.org", name="Victime").id

    # Un compte Google dont l'adresse n'est PAS vérifiée annonce l'adresse de la victime.
    r = _retour_google(client, monkeypatch, {"sub": "g-pirate", "email": "victime@example.org",
                                              "email_verified": False, "name": "Pirate"})
    assert r.status_code == 303 and r.headers["location"] == "/connexion" and not _connecte(client)
    assert _utilisateur(google_sub="g-pirate") is None            # adresse non vérifiée : refus, rien n'est créé
    assert _utilisateur(id=victime).google_sub is None
    with db.session() as s:
        assert s.query(User).count() == 1

    # Adresse vérifiée, mais sur laquelle Google ne fait pas autorité (ni Gmail, ni domaine Workspace) : elle a
    # pu changer de mains depuis sa vérification. Aucun rattachement à un compte existant.
    r = _retour_google(client, monkeypatch, {"sub": "g-ancien", "email": "victime@example.org",
                                              "email_verified": True, "name": "Ancien titulaire"})
    assert r.headers["location"] == "/connexion" and not _connecte(client)
    assert _utilisateur(id=victime).google_sub is None and _utilisateur(google_sub="g-ancien") is None

    # La vraie personne, adresse vérifiée par Google qui fait autorité (domaine Workspace) : rattachée à son compte.
    r = _retour_google(client, monkeypatch, {"sub": "g-victime", "email": "Victime@Example.org",
                                              "email_verified": True, "name": "Victime", "hd": "example.org"})
    assert r.status_code == 303 and r.headers["location"] == "/app" and _connecte(client)
    assert _utilisateur(google_sub="g-victime").id == victime
    client.post("/auth/deconnexion")

    # Une AUTRE identité Google, même adresse vérifiée : jamais de remplacement de l'identité en place.
    r = _retour_google(client, monkeypatch, {"sub": "g-autre", "email": "victime@example.org",
                                              "email_verified": True, "name": "Autre", "hd": "example.org"})
    assert r.headers["location"] == "/connexion" and not _connecte(client)
    assert "existe déjà" in client.get("/connexion").text
    assert _utilisateur(id=victime).google_sub == "g-victime" and _utilisateur(google_sub="g-autre") is None
    with db.session() as s:
        assert s.query(User).count() == 1


def test_twitch_ne_rattache_jamais_par_e_mail(client, monkeypatch):
    from voilaclip import db, services
    from voilaclip.models import Connection, User

    with db.session() as s:
        victime = services.login_user(s, email="victime@example.org", name="Victime").id
    profil = {"id": "t-999", "login": "pirate", "display_name": "Pirate", "email": "victime@example.org"}
    r = _retour_twitch(client, monkeypatch, profil)
    assert r.status_code == 303 and r.headers["location"] == "/connexion" and not _connecte(client)
    assert "existe déjà" in client.get("/connexion").text
    assert _utilisateur(id=victime).twitch_id is None and _utilisateur(twitch_id="t-999") is None
    with db.session() as s:
        assert s.query(User).count() == 1 and s.query(Connection).count() == 0

    # Adresse libre : un compte neuf ; puis identifiant Twitch connu : le même compte, quelle que soit l'adresse.
    r = _retour_twitch(client, monkeypatch, {**profil, "email": "pirate@example.org"})
    assert r.headers["location"] == "/app" and _connecte(client)
    nouveau = _utilisateur(twitch_id="t-999")
    assert nouveau.id != victime and nouveau.email == "pirate@example.org"
    client.post("/auth/deconnexion")
    r = _retour_twitch(client, monkeypatch, {**profil, "email": "victime@example.org"})
    assert r.headers["location"] == "/app" and _connecte(client)
    assert _utilisateur(twitch_id="t-999").id == nouveau.id and _utilisateur(id=victime).twitch_id is None


def test_relier_twitch_deja_pris_par_un_autre_utilisateur_est_refuse_proprement(client, monkeypatch):
    profil = {"id": "t-1", "login": "suko", "display_name": "Suko", "email": "suko@example.org"}
    assert _retour_twitch(client, monkeypatch, profil).headers["location"] == "/app"
    proprietaire = _utilisateur(twitch_id="t-1").id
    client.post("/auth/deconnexion")
    login(client, "Autre")
    r = _retour_twitch(client, monkeypatch, profil)      # « Relier ma chaîne Twitch » depuis un autre compte
    assert r.status_code == 303
    assert "autre compte" in client.get(r.headers["location"]).text
    assert _utilisateur(twitch_id="t-1").id == proprietaire and _utilisateur(name="Autre").twitch_id is None


def test_adresse_fabriquee_jamais_cle_ni_destinataire(client, monkeypatch):
    from voilaclip import beta, db, revenueos, services
    from voilaclip.models import User

    with db.session() as s:
        lien = beta.create_invitation(s, "Sans adresse")
    assert client.post(lien.split("testserver", 1)[1], follow_redirects=False).headers["location"] == "/app"
    invite = _utilisateur(name="Sans adresse")
    assert invite.email.startswith("invite+") and invite.email.endswith("@voilaclip.invalid")   # premier usage inchangé
    client.post("/auth/deconnexion")

    assert not revenueos._deliverable(invite.email) and not revenueos._deliverable("x@quelquechose.invalid")
    assert revenueos._deliverable("streamer@sukoplay.fr")
    with db.session() as s:
        assert not beta.is_invited(s, invite.email)
        # Jamais une clé : ni pour un appel interne, ni pour un fournisseur qui l'annoncerait « vérifiée ».
        assert services.login_user(s, email=invite.email, name="Quelqu'un").id != invite.id
    r = _retour_google(client, monkeypatch, {"sub": "g-x", "email": invite.email, "email_verified": True,
                                              "name": "X"})
    # Une adresse fabriquée n'est pas une adresse : ni rattachement, ni compte créé.
    assert r.status_code == 303 and r.headers["location"] == "/connexion" and _utilisateur(google_sub="g-x") is None
    assert _utilisateur(id=invite.id).google_sub is None
    with db.session() as s:
        assert s.query(User).count() == 2


def test_une_session_ouverte_n_est_jamais_remplacee_sans_le_dire(client, monkeypatch):
    from voilaclip import beta, db
    from voilaclip.models import Invitation

    login(client, "Benjamin")
    moi = _session(client)["uid"]
    with db.session() as s:
        lien = beta.create_invitation(s, "Invité", "invite@example.org")
    assert client.get(lien.split("testserver", 1)[1]).status_code == 200
    r = client.post(lien.split("testserver", 1)[1], follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    assert "déjà connecté" in client.get("/app").text
    with db.session() as s:      # le lien n'est pas consommé, la session n'a pas changé de compte
        assert s.query(Invitation).one().used_at is None
    assert _utilisateur(name="Invité") is None and _session(client)["uid"] == moi
    # Une connexion Google lancée alors qu'une session est ouverte ne change pas d'utilisateur non plus.
    from voilaclip.integrations import google
    monkeypatch.setattr(google, "configured", lambda: True)
    assert client.get("/auth/google", follow_redirects=False).headers["location"] == "/app"
    assert _session(client)["uid"] == moi


def test_changer_d_utilisateur_vide_l_etat_de_la_session(client, monkeypatch):
    from voilaclip.integrations import twitch

    monkeypatch.setattr(twitch, "configured", lambda: True)
    login(client, "Premier")
    client.get("/auth/twitch", follow_redirects=False)            # pose un état OAuth dans la session
    assert "oauth_state" in _session(client)
    assert client.post("/auth/dev", data={"name": "Second"}, follow_redirects=False).status_code == 303
    # L'état posé par « Premier » ne suit pas « Second ».
    assert "oauth_state" not in _session(client) and "uid" in _session(client)


# ---------------------------------------------------------------- 4. environnement par défaut

BON_SECRET = "Zq3vT8mK1xP6wL0sR4yB7nD2hF5jC9aE-uGiOtXeMkWb"
BONNE_CLE = "3q2+78r+3q2+78r+3q2+78r+AAECAwQFBgcICQoLDA0="        # 32 octets variés, en base64


def _reglages(monkeypatch, **variables):
    """Réglages relus avec ces seules variables (sans toucher aux réglages en cours)."""
    from voilaclip import config

    for nom in ("VOILACLIP_ENV", "SECRET_KEY", "TOKENS_KEY", "DEV_LOGIN"):
        monkeypatch.delenv(nom, raising=False)
    for nom, valeur in variables.items():
        monkeypatch.setenv(nom, valeur)
    return config.load_settings()


def test_l_image_tourne_en_production_par_defaut():
    import re
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^ENV\b.*\bVOILACLIP_ENV=prod\b", dockerfile, re.M)


def test_en_production_la_connexion_de_developpement_est_ignoree(client, monkeypatch):
    import dataclasses

    from voilaclip import config

    prod = _reglages(monkeypatch, VOILACLIP_ENV="prod", SECRET_KEY=BON_SECRET, TOKENS_KEY=BONNE_CLE, DEV_LOGIN="1")
    assert prod.env == "prod" and prod.dev_login is False
    # Toute valeur qui n'est ni « dev » ni « test » vaut production (variable vide, faute de frappe, majuscules).
    for valeur in ("", "production", " PROD ", "preprod", "devel"):
        r = _reglages(monkeypatch, VOILACLIP_ENV=valeur, SECRET_KEY=BON_SECRET, TOKENS_KEY=BONNE_CLE, DEV_LOGIN="1")
        assert r.env == "prod" and r.dev_login is False, valeur
    assert _reglages(monkeypatch, VOILACLIP_ENV="dev   # dev | prod", DEV_LOGIN="1").env == "dev"
    assert _reglages(monkeypatch, DEV_LOGIN="1").dev_login is True          # hors image : développement
    # Même si les réglages disaient le contraire, la route et la page ne s'ouvrent pas en production.
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, env="prod", dev_login=True))
    r = client.post("/auth/dev", data={"name": "Intrus"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/connexion" and not _connecte(client)
    assert _utilisateur(name="Intrus") is None
    assert "/auth/dev" not in client.get("/connexion").text


def test_refus_de_demarrer_en_production_avec_un_secret_absent_ou_de_demonstration(monkeypatch):
    import base64

    assert _reglages(monkeypatch, VOILACLIP_ENV="prod", SECRET_KEY=BON_SECRET, TOKENS_KEY=BONNE_CLE).env == "prod"
    mauvais_secrets = ("", "dev-seulement-pas-un-secret", "changeme", "secret", "a" * 40, "0123456789" * 2,
                       "CHANGE-ME-CHANGE-ME-CHANGE-ME")
    for secret in mauvais_secrets:
        with pytest.raises(RuntimeError, match="SECRET_KEY"):
            _reglages(monkeypatch, VOILACLIP_ENV="prod", SECRET_KEY=secret, TOKENS_KEY=BONNE_CLE)
    mauvaises_cles = ("", "pas-du-base64-!!", base64.b64encode(bytes(32)).decode(), base64.b64encode(b"x" * 32).decode(),
                      base64.b64encode(b"trop court").decode(), BON_SECRET)
    for cle in mauvaises_cles:
        with pytest.raises(RuntimeError, match="TOKENS_KEY"):
            _reglages(monkeypatch, VOILACLIP_ENV="prod", SECRET_KEY=BON_SECRET, TOKENS_KEY=cle)
    # Hors production, rien n'est exigé (développement, tests).
    assert _reglages(monkeypatch, VOILACLIP_ENV="dev").secret_key
    assert _reglages(monkeypatch, VOILACLIP_ENV="test").env == "test"
