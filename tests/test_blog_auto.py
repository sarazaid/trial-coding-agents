"""Blog automatique (décision de Benjamin du 20/11/2026) : interdits ajoutés (prix, récits à la première personne),
relecture des faits avant toute publication d'office (échec fermé), rattrapage des brouillons, réapprovisionnement de
la file des mots-clés, alerte des administrateurs (un e-mail par 24 h au plus), et ce que montre /admin/blog.
Aucun appel réseau : `httpx.post` est remplacé par une passerelle simulée, l'envoi d'e-mails aussi."""
import html
import json
import re
from datetime import timedelta

import httpx
from test_blog import (
    MOT_CLE,
    Passerelle,
    _admin,
    _corps,
    _donnees,
    _passerelle_reglee,
    _regler,
)

PROPRE = {"affirmations": [], "doute": False}
ADMIN = "admin@voilaclip-essai.fr"


def _brouillon(titre, cree_il_y_a: timedelta, **corps) -> str:
    from voilaclip import blog, db
    from voilaclip.models import Article, now
    with db.session() as s:
        article = blog.save_draft(s, _donnees(titre, **corps), "")
        article.created_at = now() - cree_il_y_a
        slug = article.slug
    with db.session() as s:
        assert s.query(Article).filter_by(slug=slug).one().status == "draft"
    return slug


def _statut(slug: str) -> str:
    from voilaclip import db
    from voilaclip.models import Article
    with db.session() as s:
        return s.query(Article).filter_by(slug=slug).one().status


def _passages():
    from voilaclip import db
    from voilaclip.models_blog import PassageBlog
    with db.session() as s:
        rows = s.query(PassageBlog).order_by(PassageBlog.le).all()
        for row in rows:
            s.expunge(row)
        return rows


def _vider_la_file():
    from voilaclip import db
    from voilaclip.models import now
    from voilaclip.models_blog import MotCle
    with db.session() as s:
        s.query(MotCle).update({"status": "fait", "created_at": now()})


# ---------------------------------------------------------------- interdits ajoutés

def test_a_price_is_refused_and_the_writer_rewrites_without_it(env, monkeypatch):
    from voilaclip import blog, db
    for texte, extrait in (("L'offre coûte 19 € par mois.", "19 €"), ("Compte 9,99 euros.", "9,99 euros"),
                           ("Le forfait à 5 $ suffit.", "5 $"), ("Tu reçois 50 crédits.", "50 crédits"),
                           ("Profite de quatorze jours d'essai.", "quatorze jours d'essai"),
                           ("Un essai gratuit de 14 jours.", "essai gratuit de 14 jours"),
                           ("C'est gratuit pendant 7 jours.", "gratuit pendant 7 jours"),
                           ("Tu as 5 h offertes.", "5 h offertes"),
                           # Relecture indépendante du 20/11 : ces tournures passaient (et sortaient d'office).
                           ("L'essai gratuit dure 14 jours.", "essai gratuit dure 14 jours"),
                           ("Tu as 14 jours pour l'essayer gratuitement.", "14 jours pour l'essayer"),
                           ("L'abonnement coûte dix-neuf euros par mois.", "dix-neuf euros"),
                           ("Il coûte quatre-vingt-dix-neuf euros.", "quatre-vingt-dix-neuf euros"),
                           ("Teste-le gratuitement pendant deux semaines.", "gratuitement pendant deux semaines"),
                           ("La période d'essai est de trois semaines.", "essai est de trois semaines"),
                           ("Tu reçois cinquante crédits.", "cinquante crédits")):
        motif = blog.interdit(texte)
        assert f"« {extrait} »" in motif and "renvoie vers /tarifs" in motif, texte
    for propre in ("Un short de 30 secondes en 9:16.", "Publie pendant 14 jours de suite.", "Un live de 2025.",
                   "Tout est sur [la page des tarifs](/tarifs).", "Le crédit de ton clip revient au streamer.",
                   "Essaie ce format pendant deux semaines, puis compare.", "Garde un mois de lives sous la main."):
        assert blog.interdit(propre) == "", propre
    _passerelle_reglee(monkeypatch)
    passerelle = Passerelle(_donnees(extra="L'offre Créateur coûte 19 € par mois, après 14 jours d'essai."), _donnees())
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert motif == "" and article.status == "draft" and "€" not in article.body
    reprise = passerelle.appels[1]["json"]["messages"][2]["content"]
    assert reprise.startswith(blog.REPRISE) and "« 19 € »" in reprise and "renvoie vers /tarifs" in reprise
    consigne = passerelle.appels[0]["json"]["messages"][0]["content"]
    assert "renvoie vers la page /tarifs" in consigne and "« j'ai testé »" in consigne


def test_first_person_stories_and_client_results_are_refused(env, monkeypatch):
    from voilaclip import blog, db
    for texte, extrait in (("J'ai testé cette méthode pendant un mois.", "J'ai testé"),
                           ("Nous avons testé trois réglages.", "Nous avons testé"),
                           ("On l'a testé sur un live entier.", "On l'a testé"),
                           ("Lors de nos tests, le format court a gagné.", "Lors de nos tests"),
                           ("Nos clients ont doublé leurs vues.", "Nos clients"),
                           ("Un de nos utilisateurs publie chaque jour.", "Un de nos utilisateurs"),
                           ("Un streamer de Metz a doublé ses vues en un mois.", "streamer de Metz a doublé ses vues"),
                           ("Je te recommande de couper court.", "Je te recommande"),
                           ("Selon moi, le format vertical gagne.", "Selon moi")):
        motif = blog.interdit(texte)
        assert "récit à la première personne" in motif and f"« {extrait} »" in motif, texte
    for propre in ("Comme on l'a vu plus haut, coupe court.", "Nous avons vu plus haut que le format compte.",
                   "Quand on a testé plusieurs titres, on garde celui qui marche.",
                   "Le chat écrit « j'ai vu ça en direct » : garde ce moment.",
                   "Tes abonnés aiment les fins de partie.", "Si ta chaîne a gagné des abonnés, continue."):
        assert blog.interdit(propre) == "", propre
    _passerelle_reglee(monkeypatch)
    passerelle = Passerelle(_donnees(extra="Nous avons testé cette méthode sur nos lives."), _donnees())
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert motif == "" and article.status == "draft" and "Nous avons testé" not in article.body
    reprise = passerelle.appels[1]["json"]["messages"][2]["content"]
    assert "« Nous avons testé »" in reprise and "récit à la première personne" in reprise


TEMOIGNAGE = "« J'ai testé cette méthode sur mes lives et mes vues ont doublé », explique Lucas, streamer à Metz."


def test_a_quoted_testimony_or_a_named_person_is_refused(env, monkeypatch):
    """Relecture indépendante du 20/11 : un faux témoignage entre guillemets, attribué à un prénom, passait tous les
    contrôles du code et sortait d'office dès que la relecture des faits répondait « propre »."""
    from voilaclip import blog, db
    for texte, extrait in (
            (TEMOIGNAGE, "explique Lucas"),
            ("\"J'ai testé cette méthode et mes abonnés ont doublé\", raconte Hugo.", "raconte Hugo"),
            ("Jérémy, alias sukoplay, publie ses shorts chaque jour avec VoilaClip.", "Jérémy"),
            ("Le compte de sukoplay publie un short par jour.", "sukoplay"),
            ("« Je ne monte plus rien à la main », confie-t-elle.", "confie-t-elle"),
            ("Inès explique\xa0: « je coupe tout le soir même ».", "Inès explique"),
            ("Un streamer de Nancy raconte : « tout a changé ».", "Un streamer de Nancy raconte"),
            ("Comme le précise Hugo, le format vertical compte.", "précise Hugo"),
            ("Le streamer Lucas publie un short par jour.", "streamer Lucas"),
            ("« Mes vues ont doublé en une semaine. »", "Mes vues ont doublé")):
        motif = blog.interdit(texte)
        assert ("témoignage" in motif or "récit à la première personne" in motif) and extrait in motif, texte
    for propre in ("Le chat écrit « j'ai vu ça en direct » : garde ce moment.", "« GG », dit souvent le chat.",
                   "Comme l'explique l'aide officielle de Twitch, vérifie tes réglages.",
                   "Ce que dit Twitch de ses règles se lit dans son aide.", "Ajoute Minecraft à ton titre.",
                   "Le streamer Twitch moyen publie peu de clips.", "Tes vues ont doublé ? Continue."):
        assert blog.interdit(propre) == "", propre
    # De bout en bout : la relecture répond « propre », mais le code a déjà refusé la citation et demandé une reprise.
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    passerelle = Passerelle(_donnees(extra=TEMOIGNAGE), _donnees(), PROPRE)
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert motif == "" and article.status == "published" and "Lucas" not in article.body
    reprise = passerelle.appels[1]["json"]["messages"][2]["content"]
    assert "explique Lucas" in reprise and "témoignage" in reprise
    relecture = passerelle.appels[2]["json"]["messages"][0]["content"]
    assert "témoignage" in relecture and "personne nommée" in relecture


def _mots_cles_publies(client, slug: str) -> str:
    """Le champ « keywords » du JSON-LD de la page publique d'un article (le gabarit, lui, a son propre appel à
    l'action, qui parle de l'essai)."""
    page = client.get(f"/blog/{slug}").text
    m = re.search(r'"keywords": "([^"]*)"', page)
    return m.group(1) if m else ""


def test_forbidden_keywords_never_reach_the_structured_data(client, monkeypatch):
    """Relecture indépendante du 20/11 : les mots-clés rendus par le modèle partaient tels quels dans le JSON-LD
    public, sans contrôle ni relecture (« chatgpt… », « voilaclip gratuit 14 jours »)."""
    from voilaclip import blog, db
    from voilaclip.models import Article
    mauvais = ["chatgpt pour titres de shorts", "voilaclip gratuit 14 jours", "voilaclip gratuit quatorze jours",
               "shorts selon une étude récente"]
    lu = blog._lire(json.dumps({**_donnees(), "mots_cles": [MOT_CLE, *mauvais, "live twitch en shorts"]}))
    assert lu["mots_cles"] == [MOT_CLE, "live twitch en shorts"]
    assert blog._lire(json.dumps({**_donnees(), "mots_cles": "pas une liste"}))["mots_cles"] == []
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    passerelle = Passerelle({**_donnees(), "mots_cles": [MOT_CLE, *mauvais]}, PROPRE)
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        article, motif = blog.tenter(s)
        assert motif == "" and article.status == "published" and article.keywords == [MOT_CLE]
        slug = article.slug
    assert _mots_cles_publies(client, slug) == MOT_CLE
    assert f"Mots-clés : {MOT_CLE}" in passerelle.appels[1]["json"]["messages"][0]["content"]   # relus aussi
    # Un brouillon d'avant le correctif : le rattrapage ne le sort pas ; une personne le publie sans le mot-clé.
    with db.session() as s:
        ancien = blog.save_draft(s, {**_donnees("Un ancien brouillon aux mots-clés douteux"),
                                     "mots_cles": [MOT_CLE, mauvais[0]]}, "")
        motif, rattrapable = blog.retenue(s, ancien)
        assert not rattrapable and "mots-clés à retirer" in motif and "chatgpt" in motif
        blog.publish(s, ancien.slug)
        assert ancien.keywords == [MOT_CLE]
    # Un article déjà en ligne avec un mot-clé interdit (écrit avant le correctif) : la page ne le montre plus.
    with db.session() as s:
        s.query(Article).filter_by(slug=slug).one().keywords = [MOT_CLE, mauvais[1]]
    assert _mots_cles_publies(client, slug) == MOT_CLE


# Les trois mots-clés GTA déjà en file en production (21/11/2026), et le titre qu'un rédacteur en tirerait.
GTA_EN_FILE = (("faire des shorts gta 6 avec ses lives twitch", "Faire des shorts GTA 6 avec ses lives Twitch"),
               ("clips gta 6 automatiques depuis un live twitch", "Clips GTA 6 automatiques depuis un live Twitch"),
               ("meilleurs moments gta 6 en vertical pour tiktok", "Meilleurs moments GTA 6 en vertical pour TikTok"))


def test_a_digit_is_allowed_in_a_known_game_name_only(env):
    """21/11/2026 : aucun mot-clé ne pouvait porter de chiffre, ce qui écartait « gta 6 » ou « counter-strike 2 »
    (GTA VI est la priorité commerciale du moment), jusqu'au mot-clé visé de l'article. Un chiffre du nom d'un jeu
    connu (nom, écriture sûre ou courte, catégorie Twitch) passe ; prix, statistique, durée ou « top 5 », non."""
    from voilaclip import blog, jeux_connus
    for bon in (*(phrase for phrase, _ in GTA_EN_FILE), "clip de counter-strike 2 en short vertical",
                "shorts cs2 depuis une vod twitch", "gta6 en short vertical pour tiktok", "gta-6 en short vertical",
                "monter un short de baldur's gate 3", "clips ea fc 26 pour tiktok", "Faire des shorts GTA 6",
                "clip de stream fortnite en short vertical"):
        assert not blog.chiffre_hors_jeu(bon) and blog.mots_cles_publiables([bon]) == [bon], bon
    for mauvais in ("gta 6 pour 19 € par mois", "top 5 des clips gta 6", "publier 3 shorts gta 6 par semaine",
                    "clips gta 60 en vertical", "shorts de 60 secondes pour tiktok", "shorts gta 6 en 2026",
                    "gta 6 et 50 % de vues en plus", "clips gta ٦ en vertical"):
        assert blog.chiffre_hors_jeu(mauvais) and blog.mots_cles_publiables([mauvais]) == [], mauvais
    # Les jeux du relevé Twitch comptent aussi ; une « écriture » sans lettre (« 2048 ») ne couvre aucun nombre.
    releve = jeux_connus.jeux_du_releve([{"nom": "Battlefield 6"}, {"nom": "2048"}])
    assert not jeux_connus.chiffre_hors_jeu("shorts battlefield 6 depuis un live", releve)
    assert jeux_connus.chiffre_hors_jeu("shorts battlefield 6 depuis un live", jeux_connus.ECRITS)
    assert jeux_connus.chiffre_hors_jeu("2048 shorts depuis un live twitch", releve)
    # Les mots-clés GTA en file en production : aucun interdit, le bon jeu, rien d'écarté.
    for phrase, _titre in GTA_EN_FILE:
        assert blog.interdit(phrase) == "" and blog.jeu_du_mot_cle(phrase) == "GTA VI", phrase


def test_the_gta_keywords_in_the_queue_are_written_reviewed_and_published(client, monkeypatch):
    """Les trois mots-clés GTA en file en production passent la rédaction, les contrôles et la relecture des faits,
    gardent leur mot-clé visé (et « gta 6 ») dans le JSON-LD ; la relecture reçoit la date de sortie de GTA VI."""
    from voilaclip import blog, db
    from voilaclip.models_blog import MotCle
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    variantes = ["clips gta 6 pour youtube shorts", "shorts counter-strike 2 depuis twitch", "top 5 des clips gta 6"]
    reponses, slugs = [], []
    for n, (phrase, titre) in enumerate(GTA_EN_FILE):
        connexes = (blog.slugify(GTA_EN_FILE[0][1]),) if n else ()     # le 2e et le 3e lient le 1er, en ligne
        reponses += [{**_donnees(titre, connexes=connexes), "mots_cles": [phrase, *variantes]}, PROPRE]
    passerelle = Passerelle(*reponses)
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        for phrase, _titre in GTA_EN_FILE:
            blog.ajouter_mot_cle(s, phrase)
    for phrase, titre in GTA_EN_FILE:
        with db.session() as s:
            article, motif = blog.tenter(s, s.query(MotCle).filter_by(phrase=phrase).one())
            assert motif == "" and article.status == "published" and article.title == titre, motif
            assert article.keywords == [phrase, *variantes[:2]]
            slugs.append(article.slug)
    assert len(passerelle.appels) == 6 and not passerelle.reponses       # aucune reprise, aucune relecture de trop
    publies = _mots_cles_publies(client, slugs[0])
    assert publies.startswith(GTA_EN_FILE[0][0]) and "counter-strike 2" in publies and "top 5" not in publies
    relecture = passerelle.appels[1]["json"]["messages"][0]["content"]
    assert f"Mots-clés : {GTA_EN_FILE[0][0]}" in relecture
    assert "GTA VI (Grand Theft Auto VI) est sorti le 19 novembre 2026." in relecture and "« BUSTED »" in relecture
    redaction = passerelle.appels[0]["json"]["messages"][0]["content"]
    assert "sauf celui du nom d'un jeu" in redaction and "est sorti le 19 novembre 2026" in redaction


def test_gta_vi_facts_follow_the_screen_profile(env, monkeypatch):
    """Le profil « gta » de `media/games.py` lit « WASTED » et « BUSTED » pour GTA V et GTA VI : un article peut le
    dire, tant que le profil le couvre. La date de sortie de GTA VI est un fait daté, donné dans tous les cas."""
    import dataclasses

    from voilaclip import blog, config
    from voilaclip.media import games
    faits = blog.faits_produit()
    ecrans = next(i for i, fait in enumerate(faits) if fait.startswith("Écrans de jeu"))
    marque = config.settings.brand_name
    assert "GTA V" in faits[ecrans] and faits[ecrans + 1] == blog.FAIT_GTA6_ECRAN.format(marque=marque)
    assert "« WASTED » (mort)" in faits[ecrans + 1] and faits[-1] == blog.FAITS_JEUX[-1]
    gta = games.GAMES["gta"]
    monkeypatch.setitem(games.GAMES, "gta", dataclasses.replace(gta, twitch_names=("Grand Theft Auto V", "GTA RP")))
    faits = "\n".join(blog.faits_produit())
    assert "WASTED" not in faits and "GTA VI (Grand Theft Auto VI) est sorti le 19 novembre 2026." in faits


# ---------------------------------------------------------------- faits du produit, relecture des faits

def test_product_facts_go_to_the_writer_and_to_the_review(env, monkeypatch):
    from voilaclip import blog
    _regler(monkeypatch, direct="0")                     # direct fermé (le défaut des tests est « local »)
    faits = "\n".join(blog.faits_produit())
    for attendu in ("ne fait PAS de shorts PENDANT le live", "YouTube Shorts", "TikTok", "certaines formules",
                    "Fortnite", "VALORANT", "Minecraft", "/tarifs", "VoilaClip"):
        assert attendu in faits, attendu
    assert "{" not in faits and not blog.FOURNISSEURS.search(faits)        # aucun fournisseur, aucun trou
    # Les formules ne se nomment pas ; les moments de parole ne sont affirmés que s'ils tournent ICI (les tests
    # coupent MOMENTS_PAROLE et la transcription), jamais à une date écrite en dur.
    assert "Pro et Studio" not in faits and "moments de parole" not in faits and "20/11" not in faits
    _regler(monkeypatch, moments_parole=True)
    assert "moments de parole" not in "\n".join(blog.faits_produit())      # sans transcription : rien à lire
    _regler(monkeypatch, transcribe_backend="gateway")
    assert "moments de parole" in "\n".join(blog.faits_produit())
    assert blog._faits_en_liste() in blog.consigne(MOT_CLE)
    # Direct depuis OBS : affirmé seulement ouvert à TOUS (pas pendant une recette réservée à quelques espaces).
    _regler(monkeypatch, direct="distant", direct_essai=("espace-de-recette",))
    assert "ne fait PAS de shorts PENDANT le live" in "\n".join(blog.faits_produit())
    _regler(monkeypatch, direct_essai=())
    ouverts = "\n".join(blog.faits_produit())
    assert "ne fait PAS de shorts PENDANT le live" not in ouverts and "DÉJÀ TERMINÉS" not in ouverts
    assert "Pendant le live aussi" in ouverts and "commande !clip" in ouverts and "lives terminés" in ouverts
    _regler(monkeypatch, direct="0")
    # Réseaux : lus dans le code quand l'agrégateur de publication est réglé (réseaux codés moins les fermés).
    _regler(monkeypatch, zernio_api_key="cle-de-test")
    reseaux = next(f for f in blog.faits_produit() if f.startswith("Réseaux :"))
    for nom in ("YouTube Shorts", "TikTok", "Instagram (Reels)", "Bluesky", "Telegram", "Discord"):
        assert nom in reseaux, nom
    assert "Snapchat (Spotlight) et Reddit : la vidéo et son texte sont préparés" in reseaux
    _regler(monkeypatch, zernio_api_key="")
    _passerelle_reglee(monkeypatch, llm_model="modele-de-test")
    passerelle = Passerelle(PROPRE)
    monkeypatch.setattr(httpx, "post", passerelle)
    assert blog.relire(_donnees()) == ("", True)
    envoi = passerelle.appels[0]["json"]
    assert envoi["model"] == "modele-de-test" and "temperature" not in envoi and envoi["response_format"]["type"] == "json_object"
    assert envoi["metadata"]["generation_name"] == "blog_relecture"
    demande = envoi["messages"][0]["content"]
    assert "ne fait PAS de shorts PENDANT le live" in demande and "date de sortie d'un jeu" in demande
    assert "témoignage, propos prêté à quelqu'un, personne nommée" in demande
    assert "Transformer un live Twitch en shorts" in demande and "Une question courte sur les shorts" in demande


def test_a_review_without_a_clean_answer_keeps_the_draft(env, monkeypatch):
    """Échec fermé : sans réponse lisible ou en panne, l'article reste brouillon (le rattrapage retente) ; avec un
    doute ou une affirmation relevée, il est corrigé d'office — ici la correction ne répond pas (panne) : il reste
    brouillon. Jamais publié sans une relecture propre."""
    from voilaclip import blog, db
    from voilaclip.models import Article
    from voilaclip.models_blog import RetenueBlog
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    # Les quatre premiers mots-clés de la file, chacun avec son article (zone citée quand il en a une).
    articles = [_donnees(), _donnees("Streamer Twitch à Metz : se faire connaître avec des shorts", zone="Metz"),
                _donnees("Découper une VOD Twitch en clips verticaux"),
                _donnees("Streamer Twitch à Palaiseau : monter ses lives en shorts", zone="Palaiseau")]
    relevee = {"affirmations": [{"passage": "Twitch garde les rediffusions sept jours",
                                 "raison": "règle d'une plateforme, non vérifiée"}], "doute": False}
    panne = httpx.ConnectError("passerelle injoignable")
    cas = (("pas du JSON", (), blog.ILLISIBLE_RELECTURE),
           ({"affirmations": [], "doute": True}, (panne,), "correction : passerelle en panne (ConnectError)"),
           (relevee, (panne,), "correction : passerelle en panne (ConnectError)"),
           (panne, (), "passerelle en panne (ConnectError)"))
    for donnees, (reponse, suite, motif_attendu) in zip(articles, cas, strict=True):
        passerelle = Passerelle(donnees, reponse, *suite)
        monkeypatch.setattr(httpx, "post", passerelle)
        with db.session() as s:
            article, motif = blog.tenter(s)
            assert motif == "" and article.status == "draft", donnees["titre"]
            row = s.get(RetenueBlog, article.id)
            assert motif_attendu in row.motif and row.definitif is False and row.essais == 1, donnees["titre"]
            assert motif_attendu in blog.retenue(s, article)[0] and blog.retenue(s, article)[1] is True
        assert len(passerelle.appels) == 2 + len(suite) and "temperature" not in passerelle.appels[1]["json"]
    with db.session() as s:
        assert s.query(Article).filter_by(status="published").count() == 0


def test_a_relevee_is_corrected_then_published_or_abandoned_without_anyone(client, monkeypatch):
    """Demande de Benjamin du 22/11/2026 (« Pk le blog n'est pas entièrement automatisé ») : un passage relevé est
    corrigé d'office (au plus `CORRECTIONS` tours) puis relu ; s'il s'en sort, l'article sort, sinon il est abandonné
    (jamais en ligne). Aucun e-mail dans les deux cas."""
    from voilaclip import blog, db, pipeline
    from voilaclip.models import Article
    from voilaclip.models_blog import RetenueBlog
    boite = _boite(monkeypatch)
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    faux = "Rien ne part sans ton accord, jamais."
    relevee = {"affirmations": [{"passage": faux, "raison": "contredit la règle de publication automatique"}],
               "doute": False}
    passerelle = Passerelle(_donnees(extra=faux), relevee, _donnees(), PROPRE)
    monkeypatch.setattr(httpx, "post", passerelle)
    pipeline.HANDLERS["blog"]({})
    assert _passages()[-1].resultat == "publie" and len(passerelle.appels) == 4
    demande = passerelle.appels[2]["json"]["messages"][0]["content"]
    assert faux in demande and "contredit la règle de publication automatique" in demande
    assert "SAUF s'il active lui-même la publication automatique" in demande
    with db.session() as s:
        publie = s.query(Article).filter_by(status="published").one()
        assert faux not in publie.body
    # Deux corrections qui n'y suffisent pas : abandonné, jamais en ligne, un autre article viendra.
    _relancer_la_cadence()
    titre = "Streamer Twitch à Metz : se faire connaître avec des shorts"
    metz = _donnees(titre, zone="Metz", extra=faux, connexes=(publie.slug,))
    passerelle = Passerelle(metz, relevee, metz, relevee, metz, relevee)
    monkeypatch.setattr(httpx, "post", passerelle)
    pipeline.HANDLERS["blog"]({})
    dernier = _passages()[-1]
    assert dernier.resultat == "abandonne" and blog.ABANDON in dernier.motif and len(passerelle.appels) == 6
    with db.session() as s:
        abandonne = s.query(Article).filter_by(slug=blog.slugify(titre)).one()
        assert abandonne.status == "rejected" and s.get(RetenueBlog, abandonne.id).motif.startswith(blog.ABANDON)
        assert blog.retenus(s) == []
    assert client.get(f"/blog/{abandonne.slug}").status_code == 404
    assert boite == []                                                     # ni article corrigé, ni abandon : aucun e-mail


def test_catch_up_publishes_one_healthy_draft_per_pass_never_a_sourced_figure(client, monkeypatch):
    from voilaclip import blog, db, pipeline
    _passerelle_reglee(monkeypatch, blog_autopublish=True, blog_par_semaine=0)    # rattrapage seul, aucune rédaction
    source = "D'après l'Arcom (rapport de 2025), 60 % des jeunes regardent des vidéos courtes."
    chiffre = _brouillon("Le plus ancien brouillon, avec un chiffre sourcé", timedelta(days=9), extra=source)
    court = _brouillon("Un brouillon bien trop court pour sortir", timedelta(days=8), paragraphes=4)
    sain = _brouillon("Un brouillon sain resté en arrière", timedelta(days=7))
    suivant = _brouillon("Un autre brouillon sain plus récent", timedelta(days=6))
    # Le plus ancien (chiffre sourcé) : relu, corrigé (chiffre retiré), relu de nouveau, publié.
    passerelle = Passerelle(PROPRE, _donnees("Le plus ancien brouillon, avec un chiffre sourcé"), PROPRE, PROPRE, PROPRE)
    monkeypatch.setattr(httpx, "post", passerelle)
    pipeline.HANDLERS["blog"]({})
    assert [_statut(x) for x in (chiffre, court, sain, suivant)] == ["published", "draft", "draft", "draft"]
    assert len(passerelle.appels) == 3 and "Arcom" not in client.get(f"/blog/{chiffre}").text
    pipeline.HANDLERS["blog"]({})                     # le trop court : abandonné sans appel (contrôles du code)
    assert _statut(court) == "rejected" and len(passerelle.appels) == 3
    assert _passages()[-1].rattrapage.startswith("abandonné : « Un brouillon bien trop court pour sortir »")
    pipeline.HANDLERS["blog"]({})                                          # le sain : une relecture, publié
    assert _statut(sain) == "published" and len(passerelle.appels) == 4
    assert "Un brouillon sain resté en arrière" in passerelle.appels[3]["json"]["messages"][0]["content"]
    dernier = _passages()[-1]
    assert dernier.rattrapage == "publié : « Un brouillon sain resté en arrière »" and dernier.resultat == "rien"
    pipeline.HANDLERS["blog"]({})                                          # passage suivant : le suivant
    assert _statut(suivant) == "published" and len(passerelle.appels) == 5
    pipeline.HANDLERS["blog"]({})                                          # plus rien à rattraper : aucun appel
    assert len(passerelle.appels) == 5
    with db.session() as s:
        assert blog.retenus(s) == []
    # Publication d'office éteinte : aucun rattrapage, aucune relecture.
    _regler(monkeypatch, blog_autopublish=False)
    pipeline.HANDLERS["blog"]({})
    assert len(passerelle.appels) == 5
    # Ce que montre /admin/blog : le dernier passage, et pourquoi le brouillon abandonné n'est pas sorti.
    _admin(client)
    liste = html.unescape(client.get("/admin/blog").text).replace("\xa0", " ")
    assert "Dernier passage de la tâche :" in liste and "rien à écrire — cadence à zéro (BLOG_PAR_SEMAINE)" in liste
    assert "Alerte par e-mail éteinte" in liste                            # plus aucun brouillon en attente
    fiche = html.unescape(client.get(f"/admin/blog/{court}").text).replace("\xa0", " ")
    assert "abandonné, jamais publié : ne passe pas les contrôles" in fiche


def test_a_review_without_answer_is_retried_then_abandoned(env, monkeypatch):
    from voilaclip import blog, db, pipeline
    from voilaclip.models_blog import RetenueBlog
    _passerelle_reglee(monkeypatch, blog_autopublish=True, blog_par_semaine=0)
    slug = _brouillon("Un brouillon que la relecture ne lit pas", timedelta(days=3))
    passerelle = Passerelle(*["réponse sans JSON"] * blog.RELECTURES_MAX)
    monkeypatch.setattr(httpx, "post", passerelle)
    for _ in range(blog.RELECTURES_MAX + 1):
        pipeline.HANDLERS["blog"]({})
    assert len(passerelle.appels) == blog.RELECTURES_MAX and _statut(slug) == "rejected"
    with db.session() as s:
        from voilaclip.models import Article
        article = s.query(Article).filter_by(slug=slug).one()
        row = s.get(RetenueBlog, article.id)
        assert row.essais == blog.RELECTURES_MAX + 1 and row.motif.startswith(blog.ABANDON)
    assert _passages()[-1].rattrapage.startswith("abandonné : ") and "retenu" not in _passages()[-1].alerte.split()


def test_retained_drafts_cap_stops_the_writer(env, monkeypatch):
    from voilaclip import blog, db
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    for n, jour in enumerate(("lundi", "mardi", "mercredi", "jeudi", "vendredi")[:blog.RETENUS_MAX]):
        _brouillon(f"Brouillon trop court du {jour}", timedelta(days=n + 1), paragraphes=4)
    with db.session() as s:
        assert blog.a_ecrire(s) == (False, f"{blog.RETENUS_MAX} brouillons retenus attendent une relecture")
    _regler(monkeypatch, blog_autopublish=False)
    with db.session() as s:
        assert blog.a_ecrire(s) == (True, "")


# ---------------------------------------------------------------- file vide : réapprovisionnement

def test_an_empty_queue_is_replenished_with_long_tail_keywords_without_duplicates(env, monkeypatch):
    from voilaclip import blog, db, pipeline
    from voilaclip.models import Article
    from voilaclip.models_blog import MotCle
    _vider_la_file()
    _passerelle_reglee(monkeypatch)
    propositions = {"mots_cles": [
        {"phrase": "Comment monter un short vertical depuis un live Minecraft", "zone": ""},
        {"phrase": "faire des shorts de minecraft avec ses rediffusions twitch", "zone": ""},   # 2e Minecraft
        {"phrase": "clips fortnite pour youtube shorts", "zone": ""},           # Fortnite déjà pris ce mois-ci
        {"phrase": "shorts twitch rapides", "zone": ""},                          # trois mots
        {"phrase": MOT_CLE, "zone": ""},                                          # déjà dans la file
        {"phrase": "transformer comment live twitch shorts en un", "zone": ""},  # le même, dans le désordre
        {"phrase": "streamer twitch à nancy trouver les moments forts de ses lives", "zone": "Nancy"},
        {"phrase": "sous-titres lisibles pour un short de stream sans le son", "zone": "Lyon"},  # zone inconnue
        {"phrase": "monter ses clips de stream pour 19 € par mois", "zone": ""},  # un prix
        "écrire une accroche pour un short de gaming",
    ]}
    titre = "Comment monter un short vertical depuis un live Minecraft"
    passerelle = Passerelle(propositions, _donnees(titre))
    monkeypatch.setattr(httpx, "post", passerelle)
    pipeline.HANDLERS["blog"]({})
    demande = passerelle.appels[0]["json"]
    assert demande["metadata"]["generation_name"] == "blog_mots_cles" and "temperature" not in demande
    texte = demande["messages"][0]["content"]
    assert f"- {MOT_CLE}" in texte and "Fortnite" in texte and "déjà pris ce mois-ci" in texte
    with db.session() as s:
        nouveaux = s.query(MotCle).filter(MotCle.rang > len(blog.MOTS_CLES_DEPART)).order_by(MotCle.rang).all()
        assert [(k.phrase, k.zone) for k in nouveaux] == [
            ("comment monter un short vertical depuis un live minecraft", ""),
            ("streamer twitch à nancy trouver les moments forts de ses lives", "Nancy"),
            ("sous-titres lisibles pour un short de stream sans le son", ""),
            ("écrire une accroche pour un short de gaming", "")]
        toutes = [k.phrase for k in s.query(MotCle).all()]
        assert all(len(p.split()) >= 4 for p in toutes)
        assert len({blog.empreinte(p) for p in toutes}) == len(toutes)        # aucun doublon, même dans le désordre
        jeux = [blog.jeu_du_mot_cle(k.phrase) for k in nouveaux]
        assert jeux.count("Minecraft") == 1
        # La file avance aussitôt : l'article du premier mot-clé nouveau est écrit dans le même passage.
        assert nouveaux[0].status == "fait" and s.query(Article).filter_by(status="draft").count() == 1
    assert _passages()[-1].resultat == "brouillon"


def test_replenished_keywords_take_their_zone_from_the_query_and_skip_other_places(env, monkeypatch):
    """Relecture indépendante du 20/11 : une requête qui nomme une de nos zones sans la donner (ou mal écrite) était
    gardée sans zone — le rédacteur recevait « ne cite aucune ville » pour un mot-clé qui en nomme une — et une
    requête sur une ville hors des zones des deux établissements était acceptée."""
    from voilaclip import blog, db
    _vider_la_file()
    _passerelle_reglee(monkeypatch)
    propositions = {"mots_cles": [
        {"phrase": "streamers d'ile de france clips verticaux pour tiktok", "zone": ""},      # zone oubliée
        {"phrase": "streamer twitch à thionville trouver ses meilleurs moments", "zone": "Thionvile"},   # mal écrite
        {"phrase": "streamer twitch à lyon publier ses clips", "zone": ""},                 # hors des zones
        {"phrase": "monter ses clips de stream à angers pour les réseaux", "zone": "Angers"},
        {"phrase": "créateur de contenu gaming en bretagne shorts verticaux", "zone": ""},
        {"phrase": "sous-titres lisibles pour un short de stream sans le son", "zone": "Lyon"},  # ne nomme pas Lyon
    ]}
    monkeypatch.setattr(httpx, "post", Passerelle(propositions))
    with db.session() as s:
        ajoutes, motif = blog.reapprovisionner(s)
        assert motif == "" and [(k.phrase, k.zone) for k in ajoutes] == [
            ("streamers d'ile de france clips verticaux pour tiktok", "Île-de-France"),
            ("streamer twitch à thionville trouver ses meilleurs moments", "Thionville"),
            ("sous-titres lisibles pour un short de stream sans le son", "")]
        consigne = blog.consigne(ajoutes[0].phrase, ajoutes[0].zone)
        assert "les streamers de Île-de-France (région)" in consigne and blog.SANS_ANCRAGE not in consigne


def test_replenishing_keeps_the_digit_of_a_game_name(env, monkeypatch):
    """21/11/2026 : une requête proposée par le modèle qui portait un chiffre était écartée, même « gta 6 » ;
    seul le chiffre du nom d'un jeu connu passe désormais (au plus une requête par jeu et par mois, toujours)."""
    from voilaclip import blog, db
    _vider_la_file()
    _passerelle_reglee(monkeypatch)
    passerelle = Passerelle({"mots_cles": [
        {"phrase": "faire des shorts gta 6 avec ses lives twitch", "zone": ""},
        {"phrase": "clips gta 6 automatiques depuis un live twitch", "zone": ""},           # 2e GTA VI du mois
        {"phrase": "clip de counter-strike 2 en short vertical", "zone": ""},
        {"phrase": "les 5 meilleurs clips de rocket league pour tiktok", "zone": ""},       # chiffre hors d'un nom
        {"phrase": "monter 3 shorts de baldur's gate 3 par semaine", "zone": ""},          # idem, avec un nom
    ]})
    monkeypatch.setattr(httpx, "post", passerelle)
    with db.session() as s:
        ajoutes, motif = blog.reapprovisionner(s)
        assert motif == "" and [k.phrase for k in ajoutes] == [
            "faire des shorts gta 6 avec ses lives twitch", "clip de counter-strike 2 en short vertical"]
    assert "aucun chiffre (sauf celui du nom d'un jeu" in passerelle.appels[0]["json"]["messages"][0]["content"]


def test_an_empty_queue_that_cannot_be_replenished_is_noted_and_alerted(env, monkeypatch):
    from voilaclip import pipeline
    _vider_la_file()
    _passerelle_reglee(monkeypatch)
    monkeypatch.setattr(httpx, "post", Passerelle("pas du JSON", httpx.ConnectError("passerelle injoignable")))
    pipeline.HANDLERS["blog"]({})
    dernier = _passages()[-1]
    assert dernier.resultat == "file_vide" and dernier.alerte == "file_vide"
    assert dernier.motif == "proposition de mots-clés sans réponse lisible"
    pipeline.HANDLERS["blog"]({})                                          # la passerelle en panne : les deux motifs
    dernier = _passages()[-1]
    assert dernier.resultat == "file_vide" and dernier.alerte == "file_vide panne" and "ConnectError" in dernier.motif


# ---------------------------------------------------------------- alerte des administrateurs

def _boite(monkeypatch, allumee=True):
    from voilaclip import db, revenueos, services
    envoyes = []
    if allumee:
        monkeypatch.setenv("BLOG_ALERTE", "1")                           # comme en production
    else:
        monkeypatch.delenv("BLOG_ALERTE", raising=False)
    monkeypatch.setattr(revenueos, "configured", lambda: True)
    monkeypatch.setattr(revenueos, "send", lambda *a: (envoyes.append(a), True)[1])
    with db.session() as s:
        services.login_user(s, email=ADMIN, name="Admin").is_admin = True
    return envoyes


def _relancer_la_cadence():
    from voilaclip import db
    from voilaclip.models_blog import MotCle
    with db.session() as s:
        s.query(MotCle).update({"tente_le": None})


def test_the_alert_leaves_at_most_once_per_24_hours(env, monkeypatch):
    from voilaclip import blog, db, pipeline
    from voilaclip.models import now
    from voilaclip.models_blog import PassageBlog
    boite = _boite(monkeypatch)
    _passerelle_reglee(monkeypatch)
    panne = httpx.ConnectError("passerelle injoignable")
    monkeypatch.setattr(httpx, "post", Passerelle(*[panne] * 9))
    pipeline.HANDLERS["blog"]({})                                          # panne : une alerte part
    assert len(boite) == 1
    a, sujet, texte, corps, cle, etiquette = boite[0]
    assert a == ADMIN and etiquette == "blog" and cle.startswith(f"voilaclip:blog:{now().strftime('%Y%m%d')}:")
    assert "blog" in sujet and "la passerelle de rédaction est en panne" in texte and "/admin/blog" in texte
    assert "passerelle en panne (ConnectError)" in texte and "<script" not in corps and "/admin/blog" in corps
    for _ in range(2):                                                     # deux pannes de plus : rien ne part
        _relancer_la_cadence()
        pipeline.HANDLERS["blog"]({})
    assert len(boite) == 1
    with db.session() as s:                                                # 25 h plus tard : un seul e-mail pour tout
        s.query(PassageBlog).filter(PassageBlog.alerte_le.is_not(None)).update(
            {"alerte_le": now() - timedelta(hours=25)})
        assert blog.alerter(s) == 1
        assert blog.alerter(s) == 0
        assert s.query(PassageBlog).filter(PassageBlog.alerte != "", PassageBlog.alerte_le.is_(None)).count() == 0
    assert len(boite) == 2 and boite[1][2].count("passerelle en panne (ConnectError)") == 2


def test_two_refusals_in_a_row_are_noted_without_any_email(env, monkeypatch):
    from voilaclip import pipeline
    boite = _boite(monkeypatch)
    _passerelle_reglee(monkeypatch)
    monkeypatch.setattr(httpx, "post", Passerelle(*[_donnees(paragraphes=6)] * 6))   # trop court, deux fois
    pipeline.HANDLERS["blog"]({})
    assert _passages()[-1].resultat == "refuse" and _passages()[-1].alerte == "" and boite == []
    _relancer_la_cadence()
    pipeline.HANDLERS["blog"]({})
    assert _passages()[-1].alerte == "deux_refus" and boite == []          # noté dans /admin/blog, aucun e-mail


def test_a_draft_left_by_a_broken_correction_sends_no_email_and_a_breakdown_only_when_on(env, monkeypatch):
    from voilaclip import pipeline
    boite = _boite(monkeypatch, allumee=False)                             # BLOG_ALERTE absent : comme en test
    _passerelle_reglee(monkeypatch, blog_autopublish=True)
    source = "D'après l'Arcom (rapport de 2025), 60 % des jeunes regardent des vidéos courtes."
    panne = httpx.ConnectError("passerelle injoignable")
    monkeypatch.setattr(httpx, "post", Passerelle(_donnees(extra=source), PROPRE, panne))
    pipeline.HANDLERS["blog"]({})
    dernier = _passages()[-1]
    assert dernier.resultat == "retenu" and "correction : passerelle en panne" in dernier.motif
    assert dernier.alerte == "panne" and boite == [] and dernier.alerte_le is None   # éteinte : rien ne part
    monkeypatch.setenv("BLOG_ALERTE", "1")
    from voilaclip import blog, db
    with db.session() as s:
        assert blog.alerter(s) == 1
    assert "la passerelle de rédaction est en panne" in boite[0][2] and "un article est resté" not in boite[0][2]


def test_the_body_helper_still_builds_a_clean_article():
    """Garde-fou des aides de test : le corps type passe les nouveaux interdits."""
    from voilaclip import blog
    assert blog.interdit(_corps()) == ""
