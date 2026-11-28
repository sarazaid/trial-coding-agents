"""Essais d'intrusion sur les comptes ouverts au public : chaque test rejoue une attaque de bout en bout
(prise de compte préparée, lien détourné, élévation de rôle, session qui survit, journal bavard…).
Les aides et les simulations (e-mails, Google) sont celles de tests/test_comptes.py ; aucun appel réseau."""
import logging
import time
from datetime import timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tests import test_comptes as tc

H = tc.H
MDP, AUTRE_MDP = tc.MDP, tc.AUTRE_MDP
SECRET_INTRUS = "le-secret-de-l-intrus"
_leger = tc._leger      # hachage allégé, compteurs de débit et sonde Google remis à zéro (fixture automatique)
boite = tc.boite        # l'envoi d'e-mails est « configuré », les messages arrivent dans une liste


def _proprietaire(client, boite, email="lea@sukoplay.fr", nom="SuKoPlay"):
    """Une personne inscrite dont l'adresse est confirmée (depuis sa propre session)."""
    assert tc._inscrire(client, email, nom=nom).headers["location"] == "/app"
    assert client.post(tc._chemin(boite[-1]), follow_redirects=False).headers["location"] == "/app"
    return tc._personne(email=email)


def _lien_d_equipe(proprietaire, nom: str) -> str:
    page = H(proprietaire.post("/app/equipe/inviter", data={"nom": nom}).text)
    return page.split('id="lien-invitation">', 1)[1].split("<", 1)[0].split("testserver", 1)[1]


def _equipier(client, proprietaire, nom: str) -> TestClient:
    """Une personne invitée sans adresse, entrée dans l'espace depuis un autre navigateur."""
    navigateur = tc._autre(client)
    assert navigateur.post(_lien_d_equipe(proprietaire, nom), follow_redirects=False).headers["location"] == "/app"
    return navigateur


def _secret(navigateur, chemin: str, cle: str):
    """Crée un jeton d'API ou une clé de direct et rend ce que la page des réglages en montrera : la session
    ne le garde que chiffré et daté (`appui._stash`), on le lit donc comme le serveur le lit."""
    import json

    from voilaclip import security

    assert navigateur.post(chemin, follow_redirects=False).status_code == 303
    garde = tc._session(navigateur).get(cle)
    return json.loads(security.decrypt(garde))["v"] if garde else None


def _marqueur(client, jeton: str) -> int:
    return client.post("/api/markers", headers={"Authorization": f"Bearer {jeton}"}).status_code


def _direct(client, cle: dict) -> int:
    from conftest import RECEPTEUR
    return client.post("/api/live/auth", json={"path": cle["path"], "password": cle["key"],
                                               "action": "publish"}, headers=RECEPTEUR).status_code


# ---------------------------------------------------------------- ce qui tient (attaques sans succès)

def test_tient_redirections_apres_connexion(client):
    """`suite=` ne sort jamais du site ni de l'application, et ne casse pas l'en-tête de redirection."""
    tc._inscrire(client)
    client.post("/auth/deconnexion")
    for suite in ("https://evil.example", "//evil.example", "/\\evil.example", "/app//evil.example",
                  "/apphttps://evil.example", "/connexion", "javascript:alert(1)", "/app\r\nSet-Cookie: x=1",
                  "/app/%2F%2Fevil.example", "\\\\evil.example", "/app@evil.example"):
        navigateur = tc._autre(client)
        navigateur.get("/connexion", params={"suite": suite})
        cible = tc._connecter(navigateur).headers["location"]
        assert cible.startswith("/app") and "//" not in cible and "\r" not in cible and "\n" not in cible, suite
        assert "set-cookie: x=1" not in str(navigateur.get("/app").headers).lower()


def test_tient_formulaires_sans_origine(client, boite):
    """Aucun formulaire sensible n'accepte un POST venu d'ailleurs : origine absente, « null », autre site."""
    _proprietaire(client, boite)
    sans_origine = TestClient(client.app, base_url="http://testserver")
    sans_origine.cookies.set("vc_session", client.cookies.get("vc_session"))
    assert sans_origine.get("/app", follow_redirects=False).status_code == 200      # la session, elle, est bien là
    chemins = ("/connexion", "/inscription", "/mot-de-passe", "/auth/deconnexion", "/app/compte/supprimer",
               "/app/compte/mot-de-passe", "/app/compte/adresse", "/app/compte/verification", "/app/equipe/inviter",
               "/app/equipe/quitter", "/app/reglages/jeton", "/app/reglages/direct", "/auth/dev", "/langue",
               "/api/sources/import", "/api/uploads", "/invitation/inv_x", "/auth/lien/cx_x", "/auth/verification/cx_x",
               "/auth/mot-de-passe/cx_x")
    for chemin in chemins:
        assert sans_origine.post(chemin, data={"password": MDP}).status_code == 403, chemin
        for origine in ("null", "https://evil.example", "http://testserver.evil.example", "http://evil.example/testserver",
                        "http://testserver@evil.example"):
            r = client.post(chemin, data={"password": MDP}, headers={"Origin": origine})
            assert r.status_code == 403, (chemin, origine)
    assert tc._personne(email="lea@sukoplay.fr") is not None and tc._connecte(client)


def test_tient_un_membre_ne_s_eleve_pas(client, boite, monkeypatch):
    """Un membre invité n'invite pas, ne retire pas la propriétaire, n'annule rien, ne devient ni propriétaire ni
    administrateur de la plateforme ; la propriétaire d'un autre espace n'agit pas sur celui-ci."""
    from voilaclip import db
    from voilaclip.models import Invitation

    tc._reglages(monkeypatch, admin_emails=("chef@asphere.fr",))
    lea = _proprietaire(client, boite)
    max_ = _equipier(client, client, "Max")
    membre = tc._personne(name="Max")
    assert membre.account_id == lea.account_id and membre.role == "membre" and not membre.is_admin
    _lien_d_equipe(client, "En attente")
    with db.session() as s:
        attente = s.query(Invitation).filter(Invitation.used_at.is_(None)).one().id
    zoe = tc._autre(client)
    _proprietaire(zoe, boite, "zoe@sukoplay.fr", "Zoé")
    for intrus in (max_, zoe):
        intrus.post("/app/equipe/inviter", data={"nom": "Complice", "role": "owner", "account_id": lea.account_id})
        intrus.post(f"/app/equipe/membres/{lea.id}/retirer", data={"role": "owner"})
        intrus.post(f"/app/equipe/invitations/{attente}/annuler")
        intrus.post("/app/compte/mot-de-passe", data={"nouveau": MDP, "role": "owner", "is_admin": "1"})
    zoe.post(f"/app/equipe/membres/{membre.id}/retirer")
    with db.session() as s:
        en_attente = s.query(Invitation).filter(Invitation.used_at.is_(None)).all()
        assert [i.id for i in en_attente if i.account_id == lea.account_id] == [attente]
        assert [i.role for i in en_attente if i.account_id != lea.account_id] == ["membre"]   # celle de Zoé, chez elle
    apres, proprietaire = tc._personne(id=membre.id), tc._personne(id=lea.id)
    assert apres.account_id == lea.account_id and apres.role == "membre" and not apres.is_admin
    assert proprietaire.account_id == lea.account_id and proprietaire.role == "owner"
    # Le membre supprime son compte : l'espace, sa propriétaire et l'invitation en attente restent.
    assert max_.post("/app/compte/supprimer", data={"confirmation": "SUPPRIMER"},
                     follow_redirects=False).headers["location"] == "/"
    assert tc._personne(id=membre.id) is None and tc._personne(id=lea.id).account_id == lea.account_id
    assert tc._connecte(client) and not tc._connecte(max_)
    with db.session() as s:
        assert s.get(Invitation, attente) is not None


def test_tient_noms_hostiles_dans_les_pages_et_les_courriels(client, boite):
    """Un nom de chaîne ou de personne hostile ne devient ni balise dans une page, ni en-tête ou lien d'e-mail."""
    hostile = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'
    tc._inscrire(client, nom=hostile)
    client.post(tc._chemin(boite[0]))
    boite.clear()
    client.post("/app/equipe/inviter", data={"nom": "<b>Max</b> https://evil.example\r\nBcc: tiers@example.org",
                                             "email": "max@sukoplay.fr"})
    message = boite[0]
    assert message["to"] == "max@sukoplay.fr"
    for champ in ("subject", "text", "html"):
        assert "<script" not in message[champ] and "<img" not in message[champ] and "<b>" not in message[champ]
        assert "evil.example" not in message[champ] and "Bcc:" not in message[champ]
    assert "\r" not in message["subject"] and "\n" not in message["subject"]
    assert client.post("/app/equipe/inviter", data={"email": "max@sukoplay.fr\r\nBcc: tiers@example.org"},
                       follow_redirects=False).status_code == 303 and len(boite) == 1
    for chemin in ("/app", "/app/equipe", "/app/compte", tc._chemin(message)):
        page = tc._autre(client).get(chemin).text if chemin.startswith("/invitation") else client.get(chemin).text
        assert "<script>alert(1)" not in page and "<img src=x" not in page and "<b>Max" not in page, chemin


def test_tient_mots_de_passe_et_saisies_extremes(client):
    """Un mot de passe d'un mégaoctet, des octets invalides ou nuls : une réponse normale, vite, jamais une erreur 500."""
    tc._inscrire(client)
    client.post("/auth/deconnexion")
    debut = time.monotonic()
    r = client.post("/connexion", data={"email": "lea@sukoplay.fr", "password": "x" * 1_000_000}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/connexion" and time.monotonic() - debut < 5
    for corps in (b"email=lea%40sukoplay.fr&password=%ED%A0%80%00%FF%FE", b"email=%00%FF&password=%00",
                  b"email=lea%40sukoplay.fr%00&password=" + tc.MDP.encode()):
        r = client.post("/connexion", content=corps, headers={"Content-Type": "application/x-www-form-urlencoded"},
                        follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/connexion", corps
    assert tc._inscrire(tc._autre(client), "max@sukoplay.fr", "x" * 1_000_000).status_code == 400
    assert tc._personne(email="max@sukoplay.fr") is None
    assert tc._connecter(client).headers["location"] == "/app"
    r = client.post("/app/compte/mot-de-passe", data={"actuel": "x" * 1_000_000, "nouveau": AUTRE_MDP},
                    follow_redirects=False)
    assert r.status_code == 303 and tc._personne(email="lea@sukoplay.fr").session_epoch in (0, None)


# ---------------------------------------------------------------- vérification : seulement depuis la session du compte

def test_le_lien_de_verification_ne_confirme_rien_sans_la_session_du_compte(client, boite, monkeypatch):
    """Un intrus crée un compte à l'adresse d'autrui (ici celle d'un administrateur) et garde sa session ouverte.
    La vraie personne reçoit l'e-mail « Confirme ton adresse » et clique : si ce clic suffisait, le compte de
    l'intrus deviendrait un compte vérifié — et administrateur de la plateforme."""
    tc._reglages(monkeypatch, admin_emails=("chef@asphere.fr",))
    intrus = client
    assert tc._inscrire(intrus, "chef@asphere.fr", SECRET_INTRUS).headers["location"] == "/app"
    chemin = tc._chemin(boite[0])
    chef = tc._autre(client)
    r = chef.post(chemin, follow_redirects=False)
    piege = tc._personne(email="chef@asphere.fr")
    assert piege.email_verified_at is None and not piege.is_admin
    assert r.status_code == 303 and r.headers["location"] == "/connexion"
    page = H(chef.get(chemin).text)
    assert f'action="{chemin}"' not in page and "Connecte-toi" in page          # pas de bouton sans la session
    # La session d'un AUTRE compte ne confirme pas davantage.
    max_ = tc._autre(client)
    tc._inscrire(max_, "max@sukoplay.fr")
    assert f'action="{chemin}"' not in H(max_.get(chemin).text)
    assert max_.post(chemin, follow_redirects=False).headers["location"] == "/app/compte"
    piege = tc._personne(email="chef@asphere.fr")
    assert piege.email_verified_at is None and not piege.is_admin
    # La vraie personne, elle, passe par « Mot de passe oublié » : le compte devient le sien, à elle seule.
    chef.post("/mot-de-passe", data={"email": "chef@asphere.fr"})
    assert boite[-1]["tag"] == "mot-de-passe"
    r = chef.post(tc._chemin(boite[-1]), data={"password": MDP}, follow_redirects=False)
    assert r.headers["location"] == "/app" and tc._connecte(chef) and not tc._connecte(intrus)
    apres = tc._personne(email="chef@asphere.fr")
    assert apres.email_verified_at is not None and apres.is_admin
    assert tc._connecter(intrus, "chef@asphere.fr", SECRET_INTRUS).headers["location"] == "/connexion"


def test_verification_depuis_un_autre_appareil_apres_connexion(client, boite):
    """Le lien ouvert sur un autre appareil : on se connecte, on revient sur le lien, on confirme."""
    tc._inscrire(client)
    chemin, jeton = tc._chemin(boite[0]), tc._jeton(boite[0])
    telephone = tc._autre(client)
    assert f'href="/app/compte/verification/{jeton}"' in H(telephone.get(chemin).text)
    r = telephone.get(f"/app/compte/verification/{jeton}", follow_redirects=False)
    assert r.headers["location"] == f"/connexion?suite=/app/compte/verification/{jeton}"
    telephone.get(r.headers["location"])
    r = tc._connecter(telephone)
    assert r.headers["location"] == f"/app/compte/verification/{jeton}"
    assert telephone.get(r.headers["location"], follow_redirects=False).headers["location"] == chemin
    assert f'action="{chemin}"' in H(telephone.get(chemin).text)
    assert tc._personne(email="lea@sukoplay.fr").email_verified_at is None
    assert telephone.post(chemin, follow_redirects=False).headers["location"] == "/app"
    assert tc._personne(email="lea@sukoplay.fr").email_verified_at is not None


# ---------------------------------------------------------------- une adresse sans preuve n'est la clé d'aucun compte

def test_une_adresse_declaree_reste_en_attente_jusqu_a_sa_confirmation(client, boite, monkeypatch):
    """Prise de compte préparée : une personne entrée par invitation (aucun mot de passe, donc rien à
    vérifier) relie SON compte Google, puis déclare l'adresse d'une future cliente. Le jour où celle-ci veut
    s'inscrire, elle apprend qu'« un compte existe déjà », choisit « Mot de passe oublié »… et travaille dans
    un compte où l'intrus entre quand il veut avec Google."""
    _proprietaire(client, boite)
    intrus = _equipier(client, client, "Intrus")
    assert intrus.post("/app/equipe/quitter", follow_redirects=False).headers["location"] == "/app"
    tc._google(monkeypatch)
    r = tc._retour(intrus, monkeypatch, but="lier", sub="g-intrus", email="intrus@gmail.com")
    assert r.headers["location"] == "/app/compte"
    piege = tc._personne(name="Intrus")
    assert piege.google_sub == "g-intrus"
    boite.clear()
    intrus.post("/app/compte/adresse", data={"email": "victime@sukoplay.fr"})
    assert tc._personne(email="victime@sukoplay.fr") is None                # déclarée, pas enregistrée
    assert len(boite) == 1 and boite[0]["to"] == "victime@sukoplay.fr" and boite[0]["tag"] == "verification-adresse"
    assert "victime@sukoplay.fr" in H(intrus.get("/app/compte").text)       # la page dit qu'elle attend sa confirmation
    # La victime reçoit l'e-mail et clique : sans la session de l'intrus, il ne se passe rien.
    victime = tc._autre(client)
    assert victime.post(tc._chemin(boite[0]), follow_redirects=False).headers["location"] == "/connexion"
    assert tc._personne(email="victime@sukoplay.fr") is None
    # « Mot de passe oublié » à cette adresse ne mène nulle part : aucun compte ne la porte.
    victime.post("/mot-de-passe", data={"email": "victime@sukoplay.fr"})
    assert len(boite) == 1
    # Elle s'inscrit normalement : son compte est neuf, à elle seule.
    assert tc._inscrire(victime, "victime@sukoplay.fr").headers["location"] == "/app"
    sien = tc._personne(email="victime@sukoplay.fr")
    assert sien.id != piege.id and sien.google_sub is None and sien.account_id != piege.account_id
    # Le lien en attente ne pose plus cette adresse, même depuis la session de l'intrus.
    intrus.post(tc._chemin(boite[0]))
    assert tc._personne(id=piege.id).email.endswith("@voilaclip.invalid")
    # Et l'identité Google de l'intrus ne mène qu'à son propre compte.
    ailleurs = tc._autre(client)
    assert tc._retour(ailleurs, monkeypatch, sub="g-intrus", email="intrus@gmail.com").headers["location"] == "/app"
    assert tc._session(ailleurs)["uid"] == piege.id


def test_l_adresse_d_une_invitation_d_equipe_n_est_pas_posee_sans_preuve(client, boite):
    """Même prise de compte par l'invitation : la propriétaire invite l'adresse d'autrui et ouvre elle-même le
    lien (il s'affiche chez elle). La personne créée ne doit pas porter cette adresse."""
    _proprietaire(client, boite)
    boite.clear()
    client.post("/app/equipe/inviter", data={"nom": "Victime", "email": "victime@sukoplay.fr"})
    assert boite[0]["to"] == "victime@sukoplay.fr"
    complice = tc._autre(client)
    assert complice.post(tc._chemin(boite[0]), follow_redirects=False).headers["location"] == "/app"
    plante = tc._personne(name="Victime")
    assert plante is not None and plante.email.endswith("@voilaclip.invalid")
    assert tc._personne(email="victime@sukoplay.fr") is None
    # La page Compte lui propose de déclarer son adresse (qu'elle confirmera par le lien reçu).
    assert 'action="/app/compte/adresse"' in H(complice.get("/app/compte").text)
    victime = tc._autre(client)
    assert tc._inscrire(victime, "victime@sukoplay.fr").headers["location"] == "/app"
    assert tc._personne(email="victime@sukoplay.fr").id != plante.id


def test_une_invitation_de_beta_n_ouvre_pas_le_compte_qu_un_autre_a_inscrit(client, boite):
    """Un intrus s'inscrit d'avance, par mot de passe, à l'adresse d'une personne que le fondateur va inviter.
    L'invitation ne doit pas faire entrer la personne invitée dans le compte de l'intrus."""
    from voilaclip import beta, db
    from voilaclip.models import Invitation

    intrus = client
    assert tc._inscrire(intrus, "jeremy@sukoplay.fr", SECRET_INTRUS).headers["location"] == "/app"
    piege = tc._personne(email="jeremy@sukoplay.fr")
    with db.session() as s:
        chemin = beta.create_invitation(s, "Jérémy", "jeremy@sukoplay.fr").split("testserver", 1)[1]
    jeremy = tc._autre(client)
    r = jeremy.post(chemin, follow_redirects=False)
    assert r.headers["location"] == "/connexion" and not tc._connecte(jeremy)
    assert "existe déjà" in tc._messages(jeremy)
    with db.session() as s:
        assert s.query(Invitation).one().used_at is None                    # un refus ne consomme pas le lien
    # Jérémy reprend l'adresse par « Mot de passe oublié » : l'intrus perd mot de passe et session.
    jeremy.post("/mot-de-passe", data={"email": "jeremy@sukoplay.fr"})
    r = jeremy.post(tc._chemin(boite[-1]), data={"password": MDP}, follow_redirects=False)
    assert r.headers["location"] == "/app" and tc._session(jeremy)["uid"] == piege.id and not tc._connecte(intrus)
    assert tc._connecter(intrus, "jeremy@sukoplay.fr", SECRET_INTRUS).headers["location"] == "/connexion"
    # Une personne sans aucun moyen de connexion (entrée par une invitation) : une nouvelle invitation à son
    # adresse la retrouve, comme avant.
    with db.session() as s:
        premier = beta.create_invitation(s, "Zoé", "zoe@sukoplay.fr").split("testserver", 1)[1]
        second = beta.create_invitation(s, "Zoé", "zoe@sukoplay.fr").split("testserver", 1)[1]
    zoe = tc._autre(client)
    assert zoe.post(premier, follow_redirects=False).headers["location"] == "/app"
    assert tc._autre(client).post(second, follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        from voilaclip.models import User
        assert s.query(User).filter_by(email="zoe@sukoplay.fr").count() == 1


# ---------------------------------------------------------------- Google ne rattache que s'il fait autorité

def test_google_ne_rattache_un_compte_existant_que_s_il_fait_autorite_sur_l_adresse(client, boite, monkeypatch):
    """notes/google-connexion.md §8.5 : « vérifiée » par Google ne suffit pas pour entrer dans un compte qui
    existe déjà. Un compte Google ordinaire a pu être créé il y a des années avec une adresse qui a changé
    de mains depuis (ancien salarié, domaine racheté). Google ne fait autorité que sur Gmail et sur les
    domaines Workspace (revendication `hd`)."""
    tc._google(monkeypatch)
    _proprietaire(client, boite)
    client.post("/auth/deconnexion")
    r = tc._retour(client, monkeypatch, sub="g-ancien")                     # ni Gmail, ni `hd`
    assert r.headers["location"] == "/connexion" and "existe déjà" in tc._messages(client)
    assert tc._personne(email="lea@sukoplay.fr").google_sub is None and not tc._connecte(client)
    # Compte jamais vérifié, créé par un intrus : pas de reprise non plus sans autorité (la vraie personne
    # passe par « Mot de passe oublié », preuve par sa boîte).
    intrus = tc._autre(client)
    tc._inscrire(intrus, "zoe@sukoplay.fr", SECRET_INTRUS)
    r = tc._retour(tc._autre(client), monkeypatch, sub="g-zoe", email="zoe@sukoplay.fr")
    assert r.headers["location"] == "/connexion"
    zoe = tc._personne(email="zoe@sukoplay.fr")
    assert zoe.google_sub is None and zoe.password_hash and tc._connecte(intrus)
    # Domaine Workspace (`hd`) : rattaché. Gmail : compte jamais vérifié repris par sa propriétaire.
    r = tc._retour(client, monkeypatch, sub="g-lea", hd="sukoplay.fr")
    assert r.headers["location"] == "/app" and tc._personne(email="lea@sukoplay.fr").google_sub == "g-lea"
    intrus = tc._autre(client)
    tc._inscrire(intrus, "max@gmail.com", SECRET_INTRUS)
    r = tc._retour(tc._autre(client), monkeypatch, sub="g-max", email="max@gmail.com")
    max_ = tc._personne(email="max@gmail.com")
    assert r.headers["location"] == "/app" and max_.google_sub == "g-max" and max_.password_hash is None
    assert not tc._connecte(intrus)
    # Personne nouvelle, adresse quelconque vérifiée par Google : un compte vide ne prend rien à personne.
    r = tc._retour(tc._autre(client), monkeypatch, sub="g-neuf", email="neuf@sukoplay.fr")
    assert r.headers["location"] == "/app" and tc._personne(email="neuf@sukoplay.fr").google_sub == "g-neuf"
    assert tc._compte_nb() == (4, 4)


# ---------------------------------------------------------------- équipe : essais, clés, propriétaire

def test_quitter_un_espace_ne_donne_pas_un_essai_neuf(client, boite):
    """Contournement du plafond d'inscriptions et de la vérification d'adresse : une seule personne vérifiée
    s'invite elle-même (lien sans adresse), entre depuis une autre fenêtre, quitte l'espace — et obtient à
    chaque tour un espace neuf avec 14 jours d'essai, sans adresse ni identité. L'essai d'un espace créé en
    quittant une équipe court depuis l'arrivée de la personne, et n'existe que pour une identité prouvée."""
    from voilaclip import billing, db
    from voilaclip.models import Account, User, now

    lea = _proprietaire(client, boite)
    for tour in range(3):
        clone = _equipier(client, client, f"Clone {tour}")
        assert clone.post("/app/equipe/quitter", follow_redirects=False).headers["location"] == "/app"
    _equipier(client, client, "Clone 9")
    client.post(f"/app/equipe/membres/{tc._personne(name='Clone 9').id}/retirer")       # retiré par la propriétaire
    # Une personne à l'adresse confirmée, arrivée il y a peu : il lui reste la fin de SON essai…
    max_ = tc._autre(client)
    _proprietaire(max_, boite, "max@sukoplay.fr", "Max")
    assert max_.post(_lien_d_equipe(client, "Max"), follow_redirects=False).headers["location"] == "/app"
    assert max_.post("/app/equipe/quitter", follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        clones = s.query(User).filter(User.name.like("Clone %")).all()
        assert len(clones) == 4 and all(c.account_id != lea.account_id and c.role == "owner" for c in clones)
        assert {billing.plan_of(s.get(Account, c.account_id)).key for c in clones} == {"termine"}
        revenu = s.query(User).filter_by(email="max@sukoplay.fr").one()
        espace = s.get(Account, revenu.account_id)
        assert billing.plan_of(espace).key == "essai" and espace.trial_ends_at <= revenu.created_at + timedelta(days=14)
        revenu.created_at = now() - timedelta(days=30)                      # … et plus rien un mois après son arrivée
    assert max_.post(_lien_d_equipe(client, "Max"), follow_redirects=False).headers["location"] == "/app"
    assert max_.post("/app/equipe/quitter", follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        revenu = s.query(User).filter_by(email="max@sukoplay.fr").one()
        assert billing.plan_of(s.get(Account, revenu.account_id)).key == "termine"


def test_retirer_un_membre_revoque_les_cles_de_l_espace(client, boite):
    """Un membre crée un jeton d'API et la clé de direct de l'espace ; retiré de l'équipe, il les garderait :
    marqueurs et direct dans l'espace des autres, sans limite de temps."""
    _proprietaire(client, boite)
    for depart in ("/app/equipe/membres/{id}/retirer", "/app/equipe/quitter"):
        max_ = _equipier(client, client, "Max")
        jeton = _secret(max_, "/app/reglages/jeton", "new_token")
        cle = _secret(max_, "/app/reglages/direct", "new_live_key")
        assert _marqueur(client, jeton) == 200 and _direct(client, cle) == 200
        membre = tc._personne(name="Max")
        (client if "{id}" in depart else max_).post(depart.format(id=membre.id))
        assert tc._personne(name="Max").account_id != membre.account_id
        assert _marqueur(client, jeton) == 401 and _direct(client, cle) == 401, depart
        max_.post("/app/compte/supprimer", data={"confirmation": "SUPPRIMER"})
        assert tc._personne(name="Max") is None


def test_adresse_non_verifiee_ni_jeton_d_api_ni_cle_de_direct(client, boite):
    """Un compte dont l'adresse n'est pas prouvée ne fabrique aucune clé durable (un direct est un traitement
    de vidéo, et une clé survivrait à la reprise du compte par la vraie personne)."""
    from voilaclip import db
    from voilaclip.models import Account, ApiToken

    tc._inscrire(client)
    for chemin, cle in (("/app/reglages/jeton", "new_token"), ("/app/reglages/direct", "new_live_key")):
        r = client.post(chemin, follow_redirects=False)
        assert r.headers["location"] == "/app/compte" and cle not in tc._session(client), chemin
    with db.session() as s:
        assert s.query(ApiToken).count() == 0 and not (s.query(Account).one().settings or {}).get("live")
    client.post(tc._chemin(boite[0]))
    assert _secret(client, "/app/reglages/jeton", "new_token") and _secret(client, "/app/reglages/direct", "new_live_key")


def test_reprise_d_un_compte_les_cles_de_l_intrus_tombent(client, monkeypatch):
    """Sans envoi d'e-mails configuré rien n'est bloqué : l'intrus qui a créé le compte y laisse un jeton
    d'API et une clé de direct. Quand la vraie personne reprend le compte (Google, ou lien de nouveau mot de
    passe), ces clés tombent avec le mot de passe et les sessions de l'intrus."""
    from voilaclip import comptes, comptes_courriel

    tc._google(monkeypatch)
    for adresse, par_google in (("lea@gmail.com", True), ("zoe@sukoplay.fr", False)):
        monkeypatch.setattr(comptes, "mail_enabled", lambda: False)
        intrus = tc._autre(client)
        assert tc._inscrire(intrus, adresse, SECRET_INTRUS).headers["location"] == "/app"
        jeton = _secret(intrus, "/app/reglages/jeton", "new_token")
        cle = _secret(intrus, "/app/reglages/direct", "new_live_key")
        assert _marqueur(client, jeton) == 200 and _direct(client, cle) == 200
        vraie = tc._autre(client)
        if par_google:
            assert tc._retour(vraie, monkeypatch, sub="g-" + adresse, email=adresse).headers["location"] == "/app"
        else:
            recus: list[dict] = []
            monkeypatch.setattr(comptes, "mail_enabled", lambda: True)
            monkeypatch.setattr(comptes_courriel, "deliver", lambda message, recus=recus: recus.append(message) or True)
            vraie.post("/mot-de-passe", data={"email": adresse})
            r = vraie.post(tc._chemin(recus[-1]), data={"password": MDP}, follow_redirects=False)
            assert r.headers["location"] == "/app"
        assert tc._connecte(vraie) and not tc._connecte(intrus)
        assert _marqueur(client, jeton) == 401 and _direct(client, cle) == 401, adresse
