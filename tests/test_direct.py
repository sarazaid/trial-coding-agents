"""Direct depuis OBS, lot « direct » du 21/11/2026 (docs/DIRECT.md, infra/direct/README.md).

- l'autorisation n'est ouverte qu'au récepteur (secret dans l'adresse de MediaMTX), refuse avec une raison notée à
  l'espace (clé, heures, réception pleine, direct fermé) et laisse passer une reconnexion d'OBS ;
- les segments : horloge avec un trou (OBS coupé), temps enregistré continu, chat et marqueurs ramenés au temps
  enregistré, rangement au fil de l'eau, effacement local derrière la fenêtre, dernier passage, recollage sur la
  machine de calcul (durée vérifiée), ménage à 24 h ;
- le veilleur (fausse API de MediaMTX) : début, reprise, fin après le silence, arrêts (clé coupée, débit, durée,
  heures, disque), relance d'une chaîne de passages rompue, témoin ;
- la veille du site, le partage des tâches entre le site et les machines, la page Réglages → Direct.
Segments fabriqués par ffmpeg (vidéo minuscule, un cri vers 65 s) : aucun fichier de test externe."""
from __future__ import annotations

import dataclasses
import html
import itertools
import re
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import RECEPTEUR, login

DUREE = 120          # secondes de la vidéo d'essai (12 segments de 10 s)
CRI = (62, 68)       # le moment fort, en temps ENREGISTRÉ
TROU = 40            # secondes sans rien entre le 6e et le 7e segment (OBS coupé puis reconnecté)


@pytest.fixture(scope="module")
def morceaux(tmp_path_factory) -> list[Path]:
    """Douze segments MP4 de 10 s (160×90, image clé chaque seconde) d'un faux live, un cri entre 62 et 68 s."""
    import shutil
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg absent")
    dossier = tmp_path_factory.mktemp("morceaux")
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s=160x90:r=10:d={DUREE}",
                    "-f", "lavfi", "-i", f"anoisesrc=d={DUREE}:c=pink:a=0.03",
                    "-af", f"volume=enable='between(t,{CRI[0]},{CRI[1]})':volume=30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "10",
                    "-force_key_frames", "expr:gte(t,n_forced*1)", "-c:a", "aac", "-ar", "48000",
                    "-f", "segment", "-segment_time", "10", "-reset_timestamps", "1",
                    str(dossier / "s%03d.mp4")], check=True, capture_output=True, timeout=120)
    return sorted(dossier.glob("s*.mp4"))


def _poser(morceaux: list[Path], dossier: Path, debut, *, trou: float = TROU, n: int | None = None) -> list[Path]:
    """Copie les segments sous les noms de MediaMTX, à l'horloge : les six premiers à la suite, puis `trou` secondes
    sans rien. Dates de modification anciennes (finis) ; le dernier est l'« en cours » que MediaMTX écrit encore."""
    import os
    import shutil
    import time
    dossier.mkdir(parents=True, exist_ok=True)
    poses = []
    for i, f in enumerate(morceaux[:n] if n else morceaux):
        t = debut + timedelta(seconds=10 * i + (trou if i >= 6 else 0))
        cible = dossier / (t.strftime("%Y-%m-%d_%H-%M-%S-") + f"{t.microsecond:06d}.mp4")
        shutil.copyfile(f, cible)
        vieux = time.time() - 60
        os.utime(cible, (vieux, vieux))
        poses.append(cible)
    return poses


def _espace(s, nom="Suko", **reglages):
    from voilaclip import live, services
    from voilaclip.models import Account
    acc = s.get(Account, services.login_user(s, email=f"{nom.lower()}@example.com", name=nom).account_id)
    acc.settings = {**(acc.settings or {}), "heures_illimitees": True, **reglages}
    chemin, cle = live.new_stream_key(s, acc)
    return acc.id, chemin, cle


def _objet(monkeypatch):
    """Rangement « objet » sur le faux stockage en mémoire, quel que soit le mode de la suite."""
    from faux_s3 import FauxS3

    from voilaclip import config, storage
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, stockage="objet", s3_endpoint="https://stockage.test", s3_bucket="faux-bucket",
        s3_access_key="faux", s3_secret_key="faux", s3_region="fr-par"))
    faux = FauxS3()
    storage.installer_client(faux, "faux-bucket")
    return faux


def _regler(monkeypatch, **valeurs):
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **valeurs))


# ---------------------------------------------------------------- l'autorisation

def test_seul_le_recepteur_appelle_l_autorisation(client):
    import base64

    from voilaclip import db
    with db.session() as s:
        _acc, chemin, cle = _espace(s)
    corps = {"path": chemin, "password": cle, "action": "publish", "ip": "203.0.113.5"}
    assert client.post("/api/live/auth", json=corps).status_code == 403                    # sans le secret
    faux = {"Authorization": "Basic " + base64.b64encode(b"mediamtx:pas-le-bon-secret-du-tout").decode()}
    assert client.post("/api/live/auth", json=corps, headers=faux).status_code == 403
    assert client.post("/api/live/auth", json={**corps, "password": "faux"}, headers=RECEPTEUR).status_code == 401
    assert client.post("/api/live/auth", json={**corps, "action": "read"}, headers=RECEPTEUR).status_code == 401
    assert client.post("/api/live/auth", json=corps, headers=RECEPTEUR).status_code == 200
    assert client.post("/api/live/auth", content=b"pas du json", headers=RECEPTEUR).status_code == 400


def test_le_secret_du_recepteur():
    import base64

    from voilaclip import direct

    def basic(texte):
        return "Basic " + base64.b64encode(texte.encode()).decode()
    assert direct.secret_du_recepteur(RECEPTEUR["Authorization"])
    assert direct.secret_du_recepteur(RECEPTEUR["Authorization"].replace("Basic", "basic"))
    for mauvais in ("", "Bearer x", "Basic ???", basic("mediamtx:"), basic("mediamtx"),
                    basic("mediamtx:secret-du-recepteur-de-test-012345678")):
        assert not direct.secret_du_recepteur(mauvais), mauvais


def test_un_secret_trop_court_ne_laisse_rien_passer(env, monkeypatch):
    import base64

    from voilaclip import direct
    _regler(monkeypatch, live_hook_secret="court")
    assert not direct.secret_du_recepteur("Basic " + base64.b64encode(b"mediamtx:court").decode())


def test_les_refus_sont_notes_a_l_espace_avec_leur_raison(env, monkeypatch):
    from voilaclip import calcul, db, live
    from voilaclip.models import Account, Source
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
    with db.session() as s:
        assert not live.authorize(s, chemin, "mauvaise", "publish")                   # le chemin seul est connu
        acc = s.get(Account, acc_id)
        assert acc.settings["live"]["dernier_refus"]["raison"] == "cle"
        assert live.authorize(s, chemin, cle, "publish", "conn-1")
        assert live.connexion_autorisee(acc.settings["live"], "conn-1")              # liée à la clé de l'envoi
        assert not live.connexion_autorisee(acc.settings["live"], "conn-2")
    # Heures du mois épuisées.
    with db.session() as s:
        acc = s.get(Account, acc_id)
        acc.settings = {k: v for k, v in acc.settings.items() if k != "heures_illimitees"}
        acc.plan = "essai"
        s.add(Source(account_id=acc_id, kind="upload", status="ready", duration=500 * 3600, file_path="x"))
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "heures"
        assert not live.authorize(s, chemin, cle, "publish")
        acc = s.get(Account, acc_id)
        acc.settings = {**acc.settings, "heures_illimitees": True}
    # Réception pleine : le témoin de la machine dit le disque au-delà du seuil (témoin récent seulement).
    with db.session() as s:
        calcul._ligne(s, "direct").valeur = {"utilise": 0.85, "vu_le": live.now().isoformat()}
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "plein"
        calcul._ligne(s, "direct").valeur = {"utilise": 0.85, "vu_le": (live.now() - timedelta(minutes=5)).isoformat()}
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == ""                        # témoin muet : pas « plein »
    # Trop de directs en même temps : le n+1e est refusé (« réception complète »), une reprise du sien jamais.
    _regler(monkeypatch, direct_max_flux=1)
    with db.session() as s:
        autre_id, _chemin, _cle = _espace(s, "Autre")
        s.add(Source(account_id=autre_id, kind="obs_live", status="live"))
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "plein"
    # Arrêté par le veilleur (débit) : la reconnexion est refusée pendant le blocage, avec la même raison.
    _regler(monkeypatch, direct_max_flux=8)
    with db.session() as s:
        live.bloquer(s.get(Account, acc_id), "debit", timedelta(minutes=10))
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "debit"


def test_le_direct_ferme_ne_donne_ni_cle_ni_autorisation(client, monkeypatch):
    from voilaclip import db, live
    from voilaclip.models import Account, User
    with db.session() as s:
        _acc, chemin, cle = _espace(s)
    _regler(monkeypatch, direct="0")
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "ferme"
    login(client, "Fermé")
    page = html.unescape(client.post("/app/reglages/direct").text)
    assert "pas encore ouvert" in page and "?user=obs&pass=" not in page
    with db.session() as s:
        compte = s.get(Account, s.query(User).filter(User.name == "Fermé").one().account_id)
        assert not (compte.settings or {}).get("live")                                   # aucune clé créée
    # Recette : seuls les espaces de DIRECT_ESSAI ont le direct.
    _regler(monkeypatch, direct="distant", direct_essai=(compte.id,))
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "ferme"
    page = html.unescape(client.post("/app/reglages/direct").text)
    assert "?user=obs&pass=" in page


def test_une_reconnexion_d_obs_n_est_pas_refusee(env):
    """Avant le lot, une reprise d'OBS dans les 45 s était refusée (« un enregistrement tourne déjà ») : c'est
    MediaMTX qui refuse un second envoi simultané (`overridePublisher: no`), pas l'autorisation."""
    from voilaclip import db, live
    with db.session() as s:
        _acc, chemin, cle = _espace(s)
        live.on_event(s, chemin, "debut")
    with db.session() as s:
        assert live.authorize(s, chemin, cle, "publish")


# ---------------------------------------------------------------- les segments, en temps enregistré

def test_horloge_avec_trou_et_temps_enregistre(env, morceaux):
    from voilaclip import db, live
    from voilaclip.models import Account, Marker, Moment, Short, Source
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        etat = live.on_event(s, chemin, "debut")
        assert "commencé" in etat
        assert "rattaché" in live.on_event(s, chemin, "debut")                         # idempotent
        src = s.get(Source, s.get(Account, acc_id).settings["live"]["current"])
        source_id, debut = src.id, live.jobs.utc(src.recorded_at)
        # « !clip » tapé à l'horloge 114 s (après le trou de 40 s) : 74 s enregistrées, le moment vers 66 s.
        s.add(Marker(account_id=acc_id, at=debut + timedelta(seconds=114), origin="chat", label="cri"))
    _poser(morceaux, live.live_root() / chemin, debut + timedelta(seconds=1.5))
    live.live_tick({"source_id": source_id})
    with db.session() as s:
        src = s.get(Source, source_id)
        info = src.analysis["live"]
        table = info["segments"]
        assert len(table) == 11                                  # le plus récent (en cours d'écriture) attend
        noms = sorted(table)
        for a, b in itertools.pairwise(noms):                # aucun trou enregistré : bout à bout
            assert table[b]["r"] == pytest.approx(table[a]["r"] + table[a]["d"], abs=0.01)
        assert all(abs(table[n]["r"] - 10 * i) < 2 for i, n in enumerate(noms))
        assert round(table[noms[6]]["t"]) == 60 + TROU                                     # le trou, à l'horloge
        assert abs(src.recorded_at.replace(tzinfo=None) - (debut + timedelta(seconds=1.5)).replace(tzinfo=None)) \
            < timedelta(seconds=0.01)                            # début réel du premier segment
        moments = s.query(Moment).filter(Moment.source_id == source_id).all()
        assert moments and all(m.origin == "live" and m.clip_path for m in moments)
        assert any(CRI[0] - 6 <= m.peak <= CRI[1] + 6 for m in moments), [m.peak for m in moments]
        assert not any(m.peak > 100 for m in moments)            # jamais l'horloge (le cri serait vers 105 s)
        assert s.query(Short).filter(Short.source_id == source_id).count() == len(moments)
        assert src.duration == pytest.approx(110, abs=3)
    segs = [{"t": 0.0, "r": 0.0, "d": 60.0}, {"t": 100.0, "r": 60.0, "d": 50.0}]
    assert live.vers_enregistre(segs, 30) == 30
    assert live.vers_enregistre(segs, 80) == 60                  # dans le trou : début du segment suivant
    assert live.vers_enregistre(segs, 105) == 65
    assert live.vers_enregistre(segs, 200) is None               # pas encore enregistré


def test_les_passages_se_suivent_et_le_veilleur_relance_une_chaine_rompue(env):
    from voilaclip import db, jobs, live
    from voilaclip.models import Job
    with db.session() as s:
        _acc, chemin, _cle = _espace(s)
        live.on_event(s, chemin, "debut")
        premier = s.query(Job).filter(Job.kind == "live_tick").one()
        source_id = premier.payload["source_id"]
        assert live.passage_en_attente(s, source_id)
    # Le passage en cours met le suivant en file : deux clés différentes (avant le lot, la même clé l'empêchait).
    with db.session() as s:
        s.query(Job).filter(Job.kind == "live_tick").update({"run_after": live.now() - timedelta(seconds=1)})
    job = jobs.claim("w", ["live_tick"])
    live.live_tick(job.payload)
    with db.session() as s:
        en_file = s.query(Job).filter(Job.kind == "live_tick", Job.status == "queued").all()
        assert len(en_file) == 1 and en_file[0].dedup_key == f"live:{source_id}:1"
    jobs.finish(job.id, "w")


def test_rangement_au_fil_de_l_eau_puis_dernier_passage_recollage_et_menage(env, morceaux, monkeypatch):
    faux = _objet(monkeypatch)
    from voilaclip import db, jobs, live, storage
    from voilaclip.models import Account, Job, Source
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        live.on_event(s, chemin, "debut")
        source_id = s.get(Account, acc_id).settings["live"]["current"]
        debut = live.jobs.utc(s.get(Source, source_id).recorded_at)
    poses = _poser(morceaux, live.live_root() / chemin, debut, trou=0)
    live.live_tick({"source_id": source_id, "n": 0})
    prefixe = f"comptes/{acc_id}/{source_id}/live/"
    ranges = faux.cles(prefixe)
    assert len(ranges) == 11 and poses[-1].name not in {c.rsplit("/", 1)[-1] for c in ranges}   # l'en-cours attend
    abrites = [live.abri(source_id) / p.name for p in poses]
    assert poses[-1].is_file() and not any(p.exists() for p in poses[:-1])   # les finis ont quitté MediaMTX…
    assert all(a.is_file() for a in abrites[:-1])                # … et sont à l'abri, dans la fenêtre relue
    with db.session() as s:
        table = s.get(Source, source_id).analysis["live"]["segments"]
        assert all(g["ok"] for g in table.values())
    # Derrière la fenêtre, un segment rangé quitte le disque ; un segment pas rangé, jamais.
    segs = live.inventaire({"segments": table}, chemin, debut, acc_id, source_id)
    segs[1]["ok"] = False
    assert live._alleger(segs, 35) == 2 and not abrites[0].exists() and abrites[1].exists() and not abrites[2].exists()
    # Fin du live : le dernier passage range tout (l'en-cours compris), vérifie, efface, puis lance le recollage.
    with db.session() as s:
        assert live.on_event(s, chemin, "fin") == "live terminé"
        assert s.get(Source, source_id).status == "queued"
    with db.session() as s:
        fin = s.query(Job).filter(Job.kind == "live_tick", Job.dedup_key == f"livefin:{source_id}").one()
        assert fin.payload["final"] is True
    live.live_tick({"source_id": source_id, "final": True})
    assert len(faux.cles(prefixe)) == 12 and not any(p.exists() for p in poses + abrites)
    assert not live.abri(source_id).exists()                     # l'abri vidé part aussi
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "live_finish").count() == 1
        info = s.get(Source, source_id).analysis["live"]
        assert info["segments"] == {} and sum(p[3] for p in info["plages"]) == 12   # résumé : la ligne reste petite
    live.live_tick({"source_id": source_id, "final": True})        # nouvel essai d'un passage fini : rien
    # La machine de calcul : rien sur son disque, tout vient du stockage.
    live.live_finish({"source_id": source_id})
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.file_path.endswith("source.mp4") and src.status == "queued"
        assert src.duration == pytest.approx(120, abs=2) and src.analysis["live"]["fini_le"]
        assert s.query(Job).filter(Job.kind == "analyze").count() == 1
        menage = s.query(Job).filter(Job.kind == "live_menage").one()
        assert jobs.utc(menage.run_after) > live.now() + timedelta(hours=23)
    assert f"comptes/{acc_id}/{source_id}/source.mp4" in faux.objets
    assert not list((storage.source_dir(acc_id, source_id) / "live").glob("*.mp4"))   # copies rapatriées effacées
    live.live_finish({"source_id": source_id})                      # idempotent : aucun second recollage
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "analyze").count() == 1
    live.live_menage({"source_id": source_id})
    assert faux.cles(prefixe) == [] and f"comptes/{acc_id}/{source_id}/source.mp4" in faux.objets


def test_le_dernier_passage_attend_le_stockage(env, morceaux, monkeypatch):
    faux = _objet(monkeypatch)
    from voilaclip import db, live, storage
    from voilaclip.models import Account, Source
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        live.on_event(s, chemin, "debut")
        source_id = s.get(Account, acc_id).settings["live"]["current"]
        debut = live.jobs.utc(s.get(Source, source_id).recorded_at)
    poses = _poser(morceaux, live.live_root() / chemin, debut, trou=0, n=4)
    with db.session() as s:
        live.on_event(s, chemin, "fin")
    faux.panne = True
    with pytest.raises(storage.Indisponible):
        live.live_tick({"source_id": source_id, "final": True})
    abrites = [live.abri(source_id) / p.name for p in poses]
    assert all(a.is_file() for a in abrites)                        # rien d'effacé : rien n'est rangé
    faux.panne = False
    live.live_tick({"source_id": source_id, "final": True})
    assert not any(p.exists() for p in poses + abrites)


def test_le_recollage_attend_la_place(env, morceaux, monkeypatch):
    from collections import namedtuple

    from voilaclip import db, jobs, live
    from voilaclip.models import Account, Source
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        live.on_event(s, chemin, "debut")
        source_id = s.get(Account, acc_id).settings["live"]["current"]
        debut = live.jobs.utc(s.get(Source, source_id).recorded_at)
    _poser(morceaux, live.live_root() / chemin, debut, trou=0, n=3)
    live.live_tick({"source_id": source_id, "final": True})
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(live.shutil, "disk_usage", lambda _p: Usage(10 ** 15, 10 ** 15, 1024))
    with pytest.raises(jobs.Later):
        live.live_finish({"source_id": source_id})
    with db.session() as s:
        info = s.get(Source, source_id).analysis["live"]
        assert info["place_attendue_depuis"]
        # Un report n'est pas sans fin (relecture du 21/11/2026) : la place manque depuis 24 h, abandon.
        info["place_attendue_depuis"] = (live.now() - timedelta(hours=25)).isoformat()
        s.get(Source, source_id).analysis = {**s.get(Source, source_id).analysis, "live": info}
    with pytest.raises(jobs.Permanent):
        live.live_finish({"source_id": source_id})
    # Plus gros que le disque entier de la machine : abandon tout de suite.
    monkeypatch.setattr(live.shutil, "disk_usage", lambda _p: Usage(10, 10, 1024))
    with pytest.raises(jobs.Permanent):
        live.live_finish({"source_id": source_id})


def test_l_analyse_d_un_direct_recolle_est_laissee_a_la_machine(env, monkeypatch):
    from voilaclip import jobs, live, pipeline
    from voilaclip.models import Source
    monkeypatch.setenv("CALCUL", "1")
    src = Source(account_id="a", kind="obs_live", status="queued",
                 analysis={"live": {"fini_le": live.now().isoformat()}})
    with pytest.raises(jobs.Later):
        pipeline._laisser_a_la_machine(src)
    src.analysis = {"live": {"fini_le": (live.now() - timedelta(hours=13)).isoformat()}}
    pipeline._laisser_a_la_machine(src)                             # 12 h passées : le site l'analyse
    monkeypatch.setenv("CALCUL", "0")
    src.analysis = {"live": {"fini_le": live.now().isoformat()}}
    pipeline._laisser_a_la_machine(src)                             # pas de machine de calcul : le site
    pipeline._laisser_a_la_machine(Source(account_id="a", kind="upload", status="queued"))


# ---------------------------------------------------------------- le veilleur

class FausseApi:
    def __init__(self):
        self.items: list[dict] = []
        self.arretes: list[str] = []

    def chemins(self):
        return [dict(i) for i in self.items]

    def expulser(self, source):
        self.arretes.append(source["id"])
        return True


def _il_y_a(**duree) -> str:
    from datetime import UTC, datetime
    return (datetime.now(UTC) - timedelta(**duree)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _flux(chemin, octets=0, ident="c1", debut=None, genre="rtmpConn"):
    # Début relatif à maintenant : une date écrite en dur (« 2026-11-21T20:00:00Z ») vieillissait — passé 12 h, le
    # live paraissait trop long et les tests de débit et d'heures échouaient le lendemain (22/11/2026).
    if debut is None:
        debut = _il_y_a(seconds=30)
    return {"name": chemin, "ready": True, "readyTime": debut, "source": {"type": genre, "id": ident},
            "bytesReceived": octets, "tracks2": [{"codec": "H264", "codecProps": {"width": 1920, "height": 1080}}]}


def test_le_veilleur_commence_rattache_et_arrete(env, monkeypatch):
    from voilaclip import calcul, db, direct, jobs, live
    from voilaclip.models import Account, Job, Source
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
        assert live.authorize(s, chemin, cle, "publish", "c1")
    api = FausseApi()
    horloge = [1000.0]
    veilleur = direct.Veilleur(api, horloge=lambda: horloge[0])
    api.items = [_flux(chemin, 0)]
    resume = veilleur.passage()
    assert resume["commences"] == 1 and not api.arretes
    with db.session() as s:
        courant = s.get(Account, acc_id).settings["live"]["current"]
        assert s.get(Source, courant).status == "live"
        temoin = calcul._ligne(s, "direct").valeur
        assert temoin["nb_flux"] == 1 and temoin["flux"][acc_id]["h"] == 1080 and "utilise" in temoin
    assert veilleur.passage()["commences"] == 0                       # même flux : rien de neuf
    # Débit : 30 Mb/s en moyenne sur une minute → arrêté, reconnexion bloquée, raison notée.
    for i in range(1, 14):
        horloge[0] = 1000.0 + 5 * i
        api.items = [_flux(chemin, int(30e6 / 8 * 5 * i))]
        veilleur.passage()
        if api.arretes:
            break
    assert api.arretes == ["c1"] and i >= 11                         # mesuré sur une minute, pas sur 5 s
    with db.session() as s:
        lv = s.get(Account, acc_id).settings["live"]
        assert lv["dernier_refus"]["raison"] == "debit" and lv["bloque_raison"] == "debit"
        assert live.verdict(s, chemin, cle, "publish")[0] == "debit"
        lv.pop("bloque_jusqua")
        s.get(Account, acc_id).settings = {**s.get(Account, acc_id).settings, "live": lv}
    # Clé coupée pendant l'envoi : arrêté au passage suivant.
    veilleur = direct.Veilleur(api, horloge=lambda: horloge[0])
    api.arretes.clear()
    with db.session() as s:
        assert live.authorize(s, chemin, cle, "publish", "c2")
    api.items = [_flux(chemin, 0, ident="c2")]
    veilleur.passage()
    assert api.arretes == []                                         # autorisée avec la clé actuelle : elle passe
    with db.session() as s:
        live.cut_stream_key(s, s.get(Account, acc_id))
    horloge[0] += 5
    veilleur.passage()
    assert api.arretes == ["c2"]
    with db.session() as s:
        assert s.get(Account, acc_id).settings["live"]["dernier_refus"]["raison"] == "cle"
        # La chaîne des passages : relancée si elle est rompue (un passage en échec définitif).
        s.query(Job).filter(Job.kind == "live_tick").delete()
    veilleur.lourd = -1e9
    api.items = []
    veilleur.passage()
    with db.session() as s:
        assert live.passage_en_attente(s, courant)
        relance = s.query(Job).filter(Job.kind == "live_tick", Job.status == "queued").one()
        assert isinstance(relance.payload["n"], int)
        relance.run_after = live.now() - timedelta(seconds=1)
    # Le passage relancé va jusqu'au bout et met le suivant en file (relecture du 21/11/2026 : ValueError avant).
    job = jobs.claim("w", ["live_tick"])
    live.live_tick(job.payload)
    jobs.finish(job.id, "w")
    with db.session() as s:
        suivant = s.query(Job).filter(Job.kind == "live_tick", Job.status == "queued").one()
        assert suivant.payload["n"] == relance.payload["n"] + 1
    assert live._suivant("relance-1795264371") > 1_700_000_000       # ancien numéro : la chaîne repart quand même


def test_la_machine_suit_les_reglages_du_site(env, monkeypatch):
    """Retour arrière : `DIRECT=0` dans Coolify ; la machine (son propre `DIRECT=distant`) arrête les envois en cours."""
    from voilaclip import db, direct, live
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
        assert live.authorize(s, chemin, cle, "publish")
    _regler(monkeypatch, direct="0")
    direct.publier_les_reglages()                                    # le site redémarre avec DIRECT=0
    _regler(monkeypatch, direct="distant")                           # la machine garde le sien
    monkeypatch.setattr(direct, "_sur_la_machine", True)
    monkeypatch.setattr(direct, "_reglages_lus", None)
    api = FausseApi()
    api.items = [_flux(chemin)]
    direct.Veilleur(api).passage()
    assert api.arretes == ["c1"]
    with db.session() as s:
        assert s.get(live.Account, acc_id).settings["live"]["dernier_refus"]["raison"] == "ferme"
    _regler(monkeypatch, direct="distant", direct_essai=("autre",))
    direct.publier_les_reglages()                                    # recette : un autre espace seulement
    monkeypatch.setattr(direct, "_reglages_lus", None)
    with db.session() as s:
        assert not direct.ouvert(s.get(live.Account, acc_id))


def test_l_annonce_a_la_main_n_existe_pas_en_production(client, monkeypatch):
    _regler(monkeypatch, env="prod", direct="distant")
    assert client.post("/api/live/evenement?path=x&etat=debut",
                       headers={"X-Live-Secret": "secret-du-recepteur-de-test-0123456789"}).status_code == 404


def test_le_veilleur_finit_un_live_apres_le_silence(env, monkeypatch):
    from voilaclip import db, direct, live
    from voilaclip.models import Account, Job, Source
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
        live.on_event(s, chemin, "debut")
        courant = s.get(Account, acc_id).settings["live"]["current"]
        assert live.authorize(s, chemin, cle, "publish", "c1")
        assert live.authorize(s, chemin, cle, "publish", "c9")
    api = FausseApi()
    veilleur = direct.Veilleur(api)
    monkeypatch.setattr(live, "derniere_reception", lambda src: live.now() - timedelta(seconds=90))
    veilleur.passage()                                              # 90 s : coupé, pas fini
    with db.session() as s:
        assert s.get(Account, acc_id).settings["live"]["coupe_le"]
        assert s.get(Source, courant).status == "live"
    api.items = [_flux(chemin, 0)]                                 # OBS reprend : même vidéo, plus « coupé »
    veilleur.passage()
    with db.session() as s:
        lv = s.get(Account, acc_id).settings["live"]
        assert lv["current"] == courant and "coupe_le" not in lv
    api.items = []
    monkeypatch.setattr(live, "derniere_reception", lambda src: live.now() - timedelta(minutes=6))
    assert veilleur.passage()["finis"] == 1
    with db.session() as s:
        assert s.get(Source, courant).status == "queued" and "current" not in s.get(Account, acc_id).settings["live"]
        assert s.query(Job).filter(Job.dedup_key == f"livefin:{courant}").count() == 1
    # Un nouvel envoi après la fin : une nouvelle vidéo.
    api.items = [_flux(chemin, 0, ident="c9")]
    assert veilleur.passage()["commences"] == 1


def test_le_veilleur_arrete_le_plus_recent_quand_le_disque_deborde(env, monkeypatch):
    from voilaclip import db, direct, live
    with db.session() as s:
        _a, chemin_a, cle_a = _espace(s, "Ancien")
        _b, chemin_b, cle_b = _espace(s, "Recent")
        assert live.authorize(s, chemin_a, cle_a, "publish", "a") and live.authorize(s, chemin_b, cle_b, "publish", "b")
    api = FausseApi()
    api.items = [_flux(chemin_a, ident="a", debut=_il_y_a(minutes=90)),
                 _flux(chemin_b, ident="b", debut=_il_y_a(minutes=30))]
    monkeypatch.setattr(direct, "disque", lambda _d: {"utilise": 0.95, "libre_go": 2, "total_go": 40})
    direct.Veilleur(api).passage()
    assert api.arretes == ["b"]


def test_le_veilleur_arrete_un_direct_trop_long_ou_sans_heures(env, monkeypatch):
    from voilaclip import db, direct, live
    from voilaclip.models import Account, Source
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
        assert live.authorize(s, chemin, cle, "publish", "c1")
        live.on_event(s, chemin, "debut")
        src = s.get(Source, s.get(Account, acc_id).settings["live"]["current"])
        src.recorded_at = live.now() - timedelta(hours=12, minutes=1)
    api = FausseApi()
    api.items = [_flux(chemin)]
    resume = direct.Veilleur(api).passage()
    assert api.arretes == ["c1"] and resume["finis"] == 1 and resume["commences"] == 0
    with db.session() as s:
        lv = s.get(Account, acc_id).settings["live"]
        assert lv["dernier_refus"]["raison"] == "duree" and "bloque_jusqua" not in lv
        assert s.get(Source, src.id).status == "queued" and "current" not in lv     # fini sur-le-champ
        # La reconnexion d'OBS passe aussitôt : la suite part dans une nouvelle vidéo.
        assert live.authorize(s, chemin, cle, "publish", "c2")
    api.items = [_flux(chemin, ident="c2")]
    api.arretes.clear()
    assert direct.Veilleur(api).passage()["commences"] == 1 and api.arretes == []
    with db.session() as s:
        acc = s.get(Account, acc_id)
        acc.settings = {k: v for k, v in acc.settings.items() if k != "heures_illimitees"}
        acc.plan = "essai"
        s.add(Source(account_id=acc_id, kind="upload", status="ready", duration=500 * 3600, file_path="x"))
    api.arretes.clear()
    direct.Veilleur(api).passage()
    assert api.arretes == ["c2"]
    with db.session() as s:
        assert s.get(Account, acc_id).settings["live"]["dernier_refus"]["raison"] == "heures"


def test_le_veilleur_efface_le_dossier_d_un_espace_supprime(env):
    import os
    import time

    from voilaclip import direct, live
    orphelin = live.live_root() / "espacesupprime123456"
    orphelin.mkdir(parents=True)
    (orphelin / "2026-11-21_20-00-00-000000.mp4").write_bytes(b"x")
    vieux = time.time() - 7200
    os.utime(orphelin / "2026-11-21_20-00-00-000000.mp4", (vieux, vieux))
    assert direct.Veilleur._menage() == 1 and not orphelin.exists()


def test_l_api_de_mediamtx_n_arrete_que_des_connexions_connues():
    from voilaclip import direct
    api = direct.Api("http://127.0.0.1:1")
    assert not api.expulser({"type": "webrtcSession", "id": "x"})
    assert not api.expulser({"type": "rtmpConn", "id": "../paths"})
    assert not api.expulser(None)


# ---------------------------------------------------------------- la veille du site

def test_la_veille_du_site_previent_une_fois_par_jour(env, monkeypatch):
    from voilaclip import calcul, db, direct, live
    _regler(monkeypatch, direct="distant")
    envois = []
    monkeypatch.setattr(direct, "_alerter", lambda a_dire, maintenant: envois.append(sorted(a_dire)) or True)
    assert direct.veiller() == ["reception_muette"]
    assert direct.veiller() == []                                  # même incident, même jour : rien
    with db.session() as s:
        calcul._ligne(s, "direct").valeur = {"utilise": 0.9, "libre_go": 4, "vu_le": live.now().isoformat()}
    assert direct.veiller() == ["reception_pleine"]
    assert envois == [["reception_muette"], ["reception_pleine"]]
    _regler(monkeypatch, direct="local")
    assert direct.veiller() == []                                  # la veille ne parle que de la machine


def test_la_veille_dit_les_segments_pas_ranges(env, monkeypatch):
    from voilaclip import calcul, db, direct, live
    from voilaclip.models import Source
    _regler(monkeypatch, direct="distant")
    with db.session() as s:
        acc_id, _chemin, _cle = _espace(s)
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": live.now().isoformat()}
        s.add(Source(account_id=acc_id, kind="obs_live", status="live", recorded_at=live.now() - timedelta(minutes=30),
                     analysis={"live": {"segments": {"x.mp4": {"t": 0, "d": 10, "ok": False}}}}))
    with db.session() as s:
        assert "rangement_en_retard" in direct.incidents(s)


# ---------------------------------------------------------------- qui prend quoi

def test_le_site_laisse_le_direct_aux_machines(monkeypatch):
    from voilaclip import calcul, serve
    monkeypatch.setenv("DIRECT", "distant")
    monkeypatch.setenv("CALCUL", "1")
    reste = next(o for o in serve.plan() if o[0] == "--sauf")[1].split(",")
    assert "live_tick" in reste and "live_finish" in reste
    monkeypatch.setenv("CALCUL", "0")                                # sans machine de calcul, le site recolle
    reste = next(o for o in serve.plan() if o[0] == "--sauf")[1].split(",")
    assert "live_tick" in reste and "live_finish" not in reste
    monkeypatch.setenv("DIRECT", "local")
    assert "live_tick" not in next(o for o in serve.plan() if o[0] == "--sauf")[1]
    assert ("--kinds", "analyze,live_finish", "--distant") in serve.plan_calcul()
    assert "live_finish" in calcul.KINDS
    monkeypatch.setenv("WORKERS_DIRECT", "3")
    assert serve.plan_direct() == [("--kinds", "live_tick", "--direct")] * 3


def test_la_machine_direct_refuse_de_travailler_mal_reglee(env, monkeypatch):
    from voilaclip import direct
    _regler(monkeypatch, direct="local")
    assert "distant" in direct.configuration()
    _regler(monkeypatch, direct="distant", stockage="local")
    assert "objet" in direct.configuration()
    _objet(monkeypatch)
    _regler(monkeypatch, direct="distant")
    assert direct.configuration() == ""


def test_les_reglages_du_direct(monkeypatch):
    from voilaclip import config
    monkeypatch.setenv("VOILACLIP_ENV", "test")
    for brut, attendu in (("", "local"), ("distant", "distant"), ("0", "0"), ("n'importe", "0")):
        monkeypatch.setenv("DIRECT", brut)
        assert config.reload_settings().direct == attendu
    monkeypatch.setenv("DIRECT", "")
    monkeypatch.setenv("DIRECT_ESSAI", " a1, b2 ,a1")
    monkeypatch.setenv("DIRECT_SEUIL_REFUS", "pas-un-nombre")
    monkeypatch.setenv("DIRECT_MAX_FLUX", "1000")
    r = config.reload_settings()
    assert r.direct_essai == ("a1", "b2") and r.direct_seuil_refus == 0.80 and r.direct_max_flux == 64
    for nom in ("DIRECT", "DIRECT_ESSAI", "DIRECT_SEUIL_REFUS", "DIRECT_MAX_FLUX"):
        monkeypatch.delenv(nom)
    config.reload_settings()


# ---------------------------------------------------------------- la page

def test_la_page_donne_les_adresses_une_fois_et_dit_l_etat(client, monkeypatch):
    from voilaclip import calcul, db, live
    from voilaclip.models import Account, User
    _regler(monkeypatch, live_host="live.voilaclip.test", direct_rtmps=True)
    login(client, "Page")
    page = html.unescape(client.post("/app/reglages/direct").text)
    jetons = re.findall(r'<p class="token">([^<]+)</p>', page)
    assert jetons[0] == "rtmps://live.voilaclip.test:1936" and jetons[2] == "rtmp://live.voilaclip.test"
    chemin, cle = re.match(r"([a-z0-9]+)\?user=obs&pass=([\w-]+)", jetons[1]).groups()
    assert jetons[3] == f"srt://live.voilaclip.test:8890?streamid=publish:{chemin}:obs:{cle}"
    assert "Copie-les maintenant" in page and "720p" not in page and "Utiliser l'encodeur du stream" in page
    assert cle not in html.unescape(client.get("/app/reglages").text)                 # une seule fois
    with db.session() as s:
        acc = s.get(Account, s.query(User).filter(User.name == "Page").one().account_id)
        live.on_event(s, chemin, "debut")
        calcul._ligne(s, "direct").valeur = {"vu_le": live.now().isoformat(), "utilise": 0.2,
                                             "flux": {acc.id: {"debit_mbps": 6.13, "h": 1080}}}
        src = s.get(live.Source, acc.settings["live"]["current"])
        src.analysis = {**src.analysis, "live": {**src.analysis["live"], "recu": {"w": 1920, "h": 1080, "fps": 60}}}
        live.noter_refus(acc, "heures")
    page = html.unescape(client.get("/app/reglages").text)
    assert re.search(r"En direct depuis \d\d h \d\d · reçu 1080p60, 6,1 Mb/s", page), page[page.find("direct"):][:200]
    assert "Dernier envoi refusé le" in page and "heures du mois épuisées" in page
    client.post("/langue", data={"langue": "en"})
    page = html.unescape(client.get("/app/reglages").text)
    assert re.search(r"Live since \d\d:\d\d · receiving 1080p60, 6.1 Mb/s", page)


# ---------------------------------------------------------------- corrections des relectures du 21/11/2026

def test_le_plafond_de_flux_compte_les_autorisations_recentes(env, monkeypatch):
    """Trois OBS dans les mêmes 5 s, plafond de 1 : avant, les trois passaient (aucune vidéo n'existait encore)."""
    from voilaclip import calcul, db, live
    _regler(monkeypatch, direct_max_flux=1)
    with db.session() as s:
        espaces = [_espace(s, f"Rafale{i}") for i in range(3)]
    resultats = []
    for i, (_a, chemin, cle) in enumerate(espaces):
        with db.session() as s:
            resultats.append(live.authorize(s, chemin, cle, "publish", f"r{i}"))
    assert resultats == [True, False, False]
    with db.session() as s:                                          # la reconnexion du premier passe toujours
        assert live.authorize(s, espaces[0][1], espaces[0][2], "publish", "r0b")
    with db.session() as s:                                          # deux minutes sans vidéo : la place se libère
        ligne = calcul._ligne(s, live.FLUX)
        ligne.valeur = {"autorises": {k: (live.now() - live.FLUX_RECENT - timedelta(seconds=30)).isoformat()
                                      for k in ligne.valeur["autorises"]}}
    with db.session() as s:
        assert live.authorize(s, espaces[1][1], espaces[1][2], "publish", "r1")


def test_le_veilleur_tient_le_plafond_de_flux(env, monkeypatch):
    from voilaclip import db, direct, live
    from voilaclip.models import Account, Source
    _regler(monkeypatch, direct_max_flux=1)
    with db.session() as s:
        _a, chemin_a, cle_a = _espace(s, "Premier")
        b_id, chemin_b, _cle_b = _espace(s, "Second")
        assert live.authorize(s, chemin_a, cle_a, "publish", "a")
        live._noter_connexion(s.get(Account, b_id), "b")          # passé pendant que personne ne comptait
    api = FausseApi()
    api.items = [_flux(chemin_a, ident="a", debut=_il_y_a(minutes=90)),
                 _flux(chemin_b, ident="b", debut=_il_y_a(minutes=30))]
    veilleur = direct.Veilleur(api)
    resume = veilleur.passage()
    assert api.arretes == ["b"] and resume["commences"] == 1
    with db.session() as s:
        lv = s.get(Account, b_id).settings["live"]
        assert lv["dernier_refus"]["raison"] == "plein" and lv["bloque_raison"] == "plein"
        assert s.query(Source).filter(Source.account_id == b_id, Source.kind == "obs_live").count() == 0
    veilleur.passage()                                               # toujours là : aucun live créé pour elle
    with db.session() as s:
        assert s.query(Source).filter(Source.account_id == b_id, Source.kind == "obs_live").count() == 0


def test_sans_veilleur_seule_la_reprise_d_un_live_passe(env, monkeypatch):
    """Veilleur arrêté (reconstruction de son image à chaque mise en production) : la réception ne s'ouvre plus."""
    from voilaclip import calcul, db, live
    _regler(monkeypatch, direct="distant")
    with db.session() as s:
        _acc, chemin, cle = _espace(s)
        _autre, chemin2, cle2 = _espace(s, "Nouveau")
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "plein"                    # aucun témoin
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": live.now().isoformat()}
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == ""
        live.on_event(s, chemin, "debut")
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": (live.now() - timedelta(minutes=8)).isoformat()}
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == ""                         # reprise d'un live en cours
        assert live.verdict(s, chemin2, cle2, "publish")[0] == "plein"                  # nouveau direct : refusé
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": (live.now() - timedelta(minutes=30)).isoformat()}
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "plein"                    # muet depuis trop longtemps


def test_une_nouvelle_cle_arrete_l_envoi_de_l_ancienne(env):
    """MediaMTX demande l'autorisation AVANT de refuser un chemin occupé : la reconnexion du streamer avec sa
    nouvelle clé passe, mais l'envoi ouvert avec l'ancienne (clé volée) est arrêté — lié à SA connexion."""
    from voilaclip import db, direct, live
    from voilaclip.models import Account
    with db.session() as s:
        acc_id, chemin, cle_a = _espace(s)
        assert live.authorize(s, chemin, cle_a, "publish", "intrus")
    api = FausseApi()
    veilleur = direct.Veilleur(api)
    api.items = [_flux(chemin, ident="intrus")]
    veilleur.passage()
    assert api.arretes == []
    with db.session() as s:
        _chemin, cle_b = live.new_stream_key(s, s.get(Account, acc_id))
    with db.session() as s:
        assert live.authorize(s, chemin, cle_b, "publish", "streamer")
        assert not live.authorize(s, chemin, cle_a, "publish", "intrus2")
    veilleur.passage()
    assert api.arretes == ["intrus"]
    api.items = [_flux(chemin, ident="streamer")]                     # le streamer prend la place : il passe
    veilleur.passage()
    assert api.arretes == ["intrus"]


def test_un_appel_interne_ne_suffit_qu_en_local(client, monkeypatch):
    from voilaclip import db
    from voilaclip.web import adresse
    with db.session() as s:
        _acc, chemin, cle = _espace(s)
    corps = {"path": chemin, "password": cle, "action": "publish", "ip": "203.0.113.9", "id": "x1"}
    monkeypatch.setattr(adresse, "interne", lambda _c: True)
    _regler(monkeypatch, direct="local")
    assert client.post("/api/live/auth", json=corps).status_code == 200                  # MediaMTX à côté du site
    _regler(monkeypatch, direct="distant")
    assert client.post("/api/live/auth", json=corps).status_code == 403                  # voisin du réseau partagé


def test_un_lien_pose_par_mediamtx_n_est_jamais_suivi(env, morceaux):
    import os
    import shutil

    from voilaclip import config, db, live
    from voilaclip.models import Account, Source
    if os.name == "nt":
        pytest.skip("liens symboliques : Linux")
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        live.on_event(s, chemin, "debut")
        source_id = s.get(Account, acc_id).settings["live"]["current"]
        debut = live.jobs.utc(s.get(Source, source_id).recorded_at)
    secret = config.settings.data_dir / "comptes" / "autre-espace" / "video" / "secret.mp4"
    secret.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(morceaux[0], secret)
    dossier = live.live_root() / chemin
    poses = _poser(morceaux, dossier, debut, trou=0, n=3)
    t = debut + timedelta(seconds=5)
    lien = dossier / (t.strftime("%Y-%m-%d_%H-%M-%S-") + f"{t.microsecond:06d}.mp4")
    os.symlink(secret, lien)
    live.live_tick({"source_id": source_id})
    with db.session() as s:
        table = s.get(Source, source_id).analysis["live"]["segments"]
    assert lien.name not in table and sorted(table) == sorted(p.name for p in poses[:-1])
    assert secret.is_file() and not (live.abri(source_id) / lien.name).exists()
    # Le dossier entier remplacé par un lien vers un autre espace : rien n'y est lu, rien n'en part.
    shutil.rmtree(dossier)
    autre = config.settings.data_dir / "comptes" / "autre-espace" / "segments"
    autre.mkdir(parents=True)
    shutil.copyfile(morceaux[1], autre / poses[0].name)
    os.symlink(autre, dossier)
    assert live.reception(chemin) == []
    live.inventaire({"segments": {}}, chemin, debut, acc_id, source_id)
    assert (autre / poses[0].name).is_file()


def test_le_dernier_passage_ne_prend_pas_le_live_suivant(env, morceaux):
    """OBS relancé après la fin déclarée, avant le dernier passage du live précédent : chacun garde ses segments."""
    from voilaclip import db, live, storage
    from voilaclip.models import Account, Source
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        live.on_event(s, chemin, "debut", debut=live.now() - timedelta(minutes=10))
        a_id = s.get(Account, acc_id).settings["live"]["current"]
        debut_a = live.jobs.utc(s.get(Source, a_id).recorded_at)
    poses_a = _poser(morceaux, live.live_root() / chemin, debut_a, trou=0, n=4)
    with db.session() as s:
        live.on_event(s, chemin, "fin")
        live.on_event(s, chemin, "debut", debut=live.now() - timedelta(seconds=45))
        b_id = s.get(Account, acc_id).settings["live"]["current"]
        debut_b = live.jobs.utc(s.get(Source, b_id).recorded_at)
    assert b_id != a_id
    poses_b = _poser(morceaux[4:], live.live_root() / chemin, debut_b, trou=0, n=3)
    live.live_tick({"source_id": b_id, "n": 0})                     # le live suivant ne prend rien d'avant lui
    live.live_tick({"source_id": a_id, "final": True})              # le dernier passage, rien d'après la fin
    with db.session() as s:
        info_a = s.get(Source, a_id).analysis["live"]
        info_b = s.get(Source, b_id).analysis["live"]
    assert sum(p[3] for p in info_a.get("plages") or []) + len(info_a["segments"]) == 4
    ranges_sous_a = {p.name for p in poses_a + poses_b if storage.existe(live.cle_segment(acc_id, a_id, p.name))}
    assert ranges_sous_a == {p.name for p in poses_a}
    assert sorted(info_b["segments"]) == sorted(p.name for p in poses_b[:-1])
    assert poses_b[-1].is_file()                                     # l'en-cours de B n'a pas été touché


def test_un_live_trop_gros_continue_dans_une_nouvelle_video(env, monkeypatch):
    """La taille d'une vidéo est bornée par ce que la machine de calcul sait recoller (DIRECT_TAILLE_MAX_GO)."""
    from voilaclip import db, direct, live
    from voilaclip.models import Account, Source
    _regler(monkeypatch, direct_taille_max_go=1.0)
    gros = {"x.mp4": {"d": 10.0, "t": 0.0, "ok": True, "o": 2 * 1024 ** 3}}
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
        assert live.authorize(s, chemin, cle, "publish", "c1")
        live.on_event(s, chemin, "debut")
        src = s.get(Source, s.get(Account, acc_id).settings["live"]["current"])
        src.analysis = {"live": {**src.analysis["live"], "segments": gros}}
        premier = src.id
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "taille"
    api = FausseApi()
    api.items = [_flux(chemin)]
    resume = direct.Veilleur(api).passage()
    assert api.arretes == ["c1"] and resume["finis"] == 1
    with db.session() as s:
        assert s.get(Source, premier).status == "queued"
        assert s.get(Account, acc_id).settings["live"]["dernier_refus"]["raison"] == "taille"
    # La reprise d'un live arrivé au bout : il est fini, et l'envoi passe (une nouvelle vidéo commencera).
    with db.session() as s:
        live.on_event(s, chemin, "debut")
        src = s.get(Source, s.get(Account, acc_id).settings["live"]["current"])
        src.analysis = {"live": {**src.analysis["live"], "segments": gros}}
        second = src.id
    with db.session() as s:
        assert live.authorize(s, chemin, cle, "publish", "c3")
    with db.session() as s:
        assert s.get(Source, second).status == "queued" and "current" not in s.get(Account, acc_id).settings["live"]


def test_l_analyse_de_la_fin_lit_chat_et_marqueurs_en_temps_enregistre(env):
    """OBS coupé 40 s : un marqueur à l'horloge 114 s est à 74 s dans la vidéo, un autre à 140 s à 100 s (avant :
    décalé de 40 s, ou perdu au-delà de la durée enregistrée)."""
    from voilaclip import db, live, pipeline
    from voilaclip.models import ChatMessage, Marker, Source
    with db.session() as s:
        acc_id, _chemin, _cle = _espace(s)
        debut = live.now() - timedelta(hours=1)
        src = Source(account_id=acc_id, kind="obs_live", status="queued", recorded_at=debut, duration=110.0,
                     channel_id="chaine",
                     analysis={"live": {"plages": [[0.0, 0.0, 60.0, 6, 0]],
                                        "segments": {"2026-11-21_20-01-40-000000.mp4": {"t": 100.0, "d": 50.0}}}})
        s.add(src)
        s.flush()
        for at in (114, 140, 200):
            s.add(Marker(account_id=acc_id, at=debut + timedelta(seconds=at), origin="chat", label="x"))
            s.add(ChatMessage(account_id=acc_id, channel_id="chaine", sent_at=debut + timedelta(seconds=at),
                              text="!clip"))
        s.flush()
        assert pipeline._markers_for(s, src) == [66.0, 92.0]
        assert sorted(t for t, _x in pipeline._chat_for(s, src)) == [74.0, 100.0]
        assert live.vers_enregistre(live.chronologie(src.analysis["live"]), 80) == 60.0   # dans le trou


def test_un_echec_definitif_de_la_fin_du_live_se_voit(env, monkeypatch):
    from voilaclip import calcul, db, direct, i18n, live, pipeline
    from voilaclip.models import Account, Source
    from voilaclip.web import deps
    _regler(monkeypatch, direct="distant")
    with db.session() as s:
        acc_id, chemin, _cle = _espace(s)
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": live.now().isoformat()}
        live.on_event(s, chemin, "debut")
        source_id = s.get(Account, acc_id).settings["live"]["current"]
        live.on_event(s, chemin, "fin")
    pipeline.on_failure("live_tick", {"source_id": source_id, "n": 4}, "x")      # un passage ordinaire : rien
    with db.session() as s:
        assert s.get(Source, source_id).status == "queued"
        assert "direct_en_echec" not in direct.incidents(s)
    pipeline.on_failure("live_tick", {"source_id": source_id, "final": True}, "x")
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.status == "failed" and src.error == i18n.t(live.MESSAGE_ECHEC) and src.analysis["live"]["echec_le"]
        assert deps.erreur(src.error, "en") == i18n.t(live.MESSAGE_ECHEC, "en") != src.error   # traduit à l'affichage
        assert "direct_en_echec" in direct.incidents(s)
        # Un live fini depuis plus de 12 h et toujours en file : la veille le dit aussi.
        s.add(Source(account_id=acc_id, kind="obs_live", status="queued",
                     analysis={"live": {"fin_le": (live.now() - timedelta(hours=13)).isoformat()}}))
    with db.session() as s:
        assert "direct_en_attente" in direct.incidents(s)


def test_le_site_n_analyse_jamais_un_gros_direct(env, monkeypatch):
    from voilaclip import jobs, live, pipeline
    from voilaclip.models import Source
    monkeypatch.setenv("CALCUL", "1")
    vieux = (live.now() - timedelta(hours=13)).isoformat()
    src = Source(account_id="a", kind="obs_live", status="queued", size=20 * 1024 ** 3,
                 analysis={"live": {"fini_le": vieux}})
    with pytest.raises(jobs.Later):
        pipeline._laisser_a_la_machine(src)                         # 20 Go : jamais sur le disque du site
    src.size = 512 * 1024 ** 2
    pipeline._laisser_a_la_machine(src)                             # un direct léger : le site peut le prendre


def test_la_table_des_segments_reste_petite(env):
    """12 h de live = 4 320 segments : la table ne garde que la fenêtre, le reste en plages (une par suite continue,
    l'horloge jamais à plus de 0,5 s de la position enregistrée)."""
    from voilaclip import live
    segs, t, r = [], 0.0, 0.0
    for i in range(4320):
        if i == 2000:
            t += 40.0                                               # OBS coupé 40 s
        segs.append({"nom": f"{i:06d}.mp4", "t": round(t, 3), "r": round(r, 3), "d": 10.0, "ok": True, "o": 1000,
                     "fichier": "/nulle/part.mp4"})
        t += 10.0 + (0.001 if i > 3000 else 0.0)                    # puis une horloge qui dérive d'1 ms par segment
        r += 10.0
    info = {"segments": {g["nom"]: {k: g[k] for k in ("t", "d", "ok", "o")} for g in segs}}
    assert live._compacter(info, segs, r - 290) == 4290
    assert len(info["segments"]) == 30 and 3 <= len(info["plages"]) <= 6
    chrono = live.chronologie(info)
    assert live.vers_enregistre(chrono, 20005.0) == 20000.0         # dans le trou : le segment d'après
    assert live.vers_enregistre(chrono, 20045.0) == 20005.0
    assert abs(live.vers_enregistre(chrono, 40000.0 + 40 + 1.0) - 40000.0) < 1.5    # dérive bornée
    assert live.octets_recus(info) == 4320 * 1000 and live.duree_enregistree(info) == 43200.0


def test_le_veilleur_efface_l_abri_d_une_video_supprimee(env):
    import os
    import time

    from voilaclip import direct, live
    orphelin = live.abri("videosupprimee")
    orphelin.mkdir(parents=True)
    (orphelin / "2026-11-21_20-00-00-000000.mp4").write_bytes(b"x")
    vieux = time.time() - 7200
    os.utime(orphelin / "2026-11-21_20-00-00-000000.mp4", (vieux, vieux))
    assert direct.Veilleur._menage() >= 1 and not orphelin.exists()


def test_la_page_dit_la_taille_maximale(client):
    from voilaclip import db, live
    from voilaclip.models import Account, User
    login(client, "Taille")
    with db.session() as s:
        live.noter_refus(s.get(Account, s.query(User).filter(User.name == "Taille").one().account_id), "taille")
    assert "20 Go reçus pour une même vidéo" in html.unescape(client.get("/app/reglages").text)
    client.post("/langue", data={"langue": "en"})
    assert "20 GB received for a single video" in html.unescape(client.get("/app/reglages").text)


# ---------------------------------------------------------------- contre-vérification du 21/11/2026

def test_une_autorisation_n_ecrit_jamais_sur_une_cle_perimee(env, monkeypatch):
    """Une autorisation avec l'ancienne clé attend le verrou du plafond de flux ; pendant ce temps, le streamer valide
    « Nouvelle clé » (ou « Couper la clé »). Avant, l'autorisation réécrivait les réglages lus au début du verdict :
    l'ancienne clé revivait (sonde Postgres : verdict(A) = « », verdict(B) = « cle »). La ligne de l'espace est relue
    sous verrou avant toute écriture, et une clé changée entre-temps refuse."""
    from voilaclip import db, live
    from voilaclip.models import Account
    attendre = live._place_pour_un_flux
    for geste in ("nouvelle", "couper"):
        with db.session() as s:
            acc_id, chemin, cle_a = _espace(s, f"Course{geste}")
        fait: dict = {}

        def pendant_l_attente(s, account, *, verrou, acc_id=acc_id, geste=geste, fait=fait):
            if not fait:                     # le geste du streamer, validé dans une autre transaction
                with db.session() as autre:
                    compte = autre.get(Account, acc_id)
                    fait["cle"] = (live.new_stream_key(autre, compte)[1] if geste == "nouvelle"
                                   else live.cut_stream_key(autre, compte))
            return attendre(s, account, verrou=verrou)
        monkeypatch.setattr(live, "_place_pour_un_flux", pendant_l_attente)
        with db.session() as s:
            assert not live.authorize(s, chemin, cle_a, "publish", "volee"), geste
        monkeypatch.setattr(live, "_place_pour_un_flux", attendre)
        with db.session() as s:
            lv = s.get(Account, acc_id).settings["live"]
            assert live.verdict(s, chemin, cle_a, "publish")[0] == "cle", geste      # la clé volée ne revit pas
            assert not live.connexion_autorisee(lv, "volee") and lv["dernier_refus"]["raison"] == "cle"
            if geste == "nouvelle":
                assert live.verdict(s, chemin, fait["cle"], "publish")[0] == ""      # celle du streamer passe
            else:
                assert not lv.get("key_hash") and lv.get("coupee_le")


def test_un_second_obs_n_evince_jamais_l_envoi_en_cours(env):
    """Un second OBS du même streamer réessaie sur le chemin occupé : MediaMTX l'autorise avant de le refuser. Avant,
    au bout de 8 essais, la connexion qui publiait sortait de la liste et le veilleur l'arrêtait (« cle »)."""
    from voilaclip import db, direct, live
    from voilaclip.models import Account
    with db.session() as s:
        acc_id, chemin, cle = _espace(s)
        assert live.authorize(s, chemin, cle, "publish", "obs-principal")
    api = FausseApi()
    veilleur = direct.Veilleur(api)
    api.items = [_flux(chemin, ident="obs-principal")]
    assert veilleur.passage()["commences"] == 1
    for i in range(live.CONNEXIONS_GARDEES + 4):
        with db.session() as s:
            assert live.authorize(s, chemin, cle, "publish", f"obs-second-{i}")
    veilleur.passage()
    assert api.arretes == []
    with db.session() as s:
        lv = s.get(Account, acc_id).settings["live"]
        assert lv["publie"] == "obs-principal" and live.connexion_autorisee(lv, "obs-principal")
        assert len(lv["connexions"]) == live.CONNEXIONS_GARDEES + 1               # la liste reste bornée
    # Une nouvelle clé : la connexion vivante, ouverte avec l'ancienne, est arrêtée comme les autres.
    with db.session() as s:
        live.new_stream_key(s, s.get(Account, acc_id))
    veilleur.passage()
    assert api.arretes == ["obs-principal"]


def test_le_plafond_tient_tant_que_le_veilleur_passe_pour_present(env, monkeypatch):
    """Veilleur arrêté juste après une autorisation : son témoin vaut encore 2 min (aucune vidéo n'est créée). Avant,
    une autorisation ne comptait que 60 s : la suivante, 90 s plus tard, passait un plafond de 1."""
    from voilaclip import calcul, db, direct, live
    assert live.FLUX_RECENT >= direct.TEMOIN_PERIME
    _regler(monkeypatch, direct="distant", direct_max_flux=1)
    with db.session() as s:
        _a, chemin_a, cle_a = _espace(s, "Avant")
        _b, chemin_b, cle_b = _espace(s, "Apres")
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": live.now().isoformat()}
    with db.session() as s:
        assert live.authorize(s, chemin_a, cle_a, "publish", "a")
    with db.session() as s:
        il_y_a = live.now() - timedelta(seconds=90)
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "vu_le": (il_y_a - timedelta(seconds=10)).isoformat()}
        ligne = calcul._ligne(s, live.FLUX)
        ligne.valeur = {"autorises": {k: il_y_a.isoformat() for k in ligne.valeur["autorises"]}}
    with db.session() as s:
        assert live.verdict(s, chemin_b, cle_b, "publish")[0] == "plein"


# Disque de la machine de calcul (infra/calcul/README.md) : 80 Go = 74,5 Gio, dont, au repos, le système
# (≈ 4 Gio), deux images de l'application et le modèle de transcription (1,6 Go). Image de la machine (transcription
# locale comprise) mesurée le 21/11/2026 sur le serveur de développement : 2,65 Go sur le disque, soit 2,5 Gio.
DISQUE_MACHINE_GIO = 74.5
SOCLE_IMAGE_GIO = 2.5
SOCLE_MACHINE_GIO = 4.0 + 2 * SOCLE_IMAGE_GIO + 1.6


def test_la_taille_d_une_video_de_direct_tient_sur_la_machine_de_calcul(env, monkeypatch):
    """24 Go voulaient 2,2 × 24 + 8 = 60,8 Gio libres au repos, sans aucune marge (contre-vérification du 21/11/2026) :
    la valeur par défaut laisse la marge, et la machine mesure sa place au repos à chaque démarrage."""
    from collections import namedtuple

    from voilaclip import calcul, config, db, direct, jobs, live
    from voilaclip.models import Account, Source
    gio = 1024 ** 3
    defaut = config._reglages_direct("prod")["direct_taille_max_go"]
    assert defaut == {f.name: f.default for f in dataclasses.fields(config.Settings)}["direct_taille_max_go"]
    libre_au_repos = DISQUE_MACHINE_GIO - SOCLE_MACHINE_GIO
    assert live.PLACE_FACTEUR * defaut + 8 + live.MARGE_RECOLLAGE_GO <= libre_au_repos, defaut
    assert live.recollable_go(libre_au_repos * gio, 8) >= defaut
    # Jamais mesurée : le réglage seul compte.
    with db.session() as s:
        assert live.taille_max_go(s) == config.settings.direct_taille_max_go
    # Mesurée au démarrage de la machine : la taille est ramenée à ce qu'elle sait recoller.
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(live.shutil, "disk_usage", lambda _p: Usage(int(DISQUE_MACHINE_GIO * gio), 0, 40 * gio))
    _regler(monkeypatch, min_free_gb=8, direct_taille_max_go=20.0)
    place = live.noter_la_place_de_la_machine()
    assert place["recollable_go"] == round((40 - 8 - live.MARGE_RECOLLAGE_GO) / live.PLACE_FACTEUR, 2)
    with db.session() as s:
        assert live.taille_max_go(s) == pytest.approx(place["recollable_go"])
        acc_id, chemin, cle = _espace(s)
        live.on_event(s, chemin, "debut")
        src = s.get(Source, s.get(Account, acc_id).settings["live"]["current"])
        src.analysis = {"live": {**src.analysis["live"], "segments": {
            "x.mp4": {"d": 10.0, "t": 0.0, "ok": True, "o": int(13 * gio)}}}}
        source_id = src.id
    with db.session() as s:
        assert live.verdict(s, chemin, cle, "publish")[0] == "taille"          # 13 Go > 12,7 : nouvelle vidéo
        ecran = direct.etat_pour_la_page(s, s.get(Account, acc_id), "fr")
        assert ecran["taille_max"] == "12,7"
        assert direct.resume_pour_admin(s)["machine_libre_go"] == "40"
    # Le recollage d'un live plus gros que la place au repos de la machine : abandon tout de suite (avant : 24 h
    # d'attente, machine allumée), mais une attente sur le site, qui n'a pas cette mesure.
    monkeypatch.setattr(live.shutil, "disk_usage", lambda _p: Usage(int(DISQUE_MACHINE_GIO * gio), 0, 30 * gio))
    with pytest.raises(jobs.Later):
        live._place_pour(int(18 * gio), source_id)                           # 2,2 × 18 + 8 = 47,6 > 30
    monkeypatch.setattr(calcul, "_distant", True)
    with pytest.raises(jobs.Permanent, match="au repos"):
        live._place_pour(int(18 * gio), source_id)                           # 47,6 > 40 + 1 : jamais assez
    live._place_pour(int(5 * gio), source_id)                            # 2,2 × 5 + 8 = 19 : il tient


def test_le_site_ne_prend_jamais_un_gros_direct_quel_que_soit_calcul(env, monkeypatch):
    """`CALCUL=0` ou « maintenance » : avant, le site analysait (et recollait) un direct de 20 Go sur son disque."""
    from voilaclip import calcul, db, jobs, live, pipeline
    from voilaclip.models import Source
    gio = 1024 ** 3
    vieux = (live.now() - timedelta(hours=13)).isoformat()
    for mode in ("0", "maintenance", "1"):
        monkeypatch.setenv("CALCUL", mode)
        src = Source(account_id="a", kind="obs_live", status="queued", size=20 * gio,
                     analysis={"live": {"fini_le": vieux}})
        with pytest.raises(jobs.Later, match="trop lourd"):
            pipeline._laisser_a_la_machine(src)
        src.size = 512 * 1024 ** 2
        pipeline._laisser_a_la_machine(src)                         # un direct léger : le site peut le prendre
    monkeypatch.setattr(calcul, "_distant", True)
    pipeline._laisser_a_la_machine(Source(account_id="a", kind="obs_live", status="queued", size=20 * gio,
                                          analysis={"live": {"fini_le": vieux}}))       # la machine : tout
    monkeypatch.setattr(calcul, "_distant", False)
    # Le recollage aussi : un worker du site (CALCUL ≠ 1) ne rapatrie jamais 20 Go de segments.
    _objet(monkeypatch)
    with db.session() as s:
        acc_id, _chemin, _cle = _espace(s)
        src = Source(account_id=acc_id, kind="obs_live", status="queued", analysis={"live": {"range_le": vieux}})
        s.add(src)
        s.flush()
        source_id = src.id
    monkeypatch.setattr(live.storage, "lister", lambda prefixe: [(prefixe + "2026-11-21_20-00-00-000000.mp4",
                                                                   20 * gio)])

    class Arret(Exception):
        pass

    def arreter(_octets, _source_id):
        raise Arret
    monkeypatch.setattr(live, "_place_pour", arreter)
    with pytest.raises(jobs.Later, match="trop lourd"):
        live.live_finish({"source_id": source_id})
    monkeypatch.setattr(calcul, "_distant", True)
    with pytest.raises(Arret):                                      # la machine, elle, continue (place, puis recollage)
        live.live_finish({"source_id": source_id})


def test_la_fin_d_un_direct_en_echec_se_relance_depuis_l_administration(client):
    """Avant, rien ne rejouait la fin d'un direct en échec, et « Relancer » du streamer disait « La vidéo d'origine a
    été supprimée » (pas de fichier). Le streamer lit maintenant ce qui est vrai ; l'administration relance."""
    from voilaclip import db, live
    from voilaclip.models import Account, Job, Source, User
    login(client, "Diffuseur")
    with db.session() as s:
        acc_id = s.query(User).filter(User.name == "Diffuseur").one().account_id
        acc = s.get(Account, acc_id)
        acc.settings = {**(acc.settings or {}), "heures_illimitees": True}
        chemin, _cle = live.new_stream_key(s, acc)
        live.on_event(s, chemin, "debut")
        source_id = s.get(Account, acc_id).settings["live"]["current"]
        live.on_event(s, chemin, "fin")
    live.echec(source_id)
    # Le streamer : pas de « Relancer » dans « Mes vidéos », et un message juste s'il relance depuis la vidéo.
    videos = client.get("/app/videos?videos=echec").text
    assert f'/app/sources/{source_id}"' in videos and f"/app/sources/{source_id}/analyser" not in videos
    page = html.unescape(client.post(f"/app/sources/{source_id}/analyser", data={"game": "generic"}).text)
    assert "elle ne se relance pas d'ici" in page and "La vidéo d'origine a été supprimée" not in page
    client.post("/langue", data={"langue": "en"})
    page = html.unescape(client.post(f"/app/sources/{source_id}/analyser", data={"game": "generic"}).text)
    assert "can't be restarted from here" in page
    assert client.post(f"/admin/direct/{source_id}/rejouer", data={"confirmer": "1"}).status_code == 404
    with db.session() as s:
        assert s.get(Source, source_id).status == "failed"
    # L'administration : la liste des directs à relancer, une case à cocher, puis le dernier passage relancé.
    login(client, "Régie du direct")
    with db.session() as s:
        s.query(User).filter(User.name == "Régie du direct").one().is_admin = True
    couts = html.unescape(client.get("/admin/couts").text)
    assert f"/admin/direct/{source_id}/rejouer" in couts and "dernier passage" in couts
    client.post(f"/admin/direct/{source_id}/rejouer", data={})                      # sans la case : rien
    with db.session() as s:
        assert s.get(Source, source_id).status == "failed"
    page = html.unescape(client.post(f"/admin/direct/{source_id}/rejouer", data={"confirmer": "1"}).text)
    assert "Fin du direct relancée (dernier passage)" in page
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.status == "queued" and not src.error and "echec_le" not in src.analysis["live"]
        assert s.query(Job).filter(Job.dedup_key == f"livefin:{source_id}", Job.status == "queued").count() == 1
        # Tout était rangé (le recollage avait échoué) : c'est le recollage qui repart.
        s.query(Job).filter(Job.dedup_key == f"livefin:{source_id}").one().status = "done"
        src.analysis = {**src.analysis, "live": {**src.analysis["live"], "range_le": live.now().isoformat()}}
    live.echec(source_id)
    with db.session() as s:
        assert live.rejouer_la_fin(s, source_id) == "live_finish"
        assert s.query(Job).filter(Job.dedup_key == f"livefinish:{source_id}", Job.status == "queued").count() == 1
        assert live.rejouer_la_fin(s, source_id) == ""                           # déjà relancée
    page = html.unescape(client.post(f"/admin/direct/{source_id}/rejouer", data={"confirmer": "1"}).text)
    assert "pas un direct en échec" in page



def test_la_veille_note_le_pic_et_previent_avant_la_saturation(env, monkeypatch):
    """22/11/2026 : dès 6 lives simultanés sur 8, un incident (un e-mail par jour au plus) dit de passer au palier
    suivant ; le pic du jour est gardé et lu dans /admin/couts."""
    from voilaclip import calcul, db, direct, live
    from voilaclip.models import Account, Source
    _regler(monkeypatch, direct="distant", direct_max_flux=8)
    envois = []
    monkeypatch.setattr(direct, "_alerter", lambda a_dire, maintenant: envois.append(sorted(a_dire)) or True)
    with db.session() as s:
        calcul._ligne(s, "direct").valeur = {"utilise": 0.1, "libre_go": 30.5, "total_go": 36.37,
                                             "vu_le": live.now().isoformat()}
        comptes = [Account(name=f"Streamer {i}") for i in range(6)]
        s.add_all(comptes)
        s.flush()
        for acc in comptes[:5]:
            s.add(Source(account_id=acc.id, kind="obs_live", status="live", recorded_at=live.now()))
    assert direct.veiller() == []                                  # 5 sur 8 : rien
    with db.session() as s:
        assert direct.pics(s)[live.now().strftime("%Y-%m-%d")] == 5
        s.add(Source(account_id=comptes[5].id, kind="obs_live", status="live", recorded_at=live.now()))
    assert direct.veiller() == ["reception_presque_complete"] and direct.veiller() == []   # une fois par jour
    with db.session() as s:
        resume = direct.resume_pour_admin(s)
        assert (resume["pic_jour"], resume["pic_semaine"], resume["seuil_saturation"]) == (6, 6, 6)
        assert resume["libre_go_txt"] == "30,5" and resume["total_go_txt"] == "36,4"
        assert "6 lives reçus en même temps sur 8" in direct.incidents(s)["reception_presque_complete"]["detail"]


def test_l_accueil_ne_parle_du_direct_que_s_il_est_ouvert_a_tous(client, monkeypatch):
    """22/11/2026 : l'étape « Ta vidéo arrive » de l'accueil cite OBS seulement quand le direct est ouvert à TOUS ; et la
    phrase de validation dit son exception (publication automatique), comme les faits du produit."""
    import html
    _regler(monkeypatch, direct="distant", direct_essai=())
    page = html.unescape(client.get("/").text)
    assert "ou branche OBS" in page and "sauf si tu actives toi-même la publication automatique" in page
    for reglage in ({"direct": "0"}, {"direct": "distant", "direct_essai": ("recette",)}):
        _regler(monkeypatch, **reglage)
        assert "ou branche OBS" not in html.unescape(client.get("/").text), reglage



def test_la_croissance_compte_le_direct(client, monkeypatch):
    """/admin/croissance : espaces, lives, heures et shorts du direct sur 30 jours, et ceux qui paient."""
    import html

    from test_blog import _admin
    from voilaclip import db
    from voilaclip.models import Source
    with db.session() as s:
        acc_id, _chemin, _cle = _espace(s)
        s.add(Source(account_id=acc_id, kind="obs_live", status="ready", duration=2 * 3600))
        s.add(Source(account_id=acc_id, kind="obs_live", status="ready", duration=3600))
    _admin(client)
    page = html.unescape(client.get("/admin/croissance").text)
    assert "Direct depuis OBS (30 derniers jours)" in page and "Heures de live reçues" in page
    assert "Espaces qui ont envoyé au moins un live" in page
