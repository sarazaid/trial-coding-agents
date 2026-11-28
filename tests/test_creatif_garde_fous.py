"""Garde-fous de la bibliothèque ouverte (fusion du lot « créatif », 16/11) : un test par garde-fou.

a. la garantie obligatoire à CHAQUE import, contrôlée par le serveur, et sa preuve gardée avec le média ;
b. la clause des conditions d'utilisation, dans les six langues ;
c. le circuit de signalement (page publique, protections, administration) et de retrait (fichier, recettes,
   shorts, trace), la fermeture de la bibliothèque d'un espace, ce que voit le streamer ;
d. ni promotion ni partage : un média n'existe que dans son espace ;
et la porte des fichiers (trois fonctions). Aucun appel réseau, aucun ffmpeg, aucun e-mail."""
from __future__ import annotations

import ast
import io
import time
from html import unescape
from pathlib import Path

import pytest
from conftest import login

RACINE = Path(__file__).resolve().parent.parent
LANGUES = ("fr", "en", "es", "de", "it", "pt")
PAGES_SIGNALER = {"fr": "/signaler-un-contenu", "en": "/en/report-content", "es": "/es/denunciar-contenido",
                  "de": "/de/inhalt-melden", "it": "/it/segnala-contenuto", "pt": "/pt/denunciar-conteudo"}


def _png(couleur=(255, 229, 0)) -> bytes:
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (64, 64), couleur).save(tampon, "PNG")
    return tampon.getvalue()


def _moi(nom: str):
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        u = s.query(User).filter(User.name == nom).one()
        return u.account_id, u.id


def _espace(client, nom: str) -> dict:
    """Un espace connecté avec une vidéo (fichier d'origine présent) et un short prêt."""
    from voilaclip import db
    from voilaclip.models import Moment, Short, Source
    login(client, nom)
    acc, uid = _moi(nom)
    with db.session() as s:
        src = Source(account_id=acc, kind="upload", title="Live", status="ready", duration=600, width=1920,
                     height=1080, file_path=f"comptes/{acc}/x/source.mp4", game="fortnite", analysis={})
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=10, end=40, peak=26, labels=["death"],
                   signals={"death": 0.9}, score=1.2, auto_start=10, auto_end=40, avis={})
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="Titre",
                   video_path=f"comptes/{acc}/x/shorts/a.mp4", duration=30.0, variants={"hooks": ["REGARDE"]})
        s.add(sh)
        s.flush()
        return {"acc": acc, "uid": uid, "short": sh.id, "src": src.id, "moment": m.id}


def _short_avec_insert(espace: dict, media_id: str, statut: str) -> str:
    """Un short de l'espace dont la recette pose ce média, dans l'état donné."""
    from voilaclip import db
    from voilaclip.media import effets
    from voilaclip.models import Short
    recette = effets.ajouter(effets.nouvelle("sobre"), "insert", "pic", {"media": media_id, "mode": "plein"})
    with db.session() as s:
        sh = Short(account_id=espace["acc"], source_id=espace["src"], moment_id=espace["moment"], status=statut,
                   title=f"Short {statut}", video_path=f"comptes/{espace['acc']}/x/shorts/{statut}.mp4",
                   variants={"montage": recette})
        s.add(sh)
        s.flush()
        return sh.id


def _admin(client, nom: str = "Modération") -> str:
    from voilaclip import db
    from voilaclip.models import User
    client.cookies.clear()
    login(client, nom)
    with db.session() as s:
        user = s.query(User).filter(User.name == nom).one()
        user.is_admin = True
        return user.id


# ---------------------------------------------------------------- a. la garantie, à chaque import

def test_a_import_sans_la_case_refuse_par_le_serveur_et_preuve_gardee(client):
    from voilaclip import bibliotheque, db, i18n
    from voilaclip.models_creatif import MediaPerso
    ids = _espace(client, "Garante")
    # Appels directs, sans passer par la page : sans la case, avec une valeur fausse, avec la case seule sans fichier.
    for donnees in ({"nom": "x"}, {"nom": "x", "garantie": "non"}, {"nom": "x", "garantie": "on"},
                    {"nom": "x", "garantie": ""}):
        r = client.post("/app/bibliotheque", data=donnees, files={"fichier": ("x.png", _png(), "image/png")},
                        follow_redirects=True)
        assert r.status_code == 200 and "Ce média est à moi" in unescape(r.text), donnees
    with db.session() as s:
        assert s.query(MediaPerso).count() == 0
        # La fonction elle-même : seule la valeur True passe (ni « oui », ni 1).
        for garantie in (False, "oui", 1, None):
            with pytest.raises(bibliotheque.Refus, match="garantie"):
                bibliotheque.importer(s, ids["acc"], ids["uid"], "x", _png(), garantie=garantie)
    assert not list(bibliotheque.dossier(ids["acc"]).iterdir())       # aucun fichier n'est entré
    # Avec la case, en allemand : la preuve garde la date, la personne, la version, la langue et le texte lu.
    client.post("/langue", data={"langue": "de", "suite": "/app"}, follow_redirects=False)
    avant = time.time()
    r = client.post("/app/bibliotheque", data={"nom": "Logo", "garantie": "oui"},
                    files={"fichier": ("logo.png", _png(), "image/png")}, follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        (media,) = s.query(MediaPerso).all()
        assert media.garantie_par == ids["uid"] and media.garantie_at.timestamp() >= avant - 1
        assert media.garantie_version == bibliotheque.GARANTIE_VERSION and media.garantie_lang == "de"
        assert media.garantie_texte == i18n.t("app.bibliotheque.importer.garantie", "de")
        assert media.garantie_texte.startswith("Diese Datei gehört mir")


# ---------------------------------------------------------------- b. la clause des conditions d'utilisation

def test_b_clause_des_conditions_dans_les_six_langues(client):
    from voilaclip import i18n
    cles = ("titre_article", "p1", "p2", "p3", "p4", "signaler_html")
    for cle in cles:
        textes = {lang: i18n.catalogs()[lang].get(f"site.conditions.medias.{cle}") for lang in LANGUES}
        assert all(textes.values()), (cle, textes)
        assert len(set(textes.values())) == len(LANGUES), (cle, textes)        # six vraies traductions
    page = unescape(client.get("/conditions").text)
    assert "Médias que tu importes" in page and "16 novembre 2026" in page
    assert "retirons de ta bibliothèque" in page and "fermer ta bibliothèque, puis ton compte" in page
    assert 'href="/signaler-un-contenu"' in page
    # La clause se lit aussi dans la langue de la personne : page « Signaler un contenu » et bibliothèque.
    for lang, chemin in PAGES_SIGNALER.items():
        texte = unescape(client.get(chemin).text)
        assert i18n.t("site.conditions.medias.p1", lang) in texte, lang
    _espace(client, "Lectrice")
    assert i18n.t("site.conditions.medias.p3", "fr") in unescape(client.get("/app/bibliotheque").text)


# ---------------------------------------------------------------- c. signalement, retrait, fermeture

def test_c_page_publique_six_langues_formulaire_seul_et_pied_de_page(client):
    for lang, chemin in PAGES_SIGNALER.items():
        r = client.get(chemin)
        assert r.status_code == 200, chemin
        assert 'action="/signaler-un-contenu"' in r.text and 'name="website"' in r.text, chemin
        assert 'name="started"' in r.text and 'name="bonne_foi"' in r.text and f'value="{lang}"' in r.text
        assert "mailto:" not in r.text and "tel:" not in r.text, chemin
    assert 'href="/signaler-un-contenu"' in client.get("/").text
    assert 'href="/en/report-content"' in client.get("/en").text
    assert 'href="/de/inhalt-melden"' in client.get("/de/preise").text


def _texte(r) -> str:
    """Le texte d'une réponse, entités décodées et espaces insécables du français ramenées à des espaces."""
    return unescape(r.text).replace(" ", " ")


def _envoi(**champs) -> dict:
    return {"langue": "fr", "qualite": "titulaire", "name": "Studio Essai", "email": "droits@example.com",
            "adresse": "https://www.youtube.com/shorts/abc", "oeuvre": "Notre film", "bonne_foi": "oui",
            "consent": "oui", "message": "Notre film apparaît à 0:12 sans autorisation.",
            "started": str(int(time.time()) - 30), "website": "", **champs}


def test_c_signalement_garde_protections_et_administration(client):
    from voilaclip import db
    from voilaclip.models_creatif import SignalementContenu
    from voilaclip.web import signalements
    signalements.DEBIT.vider()
    r = client.post("/signaler-un-contenu", data=_envoi(), follow_redirects=True)
    assert "Merci, ton signalement est bien arrivé." in unescape(r.text)
    # Champ piège rempli, envoi trop rapide : gardés avec leur motif, même réponse.
    for champs, motif in (({"website": "http://spam.example"}, "piege"), ({"started": str(int(time.time()))},
                                                                          "trop_rapide")):
        r = client.post("/signaler-un-contenu", data=_envoi(**champs), follow_redirects=True)
        assert "Merci, ton signalement est bien arrivé." in unescape(r.text), motif
    # Incomplet (sans la bonne foi, sans adresse) : rien de gardé, le formulaire le dit.
    signalements.DEBIT.vider()
    for champs in ({"bonne_foi": ""}, {"adresse": ""}, {"email": "pas-une-adresse"}, {"message": "court"}):
        r = client.post("/signaler-un-contenu", data=_envoi(**champs), follow_redirects=True)
        assert "coche les deux cases" in unescape(r.text), champs
    with db.session() as s:
        lignes = s.query(SignalementContenu).order_by(SignalementContenu.created_at).all()
        assert [x.motif for x in lignes] == ["", "piege", "trop_rapide"]
        assert lignes[0].statut == "nouveau" and lignes[0].bonne_foi and lignes[0].email == "droits@example.com"
        premier = lignes[0].id
    # Il arrive dans l'administration, et nulle part ailleurs : 404 pour un streamer.
    _espace(client, "Curieux")
    assert client.get("/admin/signalements").status_code == 404
    _admin(client)
    page = unescape(client.get("/admin/signalements").text)
    assert "Notre film apparaît à 0:12" in page and "https://www.youtube.com/shorts/abc" in page
    assert '<a href="https://www.youtube.com' not in page                # rien de saisi n'est un lien
    assert "droits@example.com" not in page                              # aucune adresse à l'écran…
    assert client.get(f"/admin/signalements/{premier}/adresse").text == "droits@example.com"   # …à la demande


def test_c_signalement_debit_par_adresse(client):
    from voilaclip.web import signalements
    # Cinq envois par adresse et par dix minutes (comme le formulaire de contact) ; l'intergiciel de débit du site
    # borne aussi la route (8 par dix minutes, voilaclip/web/limite.py).
    signalements.DEBIT.vider()
    for _ in range(5):
        client.post("/signaler-un-contenu", data=_envoi(), follow_redirects=False)
    r = client.post("/signaler-un-contenu", data=_envoi(), follow_redirects=True)
    assert "Trop de signalements" in unescape(r.text)


def test_c_retrait_par_l_administrateur(client):
    from voilaclip import bibliotheque, db, services
    from voilaclip.models import Job, Publication, Short
    from voilaclip.models_creatif import MediaPerso, SignalementContenu
    ids = _espace(client, "Retiree")
    with db.session() as s:
        media = bibliotheque.importer(s, ids["acc"], ids["uid"], "Extrait", _png(), garantie=True)
        media_id, chemin = media.id, bibliotheque.chemin_local(ids["acc"], media.path)
        sig = bibliotheque.signaler(s, lang="fr", qualite="titulaire", name="Studio", email="d@example.com",
                                    adresse="https://x.example/s", oeuvre="", message="Notre image.", bonne_foi=True)
        sig_id = sig.id
    assert chemin.is_file()
    pret = _short_avec_insert(ids, media_id, "ready")
    publie = _short_avec_insert(ids, media_id, "published")
    programme = _short_avec_insert(ids, media_id, "scheduled")
    with db.session() as s:
        s.add(Publication(account_id=ids["acc"], short_id=programme, provider="youtube", status="scheduled"))
    admin_id = _admin(client)
    # Sans la confirmation : rien ne bouge.
    url = f"/admin/espaces/{ids['acc']}/bibliotheque/{media_id}/retirer"
    client.post(url, data={"raison": "signalement"}, follow_redirects=False)
    assert chemin.is_file()
    r = client.post(url, data={"raison": "signalement", "note": "Signalé par l'auteur.", "signalement": sig_id,
                               "confirmer": "1"}, follow_redirects=True)
    assert "Média retiré. Shorts remontés : 2 ; marqués « à remonter » : 1" in _texte(r)
    assert not chemin.exists()                                           # ni fichier…
    with db.session() as s:
        media = s.get(MediaPerso, media_id)
        assert (media.retire_par, media.retire_raison, media.signalement_id) == (admin_id, "signalement", sig_id)
        assert media.retire_at is not None and media.retire_note == "Signalé par l'auteur."
        for short_id in (pret, publie, programme):                       # … ni recette
            recette = s.get(Short, short_id).variants["montage"]
            assert not [e for e in recette["effets"] if e["nom"] == "insert"], short_id
            assert recette["retraits"][0]["media"] == media_id
        assert s.get(Short, pret).status == "queued" and s.get(Short, programme).status == "queued"
        assert {j.payload["short_id"] for j in s.query(Job).filter(Job.kind == "render")} == {pret, programme}
        (pub,) = s.query(Publication).filter(Publication.short_id == programme).all()
        assert pub.status == "failed" and pub.error == "Annulée : média retiré par VoilaClip."
        assert s.get(Short, publie).status == "published" and bibliotheque.a_remonter(s.get(Short, publie))
        assert s.get(SignalementContenu, sig_id).statut == "traite"
        assert s.get(SignalementContenu, sig_id).media_id == media_id
        # Le short publié qui le contient ne repart sur aucun réseau tant qu'il n'est pas remonté.
        with pytest.raises(services.Refused, match="remonte-le"):
            services.request_publication(s, ids["acc"], publie, "youtube", None)
    assert bibliotheque.fichiers(ids["acc"]) == {}
    # Le streamer voit le retrait, la date et le motif ; il ne peut ni l'ouvrir, ni le supprimer, ni le poser.
    client.cookies.clear()
    login(client, "Retiree")
    page = unescape(client.get("/app/bibliotheque").text)
    assert "Médias retirés par VoilaClip" in page and "signalement d'un ayant droit" in page
    assert "Signalé par l'auteur." in page
    assert client.get(f"/app/bibliotheque/{media_id}/fichier").status_code == 404
    assert client.post(f"/app/bibliotheque/{media_id}/supprimer", follow_redirects=False).status_code == 404
    client.post(f"/app/shorts/{ids['short']}/montage", data={"action": "inserer", "media": media_id, "mode": "plein",
                                                            "repere": "pic"})
    with db.session() as s:
        assert "montage" not in (s.get(Short, ids["short"]).variants or {})
    assert "est dans ce short, déjà publié" in unescape(client.get(f"/app/shorts/{publie}").text)


def test_c_bibliotheque_fermee_pour_un_espace(client):
    from voilaclip import bibliotheque, db
    from voilaclip.models import Account
    ferme = _espace(client, "Fermee")
    with db.session() as s:
        media_id = bibliotheque.importer(s, ferme["acc"], ferme["uid"], "Logo", _png(), garantie=True).id
    client.cookies.clear()
    autre = _espace(client, "Ouverte")
    _admin(client)
    url = f"/admin/espaces/{ferme['acc']}/bibliotheque/fermeture"
    assert "Bibliothèque fermée." in _texte(client.post(url, data={"action": "fermer", "raison": "recidive",
                                                                   "confirmer": "1"}, follow_redirects=True))
    with db.session() as s:
        assert bibliotheque.fermeture(s.get(Account, ferme["acc"]).settings)["raison"] == "recidive"
        with pytest.raises(bibliotheque.Refus, match="ferme_espace"):
            bibliotheque.importer(s, ferme["acc"], ferme["uid"], "x", _png(), garantie=True)
        assert bibliotheque.importer(s, autre["acc"], autre["uid"], "x", _png(), garantie=True)   # l'autre, non
    assert bibliotheque.fichiers(ferme["acc"]) == {} and bibliotheque.fichiers(autre["acc"])
    client.cookies.clear()
    login(client, "Fermee")
    page = unescape(client.get("/app/bibliotheque").text)
    assert "Ta bibliothèque est fermée" in page and "signalements répétés" in page
    assert 'action="/app/bibliotheque"' not in page                      # plus de formulaire d'import
    r = client.post("/app/bibliotheque", data={"garantie": "oui"}, files={"fichier": ("x.png", _png(), "image/png")},
                    follow_redirects=True)
    assert "tu ne peux plus importer" in unescape(r.text)
    assert "les inserts ne sont plus posés" in unescape(client.get(f"/app/shorts/{ferme['short']}").text)
    client.post(f"/app/shorts/{ferme['short']}/montage", data={"action": "inserer", "media": media_id,
                                                              "mode": "plein", "repere": "pic"})
    with db.session() as s:
        from voilaclip.models import Short
        assert "montage" not in (s.get(Short, ferme["short"]).variants or {})
    # Rouverte par l'administration : tout revient.
    _admin(client)
    client.post(url, data={"action": "rouvrir", "confirmer": "1"})
    assert bibliotheque.fichiers(ferme["acc"])


# ---------------------------------------------------------------- d. ni promotion ni partage

def test_d_un_media_n_existe_que_dans_son_espace(client):
    from voilaclip import bibliotheque, db
    a = _espace(client, "Alice")
    with db.session() as s:
        media_id = bibliotheque.importer(s, a["acc"], a["uid"], "Logo-Alice", _png(), garantie=True).id
    assert client.get(f"/app/bibliotheque/{media_id}/fichier").status_code == 200
    client.cookies.clear()
    assert client.get(f"/app/bibliotheque/{media_id}/fichier", follow_redirects=False).status_code in (303, 401, 404)
    b = _espace(client, "Bruno")
    assert client.get(f"/app/bibliotheque/{media_id}/fichier").status_code == 404
    page = client.get("/app/bibliotheque").text
    assert "Logo-Alice" not in page, page
    assert media_id not in page
    assert media_id not in client.get(f"/app/shorts/{b['short']}").text
    with db.session() as s:
        assert bibliotheque.media_de(s, b["acc"], media_id) is None and bibliotheque.media_de(s, a["acc"], media_id)
    # Aucune page publique ne montre un média, et aucun texte n'invite à importer le contenu d'autrui.
    for chemin in ("/", "/montage-shorts", "/signaler-un-contenu", "/en/short-editing"):
        assert "/app/bibliotheque/" not in client.get(chemin).text, chemin
    from voilaclip import i18n
    for lang in LANGUES:
        for cle, texte in i18n.catalogs()[lang].items():
            if cle.startswith(("app.bibliotheque.", "app.effets.inserer.")) and isinstance(texte, str):
                assert "références" not in texte and "references" not in texte, (lang, cle)


# ---------------------------------------------------------------- la porte des fichiers

def test_la_porte_des_fichiers_de_la_bibliotheque():
    """Trois fonctions seulement touchent aux fichiers de la bibliothèque (lire, écrire, supprimer) ; le reste du
    lot passe par elles. Le jour du stockage objet, elles seules changent."""
    porte = {"chemin_local", "ecrire", "effacer", "dossier"}
    fichiers_ops = {"account_file", "account_dir", "write_atomic", "abs_path", "unlink", "write_bytes", "open",
                    "read_bytes", "remove", "rmtree", "local", "publier", "supprimer"}
    module = ast.parse((RACINE / "voilaclip" / "bibliotheque.py").read_text(encoding="utf-8"))
    for fonction in (n for n in module.body if isinstance(n, ast.FunctionDef) and n.name not in porte):
        for appel in (n for n in ast.walk(fonction) if isinstance(n, ast.Call)):
            nom = appel.func.attr if isinstance(appel.func, ast.Attribute) else getattr(appel.func, "id", "")
            cible = getattr(appel.func, "value", None)
            if nom in fichiers_ops and not (nom == "supprimer" and getattr(cible, "id", "") != "storage"):
                assert getattr(cible, "id", "") not in ("storage", "path", "cible", "chemin"), (fonction.name, nom)
                assert nom not in ("account_file", "write_atomic", "unlink", "write_bytes"), (fonction.name, nom)
    for nom in ("voilaclip/web/creatif.py", "voilaclip/web/signalements.py", "voilaclip/media/effets.py"):
        source = (RACINE / nom).read_text(encoding="utf-8")
        assert "storage.account_file" not in source and "write_atomic" not in source, nom
        assert "bibliotheque.dossier(" not in source, nom
