"""Lot « langues » : les six langues dans l'espace connecté, et plus aucun texte en dur dans les fichiers
déclarés traduits (scripts/textes_en_dur.py).

- le menu des six langues (le détail du choix : tests/test_i18n.py) ;
- l'inventaire des textes en dur : ce qu'il trouve, ce qu'il laisse, et le contrôle des fichiers déclarés ;
- les pages traduites de l'espace, rendues en anglais sans un mot du français de leurs gabarits ;
- les messages montrés à la personne (refus, quotas, liens, messages flash) : français pour `str`, traduits à
  l'affichage ;
- la langue de la page jusque dans les macros importées, les filtres `statut`, `etiquette` et `formule`.
"""
import html
import json
import re

import pytest
from conftest import login

from scripts import textes_en_dur
from voilaclip import i18n

LOT = "espace"


def _lot(langue: str) -> dict[str, str]:
    """Les clés du lot « espace » d'une langue, à plat."""
    brut = json.loads((i18n.LOCALES_DIR / f"{langue}.{LOT}.json").read_text(encoding="utf-8"))
    plat: dict[str, str] = {}

    def descendre(noeud: dict, prefixe: str) -> None:
        for nom, valeur in noeud.items():
            if isinstance(valeur, dict):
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


# ---------------------------------------------------------------- l'inventaire : ce qu'il trouve

def _valeurs(source: str) -> list[tuple[str, str]]:
    return [(x.sorte, x.valeur) for x in textes_en_dur.gabarit(source)]


def test_l_inventaire_trouve_les_textes_en_dur_d_un_gabarit():
    source = '''{% extends "app/_base.html" %}{% import "_macros.html" as ui %}
{#- Commentaire : jamais compté, même avec des mots. -#}
{% block title %}Mes liens — {{ brand() }}{% endblock %}{% block main_class %} main--etroit{% endblock %}
{{ ui.entete("Mes liens", t("app.x.chapo")) }}
<p class="hint">Les liens vers {{ partenaires | join(", ") }} sont suivis.</p>
<input type="text" placeholder="Ma boutique" aria-label="{{ t('app.x.y') }}" value="perso" title="Aide">
<input type="submit" value="Envoyer"><button name="action" value="supprimer">{{ t("app.x.z") }}</button>
<button class="linkbtn">{{ "ne plus mettre" if l.in_posts else "mettre" }}</button>
{{ ui.champ("label", "Libellé", id="lb", attrs={"maxlength": 80, "placeholder": "https://…", "title": "Info"}) }}
{{ ui.liste("layout", "Mise en page", (("auto", "automatique"), ("blur", "fond flouté")), st.get("layout", "auto")) }}
{{ ui.badge("auto") }}{{ ui.etat(p.status, "publication") }}{{ ui.icone("i-check") }}
{% set menu = [("liens", "/app/liens", "n-link", "Liens"), ("x", "/app/x", "n-x", t("app.x.menu"))] %}
<span class="st{{ ' st--ok' if p.status == 'published' else ' st--todo' }}">{{ when.strftime("%H:%M") }}</span>
<b>YouTube</b> · <i>OK</i> · {{ sh.title or "Short" }} · {{ "%.1f" | format(used) }} h · {{ p.n ~ " réseaux" }}
<script>var texte = "Jamais compté";</script>'''
    assert _valeurs(source) == [
        ("texte", "Mes liens —"),
        ("jinja", "Mes liens"),
        ("texte", "Les liens vers {…} sont suivis."),
        ("attribut", 'placeholder="Ma boutique"'),
        ("attribut", 'title="Aide"'),
        ("attribut", 'value="Envoyer"'),
        ("jinja", "ne plus mettre"), ("jinja", "mettre"),
        ("jinja", "Libellé"), ("jinja", "Info"),
        ("jinja", "Mise en page"), ("jinja", "automatique"), ("jinja", "fond flouté"),
        ("jinja", "auto"),
        ("jinja", "Liens"),
        ("jinja", "réseaux"),
    ]
    # Un gabarit sans texte en dur : clés, noms de marque, signes et chiffres seulement.
    propre = ('{{ ui.entete(t("app.a.titre"), t("app.a.chapo", n=3)) }}<p title="{{ t(\'app.a.aide\') }}">'
              '{{ tn("app.a.n", 2) }} · <b>Twitch</b> — 12 h / 60 h</p>{% if a == "ready" %}{{ x | statut }}{% endif %}')
    assert _valeurs(propre) == []


def test_l_inventaire_trouve_les_messages_en_dur_du_code():
    source = '''
ECHEC = "Le paiement n'a pas pu s'ouvrir."
CLE = "app.espace.flash.paiement_echec"
def f(request, exc, n):
    flash(request, "Réglages enregistrés.", "ok")
    flash(request, f"{n} messages importés.", "ok")
    flash(request, "Lien créé" + (" (partenaire)." if n else "."), "ok")
    flash(request, ECHEC, "erreur")
    flash(request, i18n.t("app.espace.flash.jeton_supprime", lang), "ok")
    flash(request, i18n.message(exc, lang), "erreur")
    flash(request, _dire(request, CLE), "erreur")
    raise services.Refused("Ce short n'est pas prêt.")
    raise Refused(f"Fichier trop gros ({n} Go).")
    raise Refused.dit("app.espace.refus.short_pas_pret")
    raise billing.QuotaError("Quota atteint.")
    raise ValueError("pas montré à la personne")
'''
    assert [(x.sorte, x.valeur) for x in textes_en_dur.python(source)] == [
        ("constante", "ECHEC = Le paiement n'a pas pu s'ouvrir."),
        ("flash", "Réglages enregistrés."),
        ("flash", "{…} messages importés."),
        ("flash", "Lien créé (partenaire). / ."),
        ("refus", "Ce short n'est pas prêt."),
        ("refus", "Fichier trop gros ({…} Go)."),
        ("refus", "Quota atteint."),
    ]
    script = 'show("Préparation…", 0);\n// "Commentaire jamais compté"\nel.setAttribute("Content-Type", "use strict");'
    assert [(x.ligne, x.valeur) for x in textes_en_dur.javascript(script)] == [(1, "Préparation…")]


def test_les_fichiers_declares_traduits_n_ont_plus_de_texte_en_dur(capsys):
    """Garde-fou de la suite : `python -m scripts.textes_en_dur --declares` passe. Un fichier s'ajoute à
    `TRADUITS` quand son dernier texte en dur est passé dans les dictionnaires ; il n'en reprend plus."""
    assert textes_en_dur.controler() == []
    assert textes_en_dur.main(["--declares", "--resume"]) == 0
    assert "dont 0 en faute" in capsys.readouterr().out
    declares = set(textes_en_dur.TRADUITS)
    assert len(declares) == len(textes_en_dur.TRADUITS) and declares <= set(textes_en_dur.fichiers())
    # La coque de l'espace, ses pages froides, les macros communes, et le code qui leur parle.
    for nom in ("app/_base.html", "app/reglages.html", "app/calendrier.html", "app/connexions.html", "app/liens.html",
                "app/publications.html", "app/abonnement.html", "app/partages.html", "app/conseils.html",
                "_macros.html", "_langue_app.html"):
        assert f"{textes_en_dur.GABARITS}/{nom}" in declares, nom
    assert {"voilaclip/web/appui.py", "voilaclip/services.py", "voilaclip/billing.py", "voilaclip/links.py"} <= declares


def test_le_controle_echoue_des_qu_un_fichier_declare_reprend_du_texte(tmp_path, monkeypatch, capsys):
    gabarits = tmp_path / textes_en_dur.GABARITS / "app"
    gabarits.mkdir(parents=True)
    (gabarits / "x.html").write_text('<p>{{ t("app.x") }}</p>', encoding="utf-8")
    monkeypatch.setattr(textes_en_dur, "TRADUITS", (f"{textes_en_dur.GABARITS}/app/x.html",))
    assert textes_en_dur.main(["--racine", str(tmp_path), "--declares"]) == 0
    (gabarits / "x.html").write_text('<p>{{ t("app.x") }}</p><p>Texte revenu en dur</p>', encoding="utf-8")
    assert textes_en_dur.main(["--racine", str(tmp_path), "--declares"]) == 1
    sortie = capsys.readouterr().out
    assert "« Texte revenu en dur »" in sortie and "FAUTE" in sortie and "dont 1 en faute" in sortie
    (gabarits / "x.html").unlink()                       # un fichier déclaré qui disparaît est une faute aussi
    assert textes_en_dur.main(["--racine", str(tmp_path), "--declares"]) == 1


# ---------------------------------------------------------------- les dictionnaires du lot

def test_le_lot_espace_existe_en_francais_et_en_anglais_avec_les_memes_cles():
    fr, en = _lot("fr"), _lot("en")
    assert set(fr) == set(en) and len(fr) > 150
    assert all(cle.startswith("app.espace.") for cle in fr)
    for cle in fr:
        assert i18n.placeholders(fr[cle]) == i18n.placeholders(en[cle]), cle
        assert fr[cle].strip() and en[cle].strip(), cle


def test_les_listes_du_code_et_les_dictionnaires_disent_la_meme_chose():
    """Le français des dictionnaires est celui du code (journaux, administration, tests) : états, étiquettes,
    noms de formule, textes des refus gardés en constante."""
    from voilaclip import billing, services
    from voilaclip.media import scoring
    from voilaclip.web import deps

    fr = _lot("fr")
    assert {c.rsplit(".", 1)[1]: v for c, v in fr.items() if c.startswith("app.espace.statut.")} == deps.STATUS_FR
    assert {c.rsplit(".", 1)[1]: v for c, v in fr.items() if c.startswith("app.espace.etiquette.")} == \
        scoring.LABELS_FR
    assert {c.rsplit(".", 1)[1]: v for c, v in fr.items() if c.startswith("app.espace.formule.")} == \
        {cle: plan.name for cle, plan in billing.PLANS.items()}
    assert services.DISK_FULL == fr["app.espace.refus.complet"]
    assert services.INDISPONIBLE == fr["app.espace.refus.indisponible"]
    assert [deps.statut("ready", lang) for lang in ("fr", "en")] == ["prêt", "ready"]
    assert [deps.etiquette("laugh", lang) for lang in ("fr", "en")] == ["rires", "laughter"]
    assert [deps.formule("createur", lang) for lang in ("fr", "en")] == ["Créateur", "Creator"]
    assert deps.statut("inconnu", "en") == "inconnu" and deps.statut(None) is None and deps.formule(None) == ""


# ---------------------------------------------------------------- messages montrés à la personne

def test_un_refus_garde_son_texte_francais_et_se_traduit_a_l_affichage():
    from voilaclip import billing, links, services

    refus = services.Refused.dit("app.espace.refus.trop_gros", go=20)
    assert str(refus) == "Fichier trop gros (maximum 20 Go)." and refus.cle == "app.espace.refus.trop_gros"
    assert refus.message("fr") == str(refus) and refus.message("en") == "File too large (20 GB maximum)."
    assert i18n.message(refus, "en") == "File too large (20 GB maximum)."
    # Une langue où le texte n'est pas encore écrit : l'anglais (repli de t()), jamais la clé.
    assert refus.message("de") in (refus.message("en"), i18n.t("app.espace.refus.trop_gros", "de", go=20))
    assert "app.espace" not in refus.message("de")
    # Un texte libre reste possible, et n'est pas traduit ; toute exception se montre par son texte.
    libre = services.Refused("Texte libre.")
    assert str(libre) == libre.message("en") == "Texte libre." and libre.cle == ""
    assert i18n.message(ValueError("brut"), "en") == "brut"
    # Une variable qui est elle-même une clé (le nom de la formule) se traduit avec le message.
    quota = billing.QuotaError.dit("app.espace.quota.heures", formule=i18n.Cle("app.espace.formule.createur"),
                                   utilisees="20.5", heures=20)
    assert str(quota) == "Quota de la formule Créateur atteint (20.5 h sur 20 h ce mois-ci)."
    assert quota.message("en") == "Creator plan quota reached (20.5 h out of 20 h this month)."
    # Un quota devenu refus garde sa clé ; un lien refusé reste une ValueError.
    suite = services.Refused.suite(quota)
    assert isinstance(suite, services.Refused) and str(suite) == str(quota) and suite.message("en") == quota.message("en")
    assert str(services.Refused.suite(RuntimeError("panne"))) == "panne"
    with pytest.raises(ValueError) as lien:
        links.clean_destination("ftp://exemple")
    assert str(lien.value) == "Adresse invalide : elle doit commencer par https://"
    assert lien.value.message("en") == "Invalid address: it must start with https://"


def test_les_messages_flash_et_les_refus_de_l_api_suivent_la_langue_de_la_personne(client):
    login(client, "Langues")
    attendus = {
        "fr": ("Adresse invalide : elle doit commencer par https://", "Lien « Boutique » créé.",
               "Montant illisible.", "Format non pris en charge : envoie un MP4, MKV, MOV, WEBM, FLV ou TS."),
        "en": ("Invalid address: it must start with https://", "Link “Boutique” created.",
               "Amount not recognised.", "Unsupported format: upload an MP4, MKV, MOV, WEBM, FLV or TS file."),
    }
    for langue, (adresse, cree, montant, format_refuse) in attendus.items():
        client.post("/langue", data={"langue": langue})
        # Le POST revient sur la page (redirection suivie) : elle porte le message.
        page = client.post("/app/liens", data={"label": "Boutique", "url": "ftp://exemple"}).text
        assert adresse in _visible(page), langue
        page = client.post("/app/liens", data={"label": "Boutique", "url": "https://boutique.example/x"}).text
        assert cree in _visible(page), langue
        lien = re.search(r'action="/app/liens/([^"]+)"', page)[1]
        page = client.post(f"/app/liens/{lien}", data={"action": "revenu", "revenu": "douze"}).text
        assert montant in _visible(page), langue
        # Un refus rendu en JSON (affiché tel quel par static/js) : dans la langue de la personne.
        reponse = client.post("/api/uploads", json={"filename": "live.txt", "size": 10})
        assert reponse.status_code == 400 and reponse.json() == {"erreur": format_refuse}, langue
    # Une langue choisie où ces textes ne sont pas encore écrits : l'anglais, jamais une clé.
    client.post("/langue", data={"langue": "de"})
    page = _visible(client.post("/app/liens", data={"label": "x", "url": "ftp://exemple"}).text)
    # L'allemand est complet depuis le 15/11 : le message est allemand, ni anglais, ni français, ni une clé.
    assert "Ungültige Adresse: Sie muss mit https:// beginnen." in page
    assert "app.espace" not in page and "Adresse invalide" not in page and "Invalid address" not in page


# ---------------------------------------------------------------- les pages de l'espace, en anglais

PAGES_TRADUITES = ("/app/reglages", "/app/calendrier", "/app/connexions", "/app/liens", "/app/publications",
                   "/app/abonnement", "/app/partages", "/app/conseils")


def test_les_pages_traduites_de_l_espace_n_ont_plus_un_mot_de_francais_en_anglais(client):
    """Compte neuf (aucune donnée, donc aucun texte saisi en français) : en anglais, aucune page traduite ne
    montre le français de son gabarit — ni dans le texte, ni dans un attribut lu ou affiché."""
    login(client, "Anglais")
    client.post("/langue", data={"langue": "en"})
    fr, en = _lot("fr"), _lot("en")
    # Le français du lot qui n'est pas aussi de l'anglais (« Publications », « Pro », « record »…).
    mots_anglais = {valeur.lower() for valeur in en.values()}
    francais = {cle: valeur for cle, valeur in fr.items()
                if valeur.lower() not in mots_anglais and "{" not in valeur and "<" not in valeur
                # Messages d'une action, et états et étiquettes d'une donnée (« analyse » se dit aussi en anglais).
                and not cle.startswith(("app.espace.refus.", "app.espace.flash.", "app.espace.quota.",
                                        "app.espace.lien.", "app.espace.statut.", "app.espace.etiquette."))}
    assert len(francais) > 60
    for chemin in PAGES_TRADUITES:
        reponse = client.get(chemin)
        assert reponse.status_code == 200 and '<html lang="en">' in reponse.text, chemin
        texte = _visible(reponse.text)
        assert not re.search(r"\b(?:app|commun)\.[a-z0-9_]+\.[a-z0-9_.]+", texte), chemin     # aucune clé nue
        restes = [cle for cle, valeur in francais.items()
                  if re.search(rf"(?<![\w-]){re.escape(valeur)}(?![\w-])", texte)]
        assert restes == [], (chemin, restes)
    # Les repères de la coque et de chaque page, en anglais.
    reglages = _visible(client.get("/app/reglages").text)
    for repere in ("Settings", "Dashboard", "Linked accounts", "Subscription", "Sharing", "Workspace", "Trial plan",
                   "Manage subscription", "My channel", "Default game", "Other game (generic mode)", "Layout",
                   "webcam + game", "Chat delay (s)", "Emotion reading", "Your webcam position", "Left %",
                   "Automatic publishing", "Save", "Legal notice", "Log out", "App navigation", "Skip to content",
                   "Contact us"):
        assert repere in reglages, repere
    liens = _visible(client.get("/app/liens").text)
    assert "My links" in liens and "My shop" in liens and "ASphere partner links" in liens
    abonnement = _visible(client.get("/app/abonnement").text)
    for repere in ("Current plan: Trial", "This month", "Creator", "/ month", "20 h of video per month",
                   "All networks", "2 publishing networks", "You approve every short", "Choose Creator",
                   "Prices include VAT"):
        assert repere in abonnement, repere
    assert "No publications yet." in _visible(client.get("/app/publications").text)
    # Et en français, rien n'a changé.
    client.post("/langue", data={"langue": "fr"})
    reglages = _visible(client.get("/app/reglages").text)
    for repere in ("Réglages", "Tableau de bord", "Comptes reliés", "Ma chaîne", "Jeu par défaut",
                   "Autre jeu (mode générique)", "Formule Essai", "Gérer l'abonnement", "Mentions légales",
                   "Se déconnecter", "Aller au contenu"):
        assert repere in reglages, repere
    assert "Formule actuelle : Essai" in _visible(client.get("/app/abonnement").text)


def test_les_six_langues_se_choisissent_sur_chaque_page_de_l_espace(client):
    login(client, "Six")
    for langue in i18n.LANGS:
        client.post("/langue", data={"langue": langue})
        for chemin in PAGES_TRADUITES:
            page = client.get(chemin).text
            assert f'<html lang="{langue}">' in page, (langue, chemin)
            assert page.count('class="langue-app-bouton"') == 6, (langue, chemin)
            assert f'value="{langue}" lang="{langue}" title="{i18n.LANG_NAMES[langue]}" aria-pressed="true"' in page
            # Aucune clé nue : ce qui n'est pas encore écrit dans la langue s'affiche en anglais.
            assert not re.search(r"\b(?:app|commun)\.[a-z0-9_]+\.[a-z0-9_.]+", _visible(page)), (langue, chemin)


# ---------------------------------------------------------------- la langue jusque dans les macros

def test_une_macro_importee_et_les_filtres_suivent_la_langue_de_la_page(env):
    """`{% import "_macros.html" as ui %}` ne passe ni `lang` ni `request` à la macro : ses textes sortaient
    toujours en français. La langue de la page en cours (voilaclip/web/langue.py) les rattrape."""
    from types import SimpleNamespace

    from starlette.requests import Request

    from voilaclip.web.deps import templates

    def requete(langue: str) -> Request:
        return Request({"type": "http", "method": "GET", "path": "/app/videos", "query_string": b"",
                        "scheme": "http", "server": ("testserver", 80),
                        "headers": [(b"cookie", f"vc_lang={langue}".encode())], "state": {}})

    source = ('{% import "_macros.html" as ui %}<ul>{{ ui.carte_short(sh, m) }}</ul>{{ ui.etat("published") }}'
              '{{ ui.entete("Titre", fil=[("Avant", "/app")]) }}[{{ "ready" | statut }}|{{ "kill" | etiquette }}|'
              '{{ "createur" | formule }}]')
    gabarit = templates.env.from_string(source)
    short = SimpleNamespace(id="s1", status="rendering", thumbs=[], duration=0, title="")
    moment = SimpleNamespace(start=10.0, end=40.0, labels=["laugh", "death"], segments=[1, 2])
    attendus = {
        "fr": ("Montage en cours…", ">montage<", "<li>rires</li><li>mort</li>", "2 extraits", "publié",
               'aria-label="Fil d\'Ariane"', "[prêt|kill|Créateur]"),
        "en": ("Rendering…", ">rendering<", "<li>laughter</li><li>death</li>", "2 clips", "published",
               'aria-label="Breadcrumb"', "[ready|kill|Creator]"),
    }
    for langue, reperes in attendus.items():
        page = html.unescape(templates.TemplateResponse(requete(langue), "_langue_app.html").body.decode())
        assert f'value="{langue}" lang="{langue}"' in page       # le rendu d'une page pose la langue en cours
        rendu = html.unescape(gabarit.render(sh=short, m=moment))   # la macro, sans `lang` ni `request`
        for repere in reperes:
            assert repere in rendu, (langue, repere)
    # Une langue donnée au rendu (e-mails) passe toujours avant celle de la page en cours.
    assert "[prêt|kill|Créateur]" in gabarit.render(sh=short, m=moment, lang="fr")


# ---------------------------------------------------------------- relecture : messages qui restaient en français

def test_les_messages_gardes_en_base_et_l_etat_de_l_abonnement_se_traduisent_a_l_affichage():
    """Les messages gardés EN BASE en français (pipeline, déliaison) : leur français est exactement celui du
    dictionnaire, et le filtre `erreur` les traduit ; un texte inconnu passe tel quel."""
    from voilaclip import pipeline
    from voilaclip.web import deps

    for constante, cle in ((pipeline.PUBLICATION_ECHEC, "publication_echec"),
                           (pipeline.POST_NON_VALIDE, "post_non_valide"),
                           (pipeline.EN_ATTENTE_DE_PLACE, "en_attente_place"),
                           (pipeline.EN_ATTENTE_DE_TOUR, "en_attente_tour")):
        assert i18n.t(f"app.espace.erreur.{cle}", "fr") == constante, cle
        assert deps.erreur(constante, "fr") == constante
        for langue in ("en", "es", "de", "it", "pt"):
            assert deps.erreur(constante, langue) == i18n.t(f"app.espace.erreur.{cle}", langue) != constante
    assert deps.erreur(pipeline.PUBLICATION_ECHEC, "de").startswith("Die Veröffentlichung konnte nicht")
    assert deps.erreur("Texte venu d'ailleurs.", "en") == "Texte venu d'ailleurs."
    assert deps.erreur("", "en") == "" and deps.erreur(None, "en") is None
    assert deps.etat_abonnement("past_due", "it") == "pagamento in ritardo"
    assert deps.etat_abonnement("active", "fr") == "actif" and deps.etat_abonnement("active", "de") == "aktiv"
    assert deps.etat_abonnement("inconnu", "en") == "inconnu" and deps.etat_abonnement(None, "en") is None
    assert deps.reseau("youtube") == "YouTube" and deps.reseau("x") == "X" and deps.reseau("autre") == "autre"


def test_la_page_des_publications_traduit_le_reseau_et_l_erreur_gardee(client):
    from voilaclip import db, pipeline
    from voilaclip.models import Moment, Publication, Short, Source, User

    login(client, "Publications")
    with db.session() as s:
        compte = s.query(User).filter(User.name == "Publications").one().account_id
        src = Source(account_id=compte, kind="upload", title="Live", status="ready")
        s.add(src)
        s.flush()
        m = Moment(account_id=compte, source_id=src.id, start=0.0, end=30.0, peak=10.0)
        s.add(m)
        s.flush()
        sh = Short(account_id=compte, source_id=src.id, moment_id=m.id, status="failed", title="Mon short")
        s.add(sh)
        s.flush()
        s.add(Publication(account_id=compte, short_id=sh.id, provider="youtube", status="failed",
                          error=pipeline.PUBLICATION_ECHEC))
    for langue in ("de", "pt"):
        client.post("/langue", data={"langue": langue})
        page = _visible(client.get("/app/publications").text)
        assert i18n.t("app.espace.erreur.publication_echec", langue) in page, langue
        assert pipeline.PUBLICATION_ECHEC not in page and " youtube " not in page and "YouTube" in page, langue
    client.post("/langue", data={"langue": "fr"})
    assert pipeline.PUBLICATION_ECHEC in _visible(client.get("/app/publications").text)


def test_les_messages_de_liaison_d_invitation_et_de_lien_suivent_la_langue(client):
    """Messages flash de web/auth.py, refus d'invitation (beta.InvitationError) et de lien de connexion
    (equipe.LinkError) : dans la langue de la personne ; `str(exc)` garde le texte français d'origine."""
    from voilaclip import beta, equipe

    refus = beta.InvitationError.dit("app.espace.invitation.deja_servi")
    assert str(refus) == "Ce lien d'invitation a déjà servi : connecte-toi, ou demande un nouveau lien."
    assert refus.message("en") == "This invitation link has already been used: log in, or ask for a new link."
    lien = equipe.LinkError.dit("app.espace.lien_connexion.expire")
    assert str(lien) == "Ce lien a expiré : demande-en un nouveau." and lien.message("it").startswith("Questo link")

    # Sans session, langue choisie par le cookie : lien d'invitation et lien de connexion inconnus.
    client.cookies.set("vc_lang", "de")
    page = _visible(client.post("/invitation/inv_inconnu").text)
    assert "Unbekannter Einladungslink." in page and "Lien d'invitation inconnu" not in page
    client.cookies.set("vc_lang", "es")
    page = _visible(client.post("/auth/lien/inconnu").text)
    assert "Enlace desconocido." in page and "Lien inconnu" not in page

    # Connecté : retour de liaison d'un réseau sans état valable, liaison YouTube non configurée.
    login(client, "Liaisons")
    client.post("/langue", data={"langue": "it"})
    page = _visible(client.get("/auth/reseau-retour?vc=faux").text)
    assert "Collegamento annullato o scaduto: riprova." in page and "Connexion annulée" not in page
    client.post("/langue", data={"langue": "pt"})
    page = _visible(client.get("/auth/youtube").text)
    assert "A ligação ao YouTube ainda não está configurada." in page   # aucune clé Google dans les tests
    client.post("/langue", data={"langue": "fr"})
    page = _visible(client.get("/auth/reseau-retour?vc=faux").text)
    assert "Connexion annulée ou expirée, réessaie." in page
