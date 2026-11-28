"""Seconde passe des langues, partie 1 : le tableau de bord (/app), page d'arrivée de l'espace.

- /app rendu en anglais sans un mot du français de son gabarit, ses scripts parlant la langue de la page ;
- les messages gardés EN BASE en français (pipeline, quotas, refus d'import) traduits à l'affichage, variables
  comprises, et TOUS ceux que `pipeline.ingest` peut poser reconnus ;
- les réponses JSON montrées par les scripts dans la langue de la personne, codes HTTP inchangés ;
- le corps des conseils, devenu texte des dictionnaires ;
- les formats : nombres à virgule, durées, langue de la page de paiement.
"""
import ast
import html
import inspect
import json
import re

from conftest import login

from voilaclip import i18n

LOT = "espace2"


def _lot(langue: str) -> dict[str, object]:
    """Les clés du lot « espace2 » d'une langue, à plat (un pluriel reste un dictionnaire de formes)."""
    brut = json.loads((i18n.LOCALES_DIR / f"{langue}.{LOT}.json").read_text(encoding="utf-8"))
    plat: dict[str, object] = {}

    def descendre(noeud: dict, prefixe: str) -> None:
        for nom, valeur in noeud.items():
            if isinstance(valeur, dict) and not set(valeur) <= set(i18n.PLURAL_FORMS):
                descendre(valeur, f"{prefixe}{nom}.")
            else:
                plat[prefixe + nom] = valeur

    descendre(brut, "")
    return plat


def _visible(page: str) -> str:
    """Le texte d'une page, sans balises ni scripts, attributs visibles compris."""
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.DOTALL)
    attributs = " ".join(m[2] for m in re.finditer(r'\b(title|aria-label|placeholder|alt)="([^"]*)"', page))
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page) + " " + attributs))


def _present(texte: str, page: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(texte)}(?![\w-])", page) is not None


# ---------------------------------------------------------------- le lot

def test_le_lot_espace2_existe_en_francais_et_en_anglais_avec_les_memes_cles():
    fr, en = _lot("fr"), _lot("en")
    assert set(fr) == set(en) and len(fr) > 100
    assert all(cle.startswith("app.espace2.") for cle in fr)
    for cle, valeur in fr.items():
        formes_fr = valeur if isinstance(valeur, dict) else {"": valeur}
        formes_en = en[cle] if isinstance(en[cle], dict) else {"": en[cle]}
        assert set(formes_fr) == set(formes_en), cle
        for forme, texte in formes_fr.items():
            assert texte.strip() and formes_en[forme].strip(), (cle, forme)
            assert i18n.placeholders(texte) == i18n.placeholders(formes_en[forme]), (cle, forme)


# ---------------------------------------------------------------- /app en anglais

# Le français d'origine du tableau de bord et de ses scripts (avant cette passe) : plus un seul en anglais.
FRANCAIS_DU_TABLEAU = (
    "Salut", "short à valider", "shorts à valider", "validés ou programmés", "publiés", "Envoyer une vidéo",
    "Glisse ici ton fichier de live", "L'envoi reprend tout seul s'il est coupé.", "Choisir un fichier", "Jeu",
    "Importer par lien", "Lien de la vidéo", "Importer", "Tes dernières VOD Twitch", "Faire des shorts", "vues",
    "À valider", "Mes vidéos", "Rien pour l'instant : envoie ton premier live ci-dessus.", "Vidéo", "Durée",
    "État", "Ouvrir", "Autre jeu (mode générique)", "Préparation…", "Connexion perdue", "Envoi terminé",
    "Échec de l'envoi", "Vérification que la vidéo est bien sur ta chaîne…", "aucune piste vidéo dans ce fichier",
    "vidéo trop courte", "Quota de la formule", "La vidéo n'a pas pu être récupérée", "même live que",
    "En attente : tes vidéos passent deux par deux",
)


def _sources_en_echec(client, nom: str) -> str:
    """Un espace avec cinq vidéos (le tableau de bord en montre cinq), chacune avec un message gardé en base."""
    from voilaclip import db, pipeline
    from voilaclip.models import Source, User

    login(client, nom)
    with db.session() as s:
        compte = s.query(User).filter(User.name == nom).one().account_id
        for titre, etat, message in (
                ("Live 1", "queued", pipeline.EN_ATTENTE_DE_TOUR),
                ("Live 2", "failed", "aucune piste vidéo dans ce fichier"),
                ("Live 3", "failed", f"vidéo trop courte ({8:.0f} s, minimum {pipeline.MIN_DURATION} s)"),
                ("Live 4", "failed", "Quota de la formule Essai atteint (5.0 h sur 5 h ce mois-ci)."),
                ("Live 5", "failed", "même live que « Live du dimanche », déjà dans ton espace : laissé de côté")):
            s.add(Source(account_id=compte, kind="upload", title=titre, status=etat, error=message,
                         file_path="sources/x.mp4"))
    return compte


def test_le_tableau_de_bord_n_a_plus_un_mot_de_francais_en_anglais(client, monkeypatch):
    from voilaclip import db, services
    from voilaclip.integrations import twitch

    compte = _sources_en_echec(client, "Accueil")
    with db.session() as s:
        services.upsert_connection(s, compte, "twitch", "tw-accueil", "accueil", {"scope": []}, {"login": "accueil"})
    monkeypatch.setattr(twitch, "configured", lambda: True)
    monkeypatch.setattr(twitch, "list_videos", lambda user_id, first=8: [
        {"id": "2926102355", "title": "KACKY", "duration": "1h5m3s", "view_count": 1}])

    client.post("/langue", data={"langue": "en"})
    page = client.get("/app").text
    assert '<html lang="en">' in page
    texte = _visible(page)
    assert not re.search(r"\b(?:app|commun)\.[a-z0-9_]+\.[a-z0-9_.]+", texte)         # aucune clé nue
    restes = [fr for fr in FRANCAIS_DU_TABLEAU if _present(fr, texte) or _present(html.escape(fr), page)]
    assert restes == []
    for repere in ("Hi Accueil", "0 shorts to review", "0 approved or scheduled", "0 published", "Upload a video",
                   "Drop your stream file here", "Choose a file", "Import from a link", "Import", "My videos",
                   "Your latest Twitch VODs", "1h 05m · 1 view", "Make shorts", "Video", "Length", "Status", "Open",
                   "Other game (generic mode)", "no video track in this file", "video too short (8 s, 20 s minimum)",
                   "Trial plan quota reached (5.0 h out of 5 h this month).",
                   "same stream as “Live du dimanche”, already in your workspace: set aside",
                   i18n.t("app.espace.erreur.en_attente_tour", "en")):
        assert repere in texte, repere
    # Les scripts reçoivent leurs textes de la page, dans sa langue (aucun script en ligne : CSP).
    brut = html.unescape(page)
    for attendu in ('data-txt-preparation="Getting ready…"',
                    'data-txt-progression="Uploading: {envoye} MB / {total} MB — about {minutes} min left"',
                    'data-txt-echec="Upload failed: {raison}"', 'data-txt-erreur="Error {code}"',
                    'data-txt-verification="Checking that the video is on your channel…"',
                    "/static/js/upload.js?v=3", "/static/js/app.js?v=3"):
        assert attendu in brut, attendu
    assert "<script>" not in page

    # En français, la page d'origine.
    client.post("/langue", data={"langue": "fr"})
    texte = _visible(client.get("/app").text)
    for repere in ("Salut Accueil", "0 short à valider", "Envoyer une vidéo", "Glisse ici ton fichier de live",
                   "Mes vidéos", "1 h 05 · 1 vue", "aucune piste vidéo dans ce fichier", "Autre jeu (mode générique)",
                   "Quota de la formule Essai atteint (5,0 h sur 5 h ce mois-ci)."):   # gardé avec « 5.0 »
        assert repere in texte, repere


def test_le_tableau_de_bord_se_choisit_dans_les_six_langues_sans_cle_nue(client):
    _sources_en_echec(client, "Six langues")
    for langue in i18n.LANGS:
        client.post("/langue", data={"langue": langue})
        page = client.get("/app").text
        assert f'<html lang="{langue}">' in page, langue
        assert not re.search(r"\b(?:app|commun)\.[a-z0-9_]+\.[a-z0-9_.]+", _visible(page)), langue
        if langue != "fr":
            # Plus un mot du français d'origine (gabarit, scripts, messages gardés en base), dans AUCUNE langue.
            texte = _visible(page)
            restes = [fr for fr in FRANCAIS_DU_TABLEAU if _present(fr, texte) or _present(html.escape(fr), page)]
            assert restes == [], (langue, restes)
            assert "aucune piste vidéo" not in page, langue
            # Les messages gardés en base sont dans la langue, variables comprises.
            for cle in ("app.espace2.erreur.aucune_piste", "app.espace.erreur.en_attente_tour"):
                assert i18n.t(cle, langue) in texte, (langue, cle)
            assert i18n.t("app.espace2.erreur.trop_courte", langue, duree=8, minimum=20) in texte, langue


# ---------------------------------------------------------------- messages gardés en base

def _exemple(noeud: ast.AST) -> str | None:
    """Le texte d'une chaîne littérale ou d'une f-chaîne, ses trous remplis par « 12 »."""
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
        return noeud.value
    if isinstance(noeud, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "12" for v in noeud.values)
    return None


def test_tous_les_messages_que_pose_la_recuperation_d_une_video_se_traduisent():
    """Chaque `jobs.Permanent("…")` de `pipeline.ingest`, chaque message d'échec (`FAILURE_MESSAGES`, celui par
    défaut de `public_message`) et les attentes : le filtre `erreur` les reconnaît et les traduit. Un message
    ajouté au code sans sa clé fait échouer ce test."""
    from voilaclip import pipeline
    from voilaclip.web import deps

    messages = []
    for noeud in ast.walk(ast.parse(inspect.getsource(pipeline.ingest))):
        if isinstance(noeud, ast.Call) and getattr(noeud.func, "attr", "") == "Permanent" and noeud.args:
            texte = _exemple(noeud.args[0])          # None : `str(exc)` d'un quota, vérifié plus bas
            if texte is not None:
                messages.append(texte)
    assert len(messages) >= 4
    messages += [*pipeline.FAILURE_MESSAGES.values(), pipeline.public_message("autre", RuntimeError("x")),
                 pipeline.EN_ATTENTE_DE_PLACE, pipeline.EN_ATTENTE_DE_TOUR]
    for message in messages:
        assert deps.erreur(message, "fr") == message
        anglais = deps.erreur(message, "en")
        assert anglais != message and not re.search(r"[éèàùç]|vidéo|minimum \d", anglais), (message, anglais)
    # Le français du dictionnaire est exactement la constante du code.
    for etape, cle in (("ingest", "recuperation"), ("analyze", "analyse"), ("render", "montage")):
        assert pipeline.FAILURE_MESSAGES[etape] == i18n.t(f"app.espace2.erreur.{cle}", "fr")
    assert pipeline.public_message("autre", RuntimeError("x")) == i18n.t("app.espace2.erreur.traitement", "fr")
    assert deps.erreur(pipeline.public_message("ingest", RuntimeError("x")), "en") == \
        "The video could not be fetched: try again in a few minutes."


def test_les_messages_a_variables_gardent_leurs_variables():
    from voilaclip import billing, doublons, services
    from voilaclip.web import deps

    assert deps.erreur("vidéo trop courte (8 s, minimum 20 s)", "en") == "video too short (8 s, 20 s minimum)"
    # Le motif d'avant le lot « import » (doublons.MOTIF_ANCIEN), resté en base sur des vidéos qui ont des shorts.
    ancien = "même live que « Live du dimanche », déjà dans ton espace : laissé de côté"
    assert ancien.startswith(doublons.MOTIF_ANCIEN)
    assert deps.erreur(ancien, "en") == "same stream as “Live du dimanche”, already in your workspace: set aside"
    # Un quota devenu motif d'échec (`jobs.Permanent(str(exc))`) : formule et nombre à virgule dans la langue.
    quota = billing.QuotaError.dit("app.espace.quota.heures", formule=i18n.Cle("app.espace.formule.essai"),
                                   utilisees=i18n.Nombre(4.96), heures=5)
    assert str(quota) == "Quota de la formule Essai atteint (5,0 h sur 5 h ce mois-ci)."
    for garde in (str(quota), "Quota de la formule Essai atteint (5.0 h sur 5 h ce mois-ci)."):   # avant et après
        assert deps.erreur(garde, "en") == "Trial plan quota reached (5.0 h out of 5 h this month)."
        assert deps.erreur(garde, "de") == quota.message("de") and "5,0" in quota.message("de")
        assert deps.erreur(garde, "fr") == str(quota)          # en français aussi, la virgule décimale
    assert deps.erreur(str(billing.QuotaError.dit("app.espace.quota.essai_termine")), "en").startswith(
        "Your trial is over")
    # Motifs des refus d'import (voilaclip/chaines.py) : le texte français d'un refus.
    assert deps.erreur(services.INDISPONIBLE, "en") == i18n.t("app.espace.refus.indisponible", "en")
    refus = services.Refused.dit("app.espace.refus.relier_compte", reseau="TikTok")
    assert deps.erreur(str(refus), "en") == refus.message("en") != str(refus)
    # Un texte inconnu, ou qui ressemble sans correspondre, passe tel quel.
    for libre in ("vidéo trop courte", "Quota de la formule atteint.", "Texte venu d'ailleurs."):
        assert deps.erreur(libre, "en") == libre


def test_un_message_garde_inconnu_ou_hostile_s_affiche_tel_quel_sans_attendre():
    """Un message gardé que le filtre ne connaît pas (venu d'une autre version, d'un service tiers, très long,
    avec des accolades) s'affiche tel quel, dans toutes les langues, sans planter ni faire attendre la page
    (les motifs à variables ne doivent pas s'emballer sur un texte presque reconnu)."""
    import time

    from voilaclip.web import deps

    hostiles = ("Quota de la formule " + "a (" * 400 + " atteint (" + "1 h sur " * 300,
                "vidéo trop courte (" + "8 s, minimum " * 500,
                "même live que « " + "« x », déjà dans ton espace " * 300,
                "x" * 20000, "{formule} {heures}", "Quota de la formule {formule} atteint",
                "vidéo trop courte ({duree} s, minimum {minimum} s", "Erreur 502 du serveur distant", "\x00\n")
    debut = time.perf_counter()
    for texte in hostiles:
        for langue in i18n.LANGS:
            assert deps.erreur(texte, langue) == texte, (texte[:40], langue)
    assert time.perf_counter() - debut < 2.0
    assert deps.erreur(None, "de") is None and deps.erreur("", "de") == ""
    # Une variable relue qui contient des accolades n'est pas reformatée.
    assert deps.erreur("même live que « {titre} {0} », déjà dans ton espace : laissé de côté", "de") == \
        "derselbe Stream wie „{titre} {0}“, schon in deinem Bereich: übersprungen"


# ---------------------------------------------------------------- réponses JSON lues par les scripts

def test_les_reponses_json_montrees_par_les_scripts_suivent_la_langue(client, monkeypatch):
    from voilaclip import services
    from voilaclip.web import limite

    attendus = {"fr": ("introuvable", "connexion requise", "origine refusée", "morceau trop gros"),
                "en": ("not found", "login required", "request origin refused", "upload chunk too large")}
    for langue, (introuvable, connexion, origine, morceau) in attendus.items():
        client.cookies.set("vc_lang", langue)
        r = client.get("/api/sources")
        assert r.status_code == 401 and r.json() == {"erreur": connexion}, langue
        r = client.post("/api/uploads", json={"filename": "a.mp4", "size": 1}, headers={"Origin": "https://ailleurs.example"})
        assert r.status_code == 403 and r.json() == {"erreur": origine}, langue
    login(client, "Json")
    monkeypatch.setattr(services, "CHUNK_SIZE", 10)
    for langue, (introuvable, connexion, origine, morceau) in attendus.items():
        client.post("/langue", data={"langue": langue})
        r = client.get("/api/route-qui-n-existe-pas")
        assert r.status_code == 404 and r.json() == {"erreur": introuvable}, langue
        r = client.put("/api/uploads/inconnu?offset=0", content=b"x" * 2000)
        assert r.status_code == 413 and r.json() == {"erreur": morceau}, langue
    # Trop de demandes : le français reste celui du code ; la réponse suit la langue donnée.
    assert i18n.t("app.espace2.api.trop_de_demandes", "fr") == limite.MESSAGE
    assert json.loads(limite.refus("/api/x", 5, "en").body) == {"erreur": i18n.t("app.espace2.api.trop_de_demandes", "en")}
    assert limite.refus("/connexion", 5).body.decode() == limite.MESSAGE
    assert i18n.t("app.espace2.api.erreur_interne", "en") == "internal error"


# ---------------------------------------------------------------- conseils et formats

def test_le_corps_des_conseils_vient_des_dictionnaires():
    from voilaclip import conseils

    for c in conseils.bibliotheque():
        for champ in ("seuil", "mesure", "texte"):
            for langue in i18n.LANGS:
                cle = f"app.espace2.conseil.{c['id']}.{champ}"
                assert i18n._lookup(cle, langue)[1] == langue, (c["id"], champ, langue)
                texte = i18n.t(cle, langue)
                # Pas de conseil resté en anglais (hors seuils faits de chiffres), ni de « 17 » et « % » séparés
                # en fin de ligne : espace insécable avant « % » là où la langue met une espace.
                if langue not in ("fr", "en") and champ != "seuil":
                    assert texte != i18n.t(cle, "en"), (cle, langue)
                if langue not in ("fr", "en"):
                    assert " %" not in texte, (cle, langue)
    assert conseils.nombre(3.3, "fr") == "3,3" and conseils.nombre(3.3, "en") == "3.3"
    assert [conseils.nombre(3.3, langue) for langue in ("es", "de", "it", "pt")] == ["3,3"] * 4
    assert conseils.nombre(3.0, "de") == "3" and conseils.nombre(12, "de") == "12"


def test_nombres_durees_et_langue_du_paiement(monkeypatch):
    from types import SimpleNamespace

    from voilaclip import billing
    from voilaclip.web import deps

    assert [i18n.nombre(3.33, langue) for langue in i18n.LANGS] == ["3,3", "3.3", "3,3", "3,3", "3,3", "3,3"]
    assert deps.duree(3903, "fr") == "1 h 05" and deps.duree(3903, "en") == "1h 05m" and deps.duree(754, "en") == "12:34"
    assert set(billing.LOCALES_PAIEMENT) == set(i18n.LANGS)
    envoye = {}
    monkeypatch.setattr(billing, "configured", lambda: True)
    monkeypatch.setattr(billing, "price_id", lambda plan: "price_test")
    monkeypatch.setattr(billing, "_post", lambda chemin, data: envoye.update(data) or {"url": "https://paiement.example"})
    compte = SimpleNamespace(id="acc", settings={})
    for langue in (*i18n.LANGS, "xx"):
        billing.checkout_url(compte, "createur", "a@exemple.fr", langue)
        assert envoye["locale"] == ("auto" if langue == "xx" else langue)
    billing.checkout_url(compte, "createur", None)
    assert envoye["locale"] == "fr"


def test_la_page_d_abonnement_ecrit_les_heures_a_la_facon_de_la_langue(client):
    login(client, "Heures")
    for langue, attendu in (("fr", "0,0 h"), ("en", "0.0 h"), ("de", "0,0 h")):
        client.post("/langue", data={"langue": langue})
        assert attendu in _visible(client.get("/app/abonnement").text), langue
