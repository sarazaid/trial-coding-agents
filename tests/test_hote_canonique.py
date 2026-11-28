"""Hôte canonique : les hôtes secondaires (ALT_HOSTS) renvoient vers BASE_URL."""
import pytest

WWW = {"Host": "www.voilaclip.fr"}
BETA = {"Host": "voilaclip.asphere-lab.fr"}


@pytest.fixture()
def prod(env, monkeypatch):
    """Le site réglé comme en production : https://voilaclip.fr et deux hôtes secondaires."""
    from fastapi.testclient import TestClient

    from voilaclip import config
    from voilaclip.web.app import create_app
    monkeypatch.setenv("BASE_URL", "https://voilaclip.fr")
    monkeypatch.setenv("ALT_HOSTS", "www.voilaclip.fr,voilaclip.asphere-lab.fr")
    config.reload_settings()
    with TestClient(create_app(), base_url="https://voilaclip.fr", follow_redirects=False) as c:
        yield c
    _back_to_test_settings(monkeypatch)


def _back_to_test_settings(monkeypatch):
    from voilaclip import config
    monkeypatch.setenv("BASE_URL", "http://testserver")
    monkeypatch.delenv("ALT_HOSTS", raising=False)
    config.reload_settings()


def test_settings_read_a_clean_list_that_never_holds_the_canonical_host(env, monkeypatch):
    from voilaclip import config
    assert config.settings.alt_hosts == ()  # vide par défaut
    monkeypatch.setenv("BASE_URL", "https://voilaclip.fr/")
    monkeypatch.setenv("ALT_HOSTS", " WWW.VoilaClip.fr , https://voilaclip.asphere-lab.fr/ ,, voilaclip.fr,"
                                    " www.voilaclip.fr:443, VOILACLIP.FR. ")
    assert config.reload_settings().alt_hosts == ("www.voilaclip.fr", "voilaclip.asphere-lab.fr")
    monkeypatch.setenv("ALT_HOSTS", "")
    assert config.reload_settings().alt_hosts == ()
    assert [config.host_name(v) for v in ("Example.COM:8443", "example.com.", "http://a.example/x?y", "[::1]:8000",
                                          "  web:8000 ", "")] == ["example.com", "example.com", "a.example",
                                                                 "[::1]", "web", ""]
    _back_to_test_settings(monkeypatch)


def test_without_secondary_hosts_every_host_is_served(client):
    for host in ("www.voilaclip.fr", "voilaclip.asphere-lab.fr", "testserver"):
        assert client.get("/tarifs", headers={"Host": host}, follow_redirects=False).status_code == 200


def test_get_and_head_on_a_secondary_host_redirect_to_the_same_page(prod):
    assert prod.get("/tarifs").status_code == 200  # l'hôte canonique sert le site
    for host in (WWW, BETA):
        r = prod.get("/en/pricing?utm_source=x&q=a%20b%2Fc&vide=", headers=host)
        assert r.status_code == 301
        assert r.headers["location"] == "https://voilaclip.fr/en/pricing?utm_source=x&q=a%20b%2Fc&vide="
    assert prod.get("/", headers=WWW).headers["location"] == "https://voilaclip.fr/"
    r = prod.head("/blog/caf%C3%A9-du-soir", headers=WWW)
    assert r.status_code == 301 and r.headers["location"] == "https://voilaclip.fr/blog/caf%C3%A9-du-soir"
    assert r.content == b""
    # Une page qui n'existe pas, une page de l'application, un fichier : tout part vers l'hôte canonique.
    for path in ("/nulle-part", "/app/reglages", "/static/css/app.css?v=2", "/l/abc123?s=live", "/sante/x"):
        r = prod.get(path, headers=BETA)
        assert r.status_code == 301 and r.headers["location"] == f"https://voilaclip.fr{path}", path
    # L'en-tête Host peut porter un port, des majuscules, un point final.
    for host in ("WWW.VoilaClip.FR", "www.voilaclip.fr:443", "www.voilaclip.fr."):
        assert prod.get("/tarifs", headers={"Host": host}).status_code == 301, host
    # La réponse garde les en-têtes de sécurité du site.
    r = prod.get("/tarifs", headers=WWW)
    assert r.headers["x-content-type-options"] == "nosniff" and "max-age" in r.headers["strict-transport-security"]


def test_other_methods_on_a_secondary_host_get_a_clear_400(prod):
    from voilaclip import db
    from voilaclip.models import ContactRequest
    form = {"name": "Jérémy", "email": "j@example.com", "message": "Une démo ?", "consent": "oui", "started": "0"}
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        r = prod.request(method, "/contact?depuis=/tarifs", headers={**WWW, "Origin": "https://www.voilaclip.fr"},
                         data=form)
        assert r.status_code == 400, method
        assert "hôte secondaire" in r.json()["erreur"] and r.json()["url"] == "https://voilaclip.fr/contact?depuis=/tarifs"
    with db.session() as s:
        assert s.query(ContactRequest).count() == 0  # rien n'a été traité
    # Le même envoi sur l'hôte canonique passe.
    r = prod.post("/contact", headers={"Origin": "https://voilaclip.fr"}, data=form)
    assert r.status_code == 303
    with db.session() as s:
        assert s.query(ContactRequest).count() == 1


def test_health_check_is_never_redirected(prod):
    for host in ("www.voilaclip.fr", "voilaclip.asphere-lab.fr", "voilaclip.fr", "web:8000", "10.0.1.7:8000"):
        r = prod.get("/sante", headers={"Host": host})
        assert r.status_code == 200 and r.json() == {"ok": True}, host
    assert prod.head("/sante", headers=WWW).status_code != 301


def test_the_host_header_decides_and_the_target_comes_from_base_url(prod):
    # Un client ne peut pas provoquer la redirection en écrivant X-Forwarded-Host…
    assert prod.get("/tarifs", headers={"X-Forwarded-Host": "www.voilaclip.fr"}).status_code == 200
    # … ni l'empêcher, ni en choisir la cible ou le schéma.
    r = prod.get("/tarifs", headers={**WWW, "X-Forwarded-Host": "evil.example", "X-Forwarded-Proto": "http",
                                     "Forwarded": "host=evil.example;proto=http"})
    assert r.status_code == 301 and r.headers["location"] == "https://voilaclip.fr/tarifs"
    r = prod.get("https://voilaclip.fr//evil.example/x", headers=WWW)
    assert r.status_code == 301 and r.headers["location"] == "https://voilaclip.fr//evil.example/x"
    # Un hôte ni canonique ni secondaire (nom interne du conteneur, adresse du réseau) est servi.
    for host in ("web:8000", "10.0.1.7:8000", "localhost"):
        assert prod.get("/tarifs", headers={"Host": host}).status_code == 200, host


def test_machine_calls_are_served_on_a_secondary_host(prod):
    """Twitch, Stripe ou un Stream Deck réglés sur l'ancienne adresse ne suivent pas une redirection."""
    assert prod.post("/api/markers", headers={**BETA, "Authorization": "Bearer faux"}).status_code == 401
    assert prod.post("/webhooks/twitch", headers=BETA, content=b"{}").status_code == 403
    assert prod.post("/api/admin/invitations", headers=BETA, json={"nom": "x"}).status_code == 401
    assert prod.post("/api/live/evenement", headers=BETA).status_code == 403
    # Le reste de l'API, lui, n'est servi que sur l'hôte canonique.
    assert prod.get("/api/sources", headers=BETA).status_code == 301
    assert prod.post("/api/uploads", headers=BETA, json={"filename": "a.mp4", "size": 1}).status_code == 400
