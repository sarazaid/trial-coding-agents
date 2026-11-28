"""Langues : dictionnaires, pages publiques traduites, langue d'une requête, points d'accroche des lots."""
import json
import logging
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import login

from voilaclip import i18n

ROOT = Path(__file__).resolve().parent.parent
SITEMAP = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "x": "http://www.w3.org/1999/xhtml"}


@pytest.fixture()
def locales(tmp_path):
    """Dictionnaires d'essai à la place de ceux du produit, le temps d'un test."""
    real = i18n.LOCALES_DIR
    folder = tmp_path / "locales"
    folder.mkdir()

    def write(name, data):
        (folder / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        i18n.reload(folder)

    yield write
    i18n.reload(real)


@pytest.fixture()
def registre():
    """Rend le registre des pages comme il était."""
    pages, unlisted = {name: dict(paths) for name, paths in i18n.PAGES.items()}, set(i18n._unlisted)
    yield
    i18n.PAGES.clear()
    i18n.PAGES.update(pages)
    i18n._unlisted.clear()
    i18n._unlisted.update(unlisted)


class FakeRequest:
    def __init__(self, path="/", cookies=None, headers=None, **state):
        self.url = SimpleNamespace(path=path)
        self.cookies = cookies or {}
        self.headers = headers or {}
        self.state = SimpleNamespace(**state)


# ---------------------------------------------------------------- dictionnaires

def test_t_falls_back_to_english_then_french_then_the_key(locales, caplog):
    locales("fr.json", {"commun": {"a": "A fr", "b": "B fr", "c": "C fr {nom}"}, "app": {"x": "X fr"},
                        "admin": {"y": "Y fr"}})
    locales("en.json", {"commun": {"a": "A en", "b": "B en", "d": "D en"}, "app": {"x": "X en"}})
    locales("es.json", {"commun": {"a": "A es", "d": "  "}})
    assert i18n.t("commun.a", "es") == "A es"
    assert i18n.t("commun.a") == "A fr" and i18n.t("commun.a", "xx") == "A fr" and i18n.t("commun.a", None) == "A fr"
    with caplog.at_level(logging.WARNING, logger="voilaclip.i18n"):
        for _ in range(3):  # trois appels, un seul avertissement par clé manquante
            assert i18n.t("commun.b", "es") == "B en"
            assert i18n.t("commun.c", "es", nom="Léa") == "C fr Léa"
            assert i18n.t("commun.absente", "es") == "commun.absente"
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 3, messages
    assert any("commun.b" in m and "« es »" in m and "« en »" in m for m in messages)
    assert any("commun.absente" in m and "telle quelle" in m for m in messages)
    assert i18n.t("commun.d", "es") == "D en"  # une valeur laissée vide compte pour absente
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="voilaclip.i18n"):
        # Replis prévus : l'administration n'existe qu'en français ; l'application, dans les langues d'APP_LANGS.
        assert i18n.t("app.x", "es") == "X en" and i18n.t("admin.y", "en") == "Y fr"
    # Le repli d'« app.x » en espagnol n'est signalé que si l'espagnol est une langue complète de l'application.
    assert len(caplog.records) == (1 if "es" in i18n.APP_LANGS else 0)


def test_t_formats_named_parameters_without_evaluating_anything(locales):
    locales("fr.json", {"commun": {
        "bonjour": "Bonjour {prenom}, {n} shorts", "accolades": "Un {{mot}} entre accolades",
        "piege": "{compte.secret}", "indice": "{0} et {liste[0]}", "casse": "50 % de { rabais",
        "prix": "{prix:.2f} €", "lien_html": '<a href="{url}">{nom}</a>'}})
    assert i18n.t("commun.bonjour", prenom="Léa", n=3) == "Bonjour Léa, 3 shorts"
    assert i18n.t("commun.bonjour", prenom="Léa") == "Bonjour Léa, {n} shorts"  # oubli visible, page intacte
    assert i18n.t("commun.accolades") == "Un {mot} entre accolades"
    assert i18n.t("commun.piege", compte=SimpleNamespace(secret="s3cret")) == "{compte.secret}"
    assert i18n.t("commun.indice", liste=["x"]) == "{0} et {liste[0]}"
    assert i18n.t("commun.casse") == "50 % de { rabais"
    assert i18n.t("commun.prix", prix=19) == "19.00 €" and i18n.t("commun.prix") == "{prix:.2f} €"
    # Texte ordinaire : rendu tel quel (Jinja l'échappe). Clé « _html » : HTML sûr, paramètres échappés.
    assert i18n.t("commun.bonjour", prenom="<b>", n=1) == "Bonjour <b>, 1 shorts"
    html = i18n.t("commun.lien_html", url="/x?a=1&b=2", nom="<b>Léa</b>")
    assert html == '<a href="/x?a=1&amp;b=2">&lt;b&gt;Léa&lt;/b&gt;</a>' and hasattr(html, "__html__")


def test_tn_picks_the_plural_form(locales):
    locales("fr.json", {"app": {"shorts": {"zero": "Aucun short", "un": "{n} short", "autres": "{n} shorts"},
                                "heures": {"un": "{n} heure de {quoi}", "autres": "{n} heures de {quoi}"},
                                "seul": "Texte seul {n}"}})
    locales("en.json", {"app": {"shorts": {"un": "{n} short", "autres": "{n} shorts"},
                                "heures": {"un": "{n} hour of {quoi}", "autres": "{n} hours of {quoi}"}}})
    assert [i18n.tn("app.shorts", n) for n in (0, 1, 2, 30)] == ["Aucun short", "1 short", "2 shorts", "30 shorts"]
    # En français, tout ce qui est sous 2 est au singulier ; ailleurs, seulement 1.
    assert [i18n.tn("app.heures", n, quoi="live") for n in (0, 1, 1.5, 2)] == [
        "0 heure de live", "1 heure de live", "1.5 heure de live", "2 heures de live"]
    assert [i18n.tn("app.heures", n, "en", quoi="live") for n in (0, 1, 1.5, 2)] == [
        "0 hours of live", "1 hour of live", "1.5 hours of live", "2 hours of live"]
    assert i18n.tn("app.shorts", 0, "en") == "0 shorts"            # « zero » est facultative
    assert i18n.tn("app.shorts", 3, "de") == "3 shorts"            # repli sur l'anglais
    assert i18n.tn("app.seul", 4) == "Texte seul 4" and i18n.tn("app.absente", 4) == "app.absente"
    assert i18n.t("app.shorts") == "{n} shorts"                    # appelée sans nombre : la forme générale


def test_lot_files_extend_the_common_dictionary(locales):
    locales("fr.json", {"commun": {"a": "A"}})
    locales("fr.equipe.json", {"app": {"equipe": {"titre": "Mon équipe"}}, "commun": {"a": "doublon"}})
    locales("nl.json", {"commun": {"a": "A"}})
    assert i18n.t("app.equipe.titre") == "Mon équipe" and i18n.t("commun.a") == "A"
    _found, problems = i18n.read_catalogs()
    assert any("fr.equipe.json" in p and "existe déjà dans fr.json" in p for p in problems)
    assert any("nl.json" in p and "inattendu" in p for p in problems)


def test_real_dictionaries_cover_the_six_languages():
    assert i18n.LANGS == ("fr", "en", "es", "de", "it", "pt")
    # L'application connectée doit être complète dans les six langues, comme le site public.
    assert i18n.APP_LANGS == i18n.LANGS
    assert i18n.NAMESPACES["app"] == i18n.APP_LANGS
    assert i18n.DEFAULT_LANG == "fr" and set(i18n.LANG_NAMES) == set(i18n.OG_LOCALES) == set(i18n.LANGS)
    assert [i18n.LANG_NAMES[code] for code in i18n.LANGS] == [
        "Français", "English", "Español", "Deutsch", "Italiano", "Português"]
    for lang in i18n.LANGS:
        assert (i18n.LOCALES_DIR / f"{lang}.json").is_file()
        assert i18n.catalogs()[lang]["commun.langues.titre"].strip()
    assert [i18n.t("commun.langues.titre", lang) for lang in i18n.LANGS] == [
        "Langues", "Languages", "Idiomas", "Sprachen", "Lingue", "Idiomas"]
    assert i18n.t("site.tarifs.titre", "en", marque="VoilaClip") == "Pricing — VoilaClip"
    assert i18n.read_catalogs()[1] == []


# ---------------------------------------------------------------- pages publiques

def test_page_urls_carry_translated_slugs_and_the_language_prefix(env):
    assert i18n.PAGES["tarifs"] == {"fr": "/tarifs", "en": "/pricing", "es": "/precios", "de": "/preise",
                                    "it": "/prezzi", "pt": "/precos"}
    assert [i18n.page_url("tarifs", lang) for lang in i18n.LANGS] == [
        "/tarifs", "/en/pricing", "/es/precios", "/de/preise", "/it/prezzi", "/pt/precos"]
    assert i18n.page_url("tarifs") == "/tarifs" and i18n.page_url("accueil") == "/"
    assert i18n.page_path("tarifs", "pt") == "/pt/precos" and i18n.page_path("article") == "/blog/{slug}"
    assert i18n.page_params("article") == ("slug",) and i18n.page_params("tarifs") == ()
    assert i18n.absolute("tarifs", "de") == "http://testserver/de/preise"
    assert i18n.absolute("accueil") == "http://testserver/"
    # Une page qui n'existe qu'en français garde son adresse française, quelle que soit la langue.
    assert i18n.page_langs("mentions-legales") == ("fr",)
    assert i18n.page_url("mentions-legales", "en") == "/mentions-legales"
    with pytest.raises(KeyError):
        i18n.page_path("mentions-legales", "en")
    assert i18n.page_url("article", slug="mon article/1") == "/blog/mon%20article%2F1"
    with pytest.raises(KeyError):
        i18n.page_url("article")
    with pytest.raises(TypeError):
        i18n.page_url("tarifs", "fr", slug="x")
    with pytest.raises(KeyError):
        i18n.page_url("page-inconnue")
    assert i18n.alternates("tarifs") == [
        ("fr", "http://testserver/tarifs"), ("en", "http://testserver/en/pricing"),
        ("es", "http://testserver/es/precios"), ("de", "http://testserver/de/preise"),
        ("it", "http://testserver/it/prezzi"), ("pt", "http://testserver/pt/precos"),
        ("x-default", "http://testserver/tarifs")]
    assert i18n.alternates("mentions-legales") == [("fr", "http://testserver/mentions-legales"),
                                                    ("x-default", "http://testserver/mentions-legales")]
    assert i18n.alternates("article", slug="a") == [("fr", "http://testserver/blog/a"),
                                                    ("x-default", "http://testserver/blog/a")]


def test_register_page_validates_and_merges(env, registre):
    i18n.register_page("essai", {"fr": "/essai", "en": "/trial"})
    i18n.register_page("essai", {"de": "/test"})       # ajoute une langue
    i18n.register_page("essai", {"fr": "/essai"})      # redire la même chose : sans effet
    assert i18n.PAGES["essai"] == {"fr": "/essai", "en": "/trial", "de": "/test"}
    assert i18n.page_langs("essai") == ("fr", "en", "de")
    assert i18n.page_url("essai", "es") == "/en/trial"  # langue la plus proche : l'anglais
    i18n.register_page("accueil", {"en": "/"})
    assert i18n.page_url("accueil", "en") == "/en" and i18n.absolute("accueil", "en") == "http://testserver/en"
    i18n.register_page("anglaise", {"en": "/only"})
    assert i18n.alternates("anglaise") == [("en", "http://testserver/en/only"),
                                           ("x-default", "http://testserver/en/only")]
    assert i18n.page_url("anglaise", "fr") == "/en/only"
    refused = (("Essai", {"fr": "/x"}), ("x", {}), ("x", {"nl": "/x"}), ("x", {"fr": "x"}), ("x", {"fr": "/x/"}),
               ("x", {"fr": "/X"}), ("x", {"fr": "/a b"}), ("x", {"fr": "/a//b"}), ("x", {"fr": "/en/x"}),
               ("x", {"fr": "/de"}), ("x", {"fr": "/tarifs"}), ("x", {"en": "/pricing"}), ("essai", {"fr": "/autre"}),
               ("x", {"fr": "/a/{id}", "en": "/a/{slug}"}), ("x", {"fr": "/a?b=1"}))
    for nom, chemins in refused:
        with pytest.raises(ValueError):
            i18n.register_page(nom, chemins)
    assert "x" not in i18n.PAGES
    i18n.register_page("cachee", {"fr": "/cachee"}, sitemap=False)
    i18n.register_page("fiche", {"fr": "/fiche/{slug}", "en": "/sheet/{slug}"})
    listed = i18n.sitemap_pages()
    assert listed[:2] == ["accueil", "streamers-twitch"] and "essai" in listed
    assert not {"cachee", "fiche", "blog", "article"} & set(listed)


def test_pages_asked_outside_the_site_load_the_modules_that_declare_them(monkeypatch):
    """Le worker demande l'adresse d'une page d'un lot sans avoir importé le site."""
    imported = []
    monkeypatch.setattr(i18n, "_modules_loaded", False)
    monkeypatch.setattr(i18n, "importlib", SimpleNamespace(import_module=imported.append))
    with pytest.raises(KeyError):
        i18n.page_url("page-d-un-lot")
    assert tuple(imported) == i18n.PAGE_MODULES
    with pytest.raises(KeyError):
        i18n.page_url("page-d-un-lot")
    assert len(imported) == len(i18n.PAGE_MODULES)  # une seule fois par processus
    from voilaclip.web import app
    assert all(hasattr(app, name.rsplit(".", 1)[1]) for name in i18n.PAGE_MODULES)


# ---------------------------------------------------------------- langue d'une requête

def test_lang_of_follows_the_url_of_a_public_page_and_the_person_elsewhere():
    ask = FakeRequest
    # Page publique déclarée : la langue de son URL, quoi que dise le navigateur.
    assert i18n.lang_of(ask("/tarifs", lang="fr", cookies={"vc_lang": "en"}, headers={"accept-language": "en"})) == "fr"
    assert i18n.lang_of(ask("/de/preise", lang="de")) == "de"
    # Chemin sous un préfixe de langue (page d'erreur comprise).
    assert i18n.lang_of(ask("/es/inconnue", headers={"accept-language": "fr"})) == "es"
    assert i18n.lang_of(ask("/pt")) == "pt"
    assert i18n.path_lang("/enquete") is None and i18n.path_lang("/fr/x") is None and i18n.path_lang("/") is None
    # Ailleurs : la personne. Compte, puis cookie, puis navigateur, puis français.
    assert i18n.lang_of(ask("/app")) == "fr"
    assert i18n.lang_of(ask("/app", headers={"accept-language": "en-GB,en;q=0.9,fr;q=0.8"})) == "en"
    assert i18n.lang_of(ask("/app", headers={"accept-language": "fr-CA,en;q=0.9"})) == "fr"
    assert i18n.lang_of(ask("/app", headers={"accept-language": "en;q=0.2, fr;q=0.9"})) == "fr"
    assert i18n.lang_of(ask("/app", headers={"accept-language": "en;q=0, fr;q=0.1"})) == "fr"
    assert i18n.lang_of(ask("/app", headers={"accept-language": "*"})) == "fr"
    assert i18n.lang_of(ask("/app", headers={"accept-language": ";;q=x,, ,"})) == "fr"
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "en"}, headers={"accept-language": "fr"})) == "en"
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "zz"}, headers={"accept-language": "en"})) == "en"
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "en"}, user_lang="fr")) == "fr"
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "en"}, user_lang=None)) == "en"
    # Une langue CHOISIE (compte, cookie) est servie telle quelle, l'une des six : ce qui n'est pas encore
    # traduit dans l'application retombe sur l'anglais clé par clé (`t()`).
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "it"})) == "it"
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "fr"}, user_lang="de")) == "de"
    assert i18n.lang_of(ask("/app", cookies={"vc_lang": "pt"}, headers={"accept-language": "fr"})) == "pt"
    assert [i18n.lang_of(ask("/app", user_lang=code)) for code in i18n.LANGS] == list(i18n.LANGS)
    # Sans choix, le navigateur n'est suivi que là où l'application est complète (`APP_LANGS`) : ailleurs,
    # l'anglais. Ces attentes tiennent que `APP_LANGS` vaille (fr, en) ou les six.
    def complete(code: str) -> str:
        return code if code in i18n.APP_LANGS else "en"

    assert i18n.lang_of(ask("/app", headers={"accept-language": "es-ES,es;q=0.9"})) == complete("es")
    assert i18n.lang_of(ask("/app", headers={"accept-language": "de"})) == complete("de")
    assert i18n.lang_of(ask("/app", headers={"accept-language": "ja"})) == "en"
    assert i18n.lang_of(ask("/app", headers={"accept-language": "es,fr;q=0.5"})) == ("es" if "es" in i18n.APP_LANGS
                                                                                     else "fr")
    assert [i18n.app_lang(code) for code in ("fr", "en", "es", "pt", None, "zz")] == [
        "fr", "en", complete("es"), complete("pt"), "fr", "fr"]


# ---------------------------------------------------------------- site

def test_pricing_page_is_served_in_six_languages(client):
    expected = {"fr": ("/tarifs", "Tarifs"), "en": ("/en/pricing", "Pricing"), "es": ("/es/precios", "Precios"),
                "de": ("/de/preise", "Preise"), "it": ("/it/prezzi", "Prezzi"), "pt": ("/pt/precos", "Preços")}
    for lang, (path, word) in expected.items():
        r = client.get(path)
        assert r.status_code == 200, path
        html = r.text
        assert f'<html lang="{lang}">' in html
        assert f"<title>{word} — VoilaClip</title>" in html and f"<h1>{word}</h1>" in html
        assert f'<meta name="description" content="{i18n.t("site.tarifs.description", lang)}">' in html
        assert i18n.t("site.tarifs.accroche", lang) in html.replace("&#39;", "'")
        assert html.count('rel="canonical"') == 1
        assert f'<link rel="canonical" href="http://testserver{path}">' in html
        assert html.count('rel="alternate"') == 7
        for code, url in i18n.alternates("tarifs"):
            assert f'<link rel="alternate" hreflang="{code}" href="{url}">' in html
        assert f'<meta property="og:url" content="http://testserver{path}">' in html
        assert f'<meta property="og:locale" content="{i18n.OG_LOCALES[lang]}">' in html
        assert f'"url": "http://testserver{path}"' in html
        assert ('"inLanguage": "fr-FR"}, {"@type": "WebSite"' in html) == (lang == "fr")
        # Menu de langues : un lien par langue, celle de la page marquée.
        assert html.count('<li class="langue') == 6 and html.count('aria-current="page"') == 1
        assert (f'<li class="langue langue-courante"><a href="http://testserver{path}" hreflang="{lang}" '
                f'lang="{lang}" aria-current="page">{i18n.LANG_NAMES[lang]}</a></li>') in html
        assert f'<nav class="langues" aria-label="{i18n.t("commun.langues.titre", lang)}">' in html
    assert '<li class="langue"><a href="http://testserver/de/preise" hreflang="de" lang="de">Deutsch</a></li>' in \
        client.get("/tarifs").text
    assert client.get("/en/tarifs").status_code == 404 and client.get("/pricing").status_code == 404


def test_single_language_pages_keep_their_canonical_and_announce_no_alternate(client):
    from voilaclip.web import site
    client.cookies.set("vc_lang", "en")
    for page in site.pages():
        html = client.get(page.path, headers={"Accept-Language": "en"}).text
        assert '<html lang="fr">' in html, page.path  # l'URL décide, ni le cookie ni le navigateur
        assert html.count('rel="canonical"') == 1
        assert f'<link rel="canonical" href="http://testserver{page.path}">' in html
        assert '<meta property="og:locale" content="fr_FR">' in html
        if len(i18n.page_langs(page.name)) == 1:
            assert 'rel="alternate"' not in html and 'class="langues"' not in html
    # Les pages légales n'existent qu'en français ; toutes les autres sont déclarées dans les six langues.
    seules = [p.name for p in site.pages() if len(i18n.page_langs(p.name)) == 1]
    assert seules == ["mentions-legales", "confidentialite", "conditions"]
    assert [p.name for p in site.pages("en")] == [p.name for p in site.pages() if p.name not in seules]
    assert site.page_named("tarifs", "en").path == "/en/pricing" and site.page_named("jeux", "en").path == "/en/games"
    assert site.page_named("mentions-legales", "en") is None and site.page_named("jeux").path == "/jeux"
    for path in ("/en/jeux", "/de/contact", "/fr/tarifs", "/en/mentions-legales", "/en/blog"):
        assert client.get(path).status_code == 404, path
    html = client.get("/blog").text
    assert '<html lang="fr">' in html and '<link rel="canonical" href="http://testserver/blog">' in html


def test_error_pages_speak_the_language_of_their_url_and_have_no_canonical(client):
    r = client.get("/en/rien-ici")
    assert r.status_code == 404 and '<html lang="en">' in r.text
    r = client.get("/rien-ici", headers={"Accept-Language": "de"})
    # La personne : sans choix, son navigateur n'est suivi que parmi les langues complètes de l'application.
    devinee = "de" if "de" in i18n.APP_LANGS else "en"
    assert r.status_code == 404 and f'<html lang="{devinee}">' in r.text
    r = client.get("/blog/article-inconnu", headers={"Accept-Language": "en"})  # page déclarée, article absent
    assert r.status_code == 404 and '<html lang="fr">' in r.text
    for path in ("/en/rien-ici", "/blog/article-inconnu"):
        html = client.get(path).text
        assert 'rel="canonical"' not in html and 'rel="alternate"' not in html and 'class="langues"' not in html
        assert '<meta name="robots" content="noindex">' in html


def test_sitemap_lists_every_localized_url_with_its_alternates(client):
    from voilaclip.web import site
    root = ET.fromstring(client.get("/sitemap.xml").text)
    urls = {url.find("s:loc", SITEMAP).text: url for url in root.findall("s:url", SITEMAP)}
    assert len(urls) == len(root.findall("s:url", SITEMAP)) == sum(
        len(i18n.page_langs(name)) for name in i18n.sitemap_pages())
    assert all(f"http://testserver{page.path}" in urls for page in site.pages())
    for lang in i18n.LANGS:
        links = urls[i18n.absolute("tarifs", lang)].findall("x:link", SITEMAP)
        assert [(link.get("hreflang"), link.get("href")) for link in links] == i18n.alternates("tarifs")
        assert all(link.get("rel") == "alternate" for link in links)
    assert urls["http://testserver/mentions-legales"].findall("x:link", SITEMAP) == []
    assert "http://testserver/blog" not in urls and not any("{" in loc for loc in urls)


def test_sitemap_rows_serve_dated_and_parameterized_pages(env, registre):
    from datetime import date

    from voilaclip.web import site
    assert site.sitemap_rows("article", date(2026, 11, 14), slug="mon-article") == (
        "<url><loc>http://testserver/blog/mon-article</loc><lastmod>2026-11-14</lastmod></url>")
    assert site.sitemap_rows("mentions-legales") == "<url><loc>http://testserver/mentions-legales</loc></url>"
    i18n.register_page("fiche", {"fr": "/fiche/{slug}", "en": "/sheet/{slug}"})
    rows = ET.fromstring(f'<urlset xmlns="{SITEMAP["s"]}" xmlns:xhtml="{SITEMAP["x"]}">'
                         + site.sitemap_rows("fiche", date(2026, 11, 14), slug="a&b") + "</urlset>")
    assert [url.find("s:loc", SITEMAP).text for url in rows] == [
        "http://testserver/fiche/a%26b", "http://testserver/en/sheet/a%26b"]
    for url in rows:
        assert [child.tag.rsplit("}", 1)[1] for child in url] == ["loc", "lastmod", "link", "link", "link"]
        assert [(link.get("hreflang"), link.get("href")) for link in url.findall("x:link", SITEMAP)] == [
            ("fr", "http://testserver/fiche/a%26b"), ("en", "http://testserver/en/sheet/a%26b"),
            ("x-default", "http://testserver/fiche/a%26b")]


def test_public_page_declares_each_language_and_marks_the_request(env, registre):
    from fastapi import APIRouter, FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from voilaclip.web.langue import public_page

    router = APIRouter()

    def fiche(request: Request, slug: str):
        return {"lang": request.state.lang, "page": request.state.page, "slug": slug,
                "lang_of": i18n.lang_of(request)}

    assert public_page(router, "fiche", fiche, response_class=JSONResponse,
                       paths={"fr": "/fiche/{slug}", "en": "/sheet/{slug}", "de": "/blatt/{slug}"}) is fiche

    @public_page(router, "seule", paths={"fr": "/seule", "en": "/alone"}, langs=("fr",), sitemap=False,
                 response_class=JSONResponse)
    def seule(request: Request):
        return {"lang": request.state.lang, "page": request.state.page}

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    assert c.get("/fiche/abc").json() == {"lang": "fr", "page": "fiche", "slug": "abc", "lang_of": "fr"}
    assert c.get("/en/sheet/abc", headers={"Accept-Language": "fr"}).json() == {
        "lang": "en", "page": "fiche", "slug": "abc", "lang_of": "en"}
    assert c.get("/de/blatt/x").json()["lang"] == "de"
    assert c.get("/es/fiche/abc").status_code == 404 and c.get("/sheet/abc").status_code == 404
    assert c.post("/fiche/abc").status_code == 405
    # `langs` confie les autres langues à un autre gestionnaire ; le décorateur rend la fonction.
    assert seule.__name__ == "seule" and c.get("/seule").json() == {"lang": "fr", "page": "seule"}
    assert c.get("/en/alone").status_code == 404
    assert "seule" not in i18n.sitemap_pages() and "fiche" not in i18n.sitemap_pages()
    assert {route.name for route in router.routes} == {"fiche:fr", "fiche:en", "fiche:de", "seule:fr"}
    with pytest.raises(KeyError):
        public_page(router, "jamais-declaree", fiche)
    with pytest.raises(ValueError):
        public_page(APIRouter(prefix="/x"), "tarifs", fiche)
    with pytest.raises(ValueError):
        public_page(router, "mentions-legales", fiche, langs=("en",))


def test_templates_translate_with_a_request_or_with_a_given_language(env):
    from starlette.requests import Request

    from voilaclip.web.deps import templates
    source = ('{{ lang }}|{{ t("commun.langues.titre") }}|{{ t("commun.langues.titre", "it") }}|'
              '{{ tn("commun.langues.titre", 2) }}|{{ page_url("tarifs") }}|{{ page_url("tarifs", "pt") }}|'
              '{{ alternates() | length }}|{{ alternates("mentions-legales") | length }}|{{ LANGS | join(",") }}|'
              '{{ APP_LANGS | join(",") }}|{{ LANG_NAMES[lang] }}|{{ OG_LOCALES[lang] }}')
    template = templates.env.from_string(source)
    rest = "fr,en,es,de,it,pt|" + ",".join(i18n.APP_LANGS)
    # Sans requête (e-mail) : la langue donnée au rendu, le français par défaut.
    assert template.render(lang="de") == f"de|Sprachen|Lingue|Sprachen|/de/preise|/pt/precos|0|2|{rest}|Deutsch|de_DE"
    assert template.render() == f"fr|Langues|Lingue|Langues|/tarifs|/pt/precos|0|2|{rest}|Français|fr_FR"
    assert template.render(lang="zz").startswith("zz|Langues|")
    # Avec une requête : sa langue, même si le rendu ne passe pas par TemplateResponse.
    scope = {"type": "http", "method": "GET", "path": "/app/liens", "query_string": b"tri=clics", "scheme": "http",
             "server": ("testserver", 80), "headers": [(b"accept-language", b"en")], "state": {}}
    assert template.render(request=Request(scope)).split("|")[1:5] == [
        "Languages", "Lingue", "Languages", "/en/pricing"]
    # Le choix de la langue dans l'application : un bouton pour chacune des SIX langues (le menu du site
    # public), le nom de la langue dans sa langue, celle en cours marquée, retour sur la page en cours.
    html = templates.TemplateResponse(Request(scope), "_langue_app.html").body.decode()
    assert '<form class="langue-app" method="post" action="/langue">' in html
    assert '<input type="hidden" name="suite" value="/app/liens?tri=clics">' in html
    assert '<legend class="langue-app-titre">Interface language</legend>' in html
    for code in i18n.LANGS:
        assert (f'<button class="langue-app-bouton" type="submit" name="langue" value="{code}" lang="{code}" '
                f'title="{i18n.LANG_NAMES[code]}" aria-pressed="{"true" if code == "en" else "false"}">'
                f'{i18n.LANG_NAMES[code]}</button>') in html
    assert html.count("<button") == len(i18n.LANGS) == 6 and html.count('aria-pressed="true"') == 1
    # Une page publique déclarée : ses versions de langue, sans argument.
    scope = {**scope, "path": "/en/pricing", "state": {"lang": "en", "page": "tarifs"},
             "path_params": {"autre": "ignoré"}}
    assert templates.env.from_string("{{ alternates() | length }}").render(request=Request(scope)) == "7"


# ---------------------------------------------------------------- choix de la langue

def test_language_choice_sets_the_cookie_and_the_account_then_returns_to_the_page(client):
    from voilaclip import db
    from voilaclip.models import User

    def choose(langue, **extra):
        return client.post("/langue", data={"langue": langue, **extra.pop("data", {})}, follow_redirects=False,
                           **extra)

    def stored():
        with db.session() as s:
            return s.query(User).one().lang

    def cookie_of(response):
        return next((c for c in response.headers.get_list("set-cookie") if c.startswith("vc_lang=")), None)

    # Visiteur : le cookie seul, et retour sur la page d'origine.
    r = choose("en", data={"suite": "/connexion?suite=/app"})
    assert r.status_code == 303 and r.headers["location"] == "/connexion?suite=/app"
    cookie = cookie_of(r)
    assert cookie.startswith("vc_lang=en;") and "Max-Age=31536000" in cookie and "Path=/" in cookie
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower() and "secure" not in cookie.lower()
    assert '<html lang="en">' in client.get("/connexion").text
    assert choose("fr").headers["location"] == "/"
    # Connectée : le compte aussi.
    login(client, "Léa")
    assert stored() is None
    r = choose("en", data={"suite": "/app/reglages"})
    assert r.headers["location"] == "/app/reglages" and stored() == "en"
    assert '<html lang="en">' in client.get("/app", headers={"Accept-Language": "fr"}).text
    # Le compte passe avant le cookie : visiteuse, elle choisit le français, puis se reconnecte.
    client.post("/auth/deconnexion")
    choose("fr")
    assert '<html lang="fr">' in client.get("/connexion").text
    login(client, "Léa")
    assert '<html lang="en">' in client.get("/app").text
    # Chacune des six langues se choisit dans l'application : le compte et le cookie la gardent, la page
    # est servie dans cette langue (ce qui n'y est pas encore traduit s'affiche en anglais), le menu la marque.
    for langue in ("de", "it", "pt", "es"):
        assert cookie_of(choose(langue)).startswith(f"vc_lang={langue};") and stored() == langue
        page = client.get("/app/liens").text
        assert f'<html lang="{langue}">' in page and page.count('class="langue-app-bouton"') == 6, langue
        assert f'value="{langue}" lang="{langue}" title="{i18n.LANG_NAMES[langue]}" aria-pressed="true"' in page
        assert page.count('aria-pressed="true"') == 1, langue
        assert not re.search(r"\b(?:app|commun)\.[a-z0-9_]+\.[a-z0-9_.]+", re.sub(r"<[^>]+>", " ", page)), langue
    # Langue inconnue : rien ne change.
    r = choose("zz", data={"suite": "/app/liens"})
    assert r.status_code == 303 and r.headers["location"] == "/app/liens" and cookie_of(r) is None
    assert stored() == "es"
    # Retour : chemin local seulement.
    for suite in ("https://evil.example/x", "//evil.example/x", "/\\evil.example", "javascript:alert(1)",
                  "evil.example", "/langue", "/a\nb", "/" + "a" * 3000):
        assert choose("fr", data={"suite": suite}).headers["location"] == "/app", suite
    assert choose("fr", headers={"Referer": "http://testserver/app/liens?tri=clics"}).headers["location"] == \
        "/app/liens?tri=clics"
    assert choose("fr", headers={"Referer": "https://evil.example/app/liens"}).headers["location"] == "/app"
    assert stored() == "fr"
    # Comme tout envoi de formulaire, il doit venir de notre site.
    assert choose("en", headers={"Origin": "https://evil.example"}).status_code == 403 and stored() == "fr"


def test_application_follows_the_person_and_public_pages_follow_their_url(client):
    login(client, "Sam")
    assert '<html lang="fr">' in client.get("/app").text
    english = {"Accept-Language": "en-US,en;q=0.9"}
    assert '<html lang="en">' in client.get("/app", headers=english).text
    assert '<html lang="en">' in client.get("/app/reglages", headers=english).text
    r = client.get("/app/sources/inconnue", headers=english)
    assert r.status_code == 404 and '<html lang="en">' in r.text
    assert '<html lang="fr">' in client.get("/tarifs", headers=english).text
    assert '<html lang="de">' in client.get("/de/preise", headers=english).text
    # Aucun cookie de langue tant que la personne n'a rien choisi.
    assert "vc_lang" not in client.cookies


# ---------------------------------------------------------------- outil de contrôle

def test_dictionaries_pass_the_checker():
    """Garde-fou de la suite : il ne manque aucune clé (`python -m scripts.i18n verifier`).

    Tant que `i18n.LANGUES_ECRITES` ne couvre pas les six langues (es, de, it et pt en cours de traduction,
    repli sur l'anglais), le contrôle ne porte que sur les langues écrites : le traducteur lève le drapeau."""
    from scripts import i18n as outil
    lines = []
    assert outil.verifier(out=lines.append, langues=i18n.LANGUES_ECRITES) == 0, "\n".join(lines)
    assert lines[-1].startswith("i18n : ") and "0 erreur(s)" in lines[-1]
    done = subprocess.run([sys.executable, "-m", "scripts.i18n", "verifier", "--langues", "ecrites"], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "0 erreur(s)" in done.stdout, done.stdout + done.stderr


FR = {"commun": {"bonjour": "Bonjour {nom}", "menu": "Menu"}, "site": {"titre": "Titre"},
      "courriel": {"objet": "Tes shorts sont prêts"},
      "app": {"shorts": {"un": "{n} short", "autres": "{n} shorts"}, "statut": {"pret": "prêt", "echec": "échec"}},
      "admin": {"titre": "Administration"}}
PAGE = ('<h1>{{ t("site.titre") }}</h1> {{ t(\'commun.bonjour\', nom=nom) }} {{ t("commun.menu") }}\n'
        '{{ tn("app.shorts", n) }} {{ t("app.statut." ~ statut) }} {{ t("admin.titre") }}\n')
CODE = 'from voilaclip import i18n\n\n\ndef objet(lang):\n    return i18n.t("courriel.objet", lang)\n'


def _tree(tmp_path, change=None, page=PAGE, code=CODE):
    """Un petit dépôt complet et juste, qu'un test abîme à un endroit."""
    import copy
    data = {lang: copy.deepcopy({space: FR[space] for space in FR if lang in i18n.NAMESPACES[space]})
            for lang in i18n.LANGS}
    texts = {}
    if change:
        change(data, texts)
    folder = tmp_path / "voilaclip" / "web" / "locales"
    folder.mkdir(parents=True, exist_ok=True)
    for lang, content in data.items():
        (folder / f"{lang}.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    for name, text in texts.items():
        (folder / name).write_text(text, encoding="utf-8")
    (tmp_path / "voilaclip" / "web" / "templates").mkdir(parents=True, exist_ok=True)
    (tmp_path / "voilaclip" / "web" / "templates" / "page.html").write_text(page, encoding="utf-8")
    (tmp_path / "voilaclip" / "courriels.py").write_text(code, encoding="utf-8")
    (tmp_path / "scripts").mkdir(exist_ok=True)
    return tmp_path


def _check(tmp_path, change=None, strict=False, **files):
    from scripts import i18n as outil
    lines = []
    code = outil.verifier(_tree(tmp_path, change, **files), strict=strict, out=lines.append)
    return code, "\n".join(lines)


def test_checker_accepts_a_complete_tree(tmp_path):
    code, out = _check(tmp_path, strict=True)
    assert code == 0 and "0 erreur(s), 0 avertissement(s)" in out and "8 clé(s) en français" in out, out
    from scripts import i18n as outil
    assert outil.main(["verifier", "--racine", str(tmp_path), "--strict"]) == 0


@pytest.mark.parametrize(("change", "message"), [
    (lambda d, f: d["de"]["commun"].pop("menu"), "clé absente en « de » : commun.menu"),
    (lambda d, f: d["en"]["app"].pop("statut"), "clé absente en « en » : app.statut.pret"),
    (lambda d, f: d["it"]["site"].update(titre="  "), "valeur vide en « it » : site.titre"),
    (lambda d, f: d["es"]["commun"].update(bonjour="Hola {name}"),
     "paramètres différents pour « commun.bonjour » : fr {nom} ≠ es {name}"),
    (lambda d, f: d["pt"]["commun"].update(bonjour="Olá"),
     "paramètres différents pour « commun.bonjour » : fr {nom} ≠ pt {}"),
    (lambda d, f: d["en"]["commun"].update(orpheline="Orphan"), "clé de « en » inconnue du français : commun.orpheline"),
    (lambda d, f: d["es"].update(admin={"autre": "x"}), "clé de « es » inconnue du français : admin.autre"),
    (lambda d, f: d["en"]["commun"].update(bonjour="Hello {nom"), "texte mal formé en « en » : commun.bonjour"),
    (lambda d, f: d["fr"]["commun"].update(bonjour="Bonjour {nom.prenom}"), "texte mal formé en « fr » : commun.bonjour"),
    (lambda d, f: [d[lang]["commun"].update(menu="Menu {lang}") for lang in d],
     "paramètre réservé en « fr » : commun.menu {lang}"),
    (lambda d, f: d["en"]["app"].update(shorts="{n} shorts"), "« app.shorts » est un pluriel dans une langue"),
    (lambda d, f: d["en"]["app"]["shorts"].pop("un"), "pluriel incomplet en « en » : app.shorts"),
    (lambda d, f: d["fr"].update(divers={"x": "X"}), "fr.json : « divers.x » hors des espaces de noms"),
    (lambda d, f: d["fr"]["commun"].update({"Menu-2": "x"}), "nom de clé invalide « commun.Menu-2 »"),
    (lambda d, f: d["fr"]["commun"].update(liste=["a"]), "« commun.liste » doit être un texte ou un groupe"),
    (lambda d, f: f.update({"fr.lot.json": '{"commun": {"menu": "Encore"}}'}), "« commun.menu » existe déjà dans fr.json"),
    (lambda d, f: f.update({"de.lot.json": '{"commun": {"a": "1", "a": "2"}}'}), "clé « a » écrite deux fois"),
    (lambda d, f: f.update({"it.lot.json": '{"commun": '}), "it.lot.json : illisible"),
    (lambda d, f: f.update({"xx.json": "{}"}), "xx.json : fichier inattendu"),
])
def test_checker_fails_when_something_is_missing_or_malformed(tmp_path, change, message):
    code, out = _check(tmp_path, change)
    assert code == 1 and message in out, out


def test_checker_reads_what_templates_and_code_use(tmp_path):
    # Clé utilisée par un gabarit ou par le code, absente du français : erreur, avec l'endroit.
    code, out = _check(tmp_path / "a", page=PAGE + '<p>\n{{ t("commun.absente") }} {{ tn("app.rien", 2) }}</p>\n')
    assert code == 1 and "clé utilisée mais absente du français : commun.absente (voilaclip/web/templates/page.html:4)" in out
    assert "absente du français : app.rien" in out
    code, out = _check(tmp_path / "b", code=CODE + '\n\ndef autre(lang, x):\n    return i18n.t(f"courriel.relance.{x}", lang)\n')
    assert code == 1 and "aucune clé française sous le préfixe utilisé « courriel.relance.* » (voilaclip/courriels.py:9)" in out
    # Ni un commentaire de gabarit, ni une docstring, ni une autre fonction ne comptent pour un usage.
    quiet = ('{# {{ t("commun.fantome") }} #}{{ split("commun.fantome") }}{{ get("site.fantome") }}\n', '"""Exemple : t("commun.fantome")."""\n')
    code, out = _check(tmp_path / "c", strict=True, page=PAGE + quiet[0], code=quiet[1] + CODE)
    assert code == 0 and "fantome" not in out, out
    # Clé jamais utilisée : avertissement, qui ne fait échouer qu'avec --strict.
    def unused(d, f):
        for lang in d:
            d[lang]["commun"]["oubliee"] = "x"
    code, out = _check(tmp_path / "d", unused)
    assert code == 0 and "AVERT.  clé jamais utilisée : commun.oubliee" in out and "0 erreur(s), 1 avertissement(s)" in out
    assert _check(tmp_path / "e", unused, strict=True)[0] == 1
    # Une clé calculée couvre son préfixe ; sans elle, les clés du préfixe ne servent à rien…
    code, out = _check(tmp_path / "f", page=PAGE.replace('{{ t("app.statut." ~ statut) }}', ""))
    assert "clé jamais utilisée : app.statut.pret" in out and "clé jamais utilisée : app.statut.echec" in out
    # … sauf si le fichier le dit en commentaire, ou cite la clé en toutes lettres.
    marked = PAGE.replace('{{ t("app.statut." ~ statut) }}', "{# i18n: app.statut.* #}{{ t(cle) }}")
    assert _check(tmp_path / "g", strict=True, page=marked)[0] == 0
    cited = CODE + 'STATUTS = {"ready": "app.statut.pret", "failed": "app.statut.echec"}\n'
    without = PAGE.replace('{{ t("app.statut." ~ statut) }}', "")
    assert _check(tmp_path / "h", strict=True, page=without, code=cited)[0] == 0
    assert _check(tmp_path / "h2", strict=True, page=without, code=CODE + "# i18n: app.statut.*\n")[0] == 0
    # (dans une docstring, la même phrase n'est qu'un exemple)
    assert "jamais utilisée : app.statut.pret" in _check(
        tmp_path / "h3", page=without, code='"""Écrire « i18n: app.statut.* » en commentaire."""\n' + CODE)[1]
    # Une balise dans un texte ordinaire sera échappée : avertissement, sauf pour une clé « _html ».
    def tagged(d, f):
        for lang in d:
            d[lang]["commun"]["menu"] = "<b>Menu</b>"
            d[lang]["commun"]["aide_html"] = "<b>Aide</b>"
    code, out = _check(tmp_path / "i", tagged, page=PAGE + '{{ t("commun.aide_html") }}')
    assert code == 0 and "balise HTML en « fr » dans « commun.menu »" in out and "aide_html »" not in out
    # Une clé de pluriel appelée par t() : avertissement.
    code, out = _check(tmp_path / "j", page=PAGE + '{{ t("app.shorts") }}')
    assert code == 0 and "clé de pluriel appelée par t() : app.shorts" in out
