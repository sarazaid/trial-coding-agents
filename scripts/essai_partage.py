"""Essai du partage dans un vrai navigateur (Chromium, par Playwright), sur le modèle de scripts/captures.py.

    python -m scripts.essai_partage            # sur la machine de développement (Playwright et ffmpeg)
    python -m scripts.essai_partage --capture DOSSIER   # garde aussi une image de l'écran « Lien créé »

Lance l'application sur une base jetable remplie par scripts/seed_demo.py (vraies petites vidéos), puis :
  1. connecté (« Démo »), sur la page d'un short : donne un avis, écrit un commentaire, crée un lien de partage
     avec téléchargement, lit son adresse (montrée une seule fois) et la copie ;
  2. dans un SECOND contexte, sans session ni cookie : ouvre l'adresse, lit la vidéo (lecture partielle),
     vérifie l'aperçu (Open Graph) et l'absence d'erreur de console (politique de sécurité du contenu),
     télécharge le fichier et le compare à celui que sert le lien ;
  3. de retour dans l'application : la vue est comptée ; le lien est révoqué ; le second contexte reçoit 404.
Une ligne par vérification ; code de sortie 0 si tout passe, 1 sinon, 3 si Playwright ou l'application manque.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from scripts import captures, seed_demo

LECTURE = """async () => {
  const v = document.querySelector("video.player");
  if (!v) return {erreur: "pas de lecteur"};
  v.muted = true;
  if (v.readyState < 2) await new Promise((fin) => { v.addEventListener("loadeddata", fin, {once: true});
    v.addEventListener("error", fin, {once: true}); setTimeout(fin, 8000); });
  if (v.error) return {erreur: "erreur du lecteur " + v.error.code};
  try { await v.play(); } catch (e) { return {erreur: String(e)}; }
  const debut = Date.now();
  while (v.currentTime < 0.8 && Date.now() - debut < 8000) await new Promise((r) => setTimeout(r, 100));
  v.pause();
  return {temps: v.currentTime, duree: v.duration, largeur: v.videoWidth, hauteur: v.videoHeight,
          source: v.currentSrc, pret: v.readyState};
}"""


class Essai:
    def __init__(self) -> None:
        self.echecs = 0

    def dit(self, ok: bool, quoi: str, detail: str = "") -> bool:
        self.echecs += 0 if ok else 1
        print(f"{'ok   ' if ok else 'ÉCHEC'} {quoi}{f' — {detail}' if detail else ''}", flush=True)
        return ok


def derouler(base: str, dossier: Path, capture: Path | None = None) -> int:
    from playwright.sync_api import sync_playwright

    e = Essai()
    short = seed_demo.REPERES["short"]
    with sync_playwright() as p:
        navigateur = p.chromium.launch()
        try:
            # ------------------------------------------------ 1. dans l'application
            membre = captures.session(navigateur, base, 1440, compte=seed_demo.NOM_DEMO)
            membre.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
            app = membre.new_page()
            app.goto(f"{base}/app/shorts/{short}", wait_until="load")
            e.dit(app.locator("#equipe").is_visible() and app.locator("#partager").is_visible(),
                  "page du short : panneaux « Avis de l'équipe » et « Partager »")
            with app.expect_navigation(wait_until="load"):
                app.locator("#equipe .vote--non").click()
            pouces = [b.get_attribute("aria-pressed") for b in app.locator("#equipe .vote").all()]
            e.dit(pouces == ["false", "true"], "avis : le pouce bas remplace le pouce haut (un avis par personne)",
                  f"haut, bas = {pouces} ; {app.locator('#equipe .pan__h .num').inner_text()} ; {app.url[len(base):]}")
            texte = "Essai navigateur : <b>pas de balise</b> & c'est tout."
            app.locator("#pg-texte").fill(texte)
            with app.expect_navigation(wait_until="load"):
                app.locator("#equipe form.stack button[type=submit]").click()
            dernier = app.locator("#equipe .cm li").last
            e.dit(dernier.locator(".cm__t").inner_text() == texte and dernier.locator(".cm__t b").count() == 0,
                  "commentaire : affiché tel qu'écrit, balises échappées")
            app.locator("#partager input[name=telechargement]").check()
            with app.expect_navigation(wait_until="load"):
                app.locator("#partager form.stack button[type=submit]").click()
            adresse = app.locator("#lien-adresse").input_value()
            e.dit(adresse.startswith(f"{base}/p/") and len(adresse.rsplit("/", 1)[1]) >= 43,
                  "lien créé : adresse secrète affichée", adresse.replace(adresse.rsplit("/", 1)[1][8:], "…"))
            if capture is not None:   # cet écran ne s'obtient que par un envoi de formulaire : hors de captures.py
                capture.mkdir(parents=True, exist_ok=True)
                app.screenshot(path=str(capture / "partage-lien-cree-1440.jpg"), full_page=True, type="jpeg", quality=75)
            app.locator("[data-copier]").click()
            app.wait_for_function("document.querySelector('[data-copier]').getAttribute('data-copie') === 'faite'")
            e.dit(app.evaluate("navigator.clipboard.readText()") == adresse, "bouton « Copier » : adresse dans le presse-papiers")
            jeton = adresse.rsplit("/", 1)[1]

            # ------------------------------------------------ 2. second contexte, sans session
            visiteur = captures.session(navigateur, base, 390)
            e.dit(not visiteur.cookies(), "second contexte : aucun cookie, aucune session")
            page = visiteur.new_page()
            console: list[str] = []
            reponses: list[tuple[int, str]] = []
            page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: console.append(str(err)))
            page.on("response", lambda r: reponses.append((r.status, r.url)))
            reponse = page.goto(adresse, wait_until="load")
            entetes = reponse.headers
            e.dit(reponse.status == 200 and "noindex" in entetes.get("x-robots-tag", "")
                  and "noindex" in (page.locator('meta[name="robots"]').last.get_attribute("content") or ""),
                  "page publique ouverte sans session, non indexée (en-tête et balise)", f"code {reponse.status}")
            og = {nom: page.locator(f'meta[property="og:{nom}"]').get_attribute("content")
                  for nom in ("title", "image", "video", "video:type")}
            e.dit(bool(og["title"]) and og["image"].startswith(f"{adresse}/miniature") and og["video"] == f"{adresse}/video"
                  and og["video:type"] == "video/mp4" and page.locator('meta[name="twitter:card"]').count() == 1,
                  "aperçu : balises Open Graph et Twitter (titre, image, vidéo)", og["title"] or "")
            image = visiteur.request.get(og["image"])
            e.dit(image.status == 200 and image.headers["content-type"] == "image/jpeg" and image.body()[:3] == b"\xff\xd8\xff",
                  "image de l'aperçu : un vrai JPEG servi par le lien")
            lecture = page.evaluate(LECTURE)
            e.dit(not lecture.get("erreur") and lecture["temps"] >= 0.8 and lecture["largeur"] * 16 == lecture["hauteur"] * 9,
                  "vidéo lue dans le lecteur 9:16",
                  lecture.get("erreur") or f"{lecture['temps']:.1f} s lues sur {lecture['duree']:.1f} s, "
                                           f"{lecture['largeur']}×{lecture['hauteur']}")
            video = [code for code, url in reponses if url.split("?")[0] == f"{adresse}/video"]
            e.dit(206 in video, "lecture par requêtes partielles (Range)", f"codes reçus : {sorted(set(video))}")
            cadre = page.locator("video.player").bounding_box()
            e.dit(cadre is not None and abs(cadre["height"] / cadre["width"] - 16 / 9) < 0.02
                  and page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"),
                  "mobile (390 px) : lecteur vertical, aucun défilement horizontal")
            with page.expect_download() as attente:
                page.locator("a[download]").click()
            recu = attente.value
            fichier = dossier / "telecharge.mp4"
            recu.save_as(str(fichier))
            servi = visiteur.request.get(f"{adresse}/video").body()
            e.dit(fichier.read_bytes() == servi and servi[4:8] == b"ftyp" and recu.suggested_filename.endswith(".mp4"),
                  "téléchargement : le fichier reçu est la vidéo du short", f"{recu.suggested_filename}, {len(servi)} octets")
            e.dit(not console, "aucune erreur de console (politique de sécurité du contenu respectée)", " | ".join(console)[:300])
            ailleurs = [url for _code, url in reponses if not url.startswith(base)]
            e.dit(not ailleurs and not visiteur.cookies(), "aucune ressource tierce, toujours aucun cookie", " ".join(ailleurs)[:200])
            autre = seed_demo.REPERES["short_publie"]
            fuites = [visiteur.request.get(f"{base}{chemin}", max_redirects=0).status for chemin in (
                f"/p/{jeton}/video/{autre}", f"/p/{jeton}?v={autre}", f"/p/{jeton}/video/..%2F{short}.mp4",
                f"/media/comptes/x/{short}.mp4")]
            e.dit(fuites == [404, 404, 404, 303], "le jeton ne donne que son short (autres shorts et chemins : refusés)", str(fuites))

            # Le visiteur poursuit sur le site : l'adresse secrète ne le suit pas (référent lu par le formulaire
            # de contact et par la mesure d'audience).
            suite = visiteur.new_page()
            suite.goto(adresse, wait_until="load")
            with suite.expect_navigation(wait_until="load"):
                suite.locator('footer a[href$="/contact"]').first.click()
            referent, source = suite.evaluate("document.referrer"), suite.locator("#f-source").input_value()
            e.dit("/p/" not in referent and "/p/" not in source and jeton not in suite.content(),
                  "du lien au formulaire de contact : le jeton n'est ni dans le référent, ni dans la demande",
                  f"référent : {referent.replace(jeton, '<LE JETON>') or 'vide'} ; "
                  f"champ « source » : {source.replace(jeton, '<LE JETON>') or 'vide'}")
            suite.close()

            # ------------------------------------------------ 3. vue comptée, puis révocation
            app.goto(f"{base}/app/partages", wait_until="load")
            ligne = app.locator("table.tbl tbody tr").first
            e.dit(ligne.locator("td.n").inner_text().split()[0] == "1", "liste des liens : une vue comptée pour le nouveau lien",
                  " ".join(ligne.locator("td.n").inner_text().split()))
            with app.expect_navigation(wait_until="load"):
                ligne.locator("form button").click()
            apres = [page.goto(adresse, wait_until="load").status, visiteur.request.get(f"{adresse}/video").status,
                     visiteur.request.get(f"{adresse}/miniature").status]
            e.dit(apres == [404, 404, 404], "lien révoqué : la page et ses fichiers répondent 404 tout de suite", str(apres))
            membre.close()
            visiteur.close()
        finally:
            navigateur.close()
    print(f"{'Essai réussi' if not e.echecs else f'{e.echecs} vérification(s) en échec'}", flush=True)
    return 1 if e.echecs else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--capture", help="dossier où garder une image de l'écran « Lien créé »")
    args = ap.parse_args(argv)
    try:
        with captures.application("essai-partage") as (base, _journal), tempfile.TemporaryDirectory() as dossier:
            return derouler(base, Path(dossier), Path(args.capture).resolve() if args.capture else None)
    except ImportError as exc:
        print(f"Playwright manque ici ({exc}) : lance l'essai sur la machine de développement.", file=sys.stderr)
        return 3
    except captures.Indisponible as exc:
        print(f"Essai impossible : {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
