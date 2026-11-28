"""Réseaux ajoutés le 21/11/2026 : Threads, Bluesky, Pinterest, LinkedIn, Discord, Telegram (Snapchat et Reddit codés,
fermés par RESEAUX_FERMES). Liaison, choix après la liaison, publication avec les champs de chaque réseau, limites,
textes, quotas, relevés — et la règle d'isolation de l'agrégateur, qui ne change pas : liste FERMÉE de routes, filtre
du profil sur toute lecture de liste, appartenance relue avant chaque lecture d'un compte.

Aucun appel réel : le transport est simulé (tests/test_durci_reseaux.py), et il renvoie EXPRÈS des comptes d'autres
profils (la clé de l'agrégateur est partagée, des comptes personnels y sont reliés)."""
from __future__ import annotations

import base64
import dataclasses
import logging
from typing import ClassVar
from urllib.parse import urlparse

import pytest
from conftest import login, post_valide
from test_durci_reseaux import (
    FOURNISSEUR,
    FauxAgregateur,
    _compte,
    _compte_de,
    _connexion,
    _demander,
    _publication,
    _publier,
    _short_valide,
)

MOT_DE_PASSE = "abcd-efgh-ijkl-mnop"


class FauxAgregateur2(FauxAgregateur):
    """Le faux agrégateur, avec les routes des nouveaux réseaux (liaison à code, choix après la liaison)."""

    def __init__(self):
        super().__init__()
        self.comptes += [
            {"_id": "perso-dc", "platform": "discord", "profileId": "prof-ros", "username": "fondateur", "isActive": True},
            {"_id": "perso-tg", "platform": "telegram", "profileId": "prof-ros", "username": "fondateur",
             "isActive": True},
            {"_id": "perso-rd", "platform": "reddit", "profileId": "prof-ros", "username": "fondateur", "isActive": True},
        ]
        self.telegram = {"status": "pending"}
        self.bluesky_heberge = True
        self.bluesky_refuse = False
        self.salon_d_un_autre = False

    def _repondre(self, a: dict):
        method, path, corps = a["method"], a["path"], a["json"] or {}
        if (method, path) == ("GET", "/connect/telegram"):
            return 200, {"code": "VC-7Q2K", "botUsername": "PublieBot", "expiresAt": "2026-11-21T12:15:00Z",
                         "instructions": ["Add the bot"]}
        if (method, path) == ("PATCH", "/connect/telegram"):
            return 200, self.telegram
        if (method, path) == ("GET", "/connect/bluesky") and not self.bluesky_heberge:
            return 200, {"state": "etat-bluesky-du-service"}
        if (method, path) == ("POST", "/connect/bluesky/credentials"):
            if self.bluesky_refuse:
                return 401, {"error": f"invalid credentials for {corps.get('identifier')} / {corps.get('appPassword')}"}
            compte = {"_id": "bs-1", "platform": "bluesky", "profileId": self._profil_courant, "username": "suko.bsky.social",
                      "displayName": "Suko", "isActive": True}
            self.comptes.append(compte)
            return 200, {"message": "Bluesky connected successfully", "account": compte}
        if method == "GET" and path.startswith("/accounts/") and path.count("/") == 3:
            ident, suite = path.split("/")[2], path.split("/")[3]
            if suite == "discord-settings":
                autre = "un-autre-compte" if self.salon_d_un_autre else ident
                return 200, {"account": {"_id": autre, "platform": "discord", "channelId": "c-annonces",
                                         "channelName": "annonces", "channelType": "5", "guildId": "g-1"}}
            if suite == "discord-channels":
                return 200, {"channels": [{"id": "c-general", "name": "general", "type": 0},
                                          {"id": "c-annonces", "name": "annonces", "type": 5},
                                          {"id": "c-clips", "name": "clips", "type": 15},
                                          {"id": "c-vocal", "name": "vocal", "type": 2}]}
            if suite == "pinterest-boards":
                return 200, {"boards": self.tableaux}
            if suite == "linkedin-organizations":
                return 200, {"organizations": self.pages}
            if suite == "reddit-subreddits":
                return 200, {"subreddits": [{"id": "t5_1", "name": "gaming", "over18": False},
                                            {"id": "t5_2", "name": "sukoplay", "over18": False}],
                             "defaultSubreddit": "gaming"}
            if suite == "reddit-flairs":
                return 200, {"flairs": [{"id": "fl-clip", "text": "Clip"}]}
        return super()._repondre(a)

    tableaux: ClassVar[list[dict]] = [{"id": "b-1", "name": "Mes clips"}, {"id": "b-2", "name": "Fortnite"}]
    pages: ClassVar[list[dict]] = []
    _profil_courant = ""


@pytest.fixture()
def faux(env, monkeypatch):
    from voilaclip import config
    from voilaclip.integrations import zernio
    from voilaclip.web import debit

    monkeypatch.setenv("ZERNIO_API_KEY", "cle-de-test")
    config.reload_settings()
    debit.reset()                     # freins des écrans des réseaux (voilaclip/web/reseaux.py) : par test
    agregateur = FauxAgregateur2()
    monkeypatch.setattr(zernio.httpx, "request", agregateur.request)
    monkeypatch.setattr(zernio.httpx, "put", agregateur.put)
    return agregateur


def _ouvrir_tout(monkeypatch):
    """RESEAUX_FERMES=aucun : Snapchat et Reddit ouverts, pour essayer leur code."""
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, reseaux_fermes=()))


def _retour(client, faux, platform: str, **params):
    """Commence la liaison, puis revient comme le navigateur au bout de l'écran du réseau."""
    r = client.get(f"/auth/reseau/{platform}", params=params, follow_redirects=False)
    assert r.status_code == 303, r.text
    retour = urlparse(faux.faits("GET", f"/connect/{platform}")[-1]["params"]["redirect_url"])
    return client.get(f"{retour.path}?{retour.query}", follow_redirects=False)


def _conn(acc: str, provider: str):
    from voilaclip import db
    from voilaclip.models import Connection
    with db.session() as s:
        rows = s.query(Connection).filter(Connection.account_id == acc, Connection.provider == provider).all()
        for row in rows:
            s.expunge(row)
        return rows


def _poser_choix(conn_id: str, choix: dict) -> None:
    from voilaclip import db
    from voilaclip.models import Connection
    with db.session() as s:
        conn = s.get(Connection, conn_id)
        conn.meta = {**(conn.meta or {}), "reseau": choix}


def _cible(faux) -> dict:
    return faux.faits("POST", "/posts")[-1]["json"]["platforms"][0]


def _avec_couverture(short_id: str) -> str:
    """Pose une vraie miniature (fichiers verticale et paysage) au short."""
    from voilaclip import db, storage
    from voilaclip.models import Short
    with db.session() as s:
        sh = s.get(Short, short_id)
        video = storage.local(sh.video_path)
        for nom in ("m-v.jpg", "m.jpg"):
            (video.parent / nom).write_bytes(b"jpeg")
        sh.thumbs = [{"vertical": storage.rel(video.parent / "m-v.jpg"), "landscape": storage.rel(video.parent / "m.jpg"),
                      "t": 3610.0, "text": "OUI"}]
    return short_id


def _lien_suivi(acc: str) -> None:
    from voilaclip import db
    from voilaclip.models import TrackedLink
    with db.session() as s:
        s.add(TrackedLink(account_id=acc, code="lien01", label="Ma boutique", destination="https://exemple.fr/boutique"))


# ---------------------------------------------------------------- liste fermée, isolation

def test_les_routes_ajoutees_sont_des_lectures_bornees_et_le_reste_est_refuse(env):
    from voilaclip.integrations import zernio

    permises = [("PATCH", "/connect/telegram", {"code": "VC-1"}), ("GET", "/connect/telegram", {"profileId": "p"}),
                ("POST", "/connect/bluesky/credentials", None), ("GET", "/accounts/a1/discord-settings", None),
                ("GET", "/accounts/a1/discord-channels", None), ("GET", "/accounts/a1/pinterest-boards", None),
                ("GET", "/accounts/a1/linkedin-organizations", None), ("GET", "/accounts/a1/reddit-subreddits", None),
                ("GET", "/accounts/a1/reddit-flairs", {"subreddit": "gaming"})]
    for methode, chemin, params in permises:
        zernio._allowed(methode, chemin, params)
    for reseau in ("threads", "bluesky", "pinterest", "linkedin", "discord", "telegram", "snapchat", "reddit"):
        zernio._allowed("GET", f"/connect/{zernio.PLATFORMS[reseau]}", {"profileId": "p"})
    refusees = [
        ("PATCH", "/connect/telegram", None),                       # sans son filtre « code »
        ("GET", "/accounts/a1/reddit-flairs", None),                # sans son filtre « subreddit »
        ("GET", "/connect/telegram", None),                         # sans profil
        ("GET", "/connect/telegram", {"profileId": "p", "purpose": "notifications"}),
        ("GET", "/connect/discord", {"profileId": "p", "headless": "true"}),
        ("PATCH", "/accounts/a1/discord-settings", None), ("PUT", "/accounts/a1/pinterest-boards", None),
        ("POST", "/accounts/a1/pinterest-boards", None), ("PUT", "/accounts/a1/reddit-subreddits", None),
        ("PUT", "/accounts/a1/linkedin-organization", None), ("POST", "/connect/discord", None),
        ("GET", "/connect/pinterest/select-board", {"profileId": "p"}), ("POST", "/connect/snapchat/select-profile", None),
        ("GET", "/users", None), ("GET", "/connect/pending-data", None), ("POST", "/discord/dms", None),
        ("GET", "/accounts/a1/telegram-commands", None), ("GET", "/reddit/feed", None),
        ("GET", "/accounts/a1/bluesky-settings", None), ("GET", "/accounts/a/b/discord-settings", None),
    ]
    for methode, chemin, params in refusees:
        with pytest.raises(zernio.ZernioError):
            zernio._allowed(methode, chemin, params)


def test_une_lecture_de_choix_verifie_le_compte_dans_le_profil_avant_tout_envoi(faux):
    from voilaclip.integrations import zernio

    acc = _compte("iso")
    faux.relier(acc, "discord", "dc-a")
    faux.relier(acc, "pinterest", "pi-a")
    espace = zernio.Espace(acc)
    # Compte d'un autre profil, sans profil, ou d'un autre réseau : refusé AVANT la lecture.
    def etiquettes(compte):           # un sous-forum valide : seul le compte décide
        return espace.etiquettes_reddit(compte, "gaming")
    for lire, compte in ((espace.reglages_discord, "perso-dc"), (espace.salons_discord, "orphelin-tt"),
                         (espace.tableaux_pinterest, "dc-a"), (espace.pages_linkedin, "pi-a"),
                         (espace.sous_forums_reddit, "perso-ig"), (etiquettes, "perso-ig"), (etiquettes, "perso-rd"),
                         (etiquettes, "dc-a")):
        with pytest.raises(zernio.HorsProfil):
            lire(compte)
    assert not [a for a in faux.appels if a["path"].startswith("/accounts/") and a["path"].count("/") == 3]
    assert not [a for a in faux.appels if a["path"].endswith("/reddit-flairs")]
    # Une réponse qui nomme un autre compte est jetée.
    faux.salon_d_un_autre = True
    with pytest.raises(zernio.HorsProfil):
        espace.reglages_discord("dc-a")
    # La liste lue est celle du compte vérifié, et l'appartenance a été relue, filtre du profil compris.
    faux.salon_d_un_autre = False
    salons = espace.salons_discord("dc-a")
    assert [s["id"] for s in salons] == ["c-general", "c-annonces", "c-clips"]       # ni salon vocal
    lecture = faux.faits("GET", "/accounts/dc-a/discord-channels")[-1]
    index = faux.appels.index(lecture)
    assert faux.appels[index - 1]["path"] == "/accounts" and \
        faux.appels[index - 1]["params"]["profileId"] == faux.profil_de(acc)
    with pytest.raises(zernio.ZernioError):
        espace.etiquettes_reddit("dc-a", "pas un nom/../")


# ---------------------------------------------------------------- liaison : le strict nécessaire, par réseau

@pytest.mark.parametrize("reseau, portees, attendu", [
    ("threads", "posting,analytics,comments", True),
    ("linkedin", "posting,analytics,comments", False),
    ("pinterest", "posting,analytics", False),
    ("bluesky", None, False),
    ("discord", None, False),
])
def test_la_liaison_de_chaque_reseau_demande_ses_seules_portees(client, faux, reseau, portees, attendu):
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    r = client.get(f"/auth/reseau/{reseau}", params={"pseudo": "@suko"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://agregateur.example/oauth"
    appel = faux.faits("GET", "/connect/")[-1]
    assert appel["path"] == f"/connect/{reseau}" and appel["params"]["profileId"] == faux.profil_de(acc)
    assert appel["params"].get("scopes") == portees                    # absent là où le réseau le refuse
    assert ("expectedUsername" in appel["params"]) is attendu          # seulement là où il est honoré
    assert not {"purpose", "headless", "forceReauth"} & set(appel["params"])


def test_un_reseau_ferme_ne_se_relie_pas_et_n_appelle_rien(client, faux):
    from voilaclip.integrations import zernio

    login(client, "Streamer A")
    for reseau in ("snapchat", "reddit"):
        r = client.get(f"/auth/reseau/{reseau}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/app/connexions"
    assert not faux.faits("GET", "/connect/")
    page = client.get("/app/connexions").text
    assert page.count("Bientôt") >= 2 and 'href="/auth/reseau/snapchat"' not in page
    with pytest.raises(zernio.ZernioError):
        zernio.Espace(_compte_de("Streamer A")).lien_de_liaison("reddit", "https://x.example/r")


# ---------------------------------------------------------------- Discord : un salon = un compte

def test_discord_lit_le_salon_au_retour_et_publie_dans_ce_salon_sous_le_nom_du_streamer(client, faux):
    from voilaclip import db
    from voilaclip.models import Account

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    with db.session() as s:
        account = s.get(Account, acc)
        account.settings = {**(account.settings or {}), "streamer_name": "Suko Discord Clyde"}
    faux.relier(acc, "discord", "dc-1")
    r = _retour(client, faux, "discord")
    assert r.status_code == 303 and r.headers["location"] == "/app/connexions"   # salon déjà choisi chez le réseau
    (conn,) = _conn(acc, "discord")
    assert conn.meta["reseau"]["channel_id"] == "c-annonces" and conn.meta["reseau"]["nom"] == "#annonces"
    assert faux.faits("GET", "/accounts/dc-1/discord-settings")
    page = client.get("/app/connexions").text
    assert "Publie sur : #annonces" in page and f"/app/connexions/{conn.id}/choix" in page
    sh = _short_valide(acc)
    assert _publier(_demander(acc, sh, "discord")) is None
    cible = _cible(faux)
    donnees = cible["platformSpecificData"]
    assert donnees["channelId"] == "c-annonces" and donnees["crosspost"] is False
    assert donnees["webhookUsername"] == "Suko" and "forumThreadName" not in donnees   # ni « Discord » ni « Clyde »
    texte = faux.faits("POST", "/posts")[-1]["json"]["content"]
    assert "#" not in texte                                                         # aucun hashtag sur Discord
    # Un salon forum demande le nom du fil : l'accroche du post, pas le nom du streamer (chaque fil a le sien).
    _poser_choix(conn.id, {"channel_id": "c-clips", "channel_type": "15", "nom": "#clips"})
    forum = _short_valide(acc)
    assert _publier(_demander(acc, forum, "discord", title="Boss final avec une potion")) is None
    donnees = _cible(faux)["platformSpecificData"]
    assert donnees["channelId"] == "c-clips" and donnees["forumThreadName"] == "Boss final avec une potion"


def test_discord_sans_salon_ne_publie_rien_et_dit_pourquoi(faux):
    from voilaclip import db, services

    acc = _compte("sans-salon")
    faux.relier(acc, "discord", "dc-x")
    _connexion(acc, "discord", "dc-x")                 # relié, mais aucun salon connu
    sh = _short_valide(acc)
    with db.session() as s:
        post_valide(s, sh, "discord")
        with pytest.raises(services.Refused) as refus:
            services.request_publication(s, acc, sh, "discord", None)
    assert "salon Discord" in str(refus.value) and FOURNISSEUR not in str(refus.value).lower()
    assert not faux.faits("POST", "/posts") and not faux.depots


def test_le_choix_d_un_salon_n_accepte_qu_un_salon_de_la_liste_relue(client, faux):
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "discord", "dc-2")
    _retour(client, faux, "discord")
    (conn,) = _conn(acc, "discord")
    page = client.get(f"/app/connexions/{conn.id}/choix").text
    assert "general" in page and "annonces" in page and "vocal" not in page and "salon d&#39;annonces" in page
    r = client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "c-vocal"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/choix")          # pas dans la liste : refusé
    assert _conn(acc, "discord")[0].meta["reseau"]["channel_id"] == "c-annonces"
    r = client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "c-general"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/connexions#discord"
    assert _conn(acc, "discord")[0].meta["reseau"] == {"guild_id": "g-1", "channel_id": "c-general",
                                                       "channel_type": "0", "nom": "#general"}
    # Le compte d'un autre espace : introuvable.
    login(client, "Streamer B")
    assert client.get(f"/app/connexions/{conn.id}/choix").status_code == 404


def test_un_choix_dont_le_compte_n_est_plus_dans_le_profil_n_est_jamais_lu(client, faux):
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.profil_de(acc)
    conn = _connexion(acc, "discord", "perso-dc")      # ligne fausse en base : un compte d'un autre profil
    page = client.get(f"/app/connexions/{conn}/choix")
    assert page.status_code == 200 and "La liste n&#39;a pas pu être lue" in page.text
    assert not faux.faits("GET", "/accounts/perso-dc/")
    r = client.post(f"/app/connexions/{conn}/choix", data={"choix": "c-general"}, follow_redirects=False)
    assert r.status_code == 303 and not faux.faits("GET", "/accounts/perso-dc/")


# ---------------------------------------------------------------- Pinterest : tableau, lien de destination, couverture

def test_pinterest_demande_le_tableau_puis_publie_l_epingle_avec_son_lien(client, faux):
    from voilaclip import db, services

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "pinterest", "pi-1")
    r = _retour(client, faux, "pinterest")
    (conn,) = _conn(acc, "pinterest")
    assert r.headers["location"] == f"/app/connexions/{conn.id}/choix"               # deux tableaux : à choisir
    _lien_suivi(acc)
    sh = _short_valide(acc)
    with db.session() as s:
        post_valide(s, sh, "pinterest")
        with pytest.raises(services.Refused) as refus:
            services.request_publication(s, acc, sh, "pinterest", None)
    assert "tableau Pinterest" in str(refus.value)
    page = client.get(f"/app/connexions/{conn.id}/choix").text
    assert "Mes clips" in page and "Fortnite" in page and "checked" not in page        # aucun tableau d'office
    client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "b-2"})
    assert _conn(acc, "pinterest")[0].meta["reseau"] == {"board_id": "b-2", "nom": "Fortnite"}
    assert _publier(_demander(acc, sh, "pinterest")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    donnees = envoi["platforms"][0]["platformSpecificData"]
    assert donnees["boardId"] == "b-2" and donnees["title"] and len(donnees["title"]) <= 100
    assert donnees["link"].startswith("http://testserver/l/lien01") and "s=pinterest" in donnees["link"]
    assert "/l/lien01" not in envoi["content"]                                       # jamais dans la description
    assert "isAiGenerated" not in donnees


def test_pinterest_avec_un_seul_tableau_le_prend(client, faux, monkeypatch):
    monkeypatch.setattr(FauxAgregateur2, "tableaux", [{"id": "b-seul", "name": "Clips"}])
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "pinterest", "pi-2")
    assert _retour(client, faux, "pinterest").headers["location"] == "/app/connexions"
    assert _conn(acc, "pinterest")[0].meta["reseau"] == {"board_id": "b-seul", "nom": "Clips"}


# ---------------------------------------------------------------- LinkedIn : profil ou page

def test_linkedin_sans_page_publie_sur_le_profil_avec_miniature_et_premier_commentaire(client, faux):
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "linkedin", "li-1")
    assert _retour(client, faux, "linkedin").headers["location"] == "/app/connexions"
    assert _conn(acc, "linkedin")[0].meta["reseau"]["cible"] == "profil"
    _lien_suivi(acc)
    sh = _avec_couverture(_short_valide(acc))
    assert _publier(_demander(acc, sh, "linkedin")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    donnees = envoi["platforms"][0]["platformSpecificData"]
    assert "organizationUrn" not in donnees and donnees["firstComment"].startswith("Ma boutique : http://testserver/l/")
    assert envoi["mediaItems"][0]["thumbnail"] == "https://cdn.example/v.mp4"        # la couverture verticale déposée
    assert len(faux.depots) == 2                                                    # la vidéo, puis la couverture


def test_linkedin_avec_des_pages_fait_choisir_et_publie_sur_la_page(client, faux, monkeypatch):
    monkeypatch.setattr(FauxAgregateur2, "pages", [{"id": "123456", "localizedName": "Team Suko"}])
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "linkedin", "li-2")
    r = _retour(client, faux, "linkedin")
    (conn,) = _conn(acc, "linkedin")
    assert r.headers["location"] == f"/app/connexions/{conn.id}/choix"
    page = client.get(r.headers["location"]).text
    assert "Mon profil (LI-2)" in page and "Team Suko" in page
    client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "urn:li:organization:123456"})
    assert _conn(acc, "linkedin")[0].meta["reseau"]["organization_urn"] == "urn:li:organization:123456"
    assert _publier(_demander(acc, _short_valide(acc), "linkedin")) is None
    assert _cible(faux)["platformSpecificData"]["organizationUrn"] == "urn:li:organization:123456"


# ---------------------------------------------------------------- Threads, Bluesky : champs du réseau

def test_threads_et_bluesky_partent_avec_leurs_champs(faux):
    acc = _compte("fils")
    _lien_suivi(acc)
    for reseau in ("threads", "bluesky"):
        faux.relier(acc, reseau, f"{reseau}-1")
        _connexion(acc, reseau, f"{reseau}-1")
    assert _publier(_demander(acc, _short_valide(acc), "threads", hashtags="#fortnite")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    donnees = envoi["platforms"][0]["platformSpecificData"]
    assert donnees["topic_tag"] == "fortnite"                                       # le hashtag du jeu, sans « # »
    assert donnees["firstComment"].startswith("Ma boutique : ") and "/l/lien01" not in envoi["content"]
    assert len(envoi["content"]) <= 500 and "thumbnail" not in envoi["mediaItems"][0]
    assert _publier(_demander(acc, _short_valide(acc), "bluesky")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    assert envoi["platforms"][0]["platformSpecificData"] == {"langs": ["fr"]}
    assert len(envoi["content"]) <= 300 and "http" not in envoi["content"]


# ---------------------------------------------------------------- Telegram : liaison par code

def test_telegram_se_relie_par_un_code_et_ne_garde_que_le_canal_du_profil(client, faux, monkeypatch):
    from voilaclip.web import reseaux
    monkeypatch.setattr(reseaux, "VERIFIER_TOUTES_LES", 0)       # vérifications rapprochées : le frein a son test
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    assert client.get("/auth/reseau/telegram", follow_redirects=False).headers["location"] == "/app/connexions/telegram"
    page = client.get("/app/connexions/telegram")
    assert page.status_code == 200 and "VC-7Q2K" in page.text and "@PublieBot" in page.text
    appel = faux.faits("GET", "/connect/telegram")[-1]
    assert appel["params"] == {"profileId": faux.profil_de(acc)}                     # ni « purpose », ni portées
    assert client.post("/app/connexions/telegram/etat").json() == {"etat": "attente", "suite": ""}
    assert faux.faits("PATCH", "/connect/telegram")[-1]["params"] == {"code": "VC-7Q2K"}
    # Le service annonce un canal d'un AUTRE profil : rien n'est rattaché.
    faux.telegram = {"status": "connected", "chatId": "-1001", "chatTitle": "Canal perso", "account": {"_id": "perso-tg"}}
    assert client.post("/app/connexions/telegram/etat").json()["etat"] == "erreur"
    assert _conn(acc, "telegram") == []
    # Un nouveau code, puis le bon canal.
    client.get("/app/connexions/telegram?nouveau=1")
    faux.relier(acc, "telegram", "tg-1")
    faux.telegram = {"status": "connected", "chatId": "-1002", "chatTitle": "Les clips de Suko",
                     "account": {"_id": "tg-1"}}
    assert client.post("/app/connexions/telegram/etat").json() == {"etat": "relie", "suite": "/app/connexions#telegram"}
    (conn,) = _conn(acc, "telegram")
    assert conn.display_name == "Les clips de Suko" and conn.meta["reseau"]["chat_id"] == "-1002"
    assert conn.meta["via"] == "zernio" and conn.meta["profile_id"] == faux.profil_de(acc)


def test_telegram_publie_en_html_echappe_avec_le_lien_dans_le_texte(faux):
    acc = _compte("tg")
    _lien_suivi(acc)
    faux.relier(acc, "telegram", "tg-2")
    conn = _connexion(acc, "telegram", "tg-2")
    _poser_choix(conn, {"chat_id": "-1003", "canal": "Canal", "nom": "Canal"})
    assert _publier(_demander(acc, _short_valide(acc), "telegram", caption="Score < 3 & je tente")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    assert envoi["platforms"][0]["platformSpecificData"] == {"parseMode": "HTML", "disableWebPagePreview": True}
    assert "Score &lt; 3 &amp; je tente" in envoi["content"] and "<" not in envoi["content"]
    assert "http://testserver/l/lien01" in envoi["content"]                         # le lien suivi, dans le texte


def test_telegram_sans_service_ne_montre_pas_de_code(client, env):
    login(client, "Streamer A")
    r = client.get("/app/connexions/telegram", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/app/connexions")


# ---------------------------------------------------------------- Bluesky : repli par mot de passe d'application

def test_bluesky_sans_page_hebergee_passe_par_notre_formulaire_sans_rien_garder(client, faux, caplog):
    caplog.set_level(logging.DEBUG)
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.bluesky_heberge = False
    faux._profil_courant = faux.profil_de(acc)
    r = client.get("/auth/reseau/bluesky", follow_redirects=False)
    assert r.headers["location"] == "/app/connexions/bluesky"
    cookie = str(client.cookies.get("vc_session")).split(".")[0]
    session = base64.b64decode(cookie + "=" * (-len(cookie) % 4)).decode("utf-8", "replace")
    assert '"reseau_state"' in session and "etat-bluesky-du-service" not in session   # chiffré dans la session
    page = client.get("/app/connexions/bluesky")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    # Refusé par le service : ni l'identifiant ni le mot de passe au journal.
    faux.bluesky_refuse = True
    client.post("/app/connexions/bluesky", data={"identifiant": "suko.bsky.social", "mot_de_passe": MOT_DE_PASSE})
    assert _conn(acc, "bluesky") == []
    faux.bluesky_refuse = False
    r = client.post("/app/connexions/bluesky", data={"identifiant": "suko.bsky.social", "mot_de_passe": MOT_DE_PASSE},
                    follow_redirects=False)
    assert r.status_code == 303
    envoi = faux.faits("POST", "/connect/bluesky/credentials")[-1]
    assert envoi["json"]["state"] == "etat-bluesky-du-service" and envoi["json"]["appPassword"] == MOT_DE_PASSE
    (conn,) = _conn(acc, "bluesky")
    assert conn.external_id == "bs-1" and MOT_DE_PASSE not in str(conn.meta)
    assert MOT_DE_PASSE not in caplog.text and "suko.bsky.social" not in caplog.text
    assert not faux.faits("GET", "/users")
    # Une seconde fois : la liaison commencée est consommée.
    r = client.post("/app/connexions/bluesky", data={"identifiant": "x", "mot_de_passe": "y"}, follow_redirects=False)
    assert r.headers["location"].startswith("/app/connexions") and len(faux.faits("POST", "/connect/bluesky")) == 2


def test_bluesky_d_un_autre_profil_est_refuse(faux):
    from voilaclip.integrations import zernio

    acc = _compte("bs-iso")
    faux.profil_de(acc)
    faux._profil_courant = "prof-ros"                 # le service rend un compte d'un autre profil
    with pytest.raises(zernio.HorsProfil):
        zernio.Espace(acc).relier_bluesky("x.bsky.social", MOT_DE_PASSE, "etat", "https://x.example/r")


# ---------------------------------------------------------------- Snapchat, Reddit : codés, fermés

def test_snapchat_refuse_un_short_trop_long_pour_spotlight(faux, monkeypatch):
    from voilaclip import db, services

    _ouvrir_tout(monkeypatch)
    acc = _compte("snap")
    faux.relier(acc, "snapchat", "sn-1")
    _connexion(acc, "snapchat", "sn-1")
    long = _short_valide(acc)
    with db.session() as s:
        from voilaclip.models import Short
        s.get(Short, long).duration = 70.0
    with db.session() as s:
        post_valide(s, long, "snapchat")
        with pytest.raises(services.Refused) as refus:
            services.request_publication(s, acc, long, "snapchat", None)
    assert "70 s" in str(refus.value) and "60 s" in str(refus.value)
    assert _publier(_demander(acc, _short_valide(acc), "snapchat")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    assert envoi["platforms"][0]["platformSpecificData"] == {"contentType": "spotlight"}
    assert len(envoi["content"]) <= 160 and "http" not in envoi["content"]


def test_un_reseau_ferme_apres_la_liaison_ne_publie_plus(faux, monkeypatch):
    from voilaclip import config, db, services

    _ouvrir_tout(monkeypatch)
    acc = _compte("ferme")
    faux.relier(acc, "snapchat", "sn-2")
    _connexion(acc, "snapchat", "sn-2")
    sh = _short_valide(acc)
    pub_id = _demander(acc, sh, "snapchat")
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, reseaux_fermes=("snapchat",)))
    exc = _publier(pub_id)
    assert exc is not None and type(exc).__name__ == "Permanent"
    pub, _ = _publication(pub_id)
    assert pub.status == "failed" and "Snapchat" in pub.error and not faux.faits("POST", "/posts")
    with db.session() as s, pytest.raises(services.Refused):
        services.request_publication(s, acc, sh, "snapchat", None)


def test_reddit_le_streamer_choisit_et_confirme_son_sous_forum(client, faux, monkeypatch):
    _ouvrir_tout(monkeypatch)
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "reddit", "rd-1")
    r = _retour(client, faux, "reddit", pseudo="suko")
    (conn,) = _conn(acc, "reddit")
    assert r.headers["location"] == f"/app/connexions/{conn.id}/choix"               # jamais par défaut
    appel = faux.faits("GET", "/connect/reddit")[-1]
    assert appel["params"]["scopes"] == "posting,analytics" and appel["params"]["expectedUsername"] == "suko"
    page = client.get(r.headers["location"]).text
    assert "r/gaming" in page and "r/sukoplay" in page and "checked" not in page       # « défaut » du service ignoré
    # Sans la confirmation, rien n'est gardé.
    client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "sukoplay"})
    assert "subreddit" not in _conn(acc, "reddit")[0].meta.get("reseau", {})
    page = client.get(f"/app/connexions/{conn.id}/choix?sous_forum=sukoplay").text
    assert "Clip" in page
    client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "sukoplay", "confirme": "oui", "etiquette": "fl-clip"})
    choix = _conn(acc, "reddit")[0].meta["reseau"]
    assert choix == {"subreddit": "sukoplay", "nom": "r/sukoplay", "confirme": True, "nsfw": False, "spoiler": False,
                     "flair_id": "fl-clip", "flair": "Clip"}
    assert _publier(_demander(acc, _short_valide(acc), "reddit")) is None
    envoi = faux.faits("POST", "/posts")[-1]["json"]
    donnees = envoi["platforms"][0]["platformSpecificData"]
    assert donnees["subreddit"] == "sukoplay" and donnees["title"] and donnees["nativeVideo"] is True
    assert donnees["flairId"] == "fl-clip" and donnees["nsfw"] is False and "url" not in donnees
    # Ni hashtag, ni lien, ni appel au live dans le corps (autopromotion).
    assert "#" not in envoi["content"] and "http" not in envoi["content"]
    assert "Le live complet" not in envoi["content"] and "En live" not in envoi["content"]


def test_changer_de_sous_forum_fait_revalider_les_posts_reddit(client, faux, monkeypatch):
    from voilaclip import db, posts

    _ouvrir_tout(monkeypatch)
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "reddit", "rd-2")
    _retour(client, faux, "reddit")
    (conn,) = _conn(acc, "reddit")
    client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "gaming", "confirme": "oui"})
    sh = _short_valide(acc)
    with db.session() as s:
        post_valide(s, sh, "reddit")
    client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "sukoplay", "confirme": "oui"})
    with db.session() as s:
        assert posts.post_of(s, sh, "reddit").status == "pret"


# ---------------------------------------------------------------- Discord : la version allégée sous 25 Mo

def test_discord_recoit_une_version_allegee_quand_le_short_est_trop_lourd(faux, monkeypatch):
    from voilaclip import pipeline, storage
    from voilaclip.integrations import zernio
    from voilaclip.media import allegement

    acc = _compte("lourd")
    faux.relier(acc, "discord", "dc-l")
    conn = _connexion(acc, "discord", "dc-l")
    _poser_choix(conn, {"channel_id": "c-1", "channel_type": "0", "nom": "#clips"})
    monkeypatch.setitem(zernio.TAILLE_MAX, "discord", 10)            # le fichier d'essai (64 octets) « dépasse »
    faits = []

    def leger(video, plafond, duree):
        faits.append((video.name, plafond, duree))
        sortie = video.with_name("leger.mp4")
        sortie.write_bytes(b"0" * 8)
        return sortie
    monkeypatch.setattr(allegement, "version_legere", leger)
    sh = _short_valide(acc)
    assert _publier(_demander(acc, sh, "discord")) is None
    assert faits == [("s.mp4", 10, 30.0)] and len(faux.depots) == 1
    from voilaclip import db
    from voilaclip.models import Short
    with db.session() as s:
        video = storage.local(s.get(Short, sh).video_path)
    assert not video.with_name("leger.mp4").exists()                  # effacée après le dépôt
    # Trop dégradée : le short ne part pas sur Discord, et la raison est dite.

    def trop(video, plafond, duree):
        raise allegement.TropLourd("trop long")
    monkeypatch.setattr(allegement, "version_legere", trop)
    pub_id = _demander(acc, _short_valide(acc), "discord")
    exc = _publier(pub_id)
    assert exc is not None and type(exc).__name__ == "Permanent"
    pub, short = _publication(pub_id)
    assert pub.status == "failed" and "25 Mo" in pub.error and "Discord" in pub.error and short.status == "approved"
    assert len(faux.faits("POST", "/posts")) == 1
    assert pipeline.COVER_FORMAT.get("discord") is None                # aucune couverture déposée pour Discord


def test_le_debit_de_la_version_allegee_tient_sous_la_taille_visee(env):
    from voilaclip.media import allegement

    debit = allegement.debit_video(75, 24_000_000)
    assert 2000 < debit < 2400                       # un short de 75 s : environ 2,2 Mbit/s de vidéo, son compris
    assert (debit + allegement.AUDIO_KBPS) * 1000 * 75 / 8 <= 24_000_000
    with pytest.raises(allegement.TropLourd):
        allegement.alleger(None, None, octets_max=24_000_000, duree=400)    # trop long : refusé avant ffmpeg


def test_la_version_allegee_garde_l_image_et_tient_sous_la_taille(env, tmp_path):
    from petite_video import petite_video

    from voilaclip.media import allegement, ffmpeg

    source = tmp_path / "s.mp4"
    source.write_bytes(petite_video())
    sortie = allegement.alleger(source, tmp_path / "s-leger.mp4", octets_max=2_000_000, duree=2.0)
    info, avant = ffmpeg.probe(sortie), ffmpeg.probe(source)
    assert sortie.stat().st_size <= 2_000_000 and (info.width, info.height) == (avant.width, avant.height)
    assert info.has_audio


# ---------------------------------------------------------------- quotas, relevés

def test_un_nouveau_reseau_compte_dans_le_quota_de_la_formule(faux):
    from voilaclip import billing, db, services

    assert set(billing.PUBLISHING) >= {"threads", "bluesky", "pinterest", "linkedin", "discord", "telegram",
                                       "snapchat", "reddit"}
    acc = _compte("quota", formule="createur")          # deux réseaux de publication
    with db.session() as s:
        services.upsert_connection(s, acc, "tiktok", "tt-q", "TT", {}, meta={"via": "zernio"})
        services.upsert_connection(s, acc, "discord", "dc-q1", "D1", {}, meta={"via": "zernio"})
        services.upsert_connection(s, acc, "discord", "dc-q2", "D2", {}, meta={"via": "zernio"})   # même réseau
        with pytest.raises(services.Refused):
            services.upsert_connection(s, acc, "threads", "th-q", "TH", {}, meta={"via": "zernio"})


def test_les_releves_ne_lisent_les_chiffres_que_la_ou_le_service_en_rend(faux):
    from voilaclip import db, pipeline
    from voilaclip.models import Publication, now

    acc = _compte("releves")
    sh = _short_valide(acc)
    ids = {}
    for reseau in ("threads", "discord", "telegram"):
        faux.relier(acc, reseau, f"{reseau}-r")
        conn = _connexion(acc, reseau, f"{reseau}-r")
        with db.session() as s:
            pub = Publication(account_id=acc, short_id=sh, connection_id=conn, provider=reseau, status="published",
                              published_at=now(), external_id=f"post-{reseau}", stats={"via": "zernio", "etat": "en_ligne"})
            s.add(pub)
            s.flush()
            ids[reseau] = pub.id
    faux.abonnes.update({"threads-r": 10, "discord-r": 20, "telegram-r": 30})
    pipeline.refresh_stats({})
    assert [a["params"]["postId"] for a in faux.faits("GET", "/analytics")] == ["post-threads"]
    pipeline.snapshots({})
    demandes = [a["params"]["accountIds"] for a in faux.faits("GET", "/accounts/follower-stats")]
    assert demandes == ["threads-r"]


# ---------------------------------------------------------------- textes adaptés à chaque réseau

@pytest.mark.parametrize("lang", ["fr", "es"])
def test_les_posts_des_nouveaux_reseaux_suivent_leurs_regles(env, lang):
    from voilaclip import copywriter
    from voilaclip.models_posts import NOUVEAUX

    brief = copywriter.Brief(
        game_key="fortnite", labels=["victory"], streamer="Suko", lang=lang, hooks=["JE TENTE QUAND MÊME"],
        transcript="il me reste 1 PV et je tente quand même", channel="twitch.tv/suko", next_live="jeudi 21 h",
        links={n: f"Ma boutique : http://testserver/l/abc?s={n}" for n in NOUVEAUX}, seed="s1")
    posts = copywriter.write_posts(brief, list(NOUVEAUX), gateway=False)
    assert set(posts) == set(NOUVEAUX)
    for reseau, champs in posts.items():
        regles = copywriter.RULES[reseau]
        texte = copywriter.compose_text(reseau, champs, lang=lang)
        assert copywriter.check_fields(reseau, champs, lang=lang) == [], (reseau, champs)
        assert len(texte) <= regles.text_max and regles.hashtags[0] <= len(champs["hashtags"]) <= regles.hashtags[1]
        assert ("http://testserver/l/abc" in texte) is regles.link_in_text, (reseau, texte)
    assert "twitch.tv/suko" in posts["discord"]["cta"] and "twitch.tv/suko" in posts["telegram"]["cta"]
    assert posts["reddit"]["cta"] == "" and posts["reddit"]["hashtags"] == [] and posts["reddit"]["first_comment"] == ""
    assert posts["bluesky"]["first_comment"] == "" and posts["snapchat"]["first_comment"] == ""
    if lang == "es":
        assert "directo" in posts["discord"]["cta"].lower() or "canal" in posts["discord"]["cta"].lower()
    # Les cinq réseaux d'avant ne changent pas : mêmes posts, avec ou sans les nouveaux à côté.
    avant = copywriter.write_posts(brief, list(copywriter.POST_NETWORKS), gateway=False)
    for reseau in copywriter.POST_NETWORKS:
        assert copywriter.write_posts(brief, [reseau, *NOUVEAUX], gateway=False)[reseau] == avant[reseau]


def test_les_onglets_du_short_suivent_les_reseaux_relies(faux):
    from voilaclip import db, pipeline
    from voilaclip.models import Short
    from voilaclip.web import posts as ecrans

    acc = _compte("onglets")
    for reseau in ("threads", "pinterest", "telegram"):
        _connexion(acc, reseau, f"{reseau}-o")
    sh = _short_valide(acc)
    with db.session() as s:
        assert pipeline.post_networks(s, acc) == ["threads", "pinterest", "telegram"]
        assert ecrans.reseaux_du_short(s, s.get(Short, sh)) == ["threads", "pinterest", "telegram"]


def test_chaque_raison_de_ne_pas_publier_est_traduite_a_l_affichage(env):
    """Un motif gardé en base (`Publication.error`, en français) est relu par le filtre `erreur`, variables comprises,
    dans les six langues : réseau fermé, choix à faire, short trop long, trop court, trop lourd."""
    from voilaclip import i18n, reseaux_sociaux
    from voilaclip.web import deps

    motifs = [(cle, {}) for cle in reseaux_sociaux.CLES_CHOIX.values()] + [
        ("app.espace.refus.reseau_ferme", {"reseau": "Snapchat"}),
        ("app.espace.refus.reseau_trop_long", {"reseau": "Snapchat", "duree": 70, "max": 60}),
        ("app.espace.refus.reseau_trop_court", {"reseau": "Pinterest", "duree": 3, "min": 4}),
        ("app.espace.refus.reseau_trop_lourd", {"reseau": "Discord", "mo": 25})]
    for cle, params in motifs:
        francais = reseaux_sociaux.texte((cle, params))
        assert deps.erreur(francais, "fr") == francais and FOURNISSEUR not in francais.lower()
        for lang in ("en", "es", "de", "it", "pt"):
            traduit = deps.erreur(francais, lang)
            assert traduit == i18n.t(cle, lang, **params) and traduit != francais, (cle, lang)


# ---------------------------------------------------------------- relecture du 21/11/2026 : freins et corrections

def test_le_formulaire_bluesky_est_freine_et_la_liaison_tombe_apres_trois_refus(client, faux):
    """La clé de l'agrégateur est partagée : notre formulaire ne doit jamais servir à essayer des identifiants en masse."""
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.bluesky_heberge = False
    faux.bluesky_refuse = True
    faux._profil_courant = faux.profil_de(acc)

    def essai(i: int):
        return client.post("/app/connexions/bluesky", follow_redirects=False,
                           data={"identifiant": f"u{i}.bsky.social", "mot_de_passe": f"mdp-{i}-abcd"})

    def envois() -> int:
        return len(faux.faits("POST", "/connect/bluesky/credentials"))

    assert client.get("/auth/reseau/bluesky", follow_redirects=False).headers["location"] == "/app/connexions/bluesky"
    assert [essai(i).headers["location"] for i in range(3)] == ["/app/connexions/bluesky", "/app/connexions/bluesky",
                                                                "/app/connexions#bluesky"]
    assert "Trop d&#39;essais refusés" in client.get("/app/connexions").text
    # La liaison commencée est retirée : le quatrième envoi ne part plus.
    essai(3)
    assert envois() == 3
    # Recommencer la liaison ne rend que deux envois de plus : au-delà, attente puis plafond, et plus rien ne part.
    for tour in range(3):
        client.get("/auth/reseau/bluesky", follow_redirects=False)
        for i in range(3):
            essai(10 * (tour + 1) + i)
    assert envois() == 5 and _conn(acc, "bluesky") == []


def test_les_codes_et_les_verifications_telegram_sont_plafonnes(client, faux, monkeypatch):
    from voilaclip.web import reseaux

    monkeypatch.setattr(reseaux, "VERIFIER_TOUTES_LES", 3600)    # le test ne dépend pas de la vitesse du serveur
    login(client, "Streamer A")
    for _ in range(40):
        client.get("/app/connexions/telegram?nouveau=1", follow_redirects=False)
    assert len(faux.faits("GET", "/connect/telegram")) == reseaux.CODES_PAR_HEURE
    page = client.get("/app/connexions/telegram?nouveau=1")      # plafond atteint : le code valable reste affiché
    assert page.status_code == 200 and "VC-7Q2K" in page.text
    assert len(faux.faits("GET", "/connect/telegram")) == reseaux.CODES_PAR_HEURE
    for _ in range(10):
        assert client.post("/app/connexions/telegram/etat").json() == {"etat": "attente", "suite": ""}
    client.post("/app/connexions/telegram/verifier", follow_redirects=False)
    assert len(faux.faits("PATCH", "/connect/telegram")) == 1                 # une seule vérification est partie


def test_les_listes_de_choix_sont_plafonnees(client, faux):
    from voilaclip.web import reseaux

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "discord", "dc-p")
    _retour(client, faux, "discord")
    (conn,) = _conn(acc, "discord")
    for _ in range(reseaux.CHOIX_PLAFOND):
        assert client.get(f"/app/connexions/{conn.id}/choix").status_code == 200
    avant = len(faux.appels)
    r = client.get(f"/app/connexions/{conn.id}/choix", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/connexions#discord"
    r = client.post(f"/app/connexions/{conn.id}/choix", data={"choix": "c-general"}, follow_redirects=False)
    assert r.status_code == 303 and len(faux.appels) == avant                 # aucun appel à l'agrégateur
    assert _conn(acc, "discord")[0].meta["reseau"]["channel_id"] == "c-annonces"


def test_les_etiquettes_d_un_sous_forum_hors_de_la_liste_ne_sont_jamais_lues(client, faux, monkeypatch):
    _ouvrir_tout(monkeypatch)
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "reddit", "rd-h")
    _retour(client, faux, "reddit")
    (conn,) = _conn(acc, "reddit")
    r = client.post(f"/app/connexions/{conn.id}/choix", follow_redirects=False,
                    data={"choix": "SousForumHorsListe", "confirme": "oui", "etiquette": "fl-x"})
    assert r.status_code == 303 and r.headers["location"] == f"/app/connexions/{conn.id}/choix"
    assert not [a for a in faux.appels if a["path"].endswith("/reddit-flairs")]
    assert "subreddit" not in _conn(acc, "reddit")[0].meta.get("reseau", {})


def test_le_nom_du_message_discord_n_est_jamais_le_nom_d_inscription_ni_l_adresse(faux):
    from voilaclip import config, db, services

    acc = _compte("jeanne.martin")            # nom d'inscription = début de l'adresse e-mail
    faux.relier(acc, "discord", "dc-n")
    _poser_choix(_connexion(acc, "discord", "dc-n"), {"channel_id": "c-1", "channel_type": "15", "nom": "#clips"})
    assert _publier(_demander(acc, _short_valide(acc), "discord")) is None
    donnees = _cible(faux)["platformSpecificData"]
    assert donnees["webhookUsername"] == config.settings.brand_name                 # ni nom réglé ni Twitch : la marque
    assert "jeanne" not in str(donnees).lower()
    with db.session() as s:
        services.upsert_connection(s, acc, "twitch", "tw-n", "SukoTV", {}, meta={})
    assert _publier(_demander(acc, _short_valide(acc), "discord")) is None
    assert _cible(faux)["platformSpecificData"]["webhookUsername"] == "SukoTV"     # le nom public de la chaîne


def test_un_seul_salon_discord_recoit_les_shorts_et_la_page_le_dit(client, faux):
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    for ident, salon in (("dc-1", "c-1"), ("dc-2", "c-2")):
        faux.relier(acc, "discord", ident)
        _poser_choix(_connexion(acc, "discord", ident), {"channel_id": salon, "channel_type": "0", "nom": f"#{salon}"})
    page = client.get("/app/connexions").text
    assert page.count("Ce compte ne reçoit pas tes shorts : sur Discord") == 1          # sous le second salon
    assert page.index("#c-1") < page.index("#c-2") < page.index("Ce compte ne reçoit pas tes shorts")
    assert 'href="/auth/reseau/discord"' not in page and "Chaque salon relié" not in page
    assert _publier(_demander(acc, _short_valide(acc), "discord")) is None
    cible = _cible(faux)
    assert cible["accountId"] == "dc-1" and cible["platformSpecificData"]["channelId"] == "c-1"


def test_l_onglet_dit_que_le_lien_part_dans_le_message_sur_discord_et_telegram(client, faux):
    from voilaclip import db

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    _lien_suivi(acc)
    for reseau in ("discord", "telegram", "linkedin"):
        faux.relier(acc, reseau, f"{reseau}-t")
        _connexion(acc, reseau, f"{reseau}-t")
    sh = _short_valide(acc)
    with db.session() as s:
        for reseau in ("discord", "telegram", "linkedin"):
            post_valide(s, sh, reseau)
    for reseau, nom in (("discord", "Discord"), ("telegram", "Telegram")):
        page = client.get(f"/app/shorts/{sh}?reseau={reseau}").text
        assert f"Sur {nom}, ce lien part dans le message" in page, reseau
        assert f"{nom} : à poster toi-même" not in page, reseau
    page = client.get(f"/app/shorts/{sh}?reseau=linkedin").text                 # premier commentaire envoyé
    assert "Publié juste après le short, avec ton lien suivi." in page


def test_discord_ne_propose_que_les_shorts_qu_une_version_allegee_peut_porter(env):
    from voilaclip import reseaux_sociaux
    from voilaclip.integrations import zernio
    from voilaclip.media import allegement

    plafond = zernio.TAILLE_MAX["discord"]
    proposes = [d / 2 for d in range(30, 400) if reseaux_sociaux.motif("discord", None, d / 2) is None]
    assert proposes and all(allegement.debit_video(d, plafond) >= allegement.DEBIT_MIN for d in proposes)
    # La borne n'est pas trop prudente : au plus deux secondes sous la durée la plus longue que l'allègement accepte.
    plus_long = max(d / 10 for d in range(150, 4000) if allegement.debit_video(d / 10, plafond) >= allegement.DEBIT_MIN)
    assert 0 <= plus_long - max(proposes) <= 2
    # Au-delà, la raison parle de la taille du fichier, pas d'une durée que Discord n'impose pas.
    cle, params = reseaux_sociaux.motif("discord", None, 170)
    assert (cle, params) == ("app.espace.refus.reseau_trop_lourd", {"reseau": "Discord", "mo": 25})
    assert "25 Mo" in reseaux_sociaux.texte((cle, params)) and "170" not in reseaux_sociaux.texte((cle, params))
