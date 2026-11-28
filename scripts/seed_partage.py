"""Données de démonstration du lot « partage » : un second membre dans l'espace de démonstration, des avis,
des commentaires et deux liens de partage (un short, une sélection). Appelé par scripts/seed_demo.py.

Tout est fictif et idempotent (identifiants fixes). Les deux jetons de partage sont FIXES et connus, pour que
les captures ouvrent `/p/{partage}` et `/p/{partage_selection}` : ils n'existent que là où le seed est permis
(jamais en production), et ne donnent accès qu'à des vidéos de démonstration.
"""
from __future__ import annotations

from datetime import timedelta

from scripts import seed_demo

EQUIPIER = "Sam (démo)"
PAGES = ("/app/partages", "/p/{partage}", "/p/{partage_selection}")

# (short, qui, avis) : +1 pouce haut, -1 pouce bas
AVIS = ((1, "demo", 1), (1, "equipier", 1), (2, "equipier", -1), (3, "demo", 1), (3, "equipier", 1),
        (5, "equipier", 1), (6, "demo", -1), (7, "equipier", 1))
# (short, qui, il y a combien d'heures, texte)
COMMENTAIRES = (
    (1, "equipier", 20, ("Le cri à la fin est parfait. Je couperais une seconde plus tôt au début : on entre "
                         "direct dans l'action.")),
    (1, "demo", 18, "D'accord, je raccourcis le début.\nJe le publie demain à 18 h si ça te va."),
    (1, "equipier", 17, "Ça me va !"),
    (2, "equipier", 30, "Drôle, mais on a déjà publié un fou rire cette semaine. À garder pour plus tard ?"),
    (3, "equipier", 50, "Le meilleur de la soirée."),
)


def seed(s, ctx: dict) -> dict:
    """`ctx` : `compte`, `utilisateur` (le compte et la personne de démonstration), `shorts` ({n: short}),
    `maintenant`. Rend un compte rendu (déterministe)."""
    from voilaclip import security
    from voilaclip.models import User
    from voilaclip.models_partage import (
        ShareLink,
        ShareLinkItem,
        ShortComment,
        ShortOpinion,
    )

    compte, demo, shorts, maintenant = ctx["compte"], ctx["utilisateur"], ctx["shorts"], ctx["maintenant"]
    ident, poser = seed_demo.identifiant, seed_demo._poser   # même fabrique que le seed principal
    equipier = poser(s, User, ident("utilisateur:equipier"), account_id=compte.id, name=EQUIPIER, role="membre",
                     email="equipier.demo@example.com", created_at=maintenant - timedelta(days=20),
                     last_login_at=maintenant - timedelta(hours=17))
    demo.role = "owner"
    qui = {"demo": demo, "equipier": equipier}

    for n, auteur, valeur in AVIS:
        poser(s, ShortOpinion, ident(f"avis:{n}:{auteur}"), account_id=compte.id, short_id=shorts[n].id,
              user_id=qui[auteur].id, value=valeur, created_at=maintenant - timedelta(hours=24 + n))
    for i, (n, auteur, heures, texte) in enumerate(COMMENTAIRES):
        poser(s, ShortComment, ident(f"commentaire:{i}"), account_id=compte.id, short_id=shorts[n].id,
              user_id=qui[auteur].id, author_name=qui[auteur].name, body=seed_demo.fr(texte),
              created_at=maintenant - timedelta(hours=heures))

    # nom du repère, shorts, nom du lien, téléchargement, jours restants (None : sans échéance), vues, créé il y a
    liens = (
        ("partage", (1,), "", True, 7, 12, 2),
        ("partage_selection", (3, 5, 7), seed_demo.fr("Les meilleurs moments de la soirée"), False, 30, 4, 6),
    )
    for repere, numeros, nom, telechargement, jours, vues, il_y_a in liens:
        lien = poser(s, ShareLink, ident(f"lien-de-partage:{repere}"), account_id=compte.id,
                     created_by=equipier.id if len(numeros) > 1 else demo.id,
                     token_hash=security.hash_token(seed_demo.REPERES[repere]), label=nom,
                     allow_download=telechargement,
                     expires_at=maintenant + timedelta(days=jours) if jours else None, revoked_at=None, views=vues,
                     last_viewed_at=maintenant - timedelta(hours=3 * il_y_a),
                     created_at=maintenant - timedelta(days=il_y_a))
        for position, n in enumerate(numeros):
            item = s.get(ShareLinkItem, (lien.id, shorts[n].id))
            if item is None:
                s.add(ShareLinkItem(link_id=lien.id, short_id=shorts[n].id, position=position))
            else:
                item.position = position
    s.flush()
    return {"membres": 2, "avis": len(AVIS), "commentaires": len(COMMENTAIRES), "liens": len(liens)}
