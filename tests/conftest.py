import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(VOILACLIP_ENV="test", TRANSCRIBE_BACKEND="none", OPENAI_BASE_URL="", OPENAI_API_KEY="",
                  TWITCH_CLIENT_ID="", TWITCH_CLIENT_SECRET="", GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="",
                  TWITCH_EVENTSUB_SECRET="secret-de-test", DEV_LOGIN="1", BASE_URL="http://testserver",
                  ANALYTICS_SRC="", CONTACT_BACKEND_URL="", ALT_HOSTS="", OPENPANEL_CLIENT_ID="",
                  OPENPANEL_API_URL="",
                  # Analyse : tout l'un après l'autre, dans le fil du test (les faux moteurs des tests gardent un
                  # état commun) ; tests/test_vitesse.py compare ce mode au travail à plusieurs.
                  ANALYSE_PARALLELE="1", PASSERELLE_PARALLELE="1")
# Direct depuis OBS (voilaclip/direct.py) : le secret du récepteur, que MediaMTX met dans l'adresse d'autorisation.
os.environ.update(LIVE_HOOK_SECRET="secret-du-recepteur-de-test-0123456789")
# Rangement des fichiers : « local » (défaut). VC_TESTS_STOCKAGE=objet passe toute la suite en rangement « objet »,
# sur le faux stockage en mémoire de tests/faux_s3.py (jamais un vrai bucket, même si S3_* est dans l'environnement).
STOCKAGE_DES_TESTS = "objet" if os.environ.get("VC_TESTS_STOCKAGE") == "objet" else "local"
os.environ.update(STOCKAGE=STOCKAGE_DES_TESTS, S3_REGION="fr-par",
                  **({"S3_ENDPOINT": "https://stockage.test", "S3_BUCKET": "faux-bucket", "S3_ACCESS_KEY": "faux",
                      "S3_SECRET_KEY": "faux"} if STOCKAGE_DES_TESTS == "objet" else
                     {"S3_ENDPOINT": "", "S3_BUCKET": "", "S3_ACCESS_KEY": "", "S3_SECRET_KEY": ""}))


@pytest.fixture(scope="session")
def base_modele(tmp_path_factory):
    """La base vide de chaque test, construite UNE fois (tables, colonnes, reprises de données) puis copiée.
    `db.init_db()` sur une base neuve coûte 1 à 2,5 s : multiplié par près de 600 tests, c'était l'essentiel
    des 10 à 19 minutes de la suite. Sur la copie, `init_db` ne trouve plus rien à faire (0,01 s)."""
    from voilaclip import config, db
    dossier = tmp_path_factory.mktemp("base-modele")
    avant = {cle: os.environ.get(cle) for cle in ("DATA_DIR", "DATABASE_URL")}
    os.environ.update(DATA_DIR=str(dossier / "data"), DATABASE_URL=f"sqlite:///{(dossier / 'modele.db').as_posix()}")
    try:
        config.reload_settings()
        db.reset_engine()
        db.init_db()
        db.reset_engine()          # connexions fermées : le fichier est complet, sans journal à côté
    finally:
        for cle, valeur in avant.items():
            if valeur is None:
                os.environ.pop(cle, None)
            else:
                os.environ[cle] = valeur
        config.reload_settings()
    return dossier / "modele.db"


@pytest.fixture()
def env(tmp_path, monkeypatch, base_modele):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    # Moments de parole (voilaclip/media/parole.py) coupés par défaut : les tests qui simulent la passerelle
    # attendent ses seuls appels d'avant ; tests/test_parole.py les rallume.
    monkeypatch.setenv("MOMENTS_PAROLE", "0")
    # Intensité de la voix sans modèle (media/audio.py) coupée de même : les tests d'analyse simulent l'ancienne
    # lecture de la voix (expressions.voice_window) ; tests/test_prosodie.py la rallume.
    monkeypatch.setenv("VOIX_PROSODIE", "0")
    # Planche (voilaclip/media/planche.py) coupée de même : les tests qui simulent la passerelle attendent ses seuls
    # appels d'avant ; tests/test_planche.py la rallume.
    monkeypatch.setenv("PLANCHE", "0")
    # Repli de la transcription locale sur la passerelle (media/transcribe.py) coupé de même : un test du moteur local
    # en panne ne compte que ses propres appels ; tests/test_transcription_locale.py le rallume.
    monkeypatch.setenv("WHISPER_REPLI_PASSERELLE", "0")
    shutil.copyfile(base_modele, tmp_path / "test.db")
    from voilaclip import audience, config, contact, db
    config.reload_settings()
    db.reset_engine()
    db.init_db()
    contact.DEBIT.vider()    # limitation de débit du formulaire et du relais de mesure : par test
    audience.DEBIT.vider()
    if STOCKAGE_DES_TESTS == "objet":
        from faux_s3 import FauxS3

        from voilaclip import storage
        storage.installer_client(FauxS3(), "faux-bucket")
    yield tmp_path
    db.reset_engine()


@pytest.fixture(autouse=True)
def _langue_de_page_oubliee():
    """La langue de la page en cours de rendu (voilaclip/web/langue.py) ne passe pas d'un test au suivant :
    un gabarit rendu directement dans le fil du test y laisserait la sienne."""
    langue = sys.modules.get("voilaclip.web.langue")
    if langue is not None:
        langue._page_lang.set(None)
    yield


@pytest.fixture(autouse=True)
def _aucune_lecture_de_dates(monkeypatch):
    """La date du live d'une vidéo se lit dans ses métadonnées publiques (yt-dlp) : jamais dans un test. Le
    rattrapage (`dates.rattraper`) et la datation des listes (`chaines.tache_dater`) passent par
    `dates.lire_metadonnees` : un test qui en a besoin pose sa fausse lecture à la place de celle-ci."""
    from voilaclip import dates

    def interdite(url: str) -> dict:
        raise RuntimeError("aucune lecture de métadonnées dans les tests")
    monkeypatch.setattr(dates, "lire_metadonnees", interdite)


@pytest.fixture()
def client(env):
    from fastapi.testclient import TestClient
    from voilaclip.web.app import create_app
    with TestClient(create_app(), base_url="http://testserver") as c:
        c.headers.update({"Origin": "http://testserver"})
        yield c


def _recepteur() -> dict:
    import base64
    jeton = base64.b64encode(f"mediamtx:{os.environ['LIVE_HOOK_SECRET']}".encode()).decode()
    return {"Authorization": f"Basic {jeton}"}


# L'en-tête de MediaMTX (« http://mediamtx:<secret>@… ») : `client.post("/api/live/auth", headers=RECEPTEUR, …)`.
RECEPTEUR = _recepteur()


def login(client, name="Streamer A"):
    r = client.post("/auth/dev", data={"name": name}, follow_redirects=False)
    assert r.status_code == 303
    return r


def post_valide(s, short_id, reseau, **champs):
    """Le post du short pour ce réseau, relu et validé comme le ferait le streamer (accords et choix TikTok
    donnés) : seul un post validé part. `champs` : corrections à y porter avant (`posts.apply_edit`)."""
    from voilaclip import posts
    from voilaclip.models import Short

    post = posts.ensure(s, s.get(Short, short_id), [reseau], gateway=False)[0]
    if reseau == "tiktok":
        champs = {**champs, "options": {**champs.get("options", {}), "tiktok": {
            "allow_comment": True, "allow_duet": True, "allow_stitch": True,
            "content_preview_confirmed": True, "express_consent_given": True}}}
    if champs:
        posts.apply_edit(s, post, **champs)
    ecarts = posts.validate(s, post)
    assert not ecarts, ecarts
    return post
