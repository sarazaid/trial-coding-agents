"""Équipe : invitation dans un espace existant, liens de connexion à usage unique, administration."""
from sqlalchemy import select

from tests.conftest import login

ADMIN = "adm_" + "x" * 40


def _admin(monkeypatch):
    import dataclasses

    from voilaclip import config

    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=ADMIN,
                                                                admin_emails=("chef@asphere.fr",)))
    return {"Authorization": f"Bearer {ADMIN}"}


def _user(name):
    from voilaclip import db
    from voilaclip.models import User

    with db.session() as s:
        u = s.scalar(select(User).where(User.name == name))
        return None if u is None else (u.id, u.account_id, u.role, bool(u.is_admin))


def _token(link: str) -> str:
    return link.rsplit("/", 1)[1]


def test_invitation_dans_un_espace_existant_cree_un_membre(client, monkeypatch):
    headers = _admin(monkeypatch)
    login(client, "Jérémy")
    _, espace, role, _ = _user("Jérémy")
    assert role in (None, "owner")
    client.post("/auth/deconnexion")
    r = client.post("/api/admin/invitations", json={"nom": "Benjamin", "compte": espace}, headers=headers)
    assert r.status_code == 200
    lien = r.json()["lien"]
    r = client.post("/invitation/" + _token(lien), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    uid, compte, role, admin = _user("Benjamin")
    assert compte == espace and role == "membre" and admin is False
    # Le membre voit bien l'espace partagé, et le lien ne ressert pas.
    assert client.get("/app").status_code == 200
    client.post("/auth/deconnexion")
    r = client.post("/invitation/" + _token(lien), follow_redirects=False)
    assert r.headers["location"] == "/connexion"
    assert client.get("/app", follow_redirects=False).status_code == 303


def test_invitation_vers_un_espace_inconnu_refusee(client, monkeypatch):
    headers = _admin(monkeypatch)
    r = client.post("/api/admin/invitations", json={"nom": "X", "compte": "0" * 32}, headers=headers)
    assert r.status_code == 404


def test_une_personne_connectee_rejoint_un_espace_avec_son_compte(client, monkeypatch):
    headers = _admin(monkeypatch)
    login(client, "Jérémy")
    _, espace, _, _ = _user("Jérémy")
    client.post("/auth/deconnexion")
    login(client, "Benjamin")
    uid, ancien, _, _ = _user("Benjamin")
    assert ancien != espace
    lien = client.post("/api/admin/invitations", json={"nom": "Benjamin", "compte": espace}, headers=headers).json()["lien"]
    r = client.post("/invitation/" + _token(lien), follow_redirects=False)
    assert r.status_code == 303
    uid2, compte, role, _ = _user("Benjamin")
    assert uid2 == uid and compte == espace and role == "membre"
    # L'ancien espace, vide, a disparu.
    from voilaclip import db
    from voilaclip.models import Account
    with db.session() as s:
        assert s.get(Account, ancien) is None


def test_l_invitation_d_espace_n_ouvre_jamais_la_session_d_un_compte_existant(client, monkeypatch):
    headers = _admin(monkeypatch)
    from voilaclip import db, services
    with db.session() as s:
        victime = services.login_user(s, email="victime@asphere.fr", name="Victime")
        proprio = services.login_user(s, email="proprio@asphere.fr", name="Proprio")
        espace, vid = proprio.account_id, victime.id
    lien = client.post("/api/admin/invitations", json={"nom": "Victime", "email": "victime@asphere.fr", "compte": espace},
                       headers=headers).json()["lien"]
    r = client.post("/invitation/" + _token(lien), follow_redirects=False)
    assert r.headers["location"] == "/connexion"
    assert client.get("/app", follow_redirects=False).status_code == 303          # aucune session ouverte
    assert _user("Victime")[1] != espace and _user("Victime")[0] == vid            # personne n'a bougé


def test_lien_de_connexion_a_usage_unique(client, monkeypatch):
    headers = _admin(monkeypatch)
    login(client, "Benjamin")
    uid = _user("Benjamin")[0]
    client.post("/auth/deconnexion")
    r = client.post("/api/admin/connexions", json={"utilisateur": uid, "minutes": 30}, headers=headers)
    assert r.status_code == 200
    token = _token(r.json()["lien"])
    # Ouvrir la page ne consomme rien (antivirus de messagerie) et n'ouvre aucune session.
    page = client.get("/auth/lien/" + token)
    assert page.status_code == 200 and "Entrer dans" in page.text and page.headers["cache-control"] == "no-store"
    # Le bouton est un POST : la page ne doit pas faire envoyer « Origin: null » (ce que fait « no-referrer »).
    assert page.headers["referrer-policy"] == "same-origin"
    assert client.post("/auth/lien/" + token, headers={"Origin": "null"}, follow_redirects=False).status_code == 403
    assert client.get("/auth/lien/" + token).status_code == 200 and "Entrer dans" in client.get("/auth/lien/" + token).text
    assert client.get("/app", follow_redirects=False).status_code == 303
    r = client.post("/auth/lien/" + token, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"
    assert client.get("/app").status_code == 200
    client.post("/auth/deconnexion")
    r = client.post("/auth/lien/" + token, follow_redirects=False)
    assert r.headers["location"] == "/connexion"
    assert client.get("/app", follow_redirects=False).status_code == 303
    assert "déjà servi" in client.get("/auth/lien/" + token).text


def test_lien_de_connexion_expire_ou_inconnu(client, monkeypatch):
    from datetime import timedelta

    from voilaclip import db, equipe, services
    from voilaclip.models import now
    from voilaclip.models_equipe import LoginToken

    with db.session() as s:
        user = services.login_user(s, email="a@asphere.fr", name="A")
        token = _token(equipe.create_login_link(s, user, minutes=5))
        s.scalar(select(LoginToken)).expires_at = now() - timedelta(minutes=1)
    assert client.post("/auth/lien/" + token, follow_redirects=False).headers["location"] == "/connexion"
    assert client.post("/auth/lien/cx_inconnu", follow_redirects=False).headers["location"] == "/connexion"
    assert client.get("/app", follow_redirects=False).status_code == 303


def test_api_d_administration_des_comptes(client, monkeypatch):
    headers = _admin(monkeypatch)
    assert client.get("/api/admin/comptes").status_code == 401
    assert client.get("/api/admin/comptes", headers={"Authorization": "Bearer faux"}).status_code == 403
    login(client, "Jérémy")
    uid, espace, _, _ = _user("Jérémy")
    data = client.get("/api/admin/comptes", headers=headers).json()["comptes"]
    assert [c["id"] for c in data] == [espace] and data[0]["personnes"][0]["id"] == uid
    assert "@" not in str(data)                                                    # aucune adresse rendue
    r = client.post(f"/api/admin/comptes/{espace}", json={"nom": "SuKoPlay", "formule": "pro", "streamer": "sukoplay"},
                    headers=headers)
    assert r.json() == {"id": espace, "nom": "SuKoPlay", "formule": "pro", "illimite": False, "offerte": None,
                        "heures_par_mois": 60}
    assert client.post(f"/api/admin/comptes/{espace}", json={"formule": "inconnue"}, headers=headers).status_code == 400
    # espace sans plafond d'heures (« mets-moi en illimité ») : posé, puis retiré, par l'administrateur seulement
    assert client.post(f"/api/admin/comptes/{espace}", json={"illimite": True}, headers=headers).json()["illimite"] is True
    assert client.post(f"/api/admin/comptes/{espace}", json={"nom": "SuKoPlay"}, headers=headers).json()["illimite"] is True
    assert client.post(f"/api/admin/comptes/{espace}", json={"illimite": False}, headers=headers).json()["illimite"] is False
    r = client.post(f"/api/admin/utilisateurs/{uid}", json={"admin": True}, headers=headers)
    assert r.json()["admin"] is True and _user("Jérémy")[3] is True
    assert client.post("/api/admin/utilisateurs/deplacer", json={"utilisateur": uid, "compte": "0" * 32},
                       headers=headers).status_code == 404


def test_administrateur_seulement_sur_adresse_verifiee(env, monkeypatch):
    _admin(monkeypatch)
    from voilaclip import db, services

    with db.session() as s:
        a = services.login_user(s, email="chef@asphere.fr", name="Sans preuve")
        assert not a.is_admin
        b = services.login_user(s, email="autre@asphere.fr", name="Autre", google_sub="g-2", email_verified=True)
        assert not b.is_admin
    with db.session() as s:
        from voilaclip.models import User
        s.query(User).delete()
    with db.session() as s:
        c = services.login_user(s, email="chef@asphere.fr", name="Chef", google_sub="g-1", email_verified=True)
        assert c.is_admin is True


def test_admin_user_ne_revele_rien(client):
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from voilaclip.web import deps

    assert deps.admin_user.__name__ == "admin_user"
    login(client, "Quidam")
    # Un utilisateur ordinaire : 404, comme si la page n'existait pas.
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        u = s.scalar(select(User).where(User.name == "Quidam"))
        try:
            deps.admin_user(u)
        except Exception as exc:  # noqa: BLE001
            assert getattr(exc, "status_code", None) == 404
        else:
            raise AssertionError("un utilisateur ordinaire ne doit pas passer")
        u.is_admin = True
        assert deps.admin_user(u) is u
    del Depends, FastAPI, TestClient


def test_retirer_un_membre(env):
    from voilaclip import db, equipe, services
    from voilaclip.models import User

    with db.session() as s:
        owner = services.login_user(s, email="o@asphere.fr", name="Owner")
        member = User(account_id=owner.account_id, email="m@asphere.fr", name="Membre", role="membre")
        s.add(member)
        s.flush()
        assert [u.name for u in equipe.members(s, owner.account_id)] == ["Owner", "Membre"]
        try:
            equipe.remove_member(s, member, owner.id)
        except equipe.LinkError:
            pass
        else:
            raise AssertionError("un membre ne retire pas le propriétaire")
        equipe.remove_member(s, owner, member.id)
        assert member.account_id != owner.account_id and member.role == "owner"
        assert [u.name for u in equipe.members(s, owner.account_id)] == ["Owner"]
