"""L'alerte des administrateurs pour les signalements de contenu : un e-mail par 24 h au plus, jamais pour un robot,
rien du visiteur dans l'e-mail. Transport simulé : aucun e-mail réel ne part."""
import time
from datetime import timedelta

import pytest

ADMIN = "admin@voilaclip-essai.fr"


def _admin(email=ADMIN, nom="Admin"):
    from voilaclip import db, services
    with db.session() as s:
        u = services.login_user(s, email=email, name=nom)
        u.is_admin = True
        return u.id


@pytest.fixture()
def boite(env, monkeypatch):
    """Les e-mails « envoyés » : `[(à, sujet, texte, html, clé, étiquette)]`."""
    from voilaclip import revenueos
    envoyes = []
    monkeypatch.setenv("SIGNALEMENTS_ALERTE", "1")          # comme en production
    monkeypatch.setattr(revenueos, "configured", lambda: True)
    monkeypatch.setattr(revenueos, "send", lambda *a: (envoyes.append(a), True)[1])
    return envoyes


def _signaler(**champs):
    from voilaclip import alerte_signalements, bibliotheque, db
    valeurs = {"lang": "fr", "qualite": "titulaire", "name": "Ayant Droit", "email": "ayant.droit@studio-essai.fr",
               "adresse": "https://voilaclip.fr/p/abc?x=<script>", "oeuvre": "Ma chanson",
               "message": "Ce short reprend mon œuvre : https://piege.example/clique", "bonne_foi": True, **champs}
    with db.session() as s:
        row = bibliotheque.signaler(s, **valeurs)
        if not valeurs.get("motif"):
            alerte_signalements.demander(s)
        return row.id


def _tourner():
    from voilaclip import worker
    return worker.run_one("w", ["signalements_alerte"])


def test_un_signalement_alerte_les_administrateurs_une_fois(boite):
    from voilaclip import alerte_signalements, db
    from voilaclip.models import Job
    from voilaclip.models_creatif import SignalementContenu
    _admin()
    _admin("second@voilaclip-essai.fr", "Second")
    _admin("sans-boite@example.com", "Essai")              # adresse d'essai : jamais d'e-mail
    ids = [_signaler(), _signaler(name="Autre")]
    with db.session() as s:
        assert s.query(Job).filter_by(kind="signalements_alerte", status="queued").count() == 1      # une seule tâche
    assert _tourner() and len(boite) == 2 and {m[0] for m in boite} == {ADMIN, "second@voilaclip-essai.fr"}
    _a, sujet, texte, html, cle, etiquette = boite[0]
    assert "2 signalements de contenu à examiner" in sujet and etiquette == "signalements"
    assert "2 nouveaux signalements de contenu attendent" in texte and "/admin/signalements" in texte
    assert "en tout" not in texte                          # rien d'autre n'attend : le total n'est pas redit
    assert "Ouvrir les signalements\u00a0:\n" in texte      # espace insécable avant les deux-points
    assert "/admin/signalements" in html
    # rien du visiteur : ni nom, ni adresse, ni œuvre, ni message, ni lien
    for interdit in ("Ayant Droit", "studio-essai", "Ma chanson", "piege.example", "<script>", "/p/abc"):
        assert interdit not in texte and interdit not in html and interdit not in sujet
    assert boite[0][4] != boite[1][4] and cle.startswith("voilaclip:signalements:")
    with db.session() as s:
        assert all(s.get(SignalementContenu, i).alerte_le is not None for i in ids)
        assert alerte_signalements.en_attente(s) == []
    assert not _tourner()                                    # rien d'autre en file


def test_au_plus_une_alerte_par_vingt_quatre_heures(boite):
    from voilaclip import db, jobs
    from voilaclip.models import Job
    from voilaclip.models_creatif import SignalementContenu
    _admin()
    premier = _signaler()
    assert _tourner() and len(boite) == 1 and "1 signalement de contenu à examiner" in boite[0][1]
    # deux autres signalements dans la journée : aucune alerte de plus, la tâche attend la fin des 24 h
    _signaler(name="Deux")
    _signaler(name="Trois")
    assert _tourner() and len(boite) == 1
    with db.session() as s:
        tache = s.query(Job).filter_by(kind="signalements_alerte", status="queued").one()
        attente = jobs.utc(tache.run_after) - jobs.now()
        assert tache.attempts == 0
        assert timedelta(hours=23, minutes=55) < attente <= timedelta(hours=24, minutes=2)
        # le lendemain : une alerte, qui dit tout ce qui s'est accumulé
        s.get(SignalementContenu, premier).alerte_le = jobs.now() - timedelta(hours=25)
        tache.run_after = jobs.now()
    # Le sujet dit TOUT ce qui attend (le premier, annoncé hier, n'est toujours pas classé) : le nombre que montre
    # la page d'administration. Le texte dit les nouveaux, puis le total.
    assert _tourner() and len(boite) == 2 and "3 signalements de contenu à examiner" in boite[1][1]
    assert "2 nouveaux signalements de contenu attendent" in boite[1][2]
    assert "3 sont à examiner en tout" in boite[1][2] and "3 sont à examiner en tout" in boite[1][3]


def test_jamais_d_alerte_pour_un_robot_ni_pour_un_signalement_deja_classe(boite, client):
    from voilaclip import db
    from voilaclip.models import Job
    from voilaclip.models_creatif import SignalementContenu
    _admin()
    # par la page publique : un envoi trop rapide et un champ piège rempli sont gardés, sans alerte
    base = {"langue": "fr", "qualite": "titulaire", "name": "Robot", "email": "robot@studio-essai.fr",
            "adresse": "https://voilaclip.fr/p/x", "oeuvre": "", "message": "Un message assez long pour passer.",
            "bonne_foi": "oui", "consent": "oui"}
    client.post("/signaler-un-contenu", data={**base, "started": str(int(time.time())), "website": ""})
    client.post("/signaler-un-contenu", data={**base, "started": str(int(time.time()) - 30),
                                              "website": "http://spam.example"})
    with db.session() as s:
        assert s.query(SignalementContenu).count() == 2
        assert s.query(Job).filter_by(kind="signalements_alerte").count() == 0
    # un envoi ordinaire, par la même page : l'alerte est mise en file
    client.post("/signaler-un-contenu", data={**base, "name": "Vraie personne",
                                              "started": str(int(time.time()) - 30), "website": ""})
    with db.session() as s:
        assert s.query(Job).filter_by(kind="signalements_alerte", status="queued").count() == 1
        # … mais l'administrateur le classe avant que la tâche passe : plus rien à dire
        for row in s.query(SignalementContenu).filter_by(motif=""):
            row.statut = "sans_suite"
    assert _tourner() and boite == []


def test_sans_destinataire_ou_envoi_en_panne_rien_n_est_marque_ni_oublie(boite, monkeypatch):
    from voilaclip import alerte_signalements, db, jobs, revenueos
    from voilaclip.models import Job
    _signaler()
    assert _tourner() and boite == []                        # aucun administrateur avec adresse (préproduction) : rien
    with db.session() as s:
        assert len(alerte_signalements.en_attente(s)) == 1
        tache = s.query(Job).filter_by(kind="signalements_alerte").one()
        # … mais rien n'est oublié : la tâche repasse demain (un administrateur aura peut-être une adresse)
        assert tache.status == "queued" and tache.attempts == 0
        assert timedelta(hours=23) < jobs.utc(tache.run_after) - jobs.now() <= timedelta(hours=24, minutes=2)
        tache.run_after = jobs.now()
    _admin()
    _signaler(name="Suivant")
    monkeypatch.setattr(revenueos, "send", lambda *a: False)     # l'envoi ne part pas (panne) : reporté d'une heure,
    for essai in range(6):                                       # aussi longtemps que la panne dure, jamais abandonné
        assert _tourner()
        with db.session() as s:
            tache = s.query(Job).filter_by(kind="signalements_alerte").one()
            assert tache.status == "queued" and tache.attempts == 0, essai
            assert "aucun e-mail n'est parti" in tache.error and len(alerte_signalements.en_attente(s)) == 2
            assert timedelta(minutes=55) < jobs.utc(tache.run_after) - jobs.now() <= timedelta(minutes=61)
            tache.run_after = jobs.now()
    monkeypatch.setattr(revenueos, "send", lambda *a: (boite.append(a), True)[1])
    assert _tourner() and len(boite) == 1 and "2 signalements" in boite[0][1]
    with db.session() as s:
        assert s.query(Job).filter_by(kind="signalements_alerte").one().status == "done"


def test_un_signalement_arrive_pendant_l_envoi_n_est_pas_oublie(boite, monkeypatch):
    """Relecture du 16/11/2026 : la tâche en cours tenait la clé, le nouveau signalement n'en mettait pas d'autre en
    file, et la tâche finissait sans lui : il n'était jamais annoncé."""
    from voilaclip import alerte_signalements, db, jobs, revenueos
    from voilaclip.models import Job
    from voilaclip.models_creatif import SignalementContenu
    _admin()
    premier = _signaler()

    def envoyer(*a):
        boite.append(a)
        _signaler(name="Pendant l'envoi")                    # un second ayant droit, pendant que l'e-mail part
        return True
    monkeypatch.setattr(revenueos, "send", envoyer)
    assert _tourner() and len(boite) == 1 and "1 signalement de contenu" in boite[0][1]
    with db.session() as s:
        assert s.get(SignalementContenu, premier).alerte_le is not None
        assert len(alerte_signalements.en_attente(s)) == 1   # celui arrivé pendant l'envoi
        tache = s.query(Job).filter_by(kind="signalements_alerte").one()      # la même tâche, remise en file
        assert tache.status == "queued" and tache.attempts == 0
        assert timedelta(hours=23, minutes=55) < jobs.utc(tache.run_after) - jobs.now() <= timedelta(hours=24, minutes=2)
        s.get(SignalementContenu, premier).alerte_le = jobs.now() - timedelta(hours=25)     # le lendemain
        tache.run_after = jobs.now()
    monkeypatch.setattr(revenueos, "send", lambda *a: (boite.append(a), True)[1])
    assert _tourner() and len(boite) == 2 and "2 signalements de contenu à examiner" in boite[1][1]
    assert "Un nouveau signalement de contenu attend" in boite[1][2] and "2 sont à examiner en tout" in boite[1][2]
    with db.session() as s:
        assert alerte_signalements.en_attente(s) == [] and alerte_signalements.a_examiner(s) == 2
        assert s.query(Job).filter_by(kind="signalements_alerte").one().status == "done"


def test_deux_signalements_au_meme_instant_ne_se_perdent_pas(client, boite, monkeypatch):
    """Relecture du 16/11/2026 : la mise en file de l'alerte peut perdre une course sur sa clé et annuler la session ;
    le signalement est donc validé AVANT. Ici la course est simulée : la mise en file annule la session."""
    import time as _time

    from voilaclip import alerte_signalements, db
    from voilaclip.models_creatif import SignalementContenu

    def perdre_la_course(s):
        s.rollback()                                         # ce que fait jobs.enqueue quand l'autre a gagné
    monkeypatch.setattr(alerte_signalements, "demander", perdre_la_course)
    client.post("/signaler-un-contenu", data={
        "langue": "fr", "qualite": "titulaire", "name": "Ayant Droit", "email": "ayant.droit@studio-essai.fr",
        "adresse": "https://voilaclip.fr/p/x", "oeuvre": "", "message": "Un message assez long pour passer.",
        "bonne_foi": "oui", "consent": "oui", "started": str(int(_time.time()) - 30), "website": ""})
    with db.session() as s:
        assert s.query(SignalementContenu).count() == 1      # le signalement est là, quoi qu'il arrive à l'alerte


def test_l_alerte_ne_part_que_la_ou_elle_est_allumee(boite, monkeypatch):
    """Relecture du 16/11/2026 : en préproduction, un administrateur connecté avec sa vraie adresse aurait reçu un
    vrai e-mail pour un signalement d'essai. Éteinte par défaut ; allumée sur la production seulement."""
    from voilaclip import alerte_signalements, db
    _admin()
    _signaler()
    for valeur in ("0", "", "oui"):
        monkeypatch.setenv("SIGNALEMENTS_ALERTE", valeur)
        assert not alerte_signalements.allumee()
        with db.session() as s:
            from voilaclip.models import Job
            s.query(Job).filter_by(kind="signalements_alerte").one().run_after = alerte_signalements.now()
        assert _tourner() and boite == []
    monkeypatch.delenv("SIGNALEMENTS_ALERTE")
    assert not alerte_signalements.allumee()
    with db.session() as s:
        assert len(alerte_signalements.en_attente(s)) == 1      # rien n'est marqué « dit » : il le sera en production
