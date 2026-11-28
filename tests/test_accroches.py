"""Lot « accroches » : classement déterministe des titres, voix du streamer, garde des gros mots, légendes
sans phrase répétée, appel au live précis (« Tes lives »), jeu reconnu dans le titre du live, réécriture
unique des posts d'un short ancien.

Aucun appel réseau : la passerelle est simulée (`httpx.post` remplacé)."""
from __future__ import annotations

import json

import pytest
from conftest import login

from voilaclip import copywriter, jeux_connus, posts

SAID = "Non non non, c'est pas possible ! Il me reste 1 PV et je tente quand même. Let's go, on a gagné !"


def brief(**kw):
    base = {"game_key": "fortnite", "labels": ["victory", "scream"], "transcript": SAID, "streamer": "Suko",
            "description": "le joueur gagne le duel avec presque plus de vie", "hooks": ["JE TENTE QUAND MÊME"],
            "seed": "short-1"}
    base.update(kw)
    return copywriter.Brief(**base)


@pytest.fixture(autouse=True)
def passerelle_coupee(monkeypatch):
    """Chaque test part et repart sans passerelle : aucun appel ne peut sortir."""
    from voilaclip import config
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    config.reload_settings()
    yield
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    config.reload_settings()


def gateway(monkeypatch, answer, calls=None):
    """Passerelle simulée : rend `answer` (dict → JSON, exception → panne) et note les corps envoyés."""
    from voilaclip import config
    monkeypatch.setenv("OPENAI_BASE_URL", "http://passerelle.test/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "cle-de-test")
    config.reload_settings()

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
            return {"choices": [{"message": {"content": content}}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        if calls is not None:
            calls.append({"url": url, "body": json})
        if isinstance(answer, Exception):
            raise answer
        return Resp()
    monkeypatch.setattr(copywriter.httpx, "post", fake_post)


SIX = {
    "titles": [
        {"formula": "situation", "text": "Le streamer gagne son duel avec 1 PV"},          # parle de lui, raconte la fin
        {"formula": "reaction", "text": "Putain, ce duel à 1 PV"},                         # gros mot
        {"formula": "enjeu", "text": "1 PV, et je tente quand même le duel"},
        {"formula": "question", "text": "Tu l'aurais tenté avec 1 PV ?"},
        {"formula": "retournement", "text": "Je gagne le duel alors qu'il me restait 1 PV, c'était vraiment très "
                                            "chaud jusqu'au bout"},                        # long, raconte la fin
        {"formula": "citation", "text": "« Non non non, c'est pas possible »"},
    ],
    "summary": "Le streamer prend le duel avec 1 PV et finit par gagner.",
    "captions": {"tiktok": "1 PV, et je tente quand même le duel. Il ne me restait presque rien.",
                 "instagram": "Il me reste 1 PV. J'y vais quand même.",
                 "facebook": "Le joueur tente le duel.", "x": "J'y vais quand même."},
    "keywords": ["fortnite duel"], "hashtags": ["#duel"],
}


def short_pret(client, nom: str, *, live: str = "Mon live", game: str = "fortnite", said: str = SAID,
               labels: tuple[str, ...] = ("victory", "scream"), titre: str = "Mon short") -> dict:
    """Connecte « nom » (connexion de développement) et pose dans SON espace une vidéo et un short prêt,
    reliés à YouTube et TikTok. Rend les identifiants."""
    from voilaclip import db, services
    from voilaclip.models import Account, Moment, Short, Source, User
    login(client, nom)
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        account = s.get(Account, acc)
        account.plan = "pro"
        account.settings = {**(account.settings or {}), "streamer_name": nom}
        for reseau in ("youtube", "tiktok"):
            services.upsert_connection(s, acc, reseau, f"id-{reseau}", f"@{nom}", {"access_token": "x", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", title=live, status="ready", duration=600, width=1920,
                     height=1080, file_path=f"comptes/{acc}/x/source.mp4", game=game)
        s.add(src)
        s.flush()
        words, t = [], 10.0
        for w in said.split():
            words.append({"w": w, "s": t, "e": t + 0.3})
            t += 0.4
        m = Moment(account_id=acc, source_id=src.id, start=9, end=40, peak=20, labels=list(labels), transcript=words,
                   score=1.2)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title=titre,
                   video_path=f"comptes/{acc}/x/shorts/a.mp4", score=1.2, duration=30.0, variants={"hooks": [titre.upper()]})
        s.add(sh)
        s.flush()
        return {"acc": acc, "short": sh.id, "src": src.id}


# ------------------------------------------------------------------ classement des titres

def test_note_d_un_titre_criteres_explicables():
    b = brief()
    score, why = copywriter.title_score("1 PV, et je tente quand même le duel", b)
    assert set(why) == {"longueur_cible", "tres_concret", "deux_temps", "chiffre", "voix_je"} and score == 8.5
    assert score == sum(copywriter.TITLE_POINTS[code] for code in why)
    assert copywriter.title_score("1 PV, et je tente quand même le duel", b) == (score, why)      # déterministe
    cases = {
        "Le streamer gagne son duel avec 1 PV": "voix_tiers",
        "Il tente le duel avec 1 PV": "voix_tiers",                  # « Il » en tête : c'est de lui qu'on parle
        "Suko tente le duel avec 1 PV": "voix_tiers",                # son pseudo
        "1 PV, et il tente quand même": "il_ambigu",
        "Je gagne le duel avec 1 PV": "fin_racontee",
        "Ça finit en victoire au bout du duel": "fin_racontee",
        "Oh putain": "gros_mot",
        "Non": "trop_court",
        "Le duel !": "exclamation",
        "Le duel !!!": "exclamations",
        "Tu l'aurais tenté avec 1 PV ?": "question",
        "Plus une potion, et le boss arrive": "deux_temps",
        "Boss final sans potion": "suspens",
        "Le duel à 1 PV 😱": "emoji",
        "Je tente un duel que personne ne tenterait jamais dans cette situation précise avec 1 PV": "bien_trop_long",
    }
    for text, code in cases.items():
        assert code in copywriter.title_score(text, b)[1], (text, copywriter.title_score(text, b))
    # « Il reste », « il faut », « il y a » : impersonnels, pas le streamer à la troisième personne.
    for text in ("Il reste 1 PV pour ce duel", "Il faut tenter ce duel", "Il y a un duel à tenter", "Il me reste 1 PV"):
        assert "voix_tiers" not in copywriter.title_score(text, b)[1], text
    # Un titre sans aucun mot du moment (gabarit vague) n'a pas le point « concret ».
    assert not {"concret", "tres_concret"} & set(copywriter.title_score("Le passage du live à revoir", b)[1])
    en = brief(lang="en", transcript="No no no! I have 1 HP left and I go for it anyway.", description="")
    assert "voix_tiers" in copywriter.title_score("The streamer wins with 1 HP", en)[1]
    assert "voix_je" in copywriter.title_score("1 HP left, and I go for it anyway", en)[1]
    assert "fin_racontee" in copywriter.title_score("I win the duel with 1 HP", en)[1]


def test_six_candidats_les_trois_meilleurs_le_premier_par_defaut(monkeypatch, env):
    calls = []
    gateway(monkeypatch, SIX, calls)
    b = brief()
    mat = copywriter.material(b, copywriter._ask_posts(b))
    system = calls[0]["body"]["messages"][0]["content"]
    assert "6 titres" in system and "temperature" not in calls[0]["body"]
    titles = mat["titles"]
    assert len(titles) == 3 and titles[0]["text"] == "1 PV, et je tente quand même le duel"
    assert [t["score"] for t in titles] == sorted((t["score"] for t in titles), reverse=True)
    assert all(t["why"] for t in titles)
    texts = [t["text"] for t in titles]
    assert not any(copywriter.profane(t) for t in texts)
    assert not any("streamer" in t.lower() for t in texts)
    assert not any(len(t) > 60 for t in texts)
    assert copywriter.material(b, SIX)["titles"] == titles                    # même entrée, même classement
    out = copywriter.write_posts(b)
    for network, fields in out.items():
        assert fields["variants"]["choice"] == "A"
        assert fields["title"] == fields["variants"]["titles"][0]["text"], network
        assert set(fields["variants"]["titles"][0]) == {"key", "formula", "text"}
    # Au moins quatre formules possibles côté modèle, toutes en liste blanche avec leur libellé fr et en.
    from voilaclip import i18n
    for formula in copywriter.FORMULAS:
        for lang in ("fr", "en"):
            assert i18n.t(f"app.post.formule.{formula}", lang) != f"app.post.formule.{formula}"


def test_les_gabarits_passent_par_le_meme_classement():
    ranked = copywriter.rule_titles(brief())
    assert [t["score"] for t in ranked] == sorted((t["score"] for t in ranked), reverse=True)
    assert ranked[0]["formula"] == "chiffre" and "1 PV" in ranked[0]["text"]       # ses mots, avec leur chiffre
    for lang in ("fr", "en"):
        for family, by_formula in copywriter.TITLE_TEMPLATES[lang].items():
            for formula, text in by_formula.items():
                b = brief(lang=lang, transcript="", description="", hooks=[])
                why = copywriter.title_score(text, b)[1]
                assert not {"voix_tiers", "il_ambigu", "fin_racontee", "gros_mot", "exclamation"} & set(why), \
                    (lang, family, formula, text, why)
                assert copywriter.TITLE_SOFT[0] <= len(text) <= copywriter.TITLE_TARGET[1], (lang, family, text)


# ------------------------------------------------------------------ gros mots

def test_un_gros_mot_n_est_jamais_le_choix_par_defaut(monkeypatch, env):
    for text in ("Oh putain", "PUTAIN de boss", "Wouah putain, elle pue la merde", "C'est le bordel", "Quel connard",
                 "What the fuck", "Va te faire foutre", "Nique sa mère"):
        assert copywriter.profane(text), text
    for text in ("Je suis en retard", "Le député arrive", "Une réputation à tenir", "Quelle dispute", "Concours du live",
                 "Il me reste 1 PV", "La mission commence", "Le compte est bon"):
        assert not copywriter.profane(text), text
    assert copywriter.profane("That is retarded", "en") and not copywriter.profane("A bite to eat", "en")
    # Par gabarits : le streamer n'a dit que des jurons, la citation ne devient pas le titre.
    rude = brief(transcript="Oh putain ! Oh putain de merde ! Putain !", description="", hooks=[], game_key="generic",
                 labels=["scream"])
    assert copywriter.best_quote(rude.transcript) and copywriter.profane(copywriter.best_quote(rude.transcript))
    out = copywriter.write_posts(rude)
    for network, fields in out.items():
        assert not copywriter.profane(fields["title"]), (network, fields["title"])
        assert not any(copywriter.profane(v["text"]) for v in fields["variants"]["titles"])
        assert not copywriter.profane(fields["caption"]) and not copywriter.profane(fields["description"])
    # Une phrase propre existe à côté du juron : c'est elle qu'on cite.
    assert copywriter.best_quote("Oh putain ! Je vais mourir là. Putain de merde !") == "Je vais mourir là"
    quote = copywriter.best_quote("alors là on avance tranquille oh non non non putain de merde il arrive par la "
                                  "gauche et je le vois pas du tout venir")
    assert quote and not copywriter.profane(quote)
    # Par le modèle : six titres, tous avec un juron. Aucun n'est retenu, les gabarits prennent la place.
    gateway(monkeypatch, {"titles": [{"formula": "reaction", "text": f"Putain, le duel numéro {i}"} for i in range(1)]
                          + [{"formula": "citation", "text": "« Oh putain »"},
                             {"formula": "enjeu", "text": "Ce boss de merde me fait rager"}]})
    out = copywriter.write_posts(brief(transcript="Oh putain ! Il me reste 1 PV."))
    assert not copywriter.profane(out["youtube"]["title"])
    assert not any(copywriter.profane(v["text"]) for v in out["youtube"]["variants"]["titles"])


def test_le_streamer_reste_libre_conseil_youtube_non_bloquant(env):
    from test_posts import make_short

    from voilaclip import db
    with db.session() as s:
        sh = make_short(s)
        yt, tk = posts.ensure(s, sh, ["youtube", "tiktok"], gateway=False)
        posts.apply_edit(s, yt, title="Putain, ce duel à 1 PV")
        assert yt.title == "Putain, ce duel à 1 PV" and yt.status == "pret"           # rien n'est bloqué
        assert not any("gros mot" in gap for gap in posts.check(yt))
        tips = posts.check(yt, conseils=True)
        assert "Conseil : un gros mot dans le titre peut limiter la diffusion sur YouTube." in tips
        assert posts.validate(s, yt) == [] and yt.status == "valide"
        posts.apply_edit(s, tk, title="Putain, ce duel à 1 PV")
        assert not any("gros mot" in gap for gap in posts.check(tk, conseils=True))   # le conseil vaut pour YouTube


def test_accroche_incrustee_et_premiere_image_sans_gros_mot():
    from voilaclip.media import thumbnail
    base = copywriter.fallback("fortnite", ["death"], seed="x")
    merged = copywriter.merge(base, {"hooks": ["PUTAIN DE BOSS", "IL ME RESTE 1 PV", "OH MERDE"]}, "fortnite")
    assert merged["hooks"] == ["IL ME RESTE 1 PV"]
    assert copywriter.merge(base, {"hooks": ["PUTAIN", "MERDE"]}, "fortnite")["hooks"] == base["hooks"][:3]
    # Le nom du short vient du premier titre : jamais un titre à gros mot d'office.
    named = copywriter.merge(base, {"titles": {"youtube": ["Oh putain ce boss", "Le boss à 1 PV"]}}, "fortnite")
    assert named["titles"]["youtube"] == ["Le boss à 1 PV"]
    assert copywriter.merge(base, {"titles": {"youtube": ["Putain"]}}, "fortnite")["titles"]["youtube"] \
        == base["titles"]["youtube"][:3]
    words = thumbnail.thumb_texts(["PUTAIN DE BOSS", "OH MERDE"], "oh putain de boss, oh merde", "", count=3)
    assert len(words) == 3 and not any(copywriter.profane(w) for w in words)
    assert thumbnail.thumb_texts(["IL ME RESTE 1 PV"], "il me reste 1 PV", "", count=1) != []


# ------------------------------------------------------------------ voix du streamer

def test_la_voix_du_streamer_dans_la_description_et_les_legendes(monkeypatch, env):
    b = brief()
    assert copywriter.voice("Le streamer prend le duel", b) == "tiers"
    assert copywriter.voice("Je prends le duel", b) == "je" and copywriter.voice("Duel à 1 PV", b) == "neutre"
    assert copywriter.voice("Il y va quand même. Tout le monde regarde.", b) == "tiers"
    assert copywriter.voice("Le boss me fonce dessus. Il tape fort.", b) == "je"          # « il » = le boss
    # Sans modèle : jamais « de Suko », jamais « le joueur » (l'avis du moment n'est pas repris tel quel).
    out = copywriter.write_posts(b)
    for fields in out.values():
        blob = " ".join([fields["title"], fields["caption"], fields["description"], fields["cta"],
                         *(v["text"] for v in fields["variants"]["titles"])]).lower()
        assert "suko" not in blob and "le joueur" not in blob and "streamer" not in blob, blob
    assert out["youtube"]["description"].startswith("Un moment de mon live sur Fortnite")
    en = copywriter.write_posts(brief(lang="en", transcript="No no no! I have 1 HP left and I go for it anyway."))
    assert en["youtube"]["description"].startswith("A moment from my stream on Fortnite")
    # Avec le modèle : un résumé ou une légende qui parle de lui à la troisième personne est écarté.
    gateway(monkeypatch, SIX)
    mat = copywriter.material(b, copywriter._ask_posts(b))
    assert {"voix"} <= {r["reason"] for r in mat["rejected"]}
    assert "streamer" not in mat["summary"].lower() and mat["captions"]["facebook"] == ""
    assert mat["captions"]["instagram"] == "Il me reste 1 PV. J'y vais quand même."
    # La consigne le demande, en français et en anglais.
    assert "Jamais « le streamer »" in copywriter.POSTS_SYSTEM["fr"] and "BOUCLE OUVERTE" in copywriter.POSTS_SYSTEM["fr"]
    assert 'Never "the streamer"' in copywriter.POSTS_SYSTEM["en"] and "OPEN LOOP" in copywriter.POSTS_SYSTEM["en"]


# ------------------------------------------------------------------ légendes

def test_legendes_separees_proprement_sans_phrase_repetee(monkeypatch, env):
    gateway(monkeypatch, SIX)
    out = copywriter.write_posts(brief())
    hook = "1 PV, et je tente quand même le duel"
    # TikTok : l'accroche, puis la suite sur sa ligne ; la phrase qui redisait l'accroche a disparu.
    assert out["tiktok"]["caption"] == f"{hook}\nIl ne me restait presque rien."
    assert out["x"]["caption"] == f"{hook}\nJ'y vais quand même."
    assert out["instagram"]["caption"] == f"{hook}\nIl me reste 1 PV. J'y vais quand même."
    text = copywriter.compose_text("tiktok", out["tiktok"])
    assert f"{hook} Il ne" not in text and text.startswith(f"{hook}\nIl ne me restait presque rien.")
    for network, fields in out.items():
        body = copywriter.compose_text(network, fields)
        sentences = [" ".join(copywriter._tokens(x)) for line in body.split("\n")
                     for x in copywriter._SENTENCE_END.split(line) if copywriter._tokens(x)]
        assert len(sentences) == len(set(sentences)), (network, body)
    # Sans suite (gabarits) : l'accroche n'a pas de point final ; l'appel au live prend sa propre ligne,
    # il ne se colle jamais à elle (« …cette action Le live complet est sur ma chaîne. »).
    plain = copywriter.write_posts(brief(), gateway=False)
    for network in ("tiktok", "x"):
        hook_p, call = plain[network]["title"], plain[network]["cta"]
        text = copywriter.compose_text(network, plain[network])
        assert plain[network]["caption"] == hook_p and hook_p[-1] not in ".!?…"
        assert text.startswith(f"{hook_p}\n{call} #") and f"{hook_p} {call}" not in text, (network, text)
    assert copywriter.unique_sentences("Un. Deux. Un. Trois.\nDeux.\nQuatre.") == "Un. Deux. Trois.\nQuatre."
    assert copywriter.unique_sentences("Le duel à 1 PV. La suite.", also="Le duel à 1 PV") == "La suite."
    # Changer de variante : la légende suit, sans redire la nouvelle accroche.
    from test_posts import make_short

    from voilaclip import db
    with db.session() as s:
        sh = make_short(s)
        tk = posts.ensure(s, sh, ["tiktok"], gateway=False)[0]
        assert tk.caption == tk.title                        # sans modèle, pas de suite : l'accroche seule
        other = next(v for v in tk.variants["titles"] if v["key"] == "C")
        posts.apply_edit(s, tk, title_choice="C")
        assert tk.title == other["text"] and tk.caption.split("\n")[0] == other["text"]
        assert tk.caption.count(other["text"]) == 1
        # Une ancienne légende d'une seule ligne (« accroche suite ») reprend sa forme en deux lignes.
        tk.caption, tk.edited = f"{tk.title} La suite d'avant.", []
        posts.apply_edit(s, tk, title_choice="A")
        assert tk.caption == f"{tk.title}\nLa suite d'avant."


# ------------------------------------------------------------------ appel au live

def test_appel_au_live_precis_selon_les_regles_de_liens():
    b = brief(next_live="mardi et jeudi à 21 h", channel="https://www.twitch.tv/Suko")
    assert copywriter.cta_text(b, "youtube") == "En live mardi et jeudi à 21 h sur twitch.tv/Suko."
    for network in ("tiktok", "instagram", "facebook", "x"):
        assert copywriter.cta_text(b, network) == "En live mardi et jeudi à 21 h sur Twitch (Suko)."
    assert copywriter.cta_text(brief(channel="twitch.tv/suko"), "youtube") == "Le live complet est sur twitch.tv/suko."
    assert copywriter.cta_text(brief(channel="twitch.tv/suko"), "tiktok") == "Le live complet est sur Twitch (suko)."
    assert copywriter.cta_text(brief(next_live="jeudi 21 h"), "x") == "En live jeudi 21 h sur ma chaîne."
    assert copywriter.cta_text(brief(), "tiktok") == "Le live complet est sur ma chaîne."
    # Plateforme inconnue : l'adresse là où un lien est accepté, « ma chaîne » ailleurs (jamais de lien).
    own = brief(next_live="jeudi 21 h", channel="live.exemple.fr/suko")
    assert copywriter.cta_text(own, "youtube") == "En live jeudi 21 h sur live.exemple.fr/suko."
    assert copywriter.cta_text(own, "instagram") == "En live jeudi 21 h sur ma chaîne."
    en = brief(lang="en", next_live="Thursdays 9 pm", channel="youtube.com/@suko")
    assert copywriter.cta_text(en, "tiktok") == "Live Thursdays 9 pm on YouTube (suko)."
    assert copywriter.cta_text(en, "youtube") == "Live Thursdays 9 pm on youtube.com/@suko."
    assert copywriter.channel_parts("pas une adresse") == ("", "", "")
    assert copywriter.channel_parts("https://kick.com/suko/") == ("kick.com/suko", "Kick", "suko")
    out = copywriter.write_posts(b)
    for network, fields in out.items():
        assert copywriter.check_fields(network, fields) == [], (network, fields["cta"])     # aucun lien interdit
        text = copywriter.compose_text(network, fields)
        assert ("twitch.tv" in text) == (network == "youtube"), (network, text)
    assert "En live mardi et jeudi à 21 h sur Twitch (Suko)." in copywriter.compose_text("instagram", out["instagram"])


def test_tes_lives_dans_les_reglages(client):
    from voilaclip import db
    from voilaclip.models import Account, Short
    ids = short_pret(client, "Suko")
    acc = ids["acc"]
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        yt, tk, ig = posts.ensure(s, sh, ["youtube", "tiktok", "instagram"], gateway=False)
        assert yt.cta == "Le live complet est sur ma chaîne."
        posts.apply_edit(s, ig, cta="Viens me voir en live, c'est le jeudi.")              # écrit par le streamer
        tk_id, yt_id, ig_id = tk.id, yt.id, ig.id
    page = client.get("/app/reglages").text
    assert 'id="lives"' in page and page.index('id="lives"') < page.index('id="direct"')
    assert 'action="/app/reglages/lives"' in page and "Tes lives" in page
    assert "Le live complet est sur ma chaîne." in page
    r = client.post("/app/reglages/lives", data={"channel_url": "https://www.twitch.tv/suko",
                                                  "next_live": "mardi et jeudi à 21 h"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/reglages#lives"
    with db.session() as s:
        account = s.get(Account, acc)
        assert account.settings["posts"]["channel_url"] == "twitch.tv/suko"
        assert account.settings["posts"]["next_live"] == "mardi et jeudi à 21 h"
        assert account.settings["streamer_name"] == "Suko"                                  # le reste ne bouge pas
        assert s.get(posts.Post, yt_id).cta == "En live mardi et jeudi à 21 h sur twitch.tv/suko."
        assert s.get(posts.Post, tk_id).cta == "En live mardi et jeudi à 21 h sur Twitch (suko)."
        assert s.get(posts.Post, ig_id).cta == "Viens me voir en live, c'est le jeudi."     # le sien : intact
        assert posts.check(s.get(posts.Post, tk_id)) == []
        assert posts.validate(s, s.get(posts.Post, yt_id)) == []
    page = client.get("/app/reglages").text
    assert 'value="twitch.tv/suko"' in page and 'value="mardi et jeudi à 21 h"' in page
    assert "En live mardi et jeudi à 21 h sur Twitch (suko)." in page
    # Refus dits, rien d'enregistré ; un post validé garde son appel ; un champ vidé est retiré.
    client.post("/app/reglages/lives", data={"channel_url": "ma chaine twitch", "next_live": "jeudi"})
    client.post("/app/reglages/lives", data={"channel_url": "twitch.tv/suko", "next_live": "jeudi sur twitch.tv/suko"})
    with db.session() as s:
        assert s.get(Account, acc).settings["posts"]["next_live"] == "mardi et jeudi à 21 h"
    client.post("/app/reglages/lives", data={"channel_url": "", "next_live": "samedi 15 h"})
    with db.session() as s:
        prefs = s.get(Account, acc).settings["posts"]
        assert "channel_url" not in prefs and prefs["next_live"] == "samedi 15 h"
        assert s.get(posts.Post, yt_id).cta == "En live mardi et jeudi à 21 h sur twitch.tv/suko."   # validé : figé
        assert s.get(posts.Post, tk_id).cta == "En live samedi 15 h sur ma chaîne."


# ------------------------------------------------------------------ jeu reconnu dans le titre du live

def test_jeu_reconnu_dans_le_titre_du_live_sinon_rien(env):
    assert jeux_connus.in_title("Le jeu me laisse ma chance | ISAAC").name == "The Binding of Isaac"
    assert jeux_connus.in_title("On tryhard Elden Ring ce soir").name == "Elden Ring"
    assert jeux_connus.in_title("[LOL] ranked avec les viewers").name == "League of Legends"
    assert jeux_connus.in_title("GTA RP - la suite").name == "GTA RP"
    assert jeux_connus.in_title("Soirée Baldur's Gate 3 !").name == "Baldur's Gate 3"
    assert jeux_connus.in_title("Ranked | LOL").name == "League of Legends"
    assert jeux_connus.in_title("Raid mythique - WoW").name == "World of Warcraft"
    assert jeux_connus.in_title("ISAAC !").name == "The Binding of Isaac"
    # « lol » et « wow » sont aussi des exclamations : jamais un jeu après un « ! », ni seuls dans le titre.
    for title in ("lol je suis nul ce soir", "Isaac vient jouer avec nous", "Soirée détente", "", "Minecraft ou Fortnite ?",
                  "Nouveau jeu découverte", "wow quelle soirée", "Je meurs encore ! LOL", "WOW !", "LOL",
                  "Ce boss, wow"):
        assert jeux_connus.in_title(title) is None, title
    assert jeux_connus.hashtags_of(jeux_connus.in_title("| ISAAC"))[:2] == ["#thebindingofisaac", "#isaac"]

    from test_posts import make_short

    from voilaclip import db
    from voilaclip.models import Source
    with db.session() as s:
        sh = make_short(s)
        src = s.get(Source, sh.source_id)
        src.game, src.title = "generic", "Le jeu me laisse ma chance | ISAAC"
        b = posts.brief_for(s, sh)
        assert b.game == "The Binding of Isaac" and b.live_title == src.title
        made = {p.network: p for p in posts.ensure(s, sh, gateway=False)}
        assert "#thebindingofisaac" in made["youtube"].hashtags and "#thebindingofisaac" in made["tiktok"].hashtags
        assert made["youtube"].keywords[0] == "The Binding of Isaac"
        # Le titre YouTube emploie le nom court écrit par le streamer ; le nom entier reste dans les mots-clés,
        # la description et le hashtag. Le conseil « place le jeu au début du titre » suit ce nom court.
        assert b.game_short == "Isaac" and b.title_game == "Isaac"
        assert made["youtube"].options["keyword"] == "Isaac"
        assert made["youtube"].title.startswith("Isaac : ") and "Binding" not in made["youtube"].title
        assert len(made["youtube"].title) <= 60
        assert not any("Isaac" in gap for gap in posts.check(made["youtube"], conseils=True))
        assert "Isaac" not in made["tiktok"].title                      # ailleurs, pas de nom de jeu en tête
        assert "The Binding of Isaac" in made["youtube"].description
        # Titre qui ne nomme aucun jeu connu : rien d'inventé, les hashtags restent généraux.
        src.title = "Soirée découverte d'un jeu indé"
        b = posts.brief_for(s, sh)
        assert b.game == "" and b.game_tags == []
        tags = posts.regenerate(s, made["youtube"], gateway=False).hashtags
        assert "#shorts" in tags and not any("inde" in t or "decouverte" in t or "isaac" in t for t in tags)
        assert made["youtube"].options["keyword"] == ""
        # Un jeu réglé à la main l'emporte sur le titre.
        src.game, src.title = "fortnite", "Soirée ISAAC | ISAAC"
        assert posts.brief_for(s, sh).game == "Fortnite"


def test_titre_youtube_le_nom_court_ecrit_par_le_streamer():
    """« The Binding of Isaac : 6ème coup, je cherche encore un item » alourdit le titre : quand le streamer
    a écrit « … | ISAAC », le titre YouTube dit « Isaac : … », et seulement si le jeu n'y est pas déjà."""
    # Le nom court : l'écriture de la liste, la plus courte de celles que le streamer a employées.
    for titre, attendu in {
        "Le jeu me laisse ma chance | ISAAC": "Isaac",
        "ISAAC !": "Isaac",
        "The Binding of Isaac | ISAAC": "Isaac",
        "[LOL] ranked avec les viewers": "LoL",
        "Raid mythique - WoW": "WoW",
        "Silksong, enfin": "Silksong",
        "Faceit sur CS2 ce soir": "CS2",
        "Soirée Baldur's Gate ce soir": "Baldur's Gate",
        "Ranked | TFT": "TFT",
        "Soirée Baldur's Gate 3 !": "",                       # le nom entier, et rien d'autre : pas de nom court
        "On tryhard Elden Ring ce soir": "",
        "The Binding of Isaac": "",
        "GTA RP - la suite": "",
        "Soirée détente": "",                                  # aucun jeu reconnu
        "Je meurs encore ! LOL": "",
    }.items():
        assert jeux_connus.written_short(titre) == attendu, titre
    assert jeux_connus.in_title("Run du soir | isaac").name == "The Binding of Isaac"      # la casse ne compte pas
    isaac = {"game_key": "generic", "live_title": "Le jeu me laisse ma chance | ISAAC", "game_name": "The Binding of Isaac",
             "game_tags": ["#thebindingofisaac", "#isaac"], "labels": ["scream"]}
    court = brief(**isaac, game_short="Isaac")
    titre = copywriter.youtube_title("6ème coup, je cherche encore un item", court)
    assert titre == "Isaac : 6ème coup, je cherche encore un item" and 25 <= len(titre) <= 45
    # Sans nom court (le streamer a écrit le nom entier) : comme avant, le nom entier s'il tient dans 60.
    entier = brief(**isaac)
    assert copywriter.youtube_title("6ème coup, je cherche encore un item", entier) \
        == "The Binding of Isaac : 6ème coup, je cherche encore un item"
    assert entier.title_game == "The Binding of Isaac" and court.title_game == "Isaac" and court.game == entier.game
    # Il ne s'ajoute que s'il manque : déjà dit dans le titre, sous son nom court (où que ce soit) ou entier.
    for deja in ("Je cherche encore un item dans Isaac", "Isaac me refuse encore un item", "ISAAC, 6ème coup sans item",
                 "The Binding of Isaac me déteste"):
        assert copywriter.youtube_title(deja, court) == deja, deja
    assert copywriter.youtube_title("Isaacson gagne enfin", court) == "Isaac : Isaacson gagne enfin"   # un autre mot
    # Trop long avec le jeu : le titre reste seul (60 au plus visés), le jeu est dans les mots-clés.
    long = "Je cherche encore un item et la salle du boss me tue au sixième coup"
    assert copywriter.youtube_title(long, court) == long
    # En anglais : deux-points sans espace.
    assert copywriter.youtube_title("Sixth hit and still no item", brief(**isaac, game_short="Isaac", lang="en")) \
        == "Isaac: Sixth hit and still no item"
    # Le nom entier reste dans les mots-clés et le hashtag ; un jeu réglé à la main garde son nom.
    assert copywriter.rule_keywords(court)[0] == "The Binding of Isaac"
    assert copywriter.tag_pool(court, "youtube")["jeu"][:2] == ["#thebindingofisaac", "#isaac"]
    assert brief().title_game == "Fortnite"
    assert copywriter.youtube_title("1 PV, et je tente quand même le duel", brief()) \
        == "Fortnite : 1 PV, et je tente quand même le duel"


def test_le_titre_du_live_est_une_matiere_honnete(monkeypatch, env):
    b = brief(game_key="generic", live_title="Jour 12 : run sans dégâts | ISAAC", game_name="The Binding of Isaac",
              game_tags=["#thebindingofisaac", "#isaac"])
    assert copywriter.dishonest("Jour 12, et toujours aucun dégât", b) == ""          # le chiffre vient du titre du live
    assert copywriter.dishonest("Jour 13, et toujours aucun dégât", b) == "chiffre"
    assert "concret" in " ".join(copywriter.title_score("Le run sans dégâts tient encore", b)[1])
    context = copywriter._posts_context(b)
    assert context.startswith("Titre du live (écrit par le streamer) : Jour 12 : run sans dégâts | ISAAC")
    assert copywriter.Brief(live_title="  VOD du 12.mp4 ").live_title == "VOD du 12"
    assert copywriter.on_topic("#isaac", b) == "jeu" and copywriter.on_topic("#thebest", b) == ""


# ------------------------------------------------------------------ shorts anciens : une réécriture, jamais de boucle

def _jobs(kind="posts"):
    from voilaclip import db
    from voilaclip.models import Job
    with db.session() as s:
        return [(j.payload, j.status) for j in s.query(Job).filter(Job.kind == kind)]


def test_short_ancien_une_reecriture_en_tache_de_fond(monkeypatch, env):
    from test_posts import make_short

    from voilaclip import db, pipeline
    with db.session() as s:
        sh = make_short(s)
        sid = sh.id
        rows = posts.ensure(s, sh, ["youtube", "tiktok"], gateway=False)
        assert all(p.source == "regles" for p in rows)
        assert posts.request_rewrite(s, sh, rows) is False                         # sans passerelle : rien
    assert _jobs() == []
    calls = []
    gateway(monkeypatch, RuntimeError("panne"), calls)
    with db.session() as s:
        sh = s.get(posts.Short, sid)
        rows = posts.ensure(s, sh, ["youtube", "tiktok"], gateway=False)
        assert posts.request_rewrite(s, sh, rows) is True
        assert all(posts.rewrite_state(p) == "demandee" and posts.rewrite_pending(p) for p in rows)
        assert posts.request_rewrite(s, sh, rows) is False                          # déjà demandée
    assert _jobs() == [({"short_id": sid}, "queued")]
    # La passerelle est en panne : la tâche note l'échec, les textes restent, rien ne repart en boucle.
    with db.session() as s:
        before = {p.network: p.title for p in s.query(posts.Post).filter(posts.Post.short_id == sid)}
    pipeline.rewrite_post({"short_id": sid})
    assert len(calls) == 1                                                          # UN appel pour tous les réseaux
    with db.session() as s:
        sh = s.get(posts.Short, sid)
        rows = posts.ensure(s, sh, ["youtube", "tiktok"], gateway=False)
        assert {p.network: p.title for p in rows} == before
        assert all(posts.rewrite_state(p) == "echec" and not posts.rewrite_pending(p) for p in rows)
        assert posts.request_rewrite(s, sh, rows) is False
    pipeline.rewrite_post({"short_id": sid})
    assert len(calls) == 1 and len(_jobs()) == 1                                    # plus aucun appel


def test_short_ancien_reecrit_par_le_modele_page_qui_le_dit(monkeypatch, client):
    from voilaclip import db, pipeline
    sid = short_pret(client, "Ancien", live="Le jeu me laisse ma chance | ISAAC", game="generic", labels=("scream",),
                     said="Oh putain ! Il me reste 1 PV et je tente quand même la salle du boss.",
                     titre="Oh putain")["short"]
    answer = {"titles": [{"formula": "enjeu", "text": "1 PV avant la salle du boss"},
                         {"formula": "question", "text": "Tu tentes la salle du boss avec 1 PV ?"},
                         {"formula": "situation", "text": "Salle du boss, 1 PV, et je tente"},
                         {"formula": "citation", "text": "« Oh putain »"}],
              "summary": "Il me reste 1 PV et je tente quand même la salle du boss.",
              "captions": {"tiktok": "Je n'avais plus rien pour me soigner."}}
    calls = []
    gateway(monkeypatch, answer, calls)
    page = client.get(f"/app/shorts/{sid}")
    assert page.status_code == 200 and calls == []                    # la page n'attend jamais la passerelle
    assert "Une version plus précise est en cours" in page.text
    assert "Rédigé par gabarits" in page.text
    with db.session() as s:
        yt = posts.post_of(s, sid, "youtube")
        assert yt.source == "regles" and not copywriter.profane(yt.title)      # jamais « Oh putain » d'office
        assert not any(copywriter.profane(v["text"]) for v in yt.variants["titles"])
    assert _jobs() == [({"short_id": sid}, "queued")]
    client.get(f"/app/shorts/{sid}?reseau=tiktok")
    assert len(_jobs()) == 1                                           # une seule tâche, dédoublonnée
    pipeline.rewrite_post({"short_id": sid})
    assert len(calls) == 1
    with db.session() as s:
        yt, tk = posts.post_of(s, sid, "youtube"), posts.post_of(s, sid, "tiktok")
        assert yt.source == "assistant" and tk.source == "assistant"
        assert posts.rewrite_state(yt) == "faite" and yt.status == "pret"
        assert "1 PV" in yt.title and "boss" in yt.title.lower() and not copywriter.profane(yt.title)
        assert yt.description == "Il me reste 1 PV et je tente quand même la salle du boss."
        assert tk.caption == f"{tk.title}\nJe n'avais plus rien pour me soigner."
        assert "#thebindingofisaac" in yt.hashtags
    page = client.get(f"/app/shorts/{sid}").text
    assert "version plus précise" not in page and "assistant, à relire" in page
    assert len(_jobs()) == 1 and len(calls) == 1                       # rouvrir la page ne redemande rien
    # Un titre à gros mot écrit par le streamer : gardé, avec le conseil sur la page YouTube.
    with db.session() as s:
        posts.apply_edit(s, posts.post_of(s, sid, "youtube"), title="Oh putain, la salle du boss")
    page = client.get(f"/app/shorts/{sid}?reseau=youtube").text
    assert "Un gros mot dans le titre peut limiter la diffusion sur YouTube." in page
    # L'écran ne dit « la première est la mieux notée » que pour des variantes vraiment classées.
    assert "la première est la mieux notée" in page and "chacune sur une formule" not in page
    with db.session() as s:
        yt = posts.post_of(s, sid, "youtube")
        yt.variants = {k: v for k, v in yt.variants.items() if k != "ranked"}      # post d'avant le classement
    page = client.get(f"/app/shorts/{sid}?reseau=youtube").text
    assert "chacune sur une formule" in page and "la mieux notée" not in page


def test_short_ancien_passerelle_en_panne_les_gabarits_d_aujourd_hui(monkeypatch, env):
    """Les posts laissés par l'ANCIEN rédacteur (juron choisi d'office, « du live de Suko ») ne restent pas
    tels quels quand la passerelle tombe : les gabarits d'aujourd'hui les remplacent. Une variante que le
    streamer a retenue lui-même n'est jamais réécrite."""
    from test_posts import make_short

    from voilaclip import db, pipeline
    calls = []
    gateway(monkeypatch, RuntimeError("panne"), calls)
    with db.session() as s:
        sh = make_short(s)
        sid = sh.id
        yt, tk, ig, fb = posts.ensure(s, sh, ["youtube", "tiktok", "instagram", "facebook"], gateway=False)
        old = {"titles": [{"key": "A", "formula": "citation", "text": "« Oh putain »"},
                          {"key": "B", "formula": "enjeu", "text": "Une erreur, et tout s'arrête"}], "choice": "A"}
        for post in (yt, tk, ig):
            post.title, post.variants = "« Oh putain »", dict(old)
        yt.description = "Un moment du live de Suko sur Fortnite."
        tk.caption = "« Oh putain » Un moment du live de Suko"
        ig.caption = "« Oh putain »\nUn moment du live."
        posts.apply_edit(s, ig, title_choice="B")                    # il a retenu la B : son choix reste
        ig_title, ig_caption = ig.title, ig.caption
        assert ig_title == "Une erreur, et tout s'arrête"
        assert posts.request_rewrite(s, sh, [yt, tk, ig, fb]) is True
        assert posts.rewrite_state(yt) == "demandee" and posts.rewrite_state(ig) == ""
        posts.apply_edit(s, fb, title_choice="C")                    # retenue PENDANT que la tâche attend
        fb_title = fb.title
    pipeline.rewrite_post({"short_id": sid})
    assert len(calls) == 1
    with db.session() as s:
        yt, tk, ig = (posts.post_of(s, sid, n) for n in ("youtube", "tiktok", "instagram"))
        for post in (yt, tk):
            assert posts.rewrite_state(post) == "echec" and post.source == "regles"
            assert not copywriter.profane(post.title), post.title
            assert post.variants["ranked"] is True and post.variants["choice"] == "A"
            assert not any(copywriter.profane(v["text"]) for v in post.variants["titles"])
        assert yt.description.startswith("Un moment de mon live sur Fortnite")
        assert "Suko" not in tk.caption and not copywriter.profane(tk.caption)
        assert ig.title == ig_title and ig.caption == ig_caption and ig.variants["choice"] == "B"
        assert "ranked" not in ig.variants
        fb = posts.post_of(s, sid, "facebook")
        assert fb.title == fb_title and fb.variants["choice"] == "C" and posts.rewrite_state(fb) == "echec"
        assert posts.request_rewrite(s, s.get(posts.Short, sid), [yt, tk, ig, fb]) is False  # jamais de boucle


def test_la_page_du_short_survit_a_une_panne_de_la_demande_de_reecriture(monkeypatch, client):
    """Si la demande de réécriture échoue (file de tâches, base), la page s'affiche quand même : sans post
    quand rien n'était encore en base, avec les posts déjà en base sinon — jamais une erreur 500."""
    sid = short_pret(client, "Panne")["short"]
    state = {"panne": True}
    real = posts.request_rewrite

    def fragile(*args, **kwargs):
        if state["panne"]:
            raise RuntimeError("file de tâches en panne")
        return real(*args, **kwargs)
    monkeypatch.setattr(posts, "request_rewrite", fragile)
    page = client.get(f"/app/shorts/{sid}")
    assert page.status_code == 200 and "Rédigé par gabarits" not in page.text
    state["panne"] = False
    assert "Rédigé par gabarits" in client.get(f"/app/shorts/{sid}").text
    state["panne"] = True
    page = client.get(f"/app/shorts/{sid}?reseau=tiktok")
    assert page.status_code == 200 and "Rédigé par gabarits" in page.text


def test_un_post_valide_n_est_jamais_reecrit(monkeypatch, env):
    from test_posts import make_short

    from voilaclip import db, pipeline
    gateway(monkeypatch, SIX)
    with db.session() as s:
        sh = make_short(s)
        sid = sh.id
        yt, tk = posts.ensure(s, sh, ["youtube", "tiktok"], gateway=False)
        posts.apply_edit(s, tk, options={"tiktok": {"allow_comment": True, "allow_duet": True, "allow_stitch": True,
                                                    "content_preview_confirmed": True, "express_consent_given": True}})
        assert posts.validate(s, yt) == []
        title = yt.title
        assert posts.request_rewrite(s, sh, [yt, tk]) is True
        assert posts.rewrite_state(yt) == "" and posts.rewrite_state(tk) == "demandee"
        posts.apply_edit(s, tk, caption="Ma légende à moi.")
        assert posts.validate(s, tk) == []                 # validé pendant que la tâche attend
        caption = tk.caption
    pipeline.rewrite_post({"short_id": sid})
    with db.session() as s:
        yt, tk = posts.post_of(s, sid, "youtube"), posts.post_of(s, sid, "tiktok")
        assert yt.title == title and yt.status == "valide" and yt.source == "regles"
        assert tk.caption == caption and tk.status == "valide"
