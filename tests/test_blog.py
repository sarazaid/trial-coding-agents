"""Blog en régime : file des mots-clés, rédacteur (passerelle simulée), garde-fous, publication, cadence,
administration, annonces IndexNow, contrôle du site. Aucun appel réseau : `httpx.post` et la vérification
des liens sont remplacés dans chaque test qui s'en sert."""
import dataclasses
import html
import json
import re
from datetime import timedelta

import httpx
import pytest
from conftest import login

CLE = "0123456789abcdef0123456789abcdef"
MOT_CLE = "comment transformer un live twitch en shorts"
TITRE = "Transformer un live Twitch en shorts sans y passer la nuit"
PHRASE = ("Un live dure souvent plusieurs heures et les bons passages se perdent vite dans la masse des rediffusions "
          "que personne ne prend le temps de revoir en entier. ")       # 28 mots


def _regler(monkeypatch, **valeurs):
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **valeurs))


def _passerelle_reglee(monkeypatch, **valeurs):
    _regler(monkeypatch, llm_base_url="http://passerelle.test/v1", llm_api_key="cle-de-test", **valeurs)


def _corps(offres=("/streamers-twitch", "/tarifs"), connexes=(), zone="", extra="", paragraphes=8) -> str:
    """Un corps d'article : huit paragraphes de 224 mots par défaut (1 850 mots environ) ; moins de
    `paragraphes`, et les derniers ne font plus qu'une phrase ; plus, et ils s'ajoutent à la conclusion."""
    plein = PHRASE * 8
    para = iter([plein] * paragraphes + [PHRASE] * 8)
    blocs = [f"À {zone}, un streamer finit son live tard et n'a plus le courage de monter." if zone else "",
             "## Pourquoi découper ses lives en shorts ?", next(para),
             " ".join(f"Tout est expliqué sur [cette page]({chemin})." for chemin in offres),
             "## Comment repérer les bons moments ?", next(para),
             " ".join(f"À lire aussi : [cet article](/blog/{slug})." for slug in connexes),
             "### Les réactions fortes", next(para),
             "## Quel format choisir pour un short ?", next(para), "- un point\n- **un autre**",
             "## La méthode pas à pas", next(para),
             "## Faut-il publier tous les jours ?", next(para),
             "## Conclusion", next(para), next(para), *([plein] * max(0, paragraphes - 8)), extra]
    return "\n\n".join(bloc for bloc in blocs if bloc)


def _donnees(titre=TITRE, **corps) -> dict:
    description = ("Repère les bons moments de ton live, coupe au plus court et publie en format vertical : la méthode "
                   "pas à pas pour sortir des shorts de chaque live. Essaie dès ce soir sur ta dernière rediffusion.")[:150]
    return {"titre": titre, "description": description,
            "tldr": ("Un short montre un seul moment, qui se comprend sans le reste du live. Coupe au plus court et "
                     "passe au format vertical. Publie régulièrement plutôt que tout d'un coup."),
            "corps": _corps(**corps),
            "faq": [{"q": f"Une question {mot} sur les shorts ?",
                     "a": "Une réponse en deux phrases, assez longue pour dire quelque chose d'utile au lecteur pressé."}
                    for mot in ("courte", "simple", "pratique", "fréquente")],
            "mots_cles": [MOT_CLE, "live twitch en shorts"]}


class Passerelle:
    """Remplace `httpx.post` : rend les réponses prévues, dans l'ordre, et garde les corps reçus."""

    def __init__(self, *reponses):
        self.reponses, self.appels = list(reponses), []

    def __call__(self, url, **kw):
        self.appels.append({"url": url, **kw})
        contenu = self.reponses.pop(0)
        if isinstance(contenu, Exception):
            raise contenu
        texte = contenu if isinstance(contenu, str) else json.dumps(contenu, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": texte}}],
                                         "usage": {"prompt_tokens": 1200, "completion_tokens": 3100}},
                              request=httpx.Request("POST", url))


def _publier(titre=TITRE, zone="Metz", **corps) -> str:
    from voilaclip import blog, db
    with db.session() as s:
        slug = blog.save_draft(s, _donnees(titre, **corps), zone).slug
    with db.session() as s:
        blog.publish(s, slug)
    return slug


def _mot_cle(phrase=MOT_CLE):
    from voilaclip import db
    from voilaclip.models_blog import MotCle
    with db.session() as s:
        k = s.query(MotCle).filter_by(phrase=phrase).one()
        s.expunge(k)
        return k


# ---------------------------------------------------------------- file des mots-clés

def test_starting_keywords_are_long_tail_and_cover_every_zone(env):
    from voilaclip import blog, db
    from voilaclip.models_blog import MotCle
    phrases = [phrase for phrase, _ in blog.MOTS_CLES_DEPART]
    assert len(phrases) >= 30 and len(set(phrases)) == len(phrases)
    assert all(len(phrase.split()) >= 4 for phrase in phrases)
    sujets = re.compile(r"stream|twitch|clip|short|live|reels|gaming")
    assert all(sujets.search(phrase) for phrase in phrases)
    zones = {zone for _, zone in blog.MOTS_CLES_DEPART if zone}
    assert zones == set(blog.ZONES) == set(blog.NIVEAUX)             # chaque zone des deux établissements a le sien
    assert {blog.NIVEAUX[z] for z in zones} == {"ville", "département", "région"}
    for phrase, zone in blog.MOTS_CLES_DEPART:                        # un mot-clé ancré nomme sa zone
        assert not zone or blog._sans_accents(zone) in blog._sans_accents(phrase), phrase
    with db.session() as s:                                           # posés en base au démarrage, une seule fois
        assert s.query(MotCle).count() == len(phrases)
        assert blog.prochain_mot_cle(s).phrase == phrases[0]
    db.init_db()
    with db.session() as s:
        assert s.query(MotCle).count() == len(phrases)


def test_a_keyword_is_added_once_and_needs_four_words(env):
    from voilaclip import blog, db
    with db.session() as s:
        k = blog.ajouter_mot_cle(s, "  Clips de stream   Apex en short vertical ", "Metz")
        assert k.phrase == "clips de stream apex en short vertical" and k.zone == "Metz" and k.status == "libre"
        for refuse in ("clip twitch court", "clips de stream apex en short vertical", MOT_CLE):
            with pytest.raises(blog.ArticleRefused):
                blog.ajouter_mot_cle(s, refuse)
        with pytest.raises(blog.ArticleRefused):
            blog.ajouter_mot_cle(s, "un autre mot-clé de quatre mots", "Lyon")


# ---------------------------------------------------------------- garde-fous

def test_slug_is_cut_on_a_separator_and_drops_trailing_stop_words():
    from voilaclip import blog
    assert blog.slugify("Monter ses lives en shorts : par où commencer") == "monter-ses-lives-en-shorts-par-ou-commencer"
    long = "Streamer à Thionville : transformer ses lives Twitch en clips verticaux pour les réseaux"
    slug = blog.slugify(long)
    assert len(slug) <= blog.SLUG_MAX and long.lower().startswith("streamer") and slug.startswith("streamer-a-thionville")
    assert slug == "streamer-a-thionville-transformer-ses-lives-twitch-en-clips-verticaux"   # coupé entre deux mots
    assert blog.slugify("Les mythes du clip et") == "les-mythes-du-clip"
    assert blog.slugify("Shorts de stream : l'investissement est", 30) == "shorts-de-stream"
    assert blog.slugify("Publier ses clips sur TikTok sans y passer la soirée et", 40) == "publier-ses-clips-sur-tiktok"
    assert blog.slugify("Économies et compétences clés") == "economies-et-competences-cles"   # accents gardés lisibles


def test_checks_refuse_lengths_and_every_forbidden_thing(env):
    from voilaclip import blog
    d = _donnees()
    assert blog.controler(d, MOT_CLE) == []
    assert blog.check(d["titre"], d["description"], d["corps"], d["faq"], tldr=d["tldr"]) == []

    def motifs(**change):
        return " | ".join(blog.controler({**d, **change}, MOT_CLE))

    assert "titre de 63 caractères (62 au plus)" in motifs(titre="Transformer un live Twitch en shorts " + "x" * 26)
    assert "description de 139 caractères (140 à 160)" in motifs(description="d" * 139)
    assert "description de 161 caractères (140 à 160)" in motifs(description="d" * 161)
    assert "mots (1600 à 2200 attendus)" in motifs(corps=_corps(paragraphes=6))
    assert "mots (1600 à 2200 attendus)" in motifs(corps=_corps(paragraphes=14))
    assert "attendus" not in motifs(corps=_corps(paragraphes=11))    # 2 520 mots : un modèle compte mal, on accepte
    for interdit, motif in (
            ("73 % des streamers abandonnent.", "chiffre, pourcentage ou étude sans source"),
            ("Près de 40 pour cent des clips sont vus.", "chiffre, pourcentage"),
            ("Un streamer sur deux abandonne.", "chiffre, pourcentage"),
            ("Les clips sont vus 3 fois plus.", "chiffre, pourcentage"),
            ("Des millions de vues t'attendent.", "chiffre, pourcentage"),
            ("Selon une étude récente, le format court domine.", "chiffre, pourcentage"),
            ("« Ça a changé ma chaîne », raconte un streamer.", "témoignage"),
            ("Un témoignage parmi d'autres.", "témoignage"),
            ("Un outil révolutionnaire.", "superlatif creux"),
            ("C'est le meilleur outil du moment.", "superlatif creux"),
            ("Grâce à OpenAI, tout va vite.", "nom d'outil"),
            ("Le modèle GPT-5 écrit les titres.", "nom d'outil"),
            ("La transcription passe par Whisper.", "nom d'outil"),
            ("Profite de 14 jours d'essai.", "renvoie vers /tarifs"),          # depuis le 20/11/2026 : les prix changent
            ("J'ai testé cette méthode sur mes lives.", "récit à la première personne")):
        assert "interdit" in motifs(corps=_corps(extra=interdit)) and motif in motifs(corps=_corps(extra=interdit)), interdit
    assert "interdit" in motifs(titre="Live Twitch en shorts : 80 % de temps gagné")
    assert "interdit" in motifs(faq=[*d["faq"][:3], {"q": "Et les avis clients ?", "a": d["faq"][0]["a"]}])
    # Ce qui n'est PAS un chiffre de marché passe : formats, durées, « sur trois réseaux ».
    assert motifs(corps=_corps(extra="Un short en 9:16 de 30 secondes, publié sur trois réseaux, en 1080x1920, "
                                     "pendant 14 jours de suite.")) == ""
    # Un chiffre qui NOMME et DATE sa source passe les contrôles… et sera relu par une personne.
    source = "D'après l'Arcom (rapport de 2025), 60 % des jeunes regardent des vidéos courtes."
    assert motifs(corps=_corps(extra=source)) == "" and blog.a_un_chiffre_source(source)
    assert "interdit" in motifs(corps=_corps(extra="D'après l'Arcom, 60 % des jeunes regardent des vidéos courtes."))
    assert not blog.a_un_chiffre_source(d["corps"])


def test_checks_refuse_missing_structure_and_bad_links(env):
    from voilaclip import blog
    d = _donnees()

    def motifs(articles=(), **change):
        return " | ".join(blog.controler({**d, **change}, MOT_CLE, articles=articles))

    assert "moins de deux liens vers les pages d'offre" in motifs(corps=_corps(offres=("/tarifs",)))
    assert "5 pages d'offre liées (2 ou 3" in motifs(corps=_corps(offres=("/tarifs", "/jeux", "/contact", "/youtube-shorts",
                                                                              "/tiktok-reels")))
    assert motifs(corps=_corps(offres=("/tarifs", "/jeux", "/contact", "/youtube-shorts"))) == ""    # 4 : accepté
    assert motifs(corps=_corps(offres=("/montage-shorts", "/posts-et-publication", "/detection-moments-forts"))) == ""
    assert "lien interne vers une page inconnue ou à ne pas lier : /connexion" in motifs(
        corps=_corps(extra="[Se connecter](/connexion)"))
    assert "/blog/article-fantome" in motifs(corps=_corps(connexes=("article-fantome",)))
    assert "0 lien(s) vers un article connexe (1 ou 2" in motifs(articles=["un-vrai-article"])
    assert motifs(articles=["un-vrai-article"], corps=_corps(connexes=("un-vrai-article",))) == ""
    assert "résumé « tldr » de 2 mots" in motifs(tldr="Trop court.")
    assert "FAQ : 3 à 6 questions" in motifs(faq=d["faq"][:2])
    assert "FAQ : 3 à 6 questions" in motifs(faq=[*d["faq"][:3], {"q": "Sans point d'interrogation", "a": d["faq"][0]["a"]}])
    sans_questions = d["corps"].replace(" ?\n", "\n")
    assert "intertitres « ## » sur 6 sont des questions" in motifs(corps=sans_questions)
    assert "titre de niveau 1" in motifs(corps="# Un grand titre\n\n" + d["corps"])
    assert "le titre ne reprend pas le mot-clé" in motifs(titre="Dix idées pour occuper tes soirées de rediffusion")
    assert "la zone « Metz » n'est citée" in " | ".join(blog.controler(d, MOT_CLE, "Metz"))
    assert blog.controler({**d, "corps": _corps(zone="Metz")}, MOT_CLE, "Metz") == []
    assert "lien externe hors des sources admises" in motifs(corps=_corps(extra="[pub](https://pub.example.com/x)"))
    # Les dix pages publiques peuvent être liées, pas seulement les anciennes ; jamais « comparatif », qui nomme
    # Claude Code (relecture du 21/11/2026) : un article qui la lie est refusé comme une page à ne pas lier.
    assert set(blog.pages_offre()) == {"/", "/streamers-twitch", "/youtube-shorts", "/tiktok-reels", "/jeux", "/tarifs",
                                       "/detection-moments-forts", "/montage-shorts", "/posts-et-publication", "/contact"}
    assert "lien interne vers une page inconnue ou à ne pas lier : /faire-ses-shorts-soi-meme" in motifs(
        corps=_corps(extra="[le faire soi-même](/faire-ses-shorts-soi-meme)"))


def test_external_links_are_checked_or_removed(env):
    from voilaclip import blog
    corps = ("Voir [l'aide de Twitch](https://help.twitch.tv/s/article/clips), [une page morte](https://help.twitch.tv/404), "
             "[un site inconnu](https://exemple-inconnu.test/page), [en clair](http://help.twitch.tv/s) et [les tarifs](/tarifs).")
    vus = []

    def repond(url):
        vus.append(url)
        return not url.endswith("/404")

    propre, retires = blog.liens_verifies(corps, repond)
    assert propre == ("Voir [l'aide de Twitch](https://help.twitch.tv/s/article/clips), une page morte, "
                      "un site inconnu, en clair et [les tarifs](/tarifs).")
    assert retires == ["https://help.twitch.tv/404", "https://exemple-inconnu.test/page", "http://help.twitch.tv/s"]
    assert vus == ["https://help.twitch.tv/s/article/clips", "https://help.twitch.tv/404"]   # seuls les sites admis sont lus


# ---------------------------------------------------------------- rédacteur (passerelle simulée)

def test_a_full_address_to_our_own_pages_becomes_a_relative_link(env):
    """Essai réel du 15/11 : le modèle écrivait `https://voilaclip.com/tarifs` — retiré comme lien externe, donc
    « moins de deux liens vers les pages d'offre », trois fois de suite."""
    from voilaclip import blog
    corps = ("Voir [les tarifs](https://voilaclip.com/tarifs), [Twitch](https://www.voilaclip.fr/streamers-twitch/) "
             "et [la page](http://testserver:8000/jeux?x=1#y), mais ni [ailleurs](https://voilaclip.com/page-inventee) "
             "ni [un autre site](https://exemple.com/tarifs) ; [le blog](https://voilaclip.fr/blog/un-article) passe.")
    propre, retires = blog.liens_verifies(corps, lambda url: True)
    assert "[les tarifs](/tarifs)" in propre and "[Twitch](/streamers-twitch)" in propre and "[la page](/jeux)" in propre
    assert "[le blog](/blog/un-article)" in propre
    assert retires == ["https://voilaclip.com/page-inventee", "https://exemple.com/tarifs"]
    assert "ailleurs ni un autre site" in propre and "voilaclip.com" not in propre
    assert "(/tarifs)" in blog.consigne("comment transformer un live twitch en shorts") and "sans nom de domaine" in blog.REPRISE


def test_title_and_description_get_their_capitals_back(env):
    """Essai réel du 15/11 : titre rendu « comment transformer un live twitch en shorts, sans montage »."""
    from voilaclip import blog
    lu = blog._lire(json.dumps({"titre": "comment transformer un live twitch en shorts, sans montage",
                                "description": "tes vod twitch deviennent des shorts youtube et tiktok avec voilaclip.",
                                "corps": "Un corps."}))
    assert lu["titre"] == "Comment transformer un live Twitch en shorts, sans montage"
    assert lu["description"] == "Tes VOD Twitch deviennent des shorts YouTube et TikTok avec VoilaClip."
    assert blog._noms_propres("« twitch » ou youtube.com/shorts, #tiktok et 3 étapes") == "« Twitch » ou youtube.com/shorts, #tiktok et 3 étapes"
    assert blog._noms_propres("10 erreurs de streamer") == "10 erreurs de streamer"
    assert blog._noms_propres("streamer twitch à metz ou en île-de-france, dans le grand est") == \
        "Streamer Twitch à Metz ou en Île-de-France, dans le Grand Est"
    d = _donnees("Streamer Twitch à Metz se faire connaître avec des shorts 14j", zone="Metz")
    assert "le titre finit par une abréviation" in " | ".join(blog.controler(d, "streamer twitch à metz se faire connaître", "Metz"))
    assert "une vraie phrase de titre" in blog.consigne(MOT_CLE)


def test_writer_needs_the_gateway(env):
    from voilaclip import blog, db
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert article is None and motif == "passerelle IA non configurée"
    assert _mot_cle().status == "libre" and _mot_cle().essais == 0


def test_writer_saves_a_draft_and_uses_its_keyword_once(client, monkeypatch):
    from voilaclip import blog, db
    from voilaclip.models import Article
    _passerelle_reglee(monkeypatch, llm_model="modele-de-test")
    passerelle = Passerelle(_donnees())
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert motif == "" and article.status == "draft" and article.slug == blog.slugify(TITRE)
        slug = article.slug
    envoi = passerelle.appels[0]
    assert envoi["url"] == "http://passerelle.test/v1/chat/completions"
    assert envoi["headers"] == {"Authorization": "Bearer cle-de-test"}
    assert envoi["json"]["model"] == "modele-de-test" and "temperature" not in envoi["json"]
    assert set(envoi["json"]) == {"model", "messages", "response_format", "user", "metadata"}
    assert envoi["json"]["user"] == "voilaclip:site" and envoi["json"]["metadata"]["generation_name"] == "blog"
    consigne = envoi["json"]["messages"][0]["content"]
    assert f"« {MOT_CLE} »" in consigne and "Pas d'ancrage géographique" in consigne
    for chemin in blog.pages_offre():                                   # les dix pages à lier sont dans la consigne
        assert f"  {chemin} : " in consigne
    assert "ne lie aucun article du blog" in consigne
    # Rien dans la consigne que le contrôle refuserait dans l'article (« claude » de la page « comparatif » : 21/11/2026).
    assert blog.FOURNISSEURS.search(consigne) is None, blog.FOURNISSEURS.search(consigne)
    assert "/faire-ses-shorts-soi-meme" not in consigne
    k = _mot_cle()
    assert k.status == "fait" and k.used_at is not None and k.tente_le is not None and k.erreur == ""
    with db.session() as s:
        assert s.query(Article).filter_by(id=k.article_id).one().slug == slug
        assert blog.prochain_mot_cle(s).phrase == blog.MOTS_CLES_DEPART[1][0]   # la file avance
        with pytest.raises(blog.ArticleRefused, match="un mot-clé ne sert qu'à un article"):
            blog.rediger(s, s.merge(k))
    assert client.get(f"/blog/{slug}").status_code == 404                # brouillon : invisible
    assert slug not in client.get("/sitemap.xml").text
    with db.session() as s:
        article = s.query(Article).filter_by(slug=slug).one()
        assert "live\xa0?" not in article.title and "shorts\xa0?" in article.body   # espaces insécables posées
        assert article.keywords == [MOT_CLE, "live twitch en shorts"] and article.zone == ""


def test_writer_gets_two_retries_with_the_exact_reason_then_a_refusal(env, monkeypatch):
    from voilaclip import blog, db
    from voilaclip.models import Article
    _passerelle_reglee(monkeypatch)
    trop_long = _donnees("Transformer un live Twitch en shorts verticaux sans y passer toutes ses nuits")
    chiffre = _donnees(extra="73 % des streamers abandonnent.")
    passerelle = Passerelle(trop_long, "pas du JSON", chiffre, trop_long, _donnees())
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert article is None and "interdit : « 73 % »" in motif.replace("\xa0", " ")
        assert s.query(Article).count() == 0
    assert len(passerelle.appels) == 3                                    # une rédaction, deux reprises, puis refus
    reprise = passerelle.appels[1]["json"]["messages"]
    assert [m["role"] for m in reprise] == ["user", "assistant", "user"]
    assert reprise[2]["content"].endswith(f"titre de {len(trop_long['titre'])} caractères (62 au plus)")
    assert passerelle.appels[2]["json"]["messages"][4]["content"].endswith(blog.ILLISIBLE)
    assert all("temperature" not in appel["json"] for appel in passerelle.appels)
    k = _mot_cle()
    assert k.status == "libre" and k.essais == 1 and "73" in k.erreur and k.article_id is None
    # Deuxième rédaction : une reprise suffit, l'article est gardé ; le mot-clé est servi.
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert motif == "" and article.status == "draft"
    assert len(passerelle.appels) == 5 and _mot_cle().status == "fait"


def test_a_keyword_refused_twice_leaves_the_queue(env, monkeypatch):
    from voilaclip import blog, db
    _passerelle_reglee(monkeypatch)
    court = _donnees(paragraphes=6)
    monkeypatch.setattr(httpx, "post", Passerelle(*[court] * 6))
    for essais, etat in ((1, "libre"), (2, "refuse")):
        with db.session() as s:
            assert blog.tenter(s)[0] is None
        assert (_mot_cle().essais, _mot_cle().status) == (essais, etat)
    with db.session() as s:
        assert blog.prochain_mot_cle(s).phrase == blog.MOTS_CLES_DEPART[1][0]


def test_writer_links_related_articles_and_anchors_the_zone(env, monkeypatch):
    from voilaclip import blog, db
    _passerelle_reglee(monkeypatch)
    en_ligne = _publier("Sous-titres de clips : la méthode pour être lu sans le son")
    k = blog.MOTS_CLES_DEPART[1]
    assert k == ("streamer twitch à metz se faire connaître avec des shorts", "Metz")
    titre = "Streamer Twitch à Metz : se faire connaître avec des shorts"
    sans_lien = _donnees(titre, zone="Metz")
    avec_lien = _donnees(titre, zone="Metz", connexes=(en_ligne,))
    passerelle = Passerelle(sans_lien, avec_lien)
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        from voilaclip.models_blog import MotCle
        article, motif = blog.tenter(s, s.query(MotCle).filter_by(phrase=k[0]).one())
        assert motif == "" and article.zone == "Metz" and f"(/blog/{en_ligne})" in article.body
    consigne = passerelle.appels[0]["json"]["messages"][0]["content"]
    assert "les streamers de Metz (ville)" in consigne and "N'invente AUCUN lieu" in consigne
    assert f"  /blog/{en_ligne} : Sous-titres de clips" in consigne
    assert "0 lien(s) vers un article connexe" in passerelle.appels[1]["json"]["messages"][2]["content"]


def test_writer_removes_dead_external_links_before_saving(env, monkeypatch):
    from voilaclip import blog, db
    _passerelle_reglee(monkeypatch)
    monkeypatch.setattr(httpx, "post", Passerelle(_donnees(
        extra="Voir [l'aide](https://help.twitch.tv/s/article/clips) et [une page morte](https://help.twitch.tv/404).")))
    with db.session() as s:
        article, _ = blog.tenter(s, repond=lambda url: not url.endswith("/404"))
        assert "[l'aide](https://help.twitch.tv/s/article/clips)" in article.body
        assert "une page morte." in article.body and "/404" not in article.body


# ---------------------------------------------------------------- publication, cadence

def test_autopublish_is_off_by_default_and_removes_a_sourced_figure_before_publishing(client, monkeypatch):
    from voilaclip import blog, config, db
    assert config.settings.blog_autopublish is False and config.settings.blog_par_semaine == 3
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    source = "D'après l'Arcom (rapport de 2025), 60 % des jeunes regardent des vidéos courtes."
    # La rédaction, puis la relecture des faits (depuis le 20/11/2026), propre : l'article sort d'office.
    passerelle = Passerelle(_donnees(), {"affirmations": [], "doute": False})
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        publie, _ = blog.tenter(s)
        assert publie.status == "published" and publie.published_at is not None
        slug = publie.slug
    assert len(passerelle.appels) == 2
    # Un chiffre sourcé (22/11/2026, blog entièrement automatique) : la correction le retire, la relecture repasse,
    # l'article sort — sans attendre personne, et jamais avec le chiffre.
    titre = "Découper une VOD Twitch en clips verticaux"
    passerelle.reponses += [_donnees(titre, extra=source, connexes=(slug,)), {"affirmations": [], "doute": False},
                            _donnees(titre, connexes=(slug,)), {"affirmations": [], "doute": False}]
    with db.session() as s:
        from voilaclip.models_blog import MotCle
        sorti, motif = blog.tenter(s, s.query(MotCle).filter_by(phrase="découper une vod twitch en clips verticaux").one())
        assert motif == "" and sorti.status == "published" and "Arcom" not in sorti.body
    assert len(passerelle.appels) == 6
    correction = passerelle.appels[4]["json"]
    assert correction["metadata"]["generation_name"] == "blog_correction" and "temperature" not in correction
    assert "chiffre accompagné d'une source" in correction["messages"][0]["content"]
    assert client.get(f"/blog/{slug}").status_code == 200


def test_reviewing_commands_list_show_publish_and_withdraw(client, capsys):
    from scripts import blog as commande
    from voilaclip import blog, db
    with db.session() as s:
        slug = blog.save_draft(s, _donnees(), "").slug
    assert commande.main(["lister"]) == 0 and f"draft      {slug}" in capsys.readouterr().out
    assert commande.main(["montrer", slug]) == 0
    sortie = capsys.readouterr().out
    assert TITRE in sortie and "contrôles : ok" in sortie and "état : draft" in sortie
    assert commande.main(["publier", slug]) == 0 and f"publié : {slug}" in capsys.readouterr().out
    assert client.get(f"/blog/{slug}").status_code == 200
    assert commande.main(["retirer", slug]) == 0 and client.get(f"/blog/{slug}").status_code == 404
    assert commande.main(["file"]) == 0 and f"libre   {MOT_CLE}" in capsys.readouterr().out
    assert commande.main(["mot-cle", "trop court"]) == 1
    assert commande.main(["mot-cle", "clips de stream apex en short vertical", "--zone", "Nancy"]) == 0
    assert commande.main(["ecrire"]) == 1 and "passerelle IA non configurée" in capsys.readouterr().out
    with db.session() as s:                                              # un article trop court ne se publie pas
        court = blog.save_draft(s, _donnees("Un article bien trop court pour le blog", paragraphes=4), "").slug
    assert commande.main(["publier", court]) == 1 and "refusé : corps de" in capsys.readouterr().out


def test_cadence_is_held_by_the_periodic_task(env, monkeypatch):
    from voilaclip import blog, db, jobs, pipeline
    from voilaclip.models import Article, Job, now
    from voilaclip.models_blog import MotCle
    assert jobs.PERIODIC["blog"][0] <= timedelta(hours=24) and jobs.PERIODIC["indexnow"][0] == timedelta(hours=24)
    with db.session() as s:
        assert blog.a_ecrire(s) == (False, "passerelle IA non configurée")
        assert {job.kind for job in jobs.schedule_periodic(s)} >= {"blog", "indexnow"}
        assert jobs.schedule_periodic(s) == []                           # un passage par période, pas plus
    _passerelle_reglee(monkeypatch)
    titres = ["Transformer un live Twitch en shorts : première méthode",
              "Streamer Twitch à Metz : se faire connaître avec des shorts"]
    passerelle = Passerelle(_donnees(titres[0]), _donnees(titres[1], zone="Metz"))
    monkeypatch.setattr(httpx, "post", passerelle)
    pipeline.HANDLERS["blog"]({})
    with db.session() as s:
        assert s.query(Article).filter_by(status="draft").count() == 1 and len(passerelle.appels) == 1
        assert blog.a_ecrire(s) == (False, "cadence tenue")
    pipeline.HANDLERS["blog"]({})                                        # trop tôt : rien
    assert len(passerelle.appels) == 1
    with db.session() as s:                                              # 7 jours / 3 plus tard : le suivant
        s.query(MotCle).filter(MotCle.tente_le.is_not(None)).update({"tente_le": now() - timedelta(hours=57)})
    pipeline.HANDLERS["blog"]({})
    with db.session() as s:
        assert s.query(Article).filter_by(status="draft").count() == 2 and len(passerelle.appels) == 2
        s.query(MotCle).filter(MotCle.tente_le.is_not(None)).update({"tente_le": now() - timedelta(days=9)})
        for n in range(blog.BROUILLONS_MAX - 2):
            s.add(Article(slug=f"brouillon-{n}", title="t", description="d", body="b"))
    with db.session() as s:
        assert blog.a_ecrire(s) == (False, f"{blog.BROUILLONS_MAX} brouillons attendent une relecture")
        assert s.query(Job).filter(Job.kind == "indexnow", Job.status == "queued").count() == 1   # le filet seul
    _regler(monkeypatch, blog_par_semaine=0)
    with db.session() as s:
        assert blog.a_ecrire(s) == (False, "cadence à zéro (BLOG_PAR_SEMAINE)")


def test_a_writer_failure_never_takes_an_article_offline(client, monkeypatch):
    from voilaclip import db, pipeline
    slug = _publier()
    avant = client.get(f"/blog/{slug}")
    assert avant.status_code == 200
    _passerelle_reglee(monkeypatch)
    for panne in (httpx.ConnectError("passerelle injoignable"), "réponse sans JSON", httpx.ReadTimeout("trop long")):
        monkeypatch.setattr(httpx, "post", Passerelle(panne, panne, panne))
        with db.session() as s:
            from voilaclip.models_blog import MotCle
            s.query(MotCle).update({"tente_le": None})
        pipeline.HANDLERS["blog"]({})                                    # ne lève pas
        apres = client.get(f"/blog/{slug}")
        assert apres.status_code == 200 and apres.text.count("noindex") == avant.text.count("noindex")
        assert f"/blog/{slug}</loc>" in client.get("/sitemap.xml").text and slug in client.get("/blog").text
    k = _mot_cle()
    assert k.status == "libre" and k.essais == 1 and k.erreur == "passerelle en panne (ReadTimeout)"   # dernier motif
    with db.session() as s:
        from voilaclip.models import Article
        assert [a.status for a in s.query(Article).all()] == ["published"]


# ---------------------------------------------------------------- page de l'article

def test_article_page_has_structured_data_and_the_call_to_action(client, monkeypatch):
    _regler(monkeypatch, indexing=True)
    autre = _publier("Sous-titres de clips : la méthode pour être lu sans le son")
    slug = _publier(zone="Metz")
    page = client.get(f"/blog/{slug}")
    assert page.status_code == 200 and "noindex" not in page.text and "x-robots-tag" not in page.headers
    brut = page.text
    assert f'<link rel="canonical" href="http://testserver/blog/{slug}">' in brut
    assert '<meta property="og:type" content="article">' in brut
    graphe = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', brut, re.DOTALL).group(1))["@graph"]
    par_type = {}
    for noeud in graphe:
        par_type.setdefault(noeud["@type"], []).append(noeud)
    assert {"Organization", "LocalBusiness", "Article", "BreadcrumbList", "FAQPage"} <= set(par_type)
    assert sorted(e["address"]["postalCode"] for e in par_type["LocalBusiness"]) == ["57250", "91120"]
    article = par_type["Article"][0]
    organisation = par_type["Organization"][0]["@id"]
    assert article["author"] == article["publisher"] == {"@id": organisation}
    assert article["headline"] == TITRE.replace(" ?", "\xa0?") and article["image"].endswith("/static/img/partage.png")
    assert article["mainEntityOfPage"] == {"@id": f"http://testserver/blog/{slug}"} and article["datePublished"]
    assert article["wordCount"] > 1600 and article["inLanguage"] == "fr-FR"
    assert [e["name"] for e in par_type["BreadcrumbList"][0]["itemListElement"]] == ["Accueil", "Blog", article["headline"]]
    assert len(par_type["FAQPage"][0]["mainEntity"]) == 4
    # L'appel à l'action de fin d'article, obligatoire : vers l'inscription, mesuré.
    appel = re.search(r'<aside class="pan solo" data-cta="article">.*?</aside>', brut, re.DOTALL).group(0)
    assert f'href="/inscription?depuis=blog-{slug}" data-track="clic_cta" data-offre="essai" data-emplacement="article"' in appel
    assert f'href="/blog/{autre}"' in brut and "Questions fréquentes" in brut
    texte = html.unescape(brut).lower()
    for mot in ("openai", "gpt", "whisper", "zernio", "mailto:", 'href="tel:'):
        assert mot not in texte, mot


# ---------------------------------------------------------------- IndexNow

def test_indexnow_sends_nothing_while_indexing_is_closed(client, monkeypatch):
    from voilaclip import db, indexation
    from voilaclip.models import Job
    envois = []
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: envois.append((a, kw)))
    _regler(monkeypatch, indexnow_key=CLE)                               # la clé seule ne suffit pas
    _publier()
    with db.session() as s:
        assert indexation.ouvert() is False and indexation.annoncer(s) == 0
        assert s.query(Job).filter_by(kind="indexnow").count() == 0
    indexation.tache({})
    _regler(monkeypatch, indexing=True, indexnow_key="")                 # ouvert, mais sans clé : rien non plus
    with db.session() as s:
        assert indexation.ouvert() is False and indexation.annoncer(s, tout=True) == 0
    assert envois == []


def test_indexnow_announces_each_published_article_and_catches_up_daily(client, monkeypatch):
    from scripts import indexnow as commande
    from voilaclip import blog, db, indexation, pipeline
    from voilaclip.models import Job
    from voilaclip.models_blog import AnnonceIndexnow
    _regler(monkeypatch, indexing=True, indexnow_key=CLE)
    envois, codes = [], [200]

    def poste(url, **kw):
        envois.append({"url": url, **kw})
        return httpx.Response(codes[0], request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", poste)
    slug = _publier()
    with db.session() as s:                                              # la publication a mis l'annonce en file
        assert s.query(Job).filter_by(kind="indexnow", status="queued").count() == 1
    assert envois == []
    pipeline.HANDLERS["indexnow"]({})
    corps = envois[0]["json"]
    assert envois[0]["url"] == "https://api.indexnow.org/indexnow"
    assert corps["host"] == "testserver" and corps["key"] == CLE and corps["keyLocation"] == f"http://testserver/{CLE}.txt"
    assert len(corps["urlList"]) == 71 and f"http://testserver/blog/{slug}" in corps["urlList"]   # premier passage : tout
    assert {"http://testserver/", "http://testserver/blog", "http://testserver/de/preise"} <= set(corps["urlList"])
    assert client.get(f"/{CLE}.txt").text == CLE
    pipeline.HANDLERS["indexnow"]({})                                    # rien n'a changé : rien ne part
    assert len(envois) == 1
    autre = _publier("Sous-titres de clips : la méthode pour être lu sans le son")
    codes[0] = 403                                                       # refus : erreur, rien n'est noté
    with pytest.raises(indexation.AnnonceRefusee):
        pipeline.HANDLERS["indexnow"]({})
    codes[0] = 202
    pipeline.HANDLERS["indexnow"]({})                                    # le filet rattrape
    assert envois[-1]["json"]["urlList"] == [f"http://testserver/blog/{autre}"]
    with db.session() as s:
        blog.retirer(s, slug)
    pipeline.HANDLERS["indexnow"]({})                                    # article retiré : son adresse est annoncée
    assert envois[-1]["json"]["urlList"] == [f"http://testserver/blog/{slug}"]
    with db.session() as s:
        assert s.get(AnnonceIndexnow, f"http://testserver/blog/{slug}") is None
        assert s.query(AnnonceIndexnow).count() == 71
    # La commande de l'annonce initiale : --lister n'envoie rien, --tout reprend chaque adresse.
    n = len(envois)
    assert commande.main(["--lister", "--tout"]) == 0 and len(envois) == n
    assert commande.main(["--tout"]) == 0 and len(envois[-1]["json"]["urlList"]) == 71
    _regler(monkeypatch, indexing=False, indexnow_key=CLE)
    assert commande.main(["--tout"]) == 1 and len(envois) == n + 1


# ---------------------------------------------------------------- administration

def _admin(client, nom="Régie"):
    from voilaclip import db
    from voilaclip.models import User
    login(client, nom)
    with db.session() as s:
        s.query(User).filter(User.name == nom).one().is_admin = True


def test_admin_blog_lists_reads_publishes_and_withdraws(client):
    from voilaclip import blog, db
    with db.session() as s:
        slug = blog.save_draft(s, _donnees(), "Metz").slug
        court = blog.save_draft(s, _donnees("Un article bien trop court pour le blog", paragraphes=4), "").slug
    for chemin in ("/admin/blog", f"/admin/blog/{slug}"):                # fermé à tout autre qu'un administrateur
        assert client.get(chemin).status_code == 404
    login(client, "Streamer A")
    assert client.get("/admin/blog").status_code == 404
    assert client.post(f"/admin/blog/{slug}/publier", data={"confirmer": "1"}).status_code == 404
    _admin(client)
    liste = html.unescape(client.get("/admin/blog").text)
    assert not re.search(r"admin\.[a-z0-9_]+\.[a-z0-9_.]+", re.sub(r'(href|action|src)="[^"]*"', "", liste))
    assert TITRE in liste and f'href="/admin/blog/{slug}"' in liste and "brouillon" in liste
    assert MOT_CLE in liste and "dans la file" in liste and "Publication après relecture" in liste
    assert 'href="/admin/blog"' in html.unescape(client.get("/admin").text)   # entrée du sous-menu
    fiche = html.unescape(client.get(f"/admin/blog/{slug}").text)
    assert not re.search(r"admin\.[a-z0-9_]+\.[a-z0-9_.]+", re.sub(r'(href|action|src)="[^"]*"', "", fiche))
    assert "L'article passe tous les contrôles" in fiche and "Pourquoi découper ses lives en shorts" in fiche
    assert f'action="/admin/blog/{slug}/publier"' in fiche and "<script>" not in fiche
    assert client.get("/admin/blog/article-fantome").status_code == 404
    assert "Ce qui empêche la publication" in html.unescape(client.get(f"/admin/blog/{court}").text)
    # Publier demande la case cochée, et rejoue les contrôles.
    r = client.post(f"/admin/blog/{slug}/publier", data={}, follow_redirects=False)
    assert r.status_code == 303 and client.get(f"/blog/{slug}").status_code == 404
    r = client.post(f"/admin/blog/{court}/publier", data={"confirmer": "1"}, follow_redirects=False)
    assert r.status_code == 303 and "Publication refusée" in html.unescape(client.get(f"/admin/blog/{court}").text)
    assert client.get(f"/blog/{court}").status_code == 404                 # le message d'abord : il ne s'affiche qu'une fois
    r = client.post(f"/admin/blog/{slug}/publier", data={"confirmer": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/admin/blog/{slug}"
    assert client.get(f"/blog/{slug}").status_code == 200
    fiche = html.unescape(client.get(f"/admin/blog/{slug}").text)
    assert "en ligne" in fiche and f'action="/admin/blog/{slug}/retirer"' in fiche and "/publier" not in fiche
    assert client.post(f"/admin/blog/{slug}/retirer", data={}, follow_redirects=False).status_code == 303
    assert client.get(f"/blog/{slug}").status_code == 200                # sans confirmation : rien
    client.post(f"/admin/blog/{slug}/retirer", data={"confirmer": "1"})
    assert client.get(f"/blog/{slug}").status_code == 404
    export = client.get("/admin/blog?format=csv&tableau=articles")
    assert export.status_code == 200 and TITRE in export.text


# ---------------------------------------------------------------- contrôle du site

def test_admin_can_ask_for_an_article_now_whatever_the_cadence(client, monkeypatch):
    from voilaclip import blog, db, pipeline
    from voilaclip.models import Article, Job, now
    from voilaclip.models_blog import MotCle
    login(client, "Curieux")
    assert client.post("/admin/blog/ecrire", follow_redirects=False).status_code == 404   # administrateurs seulement
    _admin(client)
    assert 'action="/admin/blog/ecrire"' in html.unescape(client.get("/admin/blog").text)
    r = client.post("/admin/blog/ecrire", follow_redirects=False)                   # sans passerelle : refus dit
    assert r.status_code == 303 and r.headers["location"] == "/admin/blog"
    assert "Rien n'a été lancé : passerelle IA non configurée." in html.unescape(client.get("/admin/blog").text)
    with db.session() as s:
        assert s.query(Job).filter_by(kind="blog").count() == 0
    _passerelle_reglee(monkeypatch, blog_par_semaine=0)                             # cadence à zéro : la demande passe
    passerelle = Passerelle(_donnees())
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        s.query(MotCle).update({"tente_le": now()})                                 # et « cadence tenue » aussi
        assert blog.a_ecrire(s)[0] is False and blog.a_ecrire(s, sur_demande=True) == (True, "")
    for _ in range(2):                                                              # deux clics : une seule tâche
        assert client.post("/admin/blog/ecrire", follow_redirects=False).status_code == 303
    with db.session() as s:
        demandes = s.query(Job).filter_by(kind="blog", status="queued").all()
        assert len(demandes) == 1 and demandes[0].payload == {"sur_demande": True}
    pipeline.HANDLERS["blog"]({"sur_demande": True})
    with db.session() as s:
        assert s.query(Article).filter_by(status="draft").count() == 1 and len(passerelle.appels) == 1
        for n in range(blog.BROUILLONS_MAX):                                        # le plafond de brouillons tient
            s.add(Article(slug=f"en-attente-{n}", title="t", description="d", body="b"))
    client.post("/admin/blog/ecrire", follow_redirects=False)
    assert "brouillons attendent une relecture" in html.unescape(client.get("/admin/blog").text)


def test_site_control_plays_the_checklist(client, monkeypatch):
    from scripts import controle_site
    lignes = controle_site.controler("http://testserver", client, cle=CLE, www=False)
    echecs = {ligne.quoi for ligne in lignes if not ligne.ok}
    assert echecs == {"robots.txt ouvert aux moteurs", "robots.txt déclare le plan du site",
                      "clé IndexNow servie à la racine", "aucun noindex résiduel sur les pages publiques",
                      "blog : au moins un article publié dans le plan"}, [(ligne.quoi, ligne.detail) for ligne in lignes if not ligne.ok]
    _regler(monkeypatch, indexing=True, indexnow_key=CLE)
    _publier()
    lignes = controle_site.controler("http://testserver", client, cle=CLE, www=False)
    assert [(ligne.quoi, ligne.detail) for ligne in lignes if not ligne.ok] == []
    assert len(lignes) >= 35
    rendu = controle_site.tableau(lignes)
    assert f"{len(lignes)} réussi(s), 0 échoué(s)" in rendu and "réussi  | accueil : 200" in rendu
    detail = {ligne.quoi: ligne.detail for ligne in lignes}
    assert detail["plan du site : au moins 63 pages"] == "71 adresses : 69 pages, 1 article(s)"   # « comparatif » comprise
    assert detail["hreflang de /tarifs : six langues et x-default"].startswith("7 balises")
