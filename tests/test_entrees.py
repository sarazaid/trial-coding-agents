"""Correctifs du lot « entrées » (audit de sécurité du 16/11/2026, rapports audit-entrees) :

1. un faux « .mp4 » (manifeste DASH, ou tout format qui contient des adresses) ne fait plus rien lire au worker :
   ffmpeg et ffprobe ne lisent un fichier venu d'un utilisateur qu'en local et dans les formats attendus, et la fin
   d'un envoi contrôle le VRAI format du fichier ;
2. `/l/<code>` ne redirige plus seul hors des sites partenaires : page intermédiaire ; créer un lien demande une
   adresse vérifiée ; l'administration coupe un lien ;
3. aucun corps de requête n'est lu au-delà de sa borne (en-tête Content-Length ET lecture comptée) ;
4. direct OBS : une clé n'ouvre qu'UN chemin, et un seul enregistrement à la fois.
"""
from __future__ import annotations

import asyncio
import html
import http.server
import re
import threading
import time
from pathlib import Path

import pytest
from conftest import login
from petite_video import petite_video

# ---------------------------------------------------------------- outils


class _Espion:
    """Un « service interne » sur 127.0.0.1 qui note chaque requête reçue."""

    def __init__(self) -> None:
        self.requetes: list[str] = []
        espion = self

        class Gestion(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                espion.requetes.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gestion)
        self.port = self.serveur.server_address[1]
        self.fil = threading.Thread(target=self.serveur.serve_forever, daemon=True)
        self.fil.start()

    def fermer(self) -> None:
        self.serveur.shutdown()
        self.serveur.server_close()


@pytest.fixture()
def espion():
    e = _Espion()
    yield e
    e.fermer()


def _manifeste(adresse: str) -> bytes:
    return (f'<?xml version="1.0"?>\n<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
            f'mediaPresentationDuration="PT2S" minBufferTime="PT1S" '
            f'profiles="urn:mpeg:dash:profile:isoff-on-demand:2011"><Period><AdaptationSet mimeType="video/mp4">'
            f'<Representation id="1" bandwidth="1000"><BaseURL>{adresse}</BaseURL></Representation>'
            f'</AdaptationSet></Period></MPD>\n').encode()


def _secret_local(dossier: Path) -> Path:
    """Une vraie vidéo « d'un autre espace », que le manifeste désigne par file://."""
    secret = dossier / "secret.mp4"
    secret.write_bytes(petite_video())
    return secret


# ---------------------------------------------------------------- 1. ffmpeg / ffprobe : local, formats attendus

def test_probe_refuse_un_manifeste_dash_sans_rien_lire(env, espion):
    from voilaclip.media import ffmpeg
    faux = env / "mon-live.mp4"
    faux.write_bytes(_manifeste(f"http://127.0.0.1:{espion.port}/depuis-le-worker"))
    with pytest.raises(ffmpeg.FFmpegError):
        ffmpeg.probe(faux)
    time.sleep(0.3)
    assert espion.requetes == []                       # aucune connexion sortante, même en échec

    local = env / "local.mp4"
    local.write_bytes(_manifeste(_secret_local(env).as_uri()))
    with pytest.raises(ffmpeg.FFmpegError):            # le fichier local désigné n'est ni lu ni décodé
        ffmpeg.probe(local)


def test_ffmpeg_refuse_le_manifeste_a_chaque_lecture(env, espion):
    """Toutes les lectures du pipeline passent par `ffmpeg.run` ou `iter_frames` : aucune ne suit le manifeste."""
    from voilaclip.media import ffmpeg
    faux = env / "source.mp4"
    faux.write_bytes(_manifeste(f"http://127.0.0.1:{espion.port}/extraction-du-son"))
    with pytest.raises(ffmpeg.FFmpegError):
        ffmpeg.extract_pcm(faux, env / "son.pcm")
    assert ffmpeg.grab_frame(faux, 0.0, 32, 32) is None
    local = env / "image.mp4"
    local.write_bytes(_manifeste(_secret_local(env).as_uri()))
    assert ffmpeg.grab_frame(local, 0.5, 32, 32) is None      # sans le correctif : une image de la vidéo d'autrui
    time.sleep(0.3)
    assert espion.requetes == []


def test_bibliotheque_un_faux_mp3_qui_cache_un_manifeste_est_refuse(env, espion, monkeypatch):
    """Un en-tête ID3 suivi d'un manifeste : la signature dit « son », ffprobe y voyait un manifeste DASH."""
    from voilaclip import bibliotheque, db, services
    monkeypatch.setattr(bibliotheque, "ouverte", lambda: True)
    with db.session() as s:
        compte = services.login_user(s, email="bib@example.com", name="Bib").account_id
    donnees = b"ID3\x04\x00\x00\x00\x00\x00\x00" + _manifeste(f"http://127.0.0.1:{espion.port}/bibliotheque")
    assert bibliotheque.signature(donnees)[0] == "son"
    with db.session() as s, pytest.raises(bibliotheque.Refus) as refus:
        bibliotheque.importer(s, compte, "", "son", donnees, True)
    assert refus.value.code == "illisible"
    time.sleep(0.3)
    assert espion.requetes == []


def test_les_fichiers_attendus_restent_lisibles(env):
    from voilaclip.media import ffmpeg
    video = env / "vraie.mp4"
    video.write_bytes(petite_video())
    info = ffmpeg.probe(video)
    assert info.has_video and info.has_audio and info.duration > 1
    ts = env / "vraie.ts"
    ffmpeg.run(["-i", str(video), "-c", "copy", str(ts)])            # une entrée « -i » du pipeline
    assert ffmpeg.probe(ts, formats=ffmpeg.FORMATS_VIDEO).has_video
    image = env / "carton.png"
    ffmpeg.run(["-f", "lavfi", "-i", "color=c=red:s=16x16:d=1", "-frames:v", "1", str(image)])
    sortie = env / "boucle.mp4"
    ffmpeg.run(["-loop", "1", "-t", "1", "-i", str(image), "-f", "lavfi", "-t", "1", "-i", "anullsrc",
                "-shortest", "-pix_fmt", "yuv420p", str(sortie)])
    assert ffmpeg.probe(sortie).has_video
    assert ffmpeg.grab_frame(video, 0.5, 32, 32) is not None
    with pytest.raises(ffmpeg.FFmpegError):                            # une image n'est pas une vidéo source
        ffmpeg.probe(image, formats=ffmpeg.FORMATS_VIDEO)


def test_durcir_pose_les_listes_devant_chaque_entree_devinee():
    from voilaclip.media import ffmpeg
    args = ffmpeg.durcir(["-ss", "3", "-i", "a.mp4", "-f", "lavfi", "-i", "anullsrc", "-f", "concat", "-safe", "0",
                          "-i", "l.txt", "-protocol_whitelist", "file,http", "-i", "x.m3u8", "-map", "0", "o.mp4"])
    assert args[:7] == ["-ss", "3", "-protocol_whitelist", "file", "-format_whitelist",
                        ",".join(ffmpeg.FORMATS_PERMIS), "-i"]
    assert args.count("-format_whitelist") == 1          # lavfi, concat (format imposé) et la liste déjà réglée : tels quels
    assert args[-3:] == ["-map", "0", "o.mp4"]


def test_fin_d_envoi_refuse_un_faux_mp4(client, espion):
    login(client)
    corps = _manifeste(f"http://127.0.0.1:{espion.port}/depuis-le-worker-de-voilaclip")
    sid = client.post("/api/uploads", json={"filename": "mon-live.mp4", "size": len(corps)}).json()["id"]
    assert client.put(f"/api/uploads/{sid}?offset=0", content=corps).json()["received"] == len(corps)
    r = client.post(f"/api/uploads/{sid}/terminer")
    assert r.status_code == 400 and "MP4" in r.json()["erreur"] and "vidéo" in r.json()["erreur"]
    assert client.post(f"/api/uploads/{sid}/terminer").status_code == 400      # refusé pour de bon
    from voilaclip import db
    from voilaclip.models import Job, Source
    with db.session() as s:
        src = s.get(Source, sid)
        assert src.status == "error" and s.query(Job).filter(Job.kind == "ingest").count() == 0
    time.sleep(0.3)
    assert espion.requetes == []


def test_fin_d_envoi_accepte_une_vraie_video(client):
    login(client)
    corps = petite_video()
    sid = client.post("/api/uploads", json={"filename": "live.mp4", "size": len(corps)}).json()["id"]
    client.put(f"/api/uploads/{sid}?offset=0", content=corps)
    assert client.post(f"/api/uploads/{sid}/terminer").json()["status"] == "queued"


# ---------------------------------------------------------------- 2. liens suivis

def _lien(client, url: str) -> str:
    from voilaclip import db
    from voilaclip.models import TrackedLink
    client.post("/app/liens", data={"label": "Boutique", "url": url})
    with db.session() as s:
        return s.query(TrackedLink).filter(TrackedLink.destination == url).one().code


def _clics() -> int:
    from voilaclip import db
    from voilaclip.models import LinkClick
    with db.session() as s:
        return s.query(LinkClick).count()


def test_lien_perso_passe_par_une_page_intermediaire(client):
    login(client)
    url = "https://boutique.exemple.test/t-shirt?ref=suko"
    code = _lien(client, url)
    r = client.get(f"/l/{code}?s=youtube&c=abc", follow_redirects=False)
    assert r.status_code == 200 and "location" not in r.headers
    assert "noindex" in r.headers.get("x-robots-tag", "") and r.headers["cache-control"] == "no-store"
    page = html.unescape(r.text)
    assert '<meta name="robots" content="noindex' in r.text
    assert "boutique.exemple.test" in page and "Tu quittes" in page
    bouton = re.search(r'<a class="btn btn--pri"[^>]*href="([^"]+)"', r.text)
    assert bouton and html.unescape(bouton.group(1)).startswith(url + "&utm_source=youtube")
    assert 'rel="noopener noreferrer nofollow"' in r.text
    assert _clics() == 1                          # un passage = un clic, le bouton n'en compte pas un second
    client.cookies.set("vc_lang", "en")
    en = client.get(f"/l/{code}")
    assert "You are leaving" in html.unescape(en.text) and _clics() == 2


def test_lien_partenaire_redirige_toujours(client):
    login(client)
    code = _lien(client, "https://asphere.fr/formations")
    r = client.get(f"/l/{code}?s=tiktok", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("https://asphere.fr/formations?utm_source=tiktok")
    assert _clics() == 1


def test_creer_un_lien_demande_une_adresse_verifiee(client, monkeypatch):
    from voilaclip import comptes, db
    from voilaclip.models import TrackedLink, User
    monkeypatch.setattr(comptes, "mail_enabled", lambda: True)
    login(client, "Pas vérifié")
    with db.session() as s:
        user = s.query(User).filter(User.name == "Pas vérifié").one()
        user.password_hash, user.email_verified_at = "x", None
    r = client.post("/app/liens", data={"label": "x", "url": "https://phishing.exemple.test/connexion"},
                    follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        assert s.query(TrackedLink).count() == 0


def test_l_administration_coupe_un_lien(client):
    from voilaclip import db
    from voilaclip.models import TrackedLink, User
    login(client, "Pirate")
    code = _lien(client, "https://phishing.exemple.test/connexion")
    client.cookies.clear()
    # un autre streamer ne voit pas la page et ne coupe rien
    login(client, "Curieux")
    with db.session() as s:
        lien = s.query(TrackedLink).filter(TrackedLink.code == code).one()
    assert client.get("/admin/liens").status_code == 404
    assert client.post(f"/admin/liens/{lien.id}/couper", data={"confirmer": "1"}).status_code == 404
    client.cookies.clear()
    login(client, "Régie")
    with db.session() as s:
        s.query(User).filter(User.name == "Régie").one().is_admin = True
    page = client.get("/admin/liens", params={"code": code})
    assert page.status_code == 200 and "phishing.exemple.test" in page.text
    assert client.post(f"/admin/liens/{lien.id}/couper", data={}, follow_redirects=False).status_code == 303
    assert client.get(f"/l/{code}").status_code == 200                       # sans confirmation : rien de coupé
    r = client.post(f"/admin/liens/{lien.id}/couper", data={"confirmer": "1"}, follow_redirects=False)
    assert r.status_code == 303
    assert client.get(f"/l/{code}", follow_redirects=False).status_code == 404
    with db.session() as s:
        lien = s.get(TrackedLink, lien.id)
        assert not lien.active and lien.coupe_at is not None and lien.coupe_par
    assert _clics() == 1


# ---------------------------------------------------------------- 3. corps de requête bornés

def test_corps_trop_gros_refuse_avant_lecture(client):
    gros = b"0" * (2 * 1024 * 1024)
    r = client.post("/webhooks/stripe", content=gros, headers={"Stripe-Signature": "t=1,v1=0"})
    assert r.status_code == 413
    assert client.post("/webhooks/twitch", content=gros).status_code == 413
    assert client.post("/api/live/auth", content=gros).status_code == 413

    def morceaux():                               # sans Content-Length (envoi par morceaux)
        for _ in range(64):
            yield b"0" * 65536
    assert client.post("/webhooks/stripe", content=morceaux()).status_code == 413
    # Ce qui est petit passe comme avant.
    assert client.post("/webhooks/stripe", content=b"{}", headers={"Stripe-Signature": "t=1,v1=0"}).status_code == 400


def test_borne_des_morceaux_d_envoi(client):
    from voilaclip import services
    login(client)
    sid = client.post("/api/uploads", json={"filename": "live.mp4", "size": services.CHUNK_SIZE * 2}).json()["id"]
    r = client.put(f"/api/uploads/{sid}?offset=0", content=b"0" * (services.CHUNK_SIZE + 4096))
    assert r.status_code == 413
    assert client.put(f"/api/uploads/{sid}?offset=0", content=b"0" * services.CHUNK_SIZE).status_code == 200


def test_l_intergiciel_arrete_de_lire_au_dela_de_la_borne():
    """Au niveau ASGI : un corps sans fin, par morceaux, n'est jamais lu au-delà de la borne."""
    from voilaclip.web import corps
    lus = 0

    async def recevoir():
        nonlocal lus
        lus += 1
        return {"type": "http.request", "body": b"0" * 65536, "more_body": True}

    envoyes: list[dict] = []

    async def envoyer(message):
        envoyes.append(message)

    async def application(scope, receive, send):
        while True:                                  # une route qui lit tout
            message = await receive()
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    scope = {"type": "http", "method": "POST", "path": "/webhooks/stripe", "headers": [], "query_string": b""}
    asyncio.run(corps.BorneCorps(application)(scope, recevoir, envoyer))
    assert envoyes[0]["status"] == 413
    assert lus * 65536 <= corps.BORNE_DEFAUT + 65536


# ---------------------------------------------------------------- 4. direct OBS : un chemin, un enregistrement

def test_une_cle_n_ouvre_qu_un_chemin_et_un_direct_a_la_fois(client, monkeypatch):
    """Le chemin EXACT de l'espace, jamais un préfixe (audit du 16/11). Un seul envoi à la fois par chemin : c'est
    MediaMTX qui refuse un second envoi simultané (`overridePublisher: no`) ; l'autorisation, elle, laisse passer une
    reconnexion d'OBS pendant le live (lot « direct », 21/11/2026 : avant, une reprise dans les 45 s était refusée)."""
    from conftest import RECEPTEUR

    from voilaclip import db, live, services
    from voilaclip.models import Account, Source
    with db.session() as s:
        acc = services.login_user(s, email="obs@example.com", name="Obs").account_id
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "heures_illimitees": True}
        path, key = live.new_stream_key(s, compte)

    def autorise(chemin):
        return client.post("/api/live/auth", json={"path": chemin, "password": key, "action": "publish"},
                           headers=RECEPTEUR).status_code

    for autre in (f"a/{path}", f"b/{path}", f"x/y/z/{path}", f"/{path}/x", f"live/{path}"):
        assert autorise(autre) == 401, autre
    assert autorise(path) == 200
    evenement = client.post(f"/api/live/evenement?path={path}&etat=debut",
                            headers={"X-Live-Secret": "secret-du-recepteur-de-test-0123456789"})
    assert "commencé" in evenement.json()["etat"]
    assert autorise(path) == 200                         # reconnexion d'OBS : même vidéo (live.on_event)
    with db.session() as s:
        assert s.query(Source).filter(Source.account_id == acc, Source.kind == "obs_live").count() == 1
    racine = Path(__file__).resolve().parent.parent
    for conf in (racine / "deploy" / "mediamtx.yml", racine / "infra" / "direct" / "mediamtx.yml"):
        assert "overridePublisher: no" in conf.read_text(encoding="utf-8")


def test_bibliotheque_un_fichier_bien_trop_gros_garde_son_message(client, monkeypatch):
    """Relecture : la borne de l'intergiciel ne remplace pas le refus de la bibliothèque (taille annoncée, rien de
    lu) par une page brute « 413 » : 40 Mo annoncés, la personne revoit la bibliothèque et son message."""
    from html import unescape

    from voilaclip import bibliotheque
    monkeypatch.setattr(bibliotheque, "ouverte", lambda: True)
    login(client, "Bibliothèque")
    gros = b"\x89PNG\r\n\x1a\n" + b"\x00" * (40 * 1024 * 1024)
    r = client.post("/app/bibliotheque", data={"garantie": "oui", "nom": "gros"},
                    files={"fichier": ("gros.png", gros, "image/png")}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/app/bibliotheque")
    assert "Fichier trop lourd" in unescape(client.get(r.headers["location"]).text)
