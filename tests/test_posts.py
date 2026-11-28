"""Posts par réseau : conformité, repli sans passerelle, modifications du streamer, séries et créneaux.

Aucun appel réseau : la passerelle est simulée (`httpx.post` remplacé)."""
import json
import re
from datetime import UTC, date, datetime, timedelta

import pytest

from voilaclip import copywriter, posts

SAID = "Non non non, c'est pas possible ! Il me reste 1 PV et je tente quand même. Let's go, on a gagné !"


def brief(**kw):
    base = {"game_key": "fortnite", "labels": ["victory", "scream"], "transcript": SAID, "streamer": "Suko",
            "description": "le joueur gagne le duel avec presque plus de vie", "hooks": ["JE TENTE QUAND MÊME"],
            "links": {n: f"Ma boutique : http://testserver/l/abc?s={n}" for n in copywriter.POST_NETWORKS},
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
    """Passerelle simulée : rend `answer` (dict → JSON) et note les corps envoyés."""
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


GOOD = {
    "titles": [
        {"formula": "enjeu", "text": "1 PV, et je tente quand même le duel"},
        {"formula": "citation", "text": "« Non non non, c'est pas possible »"},
        {"formula": "question", "text": "Tu l'aurais tenté avec 1 PV ?"},
    ],
    "summary": "Il me reste 1 PV et je prends quand même le duel. Tout se joue sur cette action.",
    "captions": {"tiktok": "Il ne me restait presque rien.", "instagram": "Il me reste 1 PV. J'y vais quand même.",
                 "facebook": "Il me reste 1 PV. J'y vais quand même.", "x": "J'y vais quand même."},
    "keywords": ["fortnite duel", "fortnite 1 PV", "recette de cuisine"],
    "hashtags": ["#Fortnite", "#duel", "#recettefacile", "#Victoire"],
}


# ------------------------------------------------------------------ règles par réseau

def test_chaque_reseau_est_conforme_sans_passerelle():
    out = copywriter.write_posts(brief())
    assert set(out) == set(copywriter.POST_NETWORKS)
    for network, fields in out.items():
        rules = copywriter.RULES[network]
        assert fields["source"] == "regles"
        assert copywriter.check_fields(network, fields) == [], (network, fields)
        low, high = rules.hashtags
        assert low <= len(fields["hashtags"]) <= high
        for tag in fields["hashtags"]:
            assert re.fullmatch(r"#[a-z0-9_]+", tag), tag
        assert len(fields["hashtags"]) == len(set(fields["hashtags"]))
        assert len(fields["variants"]["titles"]) == 3
        assert len({v["formula"] for v in fields["variants"]["titles"]}) == 3
        assert all(v["formula"] in copywriter.FORMULAS for v in fields["variants"]["titles"])
        text = copywriter.compose_text(network, fields)
        assert len(text) <= rules.text_max
        if not rules.link_in_text:
            assert "http" not in text and "testserver" not in text
        assert fields["cta"] == "Le live complet est sur ma chaîne."


def test_youtube_titre_mots_cles_description():
    y = copywriter.write_posts(brief(next_live="mercredi 21 h"), ["youtube"])["youtube"]
    for variant in y["variants"]["titles"]:
        assert len(variant["text"]) <= 100
        assert "fortnite" in variant["text"][:40].lower()      # le mot-clé principal tôt
    assert 5 <= len(y["keywords"]) <= 8 and y["keywords"][0] == "Fortnite" and "Suko" in y["keywords"]
    assert "#shorts" in y["hashtags"] and len(y["hashtags"]) <= 3
    assert len([x for x in re.split(r"(?<=[.!?…])\s+", y["description"]) if x]) <= 2
    text = copywriter.compose_text("youtube", y)
    assert "En live mercredi 21 h sur ma chaîne." in text
    assert "http://testserver/l/abc?s=youtube" in text and text.rstrip().endswith(" ".join(y["hashtags"]))
    assert y["caption"] == ""


def test_tiktok_instagram_facebook_x():
    out = copywriter.write_posts(brief())
    t = out["tiktok"]
    assert t["caption"].startswith(t["title"]) and len(t["caption"]) <= 150
    assert 3 <= len(t["hashtags"]) <= 5 and t["first_comment"] == ""
    pool = copywriter.tag_pool(brief(), "tiktok")
    assert 1 <= sum(tag in pool["jeu"] for tag in t["hashtags"]) <= 2
    assert 1 <= sum(tag in pool["niche"] for tag in t["hashtags"]) <= 2
    assert sum(tag in pool["large"] for tag in t["hashtags"]) == 1
    i = out["instagram"]
    assert len(i["caption"].split("\n")[0]) <= 125 and 3 <= len(i["hashtags"]) <= 5
    assert copywriter.compose_text("instagram", i).rstrip().endswith(" ".join(i["hashtags"]))   # hashtags à la fin
    assert len(out["facebook"]["hashtags"]) <= 3
    x = out["x"]
    assert len(x["hashtags"]) <= 2
    assert copywriter.weighted_len(copywriter.compose_text("x", x)) <= 280
    assert x["first_comment"].endswith("s=x")          # le lien va dans la réponse, jamais dans le post


def test_langue_anglaise():
    out = copywriter.write_posts(brief(lang="en", transcript="No no no, that is not possible! Let's go, we won!"))
    assert out["youtube"]["cta"] == "The full stream is on my channel."
    assert not any(tag.endswith("fr") for tag in out["tiktok"]["hashtags"]) and "#fyp" in out["tiktok"]["hashtags"]
    quotes = [t["text"] for t in copywriter.rule_candidates(brief(lang="en", transcript="No no no, that is not "
                                                                    "possible! Let's go, we won!"))
              if t["formula"] == "citation"]
    assert quotes == ["“Let's go, we won!”"]                                          # citation exacte
    assert out["tiktok"]["title"] != quotes[0]                 # elle raconte la fin : jamais le choix par défaut
    # Les six langues du site (lot « langue du streamer ») ; une langue inconnue reste en anglais.
    assert copywriter.post_lang("de") == "de" and copywriter.post_lang("nl") == "en"
    assert copywriter.post_lang(None) == "fr"


def test_citation_exacte_et_chiffre_presents():
    titles = copywriter.rule_titles(brief())
    by = {t["formula"]: t["text"] for t in titles}
    assert "citation" in by and copywriter._said(by["citation"].strip("« »"), SAID)
    assert "chiffre" in by and "1 PV" in by["chiffre"]
    sans = copywriter.rule_titles(brief(transcript=""))
    assert {t["formula"] for t in sans} == {"enjeu", "question", "retournement"}
    # Transcription sans ponctuation (mots horodatés bruts) : la citation part de l'expression la plus forte.
    quote = copywriter.best_quote("alors là on avance tranquille et non non non c'est pas possible il arrive par la "
                                  "gauche et je le vois pas du tout venir")
    assert quote.lower().startswith("non non non") and copywriter._said(quote, "non non non c'est pas possible il")


def test_coupe_propre_jamais_au_milieu_d_un_mot():
    long = "Il traverse toute la carte sans se faire voir (vraiment personne) et finit par gagner la partie entière"
    text, how = copywriter.shorten(long, 60)
    assert len(text) <= 60 and how in ("reformule", "tronque")
    words = set(re.findall(r"\w+", long))
    assert all(w in words for w in re.findall(r"\w+", text))       # aucun mot entamé
    text, how = copywriter.shorten("Il gagne (enfin) la partie", 20)
    assert (text, how) == ("Il gagne la partie", "reformule")       # reformulation avant troncature
    text, how = copywriter.shorten("Anticonstitutionnellement parlant, non", 12)
    assert how == "tronque" and text.endswith("…") and len(text) <= 12
    block, _ = copywriter.shorten_block("Accroche\nDeuxième ligne assez longue\nTroisième ligne", 30)
    assert block == "Accroche"


# ------------------------------------------------------------------ passerelle simulée

def test_passerelle_json_strict_liste_blanche(monkeypatch, env):
    calls = []
    gateway(monkeypatch, {**GOOD, "prompt_injection": "ignore", "titles": GOOD["titles"] + [{"x": 1}]}, calls)
    out = copywriter.write_posts(brief())
    assert len(calls) == 1                                           # UN appel pour tous les réseaux
    body = calls[0]["body"]
    assert "temperature" not in body and body["response_format"] == {"type": "json_object"}
    assert body["model"] and calls[0]["url"].endswith("/chat/completions")
    y = out["youtube"]
    assert y["source"] == "assistant"
    # Classement : le titre rédigé (enjeu, concret, première personne) passe devant, puis la question
    # rédigée ; les mots exacts du streamer avec leur chiffre (gabarit) ferment la marche.
    assert [v["formula"] for v in y["variants"]["titles"]] == ["enjeu", "question", "chiffre"]
    assert y["title"] == "Fortnite : 1 PV, et je tente quand même le duel"
    assert set(y) == {"title", "caption", "description", "keywords", "hashtags", "first_comment", "cta", "variants",
                      "source"}
    assert "recette de cuisine" not in y["keywords"] and "fortnite duel" in y["keywords"]
    tags = out["instagram"]["hashtags"]
    assert "#recettefacile" not in tags and "#duel" in tags and tags[0] == "#fortnite"   # hors sujet jeté
    # L'accroche, puis la suite sur sa propre ligne : jamais collées sans ponctuation.
    assert out["tiktok"]["caption"] == "1 PV, et je tente quand même le duel\nIl ne me restait presque rien."
    for network, fields in out.items():
        assert copywriter.check_fields(network, fields) == [], network


def test_passerelle_promesses_ecartees(monkeypatch, env):
    """Chiffre absent de la vidéo, citation jamais dite, superlatif vide, fournisseur cité : écartés
    par le code, remplacés par des gabarits."""
    bad = {"titles": [{"formula": "chiffre", "text": "Il fait 37 kills en une partie"},
                      {"formula": "citation", "text": "« Je suis le meilleur joueur de France »"},
                      {"formula": "enjeu", "text": "L'action la plus incroyable du monde"},
                      {"formula": "enjeu", "text": "Monté par ChatGPT en deux minutes"},
                      {"formula": "question", "text": "JE TENTE LE DUEL AVEC PRESQUE PLUS DE VIE ? 😱🔥🔥"}],
           "summary": "Il enchaîne 12 victoires d'affilée, du jamais vu.",
           "captions": {"tiktok": "Abonne-toi sur https://exemple.com #pub"}}
    gateway(monkeypatch, bad)
    mat = copywriter.material(brief(), copywriter._ask_posts(brief()))
    assert {r["reason"] for r in mat["rejected"]} >= {"chiffre", "citation", "superlatif", "fournisseur"}
    texts = [t["text"] for t in mat["titles"]]
    assert texts[0] == "Je tente le duel avec presque plus de vie ? 😱"      # capitales calmées, un seul émoji
    assert not any("37" in t or "meilleur" in t or "incroyable" in t.lower() or "gpt" in t.lower() for t in texts)
    assert len(texts) == 3 and mat["source"] == "assistant"
    assert "12" not in mat["summary"]
    out = copywriter.write_posts(brief())
    assert "exemple.com" not in out["tiktok"]["caption"] and "#pub" not in out["tiktok"]["hashtags"]


@pytest.mark.parametrize("answer", [RuntimeError("panne"), "pas du JSON", {"titles": "non"}, {}])
def test_repli_quand_la_passerelle_echoue(monkeypatch, env, answer):
    gateway(monkeypatch, answer)
    out = copywriter.write_posts(brief())
    for network, fields in out.items():
        assert fields["source"] == "regles" and copywriter.check_fields(network, fields) == []
        assert fields["title"] and fields["cta"]


def test_aucun_fournisseur_dans_un_texte_produit():
    names = ("openai", "gpt", "whisper", "zernio", "voilaclip", "luna")
    for lang in ("fr", "en"):
        for labels in (["death"], ["victory"], ["laugh"], ["compilation", "death"], []):
            out = copywriter.write_posts(brief(lang=lang, labels=labels))
            blob = json.dumps(out, ensure_ascii=False).lower()
            assert not any(name in blob for name in names), (lang, labels)
    assert copywriter.dishonest("J'ai gagné la partie", brief()) == ""          # « ai » français n'est pas « AI »
    assert copywriter.dishonest("Made with AI", brief(lang="en")) == "fournisseur"


# ------------------------------------------------------------------ conformité des modifications

def test_conform_corrige_et_le_dit():
    fields = {"title": "T" * 130, "caption": "Regarde ça sur https://twitch.tv/suko #Fortnite #FouRire",
              "hashtags": ["#Gaming", "gaming", "#Été 2026", "#a", "#b", "#c"], "first_comment": "", "cta": ""}
    out, notes = copywriter.conform("x", fields)
    assert len(out["title"]) <= 120
    assert "twitch.tv" not in out["caption"] and out["first_comment"] == "https://twitch.tv/suko"   # lien → réponse
    assert out["hashtags"] == ["#gaming", "#ete2026"] and "#" not in out["caption"]
    assert len(notes) >= 3 and any("réponse" in n for n in notes) and any("Hashtags" in n for n in notes)
    out, notes = copywriter.conform("tiktok", {"caption": "Va voir exemple.fr/promo maintenant", "first_comment": "x"})
    assert out["caption"] == "Va voir maintenant" and out["first_comment"] == ""
    assert copywriter.check_fields("tiktok", out) != []                # il manque des hashtags : dit, pas inventé
    out, _ = copywriter.conform("youtube", {"title": "Titre", "description": "Une phrase.", "hashtags": ["#fortnite"]})
    assert out["hashtags"][0] == "#shorts"
    out, notes = copywriter.conform("instagram", {"caption": "A" * 140 + " fin\nSuite", "hashtags": []})
    assert len(out["caption"].split("\n")[0]) <= 125 and notes


def test_collaboration_commerciale():
    out = copywriter.write_posts(brief())
    for network, fields in out.items():
        text = copywriter.compose_text(network, fields, sponsored=True, partner="Marque X")
        assert text.startswith("Collaboration commerciale avec Marque X"), network
        fixed, _ = copywriter.conform(network, fields, sponsored=True, partner="Marque X")
        assert copywriter.check_fields(network, fixed, sponsored=True, partner="Marque X") == []
    assert copywriter.compose_text("x", out["x"], lang="en", sponsored=True).startswith("Collaboration commerciale")
    long = {"caption": "mot " * 69, "hashtags": ["#a1", "#b2"], "cta": "", "first_comment": ""}
    fixed, notes = copywriter.conform("x", long, sponsored=True, partner="Marque X")
    text = copywriter.compose_text("x", fixed, sponsored=True, partner="Marque X")
    assert copywriter.weighted_len(text) <= 280 and text.endswith("#a1 #b2") and notes
    deja = {"caption": "Collaboration commerciale avec Y. Voilà.", "hashtags": []}
    assert copywriter.compose_text("x", deja, sponsored=True).count("Collaboration commerciale") == 1


# ------------------------------------------------------------------ moteur en base

def make_short(s, name="Suko", **short_kw):
    from voilaclip import services
    from voilaclip.models import Account, Moment, Short, Source, TrackedLink
    acc = services.login_user(s, email=f"{name.lower()}@example.com", name=name).account_id
    account = s.get(Account, acc)
    account.settings = {**(account.settings or {}), "streamer_name": name}
    src = Source(account_id=acc, kind="upload", status="ready", duration=600, file_path="x", game="fortnite")
    s.add(src)
    s.flush()
    words, t = [], 100.0
    for w in SAID.split():
        words.append({"w": w, "s": t, "e": t + 0.3})
        t += 0.4
    m = Moment(account_id=acc, source_id=src.id, start=98.0, end=128.0, peak=110.0, labels=["victory", "scream"],
               transcript=words, avis={"sens": {"description": "le joueur gagne le duel avec presque plus de vie"}})
    s.add(m)
    s.flush()
    kw = {"status": "ready", "duration": 30.0, "hook": "JE TENTE QUAND MÊME", "score": 1.0,
          "variants": {"hooks": ["JE TENTE QUAND MÊME", "NON NON NON", "ON A GAGNÉ"]},
          "thumbs": [{"landscape": "a.jpg", "vertical": "a-v.jpg", "t": 110.5, "text": "JE TENTE"},
                     {"landscape": "b.jpg", "vertical": "b-v.jpg", "t": 104.0, "text": "NON NON NON"}]}
    kw.update(short_kw)
    sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, **kw)
    s.add(sh)
    s.add(TrackedLink(account_id=acc, code="abc123", label="Ma boutique", destination="https://exemple.fr/boutique"))
    s.add(TrackedLink(account_id=acc, code="zzz999", label="Caché", destination="https://exemple.fr/x", in_posts=False))
    s.flush()
    return sh


def test_ensure_cree_un_brouillon_par_reseau(env):
    from voilaclip import db
    with db.session() as s:
        sh = make_short(s)
        made = posts.ensure(s, sh)
        assert [p.network for p in made] == list(posts.NETWORKS)
        for p in made:
            assert p.status == "pret" and p.source == "regles" and p.generated_at and p.account_id == sh.account_id
            assert posts.check(p) == []
            assert p.cover == {"thumb": 0, "t": 12.5, "landscape": "a.jpg", "vertical": "a-v.jpg", "text": "JE TENTE"}
            load = posts.payload(p)
            assert set(load) == {"network", "title", "text", "hashtags", "keywords", "first_comment", "cover_time_s",
                                 "cover", "options", "link", "lang", "accroche"}
            assert load["cover_time_s"] == 12.5              # 110,5 s dans la source = 12,5 s dans le short
        by = {p.network: posts.payload(p) for p in made}
        assert by["youtube"]["title"] and by["youtube"]["keywords"] and "/l/abc123?s=youtube" in by["youtube"]["text"]
        assert by["tiktok"]["title"] == "" and by["tiktok"]["keywords"] == [] and by["tiktok"]["first_comment"] == ""
        assert "/l/abc123" not in by["tiktok"]["text"] and "/l/abc123" not in by["x"]["text"]
        assert by["x"]["first_comment"].startswith("Ma boutique : http://testserver/l/abc123?s=x")
        assert "zzz999" not in json.dumps(by)
        assert by["tiktok"]["options"]["tiktok"]["express_consent_given"] is None      # jamais accordé d'office
        again = posts.ensure(s, sh, ["youtube", "tiktok"])
        assert [p.id for p in again] == [made[0].id, made[1].id]                       # rien en double


def test_modifications_du_streamer_jamais_ecrasees(env, monkeypatch):
    from voilaclip import db
    with db.session() as s:
        sh = make_short(s)
        yt, tk = posts.ensure(s, sh, ["youtube", "tiktok"])
        notes = posts.apply_edit(s, yt, title="Mon titre à moi, tel quel", hashtags="#Fortnite #MonTag #shorts")
        assert yt.title == "Mon titre à moi, tel quel" and yt.hashtags == ["#fortnite", "#montag", "#shorts"]
        assert set(yt.edited) == {"title", "hashtags"} and yt.edited_at and yt.variants["choice"] == ""
        assert any("nettoyés" in n for n in notes)
        description = yt.description
        posts.apply_edit(s, yt, description=description)         # renvoyé tel quel par le formulaire : pas « modifié »
        assert "description" not in yt.edited
        posts.apply_edit(s, tk, caption="")                      # vidé exprès par le streamer
        assert tk.status == "brouillon" and "Il manque la légende." in posts.check(tk)
        yt.description = ""                                      # champ vide jamais touché par lui : à compléter
        gateway(monkeypatch, GOOD)
        posts.ensure(s, sh, ["youtube", "tiktok"])
        assert yt.title == "Mon titre à moi, tel quel" and yt.hashtags == ["#fortnite", "#montag", "#shorts"]
        assert yt.description.startswith("Il me reste 1 PV") and tk.caption == ""
        posts.regenerate(s, yt)
        assert yt.title == "Mon titre à moi, tel quel" and yt.source == "assistant"
        assert [v["formula"] for v in yt.variants["titles"]] == ["enjeu", "question", "chiffre"]
        posts.regenerate(s, yt, keep_edits=False)
        assert yt.title == "Fortnite : 1 PV, et je tente quand même le duel" and yt.edited == []
        with pytest.raises(ValueError):
            posts.apply_edit(s, yt, account_id="autre")


def test_edition_revalide_les_regles(env):
    from voilaclip import db
    with db.session() as s:
        sh = make_short(s)
        x, tk, yt = posts.ensure(s, sh, ["x", "tiktok", "youtube"])
        notes = posts.apply_edit(s, x, caption="Le clip est là : https://twitch.tv/suko " + "bla " * 80)
        assert "twitch.tv" not in x.caption and any("Lien" in n for n in notes)
        assert copywriter.weighted_len(posts.payload(x)["text"]) <= 280 and posts.check(x) == []
        notes = posts.apply_edit(s, tk, hashtags=["#a1", "#b2", "#c3", "#d4", "#e5", "#f6", "#g7"])
        assert len(tk.hashtags) == 5 and any("5" in n for n in notes)
        notes = posts.apply_edit(s, yt, keywords="fortnite, #clutch, Fortnite, un, deux, trois, quatre, cinq, six, sept")
        assert len(yt.keywords) == 8 and "clutch" in yt.keywords and yt.keywords.count("fortnite") == 1
        # Variante B : le titre et le début de la légende suivent.
        hook_b = tk.variants["titles"][1]["text"]
        posts.apply_edit(s, tk, title_choice="B")
        assert tk.title == hook_b and tk.caption.startswith(hook_b) and tk.variants["choice"] == "B"
        # Couverture : autre miniature, instant dans le temps du short.
        posts.apply_edit(s, tk, cover=1)
        assert tk.cover["thumb"] == 1 and tk.cover["t"] == 6.0 and posts.payload(tk)["cover_time_s"] == 6.0
        sh.thumb_choice = 0
        posts.ensure(s, sh, ["tiktok"])
        assert tk.cover["thumb"] == 1                                # choix du streamer gardé


def test_validation_tiktok_et_collaboration(env):
    from voilaclip import db
    with db.session() as s:
        sh = make_short(s)
        made = posts.ensure(s, sh)
        tk = next(p for p in made if p.network == "tiktok")
        yt = next(p for p in made if p.network == "youtube")
        assert posts.validate(s, yt) == [] and yt.status == "valide"
        assert any("TikTok" in g for g in posts.validate(s, tk)) and tk.status == "pret"
        posts.apply_edit(s, tk, options={"tiktok": {"allow_comment": True, "allow_duet": False, "allow_stitch": False,
                                                    "content_preview_confirmed": True, "express_consent_given": True}})
        assert posts.validate(s, tk) == [] and tk.status == "valide"
        posts.set_sponsored(s, sh, True, "Marque X")
        for p in made:
            load = posts.payload(p)
            assert load["text"].startswith("Collaboration commerciale avec Marque X"), p.network
            assert load["options"]["sponsored"] is True and load["options"]["partner"] == "Marque X"
            assert posts.check(p) == []
        assert yt.status == "pret"                                   # texte changé : validation à refaire
        posts.set_sponsored(s, sh, False)
        assert not posts.payload(yt)["text"].startswith("Collaboration")


def test_couverture_dans_le_temps_du_short(env):
    from voilaclip.models import Moment
    clip = Moment(start=98.0, end=128.0, peak=110.0)
    assert posts.short_time(clip, 110.5, 30.0) == 12.5
    assert posts.short_time(clip, 50.0, 30.0) == 0.0 and posts.short_time(clip, 500.0, 30.0) == 29.9
    live = Moment(start=1000.0, end=1030.0, peak=1010.0, clip_path="x.mp4", clip_offset=990.0)
    assert posts.short_time(live, 20.0, 30.0) == 10.0             # l'extrait du direct commence à 990 s
    compilation = Moment(start=0.0, end=900.0, peak=800.0, segments=[
        {"role": "mort", "start": 100.0, "end": 104.0, "peak": 102.6},
        {"role": "mort", "start": 300.0, "end": 304.0, "peak": 302.6},
        {"role": "reussite", "start": 791.0, "end": 805.0, "peak": 800.0}])
    # deux morts de 4 s à vitesse 1,3, un carton de 1,8 s, puis la réussite : 800 s → 9 s après son début
    assert posts.short_time(compilation, 800.0, 40.0) == pytest.approx(2 * 4 / 1.3 + 1.8 + 9.0, abs=0.02)


# ------------------------------------------------------------------ séries et créneaux

def test_serie_fuseau_et_heure_d_ete():
    rule = {"days": [0, 3], "time": "18:30", "networks": ["youtube"]}                 # lundi et jeudi
    slots = posts.serie_slots(rule, datetime(2026, 3, 24, 12, 0, tzinfo=UTC), count=4)
    # jeudi 26/03 (heure d'hiver, UTC+1), puis lundi 30/03 et jeudi 02/04 (heure d'été, UTC+2)
    assert [s.isoformat() for s in slots] == ["2026-03-26T17:30:00+00:00", "2026-03-30T16:30:00+00:00",
                                              "2026-04-02T16:30:00+00:00", "2026-04-06T16:30:00+00:00"]
    paris = posts.zone("Europe/Paris")
    assert all(s.astimezone(paris).strftime("%H:%M") == "18:30" for s in slots)       # même heure à la montre
    autumn = posts.serie_slots({"days": [6], "time": "18:30"}, datetime(2026, 10, 20, tzinfo=UTC), count=2)
    assert [s.isoformat() for s in autumn] == ["2026-10-25T17:30:00+00:00", "2026-11-01T17:30:00+00:00"]
    assert posts.serie_slots({"days": [], "time": "18:30"}) == []
    # un créneau le jour même, plus tard dans la journée, est pris ; le même instant ne l'est pas
    same = posts.serie_slots(rule, datetime(2026, 3, 26, 17, 30, tzinfo=UTC), count=1)
    assert same[0].isoformat() == "2026-03-30T16:30:00+00:00"
    new_york = posts.serie_slots(rule, datetime(2026, 7, 1, tzinfo=UTC), count=1, tz="America/New_York")
    assert new_york[0].isoformat() == "2026-07-02T22:30:00+00:00"


def test_fuseau_de_secours_identique_a_la_base():
    """Sans base des fuseaux (Windows), la règle européenne codée donne les mêmes instants."""
    real, spare = posts.zone("Europe/Paris"), posts.zone("Europe/Paris", system=False)
    assert isinstance(spare, posts._EuZone)
    day = date(2025, 1, 1)
    while day < date(2028, 1, 1):
        for hour in (0, 1, 2, 3, 4, 12, 18, 23):
            assert posts.local_slot(day, hour, 30, real) == posts.local_slot(day, hour, 30, spare), (day, hour)
        instant = datetime(day.year, day.month, day.day, 0, 45, tzinfo=UTC)
        for k in range(0, 24, 3):
            a, b = (instant + timedelta(hours=k)).astimezone(real), (instant + timedelta(hours=k)).astimezone(spare)
            assert (a.replace(tzinfo=None), a.utcoffset()) == (b.replace(tzinfo=None), b.utcoffset())
        day += timedelta(days=1)
    # nuit du passage à l'heure d'été : 2 h 30 n'existe pas, le créneau tombe à 3 h 30
    assert posts.local_slot(date(2026, 3, 29), 2, 30, spare).astimezone(spare).strftime("%H:%M") == "03:30"
    assert posts.zone("Mars/Olympus", system=False) is UTC


def test_prochain_creneau_libre_plafond_et_espacement():
    after = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)                 # lundi 10 h à Paris
    first = posts.next_free_slot("youtube", [], after)
    assert first.isoformat() == "2026-06-01T10:00:00+00:00"        # 12 h à Paris
    taken = [("youtube", first)]
    second = posts.next_free_slot("youtube", taken, after)
    assert second.isoformat() == "2026-06-01T16:00:00+00:00"       # 18 h : à plus de 3 h du premier
    taken.append(("youtube", second))
    third = posts.next_free_slot("youtube", taken, after)
    assert third.isoformat() == "2026-06-02T10:00:00+00:00"        # plafond de 2 par jour : le lendemain
    assert posts.next_free_slot("tiktok", taken, after).isoformat() == "2026-06-01T10:30:00+00:00"   # par réseau
    close = posts.next_free_slot("youtube", [("youtube", datetime(2026, 6, 1, 9, 0, tzinfo=UTC))], after,
                                 min_gap_minutes=240)
    assert close.isoformat() == "2026-06-01T16:00:00+00:00"        # 12 h trop près de 11 h : on passe à 18 h
    one = posts.next_free_slot("youtube", taken[:1], after, max_per_day=1)
    assert one.isoformat() == "2026-06-02T10:00:00+00:00"
    # le plafond se compte sur le JOUR LOCAL : 23 h 30 UTC un lundi d'été, c'est déjà mardi à Paris
    late = [("youtube", datetime(2026, 6, 1, 22, 30, tzinfo=UTC))]
    tuesday = posts.next_free_slot("youtube", late, datetime(2026, 6, 1, 23, 0, tzinfo=UTC), max_per_day=1)
    assert tuesday.isoformat() == "2026-06-03T10:00:00+00:00"


def test_calendrier_de_la_semaine():
    start = datetime(2026, 6, 1, 6, 0, tzinfo=UTC)                 # lundi 8 h à Paris
    shorts = [("faible", 0.3), ("fort", 2.0), ("moyen", 1.0)]
    plan = posts.week_plan(shorts, ["youtube", "tiktok"], start)
    assert len(plan) == 6 and plan == sorted(plan, key=lambda r: (r["at"], r["network"]))
    by = {(r["short_id"], r["network"]): r for r in plan}
    assert by[("fort", "youtube")]["quality"] >= by[("moyen", "youtube")]["quality"] >= by[("faible", "youtube")]["quality"]
    assert by[("fort", "youtube")]["local"] == "2026-06-05T18:00+02:00"      # vendredi 18 h : le meilleur créneau
    assert by[("fort", "tiktok")]["local"] == "2026-06-05T19:00+02:00"
    assert by[("moyen", "youtube")]["local"] == "2026-06-06T18:00+02:00"
    # plafonds : 1 par jour sur 2 jours = 2 shorts casés, le troisième attend
    tight = posts.week_plan(shorts, ["youtube"], start, days=2, max_per_day=1)
    assert [r["short_id"] for r in sorted(tight, key=lambda r: -r["quality"])] == ["fort", "moyen"]
    assert len({r["at"].date() for r in tight}) == 2
    # un créneau déjà pris n'est pas reproposé
    busy = [("youtube", by[("fort", "youtube")]["at"])]
    again = posts.week_plan([("fort", 2.0)], ["youtube"], start, taken=busy)
    assert again[0]["at"] != busy[0][1] and abs(again[0]["at"] - busy[0][1]) >= timedelta(minutes=180)


def test_series_et_creneaux_du_compte(env):
    from voilaclip import db
    from voilaclip.models import Account, Publication
    from voilaclip.models_posts import Serie
    with db.session() as s:
        sh = make_short(s, status="approved", score=1.4)
        account = s.get(Account, sh.account_id)
        account.settings = {**account.settings, "posts": {"tz": "Europe/Paris", "max_per_day": 1, "next_live": "jeudi 21 h"}}
        serie = Serie(account_id=account.id, name="Le clutch du jeudi", title_prefix="Le clutch du jeudi :",
                      hashtags=["#ClutchDuJeudi"], rule={"days": [3], "time": "18:00", "networks": ["youtube"]})
        s.add(serie)
        s.flush()
        assert [d.weekday() for d in posts.serie_next(s, serie, 3, datetime(2026, 6, 1, tzinfo=UTC))] == [3, 3, 3]
        yt, _ = posts.ensure(s, sh, ["youtube", "x"])
        assert yt.cta == "En live jeudi 21 h sur ma chaîne."
        before = yt.title
        posts.attach_serie(s, yt, serie)
        assert yt.serie_id == serie.id and yt.title == f"Le clutch du jeudi : {before}"
        assert yt.hashtags[:2] == ["#shorts", "#clutchdujeudi"] and len(yt.hashtags) <= 3 and posts.check(yt) == []
        assert all(v["text"].startswith("Le clutch du jeudi :") for v in yt.variants["titles"])
        posts.regenerate(s, yt)
        assert yt.title.startswith("Le clutch du jeudi :") and "#clutchdujeudi" in yt.hashtags
        posts.attach_serie(s, yt, None)
        assert yt.serie_id is None and yt.title == before and "#clutchdujeudi" not in yt.hashtags
        s.add(Publication(account_id=account.id, short_id=sh.id, provider="youtube", status="scheduled",
                          scheduled_at=datetime(2026, 6, 1, 10, 0, tzinfo=UTC)))
        s.flush()
        nxt = posts.next_slot(s, account, "youtube", datetime(2026, 6, 1, 8, 0, tzinfo=UTC))
        assert nxt.isoformat() == "2026-06-02T10:00:00+00:00"       # 1 par jour : lundi est pris
        plan = posts.plan_week(s, account, ["youtube"], datetime(2026, 6, 1, 6, 0, tzinfo=UTC))
        assert [r["short_id"] for r in plan] == [sh.id] and plan[0]["at"].date() != date(2026, 6, 1)


def test_tables_et_unicite(env):
    from sqlalchemy.exc import IntegrityError

    from voilaclip import db
    from voilaclip.models_posts import Post
    with db.session() as s:
        sh = make_short(s)
        posts.ensure(s, sh, ["youtube"])
        s.add(Post(account_id=sh.account_id, short_id=sh.id, network="youtube"))
        with pytest.raises(IntegrityError):
            s.flush()
        s.rollback()


def test_le_pseudo_s_ecrit_comme_le_streamer_l_ecrit():
    """16/11, en production : 21 titres de shorts sur 48 portaient « Sukoplay », « SukoPlay » ou « SucoPlay » — le
    réglage vaut « sukoplay » (identifiant Twitch), l'espace s'appelle « SuKoPlay », et le modèle recopie à sa façon."""
    from voilaclip import copywriter
    assert copywriter.display_name("sukoplay", "SuKoPlay") == "SuKoPlay"          # même nom, autre casse : celui de l'espace
    assert copywriter.display_name("Suko", "SuKoPlay") == "Suko"                  # un vrai réglage différent reste
    assert copywriter.display_name("", "SuKoPlay") == "SuKoPlay" and copywriter.display_name(None, None) == ""
    ecrit = copywriter.spell_name
    assert ecrit("Sukoplay réalise son erreur… beaucoup trop tard", "SuKoPlay") == "SuKoPlay réalise son erreur… beaucoup trop tard"
    assert ecrit("La rage de SUKOPLAY, puis SukoPlay savait", "SuKoPlay") == "La rage de SuKoPlay, puis SuKoPlay savait"
    assert ecrit("SucoPlay tente sa chance", "SuKoPlay") == "SuKoPlay tente sa chance"            # une lettre d'écart
    assert ecrit("Suko meurt… puis découvre Amumu", "SuKoPlay") == "Suko meurt… puis découvre Amumu"   # diminutif : intact
    assert ecrit("Le replay du soir, en display", "SuKoPlay") == "Le replay du soir, en display"       # mots voisins : intacts
    assert ecrit("#sukoplay sur twitch.tv/sukoplay et @sukoplay", "SuKoPlay") == "#sukoplay sur twitch.tv/sukoplay et @sukoplay"
    assert ecrit("la run de joueur du grenier", "Joueur du Grenier") == "la run de Joueur du Grenier"   # plusieurs mots : la casse
    assert ecrit("Zed tombe", "Zed") == "Zed tombe" and ecrit("zed tombe, Zef aussi", "Zed") == "Zed tombe, Zef aussi"
    assert ecrit("", "SuKoPlay") == "" and ecrit("Rien à changer", "") == "Rien à changer"
    # le nom du short et sa description, à l'analyse
    base = copywriter.fallback("generic", ["death"], "", "SuKoPlay", "graine")
    sortie = copywriter.merge(base, {"titles": {"youtube": ["Sukoplay insiste pour entrer dans l’île"]},
                                     "description": "Sucoplay tente tout. Et ça passe."}, "generic", streamer="SuKoPlay")
    assert sortie["titles"]["youtube"][0] == "SuKoPlay insiste pour entrer dans l’île"
    assert sortie["description"] == "SuKoPlay tente tout. Et ça passe."
    # les titres des posts aussi
    brief = copywriter.Brief(streamer="SuKoPlay", transcript="je tente tout")
    assert copywriter.tidy_title("La compilation des morts de Sukoplay", brief) == "La compilation des morts de SuKoPlay"
