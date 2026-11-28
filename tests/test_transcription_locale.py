"""Transcription locale (voilaclip/media/transcribe.py, moteur `faster_whisper`) : modèle épinglé téléchargé au
premier usage et vérifié, mode « lot » et fils de calcul, garde du vocabulaire, trait d'union recollé ; transcription
entière lancée pendant que l'image est lue (voilaclip/pipeline.py, parole.en_fond) ; coût nul d'un moteur local.
Aucun modèle, aucun réseau : faux paquet `faster_whisper` et faux transport HTTP."""
import hashlib
import json
import os
import sys
import threading
import types
import wave

import httpx
import pytest
from conftest import login
from test_bornes import said
from test_vitesse import (
    TALK,
    TEXTS,
    WEBCAM,
    _faux_texte,
    _faux_visage,
    _reglages,
    _video,
    sans_ffmpeg,
)

from voilaclip.media import audio, balayage, transcribe

VRAIE_ECRITURE, VRAI_BALAYAGE = audio.write_wav, balayage.image_et_visage


@pytest.fixture(autouse=True)
def _modele_oublie():
    """Le modèle chargé et la dernière panne restent propres au test."""
    transcribe._fw.clear()
    transcribe._fw_panne.clear()
    yield
    transcribe._fw.clear()
    transcribe._fw_panne.clear()


# ---------------------------------------------------------------- modèle épinglé

def _faux_fichiers(monkeypatch, contenus: dict[str, bytes]) -> dict[str, bytes]:
    monkeypatch.setattr(transcribe, "TURBO_FICHIERS", {
        nom: (hashlib.sha256(octets).hexdigest(), len(octets)) for nom, octets in contenus.items()})
    return contenus


def _client(servis: dict[str, bytes], demandes: list[str], *, coupe: str = ""):
    """Faux Hugging Face : chaque fichier de la révision épinglée passe par une redirection, comme le vrai.
    `coupe` : ce fichier s'interrompt au milieu (connexion perdue)."""
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        demandes.append(url)
        if url.startswith("https://huggingface.co/"):
            nom = url.rsplit("/", 1)[1]
            assert url == f"https://huggingface.co/{transcribe.TURBO_DEPOT}/resolve/{transcribe.TURBO_REVISION}/{nom}"
            return httpx.Response(302, headers={"Location": f"https://cdn.example/{nom}"})
        nom = url.rsplit("/", 1)[1]
        if nom not in servis:
            return httpx.Response(404)
        if nom == coupe:
            def morceaux():
                yield servis[nom][:3]
                raise httpx.ReadError("connexion perdue")
            return httpx.Response(200, stream=_Flux(morceaux()))
        return httpx.Response(200, content=servis[nom])
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


class _Flux(httpx.SyncByteStream):
    def __init__(self, gen):
        self._gen = gen

    def __iter__(self):
        yield from self._gen


def test_le_modele_epingle_se_telecharge_puis_se_relit_sans_reseau(tmp_path, monkeypatch):
    contenus = _faux_fichiers(monkeypatch, {"config.json": b'{"a": 1}', "model.bin": b"poids" * 1000})
    demandes: list[str] = []
    dossier = transcribe.modele_epingle(tmp_path, client=_client(contenus, demandes))
    assert dossier.parent == tmp_path and transcribe.TURBO_REVISION[:12] in dossier.name
    assert {p.name for p in dossier.iterdir()} == {"config.json", "model.bin"}      # aucun fichier partiel laissé
    assert (dossier / "model.bin").read_bytes() == contenus["model.bin"]
    assert len([d for d in demandes if d.startswith("https://huggingface.co/")]) == 2
    # Déjà là et intact : relu, vérifié, rien n'est redemandé.
    demandes.clear()
    assert transcribe.modele_epingle(tmp_path, client=_client(contenus, demandes)) == dossier
    assert demandes == []


def test_une_empreinte_fausse_est_refusee_et_rien_n_est_garde(tmp_path, monkeypatch):
    _faux_fichiers(monkeypatch, {"config.json": b'{"a": 1}', "model.bin": b"poids" * 1000})
    servis = {"config.json": b'{"a": 1}', "model.bin": b"POIDS" * 1000}      # même taille, autre contenu
    with pytest.raises(transcribe.TranscriptionUnavailable, match="empreinte inattendue pour model.bin"):
        transcribe.modele_epingle(tmp_path, client=_client(servis, []))
    dossier = next(tmp_path.glob("faster-whisper-*"))
    assert {p.name for p in dossier.iterdir()} == {"config.json"}


def test_un_fichier_partiel_ou_abime_n_est_jamais_pris(tmp_path, monkeypatch):
    contenus = _faux_fichiers(monkeypatch, {"config.json": b'{"a": 1}', "model.bin": b"poids" * 1000})
    dossier = tmp_path / f"faster-whisper-large-v3-turbo-{transcribe.TURBO_REVISION[:12]}"
    dossier.mkdir()
    # Un téléchargement interrompu par un arrêt brutal, pourtant complet, et un modèle abîmé (même taille).
    (dossier / "model.bin.4242-1.partiel").write_bytes(contenus["model.bin"])
    (dossier / "config.json").write_bytes(b'{"b": 2}')
    demandes: list[str] = []
    transcribe.modele_epingle(tmp_path, client=_client(contenus, demandes))
    assert {p.name for p in dossier.iterdir()} == {"config.json", "model.bin"}
    assert (dossier / "config.json").read_bytes() == contenus["config.json"]
    assert sorted(d.rsplit("/", 1)[1] for d in demandes if "huggingface" in d) == ["config.json", "model.bin"]
    # Connexion perdue au milieu : ni fichier final, ni fichier partiel.
    (dossier / "model.bin").unlink()
    with pytest.raises(transcribe.TranscriptionUnavailable, match="model.bin non téléchargé"):
        transcribe.modele_epingle(tmp_path, client=_client(contenus, [], coupe="model.bin"))
    assert {p.name for p in dossier.iterdir()} == {"config.json"}
    # Fichier introuvable chez l'hébergeur : refus propre.
    with pytest.raises(transcribe.TranscriptionUnavailable, match=r"model.bin refusé \(404\)"):
        transcribe.modele_epingle(tmp_path, client=_client({"config.json": contenus["config.json"]}, []))


def test_les_vraies_empreintes_du_modele_sont_figees():
    assert transcribe.TURBO_DEPOT == "dropbox-dash/faster-whisper-large-v3-turbo"
    assert transcribe.TURBO_REVISION == "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf"
    assert transcribe.TURBO_FICHIERS["model.bin"] == (
        "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da", 1617884929)
    assert list(transcribe.TURBO_FICHIERS)[-1] == "model.bin"     # le gros fichier en dernier
    assert all(len(sha) == 64 for sha, _ in transcribe.TURBO_FICHIERS.values())


# ---------------------------------------------------------------- faux paquet faster_whisper

class _Mot:
    def __init__(self, word, start, end):
        self.word, self.start, self.end = word, start, end


class _Segment:
    def __init__(self, mots):
        self.words = [_Mot(*m) for m in mots]


def _faux_paquet(monkeypatch, rendu):
    """`faster_whisper` simulé. `rendu(audio, kw)` rend les segments (listes de (mot, début, fin)) d'une passe."""
    appels = {"modeles": [], "lot": [], "sequentiel": []}

    class WhisperModel:
        def __init__(self, chemin, **kw):
            appels["modeles"].append((chemin, kw))

        def transcribe(self, audio, **kw):
            appels["sequentiel"].append(kw)
            return [_Segment(s) for s in rendu(audio, kw)], None

    class BatchedInferencePipeline:
        def __init__(self, modele):
            self.modele = modele

        def transcribe(self, audio, **kw):
            appels["lot"].append({**kw, "secondes": round(len(audio) / 16000, 2)})
            return iter([_Segment(s) for s in rendu(audio, kw)]), None

    paquet = types.ModuleType("faster_whisper")
    paquet.WhisperModel, paquet.BatchedInferencePipeline = WhisperModel, BatchedInferencePipeline
    monkeypatch.setitem(sys.modules, "faster_whisper", paquet)
    return appels


def _wav(path, secondes):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * secondes))
    return path


def test_le_mode_lot_et_les_fils_de_calcul(env, monkeypatch, tmp_path):
    appels = _faux_paquet(monkeypatch, lambda audio, kw: [[("Salut", 0.1, 0.4), (" tout", 0.5, 0.7)]])
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model=str(tmp_path),
              whisper_threads=0, whisper_batch=8, whisper_beam=1)
    wav = _wav(tmp_path / "a.wav", 2.0)
    mots = transcribe.transcribe(wav, "fr", vocabulaire="")
    assert [m["w"] for m in mots] == ["Salut", "tout"]
    chemin, kw = appels["modeles"][0]
    coeurs = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    assert chemin == str(tmp_path) and kw == {"device": "cpu", "compute_type": "int8", "cpu_threads": coeurs}
    assert kw["cpu_threads"] >= 1                     # jamais 0 : le paquet ne prendrait que 4 fils
    lot = appels["lot"][0]
    assert (lot["batch_size"], lot["beam_size"], lot["word_timestamps"], lot["vad_filter"], lot["language"]) == (
        8, 1, True, True, "fr")
    assert lot["initial_prompt"] is None and not appels["sequentiel"]
    # Le vocabulaire du live accompagne la passe ; le modèle, chargé une fois, sert encore.
    transcribe.transcribe(wav, "fr", vocabulaire="Live de Zed sur Trackmania.")
    assert appels["lot"][1]["initial_prompt"] == "Live de Zed sur Trackmania." and len(appels["modeles"]) == 1
    # Fils réglés : le modèle est rechargé avec eux ; WHISPER_BATCH=0 : séquentiel, comme avant (faisceau du paquet).
    _reglages(monkeypatch, whisper_threads=3, whisper_batch=0)
    transcribe.transcribe(wav, "fr", vocabulaire="")
    assert appels["modeles"][1][1]["cpu_threads"] == 3 and len(appels["lot"]) == 2
    assert appels["sequentiel"] and "beam_size" not in appels["sequentiel"][0]


def test_turbo_designe_le_modele_epingle(env, monkeypatch, tmp_path):
    appels = _faux_paquet(monkeypatch, lambda audio, kw: [])
    epingles = []

    def epingle(racine=None, *, client=None):
        epingles.append(racine)
        return tmp_path / "turbo-epingle"
    monkeypatch.setattr(transcribe, "modele_epingle", epingle)
    for valeur in ("large-v3-turbo", "turbo", "Turbo "):
        transcribe._fw.clear()
        _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model=valeur, whisper_threads=2)
        transcribe.transcribe(_wav(tmp_path / "a.wav", 1.0), "fr")
    assert len(epingles) == 3 and {c for c, _ in appels["modeles"]} == {str(tmp_path / "turbo-epingle")}


def test_le_dossier_des_modeles_suit_le_reglage(monkeypatch, tmp_path):
    from voilaclip import config
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "donnees"))
    monkeypatch.delenv("WHISPER_MODELES_DIR", raising=False)
    monkeypatch.delenv("WHISPER_REPLI_PASSERELLE", raising=False)
    try:
        assert config.reload_settings().whisper_modeles_dir == str((tmp_path / "donnees" / "modeles").resolve())
        assert config.settings.whisper_repli_passerelle is True          # repli sur la passerelle : allumé d'office
        monkeypatch.setenv("WHISPER_REPLI_PASSERELLE", "0")
        assert config.reload_settings().whisper_repli_passerelle is False
        monkeypatch.setenv("WHISPER_MODELES_DIR", str(tmp_path / "ailleurs"))
        monkeypatch.setenv("WHISPER_THREADS", "-2")
        monkeypatch.setenv("WHISPER_BATCH", "0")
        s = config.reload_settings()
        assert s.whisper_modeles_dir == str((tmp_path / "ailleurs").resolve())
        assert (s.whisper_threads, s.whisper_batch, s.whisper_beam) == (0, 0, 1)
    finally:
        monkeypatch.undo()
        config.reload_settings()


def test_une_panne_du_modele_n_est_pas_retentee_a_chaque_morceau(env, monkeypatch, tmp_path):
    _faux_paquet(monkeypatch, lambda audio, kw: [])
    essais = []

    def en_panne(racine=None, *, client=None):
        essais.append(1)
        raise transcribe.TranscriptionUnavailable("modèle de transcription : model.bin refusé (503)")
    monkeypatch.setattr(transcribe, "modele_epingle", en_panne)
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model="turbo")
    wav = _wav(tmp_path / "a.wav", 1.0)
    for _ in range(3):
        with pytest.raises(transcribe.TranscriptionUnavailable, match="503"):
            transcribe.transcribe(wav, "fr")
    assert len(essais) == 1
    transcribe._fw_panne["t"] -= transcribe.PANNE_MODELE_S + 1    # dix minutes plus tard : nouvel essai
    with pytest.raises(transcribe.TranscriptionUnavailable):
        transcribe.transcribe(wav, "fr")
    assert len(essais) == 2


def test_la_panne_d_un_modele_ne_condamne_pas_un_autre(env, monkeypatch, tmp_path):
    """Relecture du 21/11/2026 : la panne gardée en mémoire valait pour TOUS les modèles. Un banc qui essaie A puis B
    dans le même processus notait B en panne, avec la raison de A, pendant 10 min."""
    appels = _faux_paquet(monkeypatch, lambda audio, kw: [[("Salut", 0.1, 0.4)]])
    essais = []

    def en_panne(racine=None, *, client=None):
        essais.append(1)
        raise transcribe.TranscriptionUnavailable("modèle de transcription : model.bin refusé (503)")
    monkeypatch.setattr(transcribe, "modele_epingle", en_panne)
    wav = _wav(tmp_path / "a.wav", 1.0)
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model="turbo", whisper_threads=2)
    with pytest.raises(transcribe.ModeleLocalIndisponible, match="503"):
        transcribe.transcribe(wav, "fr", vocabulaire="")
    _reglages(monkeypatch, whisper_local_model=str(tmp_path))         # un autre modèle : essayé tout de suite
    assert [m["w"] for m in transcribe.transcribe(wav, "fr", vocabulaire="")] == ["Salut"]
    assert appels["modeles"] == [(str(tmp_path), {"device": "cpu", "compute_type": "int8", "cpu_threads": 2})]
    _reglages(monkeypatch, whisper_local_model="turbo")               # le premier, lui, attend ses 10 min
    with pytest.raises(transcribe.ModeleLocalIndisponible, match="503"):
        transcribe.transcribe(wav, "fr", vocabulaire="")
    assert len(essais) == 1


def _passerelle_de_transcription(monkeypatch, demandes):
    from voilaclip.media import parallele

    def poster(url, **options):
        demandes.append(url)
        return httpx.Response(200, json={"text": "Salut tout le monde.", "words": [
            {"word": "Salut", "start": 0.1, "end": 0.4}, {"word": "tout", "start": 0.5, "end": 0.7},
            {"word": "le", "start": 0.7, "end": 0.8}, {"word": "monde", "start": 0.8, "end": 1.1}]})
    monkeypatch.setattr(parallele, "poster", poster)


def test_sans_modele_local_le_morceau_passe_par_la_passerelle(env, monkeypatch, tmp_path):
    """Relecture du 21/11/2026 : un modèle qu'on ne peut ni télécharger ni lire mettait la transcription en panne
    10 min (analyses sans sous-titres ni moments de parole), alors que la machine a la clé de la passerelle. Le
    morceau passe par elle, son coût est celui de la passerelle ; WHISPER_REPLI_PASSERELLE=0 garde la panne."""
    from voilaclip import mesure
    _faux_paquet(monkeypatch, lambda audio, kw: pytest.fail("modèle local employé"))
    essais, demandes, notes = [], [], []

    def en_panne(racine=None, *, client=None):
        essais.append(1)
        raise transcribe.TranscriptionUnavailable("modèle de transcription : model.bin non téléchargé (ConnectError)")
    monkeypatch.setattr(transcribe, "modele_epingle", en_panne)
    _passerelle_de_transcription(monkeypatch, demandes)
    monkeypatch.setattr(mesure, "record_usage", lambda genre, quantite, **k: notes.append((genre, k)))
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model="turbo",
              llm_base_url="https://gw.example/v1", llm_api_key="k", whisper_repli_passerelle=True)
    wav = _wav(tmp_path / "a.wav", 2.0)
    for _ in range(2):
        assert transcribe.text_of(transcribe.transcribe(wav, "fr")) == "Salut tout le monde."
    assert len(essais) == 1 and demandes == ["https://gw.example/v1/audio/transcriptions"] * 2
    assert [k["moteur"] for _, k in notes] == ["gateway", "gateway"] and notes[0][1]["cost_eur"] is None
    # Paquet absent (image construite sans lui) : même repli.
    monkeypatch.setitem(sys.modules, "faster_whisper", None)          # « import faster_whisper » : ImportError
    transcribe._fw_panne.clear()
    assert transcribe.text_of(transcribe.transcribe(wav, "fr")) == "Salut tout le monde." and len(demandes) == 3
    # Repli coupé, ou passerelle absente : la panne d'avant.
    _reglages(monkeypatch, whisper_repli_passerelle=False)
    with pytest.raises(transcribe.ModeleLocalIndisponible, match="pas installé"):
        transcribe.transcribe(wav, "fr")
    _reglages(monkeypatch, whisper_repli_passerelle=True, llm_api_key="")
    with pytest.raises(transcribe.ModeleLocalIndisponible):
        transcribe.transcribe(wav, "fr")
    assert len(demandes) == 3
    # Une autre panne du moteur local (pas celle du modèle) n'est pas « réparée » par la passerelle.
    _faux_paquet(monkeypatch, lambda audio, kw: [])
    _reglages(monkeypatch, llm_api_key="k", whisper_local_model=str(tmp_path))
    stereo = tmp_path / "stereo.wav"
    with wave.open(str(stereo), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0\0\0" * 16000)
    with pytest.raises(transcribe.TranscriptionUnavailable, match="16 kHz"):
        transcribe.transcribe(stereo, "fr")
    assert len(demandes) == 3


# ---------------------------------------------------------------- trait d'union, garde du vocabulaire

def test_le_trait_d_union_est_recolle_comme_l_apostrophe():
    segments = [_Segment([("Est", 0.0, 0.2), (" -ce", 0.2, 0.4), (" que", 0.4, 0.6), (" c", 0.6, 0.7),
                          ("'est", 0.7, 0.9), (" -", 1.0, 1.1), (" bon", 1.1, 1.3), (" -5", 1.3, 1.5)]),
                _Segment([("-t-il", 2.0, 2.2), (" Y", 2.3, 2.4), (" a", 2.4, 2.5), (" -t", 2.5, 2.6),
                          (" -il", 2.6, 2.8)])]
    mots = transcribe.mots_de_segments(segments)
    assert [m["w"] for m in mots] == ["Est-ce", "que", "c'est", "-", "bon", "-5", "-t-il", "Y", "a-t-il"]
    assert mots[0]["e"] == 0.4 and mots[-1]["s"] == 2.4 and mots[-1]["e"] == 2.8
    assert mots[6]["p"] == 1                      # jamais recollé par-dessus un début de segment
    assert transcribe.text_of(transcribe.clean_words(mots)) == "Est-ce que c'est bon -5 -t-il Y a-t-il"


def test_un_tiret_de_dialogue_n_est_pas_recolle():
    """Relecture du 21/11/2026 : « Il », « dit », « -Non » donnaient « dit-Non » (mots-clés, affichage et débit de la
    voix faussés). Une majuscule après le tiret ouvre une réplique ; une minuscule, un mot composé (« peut-être »)."""
    segments = [_Segment([("Il", 0.0, 0.2), (" dit", 0.2, 0.4), (" -Non", 0.5, 0.8), (" c'est", 0.9, 1.1),
                          (" peut", 1.1, 1.3), (" -être", 1.3, 1.5), (" -É", 1.6, 1.7), ("cris", 1.7, 1.9)])]
    assert [m["w"] for m in transcribe.mots_de_segments(segments)] == [
        "Il", "dit", "-Non", "c'est", "peut-être", "-É", "cris"]


def test_les_morceaux_de_parole_suivent_le_mode_lot():
    passages = [(0.0, 12.0), (13.0, 25.0), (26.0, 34.0), (40.0, 41.0), (50.0, 72.0)]
    assert transcribe.morceaux_de_parole(passages) == [(0.0, 25.0, 24.0), (26.0, 41.0, 9.0), (50.0, 72.0, 22.0)]
    assert transcribe.morceaux_de_parole([(0.0, 10.0), (11.0, 30.0)]) == [(0.0, 30.0, 29.0)]
    assert transcribe.morceaux_de_parole([]) == []


def test_le_vocabulaire_recopie_se_reconnait():
    vocab = "Live de SuKoPlay sur Trackmania. Mots : Kacky, map, bump."
    assert transcribe.recopie_vocabulaire("Mots de l'autre.", vocab)
    assert transcribe.recopie_vocabulaire("Bon. Mots : Kacky, map", vocab)
    assert transcribe.recopie_vocabulaire("ah live de SuKoPlay sur Trackmania", vocab)
    assert not transcribe.recopie_vocabulaire("On revient sur Kacky, la map est dure.", vocab)
    assert not transcribe.recopie_vocabulaire("C'est le live de ce soir les amis.", vocab)
    assert not transcribe.recopie_vocabulaire("Mots de l'autre.", "Live de SuKoPlay.")   # pas de « Mots : » donnés
    assert not transcribe.recopie_vocabulaire("Mots de l'autre.", "")
    assert transcribe.recopie_vocabulaire("Live de SuKoPlay sur Trackmania. Mots : Kacky, map, bump.", vocab)


def test_le_streamer_qui_nomme_son_live_n_est_pas_une_recopie():
    """Relecture du 21/11/2026, avec le vocabulaire RÉEL de l'analyse (pipeline : sans liste « Mots : ») : « bienvenue
    sur le live de SuKoPlay » (début, fin de live, raid) et « Trois mots : … » étaient pris pour des recopies, et ces
    30 s retranscrites sans vocabulaire (nom mal écrit, mots perdus)."""
    reel = transcribe.vocabulaire_du_live("SuKoPlay", "Trackmania")
    assert reel == "Live de SuKoPlay sur Trackmania."
    for texte in ("Salut, bienvenue sur le live de SuKoPlay ce soir", "Trois mots : je suis nul",
                  "Merci d'être venus sur le live de SuKoPlay, on se retrouve demain pour la suite"):
        assert not transcribe.recopie_vocabulaire(texte, reel), texte
    assert not transcribe.recopie_vocabulaire("Trois mots : je suis nul", "Live de Zed. Mots : Kacky, map.")
    assert transcribe.recopie_vocabulaire("Live de SuKoPlay sur Trackmania.", reel)       # là, oui
    assert transcribe.recopie_vocabulaire("Live de SuKoPlay sur Trackmania. Live de SuKoPlay.", reel)


def test_un_morceau_qui_cite_le_live_garde_son_vocabulaire(env, monkeypatch, tmp_path):
    phrase = ["Salut", "bienvenue", "sur", "le", "live", "de", "SuKoPlay", "ce", "soir", "on", "attaque", "les",
              "maps", "Kacky", "les", "amis"]

    def rendu(audio, kw):
        return [[(f" {m}", 0.5 + 0.6 * i, 0.9 + 0.6 * i) for i, m in enumerate(phrase * 2)]]
    appels = _faux_paquet(monkeypatch, rendu)
    monkeypatch.setattr(transcribe, "_parole_detectee", lambda audio: [(0.5, 20.0)])
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model=str(tmp_path), whisper_batch=8)
    mots = transcribe.transcribe(_wav(tmp_path / "a.wav", 22.0), "fr",
                                 vocabulaire=transcribe.vocabulaire_du_live("SuKoPlay", "Trackmania"))
    assert len(appels["lot"]) == 1 and "SuKoPlay" in transcribe.text_of(mots)      # aucune seconde passe


def _rendu_detourne():
    """Première passe (avec vocabulaire) : le morceau 0-30 s rendu « Mots de l'autre. », le morceau 31-50 s juste.
    Sans vocabulaire : la vraie parole."""
    def rendu(audio, kw):
        if kw.get("initial_prompt"):
            return [[("Mots", 1.0, 1.4), (" de", 1.4, 1.6), (" l", 1.6, 1.7), ("'autre.", 1.7, 2.0)],
                    [("Kacky", 31.0, 31.5), (" est", 31.5, 31.8), (" dure.", 31.8, 32.2)] + [
                        (f" mot{i}", 32.5 + i, 33.0 + i) for i in range(15)]]
        secondes = len(audio) / 16000
        return [[(f" vrai{i}", 0.5 + i, 0.9 + i) for i in range(int(secondes) - 1)]]
    return rendu


def test_un_morceau_detourne_par_le_vocabulaire_est_retranscrit_sans(env, monkeypatch, tmp_path):
    appels = _faux_paquet(monkeypatch, _rendu_detourne())
    monkeypatch.setattr(transcribe, "_parole_detectee", lambda audio: [(0.5, 15.0), (15.5, 29.5), (31.0, 50.0)])
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model=str(tmp_path), whisper_batch=8)
    vocab = "Live de SuKoPlay sur Trackmania. Mots : Kacky, map."
    mots = transcribe.transcribe(_wav(tmp_path / "a.wav", 52.0), "fr", vocabulaire=vocab)
    texte = transcribe.text_of(mots)
    assert "Mots" not in texte and "autre" not in texte and texte.startswith("vrai0")
    assert "Kacky est dure." in texte                             # le morceau juste garde le vocabulaire
    assert len(appels["lot"]) == 2 and appels["lot"][1]["initial_prompt"] is None
    assert 29.0 <= appels["lot"][1]["secondes"] <= 29.6           # seul le morceau détourné est refait
    assert all(0.5 <= w["s"] <= 29.5 for w in mots if w["w"].startswith("vrai"))
    assert [w["s"] for w in mots] == sorted(w["s"] for w in mots)
    kacky = next(w for w in mots if w["w"] == "Kacky")
    assert kacky.get("p") == 1


def test_un_morceau_pauvre_est_retranscrit_s_il_y_gagne(env, monkeypatch, tmp_path):
    def rendu(audio, kw):
        if kw.get("initial_prompt"):
            return [[("Ah", 2.0, 2.3), (" bon.", 2.3, 2.6), (" ok", 20.0, 20.3)]]       # 3 mots pour 25 s de parole
        return [[(f" mot{i}", 0.3 + i, 0.6 + i) for i in range(int(len(audio) / 16000) - 1)]]
    appels = _faux_paquet(monkeypatch, rendu)
    monkeypatch.setattr(transcribe, "_parole_detectee", lambda audio: [(1.0, 26.0)])
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model=str(tmp_path), whisper_batch=8)
    wav = _wav(tmp_path / "a.wav", 27.0)
    mots = transcribe.transcribe(wav, "fr", vocabulaire="Live de Zed.")
    assert len(appels["lot"]) == 2 and len(mots) > 20 and "Ah" not in transcribe.text_of(mots)
    # Sans vocabulaire, pas mieux : la version d'origine reste.
    appels = _faux_paquet(monkeypatch, lambda audio, kw: [[("Ah", 2.0, 2.3), (" bon.", 2.3, 2.6)]])
    transcribe._fw.clear()
    assert transcribe.text_of(transcribe.transcribe(wav, "fr", vocabulaire="Live de Zed.")) == "Ah bon."
    assert len(appels["lot"]) == 2
    # Peu de parole détectée (moins de 10 s) : rien de suspect, aucune seconde passe.
    monkeypatch.setattr(transcribe, "_parole_detectee", lambda audio: [(1.0, 9.0)])
    transcribe.transcribe(wav, "fr", vocabulaire="Live de Zed.")
    assert len(appels["lot"]) == 3
    # Sans vocabulaire, aucune garde (ni détection de voix en plus).
    monkeypatch.setattr(transcribe, "_parole_detectee", lambda audio: pytest.fail("garde sans vocabulaire"))
    transcribe.transcribe(wav, "fr", vocabulaire="")


def test_une_garde_en_panne_ne_fait_jamais_echouer_la_transcription(env, monkeypatch, tmp_path):
    _faux_paquet(monkeypatch, lambda audio, kw: [[("Mots", 1.0, 1.4), (" de", 1.4, 1.6), (" l'autre.", 1.6, 2.0)]])

    def vad_en_panne(audio):
        raise RuntimeError("détection de voix illisible")
    monkeypatch.setattr(transcribe, "_parole_detectee", vad_en_panne)
    _reglages(monkeypatch, transcribe_backend="faster_whisper", whisper_local_model=str(tmp_path), whisper_batch=8)
    mots = transcribe.transcribe(_wav(tmp_path / "a.wav", 3.0), "fr", vocabulaire="Live de Zed. Mots : GG.")
    assert transcribe.text_of(mots) == "Mots de l'autre."


# ---------------------------------------------------------------- coût d'un moteur local

def test_un_moteur_local_coute_zero_sans_paraitre_en_panne(client):
    import html

    from voilaclip import db, indicateurs
    from voilaclip.models import User
    from voilaclip.models_mesure import Usage

    transcribe._noter_minutes("faster_whisper", 25 * 60)
    transcribe._noter_minutes("gateway", 60)
    with db.session() as s:
        lignes = {u.meta.get("moteur"): u for u in s.query(Usage).filter(Usage.kind == "transcription")}
        assert lignes["faster_whisper"].cost_eur == 0.0 and lignes["faster_whisper"].quantity == 25.0
        assert lignes["gateway"].cost_eur == pytest.approx(0.006)
        couts = indicateurs.couts(s)
    assert couts["sans_tarif"] == 0 and couts["par_genre"]["transcription"]["lignes"] == 2
    assert couts["par_genre"]["transcription"]["cout_eur"] == pytest.approx(0.006)
    login(client, "Régie")
    with db.session() as s:
        s.query(User).filter(User.name == "Régie").one().is_admin = True
    page = html.unescape(client.get("/admin/couts").text)
    # Une consommation chiffrée (0 €) : ni « sans tarif », ni « aucun coût mesuré ».
    assert "n'ont pas de tarif" not in page and "Aucun coût mesuré sur cette période." not in page
    assert "Transcription" in page


# ---------------------------------------------------------------- transcription entière pendant l'image

def _analyse_parole(monkeypatch, tmp_path, *, backend: str, local: int, email: str, image=None,
                    transcrire=None) -> dict:
    """Analyse de la petite vidéo, moments de parole allumés, passerelle simulée ; rend les moments, les fils de la
    transcription et ce que l'image a vu de la transcription."""
    from voilaclip import db, services, worker
    from voilaclip.media import expressions, vision
    from voilaclip.models import Moment, Source
    tmp_path.mkdir(parents=True, exist_ok=True)
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, transcribe_backend=backend, ocr_enabled=True, face_emotion=True, voice_emotion=True,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=True, moments_parole=True,
              analyse_parallele=local, passerelle_parallele=3 if local > 1 else 1)
    _faux_visage(monkeypatch)
    _faux_texte(monkeypatch)
    mots = [w for texte, (a, b) in zip(TEXTS, TALK) for w in said(texte, a, b)]
    fenetres, verrou = {}, threading.Lock()
    vu = {"fils": [], "commencee": threading.Event(), "pendant_l_image": None}

    def write(samples, a, b, out, sr=16000):
        with verrou:
            fenetres[str(out)] = (max(0.0, a), b)
        return VRAIE_ECRITURE(samples, a, b, out, sr)

    def transcrire_faux(path, language=None):
        vu["fils"].append(threading.current_thread().name)
        vu["commencee"].set()
        a, b = fenetres[str(path)]
        return transcribe.offset([w for w in mots if w["s"] >= a and w["e"] <= b], -a)

    def balayage_observe(*a, **k):
        if local > 1:     # la transcription doit partir pendant que l'image est lue
            vu["pendant_l_image"] = vu["commencee"].wait(10)
        return (image or VRAI_BALAYAGE)(*a, **k)

    def passerelle(request):
        contenu = json.loads(request.read())["messages"][1]["content"]
        if isinstance(contenu, str):
            reponse = {"moments": [{"debut": 54, "fin": 67, "pic": 62, "titre": "La sortie, enfin",
                                    "accroche": "On a gagné", "classe": "victoire", "raison": "Chute nette.",
                                    "potentiel": 85, "citation": "Let's go on a gagné la partie."}]}
        else:
            n = len(contenu[0]["text"])
            reponse = {"emotion": ("rage", "joie", "surprise")[n % 3], "intensite": 0.5, "drole": 0.2,
                       "interet": round(0.3 + (n % 5) / 10, 2), "description": "ok", "classe": "discussion",
                       "potentiel": 40 + n % 50, "accroche": 0.5, "chute": 0.5, "clarte": 0.5, "raison": "ok",
                       "produit": False}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reponse)}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    monkeypatch.setattr(audio, "write_wav", write)
    monkeypatch.setattr(transcribe, "transcribe", transcrire or transcrire_faux)
    monkeypatch.setattr(balayage, "image_et_visage", balayage_observe)
    monkeypatch.setattr(expressions, "voice_window", lambda *a, **k: {"intensite": 0.4, "emotion": "joie", "t": 0})
    monkeypatch.setattr(vision, "find_webcam", lambda path, info, samples=16: dict(WEBCAM))
    with db.session() as s:
        user = services.login_user(s, email=email, name="SuKoPlay")
        source_id = services.create_local_source(s, user.account_id, video).id
        s.get(Source, source_id).chapters = [{"debut": 0.0, "fin": 72.0, "nom": "Trackmania"}]
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    with db.session() as s:
        src = s.get(Source, source_id)
        moments = [{"pic": m.peak, "debut": m.start, "fin": m.end, "score": m.score, "etiquettes": list(m.labels),
                    "origine": m.origin, "mots": [w["w"] for w in m.transcript or []]}
                   for m in s.query(Moment).filter(Moment.source_id == source_id).order_by(Moment.peak).all()]
        return {"erreur": src.error, "moments": moments, "fils": vu["fils"], "pendant": vu["pendant_l_image"],
                "parole": (src.analysis or {}).get("parole"),
                "details": (src.analysis or {}).get("etapes_detail") or {}}


@sans_ffmpeg
def test_la_transcription_entiere_part_pendant_l_image_sans_rien_changer(env, monkeypatch, tmp_path):
    seule = _analyse_parole(monkeypatch, tmp_path / "1", backend="gateway", local=1, email="p1@example.com")
    ensemble = _analyse_parole(monkeypatch, tmp_path / "2", backend="gateway", local=2, email="p2@example.com")
    assert seule["erreur"] == "" and ensemble["erreur"] == ""
    assert ensemble["pendant"] is True                       # partie pendant que l'image était lue
    assert len(seule["fils"]) == len(ensemble["fils"]) == 1  # une seule transcription : la vidéo entière
    assert ensemble["fils"][0].startswith("analyse-passerelle")
    assert {"parole_transcription", "parole_attente"} <= set(ensemble["details"])
    # Le même résultat, à la valeur près.
    assert json.dumps(seule["moments"], sort_keys=True) == json.dumps(ensemble["moments"], sort_keys=True)
    assert seule["parole"] == ensemble["parole"] and seule["parole"]["propositions"] == 1
    # Moteur local : même chose, dans son propre fil, pendant l'image.
    local = _analyse_parole(monkeypatch, tmp_path / "3", backend="faster_whisper", local=2, email="p3@example.com")
    assert local["pendant"] is True and local["fils"] == ["analyse-a-part"]
    assert json.dumps(local["moments"], sort_keys=True) == json.dumps(seule["moments"], sort_keys=True)


@sans_ffmpeg
def test_sans_moments_de_parole_rien_ne_part_en_avance(env, monkeypatch, tmp_path):
    from voilaclip import db, services, worker
    from voilaclip.media import parole
    from voilaclip.models import Source
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, transcribe_backend="faster_whisper", moments_parole=False, analyse_parallele=2,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=False, ocr_enabled=False,
              face_emotion=False, voice_emotion=False)
    monkeypatch.setattr(parole, "en_fond", lambda *a, **k: pytest.fail("transcription entière lancée"))
    monkeypatch.setattr(transcribe, "transcribe", lambda path, language=None: [])
    with db.session() as s:
        compte = services.login_user(s, email="sans@example.com", name="Sans").account_id
        source_id = services.create_local_source(s, compte, video).id
    while worker.run_one("essai", ["ingest", "analyze"]):
        pass
    with db.session() as s:
        src = s.get(Source, source_id)
        assert src.error == "" and src.analysis["parole"] == {"active": False}


def _morceaux_de_20_s(monkeypatch):
    """Morceaux de 20 s au lieu de 10 min. `parole.MORCEAU` ne suffit pas : c'est la valeur par défaut de
    `parole.morceaux`, lue une fois pour toutes à sa définition."""
    from voilaclip.media import parole
    vrai = parole.morceaux
    monkeypatch.setattr(parole, "morceaux", lambda duree, *a, **k: vrai(duree, 20.0))


@sans_ffmpeg
def test_une_analyse_en_echec_arrete_la_transcription_entiere(env, monkeypatch, tmp_path):
    """L'image fait échouer l'analyse pendant que la transcription entière tourne : les morceaux pas encore partis
    ne partent pas (le nouvel essai la refera), et l'erreur de l'image remonte."""
    from voilaclip import db, pipeline, services, worker
    from voilaclip.media import parole, vision
    from voilaclip.models import Source
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, transcribe_backend="faster_whisper", moments_parole=True, analyse_parallele=2,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=False, ocr_enabled=False,
              face_emotion=False, voice_emotion=False)
    _morceaux_de_20_s(monkeypatch)                                # 72 s : quatre morceaux
    assert len(parole.morceaux(72.0)) == 4
    commencee, suite, faits = threading.Event(), threading.Event(), []

    def lente(path, language=None):
        faits.append(path)
        commencee.set()
        suite.wait(30)
        return []

    def image_en_panne(path, info, samples=16):
        assert commencee.wait(30)
        raise RuntimeError("image illisible")
    monkeypatch.setattr(transcribe, "transcribe", lente)
    monkeypatch.setattr(vision, "find_webcam", image_en_panne)
    with db.session() as s:
        compte = services.login_user(s, email="echec@example.com", name="Échec").account_id
        source_id = services.create_local_source(s, compte, video).id
    assert worker.run_one("essai", ["ingest"])
    try:
        with pytest.raises(RuntimeError, match="image illisible"):
            pipeline.analyze({"source_id": source_id})
    finally:
        suite.set()
        for fil in [f for f in threading.enumerate() if f.name == "analyse-a-part"]:
            fil.join(30)
    assert len(faits) == 1                                         # les trois autres morceaux ne sont pas partis
    with db.session() as s:
        assert s.get(Source, source_id).status == "analyzing"


@sans_ffmpeg
def test_une_analyse_en_echec_apres_l_image_arrete_aussi_la_transcription(env, monkeypatch, tmp_path):
    """Relecture du 21/11/2026 : l'arrêt ne couvrait que la webcam et l'image. Une erreur plus loin (base qui hoquette,
    classement, compilations…) laissait la transcription entière continuer en même temps que le nouvel essai, sur le
    même modèle et les mêmes fichiers. Elle s'arrête quelle que soit l'étape qui échoue."""
    from voilaclip import db, pipeline, services, worker
    from voilaclip.media import parole, scoring
    video, _ = _video(tmp_path)
    _reglages(monkeypatch, transcribe_backend="faster_whisper", moments_parole=True, analyse_parallele=2,
              llm_base_url="https://gw.example/v1", llm_api_key="k", semantic_judge=False, ocr_enabled=False,
              face_emotion=False, voice_emotion=False)
    _morceaux_de_20_s(monkeypatch)                                # 72 s : quatre morceaux
    assert len(parole.morceaux(72.0)) == 4
    commencee, suite, faits = threading.Event(), threading.Event(), []

    def lente(path, language=None):
        faits.append(path)
        commencee.set()
        suite.wait(30)
        return []

    def classement_en_panne(*a, **k):
        assert commencee.wait(30)
        raise RuntimeError("classement en panne")
    monkeypatch.setattr(transcribe, "transcribe", lente)
    with db.session() as s:
        compte = services.login_user(s, email="echec2@example.com", name="Échec").account_id
        source_id = services.create_local_source(s, compte, video).id
    assert worker.run_one("essai", ["ingest"])
    monkeypatch.setattr(scoring, "combine", classement_en_panne)
    try:
        with pytest.raises(RuntimeError, match="classement en panne"):
            pipeline.analyze({"source_id": source_id})
    finally:
        suite.set()
        for fil in [f for f in threading.enumerate() if f.name == "analyse-a-part"]:
            fil.join(30)
    assert len(faits) == 1                                         # les trois autres morceaux ne sont pas partis


def test_chaque_transcription_entiere_a_ses_propres_fichiers(env, monkeypatch, tmp_path):
    """Le morceau en cours d'une analyse en échec et celui du nouvel essai (même processus, même dossier) n'écrivent ni
    n'effacent le même WAV : un nom par appel."""
    import numpy as np

    from voilaclip.media import parole
    _reglages(monkeypatch, transcribe_backend="faster_whisper")
    vus = []

    def note(path, language=None):
        vus.append(path)
        assert path.exists()
        return []
    monkeypatch.setattr(transcribe, "transcribe", note)
    _morceaux_de_20_s(monkeypatch)
    pcm = np.zeros(16000 * 50, dtype=np.int16)
    for _ in range(2):
        parole.transcrire_tout(pcm, 50.0, "fr", tmp_path / "parole")
    assert len(vus) == 6 and len({p.name for p in vus}) == 6     # trois morceaux, deux appels
    assert {p.name.split("-")[1] for p in vus} == {"0", "1", "2"}
    assert not list((tmp_path / "parole").iterdir())               # chacun efface les siens


def test_le_modele_n_entre_pas_dans_l_image_et_le_mode_d_emploi_le_dit():
    from pathlib import Path
    racine = Path(__file__).resolve().parent.parent
    image = (racine / "Dockerfile").read_text(encoding="utf-8") + (
        racine / "scripts" / "telecharger_modeles.py").read_text(encoding="utf-8")
    assert "whisper" not in image.lower() and "huggingface.co/dropbox-dash" not in image
    # Les paquets (≈ 310 Mo) : dans l'image de la machine de calcul seulement, jamais dans celle du site (relecture du
    # 21/11/2026 : le disque du serveur de l'application est plein, et le site transcrit par la passerelle).
    def lignes(nom: str) -> list[str]:
        return (racine / nom).read_text(encoding="utf-8").splitlines()
    assert not any("whisper" in ligne.lower() or "ctranslate2" in ligne for ligne in lignes("requirements.txt"))
    assert {"faster-whisper==1.2.1", "ctranslate2==4.9.0"} <= set(lignes("requirements-calcul.txt"))
    assert "-r requirements-calcul.txt" in lignes("requirements-dev.txt")
    dockerfile = lignes("Dockerfile")
    assert "ARG TRANSCRIPTION_LOCALE=0" in dockerfile and "COPY requirements-calcul.txt ." in dockerfile
    debut = dockerfile.index("ARG TRANSCRIPTION_LOCALE=0")
    assert dockerfile[debut + 1].startswith('RUN if [ "$TRANSCRIPTION_LOCALE" = "1" ]; then')
    assert "-r requirements-calcul.txt" in dockerfile[debut + 2]          # installé sous la condition seulement
    superviseur = (racine / "infra" / "calcul" / "superviseur.sh").read_text(encoding="utf-8")
    assert "--build-arg TRANSCRIPTION_LOCALE=1" in superviseur
    mode_d_emploi = (racine / "infra" / "calcul" / "README.md").read_text(encoding="utf-8")
    for ligne in ("TRANSCRIBE_BACKEND=faster_whisper", "WHISPER_LOCAL_MODEL=large-v3-turbo", "WHISPER_THREADS=8"):
        assert f"\n{ligne}\n" in mode_d_emploi, ligne
    assert "TRANSCRIPTION_LOCALE=1" in mode_d_emploi and "WHISPER_REPLI_PASSERELLE=0" in mode_d_emploi
    exemple = (racine / ".env.example").read_text(encoding="utf-8")
    assert all(f"\n{cle}=" in exemple for cle in ("WHISPER_MODELES_DIR", "WHISPER_THREADS", "WHISPER_BATCH",
                                                    "WHISPER_BEAM", "WHISPER_REPLI_PASSERELLE"))
