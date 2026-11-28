"""Site public : pages et textes par langue, référencement, données structurées, formulaire de contact,
mesure d'audience après consentement, pages légales. Aucun appel réseau : transports simulés."""
import dataclasses
import html as html_lib
import json
import re
from datetime import timedelta

import pytest

from voilaclip import i18n

BANNIS = ("openai", "gpt", "whisper", "litellm", "rapidocr", "yunet", "opencv", "ffmpeg", "luna", "zernio",
          "openpanel", "heroku", "stripe")
TELEPHONE = re.compile(r"(?<!\d)(\+33 ?|0)[1-9]([ .]?\d{2}){4}(?!\d)")
COURRIEL = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.IGNORECASE)
CLE_BRUTE = re.compile(r"\b(?:site|commun)\.[a-z0-9_]+\.[a-z0-9_.]+")
# Mots français courants : aucun ne doit rester dans le texte d'une page anglaise.
MOTS_FRANCAIS = ("les", "des", "ton", "tes", "une", "pour", "avec", "sans", "essayer", "gratuitement", "tarifs",
                 "jeux", "vidéo", "vidéos", "chaîne", "mentions", "légales", "confidentialité", "rien", "détection",
                 "publier", "valider", "formule", "réseaux", "siège", "établissement", "accueil", "nous", "écrire")


def _ecrites() -> tuple[str, ...]:
    return tuple(i18n.LANGUES_ECRITES)


def _pages(lang: str):
    """Les pages du site dans cette langue, blog compris là où il existe."""
    from voilaclip.web import site
    rows = site.pages(lang)
    blog = site.page_named("blog", lang)
    return rows + ([blog] if blog else [])


def _texte(html: str) -> str:
    """Le texte visible d'une page : sans scripts, sans balises, entités décodées."""
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.DOTALL)
    html = re.sub(r"<svg\b.*?</svg>", " ", html, flags=re.DOTALL)
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", html))


def _graphe(html: str) -> list[dict]:
    blocs = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.DOTALL)
    assert len(blocs) == 1
    data = json.loads(blocs[0])
    assert data["@context"] == "https://schema.org"
    return data["@graph"]


def _types(node, found=None) -> list[str]:
    found = [] if found is None else found
    if isinstance(node, dict):
        if "@type" in node:
            found.append(node["@type"])
        for value in node.values():
            _types(value, found)
    elif isinstance(node, list):
        for value in node:
            _types(value, found)
    return found


@pytest.fixture()
def reglages(monkeypatch):
    """Change des réglages le temps d'un test : `reglages(contact_backend_url="https://…")`."""
    from voilaclip import config

    def poser(**valeurs):
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **valeurs))

    return poser


# ---------------------------------------------------------------- pages, langues, référencement

def test_les_pages_sont_declarees_dans_les_six_langues_avec_des_chemins_traduits():
    attendu = {
        "accueil": ("/", "/en", "/es", "/de", "/it", "/pt"),
        "streamers-twitch": ("/streamers-twitch", "/en/twitch-streamers", "/es/streamers-de-twitch",
                             "/de/twitch-streamer", "/it/streamer-twitch", "/pt/streamers-da-twitch"),
        "youtube-shorts": ("/youtube-shorts", "/en/youtube-shorts", "/es/youtube-shorts", "/de/youtube-shorts",
                           "/it/youtube-shorts", "/pt/youtube-shorts"),
        "tiktok-reels": ("/tiktok-reels", "/en/tiktok-reels", "/es/tiktok-reels", "/de/tiktok-reels",
                         "/it/tiktok-reels", "/pt/tiktok-reels"),
        "detection": ("/detection-moments-forts", "/en/highlight-detection", "/es/deteccion-momentos-destacados",
                      "/de/highlight-erkennung", "/it/rilevamento-momenti-salienti", "/pt/detecao-melhores-momentos"),
        "montage": ("/montage-shorts", "/en/short-editing", "/es/edicion-de-shorts", "/de/shorts-schnitt",
                    "/it/montaggio-shorts", "/pt/edicao-de-shorts"),
        "publication": ("/posts-et-publication", "/en/posts-and-publishing", "/es/posts-y-publicacion",
                        "/de/posts-und-veroeffentlichung", "/it/post-e-pubblicazione", "/pt/posts-e-publicacao"),
        "jeux": ("/jeux", "/en/games", "/es/juegos", "/de/spiele", "/it/giochi", "/pt/jogos"),
        "tarifs": ("/tarifs", "/en/pricing", "/es/precios", "/de/preise", "/it/prezzi", "/pt/precos"),
        "contact": ("/contact", "/en/contact", "/es/contacto", "/de/kontakt", "/it/contatti", "/pt/contacto"),
    }
    for page, chemins in attendu.items():
        assert tuple(i18n.page_url(page, lang) for lang in i18n.LANGS) == chemins, page
    for page in ("mentions-legales", "confidentialite", "blog", "article"):
        assert i18n.page_langs(page) == ("fr",), page   # français seulement, liées depuis toutes les langues
    assert i18n.page_url("mentions-legales", "en") == "/mentions-legales"
    assert i18n.LANGUES_ECRITES == i18n.LANGS == ("fr", "en", "es", "de", "it", "pt")   # les six sont traduites


def test_chaque_page_repond_dans_sa_langue_avec_son_titre_sa_description_et_ses_liens(client):
    from voilaclip.web import site
    vues = 0
    for lang in _ecrites():
        for page in _pages(lang):
            r = client.get(page.path)
            assert r.status_code == 200, page.path
            html, texte = r.text, _texte(r.text)
            vues += 1
            assert f'<html lang="{lang}">' in html, page.path
            # Adresse canonique propre à la langue, et toutes les versions (six langues et x-default).
            assert html.count('rel="canonical"') == 1
            assert f'<link rel="canonical" href="http://testserver{page.path}">' in html, page.path
            versions = i18n.alternates(page.name)
            if len(versions) > 2:
                assert html.count('rel="alternate"') == 7, page.path
                for code, url in versions:
                    assert f'<link rel="alternate" hreflang="{code}" href="{url}">' in html, (page.path, code)
            else:
                assert 'rel="alternate"' not in html, page.path
            # Titre et description : ceux de la langue, dans les longueurs.
            titre = re.search(r"<title>(.*?)</title>", html, flags=re.DOTALL)[1]
            description = re.search(r'<meta name="description" content="([^"]*)">', html)[1]
            assert html_lib.unescape(titre) == page.title and len(page.title) <= 62, (page.path, len(page.title))
            assert html_lib.unescape(description) == page.description, page.path
            assert 140 <= len(page.description) <= 160, (page.path, len(page.description))
            assert f'<meta property="og:locale" content="{i18n.OG_LOCALES[lang]}">' in html
            assert '<meta property="og:image" content="http://testserver/static/img/partage.png">' in html
            assert len(re.findall(r"<h1[\s>]", html)) == 1, page.path
            # Aucune clé de dictionnaire affichée faute de texte.
            assert not CLE_BRUTE.search(texte), (page.path, CLE_BRUTE.search(texte)[0])
            assert "{url_" not in html and "{marque}" not in html and "{liste}" not in html, page.path
            # En-tête : le blog ; pied : pages légales, blog, contact, les deux établissements, les langues.
            assert '<a href="/blog"' in html, page.path
            for lien in ("/mentions-legales", "/confidentialite", "/conditions", i18n.page_url("contact", lang)):
                assert f'href="{lien}"' in html, (page.path, lien)
            assert "2 bis rue Georges Wodli, 57250 Moyeuvre-Grande" in texte, page.path
            assert "4 rue Henri Barbusse, 91120 Palaiseau" in texte and "SIREN 907 876 957" in texte, page.path
            assert 'class="foot__lg"' in html and html.count('<a href="http://testserver') >= 6, page.path
            # Appel à l'action vers l'essai, mesurable ; liens contextuels vers les autres pages d'offre.
            fiche = site.fiche_named(page.name)
            if page.name not in ("mentions-legales", "confidentialite", "blog"):
                assert f'href="{site.essai_url(lang)}" data-track="clic_cta" data-offre="essai"' in html, page.path
            for autre in fiche.liens:
                assert f'href="{i18n.page_url(autre, lang)}"' in html, (page.path, autre)
            if fiche.template == "public/offre.html":
                assert len(re.findall(r"<section class=\"sec", html)) >= len(fiche.sections) + 3, page.path
    assert vues == 15 + 11 * (len(_ecrites()) - 1)   # page « comparatif » comprise


def test_chaque_langue_repond_a_son_adresse_sans_redirection(client):
    """Les six langues : la langue de la page est celle de son adresse, jamais celle du navigateur."""
    for lang in i18n.LANGS:
        for page in ("accueil", "streamers-twitch", "detection", "tarifs", "contact"):
            r = client.get(i18n.page_url(page, lang))
            assert r.status_code == 200 and f'<html lang="{lang}">' in r.text, (lang, page)
            assert f'<link rel="canonical" href="{i18n.absolute(page, lang)}">' in r.text
    assert client.get("/es/juegos", headers={"Accept-Language": "fr"}).status_code == 200   # jamais de redirection
    assert client.get("/es/jeux").status_code == 404 and client.get("/games").status_code == 404


def test_les_versions_d_une_page_se_citent_toutes_entre_elles(client):
    """`hreflang` réciproques : chaque version d'une page annonce les mêmes adresses, la sienne comprise."""
    from voilaclip.web import site
    for page in site.pages("fr"):
        if len(i18n.page_langs(page.name)) < 2:
            continue
        attendu = sorted(i18n.alternates(page.name))
        assert [code for code, _url in attendu] == sorted([*i18n.LANGS, "x-default"]), page.name
        assert dict(attendu)["x-default"] == i18n.absolute(page.name, "fr"), page.name
        for lang in i18n.LANGS:
            html = client.get(i18n.page_url(page.name, lang)).text
            trouve = sorted(re.findall(r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)">', html))
            assert trouve == attendu, (page.name, lang)
            assert (lang, i18n.absolute(page.name, lang)) in trouve, (page.name, lang)
            assert f'<link rel="canonical" href="{i18n.absolute(page.name, lang)}">' in html, (page.name, lang)


def test_chaque_langue_a_ses_propres_textes(client):
    """es, de, it, pt sont traduites : aucune page n'y retombe sur l'anglais ou le français."""
    from voilaclip.web import site
    catalogues = i18n.catalogs()
    attendues = {cle for cle in catalogues["fr"] if cle.split(".", 1)[0] in ("commun", "site")}
    assert len(attendues) > 600
    for lang in i18n.LANGS:
        assert attendues <= set(catalogues[lang]), (lang, sorted(attendues - set(catalogues[lang]))[:5])
    for lang in ("es", "de", "it", "pt"):
        autres = {(p.name): p for p in site.pages("en")}, {(p.name): p for p in site.pages("fr")}
        for page in site.pages(lang):
            html = client.get(page.path).text
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, flags=re.DOTALL)[1]
            for reference in autres:
                ref = reference[page.name]
                assert page.title != ref.title and page.description != ref.description, (lang, page.name)
                h1_ref = re.search(r"<h1[^>]*>(.*?)</h1>", client.get(ref.path).text, flags=re.DOTALL)[1]
                assert h1 != h1_ref, (lang, page.name)
            assert len(page.title) <= 62 and 140 <= len(page.description) <= 160, (lang, page.name)
        # Le menu, le bouton d'essai et le pied sont dans la langue.
        for cle in ("commun.nav.essai", "commun.nav.connexion", "commun.pied.fin", "commun.cta.essai",
                    "site.accueil.fin.titre", "site.tarifs.note", "site.contact.envoyer"):
            assert catalogues[lang][cle] not in (catalogues["en"][cle], catalogues["fr"][cle]), (lang, cle)
        accueil = _texte(client.get(i18n.page_url("accueil", lang)).text)
        assert i18n.t("commun.nav.essai", lang) in accueil and i18n.t("commun.pied.fin", lang) in accueil


def test_la_langue_des_lives_est_dite_dans_chaque_langue_etrangere(client):
    """Transcription et sous-titres sont réglés pour les lives en français : dit partout hors du français."""
    mot = {"en": "French", "es": "francés", "de": "französischsprachige", "it": "francese", "pt": "francês"}
    for lang, attendu in mot.items():
        assert attendu in i18n.t("site.accueil.hero.note", lang), lang
        assert attendu in i18n.t("site.accueil.faq.q6.r_html", lang), lang
        assert attendu in _texte(client.get(i18n.page_url("accueil", lang)).text), lang
        # Les pages qui n'existent qu'en français sont annoncées comme telles.
        for cle in ("blog", "mentions", "confidentialite", "conditions"):
            assert "(" in i18n.t(f"commun.pied.{cle}", lang), (lang, cle)


def test_aucun_texte_francais_dans_une_page_anglaise(client):
    for page in _pages("en"):
        texte = _texte(client.get(page.path).text).lower()
        trouves = [mot for mot in MOTS_FRANCAIS if re.search(rf"(?<![\w'’-]){re.escape(mot)}(?![\w'’-])", texte)]
        assert not trouves, (page.path, trouves)


def test_le_controle_des_dictionnaires_suit_les_langues_ecrites():
    from scripts import i18n as outil
    lignes: list[str] = []
    assert outil.verifier(out=lignes.append, langues=i18n.LANGUES_ECRITES) == 0, "\n".join(lignes)
    lignes.clear()
    complet = outil.verifier(out=lignes.append)
    if set(i18n.LANGUES_ECRITES) == set(i18n.LANGS):
        assert complet == 0, "\n".join(lignes)
    else:   # état intermédiaire attendu : les langues en cours de traduction sont signalées, elles seules
        manquantes = [ligne for ligne in lignes if ligne.startswith("ERREUR")]
        assert complet == 1 and manquantes
        assert all(any(f"« {lang} »" in ligne for lang in i18n.LANGS if lang not in i18n.LANGUES_ECRITES)
                   for ligne in manquantes), manquantes[:3]


def test_ni_fournisseur_ni_telephone_ni_adresse_e_mail_sur_les_pages_publiques(client):
    for lang in _ecrites():
        for page in _pages(lang):
            html = client.get(page.path).text
            bas = html.lower()
            assert not [mot for mot in BANNIS if mot in bas], (page.path, [mot for mot in BANNIS if mot in bas])
            assert not TELEPHONE.search(_texte(html)), page.path
            assert not COURRIEL.search(html), (page.path, COURRIEL.search(html))
    # L'hébergeur est le seul prestataire nommé, et seulement dans les mentions légales.
    assert "Scaleway" in client.get("/mentions-legales").text and "scaleway" not in client.get("/").text.lower()


# ---------------------------------------------------------------- données structurées, image de partage

def test_donnees_structurees_de_chaque_page(client):
    from voilaclip.web import site
    for lang in _ecrites():
        for page in _pages(lang):
            graphe = _graphe(client.get(page.path).text)
            types = _types(graphe)
            fiche = site.fiche_named(page.name)
            assert types.count("Organization") == 1 and types.count("LocalBusiness") == 2, page.path
            assert types.count("PropertyValue") == 3 and types.count("Brand") == 1, page.path
            assert types.count("AdministrativeArea") == 4 and types.count("WebSite") == 1, page.path
            assert types.count("SoftwareApplication") == 1 and types.count("WebPage") == 1, page.path
            assert types.count("Offer") == (4 if fiche.offres else 0), page.path
            assert types.count("BreadcrumbList") == (0 if page.name == "accueil" else 1), page.path
            assert types.count("Question") == fiche.faq and types.count("FAQPage") == (1 if fiche.faq else 0)
            brut = json.dumps(graphe, ensure_ascii=False)
            assert not re.search(r'"(?:telephone|email|faxNumber)":', brut), page.path
            noeuds = {n["@type"]: n for n in graphe if n["@type"] not in ("LocalBusiness",)}
            assert noeuds["WebPage"]["url"] == f"http://testserver{page.path}"
            assert noeuds["WebPage"]["inLanguage"] == ("fr-FR" if lang == "fr" else lang)
            assert noeuds["WebSite"]["url"] == i18n.absolute("accueil", lang)
            assert noeuds["Organization"]["identifier"]["value"] == "907876957"
            assert noeuds["Organization"]["legalName"] == "ASPHERE" and noeuds["Organization"]["name"] == "ASphere"
            if fiche.faq:   # les questions des données structurées sont celles de la page
                texte = _texte(client.get(page.path).text)
                for question in noeuds["FAQPage"]["mainEntity"]:
                    assert question["name"] in texte and "<" not in question["acceptedAnswer"]["text"]
            if page.name != "accueil":
                fil = noeuds["BreadcrumbList"]["itemListElement"]
                assert [e["position"] for e in fil] == [1, 2] and fil[0]["item"] == i18n.absolute("accueil", lang)
                assert fil[1]["item"] == f"http://testserver{page.path}"
    siret = sorted(n["identifier"]["value"] for n in _graphe(client.get("/").text) if n["@type"] == "LocalBusiness")
    assert siret == ["90787695700016", "90787695700024"]
    offres = next(n for n in _graphe(client.get("/en/pricing").text) if n["@type"] == "SoftwareApplication")["offers"]
    assert [(o["name"], o["price"], o["priceCurrency"]) for o in offres] == [
        ("Trial", "0", "EUR"), ("Creator", "19", "EUR"), ("Pro", "39", "EUR"), ("Studio", "99", "EUR")]


def test_article_de_blog_garde_ses_donnees_structurees_et_recoit_l_editeur(client):
    from scripts import seed_demo
    from voilaclip import db
    with db.session() as s:
        rapport = seed_demo.seed(s, medias=False)
    graphe = _graphe(client.get(f"/blog/{rapport['articles'][0]}").text)
    types = _types(graphe)
    assert types.count("Article") == 1 and types.count("BreadcrumbList") == 1
    assert types.count("Organization") >= 1 and types.count("LocalBusiness") == 2
    index = client.get("/blog").text
    assert f'href="/blog/{rapport["articles"][0]}"' in index and "<h1>Le blog</h1>" in index


def test_image_de_partage(client):
    from io import BytesIO

    from PIL import Image
    r = client.get("/static/img/partage.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    image = Image.open(BytesIO(r.content))
    assert image.size == (1200, 630) and len(r.content) < 400_000


# ---------------------------------------------------------------- formulaire de contact

VALIDE = {"name": "Jérémy", "email": "j@example.com", "channel": "twitch.tv/chaine-fictive",
          "message": "Une démo sur ma chaîne ?", "consent": "oui", "started": "0"}


def _demandes():
    from voilaclip import db
    from voilaclip.models import ContactRequest
    with db.session() as s:
        rows = s.query(ContactRequest).order_by(ContactRequest.created_at).all()
        s.expunge_all()
        return rows


def _taches(kind="contact_forward"):
    from voilaclip import db
    from voilaclip.models import Job
    with db.session() as s:
        rows = s.query(Job).filter(Job.kind == kind).all()
        s.expunge_all()
        return rows


def test_formulaire_champs_et_attribution_gardee_en_colonnes(client):
    page = client.get("/contact").text
    for nom in ("name", "email", "channel", "message", "consent", "website", "page", "source", "entree", "referent",
                "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "langue", "started"):
        assert f'name="{nom}"' in page, nom
    assert 'name="langue" value="fr"' in page and 'name="langue" value="en"' in client.get("/en/contact").text
    assert "tel" not in re.findall(r'name="([a-z_]+)"', page)   # aucun téléphone demandé
    r = client.post("/contact", data={
        **VALIDE, "langue": "fr", "page": "/contact?depuis=x#haut", "source": "https://voilaclip.fr/tarifs?gclid=abc",
        "entree": "https://voilaclip.fr/tarifs", "referent": "https://www.youtube.com", "utm_source": "youtube",
        "utm_medium": "streaming", "utm_campaign": "chaine-demo", "utm_content": "", "utm_term": ""},
        follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/contact#envoye"
    row = _demandes()[0]
    assert (row.name, row.email, row.channel, row.lang) == ("Jérémy", "j@example.com", "twitch.tv/chaine-fictive", "fr")
    assert row.page == "/contact" and row.source == "https://voilaclip.fr/tarifs"   # ni requête ni ancre gardées
    assert row.entree == "https://voilaclip.fr/tarifs" and row.referent == "https://www.youtube.com"
    assert (row.utm_source, row.utm_medium, row.utm_campaign, row.utm_content, row.utm_term) == (
        "youtube", "streaming", "chaine-demo", "", "")
    assert row.utm == {"utm_source": "youtube", "utm_medium": "streaming", "utm_campaign": "chaine-demo"}
    assert not row.motif and not row.forwarded and not _taches()   # sans backend configuré : copie locale seulement
    # La confirmation s'affiche une fois, avec le repère de l'événement de mesure ; puis le formulaire revient.
    merci = client.get("/contact").text
    assert 'data-evenement="formulaire_envoye"' in merci and "Merci, ton message est bien parti." in merci
    assert "<form" not in merci.split('id="contenu"')[1].split("<footer")[0]
    assert 'data-evenement' not in client.get("/contact").text
    # Une page anglaise revient en anglais ; un envoi sans provenance est noté « direct ».
    r = client.post("/contact", data={**VALIDE, "langue": "en"}, follow_redirects=False)
    assert r.headers["location"] == "/en/contact#envoye"
    assert "Thanks, your message is on its way." in client.get("/en/contact").text
    row = _demandes()[1]
    assert (row.lang, row.page, row.source) == ("en", "/en/contact", "direct")


def test_formulaire_incomplet_rien_n_est_garde(client):
    for manque in ("name", "email", "message", "consent"):
        r = client.post("/contact", data={**{k: v for k, v in VALIDE.items() if k != manque}, "langue": "en"},
                        follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/en/contact#formulaire", manque
    assert not _demandes()
    assert "Please enter your name" in client.get("/en/contact").text


def test_envoi_de_robot_garde_avec_son_motif_jamais_transmis(client, reglages, monkeypatch):
    import time

    from voilaclip import contact
    reglages(contact_backend_url="https://backend.example.org/contact/voilaclip")
    monkeypatch.setattr(contact, "send", lambda url, body: pytest.fail("un robot ne se transmet pas"))
    r = client.post("/contact", data={**VALIDE, "website": "http://spam.example"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/contact#envoye"   # même réponse qu'à une personne
    r = client.post("/contact", data={"name": "", "email": "pas-une-adresse", "message": "", "website": "x"},
                    follow_redirects=False)
    assert r.status_code == 303
    client.post("/contact", data={**VALIDE, "started": str(int(time.time()))}, follow_redirects=False)
    rows = _demandes()
    assert [row.motif for row in rows] == ["piege", "piege", "trop_rapide"]
    assert not any(row.forwarded for row in rows) and not _taches()
    contact.forward({"contact_id": rows[0].id})   # même relancée à la main, la tâche ne transmet pas un robot
    # La confirmation d'un envoi de robot ne déclenche aucun événement de mesure.
    assert 'data-evenement' not in client.get("/contact").text


def test_transmission_par_une_tache_du_worker_avec_reprises(client, reglages, monkeypatch):
    from voilaclip import contact, db, jobs, worker
    from voilaclip.models import Job
    reglages(contact_backend_url="https://backend.example.org/contact/voilaclip")
    appels: list[tuple[str, dict]] = []
    reponses = [500, 200]

    def faux_envoi(url, body):
        appels.append((url, body))
        return reponses.pop(0)

    monkeypatch.setattr(contact, "send", faux_envoi)
    client.post("/contact", data={**VALIDE, "langue": "en", "page": "/en/contact", "source": "https://voilaclip.fr/en/pricing",
                                  "entree": "https://voilaclip.fr/en", "referent": "https://www.google.com",
                                  "utm_source": "google", "utm_campaign": "lancement"}, follow_redirects=False)
    assert not appels   # rien ne part pendant la requête du visiteur
    (tache,) = _taches()
    row = _demandes()[0]
    assert tache.status == "queued" and tache.payload == {"contact_id": row.id} and tache.max_attempts == 6
    # Premier essai : le backend répond 500, la tâche repart dans la file (reprise différée).
    assert worker.run_one("test") is True
    (tache,) = _taches()
    assert tache.status == "queued" and tache.attempts == 1 and "HTTP 500" in tache.error
    assert not _demandes()[0].forwarded and _demandes()[0].forward_error == "HTTP 500"
    with db.session() as s:
        s.get(Job, tache.id).run_after = jobs.now()   # on n'attend pas le délai de reprise
    assert worker.run_one("test") is True
    (tache,) = _taches()
    row = _demandes()[0]
    assert tache.status == "done" and row.forwarded and row.forwarded_at is not None and row.forward_error == ""
    assert [url for url, _ in appels] == ["https://backend.example.org/contact/voilaclip"] * 2
    assert appels[1][1] == {
        "nom": "Jérémy", "email": "j@example.com", "message": "Une démo sur ma chaîne ?",
        "chaine": "twitch.tv/chaine-fictive", "sujet": "Demande depuis le site VoilaClip", "entreprise": "VoilaClip",
        "langue": "en", "page": "/en/contact", "source": "https://voilaclip.fr/en/pricing",
        "entree": "https://voilaclip.fr/en", "referent": "https://www.google.com", "utm_source": "google",
        "utm_campaign": "lancement"}
    contact.forward({"contact_id": row.id})   # déjà transmise : rien ne repart
    assert len(appels) == 2
    # Un refus définitif (site absent du registre du backend) arrête les reprises ; la demande reste en base.
    reponses.append(404)
    client.post("/contact", data=VALIDE, follow_redirects=False)
    assert worker.run_one("test") is True
    perdue = [t for t in _taches() if t.status == "failed"]
    assert len(perdue) == 1 and "HTTP 404" in perdue[0].error and len(_demandes()) == 2
    assert _demandes()[1].forwarded is False


def test_purge_des_demandes_a_trois_ans(client):
    from voilaclip import contact, db, pipeline
    from voilaclip.models import ContactRequest, now
    with db.session() as s:
        for nom, age in (("vieille", timedelta(days=3 * 365 + 1)), ("récente", timedelta(days=3 * 365 - 1)),
                         ("robot", timedelta(days=4 * 365))):
            s.add(ContactRequest(name=nom, email="x@example.com", message="bonjour", created_at=now() - age,
                                 motif="piege" if nom == "robot" else ""))
    pipeline.purge({})
    assert [row.name for row in _demandes()] == ["récente"]
    with db.session() as s:
        assert contact.purge(s) == 0


def test_limitation_de_debit_du_formulaire(client):
    for _ in range(5):
        assert client.post("/contact", data=VALIDE, follow_redirects=False).headers["location"] == "/contact#envoye"
    r = client.post("/contact", data={**VALIDE, "langue": "en"}, follow_redirects=False)
    assert r.headers["location"] == "/en/contact#formulaire" and len(_demandes()) == 5
    assert "Too many messages" in client.get("/en/contact").text
    # Une autre adresse n'est pas gênée (l'adresse de la connexion, telle qu'uvicorn la donne : voilaclip/web/adresse.py).
    from fastapi.testclient import TestClient
    autre = TestClient(client.app, base_url="http://testserver", client=("203.0.113.9", 50000),
                       headers={"Origin": "http://testserver"})
    r = autre.post("/contact", data=VALIDE, follow_redirects=False)
    assert r.headers["location"] == "/contact#envoye" and len(_demandes()) == 6


# ---------------------------------------------------------------- mesure d'audience après consentement

MESURE = {"openpanel_client_id": "client-de-test", "openpanel_api_url": "https://mesure.example.org"}


def test_sans_reglage_rien_n_est_charge_et_le_bandeau_n_existe_pas(client):
    for chemin in ("/", "/en", "/tarifs", "/contact", "/confidentialite"):
        html = client.get(chemin).text
        assert 'id="cookie"' not in html and "op1.js" not in html and "data-cookies" not in html, chemin
    assert client.post("/_op/track", json={"type": "track", "payload": {"name": "screen_view"}}).status_code == 404
    politique = _texte(client.get("/confidentialite").text)
    assert "ne charge aucun outil de mesure d'audience" in politique and "Gérer les cookies" not in politique


def test_bandeau_de_consentement_rien_n_est_charge_avant_l_accord(client, reglages):
    reglages(**MESURE)
    for chemin in ("/", "/en", "/en/pricing"):
        html = client.get(chemin).text
        # Le bandeau est là, caché tant que le script n'a pas lu le choix ; aucun script de mesure dans la page.
        assert 'id="cookie" hidden' in html and 'data-client="client-de-test"' in html, chemin
        assert 'data-script="/static/js/op1.js"' in html and not re.search(r"<script[^>]+op1", html), chemin
        assert "mesure.example.org" not in html, chemin   # l'adresse de l'outil ne sort jamais du serveur
        # Refuser est aussi simple qu'accepter : deux boutons de même forme ; le choix se rouvre au pied de page.
        boutons = re.findall(r'<button class="([^"]+)" type="button" data-c="(oui|non)">', html)
        assert [choix for _, choix in boutons] == ["oui", "non"] and boutons[0][0] == boutons[1][0], chemin
        assert "data-cookies" in html, chemin
    assert "Decline" in client.get("/en").text and "Refuser" in client.get("/").text
    # Hors du site public (connexion, erreurs) : ni bandeau, ni mesure.
    for chemin in ("/connexion", "/page-introuvable"):
        html = client.get(chemin).text
        assert 'id="cookie"' not in html and "data-cookies" not in html, chemin
    assert client.get("/static/js/op1.js").status_code == 200
    script = client.get("/static/js/site.js").text
    assert "consentement-mesure" in script and "navigator.webdriver" in script and '"/_op"' in script
    # Les boutons d'offre portent de quoi nommer le clic ; la politique de confidentialité décrit la mesure.
    for chemin in ("/", "/tarifs", "/en/pricing", "/streamers-twitch"):
        html = client.get(chemin).text
        clics = re.findall(r'data-track="clic_cta" data-offre="([a-z-]+)" data-emplacement="([a-z-]+)"', html)
        assert len(clics) >= 2 and any(lieu not in ("header", "menu", "nav") for _, lieu in clics), chemin
    politique = _texte(client.get("/confidentialite").text)
    assert "Mesure d'audience" in politique and "Gérer les cookies" in politique
    assert "ne charge aucun outil de mesure" not in politique


def test_relais_de_mesure_ne_transmet_que_ce_qu_il_faut(client, reglages, monkeypatch):
    from voilaclip import audience
    reglages(**MESURE)
    partis: list[tuple[dict, dict]] = []

    def faux_envoi(body, headers):
        partis.append((json.loads(body), headers))
        return 200, b'{"deviceId":"abc"}', "application/json"

    monkeypatch.setattr(audience, "send", faux_envoi)
    vue = {"type": "track", "payload": {"name": "screen_view", "properties": {
        "__path": "http://testserver/tarifs?utm_source=x&gclid=abc&email=a%40example.com",
        "__referrer": "https://www.google.com/?fbclid=zzz", "__title": "Tarifs"}}}
    # Ce qui ne part pas : autre chose qu'un « track », un navigateur sans tête, une page hors du site public.
    assert client.post("/_op/track", json={"type": "identify"}).status_code == 202
    assert client.post("/_op/track", json=vue, headers={"User-Agent": "Mozilla/5.0 HeadlessChrome/120"}).status_code == 202
    for chemin in ("/app/shorts/abc", "/auth/lien/jeton", "/invitation/jeton", "/connexion?suite=/app"):
        prive = {"type": "track", "payload": {"name": "screen_view", "properties": {"__path": f"http://testserver{chemin}"}}}
        assert client.post("/_op/track", json=prive).status_code == 202, chemin
    assert client.post("/_op/track", content=b"pas du json", headers={"Content-Type": "application/json"}).status_code == 202
    assert not partis
    # Ce qui part : l'événement nettoyé, pour NOTRE projet, avec l'adresse du visiteur ; ni cookie ni autorisation.
    client.cookies.set("vc_lang", "fr")
    r = client.post("/_op/track", json=vue, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0)", "X-Forwarded-For": "203.0.113.7, 10.0.0.1",
        "openpanel-client-id": "un-autre-projet", "Authorization": "Bearer secret", "Accept-Language": "fr-FR"})
    assert r.status_code == 200 and r.json() == {"deviceId": "abc"}
    (corps, entetes), = partis
    props = corps["payload"]["properties"]
    assert props["__path"] == "http://testserver/tarifs?utm_source=x" and props["__referrer"] == "https://www.google.com/"
    # L'adresse est celle de la connexion (uvicorn ne croit X-Forwarded-For que venu du mandataire), jamais l'en-tête.
    assert entetes["openpanel-client-id"] == "client-de-test" and entetes["openpanel-client-ip"] == "testclient"
    assert entetes["user-agent"].startswith("Mozilla/5.0") and entetes["accept-language"] == "fr-FR"
    assert not {"cookie", "authorization", "host"} & {nom.lower() for nom in entetes}
    # Un clic d'offre et un envoi de formulaire passent tels quels (aucune donnée personnelle dedans).
    clic = {"type": "track", "payload": {"name": "clic_cta", "properties": {
        "offre": "essai", "emplacement": "hero", "page": "/", "__path": "http://testserver/"}}}
    assert client.post("/_op/track", json=clic).status_code == 200 and partis[-1][0] == clic
    # Une panne de l'outil ne casse rien ; un autre site ne peut pas se servir du relais.
    monkeypatch.setattr(audience, "send", lambda body, headers: (_ for _ in ()).throw(OSError("panne")))
    assert client.post("/_op/track", json=vue).status_code == 502
    assert client.post("/_op/track", json=vue, headers={"Origin": "https://ailleurs.example"}).status_code == 403


# ---------------------------------------------------------------- pages légales

def test_mentions_legales_alignees_sur_le_texte_de_reference(client):
    texte = re.sub(r"\s+", " ", _texte(client.get("/mentions-legales").text))
    assert ("sont édités par ASPHERE , société par actions simplifiée (SAS) au capital de 1 000,00 €, immatriculée au "
            "registre du commerce et des sociétés de Thionville sous le numéro 907 876 957.") in texte
    for ligne in ("Siège social : 2 bis rue Georges Wodli, 57250 Moyeuvre-Grande (SIRET 907 876 957 00016)",
                  "Établissement secondaire : 4 rue Henri Barbusse, 91120 Palaiseau (SIRET 907 876 957 00024)",
                  "Numéro de TVA intracommunautaire : FR87907876957",
                  "Directeur de la publication : Benjamin Maurice, président", "Contact : par le formulaire de contact",
                  "hébergés en France par : Scaleway SAS , 8 rue de la Ville-l'Évêque, 75008 Paris, France",
                  "Dernière mise à jour"):
        assert ligne in texte, ligne
    assert not TELEPHONE.search(texte) and not COURRIEL.search(texte)
    # Français seulement, liées depuis toutes les langues.
    en = client.get("/en").text
    assert 'href="/mentions-legales"' in en and "Legal notice (in French)" in en
    assert 'href="/confidentialite"' in en and "Privacy policy (in French)" in en


def test_politique_de_confidentialite_decrit_ce_qui_est_en_place(client, reglages):
    texte = re.sub(r"\s+", " ", _texte(client.get("/confidentialite").text))
    for attendu in ("page ou site d'où tu viens", "paramètres de campagne (utm)", "3 ans après ta demande",
                    "Cookie de session", "Cookie de langue", "stockage de session"):
        assert attendu in texte, attendu
    assert "serveur commun d'ASphere" not in texte   # rien n'est transmis tant que le backend n'est pas réglé
    reglages(contact_backend_url="https://backend.example.org/contact/voilaclip", **MESURE)
    texte = re.sub(r"\s+", " ", _texte(client.get("/confidentialite").text))
    for attendu in ("serveur commun d'ASphere", "hébergé aux États-Unis", "Avec ton accord seulement",
                    "refuser est aussi simple qu'accepter", "ton navigateur n'appelle aucun autre domaine"):
        assert attendu in texte, attendu
