"""Lot « jeu » : le vrai jeu d'une VOD Twitch et de chaque moment, d'après les chapitres de la VOD
(voilaclip/jeu.py) — chapitres gardés à l'import et à l'ingest, profil de lecture à 80 %, textes des posts,
affichage.

Aucun appel réseau : la lecture des métadonnées (`beta.video_channel`) et le téléchargement sont remplacés."""
import html
import subprocess
from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import login

from voilaclip import copywriter, jeu, jeux_connus

VOD = "https://www.twitch.tv/videos/2887425286"
LOL = [{"debut": 0.0, "fin": 1387.0, "nom": "League of Legends"}]
GOW = [{"debut": 0.0, "fin": 589.0, "nom": "God of War II"}]
TRACKMANIA = [{"debut": 0.0, "fin": 219.0, "nom": "Trackmania"}, {"debut": 219.0, "fin": 291.0, "nom": "League of Legends"},
              {"debut": 291.0, "fin": 505.0, "nom": "Trackmania"}]
LOL_ISAAC = [{"debut": 0.0, "fin": 8752.0, "nom": "League of Legends"},
             {"debut": 8752.0, "fin": 17231.0, "nom": "The Binding of Isaac: Repentance"}]


def meta(chapitres=None, **champs):
    """Fausse sortie de `beta.video_channel` pour une VOD de la chaîne déclarée."""
    base = {"extractor": "twitchvod", "uploader_id": "sukoplay", "channel_id": "", "uploader": "SuKoPlay",
            "title": "Le meilleur Support que tu n'a jamais vu…", "duration": 1387.0, "timestamp": 1_794_000_000,
            "id": "v2887425286"}
    if chapitres is not None:
        base["chapters"] = chapitres
    return {**base, **champs}


def _compte(nom="Joueur"):
    from voilaclip import beta, db, services
    with db.session() as s:
        acc = services.login_user(s, email=f"{nom.lower()}@example.com", name=nom).account_id
        beta.declare_channels(s, acc, ["sukoplay"], ["UCo6e1fUdYC2-8mBw381DUXg"])
    return acc


# ------------------------------------------------------------------ chapitres, catégories, jeux connus

def test_les_chapitres_lus_dans_les_metadonnees():
    brut = [{"start_time": 219, "end_time": 291, "title": "League of Legends"},
            {"start_time": 0, "end_time": 219.0, "title": "  Trackmania "},
            {"start_time": 291, "title": "Trackmania"},                    # sans fin : la durée de la vidéo
            {"start_time": "x", "end_time": 3, "title": "illisible"}, "pas un chapitre",
            {"start_time": 100, "end_time": 100, "title": "vide"}]
    assert jeu.chapitres_lus(brut, 505.0) == TRACKMANIA
    assert jeu.chapitres_lus(None) == [] and jeu.chapitres_lus("x") == [] and jeu.chapitres_lus([]) == []
    sans_titre = jeu.chapitres_lus([{"start_time": 0, "end_time": 60, "title": "<Untitled Chapter 1>"}])
    assert sans_titre == [{"debut": 0.0, "fin": 60.0, "nom": ""}]            # son temps compte, il ne nomme rien
    assert jeu.chapitre_a(TRACKMANIA, 250)["nom"] == "League of Legends"
    assert jeu.chapitre_a(TRACKMANIA, 291)["nom"] == "Trackmania" and jeu.chapitre_a(TRACKMANIA, 505)["nom"] == "Trackmania"
    assert jeu.chapitre_a(TRACKMANIA, 900) is None and jeu.chapitre_a(None, 3) is None and jeu.chapitre_a([{"x": 1}], 3) is None


def test_une_categorie_qui_n_est_pas_un_jeu_n_en_devient_jamais_un():
    for categorie in ("Just Chatting", "Discussion", "IRL", "Music", "Special Events", "Talk Shows & Podcasts", "Art",
                      "ASMR", "Sports", "Travel & Outdoors", "Food & Drink", "Science & Technology",
                      "Software and Game Development", "Makers & Crafting", "Beauty & Body Art", "Fitness & Health",
                      "Politics", "I'm Only Sleeping", "Pools, Hot Tubs, and Beaches", "Pools Hot Tubs and Beaches",
                      "Animals, Aquariums, and Zoos", "Animals Aquariums and Zoos", "Co-working & Studying", "DJs",
                      "Crypto", "Slots", "Virtual Casino", "just chatting", "JUST  CHATTING", "", "   "):
        assert not jeu.est_un_jeu(categorie), categorie
        assert jeu.de_la_categorie(categorie) is None, categorie
    for categorie in ("League of Legends", "EA Sports FC 26", "Art of Rally", "Music Racer", "Chess", "Trackmania"):
        assert jeu.est_un_jeu(categorie), categorie
    # La liste est à un seul endroit : ni la liste des jeux connus ni les profils ne nomment une de ces catégories.
    for connu in jeux_connus.KNOWN:
        assert jeu.est_un_jeu(connu.name), connu.name


def test_la_categorie_twitch_et_le_jeu_connu():
    def nom(categorie):
        return getattr(jeux_connus.in_category(categorie), "name", None)
    assert nom("League of Legends") == "League of Legends" and nom("LEAGUE OF LEGENDS") == "League of Legends"
    assert nom("The Binding of Isaac: Repentance") == "The Binding of Isaac"       # le nom, puis un sous-titre
    assert nom("Trackmania") == "Trackmania" and nom("Dark Souls III") == "Dark Souls"
    assert nom("Grand Theft Auto V") == "GTA V" and nom("Counter-Strike") == "Counter-Strike 2"
    assert nom("Call of Duty: Warzone") == "Warzone" and nom("Call of Duty: Black Ops 6") == "Call of Duty"
    assert nom("Grand Theft Auto VI") == "GTA VI" and nom("Red Dead Redemption II") == "Red Dead Redemption 2"
    # Rien n'est deviné : une écriture familière ou un autre épisode n'est pas le jeu de la liste.
    for categorie in ("God of War II", "Diablo III", "Diablo", "Grand Theft Auto VII", "Overwatch", "Red Dead Redemption",
                      "Isaac", "LoL", "Valo", "Just Chatting", "Rusty Lake", ""):
        assert nom(categorie) is None, categorie
    assert jeux_connus.list_short(jeux_connus.in_category("League of Legends")) == "LoL"
    assert jeux_connus.list_short(jeux_connus.in_category("The Binding of Isaac: Repentance")) == "Isaac"
    assert jeux_connus.list_short(jeux_connus.in_category("Trackmania")) == ""
    assert jeux_connus.list_short(jeux_connus.in_category("Hades")) == ""           # « Hades » est déjà son nom

    isaac = jeu.de_la_categorie("The Binding of Isaac: Repentance")
    assert (isaac.nom, isaac.profil, isaac.court()) == ("The Binding of Isaac", "generic", "Isaac")
    assert list(isaac.hashtags)[:2] == ["#thebindingofisaac", "#isaac"]
    lol = jeu.de_la_categorie("League of Legends")
    assert (lol.nom, lol.profil, lol.court()) == ("League of Legends", "lol", "LoL")
    assert lol.court("[LOL] ranked avec les viewers") == "LoL"
    # Jeu absent de la liste : le nom écrit par Twitch, un hashtag tiré du nom s'il reste raisonnable.
    gow = jeu.de_la_categorie("God of War II")
    assert (gow.nom, gow.profil, gow.court(), gow.hashtags) == ("God of War II", "generic", "God of War II", ("#godofwarii",))
    long = jeu.de_la_categorie("The Elder Scrolls V: Skyrim Special Edition")
    assert (long.nom, long.court(), long.hashtags) == ("The Elder Scrolls V: Skyrim Special Edition", "", ())
    assert jeu.de_la_categorie("2048").hashtags == () and jeu.de_la_categorie("原神").hashtags == ()
    # L'écriture courte du streamer dans le titre du live passe avant celle de la liste, et avant le nom.
    silksong = jeu.de_la_categorie("Hollow Knight: Silksong")
    assert silksong.nom == "Hollow Knight" and silksong.court() == "Hollow Knight"
    assert silksong.court("Silksong, enfin") == "Silksong"
    assert jeu.de_la_categorie("Grand Theft Auto V").profil == "gta"


# ------------------------------------------------------------------ profil de lecture

def test_le_profil_de_lecture_a_80_pour_cent_de_la_duree():
    assert jeu.profil(LOL) == "lol"
    assert jeu.profil(GOW) == "generic"                     # un seul jeu, mais sans profil de lecture
    assert jeu.profil(TRACKMANIA) == "generic"              # League of Legends : 72 s sur 505
    assert jeu.profil(LOL_ISAAC) == "generic"               # League of Legends : 51 %
    assert jeu.profil([]) == "generic" and jeu.profil(None) == "generic"
    juste = [{"debut": 0, "fin": 200, "nom": "Just Chatting"}, {"debut": 200, "fin": 1000, "nom": "League of Legends"}]
    assert jeu.profil(juste) == "lol"                       # 80 % tout rond
    assert jeu.profil([{**juste[0], "fin": 201}, {**juste[1], "debut": 201}]) == "generic"       # 79,9 %
    deux = [{"debut": 0, "fin": 450, "nom": "Fortnite"}, {"debut": 450, "fin": 1000, "nom": "VALORANT"}]
    assert jeu.profil(deux) == "generic"                    # deux jeux à profil, aucun à 80 %
    assert jeu.profil([{"debut": 0, "fin": 900, "nom": "Grand Theft Auto V"}, {"debut": 900, "fin": 1000, "nom": ""}]) == "gta"

    src = SimpleNamespace(id="s1", game="generic", chapters=None)
    assert jeu.noter(src, LOL) == "lol" and src.chapters == LOL and src.chapters is not LOL
    # La première fois seulement : « Autre jeu » remis à la main ensuite n'est pas réécrasé.
    src.game = "generic"
    assert jeu.noter(src, LOL) == "generic"
    # Un autre jeu choisi par le streamer n'est jamais écrasé.
    choisi = SimpleNamespace(id="s2", game="fortnite", chapters=None)
    assert jeu.noter(choisi, LOL) == "fortnite" and choisi.chapters == LOL
    vide = SimpleNamespace(id="s3", game="generic", chapters=None)
    assert jeu.noter(vide, []) == "generic" and vide.chapters == []       # lu, rien : marqué fait


# ------------------------------------------------------------------ import : les métadonnées sont déjà lues

def test_l_import_d_une_chaine_declaree_garde_les_chapitres(env, monkeypatch):
    from voilaclip import beta, db, services
    acc = _compte()
    lectures = []

    def importer(sortie, url=VOD, game=""):
        monkeypatch.setattr(beta, "video_channel", lambda u: (lectures.append(u), sortie)[1])
        with db.session() as s:
            src = services.import_url(s, acc, url, game)
            return src.game, src.chapters

    assert importer(meta(LOL)) == ("lol", LOL)                                  # une catégorie, un jeu à profil
    assert importer(meta(TRACKMANIA)) == ("generic", TRACKMANIA)                # plusieurs : reste générique
    assert importer(meta(GOW)) == ("generic", GOW)
    assert importer(meta([])) == ("generic", [])                                # aucune : lu, rien à garder
    assert importer(meta([{"debut": 0.0, "fin": 900.0, "nom": "Just Chatting"}]))[0] == "generic"
    assert importer(meta(LOL), game="fortnite") == ("fortnite", LOL)            # choix du streamer : jamais écrasé
    assert importer(meta())[1] is None                                          # sortie sans chapitres : à lire à l'ingest
    # Une vidéo YouTube n'a pas ces chapitres : rien n'est gardé, rien ne change.
    youtube = meta(LOL, extractor="youtube", uploader_id="x", channel_id="UCo6e1fUdYC2-8mBw381DUXg", id="aaaaaaaaaaa")
    assert importer(youtube, url="https://www.youtube.com/watch?v=aaaaaaaaaaa") == ("generic", None)
    assert len(lectures) == 8                                                   # une lecture par import, pas deux


def test_video_channel_rend_les_chapitres_d_une_vod_twitch(monkeypatch):
    import json

    from voilaclip import beta
    vus = {}

    def fausse_commande(cmd, capture_output=True, timeout=None):
        vus["timeout"] = timeout
        sortie = {"extractor_key": vus["extracteur"], "uploader_id": "sukoplay", "title": "Live", "duration": 505,
                  "id": "v1", "chapters": [{"start_time": 0, "end_time": 219, "title": "Trackmania"},
                                           {"start_time": 219, "end_time": 291, "title": "League of Legends"},
                                           {"start_time": 291, "end_time": 505, "title": "Trackmania"}]}
        return SimpleNamespace(returncode=0, stdout=json.dumps(sortie).encode())
    monkeypatch.setattr(beta.subprocess, "run", fausse_commande)
    vus["extracteur"] = "TwitchVod"
    assert beta.video_channel(VOD, timeout=45)["chapters"] == TRACKMANIA and vus["timeout"] == 45
    assert beta.video_channel(VOD)["duration"] == 505.0 and vus["timeout"] == 120
    vus["extracteur"] = "Youtube"                                  # les chapitres d'une vidéo YouTube ne sont pas des jeux
    assert beta.video_channel("https://www.youtube.com/watch?v=aaaaaaaaaaa")["chapters"] == []


# ------------------------------------------------------------------ ingest : une lecture, après les attentes

def _vod_en_attente(compte_nom="File", n_en_cours=0, **champs):
    from voilaclip import db, services
    from voilaclip.models import Account, Source, now
    with db.session() as s:
        compte = s.get(Account, services.login_user(s, email=f"{abs(hash(compte_nom))}@example.com", name=compte_nom).account_id)
        for i in range(n_en_cours):
            s.add(Source(account_id=compte.id, kind="youtube", title=f"En cours {i}", status="analyzing", duration=600,
                         file_path=f"comptes/x/{i}/source.mp4", created_at=now() - timedelta(minutes=5)))
        valeurs = {"kind": "twitch_vod", "title": "Quelques game de LOL", "status": "queued", "duration": 1387.0,
                   "original_url": VOD, "external_id": "v2887425286", **champs}
        src = Source(account_id=compte.id, **valeurs)
        s.add(src)
        s.flush()
        return compte.id, src.id


def _source(source_id):
    from voilaclip import db
    from voilaclip.models import Source
    with db.session() as s:
        return s.get(Source, source_id)


def _faux_telechargement(monkeypatch, faits):
    from voilaclip import pipeline
    from voilaclip.integrations import download

    def fetch(url, out, progress=None, **k):
        faits.append(url)
        out.write_bytes(b"video")
        return out
    monkeypatch.setattr(download, "fetch", fetch)
    monkeypatch.setattr(pipeline.ffmpeg, "probe", lambda path: SimpleNamespace(
        has_video=True, has_audio=True, duration=1387.0, width=1920, height=1080, fps=30.0))


def test_l_ingest_lit_les_chapitres_une_fois_apres_les_attentes(env, monkeypatch):
    from voilaclip import beta, db, jobs, pipeline
    from voilaclip.integrations import download
    from voilaclip.models import Job, Source
    lectures = []
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=120: (lectures.append((url, timeout)), meta(LOL))[1])
    monkeypatch.setattr(download, "fetch", lambda *a, **k: pytest.fail("rien ne doit être téléchargé"))
    acc, sid = _vod_en_attente(n_en_cours=2)
    # Deux vidéos de l'espace sont en cours : la tâche repart toutes les 5 minutes, SANS relire les métadonnées.
    for _ in range(3):
        with pytest.raises(jobs.Later) as attente:
            pipeline.ingest({"source_id": sid})
        assert attente.value.delay == timedelta(minutes=5)
    assert lectures == [] and _source(sid).chapters is None and _source(sid).game == "generic"
    # Son tour arrive : UNE lecture (délai borné), les chapitres sont gardés, le profil est posé avant l'analyse.
    with db.session() as s:
        for autre in s.query(Source).filter(Source.account_id == acc, Source.id != sid):
            autre.status = "ready"
    telecharges = []
    _faux_telechargement(monkeypatch, telecharges)
    pipeline.ingest({"source_id": sid})
    assert lectures == [(VOD, jeu.DELAI_LECTURE)] and jeu.DELAI_LECTURE <= 60 and telecharges == [VOD]
    src = _source(sid)
    assert src.chapters == LOL and src.game == "lol" and src.status == "queued" and src.file_path
    with db.session() as s:
        assert s.query(Job).filter_by(kind="analyze").count() == 1
    # L'ingest rejoué (tâche reprise) ne relit pas : la lecture est faite.
    pipeline.ingest({"source_id": sid})
    assert len(lectures) == 1


def test_une_lecture_sans_chapitre_est_marquee_faite(env, monkeypatch):
    from voilaclip import beta, pipeline
    lectures = []
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=120: (lectures.append(url), meta([]))[1])
    _faux_telechargement(monkeypatch, [])
    _, sid = _vod_en_attente()
    pipeline.ingest({"source_id": sid})
    assert _source(sid).chapters == [] and _source(sid).game == "generic"
    pipeline.ingest({"source_id": sid})
    assert len(lectures) == 1                                                  # rien à relire, même vide


@pytest.mark.parametrize("panne", [
    subprocess.TimeoutExpired("yt_dlp", 45), RuntimeError("réseau coupé"), ValueError("sortie illisible"), "refus",
    "sortie sans chapitres", "sortie qui n'est pas un dictionnaire"])
def test_une_lecture_en_panne_ne_fait_jamais_echouer_l_ingest(env, monkeypatch, caplog, panne):
    from voilaclip import beta, db, pipeline, services
    from voilaclip.models import Job

    def en_panne(url, timeout=120):
        if panne == "refus":
            raise services.Refused("Vidéo illisible (privée, supprimée ou réservée aux abonnés).")
        if panne == "sortie sans chapitres":
            return meta()
        if panne == "sortie qui n'est pas un dictionnaire":
            return None
        raise panne
    monkeypatch.setattr(beta, "video_channel", en_panne)
    telecharges = []
    _faux_telechargement(monkeypatch, telecharges)
    _, sid = _vod_en_attente()
    with caplog.at_level("WARNING", logger="voilaclip.jeu"):
        pipeline.ingest({"source_id": sid})                                    # ne lève rien
    src = _source(sid)
    assert telecharges == [VOD] and src.status == "queued" and src.error == "" and src.game == "generic"
    with db.session() as s:
        assert s.query(Job).filter_by(kind="analyze").count() == 1             # l'analyse part quand même
    if panne == "sortie sans chapitres":
        assert src.chapters == []                                              # lu : la VOD n'en porte pas
    else:
        assert src.chapters is None and "l'ingest continue" in caplog.text     # journal seulement


def test_l_ingest_ne_lit_les_chapitres_que_d_une_vod_twitch_qui_ne_les_a_pas(env, monkeypatch):
    from voilaclip import beta, pipeline
    monkeypatch.setattr(beta, "video_channel", lambda *a, **k: pytest.fail("aucune lecture attendue"))
    _faux_telechargement(monkeypatch, [])
    _, deja = _vod_en_attente("Déjà lus", chapters=GOW)                        # gardés à l'import
    pipeline.ingest({"source_id": deja})
    assert _source(deja).chapters == GOW
    _, youtube = _vod_en_attente("YouTube", kind="youtube", original_url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
                                 external_id="aaaaaaaaaaa")
    pipeline.ingest({"source_id": youtube})
    assert _source(youtube).chapters is None


def test_la_colonne_s_ajoute_a_une_base_existante(env, monkeypatch):
    from sqlalchemy import inspect, text

    from voilaclip import beta, db, pipeline
    _, sid = _vod_en_attente("Ancienne base")                                  # une vidéo d'avant ce lot, en attente
    with db.engine().begin() as conn:
        conn.execute(text("ALTER TABLE sources DROP COLUMN chapters"))         # la base de production d'aujourd'hui
    assert "chapters" not in {c["name"] for c in inspect(db.engine()).get_columns("sources")}
    db.init_db()                                                               # démarrage du site ou du worker
    assert "chapters" in {c["name"] for c in inspect(db.engine()).get_columns("sources")}
    assert db.ensure_columns() == []                                           # rejouable
    src = _source(sid)
    assert src.chapters is None and jeu.libelle(src) == "Autre jeu (mode générique)"
    # Elle en profite sans réimport : ses chapitres sont lus quand son tour arrive.
    monkeypatch.setattr(beta, "video_channel", lambda url, timeout=120: meta(LOL))
    _faux_telechargement(monkeypatch, [])
    pipeline.ingest({"source_id": sid})
    assert _source(sid).chapters == LOL and _source(sid).game == "lol"


# ------------------------------------------------------------------ textes des posts

def test_le_jeu_d_un_short_est_le_chapitre_de_son_moment(env):
    from test_posts import make_short

    from voilaclip import db, posts
    from voilaclip.models import Moment, Source
    chapitres = [{"debut": 0.0, "fin": 105.0, "nom": "League of Legends"},
                 {"debut": 105.0, "fin": 300.0, "nom": "The Binding of Isaac: Repentance"},
                 {"debut": 300.0, "fin": 400.0, "nom": "God of War II"},
                 {"debut": 400.0, "fin": 500.0, "nom": "Just Chatting"},
                 {"debut": 500.0, "fin": 560.0, "nom": "The Elder Scrolls V: Skyrim Special Edition"}]
    with db.session() as s:
        sh = make_short(s)
        src, m = s.get(Source, sh.source_id), s.get(Moment, sh.moment_id)
        src.kind, src.game, src.title = "twitch_vod", "generic", "Le meilleur Support que tu n'a jamais vu…"
        src.chapters = chapitres

        def brief(pic, debut=None):
            m.peak, m.start, m.end = pic, pic - 12 if debut is None else debut, pic + 18
            return posts.brief_for(s, sh)

        # Le pic (110 s) est dans Isaac, le début (98 s) dans League of Legends : c'est l'instant du pic qui compte.
        b = brief(110.0)
        assert (b.game_key, b.game, b.game_short, b.title_game) == ("generic", "The Binding of Isaac", "Isaac", "Isaac")
        assert copywriter.tag_pool(b, "youtube")["jeu"][:2] == ["#thebindingofisaac", "#isaac"]
        made = {p.network: p for p in posts.ensure(s, sh, gateway=False)}
        assert made["youtube"].title.startswith("Isaac : ") and "Binding" not in made["youtube"].title
        assert made["youtube"].keywords[0] == "The Binding of Isaac" and made["youtube"].options["keyword"] == "Isaac"
        assert "#thebindingofisaac" in made["youtube"].hashtags and "#thebindingofisaac" in made["tiktok"].hashtags
        assert "The Binding of Isaac" in made["youtube"].description
        # League of Legends : le profil du jeu (ses hashtags), le nom court de la liste en tête du titre YouTube.
        b = brief(60.0)
        assert (b.game_key, b.game, b.game_short) == ("lol", "League of Legends", "LoL")
        assert copywriter.tag_pool(b, "tiktok")["jeu"][:2] == ["#leagueoflegends", "#lol"]
        titre = posts.regenerate(s, made["youtube"], gateway=False).title
        assert titre.startswith("LoL : ") and "#leagueoflegends" in made["youtube"].hashtags
        assert not any("isaac" in t for t in made["youtube"].hashtags)
        # Jeu absent de la liste : le nom écrit par Twitch, un hashtag tiré du nom, le nom lui-même (16 au plus).
        b = brief(350.0)
        assert (b.game_key, b.game, b.game_short, b.game_tags) == ("generic", "God of War II", "God of War II", ["#godofwarii"])
        assert copywriter.tag_pool(b, "youtube")["jeu"] == ["#godofwarii"]
        # Nom trop long : écrit tel quel, sans nom court, et aucun hashtag n'en est tiré.
        b = brief(530.0)
        assert b.game == "The Elder Scrolls V: Skyrim Special Edition" and b.game_short == "" and b.game_tags == []
        assert copywriter.tag_pool(b, "youtube")["jeu"] == []
        tags = posts.regenerate(s, made["tiktok"], gateway=False).hashtags
        assert not any("skyrim" in t or "elder" in t for t in tags)
        # Une catégorie qui n'est pas un jeu : ni nom, ni hashtag — même si le streamer a réglé un jeu, même si
        # le titre du live en nomme un (c'est la vérité de CE moment).
        for jeu_regle, titre_du_live in (("generic", src.title), ("lol", src.title), ("generic", "Ranked | ISAAC")):
            src.game, src.title = jeu_regle, titre_du_live
            b = brief(450.0)
            assert (b.game_key, b.game, b.game_short, b.game_tags, b.title_game) == ("generic", "", "", [], ""), jeu_regle
            assert copywriter.tag_pool(b, "youtube")["jeu"] == []
            for post in (posts.regenerate(s, made[n], gateway=False) for n in ("youtube", "tiktok", "instagram")):
                texte = " ".join([post.title, post.caption, post.description, *post.hashtags, *post.keywords]).lower()
                assert "chatting" not in texte and "league" not in texte and "#lol" not in texte, post.network
                assert not any("isaac" in tag for tag in post.hashtags) and post.options["keyword"] == ""
        # Le chapitre du moment l'emporte sur le profil de la source et sur le titre du live.
        src.game, src.title = "fortnite", "Soirée ISAAC | ISAAC"
        assert brief(60.0).game == "League of Legends" and brief(350.0).game == "God of War II"
        # L'écriture courte du streamer dans le titre du live reste la première (written_short, inchangé).
        src.game, src.title = "generic", "[LOL] ranked avec les viewers"
        assert brief(60.0).game_short == "LoL"
        # Pic hors de tout chapitre : le chapitre du début du moment.
        b = brief(700.0, debut=550.0)
        assert b.game.startswith("The Elder Scrolls")
        # Moment hors de tout chapitre, ou coupé pendant le direct (temps de l'extrait) : comme avant.
        src.title = "Le jeu me laisse ma chance | ISAAC"
        assert brief(700.0).game == "The Binding of Isaac" and brief(700.0).game_short == "Isaac"
        m.clip_path = "comptes/x/extrait.mp4"
        assert brief(60.0).game == "The Binding of Isaac"
        m.clip_path = None


def test_sans_chapitre_les_textes_se_font_comme_avant(env):
    from test_posts import make_short

    from voilaclip import db, posts
    from voilaclip.models import Source
    with db.session() as s:
        sh = make_short(s)
        src = s.get(Source, sh.source_id)
        for chapitres in (None, [], [{"debut": 0.0, "fin": 600.0, "nom": ""}],
                          [{"debut": 0.0, "fin": 600.0, "nom": "Just Chatting"}]):     # aucune catégorie de jeu : rien à en tirer
            src.chapters = chapitres
            src.game, src.title = "generic", "Le jeu me laisse ma chance | ISAAC"
            b = posts.brief_for(s, sh)
            assert (b.game, b.game_short, b.game_tags[:2]) == ("The Binding of Isaac", "Isaac", ["#thebindingofisaac", "#isaac"])
            assert b.game_tag_from_name is True
            src.title = "Soirée découverte d'un jeu indé"
            b = posts.brief_for(s, sh)
            assert b.game == "" and b.game_tags == [] and b.game_short == ""
            src.game = "fortnite"                                              # jeu réglé à la main : son nom, comme avant
            b = posts.brief_for(s, sh)
            assert (b.game_key, b.game, b.game_short, b.title_game) == ("fortnite", "Fortnite", "", "Fortnite")


# ------------------------------------------------------------------ affichage

def test_l_affichage_ecrit_les_jeux_des_chapitres(client):
    from voilaclip import db
    from voilaclip.models import Source, User
    login(client, "Afficheur")
    trois = LOL_ISAAC + [{"debut": 17231.0, "fin": 17500.0, "nom": "Just Chatting"},
                         {"debut": 17500.0, "fin": 18000.0, "nom": "Trackmania"},
                         {"debut": 18000.0, "fin": 30000.0, "nom": "The Binding of Isaac: Repentance"}]
    cas = {"une": (GOW, "generic", "God of War II"),
           "deux": (LOL_ISAAC, "generic", "League of Legends, The Binding of Isaac"),     # le plus long d'abord
           "discussion": ([{"debut": 0.0, "fin": 900.0, "nom": "Just Chatting"}], "generic", "Autre jeu (mode générique)"),
           "jamais lu": (None, "generic", "Autre jeu (mode générique)"),
           "profil": (LOL, "lol", "League of Legends"),
           "choisi": (GOW, "fortnite", "Fortnite"),
           "trois": (trois, "generic", "The Binding of Isaac, League of Legends +1")}
    assert jeu.libelle(SimpleNamespace(game="generic", chapters=list(reversed(LOL_ISAAC)))) == cas["deux"][2]
    assert jeu.libelle(SimpleNamespace(game="inconnu", chapters=None)) == "inconnu"
    ids = {}
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Afficheur").one().account_id
        for nom, (chapitres, game, _) in cas.items():
            src = Source(account_id=acc, kind="twitch_vod", title=f"Live {nom}", status="ready", duration=600, game=game)
            if chapitres is not None:
                src.chapters = chapitres
            s.add(src)
            s.flush()
            ids[nom] = src.id
    videos = html.unescape(client.get("/app/videos").text)
    accueil = html.unescape(client.get("/app").text)
    for nom, (_, _, attendu) in cas.items():
        page = html.unescape(client.get(f"/app/sources/{ids[nom]}").text)
        assert f"<span><b>{attendu}</b></span>" in page, nom
        assert f"· {attendu} · " in videos, nom
    assert f"{cas['trois'][2]} · " in accueil and "Chatting" not in videos and "Chatting" not in accueil
    assert videos.count("Autre jeu (mode générique) · ") == 2
    en = html.unescape(client.get("/app/videos", headers={"Accept-Language": "en"}).text)
    assert f"· {cas['trois'][2]} · " in en


# ------------------------------------------------------------------ relecture du lot : ce qui pouvait casser

def test_des_bornes_illisibles_ne_donnent_jamais_un_chapitre_impossible_a_garder():
    import json
    import math
    brut = [{"start_time": 0, "end_time": float("inf"), "title": "League of Legends"},     # fin infinie : comme sans fin
            {"start_time": float("nan"), "end_time": 50, "title": "début illisible"},
            {"start_time": float("inf"), "end_time": 60, "title": "début infini"},
            {"start_time": 10 ** 400, "end_time": 70, "title": "début démesuré"},
            {"start_time": 300, "end_time": 10 ** 400, "title": "Trackmania"},                # fin démesurée : comme sans fin
            {"start_time": [1], "end_time": {"a": 1}, "title": ["x"]}, None, 3]
    gardes = jeu.chapitres_lus(brut, 600.0)
    assert gardes == [{"debut": 0.0, "fin": 300.0, "nom": "League of Legends"}, {"debut": 300.0, "fin": 600.0, "nom": "Trackmania"}]
    for duree in (float("inf"), float("nan"), 10 ** 400, None, "x", -5):
        for chapitre in jeu.chapitres_lus(brut, duree):
            assert math.isfinite(chapitre["debut"]) and math.isfinite(chapitre["fin"]), duree
        json.dumps(jeu.chapitres_lus(brut, duree), allow_nan=False)            # ce qu'une base PostgreSQL accepte
    assert jeu.profil(jeu.chapitres_lus(brut[:1], float("inf"))) == "generic"   # durée inconnue : rien n'est gardé


def test_aucun_hashtag_ne_se_tire_d_un_nom_dont_des_lettres_se_perdent():
    # Le hashtag ne garde que a-z et 0-9 : un nom en partie écrit dans un autre alphabet donnerait un morceau faux.
    for nom in ("原神 Impact", "ポケモン Unite", "Brøndby Simulator", "Straße Racing"):
        trouve = jeu.de_la_categorie(nom)
        assert trouve.nom == nom and trouve.hashtags == (), nom
    assert jeu.de_la_categorie("Ōkami").hashtags == ("#okami",)                # un accent n'est pas une lettre perdue
    assert jeu.de_la_categorie("Pokémon Écarlate").nom == "Pokémon"            # jeu connu : ses hashtags à lui
    assert jeu.de_la_categorie("NieR:Automata").hashtags == ("#nierautomata",)
    champs = jeu.pour_le_texte([{"debut": 0, "fin": 100, "nom": "原神 Impact"}], SimpleNamespace(peak=50, start=40, clip_path=None))
    assert champs["game_name"] == "原神 Impact" and champs["game_tags"] == [] and champs["game_tag_from_name"] is False
    assert copywriter.tag_pool(copywriter.Brief(**champs), "youtube")["jeu"] == []


def test_un_nom_proche_ne_donne_pas_le_profil_d_un_autre_jeu():
    for categorie in ("League of Legends: Wild Rift", "Teamfight Tactics", "Fortnite Festival", "VALORANT Mobile",
                      "Clash Royale 2", "Grand Theft Auto: San Andreas", "Grand Theft Auto IV", "Leagues of Legend"):
        assert jeu.profil([{"debut": 0, "fin": 1000, "nom": categorie}]) == "generic", categorie
        assert jeu.de_la_categorie(categorie).profil == "generic", categorie
    # Chapitres mal formés ou de durée nulle : aucun profil, aucune erreur.
    for chapitres in ([{"debut": 5, "fin": 5, "nom": "League of Legends"}], [{"debut": 9, "fin": 2, "nom": "League of Legends"}],
                      [{"debut": "x", "fin": 2, "nom": "League of Legends"}], [{"nom": "League of Legends"}], ["x", None, 3], {"a": 1}, "x"):
        assert jeu.profil(chapitres) == "generic" and jeu.jeux(chapitres) == [], chapitres
        assert jeu.pour_le_texte(chapitres, SimpleNamespace(peak=5, start=1, clip_path=None)) is None, chapitres
        assert jeu.libelle(SimpleNamespace(game="generic", chapters=chapitres)) == "Autre jeu (mode générique)"


def test_le_titre_youtube_garde_ses_60_caracteres_quel_que_soit_le_nom_du_chapitre():
    moment = SimpleNamespace(peak=50, start=40, clip_path=None)
    for nom in ("League of Legends", "The Binding of Isaac: Repentance", "God of War II", "Escape from Tarkov",
                "The Elder Scrolls V: Skyrim Special Edition", "Warhammer 40,000: Space Marine II", "Chess", "原神",
                "Tom Clancy's Rainbow Six Siege", "Sid Meier's Civilization VI", "X" * 120):
        champs = jeu.pour_le_texte([{"debut": 0, "fin": 100, "nom": nom}], moment, "Le live du soir")
        assert len(champs["game_short"]) <= jeu.NOM_COURT_MAX, nom
        for lang in ("fr", "en"):
            b = copywriter.Brief(**champs, lang=lang, labels=["scream"])
            for texte in ("Ça passe ?", "Tu aurais crié aussi, à ma place ?", "a" * 45, "b" * 60):
                titre = copywriter.youtube_title(texte, b)
                assert len(titre) <= 60 and titre.endswith(texte), (nom, titre)


def test_une_course_pendant_la_lecture_n_ecrase_ni_choix_ni_video(env, monkeypatch):
    from voilaclip import beta, db
    from voilaclip.models import Source

    def pendant_la_lecture(sid, action):
        def lire(url, timeout=120):
            with db.session() as s:
                action(s, s.get(Source, sid))
            return meta(LOL)
        monkeypatch.setattr(beta, "video_channel", lire)
        return jeu.garder_chapitres(sid)

    # Le streamer choisit son jeu pendant que les métadonnées se lisent : son choix reste, les chapitres sont gardés.
    _, sid = _vod_en_attente("Course 1")
    assert pendant_la_lecture(sid, lambda s, src: setattr(src, "game", "valorant")) is True
    assert (_source(sid).game, _source(sid).chapters) == ("valorant", LOL)
    # Une autre relance a gardé les chapitres entre-temps, puis « Autre jeu » a été remis : le profil n'est pas reposé.
    _, sid = _vod_en_attente("Course 2")

    def deja_garde(s, src):
        src.chapters, src.game = LOL, "generic"
    assert pendant_la_lecture(sid, deja_garde) is True
    assert (_source(sid).game, _source(sid).chapters) == ("generic", LOL)
    # La vidéo est supprimée pendant la lecture : rien n'est écrit, rien n'est levé.
    _, sid = _vod_en_attente("Course 3")
    assert pendant_la_lecture(sid, lambda s, src: s.delete(src)) is False and _source(sid) is None


def test_un_nom_de_categorie_est_echappe_a_l_affichage(client):
    from voilaclip import db
    from voilaclip.models import Source, User
    login(client, "Échappeur")
    piege = 'Portal <b>2</b> & "Co" <script>alert(1)</script>'
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Échappeur").one().account_id
        src = Source(account_id=acc, kind="twitch_vod", title="Live piégé", status="ready", duration=600, game="generic",
                     chapters=[{"debut": 0.0, "fin": 600.0, "nom": piege}])
        s.add(src)
        s.flush()
        sid = src.id
    for chemin in ("/app/videos", "/app", f"/app/sources/{sid}"):
        for langue in ("fr", "en"):
            page = client.get(chemin, headers={"Accept-Language": langue}).text
            assert "<script>alert(1)</script>" not in page and "<b>2</b>" not in page, chemin
            assert "Portal &lt;b&gt;2&lt;/b&gt; &amp; " in page, chemin
