"""Matière de démonstration de l'onglet « Ambassadeur » (voilaclip/ambassadeur.py), posée avec celle de /admin
(`scripts.seed_demo.seed(s, admin=True)`, après `scripts/seed_admin.py`). Tout est FICTIF et marqué « (démo) » :

- « Kaz » (espace « Kaz en live (démo) ») est marqué ambassadeur, statut « partenaire » (streamer en collaboration
  commerciale : ses messages commencent par « Collaboration commerciale avec ASphere… ») ;
- trois communautés : un groupe Facebook (accord obtenu, un message posté il y a trois jours : au repos), un
  sous-forum Reddit (accord demandé), une agence contactée par LinkedIn (accord pas demandé) ;
- une rédaction de trois messages (gabarits, sans passerelle) pour le groupe, et pour l'agence ;
- des clics sur le lien suivi du groupe (dont sept sur le message posté), et deux inscriptions venues de ce lien :
  « Nox Arcade (démo) », en essai, et « Studio Lumen (démo) », abonné (origine posée sur ces espaces de démonstration).

Idempotent (identifiants fixes ; une communauté déjà rédigée ne l'est pas une seconde fois). Aucune tâche, aucun appel.
"""
from __future__ import annotations

from datetime import timedelta


def _ident(nom: str) -> str:
    from scripts.seed_demo import identifiant
    return identifiant(f"ambassadeur:{nom}")


def _admin(nom: str) -> str:
    from scripts.seed_demo import identifiant
    return identifiant(f"admin:{nom}")


AMBASSADEUR = _admin("membre:kaz:0")
COMMUNAUTES = (
    {"cle": "groupe", "nom": "Petits streamers francophones (démo)", "plateforme": "facebook",
     "adresse": "https://example.org/groupe-demo", "accord": "obtenu",
     "regles": "Autopromotion le vendredi seulement, un post par membre et par semaine. Lien en commentaire accepté.",
     "notes": "Groupe d'entraide entre streamers débutants."},
    {"cle": "forum", "nom": "Entraide streaming (démo)", "plateforme": "reddit", "adresse": "", "accord": "demande",
     "regles": "Pas d'autopromotion hors du fil hebdomadaire ; demander aux modérateurs avant tout lien.", "notes": ""},
    {"cle": "agence", "nom": "Agence Pixel Talents (démo)", "plateforme": "linkedin", "adresse": "", "accord": "non_demande",
     "regles": "", "notes": "Agence qui accompagne des streamers Twitch : leur proposer un essai pour leurs créateurs."},
)


def seed(s, ctx: dict) -> dict:
    from voilaclip import ambassadeur
    from voilaclip.models import Account, LinkClick, User
    from voilaclip.models_ambassadeur import Communaute, MessageAmbassadeur

    maintenant = ctx["maintenant"]
    kaz = s.get(User, AMBASSADEUR)
    if kaz is None:
        return {}
    kaz.ambassadeur = True
    if not ambassadeur.statut_de(s, kaz):
        ambassadeur.poser_statut(s, kaz, "partenaire")
    poses = []
    for d in COMMUNAUTES:
        c = s.get(Communaute, _ident(f"communaute:{d['cle']}"))
        if c is None:
            c = Communaute(id=_ident(f"communaute:{d['cle']}"), account_id=kaz.account_id, user_id=kaz.id,
                           cree_par=kaz.id, langue="fr", repos_jours=14, liens={},
                           **{k: v for k, v in d.items() if k != "cle"})
            s.add(c)
            s.flush()
        poses.append(c)
    groupe, _, agence = poses
    for c in (groupe, agence):
        if not s.query(MessageAmbassadeur).filter(MessageAmbassadeur.communaute_id == c.id).count():
            ambassadeur.rediger(s, c, cible="accueil" if c is groupe else "comparatif", par=kaz.id, gateway=False)
    messages = (s.query(MessageAmbassadeur).filter(MessageAmbassadeur.communaute_id == groupe.id)
                .order_by(MessageAmbassadeur.version).all())
    poste = messages[0]
    poste.poste_at, poste.poste_url, poste.poste_par = (maintenant - timedelta(days=3),
                                                        "https://example.org/groupe-demo/post-1", kaz.id)
    lien = (groupe.liens or {}).get("accueil")
    if lien and not s.query(LinkClick).filter(LinkClick.link_id == lien).count():
        for i in range(9):
            s.add(LinkClick(link_id=lien, account_id=kaz.account_id, network="facebook",
                            short_id=poste.id if i < 7 else None, referer_host="",
                            day=(maintenant - timedelta(days=i % 3)).date()))
    origine = {"depuis": f"{ambassadeur.ORIGINE}{groupe.id}",
               "utm": {"utm_source": "facebook", "utm_medium": "ambassadeur", "utm_content": poste.id},
               "le": (maintenant - timedelta(days=2)).isoformat()}
    for espace in ("nox", "lumen"):
        account = s.get(Account, _admin(f"espace:{espace}"))
        if account is not None:
            account.settings = {**(account.settings or {}), "origine": origine}
    s.flush()
    return {"ambassadeur": kaz.id, "communautes": [c.id for c in poses]}
