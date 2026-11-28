"""Données de démonstration du lot « créatif » : la recette d'effets du short à valider (effets montés, un insert de
la bibliothèque, un ajout qui attend le remontage, le son avec la musique proposée), la bibliothèque de l'espace (une
image dessinée ici, un GIF retiré par l'administration à la suite d'un signalement), la trace de ce retrait sur le
short validé, et deux signalements de contenu (un traité, un nouveau). Avec la matière de /admin, l'espace
« Studio Lumen » reçoit aussi un média (page d'administration de la bibliothèque). Appelé par scripts/seed_demo.py.

Tout est fictif, dessiné ici et idempotent (identifiants fixes, fichiers réécrits à l'identique). Aucune tâche,
aucun jeton : rien ne se monte ni ne se publie.
"""
from __future__ import annotations

import io
from datetime import timedelta
from pathlib import Path

from scripts import seed_demo

POLICE = Path(__file__).resolve().parent.parent / "voilaclip" / "assets" / "fonts" / "Anton-Regular.ttf"


def _image(texte: str, fond=(255, 229, 0), encre=(20, 20, 20)) -> bytes:
    """Une image fixe dessinée ici (aucun média de tiers) : un aplat, un cadre, un mot."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (480, 360), fond)
    trace = ImageDraw.Draw(image)
    trace.rectangle([12, 12, 467, 347], outline=encre, width=10)
    trace.text((240, 180), texte, font=ImageFont.truetype(str(POLICE), 72), fill=encre, anchor="mm")
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    return tampon.getvalue()


def _media(s, compte_id: str, ident: str, nom: str, png: bytes, quand, par: str, **retrait):
    from voilaclip import bibliotheque, i18n
    from voilaclip.models_creatif import MediaPerso
    if retrait:
        chemin = f"comptes/{compte_id}/bibliotheque/{ident}.png"      # retiré : plus de fichier
    else:
        chemin = bibliotheque.ecrire(compte_id, f"{ident}.png", png)
    return seed_demo._poser(
        s, MediaPerso, ident, account_id=compte_id, kind="image", name=nom, path=chemin, mime="image/png",
        size=len(png), duration=0.0, width=480, height=360, audio=False, garantie_at=quand, garantie_par=par,
        garantie_version=bibliotheque.GARANTIE_VERSION, garantie_lang="fr",
        garantie_texte=i18n.t("app.bibliotheque.importer.garantie", "fr"), created_at=quand,
        retire_at=retrait.get("le"), retire_par="", retire_raison=retrait.get("raison", ""),
        retire_note=retrait.get("note", ""), signalement_id=retrait.get("signalement", ""))


def seed(s, ctx: dict) -> dict:
    """`ctx` : `compte`, `utilisateur`, `shorts` ({n: short}), `maintenant`. Rend un compte rendu (déterministe)."""
    from voilaclip.models import Account
    from voilaclip.models_creatif import SignalementContenu
    compte, utilisateur, shorts, maintenant = ctx["compte"], ctx["utilisateur"], ctx["shorts"], ctx["maintenant"]
    ident = seed_demo.identifiant
    logo = _media(s, compte.id, ident("creatif:media:logo"), "Mon logo", _image("MON LOGO"),
                  maintenant - timedelta(days=9), utilisateur.id)
    signale = ident("creatif:signalement:1")
    retire = _media(s, compte.id, ident("creatif:media:retire"), "Réaction (démo)", _image("RÉACTION", (40, 40, 60),
                    (240, 240, 240)), maintenant - timedelta(days=6), utilisateur.id,
                    le=maintenant - timedelta(days=2), raison="signalement", signalement=signale,
                    note=seed_demo.fr("Image signalée par son auteur : retire-la aussi de tes réseaux si tu l'y as publiée."))
    seed_demo._poser(
        s, SignalementContenu, signale, created_at=maintenant - timedelta(days=3), lang="fr", qualite="titulaire",
        name="Studio Fictif (démo)", email="droits.demo@example.com",
        adresse="https://www.youtube.com/shorts/demo-fictif-01", oeuvre="Une illustration de notre catalogue (fictive)",
        message=seed_demo.fr("Bonjour, notre illustration apparaît dans ce short sans autorisation. Merci de la retirer."),
        bonne_foi=True, motif="", statut="traite", traite_le=maintenant - timedelta(days=2), traite_par="",
        decision="Média retiré de la bibliothèque de l'espace.", account_id=compte.id, media_id=retire.id)
    seed_demo._poser(
        s, SignalementContenu, ident("creatif:signalement:2"), created_at=maintenant - timedelta(hours=5), lang="en",
        qualite="representant", name="Agence Fictive (demo)", email="rights.demo@example.org",
        adresse="https://www.tiktok.com/@chaine-fictive/video/0000000000", oeuvre="A fictional song from our catalogue",
        message="Hello, this short seems to use a song from our catalogue at 0:12. Could you check it?",
        bonne_foi=True, motif="", statut="nouveau", traite_le=None, traite_par="", decision="", account_id="",
        media_id="")
    # Le short à valider : une recette montée (dynamique), l'insert du logo, un mot qui attend le remontage, la
    # musique « Échec » proposée.
    a_valider = shorts[1]
    pic = 438.0
    a_valider.variants = {**(a_valider.variants or {}), "montage": {
        "v": 1, "style": None, "modifie": False, "attente": False, "applique": "dynamique", "net": True,
        "nature": "mort", "rendu_s": 27.4, "effets": [
            {"id": "a1", "nom": "zoom_lent", "repere": "pic", "t": pic - 2.5, "ts": 15.1, "auto": True, "reglages": {},
             "son": "montee"},
            {"id": "a2", "nom": "gel", "repere": "pic", "t": pic, "ts": 17.6, "auto": True,
             "reglages": {"duree": 0.7}, "son": "chute"},
            {"id": "a3", "nom": "emoji", "repere": "instant", "t": pic + 0.4, "ts": 18.7, "auto": True,
             "reglages": {"emoji": "mort", "nombre": 1, "duree": 1.0}, "son": ""},
            {"id": "m1", "nom": "insert", "repere": "apres_pic", "t": pic + 2.0, "ts": 20.3, "auto": False,
             "reglages": {"media": logo.id, "mode": "incrustation", "coin": "haut_droite", "duree": 2.0}, "son": ""},
            {"id": "m2", "nom": "mot", "repere": "fin", "t": None, "auto": False,
             "reglages": {"texte": "GG", "duree": 0.9}, "son": ""}],
        "son": {"musique": None, "volume": "moyen", "effets": True, "trouvee": "echec", "posee": "",
                "raison": "proposee", "effets_actifs": True, "source": "embarquee"}}}
    # Le short validé : le média retiré y était posé ; il est marqué « à remonter » (trace du retrait).
    valide = shorts[6]
    valide.variants = {**(valide.variants or {}), "montage": {
        "v": 1, "style": None, "modifie": False, "attente": True, "applique": "dynamique", "net": True, "effets": [],
        "retraits": [{"media": retire.id, "raison": "signalement", "le": (maintenant - timedelta(days=2)).isoformat(),
                      "a_remonter": True, "publie": False}]}}
    lumen = s.get(Account, seed_demo.REPERES["espace"])
    if lumen is not None:     # matière de /admin : la bibliothèque d'un autre espace
        _media(s, lumen.id, ident("creatif:media:lumen"), "Bannière Lumen", _image("LUMEN", (124, 58, 237),
               (255, 255, 255)), maintenant - timedelta(days=12), "")
    return {"medias": 2, "retires": 1, "signalements": 2, "admin": lumen is not None}
