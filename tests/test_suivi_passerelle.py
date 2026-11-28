"""Suivi des appels de modèle (Langfuse, par la passerelle) : chaque appel porte `user` (l'espace, jamais une
personne) et `metadata` (session = la vidéo, trace = la tâche du worker, nom de l'appel, étiquettes), dans une
tâche comme hors d'elle ; une panne du suivi ne fait jamais échouer un appel. Transports simulés : aucun réseau."""
import dataclasses
import json
import re
import wave
from types import SimpleNamespace

import httpx
import numpy as np

from voilaclip import mesure

REPONSE = {"emotion": "joie", "intensite": 0.5, "hooks": ["OUI"]}


class Passerelle:
    """Fausse passerelle : garde, pour chaque appel, l'adresse et les champs de suivi qu'il portait."""

    def __init__(self):
        self.appels = []

    def __call__(self, request):
        corps = request.read()
        if request.url.path.endswith("/audio/transcriptions"):
            champs = dict(re.findall(rb'name="(user|metadata)"\r\n\r\n(.*?)\r\n--', corps, re.DOTALL))
            user = champs.get(b"user", b"").decode() or None
            metadata = json.loads(champs[b"metadata"]) if b"metadata" in champs else None
            self.appels.append({"chemin": "transcription", "user": user, "metadata": metadata,
                                "modele": b'name="model"' in corps})
            return httpx.Response(200, json={"words": [{"word": "salut", "start": 0.1, "end": 0.4}]})
        donnees = json.loads(corps)
        self.appels.append({"chemin": "chat", "user": donnees.get("user"), "metadata": donnees.get("metadata"),
                            "temperature": "temperature" in donnees,
                            "no_log": any(k in donnees for k in ("no-log", "no_log"))})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPONSE)}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def _passerelle(monkeypatch) -> Passerelle:
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, llm_base_url="https://gw.example/v1", llm_api_key="k", passerelle_parallele=3))
    passerelle = Passerelle()
    client = httpx.Client(transport=httpx.MockTransport(passerelle))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))
    return passerelle


def _wav(tmp_path):
    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)
    return wav


def _tous_les_appels(tmp_path, short_id=""):
    """Chaque appel de modèle de VoilaClip, une fois : juge (dans un fil de la passerelle), transcription, textes,
    posts, blog. Rend les noms d'appel attendus, dans l'ordre."""
    from voilaclip import blog, copywriter
    from voilaclip.media import expressions, parallele, transcribe
    image = np.zeros((36, 64, 3), np.uint8)
    assert parallele.passerelle(expressions.juge, "Fortnite", "bon", [], [image]).result()["source"] == "modele"
    assert transcribe.gateway_payload(_wav(tmp_path))["words"]
    assert copywriter.generate("fortnite", ["death"], "bon", seed=short_id)["generated_by"] == "ia"
    brief = copywriter.Brief(game_key="fortnite", labels=["death"], transcript="bon", seed=short_id)
    assert "youtube" in copywriter.write_posts(brief, ["youtube"])
    assert json.loads(blog._demander([{"role": "user", "content": "écris"}]))["emotion"] == "joie"
    return ["juge", "transcription", "textes", "posts", "blog"]


# ---------------------------------------------------------------- la fonction

def test_hors_d_une_tache_l_espace_est_le_site_et_la_session_le_jour():
    from voilaclip.models import now
    jour = now().date().isoformat()
    assert mesure.suivi_passerelle("juge") == {"user": "voilaclip:site", "metadata": {
        "session_id": f"voilaclip:juge:{jour}", "trace_user_id": "voilaclip:site", "generation_name": "juge",
        "tags": ["voilaclip"]}}
    # Les identifiants donnés : l'espace, puis la vidéo, sinon le short.
    suivi = mesure.suivi_passerelle("posts", account_id="a1b2", short_id="c3d4")
    assert suivi["user"] == "voilaclip:a1b2" and suivi["metadata"]["trace_user_id"] == "voilaclip:a1b2"
    assert suivi["metadata"]["session_id"] == "voilaclip:c3d4" and "trace_id" not in suivi["metadata"]
    assert mesure.suivi_passerelle("posts", source_id="e5f6", short_id="c3d4")["metadata"]["session_id"] == "voilaclip:e5f6"
    # Pour un formulaire (transcription) : « metadata » est un texte JSON, « user » un champ simple.
    formulaire = mesure.suivi_passerelle("transcription", account_id="a1b2", formulaire=True)
    assert formulaire["user"] == "voilaclip:a1b2" and json.loads(formulaire["metadata"])["generation_name"] == "transcription"


def test_dans_une_tache_la_trace_est_la_tache_et_la_session_la_video():
    job = SimpleNamespace(id="9f8e7d", kind="analyze", account_id="acc42", payload={"source_id": "src7"})
    suivi = mesure.debut_tache(job)
    try:
        assert mesure.suivi_passerelle("juge") == {"user": "voilaclip:acc42", "metadata": {
            "session_id": "voilaclip:src7", "trace_user_id": "voilaclip:acc42", "generation_name": "juge",
            "tags": ["voilaclip", "analyze"], "trace_id": "voilaclip:src7:analyze:9f8e7d"}}
        # Un short donné en plus ne remplace pas la vidéo de la tâche.
        assert mesure.suivi_passerelle("textes", short_id="sh1")["metadata"]["session_id"] == "voilaclip:src7"
    finally:
        mesure.abandon_tache(suivi)
    assert mesure.suivi_passerelle("juge")["user"] == "voilaclip:site"          # la tâche finie, plus rien d'elle


def test_rien_qui_designe_une_personne_n_entre_dans_le_suivi():
    for valeur in ("jeremy@example.com", "Jérémy Sukoplay", "SuKoPlay !", "a" * 80, "", None, 42, ["x"]):
        suivi = mesure.suivi_passerelle("juge", account_id=valeur, source_id=valeur, short_id=valeur)
        assert suivi["user"] == "voilaclip:site", valeur
        assert suivi["metadata"]["session_id"].startswith("voilaclip:juge:"), valeur
    job = SimpleNamespace(id="j1", kind="Tâche à moi", account_id="moi@example.com", payload={"source_id": "x y"})
    jeton = mesure.debut_tache(job)
    try:
        suivi = mesure.suivi_passerelle("nom de l'appel")
        assert suivi["user"] == "voilaclip:site" and suivi["metadata"]["tags"] == ["voilaclip"]
        assert suivi["metadata"]["generation_name"] == "appel" and "trace_id" not in suivi["metadata"]
        assert "@" not in json.dumps(suivi)
    finally:
        mesure.abandon_tache(jeton)


def test_une_panne_du_suivi_rend_un_suivi_vide(monkeypatch):
    class Cassee:
        def get(self):
            raise RuntimeError("contexte cassé")
    monkeypatch.setattr(mesure, "_tache", Cassee())
    assert mesure.suivi_passerelle("juge") == {}


# ---------------------------------------------------------------- chaque appel le porte

def test_chaque_appel_porte_le_suivi_hors_d_une_tache(env, monkeypatch, tmp_path):
    from voilaclip.models import now
    passerelle = _passerelle(monkeypatch)
    noms = _tous_les_appels(tmp_path, short_id="0a1b2c")
    jour = now().date().isoformat()
    assert [a["metadata"]["generation_name"] for a in passerelle.appels] == noms
    assert [a["chemin"] for a in passerelle.appels] == ["chat", "transcription", "chat", "chat", "chat"]
    for appel in passerelle.appels:
        meta = appel["metadata"]
        assert appel["user"] == "voilaclip:site" and meta["trace_user_id"] == "voilaclip:site", appel
        assert meta["tags"] == ["voilaclip"] and "trace_id" not in meta, appel
        attendu = "voilaclip:0a1b2c" if meta["generation_name"] in ("textes", "posts") \
            else f"voilaclip:{meta['generation_name']}:{jour}"
        assert meta["session_id"] == attendu, appel
        assert not appel.get("temperature"), appel                  # règle maison : jamais de température


def test_chaque_appel_d_une_tache_porte_l_espace_la_video_et_la_tache(env, monkeypatch, tmp_path):
    from test_posts import make_short

    from voilaclip import db, jobs, pipeline, worker
    from voilaclip.models import Account, Job
    passerelle = _passerelle(monkeypatch)
    faits = []
    monkeypatch.setitem(pipeline.HANDLERS, "essai_suivi",
                        lambda payload: faits.append(_tous_les_appels(tmp_path, short_id=payload["short_id"])))
    with db.session() as s:
        sh = make_short(s, name="Jeremy")
        account = s.get(Account, sh.account_id)
        account.name = "Jérémy Sukoplay"
        acc, source_id, short_id = sh.account_id, sh.source_id, sh.id
        job_id = jobs.enqueue(s, "essai_suivi", {"short_id": short_id}, account_id=acc).id
    assert worker.run_one("w", ["essai_suivi"])
    with db.session() as s:
        assert s.get(Job, job_id).status == "done"
    assert faits and [a["metadata"]["generation_name"] for a in passerelle.appels] == faits[0]
    for appel in passerelle.appels:
        assert appel["user"] == f"voilaclip:{acc}", appel
        masque = {"mask_input": True} if appel["metadata"]["generation_name"] in ("juge", "planche") else {}
        assert appel["metadata"] == {"session_id": f"voilaclip:{source_id}", "trace_user_id": f"voilaclip:{acc}",
                                     "generation_name": appel["metadata"]["generation_name"],
                                     "tags": ["voilaclip", "essai_suivi"],
                                     "trace_id": f"voilaclip:{source_id}:essai_suivi:{job_id}", **masque}, appel
        vu = json.dumps([appel["user"], appel["metadata"]], ensure_ascii=False).lower()
        assert "@" not in vu and "jeremy" not in vu and "jérémy" not in vu and "sukoplay" not in vu, vu


def test_une_panne_du_suivi_ne_fait_jamais_echouer_un_appel(env, monkeypatch, tmp_path):
    passerelle = _passerelle(monkeypatch)

    def panne(*args, **kwargs):
        raise RuntimeError("suivi en panne")
    monkeypatch.setattr(mesure, "suivi_passerelle", panne)
    noms = _tous_les_appels(tmp_path, short_id="0a1b2c")               # chaque appel réussit, sans suivi
    assert len(passerelle.appels) == len(noms)
    assert all(appel["user"] is None and appel["metadata"] is None for appel in passerelle.appels)


# ---------------------------------------------------------------- entrée masquée des appels qui envoient des images

def test_seuls_le_juge_et_la_planche_masquent_leur_entree(env, monkeypatch, tmp_path):
    """Défense en profondeur (21/11/2026) : le juge et la planche, qui envoient des IMAGES du live, demandent à la
    passerelle de ne pas journaliser leur entrée (`metadata.mask_input`) ; aucun autre appel ne le demande, et aucun
    ne demande « no-log » (qui couperait aussi le relevé des dépenses)."""
    from voilaclip.media import planche
    passerelle = _passerelle(monkeypatch)
    noms = _tous_les_appels(tmp_path, short_id="0a1b2c")
    assert planche._demander(b"jpeg-planche", "Planche de 16 images", "fr")[0] == REPONSE
    assert [a["metadata"]["generation_name"] for a in passerelle.appels] == [*noms, "planche"]
    for appel in passerelle.appels:
        meta = appel["metadata"]
        avec_images = meta["generation_name"] in ("juge", "planche")
        assert meta.get("mask_input") is (True if avec_images else None), appel
        assert not appel.get("no_log") and "no-log" not in meta and "no_log" not in meta, appel
    assert mesure.suivi_passerelle("juge", masquer_entree=True)["metadata"]["mask_input"] is True
    assert "mask_input" not in mesure.suivi_passerelle("juge")["metadata"]


def test_une_panne_du_suivi_n_empeche_ni_le_juge_ni_la_planche(env, monkeypatch, tmp_path):
    from voilaclip.media import expressions, parallele, planche
    passerelle = _passerelle(monkeypatch)

    def panne(*args, **kwargs):
        raise RuntimeError("suivi en panne")
    monkeypatch.setattr(mesure, "suivi_passerelle", panne)
    image = np.zeros((36, 64, 3), np.uint8)
    assert parallele.passerelle(expressions.juge, "Fortnite", "bon", [], [image]).result()["source"] == "modele"
    assert planche._demander(b"jpeg-planche", "Planche de 16 images", "fr")[0] == REPONSE
    assert len(passerelle.appels) == 2
    assert all(appel["metadata"] is None and appel["user"] is None for appel in passerelle.appels)
