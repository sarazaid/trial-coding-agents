"""Correctifs de l'audit de sécurité du 16/11/2026, angle « identités, sessions, comptes et équipes »
(/srv/orchestre/runs/audit-comptes). Chaque test rejoue le constat de bout en bout, comme l'auditeur l'a fait.
Les aides et les simulations (e-mails, Google) sont celles de tests/test_comptes.py ; aucun appel réseau."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests import test_comptes as tc
from tests.conftest import login

H = tc.H
MDP, AUTRE_MDP = tc.MDP, tc.AUTRE_MDP
_leger = tc._leger      # hachage allégé, compteurs de débit et sonde Google remis à zéro (fixture automatique)
boite = tc.boite        # l'envoi d'e-mails est « configuré », les messages arrivent dans une liste


def _proprietaire(client, boite, email="lea@sukoplay.fr", nom="SuKoPlay"):
    """Une personne inscrite dont l'adresse est confirmée (depuis sa propre session)."""
    assert tc._inscrire(client, email, nom=nom).headers["location"] == "/app"
    assert client.post(tc._chemin(boite[-1]), follow_redirects=False).headers["location"] == "/app"
    return tc._personne(email=email)


def _lien_d_equipe(proprietaire, nom: str = "") -> str:
    page = H(proprietaire.post("/app/equipe/inviter", data={"nom": nom}).text)
    return page.split('id="lien-invitation">', 1)[1].split("<", 1)[0].split("testserver", 1)[1]


def _navigateur(client, adresse_ip: str) -> TestClient:
    """Un autre navigateur, depuis une autre adresse réseau."""
    autre = TestClient(client.app, base_url="http://testserver", client=(adresse_ip, 50000))
    autre.headers.update({"Origin": "http://testserver"})
    return autre


def _place_dans_l_espace(victime_id: str, account_id: str) -> None:
    """L'état laissé par le constat avant correction : le compte pré-créé est membre de l'espace de l'attaquant
    (aujourd'hui, `invitation_use` le refuse ; des comptes de production peuvent déjà être dans cet état)."""
    from voilaclip import db, equipe
    from voilaclip.models import User

    with db.session() as s:
        equipe.move_user(s, s.get(User, victime_id), account_id, "membre")


def _cles_et_lien_de_l_attaquant(account_id: str, victime_id: str) -> str:
    """Un jeton d'API de l'espace, et un lien de partage créé depuis le compte pré-créé : rend l'id du lien."""
    from voilaclip import db, security
    from voilaclip.models import ApiToken
    from voilaclip.models_partage import ShareLink

    with db.session() as s:
        s.add(ApiToken(account_id=account_id, token_hash=security.hash_token("tok-attaquant"), label="OBS"))
        lien = ShareLink(account_id=account_id, created_by=victime_id, token_hash=security.hash_token("p-victime"))
        s.add(lien)
        s.flush()
        return lien.id


def _etat_apres_reprise(attaquant, victime_id: str, lien_id: str) -> None:
    from voilaclip import db
    from voilaclip.models import ApiToken, User
    from voilaclip.models_partage import ShareLink

    with db.session() as s:
        victime = s.get(User, victime_id)
        assert victime.account_id != attaquant.account_id and victime.role == "owner"
        assert s.query(ApiToken).filter(ApiToken.account_id == attaquant.account_id).count() == 0
        assert s.get(ShareLink, lien_id).revoked_at is not None
        assert s.get(User, attaquant.id).role == "owner"


# ---------------------------------------------------------------- 1. compte pré-créé placé dans l'équipe d'autrui

def test_rejoindre_une_equipe_demande_une_adresse_verifiee(client, boite):
    attaquant = client
    _proprietaire(attaquant, boite, "attaquant@sukoplay.fr")
    lien = _lien_d_equipe(attaquant, "Léa")
    second = tc._autre(client)
    assert tc._inscrire(second, "victime@gmail.com", "le-secret-de-l-intrus").headers["location"] == "/app"
    r = second.post(lien, follow_redirects=False)
    assert r.headers["location"] == "/app/compte" and "Confirme d'abord ton adresse" in tc._messages(second, "/app/compte")
    assert tc._personne(email="victime@gmail.com").account_id != tc._personne(email="attaquant@sukoplay.fr").account_id
    from voilaclip import db
    from voilaclip.models import Invitation
    with db.session() as s:
        assert s.query(Invitation).one().used_at is None          # le lien reste valable pour la bonne personne


def test_reprise_par_mot_de_passe_oublie_sort_de_l_equipe_d_autrui(client, boite):
    attaquant_nav = client
    attaquant = _proprietaire(attaquant_nav, boite, "attaquant@sukoplay.fr")
    second = tc._autre(client)
    tc._inscrire(second, "victime@gmail.com", "le-secret-de-l-intrus")
    piege = tc._personne(email="victime@gmail.com")
    _place_dans_l_espace(piege.id, attaquant.account_id)
    lien_id = _cles_et_lien_de_l_attaquant(attaquant.account_id, piege.id)
    # La vraie personne : « mot de passe oublié ».
    victime = tc._autre(client)
    victime.post("/mot-de-passe", data={"email": "victime@gmail.com"})
    r = victime.post(tc._chemin(boite[-1]), data={"password": MDP}, follow_redirects=False)
    assert r.headers["location"] == "/app"
    assert "ne fait plus partie de l'espace «\u00a0SuKoPlay\u00a0»" in tc._messages(victime, "/app")
    assert tc._connecte(victime) and not tc._connecte(second)
    _etat_apres_reprise(attaquant, piege.id, lien_id)
    assert "victime@gmail.com" not in H(attaquant_nav.get("/app/equipe").text)


def test_reprise_par_google_sort_de_l_equipe_d_autrui(client, boite, monkeypatch):
    tc._google(monkeypatch)
    attaquant = _proprietaire(client, boite, "attaquant@sukoplay.fr")
    second = tc._autre(client)
    tc._inscrire(second, "victime@gmail.com", "le-secret-de-l-intrus")
    piege = tc._personne(email="victime@gmail.com")
    _place_dans_l_espace(piege.id, attaquant.account_id)
    lien_id = _cles_et_lien_de_l_attaquant(attaquant.account_id, piege.id)
    victime = tc._autre(client)
    r = tc._retour(victime, monkeypatch, sub="g-victime", email="victime@gmail.com")
    assert r.headers["location"] == "/app"
    assert "ne fait plus partie de l'espace «\u00a0SuKoPlay\u00a0»" in tc._messages(victime, "/app")
    assert tc._connecte(victime) and not tc._connecte(second)
    assert tc._personne(email="victime@gmail.com").google_sub == "g-victime"
    _etat_apres_reprise(attaquant, piege.id, lien_id)


def test_reprise_d_un_compte_seul_dans_son_espace_ne_change_rien_d_autre(client, boite):
    """Le cas ordinaire (personne seule dans son espace) : elle y reste, sans message d'équipe."""
    tc._inscrire(client, "lea@sukoplay.fr", "le-secret-de-l-intrus")
    avant = tc._personne(email="lea@sukoplay.fr")
    lea = tc._autre(client)
    lea.post("/mot-de-passe", data={"email": "lea@sukoplay.fr"})
    assert lea.post(tc._chemin(boite[-1]), data={"password": MDP}, follow_redirects=False).headers["location"] == "/app"
    apres = tc._personne(email="lea@sukoplay.fr")
    assert apres.account_id == avant.account_id and apres.role == "owner"
    assert "ne fait plus partie" not in tc._messages(lea, "/app")


# ---------------------------------------------------------------- 3. plafond d'inscriptions du jour

def test_le_plafond_du_jour_ne_compte_que_les_vraies_inscriptions(client, boite, monkeypatch):
    from voilaclip import comptes, db

    tc._reglages(monkeypatch, signups_per_day=2)
    lea = client
    _proprietaire(lea, boite)                                   # 1 inscription prouvée
    # Les personnes qu'elle fait entrer elle-même dans son équipe ne sont pas des inscriptions.
    for nom in ("Max", "Zoé", "Kim"):
        assert tc._autre(client).post(_lien_d_equipe(lea, nom), follow_redirects=False).headers["location"] == "/app"
    # Des inscriptions jamais confirmées non plus (n'importe qui peut en faire à la chaîne).
    for i in range(3):
        tc._inscrire(tc._autre(client), f"robot{i}@sukoplay.fr")
    with db.session() as s:
        assert comptes.signup_mode(s) == "ouvert"
    # Une adresse confirmée compte.
    robot = tc._autre(client)
    tc._connecter(robot, "robot0@sukoplay.fr")
    verif = next(m for m in boite if m["to"] == "robot0@sukoplay.fr")
    assert robot.post(tc._chemin(verif), follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        assert comptes.signup_mode(s) == "plafond"


# ---------------------------------------------------------------- 3. connexion bloquée par n'importe qui

def test_des_echecs_ailleurs_ne_bloquent_pas_la_vraie_personne(client):
    tc._inscrire(client)
    client.post("/auth/deconnexion")
    intrus = _navigateur(client, "198.51.100.66")
    for _ in range(20):
        tc._connecter(intrus, mdp="pas-le-bon-secret")
    assert "Trop d'essais" in tc._messages(intrus)
    lea = _navigateur(client, "203.0.113.7")
    assert tc._connecter(lea).headers["location"] == "/app" and tc._connecte(lea)


def test_un_plafond_large_par_adresse_tient_contre_les_essais_repartis(client):
    tc._inscrire(client)
    client.post("/auth/deconnexion")
    for i in range(60):
        tc._connecter(_navigateur(client, f"198.51.100.{i}"), mdp="pas-le-bon-secret")
    lea = _navigateur(client, "203.0.113.7")
    assert tc._connecter(lea).headers["location"] == "/connexion" and "Trop d'essais" in tc._messages(lea)


# ---------------------------------------------------------------- 3. déconnexion, sessions, comptes liés

def _copie(client) -> TestClient:
    copie = tc._autre(client)
    copie.cookies.set("vc_session", client.cookies.get("vc_session"))
    return copie


def test_se_deconnecter_ferme_la_session_meme_copiee(client):
    tc._inscrire(client)
    ailleurs = tc._autre(client)
    assert tc._connecter(ailleurs).headers["location"] == "/app"
    copie = _copie(client)
    assert tc._connecte(copie)
    client.post("/auth/deconnexion")
    assert not tc._connecte(client) and not tc._connecte(copie)
    assert tc._connecte(ailleurs)                      # se déconnecter ici ne ferme pas les autres appareils


def test_me_deconnecter_partout(client):
    tc._inscrire(client)
    ailleurs = tc._autre(client)
    tc._connecter(ailleurs)
    assert 'action="/app/compte/sessions/fermer"' in H(client.get("/app/compte").text)
    r = client.post("/app/compte/sessions/fermer", follow_redirects=False)
    assert r.headers["location"] == "/connexion" and "Toutes tes sessions sont fermées" in tc._messages(client)
    assert not tc._connecte(client) and not tc._connecte(ailleurs)
    assert tc._connecter(ailleurs).headers["location"] == "/app"


def test_delier_google_seulement_s_il_reste_un_moyen_de_connexion(client, monkeypatch):
    tc._google(monkeypatch)
    login(client, "Jérémy")
    tc._retour(client, monkeypatch, but="lier", sub="g-jeremy", email="jeremy@sukoplay.fr")
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        s.scalar(select(User).where(User.name == "Jérémy")).twitch_id = None
    # Google est son seul moyen d'entrer (connexion de développement mise à part) : refus.
    tc._reglages(monkeypatch, dev_login=False)
    page = H(client.get("/app/compte").text)
    assert 'action="/app/compte/google/delier"' not in page
    r = client.post("/app/compte/google/delier", follow_redirects=False)
    assert r.headers["location"] == "/app/compte" and "seul moyen de te connecter" in tc._messages(client, "/app/compte")
    assert tc._personne(name="Jérémy").google_sub == "g-jeremy"
    # Un mot de passe posé : Google se délie.
    client.post("/app/compte/mot-de-passe", data={"nouveau": AUTRE_MDP})
    assert 'action="/app/compte/google/delier"' in H(client.get("/app/compte").text)
    r = client.post("/app/compte/google/delier", follow_redirects=False)
    assert r.headers["location"] == "/app/compte" and "Google est délié" in tc._messages(client, "/app/compte")
    assert tc._personne(name="Jérémy").google_sub is None and tc._connecte(client)


def test_delier_twitch_seulement_s_il_reste_un_moyen_de_connexion(client, monkeypatch):
    from voilaclip import db
    from voilaclip.models import User

    tc._google(monkeypatch)
    login(client, "Kaz")
    with db.session() as s:
        s.scalar(select(User).where(User.name == "Kaz")).twitch_id = "tw-kaz"
    tc._reglages(monkeypatch, dev_login=False)
    assert client.post("/app/compte/twitch/delier", follow_redirects=False).headers["location"] == "/app/compte"
    assert tc._personne(name="Kaz").twitch_id == "tw-kaz"
    tc._retour(client, monkeypatch, but="lier", sub="g-kaz", email="kaz@sukoplay.fr")
    assert 'action="/app/compte/twitch/delier"' in H(client.get("/app/compte").text)
    client.post("/app/compte/twitch/delier")
    assert tc._personne(name="Kaz").twitch_id is None and tc._personne(name="Kaz").google_sub == "g-kaz"


# ---------------------------------------------------------------- 3. un propriétaire rejoint une autre équipe

def test_un_proprietaire_qui_rejoint_une_autre_equipe_laisse_un_proprietaire(client, boite):
    from voilaclip import db
    from voilaclip.models import User

    lea_nav = client
    lea = _proprietaire(lea_nav, boite)
    assert tc._autre(client).post(_lien_d_equipe(lea_nav, "Max"), follow_redirects=False).headers["location"] == "/app"
    zoe_nav = tc._autre(client)
    _proprietaire(zoe_nav, boite, "zoe@sukoplay.fr", "Zoé")
    lien = _lien_d_equipe(zoe_nav)
    assert lea_nav.post(lien, follow_redirects=False).headers["location"] == "/app"
    assert "devient propriétaire de ton ancien espace" in tc._messages(lea_nav, "/app")
    with db.session() as s:
        restants = s.scalars(select(User).where(User.account_id == lea.account_id)).all()
        assert [(u.name, u.role) for u in restants] == [("Max", "owner")]


def test_un_proprietaire_seul_avec_des_videos_ne_rejoint_pas_une_autre_equipe(client, boite):
    from voilaclip import db
    from voilaclip.models import Invitation, Source

    lea_nav = client
    lea = _proprietaire(lea_nav, boite)
    with db.session() as s:
        s.add(Source(account_id=lea.account_id, kind="upload", title="Mon live", status="ready"))
    zoe_nav = tc._autre(client)
    _proprietaire(zoe_nav, boite, "zoe@sukoplay.fr", "Zoé")
    lien = _lien_d_equipe(zoe_nav)
    assert lea_nav.post(lien, follow_redirects=False).headers["location"] == "/app"
    assert "Ton espace contient encore des vidéos" in tc._messages(lea_nav, "/app")
    assert tc._personne(email="lea@sukoplay.fr").account_id == lea.account_id
    with db.session() as s:
        assert s.query(Invitation).one().used_at is None


# ---------------------------------------------------------------- 3. le statut d'administrateur se retire

def test_le_statut_d_administrateur_suit_admin_emails(client, boite, monkeypatch):
    tc._reglages(monkeypatch, admin_emails=("chef@sukoplay.fr",))
    _proprietaire(client, boite, "chef@sukoplay.fr")
    assert tc._personne(email="chef@sukoplay.fr").is_admin and client.get("/admin").status_code == 200
    # Retiré de la liste : la session ouverte perd l'administration tout de suite…
    tc._reglages(monkeypatch, admin_emails=("autre@sukoplay.fr",))
    assert client.get("/admin").status_code == 404
    # … et le statut est recalculé à la connexion suivante.
    client.post("/auth/deconnexion")
    assert tc._connecter(client, "chef@sukoplay.fr").headers["location"] == "/app"
    assert not tc._personne(email="chef@sukoplay.fr").is_admin
    # Remis dans la liste : l'adresse est prouvée, l'administration revient à la connexion.
    tc._reglages(monkeypatch, admin_emails=("chef@sukoplay.fr",))
    client.post("/auth/deconnexion")
    tc._connecter(client, "chef@sukoplay.fr")
    assert tc._personne(email="chef@sukoplay.fr").is_admin and client.get("/admin").status_code == 200


# ---------------------------------------------------------------- relecture du lot « comptes »

def test_un_administrateur_retire_de_la_liste_ne_recoit_plus_les_alertes(client, boite, monkeypatch):
    """Le statut se retire aussi pour les alertes de signalements (voilaclip/alerte_signalements.py), pas
    seulement pour /admin : une adresse sortie d'ADMIN_EMAILS ne se reconnecte peut-être jamais."""
    from voilaclip import alerte_signalements, db

    tc._reglages(monkeypatch, admin_emails=("chef@sukoplay.fr",))
    _proprietaire(client, boite, "chef@sukoplay.fr")
    with db.session() as s:
        assert alerte_signalements.destinataires(s) == ["chef@sukoplay.fr"]
    tc._reglages(monkeypatch, admin_emails=("autre@sukoplay.fr",))
    with db.session() as s:
        assert alerte_signalements.destinataires(s) == []
    tc._reglages(monkeypatch, admin_emails=())                 # liste vide : le statut en base vaut seul
    with db.session() as s:
        assert alerte_signalements.destinataires(s) == ["chef@sukoplay.fr"]


def test_un_proprietaire_avec_un_abonnement_ne_part_pas_meme_avec_des_membres(client, boite):
    """Sinon l'abonnement continue de courir sur SA carte, dans un espace qu'il ne peut plus gérer ni résilier,
    et le membre qui hérite de l'espace voit sa facturation dans le portail."""
    from voilaclip import db
    from voilaclip.models import Account, Invitation

    lea = _proprietaire(client, boite)
    assert tc._autre(client).post(_lien_d_equipe(client, "Max"), follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        espace = s.get(Account, lea.account_id)
        espace.plan, espace.settings = "pro", {**(espace.settings or {}), "abonnement": {"statut": "active"}}
    zoe = tc._autre(client)
    _proprietaire(zoe, boite, "zoe@sukoplay.fr", "Zoé")
    lien = _lien_d_equipe(zoe)
    assert client.post(lien, follow_redirects=False).headers["location"] == "/app"
    assert "abonnement en cours" in tc._messages(client, "/app")
    lea_apres = tc._personne(email="lea@sukoplay.fr")
    assert lea_apres.account_id == lea.account_id and lea_apres.role == "owner"
    with db.session() as s:
        assert s.query(Invitation).filter(Invitation.account_id != lea.account_id).one().used_at is None


def test_une_session_fermee_ne_change_plus_la_langue_du_compte(client):
    """`/langue` lit la session elle-même : une session fermée (« Se déconnecter », copie du cookie) ou d'une
    époque passée (« Me déconnecter partout ») n'écrit plus rien dans le compte."""
    tc._inscrire(client)
    copie = _copie(client)
    client.post("/auth/deconnexion")
    copie.post("/langue", data={"langue": "de"})
    assert tc._personne(email="lea@sukoplay.fr").lang != "de"
    tc._connecter(client)
    ancienne = _copie(client)
    client.post("/app/compte/sessions/fermer")
    ancienne.post("/langue", data={"langue": "it"})
    assert tc._personne(email="lea@sukoplay.fr").lang != "it"
    tc._connecter(client)
    client.post("/langue", data={"langue": "es"})
    assert tc._personne(email="lea@sukoplay.fr").lang == "es"            # une session ouverte, elle, le peut
