import hashlib
import hmac
import json
from datetime import datetime, timezone

from conftest import login
from petite_video import petite_video


def test_public_pages_are_server_rendered_with_legal_and_jsonld(client):
    from voilaclip.web import site
    for page in site.pages():
        r = client.get(page.path)
        assert r.status_code == 200, page.path
        html = r.text
        assert "application/ld+json" in html and "Moyeuvre-Grande" in html and "Palaiseau" in html
        assert 'href="/mentions-legales"' in html and 'href="/confidentialite"' in html
        assert f"<title>{page.title}" in html.replace("&#39;", "'")
    sitemap = client.get("/sitemap.xml").text
    assert all(f"http://testserver{p.path}<" in sitemap for p in site.pages())
    assert "Disallow" in client.get("/robots.txt").text
    assert "/streamers-twitch" in client.get("/llms.txt").text


def test_no_provider_names_on_public_pages(client):
    # Motifs précis en mots entiers, toutes les pages dans toutes leurs langues (tests/interdits.py).
    from interdits import trouves

    from voilaclip import i18n
    from voilaclip.web import site
    lues = set()
    for lang in i18n.LANGS:
        for page in site.pages(lang):
            r = client.get(page.path)
            assert r.status_code == 200, page.path
            assert trouves(r.text, lang) == [], (page.path, lang)
            lues.add(page.path)
    assert len(lues) > len(site.pages())   # des versions traduites ont bien été lues, pas le français six fois
    for path, code in (("/connexion", 200), ("/blog", 200), ("/page-introuvable", 404)):
        r = client.get(path)
        assert r.status_code == code and trouves(r.text) == [], path


def test_no_phone_on_public_pages(client):
    import re
    html = client.get("/mentions-legales").text
    assert not re.search(r"(?<!\d)(\+33 ?|0)[1-9]([ .]?\d{2}){4}(?!\d)", html)


def test_contact_form_keeps_page_and_source(client):
    from voilaclip import db
    from voilaclip.models import ContactRequest
    r = client.post("/contact", data={"name": "Jérémy", "email": "j@example.com", "message": "Une démo ?",
                                      "page": "/tarifs", "source": "https://google.com", "consent": "oui",
                                      "started": "0"}, follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        row = s.query(ContactRequest).one()
        assert row.page == "/tarifs" and row.source == "https://google.com"


def test_contact_honeypot_keeps_bots_with_their_reason(client):
    """Un envoi pris pour un robot n'est plus jeté : il est gardé avec son motif (détail : tests/test_site.py)."""
    from voilaclip import db
    from voilaclip.models import ContactRequest
    client.post("/contact", data={"name": "x", "email": "x@example.com", "message": "hello", "consent": "oui",
                                  "website": "http://spam"}, follow_redirects=False)
    with db.session() as s:
        row = s.query(ContactRequest).one()
        assert row.motif == "piege" and not row.forwarded


def test_app_requires_login_and_origin(client):
    r = client.get("/app", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/connexion")
    assert client.get("/api/sources").status_code == 401
    bad = client.post("/auth/dev", data={"name": "x"}, headers={"Origin": "https://evil.example"},
                      follow_redirects=False)
    assert bad.status_code == 403


def test_upload_flow_and_media_isolation(client):
    login(client, "A")
    assert client.get("/app").status_code == 200
    # Une vraie vidéo : la fin de l'envoi contrôle le format réel du fichier (tests/test_entrees.py).
    video = petite_video()
    debut, fin = video[:3], video[3:]
    r = client.post("/api/uploads", json={"filename": "live.mp4", "size": len(video)})
    sid = r.json()["id"]
    assert client.put(f"/api/uploads/{sid}?offset=0", content=debut).json()["received"] == 3
    conflict = client.put(f"/api/uploads/{sid}?offset=0", content=debut)
    assert conflict.status_code == 409 and conflict.json()["received"] == 3
    client.put(f"/api/uploads/{sid}?offset=3", content=fin)
    assert client.post(f"/api/uploads/{sid}/terminer").json()["status"] == "queued"
    assert client.get(f"/app/sources/{sid}").status_code == 200

    from voilaclip import db
    from voilaclip.models import Source
    with db.session() as s:
        relpath = s.get(Source, sid).file_path
    assert client.get(f"/media/{relpath}").content == video
    client.post("/auth/deconnexion")
    login(client, "B")
    assert client.get(f"/media/{relpath}").status_code == 404
    assert client.get(f"/app/sources/{sid}").status_code == 404
    assert client.put(f"/api/uploads/{sid}?offset={len(video)}", content=b"x").status_code in (404, 409)


def test_marker_api_with_personal_token(client):
    login(client, "C")
    html = client.post("/app/reglages/jeton", data={"label": "OBS"}).text  # redirection suivie
    token = html.split("Bearer ")[1].split('"')[0].split(" ")[0]
    client.cookies.clear()
    assert client.post("/api/markers", headers={"Authorization": "Bearer faux", "Origin": ""}).status_code == 401
    r = client.post("/api/markers", json={"label": "gg"}, headers={"Authorization": f"Bearer {token}", "Origin": ""})
    assert r.status_code == 200 and r.json()["ok"]


def _signed(body: dict, msg_type: str, msg_id: str, sub_type: str):
    raw = json.dumps(body).encode()
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    sig = "sha256=" + hmac.new(b"secret-de-test", (msg_id + ts).encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"Twitch-Eventsub-Message-Id": msg_id, "Twitch-Eventsub-Message-Timestamp": ts,
                 "Twitch-Eventsub-Message-Signature": sig, "Twitch-Eventsub-Message-Type": msg_type,
                 "Twitch-Eventsub-Subscription-Type": sub_type, "Content-Type": "application/json"}


def test_eventsub_chat_is_minimized_and_clip_command_marks(client):
    from voilaclip import db, services
    from voilaclip.models import ChatMessage, Marker
    with db.session() as s:
        acc = services.login_user(s, email="t@example.com", name="T").account_id
        services.upsert_connection(s, acc, "twitch", "123", "Suko", {"access_token": "x", "expires_in": 3600})
    raw, headers = _signed({"challenge": "abc"}, "webhook_callback_verification", "m0", "channel.chat.message")
    assert client.post("/webhooks/twitch", content=raw, headers=headers).text == "abc"
    event = {"subscription": {"type": "channel.chat.message"},
             "event": {"broadcaster_user_id": "123", "chatter_user_id": "123", "chatter_user_login": "SukoPlay",
                       "message": {"text": "!clip quel kill"}, "badges": [], "message_id": "x1"}}
    raw, headers = _signed(event, "notification", "m1", "channel.chat.message")
    assert client.post("/webhooks/twitch", content=raw, headers=headers).status_code == 204
    assert client.post("/webhooks/twitch", content=raw, headers=headers).status_code == 204  # rejoué : ignoré
    raw2, headers2 = _signed(event, "notification", "m2", "channel.chat.message")
    headers2["Twitch-Eventsub-Message-Signature"] = "sha256=faux"
    assert client.post("/webhooks/twitch", content=raw2, headers=headers2).status_code == 403
    with db.session() as s:
        msgs = s.query(ChatMessage).all()
        assert len(msgs) == 1 and "sukoplay" not in msgs[0].author_hash.lower() and len(msgs[0].author_hash) == 16
        marker = s.query(Marker).one()
        assert marker.origin == "chat" and marker.label == "quel kill"


def test_all_app_pages_render_with_data(client):
    from voilaclip import db
    from voilaclip.models import Moment, Publication, Short, Source, User
    login(client, "D")
    with db.session() as s:
        user = s.query(User).filter(User.name == "D").one()
        acc = user.account_id
        src = Source(account_id=acc, kind="upload", title="Mon live", status="ready", duration=600, width=1920,
                     height=1080, file_path=f"comptes/{acc}/x/source.mp4", game="fortnite",
                     analysis={"curve": [0.1, 0.5, 1.2, 0.3], "kept": 1, "candidates": 2, "webcam": None})
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=10, end=40, peak=30, labels=["death", "scream"],
                   auto_start=10, auto_end=40)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="Il ne fallait pas",
                   video_path=f"comptes/{acc}/x/shorts/a.mp4", hashtags=["#fortnite"], score=1.3,
                   thumbs=[{"landscape": "l.jpg", "vertical": "v.jpg", "t": 30, "text": "X"}],
                   variants={"titles": {"youtube": ["A", "B"], "tiktok": ["C"]}, "hashtags": {"tiktok": ["#x"]}})
        s.add(sh)
        s.flush()
        s.add(Publication(account_id=acc, short_id=sh.id, provider="youtube", status="published",
                          url="https://youtube.com/shorts/x", stats={"viewCount": "42"}))
        ids = (src.id, sh.id)
    for path in ("/app", f"/app/sources/{ids[0]}", f"/app/shorts/{ids[1]}", "/app/connexions", "/app/reglages",
                 "/app/publications"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert "Il ne fallait pas" in r.text or path in ("/app/connexions", "/app/reglages")
    assert "42" in client.get("/app/publications").text
    r = client.post("/app/reglages", data={"game": "valorant", "layout": "stack", "streamer_name": "Suko",
                                           "chat_offset": "5", "shorts_per_video": "4", "cam_x": "70", "cam_y": "0",
                                           "cam_w": "30", "cam_h": "33", "auto_threshold": "1.5"})
    assert r.status_code == 200 and "Réglages enregistrés" in r.text
    with db.session() as s:
        from voilaclip.models import Account
        st = s.get(Account, acc).settings
        assert st["game"] == "valorant" and st["webcam_box"][0] == 0.7 and st["autopublish"]["enabled"] is False
    r = client.post(f"/app/shorts/{ids[1]}/valider", data={"title": "Nouveau titre", "hashtags": "#a #b",
                                                            "thumb_choice": "0", "publier": ""})
    assert r.status_code == 200 and "validé" in r.text
