"""Le paiement en production (voilaclip/billing.py) : TVA par Stripe Tax, portail propre à VoilaClip, formule lue sur
le prix (changement depuis le portail), métadonnées d'une facture. Aucun appel à Stripe : `_post` est remplacé."""
import hashlib
import hmac
import json
import time

import pytest


def _signe(corps: bytes, secret: str = "whsec_essai") -> str:
    ts = str(int(time.time()))
    return f"t={ts},v1=" + hmac.new(secret.encode(), f"{ts}.".encode() + corps, hashlib.sha256).hexdigest()


@pytest.fixture()
def stripe(env, monkeypatch):
    """Stripe simulé : les appels envoyés, et les prix des formules dans l'environnement."""
    import dataclasses

    from voilaclip import billing, config
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, stripe_secret_key="sk_test_essai",
                                                                stripe_webhook_secret="whsec_essai"))
    for formule, prix in (("CREATEUR", "price_createur"), ("PRO", "price_pro"), ("STUDIO", "price_studio")):
        monkeypatch.setenv(f"STRIPE_PRICE_{formule}", prix)
    envois = []
    monkeypatch.setattr(billing, "_post", lambda chemin, data: (envois.append((chemin, dict(data))),
                                                                 {"url": "https://stripe.example/session"})[1])
    abonnements = {"sub_1": {"id": "sub_1", "items": {"data": [{"id": "si_1", "price": {"id": "price_createur"}}]}}}

    def lire(chemin, params=None):
        envois.append((f"GET {chemin}", dict(params or {})))
        if chemin.startswith("/subscriptions/") and chemin.rsplit("/", 1)[-1] in abonnements:
            return abonnements[chemin.rsplit("/", 1)[-1]]
        raise RuntimeError(f"Stripe {chemin} : 404 (simulé)")
    monkeypatch.setattr(billing, "_get", lire)
    return envois


def _espace(nom="Payeur"):
    from voilaclip import db, services
    with db.session() as s:
        return services.login_user(s, email=f"{nom.lower()}@example.com", name=nom).account_id


def test_la_tva_est_calculee_par_stripe_tax_quand_elle_est_allumee(stripe, monkeypatch):
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        billing.checkout_url(s.get(Account, acc), "pro", "payeur@example.com")
    chemin, data = stripe[-1]
    assert chemin == "/checkout/sessions" and data["line_items[0][price]"] == "price_pro"
    assert "automatic_tax[enabled]" not in data                     # éteinte par défaut (préproduction, essais)
    monkeypatch.setenv("STRIPE_TAXE_AUTO", "1")
    with db.session() as s:
        billing.checkout_url(s.get(Account, acc), "createur", "payeur@example.com")
    data = stripe[-1][1]
    assert data["automatic_tax[enabled]"] == "true" and data["tax_id_collection[enabled]"] == "true"
    assert data["billing_address_collection"] == "required" and data["customer_email"] == "payeur@example.com"
    assert "customer_update[address]" not in data                   # client neuf : rien à mettre à jour
    with db.session() as s:                                         # client déjà connu : son adresse se met à jour
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "abonnement": {"client": "cus_1"}}
    with db.session() as s:
        billing.checkout_url(s.get(Account, acc), "studio", None)
    data = stripe[-1][1]
    assert data["customer"] == "cus_1" and data["customer_update[address]"] == "auto"
    assert data["customer_update[name]"] == "auto" and "customer_email" not in data


def test_le_portail_est_celui_de_voilaclip(stripe, monkeypatch):
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "abonnement": {"client": "cus_1"}}
        billing.portal_url(compte)
        assert "configuration" not in stripe[-1][1]                 # sans réglage : le portail par défaut (essais)
        monkeypatch.setenv("STRIPE_PORTAIL", "bpc_voilaclip")
        billing.portal_url(compte)
    assert stripe[-1] == ("/billing_portal/sessions", {"customer": "cus_1", "configuration": "bpc_voilaclip",
                                                        "return_url": "http://testserver/app/abonnement"}) or \
        (stripe[-1][1]["configuration"] == "bpc_voilaclip" and stripe[-1][1]["customer"] == "cus_1")


def _evenement(client, type_, objet, quand=None):
    corps = json.dumps({"type": type_, "created": quand or int(time.time()), "data": {"object": objet}}).encode()
    r = client.post("/webhooks/stripe", content=corps, headers={"stripe-signature": _signe(corps)})
    assert r.status_code == 200


def test_un_changement_de_formule_depuis_le_portail_change_la_formule(client, stripe):
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    meta = {"produit": "voilaclip", "compte": acc, "formule": "createur"}      # posées au paiement, jamais changées
    abonnement = {"id": "sub_1", "customer": "cus_1", "status": "active", "metadata": meta,
                  "items": {"data": [{"price": {"id": "price_createur"}, "current_period_end": 1767225600}]}}
    _evenement(client, "customer.subscription.created", abonnement)
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.plan == "createur" and compte.settings["abonnement"]["echeance"].startswith("2026-01-01")
    # Depuis le portail : passage à Pro. Le prix change, les métadonnées de l'abonnement restent « createur ».
    _evenement(client, "customer.subscription.updated",
               {**abonnement, "items": {"data": [{"price": {"id": "price_pro"}}]}, "cancel_at_period_end": True})
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.plan == "pro" and billing.plan_of(compte).key == "pro"
        assert compte.settings["abonnement"]["fin_demandee"] is True
    # Un prix inconnu (un autre produit du compte) ne change rien ; un prix qui porte sa formule en métadonnée, si.
    _evenement(client, "customer.subscription.updated",
               {**abonnement, "items": {"data": [{"price": {"id": "price_d_un_autre_produit"}}]}})
    with db.session() as s:
        assert s.get(Account, acc).plan == "pro"                    # un prix inconnu ne donne rien (ni « createur »)
    _evenement(client, "customer.subscription.updated",
               {**abonnement, "items": {"data": [{"price": {"id": "price_x", "metadata": {"formule": "studio"}}}]}})
    with db.session() as s:
        assert s.get(Account, acc).plan == "studio"
    # Résiliée : l'espace n'a plus de formule payante.
    _evenement(client, "customer.subscription.deleted", {**abonnement, "status": "canceled"})
    with db.session() as s:
        assert billing.plan_of(s.get(Account, acc)).key == "termine"


def test_un_paiement_refuse_se_lit_sur_les_metadonnees_de_l_abonnement_de_la_facture(client, stripe):
    from voilaclip import db
    from voilaclip.models import Account
    acc = _espace()
    meta = {"produit": "voilaclip", "compte": acc, "formule": "pro"}
    for facture in ({"id": "in_1", "metadata": {}, "subscription_details": {"metadata": meta}},
                    {"id": "in_2", "metadata": {}, "parent": {"subscription_details": {"metadata": meta}}}):
        with db.session() as s:
            compte = s.get(Account, acc)
            compte.settings = {**(compte.settings or {}), "abonnement": {"statut": "active"}}
        _evenement(client, "invoice.payment_failed", facture)
        with db.session() as s:
            assert s.get(Account, acc).settings["abonnement"]["statut"] == "past_due", facture["id"]
    # La facture d'un autre produit du compte : ignorée.
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.settings = {**(compte.settings or {}), "abonnement": {"statut": "active"}}
    _evenement(client, "invoice.payment_failed",
               {"id": "in_3", "metadata": {}, "subscription_details": {"metadata": {"produit": "ouillage", "compte": acc}}})
    with db.session() as s:
        assert s.get(Account, acc).settings["abonnement"]["statut"] == "active"


def test_les_codes_promo_sont_coupes_par_defaut(stripe, monkeypatch):
    """Compte Stripe partagé : un code créé pour un autre produit s'appliquerait à VoilaClip s'il n'est pas réservé."""
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        billing.checkout_url(s.get(Account, acc), "pro", "payeur@example.com")
        assert "allow_promotion_codes" not in stripe[-1][1]
        monkeypatch.setenv("STRIPE_CODES_PROMO", "1")
        billing.checkout_url(s.get(Account, acc), "pro", "payeur@example.com")
        assert stripe[-1][1]["allow_promotion_codes"] == "true"


def test_un_evenement_en_retard_ne_ressuscite_pas_un_abonnement_resilie(client, stripe):
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    meta = {"produit": "voilaclip", "compte": acc, "formule": "pro"}
    abonnement = {"id": "sub_1", "customer": "cus_1", "status": "active", "metadata": meta,
                  "items": {"data": [{"price": {"id": "price_pro"}}]}}
    _evenement(client, "customer.subscription.updated", abonnement, quand=1_000)
    _evenement(client, "customer.subscription.deleted", {**abonnement, "status": "canceled"}, quand=3_000)
    _evenement(client, "customer.subscription.updated", abonnement, quand=2_000)      # arrive en retard
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.settings["abonnement"]["statut"] == "canceled" and billing.plan_of(compte).key == "termine"
    _evenement(client, "customer.subscription.updated", abonnement, quand=4_000)      # réabonné ensuite : actif
    with db.session() as s:
        assert billing.plan_of(s.get(Account, acc)).key == "pro"


def test_un_paiement_differe_n_ouvre_la_formule_qu_une_fois_encaisse(client, stripe):
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    meta = {"produit": "voilaclip", "compte": acc, "formule": "studio"}
    _evenement(client, "checkout.session.completed", {"metadata": meta, "customer": "cus_1", "subscription": "sub_1",
                                                      "payment_status": "unpaid"})
    with db.session() as s:
        compte = s.get(Account, acc)
        assert compte.plan == "essai" and compte.settings["abonnement"]["statut"] == "incomplete"
    _evenement(client, "customer.subscription.updated", {"id": "sub_1", "customer": "cus_1", "status": "active",
                                                         "metadata": meta,
                                                         "items": {"data": [{"price": {"id": "price_studio"}}]}})
    with db.session() as s:
        assert billing.plan_of(s.get(Account, acc)).key == "studio"
    _evenement(client, "customer.subscription.updated", {"id": "sub_1", "customer": "cus_1",
                                                         "status": "incomplete_expired", "metadata": meta,
                                                         "items": {"data": [{"price": {"id": "price_studio"}}]}})
    with db.session() as s:
        assert billing.plan_of(s.get(Account, acc)).key == "termine"


def test_une_adresse_fabriquee_n_est_jamais_donnee_a_stripe(stripe):
    """Un compte arrivé par invitation a une adresse fabriquée : la donner à Stripe la verrouillait sur la page de
    paiement (constaté en production le 17/11/2026), sans reçu ni facture possibles."""
    from voilaclip import billing, db, services
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        billing.checkout_url(s.get(Account, acc), "createur", "invite+d2abc533@voilaclip.invalid")
        assert "customer_email" not in stripe[-1][1]
        billing.checkout_url(s.get(Account, acc), "createur", "vraie@example.org")
        assert stripe[-1][1]["customer_email"] == "vraie@example.org"
    assert services.is_placeholder_email("invite+x@voilaclip.invalid") == billing._adresse_fabriquee("invite+x@voilaclip.invalid")


def test_un_abonne_change_de_formule_par_le_portail_jamais_par_un_second_paiement(client, stripe, monkeypatch):
    """Relecture des lots « ventes » (17/11/2026) : un abonné qui cliquait sur une autre formule ouvrait un second
    abonnement, payé en plus du premier. Il arrive maintenant sur la confirmation du changement, dans le portail."""
    from conftest import login

    from voilaclip import db
    from voilaclip.models import Account, User
    monkeypatch.setenv("STRIPE_PRICE_PRO_ANNUEL", "price_pro_an")
    login(client, "Abonne")
    with db.session() as s:
        compte = s.get(Account, s.query(User).filter(User.name == "Abonne").one().account_id)
        compte.plan = "createur"
        compte.settings = {**(compte.settings or {}), "abonnement": {"client": "cus_1", "abonnement": "sub_1",
                                                                     "statut": "active", "periode": "mensuel"}}
    for periode, prix in (("mensuel", "price_pro"), ("annuel", "price_pro_an")):
        r = client.post("/app/abonnement/pro", data={"periode": periode}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "https://stripe.example/session"
        chemin, data = stripe[-1]
        assert chemin == "/billing_portal/sessions"                     # le portail, pas une session de paiement
        assert data["flow_data[type]"] == "subscription_update_confirm"
        assert data["flow_data[subscription_update_confirm][subscription]"] == "sub_1"
        assert data["flow_data[subscription_update_confirm][items][0][id]"] == "si_1"
        assert data["flow_data[subscription_update_confirm][items][0][price]"] == prix
    assert not [c for c, _ in stripe if c == "/checkout/sessions"]
    client.post("/app/abonnement/createur", data={"periode": "mensuel"}, follow_redirects=False)   # son prix
    assert stripe[-1][0] == "/billing_portal/sessions" and "flow_data[type]" not in stripe[-1][1]
    with db.session() as s:                                            # résilié : un nouveau paiement est permis
        compte = s.get(Account, s.query(User).filter(User.name == "Abonne").one().account_id)
        compte.settings = {**compte.settings, "abonnement": {**compte.settings["abonnement"], "statut": "canceled"}}
    client.post("/app/abonnement/pro", data={"periode": "mensuel"}, follow_redirects=False)
    assert stripe[-1][0] == "/checkout/sessions"


def test_le_changement_retombe_sur_l_accueil_du_portail_si_l_abonnement_est_illisible(stripe):
    from voilaclip import billing, db
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.plan = "createur"
        compte.settings = {**(compte.settings or {}), "abonnement": {"client": "cus_9", "abonnement": "sub_inconnu",
                                                                     "statut": "active"}}
        assert billing.changement_url(compte, "pro") == "https://stripe.example/session"
        chemin, data = stripe[-1]
        assert chemin == "/billing_portal/sessions" and "flow_data[type]" not in data and data["customer"] == "cus_9"


def test_s_abonner_pendant_l_essai_preleve_tout_de_suite(stripe):
    """Décision du 17/11/2026 : pas de premier prélèvement reporté à la fin de l'essai. Sinon un espace à l'essai
    pouvait prendre Studio (200 h), tout faire analyser, puis résilier avant la fin de l'essai sans rien payer."""
    from datetime import timedelta

    from voilaclip import billing, db
    from voilaclip.models import Account, now
    acc = _espace()
    with db.session() as s:
        compte = s.get(Account, acc)
        compte.plan, compte.trial_ends_at = "essai", now() + timedelta(days=9)
        billing.checkout_url(compte, "studio", "payeur@example.com")
        chemin, data = stripe[-1]
        assert chemin == "/checkout/sessions" and not [k for k in data if "trial" in k]


def test_les_cartes_des_formules_suivent_la_formule_effective(client, stripe, monkeypatch):
    """Un abonnement arrêté peut reprendre sa formule ; un abonné au mois peut passer à l'année ; un abonné à
    l'année n'a plus de bouton sur sa formule."""
    from conftest import login

    from voilaclip import db
    from voilaclip.models import Account, User
    for formule in ("CREATEUR", "PRO", "STUDIO"):
        monkeypatch.setenv(f"STRIPE_PRICE_{formule}_ANNUEL", f"price_{formule.lower()}_an")
    login(client, "Cartes")

    def regler(**abonnement):
        with db.session() as s:
            compte = s.get(Account, s.query(User).filter(User.name == "Cartes").one().account_id)
            compte.plan = "pro"
            compte.settings = {**(compte.settings or {}), "abonnement": abonnement}

    pro_mois = 'action="/app/abonnement/pro" class="px-m"'
    pro_an = 'action="/app/abonnement/pro" class="px-a"'
    regler(client="cus_1", abonnement="sub_1", statut="active", periode="mensuel")
    page = client.get("/app/abonnement").text
    assert pro_an in page and pro_mois not in page
    regler(client="cus_1", abonnement="sub_1", statut="active", periode="annuel")
    page = client.get("/app/abonnement").text
    assert pro_an not in page and pro_mois not in page
    regler(client="cus_1", abonnement="sub_1", statut="canceled", periode="mensuel")
    page = client.get("/app/abonnement").text
    assert pro_an in page and pro_mois in page


def test_un_retour_de_paiement_en_retard_ne_reecrit_pas_la_formule(client, stripe):
    from voilaclip import db
    from voilaclip.models import Account
    acc = _espace()
    meta = {"produit": "voilaclip", "compte": acc, "formule": "createur"}
    _evenement(client, "customer.subscription.updated", {"id": "sub_1", "customer": "cus_1", "status": "active",
                                                         "metadata": meta,
                                                         "items": {"data": [{"price": {"id": "price_pro"}}]}},
               quand=2_000)
    _evenement(client, "checkout.session.completed", {"metadata": meta, "customer": "cus_1", "subscription": "sub_1",
                                                      "payment_status": "paid"}, quand=1_000)
    with db.session() as s:
        assert s.get(Account, acc).plan == "pro"
