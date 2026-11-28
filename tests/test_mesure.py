"""Mesure : événements, consommations (durées, minutes, jetons), pages vues anonymes, annotations."""
import dataclasses
import json
import wave
from datetime import date

import pytest
from conftest import login

NAVIGATEUR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Gecko/20100101 Firefox/131.0"}


def _compte(s, email="a@example.com"):
    from voilaclip import services
    return services.login_user(s, email=email, name="A").account_id


def _evenements(nom=None):
    from voilaclip import db
    from voilaclip.models_mesure import Event
    with db.session() as s:
        rows = s.query(Event).order_by(Event.created_at, Event.id).all()
        return [(e.name, e.account_id, dict(e.props or {})) for e in rows if nom in (None, e.name)]


def _usages():
    from voilaclip import db
    from voilaclip.models_mesure import Usage
    with db.session() as s:
        return [{"kind": u.kind, "quantity": u.quantity, "unit": u.unit, "cost_eur": u.cost_eur,
                 "account_id": u.account_id, "source_id": u.source_id, "short_id": u.short_id, "job_id": u.job_id,
                 "meta": dict(u.meta or {})} for u in s.query(Usage).order_by(Usage.created_at, Usage.id).all()]


# ---------------------------------------------------------------- tables

def test_les_tables_de_la_mesure_existent_avec_leurs_index(env):
    from sqlalchemy import inspect

    from voilaclip import db
    insp = inspect(db.engine())
    colonnes = {t: [c["name"] for c in insp.get_columns(t)] for t in ("events", "usages", "page_hits", "annotations")}
    assert colonnes["events"] == ["id", "name", "account_id", "user_id", "props", "created_at"]
    assert colonnes["usages"] == ["id", "kind", "quantity", "unit", "cost_eur", "account_id", "source_id",
                                  "short_id", "job_id", "meta", "created_at"]
    # Compteur anonyme : rien qui désigne une personne ou un appareil.
    assert colonnes["page_hits"] == ["id", "day", "path", "lang", "referer_host", "hits"]
    assert colonnes["annotations"] == ["id", "source_id", "account_id", "start", "end", "kind", "emotion",
                                       "important", "vendeur", "note", "author_id", "created_at"]
    index = {tuple(i["column_names"]) for i in insp.get_indexes("events")}
    assert {("name", "created_at"), ("account_id", "created_at")} <= index
    uniques = {tuple(u["column_names"]) for u in insp.get_unique_constraints("page_hits")}
    assert ("day", "path", "lang", "referer_host") in uniques


# ---------------------------------------------------------------- événements

def test_track_ecrit_un_evenement_d_une_liste_fermee(env):
    from voilaclip import db, mesure
    with db.session() as s:
        acc = _compte(s)
        mesure.track(s, "partage_cree", account_id=acc, user_id="u1", short_id="s1", reseau="youtube", rang=2)
        with pytest.raises(ValueError, match="inconnu"):
            mesure.track(s, "nimporte_quoi", account_id=acc)
    assert _evenements("partage_cree") == [("partage_cree", acc, {"short_id": "s1", "reseau": "youtube", "rang": 2})]
    assert {"inscription", "connexion", "source_importee", "source_prete", "short_pret", "short_valide",
            "short_refuse", "publication_programmee", "publication_faite", "publication_echouee", "partage_cree",
            "partage_vu", "abonnement_demarre", "abonnement_arrete"} <= set(mesure.EVENTS)


@pytest.mark.parametrize("props", [{"email": "x@example.com"}, {"origine": "x@example.com"}, {"nom": "Jean"},
                                   {"ip": "1.2.3.4"}, {"adresse_ip": "x"}, {"liste": ["a"]}, {"Clé": 1}])
def test_track_refuse_toute_donnee_personnelle(env, props):
    from voilaclip import db, mesure
    with db.session() as s, pytest.raises(ValueError, match="refusée"):
        mesure.track(s, "connexion", **props)
    assert _evenements() == []


def test_en_production_une_erreur_de_mesure_ne_casse_rien(env, monkeypatch):
    """Nom inconnu, propriété refusée, table en panne : la transaction de l'appelant va au bout."""
    from sqlalchemy import text

    from voilaclip import config, db, mesure
    from voilaclip.models import Account
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, env="prod"))
    with db.session() as s:
        acc = _compte(s)
        assert mesure.track(s, "nimporte_quoi", account_id=acc) is False
        mesure.track(s, "connexion", account_id=acc, email="x@example.com", reseau="twitch")
    assert _evenements() == [("connexion", acc, {"reseau": "twitch"})]
    with db.session() as s:
        s.execute(text("DROP TABLE events"))
    with db.session() as s:
        mesure.track(s, "connexion", account_id=acc)
        s.get(Account, acc).name = "Toujours écrit"
    with db.session() as s:
        assert s.get(Account, acc).name == "Toujours écrit"


def test_les_evenements_que_le_code_produit_deja_sont_traces_sans_appel(env):
    from voilaclip import db, services
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        acc = _compte(s)
        src = services.create_upload(s, acc, "live.mp4", 1000)
        source_id = src.id
    assert _evenements() == [("source_importee", acc, {"source_id": source_id, "kind": "upload"})]
    with db.session() as s:
        m = Moment(account_id=acc, source_id=source_id, start=1, end=20, peak=10)
        s.add(m)
        s.flush()
        ids = []
        for _ in range(3):
            sh = Short(account_id=acc, source_id=source_id, moment_id=m.id, status="rendering")
            s.add(sh)
            s.flush()
            ids.append(sh.id)
        s.get(Source, source_id).status = "rendering"
    assert len(_evenements()) == 1                       # un short créé n'est pas un short prêt
    with db.session() as s:                              # fin du montage : comme pipeline.render_short
        for short_id in ids:
            sh = s.get(Short, short_id)
            sh.video_path, sh.status = f"comptes/{acc}/{source_id}/shorts/{short_id}.mp4", "ready"
        s.get(Source, source_id).status = "ready"
    prets = _evenements("short_pret")
    assert sorted(p[2]["short_id"] for p in prets) == sorted(ids)
    assert all(p[1] == acc and p[2]["source_id"] == source_id and p[2]["premier"] is True for p in prets)
    assert _evenements("source_prete") == [("source_prete", acc, {"source_id": source_id})]
    with db.session() as s:
        services.approve(s, acc, ids[0])
        services.reject(s, acc, ids[1])
    assert _evenements("short_valide") == [("short_valide", acc, {"short_id": ids[0], "source_id": source_id,
                                                                  "automatique": False})]
    assert _evenements("short_refuse") == [("short_refuse", acc, {"short_id": ids[1], "source_id": source_id})]
    with db.session() as s:                              # valider une seconde fois : pas de second événement
        services.approve(s, acc, ids[0])
    assert len(_evenements("short_valide")) == 1
    with db.session() as s:                              # remontage : prêt de nouveau, mais plus « premier »
        s.get(Short, ids[2]).status = "queued"
    with db.session() as s:
        s.get(Short, ids[2]).status = "ready"
    assert [p[2]["premier"] for p in _evenements("short_pret") if p[2]["short_id"] == ids[2]] == [True, False]


def test_une_transaction_annulee_ne_laisse_aucun_evenement(env):
    from voilaclip import db, services
    with pytest.raises(RuntimeError), db.session() as s:
        services.create_upload(s, _compte(s), "live.mp4", 1000)
        s.flush()
        raise RuntimeError("annulé")
    assert _evenements() == []


def test_publication_automatique_un_short_pret_puis_valide(env):
    """pipeline._maybe_autopublish passe le short de « rendering » à « approved » dans la même écriture."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        acc = _compte(s)
        src = Source(account_id=acc, kind="upload", status="rendering")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=20, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="rendering")
        s.add(sh)
        s.flush()
        short_id = sh.id
    with db.session() as s:
        sh = s.get(Short, short_id)
        sh.video_path, sh.status = "v.mp4", "ready"
        sh.status = "approved"
    noms = [(name, props.get("automatique")) for name, _, props in _evenements() if name.startswith("short_")]
    assert noms == [("short_pret", None), ("short_valide", True)]


# ---------------------------------------------------------------- consommations

def test_record_usage_calcule_le_cout_par_les_tarifs_reglables(env, monkeypatch):
    from voilaclip import config, mesure
    mesure.record_usage("transcription", 2.5, account_id="acc", source_id="src", moteur="gateway")
    mesure.record_usage("jetons_entree", 1_000_000)
    mesure.record_usage("calcul", 100, cost_eur=0.5)
    mesure.record_usage("inconnu", 3)                     # genre inconnu : ignoré, jamais une erreur
    lignes = _usages()
    assert [(u["kind"], u["quantity"], u["unit"]) for u in lignes] == [
        ("transcription", 2.5, "min"), ("jetons_entree", 1_000_000.0, "jeton"), ("calcul", 100.0, "s")]
    s = config.settings
    assert lignes[0]["cost_eur"] == pytest.approx(2.5 * s.tarif_transcription_eur_minute)
    assert lignes[0]["account_id"] == "acc" and lignes[0]["source_id"] == "src"
    assert lignes[0]["meta"] == {"moteur": "gateway"}
    assert lignes[1]["cost_eur"] == pytest.approx(s.tarif_jetons_entree_eur_million)
    assert lignes[2]["cost_eur"] == 0.5
    monkeypatch.setenv("TARIF_TRANSCRIPTION_EUR_MINUTE", "0.02")
    monkeypatch.setenv("TARIF_CALCUL_EUR_SECONDE", "0.001")
    config.reload_settings()
    assert mesure.cout("transcription", 10) == pytest.approx(0.2) and mesure.cout("calcul", 60) == pytest.approx(0.06)
    assert mesure.cout("stockage", 1) == pytest.approx(config.settings.tarif_stockage_eur_go_mois)
    assert mesure.cout("inconnu", 1) is None


def test_le_worker_mesure_la_duree_reelle_et_rattache_les_consommations(env, monkeypatch):
    from voilaclip import db, jobs, mesure, pipeline, worker
    from voilaclip.models import Job, Moment, Short, Source

    pendant = []

    def tache(payload):
        mesure.record_tokens("juge", {"prompt_tokens": 900, "completion_tokens": 100}, modele="m")
        mesure.record_usage("transcription", 0.5, moteur="gateway")
        pendant.append(len(_usages()))

    def panne(payload):
        mesure.record_usage("transcription", 1.0)
        raise RuntimeError("boum")
    monkeypatch.setitem(pipeline.HANDLERS, "essai", tache)
    monkeypatch.setitem(pipeline.HANDLERS, "panne", panne)
    with db.session() as s:
        acc = _compte(s)
        src = Source(account_id=acc, kind="upload", status="ready")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=1, end=20, peak=10)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id)
        s.add(sh)
        s.flush()
        source_id, short_id = src.id, sh.id
        job_id = jobs.enqueue(s, "essai", {"short_id": short_id}, account_id=acc).id
    assert worker.run_one("w", ["essai"])
    lignes = _usages()
    assert pendant == [0]                                 # rien n'est écrit pendant la tâche : tout à la fin
    assert [u["kind"] for u in lignes] == ["jetons_entree", "jetons_sortie", "transcription", "calcul"]
    for u in lignes:
        assert (u["account_id"], u["source_id"], u["short_id"], u["job_id"]) == (acc, source_id, short_id, job_id)
    assert (lignes[0]["quantity"], lignes[1]["quantity"]) == (900, 100)
    assert lignes[0]["meta"] == {"appel": "juge", "modele": "m"}
    calcul = lignes[-1]
    assert calcul["unit"] == "s" and 0 <= calcul["quantity"] < 5 and calcul["cost_eur"] is not None
    assert calcul["meta"] == {"tache": "essai", "echec": False}
    # Une tâche en échec a consommé elle aussi ; sans compte sur la tâche, celui de sa source est retrouvé.
    with db.session() as s:
        jobs.enqueue(s, "panne", {"source_id": source_id}, max_attempts=1)
    assert worker.run_one("w", ["panne"])
    panne_lignes = _usages()[4:]
    assert [(u["kind"], u["account_id"], u["source_id"]) for u in panne_lignes] == [
        ("transcription", acc, source_id), ("calcul", acc, source_id)]
    assert panne_lignes[-1]["meta"] == {"tache": "panne", "echec": True}
    # Une panne de la mesure ne fait jamais échouer une tâche.
    monkeypatch.setattr(mesure, "_ecrire_usages", lambda lignes: (_ for _ in ()).throw(RuntimeError("base en panne")))
    with db.session() as s:
        dernier = jobs.enqueue(s, "essai", {}, account_id=acc).id
    assert worker.run_one("w", ["essai"])
    with db.session() as s:
        assert s.get(Job, dernier).status == "done"


def test_une_tache_reportee_n_est_ni_une_erreur_ni_une_mesure(env, monkeypatch, caplog):
    """Cinquante vidéos qui attendent leur tour repassent toutes les cinq minutes : ni erreur au journal, ni ligne
    de mesure, ni tentative comptée (constat en production du 15/11 : des milliers de fausses erreurs par jour)."""
    import logging
    from datetime import timedelta

    from voilaclip import db, jobs, mesure, pipeline, worker
    from voilaclip.models import Job

    def plus_tard(payload):
        mesure.record_usage("transcription", 1.0)             # même une consommation notée avant le report n'est pas écrite
        raise jobs.Later(timedelta(minutes=5), "deux vidéos de cet espace sont déjà en cours")
    monkeypatch.setitem(pipeline.HANDLERS, "attente", plus_tard)
    with db.session() as s:
        job_id = jobs.enqueue(s, "attente", {}, account_id=_compte(s)).id
    with caplog.at_level(logging.INFO, logger="voilaclip.worker"):
        assert worker.run_one("w", ["attente"])
    assert _usages() == []
    assert [r.levelname for r in caplog.records if r.name == "voilaclip.worker"] == ["INFO"]
    assert "reportée de 300 s : deux vidéos de cet espace sont déjà en cours" in caplog.text and "Traceback" not in caplog.text
    with db.session() as s:
        job = s.get(Job, job_id)
        assert (job.status, job.attempts) == ("queued", 0) and job.run_after > jobs.now() + timedelta(minutes=4)
    assert mesure._tache.get() is None                        # la tâche suivante ne s'y rattache pas
    assert not worker.run_one("w", ["attente"])               # pas avant cinq minutes


def _passerelle(monkeypatch, handler):
    import httpx

    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, llm_base_url="https://gw.example/v1", llm_api_key="k", transcribe_backend="gateway"))
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: client.post(*a, **k))


def test_jetons_du_juge_et_des_textes_minutes_de_la_transcription(env, monkeypatch, tmp_path):
    import httpx
    import numpy as np

    from voilaclip import copywriter
    from voilaclip.media import expressions, transcribe

    def handler(request):
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"words": [{"word": "salut", "start": 0.1, "end": 0.4}]})
        systeme = json.loads(request.read())["messages"][0]["content"]
        contenu = {"emotion": "joie", "intensite": 0.5} if "choisir les moments" in systeme else {"hooks": ["OUI"]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(contenu)}}],
                                         "usage": {"prompt_tokens": 1200, "completion_tokens": 80}})
    _passerelle(monkeypatch, handler)
    wav = tmp_path / "a.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * 30)               # 30 secondes
    assert expressions.juge("Fortnite", "bon", [], [np.zeros((36, 64, 3), np.uint8)])["source"] == "modele"
    assert copywriter.generate("fortnite", ["death"], "bon")["generated_by"] == "ia"
    assert transcribe.transcribe(wav) == [{"w": "salut", "s": 0.1, "e": 0.4}]
    lignes = _usages()
    assert [(u["kind"], u["quantity"], u["meta"].get("appel")) for u in lignes] == [
        ("jetons_entree", 1200, "juge"), ("jetons_sortie", 80, "juge"),
        ("jetons_entree", 1200, "textes"), ("jetons_sortie", 80, "textes"),
        ("transcription", 0.5, None)]
    assert lignes[-1]["unit"] == "min" and lignes[-1]["meta"] == {"moteur": "gateway"}
    assert all(u["cost_eur"] and u["cost_eur"] > 0 for u in lignes)


def test_sans_usage_dans_la_reponse_aucun_jeton_n_est_invente(env):
    from voilaclip import mesure
    mesure.record_tokens("juge", None, modele="m")
    mesure.record_tokens("juge", {"total_tokens": 12}, modele="m")
    mesure.record_tokens("juge", {"input_tokens": 7, "output_tokens": 0}, modele="m")
    assert [(u["kind"], u["quantity"]) for u in _usages()] == [("jetons_entree", 7)]


# ---------------------------------------------------------------- pages vues

def _pages():
    from voilaclip import db
    from voilaclip.models_mesure import PageHit
    with db.session() as s:
        return {(h.path, h.lang, h.referer_host): (h.hits, h.day) for h in s.query(PageHit).all()}


def test_les_pages_publiques_sont_comptees_sans_rien_garder_du_visiteur(client):
    assert client.get("/?utm_source=x&email=a@example.com", headers=NAVIGATEUR).status_code == 200
    assert client.get("/", headers={**NAVIGATEUR, "Referer": "https://www.google.com/search?q=secret",
                                    "Cookie": "vc_lang=en", "X-Forwarded-For": "203.0.113.9"}).status_code == 200
    assert client.get("/", headers={**NAVIGATEUR, "Referer": "http://testserver/tarifs"}).status_code == 200
    assert client.get("/en/pricing", headers=NAVIGATEUR).status_code == 200
    assert client.get("/connexion", headers=NAVIGATEUR).status_code == 200
    pages = _pages()
    assert pages[("/", "fr", "")][0] == 1 and abs((pages[("/", "fr", "")][1] - date.today()).days) <= 1
    assert pages[("/", "fr", "google.com")][0] == 1 and pages[("/", "fr", "interne")][0] == 1
    assert pages[("/en/pricing", "en", "")][0] == 1 and ("/connexion", "fr", "") in pages
    assert client.get("/", headers=NAVIGATEUR).status_code == 200
    assert _pages()[("/", "fr", "")][0] == 2
    assert len(_pages()) == 5
    assert not any("203.0.113" in str(v) or "secret" in str(k) or "?" in k[0] for k, v in _pages().items())


def test_ne_sont_jamais_comptes_robots_application_jetons_erreurs(client):
    for agent in ("Googlebot/2.1 (+http://www.google.com/bot.html)", "curl/8.5.0", "python-httpx/0.28", "",
                  "Mozilla/5.0 (compatible; bingbot/2.0)", "facebookexternalhit/1.1", "HeadlessChrome/131"):
        assert client.get("/", headers={"User-Agent": agent}).status_code == 200
    assert client.get("/page-qui-n-existe-pas", headers=NAVIGATEUR).status_code == 404
    assert client.get("/sante", headers=NAVIGATEUR).status_code == 200            # pas une page HTML
    assert client.get("/robots.txt", headers=NAVIGATEUR).status_code == 200
    client.get("/invitation/" + "a" * 40, headers=NAVIGATEUR, follow_redirects=False)
    client.get("/auth/lien/" + "b" * 40, headers=NAVIGATEUR, follow_redirects=False)
    client.head("/", headers=NAVIGATEUR)
    login(client)
    assert client.get("/app", headers=NAVIGATEUR).status_code < 400
    assert _pages() == {}
    from voilaclip import mesure
    for chemin in ("/app", "/app/shorts/1", "/api/x", "/static/a.css", "/admin", "/admin/kpi", "/media/x.mp4",
                   "/invitation/abc", "/auth/twitch", "/p", "/p/abc", "/en/p/abc", "/l/abc",
                   "/blog/" + "0123456789abcdef" * 2, "/partage/AbCdEf0123456789AbCdEf01"):
        assert not mesure.page_comptable(chemin), chemin
    for chemin in ("/", "/tarifs", "/en/pricing", "/blog/10-conseils-pour-ton-premier-short-twitch-2026",
                   "/prix", "/pro", "/applications", "/createurs/suko"):
        assert mesure.page_comptable(chemin), chemin


def test_une_panne_du_compteur_ne_bloque_jamais_la_page(client, monkeypatch):
    from voilaclip import mesure
    monkeypatch.setattr(mesure, "compter_page", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("base en panne")))
    assert client.get("/", headers=NAVIGATEUR).status_code == 200
    assert _pages() == {}


# ---------------------------------------------------------------- annotations

def test_une_annotation_est_la_verite_posee_par_une_personne(env):
    from voilaclip import db
    from voilaclip.models import Source
    from voilaclip.models_admin import Annotation
    with db.session() as s:
        acc = _compte(s)
        src = Source(account_id=acc, kind="upload", status="ready", duration=600)
        s.add(src)
        s.flush()
        s.add(Annotation(source_id=src.id, account_id=acc, start=12.0, end=31.5, kind="mort", emotion="rage",
                         important=True, vendeur=None, note="le boss", author_id="u1"))
        source_id = src.id
    with db.session() as s:
        a = s.query(Annotation).one()
        assert (a.source_id, a.start, a.end, a.kind, a.emotion, a.important, a.vendeur) == (
            source_id, 12.0, 31.5, "mort", "rage", True, None)
        s.delete(s.get(Source, source_id))               # la vérité d'une vidéo part avec elle
    with db.session() as s:
        assert s.query(Annotation).count() == 0
