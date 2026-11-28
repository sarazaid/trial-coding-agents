"""Lot « langue du streamer » : la langue des lives et celle des posts, dans les six langues du site.

Aucun appel réseau : passerelle et transcription simulées. Le test de non-régression compare le français et
l'anglais aux sorties du code d'AVANT le lot (`tests/donnees/reference_postlang.json`, faites par
`scripts/reference_postlang.py` sur c752b00)."""
import dataclasses
import json
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from voilaclip import copywriter, copywriter_langues, langue_streamer
from voilaclip.media import scoring

AUTRES = ("es", "de", "it", "pt")
# Un même moment, raconté par un streamer de chaque langue : victoire au bout d'un duel avec 1 point de vie.
DITS = {
    "es": "¡No, no, no! No puede ser. Me queda 1 de vida y voy a por el jefe igual. ¡Vamos, vamos!",
    "de": "Nein nein nein, das kann nicht sein! Ich hab noch 1 HP und versuch's trotzdem. Los geht's!",
    "it": "No no no, non è possibile! Mi resta 1 HP e ci provo lo stesso. Dai dai dai!",
    "pt": "Não, não, não, não pode ser! Tenho 1 de vida e vou na mesma ao boss. Bora lá!",
}
# L'avis du moment, écrit par un observateur (troisième personne) : jamais recopié dans un post.
VUS = {"es": "el jugador gana el duelo casi sin vida", "de": "der Spieler gewinnt das Duell mit fast keinem Leben",
       "it": "il giocatore vince il duello quasi senza vita", "pt": "o jogador ganha o duelo quase sem vida"}
ACCROCHES = {"es": "LO INTENTO IGUAL", "de": "ICH VERSUCH'S TROTZDEM", "it": "CI PROVO LO STESSO",
             "pt": "VOU NA MESMA"}
# Ce qui trahirait une phrase française ou anglaise restée dans un post d'une autre langue.
FRANCAIS = {"je", "mon", "avec", "dans", "pour", "une", "est", "sur", "chaine"}
ANGLAIS = {"the", "my", "and", "with", "of", "is", "full", "channel"}
TEXTES_FR_EN = [t for lang in ("fr", "en") for fam in copywriter.TITLE_TEMPLATES[lang].values() for t in fam.values()]
TEXTES_FR_EN += ["Le live complet", "The full stream", "Un moment de mon live", "A moment from my stream",
                 "ma chaîne", "my channel", "Collaboration commerciale avec"]


def brief(langue, **kw):
    base = {"game_key": "fortnite", "labels": ["victory", "scream"], "transcript": DITS[langue], "streamer": "Suko",
            "description": VUS[langue], "hooks": [ACCROCHES[langue]], "lang": langue, "seed": "short-1"}
    base.update(kw)
    return copywriter.Brief(**base)


@pytest.fixture(autouse=True)
def passerelle_coupee(monkeypatch):
    from voilaclip import config
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    config.reload_settings()
    yield
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    config.reload_settings()


def passerelle(monkeypatch, answer, calls):
    from voilaclip import config
    monkeypatch.setenv("OPENAI_BASE_URL", "http://passerelle.test/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "cle-de-test")
    config.reload_settings()

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        return Resp()
    monkeypatch.setattr(copywriter.httpx, "post", fake_post)


def mots(text: str) -> set[str]:
    sans_tags = re.sub(r"#\w+", " ", text)
    return set(re.findall(r"[a-z]+", copywriter._norm(sans_tags)))


# ---------------------------------------------------------------- rédacteur sans modèle


@pytest.mark.parametrize("lang", AUTRES)
def test_posts_sans_modele_dans_la_langue_du_streamer(lang):
    b = brief(lang)
    out = copywriter.write_posts(b, gateway=False)
    assert set(out) == set(copywriter.POST_NETWORKS)
    for network, fields in out.items():
        texte = copywriter.compose_text(network, fields, lang=lang)
        tout = "\n".join([fields["title"], texte] + [v["text"] for v in fields["variants"]["titles"]])
        assert not any(phrase in tout for phrase in TEXTES_FR_EN), (network, tout)
        assert not (mots(tout) & FRANCAIS) and not (mots(tout) & ANGLAIS), (network, mots(tout) & (FRANCAIS | ANGLAIS))
        assert copywriter.check_fields(network, fields, lang=lang) == [], (network, fields)   # longueurs tenues
        assert not any(t.endswith("fr") for t in fields["hashtags"])
        for variant in fields["variants"]["titles"]:
            assert copywriter.voice(variant["text"], b) != "tiers", variant      # jamais « le streamer », « il »
            assert len(variant["text"]) <= copywriter.RULES[network].title_max
        mine = copywriter_langues.CTA_MINE.get(lang)
        assert fields["cta"] == (mine[0] if mine else copywriter.CTA[lang].format(ou=copywriter.CTA_PLACE[lang]))
    # La description ne recopie pas l'avis (« el jugador gana… ») : elle parle à la première personne.
    description = out["youtube"]["description"]
    assert VUS[lang] not in description and not copywriter.about_streamer(description, b)
    assert description.startswith(copywriter_langues.SUMMARY[lang][0].split("{")[0])
    assert copywriter_langues.LARGE_TAGS[lang]["tiktok"][0] in out["tiktok"]["hashtags"]
    # Les titres viennent des gabarits de la langue ou des mots du streamer, entre les guillemets de la langue.
    opener, closer = copywriter_langues.QUOTES[lang]
    gabarits = set(copywriter.TITLE_TEMPLATES[lang]["victory"].values())
    for variant in out["tiktok"]["variants"]["titles"]:
        text = variant["text"]
        assert text in gabarits or (text.startswith(opener) and text.endswith(closer)), text


@pytest.mark.parametrize("lang", AUTRES)
def test_appel_au_live_et_mention_dans_la_langue(lang):
    b = brief(lang, channel="https://www.twitch.tv/suko", next_live="21 h")
    yt, tk = copywriter.cta_text(b, "youtube"), copywriter.cta_text(b, "tiktok")
    assert "twitch.tv/suko" in yt and "21 h" in yt and "Twitch (suko)" in tk and "twitch.tv" not in tk
    assert yt == copywriter.CTA_LIVE[lang].format(quand="21 h", ou="twitch.tv/suko")
    mention = copywriter.sponsor_mention(lang, "Marque")
    assert mention.startswith("Collaboration commerciale / ") and mention.endswith(" Marque")
    texte = copywriter.compose_text("instagram", {"caption": "Hola", "hashtags": []}, lang=lang, sponsored=True,
                                    partner="Marque")
    assert texte.startswith(mention)


def test_ponctuation_et_troncature_de_chaque_langue():
    # ¿ ¡ en espagnol ; guillemets de chaque langue autour d'une citation.
    assert all(t.startswith("¿") and t.endswith("?") for fam in copywriter.TITLE_TEMPLATES["es"].values()
               for f, t in fam.items() if f == "question")
    assert copywriter._quoted("hola", "es") == "«Hola»" and copywriter._quoted("hallo", "de") == "„Hallo“"
    assert copywriter._quoted("ciao", "it") == "«Ciao»" and copywriter._quoted("olá", "pt") == "«Olá»"
    assert copywriter._quoted("salut", "fr") == "« Salut »" and copywriter._quoted("hi", "en") == "“Hi”"
    for lang, (opener, closer) in copywriter_langues.QUOTES.items():
        long = f"{opener}Me queda una sola vida y aun así voy directo contra el jefe final{closer}"
        for limit in (20, 30, 45):
            cut, how = copywriter.shorten(long, limit, lang)
            assert how == "tronque" and len(cut) <= limit and "…" in cut, (lang, cut)
            kept = cut.split("…")[0]
            assert long.startswith(kept) and long[len(kept)] == " ", (lang, cut)       # jamais un mot coupé
    # Une citation ouverte et coupée se referme avec le guillemet de la langue.
    assert copywriter.shorten("Er sagt „nein nein nein, das kann nicht sein", 30, "de")[0].endswith("…“")
    assert copywriter.shorten("Dice «no puede ser, esto no puede ser", 25, "es")[0].endswith("…»")
    # Un titre rendu entre guillemets droits prend ceux de la langue.
    assert copywriter.tidy_title('"Nein nein nein"', brief("de")) == "„Nein nein nein“"
    assert copywriter.tidy_title('"No puede ser"', brief("es")) == "«No puede ser»"


@pytest.mark.parametrize("lang, superlatif, juron, tiers, bon, fin", [
    ("es", "Increíble jugada con 1 de vida", "Joder, qué miedo con el jefe", "El streamer va a por el jefe final",
     "Me queda 1 de vida contra el jefe", "Gano la partida con 1 de vida"),
    ("de", "Unglaublicher Move mit 1 HP", "Scheiße, der Boss kommt", "Der Streamer geht mit 1 HP ins Duell",
     "Noch 1 HP, und der Boss kommt", "Ich gewinne das Duell mit 1 HP"),
    ("it", "Giocata pazzesca con 1 HP", "Cazzo, arriva il boss", "Lo streamer affronta il boss con 1 HP",
     "Mi resta 1 HP, e arriva il boss", "Vinco il duello con 1 HP"),
    ("pt", "Jogada incrível com 1 de vida", "Caralho, o boss está a chegar", "O streamer enfrenta o boss com 1 de vida",
     "Tenho 1 de vida e o boss a chegar", "Ganhei o duelo com 1 de vida"),
])
def test_regles_de_chaque_langue(lang, superlatif, juron, tiers, bon, fin):
    b = brief(lang)
    assert copywriter.dishonest(superlatif, b) == "superlatif"
    assert copywriter.dishonest(bon, b) == "" and copywriter.dishonest(bon.replace("1", "7"), b) == "chiffre"
    assert copywriter.profane(juron, lang) and not copywriter.profane(bon, lang)
    assert "voix_tiers" in copywriter.title_score(tiers, b)[1]
    assert "fin_racontee" in copywriter.title_score(fin, b)[1]
    score_bon = copywriter.title_score(bon, b)[0]
    assert score_bon > copywriter.title_score(tiers, b)[0] and score_bon > copywriter.title_score(juron, b)[0]
    assert copywriter.dishonest("Hecho con IA" if lang == "es" else "inteligencia artificial", brief("es")) \
        == "fournisseur"
    assert copywriter.dishonest("Mit KI geschnitten", brief("de")) == "fournisseur"
    assert copywriter.dishonest("Eu ia morrer ali", brief("pt")) == ""          # « ia » : un verbe en portugais


@pytest.mark.parametrize("lang", AUTRES)
def test_posts_avec_le_modele_dans_la_langue(monkeypatch, lang):
    cases = {
        "es": ["Me queda 1 de vida contra el jefe 😱", "Increíble jugada con 1 de vida", "Joder, qué miedo",
               "El streamer va a por el jefe final", "¿Tú lo habrías intentado con 1 de vida?"],
        "de": ["Noch 1 HP, und der Boss kommt 😱", "Unglaublicher Move mit 1 HP", "Scheiße, der Boss kommt",
               "Der Streamer geht mit 1 HP ins Duell", "Hättest du es mit 1 HP versucht?"],
        "it": ["Mi resta 1 HP, e arriva il boss 😱", "Giocata pazzesca con 1 HP", "Cazzo, arriva il boss",
               "Lo streamer affronta il boss con 1 HP", "Ci avresti provato con 1 HP?"],
        "pt": ["Tenho 1 de vida e o boss a chegar 😱", "Jogada incrível com 1 de vida", "Caralho, o boss",
               "O streamer enfrenta o boss com 1 de vida", "Terias tentado com 1 de vida?"],
    }[lang]
    answer = {"titles": [{"formula": f, "text": t} for f, t in zip(("enjeu", "situation", "reaction", "situation",
                                                                       "question"), cases)],
              "summary": {"es": "Me queda 1 de vida y voy igual.", "de": "Ich hab noch 1 HP und versuch's trotzdem.",
                          "it": "Mi resta 1 HP e ci provo lo stesso.", "pt": "Tenho 1 de vida e vou na mesma."}[lang],
              "captions": {"tiktok": cases[0]}, "keywords": ["fortnite"], "hashtags": ["#fortnite", "#horsujet"]}
    calls: list = []
    passerelle(monkeypatch, answer, calls)
    out = copywriter.write_posts(brief(lang))
    body = calls[0]
    assert "temperature" not in body
    assert body["messages"][0]["content"] == copywriter.POSTS_SYSTEM[lang]
    contexte = body["messages"][1]["content"]
    assert f"{copywriter_langues.CONTEXT[lang][1]}: Fortnite" in contexte and "Jeu :" not in contexte
    titles = [v["text"] for v in out["youtube"]["variants"]["titles"]]
    assert out["youtube"]["source"] == "assistant"
    assert any(cases[0] in v["text"] for v in out["tiktok"]["variants"]["titles"])          # le titre du modèle
    assert cases[1] not in " ".join(titles) and not copywriter.profane(titles[0], lang)       # superlatif écarté
    assert cases[3] not in titles[0]                                                          # « le streamer »
    mat = copywriter.material(brief(lang), answer)
    assert {"text": copywriter.tidy_title(cases[1], brief(lang)), "reason": "superlatif"} in mat["rejected"]
    assert out["youtube"]["description"] == answer["summary"]


def test_posts_dans_une_autre_langue_que_le_live(monkeypatch):
    """Un streamer espagnol qui publie en anglais : rien de sa transcription n'est recopié tel quel (ce serait
    de l'espagnol dans un post anglais) ; le modèle apprend la langue du live."""
    b = brief("es", lang="en", live_lang="es")
    assert (b.lang, b.live_lang, b.same_language) == ("en", "es", False)
    out = copywriter.write_posts(b, gateway=False)
    for fields in out.values():
        assert not any(t["formula"] == "citation" for t in fields["variants"]["titles"])
        assert "No puede ser" not in fields["title"] and fields["cta"] == "The full stream is on my channel."
    assert out["youtube"]["description"] == "A moment from my stream on Fortnite: win."
    calls: list = []
    passerelle(monkeypatch, {"titles": []}, calls)
    copywriter.write_posts(b)
    assert "Language spoken on stream: Spanish." in calls[0]["messages"][1]["content"]


# ---------------------------------------------------------------- mots incrustés, lexique oral


@pytest.mark.parametrize("lang", ("en",) + AUTRES)
def test_accroches_incrustees_dans_la_langue_du_live(monkeypatch, lang):
    from voilaclip.media import montage, thumbnail
    out = copywriter.generate("fortnite", ["victory"], DITS.get(lang, ""), [], "Suko", seed="s1", lang=lang)
    table = copywriter_langues.HOOK_TEMPLATES[lang]["victory"]
    assert sorted(out["hooks"]) == sorted(table[0]) and sorted(out["titles"]["tiktok"]) == sorted(table[1])
    assert copywriter_langues.FOR_YOU[lang] in out["hashtags"]["tiktok"] and "#pourtoi" not in out["hashtags"]["tiktok"]
    assert "Abonne-toi" not in out["description"] and "Suko" in out["description"]
    assert set(thumbnail.thumb_texts([], "", "", lang=lang)) == set(thumbnail.RESERVE[lang])
    calls: list = []
    passerelle(monkeypatch, {"hooks": ["ACCROCHE", "PUTAIN"], "titles": {}}, calls)
    out = copywriter.generate("fortnite", ["victory"], "x", [], "Suko", seed="s1", lang=lang)
    assert calls[0]["messages"][0]["content"] == copywriter_langues.HOOK_SYSTEM[lang]
    assert calls[0]["messages"][1]["content"].startswith(copywriter_langues.HOOK_CONTEXT[lang][0] + ": Fortnite")
    # Cartons d'une compilation et ralenti : dans la langue du live ; en français, rien ne change.
    segments = [{"role": "mort", "start": t, "end": t + 3, "peak": t + 2} for t in (10, 60, 120)]
    segments.append({"role": "reussite", "start": 200, "end": 220, "peak": 215})
    fr = [p.text for p in montage.plan_compilation(segments)]
    traduit = [p.text for p in langue_streamer.cartons(montage.plan_compilation(segments), lang)]
    assert fr != traduit and not any(t in traduit for t in fr if t)
    assert langue_streamer.cartons([montage.replay_piece(10, 60)], lang)[0].text == langue_streamer.CARTONS[lang]["RALENTI"]
    assert [p.text for p in langue_streamer.cartons(montage.plan_compilation(segments), "fr")] == fr


def test_lexique_oral_par_langue():
    assert scoring.keywords_for("fr") is scoring.KEYWORDS and scoring.keywords_for("en") is scoring.KEYWORDS
    phrases = {"es": "¡No puede ser! Dios mío, clipea eso", "de": "Nein nein nein, das kann nicht sein, clippt das",
               "it": "Non è possibile, oddio, clippatela", "pt": "Não pode ser, meu deus, clipem isso"}
    for lang, phrase in phrases.items():
        assert scoring.keyword_score(phrase, lang) == 1.0, lang          # plafonné, comme en français
        assert scoring.keyword_score(phrase, "fr") < 0.5, lang          # la table française ne les entend pas
        assert scoring.keyword_score("una partida tranquila, sin nada", lang) == 0
    assert scoring.keyword_score("Scheiße, was zur Hölle", "de") > 0                  # « ß » et « ö » lus
    # Mêmes poids que le français pour les mêmes intentions.
    assert scoring.keywords_for("es")["no puede ser"] == scoring.KEYWORDS["c'est pas possible"]
    assert scoring.keywords_for("de")["oh mein gott"] == scoring.KEYWORDS["oh mon dieu"]
    assert scoring.keywords_for("it")["sono morto"] == scoring.KEYWORDS["je suis mort"]
    assert scoring.keywords_for("pt")["ganhamos"] == scoring.KEYWORDS["on a gagne"]
    # La meilleure citation suit le lexique de la langue de la transcription.
    assert copywriter.best_quote(DITS["es"], lang="es") == "¡No, no, no!"


# ---------------------------------------------------------------- un espace existant ne change pas


def test_francais_et_anglais_inchanges(env, monkeypatch):
    """Les sorties du rédacteur, des accroches, du juge, du lexique oral et des miniatures en français (et en
    anglais) sont celles du code d'avant le lot, à l'octet près (corps envoyés à la passerelle compris)."""
    import httpx

    from scripts import reference_postlang
    from voilaclip import config
    from voilaclip.media import parallele
    for name in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "LANGUAGE"):
        monkeypatch.setenv(name, "fr" if name == "LANGUAGE" else "")
    monkeypatch.setattr(httpx, "post", httpx.post)                    # rendus à la fin du test
    monkeypatch.setattr(parallele, "poster", parallele.poster)
    monkeypatch.setattr(config, "settings", config.settings)
    attendu = json.loads((Path(__file__).parent / "donnees" / "reference_postlang.json").read_text(encoding="utf-8"))
    obtenu = reference_postlang.sorties()
    # Le suivi de la passerelle (« user » et « metadata », voilaclip.mesure.suivi_passerelle, vérifié par
    # tests/test_suivi_passerelle.py) s'ajoute à chaque corps envoyé : le reste du corps ne change pas.
    for key in [k for k in obtenu if "corps" in k]:
        for corps in obtenu[key]:
            assert corps.pop("user").startswith("voilaclip:") and isinstance(corps.pop("metadata"), dict), key
    assert sorted(obtenu) == sorted(attendu)
    for key in attendu:
        assert obtenu[key] == attendu[key], key


def test_le_juge_apprend_la_langue_du_live(monkeypatch):
    from voilaclip import config
    from voilaclip.media import expressions, parallele
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True))
    bodies = []

    class Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"emotion": "joie", "description": "Gana."})}}]}
    monkeypatch.setattr(parallele, "poster", lambda url, json=None, **kw: bodies.append(json) or Resp())
    expressions.juge("Fortnite", DITS["es"], [], [], langue="es")
    expressions.juge("Fortnite", "Non non non", [], [])
    texte_es, texte_fr = (b["messages"][1]["content"][0]["text"] for b in bodies)
    assert "Langue du live : espagnol. Écris « description » et « raison » en espagnol" in texte_es
    assert "Langue du live" not in texte_fr and bodies[0]["messages"][0] == bodies[1]["messages"][0]


# ---------------------------------------------------------------- réglage de l'espace


def _espace(s, *, lang=None, cree=datetime(2026, 11, 20, tzinfo=UTC), email="l@example.com"):
    from voilaclip import services
    from voilaclip.models import Account
    user = services.login_user(s, email=email, name="L")
    user.lang = lang
    account = s.get(Account, user.account_id)
    account.created_at = cree
    s.flush()
    return account


def test_langue_des_lives_et_des_posts(env):
    from voilaclip import db, posts
    with db.session() as s:
        neuf = _espace(s, lang="de")
        assert langue_streamer.langue_live(s, neuf) == "de" and posts.account_lang(s, neuf) == "de"
        assert langue_streamer.enregistrer(neuf, "es", "en")
        assert (langue_streamer.langue_live(s, neuf), posts.account_lang(s, neuf)) == ("es", "en")
        assert langue_streamer.enregistrer(neuf, "es", "")                      # « comme mes lives »
        assert posts.account_lang(s, neuf) == "es" and "lang" not in neuf.settings["posts"]
        for live, post in (("nl", ""), ("", "fr"), ("es", "xx"), ("fr-FR", "")):
            assert not langue_streamer.enregistrer(neuf, live, post)
        assert neuf.settings["langue_live"] == "es"
        sans_langue = _espace(s, email="m@example.com")
        assert langue_streamer.langue_live(s, sans_langue) == "fr" == posts.account_lang(s, sans_langue)


def test_une_langue_inconnue_rangee_en_base_est_ignoree(env):
    """Relecture : une valeur rangée hors du bloc (ancienne API, saisie à la main) ne casse rien : la langue
    retombe sur son défaut, jamais sur une langue que le produit ne parle pas."""
    from voilaclip import db, posts
    with db.session() as s:
        account = _espace(s, lang="it", email="x@example.com")
        for live, post in (("klingon", "xx"), ("", ""), (None, None), ("DE-de", "pt_BR")):
            account.settings = {"langue_live": live, "posts": {"lang": post}}
            attendu_live = "de" if live == "DE-de" else "it"
            assert langue_streamer.langue_live(s, account) == attendu_live
            assert posts.account_lang(s, account) == ("pt" if post == "pt_BR" else attendu_live)
            assert langue_streamer.langue_lue(s, account) == attendu_live


def test_un_espace_existant_garde_son_comportement(env):
    """Créé avant le lot et sans réglage : lives en français (LANGUAGE), posts selon la règle d'avant (la langue
    de la personne, ramenée au français ou à l'anglais) — même si la personne a choisi l'allemand."""
    from voilaclip import db, posts
    avant = datetime(2026, 11, 1, tzinfo=UTC)
    with db.session() as s:
        for lang, attendu in ((None, "fr"), ("fr", "fr"), ("en", "en"), ("de", "en")):
            account = _espace(s, lang=lang, cree=avant, email=f"{lang}@example.com")
            assert langue_streamer.langue_live(s, account) == "fr"
            assert posts.account_lang(s, account) == attendu
        assert langue_streamer.enregistrer(account, "de", "")       # il règle sa langue : la règle nouvelle
        assert (langue_streamer.langue_live(s, account), posts.account_lang(s, account)) == ("de", "de")


def test_un_espace_existant_anglophone_garde_ses_posts_et_ses_miniatures(env):
    """Relecture : un espace d'avant le lot, sans réglage, dont la personne a choisi l'anglais. Avant le lot, ses
    posts étaient en anglais et le rédacteur lisait la transcription et l'avis du moment comme écrits dans la
    langue des posts (citation, avis repris, miniatures en anglais) : il le fait toujours, alors que sa
    transcription reste demandée en français (LANGUAGE)."""
    from test_posts import make_short

    from voilaclip import db, posts
    from voilaclip.models import Account, User
    with db.session() as s:
        sh = make_short(s, name="Ancien")
        account = s.get(Account, sh.account_id)
        account.created_at = datetime(2026, 11, 1, tzinfo=UTC)
        s.query(User).filter(User.account_id == account.id).one().lang = "en"
        s.flush()
        b = posts.brief_for(s, sh)
        assert (b.lang, b.live_lang, b.same_language) == ("en", "en", True)
        assert langue_streamer.langue_live(s, account) == "fr"          # transcription, cartons, accroches : français
        assert langue_streamer.langue_lue(s, account) == "en"           # miniatures et matière des posts : anglais
        langue_streamer.enregistrer(account, "de", "en")                # dès qu'il règle : la règle nouvelle
        assert langue_streamer.langue_lue(s, account) == "de" == posts.brief_for(s, sh).live_lang


@pytest.mark.parametrize("lang, texte", [
    ("es", "Sigo con 20 de vida y el rival con su Vandal"), ("es", "Tres rivales y sus granadas en B"),
    ("de", "Das kann nicht sein, nur noch 30 Leben"), ("de", "Zwei Teams und ihre Waffen im letzten Kreis"),
    ("de", "Muss das sein? Der Sturm kommt"), ("it", "Il Barone e la sua vita a metà"),
    ("it", "Rubo il Barone, loro con i suoi buff"),
])
def test_un_possessif_ou_un_verbe_n_est_pas_le_streamer(lang, texte):
    """Relecture : en espagnol et en italien, le sujet se tait ; « su », « sua » y sont le plus souvent ceux d'un
    adversaire. En allemand, « sein » est aussi le verbe « être », « ihre » le « leur ». Une telle légende du
    modèle n'est pas écartée pour sa voix (elle l'était : légende perdue, gabarit à la place)."""
    b = brief(lang)
    assert not copywriter.about_streamer(texte, b), texte


@pytest.mark.parametrize("lang, texte", [
    ("es", "Ella abre el cofre"), ("de", "Er öffnet die Kiste"), ("de", "Er zieht seine Waffe"),
    ("it", "Lui apre il forziere"), ("pt", "Ele abre o baú"), ("pt", "O baú dele está aberto"),
])
def test_la_troisieme_personne_reste_reconnue(lang, texte):
    assert copywriter.about_streamer(texte, brief(lang)), texte


@pytest.mark.parametrize("lang", AUTRES)
def test_les_accroches_de_secours_tiennent_sur_la_miniature(lang):
    """Relecture : la miniature garde 2 à 4 mots et retire les mots-outils en fin de texte ; « SCHAU DIR DAS AN »
    y perdait sa particule (« SCHAU DIR DAS »), « DAMIT HAB ICH NICHT GERECHNET » son premier mot."""
    from voilaclip.media import thumbnail
    for hooks, _titles in copywriter_langues.HOOK_TEMPLATES[lang].values():
        for hook in hooks:
            assert thumbnail.thumb_texts([hook], "", "", lang=lang, count=1)[0] == hook.rstrip("…"), hook


def test_bloc_langues_dans_les_reglages(client):
    from conftest import login

    from voilaclip import db
    from voilaclip.models import Account, User
    login(client, "Lena")
    with db.session() as s:
        user = s.query(User).filter(User.name == "Lena").one()
        user.lang = "de"
        s.get(Account, user.account_id).created_at = datetime(2026, 11, 20, tzinfo=UTC)
        acc = user.account_id
    page = client.get("/app/reglages").text
    assert 'id="langues"' in page and 'action="/app/reglages/langues"' in page
    assert '<option value="de" selected>Deutsch</option>' in page
    r = client.post("/app/reglages/langues", data={"live": "it", "posts": "en"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/reglages#langues"
    with db.session() as s:
        account = s.get(Account, acc)
        assert account.settings["langue_live"] == "it" and account.settings["posts"]["lang"] == "en"
    page = client.get("/app/reglages").text
    assert '<option value="it" selected>Italiano</option>' in page and '<option value="en" selected>English</option>' in page
    r = client.post("/app/reglages/langues", data={"live": "klingon"}, follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        assert s.get(Account, acc).settings["langue_live"] == "it"


# ---------------------------------------------------------------- la transcription reçoit la bonne langue


def test_le_recalage_transcrit_dans_la_langue_du_live(env, monkeypatch):
    from test_bornes import TALK, WORDS, synth
    from test_recalage import _probe, _seed

    from voilaclip import config, db, pipeline
    from voilaclip.media import transcribe
    from voilaclip.models import Account, Moment
    _probe(monkeypatch)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, transcribe_backend="gateway"))
    langues = []

    def fake(wav, language=None):
        langues.append(language)
        return transcribe.offset(WORDS, -8.0)
    monkeypatch.setattr(transcribe, "transcribe", fake)
    narrow = [w for w in WORDS if 13.0 <= w["s"] <= 36.0]
    for email, reglage in (("ancien@example.com", None), ("de@example.com", "de")):
        ids = _seed(synth(60.0, TALK), email=email, transcript=narrow)
        if reglage:
            with db.session() as s:
                account = s.get(Account, s.get(Moment, ids["moment"]).account_id)
                langue_streamer.enregistrer(account, reglage, "")
        assert pipeline.recaler_moment(ids["moment"])["transcription"] == "refaite"
    assert langues == ["fr", "de"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
@pytest.mark.parametrize("reglage", (None, "es"))
def test_l_analyse_transcrit_et_juge_dans_la_langue_du_live(env, monkeypatch, tmp_path, reglage):
    """Analyse d'une petite vidéo : la transcription reçoit la langue du live, le juge l'apprend (hors
    français), les mots dits à l'oral se lisent dans le lexique de la langue."""
    from test_bornes import said, synth
    from test_classement import VERDICT
    from test_classement import passerelle as juge_simule

    from voilaclip import config, db, services, worker
    from voilaclip.media import audio, transcribe, vision
    from voilaclip.models import Account, Moment
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, transcribe_backend="gateway", ocr_enabled=False, face_emotion=False, voice_emotion=False))
    bodies = juge_simule(monkeypatch, VERDICT)
    talk = [(3.0, 9.0), (9.8, 16.0), (16.9, 24.0), (25.0, 31.0), (32.2, 38.0), (39.0, 44.0)]
    texts = ["Bueno, empezamos la partida tranquilos.", "Mira bien ese cofre en la esquina,",
             "creo que es el momento de ir.", "¡No, no, no! No puede ser, me ha matado.",
             "Dios mío, clipea eso, clipea eso.", "y esta vez sale tranquilo."]
    if reglage is None:
        texts[3:5] = ["Non non non c'est pas possible il m'a eu.", "Oh mon dieu clippez ça, clippez ça."]
    words = [w for text, (a, b) in zip(texts, talk) for w in said(text, a, b)]
    pcm = synth(48.0, talk)
    wav = audio.write_wav(pcm, 0, 48.0, tmp_path / "son.wav")
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=48", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(video)], check=True)
    window, langues = {}, []
    real_write = audio.write_wav

    def write(samples, a, b, out, sr=16000):
        window.update(a=max(0.0, a), b=b)
        return real_write(samples, a, b, out, sr)

    def fake(path, language=None):
        langues.append(language)
        heard = [w for w in words if w["s"] >= window["a"] and w["e"] <= window["b"]]
        return transcribe.offset(heard, -window["a"])
    monkeypatch.setattr(audio, "write_wav", write)
    monkeypatch.setattr(transcribe, "transcribe", fake)
    monkeypatch.setattr(vision, "find_webcam", lambda path, info, samples=16: {
        "box": [0.0, 0.5, 0.25, 0.5], "face": [0.05, 0.6, 0.1, 0.2], "confidence": 0.9})
    with db.session() as s:
        acc = services.login_user(s, email="a@example.com", name="A").account_id
        if reglage:
            langue_streamer.enregistrer(s.get(Account, acc), reglage, "")
        source_id = services.create_local_source(s, acc, video).id
        for t in (13.0, 35.0):
            services.add_marker(s, acc, source_id=source_id, t=t)
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    attendue = reglage or "fr"
    assert langues and set(langues) == {attendue}
    textes = [part["text"] for body in bodies for part in body["messages"][1]["content"] if part["type"] == "text"]
    assert textes and all(("Langue du live : espagnol." in t) == (reglage == "es") for t in textes)
    with db.session() as s:
        moments = s.query(Moment).filter(Moment.source_id == source_id).all()
        assert any((m.signals or {}).get("keywords", 0) >= 0.5 for m in moments)     # « no puede ser », « clipea »


def test_la_langue_des_lives_est_fixee_a_la_premiere_analyse(env):
    """Relecture du 16/11 : la langue des lives suivait le menu des langues ; un streamer français qui passait
    l'écran en anglais aurait fait transcrire ses vidéos suivantes en anglais, sans rien voir."""
    from datetime import timedelta

    from voilaclip import db, langue_streamer
    from voilaclip.models import Account, User
    with db.session() as s:
        neuf = Account(name="Neuf", created_at=langue_streamer.DEPUIS + timedelta(days=1))
        ancien = Account(name="Ancien", created_at=langue_streamer.DEPUIS - timedelta(days=1))
        s.add_all([neuf, ancien])
        s.flush()
        s.add_all([User(account_id=neuf.id, name="Streamer", lang="fr"), User(account_id=ancien.id, name="Ancien", lang="en")])
        ids = (neuf.id, ancien.id)
    with db.session() as s:
        neuf, ancien = s.get(Account, ids[0]), s.get(Account, ids[1])
        assert langue_streamer.figer(s, neuf) == "fr"                # la première analyse : la langue de la personne
        assert langue_streamer.figer(s, ancien) == "fr" and "langue_live" not in (ancien.settings or {})   # ancien : inchangé
    with db.session() as s:
        neuf = s.get(Account, ids[0])
        assert neuf.settings["langue_live"] == "fr"                  # gardée dans l'espace
        s.query(User).filter_by(account_id=neuf.id).one().lang = "en"      # il passe l'écran en anglais…
    with db.session() as s:
        neuf = s.get(Account, ids[0])
        assert langue_streamer.langue_live(s, neuf) == "fr" == langue_streamer.figer(s, neuf)   # … ses vidéos restent en français
        assert langue_streamer.enregistrer(neuf, "en", "")           # sauf s'il la change exprès dans Réglages
        assert langue_streamer.langue_live(s, neuf) == "en"
