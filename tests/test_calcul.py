"""La machine de calcul à la demande (voilaclip/calcul.py) : des workers distants qui ne travaillent que sur le code
du site, une décision d'allumage et d'extinction tenue dans l'application, et le relevé des heures facturées.
Aucun appel au fournisseur : la garde (infra/calcul/garde.py) est seule à lui parler."""
import dataclasses
import html
import sys
from datetime import UTC, datetime, timedelta

import pytest
from conftest import login

T0 = datetime(2026, 11, 17, 10, 0, tzinfo=UTC)


def _tache(kind="render", *, statut="queued", prete_depuis=0.0, par="", quand=None):
    """Une tâche dans la file ; `prete_depuis` : secondes depuis lesquelles elle peut tourner (négatif : plus tard)."""
    from voilaclip import db
    from voilaclip.models import Job
    quand = quand or T0
    with db.session() as s:
        job = Job(kind=kind, status=statut, run_after=quand - timedelta(seconds=prete_depuis), locked_by=par,
                  locked_at=quand if statut == "running" else None, payload={})
        s.add(job)
        s.flush()
        return job.id


def _ordre(etat, apres=0.0, **kw):
    from voilaclip import calcul, db
    with db.session() as s:
        return calcul.ordre(s, etat, maintenant=T0 + timedelta(minutes=apres), **kw)



@pytest.fixture(autouse=True)
def _jamais_distant_apres_le_test(monkeypatch):
    """`worker.main --distant` marque le processus « distant » : jamais au-delà du test."""
    from voilaclip import calcul
    monkeypatch.setattr(calcul, "_distant", False)

@pytest.fixture()
def distant_pret(monkeypatch):
    """Un worker distant bien réglé (rangement « objet », adresse du site) : ses contrôles de démarrage passent."""
    from voilaclip import calcul
    monkeypatch.setattr(calcul, "configuration_distante", lambda: "")
    monkeypatch.setattr(calcul, "_distant", False)
    monkeypatch.setattr(calcul, "vider_le_cache", lambda **kw: 0)


@pytest.fixture()
def actif(env, monkeypatch):
    monkeypatch.setenv("CALCUL", "1")
    monkeypatch.setenv("CALCUL_PRIX_HEURE", "0.2")
    for nom in ("CALCUL_SEUIL", "CALCUL_ATTENTE_MIN", "CALCUL_REPOS_MIN", "CALCUL_DEMARRAGE_MIN",
                "CALCUL_HEURES_MAX_JOUR", "CALCUL_PANNE_H"):
        monkeypatch.delenv(nom, raising=False)


# ---------------------------------------------------------------- l'empreinte du code

def test_l_empreinte_suit_les_fichiers_du_paquet(tmp_path):
    from voilaclip import calcul

    def paquet(nom, **fichiers):
        racine = tmp_path / nom
        for rel, contenu in fichiers.items():
            cible = racine / rel
            cible.parent.mkdir(parents=True, exist_ok=True)
            cible.write_bytes(contenu)
        return racine
    base = {"a.py": b"x = 1\n", "web/t.html": b"<p>oui</p>\n", "web/locales/fr.json": b"{}\n"}
    un = calcul.empreinte(paquet("un", **base))
    assert un == calcul.empreinte(paquet("deux", **base)) and len(un) == 32
    # mêmes fichiers avec des fins de ligne Windows, des fichiers compilés et les modèles téléchargés : même empreinte
    assert un == calcul.empreinte(paquet("trois", **{k: v.replace(b"\n", b"\r\n") for k, v in base.items()},
                                         **{"__pycache__/a.cpython-312.pyc": b"\0\1", "b.pyc": b"\2",
                                            "assets/models/visage.onnx": b"\3" * 9}))
    assert un != calcul.empreinte(paquet("quatre", **{**base, "a.py": b"x = 2\n"}))          # un fichier changé
    assert un != calcul.empreinte(paquet("cinq", **{**base, "web/nouveau.html": b""}))       # un fichier de plus
    assert un != calcul.empreinte(paquet("six", **{"b.py": b"x = 1\n", "web/t.html": b"<p>oui</p>\n",
                                                   "web/locales/fr.json": b"{}\n"}))       # un fichier renommé
    assert calcul.empreinte() == calcul.empreinte() and len(calcul.empreinte()) == 32         # celle du vrai paquet


def test_le_site_publie_son_empreinte_et_un_worker_distant_ne_travaille_que_sur_elle(client, monkeypatch):
    from voilaclip import calcul, db
    from voilaclip.models_calcul import CalculEtat
    with db.session() as s:
        assert calcul.attendue(s) == calcul.empreinte()             # publiée par create_app()
    calcul.verifier()                                               # même code : rien
    monkeypatch.setattr(calcul, "empreinte", lambda racine=None: "f" * 32)
    with pytest.raises(calcul.AutreVersion, match="le site attend"):
        calcul.verifier()
    with db.session() as s:                                         # le site d'avant le lot : rien de publié
        s.query(CalculEtat).delete()
    with pytest.raises(calcul.AutreVersion, match="rien encore"):
        calcul.verifier()
    assert calcul.publier_l_empreinte() == "f" * 32                 # le site redémarre sur ce code
    calcul.verifier()


def test_un_worker_distant_sort_sans_toucher_a_la_base_quand_le_site_a_un_autre_code(env, monkeypatch, distant_pret):
    from voilaclip import calcul, db, pipeline, worker
    from voilaclip.models import Job
    monkeypatch.setattr(worker, "ecouter_l_arret", lambda worker_id: None)
    monkeypatch.setattr(db, "init_db", lambda: pytest.fail("un worker distant ne touche jamais au schéma"))
    monkeypatch.setattr(worker, "schedule_housekeeping", lambda: pytest.fail("ni aux tâches périodiques"))
    faites = []
    monkeypatch.setitem(pipeline.HANDLERS, "render", lambda payload: faites.append(payload))
    tache = _tache("render", quand=calcul.now())
    monkeypatch.setattr(sys, "argv", ["worker", "--distant", "--once", "--kinds", "render"])
    with pytest.raises(SystemExit) as sortie:                       # rien de publié : il ne devine pas
        worker.main()
    assert sortie.value.code == calcul.CODE_AUTRE_VERSION == 75 and faites == []
    calcul.publier_l_empreinte()
    tenues = []
    monkeypatch.setitem(pipeline.HANDLERS, "render", lambda payload: tenues.append(_tenue_par(tache)))
    worker.main()                                                   # même code : il vide la file et s'arrête
    assert len(tenues) == 1 and tenues[0].startswith("calcul-")     # ses tâches se reconnaissent à son nom
    with db.session() as s:
        assert s.get(Job, tache).status == "done"


def _tenue_par(job_id):
    from voilaclip import db
    from voilaclip.models import Job
    with db.session() as s:
        return s.get(Job, job_id).locked_by


def test_le_site_mis_a_jour_arrete_le_worker_distant_entre_deux_taches(env, monkeypatch, distant_pret):
    from voilaclip import calcul, pipeline, worker
    monkeypatch.setattr(worker, "ecouter_l_arret", lambda worker_id: None)
    monkeypatch.setattr(calcul, "REVERIFIER", 0.0)
    calcul.publier_l_empreinte()
    faites = []

    def monter(payload):
        faites.append(payload["n"])
        monkeypatch.setattr(calcul, "empreinte", lambda racine=None: "0" * 32)   # le site redémarre pendant ce montage

    monkeypatch.setitem(pipeline.HANDLERS, "render", monter)
    from voilaclip import db
    from voilaclip.models import Job
    with db.session() as s:
        s.add_all([Job(kind="render", payload={"n": n}) for n in (1, 2)])
    monkeypatch.setattr(sys, "argv", ["worker", "--distant", "--kinds", "render"])
    with pytest.raises(SystemExit) as sortie:
        worker.main()
    assert sortie.value.code == 75 and faites == [1]                # la tâche en cours est finie, la suivante laissée
    with db.session() as s:
        assert sorted(j.status for j in s.query(Job)) == ["done", "queued"]


def test_le_lanceur_de_la_machine_ne_lance_que_des_workers_distants(monkeypatch):
    from voilaclip import serve
    monkeypatch.setenv("WORKERS_MONTAGE", "3")
    monkeypatch.delenv("WORKERS_ANALYSE", raising=False)
    # Les analyseurs recollent aussi la fin des directs (lot « direct » du 21/11/2026), puis les analysent sur place.
    assert serve.plan_calcul() == [("--kinds", "render", "--distant")] * 3 + [("--kinds", "analyze,live_finish",
                                                                                "--distant")]
    assert serve.AUTRE_VERSION == 75

    class Sorti:
        pid = 4242

        def wait(self):
            return 75

        def terminate(self):
            pass
    lances = []
    monkeypatch.setattr(serve.subprocess, "Popen", lambda cmd, **kw: (lances.append(cmd), Sorti())[1])
    monkeypatch.setattr(serve.time, "sleep", lambda secondes: pytest.fail("un worker d'une autre version n'est pas relancé"))
    serve._autre_version.clear()
    serve._arret.clear()
    try:
        serve._worker_loop("--kinds", "render", "--distant")
        assert serve._autre_version.is_set() and len(lances) == 1 and lances[0][-3:] == ["--kinds", "render", "--distant"]
    finally:
        serve._autre_version.clear()
        serve._arret.clear()


# ---------------------------------------------------------------- la décision

def test_rien_ne_s_allume_sans_travail_ni_quand_la_machine_est_desactivee(actif, monkeypatch):
    assert _ordre("stopped")["ordre"] == "rien"
    _tache("ingest", prete_depuis=3600)                             # pas une tâche de la machine
    _tache("render", prete_depuis=-600)                             # reportée à plus tard : elle n'attend pas la machine
    _tache("render", statut="done", prete_depuis=3600)
    assert _ordre("stopped") == {"ordre": "rien", "raison": "rien n'attend assez pour l'allumer", "etat": "stopped",
                                 "besoin": {"attente": 0, "en_cours": 0, "sur_la_machine": 0, "plus_ancienne_s": 0.0},
                                 "vidange": False}
    _tache("render", prete_depuis=30)
    assert _ordre("stopped")["ordre"] == "rien"                     # une seule tâche, qui vient d'arriver
    _tache("analyze", prete_depuis=10)
    reponse = _ordre("stopped")
    assert reponse["ordre"] == "allumer" and reponse["besoin"]["attente"] == 2
    monkeypatch.setenv("CALCUL", "0")
    assert _ordre("stopped")["ordre"] == "rien" and _ordre("starting")["ordre"] == "rien"
    assert _ordre("running")["ordre"] == "eteindre"                 # désactivée : une machine allumée est éteinte


def test_une_seule_tache_qui_attend_trop_longtemps_allume_la_machine(actif):
    _tache("render", prete_depuis=200)
    assert _ordre("stopped")["ordre"] == "rien"
    assert _ordre("stopped", apres=1)["ordre"] == "allumer"         # 4 minutes d'attente
    assert _ordre("starting", apres=2)["ordre"] == "rien" and _ordre("absente", apres=2)["ordre"] == "rien"
    assert _ordre("etat-jamais-vu", apres=2)["ordre"] == "rien"


def test_la_machine_s_eteint_apres_dix_minutes_sans_travail_jamais_pendant_son_demarrage(actif):
    from voilaclip import db
    from voilaclip.models import Job
    tache = _tache("render", prete_depuis=300)
    assert _ordre("stopped")["ordre"] == "allumer"
    assert _ordre("running", apres=2)["raison"] == "au travail"     # elle vient de démarrer, la tâche attend encore
    with db.session() as s:                                         # un monteur de la machine la prend…
        job = s.get(Job, tache)
        job.status, job.locked_by = "running", "calcul-machine:12"
    reponse = _ordre("running", apres=3)
    assert reponse["ordre"] == "rien" and reponse["besoin"] == {"attente": 0, "en_cours": 1, "sur_la_machine": 1,
                                                                "plus_ancienne_s": 0.0}
    with db.session() as s:                                         # … et la finit à la 4e minute
        s.get(Job, tache).status = "done"
    assert _ordre("running", apres=4)["ordre"] == "rien"
    assert _ordre("running", apres=12)["ordre"] == "rien"           # 9 minutes sans travail : pas encore
    assert _ordre("running", apres=13.5)["ordre"] == "rien"         # 10 minutes depuis le dernier besoin, mais
    #                                                                 la machine a 12 minutes pour démarrer
    vidange = _ordre("running", apres=14.1)                         # extinction en deux temps : plus rien n'est pris…
    assert vidange["ordre"] == "rien" and vidange["vidange"] is True and "vidange" in vidange["raison"]
    from voilaclip import calcul
    assert calcul.peut_prendre() is False
    assert _ordre("running", apres=15.2)["ordre"] == "eteindre"     # … puis on éteint au passage suivant
    assert _ordre("stopping", apres=16)["ordre"] == "rien"
    assert _ordre("stopped", apres=17)["ordre"] == "rien"
    assert calcul.peut_prendre() is True


def test_arretee_de_l_interieur_elle_reste_facturee_donc_eteinte_par_le_fournisseur(actif, monkeypatch):
    from voilaclip import calcul, db
    assert _ordre("running")["ordre"] == "rien"
    assert _ordre("stopped in place", apres=30)["ordre"] == "eteindre"
    monkeypatch.setenv("CALCUL", "0")
    assert _ordre("stopped in place", apres=31)["ordre"] == "eteindre"      # même désactivée
    with db.session() as s:
        assert calcul.heures_du_jour(s, T0 + timedelta(minutes=45)) == 0.75  # toujours facturée
    _ordre("stopped", apres=60)
    with db.session() as s:
        assert calcul.heures_du_jour(s, T0 + timedelta(hours=3)) == 1.0


def test_les_heures_facturees_et_le_plafond_du_jour(actif, monkeypatch):
    from voilaclip import calcul, db
    from voilaclip.models_calcul import CalculSession
    with db.session() as s:                                         # hier 23 h → aujourd'hui 1 h 30 (UTC)
        s.add(CalculSession(debut=T0.replace(hour=23) - timedelta(days=1), fin=T0.replace(hour=1, minute=30),
                            type="POP2-HC-8C-16G", prix_heure=0.2))
    _ordre("running", type_="POP2-HC-8C-16G")                       # 10 h → 10 h 30
    _ordre("etat-jamais-vu", apres=10)                              # un état inconnu n'ouvre ni ne ferme rien
    _ordre("stopped", apres=30)
    _ordre("stopped", apres=31)                                     # redit : rien de plus
    with db.session() as s:
        assert s.query(CalculSession).count() == 2
        assert calcul.heures_du_jour(s, T0 + timedelta(hours=2)) == 2.0     # 1 h 30 après minuit + 30 min
        periodes = calcul.sessions(s, T0 - timedelta(days=30), T0 + timedelta(days=1))
    assert [(p["type"], p["heures"], p["cout_eur"]) for p in periodes] == \
        [("POP2-HC-8C-16G", 0.5, 0.1), ("POP2-HC-8C-16G", 2.5, 0.5)]
    _tache("render", prete_depuis=900, quand=T0 + timedelta(hours=2))
    _tache("render", prete_depuis=900, quand=T0 + timedelta(hours=2))
    monkeypatch.setenv("CALCUL_HEURES_MAX_JOUR", "2")
    reponse = _ordre("stopped", apres=120)
    assert reponse["ordre"] == "rien" and "plafond du jour atteint (2.0 h sur 2)" in reponse["raison"]
    monkeypatch.setenv("CALCUL_HEURES_MAX_JOUR", "6")
    assert _ordre("stopped", apres=120)["ordre"] == "allumer"


def test_des_reglages_illisibles_gardent_les_valeurs_par_defaut(monkeypatch):
    from voilaclip import calcul
    for nom, valeur in (("CALCUL", "oui"), ("CALCUL_SEUIL", "beaucoup"), ("CALCUL_ATTENTE_MIN", "-3"),
                        ("CALCUL_REPOS_MIN", ""), ("CALCUL_HEURES_MAX_JOUR", "x"), ("CALCUL_PRIX_HEURE", "0,2")):
        monkeypatch.setenv(nom, valeur)
    r = calcul.reglages()
    assert r["actif"] is False and r["seuil"] == 2 and r["attente"] == timedelta(minutes=4)     # -3 : le défaut
    assert r["repos"] == timedelta(minutes=10) and r["heures_max_jour"] == 6 and r["prix_heure"] == 0


# ---------------------------------------------------------------- les routes de la garde, la page des coûts

def test_les_routes_de_la_garde_demandent_la_cle_d_administration(client, actif, monkeypatch):
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token="a" * 32))
    cle = {"Authorization": "Bearer " + "a" * 32}
    assert client.get("/api/admin/calcul").status_code == 401
    assert client.post("/api/admin/calcul", json={"etat": "running"}).status_code == 401
    assert client.post("/api/admin/calcul", json={"etat": "running"},
                       headers={"Authorization": "Bearer " + "b" * 32}).status_code == 403
    for corps in ({}, {"etat": ""}, {"etat": 3}, {"etat": "running", "type": 5}, ["running"]):
        assert client.post("/api/admin/calcul", json=corps, headers=cle).status_code == 422, corps
    r = client.post("/api/admin/calcul", json={"etat": "Stopped", "type": "POP2-HC-8C-16G"}, headers=cle)
    assert r.status_code == 200 and r.json()["ordre"] == "rien" and r.json()["etat"] == "stopped"
    from voilaclip import calcul
    _tache("render", prete_depuis=600, quand=calcul.now())
    r = client.post("/api/admin/calcul", json={"etat": "stopped"}, headers=cle)
    assert r.json()["ordre"] == "allumer" and r.json()["besoin"]["attente"] == 1
    etat = client.get("/api/admin/calcul", headers=cle).json()
    assert etat["machine"]["ordre"] == "allumer" and etat["reglages"]["actif"] is True
    assert etat["empreinte"] == calcul.empreinte() and etat["besoin"]["attente"] == 1


def test_la_page_des_couts_montre_les_heures_de_la_machine(client, actif):
    from voilaclip import calcul, db
    from voilaclip.models import User
    from voilaclip.models_calcul import CalculSession
    login(client, "Régie")
    with db.session() as s:
        s.query(User).filter(User.name == "Régie").one().is_admin = True
    page = html.unescape(client.get("/admin/couts").text)
    assert "Machine de calcul à la demande" in page and "n'a pas été allumée sur cette période" in page
    maintenant = calcul.now()
    with db.session() as s:
        s.add(CalculSession(debut=maintenant - timedelta(hours=5), fin=maintenant - timedelta(hours=3, minutes=30),
                            type="POP2-HC-8C-16G", prix_heure=0.2))
        s.add(CalculSession(debut=maintenant - timedelta(minutes=30), type="POP2-HC-8C-16G", prix_heure=0.2))
    page = html.unescape(client.get("/admin/couts").text)
    assert "POP2-HC-8C-16G" in page and "en cours" in page and "Heures facturées" in page
    assert "n'a pas été allumée" not in page


# ---------------------------------------------------------------- relecture du 16/11 : la décision

def test_une_tache_tenue_par_le_site_ne_garde_pas_la_machine_allumee(actif):
    """Seul le travail DE LA MACHINE la garde allumée : une analyse que mène un worker du site n'y compte pas."""
    assert _ordre("running")["ordre"] == "rien"                      # allumée à 10 h, file vide
    _tache("analyze", statut="running", par="site-web:42")           # le site analyse un live de 4 h
    reponse = _ordre("running", apres=12)
    assert reponse["besoin"]["en_cours"] == 1 and reponse["besoin"]["sur_la_machine"] == 0
    assert reponse["raison"].startswith("plus rien à faire") and reponse["vidange"] is True     # 10 h 12 : vidange
    assert _ordre("running", apres=13.5)["ordre"] == "eteindre"      # pas 11 h 11 comme avant


def test_une_machine_allumee_qui_ne_prend_rien_s_eteint_et_n_est_pas_rallumee(actif, monkeypatch):
    from voilaclip import calcul, db
    from voilaclip.models_calcul import CalculEtat
    calcul.publier_l_empreinte()
    _tache("render", prete_depuis=600)
    _tache("render", prete_depuis=600)
    assert _ordre("stopped")["ordre"] == "allumer"
    assert _ordre("running", apres=1)["raison"] == "au travail"
    assert _ordre("running", apres=11)["ordre"] == "rien"            # 12 minutes pour démarrer
    calcul.noter("sortie", {"code": 75, "raison": "le site attend abc, ce worker a def"})
    reponse = _ordre("running", apres=13)                            # rien pris depuis l'allumage, la file attend
    assert reponse["ordre"] == "eteindre" and "ne prend aucune tâche" in reponse["raison"]
    with db.session() as s:
        memoire = s.get(CalculEtat, "machine").valeur
    assert memoire["en_panne"]["empreinte"] == calcul.empreinte()
    assert "dernière sortie d'un worker : le site attend abc" in memoire["incidents"]["en_panne"]["detail"]
    arretee = _ordre("stopped", apres=15)                            # pas rallumée en boucle
    assert arretee["ordre"] == "rien" and "en panne" in arretee["raison"]
    assert _ordre("stopped", apres=6 * 60 + 14)["ordre"] == "allumer"    # CALCUL_PANNE_H (6 h) passé
    # Une nouvelle version du site : rallumée tout de suite, et son délai de démarrage repart (image à reconstruire).
    assert _ordre("running", apres=6 * 60 + 15)["ordre"] == "rien"
    assert _ordre("running", apres=6 * 60 + 40)["ordre"] == "eteindre"   # de nouveau en panne
    with db.session() as s:
        s.get(CalculEtat, "empreinte").valeur = {"empreinte": "0" * 32}
    assert _ordre("stopped", apres=6 * 60 + 41)["ordre"] == "allumer"
    assert _ordre("running", apres=6 * 60 + 42)["ordre"] == "rien"
    with db.session() as s:
        s.get(CalculEtat, "empreinte").valeur = {"empreinte": "1" * 32}  # mise en production pendant qu'elle tourne
    assert _ordre("running", apres=6 * 60 + 50)["ordre"] == "rien"       # 12 minutes de plus pour reconstruire
    assert _ordre("running", apres=6 * 60 + 61)["ordre"] == "rien"
    assert _ordre("running", apres=6 * 60 + 63)["ordre"] == "eteindre"


def test_une_tache_finie_par_la_machine_entre_deux_passages_compte_comme_du_travail(actif, monkeypatch):
    from voilaclip import calcul
    _tache("render", prete_depuis=600)
    _tache("render", prete_depuis=600)
    _ordre("stopped")
    _ordre("running", apres=1)
    # Une tâche finie juste avant le passage, sur l'horloge de la garde (T0). Avec l'horloge réelle, ce test ne
    # passait que tant que la date réelle précédait T0 : depuis, la machine « allumée » à T0 dépassait le plafond
    # du jour, et la décision disait « eteindre » (constat du 18/11/2026).
    with monkeypatch.context() as m:
        m.setattr(calcul, "now", lambda: T0 + timedelta(minutes=12))
        calcul.noter("travail", {"tache": "render", "par": "calcul-x:1"})
    assert _ordre("running", apres=13)["ordre"] == "rien"                # elle travaille : pas « en panne »


def test_le_plafond_du_jour_eteint_une_machine_allumee(actif, monkeypatch):
    monkeypatch.setenv("CALCUL_HEURES_MAX_JOUR", "1")
    _tache("render", prete_depuis=600)
    _tache("analyze", statut="running", par="calcul-machine:7")
    assert _ordre("running")["ordre"] == "rien"                          # 10 h : allumée, au travail
    reponse = _ordre("running", apres=60)                                # 11 h : plafond atteint, tâche en cours
    assert reponse["ordre"] == "rien" and reponse["vidange"] is True and "plafond" in reponse["raison"]
    from voilaclip import calcul
    assert calcul.peut_prendre() is False                                # plus rien n'est pris
    assert _ordre("running", apres=89)["ordre"] == "rien"
    reponse = _ordre("running", apres=90)                                # 11 h 30 : éteinte même en plein travail
    assert reponse["ordre"] == "eteindre" and "plafond" in reponse["raison"]
    assert _ordre("stopped", apres=91)["ordre"] == "rien"                # et pas rallumée ce jour-là


def test_le_plafond_eteint_aussitot_une_machine_qui_ne_tient_rien(actif, monkeypatch):
    monkeypatch.setenv("CALCUL_HEURES_MAX_JOUR", "1")
    _tache("render", prete_depuis=600)
    _tache("render", prete_depuis=600)
    _ordre("running")
    assert _ordre("running", apres=61)["ordre"] == "eteindre"


def test_les_reglages_hors_bornes_ne_suppriment_jamais_le_plafond(actif, monkeypatch):
    from voilaclip import calcul, db
    from voilaclip.models_calcul import CalculSession
    with db.session() as s:                                              # 9 h 59 déjà facturées aujourd'hui
        s.add(CalculSession(debut=T0.replace(hour=0), fin=T0.replace(hour=9, minute=59), prix_heure=0.2))
    _tache("render", prete_depuis=900)
    _tache("render", prete_depuis=900)
    monkeypatch.setenv("CALCUL_HEURES_MAX_JOUR", "0")                    # « ne plus rien dépenser aujourd'hui »
    assert _ordre("stopped")["ordre"] == "rien"
    assert _ordre("running", apres=1)["ordre"] == "eteindre"
    for illisible in ("-1", "inf", "nan", "1e400", "x"):                  # → le défaut (6) : 10 h > 6 h
        monkeypatch.setenv("CALCUL_HEURES_MAX_JOUR", illisible)
        assert _ordre("stopped", apres=2)["ordre"] == "rien", illisible
    for nom in ("CALCUL_REPOS_MIN", "CALCUL_SEUIL", "CALCUL_DEMARRAGE_MIN", "CALCUL_ATTENTE_MIN", "CALCUL_PANNE_H"):
        for valeur in ("inf", "1e400", "nan", "-3"):
            monkeypatch.setenv(nom, valeur)
            calcul.reglages()                                            # jamais d'OverflowError
        monkeypatch.delenv(nom)
    monkeypatch.setenv("CALCUL_REPOS_MIN", "1e9")
    monkeypatch.setenv("CALCUL_SEUIL", "1e9")
    r = calcul.reglages()
    assert r["repos"] == timedelta(minutes=1440) and r["seuil"] == 1000
    monkeypatch.setenv("CALCUL_DEMARRAGE_MIN", "nan")
    assert calcul.reglages()["demarrage"] == timedelta(minutes=12)


def test_deux_periodes_facturees_ne_peuvent_pas_etre_ouvertes_ensemble(actif):
    from sqlalchemy.exc import IntegrityError

    from voilaclip import calcul, db
    from voilaclip.models_calcul import CalculSession
    _ordre("running")
    with pytest.raises(IntegrityError), db.session() as s:             # l'index unique partiel
        s.add(CalculSession(debut=T0, prix_heure=0.2))
    _ordre("running", apres=1)
    with db.session() as s:
        assert s.query(CalculSession).filter(CalculSession.fin.is_(None)).count() == 1
    _ordre("stopped", apres=60)
    with db.session() as s:
        assert s.query(CalculSession).filter(CalculSession.fin.is_(None)).count() == 0
        assert calcul.heures_du_jour(s, T0 + timedelta(hours=2)) == 1.0
    vus = []
    original = calcul._ligne

    def espion(s, cle, *, verrou=False):
        vus.append((cle, verrou))
        return original(s, cle, verrou=verrou)
    import unittest.mock
    with unittest.mock.patch.object(calcul, "_ligne", espion):
        _ordre("stopped", apres=61)
    assert ("machine", True) in vus                                      # la décision verrouille sa ligne


def test_maintenance_la_decision_ne_touche_plus_a_la_machine(actif, monkeypatch):
    from voilaclip import calcul, db
    monkeypatch.setenv("CALCUL", "maintenance")
    assert _ordre("running")["ordre"] == "rien"                          # installation : jamais éteinte
    assert _ordre("running", apres=60)["raison"].startswith("maintenance")
    monkeypatch.setenv("CALCUL", "0")
    with db.session() as s:                                              # la garde en maintenance (son fichier)
        assert calcul.ordre(s, "running", maintenant=T0 + timedelta(minutes=61), maintenance=True)["ordre"] == "rien"
        assert calcul.heures_du_jour(s, T0 + timedelta(minutes=61)) == round(61 / 60, 3)   # les heures comptent
    assert _ordre("running", apres=62)["ordre"] == "eteindre"            # maintenance finie : CALCUL=0 reprend


def test_lecture_refusee_serveur_inattendu_et_machine_disparue_sont_des_incidents(actif):
    from voilaclip import db
    from voilaclip.models_calcul import CalculEtat, CalculSession
    _ordre("running")
    assert _ordre("illisible", apres=1, erreur="403")["ordre"] == "rien"
    with db.session() as s:
        assert s.query(CalculSession).filter(CalculSession.fin.is_(None)).count() == 1   # rien fermé à l'aveugle
        assert "garde_aveugle" not in s.get(CalculEtat, "machine").valeur["incidents"]
    _ordre("illisible", apres=12, erreur="403")
    with db.session() as s:
        assert "403" in s.get(CalculEtat, "machine").valeur["incidents"]["garde_aveugle"]["detail"]
    _ordre("running", apres=13)
    assert _ordre("refusee", apres=14, erreur="serveur « coolify-prod » sans le nom")["ordre"] == "rien"
    with db.session() as s:
        incidents = s.get(CalculEtat, "machine").valeur["incidents"]
        assert s.query(CalculSession).filter(CalculSession.fin.is_(None)).count() == 1
    assert set(incidents) == {"mauvaise_machine"} and "coolify-prod" in incidents["mauvaise_machine"]["detail"]
    _ordre("absente", apres=15)                                       # vue, puis disparue : identifiant faux ?
    with db.session() as s:
        incidents = s.get(CalculEtat, "machine").valeur["incidents"]
    assert set(incidents) == {"machine_absente"}


# ---------------------------------------------------------------- la veille et l'alerte des administrateurs

@pytest.fixture()
def envois(monkeypatch):
    from voilaclip import alerte_signalements, revenueos
    partis = []
    monkeypatch.setattr(revenueos, "configured", lambda: True)
    monkeypatch.setattr(revenueos, "send", lambda *a: partis.append(a) or True)
    monkeypatch.setattr(alerte_signalements, "destinataires", lambda s: ["admin@example.com"])
    return partis


def test_garde_muette_une_alerte_par_incident_et_par_jour(actif, envois):
    from voilaclip import calcul, db, jobs, pipeline
    from voilaclip.models_calcul import CalculEtat
    assert pipeline.HANDLERS["calcul_veille"] is calcul.veiller and "calcul_veille" in jobs.PERIODIC
    assert "calcul_veille" not in calcul.KINDS                         # jamais prise par la machine
    _ordre("running")                                                   # une période facturée s'ouvre…
    assert calcul.veiller(maintenant=T0 + timedelta(minutes=5)) == [] and envois == []
    assert calcul.veiller(maintenant=T0 + timedelta(minutes=11)) == ["garde_muette"]   # … et la garde se tait
    sujet, texte = envois[0][1], envois[0][2]
    assert "machine de calcul" in sujet and "Garde muette" in texte and "/admin/couts" in texte
    assert calcul.veiller(maintenant=T0 + timedelta(minutes=30)) == [] and len(envois) == 1   # même jour : rien
    assert calcul.veiller(maintenant=T0 + timedelta(days=1)) == ["garde_muette"] and len(envois) == 2
    _ordre("running", apres=24 * 60 + 5)                                # la garde revient
    with db.session() as s:
        assert "garde_muette" not in s.get(CalculEtat, "machine").valeur["incidents"]
    assert calcul.veiller(maintenant=T0 + timedelta(days=1, minutes=6)) == []


def test_sans_destinataire_ni_envoi_rien_ne_part_et_on_reessaie(actif, monkeypatch):
    from voilaclip import calcul, revenueos
    monkeypatch.setattr(revenueos, "configured", lambda: False)
    monkeypatch.setattr(revenueos, "send", lambda *a: pytest.fail("aucun envoi sans configuration"))
    _ordre("running")
    assert calcul.veiller(maintenant=T0 + timedelta(minutes=11)) == []


def test_la_garde_a_sa_propre_cle_qui_n_ouvre_que_ses_routes(client, actif, monkeypatch):
    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token="a" * 32))
    monkeypatch.setenv("CALCUL_GARDE_TOKEN", "g" * 40)
    garde = {"Authorization": "Bearer " + "g" * 40}
    r = client.post("/api/admin/calcul", json={"etat": "stopped", "erreur": "", "maintenance": False}, headers=garde)
    assert r.status_code == 200 and r.json()["ordre"] == "rien"
    assert client.get("/api/admin/calcul", headers=garde).status_code == 200
    assert client.get("/api/admin/comptes", headers=garde).status_code == 403        # rien d'autre de /api/admin
    assert client.post("/api/admin/calcul", json={"etat": "illisible", "erreur": 403}, headers=garde).status_code == 422
    assert client.post("/api/admin/calcul", json={"etat": "x", "maintenance": "oui"}, headers=garde).status_code == 422
    monkeypatch.setenv("CALCUL_GARDE_TOKEN", "court")                  # une clé trop courte n'ouvre rien
    assert client.get("/api/admin/calcul", headers={"Authorization": "Bearer court"}).status_code == 403


def test_la_page_des_couts_dit_le_prix_non_mesure_toute_la_periode_et_la_garde(client, actif, monkeypatch):
    from voilaclip import calcul, db
    from voilaclip.models import User
    from voilaclip.models_calcul import CalculSession
    monkeypatch.delenv("CALCUL_PRIX_HEURE")
    login(client, "Régie")
    with db.session() as s:
        s.query(User).filter(User.name == "Régie").one().is_admin = True
    maintenant = calcul.now()
    with db.session() as s:
        s.add(CalculSession(debut=maintenant - timedelta(days=40), fin=maintenant - timedelta(days=40, hours=-2),
                            type="VIEUX-TYPE", prix_heure=0.2))
        s.add(CalculSession(debut=maintenant - timedelta(hours=3), fin=maintenant - timedelta(hours=2),
                            type="SANS-PRIX", prix_heure=0.0))
    page = html.unescape(client.get("/admin/couts?periode=tout").text)
    assert "VIEUX-TYPE" in page                                         # « tout » n'est pas 30 jours
    assert "non mesuré" in page and "0,00\xa0€" not in page.split("SANS-PRIX")[1][:200]
    assert "La garde n'a encore rien rapporté." in page
    with db.session() as s:                                             # bornée à la période : 24 h sur 48
        s.add(CalculSession(debut=maintenant - timedelta(hours=48), fin=maintenant - timedelta(hours=47),
                            type="AVANT", prix_heure=0.2))
        periodes = calcul.sessions(s, maintenant - timedelta(hours=47, minutes=30), maintenant)
    assert [p["heures"] for p in periodes if p["type"] == "AVANT"] == [0.5]
    monkeypatch.setenv("CALCUL_PRIX_HEURE", "0.3")                     # prix posé après coup : relu pour les sessions à 0
    with db.session() as s:
        sans_prix = [p for p in calcul.sessions(s, maintenant - timedelta(days=1), maintenant) if p["type"] == "SANS-PRIX"]
    assert sans_prix[0]["cout_eur"] == 0.3
    _ordre("running", apres=0)
    page = html.unescape(client.get("/admin/couts").text)
    assert "Dernier rapport de la garde" in page and "Arrêt d'urgence en cours" not in page
    with db.session() as s:
        calcul.ordre(s, "stopped", arret=True)
    assert "Arrêt d'urgence en cours\xa0: la garde éteint" in html.unescape(client.get("/admin/couts").text)


# ---------------------------------------------------------------- les workers distants : version, base, vidange

def test_un_hoquet_de_la_base_n_est_pas_une_autre_version(env, monkeypatch, distant_pret):
    from contextlib import contextmanager

    from sqlalchemy.exc import OperationalError

    from voilaclip import calcul, db, worker
    calcul.publier_l_empreinte()

    @contextmanager
    def en_panne():
        raise OperationalError("select", {}, Exception("connexion perdue"))
        yield
    vraie = db.session
    monkeypatch.setattr(db, "session", en_panne)
    with pytest.raises(calcul.BaseIllisible):
        calcul.verifier()
    assert worker._verifier_ou_sortir() is False                       # pas de sortie 75 : rien n'est réclamé
    assert calcul.peut_prendre() is False
    pauses = []

    def pause(secondes):
        pauses.append(secondes)
        monkeypatch.setattr(db, "session", vraie)                        # la base revient
    monkeypatch.setattr(worker.time, "sleep", pause)
    assert worker._verifier_ou_sortir(attendre=True) is True and pauses == [10]


def test_le_site_publie_son_commit_et_la_machine_l_ecrit_pour_le_superviseur(env, monkeypatch, distant_pret):
    from voilaclip import calcul, storage, worker
    monkeypatch.setenv("SOURCE_COMMIT", "ABCDEF0123456789abcdef0123456789abcdef01")
    calcul.publier_l_empreinte()
    monkeypatch.setattr(calcul, "empreinte", lambda racine=None: "f" * 32)     # cette machine a un autre code
    with pytest.raises(SystemExit) as sortie:
        worker._verifier_ou_sortir()
    assert sortie.value.code == 75
    assert (storage.root() / "attendu").read_text() == "abcdef0123456789abcdef0123456789abcdef01\n"
    monkeypatch.setenv("SOURCE_COMMIT", "pas un commit ; rm -rf /")
    assert calcul.commit_du_code() == ""


def test_l_empreinte_couvre_les_dependances(tmp_path):
    from voilaclip import calcul
    paquet = tmp_path / "app" / "voilaclip"
    paquet.mkdir(parents=True)
    (paquet / "a.py").write_text("x = 1\n")
    sans = calcul.empreinte(paquet)
    (tmp_path / "app" / "requirements.txt").write_text("fastapi==1.0\n")
    avec = calcul.empreinte(paquet)
    (tmp_path / "app" / "requirements.txt").write_text("fastapi==1.1\n")
    assert len({sans, avec, calcul.empreinte(paquet)}) == 3


def test_un_worker_distant_ne_travaille_qu_en_rangement_objet_avec_l_adresse_du_site(env, monkeypatch):
    from voilaclip import calcul, config, storage, worker
    monkeypatch.setattr(worker, "ecouter_l_arret", lambda worker_id: None)
    monkeypatch.setattr(storage, "objet", lambda: False)
    monkeypatch.setattr(sys, "argv", ["worker", "--distant", "--once"])
    with pytest.raises(SystemExit) as sortie:
        worker.main()
    assert sortie.value.code == calcul.CODE_CONFIGURATION == 78
    monkeypatch.setattr(storage, "objet", lambda: True)
    monkeypatch.setattr(storage, "verifier", lambda **kw: {"ok": True, "raison": ""})
    for adresse, attendu in (("http://localhost:8000", "BASE_URL"), ("https://voilaclip.example", "")):
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, base_url=adresse))
        assert attendu in calcul.configuration_distante() if attendu else calcul.configuration_distante() == ""
    monkeypatch.setattr(storage, "verifier", lambda **kw: {"ok": False, "raison": "AccessDenied"})
    assert "AccessDenied" in calcul.configuration_distante()


def test_pendant_une_vidange_un_worker_distant_ne_prend_rien(env, monkeypatch, distant_pret):
    from voilaclip import calcul, db, pipeline, worker
    from voilaclip.models_calcul import CalculEtat
    monkeypatch.setattr(worker, "ecouter_l_arret", lambda worker_id: None)
    calcul.publier_l_empreinte()
    with db.session() as s:
        s.add(CalculEtat(cle="machine", valeur={"vidange_depuis": calcul.now().isoformat()}))
    monkeypatch.setitem(pipeline.HANDLERS, "render", lambda payload: pytest.fail("rien n'est pris en vidange"))
    _tache("render", quand=calcul.now())
    monkeypatch.setattr(sys, "argv", ["worker", "--distant", "--once", "--kinds", "render"])
    worker.main()


def test_une_autre_version_ne_tue_pas_le_worker_occupe(monkeypatch):
    """La machine voit une autre version : plus aucun worker relancé, l'occupé finit sa tâche (signal SIGUSR1 :
    il revérifiera ensuite), personne n'est tué ; la machine sort avec 75 quand tous sont sortis."""
    import signal as signaux
    import threading

    from voilaclip import serve
    monkeypatch.setenv("WORKERS_MONTAGE", "1")
    monkeypatch.setenv("WORKERS_ANALYSE", "1")
    monkeypatch.setattr(serve, "_vider_le_cache_de_la_machine", lambda: None)
    monkeypatch.setattr(serve, "_verifier_stockage", lambda: None)
    monkeypatch.setattr(serve.signal, "signal", lambda *a: None)
    fin_de_l_analyse = threading.Event()
    journal = []

    class Monteur:
        pid = 1

        def wait(self):
            return 75

        def terminate(self):
            journal.append("monteur tué")

        def send_signal(self, signe):
            journal.append(("monteur", signe))

    class Analyseur:
        pid = 2

        def wait(self):
            fin_de_l_analyse.wait(10)
            return 75

        def terminate(self):
            journal.append("analyseur tué")

        def send_signal(self, signe):
            journal.append(("analyseur", signe))
            fin_de_l_analyse.set()             # il finit sa tâche, puis sort avec 75

    monkeypatch.setattr(serve.subprocess, "Popen", lambda cmd, **kw: Monteur() if "render" in cmd else Analyseur())
    serve._autre_version.clear()
    serve._arret.clear()
    serve._fils.clear()
    try:
        with pytest.raises(SystemExit) as sortie:
            serve.main_calcul()
        assert sortie.value.code == 75
        assert ("analyseur", signaux.SIGUSR1) in journal and not any("tué" in str(x) for x in journal)
    finally:
        serve._autre_version.clear()
        serve._arret.clear()
        serve._fils.clear()


def test_la_machine_vide_son_cache_avant_de_lancer_ses_workers(monkeypatch):
    from voilaclip import calcul, serve
    ordre_des_choses = []
    monkeypatch.setattr(calcul, "vider_le_cache", lambda **kw: ordre_des_choses.append(("vider", kw)) or 0)
    monkeypatch.setattr(serve, "plan_calcul", lambda: ordre_des_choses.append("workers") or [])
    monkeypatch.setattr(serve, "_verifier_stockage", lambda: None)
    monkeypatch.setattr(serve.signal, "signal", lambda *a: None)
    serve._fils.clear()
    with pytest.raises(SystemExit):
        serve.main_calcul()
    assert ordre_des_choses == [("vider", {"tout": True}), "workers", ("vider", {"tout": True})]


def test_la_machine_vide_son_cache_en_s_arretant(monkeypatch):
    """Relecture du 17/11 : éteinte, la machine garde son disque (des semaines si CALCUL=0) — rien n'y reste d'une
    vidéo que le site purgera à 7 jours ou d'un espace supprimé. Vidé après la remise des tâches."""
    import threading

    from voilaclip import calcul, serve
    journal = []
    gestionnaires = {}
    fin = threading.Event()

    class Worker:
        pid = 7

        def wait(self, timeout=None):
            fin.wait(5)
            return 0

        def terminate(self):
            journal.append("tâches rendues")
            fin.set()

        def send_signal(self, signe):
            pass
    monkeypatch.setenv("WORKERS_MONTAGE", "1")
    monkeypatch.setenv("WORKERS_ANALYSE", "0")
    monkeypatch.setattr(calcul, "vider_le_cache", lambda **kw: journal.append(("vider", kw)) or 0)
    monkeypatch.setattr(serve, "_verifier_stockage", lambda: None)
    monkeypatch.setattr(serve.subprocess, "Popen", lambda cmd, **kw: Worker())
    monkeypatch.setattr(serve.signal, "signal", lambda signe, f: gestionnaires.__setitem__(signe, f))
    threading.Timer(0.5, lambda: gestionnaires[serve.signal.SIGTERM]()).start()     # « Power off »
    serve._autre_version.clear()
    serve._arret.clear()
    serve._fils.clear()
    try:
        with pytest.raises(SystemExit) as sortie:
            serve.main_calcul()
        assert sortie.value.code == 0
        assert journal == [("vider", {"tout": True}), "tâches rendues", ("vider", {"tout": True})]
    finally:
        serve._autre_version.clear()
        serve._arret.clear()
        serve._fils.clear()
        serve._workers.clear()
        serve._prevenus.clear()


# ---------------------------------------------------------------- relecture du 17/11 (second passage)

def test_une_panne_finie_ne_s_annonce_plus_chaque_jour(actif, envois):
    """Une machine en panne est éteinte et pas rallumée pendant CALCUL_PANNE_H : passé ce délai (ou à une nouvelle
    version du site), la panne est finie — la veille ne l'annonce plus chaque jour à vie."""
    from voilaclip import calcul, db
    from voilaclip.models import Job
    from voilaclip.models_calcul import CalculEtat
    calcul.publier_l_empreinte()
    taches = [_tache("render", prete_depuis=600), _tache("render", prete_depuis=600)]
    _ordre("stopped")
    _ordre("running", apres=1)
    assert _ordre("running", apres=13)["ordre"] == "eteindre"           # en panne
    _ordre("stopped", apres=14)
    assert calcul.veiller(maintenant=T0 + timedelta(minutes=15)) == ["en_panne"]    # annoncée une fois
    with db.session() as s:                                             # le site a fini la file entre-temps
        for tache in taches:
            s.get(Job, tache).status = "done"
    _ordre("stopped", apres=7 * 60)                                     # 7 h plus tard : la panne est finie
    with db.session() as s:
        memoire = s.get(CalculEtat, "machine").valeur
    assert "en_panne" not in memoire["incidents"] and "en_panne" not in memoire
    assert calcul.veiller(maintenant=T0 + timedelta(days=1, minutes=15)) == [] and len(envois) == 1


def test_une_nouvelle_version_finit_la_panne_meme_desactivee(actif, monkeypatch):
    from voilaclip import calcul, db
    from voilaclip.models_calcul import CalculEtat
    calcul.publier_l_empreinte()
    _tache("render", prete_depuis=600)
    _tache("render", prete_depuis=600)
    _ordre("stopped")
    _ordre("running", apres=1)
    assert _ordre("running", apres=13)["ordre"] == "eteindre"
    monkeypatch.setenv("CALCUL", "0")                                   # désactivée après la panne…
    with db.session() as s:
        s.get(CalculEtat, "empreinte").valeur = {"empreinte": "2" * 32}  # … puis une mise en production
    _ordre("stopped", apres=20)
    with db.session() as s:
        assert "en_panne" not in s.get(CalculEtat, "machine").valeur["incidents"]


def test_en_maintenance_une_vidange_d_avant_n_empeche_pas_l_essai_a_la_main(actif, monkeypatch):
    from voilaclip import calcul
    _ordre("stopped")
    _ordre("running", apres=1)
    assert _ordre("running", apres=14)["vidange"] is True and calcul.peut_prendre() is False
    monkeypatch.setenv("CALCUL", "maintenance")                         # dépannage sur la machine
    reponse = _ordre("running", apres=14.5)
    assert reponse["ordre"] == "rien" and reponse["vidange"] is False
    assert calcul.peut_prendre() is True                                # ses workers prennent des tâches


def test_un_arret_d_urgence_ne_fait_pas_croire_a_un_allumage_refuse(actif):
    """La garde éteint et ne rallume plus (fichier « arret ») : le site ne demande pas l'allumage pendant une heure
    pour annoncer ensuite « allumage refusé » aux administrateurs."""
    from voilaclip import db
    from voilaclip.models_calcul import CalculEtat
    _tache("render", prete_depuis=600)
    _tache("render", prete_depuis=600)
    for minute in range(0, 75, 5):
        reponse = _ordre("stopped", apres=minute, arret=True)
        assert reponse["ordre"] == "rien" and "arrêt d'urgence" in reponse["raison"]
    with db.session() as s:
        memoire = s.get(CalculEtat, "machine").valeur
    assert memoire["incidents"] == {} and memoire["arret"] is True
    assert _ordre("stopped", apres=76)["ordre"] == "allumer"            # fichier retiré : la décision reprend


def test_la_route_de_la_garde_transmet_l_arret_d_urgence(client, actif, monkeypatch):
    monkeypatch.setenv("CALCUL_GARDE_TOKEN", "g" * 40)
    _tache("render", prete_depuis=600)
    _tache("render", prete_depuis=600)
    entetes = {"Authorization": "Bearer " + "g" * 40}
    reponse = client.post("/api/admin/calcul", json={"etat": "stopped", "arret": True}, headers=entetes)
    assert reponse.status_code == 200 and reponse.json()["ordre"] == "rien"
    assert client.post("/api/admin/calcul", json={"etat": "stopped", "arret": "oui"}, headers=entetes).status_code == 422


def test_un_commit_inconnu_retire_l_attendu_perime(env):
    """Site construit sans SOURCE_COMMIT : le commit d'avant, écrit pour le superviseur, ne doit pas rester — il le
    reconstruirait sans fin au lieu de retomber sur sa branche."""
    from voilaclip import calcul, storage
    calcul.ecrire_l_attendu("abcdef0123456789")
    assert (storage.root() / "attendu").is_file()
    calcul.ecrire_l_attendu("")
    assert not (storage.root() / "attendu").exists()
