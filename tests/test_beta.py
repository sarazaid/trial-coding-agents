import dataclasses


def _beta(monkeypatch, **extra):
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, beta=True, dev_login=False,
                                                                admin_api_token="a" * 32, **extra))


def test_invitation_flow_and_admin_api(client, monkeypatch):
    _beta(monkeypatch)
    assert client.post("/api/admin/invitations", json={"nom": "Jérémy"}).status_code == 401
    assert client.post("/api/admin/invitations", json={"nom": "J"}, headers={"Authorization": "Bearer x"}).status_code == 403
    r = client.post("/api/admin/invitations", json={"nom": "Jérémy", "email": "jeremy@sukoplay.fr", "twitch": ["sukoplay"]},
                    headers={"Authorization": "Bearer " + "a" * 32})
    link = r.json()["lien"]
    path = link.split("testserver", 1)[1]
    assert client.get("/app", follow_redirects=False).status_code == 303
    assert "bêta fermée" in client.get("/connexion").text
    # Ouvrir le lien ne le consomme pas (messageries, antivirus) : la page porte un bouton, seul le POST entre.
    assert client.get(path).status_code == 200 and client.get("/app", follow_redirects=False).status_code == 303
    r = client.post(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    assert client.get("/app").status_code == 200
    from voilaclip import db as _db
    from voilaclip.models import Account, User
    with _db.session() as s:
        u = s.query(User).filter(User.email == "jeremy@sukoplay.fr").one()
        assert s.get(Account, u.account_id).settings["chaines"]["twitch"] == ["sukoplay"]
    client.post("/auth/deconnexion")
    # Rouvert, même par la même personne : un lien utilisé n'ouvre plus de session ; jeton inventé : refusé.
    assert client.post(path, follow_redirects=False).headers["location"] == "/connexion"
    assert client.get("/app", follow_redirects=False).status_code == 303
    assert client.post("/invitation/inv_faux", follow_redirects=False).headers["location"] == "/connexion"
    r = client.post("/api/admin/chaines", json={"email": "jeremy@sukoplay.fr", "twitch": ["SukoPlay"],
                                                "youtube": ["UCo6e1fUdYC2-8mBw381DUXg"]},
                    headers={"Authorization": "Bearer " + "a" * 32})
    assert r.json()["chaines"]["twitch"] == ["sukoplay"]


def test_declared_channel_import(env, monkeypatch):
    import pytest
    from voilaclip import beta, db, services
    from voilaclip.models import Job
    with db.session() as s:
        acc = services.login_user(s, email="j@example.com", name="J").account_id
        beta.declare_channels(s, acc, ["sukoplay"], ["UCo6e1fUdYC2-8mBw381DUXg"])
    meta = {"extractor": "twitch:vod", "uploader_id": "sukoplay", "channel_id": "", "uploader": "SukoPlay",
            "title": "Labyrinthine", "duration": 9094.0, "timestamp": 1762000000, "id": "v2916068554"}
    monkeypatch.setattr(beta, "video_channel", lambda url: meta)
    with db.session() as s:
        src = services.import_url(s, acc, "https://www.twitch.tv/videos/2916068554")
        assert src.kind == "twitch_vod" and src.duration == 9094.0
        assert s.query(Job).filter(Job.kind == "ingest").count() == 1
    monkeypatch.setattr(beta, "video_channel", lambda url: {**meta, "uploader_id": "quelquun", "uploader": "X"})
    with db.session() as s:
        with pytest.raises(services.Refused, match="chaîne déclarée"):
            services.import_url(s, acc, "https://www.twitch.tv/videos/1")


def test_beta_is_not_indexed(client, monkeypatch):
    _beta(monkeypatch)
    r = client.get("/")
    assert r.headers.get("x-robots-tag") == "noindex, nofollow" and "noindex" in r.text
    assert "Disallow: /" in client.get("/robots.txt").text


def test_postgres_url_gets_its_driver():
    from voilaclip.config import _db_url
    assert _db_url("postgres://u:p@h:5432/d") == "postgresql+psycopg://u:p@h:5432/d"
    assert _db_url("sqlite:///x.db") == "sqlite:///x.db"
