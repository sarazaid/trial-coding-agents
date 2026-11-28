"""Page « Faire ses shorts soi-même avec Claude Code, ou avec VoilaClip » (lot « comparatif », 21/11/2026) : six
langues, plan du site, llms.txt, données structurées, mots interdits ; question facultative de l'inscription
(« Qu'utilisais-tu avant ? »), origine des inscriptions, décompte de /admin/croissance ; lien des articles sur GTA.
Aucun appel réseau."""
import html as html_lib
import json
import re
import time
import unicodedata
import xml.etree.ElementTree as ET

import pytest
from conftest import login
from interdits import trouves

from voilaclip import i18n

CHEMINS = {"fr": "/faire-ses-shorts-soi-meme", "en": "/en/make-your-own-shorts", "es": "/es/hacer-tus-propios-shorts",
           "de": "/de/shorts-selbst-machen", "it": "/it/short-fai-da-te", "pt": "/pt/fazer-os-teus-shorts"}
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "x": "http://www.w3.org/1999/xhtml"}
MDP = "un-bon-secret-2026"

# Ce que la page ne nomme jamais : nos fournisseurs et prestataires (l'hébergeur ne l'est que dans les mentions
# légales), et aucun concurrent — ni outil, ni « skill », ni dépôt, ni entreprise (veille du 21/11/2026).
FOURNISSEURS_EN_PLUS = {
    "scaleway": r"(?<![a-z])scaleway", "stripe": r"(?<![a-z])stripe(?![a-z])", "openpanel": r"open ?panel",
    "heroku": r"heroku", "revenue os": r"revenue ?os(?![a-z])", "nvidia": r"nvidia", "rtx": r"(?<![a-z])rtx(?![a-z])",
    "opus clip": r"opus ?clip", "klipr": r"klipr", "moqi": r"(?<![a-z])moqi", "openclip": r"open ?clip",
    "clipspeed": r"clip ?speed", "clips kitty": r"clips? ?kitty", "cutroom": r"cutroom", "github": r"github",
    "skill": r"(?<![a-z])skills?(?![a-z])", "vossashtonai": r"vossashton", "bodila": r"bodila",
}
# Ni superlatif, ni promesse de vitesse ou d'exclusivité, ni « conforme » (aux conditions des plateformes), dans
# aucune langue. Lus sur le texte sans accents (« plus rapide », « más rápido » → « mas rapido »).
SUPERLATIFS = {
    "fr": (r"\bmeilleur", r"\bplus rapide", r"\bplus vite\b", r"\b(?:le|la|les) seul(?:e|s|es)?\b", r"\bnumero un\b",
           r"\bn ?° ?1\b", r"\bgaranti", r"\bconforme", r"\brevolutionnaire"),
    "en": (r"\bbest\b", r"\bfaster\b", r"\bfastest\b", r"\bthe only\b", r"\bnumber one\b", r"\bguarantee",
           r"\bcompliant\b", r"\brevolutionary\b"),
    "es": (r"\bmejor(?:es)?\b", r"\bmas rapid[oa]", r"\b(?:el|la) unic[oa]\b", r"\bgarantiza", r"\bconforme\b"),
    "de": (r"\bbeste", r"\bschneller\b", r"\bschnellste", r"\b(?:der|die|das) einzige", r"\bgarantiert", r"\bkonform"),
    "it": (r"\bmiglior[ei]\b", r"\bpiu (?:veloce|rapid[oa])", r"\b(?:l'|il |la )unic[oa]\b", r"\bil solo\b",
           r"\bgarantit", r"\bconforme\b"),
    "pt": (r"\bmelhor(?:es)?\b", r"\bmais rapid[oa]", r"\b(?:o|a) unic[oa]\b", r"\bgarantid", r"\bconforme\b"),
}


def _normal(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texte.lower()) if not unicodedata.combining(c))


def _texte(html: str) -> str:
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.DOTALL)
    html = re.sub(r"<svg\b.*?</svg>", " ", html, flags=re.DOTALL)
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html)))


def _esp(texte: str) -> str:
    """Espaces (insécables comprises) ramenées à une seule, comme dans `_texte`."""
    return re.sub(r"\s+", " ", texte)


def _contenu(html: str) -> str:
    """Le contenu PROPRE à la page : du début de <main> jusqu'aux cartes « À voir aussi » (textes d'autres pages)."""
    main = html.split('id="contenu"', 1)[1].split("</main>", 1)[0]
    return main.split('class="feats"', 1)[0]


def _graphe(html: str) -> list[dict]:
    (bloc,) = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.DOTALL)
    data = json.loads(bloc)
    assert data["@context"] == "https://schema.org"
    return data["@graph"]


def _textes_propres(lang: str) -> dict[str, str]:
    """Les textes de la page dans cette langue (dictionnaire), et le lien du pied de page."""
    catalogue = i18n.catalogs()[lang]
    return {cle: str(valeur) for cle, valeur in catalogue.items()
            if cle.startswith("site.comparatif.") or cle == "commun.pied.comparatif"}


# ---------------------------------------------------------------- la page

def test_la_page_repond_dans_les_six_langues_avec_son_tableau_ses_questions_et_ses_appels(client):
    assert {lang: i18n.page_url("comparatif", lang) for lang in i18n.LANGS} == CHEMINS
    for lang, chemin in CHEMINS.items():
        r = client.get(chemin)
        assert r.status_code == 200, chemin
        page = r.text
        assert f'<html lang="{lang}">' in page and len(re.findall(r"<h1[\s>]", page)) == 1, chemin
        assert f'<link rel="canonical" href="http://testserver{chemin}">' in page
        assert page.count('rel="alternate"') == 7                       # six langues et x-default
        assert '<link rel="stylesheet" href="/static/css/comparatif.css?v=1">' in page
        # Le tableau des deux voies : dix questions, deux colonnes ; six questions fréquentes.
        assert page.count('<th scope="row">') == 10 and page.count('class="cmp__vc"') == 11, chemin
        assert page.count('<details class="qa"') == 6, chemin
        # L'essai depuis cette page se reconnaît (en tête et en bas) ; liens vers les tarifs et les pages d'offre.
        assert page.count('href="/inscription?depuis=comparatif" data-track="clic_cta" data-offre="essai"') == 2, chemin
        for autre in ("tarifs", "detection", "montage", "publication"):
            assert f'href="{i18n.page_url(autre, lang)}"' in page, (chemin, autre)
        texte = _texte(page)
        assert "Claude Code" in texte and "{marque}" not in page and "{url_" not in page, chemin
        assert _esp(i18n.t("site.comparatif.note", lang, marque="VoilaClip")) in texte, chemin
    assert client.get("/en/faire-ses-shorts-soi-meme").status_code == 404
    assert client.get("/static/css/comparatif.css").status_code == 200


def test_le_pied_de_page_mene_a_la_page_sans_toucher_au_menu(client):
    for lang in i18n.LANGS:
        page = client.get(i18n.page_url("accueil", lang)).text
        pied = page.split('<footer class="foot">', 1)[1]
        entete = page.split('<header class="nav"', 1)[1].split("</header>", 1)[0]
        assert f'href="{CHEMINS[lang]}"' in pied and f'href="{CHEMINS[lang]}"' not in entete, lang
        assert i18n.t("commun.pied.comparatif", lang, marque="VoilaClip") in html_lib.unescape(pied), lang


def test_la_page_est_au_plan_du_site_dans_llms_txt_et_datee(client):
    from voilaclip.web import site
    r = client.get("/sitemap.xml")
    plan = {url.find("s:loc", NS).text: url for url in ET.fromstring(r.text).findall("s:url", NS)}
    for lang, chemin in CHEMINS.items():
        url = plan[f"http://testserver{chemin}"]
        versions = {lien.get("hreflang"): lien.get("href") for lien in url.findall("x:link", NS)}
        assert versions == {**{code: f"http://testserver{c}" for code, c in CHEMINS.items()},
                            "x-default": "http://testserver/faire-ses-shorts-soi-meme"}, lang
        # Date de contenu vraie (voilaclip/web/lastmod.json, `python -m scripts.lastmod`).
        assert site.lastmod("comparatif", lang) is not None, lang
        assert url.find("s:lastmod", NS).text == site.lastmod("comparatif", lang).isoformat()
    llms = client.get("/llms.txt").text
    for lang, chemin in CHEMINS.items():
        assert f"](http://testserver{chemin}) : " in llms, lang
    assert "claude code" in llms.lower() and not trouves(llms)
    assert site.page_named("comparatif").in_llms and "comparatif" in {p.name for p in site.offres("fr")}


def test_donnees_structurees_valides_dans_chaque_langue(client):
    for lang, chemin in CHEMINS.items():
        page = client.get(chemin).text
        graphe = _graphe(page)
        noeuds = {n["@type"]: n for n in graphe if n["@type"] != "LocalBusiness"}
        assert sorted(n["@type"] for n in graphe) == sorted(
            ["Organization", "LocalBusiness", "LocalBusiness", "SoftwareApplication", "BreadcrumbList", "FAQPage",
             "WebPage", "WebSite"]), lang
        assert "offers" not in noeuds["SoftwareApplication"]                 # aucun prix hors des pages qui les montrent
        assert noeuds["WebPage"]["url"] == f"http://testserver{chemin}"
        assert noeuds["WebPage"]["name"] == i18n.t("site.comparatif.titre", lang, marque="VoilaClip")
        assert noeuds["WebPage"]["inLanguage"] == ("fr-FR" if lang == "fr" else lang)
        fil = noeuds["BreadcrumbList"]["itemListElement"]
        assert [e["item"] for e in fil] == [i18n.absolute("accueil", lang), f"http://testserver{chemin}"]
        assert fil[1]["name"] == i18n.t("site.comparatif.repere", lang)
        questions = noeuds["FAQPage"]["mainEntity"]
        texte = _texte(page)
        assert len(questions) == 6
        for q in questions:
            assert q["@type"] == "Question" and _esp(q["name"]) in texte and q["acceptedAnswer"]["@type"] == "Answer"
            assert q["acceptedAnswer"]["text"] and "<" not in q["acceptedAnswer"]["text"]


def test_aucun_fournisseur_aucun_concurrent_aucun_superlatif_aucun_chiffre_non_prouve(client):
    """La page dit ce que demande chaque voie, sans rien enjoliver : ni nom de nos fournisseurs ou de nos
    modèles, ni concurrent, ni « meilleur », « plus rapide », « le seul » (et leurs équivalents), et aucun
    chiffre : les « 16 Go conseillés » d'abord écrits ne s'appuyaient sur aucune source qu'on puisse montrer
    (relecture du 21/11/2026). Claude Code n'y est nommé que comme tel."""
    for lang, chemin in CHEMINS.items():
        page = client.get(chemin).text
        assert trouves(page, lang, FOURNISSEURS_EN_PLUS) == [], (lang, trouves(page, lang, FOURNISSEURS_EN_PLUS))
        normal = _normal(page)
        assert not re.findall(r"claude(?![\s\xa0]+code)", normal), lang        # « Claude Code », jamais « Claude » seul
        propres = _textes_propres(lang)
        assert len(propres) > 120, lang
        a_lire = [_normal(_texte(_contenu(page))), *(_normal(re.sub(r"<[^>]+>", " ", v)) for v in propres.values())]
        for motif in SUPERLATIFS[lang]:
            for texte in a_lire:
                assert not re.search(motif, texte), (lang, motif, re.search(motif, texte) and texte[:200])
        chiffres = {n for v in propres.values() for n in re.findall(r"\d+", re.sub(r"<[^>]+>", " ", v))}
        assert chiffres == set(), (lang, chiffres)        # (le bouton d'essai commun dit la durée réglée de l'essai)


def test_la_page_dit_l_exception_de_la_publication_automatique(client):
    """« Rien ne part sans ta validation » n'est vrai qu'avec une exception : la règle « publier seul au-dessus d'un
    score » des formules qui l'ont (`billing.Plan.autopublish`, `pipeline._maybe_autopublish`), que les autres pages
    du site disent aussi (relecture du 21/11/2026). La carte et la ligne du tableau la disent dans chaque langue, la
    carte avec le nom que la règle porte sur la page YouTube."""
    from voilaclip import billing
    formules = [p.name for p in billing.PLANS.values() if p.autopublish]
    assert formules == ["Pro", "Studio"]
    for lang, chemin in CHEMINS.items():
        regle = re.search(r"[«“„]\xa0?(.+?)\xa0?[»”“]", i18n.t("site.youtube.faq.q1.r_html", lang)).group(1)
        carte = i18n.t("site.comparatif.s2.e4.texte_html", lang, marque="VoilaClip")
        ligne = i18n.t("site.comparatif.s3.l6.vc_html", lang, marque="VoilaClip")
        assert regle in carte, (lang, regle, carte)
        for nom in formules:
            assert nom in carte and nom in ligne, (lang, nom)
        texte = _texte(client.get(chemin).text)
        assert _esp(carte) in texte and _esp(ligne) in texte, lang


def test_le_redacteur_du_blog_ne_se_voit_pas_proposer_la_page(env):
    """La page nomme Claude Code, que le contrôle des articles refuse (`blog.FOURNISSEURS`) : elle n'est ni parmi les
    pages qu'un article doit lier, ni dans la consigne du rédacteur (relecture du 21/11/2026). Le lien vers elle ne
    vient que du gabarit des articles sur GTA (voir plus bas)."""
    from voilaclip import blog
    assert "comparatif" in blog.PAGES_HORS_BLOG and "/faire-ses-shorts-soi-meme" not in blog.pages_offre()
    assert len(blog.pages_offre()) == 10
    for zone in ("", "Metz"):
        consigne = blog.consigne("monter un short de gta rp depuis un live", zone)
        assert blog.FOURNISSEURS.search(consigne) is None, (zone, blog.FOURNISSEURS.search(consigne))
        assert "/faire-ses-shorts-soi-meme" not in consigne, zone


def test_les_textes_de_la_page_sont_traduits_dans_chaque_langue():
    fr = _textes_propres("fr")
    for lang in ("en", "es", "de", "it", "pt"):
        autres = _textes_propres(lang)
        assert set(autres) == set(fr), lang
        identiques = [cle for cle, v in autres.items() if v == fr[cle] and v.strip() not in ("Terminal",)]
        assert len(identiques) <= 3, (lang, identiques)                 # quelques mots communs, pas des phrases
        for cle in ("site.comparatif.titre", "site.comparatif.description", "site.comparatif.h1",
                    "site.comparatif.s1.chapo_html", "site.comparatif.faq.q3.r_html"):
            assert autres[cle] != fr[cle], (lang, cle)
            assert lang == "en" or autres[cle] != _textes_propres("en")[cle], (lang, cle)
    # Tutoiement partout, comme le reste du site.
    assert "tu " in fr["site.comparatif.chapo"] and " vous " not in " ".join(fr.values())
    assert " Sie " not in " ".join(_textes_propres("de").values())
    assert " usted" not in " ".join(_textes_propres("es").values()).lower()


# ---------------------------------------------------------------- inscription : « Qu'utilisais-tu avant ? »

@pytest.fixture()
def leger(monkeypatch):
    """Hachage allégé et limitation de débit levée, comme dans tests/test_comptes.py."""
    from voilaclip import motdepasse
    from voilaclip.web import debit, limite
    monkeypatch.setattr(limite, "REGLES", ())
    monkeypatch.setattr(motdepasse, "N", 2 ** 8)
    monkeypatch.setattr(motdepasse, "_dummy", None)
    monkeypatch.setattr(debit, "allow", lambda *args, **kwargs: True)   # plusieurs inscriptions dans un même test
    debit.reset()
    yield
    debit.reset()


def _marque(age: float = 10) -> str:
    from voilaclip.web import inscription
    return inscription._stamp(time.time() - age)


def _inscrire(client, email, **champs):
    donnees = {"email": email, "password": MDP, "nom": "", "started": _marque(), **champs}
    return client.post("/inscription", data=donnees, follow_redirects=False)


def _reglages_du_compte(email: str) -> dict:
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        return dict(s.query(User).filter_by(email=email).one().account.settings or {})


def _autre_navigateur(client):
    from fastapi.testclient import TestClient
    autre = TestClient(client.app, base_url="http://testserver")
    autre.headers.update({"Origin": "http://testserver"})
    return autre


def test_la_question_est_facultative_et_rangee_avec_le_compte(client, leger):
    from voilaclip import inscriptions
    page = client.get("/inscription").text
    select = re.search(r'<select class="sel" id="i-avant" name="avant">(.*?)</select>', page, flags=re.DOTALL)
    assert select and "required" not in select.group(0)
    valeurs = re.findall(r'<option value="([a-z]*)"', select.group(1))
    assert valeurs == ["", *inscriptions.AVANT] == ["", "rien", "twitch", "ia", "monteur", "outil", "autre"]
    assert '<option value="" selected>' in select.group(1)                 # rien n'est choisi d'office
    assert i18n.t("app.avant.question", "fr") in html_lib.unescape(page)
    # Le formulaire dit que la question est posée (champ caché) : un choix laissé vide n'arrive pas au serveur.
    posee = {inscriptions.CHAMP_POSEE: "1"}
    assert f'<input type="hidden" name="{inscriptions.CHAMP_POSEE}" value="1">' in page
    # Une réponse : gardée sur l'espace créé. Le formulaire envoyé sans choix, ou avec une valeur hors liste : la
    # question est notée « posée sans réponse » (""), jamais la valeur reçue (relecture du 21/11/2026).
    assert _inscrire(client, "lea@example.org", avant="ia", **posee).headers["location"] == "/app"
    assert _reglages_du_compte("lea@example.org")["avant"] == "ia"
    for n, valeur in enumerate(("", "pirate<script>")):
        autre = _autre_navigateur(client)
        assert _inscrire(autre, f"sans{n}@example.org", avant=valeur, **posee).headers["location"] == "/app"
        assert _reglages_du_compte(f"sans{n}@example.org")["avant"] == ""
    # Sans le formulaire qui montre la question (page d'avant la question, script) : rien n'est noté.
    autre = _autre_navigateur(client)
    assert _inscrire(autre, "muet@example.org").headers["location"] == "/app"
    assert "avant" not in _reglages_du_compte("muet@example.org")
    # Après un refus (mot de passe trop court), le choix revient tel quel.
    autre = _autre_navigateur(client)
    r = autre.post("/inscription", data={"email": "court@example.org", "password": "court", "started": _marque(),
                                         "avant": "monteur"}, follow_redirects=False)
    assert r.status_code == 400 and '<option value="monteur" selected>' in r.text


def test_la_question_existe_dans_les_six_langues(client):
    for lang in i18n.LANGS:
        client.post("/langue", data={"langue": lang, "suite": "/inscription"})
        page = client.get("/inscription").text
        assert f'<html lang="{lang}">' in page
        lu = html_lib.unescape(page)
        assert i18n.t("app.avant.question", lang) in lu, lang
        for cle in ("aucune", "choix.rien", "choix.twitch", "choix.ia", "choix.monteur", "choix.outil", "choix.autre"):
            assert i18n.t(f"app.avant.{cle}", lang) in lu, (lang, cle)
    textes = {lang: i18n.t("app.avant.question", lang) for lang in i18n.LANGS}
    assert len(set(textes.values())) == 6


def test_la_liste_d_attente_ne_pose_pas_la_question(client, monkeypatch):
    import dataclasses

    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, signup_mode="liste"))
    page = client.get("/inscription").text
    assert 'name="email"' in page and 'name="avant"' not in page and 'name="avant_posee"' not in page


def test_la_politique_de_confidentialite_declare_ce_que_l_inscription_note(client):
    """L'origine (`?depuis=`, utm, sinon la page lue dans Referer) et la réponse à « avant » sont gardées sur
    l'espace : la politique le dit, et ne laisse plus croire que la provenance ne part qu'avec le formulaire de
    contact (relecture du 21/11/2026)."""
    texte = _texte(client.get("/confidentialite").text)
    ligne = texte.split("Inscription : ", 1)[1].split("Autorisations des réseaux reliés", 1)[0]
    for attendu in ("la page de notre site ou le bouton d'où tu viens", "jamais une adresse complète",
                    "paramètres de campagne (utm)", _esp(i18n.t("app.avant.question", "fr")), "Intérêt légitime",
                    "facultative", "Durée du compte"):
        assert attendu in ligne, attendu
    cookies = texte.split("Cookies et stockage dans ton navigateur", 1)[1]
    assert "jusqu'à la création de ton espace" in cookies and "l'inscription ne le lit pas" in cookies
    assert "Ils ne nous parviennent que si tu envoies le formulaire de contact" not in cookies


def test_noter_avant_distingue_question_posee_et_jamais_vue(env):
    """Google, Twitch et la liste d'attente ne montrent pas la question : leur espace ne porte pas la clé, et ne
    compte donc pas dans « Sans réponse » (relecture du 21/11/2026)."""
    from voilaclip import inscriptions
    from voilaclip.models import Account
    jamais = Account(name="a", settings={"origine": {"depuis": "comparatif"}})
    assert inscriptions.noter_avant(jamais, None) is False and inscriptions.noter_avant(jamais, "") is False
    assert jamais.settings == {"origine": {"depuis": "comparatif"}}
    vide = Account(name="b", settings={})
    assert inscriptions.noter_avant(vide, "  ", posee=True) is True and vide.settings == {"avant": ""}
    repondu = Account(name="c", settings=None)
    assert inscriptions.noter_avant(repondu, "monteur") is True and repondu.settings == {"avant": "monteur"}
    assert inscriptions.noter_avant(None, "ia", posee=True) is False


# ---------------------------------------------------------------- origine des inscriptions

def test_l_inscription_venue_de_la_page_se_reconnait(client, leger):
    """Le bouton de la page porte `?depuis=comparatif` ; celui de l'en-tête, non : c'est la page d'où vient le
    clic (Referer, même origine) qui le dit. Un autre site, ou une origine déjà notée, ne change rien."""
    client.get("/inscription?depuis=comparatif")
    _inscrire(client, "bouton@example.org")
    assert _reglages_du_compte("bouton@example.org")["origine"]["depuis"] == "comparatif"
    for n, (referent, attendu) in enumerate((
            ("http://testserver/en/make-your-own-shorts", "comparatif"),
            ("http://testserver/de/shorts-selbst-machen?utm_x=1#bas", "comparatif"),
            ("http://testserver/blog/mon-article", "blog-mon-article"),
            ("https://ailleurs.example/faire-ses-shorts-soi-meme", None),
            ("http://testserver/app/videos", None))):
        autre = _autre_navigateur(client)
        autre.get("/inscription", headers={"Referer": referent})
        _inscrire(autre, f"entete{n}@example.org")
        origine = _reglages_du_compte(f"entete{n}@example.org").get("origine")
        assert (origine or {}).get("depuis") == attendu, referent
    # Une origine déjà gardée (bouton d'un article) l'emporte sur la page d'où vient le clic suivant.
    autre = _autre_navigateur(client)
    autre.get("/inscription?depuis=blog-un-article")
    autre.get("/connexion", headers={"Referer": "http://testserver/faire-ses-shorts-soi-meme"})
    _inscrire(autre, "article@example.org")
    assert _reglages_du_compte("article@example.org")["origine"]["depuis"] == "blog-un-article"


def test_page_de_ne_rend_qu_un_nom_de_page_de_notre_site(env):
    from voilaclip.web import site
    assert site.page_de("http://testserver/faire-ses-shorts-soi-meme") == "comparatif"
    assert site.page_de("http://testserver/pt/fazer-os-teus-shorts/") == "comparatif"
    assert site.page_de("http://testserver/") == site.page_de("http://testserver/en") == "accueil"
    assert site.page_de("http://testserver/de/preise?x=1") == "tarifs"
    assert site.page_de("http://testserver/blog/un-article") == "blog-un-article"
    for adresse in ("", "pas une adresse", "/tarifs", "https://ailleurs.example/tarifs", "http://testserver/app",
                    "http://testserver/inscription", "http://testserver/connexion", "http://[::1"):
        assert site.page_de(adresse) == "", adresse


# ---------------------------------------------------------------- décompte de /admin/croissance

def test_le_decompte_des_reponses_et_des_origines_sans_donnee_personnelle(client):
    from voilaclip import db, inscriptions
    from voilaclip.models import Account, User
    login(client, "Régie")
    with db.session() as s:
        admin = s.query(User).filter(User.name == "Régie").one()
        admin.is_admin = True
        admin.account.settings = {**(admin.account.settings or {}), "interne": True}
        for nom, reglages in (
                ("Espace-Zeta-1", {"avant": "ia", "origine": {"depuis": "comparatif"}}),
                ("Espace-Zeta-2", {"avant": "ia", "origine": {"utm": {"utm_source": "youtube"}}}),
                ("Espace-Zeta-3", {"avant": "twitch"}),
                ("Espace-Zeta-4", {"avant": ""}),                               # question vue, laissée sans choix
                ("Espace-Zeta-5", {}),                                          # jamais vue : avant la question
                ("Espace-Zeta-6", {"origine": {"depuis": "comparatif"}}),       # jamais vue : Google ou Twitch
                ("Espace-Zeta-interne", {"interne": True, "avant": "rien", "origine": {"depuis": "comparatif"}})):
            s.add(Account(name=nom, settings=reglages))
    with db.session() as s:
        d = inscriptions.decompte(s)
    assert d["comptes"] == 6 and d["question_posee"] == 4                  # ni l'équipe, ni l'administrateur
    # « Sans réponse » : le seul espace qui a vu la question sans y répondre ; ni le 5e, ni le 6e.
    assert {r["cle"]: r["n"] for r in d["avant"]} == {"rien": 0, "twitch": 1, "ia": 2, "monteur": 0, "outil": 0,
                                                      "autre": 0, "": 1}
    assert {r["cle"]: r["n"] for r in d["origines"]} == {"comparatif": 2, "utm:youtube": 1, "": 3}
    page = client.get("/admin/croissance").text
    assert page.count('id="inscriptions"') == 1
    texte = _texte(page)
    for attendu in ("Les inscriptions", "Un outil fait moi-même avec une IA", "Les clips de Twitch", "Sans réponse",
                    "comparatif", "campagne : youtube", "Non notée"):
        assert attendu in texte, attendu
    assert "Espace-Zeta" not in page                                       # des nombres, jamais un espace nommé
    csv_avant = client.get("/admin/croissance?format=csv&tableau=avant").text
    assert "Un outil fait moi-même avec une IA;2" in csv_avant and "Zeta" not in csv_avant
    csv_origine = client.get("/admin/croissance?format=csv&tableau=origines_inscriptions").text
    assert "comparatif;2" in csv_origine


def test_le_decompte_sur_une_base_vide(client):
    from voilaclip import db, inscriptions
    from voilaclip.models import User
    login(client, "Régie")
    with db.session() as s:
        admin = s.query(User).filter(User.name == "Régie").one()
        admin.is_admin = True
        admin.account.settings = {"interne": True}
    with db.session() as s:
        d = inscriptions.decompte(s)
    assert d["comptes"] == 0 and d["question_posee"] == 0 and d["origines"] == []
    texte = _texte(client.get("/admin/croissance").text)
    assert "Aucun espace n'a encore vu la question." in texte and "Aucun espace pour l'instant." in texte


# ---------------------------------------------------------------- articles sur GTA

def test_les_articles_sur_gta_menent_a_la_page(client):
    from voilaclip import db
    from voilaclip.models import Article, now
    with db.session() as s:
        for slug, titre in (("monter-un-short-de-gta-rp", "Monter un short de GTA RP depuis un live"),
                            ("sous-titres-de-clips", "Sous-titres de clips : être lu sans le son")):
            s.add(Article(slug=slug, title=titre, description="d" * 150, body="## Un titre ?\nTexte.",
                          faq=[{"q": "Combien ?", "a": "Peu."}], status="published", published_at=now()))
    gta = client.get("/blog/monter-un-short-de-gta-rp").text
    assert 'data-lien="comparatif"' in gta and 'href="/faire-ses-shorts-soi-meme"' in gta
    assert not trouves(gta) and "claude" not in gta.lower()                # l'article ne nomme aucun outil
    autre = client.get("/blog/sous-titres-de-clips").text
    assert 'data-lien="comparatif"' not in autre
