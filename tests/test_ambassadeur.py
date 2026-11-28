"""Onglet « Ambassadeur » (voilaclip/ambassadeur.py) : accès réservé, statut (équipe ou collaboration commerciale),
communautés, trois messages par rédaction (modèle SIMULÉ), mention du statut et lien suivi posés par le code même quand
le modèle les oublie ou les change, crible (chiffres, usages vécus, prix, « nous » d'un partenaire, validation sans
l'exception), validation des versions rédigées par un administrateur, ce qui ne se copie plus (accord refusé, message
caduc), délai de repos, « Posté ici », suivi des clics et des inscriptions par origine, pilotage. Aucun appel réseau
réel."""
from __future__ import annotations

import dataclasses
import html
import json
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from conftest import login
from test_comparatif import _autre_navigateur, _inscrire, _reglages_du_compte, leger  # noqa: F401

MENTION = "Transparence : je fais partie de l'équipe VoilaClip."
COLLABORATION = "Collaboration commerciale avec ASphere, l'éditeur de VoilaClip."
JETON = "jeton-d-administration-de-test-assez-long"


def _utilisateur(nom: str):
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        u = s.query(User).filter(User.name == nom).one()
        return u.id, u.account_id


def _marquer(nom: str, *, ambassadeur: bool = True, admin: bool = False, statut: str | None = "equipe") -> str:
    """Marque la personne comme le ferait un administrateur ; `statut` None : marquée sans statut posé."""
    from voilaclip import ambassadeur as amb
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        u = s.query(User).filter(User.name == nom).one()
        u.ambassadeur, u.is_admin = ambassadeur, admin
        if ambassadeur and statut:
            amb.poser_statut(s, u, statut)
        return u.id


def _entrer(client, nom: str, **marques) -> str:
    client.post("/auth/deconnexion")
    login(client, nom)
    return _marquer(nom, **marques)


def _communaute(client, **champs) -> str:
    donnees = {"nom": "Petits streamers", "plateforme": "facebook", "langue": "fr", "adresse": "https://example.org/g",
               "regles": "Autopromotion le vendredi seulement.", "accord": "obtenu", "repos_jours": "14", "notes": "",
               **champs}
    r = client.post("/app/ambassadeur/communautes", data=donnees, follow_redirects=False)
    assert r.status_code == 303 and "/app/ambassadeur/communautes/" in r.headers["location"], r.headers
    return r.headers["location"].rsplit("/", 1)[1]


class FausseReponse:
    def __init__(self, contenu: dict):
        self._contenu = contenu
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": json.dumps(self._contenu)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20}}


@pytest.fixture()
def passerelle(monkeypatch):
    """Passerelle réglée, modèle SIMULÉ : `passerelle.reponse` est rendue ; chaque corps envoyé est gardé."""
    from voilaclip import ambassadeur, config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, llm_base_url="https://passerelle.test",
                                                                llm_api_key="cle-de-test"))
    etat = type("Etat", (), {"corps": [], "reponse": {"messages": []}, "panne": False})()

    def poster(url, json=None, headers=None, timeout=None):
        assert url == "https://passerelle.test/chat/completions"
        etat.corps.append(json)
        if etat.panne:
            raise httpx.ConnectError("panne")
        return FausseReponse(etat.reponse)
    monkeypatch.setattr(ambassadeur.httpx, "post", poster)
    return etat


def _rediger(client, cid: str, **champs):
    """Demande la rédaction (la passerelle réglée : mise en file), puis fait tourner la tâche comme le worker."""
    from voilaclip import ambassadeur, db
    from voilaclip.models import Job
    r = client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil", **champs})
    with db.session() as s:
        jobs = s.query(Job).filter(Job.kind == "ambassadeur", Job.status == "queued").all()
        payloads = [j.payload for j in jobs]
        for j in jobs:
            j.status = "done"
    for p in payloads:
        ambassadeur.tache(p)
    return r


def _messages(cid: str):
    from voilaclip import db
    from voilaclip.models_ambassadeur import MessageAmbassadeur
    with db.session() as s:
        rows = (s.query(MessageAmbassadeur).filter(MessageAmbassadeur.communaute_id == cid)
                .order_by(MessageAmbassadeur.created_at, MessageAmbassadeur.version).all())
        s.expunge_all()
        return rows


# ---------------------------------------------------------------- accès

def test_l_onglet_est_ferme_a_tout_autre_utilisateur(client):
    login(client, "Streameur ordinaire")
    for chemin in ("/app/ambassadeur", "/app/ambassadeur/pilotage", "/app/ambassadeur/communautes/" + "0" * 32):
        assert client.get(chemin).status_code == 404, chemin
    assert client.post("/app/ambassadeur/communautes", data={"nom": "x"}).status_code == 404
    assert client.post("/app/ambassadeur/messages/" + "0" * 32 + "/poste").status_code == 404
    assert 'href="/app/ambassadeur"' not in client.get("/app").text
    client.post("/auth/deconnexion")
    r = client.get("/app/ambassadeur", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/connexion")


def test_ambassadeur_voit_ses_communautes_pas_celles_des_autres_ni_le_pilotage(client):
    _entrer(client, "Ambassadeur A")
    assert 'href="/app/ambassadeur"' in client.get("/app").text
    cid = _communaute(client)
    assert client.get("/app/ambassadeur/pilotage").status_code == 404      # réservé aux administrateurs
    _entrer(client, "Ambassadeur B")
    assert client.get(f"/app/ambassadeur/communautes/{cid}").status_code == 404
    assert client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={}).status_code == 404
    assert client.get("/app/ambassadeur?pour=" + _utilisateur("Ambassadeur A")[0]).status_code == 404
    _entrer(client, "Administratrice", ambassadeur=False, admin=True)
    assert client.get(f"/app/ambassadeur/communautes/{cid}").status_code == 200
    page = html.unescape(client.get("/app/ambassadeur?pour=" + _utilisateur("Ambassadeur A")[0]).text)
    assert "Petits streamers" in page and "Ambassadeur : Ambassadeur A" in page


def test_un_administrateur_marque_un_ambassadeur_par_l_administration_ou_l_api(client, monkeypatch):
    from voilaclip import config, db
    from voilaclip.models import User
    login(client, "Futur ambassadeur")
    uid, acc = _utilisateur("Futur ambassadeur")
    _entrer(client, "Admin", ambassadeur=False, admin=True)
    page = html.unescape(client.get(f"/admin/espaces/{acc}").text)
    assert "Ambassadeurs de l'espace" in page and f"/admin/utilisateurs/{uid}/ambassadeur" in page
    assert "collaboration commerciale" in page and f'id="st-{uid}"' in page
    client.post(f"/admin/utilisateurs/{uid}/ambassadeur", data={"ambassadeur": "1", "statut": "partenaire"})
    with db.session() as s:                                                                  # sans confirmation
        assert not s.get(User, uid).ambassadeur
    r = html.unescape(client.post(f"/admin/utilisateurs/{uid}/ambassadeur",
                                  data={"ambassadeur": "1", "confirmer": "1"}).text)         # sans statut
    assert "Choisis le statut de cette personne" in r
    with db.session() as s:
        assert not s.get(User, uid).ambassadeur
    client.post(f"/admin/utilisateurs/{uid}/ambassadeur",
                data={"ambassadeur": "1", "confirmer": "1", "statut": "partenaire"})
    from voilaclip import ambassadeur as amb
    from voilaclip.models_ambassadeur import StatutAmbassadeur
    with db.session() as s:
        assert s.get(User, uid).ambassadeur is True and amb.statut_de(s, s.get(User, uid)) == "partenaire"
        assert s.get(StatutAmbassadeur, uid).pose_par == _utilisateur("Admin")[0]
    # Par l'API d'administration existante.
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=JETON))
    entete = {"Authorization": f"Bearer {JETON}"}
    r = client.post(f"/api/admin/utilisateurs/{uid}", json={"ambassadeur_statut": "pirate"}, headers=entete)
    assert r.status_code == 400
    r = client.post(f"/api/admin/utilisateurs/{uid}", json={"ambassadeur_statut": "equipe"}, headers=entete)
    assert r.status_code == 200 and r.json()["ambassadeur_statut"] == "equipe"
    r = client.post(f"/api/admin/utilisateurs/{uid}", json={"ambassadeur": False}, headers=entete)
    assert r.status_code == 200 and r.json()["ambassadeur"] is False
    personnes = [p for c in client.get("/api/admin/comptes", headers=entete).json()["comptes"] for p in c["personnes"]]
    assert {p["id"]: p["ambassadeur"] for p in personnes}[uid] is False
    # Un ambassadeur ne se marque pas lui-même, et l'administration reste fermée.
    _entrer(client, "Futur ambassadeur")
    assert client.post(f"/admin/utilisateurs/{uid}/ambassadeur",
                       data={"ambassadeur": "0", "confirmer": "1"}).status_code == 404


# ---------------------------------------------------------------- messages : mention et lien par le code

def test_mention_et_lien_suivi_toujours_poses_par_le_code(client, passerelle):
    from voilaclip import config, db, links
    from voilaclip.models import TrackedLink
    _entrer(client, "Jeremie")
    cid = _communaute(client)
    passerelle.reponse = {"messages": [
        {"titre": "", "texte": "Salut à tous ! On a fait un outil qui transforme vos lives terminés en shorts verticaux "
                               "sous-titrés. Vous validez chaque short, ou vous activez une règle qui publie seuls ceux "
                               "notés au-dessus d'un score. Ça vous parle ?"},
        # Le modèle met un autre lien, sa propre mention, et se dit indépendant : version écartée.
        {"titre": "", "texte": "Je fais partie de l'équipe VoilaClip. Je ne suis pas sponsorisé, je suis un simple "
                               "utilisateur. Allez voir https://autre-outil.example.com/promo ou voilaclip.fr !"},
        # Un chiffre inventé et une promesse de vues : version écartée.
        {"titre": "", "texte": "Avec VoilaClip, 10 000 vues de plus garanties en un mois."},
    ]}
    r = _rediger(client, cid)
    assert r.status_code == 200 and "Rédaction demandée" in html.unescape(r.text)
    corps = passerelle.corps[0]
    assert corps["model"] == config.settings.llm_model and "temperature" not in corps
    assert corps["response_format"] == {"type": "json_object"}
    assert corps["metadata"]["mask_input"] is True             # la passerelle ne journalise pas l'entrée
    consigne = corps["messages"][0]["content"]
    assert "Aucun chiffre" in consigne and "N'écris AUCUN lien" in consigne and "Petits streamers" in consigne
    assert "un membre de l'équipe VoilaClip" in consigne and "au-dessus d'un score" in consigne

    msgs = _messages(cid)
    assert [m.version for m in msgs] == [1, 2, 3]
    assert [m.source for m in msgs] == ["assistant", "regles", "regles"]
    assert "independance" in msgs[1].motif and ("chiffre" in msgs[2].motif or "promesse" in msgs[2].motif)
    with db.session() as s:
        lien = s.query(TrackedLink).one()
        assert (lien.kind, lien.in_posts, lien.label) == ("ambassadeur", False, "VoilaClip")
        assert lien.destination == f"http://testserver/?depuis=ambassadeur%3A{cid}"
        _, acc = _utilisateur("Jeremie")
        assert links.stats(s, acc) == []                       # jamais compté parmi les liens du streamer
    for m in msgs:
        assert m.texte.startswith(MENTION + "\n\n"), m.texte
        assert m.lien == f"http://testserver/l/{lien.code}?s=facebook&c={m.id}"
        assert m.texte.count(m.lien) == 1 and m.texte.endswith(m.lien)
        assert re.findall(r"https?://\S+", m.texte) == [m.lien]     # aucun autre lien, aucune autre adresse
        assert "sponsoris" not in m.texte and "simple utilisateur" not in m.texte and "10 000" not in m.texte
    # La page : les deux gabarits se copient, soumis au rappel des règles du lieu ; la version rédigée attend la
    # relecture d'un administrateur, et son texte ne se montre pas à l'ambassadeur.
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert page.count(f'data-regles="lu-{cid}"') == 2 and "Autopromotion le vendredi seulement." in page
    assert "J'ai relu les règles de ce lieu" in page and "/static/js/copier.js" in page
    assert "elle attend la relecture d'un administrateur" in page and msgs[0].texte not in page
    r = html.unescape(client.post(f"/app/ambassadeur/messages/{msgs[0].id}/poste", data={}).text)
    assert "attend la relecture d'un administrateur" in r and _messages(cid)[0].poste_at is None
    assert client.post(f"/app/ambassadeur/messages/{msgs[0].id}/valider", data={"relu": "oui"}).status_code == 404
    # Un administrateur relit et valide CE texte : il se copie.
    _entrer(client, "Relectrice", ambassadeur=False, admin=True)
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert msgs[0].texte in page and "Valider ce texte" in page and page.count(f'data-regles="lu-{cid}"') == 2
    client.post(f"/app/ambassadeur/messages/{msgs[0].id}/valider", data={})             # sans la case : rien
    assert _messages(cid)[0].valide_at is None
    client.post(f"/app/ambassadeur/messages/{msgs[0].id}/valider", data={"relu": "oui"})
    valide = _messages(cid)[0]
    assert valide.valide_at is not None and valide.valide_par == _utilisateur("Relectrice")[0]
    _entrer(client, "Jeremie")
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert page.count(f'data-regles="lu-{cid}"') == 3 and msgs[0].texte in page and "Texte validé le" in page


def test_modele_en_panne_ou_absent_les_gabarits_gardent_mention_et_lien(client, passerelle):
    _entrer(client, "Panne")
    cid = _communaute(client, langue="en", plateforme="discord")
    passerelle.panne = True
    _rediger(client, cid)
    msgs = _messages(cid)
    assert len(msgs) == 3 and {m.source for m in msgs} == {"regles"} and {m.motif for m in msgs} == {""}
    assert len({m.corps for m in msgs}) == 3                                  # trois versions différentes
    for m in msgs:
        assert m.texte.startswith("Disclosure: I'm part of the VoilaClip team.\n\n")
        assert f"To see or try VoilaClip: {m.lien}" in m.texte and "?s=discord&c=" in m.lien
        assert len(m.texte) <= 1900 and not re.search(r"\d", m.corps)
        # Un lieu qui n'est pas en français : la limite des sous-titres est dite, par le code.
        assert "tuned for French-language streams" in m.texte
        assert "unless they turn on automatic posting themselves" in m.texte


def test_linkedin_message_individuel_sans_hashtag_qui_dit_qui_ecrit(client, passerelle):
    _entrer(client, "Alex")
    client.post("/app/ambassadeur/signature", data={"signature": "Alex, streamer sur Twitch"})
    cid = _communaute(client, plateforme="linkedin", nom="Agence Nova", notes="Agence de créateurs de jeux vidéo.")
    passerelle.reponse = {"messages": [{"titre": "", "texte": f"Je vous écris car votre agence accompagne des créateurs. "
                                                             f"Seriez-vous ouverts à un court échange ? #streaming #{n}x"}
                                       for n in ("a", "b", "c")]}
    _rediger(client, cid, cible="tarifs")
    consigne = passerelle.corps[0]["messages"][0]["content"]
    assert "message INDIVIDUEL" in consigne and "Agence Nova" in consigne and "aucun hashtag" in consigne
    m = _messages(cid)[0]
    assert m.texte.startswith("Bonjour,\n\nJe suis Alex, streamer sur Twitch et je fais partie de l'équipe VoilaClip.")
    assert "#" not in m.texte and "La présentation de VoilaClip : " in m.texte
    assert m.cible == "tarifs" and "?s=linkedin&c=" in m.lien


# ---------------------------------------------------------------- repos, accord, « Posté ici »

def test_delai_de_repos_et_accord_refuse(client):
    from voilaclip import ambassadeur, db
    from voilaclip.models_ambassadeur import Communaute
    _entrer(client, "Reposant")
    cid = _communaute(client, repos_jours="14")
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})   # sans passerelle : gabarits
    m = _messages(cid)[0]
    # « Posté ici » : adresse non https, date à venir : refusés.
    client.post(f"/app/ambassadeur/messages/{m.id}/poste", data={"adresse": "http://exemple.test/p"})
    demain = (ambassadeur.now() + timedelta(days=1)).date().isoformat()
    client.post(f"/app/ambassadeur/messages/{m.id}/poste", data={"quand": demain})
    assert _messages(cid)[0].poste_at is None
    hier = (ambassadeur.now() - timedelta(days=1)).date().isoformat()
    client.post(f"/app/ambassadeur/messages/{m.id}/poste", data={"quand": hier, "adresse": "https://example.org/p/1"})
    poste = _messages(cid)[0]
    assert poste.poste_at.date().isoformat() == hier and poste.poste_url == "https://example.org/p/1"

    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "ce lieu est au repos jusqu'au" in page and "Je confirme : rédiger quand même" in page
    r = html.unescape(client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"}).text)
    assert "Ce lieu est au repos jusqu'au" in r and len(_messages(cid)) == 3
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil", "confirmer": "oui"})
    assert len(_messages(cid)) == 6
    with db.session() as s:
        c = s.get(Communaute, cid)
        assert ambassadeur.repos(s, c, ambassadeur.now() + timedelta(days=14))["au_repos"] is False
        c.accord = "refuse"
    r = html.unescape(client.post(f"/app/ambassadeur/communautes/{cid}/rediger",
                                  data={"cible": "accueil", "confirmer": "oui"}).text)
    assert "Les modérateurs ont refusé" in r and len(_messages(cid)) == 6


def test_champs_d_une_communaute_bornes_et_verifies(client):
    _entrer(client, "Saisie")
    r = html.unescape(client.post("/app/ambassadeur/communautes", data={"nom": "  "}).text)
    assert "Donne un nom à ce lieu." in r
    r = html.unescape(client.post("/app/ambassadeur/communautes", data={"nom": "X", "adresse": "javascript:alert(1)"}).text)
    assert "Cette adresse n'en est pas une" in r
    cid = _communaute(client, plateforme="inconnue", langue="xx", accord="???", repos_jours="9999")
    from voilaclip import db
    from voilaclip.models_ambassadeur import Communaute
    with db.session() as s:
        c = s.get(Communaute, cid)
        assert (c.plateforme, c.langue, c.accord, c.repos_jours) == ("autre", "fr", "non_demande", 365)


# ---------------------------------------------------------------- suivi : clics, inscriptions, abonnements

def test_clic_puis_inscription_venue_du_lien_puis_abonnement(client, leger):  # noqa: F811
    from voilaclip import ambassadeur, db
    from voilaclip.models import Account, LinkClick
    _entrer(client, "Suiveur")
    cid = _communaute(client)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    m = _messages(cid)[1]
    visiteur = _autre_navigateur(client)
    r = visiteur.get(urlparse(m.lien).path + "?" + urlparse(m.lien).query, follow_redirects=False)
    assert r.status_code == 302                                  # notre site : sans page intermédiaire
    arrivee = urlparse(r.headers["location"])
    params = parse_qs(arrivee.query)
    assert params["depuis"] == [f"ambassadeur:{cid}"] and params["utm_content"] == [m.id]
    assert params["utm_medium"] == ["ambassadeur"] and params["utm_campaign"] == ["ambassadeur"]
    with db.session() as s:
        assert [(c.short_id, c.network) for c in s.query(LinkClick)] == [(m.id, "facebook")]
    # La page d'arrivée porte l'origine jusqu'aux boutons d'essai (aucun cookie) ; le visiteur s'inscrit.
    page = visiteur.get(arrivee.path + "?" + arrivee.query).text
    essai = re.search(r'href="(/inscription\?[^"]+)"', page).group(1)
    assert parse_qs(urlparse(html.unescape(essai)).query)["depuis"] == [f"ambassadeur:{cid}"]
    visiteur.get(html.unescape(essai))
    assert _inscrire(visiteur, "venu-du-groupe@example.org").status_code == 303
    origine = _reglages_du_compte("venu-du-groupe@example.org")["origine"]
    assert origine["depuis"] == f"ambassadeur:{cid}" and origine["utm"]["utm_content"] == m.id
    with db.session() as s:
        from voilaclip.models_ambassadeur import Communaute
        c = s.get(Communaute, cid)
        suivi = ambassadeur.suivi(s, [c])
        assert suivi["communautes"][cid] == {"clics": 1, "inscriptions": 1, "abonnements": 0}
        assert suivi["messages"][m.id] == {"clics": 1, "inscriptions": 1, "abonnements": 0}
        compte = next(a for a in s.query(Account) if (a.settings or {}).get("origine", {}).get("depuis"))
        compte.plan = "createur"
    with db.session() as s:
        from voilaclip.models_ambassadeur import Communaute
        assert ambassadeur.suivi(s, [s.get(Communaute, cid)])["total"] == {"clics": 1, "inscriptions": 1,
                                                                           "abonnements": 1}
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "Clics : 1 · inscriptions : 1" in page and "abonnements : 1" not in page
    assert "abonnements payants" not in page                         # ni pour le lieu
    accueil = html.unescape(client.get("/app/ambassadeur").text)
    assert "moins de 3" in accueil                                   # le total, masqué sous 3
    _entrer(client, "Pilote du suivi", ambassadeur=False, admin=True)
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "Clics : 1 · inscriptions : 1 · abonnements : 1" in page


def test_la_page_comparative_garde_l_origine_de_l_ambassadeur(client):
    cid = "a" * 32
    page = client.get(f"/faire-ses-shorts-soi-meme?depuis=ambassadeur:{cid}&utm_content={'b' * 32}").text
    essais = set(re.findall(r'href="(/inscription[^"]*)"', page))
    assert essais and all(f"depuis=ambassadeur%3A{cid}" in e for e in essais), essais
    assert "depuis=comparatif" not in page
    # Sans lien d'ambassadeur, la page garde son origine à elle ; une origine mal formée n'est pas reprise.
    assert 'href="/inscription?depuis=comparatif"' in client.get("/faire-ses-shorts-soi-meme").text
    assert "utm_medium=ambassadeur" not in client.get("/tarifs?depuis=ambassadeur:pas-un-identifiant").text


def test_le_plafond_de_liens_du_streamer_ignore_ses_liens_d_ambassadeur(env):
    from voilaclip import db, links, services
    with db.session() as s:
        acc = services.login_user(s, email="plafond@example.com", name="Plafond").account_id
        for _ in range(25):
            links.creer_lien_ambassadeur(s, acc, "http://testserver/?depuis=x")
        assert links.create(s, acc, "Boutique", "https://boutique.example.com").kind == "perso"
        with pytest.raises(ValueError):
            links.creer_lien_ambassadeur(s, acc, "https://ailleurs.example.com/")


# ---------------------------------------------------------------- pilotage

def test_pilotage_montre_chaque_ambassadeur_et_son_activite(client):
    from voilaclip import db, mesure
    from voilaclip.models import Connection, Publication, Short, Source
    uid = _entrer(client, "Jeremy Demo")
    _, acc = _utilisateur("Jeremy Demo")
    cid = _communaute(client)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    m = _messages(cid)[0]
    client.post(f"/app/ambassadeur/messages/{m.id}/poste", data={})
    with db.session() as s:
        src = Source(account_id=acc, kind="twitch_vod", status="ready", title="Live")
        s.add(src)
        s.flush()
        from voilaclip.models import Moment
        mo = Moment(account_id=acc, source_id=src.id, start=0, end=30, peak=10)
        s.add(mo)
        s.flush()
        for statut in ("ready", "approved", "published"):
            s.add(Short(account_id=acc, source_id=src.id, moment_id=mo.id, status=statut))
        s.flush()
        sh = s.query(Short).filter(Short.status == "published").one()
        s.add(Publication(account_id=acc, short_id=sh.id, provider="snapchat", status="published",
                          options={"manuelle": True}))
        s.add(Connection(account_id=acc, provider="twitch", external_id="t1", display_name="jeremy"))
    mesure.track(None, "partage_cree", account_id=acc, user_id=uid)
    _entrer(client, "Pilote", ambassadeur=False, admin=True)
    page = html.unescape(client.get("/app/ambassadeur/pilotage").text)
    assert "Jeremy Demo" in page and "Petits streamers" in page and "Lien de partage créé" in page
    assert "Snapchat" in page and "Twitch" in page and "Manquants : YouTube" in page
    from voilaclip import ambassadeur
    with db.session() as s:
        from voilaclip.models import User
        rang = next(r for r in ambassadeur.pilotage(s) if r["user"].id == uid)
        a = rang["activite"]
        assert (a["lives"], a["prets"], a["valides"], a["publies"]) == (1, 1, 1, 1)
        assert a["par_reseau"] == [("Snapchat", 1)] and a["relies"] == ["Twitch"] and rang["postes"] == 1
        assert s.get(User, uid).ambassadeur is True
    assert '<a href="/app/ambassadeur/pilotage" aria-current="page">' in page


# ---------------------------------------------------------------- statut : équipe ou collaboration commerciale

def test_partenaire_collaboration_commerciale_en_tete_sans_parler_au_nom_de_l_equipe(client, passerelle):
    """Relecture du 21/11/2026 : l'ambassadeur prévu est un streamer en collaboration commerciale (kit § 6), pas un
    membre de l'équipe. Sa mention est « Collaboration commerciale avec ASphere… », dans la langue du lieu, et il ne
    parle jamais au nom de l'équipe."""
    _entrer(client, "Streamer partenaire", statut="partenaire")
    client.post("/app/ambassadeur/signature", data={"signature": "Kaz, streamer sur Twitch"})
    assert "Statut : collaboration commerciale avec ASphere." in html.unescape(client.get("/app/ambassadeur").text)
    cid = _communaute(client)
    passerelle.reponse = {"messages": [
        {"titre": "", "texte": "Je vous présente VoilaClip : il repère les moments forts d'un live terminé et en monte "
                               "des shorts verticaux. Le lien est juste en dessous."},
        # Parle au nom de l'équipe : faux pour un partenaire, écartée.
        {"titre": "", "texte": "On a construit VoilaClip pour vous : vos retours nous aideraient beaucoup."},
        # Écrit sa propre mention : retirée, la seule est celle du code.
        {"titre": "", "texte": "Collaboration commerciale. Je vous présente VoilaClip, qui prépare des shorts verticaux "
                               "à partir d'un live terminé."},
    ]}
    _rediger(client, cid)
    consigne = passerelle.corps[0]["messages"][0]["content"]
    assert "N'EST PAS de l'équipe" in consigne and "collaboration commerciale avec ASphere" in consigne
    msgs = _messages(cid)
    assert [m.source for m in msgs] == ["assistant", "assistant", "regles"] and "equipe" in msgs[2].motif
    for m in msgs:
        assert m.texte.startswith(COLLABORATION + "\n\n"), m.texte
        assert m.statut == "partenaire" and "équipe" not in m.texte and m.texte.count("Collaboration commerciale") == 1
    assert not re.search(r"\b(?:nous|notre|nos)\b|on a construit", msgs[2].corps)

    # LinkedIn : la mention d'abord, puis la salutation et la présentation.
    cli = _communaute(client, plateforme="linkedin", nom="Agence Nova", notes="Agence de créateurs.")
    passerelle.panne = True
    _rediger(client, cli)
    m = _messages(cli)[0]
    assert m.texte.startswith("Collaboration commerciale avec ASphere, l'éditeur de VoilaClip, un service en ligne pour "
                              "les streamers.\n\nBonjour,\n\nJe suis Kaz, streamer sur Twitch.\n\n"), m.texte


@pytest.mark.parametrize(("langue", "mention"), [
    ("en", "Ad — paid partnership with ASphere"), ("es", "Publicidad — colaboración comercial con ASphere"),
    ("de", "Werbung — bezahlte Kooperation mit ASphere"), ("it", "Pubblicità — collaborazione commerciale con ASphere"),
    ("pt", "Publicidade — colaboração comercial com a ASphere")])
def test_la_mention_de_collaboration_commerciale_dans_chaque_langue(client, langue, mention):
    _entrer(client, f"Partenaire {langue}", statut="partenaire")
    cid = _communaute(client, langue=langue)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})      # sans passerelle
    for m in _messages(cid):
        assert m.texte.startswith(mention), m.texte


def test_sans_statut_aucune_redaction_ni_copie(client):
    _entrer(client, "Sans statut", statut=None)
    page = html.unescape(client.get("/app/ambassadeur").text)
    assert "Ton statut n'est pas encore posé" in page
    cid = _communaute(client)
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "Ton statut n'est pas encore posé" in page and 'action="/app/ambassadeur/communautes/' + cid + '/rediger"' \
        not in page
    r = html.unescape(client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"}).text)
    assert "un administrateur doit le choisir avant toute rédaction" in r and _messages(cid) == []


# ---------------------------------------------------------------- crible

@pytest.mark.parametrize(("langue", "phrase"), [
    ("fr", "J'utilise VoilaClip depuis quelques semaines et franchement ça me fait gagner un temps fou sur mes shorts."),
    ("fr", "Je vous le recommande vivement, il m'a changé la vie."),
    ("fr", "Je suis streamer moi aussi et j'ai découvert VoilaClip le mois dernier…"),
    ("en", "I have been using it for weeks and it saves me hours every week."),
    ("es", "Lo uso desde hace semanas y me ahorra horas…"),
    ("de", "Ich nutze es seit Wochen und spare jede Woche Stunden."),
    ("it", "Lo uso da settimane e mi fa risparmiare ore."),
    ("pt", "Uso-o há semanas e poupa-me horas."),
    ("fr", "Deux fois moins de temps passé au montage"),
    ("fr", "Un streamer sur deux…"),
    ("fr", "C'est 9 € par mois, avec 16 jours d'essai."),
    ("fr", "Tu reçois 3 shorts offerts et tu gagnes 2 heures par live."),
    ("fr", "Des shorts au format 9:16, montés en 2026."),
    ("en", "Three shorts from every stream."),
    ("fr", "Rien ne part sans la validation du streamer."),
    ("en", "Nothing is posted without your approval."),
])
def test_le_crible_refuse_les_phrases_relevees_par_la_relecture(env, langue, phrase):
    from voilaclip import ambassadeur
    assert ambassadeur.ecart(phrase, ("Petits streamers",), langue=langue), phrase


def test_le_crible_admet_un_jeu_connu_le_nom_du_lieu_et_la_regle_de_publication(env):
    from voilaclip import ambassadeur
    assert ambassadeur.ecart("Des shorts tirés de vos parties de Counter-Strike 2.", ()) == ""
    assert ambassadeur.ecart("Salut Streamers FR 2026 : une question sur vos shorts.", ("Streamers FR 2026",)) == ""
    assert ambassadeur.ecart("Salut à tous : une question pour 2026.", ("2026",)).startswith("chiffre")
    assert ambassadeur.ecart("Rien ne part sans sa validation, sauf une règle qu'il active : publier seuls les shorts "
                             "notés au-dessus d'un score.", ()) == ""
    # « nous » : admis pour l'équipe, écarté pour un partenaire.
    assert ambassadeur.ecart("Nous avons fait un outil pour vos lives terminés.", ()) == ""
    assert ambassadeur.ecart("Nous avons fait un outil pour vos lives terminés.", (), partenaire=True) \
        .startswith("equipe")
    assert ambassadeur.ecart("We made a tool for finished streams.", (), langue="en", partenaire=True) \
        .startswith("equipe")
    assert ambassadeur.ecart("Os presento una herramienta para vuestros directos.", (), langue="es",
                             partenaire=True) == ""


def test_chaque_gabarit_passe_le_crible_et_dit_l_exception_de_la_publication_automatique(env):
    """Les gabarits servent de secours à chaque version écartée : dans les six langues et pour les deux statuts, ils
    passent le crible du code et ne disent jamais « rien ne part sans validation » sans la règle de publication
    automatique (FAITS_PRODUIT)."""
    from voilaclip import ambassadeur, blog, i18n
    from voilaclip.models_ambassadeur import Communaute
    fait = next(f for f in blog.faits_produit() if f.startswith("Rien n'est publié sans la validation"))
    assert "au-dessus d'un score" in fait
    for langue in i18n.LANGS:
        accord = i18n.t("app.ambassadeur.texte.accord", langue)
        assert ambassadeur._NUANCE_AUTO.search(accord), (langue, accord)
        for plateforme in ("facebook", "reddit", "linkedin"):
            c = Communaute(nom="Lieu", plateforme=plateforme, langue=langue, regles="", notes="")
            for numero in (1, 2, 3):
                g = ambassadeur.gabarit(c, numero)
                assert accord in g["texte"], (langue, plateforme, numero)
                for texte in (g["texte"], g["titre"]):
                    if texte:
                        assert ambassadeur.ecart(texte, (), langue=langue, partenaire=True) == "", (langue, texte)
            corps = ambassadeur.composer(c, ambassadeur.gabarit(c, 1)["texte"], "https://x.test/l/a")
            langues = i18n.t("app.ambassadeur.texte.langues", langue)
            assert (langues in corps) is (langue != "fr"), (langue, corps)


# ---------------------------------------------------------------- ce qui ne se copie plus

def test_accord_refuse_plus_aucune_copie_ni_poste(client):
    from voilaclip import db
    from voilaclip.models_ambassadeur import Communaute
    _entrer(client, "Refuse")
    cid = _communaute(client)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    assert html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text).count("data-copier-de=") == 3
    with db.session() as s:
        s.get(Communaute, cid).accord = "refuse"
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "data-copier-de=" not in page and "ce message ne se copie plus" in page
    m = _messages(cid)[0]
    r = html.unescape(client.post(f"/app/ambassadeur/messages/{m.id}/poste", data={}).text)
    assert "Les modérateurs ont refusé : pas de message pour ce lieu." in r and _messages(cid)[0].poste_at is None


def test_un_lieu_qui_change_de_langue_ou_de_plateforme_rend_ses_messages_caducs(client):
    _entrer(client, "Change")
    cid = _communaute(client)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    champs = {"nom": "Petits streamers", "plateforme": "facebook", "langue": "en", "accord": "obtenu",
              "repos_jours": "14", "action": "enregistrer"}
    client.post(f"/app/ambassadeur/communautes/{cid}", data=champs)
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "data-copier-de=" not in page and "il ne se copie plus" in page
    assert page.index("Messages précédents") < page.index(_messages(cid)[0].texte[:40])
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    nouveaux = [m for m in _messages(cid) if m.langue == "en"]
    assert len(nouveaux) == 3 and all(m.texte.startswith("Disclosure: I'm part of the VoilaClip team.") for m in nouveaux)
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert page.count("data-copier-de=") == 3
    # Même chose quand la plateforme change (LinkedIn : salutation et présentation).
    client.post(f"/app/ambassadeur/communautes/{cid}", data={**champs, "plateforme": "linkedin"})
    assert "data-copier-de=" not in html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)


def test_au_repos_chaque_copie_demande_la_confirmation_et_poste_le_dit(client):
    _entrer(client, "Repos copie")
    cid = _communaute(client, repos_jours="14")
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    premier, second = _messages(cid)[:2]
    client.post(f"/app/ambassadeur/messages/{premier.id}/poste", data={})
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    # Les deux autres versions du même lot : la case des règles ET celle du repos avant chaque copie.
    assert page.count(f'data-regles="lu-{cid} repos-{cid}"') == 3 and f'id="repos-{cid}"' in page
    assert "Je confirme reposter ici avant le" in page
    r = html.unescape(client.post(f"/app/ambassadeur/messages/{second.id}/poste", data={}).text)
    assert "Ce lieu était au repos jusqu'au" in r and _messages(cid)[1].poste_at is not None


# ---------------------------------------------------------------- données d'une structure

def test_structure_jamais_une_personne_ni_ses_coordonnees_vers_la_passerelle(client, passerelle):
    _entrer(client, "Prospecteur")
    r = html.unescape(client.post("/app/ambassadeur/communautes", data={
        "nom": "Agence", "plateforme": "linkedin", "adresse": "https://www.linkedin.com/in/jeanne-dupont"}).text)
    assert "Pas de profil personnel" in r
    page = html.unescape(client.get("/app/ambassadeur").text)
    assert "jamais le nom d'une personne" in page and "jamais le profil d'une personne" in page
    cid = _communaute(client, plateforme="linkedin", nom="Agence Nova", adresse="https://www.linkedin.com/company/nova",
                      notes="Écrire à contact@nova.example ou au 06 12 34 56 78, voir https://nova.example/equipe.")
    passerelle.reponse = {"messages": []}
    _rediger(client, cid)
    consigne = passerelle.corps[0]["messages"][0]["content"]
    assert "Agence Nova" in consigne and "@" not in consigne.split("Le lieu :")[1]
    assert "06 12 34 56 78" not in consigne and "nova.example" not in consigne


# ---------------------------------------------------------------- seconde relecture du 21/11/2026

NAVIGATEUR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 "
              "Safari/537.36")
# Le navigateur intégré de Telegram sur Android : une personne, pas le robot d'aperçu.
NAVIGATEUR_TELEGRAM = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Mobile Safari/537.36 Telegram-Android/11.2.2 (Google Pixel 7; Android 14)")
ROBOTS_D_APERCU = (
    "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "LinkedInBot/1.0 (compatible; Mozilla/5.0; Apache-HttpClient +http://www.linkedin.com)",
    "Twitterbot/1.0",
    "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
    "TelegramBot (like TwitterBot)",
    "Mozilla/5.0 (compatible; redditbot/1.0; +http://www.reddit.com/feedback)",
    "WhatsApp/2.23.20.0 A",
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/601.2.4 (KHTML, like Gecko) Version/9.0.1 "
     "Safari/601.2.4 facebookexternalhit/1.1 Facebot Twitterbot/1.0"),                      # aperçu de Messages
)


def _clics() -> int:
    from voilaclip import db
    from voilaclip.models import LinkClick
    with db.session() as s:
        return s.query(LinkClick).count()


def test_les_robots_d_apercu_de_lien_ne_comptent_aucun_clic(client):
    """Chaque message collé dans un groupe, un serveur ou un message LinkedIn est lu par le robot d'aperçu du réseau :
    redirigé comme tout le monde, jamais compté comme un clic. Une personne, même dans le navigateur intégré de
    Telegram, l'est."""
    _entrer(client, "Apercus")
    cid = _communaute(client)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "accueil"})
    lien = urlparse(_messages(cid)[0].lien)
    chemin = f"{lien.path}?{lien.query}"
    visiteur = _autre_navigateur(client)
    for agent in ROBOTS_D_APERCU:
        r = visiteur.get(chemin, headers={"user-agent": agent}, follow_redirects=False)
        assert r.status_code == 302 and "depuis=ambassadeur" in r.headers["location"], agent
    assert _clics() == 0
    for agent in (NAVIGATEUR, NAVIGATEUR_TELEGRAM):
        assert visiteur.get(chemin, headers={"user-agent": agent}, follow_redirects=False).status_code == 302
    assert _clics() == 2
    # Les liens du streamer aussi : la page intermédiaire s'affiche, aucun clic n'est compté pour le robot.
    client.post("/app/liens", data={"label": "Boutique", "url": "https://boutique.example.com"})
    from voilaclip import db
    from voilaclip.models import TrackedLink
    with db.session() as s:
        code = s.query(TrackedLink).filter(TrackedLink.label == "Boutique").one().code
    assert visiteur.get(f"/l/{code}?s=discord", headers={"user-agent": ROBOTS_D_APERCU[0]}).status_code == 200
    assert _clics() == 2


def test_le_lien_d_une_communaute_supprimee_mene_a_notre_site_sans_attribution(client):
    """Les messages déjà postés restent en public : leur lien ne mène plus à une page vide (404), mais à la même page
    de notre site, sans origine d'ambassadeur et sans clic compté."""
    _entrer(client, "Supprimeur")
    cid = _communaute(client)
    client.post(f"/app/ambassadeur/communautes/{cid}/rediger", data={"cible": "tarifs"})
    lien = urlparse(_messages(cid)[0].lien)
    r = client.post(f"/app/ambassadeur/communautes/{cid}", data={"action": "supprimer", "confirmer": "oui"},
                    follow_redirects=False)
    assert r.status_code == 303
    r = _autre_navigateur(client).get(f"{lien.path}?{lien.query}", headers={"user-agent": NAVIGATEUR},
                                      follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "http://testserver/tarifs", r.headers.get("location")
    assert r.headers["cache-control"] == "no-store" and _clics() == 0
    assert _autre_navigateur(client).get("/l/inconnu", follow_redirects=False).status_code == 404


def test_le_crible_retire_tout_domaine_garde_la_phrase_du_produit_et_ecarte_qui_se_dit_de_l_equipe(env, monkeypatch):
    """Toute adresse écrite par le modèle part, quelle que soit son extension ; une phrase qui DÉCRIT le produit reste ;
    une version où la personne se dit de l'équipe est écartée entière (un gabarit la remplace) ; un nombre des notes
    ou des règles du lieu n'est jamais admis."""
    from voilaclip import ambassadeur
    from voilaclip.models_ambassadeur import Communaute
    c = Communaute(nom="Petits streamers", plateforme="facebook", langue="fr", regles="Pas de pub avant 3 mois.",
                   notes="Groupe de 12 000 membres.")
    produit = ("VoilaClip travaille sur tes lives terminés et en tire des shorts verticaux. Tu valides chaque short, ou "
               "tu actives une règle qui publie seuls ceux notés au-dessus d'un score. Ça te parle ?")
    domaines = ("Pour chaque créateur de contenu qui streame, VoilaClip prépare des shorts verticaux (voir opus.pro, "
                "vizard.ai, klap.live, outil.xyz, VoilaClip.AI ou contact@voilaclip.io). Ça te parle ?")
    brutes = [{"titre": "", "texte": produit},
              {"titre": "", "texte": "Je travaille chez VoilaClip et je voulais vous présenter l'outil."},
              {"titre": "", "texte": "Déjà 12 000 streamers l'utilisent chaque semaine."},
              {"titre": "", "texte": "Ton short est prêt en 3 minutes."},
              {"titre": "", "texte": domaines}]
    monkeypatch.setattr(ambassadeur, "demander_au_modele", lambda lieu, faits, statut: brutes)
    v = ambassadeur.versions(c, statut="equipe")
    assert [x["source"] for x in v] == ["assistant", "assistant", "regles"]
    assert v[0]["corps"] == produit                                                    # rien d'amputé
    assert "créateur de contenu" in v[1]["corps"]
    assert not re.search(r"(?i)opus|vizard|klap|outil\.xyz|\.ai\b|@|\.io\b", v[1]["corps"]), v[1]["corps"]
    assert v[2]["motif"].startswith("appartenance"), v[2]["motif"]
    assert all("12 000" not in x["corps"] and "3 minutes" not in x["corps"] for x in v)
    for phrase in (produit, "Un outil pour chaque créateur de contenu."):
        assert ambassadeur.nettoyer(c, phrase) == phrase
    assert ambassadeur.ecart("VoilaClip works on your finished streams and turns them into vertical shorts.", (),
                             langue="en") == ""
    for langue, phrase in (("fr", "Je fais partie de l'équipe VoilaClip."), ("fr", "Notre équipe lit chaque retour."),
                           ("fr", "Je suis le fondateur de VoilaClip."), ("en", "I work at VoilaClip, so I share it."),
                           ("en", "I'm part of the VoilaClip team."), ("es", "Trabajo en VoilaClip."),
                           ("de", "Ich arbeite bei VoilaClip."), ("it", "Lavoro per VoilaClip."),
                           ("pt", "Trabalho na VoilaClip.")):
        assert ambassadeur.ecart(phrase, (), langue=langue).startswith("appartenance"), phrase
    # Un partenaire qui écrirait travailler pour l'éditeur : écarté de même.
    assert ambassadeur.ecart("Je travaille pour ASphere, l'éditeur de VoilaClip.", (), partenaire=True) \
        .startswith("appartenance")


def test_les_liens_d_ambassadeur_ne_rendent_pas_un_moment_produit(env, monkeypatch):
    """« VoilaClip » dit pendant un live n'est pas un produit du streamer : le classement des moments ne lit jamais
    les liens d'ambassadeur de l'espace (pipeline et reprise des moments déjà en base)."""
    from voilaclip import db, links, models_mesure, pipeline, services
    from voilaclip.media import expressions
    from voilaclip.models import Account, Moment, Source
    with db.session() as s:
        acc = services.login_user(s, email="classement@example.com", name="Classement").account_id
        links.creer_lien_ambassadeur(s, acc, "http://testserver/?depuis=x")
        links.create(s, acc, "Ma boutique", "https://boutique.example.com")
        contexte = pipeline._contexte_classement(s, s.get(Account, acc))
        src = Source(account_id=acc, kind="upload", status="ready", duration=600, file_path="x", title="Live")
        s.add(src)
        s.flush()
        s.add(Moment(account_id=acc, source_id=src.id, start=10.0, end=40.0, peak=20.0))
    assert contexte["liens"] == [("Ma boutique", "https://boutique.example.com")]
    assert "voilaclip" not in expressions.mots_produit("je teste voilaclip ce soir", contexte["liens"])
    vus = []

    def classer(**kw):
        vus.append(kw["liens"])
        return {"detail": {}, "important": False}
    monkeypatch.setattr(expressions, "classer", classer)
    with db.session() as s:
        assert models_mesure.reprendre_classement(s) == 1
    assert vus == [[("Ma boutique", "https://boutique.example.com")]]


def test_le_bouton_d_un_article_garde_l_origine_de_l_ambassadeur_sans_adresse_mal_formee(client):
    from test_blog import _publier
    slug = _publier()
    cid = "a" * 32
    page = client.get(f"/blog/{slug}?depuis=ambassadeur:{cid}&utm_content={'b' * 32}").text
    appel = re.search(r'<aside class="pan solo" data-cta="article">.*?</aside>', page, re.DOTALL).group(0)
    essai = html.unescape(re.search(r'href="(/inscription[^"]*)"', appel).group(1))
    params = parse_qs(urlparse(essai).query)
    assert essai.count("?") == 1 and params["depuis"] == [f"ambassadeur:{cid}"], essai
    assert params["utm_medium"] == ["ambassadeur"] and params["utm_content"] == ["b" * 32]
    # Sans lien d'ambassadeur, l'article garde son origine à lui.
    assert f'href="/inscription?depuis=blog-{slug}"' in client.get(f"/blog/{slug}").text


def test_donner_ou_retirer_l_acces_ambassadeur_laisse_une_trace_au_journal(client, monkeypatch, caplog):
    import logging

    from voilaclip import config
    login(client, "Trace")
    uid, _ = _utilisateur("Trace")
    admin_id = _entrer(client, "Admin trace", ambassadeur=False, admin=True)
    with caplog.at_level(logging.INFO):
        client.post(f"/admin/utilisateurs/{uid}/ambassadeur",
                    data={"ambassadeur": "1", "confirmer": "1", "statut": "equipe"})
        client.post(f"/admin/utilisateurs/{uid}/ambassadeur", data={"ambassadeur": "0", "confirmer": "1"})
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token=JETON))
        r = client.post(f"/api/admin/utilisateurs/{uid}", json={"ambassadeur": True, "ambassadeur_statut": "partenaire"},
                        headers={"Authorization": f"Bearer {JETON}"})
        assert r.status_code == 200
    journal = caplog.text
    assert f"administration : utilisateur {uid} ambassadeur=True statut=equipe (par {admin_id})" in journal
    assert f"administration : utilisateur {uid} ambassadeur=False statut=- (par {admin_id})" in journal
    assert (f"administration : utilisateur {uid} ambassadeur=True statut=partenaire (par l'API d'administration)"
            in journal)


def test_les_origines_des_inscriptions_regroupent_les_liens_d_ambassadeur(client):
    """Le tableau « origines des inscriptions » de /admin ne montre jamais l'identifiant d'une communauté : une seule
    ligne « lien d'ambassadeur » (le détail par communauté est au pilotage)."""
    from voilaclip import db, inscriptions
    from voilaclip.models import Account
    from voilaclip.web import admin
    with db.session() as s:
        for nom, depuis in (("Arrivee-1", f"ambassadeur:{'a' * 32}"), ("Arrivee-2", f"ambassadeur:{'b' * 32}"),
                            ("Arrivee-3", "comparatif")):
            s.add(Account(name=nom, settings={"origine": {"depuis": depuis}}))
    with db.session() as s:
        origines = {r["cle"]: r["n"] for r in inscriptions.decompte(s)["origines"]}
    assert origines.get("ambassadeur") == 2 and origines.get("comparatif") == 1, origines
    assert not any(cle.startswith("ambassadeur:") for cle in origines), origines
    assert admin._libelle_origine("ambassadeur").startswith("lien d'ambassadeur")
    _entrer(client, "Regie des origines", ambassadeur=False, admin=True)
    page = html.unescape(client.get("/admin/croissance").text)
    assert "a" * 32 not in page and "b" * 32 not in page and "lien d'ambassadeur" in page


def test_seuls_les_valideurs_listes_valident_une_version_du_modele(client, passerelle, monkeypatch):
    """Décision de Benjamin du 22/11/2026 (« B ok ») : `AMBASSADEUR_VALIDEURS` posé, un autre administrateur ne voit
    ni le bouton ni la route (404) ; la personne listée valide. Vide : tout administrateur (comportement d'avant)."""
    from voilaclip import config
    _entrer(client, "Jeremie")
    cid = _communaute(client)
    passerelle.reponse = {"messages": [
        {"titre": "", "texte": "Pour les streamers pressés : VoilaClip repère les moments forts d'un live terminé et "
                               "prépare des shorts verticaux sous-titrés. Vous validez chaque short avant qu'il parte."},
        {"titre": "", "texte": "Question : comment tirez-vous des shorts de vos lives ? VoilaClip le fait sur un live "
                               "terminé, et vous validez chaque short."},
        {"titre": "", "texte": "VoilaClip monte des shorts verticaux à partir de vos VOD ; vous gardez la main sur chaque "
                               "short."}]}
    _rediger(client, cid)
    a_valider = [m for m in _messages(cid) if m.source == "assistant" and m.valide_at is None]
    assert a_valider, [(m.source, m.motif) for m in _messages(cid)]
    m = a_valider[0]
    benjamin = _entrer(client, "Benjamin", ambassadeur=False, admin=True)
    autre = _entrer(client, "Autre admin", ambassadeur=False, admin=True)
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, ambassadeur_valideurs=(benjamin,)))
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert m.texte in page and "Valider ce texte" not in page        # il voit le texte, sans pouvoir le valider
    assert client.post(f"/app/ambassadeur/messages/{m.id}/valider", data={"relu": "oui"}).status_code == 404
    assert _messages(cid)[[x.id for x in _messages(cid)].index(m.id)].valide_at is None
    _entrer(client, "Benjamin", ambassadeur=False, admin=True)
    page = html.unescape(client.get(f"/app/ambassadeur/communautes/{cid}").text)
    assert "Valider ce texte" in page
    client.post(f"/app/ambassadeur/messages/{m.id}/valider", data={"relu": "oui"})
    valide = next(x for x in _messages(cid) if x.id == m.id)
    assert valide.valide_at is not None and valide.valide_par == benjamin != autre


def test_la_liste_des_valideurs_se_lit_dans_l_environnement(monkeypatch):
    from voilaclip import config
    monkeypatch.setenv("AMBASSADEUR_VALIDEURS", " abc , def,abc ")
    assert config.load_settings().ambassadeur_valideurs == ("abc", "def")
    monkeypatch.delenv("AMBASSADEUR_VALIDEURS")
    assert config.load_settings().ambassadeur_valideurs == ()


def test_le_troisieme_gabarit_parle_du_direct_seulement_quand_il_est_ouvert_a_tous(env, monkeypatch):
    """Retouche validée par Benjamin le 22/11/2026 : le 3e message (groupes et LinkedIn) dit le direct depuis OBS tant
    qu'il est ouvert à TOUS ; fermé ou réservé à une recette, il redevient celui des lives terminés."""
    from voilaclip import ambassadeur, config
    from voilaclip.models_ambassadeur import Communaute
    for plateforme in ("facebook", "linkedin"):
        c = Communaute(nom="Lieu", plateforme=plateforme, langue="fr", regles="", accord="obtenu")
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, direct="distant", direct_essai=()))
        ouvert = ambassadeur.gabarit(c, 3)["texte"]
        assert "OBS" in ouvert and "pendant" in ouvert and "sauf s'il active lui-même" in ouvert, ouvert
        assert ambassadeur.ecart(ouvert, langue="fr") == "", ambassadeur.ecart(ouvert, langue="fr")
        for reglage in ({"direct": "0"}, {"direct": "distant", "direct_essai": ("recette",)}):
            monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **reglage))
            assert "OBS" not in ambassadeur.gabarit(c, 3)["texte"], reglage
