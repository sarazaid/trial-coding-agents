"""Sécurité, lot « plateforme » (audit du 16/11/2026, angle « intégrations ») : chaque constat corrigé a ici le test
qui le prouve (écrit avant la correction, il échouait sur le code d'alors)."""
import dataclasses
import html
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- 1. adresse du client (X-Forwarded-For)

def test_seuls_les_mandataires_sont_crus_par_defaut(monkeypatch):
    from voilaclip import config
    from voilaclip.web import adresse
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    assert config.load_settings().forwarded_allow_ips == "10.0.0.0/8,172.16.0.0/12,127.0.0.1"
    monkeypatch.setattr(config, "settings", config.load_settings())
    assert adresse.mandataires() == ["10.0.0.0/8", "172.16.0.0/12", "127.0.0.1"]
    # « * » ferait croire l'adresse que n'importe quel client écrit lui-même : refusé, comme une valeur illisible.
    for valeur in ("*", "10.0.0.0/8,*", "pas-une-adresse"):
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", valeur)
        with pytest.raises(RuntimeError, match="FORWARDED_ALLOW_IPS"):
            config.load_settings()
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", " 10.0.1.0/24 , 192.168.5.7 ")
    monkeypatch.setattr(config, "settings", config.load_settings())
    assert adresse.mandataires() == ["10.0.1.0/24", "192.168.5.7"]


def _vu_par_l_application(trusted, client_ip: str, xff: str) -> str:
    """Adresse du client vue par l'application derrière le vrai intergiciel d'uvicorn, réglé comme le site."""
    import asyncio

    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    vu = {}

    async def app(scope, receive, send):
        vu["client"] = scope["client"][0]

    scope = {"type": "http", "scheme": "http", "client": (client_ip, 50000), "path": "/",
             "headers": [(b"x-forwarded-for", xff.encode())]}
    asyncio.run(ProxyHeadersMiddleware(app, trusted_hosts=trusted)(scope, None, None))
    return vu["client"]


def test_le_site_ne_croit_x_forwarded_for_que_venu_du_mandataire(monkeypatch):
    from voilaclip import serve
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    reglage = serve.reglage_du_site()
    assert reglage.proxy_headers is True and "*" not in reglage.forwarded_allow_ips
    trusted = reglage.forwarded_allow_ips
    # Le mandataire (réseau Docker) ajoute la vraie adresse en fin de liste : c'est elle, pas celle écrite devant.
    assert _vu_par_l_application(trusted, "10.0.1.5", "1.2.3.4, 203.0.113.9") == "203.0.113.9"
    assert _vu_par_l_application(trusted, "172.18.0.3", "6.6.6.6, 198.51.100.7") == "198.51.100.7"
    # Un client qui joint le site sans mandataire ne choisit pas son adresse.
    assert _vu_par_l_application(trusted, "203.0.113.50", "1.2.3.4") == "203.0.113.50"


def test_une_seule_fonction_pour_l_adresse_du_client():
    """Plus aucune lecture de X-Forwarded-For dans l'application, ni de `request.client` / `scope["client"]`
    ailleurs que dans voilaclip/web/adresse.py."""
    trouves = []
    for chemin in (ROOT / "voilaclip").rglob("*.py"):
        if chemin.name == "adresse.py":
            continue
        texte = chemin.read_text(encoding="utf-8")
        for motif in (r"x-forwarded-for", r"request\.client\b", r"scope(\.get\(|\[)[\"']client[\"']"):
            for ligne in texte.splitlines():
                if re.search(motif, ligne, re.IGNORECASE) and not ligne.lstrip().startswith("#") and '"""' not in ligne \
                        and "`" not in ligne:
                    trouves.append(f"{chemin.relative_to(ROOT)} : {ligne.strip()}")
    assert not trouves, trouves


def test_le_formulaire_de_contact_ne_se_contourne_pas_par_x_forwarded_for(client):
    from voilaclip import i18n
    trop = i18n.t("site.contact.trop", "fr")
    for n in range(6):
        r = client.post("/contact", data={"name": "", "email": "", "message": ""},
                        headers={"X-Forwarded-For": f"1.2.3.{n}"})
    assert trop in html.unescape(r.text)


# ---------------------------------------------------------------- 2. /api/live/auth

def test_l_autorisation_du_direct_est_limitee(client):
    """Sans le secret du récepteur, l'autorisation n'est même pas lue (403), et l'appelant est plafonné ici. Avec le
    secret (machine « direct »), le plafond se compte par éditeur (champ `ip`) : un inconnu qui essaie des clés en
    rafale ne bloque pas les autres streamers (lot « direct », 21/11/2026)."""
    from conftest import RECEPTEUR
    codes = [client.post("/api/live/auth", json={"path": "x", "password": "y", "action": "publish"}).status_code
             for _ in range(70)]
    assert codes[0] == 403 and codes[-1] == 429
    codes = [client.post("/api/live/auth", headers=RECEPTEUR,
                         json={"path": "x", "password": f"y{n}", "action": "publish", "ip": "198.51.100.7"}).status_code
             for n in range(70)]
    assert codes[0] == 401 and codes[-1] == 429
    assert client.post("/api/live/auth", headers=RECEPTEUR,
                       json={"path": "x", "password": "y", "action": "publish", "ip": "203.0.113.9"}).status_code == 401


def test_l_autorisation_du_direct_cherche_le_compte_par_sa_cle(env):
    from sqlalchemy import event

    from voilaclip import db, live, services
    from voilaclip.models import Account
    with db.session() as s:
        for n in range(6):
            acc = services.login_user(s, email=f"d{n}@example.com", name=f"Direct{n}").account_id
            path, key = live.new_stream_key(s, s.get(Account, acc))
    lus = []

    def note(conn, cursor, statement, parameters, context, executemany):
        if re.search(r"\bFROM accounts\b", statement):
            lus.append(statement)
    event.listen(db.engine(), "before_cursor_execute", note)
    try:
        with db.session() as s:
            assert live.authorize(s, path, key, "publish")
            assert not live.authorize(s, path, "mauvaise-cle", "publish")
            assert not live.authorize(s, "autre-chemin", key, "publish")
            assert not live.authorize(s, path, "", "publish")
            # Le chemin EXACT (lot « fichiers et liens », audit du 16/11) : OBS publie sur « <chemin> » à la racine
            # (deploy/mediamtx.yml, page Réglages) ; un préfixe n'ouvre plus rien.
            assert live.account_for_path(s, f"/{path}/").id == acc
            assert live.account_for_path(s, f"live/{path}") is None
    finally:
        event.remove(db.engine(), "before_cursor_execute", note)
    # Chaque lecture des comptes est une recherche (WHERE), jamais un parcours de toute la table.
    assert lus and all(re.search(r"\bWHERE\b", sql) for sql in lus), lus
    with db.session() as s:
        live.cut_stream_key(s, s.get(Account, acc))
    with db.session() as s:
        assert not live.authorize(s, path, key, "publish") and live.account_for_path(s, path).id == acc


# ---------------------------------------------------------------- 3. vérification d'adresse sans envoi d'e-mails

def test_en_production_sans_envoi_l_adresse_n_est_pas_tenue_pour_verifiee(env, monkeypatch, capsys):
    from voilaclip import comptes, config, db, serve, services
    from voilaclip.models import User
    with db.session() as s:
        user = s.get(User, services.login_user(s, email="lea@sukoplay.fr", name="Léa").id)
        user.password_hash = "x"
        assert not comptes.mail_enabled() and not comptes.must_verify(user)       # développement : comme avant
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, env="prod"))
        assert comptes.must_verify(user)                                          # production : fermé
        with pytest.raises(comptes.Refus) as refus:
            comptes.start_verification(s, user, "fr")
        assert refus.value.code == "envoi_indisponible"
    serve._verifier_envoi()
    assert "VÉRIFICATION D'ADRESSE" in capsys.readouterr().out


def test_en_production_la_page_compte_dit_que_l_envoi_manque(client, monkeypatch):
    from conftest import login

    from voilaclip import config, db, i18n
    from voilaclip.models import User
    login(client, "Lea")
    with db.session() as s:
        user = s.query(User).one()
        user.email, user.password_hash = "lea@sukoplay.fr", "x"
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, env="prod"))
    r = client.post("/app/compte/verification")
    assert i18n.t("app.comptes.erreur.envoi_indisponible", "fr") in html.unescape(r.text)
    assert client.post("/api/uploads", json={"filename": "live.mp4", "size": 1000}).status_code != 200


# ---------------------------------------------------------------- 4. le chat et l'autopublication

def test_la_note_du_juge_ne_publie_jamais_seule(env):
    """Le chat entre dans la consigne du juge : sa note (potentiel, et sa part « sens » du score) ne suffit pas à
    publier. Le plancher se mesure sur le score SANS la part du juge."""
    from voilaclip import db, pipeline, services
    from voilaclip.models import Account, Moment, Publication, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="auto@example.com", name="Auto").account_id
        s.get(Account, acc).plan = "pro"
        services.update_settings(s, acc, {"autopublish": {"enabled": True, "percent": 80, "providers": ["youtube"]}})
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x", game="fortnite")
        s.add(src)
        s.flush()
        shorts = []
        # (score, signal « sens » du juge, potentiel) : 0,6 du score vient du juge (poids 0,6 × sens 1,0).
        for score, sens, potentiel in ((1.5, 1.0, 100),    # juge gonflé : 0,9 sans lui, sous le plancher 1,2
                                       (1.9, 1.0, None),   # force 100 %, mais 1,3 sans le juge : part
                                       (1.7, 1.0, None),   # force 89 %, 1,1 sans le juge : reste
                                       (1.4, 0.0, 90)):    # potentiel 90, signaux seuls au-dessus du plancher
            m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10, score=score, potentiel=potentiel,
                       signals={"sens": sens, "chat": 1.0})
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="T", score=score,
                       video_path="v.mp4")
            s.add(sh)
            shorts.append(sh)
        s.flush()
        for sh in shorts:
            pipeline._maybe_autopublish(s, sh)
        assert [sh.status == "scheduled" for sh in shorts] == [False, True, False, True]
        assert s.query(Publication).count() == 2


# ---------------------------------------------------------------- 5. image Docker reproductible

def test_les_images_de_base_sont_epinglees_par_empreinte():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    froms = re.findall(r"^FROM\s+(\S+)", dockerfile, re.MULTILINE)
    assert froms and all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in froms), froms
    assert any(image.startswith("python:3.12-slim@sha256:") for image in froms)


# ---------------------------------------------------------------- relecture du lot (16/11/2026)

def test_des_inconnus_ne_bloquent_pas_le_direct_des_streamers(env):
    """MediaMTX appelle /api/live/auth depuis UNE adresse interne, pour chaque connexion RTMP ou SRT, ports ouverts
    à tous : compté sur cette adresse, le plafond se partageait entre tous les streamers, et 60 connexions d'un
    inconnu (mauvaises clés) par minute refusaient toutes les publications. Venu d'un mandataire, l'appel se
    compte sur l'adresse de l'éditeur (champ `ip` de MediaMTX)."""
    from fastapi.testclient import TestClient

    from voilaclip import db, live, services
    from voilaclip.models import Account
    from voilaclip.web.app import create_app
    with db.session() as s:
        acc = services.login_user(s, email="obs@example.com", name="OBS").account_id
        path, key = live.new_stream_key(s, s.get(Account, acc))
    with TestClient(create_app(), client=("172.18.0.7", 40000)) as mediamtx:   # MediaMTX, réseau Docker
        def auth(password, ip, chemin="x"):
            return mediamtx.post("/api/live/auth", json={"path": chemin, "password": password, "action": "publish",
                                                         "ip": ip, "protocol": "rtmp"}).status_code
        codes = [auth(f"cle-{n}", "198.51.100.9") for n in range(70)]
        assert codes[0] == 401 and codes[-1] == 429          # l'inconnu, lui, est plafonné
        assert auth(key, "203.0.113.20", path) == 200        # le streamer publie quand même


def test_le_plancher_retire_la_part_du_juge_comptee_a_l_analyse(env):
    """Le poids « sens » s'apprend (scoring.learn) : il baisse quand le streamer refuse des moments, parfois
    pendant que le short se monte. Le plancher retire la part du juge telle qu'elle a été COMPTÉE dans le score
    (gardée dans `Moment.avis`), pas recalculée avec le poids du jour."""
    from voilaclip import db, pipeline, services
    from voilaclip.models import Account, Moment, Publication, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="poids@example.com", name="Poids").account_id
        account = s.get(Account, acc)
        account.plan = "pro"
        account.weights = {"signals": {"sens": 0.02}}          # appris depuis l'analyse (poids d'alors : 0,6)
        services.update_settings(s, acc, {"autopublish": {"enabled": True, "threshold": 1.2, "providers": ["youtube"]}})
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x", game="fortnite")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10, score=1.7,
                   signals={"sens": 1.0}, avis={"sens": {"potentiel": 100}, "part_du_juge": 0.6})
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="T", score=1.7,
                   video_path="v.mp4")
        s.add(sh)
        s.flush()
        pipeline._maybe_autopublish(s, sh)                     # 1,7 − 0,6 = 1,1 : sous le plancher 1,2
        assert sh.status == "ready" and s.query(Publication).count() == 0


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="ffmpeg absent")
def test_l_analyse_garde_la_part_du_juge(env, monkeypatch, tmp_path):
    from test_vitesse import _analyser, _video

    from voilaclip.media import scoring
    video, pcm = _video(tmp_path)
    moments = _analyser(monkeypatch, video, pcm, local=1, passerelle=1, email="juge@example.com")["moments"]
    juges = [m for m in moments if "sens" in m["signaux"]]
    assert juges
    for m in juges:
        assert m["avis"]["part_du_juge"] == round(scoring.DEFAULT_WEIGHTS["sens"] * m["signaux"]["sens"], 3)


def test_en_production_sans_envoi_on_ne_promet_aucun_lien(client, monkeypatch):
    """Sans envoi d'e-mails en production, le bandeau et la page « Mon compte » ne disent pas « clique sur le
    lien qu'on t'a envoyé » (aucun lien n'est parti) ni « renvoyer le lien » : ils disent que l'envoi manque."""
    from conftest import login

    from voilaclip import config, db, i18n
    from voilaclip.models import User
    login(client, "Lea")
    with db.session() as s:
        user = s.query(User).one()
        user.email, user.password_hash = "lea@sukoplay.fr", "x"
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, env="prod"))
    for page in ("/app", "/app/compte"):
        texte = html.unescape(client.get(page).text)
        assert i18n.t("app.comptes.erreur.envoi_indisponible", "fr") in texte, page
        assert i18n.t("app.comptes.verification.bandeau", "fr") not in texte, page
        assert i18n.t("app.comptes.verification.bandeau_bouton", "fr") not in texte, page
        assert i18n.t("app.comptes.compte.renvoyer", "fr") not in texte, page


def test_un_mandataire_inconnu_se_signale_au_journal(caplog):
    """Un réseau privé hors FORWARDED_ALLOW_IPS qui envoie X-Forwarded-For : c'est presque sûrement le Traefik de
    Coolify sur un réseau Docker non prévu (192.168.x). Tous les visiteurs partageraient alors son adresse (une
    seule limite de débit pour tout le site) : on le dit au journal, une fois."""
    import logging

    from voilaclip.web import adresse
    adresse._mandataire_inconnu_signale.clear()

    def scope(ip, xff=True):
        return {"type": "http", "client": (ip, 1), "headers": [(b"x-forwarded-for", b"203.0.113.9")] if xff else []}
    with caplog.at_level(logging.WARNING, logger="voilaclip.web.adresse"):
        adresse.surveiller_mandataire(scope("10.0.4.2"))            # mandataire connu : rien
        adresse.surveiller_mandataire(scope("81.2.69.160"))         # client public : rien
        adresse.surveiller_mandataire(scope("192.168.16.3", xff=False))
        assert not caplog.records
        adresse.surveiller_mandataire(scope("192.168.16.3"))
        adresse.surveiller_mandataire(scope("192.168.16.3"))
    assert len(caplog.records) == 1 and "FORWARDED_ALLOW_IPS" in caplog.records[0].getMessage()
    assert "192.168.16.3" in caplog.records[0].getMessage() and "203.0.113.9" not in caplog.records[0].getMessage()
