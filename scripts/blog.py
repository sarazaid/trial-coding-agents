"""Blog : écrire (brouillon), relire, publier, retirer ; file des mots-clés.

    python -m scripts.blog ecrire                       # l'article du prochain mot-clé de la file, en brouillon
    python -m scripts.blog ecrire --nombre 3            # trois articles de suite (trois mots-clés)
    python -m scripts.blog ecrire --mot-cle "clip de stream valorant en short vertical"
    python -m scripts.blog lister                       # tous les articles, avec leur état
    python -m scripts.blog montrer <slug>               # le texte entier et le résultat des contrôles
    python -m scripts.blog publier <slug>               # après relecture humaine
    python -m scripts.blog retirer <slug>
    python -m scripts.blog file                         # la file des mots-clés
    python -m scripts.blog mot-cle "requête de quatre mots au moins" [--zone Metz]

La rédaction passe par la passerelle (clé du projet, modèle de la configuration). Les contrôles de
`voilaclip.blog` refusent ce qui ne tient pas (longueurs, chiffres sans source, témoignages, superlatifs,
fournisseurs nommés, liens manquants) : deux reprises avec le motif exact, puis refus. Un article écrit
reste un brouillon ; `publier` rejoue les contrôles et, si l'indexation est ouverte, annonce l'adresse.
Avec BLOG_AUTOPUBLISH=1, `ecrire` publie d'office ce qui passe aussi la relecture des faits ; `montrer` dit
pourquoi un brouillon n'est pas sorti.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _article(s, slug: str):
    from sqlalchemy import select

    from voilaclip.models import Article
    article = s.scalar(select(Article).where(Article.slug == slug))
    if article is None:
        raise SystemExit(f"article introuvable : {slug}")
    return article


def main(argv: list[str] | None = None) -> int:
    from sqlalchemy import select

    from voilaclip import blog, db
    from voilaclip.models import Article
    from voilaclip.models_blog import MotCle
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ecrire", aliases=["generer"], help="écrire un brouillon par la passerelle")
    e.add_argument("--mot-cle", "--sujet", dest="mot_cle", default="", help="mot-clé précis (défaut : le prochain de la file)")
    e.add_argument("--zone", default="", choices=("", *blog.ZONES), help="zone d'un mot-clé nouveau")
    e.add_argument("--nombre", type=int, default=1, help="articles à écrire de suite (mots-clés de la file)")
    sub.add_parser("lister", help="les articles et leur état")
    for name, alias in (("montrer", ["voir"]), ("publier", []), ("retirer", [])):
        sub.add_parser(name, aliases=alias).add_argument("slug")
    sub.add_parser("file", help="la file des mots-clés")
    m = sub.add_parser("mot-cle", help="ajouter un mot-clé à la file")
    m.add_argument("phrase")
    m.add_argument("--zone", default="", choices=("", *blog.ZONES))
    args = ap.parse_args(argv)
    db.init_db()
    code = 0
    with db.session() as s:
        if args.cmd in ("ecrire", "generer"):
            for _ in range(max(1, args.nombre if not args.mot_cle else 1)):
                mot_cle = None
                if args.mot_cle:
                    phrase = " ".join(args.mot_cle.lower().split())
                    mot_cle = s.scalar(select(MotCle).where(MotCle.phrase == phrase))
                    if mot_cle is None:
                        try:
                            mot_cle = blog.ajouter_mot_cle(s, phrase, args.zone)
                        except blog.ArticleRefused as exc:
                            print("refusé :", exc)
                            return 1
                article, motif = blog.tenter(s, mot_cle)
                s.commit()
                if article is None:
                    print("non écrit :", motif)
                    code = 1
                    break
                print(f"{'publié' if article.status == 'published' else 'brouillon'} : {article.slug} "
                      f"({blog.words(article.body)} mots) — « montrer », puis « publier »")
        elif args.cmd == "lister":
            for a in s.scalars(select(Article).order_by(Article.created_at.desc())).all():
                print(f"{a.status:10} {a.slug}  ({a.zone or 'sans zone'}, {blog.words(a.body)} mots)")
        elif args.cmd in ("montrer", "voir"):
            a = _article(s, args.slug)
            print(f"{a.title}  [{len(a.title)} caractères]\n{a.description}  [{len(a.description)} caractères]\n")
            print(f"En bref. {a.tldr}\n\n{a.body}\n")
            for q in a.faq or []:
                print(f"Q : {q.get('q')}\nR : {q.get('a')}\n")
            autres = [autre.slug for autre in blog.published(s) if autre.id != a.id]
            problemes = blog.check(a.title, a.description, a.body, a.faq or [], tldr=a.tldr, articles=autres)
            print(f"état : {a.status} · {blog.words(a.body)} mots · zone : {a.zone or 'aucune'}")
            print("contrôles :", " ; ".join(problemes) or "ok")
            retenu, _rattrapable = blog.retenue(s, a, autres)
            if retenu:
                print("pas sorti d'office :", retenu)
        elif args.cmd == "publier":
            try:
                print("publié :", blog.publish(s, args.slug).slug)
            except blog.ArticleRefused as exc:
                print("refusé :", exc)
                code = 1
        elif args.cmd == "retirer":
            print("retiré :", blog.retirer(s, _article(s, args.slug).slug).slug)
        elif args.cmd == "file":
            for k in s.scalars(select(MotCle).order_by(MotCle.rang, MotCle.created_at)).all():
                print(f"{k.status:7} {k.phrase}" + (f"  [{k.zone}]" if k.zone else "")
                      + (f"  — {k.erreur[:120]}" if k.erreur else ""))
        elif args.cmd == "mot-cle":
            try:
                k = blog.ajouter_mot_cle(s, args.phrase, args.zone)
                print("ajouté :", k.phrase)
            except blog.ArticleRefused as exc:
                print("refusé :", exc)
                code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
