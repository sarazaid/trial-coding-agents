"""Socle du design : politique de sécurité du contenu, JSON-LD sûr, page 500, état des traitements."""
import dataclasses
import json
import re

from fastapi.testclient import TestClient

from tests.conftest import login

PAGES_PUBLIQUES = ("/", "/streamers-twitch", "/youtube-shorts", "/jeux", "/tarifs", "/contact", "/mentions-legales",
                   "/confidentialite", "/blog", "/connexion", "/page-introuvable")
PAGES_APPLICATION = ("/app", "/app/tableau-de-bord", "/app/calendrier", "/app/publications", "/app/liens",
                     "/app/connexions", "/app/reglages", "/app/abonnement")


def _sans_code_en_ligne(html: str, chemin: str) -> None:
    """Rien que la politique de sécurité du contenu bloquerait : ni script ni style en ligne, ni source tierce."""
    for balise in re.findall(r"<script\b[^>]*>", html):
        assert 'src="/static/js/' in balise or 'type="application/ld+json"' in balise, (chemin, balise)
    assert "<style" not in html, chemin
    assert not re.search(r"\son[a-z]+=", html), chemin  # onclick, onload…
    for adresse in re.findall(r'<(?:script|link|img|video|source|iframe)\b[^>]*?\s(?:src|href)="([^"]*)"', html):
        if 'rel="canonical"' in html and adresse.startswith("http://testserver"):
            continue  # adresse canonique et versions de langue : des liens, pas des ressources chargées
        assert adresse.startswith("/") and not adresse.startswith("//"), (chemin, adresse)


def test_politique_de_securite_du_contenu(client, monkeypatch):
    from voilaclip import storage
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    regles = dict(regle.strip().split(" ", 1) for regle in csp.split(";"))
    # Rangement « objet » (VC_TESTS_STOCKAGE=objet) : les vidéos se lisent aussi à l'adresse signée du stockage, son
    # seul hôte, en media-src seulement (les images restent relayées par nous) ; en « local », rien d'autre.
    origine = storage.origine_objets()
    assert bool(origine) == storage.objet() and (not origine or origine.startswith("https://"))
    assert regles["default-src"] == "'self'" and regles["script-src"] == "'self'" and regles["style-src"] == "'self'"
    assert regles["img-src"] == "'self' data: blob:"
    assert regles["media-src"] == "'self' data: blob:" + (f" {origine}" if origine else "")
    assert regles["object-src"] == "'none'" and regles["frame-ancestors"] == "'none'"
    assert "unsafe-inline" not in regles["script-src"] and "unsafe-eval" not in csp
    # aucune source tierce tant que la mesure d'audience n'est pas configurée (hors l'hôte du stockage, en media-src)
    assert "http" not in (csp.replace(f" {origine}", "") if origine else csp)
    assert "content-security-policy" in client.get("/api/sources").headers  # réponses d'erreur comprises

    # Mesure d'audience configurée : le script est servi par nous et parle à notre relais, donc la politique ne
    # s'ouvre à aucun autre hôte, et rien ne se charge avant le « oui » (détail : tests/test_site.py).
    from voilaclip import config
    from voilaclip.web.app import content_security_policy
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, openpanel_client_id="client-de-test", openpanel_api_url="https://mesure.example.org"))
    assert content_security_policy() == csp and "mesure.example.org" not in content_security_policy()
    html = client.get("/").text
    assert 'data-client="client-de-test"' in html and 'id="cookie" hidden' in html
    assert "data-cookies" in html and "mesure.example.org" not in html and "op1.js\"></script>" not in html
    _sans_code_en_ligne(html, "/")


def test_aucun_script_ni_style_en_ligne(client):
    for chemin in PAGES_PUBLIQUES:
        _sans_code_en_ligne(client.get(chemin).text, chemin)
    login(client)
    for chemin in PAGES_APPLICATION:
        r = client.get(chemin)
        assert r.status_code == 200, chemin
        _sans_code_en_ligne(r.text, chemin)
        assert '<body class="app">' in r.text and 'class="side__nav"' in r.text, chemin  # coque de l'application
    for nom in ("css/voilaclip.css", "js/site.js", "js/app.js", "js/upload.js", "js/ondes.js", "favicon.svg",
                "fonts/archivo-latin.woff2", "fonts/archivo-latin-ext.woff2", "fonts/chivo-mono-latin.woff2",
                "fonts/chivo-mono-latin-ext.woff2", "fonts/OFL-Archivo.txt", "fonts/OFL-ChivoMono.txt"):
        assert client.get(f"/static/{nom}").status_code == 200, nom
    css = client.get("/static/css/voilaclip.css").text
    assert "http://" not in css and "https://" not in css and "@import" not in css  # polices servies par nous
    assert "prefers-reduced-motion" in css


def test_jsonld_ne_peut_pas_fermer_la_balise():
    from voilaclip.web.deps import jsonld, templates
    piege = {"name": "</script><script>alert(1)</script>", "note": "a & b \u2028 c \u2029 d", "n": 3}
    sortie = str(jsonld(piege))
    assert "<" not in sortie and ">" not in sortie and "&" not in sortie
    assert "\u2028" not in sortie and "\u2029" not in sortie
    assert json.loads(sortie) == piege  # le JSON reste le même une fois lu
    assert json.loads(str(jsonld(json.dumps(piege)))) == piege  # du JSON déjà sérialisé passe aussi
    rendu = templates.env.from_string('<script type="application/ld+json">{{ d | jsonld }}</script>').render(d=piege)
    assert rendu.count("</script>") == 1 and '"n": 3' in rendu


def test_page_500_sobre(env, monkeypatch):
    from voilaclip import stats
    from voilaclip.web.app import create_app

    def panne(*args, **kwargs):
        raise RuntimeError("panne simulée avec un secret")

    monkeypatch.setattr(stats, "dashboard", panne)
    with TestClient(create_app(), base_url="http://testserver", raise_server_exceptions=False) as c:
        c.headers.update({"Origin": "http://testserver"})
        login(c)
        r = c.get("/app/tableau-de-bord")
        assert r.status_code == 500 and "Une erreur est survenue" in r.text
        assert "panne simulée" not in r.text and "Traceback" not in r.text  # rien de l'exception ne sort
        assert "content-security-policy" in r.headers and "noindex" in r.text
        _sans_code_en_ligne(r.text, "500")


def test_un_montage_en_echec_ne_fait_pas_recharger_la_page(client):
    """Le crochet de suivi n'est posé que sur un traitement EN COURS : ni sur une vidéo finie, ni sur un short
    en échec (sans vidéo), que la page rechargeait sans fin."""
    from scripts import captures, seed_demo
    from voilaclip import db

    with db.session() as s:
        seed_demo.seed(s, medias=False)
    login(client, seed_demo.NOM_DEMO)
    echec = client.get(captures.resoudre("/app/shorts/{short_echec}")).text
    assert "data-short-pending" not in echec and "échec" in echec
    accueil = client.get("/app").text
    etats = re.findall(r'data-source="[0-9a-f]+" data-etat="([a-z_]+)"', accueil)
    assert sorted(etats) == ["analyzing", "failed", "ready"]
    analyse = client.get(captures.resoudre("/app/sources/{source_analyse}")).text
    assert 'data-etat="analyzing"' in analyse and "data-progress" in analyse
    assert "data-source" not in client.get(captures.resoudre("/app/sources/{source}")).text


def test_etat_des_traitements(client):
    from voilaclip import db
    from voilaclip.models import Short, Source, User

    assert client.get("/api/etat").status_code == 401
    login(client, "Streamer A")
    with db.session() as s:
        compte = s.query(User).one().account_id
        en_cours = Source(account_id=compte, kind="upload", title="En cours", status="analyzing", progress=0.4)
        finie = Source(account_id=compte, kind="upload", title="Finie", status="ready", progress=1.0)
        s.add_all([en_cours, finie])
        s.flush()
        ids = (en_cours.id, finie.id)
    assert client.get("/api/etat").json() == {"sources": [], "shorts": []}
    etat = client.get(f"/api/etat?sources={ids[0]},{ids[1]},inconnu").json()
    assert {x["id"]: (x["status"], x["label"]) for x in etat["sources"]} == {
        ids[0]: ("analyzing", "analyse"), ids[1]: ("ready", "prêt")}
    # La page d'accueil marque chaque ligne de son état : le script ne suit que celles qui ne sont pas finies.
    accueil = client.get("/app").text
    assert f'data-source="{ids[0]}" data-etat="analyzing"' in accueil
    assert f'data-source="{ids[1]}" data-etat="ready"' in accueil
    # Un autre compte ne voit rien de ces vidéos.
    client.post("/auth/deconnexion")
    login(client, "Streamer B")
    assert client.get(f"/api/etat?sources={ids[0]},{ids[1]}").json() == {"sources": [], "shorts": []}
    with db.session() as s:
        assert s.query(Short).count() == 0


def test_coque_de_l_application_rubrique_et_administration():
    """La coque marque la rubrique du chemin, ou celle que la page impose ; « Administration » est réservée."""
    from types import SimpleNamespace

    from voilaclip.web.deps import templates

    def rendre(chemin: str, source: str, admin: bool = False) -> str:
        requete = SimpleNamespace(url=SimpleNamespace(path=chemin, query=""), session={}, state=SimpleNamespace())
        espace = SimpleNamespace(settings={}, name="La Tanière", plan="createur", trial_ends_at=None)
        membre = SimpleNamespace(account=espace, name="Kaz", email=None, is_admin=admin, password_hash=None,
                                 email_verified_at=None, twitch_id="t1", google_sub=None)
        return templates.env.from_string(source).render(request=requete, user=membre, lang="fr")

    page = '{% extends "app/_base.html" %}{% block content %}<p>contenu</p>{% endblock %}'
    html = rendre("/app/equipe", page)
    assert '<a href="/app/equipe" aria-current="page"' in html and html.count('aria-current="page"') == 2  # + mobile
    assert "La Tanière" in html and "Formule <b>Créateur</b>" in html and "<p>contenu</p>" in html
    assert 'href="/admin"' not in html and 'action="/auth/deconnexion"' in html and 'class="langue-app"' in html
    html = rendre("/admin/comptes", page, admin=True)
    assert '<a href="/admin" aria-current="page"' in html
    imposee = '{% extends "app/_base.html" %}{% set rubrique = "liens" %}{% block content %}{% endblock %}'
    assert '<a href="/app/liens" aria-current="page"' in rendre("/app/ailleurs", imposee)
    assert '<a href="/app/videos" aria-current="page"' in rendre("/app/shorts/abc", page)
