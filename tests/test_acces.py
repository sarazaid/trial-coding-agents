"""Les accès expliqués (« Comptes reliés », direct depuis OBS, jeton de marqueur) : ce que l'écran affirme est
LIÉ au code. Une portée ajoutée ou retirée dans `twitch.SCOPES`, `google.YOUTUBE_SCOPES` ou `zernio.SCOPES`
fait échouer ces tests tant que la table `voilaclip/acces.py` et les textes ne suivent pas ; une autorisation
que l'écran dit « jamais demandée » fait échouer le test si elle apparaît dans le code.
"""
import html
import inspect
import re
from pathlib import Path

import pytest
from conftest import RECEPTEUR, login
from interdits import trouves

RACINE = Path(__file__).resolve().parent.parent


def _tables():
    from voilaclip import acces
    from voilaclip.integrations import google, twitch, zernio

    return (("twitch.SCOPES", twitch.SCOPES, acces.PORTEES_TWITCH),
            ("google.YOUTUBE_SCOPES", google.YOUTUBE_SCOPES, acces.PORTEES_YOUTUBE),
            ("zernio.SCOPES", zernio.SCOPES, acces.PORTEES_RESEAUX))


def _page(client, chemin: str) -> str:
    reponse = client.get(chemin)
    assert reponse.status_code == 200, chemin
    return html.unescape(reponse.text)


# ---------------------------------------------------------------- portées ↔ textes

def test_chaque_portee_demandee_a_son_explication_et_aucune_explication_ne_survit_a_sa_portee(env):
    for nom, demandees, table in _tables():
        sans_texte = sorted(set(demandees) - set(table))
        assert not sans_texte, (f"{nom} demande {sans_texte} : ajoute la ligne dans voilaclip/acces.py et son texte "
                                f"(fr et en) dans locales/*.accompagnement.json AVANT de demander la portée")
        de_trop = sorted(set(table) - set(demandees))
        assert not de_trop, (f"{nom} ne demande plus {de_trop} : retire la ligne de voilaclip/acces.py, l'écran "
                             f"n'a pas à expliquer une autorisation qu'on ne demande pas")


def test_les_autorisations_que_l_ecran_dit_jamais_demandees_ne_le_sont_pas(env):
    """« Ce que VoilaClip ne peut pas faire » tient à l'absence de ces portées : si l'une arrive, l'écran ment."""
    from voilaclip.integrations import google, twitch, zernio

    # Twitch : clé de stream, réglages du stream, écriture dans le chat, publicités, raids, modération.
    interdits_twitch = ("channel:read:stream_key", "channel:manage:broadcast", "user:write:chat", "chat:edit",
                        "user:edit", "channel:edit:commercial", "channel:manage:raids", "channel:manage:videos",
                        "channel:manage:schedule", "clips:edit")
    assert not set(twitch.SCOPES) & set(interdits_twitch)
    assert not [p for p in twitch.SCOPES if ":manage:" in p or p.startswith(("moderator:manage", "channel:moderate"))]
    # YouTube : la gestion complète de la chaîne (suppression, modification, commentaires, directs).
    for portee in google.YOUTUBE_SCOPES:
        assert not portee.endswith(("/auth/youtube", "/auth/youtube.force-ssl", "/auth/youtubepartner")), portee
    # La CONNEXION Google ne lit que l'identité.
    assert set(google.LOGIN_SCOPES) == {"openid", "email", "profile"}
    # Service de publication : ni messages privés, ni publicité.
    assert not set(zernio.SCOPES) & {"messaging", "ads"}


def test_tous_les_textes_des_fiches_existent_en_francais_et_en_anglais(env):
    from voilaclip import acces, i18n

    params = {**acces.parametres(), "portee": "x", "reseau": "TikTok", "nom": "x", "date": "x", "marque": "x"}
    for cle in acces.toutes_les_cles():
        for lang in ("fr", "en"):
            valeur, trouve = i18n._lookup(cle, lang)
            assert isinstance(valeur, str) and trouve == lang, f"{cle} manque en {lang}"
            assert "{" not in i18n.t(cle, lang, **params), f"{cle} ({lang}) : paramètre non rempli"
    # Les durées dites à l'écran sont celles du serveur, pas des constantes recopiées.
    assert "30 jours" in i18n.t("app.acces.twitch.peut.chat", "fr", **acces.parametres())


def test_une_portee_sans_explication_s_affiche_quand_meme(env):
    from voilaclip import acces

    lignes = acces.lignes_des_portees(("user:read:chat", "channel:manage:broadcast"), acces.PORTEES_TWITCH)
    assert [(ligne["cle"], ligne["portees"]) for ligne in lignes] == [
        ("app.acces.twitch.peut.chat", ["user:read:chat"]),
        (acces.PORTEE_INCONNUE, ["channel:manage:broadcast"])]
    # Deux portées qui vont ensemble partagent une ligne, dans l'ordre du code.
    bot = [ligne for ligne in acces.portees("twitch") if ligne["cle"] == "app.acces.twitch.peut.bot"]
    assert len(bot) == 1 and bot[0]["portees"] == ["user:bot", "channel:bot"]


# ---------------------------------------------------------------- l'écran « Comptes reliés »

def test_comptes_relies_explique_chaque_portee_en_francais_et_en_anglais(client, monkeypatch):
    from voilaclip import acces, i18n
    from voilaclip.integrations import twitch

    login(client, "Accès")
    for lang, repere in (("fr", "Ce que VoilaClip ne peut pas faire"), ("en", "What VoilaClip cannot do")):
        assert client.post("/langue", data={"langue": lang}, follow_redirects=False).status_code == 303
        page = _page(client, "/app/connexions")
        assert repere in page
        for nom_acces in ("twitch", "youtube", "reseaux"):
            fiche = acces.fiche(nom_acces)
            assert fiche["portees"], nom_acces
            for ligne in fiche["portees"]:
                assert i18n.t(ligne["cle"], lang, **acces.parametres()) in page, (lang, ligne)
                for portee in ligne["portees"]:
                    assert portee in page, (lang, portee)       # le nom de la portée, en petit, à côté
            for partie in ("etapes", "peut", "ne_peut", "retirer"):
                for cle in fiche[partie]:
                    assert i18n.t(cle, lang, **acces.parametres()) in page, (lang, cle)
        for reseau, nom in acces.RESEAUX:                        # particularité et chemin de retrait de chaque réseau
            assert nom in page
            assert i18n.t(acces.NOTES_RESEAUX[reseau], lang) in page
            assert i18n.t(acces.CHEMINS_RESEAUX[reseau], lang) in page
        assert i18n.t("app.acces.youtube.connexion", lang) in page   # la connexion Google ne garde rien
        assert trouves(page, lang) == [], lang                   # ni prestataire ni fournisseur nommé
    client.post("/langue", data={"langue": "fr"})

    # Une portée ajoutée au code sans son texte : l'écran la montre telle quelle, avec un avertissement.
    monkeypatch.setattr(twitch, "SCOPES", (*twitch.SCOPES, "channel:manage:broadcast"))
    page = _page(client, "/app/connexions")
    assert "channel:manage:broadcast" in page
    assert i18n.t(acces.PORTEE_INCONNUE, "fr", portee="channel:manage:broadcast") in page


def test_comptes_relies_montre_l_etat_et_le_bouton_de_chaque_acces(client, monkeypatch):
    import dataclasses

    from voilaclip import acces, config, db, services
    from voilaclip.integrations import zernio
    from voilaclip.models import Connection, User

    login(client, "Relié")
    page = _page(client, "/app/connexions")
    ouverts = [r for r, _ in acces.RESEAUX if zernio.ouvert(r)]
    fermes = [r for r, _ in acces.RESEAUX if not zernio.ouvert(r)]
    assert fermes == ["snapchat", "reddit"]                             # RESEAUX_FERMES par défaut
    # Twitch, YouTube et chaque réseau ouvert : rien n'est réglé ; un réseau fermé dit « Bientôt ».
    assert page.count("Liaison bientôt disponible.") == 2 + len(ouverts)
    assert page.count("Ce réseau n'est pas encore ouvert à la publication depuis VoilaClip.") == len(fermes)
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, twitch_client_id="c", twitch_client_secret="s", zernio_api_key="k"))
    page = _page(client, "/app/connexions")
    assert 'href="/auth/twitch"' in page and "Relier ma chaîne Twitch" in page
    for reseau in ("tiktok", "instagram", "x", "facebook", "youtube", *ouverts):
        assert f'href="/auth/reseau/{reseau}"' in page
    for reseau in fermes:                                               # aucun bouton vers un réseau fermé
        assert f'href="/auth/reseau/{reseau}"' not in page
    with db.session() as s:
        compte = s.query(User).filter(User.name == "Relié").one().account_id
        services.upsert_connection(s, compte, "twitch", "42", "ChaîneTest", {"access_token": "a"})
        conn = s.query(Connection).filter(Connection.provider == "twitch").one().id
    page = _page(client, "/app/connexions")
    assert "Relié : ChaîneTest" in page and f'action="/app/connexions/{conn}/supprimer"' in page
    assert client.post(f"/app/connexions/{conn}/supprimer", follow_redirects=False).status_code == 303
    with db.session() as s:   # délier efface la ligne, donc ses jetons : c'est ce que dit « retirer »
        assert s.get(Connection, conn) is None


# ---------------------------------------------------------------- le direct depuis OBS

def test_reglages_explique_le_direct_et_le_jeton(client):
    from voilaclip import acces, i18n

    login(client, "Direct")
    for lang in ("fr", "en"):
        client.post("/langue", data={"langue": lang})
        page = _page(client, "/app/reglages")
        for nom_acces in ("direct", "jeton"):
            fiche = acces.fiche(nom_acces)
            assert i18n.t(f"app.acces.{nom_acces}.sert", lang) in page
            for partie in ("etapes", "peut", "ne_peut", "retirer"):
                for cle in fiche[partie]:
                    assert i18n.t(cle, lang, **acces.parametres()) in page, (lang, cle)
        assert i18n.t("app.acces.direct.fuite", lang) in page
        assert trouves(page, lang) == [], lang
    client.post("/langue", data={"langue": "fr"})
    page = _page(client, "/app/reglages")
    assert 'id="direct"' in page and 'id="jetons"' in page       # les deux blocs restent visibles
    assert "ne te la demande jamais" in page                      # la clé de stream Twitch
        # Les durées annoncées sont celles du déploiement : 24 h sur le serveur de réception (filet de MediaMTX ; les
    # segments en partent dès qu'ils sont rangés), N jours pour la vidéo.
    assert "recordDeleteAfter: 24h" in (RACINE / "infra" / "direct" / "mediamtx.yml").read_text(encoding="utf-8")
    assert "recordDeleteAfter: 24h" in (RACINE / "deploy" / "mediamtx.yml").read_text(encoding="utf-8")
    assert "24 heures après la fin du live" in page
    assert f"au bout de {acces.parametres()['jours_video']} jours" in page


def test_couper_la_cle_du_direct_sans_en_creer_une_autre(client):
    from voilaclip import db, live
    from voilaclip.models import Account, User

    def autorise(chemin, cle, action="publish"):
        return client.post("/api/live/auth", json={"path": chemin, "password": cle, "action": action},
                           headers=RECEPTEUR).status_code

    COUPER = 'action="/app/reglages/direct/couper"'
    login(client, "Clé")
    page = _page(client, "/app/reglages")
    assert "Aucune clé pour l'instant" in page and COUPER not in page                 # rien à couper : pas de bouton
    page = html.unescape(client.post("/app/reglages/direct").text)          # redirection suivie : clé montrée une fois
    chemin, cle = re.search(r'<p class="token">([a-z0-9]+)\?user=obs&pass=([\w-]+)</p>', page).groups()
    assert autorise(chemin, cle) == 200
    assert autorise(chemin, cle, "read") == 401                              # personne ne lit le flux de l'extérieur
    assert COUPER in _page(client, "/app/reglages")

    r = client.post("/app/reglages/direct/couper", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/reglages#direct"
    assert autorise(chemin, cle) == 401                                      # la clé coupée n'ouvre plus rien
    page = _page(client, "/app/reglages")
    assert "Clé coupée" in page and "Clé coupée le" in page and "Créer ma clé de diffusion" in page
    assert COUPER not in page
    with db.session() as s:
        compte = s.get(Account, s.query(User).filter(User.name == "Clé").one().account_id)
        direct = compte.settings["live"]
        assert "key_hash" not in direct and direct["path"] == chemin and direct["coupee_le"]
        assert live.cut_stream_key(s, compte) is False                       # rien à couper : aucun effet

    # Une nouvelle clé remarche, sur le même chemin ; l'ancienne reste morte.
    page = html.unescape(client.post("/app/reglages/direct").text)
    chemin2, cle2 = re.search(r'<p class="token">([a-z0-9]+)\?user=obs&pass=([\w-]+)</p>', page).groups()
    assert chemin2 == chemin and cle2 != cle
    assert autorise(chemin, cle2) == 200 and autorise(chemin, cle) == 401
    with db.session() as s:
        compte = s.get(Account, s.query(User).filter(User.name == "Clé").one().account_id)
        assert "coupee_le" not in compte.settings["live"]

    # Sans session : la coupure n'est pas ouverte à tous.
    client.cookies.clear()
    r = client.post("/app/reglages/direct/couper", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/connexion")
    assert autorise(chemin, cle2) == 200


# ---------------------------------------------------------------- ce que le code permet vraiment

def test_le_jeton_de_marqueur_n_ouvre_que_les_marqueurs(client):
    login(client, "Jeton")
    page = client.post("/app/reglages/jeton", data={"label": "OBS"}).text
    jeton = page.split("Bearer ")[1].split('"')[0].split(" ")[0]
    client.cookies.clear()
    porte = {"Authorization": f"Bearer {jeton}", "Origin": ""}
    assert client.post("/api/markers", headers=porte).status_code == 200
    # Le même jeton ne lit rien et n'agit sur rien d'autre : les autres portes demandent une session.
    assert client.get("/api/sources", headers=porte).status_code == 401
    assert client.get("/api/etat", headers=porte).status_code == 401
    for chemin in ("/app", "/app/reglages", "/app/connexions"):
        r = client.get(chemin, headers=porte, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/connexion"), chemin
    # Une seule route du code lit un jeton personnel.
    sources = "".join(p.read_text(encoding="utf-8") for p in (RACINE / "voilaclip").rglob("*.py"))
    assert sources.count("account_for_token(") == 2                          # sa définition, et /api/markers


def test_le_code_twitch_ne_fait_que_lire(env):
    """Aucun appel d'écriture vers Twitch, hors jetons OAuth et abonnement aux événements (lecture du chat)."""
    from voilaclip.integrations import twitch

    source = inspect.getsource(twitch)
    ecritures = re.findall(r'httpx\.(post|put|patch|delete)\(\s*f?"([^"]+)"', source)
    assert sorted(set(ecritures)) == [("post", "{AUTH}/token"), ("post", "{HELIX}/eventsub/subscriptions")]
    # `helix()` sait changer de méthode : personne ne s'en sert pour écrire.
    code = "".join(p.read_text(encoding="utf-8") for p in (RACINE / "voilaclip").rglob("*.py"))
    assert not re.search(r"helix\([^)]*method\s*=\s*[\"'](?!GET)", code)
    assert {t for t, _ in twitch.EVENTSUB_TYPES} == {"channel.chat.message", "stream.online", "stream.offline"}


def test_le_service_de_publication_n_a_aucune_commande_de_suppression_ni_de_messages(env):
    """« Supprimer un post », « messages privés », « publicité » : aucune route de la liste fermée n'y mène."""
    from voilaclip.integrations import zernio

    routes = [(methode, motif.pattern) for methode, motif, _ in zernio._ROUTES]
    assert [chemin for methode, chemin in routes if methode == "DELETE"] == [rf"/accounts/{zernio._ID}"]
    # « ads » en mot entier : « threads » est un réseau, pas de la publicité.
    assert not [chemin for _, chemin in routes
                if re.search(r"messag|inbox|comment|(?<![a-z])ads(?![a-z])|conversation", chemin)]
    # Seule exception aux PUT et PATCH : où en est un code de liaison Telegram (une lecture, malgré son verbe).
    assert [chemin for methode, chemin in routes if methode in ("PUT", "PATCH")] == [r"/connect/telegram"]
    with pytest.raises(zernio.ZernioError):
        zernio._allowed("DELETE", "/posts/abc", None)


def test_youtube_n_a_aucun_appel_de_suppression(env):
    from voilaclip.integrations import google

    source = inspect.getsource(google)
    assert "httpx.delete" not in source and "method=\"DELETE\"" not in source
    # L'envoi de la vidéo et de sa miniature : les deux seules écritures vers YouTube que les portées permettent.
    assert "{YT_UPLOAD}/videos" in source and "{YT_UPLOAD}/thumbnails/set" in source
    # « youtube.upload » couvre aussi le filigrane et l'image de bannière (l'écran le dit) : le code n'y touche pas,
    # pas plus qu'aux playlists, aux commentaires ou aux directs.
    for chemin in ("watermarks", "channelBanners", "playlists", "commentThreads", "comments", "liveBroadcasts"):
        assert f"/{chemin}" not in source, chemin


def test_un_short_programme_sur_youtube_part_tout_de_suite_en_prive(env):
    """« Retirer l'accès » le dit : un short programmé est DÉJÀ chez YouTube (privé, avec sa date), délier ne
    l'annule pas. Si l'envoi venait à attendre l'heure dite, ce texte serait à réécrire."""
    from datetime import UTC, datetime, timedelta

    from voilaclip import i18n, pipeline
    from voilaclip.integrations import google

    quand = datetime.now(UTC) + timedelta(days=2)
    statut = google.build_metadata("Titre", "Texte", [], "public", quand, assembled=True)["status"]
    assert statut["privacyStatus"] == "private" and statut["publishAt"].startswith(quand.strftime("%Y-%m-%dT%H:%M"))
    # La tâche d'envoi est lancée sans attendre (`run_after` vide) : YouTube programme lui-même.
    source = inspect.getsource(pipeline.schedule_publication)
    assert re.search(r"run_after = None\s+jobs\.enqueue\(s, \"publish\"", source)
    assert "déjà chez YouTube" in i18n.t("app.acces.youtube.retirer.ici", "fr")
    assert "already on YouTube" in i18n.t("app.acces.youtube.retirer.ici", "en")


def test_twitch_delie_le_chat_recu_n_est_plus_enregistre(client):
    """Délier n'annule pas l'autorisation chez Twitch (l'écran le dit) : les messages du chat arrivent encore,
    et ne sont plus enregistrés. Tant que la chaîne est reliée, le pseudo est remplacé par un code."""
    from voilaclip import db, services
    from voilaclip.models import ChatMessage, Connection, User, now
    from voilaclip.web import api

    login(client, "Chat")
    message = {"broadcaster_user_id": "77", "chatter_user_id": "5", "chatter_user_login": "spectateur_bavard",
               "message_id": "m1", "message": {"text": "gg"}}
    with db.session() as s:
        compte = s.query(User).filter(User.name == "Chat").one().account_id
        services.upsert_connection(s, compte, "twitch", "77", "Chaîne", {"access_token": "a"})
    with db.session() as s:
        api.handle_event(s, "channel.chat.message", message, now())
    with db.session() as s:
        ligne = s.query(ChatMessage).one()
        assert ligne.text == "gg" and ligne.author_hash and "spectateur" not in ligne.author_hash
        conn = s.query(Connection).filter(Connection.provider == "twitch").one().id
    assert client.post(f"/app/connexions/{conn}/supprimer", follow_redirects=False).status_code == 303
    with db.session() as s:
        api.handle_event(s, "channel.chat.message", {**message, "message_id": "m2"}, now())
    with db.session() as s:
        assert s.query(ChatMessage).count() == 1
