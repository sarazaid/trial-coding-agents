"""Lot « créatif » côté écrans : « Ta bibliothèque » (import vérifié sur le contenu, garantie obligatoire,
tailles et nombre bornés, espace d'un autre, suppression), le panneau « Montage » de la page d'un short (style,
retirer, ajouter, poser un insert, remonter) et le style de montage de l'espace. Aucun appel réseau ; ffmpeg n'est
pas lancé (la lecture d'une vidéo ou d'un son est simulée là où il le faudrait)."""
from __future__ import annotations

import io
from html import unescape

import pytest
from conftest import login


def _png(cote: int = 64, couleur=(255, 229, 0)) -> bytes:
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (cote, cote), couleur).save(tampon, "PNG")
    return tampon.getvalue()


def _gif(images: int = 6, ms: int = 100) -> bytes:
    from PIL import Image
    vues = [Image.new("RGB", (48, 48), (20 * k, 40, 90)) for k in range(images)]
    tampon = io.BytesIO()
    vues[0].save(tampon, "GIF", save_all=True, append_images=vues[1:], duration=ms, loop=0)
    return tampon.getvalue()


def _compte(nom: str) -> str:
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        return s.query(User).filter(User.name == nom).one().account_id


def _espace(client, nom: str = "Monteuse", statut: str = "ready", variants: dict | None = None) -> dict:
    """Un espace connecté, une vidéo et un short prêt (une mort au pic)."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source
    login(client, nom)
    acc = _compte(nom)
    with db.session() as s:
        src = Source(account_id=acc, kind="upload", title="Mon live", status="ready", duration=600, width=1920,
                     height=1080, file_path=f"comptes/{acc}/x/source.mp4", game="fortnite", analysis={})
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=10, end=40, peak=26, labels=["death"],
                   signals={"death": 0.9}, score=1.2, auto_start=10, auto_end=40, avis={})
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status=statut, title="Titre",
                   video_path=f"comptes/{acc}/x/shorts/a.mp4", duration=30.0,
                   variants=variants if variants is not None else {"hooks": ["REGARDE ÇA"]})
        s.add(sh)
        s.flush()
        return {"acc": acc, "short": sh.id, "src": src.id}


def _recette(short_id: str) -> dict | None:
    from voilaclip import db
    from voilaclip.models import Short
    with db.session() as s:
        return (s.get(Short, short_id).variants or {}).get("montage")


# ---------------------------------------------------------------- « Ta bibliothèque » : le moteur

def test_le_type_est_lu_dans_le_contenu_jamais_dans_l_extension(client):
    from voilaclip import bibliotheque, db, storage
    from voilaclip.models_creatif import MediaPerso
    _espace(client)
    acc = _compte("Monteuse")
    with db.session() as s:
        for nom, data in (("faux.png", b"ceci n'est pas une image"), ("dessin.svg", b"<svg xmlns='x'></svg>"),
                          ("page.gif", b"<html><script>alert(1)</script></html>"),
                          ("abime.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)):
            with pytest.raises(bibliotheque.Refus) as refus:
                bibliotheque.importer(s, acc, "", nom, data, garantie=True)
            assert refus.value.code in ("type", "illisible"), nom
        # Un PNG nommé « .mp3 » reste une image, réécrite (sans ses métadonnées ; sans transparence : en JPEG),
        # rangée dans l'espace, chemin RELATIF au dossier des données.
        media = bibliotheque.importer(s, acc, "u1", "son.mp3", _png(), garantie=True)
        assert (media.kind, media.mime) == ("image", "image/jpeg")
        assert media.path == f"comptes/{acc}/bibliotheque/{media.id}.jpg" and not media.path.startswith("/")
        assert storage.account_file(acc, media.path).is_file() and media.garantie_par == "u1"
        # Un GIF animé garde sa durée ; un GIF d'une seule image devient une image fixe.
        anime = bibliotheque.importer(s, acc, "", "rire", _gif(images=6, ms=100), garantie=True)
        assert anime.kind == "gif" and anime.duration == 0.6
        assert bibliotheque.importer(s, acc, "", "fixe", _gif(images=1), garantie=True).kind == "image"
        with pytest.raises(bibliotheque.Refus, match="trop_long"):
            bibliotheque.importer(s, acc, "", "long", _gif(images=12, ms=1000), garantie=True)
        assert s.query(MediaPerso).filter(MediaPerso.account_id == acc).count() == 3
    # Aucun fichier d'un import refusé ne reste dans le dossier de l'espace.
    assert len(list(bibliotheque.dossier(acc).iterdir())) == 3


def test_garantie_tailles_nombre_et_duree_bornes(client, monkeypatch):
    from voilaclip import bibliotheque, db
    from voilaclip.media import ffmpeg
    _espace(client)
    acc = _compte("Monteuse")
    with db.session() as s:
        with pytest.raises(bibliotheque.Refus, match="garantie"):
            bibliotheque.importer(s, acc, "", "x", _png(), garantie=False)
        with pytest.raises(bibliotheque.Refus, match="vide"):
            bibliotheque.importer(s, acc, "", "x", b"", garantie=True)
        lourd = b"\x89PNG\r\n\x1a\n" + b"\x00" * bibliotheque.MAX_OCTETS["image"]
        with pytest.raises(bibliotheque.Refus, match="trop_lourd"):
            bibliotheque.importer(s, acc, "", "x", lourd, garantie=True)

        # Vidéo et son : la durée lue par le décodeur, 10 s au plus (une vidéo de 12 s est refusée, rien ne reste).
        def lu(duree, video=True, son=True):
            return lambda _path: ffmpeg.ProbeInfo(duration=duree, width=1280, height=720, fps=30.0, has_audio=son,
                                                  has_video=video, video_codec="h264" if video else "")
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 200
        monkeypatch.setattr(ffmpeg, "probe", lu(12.0))
        with pytest.raises(bibliotheque.Refus, match="trop_long"):
            bibliotheque.importer(s, acc, "", "longue", mp4, garantie=True)
        assert not list(bibliotheque.dossier(acc).iterdir())
        monkeypatch.setattr(ffmpeg, "probe", lu(4.2))
        video = bibliotheque.importer(s, acc, "", "clip", mp4, garantie=True)
        assert (video.kind, video.duration, video.audio) == ("video", 4.2, True)
        monkeypatch.setattr(ffmpeg, "probe", lu(2.0, video=False))
        wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64
        assert bibliotheque.importer(s, acc, "", "cri", wav, garantie=True).kind == "son"
        monkeypatch.setattr(ffmpeg, "probe", lu(2.0, video=False, son=False))
        with pytest.raises(bibliotheque.Refus, match="illisible"):
            bibliotheque.importer(s, acc, "", "muet", b"OggS" + b"\x00" * 64, garantie=True)
        # Nombre et place bornés par espace.
        monkeypatch.setattr(bibliotheque, "MAX_MEDIAS", 2)
        with pytest.raises(bibliotheque.Refus, match="plein"):
            bibliotheque.importer(s, acc, "", "trop", _png(), garantie=True)
        monkeypatch.setattr(bibliotheque, "MAX_MEDIAS", 40)
        monkeypatch.setattr(bibliotheque, "MAX_TOTAL", 300)
        with pytest.raises(bibliotheque.Refus, match="place"):
            bibliotheque.importer(s, acc, "", "trop", _png(), garantie=True)


def test_import_par_la_page_garantie_obligatoire_et_apercu(client):
    from voilaclip import bibliotheque, db
    _espace(client)
    acc = _compte("Monteuse")
    r = client.get("/app/bibliotheque")
    assert r.status_code == 200 and "Ce média est à moi, ou j'ai le droit de l'utiliser" in unescape(r.text)
    assert "Pourquoi VoilaClip ne fournit pas d'extraits" in unescape(r.text)
    # Sans la case : rien n'entre.
    r = client.post("/app/bibliotheque", data={"nom": "Logo"}, files={"fichier": ("logo.png", _png(), "image/png")},
                    follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        assert bibliotheque.lister(s, acc) == []
    r = client.post("/app/bibliotheque", data={"nom": "Logo", "garantie": "oui"},
                    files={"fichier": ("logo.png", _png(), "image/png")}, follow_redirects=True)
    assert r.status_code == 200 and "Logo" in r.text
    with db.session() as s:
        (media,) = bibliotheque.lister(s, acc)
        chemin = media.path
    assert client.get(f"/media/{chemin}").status_code == 200       # l'aperçu, servi à son espace
    # Un type refusé : message clair, rien de gardé.
    r = client.post("/app/bibliotheque", data={"garantie": "oui"},
                    files={"fichier": ("page.png", b"<html></html>", "image/png")}, follow_redirects=True)
    assert "Ce type de fichier n'est pas accepté" in unescape(r.text)


def test_les_medias_d_un_espace_restent_dans_cet_espace(client):
    from voilaclip import bibliotheque, db
    from voilaclip.media import effets
    a = _espace(client, "Alice")
    with db.session() as s:
        media = bibliotheque.importer(s, a["acc"], "", "Logo-Alice", _png(), garantie=True)
        media_id, chemin = media.id, media.path
    client.cookies.clear()
    b = _espace(client, "Bruno")
    # Bruno ne voit pas, ne sert pas, ne pose pas et ne supprime pas le média d'Alice.
    assert "Logo-Alice" not in client.get("/app/bibliotheque").text      # (« à moi » est dans la garantie)
    assert client.get(f"/media/{chemin}").status_code == 404
    client.post(f"/app/shorts/{b['short']}/montage", data={"action": "inserer", "media": media_id, "mode": "plein",
                                                          "repere": "pic"})
    assert _recette(b["short"]) is None
    assert client.post(f"/app/bibliotheque/{media_id}/supprimer", follow_redirects=False).status_code == 404
    assert bibliotheque.fichiers(b["acc"]) == {} and media_id in bibliotheque.fichiers(a["acc"])
    # Ni le panneau de Bruno, ni son montage ne connaissent ce média.
    assert media_id not in client.get(f"/app/shorts/{b['short']}").text
    recette = effets.ajouter(effets.nouvelle("sobre"), "insert", "pic", {"media": media_id})
    contexte = effets.Contexte(start=10.0, end=40.0, peak=26.0, labels=["death"])
    assert effets.preparer(recette, contexte, "sobre", bibliotheque.fichiers(b["acc"]))["effets"][-1]["nom"] != "insert"


def test_supprimer_un_media_le_retire_des_recettes(client):
    from voilaclip import bibliotheque, db, storage
    from voilaclip.media import effets
    ids = _espace(client)
    with db.session() as s:
        media = bibliotheque.importer(s, ids["acc"], "", "réf", _png(), garantie=True)
        media_id, chemin = media.id, media.path
    r = client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "inserer", "media": media_id,
                                                                "mode": "incrustation", "coin": "bas_gauche",
                                                                "duree": "3", "repere": "apres_pic"},
                    follow_redirects=False)
    assert r.status_code == 303
    (insert,) = [e for e in _recette(ids["short"])["effets"] if e["nom"] == "insert"]
    assert insert["reglages"] == {"media": media_id, "mode": "incrustation", "coin": "bas_gauche", "duree": 3.0}
    assert client.post(f"/app/bibliotheque/{media_id}/supprimer", follow_redirects=False).status_code == 303
    assert not (storage.root() / chemin).exists()
    contexte = effets.Contexte(start=10.0, end=40.0, peak=26.0, labels=["death"])
    monte = effets.preparer(effets.lire({"montage": _recette(ids["short"])}), contexte, "sobre",
                            bibliotheque.fichiers(ids["acc"]))
    assert "insert" not in [e["nom"] for e in monte["effets"]]
    assert "média supprimé" in client.get(f"/app/shorts/{ids['short']}").text


def test_import_ferme_rien_ne_casse(client, monkeypatch):
    from voilaclip import bibliotheque, db
    ids = _espace(client)
    monkeypatch.setenv("INSERTS_PERSO", "0")
    assert client.get("/app/bibliotheque").status_code == 404
    with db.session() as s, pytest.raises(bibliotheque.Refus, match="ferme"):
        bibliotheque.importer(s, ids["acc"], "", "x", _png(), garantie=True)
    page = client.get(f"/app/shorts/{ids['short']}").text
    assert 'id="montage"' in page and "Poser un insert" not in page


# ---------------------------------------------------------------- le panneau « Montage » et les réglages

def test_panneau_montage_style_ajout_retrait_remontage(client):
    from voilaclip import db
    from voilaclip.models import Job, Short
    ids = _espace(client)
    page = unescape(client.get(f"/app/shorts/{ids['short']}").text)
    assert 'id="montage"' in page and "montage d'origine" in page and "/static/js/montage.js" in page
    assert "<script>" not in page.split('id="montage"')[1].split("</section>")[0]      # aucun script en ligne
    url = f"/app/shorts/{ids['short']}/montage"
    # Choisir un style ne remonte rien : c'est noté pour le prochain remontage.
    client.post(url, data={"action": "style", "style": "dejante"})
    recette = _recette(ids["short"])
    assert recette["style"] == "dejante" and recette["attente"]
    with db.session() as s:
        assert s.get(Short, ids["short"]).status == "ready" and s.query(Job).filter(Job.kind == "render").count() == 0
    # Ajouter : un mot d'appui à la fin (texte borné), puis un éclair au pic ; un effet interdit à la main, refusé.
    client.post(url, data={"action": "ajouter", "nom": "mot", "repere": "fin", "texte": "on y croit les amis !"})
    client.post(url, data={"action": "ajouter", "nom": "flash", "repere": "pic"})
    r = client.post(url, data={"action": "ajouter", "nom": "accelere", "repere": "pic"}, follow_redirects=True)
    assert "Cet effet ne s'ajoute pas à la main." in unescape(r.text)
    ajouts = [e for e in _recette(ids["short"])["effets"] if not e["auto"]]
    assert [(e["nom"], e["repere"]) for e in ajouts] == [("mot", "fin"), ("flash", "pic")]
    assert ajouts[0]["reglages"]["texte"] == "ON Y CROIT LES A" and all(e["son"] == "" for e in ajouts)
    page = unescape(client.get(f"/app/shorts/{ids['short']}").text)
    assert "Mot d'appui" in page and "Éclair" in page and "au prochain remontage" in page
    # Retirer.
    client.post(url, data={"retirer": ajouts[1]["id"]})
    assert [e["nom"] for e in _recette(ids["short"])["effets"]] == ["mot"]
    # Remonter : le short repart au montage avec sa recette, et le panneau le dit.
    client.post(url, data={"action": "remonter", "style": "dejante"})
    with db.session() as s:
        assert s.get(Short, ids["short"]).status == "queued"
        assert s.query(Job).filter(Job.kind == "render").count() == 1
    assert "Remontage en cours" in client.get(f"/app/shorts/{ids['short']}").text
    r = client.post(url, data={"action": "ajouter", "nom": "flash", "repere": "pic"}, follow_redirects=True)
    assert "Le montage est en cours" in r.text


def test_un_short_publie_ne_change_plus_et_un_autre_espace_n_y_touche_pas(client):
    from voilaclip import db
    from voilaclip.models import Job
    publie = _espace(client, "Alice", statut="published")
    r = client.post(f"/app/shorts/{publie['short']}/montage", data={"action": "remonter"}, follow_redirects=True)
    assert "son montage ne change plus" in r.text and _recette(publie["short"]) is None
    pret = _espace(client, "Alice")
    client.cookies.clear()
    login(client, "Bruno")
    r = client.post(f"/app/shorts/{pret['short']}/montage", data={"action": "remonter"}, follow_redirects=False)
    assert r.status_code in (303, 404) and _recette(pret["short"]) is None
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "render").count() == 0


def test_style_de_montage_de_l_espace(client):
    from voilaclip import db
    from voilaclip.models import Account
    ids = _espace(client)
    page = client.get("/app/reglages").text
    assert "Style de montage" in page and 'value="dynamique" checked' in page
    client.post("/app/reglages/montage", data={"montage_style": "sobre"})
    with db.session() as s:
        assert s.get(Account, ids["acc"]).settings["montage_style"] == "sobre"
    assert 'value="sobre" checked' in client.get("/app/reglages").text
    client.post("/app/reglages/montage", data={"montage_style": "n'importe quoi"})
    with db.session() as s:
        assert s.get(Account, ids["acc"]).settings["montage_style"] == "sobre"
    # Le panneau d'un short propose « le style de l'espace » en premier choix.
    assert "Style de l'espace (Sobre)" in unescape(client.get(f"/app/shorts/{ids['short']}").text)
