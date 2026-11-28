"""La fin de l'essai (voilaclip/essai.py) : bandeau à chaque moment de l'essai, rappels par e-mail (trois étapes,
idempotence, exclusions, lien d'arrêt), proposition de la formule au-dessus quand les heures du mois sont épuisées.
Transport simulé : aucun e-mail ne part, aucun appel au prestataire de paiement."""
from datetime import timedelta

import pytest
from conftest import login

ADRESSE = "lea@voilaclip-essai.fr"


@pytest.fixture()
def boite(env, monkeypatch):
    """Les e-mails « envoyés » : `[(à, sujet, texte, html, clé, étiquette)]`."""
    from voilaclip import revenueos
    envoyes = []
    monkeypatch.setattr(revenueos, "configured", lambda: True)
    monkeypatch.setattr(revenueos, "send", lambda *a: (envoyes.append(a), True)[1])
    return envoyes


def _espace(email=ADRESSE, nom="Léa", reste=timedelta(days=10), **reglages):
    from voilaclip import db, services
    from voilaclip.models import Account, now
    with db.session() as s:
        user = services.login_user(s, email=email, name=nom)
        account = s.get(Account, user.account_id)
        account.trial_ends_at = now() + reste
        if reglages:
            account.settings = {**(account.settings or {}), **reglages}
        return account.id


def _fin_dans(account_id, reste):
    from voilaclip import db
    from voilaclip.models import Account, now
    with db.session() as s:
        s.get(Account, account_id).trial_ends_at = now() + reste


def _fin_le(account_id, jours):
    """Fin de l'essai dans `jours` jours du calendrier, à 23:59:59 au fuseau de l'espace (jamais déjà passée)."""
    from datetime import UTC

    from voilaclip import db, fuseau
    from voilaclip.models import Account, now
    with db.session() as s:
        account = s.get(Account, account_id)
        jour = fuseau.local(now(), fuseau.de(account)).replace(hour=23, minute=59, second=59, microsecond=0)
        account.trial_ends_at = (jour + timedelta(days=jours)).astimezone(UTC)


def _videos(account_id, heures=2.5, shorts=4):
    """Une vidéo analysée de `heures` h et `shorts` shorts prêts (plus un short en échec, qui ne compte pas)."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        src = Source(account_id=account_id, kind="upload", title="Live", status="ready", duration=heures * 3600)
        s.add(src)
        s.flush()
        for i in range(shorts + 1):
            m = Moment(account_id=account_id, source_id=src.id, start=i * 60.0, end=i * 60.0 + 30, peak=i * 60.0 + 10)
            s.add(m)
            s.flush()
            s.add(Short(account_id=account_id, source_id=src.id, moment_id=m.id,
                        status="ready" if i < shorts else "failed"))


def _tourner():
    from voilaclip import essai
    return essai.tache({})


@pytest.fixture()
def horloge(monkeypatch):
    """Le temps qui passe pour les rappels (la date de fin reste la même) : `horloge(timedelta(days=7))`."""
    from voilaclip import essai, models
    reel = models.now

    def avancer(de):
        monkeypatch.setattr(essai, "now", lambda: reel() + de)
    return avancer


# ---------------------------------------------------------------- les trois étapes

def test_les_trois_etapes_partent_une_fois_chacune_avec_les_chiffres_de_l_espace(boite, horloge):
    from voilaclip import db
    from voilaclip.models import Account
    acc = _espace(reste=timedelta(days=10))
    _videos(acc)
    assert _tourner() == {"envoyes": 0} and boite == []                 # trop tôt : rien
    horloge(timedelta(days=7))                                          # 3 jours avant la fin
    assert _tourner() == {"envoyes": 1}
    a, sujet, texte, html, cle, tag = boite[-1]
    assert a == ADRESSE and tag == "essai-j3" and "se termine bientôt" in sujet
    assert "2,5\u00a0heures de tes vidéos" in texte                     # chiffres vrais, propres à l'espace
    assert "4 shorts t'ont été proposés" in texte                         # le short en échec ne compte pas
    assert "http://testserver/app/abonnement" in texte and "/app/abonnement" in html
    assert "19 € TTC par mois" in texte and "Choisir une formule :" in texte
    assert f"http://testserver/rappels-essai/{acc}/" in texte and "Ne plus recevoir ces rappels" in html
    assert cle.startswith(f"voilaclip:essai:{acc}:") and cle.endswith(":j3")
    assert _tourner() == {"envoyes": 0} and len(boite) == 1             # relancée : rien deux fois
    horloge(timedelta(days=9, hours=4))                               # la veille
    assert _tourner() == {"envoyes": 1} and boite[-1][5] == "essai-veille"
    assert "ne pourras plus importer ni analyser" in boite[-1][2]
    assert _tourner() == {"envoyes": 0}
    horloge(timedelta(days=11, hours=2))                              # le lendemain de la fin
    assert _tourner() == {"envoyes": 1}
    a, sujet, texte, html, cle, tag = boite[-1]
    assert tag == "essai-fin" and "est terminé" in sujet and "télécharger" in texte
    assert _tourner() == {"envoyes": 0} and len(boite) == 3
    with db.session() as s:
        envoyes = s.get(Account, acc).settings["rappels_essai"]["envoyes"]
    assert set(envoyes) == {"j3", "veille", "fin"}
    horloge(timedelta(days=40))                                       # longtemps après : plus rien
    assert _tourner() == {"envoyes": 0}


def test_une_etape_passee_n_est_pas_rattrapee_et_rien_ne_part_sans_video_inventee(boite):
    acc = _espace(reste=timedelta(hours=10))                             # inscrit tard : on est déjà la veille
    assert _tourner() == {"envoyes": 1} and boite[-1][5] == "essai-veille"
    assert "Tu n'as pas encore envoyé de vidéo" in boite[-1][2] and "heure" not in boite[-1][2].split("\n\n")[2]
    _fin_dans(acc, timedelta(days=3))
    # Essai prolongé par un administrateur (nouvelle date de fin) : le cycle repart, j3 part de nouveau.
    assert _tourner() == {"envoyes": 1} and boite[-1][5] == "essai-j3"


def test_l_envoi_qui_echoue_n_est_pas_note_et_repart_au_passage_suivant(env, monkeypatch):
    from voilaclip import revenueos
    envois = []
    monkeypatch.setattr(revenueos, "configured", lambda: True)
    monkeypatch.setattr(revenueos, "send", lambda *a: (envois.append(a), False)[1])
    _espace(reste=timedelta(days=3))
    assert _tourner() == {"envoyes": 0} and len(envois) == 1
    monkeypatch.setattr(revenueos, "send", lambda *a: (envois.append(a), True)[1])
    assert _tourner() == {"envoyes": 1} and len(envois) == 2 and envois[0][4] == envois[1][4]   # même clé


def test_sans_envoi_configure_rien_n_est_tente(env, monkeypatch):
    from voilaclip import revenueos
    appels = []
    monkeypatch.setattr(revenueos, "send", lambda *a: appels.append(a))
    _espace(reste=timedelta(days=3))
    assert _tourner() == {"envoyes": 0} and appels == []


def test_la_langue_du_proprietaire_est_celle_de_l_e_mail(boite):
    from voilaclip import db
    from voilaclip.models import User
    _espace(reste=timedelta(days=3))
    with db.session() as s:
        s.query(User).filter_by(email=ADRESSE).one().lang = "de"
    _tourner()
    assert "Test" in boite[-1][1] and "Hallo," in boite[-1][2] and "inkl. MwSt." in boite[-1][2]


# ---------------------------------------------------------------- exclusions

@pytest.mark.parametrize("cas", ["interne", "illimite", "paie", "abonnement_en_cours", "coupes", "adresse_essai",
                                 "adresse_fabriquee", "non_verifiee"])
def test_exclusions(boite, cas):
    from voilaclip import db, essai
    from voilaclip.models import Account, User
    email = {"adresse_essai": "lea@example.com", "adresse_fabriquee": "invite+x@voilaclip.invalid"}.get(cas, ADRESSE)
    reglages = {"interne": {"interne": True}, "illimite": {"heures_illimitees": True},
                "abonnement_en_cours": {"abonnement": {"statut": "incomplete"}},
                "coupes": {"rappels_essai": {"coupes": True}}}.get(cas, {})
    acc = _espace(email=email, reste=timedelta(days=3), **reglages)
    with db.session() as s:
        account = s.get(Account, acc)
        if cas == "paie":
            account.plan = "createur"
        if cas == "non_verifiee":                     # compte à mot de passe, adresse jamais prouvée
            user = s.query(User).filter_by(account_id=acc).one()
            user.password_hash, user.email_verified_at = "x", None
    assert _tourner() == {"envoyes": 0} and boite == [], cas
    with db.session() as s:
        account = s.get(Account, acc)
        assert essai.exclusion(s, account, essai.proprietaire(s, acc)) is not None, cas
        assert essai.rappeler(s, account).startswith("rien"), cas


def test_un_membre_invite_ne_recoit_rien_seul_le_proprietaire(boite):
    from voilaclip import db
    from voilaclip.models import User
    acc = _espace(reste=timedelta(days=3))
    with db.session() as s:
        s.add(User(account_id=acc, email="membre@voilaclip-essai.fr", name="Membre", role="membre"))
    _tourner()
    assert [m[0] for m in boite] == [ADRESSE]


# ---------------------------------------------------------------- arrêt des rappels

def test_le_lien_de_l_e_mail_coupe_les_rappels_sans_connexion(client, boite):
    from voilaclip import db, essai
    from voilaclip.models import Account
    acc = _espace(reste=timedelta(days=3))
    lien = essai.lien_arret(acc).replace("http://testserver", "")
    page = client.get(lien)
    assert page.status_code == 200 and 'id="arret-rappels"' in page.text
    assert page.headers["X-Robots-Tag"] == "noindex, nofollow" and page.headers["Cache-Control"] == "no-store"
    with db.session() as s:
        assert not essai.coupes(s.get(Account, acc))            # ouvrir la page ne change rien
    fait = client.post(lien)
    assert fait.status_code == 200 and 'id="rappels-coupes"' in fait.text
    with db.session() as s:
        assert essai.coupes(s.get(Account, acc))
    assert _tourner() == {"envoyes": 0} and boite == []
    faux = client.post(f"/rappels-essai/{acc}/{'0' * 32}")
    assert 'id="lien-invalide"' in faux.text
    autre = _espace(email="autre@voilaclip-essai.fr", nom="Autre", reste=timedelta(days=3))
    client.post(f"/rappels-essai/{autre}/{essai.jeton(acc)}")   # le jeton d'un espace ne vaut pas pour un autre
    with db.session() as s:
        assert not essai.coupes(s.get(Account, autre))


def test_le_reglage_de_la_page_compte(client, boite):
    from voilaclip import db, essai
    from voilaclip.models import Account, User
    login(client, "Compte")
    page = client.get("/app/compte")
    assert 'id="rappels"' in page.text and "Ne plus recevoir ces rappels" in page.text
    client.post("/app/compte/rappels-essai", data={"recevoir": "0"})
    with db.session() as s:
        user = s.query(User).filter_by(name="Compte").one()
        assert essai.coupes(s.get(Account, user.account_id))
    assert "Recevoir de nouveau ces rappels" in client.get("/app/compte").text
    client.post("/app/compte/rappels-essai", data={"recevoir": "1"})
    with db.session() as s:
        assert not essai.coupes(s.get(Account, user.account_id))
        s.get(Account, user.account_id).plan = "pro"
    assert 'id="rappels"' not in client.get("/app/compte").text    # l'espace paie : plus de section


# ---------------------------------------------------------------- bandeau

def _compte_connecte(client, nom="Bandeau"):
    from voilaclip import db
    from voilaclip.models import User
    login(client, nom)
    with db.session() as s:
        return s.query(User).filter_by(name=nom).one().account_id


def _bandeau(client, chemin="/app"):
    import re
    texte = client.get(chemin).text
    m = re.search(r'<div class="([^"]*)" role="status" id="bandeau-essai" data-genre="(\w+)">(.*?)</div>', texte,
                  re.DOTALL)
    return (m.group(2), m.group(1), m.group(3)) if m else None


def test_le_bandeau_a_chaque_moment_de_l_essai(client):
    from voilaclip import db
    from voilaclip.models import Account
    acc = _compte_connecte(client)
    genre, classes, corps = _bandeau(client)                              # inscription : 14 jours
    assert genre == "essai" and "flash--ok" not in classes                # discret
    assert "il te reste 14 jours" in corps or "il te reste 14 jours" in corps
    assert 'href="/app/abonnement"' in corps and "Choisir une formule" in corps and "btn--sec" in corps
    _fin_le(acc, 4)
    assert _bandeau(client)[:2] == ("essai", "flash bandeau")              # encore discret à 4 jours
    _fin_le(acc, 3)
    genre, classes, corps = _bandeau(client)
    assert genre == "essai_fin" and "flash--ok" in classes and "btn--pri" in corps   # visible les 3 derniers jours
    assert "dans 3 jours" in corps
    assert "Créateur à partir de 19\u00a0€ TTC par mois" in corps and "23:59" in corps
    _fin_le(acc, 1)
    assert "Ton essai se termine demain" in _bandeau(client)[2]           # jamais « dans 2 jours » pour demain
    _fin_le(acc, 0)
    genre, _c, corps = _bandeau(client)
    assert genre == "essai_fin" and "se termine aujourd&#39;hui" in corps
    _fin_dans(acc, timedelta(hours=-1))
    genre, classes, corps = _bandeau(client)
    assert genre == "termine" and "flash--ok" in classes
    assert "ne peux plus importer ni analyser" in corps and "télécharger" in corps   # bloqué, et ce qui reste
    assert 'href="/app/abonnement"' in corps
    sur_la_page = _bandeau(client, "/app/abonnement") or ("", "", "")
    assert "Choisir une formule" not in sur_la_page[2]                   # pas de bouton sur la page même
    with db.session() as s:                                               # l'espace paie : plus de bandeau
        s.get(Account, acc).plan = "createur"
    assert _bandeau(client) is None
    with db.session() as s:
        account = s.get(Account, acc)
        account.plan, account.settings = "essai", {**account.settings, "heures_illimitees": True}
    assert _bandeau(client) is None                                       # espace sans plafond : rien


def test_le_bandeau_est_traduit(client):
    from voilaclip import db
    from voilaclip.models import User
    _compte_connecte(client, "Anglais")
    with db.session() as s:
        s.query(User).filter_by(name="Anglais").one().lang = "en"
    genre, _c, corps = _bandeau(client)
    assert genre == "essai" and "Free trial: 14 days left" in corps and "Choose a plan" in corps


# ---------------------------------------------------------------- heures épuisées : la formule au-dessus

def test_heures_epuisees_la_formule_au_dessus_avec_le_bouton_du_paiement(client, monkeypatch):
    import dataclasses

    from voilaclip import config, db
    from voilaclip.models import Account
    acc = _compte_connecte(client, "Heures")
    with db.session() as s:
        s.get(Account, acc).plan = "createur"
    _videos(acc, heures=20, shorts=1)                                    # les 20 h de Créateur
    genre, _c, corps = _bandeau(client)
    assert genre == "heures" and "20,0\u00a0h utilisées sur 20\u00a0h" in corps
    assert "Pro" in corps and "39 € TTC par mois" in corps and "60 h de vidéo par mois" in corps
    assert "/app/abonnement" in corps                                    # paiement fermé ici : vers les formules
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_secret_key="sk_test_essai"))
    _g, _c, corps = _bandeau(client)
    assert 'action="/app/abonnement/pro"' in corps and "Passer à Pro" in corps   # le bouton mène au paiement
    with db.session() as s:                              # déjà abonné : le portail, jamais un 2e abonnement
        account = s.get(Account, acc)
        account.settings = {**account.settings, "abonnement": {"client": "cus_1", "abonnement": "sub_1",
                                                                "statut": "active"}}
    _g, _c, corps = _bandeau(client)
    assert 'action="/app/abonnement/portail"' in corps and 'action="/app/abonnement/pro"' not in corps
    with db.session() as s:
        s.get(Account, acc).plan = "studio"
    assert _bandeau(client) is None                                       # 20 h sur 200 : rien à proposer
    _videos(acc, heures=180, shorts=1)
    _g, _c, corps = _bandeau(client)
    assert "plus grande formule" in corps and "<form" not in corps


def test_un_refus_faute_d_heures_montre_la_proposition(client):
    from voilaclip import billing, db
    from voilaclip.models import Source
    acc = _compte_connecte(client, "Refus")
    _videos(acc, heures=4, shorts=1)                                     # 4 h sur 5 : pas encore épuisées
    assert _bandeau(client)[0] == "essai"
    with db.session() as s:          # une vidéo de 3 h du mois dernier, à relancer : 4 + 3 > 5, refusée
        src = Source(account_id=acc, kind="upload", title="Long", status="ready", duration=3 * 3600,
                     file_path="x.mp4", created_at=billing.month_start() - timedelta(days=2))
        s.add(src)
        s.flush()
        src_id = src.id
    r = client.post(f"/app/sources/{src_id}/analyser", data={"game": "generic", "shorts_wanted": 5},
                    follow_redirects=False)
    assert r.status_code == 303
    page = client.get(r.headers["location"]).text
    assert "Quota de la formule" in page                                  # le refus reste dit
    import re
    m = re.search(r'id="bandeau-essai" data-genre="(\w+)">(.*?)</div>', page, re.DOTALL)
    assert m and m.group(1) == "heures" and "Créateur" in m.group(2) and "19\u00a0€ TTC par mois" in m.group(2)
    assert "20\u00a0h de vidéo par mois" in m.group(2)
    assert _bandeau(client)[0] == "essai"                                # une fois montrée, la proposition s'efface


def test_un_membre_invite_ne_voit_pas_le_bouton_du_paiement(client, monkeypatch):
    import dataclasses

    from voilaclip import config, db
    from voilaclip.models import Account, User
    acc = _compte_connecte(client, "Membre")
    _videos(acc, heures=5, shorts=1)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_secret_key="sk_test_essai"))
    assert 'action="/app/abonnement/createur"' in _bandeau(client)[2]
    with db.session() as s:
        s.query(User).filter_by(account_id=acc).one().role = "membre"
        assert s.get(Account, acc) is not None
    genre, _c, corps = _bandeau(client)
    assert genre == "heures" and "<form" not in corps and "Seul le propriétaire" in corps


# ---------------------------------------------------------------- relecture : défauts trouvés et corrigés

def test_le_bilan_ne_dit_jamais_aucune_video_quand_il_y_en_a(boite):
    """Une vidéo de 20 min (0,3 h) ou une vidéo pas encore analysée : jamais « tu n'as pas encore envoyé de vidéo »."""
    from voilaclip import db
    from voilaclip.models import Source
    acc = _espace(reste=timedelta(days=3))
    _videos(acc, heures=20 / 60, shorts=2)
    _tourner()
    corps = boite[-1][2]
    assert "a déjà analysé 20 minutes de tes vidéos" in corps or "a déjà analysé 20 minutes de tes vidéos" in corps
    assert "pas encore envoyé" not in corps and "2 shorts t'ont été proposés" in corps
    autre = _espace(email="autre@voilaclip-essai.fr", nom="Autre", reste=timedelta(days=3))
    with db.session() as s:                                               # envoyée, analyse en échec
        s.add(Source(account_id=autre, kind="upload", title="Live", status="failed", duration=3600))
    _tourner()
    corps = [m for m in boite if m[0] == "autre@voilaclip-essai.fr"][-1][2]
    assert "Aucune de tes vidéos n'a encore été analysée jusqu'au bout." in corps
    assert "pas encore envoyé" not in corps and "heure" not in corps.split("\n\n")[2]


@pytest.mark.parametrize("sub", [{"statut": "incomplete"}, {"statut": "active"},
                                 {"client": "cus_1", "abonnement": "sub_1", "statut": "incomplete"}])
def test_paiement_en_attente_ni_compte_a_rebours_ni_second_paiement(client, monkeypatch, sub):
    """Abonnement pris pendant l'essai, formule pas encore ouverte (prélèvement en attente) : le bandeau ne pousse
    plus à « Choisir une formule » (un second abonnement), ni pendant l'essai, ni une fois l'essai fini."""
    import dataclasses

    from voilaclip import config, db
    from voilaclip.models import Account
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_secret_key="sk_test_essai"))
    acc = _compte_connecte(client, "Attente")
    with db.session() as s:
        account = s.get(Account, acc)
        account.settings = {**(account.settings or {}), "abonnement": sub}
    assert _bandeau(client) is None
    _fin_le(acc, 1)
    assert _bandeau(client) is None
    _fin_dans(acc, timedelta(hours=-1))
    assert _bandeau(client) is None
    _fin_dans(acc, timedelta(days=5))
    _videos(acc, heures=5, shorts=1)                                     # heures du mois épuisées
    b = _bandeau(client)
    if sub.get("client"):
        assert b[0] == "heures" and 'action="/app/abonnement/portail"' in b[2]
        assert 'action="/app/abonnement/createur"' not in b[2]
    else:
        assert b is None
