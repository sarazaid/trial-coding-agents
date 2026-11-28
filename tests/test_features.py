import hashlib
import hmac
import json
import time
from datetime import timedelta

import pytest

from conftest import login, post_valide


def test_new_pages_render(client):
    login(client, "E")
    for path in ("/app/tableau-de-bord", "/app/liens", "/app/abonnement", "/app/connexions", "/app/reglages", "/app/calendrier"):
        assert client.get(path).status_code == 200, path


def test_tracked_link_redirect_and_erp_api(client, monkeypatch):
    from voilaclip import config, db
    from voilaclip.models import LinkClick, TrackedLink
    login(client, "F")
    client.post("/app/liens", data={"label": "Formation", "url": "https://www.asphere.fr/formations?x=1"})
    client.post("/app/liens", data={"label": "Boutique", "url": "https://boutique.example.com"})
    with db.session() as s:
        links = {l.label: l for l in s.query(TrackedLink).all()}
        assert links["Formation"].kind == "partenaire" and links["Boutique"].kind == "perso"
        code = links["Formation"].code
    r = client.get(f"/l/{code}?s=tiktok&c=abc123", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert loc.startswith("https://www.asphere.fr/formations?") and "x=1" in loc
    assert "utm_medium=streaming" in loc and "utm_source=tiktok" in loc and "utm_content=abc123" in loc
    assert client.get("/l/inconnu").status_code == 404
    with db.session() as s:
        click = s.query(LinkClick).one()
        assert click.network == "tiktok" and click.short_id == "abc123"
    # API de l'ERP : 401 sans clé, 403 mauvaise clé, puis les lignes des seuls liens partenaires.
    import dataclasses
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, erp_streaming_key="cle-erp"))
    assert client.get("/public/streaming/clics").status_code == 401
    assert client.get("/public/streaming/clics", headers={"X-Api-Key": "faux"}).status_code == 403
    rows = client.get("/public/streaming/clics?depuis=2020-01-01", headers={"X-Api-Key": "cle-erp"}).json()
    assert rows["canal"] == "Streaming" and len(rows["lignes"]) == 1
    assert rows["lignes"][0]["clics"] == 1 and rows["lignes"][0]["utm_source"] == "tiktok"


def test_invalid_link_refused(env):
    from voilaclip import db, links, services
    with db.session() as s:
        acc = services.login_user(s, email="g@example.com", name="G").account_id
        with pytest.raises(links.LinkError):
            links.create(s, acc, "x", "javascript:alert(1)")


def _stripe_sig(payload: bytes, secret: str) -> str:
    ts = str(int(time.time()))
    return f"t={ts},v1=" + hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()


def test_stripe_webhook_only_touches_our_objects(client, monkeypatch):
    from voilaclip import config, db, services
    from voilaclip.models import Account
    import dataclasses
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_webhook_secret="whsec_test"))
    with db.session() as s:
        acc = services.login_user(s, email="h@example.com", name="H").account_id
    other = {"type": "checkout.session.completed",
             "data": {"object": {"metadata": {"produit": "ouillage", "compte": acc}, "customer": "cus_x"}}}
    raw = json.dumps(other).encode()
    assert client.post("/webhooks/stripe", content=raw, headers={"stripe-signature": _stripe_sig(raw, "whsec_test")}).status_code == 200
    with db.session() as s:
        assert s.get(Account, acc).plan == "essai"
    ours = {"type": "checkout.session.completed",
            "data": {"object": {"metadata": {"produit": "voilaclip", "compte": acc, "formule": "pro"},
                                "customer": "cus_1", "subscription": "sub_1"}}}
    raw = json.dumps(ours).encode()
    assert client.post("/webhooks/stripe", content=raw, headers={"stripe-signature": "t=1,v1=faux"}).status_code == 400
    assert client.post("/webhooks/stripe", content=raw, headers={"stripe-signature": _stripe_sig(raw, "whsec_test")}).status_code == 200
    with db.session() as s:
        a = s.get(Account, acc)
        assert a.plan == "pro" and a.settings["abonnement"]["client"] == "cus_1"


def test_quotas_hours_and_networks(env):
    from voilaclip import billing, db, services
    from voilaclip.models import Account, Source, now
    with db.session() as s:
        acc = services.login_user(s, email="q@example.com", name="Q").account_id
        s.add(Source(account_id=acc, kind="upload", status="ready", duration=4.9 * 3600))
        s.flush()
        account = s.get(Account, acc)
        with pytest.raises(billing.QuotaError):
            billing.check_hours(s, account, 0.2 * 3600)  # essai : 5 h
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "t", "expires_in": 3600})
        with pytest.raises(services.Refused):  # essai : un réseau de publication
            services.upsert_connection(s, acc, "tiktok", "z1", "TT", {}, meta={"via": "zernio"})
        account.trial_ends_at = now() - timedelta(days=1)
        with pytest.raises(services.Refused):
            services.create_upload(s, acc, "live.mp4", 10)


def test_zernio_publication(env, monkeypatch):
    from voilaclip import db, jobs, pipeline, services
    from voilaclip.integrations import zernio
    from voilaclip.models import Account, Moment, Publication, Short, Source
    calls = {}

    class FauxEspace:   # l'isolation par profil a ses propres tests (tests/test_durci_reseaux.py)
        def __init__(self, account_id, **kw):
            pass

        def compte(self, *args, **kw):
            return {}

        def deposer(self, video):
            return "https://cdn.example/v.mp4"

        def publier(self, account_id, platform, text, media_url, *, publication_id, scheduled_at, data, **kw):
            calls.update(account=account_id, platform=platform, text=text, data=data)
            return {"etat": "en_ligne", "post_id": "p1", "url": "https://tiktok.com/@x/video/1", "detail": "",
                    "raison": "", "http": 201}
    monkeypatch.setattr(zernio, "Espace", FauxEspace)
    with db.session() as s:
        acc = services.login_user(s, email="z@example.com", name="Z").account_id
        s.get(Account, acc).plan = "pro"
        services.upsert_connection(s, acc, "tiktok", "zacc1", "TT", {}, meta={"via": "zernio", "profile_id": "pr"})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="Titre", video_path="v.mp4",
                   variants={"titles": {"tiktok": ["Légende TikTok"]}, "hashtags": {"tiktok": ["#fyp", "#gaming"]}})
        s.add(sh)
        s.flush()
        services.approve(s, acc, sh.id)
        # Rien ne part sans post validé ; et TikTok ne se valide pas sans les accords du streamer.
        from voilaclip import posts
        with pytest.raises(services.Refused, match="post"):
            services.request_publication(s, acc, sh.id, "tiktok", None)
        brouillon = posts.ensure(s, sh, ["tiktok"], gateway=False)[0]
        assert any("TikTok" in ecart for ecart in posts.validate(s, brouillon)) and brouillon.status != "valide"
        post_valide(s, sh.id, "tiktok", caption="Légende TikTok")
        pub = services.request_publication(s, acc, sh.id, "tiktok", None)
        pub_id = pub.id
    job = jobs.claim("w")
    pipeline.publish(job.payload)
    assert calls["platform"] == "tiktok" and calls["account"] == "zacc1"
    assert calls["data"]["expressConsentGiven"] is True and "Légende TikTok" in calls["text"]
    with db.session() as s:
        pub = s.get(Publication, pub_id)
        assert pub.status == "published" and pub.url.startswith("https://tiktok.com")


def test_best_hour_learns_from_publications(env):
    from voilaclip import db, services, stats
    from voilaclip.models import Moment, Publication, Short, Source, now
    with db.session() as s:
        acc = services.login_user(s, email="b@example.com", name="B").account_id
        src = Source(account_id=acc, kind="upload", status="ready", duration=100)
        s.add(src)
        s.flush()
        assert stats.best_hour(s, acc, "youtube") == (18, 0)
        # un jour d'hiver : 11 h UTC = 12 h à Paris (l'été, ce serait 13 h : l'heure suit le fuseau de l'espace)
        base = now().replace(month=1, day=15, minute=0, second=0, microsecond=0)
        for i in range(10):
            m = Moment(account_id=acc, source_id=src.id, start=0, end=20, peak=5)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="published")
            s.add(sh)
            s.flush()
            hour = 11 if i % 2 else 20  # heure UTC : 12 h ou 21 h à Paris (+1)
            s.add(Publication(account_id=acc, short_id=sh.id, provider="youtube", status="published",
                              published_at=base.replace(hour=hour),
                              stats={"viewCount": "1000" if hour == 11 else "50", "updated": "x"}))
        s.flush()
        assert stats.best_hour(s, acc, "youtube") == (12, 0)
        d = stats.dashboard(s, acc)
        assert d["kpi"]["vues"] == 5 * 1000 + 5 * 50 and d["reseaux"]["youtube"]["publications"] == 10
