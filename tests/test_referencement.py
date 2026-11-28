"""Fichiers des moteurs (robots.txt, sitemap.xml, llms.txt, clé IndexNow), dates vraies, annonces IndexNow."""
import dataclasses
import json
import xml.etree.ElementTree as ET
from datetime import date

import pytest

from voilaclip import i18n

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "x": "http://www.w3.org/1999/xhtml"}


def _regler(monkeypatch, **valeurs):
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **valeurs))


def _plan(client) -> dict:
    r = client.get("/sitemap.xml")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    return {url.find("s:loc", NS).text: url for url in ET.fromstring(r.text).findall("s:url", NS)}


@pytest.fixture()
def registre():
    pages, unlisted = {name: dict(paths) for name, paths in i18n.PAGES.items()}, set(i18n._unlisted)
    yield
    i18n.PAGES.clear()
    i18n.PAGES.update(pages)
    i18n._unlisted.clear()
    i18n._unlisted.update(unlisted)


@pytest.fixture()
def manifeste(tmp_path, monkeypatch):
    """Un manifeste de dates à part, que le test écrit : `ecrire({page: {langue: {date, empreinte}}})`."""
    from voilaclip.web import site
    chemin = tmp_path / "lastmod.json"
    monkeypatch.setattr(site, "MANIFESTE", chemin)

    def ecrire(pages):
        chemin.write_text(json.dumps({"pages": pages}), encoding="utf-8")
        site._dates.cache_clear()

    site._dates.cache_clear()
    yield ecrire
    site._dates.cache_clear()


def _article(slug="monter-ses-lives-twitch-en-shorts", publie=True):
    from voilaclip import db
    from voilaclip.models import Article, now
    with db.session() as s:
        s.add(Article(slug=slug, title="Monter ses lives Twitch en shorts", description="d" * 150, body="## Un titre ?\nTexte.",
                      faq=[{"q": "Combien ?", "a": "Peu."}], status="published" if publie else "draft",
                      published_at=now() if publie else None))
    return slug


# ---------------------------------------------------------------- plan du site

def test_sitemap_lists_every_served_page_in_every_language(client):
    plan = _plan(client)
    attendu = sum(len(i18n.page_langs(name)) for name in i18n.sitemap_pages())
    assert len(plan) == attendu == 69           # 11 pages × 6 langues + 3 pages légales en français
    for adresse in plan:                        # chaque adresse du plan est une vraie page
        assert adresse.startswith("http://testserver/") or adresse == "http://testserver/"
        assert client.get(adresse).status_code == 200, adresse
    brut = client.get("/sitemap.xml").text
    assert "<priority>" not in brut and "<changefreq>" not in brut
    assert brut.count('hreflang="x-default"') == 66     # une par adresse traduite


def test_sitemap_follows_the_real_routes_not_the_registry(client, registre):
    from voilaclip.web import site
    i18n.register_page("fantome", {"fr": "/fantome"})          # déclarée, mais aucune route ne la sert
    assert "http://testserver/fantome" not in _plan(client)
    routes = [r for r in site.routes_a_plat(client.app.routes) if getattr(r, "name", "") != "tarifs:de"]
    assert len(routes) == len(site.routes_a_plat(client.app.routes)) - 1
    brut = site.sitemap_xml([], routes)
    assert "http://testserver/de/preise" not in brut and "http://testserver/es/precios</loc>" in brut
    assert 'hreflang="de" href="http://testserver/de/preise"' not in brut   # ni en version d'une autre langue
    assert set(site.pages_servies(client.app.routes)["tarifs"]) == set(i18n.LANGS)


def test_sitemap_lists_published_articles_with_their_true_dates(client):
    from voilaclip import db
    from voilaclip.models import Article, now
    slug = _article()
    _article("un-brouillon-jamais-publie-ici", publie=False)
    plan = _plan(client)
    jour = now().date().isoformat()
    assert plan[f"http://testserver/blog/{slug}"].find("s:lastmod", NS).text == jour
    assert plan["http://testserver/blog"].find("s:lastmod", NS).text == jour
    assert not any("un-brouillon" in adresse for adresse in plan) and len(plan) == 71
    with db.session() as s:
        s.query(Article).filter_by(slug=slug).one().status = "rejected"
    assert "http://testserver/blog" not in _plan(client)        # plus d'article : l'index sort du plan


def test_sitemap_failure_is_an_error_never_a_shorter_list(env, monkeypatch):
    from fastapi.testclient import TestClient

    from voilaclip import blog
    from voilaclip.web.app import create_app

    def panne(_s):
        raise RuntimeError("base injoignable")

    monkeypatch.setattr(blog, "published", panne)
    with TestClient(create_app(), base_url="http://testserver", raise_server_exceptions=False) as c:
        r = c.get("/sitemap.xml")
        assert r.status_code == 500 and "<urlset" not in r.text


# ---------------------------------------------------------------- lastmod

def test_lastmod_manifest_is_up_to_date_with_the_pages(env):
    """Une page a changé (gabarit ou textes) : relancer `python -m scripts.lastmod` avant de commiter."""
    from scripts import lastmod
    assert lastmod.ecarts() == []
    assert len(lastmod.pages()) == 69


def test_lastmod_comes_from_the_manifest_and_only_when_it_is_true(client, manifeste):
    from voilaclip.web import site
    vraie = site.empreinte("tarifs", "fr")[0]
    manifeste({"tarifs": {"fr": {"date": "2026-11-03", "empreinte": vraie},
                          "en": {"date": "2026-11-04", "empreinte": "perimee"}}})
    plan = _plan(client)
    assert plan["http://testserver/tarifs"].find("s:lastmod", NS).text == "2026-11-03"
    assert plan["http://testserver/en/pricing"].find("s:lastmod", NS) is None      # contenu changé depuis : pas de date
    assert plan["http://testserver/jeux"].find("s:lastmod", NS) is None            # page inconnue du manifeste
    assert site.lastmod("tarifs") == date(2026, 11, 3) and site.lastmod("tarifs", "en") is None


def test_lastmod_without_manifest_publishes_no_date(client, manifeste):
    assert "<lastmod>" not in client.get("/sitemap.xml").text


def test_page_fingerprint_follows_its_template_and_its_own_texts(env):
    from voilaclip.web import site
    empreinte, fichiers = site.empreinte("tarifs", "de")
    assert fichiers == ["voilaclip/web/templates/public/tarifs.html", "voilaclip/web/templates/public/_formules.html",
                        "voilaclip/web/templates/public/_suite.html", "voilaclip/web/locales/de.site.json"]

    def autre_texte(chemin):
        texte = site._lire(chemin)
        if chemin.endswith("de.site.json"):
            data = json.loads(texte)
            data["site"]["tarifs"]["h1"] += " !"
            return json.dumps(data)
        return texte

    def autre_page(chemin):
        texte = site._lire(chemin)
        if chemin.endswith("de.site.json"):
            data = json.loads(texte)
            data["site"]["jeux"]["h1"] += " !"
            return json.dumps(data, indent=4)
        return texte

    assert site.empreinte("tarifs", "de", autre_texte)[0] != empreinte
    assert site.empreinte("tarifs", "de", autre_page)[0] == empreinte      # le texte d'une autre page ne redate pas
    assert site.empreinte("tarifs", "de", lambda chemin: None)[0] != empreinte
    assert site.empreinte("page-d-un-autre-lot", "fr") == ("", [])


def test_lastmod_script_keeps_dates_until_the_content_changes(env, manifeste, monkeypatch):
    from scripts import lastmod
    from voilaclip.web import site
    vraie = site.empreinte("tarifs", "fr")[0]
    manifeste({"tarifs": {"fr": {"date": "2026-11-03", "empreinte": vraie},
                          "en": {"date": "2026-11-04", "empreinte": "perimee"}}})
    demandees = []

    def date_git(name, lang, aujourd_hui):
        demandees.append((name, lang))
        return date(2026, 11, 9)

    monkeypatch.setattr(lastmod, "date_git", date_git)
    resultat, redatees = lastmod.calculer()
    assert ("tarifs", "fr") not in demandees and ("tarifs", "en") in demandees
    assert resultat["pages"]["tarifs"]["fr"] == {"date": "2026-11-03", "empreinte": vraie}
    assert resultat["pages"]["tarifs"]["en"] == {"date": "2026-11-09", "empreinte": site.empreinte("tarifs", "en")[0]}
    assert len(redatees) == 68 and "tarifs (en) : 2026-11-09" in redatees
    assert "tarifs (en)" in lastmod.ecarts() and "tarifs (fr)" not in lastmod.ecarts()


# ---------------------------------------------------------------- robots.txt, llms.txt, clé IndexNow

def test_robots_is_closed_until_indexing_is_open(client, monkeypatch):
    assert client.get("/robots.txt").text == "User-agent: *\nDisallow: /\n"
    _regler(monkeypatch, indexing=True)
    ouvert = client.get("/robots.txt").text
    assert ouvert.startswith("User-agent: *\nAllow: /\n")
    fermes = [ligne.split(": ", 1)[1] for ligne in ouvert.splitlines() if ligne.startswith("Disallow: ")]
    for chemin in ("/app", "/admin", "/auth", "/api", "/p/", "/invitation", "/connexion", "/inscription",
                   "/mot-de-passe"):
        assert chemin in fermes, chemin
    assert ouvert.rstrip().endswith("Sitemap: http://testserver/sitemap.xml")
    assert "/" not in fermes and "" not in fermes
    # Aucune page du plan n'est fermée par l'une de ces lignes (« /p » aurait fermé /pt et /pricing).
    for adresse in _plan(client):
        chemin = adresse.removeprefix("http://testserver") or "/"
        assert not any(chemin.startswith(prefixe) for prefixe in fermes), chemin


def test_llms_txt_presents_the_product_the_offers_the_prices_and_the_company(client):
    from voilaclip import billing
    from voilaclip.web import site
    slug = _article()
    _article("un-brouillon-jamais-publie-ici", publie=False)
    r = client.get("/llms.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    texte = r.text
    assert texte.startswith("# VoilaClip\n\n> ") and "Pour qui :" in texte
    for page in site.offres("fr"):                                   # toutes les pages d'offre, en français
        assert f"](http://testserver{page.path}) : " in texte, page.path
    assert len(site.offres("fr")) == 9 and "(http://testserver/contact)" in texte
    assert "## Tarifs" in texte
    for plan in billing.PLANS.values():
        assert f": {plan.price_eur} € (" in texte
    for lang in ("en", "es", "de", "it", "pt"):                      # chaque langue : présentation, offres, prix
        assert f"](http://testserver/{lang}) : " in texte
        assert f"## {i18n.LANG_NAMES[lang]} ({lang})" in texte
        for page in site.offres(lang):
            assert f"](http://testserver{page.path}) : " in texte, page.path
        assert f"](http://testserver{i18n.page_url('contact', lang)})" in texte
        assert f"- {i18n.t('site.tarifs.f2.nom', lang)} : " in texte
    assert "](http://testserver/en/pricing) : " in texte and "](http://testserver/conditions)" in texte
    assert f"](http://testserver/blog/{slug}) : " in texte and "un-brouillon" not in texte
    assert "## Entreprise" in texte and "SIREN 907 876 957" in texte
    assert "Moyeuvre-Grande (Moselle, Grand Est) — siège" in texte and "907 876 957 00016" in texte
    assert "Palaiseau (Essonne, Île-de-France)" in texte and "907 876 957 00024" in texte
    bas = texte.lower()
    for mot in ("openai", "gpt", "whisper", "zernio", "scaleway", "@", "téléphone", "\xa0"):
        assert mot not in bas, mot


def test_indexnow_key_file_is_served_at_the_root(client, monkeypatch):
    assert client.get("/0123456789abcdef0123456789abcdef.txt").status_code == 404     # sans clé : rien
    _regler(monkeypatch, indexnow_key="0123456789abcdef0123456789abcdef")
    r = client.get("/0123456789abcdef0123456789abcdef.txt")
    assert r.status_code == 200 and r.text == "0123456789abcdef0123456789abcdef"
    assert r.headers["content-type"].startswith("text/plain")
    assert client.get("/autre.txt").status_code == 404
