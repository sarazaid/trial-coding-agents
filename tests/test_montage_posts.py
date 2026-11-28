"""Le montage prépare tout, la publication n'envoie que ce qui est validé, le score se lit en clair.

- rendu : première image, trois miniatures, brouillons de posts, sans jamais bloquer le montage ;
- publication : exactement le post validé du réseau, et rien d'autre ;
- écrans : valider ne publie rien, le score s'affiche en pourcentage, séries et plan de la semaine.

Aucun appel réseau : la passerelle et l'agrégateur sont simulés."""
from __future__ import annotations

import shutil
import subprocess
from datetime import timedelta

import numpy as np
import pytest
from conftest import post_valide
from test_bornes import said, synth
from test_durci_reseaux import (  # noqa: F401
    _compte,
    _connexion,
    _publication,
    _publier,
    _short_valide,
    faux,
)
from test_posts import GOOD, gateway
from test_recalage import _seed

ACCORDS = {"allow_comment": False, "allow_duet": True, "allow_stitch": False,
           "content_preview_confirmed": True, "express_consent_given": True}


def _ecart(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())


# ---------------------------------------------------------------- temps du short (fonctions pures)

def test_instant_du_short_apres_la_premiere_image():
    from voilaclip.media import montage
    clip = [montage.Piece("clip", 100.0, 120.0, 110.0), montage.replay_piece(110.0, 600.0)]
    assert montage.short_time(clip, 110.0) == 10.0
    assert montage.short_time(clip, 110.0, montage.INTRO_SECONDS) == 10.6      # le pic suit le décalage
    assert montage.short_time(clip, 99.0, 0.6) is None                         # hors du short
    # Compilation : deux morts accélérées (×1,3), le carton de 1,8 s, puis la réussite.
    plan = montage.plan_compilation([
        {"role": "mort", "start": 10.0, "end": 16.5, "peak": 14.0},
        {"role": "mort", "start": 40.0, "end": 46.5, "peak": 44.0},
        {"role": "reussite", "start": 90.0, "end": 100.0, "peak": 96.0}])
    avant = 2 * 6.5 / 1.3 + montage.CARD_SECONDS
    assert montage.short_time(plan, 96.0) == round(avant + 6.0, 3)
    assert montage.short_time(plan, 96.0, 0.6) == round(0.6 + avant + 6.0, 3)
    assert montage.short_time(plan, 14.0, 0.6) == round(0.6 + 4.0 / 1.3, 3)    # dans une mort accélérée
    assert 0.5 <= montage.INTRO_SECONDS <= 0.7
    assert (montage.intro_seconds(0.1), montage.intro_seconds(3), montage.intro_seconds("x")) == (0.5, 0.7, 0.6)


def test_la_premiere_image_se_regle_par_espace_et_par_short():
    from voilaclip import pipeline
    assert pipeline.intro_wanted({}, {}) is True                                    # active par défaut
    assert pipeline.intro_wanted({"premiere_image": False}, {}) is False            # coupée pour l'espace
    assert pipeline.intro_wanted({"premiere_image": False}, {"intro": {"on": True}}) is True   # le short l'emporte
    assert pipeline.intro_wanted({}, {"intro": {"on": False, "text": "X"}}) is False
    assert pipeline.intro_wanted({"premiere_image": True}, {"intro": {"on": None}}) is True


def test_composition_de_la_premiere_image():
    """1080×1920 : le visage recadré gros et haut (35 à 45 % de la largeur, centre vers 25 à 30 % de la
    hauteur), les mots à la jonction caméra / jeu, rien d'important en haut ni dans le quart bas."""
    from test_miniatures import CAM, scene

    from voilaclip.media import thumbnail
    frame = scene()
    face = (CAM[0] * 1280 + 60, CAM[1] * 720 + 30, 150.0, 190.0)
    image, mise = thumbnail.compose_intro(frame, "DE NULLE PART", face=face, cam_box=CAM)
    safe = thumbnail.safe_rect("vertical")
    assert image.size == (1080, 1920) and mise["mode"] == "split" and safe == (76, 154, 1004, 1440)
    x0, y0, x1, y1 = mise["face"]
    assert 0.35 <= (x1 - x0) / 1080 <= 0.45 and 0.25 <= (y0 + y1) / 2 / 1920 <= 0.30      # gros, et haut
    assert safe[0] <= x0 and x1 <= safe[2] and safe[1] <= y0 and y1 <= mise["junction"]
    tx0, ty0, tx1, ty1 = mise["text"]
    assert safe[0] <= tx0 and tx1 <= safe[2] and ty1 <= safe[3]
    assert ty0 >= y0 + 0.72 * (y1 - y0) and ty0 < mise["junction"] < ty1          # sous la bouche, sur la jonction
    assert mise["lines"] == ["DE NULLE PART"] and mise["letter"] >= thumbnail.V_LETTER and mise["accent"] == "PART"
    # Sans webcam : aucun visage n'est cherché ni montré, l'image du jeu et les mots au même endroit.
    image, mise = thumbnail.compose_intro(frame, "REGARDE ÇA")
    assert image.size == (1080, 1920) and mise["face"] is None and mise["mode"] == "game"
    assert 0.36 * 1920 <= mise["text"][1] and mise["text"][3] <= 0.545 * 1920
    # Les mots du streamer : les siens ; au-delà de quatre, le groupe complet qu'on y trouve (jamais « … DE »).
    assert thumbnail.intro_words("  attends   la fin de ce truc  ") == "ATTENDS LA FIN"
    assert thumbnail.intro_words("") == ""


# ---------------------------------------------------------------- le montage prépare tout

@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_le_montage_prepare_premiere_image_miniatures_et_posts(env, monkeypatch, tmp_path):
    """Un vrai montage, deux fois : avec la première image (défaut), puis sans elle et sans lecture des
    expressions. Durée, décalage, sous-titres, miniatures, brouillons de posts."""
    from PIL import Image

    from voilaclip import db, pipeline, posts, storage
    from voilaclip.media import audio, ffmpeg, montage, subtitles, thumbnail
    from voilaclip.models import Account, Short, Source
    from voilaclip.models_posts import Post

    start, end, peak = 7.0, 13.0, 10.0
    words = said("Attends je regarde ce truc là bas maintenant", 7.2, 12.4)
    pcm = synth(24.0, [(7.2, 12.4)])
    ids = _seed(pcm, start=start, end=end, peak=peak, transcript=words, labels=["laugh"],
                short_status="queued")      # un short neuf attend son montage
    with db.session() as s:
        src = s.get(Source, ids["source"])
        src.duration, src.width, src.height = 24.0, 640, 360
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(pcm, 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(folder / "source.mp4")],
                   check=True)
    seen = {"ass": [], "pick": []}
    real_ass, real_pick = subtitles.build_ass, thumbnail.pick_shots

    def ass(words, clip_start, clip_end, **kw):
        seen["ass"].append(real_ass(words, clip_start, clip_end, **kw))
        return seen["ass"][-1]

    def pick(*args, **kw):
        seen["pick"].append(kw)
        return real_pick(*args, **kw)
    monkeypatch.setattr(subtitles, "build_ass", ass)
    monkeypatch.setattr(thumbnail, "pick_shots", pick)

    # ---- 1er montage : tout par défaut.
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert (sh.status, sh.error) == ("ready", "")
        intro = sh.variants["intro"]
        assert intro["seconds"] == montage.INTRO_SECONDS == 0.6 and intro["words"] == "ACCROCHE"
        assert abs(sh.duration - (end - start) - 0.6) < 0.2                      # la première image s'ajoute au clip
        image = storage.abs_path(intro["image"])
        assert Image.open(image).size == (1080, 1920)
        # Trois miniatures A/B/C, en paysage et en vertical, dont l'instant suit le décalage.
        assert [t["key"] for t in sh.thumbs] == ["A", "B", "C"]
        for thumb in sh.thumbs:
            assert Image.open(storage.abs_path(thumb["landscape"])).size == (1280, 720)
            assert Image.open(storage.abs_path(thumb["vertical"])).size == (1080, 1920)
            assert start <= thumb["t"] <= end and abs(thumb["t_short"] - (thumb["t"] - start + 0.6)) < 0.011
        # Un brouillon par réseau (aucun réseau relié : YouTube, TikTok, Instagram), jamais validé d'office.
        rows = {p.network: p for p in s.query(Post).filter(Post.short_id == sh.id)}
        assert sorted(rows) == ["instagram", "tiktok", "youtube"]
        for post in rows.values():
            assert post.source == "regles" and post.status in ("brouillon", "pret") and post.title
            # La couverture proposée : la première image, à l'instant 0 du short.
            assert post.cover == {"thumb": posts.INTRO_COVER, "t": 0.0, "vertical": intro["image"],
                                  "landscape": sh.thumbs[0]["landscape"], "text": "ACCROCHE"}
            assert posts.payload(post)["cover_time_s"] == 0.0
        posts.apply_edit(s, rows["youtube"], title="Mon titre à moi, celui que je garde")
        video = storage.abs_path(sh.video_path)
        thumb_t = sh.thumbs[0]["t"]
    avec = tmp_path / "avec.mp4"
    shutil.copyfile(video, avec)
    image = shutil.copyfile(image, tmp_path / "accroche.jpg")       # le remontage efface l'ancienne version
    assert seen["pick"][0]["expression"] is True and seen["pick"][0]["size"] == (640, 360)
    sous_titres = [line for line in seen["ass"][0].splitlines() if line.startswith("Dialogue: 1")]
    assert "ATTENDS" in sous_titres[0] and 0.15 <= float(sous_titres[0].split(",")[1].split(":")[-1]) <= 0.25

    # ---- 2e montage : première image coupée pour CE short, lecture des expressions coupée pour l'espace.
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        sh.variants = {**sh.variants, "intro": {**sh.variants["intro"], "on": False}}
        sh.status = "queued"          # comme toute demande de remontage (web/posts.py, services.py)
        acc = s.get(Account, ids["account"])
        acc.settings = {**(acc.settings or {}), "expressions": False}
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "ready" and sh.variants["intro"]["seconds"] == 0.0 and sh.variants["intro"]["image"] == ""
        assert sh.variants["intro"]["on"] is False                               # le choix du short est gardé
        assert abs(sh.duration - (end - start)) < 0.2
        assert all(abs(t["t_short"] - (t["t"] - start)) < 0.011 for t in sh.thumbs)
        rows = {p.network: p for p in s.query(Post).filter(Post.short_id == sh.id)}
        assert rows["youtube"].title == "Mon titre à moi, celui que je garde"   # le texte corrigé reste
        # Sans première image, la couverture proposée redevient la miniature choisie, à son instant du short.
        assert rows["tiktok"].cover["thumb"] == 0 and rows["tiktok"].cover["t"] == sh.thumbs[0]["t_short"]
        sans = storage.abs_path(sh.video_path)
    assert seen["pick"][1]["expression"] is False                               # la bouche n'est pas mesurée
    # Les sous-titres sont posés dans le clip : identiques avec ou sans première image.
    assert [line for line in seen["ass"][1].splitlines() if line.startswith("Dialogue: 1")] == sous_titres

    # ---- Dans la vidéo : elle s'ouvre sur l'image d'accroche, puis TOUT est décalé de 0,6 s exactement.
    def vue(path, t):
        return ffmpeg.grab_frame(path, t, 270, 480)
    accroche = np.asarray(Image.open(image).convert("RGB").resize((270, 480)))
    ouverture, clip = _ecart(vue(avec, 0.1), accroche), _ecart(vue(avec, 2.0), accroche)
    assert ouverture < 22 and ouverture < 0.5 * clip, (ouverture, clip)
    for t in (1.0, thumb_t - start, 4.5):
        cale, decale = _ecart(vue(avec, t + 0.6), vue(sans, t)), _ecart(vue(avec, t), vue(sans, t))
        assert cale < 6 and cale < 0.6 * decale, (t, cale, decale)


def test_les_posts_ne_bloquent_jamais_le_montage(env, monkeypatch):
    from voilaclip import db, pipeline, posts
    from voilaclip.models import Account
    from voilaclip.models_posts import Post
    ids = _seed(synth(4.0, []), transcript=said("Non non non c'est pas possible", 20.0, 23.0), labels=["death"])
    with db.session() as s:
        s.get(Account, ids["account"]).plan = "pro"
    _connexion(ids["account"], "tiktok", "tt-1")
    _connexion(ids["account"], "x", "x-1")
    # Passerelle configurée mais en panne : des posts « règles », pour les réseaux reliés de l'espace.
    gateway(monkeypatch, RuntimeError("passerelle en panne"))
    assert pipeline.prepare_posts(ids["short"]) == "regles"
    with db.session() as s:
        rows = s.query(Post).filter(Post.short_id == ids["short"]).all()
        assert sorted(p.network for p in rows) == ["tiktok", "x"] and {p.source for p in rows} == {"regles"}
        assert all(p.status != "valide" for p in rows)
        for p in rows:
            s.delete(p)
    # Passerelle qui répond : les posts sont rédigés par elle, toujours en brouillon.
    gateway(monkeypatch, GOOD)
    assert pipeline.prepare_posts(ids["short"]) == "assistant"
    # Le moteur lui-même en panne : rien n'est levé, le montage continue.
    appels = []

    def panne(*args, **kw):
        appels.append(kw.get("gateway"))
        raise RuntimeError("base en panne")
    monkeypatch.setattr(posts, "ensure", panne)
    assert pipeline.prepare_posts(ids["short"]) == "" and appels == [True, False]
    assert pipeline.prepare_posts("inconnu") == ""


# ---------------------------------------------------------------- la publication envoie le post validé

def _lien_suivi(acc: str) -> None:
    from voilaclip import db, links
    with db.session() as s:
        link = links.create(s, acc, "Ma boutique", "https://boutique.example.com")
        link.in_posts = True


def _corps(faux_agregateur) -> dict:
    return faux_agregateur.faits("POST", "/posts")[-1]["json"]


def test_la_publication_envoie_exactement_le_post_valide(faux):  # noqa: F811
    from voilaclip import db, posts, services, storage
    from voilaclip.models import Job, Publication, Short
    from voilaclip.models_posts import Post

    acc = _compte("valide")
    for provider in ("youtube", "tiktok", "instagram", "facebook", "x"):
        faux.relier(acc, "twitter" if provider == "x" else provider, f"{provider}-v")
        _connexion(acc, provider, f"{provider}-v")
    _lien_suivi(acc)
    sh = _short_valide(acc, hook="IL SORTAIT DE NULLE PART")
    with db.session() as s:      # miniatures et première image du short, avec leurs fichiers
        short = s.get(Short, sh)
        dossier = storage.abs_path(short.video_path).parent
        for nom in ("m0.jpg", "m0-v.jpg", "accroche.jpg"):
            (dossier / nom).write_bytes(b"jpeg")
        base = storage.rel(dossier)
        short.thumbs = [{"landscape": f"{base}/m0.jpg", "vertical": f"{base}/m0-v.jpg", "t": 3612.5,
                         "t_short": 13.1, "text": "NULLE PART", "key": "A"}]
        short.variants = {"hooks": ["IL SORTAIT DE NULLE PART"],
                          "intro": {"on": None, "text": "", "words": "NULLE PART", "image": f"{base}/accroche.jpg",
                                    "seconds": 0.6}}
        short.duration = 30.6
        rows = {p.network: p for p in posts.ensure(s, short, gateway=False)}
        assert all(p.status != "valide" for p in rows.values())
        # Le streamer corrige le post YouTube et coche la collaboration commerciale pour tout le short.
        posts.apply_edit(s, rows["youtube"], title="Fortnite : il sortait de nulle part",
                         description="Dernier cercle, et quelqu'un que personne n'avait vu venir.",
                         keywords="fortnite, fortnite top 1, embuscade, dernier cercle, clip fortnite", hashtags="#fortnite #embuscade #shorts")
        posts.set_sponsored(s, short, True, "Plan Vert")
        posts.apply_edit(s, rows["tiktok"], cover=0, options={"tiktok": ACCORDS})
        assert posts.validate(s, rows["youtube"]) == [] and posts.validate(s, rows["tiktok"]) == []
        attendu = {n: posts.payload(rows[n]) for n in ("youtube", "tiktok")}
        # Rien ne part d'un réseau dont le post n'est pas validé, même demandé.
        with pytest.raises(services.Refused, match="post Instagram"):
            services.request_publication(s, acc, sh, "instagram", None)
        assert s.query(Publication).count() == 0 and s.query(Job).filter(Job.kind == "publish").count() == 0
        pubs = {n: services.request_publication(s, acc, sh, n, None).id for n in ("youtube", "tiktok")}

    # ---- YouTube : titre, texte entier, mots-clés, premier commentaire, miniature paysage.
    assert _publier(pubs["youtube"]) is None
    corps = _corps(faux)
    envoi = attendu["youtube"]
    assert corps["content"] == envoi["text"] and envoi["text"].startswith("Collaboration commerciale avec Plan Vert")
    assert "Dernier cercle" in corps["content"] and corps["content"].rstrip().endswith("#fortnite #embuscade #shorts")
    assert corps["tags"] == ["fortnite", "fortnite top 1", "embuscade", "dernier cercle", "clip fortnite"]
    assert corps["tags"] == envoi["keywords"]
    cible = corps["platforms"][0]["platformSpecificData"]
    assert cible["title"] == "Fortnite : il sortait de nulle part" == envoi["title"]
    assert cible["firstComment"] == envoi["first_comment"] and cible["firstComment"].startswith("Ma boutique : http")
    assert "s=youtube" in cible["firstComment"] and f"c={sh}" in cible["firstComment"]
    assert corps["mediaItems"][0]["thumbnail"] == "https://cdn.example/v.mp4"      # l'image déposée
    presign = [a["json"] for a in faux.faits("POST", "/media/presign")]
    assert [p["contentType"] for p in presign] == ["video/mp4", "image/jpeg"] and presign[1]["filename"] == "m0.jpg"

    # ---- TikTok : légende, accords et choix du streamer, déclaration commerciale, couverture.
    assert _publier(pubs["tiktok"]) is None
    corps = _corps(faux)
    envoi = attendu["tiktok"]
    assert corps["content"] == envoi["text"] and corps["content"].startswith("Collaboration commerciale")
    assert "http" not in corps["content"] and "tags" not in corps          # ni lien ni mots-clés hors YouTube
    cible = corps["platforms"][0]["platformSpecificData"]
    assert (cible["allowComment"], cible["allowDuet"], cible["allowStitch"]) == (False, True, False)
    assert cible["contentPreviewConfirmed"] is True and cible["expressConsentGiven"] is True
    assert cible["commercialContentType"] == "brand_content" and "firstComment" not in cible
    assert cible["videoCoverTimestampMs"] == 13100 and cible["videoCoverImageUrl"]  # la miniature choisie, dans le short
    assert "thumbnail" not in corps["mediaItems"][0]
    assert faux.faits("POST", "/media/presign")[-1]["json"]["filename"] == "m0-v.jpg"
    assert len(faux.faits("POST", "/posts")) == 2                            # deux gestes, deux envois, pas un de plus
    for pub_id in pubs.values():
        pub, _ = _publication(pub_id)
        assert pub.status == "published"

    # ---- Une publication dont le post n'est pas (ou plus) validé ne part pas, quoi qu'il y ait en base.
    with db.session() as s:
        short = s.get(Short, sh)
        conn = services.connection(s, acc, "instagram")
        forcee = Publication(account_id=acc, short_id=sh, connection_id=conn.id, provider="instagram")
        s.add(forcee)
        post_valide(s, sh, "facebook")
        prevue = services.request_publication(s, acc, sh, "facebook", None).id
        fb = s.query(Post).filter(Post.short_id == sh, Post.network == "facebook").one()
        posts.apply_edit(s, fb, caption="Je corrige après avoir demandé la publication.")
        assert fb.status == "pret"                                            # un post corrigé n'est plus validé
        s.flush()
        forcee_id = forcee.id
    for pub_id in (forcee_id, prevue):
        exc = _publier(pub_id)
        assert type(exc).__name__ == "Permanent" and "validé" in str(exc)
        pub, short = _publication(pub_id)
        assert pub.status == "failed" and pub.external_id == "" and "validation" in pub.error
        assert short.status != "failed"                                       # il suffit de valider le post
    assert len(faux.faits("POST", "/posts")) == 2


def test_premier_commentaire_instagram_et_premiere_image_en_couverture(faux):  # noqa: F811
    from voilaclip import db, posts, services, storage
    from voilaclip.models import Short

    acc = _compte("ig")
    faux.relier(acc, "instagram", "ig-c")
    _connexion(acc, "instagram", "ig-c")
    faux.relier(acc, "twitter", "x-c")      # nom du réseau chez l'agrégateur
    _connexion(acc, "x", "x-c")
    _lien_suivi(acc)
    sh = _short_valide(acc)
    with db.session() as s:
        short = s.get(Short, sh)
        dossier = storage.abs_path(short.video_path).parent
        (dossier / "accroche.jpg").write_bytes(b"jpeg")
        short.variants = {"intro": {"words": "NON", "image": f"{storage.rel(dossier)}/accroche.jpg", "seconds": 0.6}}
        post = post_valide(s, sh, "instagram")
        envoi = posts.payload(post)
        assert envoi["cover_time_s"] == 0.0 and envoi["first_comment"]
        pub_id = services.request_publication(s, acc, sh, "instagram", None).id
        post_valide(s, sh, "x", options={"sponsored": True})
        x_id = services.request_publication(s, acc, sh, "x", None).id
    assert _publier(pub_id) is None
    corps = _corps(faux)
    cible = corps["platforms"][0]["platformSpecificData"]
    assert cible["firstComment"] == envoi["first_comment"] and "http" not in corps["content"]
    assert cible["thumbOffset"] == 0 and cible["instagramThumbnail"]           # la première image, instant 0
    assert "isPaidPartnership" not in cible
    assert faux.faits("POST", "/media/presign")[-1]["json"]["filename"] == "accroche.jpg"
    # X : la mention part dans le texte et dans le champ du réseau ; pas de second post payant pour le lien.
    assert _publier(x_id) is None
    corps = _corps(faux)
    assert corps["platforms"][0]["platformSpecificData"] == {"madeWithAi": False, "paidPartnership": True}
    assert corps["content"].startswith("Collaboration commerciale") and "http" not in corps["content"]


def test_youtube_en_direct_envoie_le_texte_valide(env, monkeypatch, tmp_path):
    from voilaclip import db, pipeline, posts, services
    from voilaclip.integrations import google
    from voilaclip.models import Job, Moment, Short, Source

    envoye = {}
    monkeypatch.setattr(google, "upload", lambda token, video, meta: envoye.update(meta=meta) or {"id": "abc"})
    monkeypatch.setattr(google, "set_thumbnail", lambda *a, **k: "")
    with db.session() as s:
        acc = services.login_user(s, email="d@example.com", name="D").account_id
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x", game="fortnite")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10, labels=["victory"])
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="Titre", video_path="v.mp4",
                   variants={"titles": {"youtube": ["Titre", "Un autre titre proposé"]}})
        s.add(sh)
        s.flush()
        services.approve(s, acc, sh.id)
        post = post_valide(s, sh.id, "youtube", title="Fortnite : le top 1 de ce soir",
                           keywords="fortnite, top 1, victoire royale, fortnite fr, clip fortnite")
        envoi = posts.payload(post)
        pub = services.request_publication(s, acc, sh.id, "youtube", None)
        assert pub.title == "Fortnite : le top 1 de ce soir" and "ab" not in (pub.options or {})   # aucun titre « B »
        pub_id = pub.id
    pipeline.publish({"publication_id": pub_id})
    snippet = envoye["meta"]["snippet"]
    assert snippet["title"] == "Fortnite : le top 1 de ce soir" and snippet["description"] == envoi["text"]
    assert snippet["tags"] == ["fortnite", "top 1", "victoire royale", "fortnite fr", "clip fortnite"]
    assert snippet["description"].lower().count("#shorts") == 1
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "ab_check").count() == 0


def test_la_publication_automatique_passe_par_la_meme_porte(env):
    """La règle « publier seul » activée par le streamer vaut validation d'un post CONFORME, pas davantage."""
    from voilaclip import db, pipeline, posts, services
    from voilaclip.models import Account, Moment, Publication, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="auto@example.com", name="Auto").account_id
        account = s.get(Account, acc)
        account.plan = "pro"
        account.settings = {"autopublish": {"enabled": True, "threshold": 1.0, "providers": ["youtube"]}}
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x", game="fortnite")
        s.add(src)
        s.flush()
        ids = []
        for score in (0.4, 1.6):
            m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10, labels=["victory"], score=score)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="T", score=score,
                       video_path="v.mp4")
            s.add(sh)
            s.flush()
            pipeline._maybe_autopublish(s, sh)
            ids.append(sh.id)
        assert s.get(Short, ids[0]).status == "ready" and posts.post_of(s, ids[0], "youtube") is None
        pub = s.query(Publication).one()
        assert pub.short_id == ids[1] and pub.automatic and pub.scheduled_at > pub.created_at - timedelta(seconds=1)
        assert posts.post_of(s, ids[1], "youtube").status == "valide" and s.get(Short, ids[1]).status == "scheduled"
