"""Durcissement de l'arrière-plan : tâches périodiques, ré-analyse, messages, débit, jetons, provenance."""
from __future__ import annotations

from datetime import timedelta

from conftest import post_valide

# ---------------------------------------------------------------- tâches périodiques


def _taches(kind: str | None = None) -> list:
    from voilaclip import db
    from voilaclip.models import Job

    with db.session() as s:
        q = s.query(Job)
        return q.filter(Job.kind == kind).all() if kind else q.all()


def _terminer(il_y_a: timedelta = timedelta(0), statut: str = "done") -> None:
    """Toutes les tâches en attente ont tourné, et fini il y a `il_y_a` (comme `jobs.finish` ou `jobs.fail`)."""
    from sqlalchemy import update

    from voilaclip import db
    from voilaclip.models import Job, now

    with db.session() as s:
        s.execute(update(Job).where(Job.status.in_(("queued", "running")))
                  .values(status=statut, finished_at=now() - il_y_a, dedup_key=None))


def _vieillir(duree: timedelta) -> None:
    """Le dernier passage de chaque tâche date de `duree`."""
    from sqlalchemy import update

    from voilaclip import db
    from voilaclip.models import Job, now

    with db.session() as s:
        s.execute(update(Job).values(finished_at=now() - duree))


def test_chaque_tache_periodique_tient_sa_periode(env):
    from voilaclip import worker

    worker.schedule_housekeeping()
    assert sorted(j.kind for j in _taches()) == ["blog", "calcul_veille", "chaines_auto", "dates", "direct_veille",
                                                 "indexnow", "prospection", "purge", "rappels_essai", "refresh_stats",
                                                 "snapshots"]
    worker.schedule_housekeeping()                       # déjà en file : rien de plus
    assert len(_taches()) == 11
    _terminer()
    for _ in range(6):                                   # le worker repasse toutes les 10 minutes pendant 1 h
        worker.schedule_housekeeping()
    assert len(_taches()) == 11                          # avant : autant de tâches de plus à chaque passage
    _vieillir(timedelta(minutes=61))                     # une heure a passé depuis le dernier passage
    worker.schedule_housekeeping()
    assert len(_taches("purge")) == 2 and len(_taches("refresh_stats")) == 2
    assert len(_taches("snapshots")) == 1                # le relevé des abonnés reste quotidien
    _terminer(timedelta(minutes=5), statut="failed")     # un passage en échec compte aussi : pas de reprise en boucle
    worker.schedule_housekeeping()
    assert len(_taches("purge")) == 2 and len(_taches("refresh_stats")) == 2
    _vieillir(timedelta(hours=25))
    worker.schedule_housekeeping()
    assert len(_taches("snapshots")) == 2


# ---------------------------------------------------------------- ré-analyse

def test_une_reanalyse_ne_detruit_ni_short_valide_programme_ou_publie_ni_son_moment(env, monkeypatch):
    import pytest

    from voilaclip import db, pipeline, services
    from voilaclip.models import Moment, Publication, Short, Source, now

    with db.session() as s:
        acc = services.login_user(s, email="re@example.com", name="Re").account_id
        conn = services.upsert_connection(s, acc, "youtube", "UC1", "Chaîne", {})
        src = Source(account_id=acc, kind="upload", status="ready", duration=3600, file_path="comptes/x/source.mp4")
        s.add(src)
        s.flush()
        ids = {}
        # (nom, statut du short, statut de sa publication) — tous sur des moments encore « proposed », comme les
        # laisse la publication automatique (elle valide le short sans passer par l'écran de validation).
        for i, (nom, statut, publication) in enumerate([
                ("a_valider", "ready", None), ("montage_rate", "failed", None), ("valide", "approved", None),
                ("programme", "scheduled", "scheduled"), ("en_cours", "publishing", "uploading"),
                ("publie", "published", "published"), ("publication_ratee", "failed", "failed")]):
            m = Moment(account_id=acc, source_id=src.id, start=100.0 * i, end=100.0 * i + 30, peak=100.0 * i + 10)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status=statut, title=nom)
            s.add(sh)
            s.flush()
            pub = None
            if publication:
                pub = Publication(account_id=acc, short_id=sh.id, connection_id=conn.id, provider="youtube",
                                  status=publication, published_at=now() if publication == "published" else None)
                s.add(pub)
                s.flush()
            ids[nom] = (m.id, sh.id, pub.id if pub else None)
        source_id = src.id

    class Arret(Exception):
        pass

    def stop(path):   # l'analyse s'arrête juste après avoir fait le ménage des anciennes propositions
        raise Arret()
    monkeypatch.setattr(pipeline.ffmpeg, "probe", stop)
    with pytest.raises(Arret):
        pipeline.analyze({"source_id": source_id})
    with db.session() as s:
        for nom, (moment, short, pub) in ids.items():
            garde = nom not in ("a_valider", "montage_rate")
            assert (s.get(Moment, moment) is not None) == garde, nom
            assert (s.get(Short, short) is not None) == garde, nom
            if pub:
                assert s.get(Publication, pub) is not None, nom
        assert s.query(Publication).count() == 4
    # L'analyse ne repropose pas de doublon d'un moment gardé.
    with db.session() as s:
        assert sorted(services.clear_proposals(s, source_id)) == [210.0, 310.0, 410.0, 510.0, 610.0]


# ---------------------------------------------------------------- messages d'erreur

# Ce qu'un fournisseur répond, tel quel : rien de tout cela ne doit arriver à l'écran.
BRUT = "Error code: 500 - {'error': 'upstream openai gpt-5.6-luna whisper', 'provider': 'Stripe Zernio Helix'}"
MOTS_BRUTS = ("error code", "openai", "gpt-5", "whisper", "stripe", "zernio", "helix", "upstream", "googleapis")


def _neutre(texte: str) -> bool:
    return bool(texte.strip()) and not [m for m in MOTS_BRUTS if m in texte.lower()]


def test_un_echec_de_traitement_ne_montre_pas_l_erreur_brute(env, monkeypatch):
    from voilaclip import db, jobs, pipeline, services, worker
    from voilaclip.models import Moment, Short, Source

    def casse(payload):
        raise RuntimeError(BRUT)

    def refuse(payload):
        raise jobs.Permanent("vidéo trop courte (3 s, minimum 20 s)")
    with db.session() as s:
        acc = services.login_user(s, email="err@example.com", name="Err").account_id
        sources = [Source(account_id=acc, kind="upload", status="queued", duration=100, file_path="x") for _ in range(3)]
        s.add_all(sources)
        s.flush()
        m = Moment(account_id=acc, source_id=sources[2].id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=sources[2].id, moment_id=m.id)
        s.add(sh)
        s.flush()
        ids = [x.id for x in sources]
        short_id = sh.id
        jobs.enqueue(s, "analyze", {"source_id": ids[0]}, max_attempts=1)
        jobs.enqueue(s, "ingest", {"source_id": ids[1]}, max_attempts=1)
        jobs.enqueue(s, "render", {"short_id": short_id}, max_attempts=1)
    monkeypatch.setitem(pipeline.HANDLERS, "analyze", casse)
    monkeypatch.setitem(pipeline.HANDLERS, "render", casse)
    monkeypatch.setitem(pipeline.HANDLERS, "ingest", refuse)
    while worker.run_one("w"):
        pass
    with db.session() as s:
        analysee, refusee, short = s.get(Source, ids[0]), s.get(Source, ids[1]), s.get(Short, short_id)
        assert analysee.status == "failed" and _neutre(analysee.error), analysee.error
        assert short.status == "failed" and _neutre(short.error), short.error
        # Nos propres refus, écrits pour le streamer, restent dits tels quels.
        assert refusee.error == "vidéo trop courte (3 s, minimum 20 s)"


def test_une_erreur_de_paiement_reste_neutre(client, monkeypatch):
    import httpx
    from conftest import login

    from voilaclip import billing, config

    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_x")
    config.reload_settings()
    login(client, "Payeur")
    reponses = [httpx.Response(400, text='{"error": {"message": "No such price: price_x", "doc_url": "stripe.com"}}',
                               request=httpx.Request("POST", "https://api.stripe.com/v1/checkout/sessions"))]

    def post(url, **kw):
        if reponses:
            return reponses.pop()
        raise httpx.ConnectTimeout("api.stripe.com")
    monkeypatch.setattr(billing.httpx, "post", post)
    for _ in range(2):   # refus de l'API, puis délai dépassé
        r = client.post("/app/abonnement/pro", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/app/abonnement"
        page = client.get("/app/abonnement").text
        assert "No such price" not in page and "api.stripe.com" not in page and "doc_url" not in page
        assert "réessaie dans quelques minutes" in page


def test_les_retours_de_connexion_en_panne_restent_neutres(client, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    import httpx
    from conftest import login

    from voilaclip import config
    from voilaclip.integrations import google, twitch

    for cle in ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.setenv(cle, "x")
    # La connexion Google a son propre client (lot « comptes ») ; la sonde de l'adresse de retour est simulée.
    monkeypatch.setenv("GOOGLE_LOGIN_CLIENT_ID", "connexion")
    monkeypatch.setenv("GOOGLE_LOGIN_CLIENT_SECRET", "y")
    config.reload_settings()
    monkeypatch.setattr(google, "login_ready", lambda wait=1.0: True)

    def twitch_refuse(code):
        raise twitch.TwitchError("échange du code refusé (400)")

    def google_refuse(code, verifier):
        raise google.GoogleError("échange du code refusé (400)")
    monkeypatch.setattr(twitch, "exchange_code", twitch_refuse)
    monkeypatch.setattr(google, "login_exchange", google_refuse)
    for depart, retour in (("/auth/twitch", "/auth/twitch/callback"), ("/auth/google", "/auth/google/callback")):
        etat = parse_qs(urlparse(client.get(depart, follow_redirects=False).headers["location"]).query)["state"][0]
        r = client.get(f"{retour}?code=c&state={etat}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/connexion", depart
        assert "(400)" not in client.get("/connexion").text

    # Liaison de la chaîne YouTube : l'API répond une erreur brute.
    login(client, "Relieur")
    monkeypatch.setattr(google, "exchange_code", lambda code: {"access_token": "t", "expires_in": 3600})
    monkeypatch.setattr(google, "userinfo", lambda token: {"sub": "g1", "email": "r@example.com"})

    def chaine_en_panne(token):
        raise httpx.HTTPStatusError("403 quotaExceeded for url https://www.googleapis.com/youtube/v3/channels",
                                    request=httpx.Request("GET", "https://www.googleapis.com"),
                                    response=httpx.Response(403))
    monkeypatch.setattr(google, "my_channel", chaine_en_panne)
    assert client.get("/auth/google?but=youtube", follow_redirects=False).headers["location"] == "/auth/youtube"
    etat = parse_qs(urlparse(client.get("/auth/youtube", follow_redirects=False).headers["location"])
                    .query)["state"][0]
    r = client.get(f"/auth/google/callback?code=c&state={etat}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/connexions"
    page = client.get("/app/connexions").text
    assert "googleapis" not in page and "quotaExceeded" not in page and "réessaie dans quelques minutes" in page


def test_import_par_lien_en_panne_message_neutre(env, monkeypatch):
    import pytest

    from voilaclip import db, services
    from voilaclip.integrations import twitch

    def helix_en_panne(vod_id):
        raise twitch.TwitchError("Helix /videos : 500 Internal Server Error")
    monkeypatch.setattr(twitch, "get_video", helix_en_panne)
    with db.session() as s:
        acc = services.login_user(s, email="imp@example.com", name="Imp").account_id
        services.upsert_connection(s, acc, "twitch", "42", "Chaîne", {})
        with pytest.raises(services.Refused) as refus:
            services.import_url(s, acc, "https://www.twitch.tv/videos/123456789")
        assert _neutre(str(refus.value)) and "500" not in str(refus.value)


def test_un_envoi_refuse_par_la_plateforme_reste_neutre(env, monkeypatch):
    import pytest

    from voilaclip import db, pipeline, services
    from voilaclip.integrations import google
    from voilaclip.models import Moment, Publication, Short, Source

    def refuse(token, video, meta):
        raise google.GoogleError('YouTube a refusé l\'envoi (403) : {"error": {"errors": [{"reason": "quotaExceeded"}]}}')
    monkeypatch.setattr(google, "upload", refuse)
    with db.session() as s:
        acc = services.login_user(s, email="yt@example.com", name="Yt").account_id
        services.upsert_connection(s, acc, "youtube", "UC9", "YT", {"access_token": "yt", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="T", video_path="v.mp4")
        s.add(sh)
        s.flush()
        services.approve(s, acc, sh.id)
        post_valide(s, sh.id, "youtube")
        pub_id = services.request_publication(s, acc, sh.id, "youtube", None).id
    with pytest.raises(google.GoogleError):
        pipeline.publish({"publication_id": pub_id})
    with db.session() as s:
        pub = s.get(Publication, pub_id)
        assert pub.status == "failed" and "quotaExceeded" not in pub.error and "403" not in pub.error
        assert pub.error == "La publication n'a pas pu partir : réessaie dans quelques minutes."


def test_une_publication_refusee_est_vraiment_notee_en_echec(env):
    # L'échec était écrit puis annulé par l'exception levée dans la même transaction.
    import pytest

    from voilaclip import db, jobs, pipeline, services
    from voilaclip.models import Moment, Publication, Short, Source

    with db.session() as s:
        acc = services.login_user(s, email="del@example.com", name="Del").account_id
        src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="scheduled", video_path="v.mp4")
        s.add(sh)
        s.flush()
        pub = Publication(account_id=acc, short_id=sh.id, connection_id=None, provider="youtube")
        s.add(pub)
        s.flush()
        pub_id, short_id = pub.id, sh.id
    with pytest.raises(jobs.Permanent):
        pipeline.publish({"publication_id": pub_id})
    with db.session() as s:
        assert s.get(Publication, pub_id).status == "failed" and s.get(Publication, pub_id).error
        assert s.get(Short, short_id).status == "failed"     # il peut être republié, il ne reste pas « programmé »


# ---------------------------------------------------------------- limitation de débit

def test_limitation_de_debit_sur_les_routes_exposees(client):
    essais = [
        # (méthode, chemin, plafond, réponse en JSON ?)
        ("POST", "/auth/dev", 40, False),              # connexion
        ("GET", "/auth/lien/cx_inconnu", 20, False),   # liens de connexion
        ("GET", "/invitation/inconnue", 20, False),    # invitations
        ("POST", "/contact", 8, False),                # formulaire de contact
        ("GET", "/l/inconnu", 120, False),             # redirections des liens suivis
        ("POST", "/api/markers", 120, True),           # API par jeton
    ]
    for methode, chemin, plafond, en_json in essais:
        codes = [client.request(methode, chemin, follow_redirects=False).status_code for _ in range(plafond)]
        assert 429 not in codes, (chemin, codes.index(429))
        r = client.request(methode, chemin, follow_redirects=False)
        assert r.status_code == 429, chemin
        assert int(r.headers["retry-after"]) >= 1 and "réessaie" in r.text
        assert r.headers["content-type"].startswith("application/json" if en_json else "text/plain")
        assert r.headers.get("x-content-type-options") == "nosniff"     # la réponse garde les en-têtes de sécurité
    # Le reste du site n'est pas limité, et un chemin limité n'en bloque pas un autre.
    assert {client.get("/tarifs").status_code for _ in range(150)} == {200}
    assert client.get("/sante").status_code == 200


def test_la_limite_ne_garde_aucune_adresse_et_borne_sa_memoire(monkeypatch):
    from voilaclip.web import limite

    compteurs = limite.Compteurs()
    regle = limite.Regle("essai", 3, 60, ("/x",))
    assert [compteurs.passe(regle, "203.0.113.7", at=float(t)) for t in range(4)] == [0, 0, 0, 57]
    assert compteurs.passe(regle, "203.0.113.8", at=3.0) == 0            # un autre visiteur n'est pas gêné
    assert compteurs.passe(regle, "203.0.113.7", at=61.0) == 0           # la fenêtre est passée
    etat = repr(vars(compteurs))
    assert "203.0.113" not in etat                                       # ni l'adresse, ni un morceau
    cle = compteurs.cle("203.0.113.7")
    assert cle == compteurs.cle("203.0.113.7") and cle != compteurs.cle("203.0.113.8")
    assert cle != limite.Compteurs().cle("203.0.113.7")                  # sel propre au processus : pas recalculable

    class Demain(limite.datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz) + timedelta(days=1)
    monkeypatch.setattr(limite, "datetime", Demain)
    assert compteurs.cle("203.0.113.7") != cle                           # le sel change chaque jour…
    assert compteurs._fenetres == {}                                     # …et les compteurs de la veille partent
    monkeypatch.setattr(limite, "MAX_ENTRIES", 100)
    for i in range(1000):
        compteurs.passe(regle, f"198.51.100.{i}", at=100.0 + i / 1000)
    assert len(compteurs._fenetres) <= 100


# ---------------------------------------------------------------- secrets affichés une seule fois

def _cookie_en_clair(client) -> str:
    """Ce que tout le monde peut lire dans le cookie de session (signé, pas chiffré)."""
    import base64

    brut = client.cookies.get("vc_session").split(".")[0]
    return base64.b64decode(brut + "=" * (-len(brut) % 4)).decode("utf-8", "replace")


def test_le_jeton_d_api_ne_transite_pas_en_clair_et_ne_s_affiche_qu_une_fois(client, monkeypatch):
    import re

    from conftest import login

    from voilaclip.web import appui

    login(client, "Jetons")
    assert client.post("/app/reglages/jeton", data={"label": "OBS"}, follow_redirects=False).status_code == 303
    assert "vck_" not in _cookie_en_clair(client)
    page = client.get("/app/reglages")
    jetons = set(re.findall(r"vck_[A-Za-z0-9_-]{20,}", page.text))
    assert len(jetons) == 1 and "no-store" in page.headers.get("cache-control", "")
    jeton = jetons.pop()
    assert jeton not in _cookie_en_clair(client) and "new_token" not in _cookie_en_clair(client)
    assert "vck_" not in client.get("/app/reglages").text              # une seule fois
    assert client.post("/api/markers", headers={"Authorization": f"Bearer {jeton}"}).status_code == 200

    # La clé de diffusion suit la même règle.
    client.post("/app/reglages/direct", follow_redirects=False)
    en_clair = _cookie_en_clair(client)
    page = client.get("/app/reglages").text
    cle = re.search(r"pass=([A-Za-z0-9_-]{16,})", page).group(1)
    assert cle not in en_clair and "pass=" not in client.get("/app/reglages").text

    # Jamais affiché : le secret en attente se périme en deux minutes au lieu de rester dans le navigateur.
    client.post("/app/reglages/jeton", data={"label": "Stream Deck"}, follow_redirects=False)
    plus_tard = appui.time.time() + 180
    monkeypatch.setattr(appui.time, "time", lambda: plus_tard)
    assert "vck_" not in client.get("/app/reglages").text


# ---------------------------------------------------------------- mots interdits : précis, mots entiers, six langues

def test_les_mots_interdits_sont_des_motifs_precis_dans_toutes_les_langues():
    from interdits import trouves

    # Textes légitimes d'un site traduit : aucun n'est une fuite.
    innocents = [
        ("es", "Publica tus mejores momentos bajo la luna llena de Elden Ring."),
        ("it", "Il torneo «Luna Park» riparte: clip pronte in pochi minuti."),
        ("it", "Mezza luna, luna di miele: i tuoi momenti migliori."),
        ("en", "The crowd whispers, then explodes: that is your clip."),
        ("en", "Twitch whispers are never read."),
        ("fr", 'src="/static/app.9fGPTq7x.js" data-id="a1gptx9" nonce="XlunaR4"'),
        ("de", "Lunar-Event: deine besten Momente als Shorts."),
        ("pt", "Os teus melhores momentos, prontos a publicar."),
        ("fr", "Tu peux opencvoir… non : « rapidocre » n'existe pas, « ffmpegasus » non plus."),
    ]
    for lang, texte in innocents:
        assert trouves(texte, lang) == [], (lang, texte)

    # Fuites réelles : toutes prises, quelle que soit la langue, la casse ou la ponctuation.
    fuites = [
        ("fr", "Propulsé par OpenAI."), ("en", "Powered by Open AI"), ("de", "Mit GPT-5 gebaut"),
        ("es", "Subtítulos con gpt-5.6-luna"), ("it", "Titoli scritti da ChatGPT."), ("pt", "Legendas: GPT4"),
        ("es", "Nuestro modelo Luna escribe los títulos"), ("it", "Il modello Luna 5.6"), ("es", "luna-5.6"),
        ("fr", "Les titres sont écrits par Luna."), ("en", "Titles by Luna"), ("de", "Luna schreibt die Titel"),
        ("pt", "Luna escreve os títulos"),
        ("en", "Transcribed with Whisper."), ("es", "whisper-large-v3"), ("fr", "transcription Whisper"),
        ("fr", "publié via Zernio"), ("en", "LiteLLM gateway"), ("it", "montato con FFmpeg"),
        ("de", "RapidOCR"), ("pt", "YuNet"), ("es", "OpenCV"), ("fr", "ZERNIO."), ("fr", "(zernio)"),
        ("fr", '<meta name="generator" content="ffmpeg">'),
    ]
    for lang, texte in fuites:
        assert trouves(texte, lang), (lang, texte)
    # Un motif de plus pour un cas particulier (les données de démonstration ne nomment pas le premier utilisateur).
    suko = {"suko": r"(?<![a-z0-9])suko"}
    assert trouves("La chaîne de Sukoplay", "fr", suko) == ["suko"] and trouves("Chaîne démo", "fr", suko) == []


def test_aucun_texte_traduit_ne_cite_un_fournisseur():
    import json
    from pathlib import Path

    from interdits import trouves

    def chaines(noeud, chemin=""):
        if isinstance(noeud, dict):
            for cle, valeur in noeud.items():
                yield from chaines(valeur, f"{chemin}.{cle}" if chemin else cle)
        elif isinstance(noeud, str):
            yield chemin, noeud

    dossier = Path(__file__).resolve().parent.parent / "voilaclip" / "web" / "locales"
    fichiers = sorted(dossier.glob("*.json"))
    assert {f.name.split(".")[0] for f in fichiers} >= {"fr", "en", "es", "de", "it", "pt"}
    for fichier in fichiers:
        lang = fichier.name.split(".")[0]
        for cle, texte in chaines(json.loads(fichier.read_text(encoding="utf-8"))):
            assert trouves(texte, lang) == [], (fichier.name, cle)


# ---------------------------------------------------------------- transcription bornée, provenance

def test_une_compilation_sans_reussite_ne_fait_pas_transcrire_vingt_minutes():
    from voilaclip import pipeline
    from voilaclip.media import montage

    # Cinq morts en vingt minutes, pas de victoire : le montage finit par un carton, sans sous-titres.
    morts = [60.0, 300.0, 610.0, 900.0, 1190.0]
    sans = montage._compilation(morts, None, 3600.0)
    plan = montage.plan_compilation(sans["segments"])
    final = plan[-1]
    assert final.role == "carton" and sans["end"] - sans["start"] > 1100     # la fenêtre « principale » d'avant
    a, b = pipeline.transcription_window(plan, final.start or sans["start"], final.end or sans["end"])
    assert 0 < b - a <= 10 and a <= morts[-1] <= b                           # le dernier morceau parlé, c'est tout
    # Avec une réussite, ou pour un clip simple, la fenêtre principale est gardée telle quelle…
    avec = montage._compilation(morts[:3], 700.0, 3600.0)
    reussite = next(p for p in montage.plan_compilation(avec["segments"]) if p.role == "reussite")
    assert pipeline.transcription_window(montage.plan_compilation(avec["segments"]), reussite.start,
                                         reussite.end) == (reussite.start, reussite.end)
    clip = [montage.Piece("clip", 100.0, 145.0, 120.0)]
    assert pipeline.transcription_window(clip, 100.0, 145.0) == (100.0, 145.0)
    # …et jamais plus longue que ce qu'un short peut durer.
    a, b = pipeline.transcription_window([montage.Piece("clip", 0.0, 1200.0, 600.0)], 0.0, 1200.0)
    assert b - a <= pipeline.MAX_TRANSCRIBE


def test_le_contact_garde_ses_utm_sans_identifiant_de_clic(client):
    from voilaclip import db
    from voilaclip.models import ContactRequest

    champs = {"name": "Jérémy", "email": "j@example.com", "message": "Une démo ?", "consent": "oui", "started": "0"}
    page = ("http://testserver/contact?depuis=/blog/mon-article&utm_source=infolettre&utm_medium=email"
            "&utm_campaign=novembre&gclid=CLIC123&fbclid=CLIC456&utm_id=77&autre=x")
    assert client.post("/contact", data=champs, headers={"Referer": page}, follow_redirects=False).status_code == 303
    # Un champ du formulaire l'emporte ; un référent d'un autre site n'est pas lu.
    client.post("/contact", data={**champs, "page": "/tarifs", "utm_source": "bouton", "utm_content": "x" * 500},
                headers={"Referer": "https://ailleurs.example/contact?utm_source=intrus&depuis=/intrus"},
                follow_redirects=False)
    with db.session() as s:
        premiere, seconde = s.query(ContactRequest).order_by(ContactRequest.created_at).all()
        assert premiere.utm == {"utm_source": "infolettre", "utm_medium": "email", "utm_campaign": "novembre"}
        assert premiere.page == "/blog/mon-article"
        assert seconde.page == "/tarifs" and seconde.utm == {"utm_source": "bouton", "utm_content": "x" * 120}
        assert "CLIC" not in str(premiere.utm) + premiere.page + premiere.source


def test_l_inscription_garde_son_origine(client):
    from conftest import login

    from voilaclip import db
    from voilaclip.models import Account, User, now

    def origine(nom: str):
        with db.session() as s:
            compte = s.get(Account, s.query(User).filter(User.name == nom).one().account_id)
            return (compte.settings or {}).get("origine")

    client.get("/connexion?depuis=blog-mon-article&utm_source=youtube&utm_campaign=lancement&gclid=CLIC1&x=<script>")
    login(client, "Nouvelle")
    garde = origine("Nouvelle")
    assert garde["depuis"] == "blog-mon-article" and garde["le"]
    assert garde["utm"] == {"utm_source": "youtube", "utm_campaign": "lancement"} and "CLIC" not in str(garde)
    # Une connexion ultérieure ne réécrit pas l'origine de l'inscription.
    client.post("/auth/deconnexion")
    client.get("/connexion?depuis=autre-page")
    login(client, "Nouvelle")
    assert origine("Nouvelle") == garde
    # Un compte ancien qui se reconnecte n'est pas une inscription.
    client.post("/auth/deconnexion")
    login(client, "Ancienne")
    client.post("/auth/deconnexion")
    with db.session() as s:
        compte = s.get(Account, s.query(User).filter(User.name == "Ancienne").one().account_id)
        compte.created_at = now() - timedelta(days=3)
    client.get("/connexion?depuis=blog-tardif")
    login(client, "Ancienne")
    assert origine("Ancienne") is None
    # Sans provenance, rien n'est inventé.
    client.post("/auth/deconnexion")
    client.get("/connexion")
    login(client, "Directe")
    assert origine("Directe") is None


# ---------------------------------------------------------------- exemptions du contrôle d'origine

def test_rien_de_ce_qui_s_authentifie_par_cookie_n_est_exempte_du_controle_d_origine(client):
    import inspect

    from conftest import login

    from voilaclip.web import app as webapp
    from voilaclip.web import deps

    par_cookie = {deps.current_user, deps.optional_user, deps.admin_user}

    def dependances(dependant):
        for d in dependant.dependencies:
            yield d.call
            yield from dependances(d)

    def routes(liste):
        # Selon la version de FastAPI, un routeur inclus est aplati dans `app.routes` ou gardé tel quel.
        for r in liste:
            inclus = getattr(r, "original_router", None)
            if inclus is not None:
                yield from routes(inclus.routes)
            else:
                yield r

    exemptes = [r for r in routes(client.app.routes)
                if getattr(r, "path", "").startswith(webapp.ORIGIN_EXEMPT) and hasattr(r, "dependant")]
    assert len(exemptes) >= 10     # webhooks, marqueurs, direct, administration par jeton
    for route in exemptes:
        # Ni utilisateur lu dans la session, ni lecture directe de la session dans la fonction.
        assert not par_cookie & set(dependances(route.dependant)), route.path
        assert "request.session" not in inspect.getsource(route.endpoint), route.path
    # Vu d'un autre site, avec la session ouverte d'un streamer : aucun de ces appels n'aboutit.
    login(client, "Victime")
    for route in exemptes:
        chemin = route.path.replace("{source_id}", "x").replace("{account_id}", "x").replace("{user_id}", "x")
        for methode in sorted(route.methods - {"HEAD", "OPTIONS"}):
            r = client.request(methode, chemin, headers={"Origin": "https://ailleurs.example"}, json={})
            assert 400 <= r.status_code < 500, (methode, chemin, r.status_code)   # refusé, jamais exécuté
    # À l'inverse, toute écriture authentifiée par la session reste sous le contrôle d'origine.
    for chemin in ("/app/reglages/jeton", "/app/reglages", "/auth/deconnexion", "/langue", "/contact"):
        r = client.post(chemin, headers={"Origin": "https://ailleurs.example"}, data={}, follow_redirects=False)
        assert r.status_code == 403, chemin


def test_le_releve_des_abonnes_plafonne_ses_appels(env, monkeypatch):
    from voilaclip import db, pipeline, services
    from voilaclip.models import Connection

    appels = []
    monkeypatch.setattr(pipeline.oauth, "access_token", lambda s, conn, refresh: "jeton")
    monkeypatch.setattr(pipeline.twitch, "followers_total", lambda token, channel: appels.append(channel) or 10)
    with db.session() as s:
        acc = services.login_user(s, email="abo@example.com", name="Abo").account_id
        s.add_all(Connection(account_id=acc, provider="twitch", external_id=f"chaine-{i}") for i in range(230))
    pipeline.snapshots({})
    assert len(appels) == pipeline.SNAPSHOTS_MAX_CALLS == 200 and len(set(appels)) == 200
