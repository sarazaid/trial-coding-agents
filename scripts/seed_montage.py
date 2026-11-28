"""Données de démonstration du lot « montage » : le potentiel mesuré de quelques moments (critères, raison,
badges « important » et « vendeur »), un post par réseau pour chaque short monté, la première image d'un
short, deux séries. Appelé par scripts/seed_demo.py.

Tout est fictif et idempotent. Rien ne peut se publier : aucun jeton, aucune tâche — les posts sont écrits
par les gabarits (`gateway=False`), et seuls ceux des publications déjà posées par le seed sont validés.
"""
from __future__ import annotations

from scripts import seed_demo

# Moment → potentiel (0 à 100), critères (accroche, chute, clarté, émotion, de 0 à 1), raison d'une phrase.
# Les moments 4 (marqueur), 7 (compilation) et 10 n'ont pas de potentiel mesuré : ils s'affichent en « Force ».
POTENTIELS = {
    1: (86, (0.9, 0.85, 0.8, 0.95), "On comprend la situation en deux secondes et la réaction est très forte."),
    2: (78, (0.7, 0.8, 0.85, 0.8), "La chute est absurde et le fou rire arrive tout de suite."),
    3: (92, (0.9, 0.95, 0.9, 0.95), "Un enjeu clair, un dénouement net, et la joie qui explose."),
    5: (81, (0.85, 0.7, 0.8, 0.9), "Le sursaut arrive sans prévenir : on a peur avec lui."),
    6: (58, (0.5, 0.6, 0.55, 0.5), "Amusant, mais il faut lire le chat pour comprendre."),
    8: (22, (0.2, 0.3, 0.4, 0.1), "Une élimination ordinaire, sans réaction."),
    9: (64, (0.6, 0.6, 0.75, 0.6), "L'erreur se voit bien, la réaction reste courte."),
    11: (88, (0.8, 0.9, 0.85, 0.9), "Victoire et record annoncés à voix haute : tout est dit en une phrase."),
}
# Le moment 9 parle d'un lien : il porte le badge « vendeur » sans potentiel élevé.
PRODUIT = {9: True}
SERIES = (
    ("serie:1", "Le clutch du jeudi", "Le meilleur final de la semaine.", [3], "18:30", ["youtube", "tiktok"],
     "Le clutch du jeudi :", ["#clutchdujeudi"], True),
    ("serie:2", "Fou rire du dimanche", "", [6], "12:30", ["tiktok", "instagram"], "", ["#fourire"], False),
)
PREMIERE_IMAGE = 1    # le short à valider s'ouvre sur sa première image
ACCORDS_TIKTOK = {"allow_comment": True, "allow_duet": True, "allow_stitch": False,
                  "content_preview_confirmed": True, "express_consent_given": True}


def seed(s, ctx: dict) -> dict:
    """`ctx` : `compte`, `shorts` ({n: short}). Rend un compte rendu (déterministe)."""
    from voilaclip import pipeline, posts
    from voilaclip.media import expressions, transcribe
    from voilaclip.models import Moment, Publication
    from voilaclip.models_posts import NETWORKS, Serie

    compte, shorts = ctx["compte"], ctx["shorts"]
    ident, poser, fr = seed_demo.identifiant, seed_demo._poser, seed_demo.fr

    # 1. Le classement des moments, par la même fonction que l'analyse (`expressions.classer`).
    mesures = 0
    for n, short in shorts.items():
        moment = s.get(Moment, short.moment_id)
        avis = dict(moment.avis or {})
        if n in POTENTIELS and (avis.get("sens") or {}).get("source") == "modele":
            potentiel, (accroche, chute, clarte, emotion), raison = POTENTIELS[n]
            avis["sens"] = {**avis["sens"], "potentiel": potentiel, "raison": fr(raison),
                            "criteres": {"accroche": accroche, "chute": chute, "clarte": clarte, "emotion": emotion}}
            if n in PRODUIT:
                avis["sens"]["produit"] = PRODUIT[n]
            mesures += 1
        colonnes = expressions.classer(avis=avis, labels=moment.labels, signals=moment.signals, score=moment.score,
                                       origin=moment.origin, texte=transcribe.text_of(moment.transcript or [],
                                                                                      moment.start, moment.end))
        moment.avis = {**avis, "classement": colonnes.pop("detail")}
        for colonne, valeur in colonnes.items():
            setattr(moment, colonne, valeur)

    # 2. Miniatures A/B/C nommées, et la première image d'un short (l'image de sa miniature A, déjà fabriquée).
    for n, short in shorts.items():
        if short.thumbs:
            short.thumbs = [{**thumb, "key": "ABC"[i % 3]} for i, thumb in enumerate(short.thumbs)]
    ouvert = shorts[PREMIERE_IMAGE]
    if ouvert.thumbs:
        ouvert.variants = {**(ouvert.variants or {}), "intro": {
            "on": True, "image": ouvert.thumbs[0]["vertical"], "words": ouvert.thumbs[0].get("text", ""),
            "text": "", "seconds": 0.6,
            # ce que le montage relève sur la première image (lu par les conseils) : celles de la miniature A
            "face": ouvert.thumbs[0].get("face", True), "mesures": ouvert.thumbs[0].get("mesures")}}

    # 3. Séries.
    series = {}
    for cle, nom, description, jours, heure, reseaux, prefixe, hashtags, active in SERIES:
        series[cle] = poser(s, Serie, ident(cle), account_id=compte.id, name=fr(nom), description=fr(description),
                            rule={"days": jours, "time": heure, "networks": reseaux}, title_prefix=fr(prefixe),
                            hashtags=hashtags, active=active)
    s.flush()

    # 4. Un post par réseau pour chaque short monté (gabarits, sans passerelle).
    reseaux = pipeline.post_networks(s, compte.id)
    ecrits = 0
    for n, short in shorts.items():
        if short.video_path:
            voulus = sorted({*reseaux, *(p.provider for p in s.query(Publication).filter(
                Publication.short_id == short.id) if p.provider in NETWORKS)}, key=NETWORKS.index)
            ecrits += len(posts.ensure(s, short, voulus, gateway=False))

    # 5. Ce qui est parti ou programmé l'a été d'un post validé ; le short gardé a son post YouTube validé, dans
    #    la série du jeudi : le plan de la semaine le propose, prêt à programmer.
    valides = 0
    a_valider = {(p.short_id, p.provider) for p in s.query(Publication).filter(Publication.account_id == compte.id)
                 if p.provider in NETWORKS}
    garde = shorts[6]
    a_valider.add((garde.id, "youtube"))
    for short_id, reseau in sorted(a_valider):
        post = posts.post_of(s, short_id, reseau)
        if post is None:
            continue
        if reseau == "tiktok" and (post.options or {}).get("tiktok") != ACCORDS_TIKTOK:
            posts.apply_edit(s, post, options={"tiktok": dict(ACCORDS_TIKTOK)})
        if short_id == garde.id and post.serie_id != series["serie:1"].id:
            posts.attach_serie(s, post, series["serie:1"])
        if post.status != "valide":
            posts.validate(s, post)
        valides += post.status == "valide"

    # 6. Un échec de publication porte le message neutre de l'application, jamais la réponse brute d'un réseau.
    for pub in s.query(Publication).filter(Publication.account_id == compte.id, Publication.status == "failed"):
        pub.error = pipeline.PUBLICATION_ECHEC
    return {"potentiels": mesures, "posts": ecrits, "posts_valides": valides, "series": len(series)}
