"""Tarifs et passage au paiement (lot « ventes-tarifs ») : formule annuelle (deux mois offerts), choix « mensuel /
annuel » seulement si le prix annuel est posé, formule lue sur un prix annuel par le webhook, page publique des
tarifs (Pro « Recommandé », questions sur la facturation, appel à l'essai), confirmation et prochaines étapes après
le paiement, dans les six langues. Aucun appel à Stripe : `_post` est remplacé."""
import hashlib
import hmac
import html
import json
import re
import time
from pathlib import Path

import pytest

from tests.conftest import login

H = html.unescape
LOCALES = Path(__file__).resolve().parent.parent / "voilaclip" / "web" / "locales"
ANNUELS = (("CREATEUR", "price_createur_an"), ("PRO", "price_pro_an"), ("STUDIO", "price_studio_an"))


@pytest.fixture()
def stripe(env, monkeypatch):
    """Stripe simulé : prix MENSUELS posés, aucun prix annuel (chaque test pose ceux qu'il veut)."""
    import dataclasses

    from voilaclip import billing, config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_secret_key="sk_test_essai",
                                                                stripe_webhook_secret="whsec_essai"))
    for formule, prix in (("CREATEUR", "price_createur"), ("PRO", "price_pro"), ("STUDIO", "price_studio")):
        monkeypatch.setenv(f"STRIPE_PRICE_{formule}", prix)
    for formule, _ in ANNUELS:
        monkeypatch.delenv(f"STRIPE_PRICE_{formule}_ANNUEL", raising=False)
    envois = []
    monkeypatch.setattr(billing, "_post", lambda chemin, data: (envois.append((chemin, dict(data))),
                                                                 {"url": "https://stripe.example/session"})[1])
    return envois


def _annuels(monkeypatch, *formules):
    for formule, prix in ANNUELS:
        if not formules or formule in formules:
            monkeypatch.setenv(f"STRIPE_PRICE_{formule}_ANNUEL", prix)


def _evenement(client, type_, objet):
    corps = json.dumps({"type": type_, "created": int(time.time()), "data": {"object": objet}}).encode()
    ts = str(int(time.time()))
    signature = hmac.new(b"whsec_essai", f"{ts}.".encode() + corps, hashlib.sha256).hexdigest()
    assert client.post("/webhooks/stripe", content=corps,
                       headers={"stripe-signature": f"t={ts},v1={signature}"}).status_code == 200


def _compte_connecte(client):
    from voilaclip import db
    from voilaclip.models import User
    login(client, "Payeur Annuel")
    with db.session() as s:
        from sqlalchemy import select
        return s.scalar(select(User).where(User.name == "Payeur Annuel")).account_id


# ---------------------------------------------------------------- facturation

def test_les_prix_annuels_font_deux_mois_offerts():
    from voilaclip import billing
    for cle in ("createur", "pro", "studio"):
        plan = billing.PLANS[cle]
        assert plan.price_eur_annuel == plan.price_eur * 10, cle
        assert plan.price_env_annuel == f"{plan.price_env}_ANNUEL"
    assert [billing.PLANS[c].price_eur_annuel for c in ("createur", "pro", "studio")] == [190, 390, 990]


def test_le_paiement_annuel_prend_le_prix_annuel_et_seulement_s_il_est_pose(stripe, monkeypatch):
    from voilaclip import billing, db, services
    from voilaclip.models import Account
    with db.session() as s:
        acc = services.login_user(s, email="annuel@example.com", name="Annuel").account_id
    assert not billing.annuel_ouvert()
    with db.session() as s, pytest.raises(billing.QuotaError):      # pas de prix annuel : refus, jamais le mensuel
        billing.checkout_url(s.get(Account, acc), "pro", "annuel@example.com", periode="annuel")
    assert stripe == []
    _annuels(monkeypatch, "PRO")
    assert billing.annuel_ouvert() and billing.annuel_ouvert(billing.PLANS["pro"])
    assert not billing.annuel_ouvert(billing.PLANS["studio"])
    with db.session() as s:
        billing.checkout_url(s.get(Account, acc), "pro", "annuel@example.com", periode="annuel")
        data = stripe[-1][1]
        assert data["line_items[0][price]"] == "price_pro_an" and data["metadata[periode]"] == "annuel"
        assert data["subscription_data[metadata][periode]"] == "annuel" and data["metadata[formule]"] == "pro"
        billing.checkout_url(s.get(Account, acc), "pro", "annuel@example.com")             # par défaut : au mois
        assert stripe[-1][1]["line_items[0][price]"] == "price_pro" and stripe[-1][1]["metadata[periode]"] == "mensuel"
        billing.checkout_url(s.get(Account, acc), "pro", None, periode="n'importe quoi")   # inconnu : au mois
        assert stripe[-1][1]["line_items[0][price]"] == "price_pro"


def test_un_prix_annuel_donne_la_meme_formule(stripe, monkeypatch):
    from voilaclip import billing
    _annuels(monkeypatch)
    assert billing.formule_du_prix("price_studio_an") == "studio" and billing.formule_du_prix("price_studio") == "studio"
    assert billing.formule_du_prix({"id": "price_createur_an"}) == "createur"
    assert billing.formule_du_prix("price_inconnu") is None
    assert billing.periode_du_prix("price_pro_an") == "annuel" and billing.periode_du_prix("price_pro") == "mensuel"
    assert billing.periode_du_prix({"id": "x", "recurring": {"interval": "year"}}) == "annuel"


def test_le_webhook_ouvre_la_bonne_formule_pour_un_paiement_annuel(client, stripe, monkeypatch):
    from voilaclip import billing, db, services
    from voilaclip.models import Account
    _annuels(monkeypatch)
    with db.session() as s:
        acc = services.login_user(s, email="webhook-an@example.com", name="Webhook An").account_id
    meta = {"produit": "voilaclip", "compte": acc, "formule": "pro", "periode": "annuel"}
    _evenement(client, "checkout.session.completed", {"metadata": meta, "customer": "cus_an", "subscription": "sub_an",
                                                      "payment_status": "paid"})
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.plan == "pro" and compte.settings["abonnement"]["periode"] == "annuel"
    abonnement = {"id": "sub_an", "customer": "cus_an", "status": "active", "metadata": meta,
                  "items": {"data": [{"price": {"id": "price_studio_an"}}]}}       # passage à Studio, à l'année
    _evenement(client, "customer.subscription.updated", abonnement)
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.plan == "studio" and billing.plan_of(compte).hours == billing.PLANS["studio"].hours
        assert compte.settings["abonnement"]["periode"] == "annuel"
    _evenement(client, "customer.subscription.updated",                             # retour au mois
               {**abonnement, "items": {"data": [{"price": {"id": "price_createur"}}]}})
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.plan == "createur" and compte.settings["abonnement"]["periode"] == "mensuel"


# ---------------------------------------------------------------- /app/abonnement

def test_le_choix_annuel_n_apparait_que_si_le_prix_existe(client, stripe, monkeypatch):
    _compte_connecte(client)
    page = client.get("/app/abonnement").text
    assert 'id="per-a"' not in page and 'value="annuel"' not in page                 # aucun bouton mort
    assert page.count('name="periode" value="mensuel"') == 3
    _annuels(monkeypatch, "PRO", "STUDIO")                                           # Créateur sans prix annuel
    page = H(client.get("/app/abonnement").text)
    assert 'id="per-a"' in page and "2 mois offerts" in page and "390" in page and "990" in page
    assert page.count('name="periode" value="annuel"') == 2 and "Choisir Créateur à l'année" not in page
    assert "Choisir Pro à l'année" in page and "190" not in page
    assert 'id="per-m" value="mensuel" checked' in page
    assert 'id="per-a" value="annuel" checked' in client.get("/app/abonnement?periode=annuel").text
    r = client.post("/app/abonnement/pro", data={"periode": "annuel"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://stripe.example/session"
    assert stripe[-1][1]["line_items[0][price]"] == "price_pro_an"
    # Créateur n'a pas de prix annuel : la demande annuelle est refusée, sans session de paiement.
    r = client.post("/app/abonnement/createur", data={"periode": "annuel"}, follow_redirects=False)
    assert r.headers["location"] == "/app/abonnement" and len(stripe) == 1
    # Sans paiement configuré, même un prix annuel posé ne montre pas le choix.
    import dataclasses

    from voilaclip import config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_secret_key=""))
    assert 'id="per-a"' not in client.get("/app/abonnement").text


def test_apres_le_paiement_une_confirmation_et_les_prochaines_etapes(client, stripe):
    from voilaclip import db
    from voilaclip.models import Account, Connection, Source
    acc = _compte_connecte(client)
    assert 'id="merci"' not in client.get("/app/abonnement").text                    # seulement au retour du paiement
    page = H(client.get("/app/abonnement?ok=1").text)
    assert 'id="merci"' in page and "Merci pour ton abonnement" in page
    assert "Ton paiement est en cours de confirmation" in page                       # webhook pas encore arrivé
    for bouton, lien in (("Relier ma chaîne", "/app/connexions#twitch"), ("Importer une vidéo", "/app#importer"),
                         ("Relier un réseau", "/app/connexions#reseaux")):
        assert bouton in page and f'href="{lien}"' in page
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.plan = "pro"
        s.add(Source(account_id=acc, kind="upload", status="ready", duration=60))
        s.add(Connection(account_id=acc, provider="tiktok", external_id="tt_1"))
    page = H(client.get("/app/abonnement?ok=1").text)
    assert "Ta formule Pro est active dès maintenant." in page
    assert "Importer une vidéo" not in page and "Relier un réseau" not in page and "Relier ma chaîne" in page
    assert page.count('class="etape etape--faite"') == 2


def test_la_page_abonnement_dans_les_six_langues(client, stripe, monkeypatch):
    from voilaclip import i18n
    _annuels(monkeypatch)
    _compte_connecte(client)
    for langue in i18n.LANGS:
        client.post("/langue", data={"langue": langue})
        page = client.get("/app/abonnement?ok=1").text
        assert f'<html lang="{langue}">' in page
        for cle in ("app.tarifs.merci.titre", "app.tarifs.etapes.chaine.bouton", "commun.periode.offert",
                    "commun.periode.par_an"):
            assert html.escape(i18n.t(cle, langue), quote=True) in page or i18n.t(cle, langue) in H(page), (langue, cle)
        assert not re.search(r"\b(app|commun|site)\.[a-z_]+\.[a-z_.]+\b", re.sub(r"<[^>]+>", " ", page)), langue


# ---------------------------------------------------------------- page publique des tarifs

def test_la_page_des_tarifs_dans_les_six_langues(client, monkeypatch):
    from voilaclip import i18n
    for formule, _ in ANNUELS:
        monkeypatch.delenv(f"STRIPE_PRICE_{formule}_ANNUEL", raising=False)
    for langue in i18n.LANGS:
        page = client.get(i18n.page_url("tarifs", langue)).text
        texte = H(page)
        assert f'<html lang="{langue}">' in page
        assert i18n.t("commun.periode.recommande", langue) in texte
        assert i18n.t("site.tarifs.cta_sans_carte", langue) in texte
        for n in range(1, 8):
            assert i18n.t(f"site.tarifs.faq.q{n}.q", langue) in texte, (langue, n)
        assert 'id="per-a"' not in page                                              # aucun prix annuel posé
        assert '"FAQPage"' in page and texte.count('class="qa"') == 7
    _annuels(monkeypatch)
    page = H(client.get("/tarifs").text)
    assert 'id="per-a"' in page and "190" in page and "390" in page and "990" in page and "2 mois offerts" in page
    assert 'id="per-a"' not in client.get("/").text                                  # l'accueil garde sa grille


def test_le_recommande_est_sur_pro_et_seulement_sur_pro(client):
    page = client.get("/tarifs").text
    cartes = re.findall(r'<article class="plan[^"]*">.*?</article>', page, re.DOTALL)
    assert len(cartes) == 4
    marquees = [c for c in cartes if "Recommandé" in c]
    assert len(marquees) == 1 and ">Pro<" in marquees[0] and "plan--reco" in marquees[0]


def test_aucune_affirmation_inventee():
    """Ni « le plus populaire / choisi », ni avis, ni chiffre de clients : dans aucun texte de ce lot, en six langues."""
    interdits = re.compile(r"populaire|plus choisi|préféré|most popular|best ?seller|popular|beliebt|più scelt|"
                           r"popolare|mais escolhid|más elegid|témoignage|avis client|\d+ ?(streamers|clients|"
                           r"utilisateurs|users)|note moyenne|★|⭐", re.IGNORECASE)
    for fichier in sorted(LOCALES.glob("*.tarifs.json")):
        texte = fichier.read_text(encoding="utf-8")
        assert not interdits.search(texte), (fichier.name, interdits.search(texte))
    assert len(list(LOCALES.glob("*.tarifs.json"))) == 6


def test_le_francais_du_lot_est_soigne():
    donnees = json.loads((LOCALES / "fr.tarifs.json").read_text(encoding="utf-8"))

    def textes(noeud):
        for v in noeud.values():
            yield from (textes(v) if isinstance(v, dict) else [v])
    for t in textes(donnees):
        assert not re.search(r" [:;?!»]|« ", t), t                                  # espaces insécables
        assert "vous" not in t.lower().split(), t                                    # tutoiement


# ---------------------------------------------------------------- relecture

def test_un_abonnement_annuel_arrete_n_affiche_plus_facture_a_l_annee(client, stripe, monkeypatch):
    _annuels(monkeypatch)
    acc = _compte_connecte(client)
    meta = {"produit": "voilaclip", "compte": acc, "formule": "pro", "periode": "annuel"}
    _evenement(client, "checkout.session.completed", {"metadata": meta, "customer": "cus_x", "subscription": "sub_x",
                                                      "payment_status": "paid"})
    assert "facturé à l'année" in H(client.get("/app/abonnement").text)
    _evenement(client, "customer.subscription.deleted", {"id": "sub_x", "metadata": meta, "status": "canceled"})
    assert "facturé à l'année" not in H(client.get("/app/abonnement").text)


def test_la_facture_n_est_annoncee_que_si_le_portail_est_la(client, stripe):
    from voilaclip import db
    from voilaclip.models import Account
    acc = _compte_connecte(client)
    page = H(client.get("/app/abonnement?ok=1").text)                               # webhook pas encore arrivé
    assert "Ta facture t'attend" not in page and "Factures, carte, résiliation" not in page
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "abonnement": {"client": "cus_y", "statut": "active"}}
        compte.plan = "pro"
    page = H(client.get("/app/abonnement?ok=1").text)
    assert "Ta facture t'attend" in page and "Factures, carte, résiliation" in page


def test_le_revenu_mensuel_d_un_abonne_annuel_est_le_prix_annuel_divise_par_12(stripe):
    from voilaclip import billing, db, indicateurs, revenueos, services
    from voilaclip.models import Account
    with db.session() as s:
        an = services.login_user(s, email="rev-an@example.com", name="Rev An").account_id
        mois = services.login_user(s, email="rev-mois@example.com", name="Rev Mois").account_id
    with db.session() as s:
        for acc, periode in ((an, "annuel"), (mois, "mensuel")):
            compte = s.get(Account, acc)
            compte.plan = "pro"
            compte.settings = {**(compte.settings or {}), "abonnement": {"statut": "active", "periode": periode}}
    with db.session() as s:
        assert billing.revenu_mensuel(s.get(Account, an)) == 32.5
        assert billing.revenu_mensuel(s.get(Account, mois)) == 39
        pro = next(r for r in indicateurs.revenus(s)["par_formule"] if r["formule"] == "pro")
        assert pro["payants"] >= 2 and pro["revenu_eur"] >= 71.5
        lignes = {r["compte"]: r["revenu_mensuel_eur"] for r in revenueos.synthesis(s)}
        assert lignes[an] == 32.5 and lignes[mois] == 39
        compte = s.get(Account, an)
        compte.settings = {**compte.settings, "abonnement": {"statut": "canceled", "periode": "annuel"}}
        assert billing.revenu_mensuel(compte) == 0


def test_le_total_annuel_ne_se_coupe_pas_et_l_accroche_ne_dit_plus_mensuel(client, stripe, monkeypatch):
    """« 1 188 € » ne se coupe pas en fin de ligne (espaces insécables), dans les six langues ; l'accroche et la
    description des tarifs restent vraies quand l'annuel est ouvert (plus d'« abonnement mensuel »)."""
    from voilaclip import i18n
    _annuels(monkeypatch)
    for langue in i18n.LANGS:
        page = H(client.get(i18n.page_url("tarifs", langue)).text)
        eco = re.findall(r'class="px-a plan__eco">([^<]+)<', page)
        assert len(eco) == 3, langue
        studio = eco[-1]
        assert "1188" in studio.replace(" ", "").replace(",", "").replace(".", ""), (langue, studio)
        assert re.search(r"1[ ,.]188", studio) and not re.search(r"\d \d|\d €|€ \d", studio), (langue, studio)
        for cle in ("site.tarifs.accroche", "site.tarifs.description"):
            assert not re.search(r"mensuel|monthly|mensual|monatlich|Monatsabo|mensile|mensal", i18n.t(cle, langue)), \
                (langue, cle)
    _compte_connecte(client)
    page = H(client.get("/app/abonnement?periode=annuel").text)
    assert "1 188 €" in page
