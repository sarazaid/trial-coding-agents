"""Relecture des lots « effets » et « son » (16/11) : ce qui cassait, et qui ne casse plus.

- une recette abîmée ou d'une ancienne forme ne casse ni la page du short ni le montage ;
- un envoi trop gros (ou sans taille annoncée) est refusé AVANT que le corps soit lu ;
- un rendu à effets qui échoue : le morceau repart en montage d'origine, les effets sont dits « non montés » ;
- un ffmpeg qui échoue au milieu d'un remontage laisse au short son ancien fichier, entier.
Aucun appel réseau."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from html import unescape

import pytest
from test_creatif_ecrans import _espace

from voilaclip.media import effets

ABIMEES = [
    "texte",
    {"effets": 5},
    {"effets": "gel"},
    {"style": ["dejante"], "effets": [{"nom": ["gel"]}, {"nom": {"x": 1}}, 7, None]},
    {"effets": [{"nom": "gel", "t": "abc", "ts": "x", "reglages": [1, 2], "son": ["impact"], "repere": 3,
                 "id": None, "ignore": 1}]},
    {"effets": [{"nom": "mot", "t": 26.0, "ts": float("nan"), "reglages": {"texte": "OUI"}, "son": "inconnu"}],
     "son": ["drole"]},
]


def test_une_recette_abimee_ne_casse_ni_la_page_ni_le_montage(client):
    ctx = effets.Contexte(start=10.0, end=40.0, peak=26.0, labels=["death"], lang="fr")
    for brut in ABIMEES:
        recette = effets.lire({"montage": brut})
        if recette is not None:
            for e in recette["effets"]:
                assert isinstance(e["nom"], str) and isinstance(e["reglages"], dict) and isinstance(e["son"], str)
                assert e.get("ts") is None or isinstance(e["ts"], float)
            effets.preparer(recette, ctx, "dynamique")          # ne lève pas
        ids = _espace(client, nom=f"Abimee{ABIMEES.index(brut)}", variants={"hooks": ["X"], "montage": brut})
        r = client.get(f"/app/shorts/{ids['short']}")
        assert r.status_code == 200, brut
        assert 'id="montage"' in r.text


def test_un_envoi_trop_gros_est_refuse_avant_d_etre_lu(client, monkeypatch):
    from starlette.requests import Request

    from voilaclip import bibliotheque
    _espace(client, nom="Lourde")
    lu = []
    original = Request.form

    def form(self, *a, **kw):
        lu.append(self.url.path)
        return original(self, *a, **kw)

    monkeypatch.setattr(Request, "form", form)
    monkeypatch.setattr(bibliotheque, "MAX_ENVOI", 1000)
    gros = b"\x89PNG\r\n\x1a\n" + b"\x00" * (bibliotheque.MO + 5000)
    r = client.post("/app/bibliotheque", data={"garantie": "oui", "nom": "gros"},
                    files={"fichier": ("gros.png", gros, "image/png")}, follow_redirects=True)
    assert "/app/bibliotheque" not in lu                     # le corps n'a pas été lu
    assert "Fichier trop lourd" in unescape(r.text)
    # Envoi par morceaux, sans taille annoncée : refusé de même.
    r = client.post("/app/bibliotheque", content=iter([b"--x\r\n", b"y" * 10]),
                    headers={"content-type": "multipart/form-data; boundary=x"}, follow_redirects=False)
    assert r.status_code == 303 and "/app/bibliotheque" not in lu
    assert "Aucun média pour l'instant" in unescape(client.get("/app/bibliotheque").text)    # rien n'est entré


def test_un_rendu_a_effets_qui_echoue_repart_en_montage_d_origine(tmp_path, monkeypatch):
    from voilaclip.media import montage, render
    from voilaclip.media.ffmpeg import FFmpegError
    ctx = effets.Contexte(start=10.0, end=40.0, peak=26.0, labels=["death"], lang="fr")
    recette = effets.preparer(effets.nouvelle("dynamique"), ctx, "dynamique")
    assert effets.a(recette, "gel")

    def casse(*a, **kw):
        raise FFmpegError("ffmpeg a échoué (1) : graphe refusé")

    monkeypatch.setattr(effets, "rendre", casse)
    layout = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3], action_x=0.5)
    piece = montage.Piece("clip", 10.0, 40.0, 26.0)
    temps: dict = {}
    out = tmp_path / "p0.mp4"
    out.write_bytes(b"morceau a moitie ecrit")
    ok = effets.monter_morceau(recette, 0, tmp_path / "source.mp4", out, piece=piece, words=[], layout=layout,
                               width=1920, height=1080, hook="", has_audio=True, action_x=0.5, action=None,
                               medias={}, work=tmp_path, temps=temps)
    assert ok is False and temps == {} and not out.exists() and recette["repli"] is True
    gel = next(e for e in recette["effets"] if e["nom"] == "gel")
    assert gel["ignore"] == "rendu" and "ts_morceau" not in gel
    lent = next(e for e in recette["effets"] if e["nom"] == "zoom_lent")
    assert not lent.get("ignore") and lent["son"] == ""      # le zoom d'origine reste, sans sa montée sonore
    assert effets.a(recette, "zoom_lent")                    # le montage d'origine garde son zoom au pic


def _empreinte(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_ffmpeg_qui_echoue_au_milieu_laisse_l_ancien_fichier_et_le_repli_monte_le_short(env, monkeypatch):
    from test_bornes import said, synth
    from test_recalage import _seed

    from voilaclip import db, pipeline, storage
    from voilaclip.media import audio, ffmpeg, render
    from voilaclip.models import Account, Short, Source
    words = said("Attends je regarde ce truc là bas maintenant", 7.2, 9.4)
    pcm = synth(24.0, [(7.2, 9.4)])
    ids = _seed(pcm, start=7.0, end=15.0, peak=10.0, transcript=words, labels=["death"], short_status="queued")

    def remonter() -> None:
        """Comme toute demande de montage : le short repasse « en file » d'abord (un short prêt n'est jamais remonté
        par une tâche rejouée, voilaclip/pipeline.py : A_MONTER)."""
        with db.session() as s:
            s.get(Short, ids["short"]).status = "queued"
        pipeline.render_short({"short_id": ids["short"]})

    with db.session() as s:
        src = s.get(Source, ids["source"])
        src.duration, src.width, src.height = 24.0, 640, 360
        s.get(Short, ids["short"]).video_path = ""
        acc = s.get(Account, ids["account"])
        acc.settings = {**(acc.settings or {}), "musique_fond": "jamais", "premiere_image": False, "ralenti": False,
                        "modes": {"shorts": True, "compilations": False, "memes": "auto"}}   # lot « modes »
    folder = storage.source_dir(ids["account"], ids["source"])
    wav = audio.write_wav(pcm, 0, 24.0, folder / "son.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=24", "-i", str(wav), "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", "30", "-c:a", "aac", "-b:a", "128k", "-shortest", str(folder / "source.mp4")],
                   check=True)
    pipeline.render_short({"short_id": ids["short"]})
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert sh.status == "ready" and effets.a(sh.variants["montage"], "gel")
        video = storage.abs_path(sh.video_path)
    avant = _empreinte(video)

    # 1. ffmpeg échoue au milieu de la mise bout à bout (fichier de sortie à moitié écrit) : l'ancien reste entier.
    concat = render.concat

    def concat_casse(pieces, out, work):
        concat(pieces, out, work)
        out.write_bytes(out.read_bytes()[:2000])
        raise ffmpeg.FFmpegError("ffmpeg a échoué (1) : coupé au milieu")

    monkeypatch.setattr(render, "concat", concat_casse)
    with pytest.raises(ffmpeg.FFmpegError):
        remonter()
    assert _empreinte(video) == avant and ffmpeg.probe(video).duration > 5
    monkeypatch.setattr(render, "concat", concat)

    # 2. Le rendu à effets échoue (graphe refusé) : le short est monté quand même, en montage d'origine.
    def rendre_casse(*a, **kw):
        raise ffmpeg.FFmpegError("ffmpeg a échoué (1) : graphe refusé")

    monkeypatch.setattr(effets, "rendre", rendre_casse)
    remonter()
    with db.session() as s:
        sh = s.get(Short, ids["short"])
        assert (sh.status, sh.error) == ("ready", "")
        recette = sh.variants["montage"]
        assert recette.get("repli") is True
        assert next(e for e in recette["effets"] if e["nom"] == "gel")["ignore"] == "rendu"
        neuve = storage.abs_path(sh.video_path)
    # Chaque montage écrit une version neuve (machine de calcul, 17/11) ; l'ancienne est effacée une fois remplacée.
    assert neuve != video and not video.exists()
    assert _empreinte(neuve) != avant and ffmpeg.probe(neuve).duration > 5
    assert not list(neuve.parent.glob("*.partiel")) and not list(neuve.parent.glob(".*-musique.mp4"))


def test_un_short_court_garde_son_gel_quand_l_instant_lu_a_l_ecran_tombe_hors_du_short():
    # Short de 6 s qui finit 1 s après la mort ; l'écran l'a lue 1 s plus tard (hors du short) : le gel se pose
    # au pic plutôt que de disparaître (vu sur un vrai montage, scripts/essai_casse.py limites).
    ctx = effets.Contexte(start=21.0, end=27.0, peak=26.0, labels=["death"], lang="fr", action=(500.0, 900.0),
                          action_t=27.0)
    gel = [e for e in effets.calculer(ctx, "dynamique") if e["nom"] == "gel"]
    assert len(gel) == 1 and 21.3 <= gel[0]["t"] <= 26.7


def test_cinq_cents_inserts_demandes_six_poses_au_plus(client):
    from test_creatif_ecrans import _png, _recette

    from voilaclip import bibliotheque, db
    ids = _espace(client, nom="Insatiable")
    with db.session() as s:
        media_id = bibliotheque.importer(s, ids["acc"], "", "réf", _png(), garantie=True).id
    url = f"/app/shorts/{ids['short']}/montage"
    for k in range(500):
        r = client.post(url, data={"action": "inserer", "media": media_id, "mode": "incrustation", "repere": "pic",
                                   "duree": "999"}, follow_redirects=False)
        assert r.status_code == 303
        if k > 8:
            break           # au-delà, chaque demande est refusée de la même façon : inutile d'en envoyer 500
    inserts = [e for e in _recette(ids["short"])["effets"] if e["nom"] == "insert"]
    assert len(inserts) == effets.MAX_AJOUTS and all(e["reglages"]["duree"] == 5.0 for e in inserts)
