"""Correctifs de l'audit de sécurité du 16/11/2026, angle « isolation entre espaces » (/srv/orchestre/runs/
audit-espaces) : les liens de partage d'une personne qui quitte l'espace tombent avec elle, et une adresse
signée servie par une page publique ne vit que le temps nécessaire. Aides : tests/test_partage.py."""
import html

from sqlalchemy import select

from tests import test_partage as tp
from tests.conftest import login

_sans_limite_de_debit = tp._sans_limite_de_debit     # fixture automatique : débit des pages publiques levé


def _lien_de(client, nom: str, short_id: str) -> str:
    client.post("/auth/deconnexion")
    login(client, nom)
    return tp._creer_lien(client, [short_id], echeance="sans", telechargement="1")


def test_les_liens_d_une_personne_qui_part_sont_revoques(client):
    from voilaclip import db
    from voilaclip.models import User

    espace = tp._espace(client, "Léa")
    _, short = tp._short(espace, "Le clutch")
    for nom in ("Max", "Zoé", "Kim", "Ugo"):
        tp._membre(espace, nom)
    visiteur = tp._visiteur(client)
    liens = {nom: _lien_de(client, nom, short) for nom in ("Léa", "Max", "Zoé", "Kim", "Ugo")}
    assert all(visiteur.get(f"/p/{j}/video?dl=1").status_code == 200 for j in liens.values())

    # Retrait par la propriétaire.
    client.post("/auth/deconnexion")
    login(client, "Léa")
    max_id = tp._personne("Max").id
    assert client.post(f"/app/equipe/membres/{max_id}/retirer", follow_redirects=False).status_code == 303
    # Départ de lui-même.
    client.post("/auth/deconnexion")
    login(client, "Zoé")
    assert client.post("/app/equipe/quitter", follow_redirects=False).status_code == 303
    # Suppression du compte.
    client.post("/auth/deconnexion")
    login(client, "Kim")
    kim = tp._personne("Kim")
    assert client.post("/app/compte/supprimer", data={"confirmation": kim.email},
                       follow_redirects=False).headers["location"] == "/"
    # Changement d'équipe (lien d'invitation d'un autre espace).
    tp._espace(client, "Voisine")
    page = html.unescape(client.post("/app/equipe/inviter", data={"nom": "Ugo"}).text)
    invitation = page.split('id="lien-invitation">', 1)[1].split("<", 1)[0].split("testserver", 1)[1]
    client.post("/auth/deconnexion")
    login(client, "Ugo")
    assert client.post(invitation, follow_redirects=False).headers["location"] == "/app"
    with db.session() as s:
        assert s.scalar(select(User).where(User.name == "Ugo")).account_id != espace

    for nom in ("Max", "Zoé", "Kim", "Ugo"):
        assert visiteur.get(f"/p/{liens[nom]}").status_code == 404, nom
        assert visiteur.get(f"/p/{liens[nom]}/video?dl=1").status_code == 404, nom
        assert tp._lien(liens[nom]).revoked_at is not None, nom
    assert visiteur.get(f"/p/{liens['Léa']}/video?dl=1").status_code == 200     # ceux de la propriétaire restent


def test_le_retrait_le_dit_a_la_proprietaire(client):
    espace = tp._espace(client, "Léa")
    _, short = tp._short(espace)
    tp._membre(espace, "Max")
    _lien_de(client, "Max", short)
    client.post("/auth/deconnexion")
    login(client, "Léa")
    client.post(f"/app/equipe/membres/{tp._personne('Max').id}/retirer", follow_redirects=False)
    assert "liens de partage créés par ce membre" in html.unescape(client.get("/app/equipe").text)


def test_une_page_publique_sert_une_adresse_signee_de_courte_duree(client, monkeypatch):
    from voilaclip import storage
    from voilaclip.web import medias
    from voilaclip.web import partage as web

    espace = tp._espace(client, "Léa")
    _, short = tp._short(espace)
    jeton = tp._creer_lien(client, [short], telechargement="1")
    vus = []
    monkeypatch.setattr(storage, "objet", lambda: True)
    monkeypatch.setattr(medias, "servir", lambda chemin, **options: vus.append(options) or web.Response(status_code=204))
    visiteur = tp._visiteur(client)
    assert visiteur.get(f"/p/{jeton}/video").status_code == 204
    assert visiteur.get(f"/p/{jeton}/video?dl=1").status_code == 204
    assert [o.get("secondes") for o in vus] == [web.SECONDES_ADRESSE, web.SECONDES_ADRESSE]
    assert 0 < web.SECONDES_ADRESSE <= 120


def test_medias_transmet_la_duree_a_l_adresse_signee(tmp_path, monkeypatch):
    from voilaclip import storage
    from voilaclip.web import medias

    demande = {}
    monkeypatch.setattr(storage, "dans_objet", lambda path: True)
    monkeypatch.setattr(storage, "version_rangee", lambda path: True)
    monkeypatch.setattr(storage, "adresse", lambda path, **options: demande.update(options) or "https://s.test/v")
    r = medias.servir(tmp_path / "v.mp4", entetes={}, media_type="video/mp4", secondes=90)
    assert r.status_code == 302 and demande["secondes"] == 90
    medias.servir(tmp_path / "v.mp4", entetes={}, media_type="video/mp4")
    assert demande["secondes"] is None                          # ailleurs : la durée des réglages, comme avant


def test_les_textes_du_partage_disent_ce_que_fait_le_lien(client):
    espace = tp._espace(client, "Léa")
    tp._short(espace)
    page = html.unescape(client.get("/app/partages").text)
    assert "Autoriser le téléchargement" not in page and "Afficher un bouton de téléchargement" in page
    assert "le coupe tout de suite" not in page
    from voilaclip import i18n
    assert "quelques minutes" not in i18n.t("app.partage.lien_revoque", "fr")
    assert "deux minutes" in i18n.t("app.partage.lien_revoque", "fr")
