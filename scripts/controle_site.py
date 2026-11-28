"""Contrôle d'un site VoilaClip en ligne : les lignes vérifiables de la liste de contrôle de la maison.

    python -m scripts.controle_site https://voilaclip.fr
    python -m scripts.controle_site https://preprod.exemple.fr --sans-www --cle <clé IndexNow>
    python -m scripts.controle_site https://voilaclip.fr --court      # sans relire chaque adresse du plan

Lecture seule : des GET sur des pages publiques, rien d'autre. Joue : codes des pages et des six langues,
redirection de `www`, robots.txt, plan du site (nombre d'adresses, domaine, versions de langue, dates),
llms.txt, clé IndexNow, données structurées (éditeur et ses deux établissements), `hreflang` réciproques,
`noindex` résiduel, adresses canoniques sur le bon domaine, formulaire de contact, film d'accueil, image de
partage, blog. Rend un tableau « réussi / échoué » ; code de sortie 1 s'il reste un échec.

Tant que le site est fermé aux moteurs (bêta, préproduction), les lignes « ouvert aux moteurs » et
« noindex » échouent : c'est attendu, et c'est ce qu'il faut voir passer au vert le jour de l'ouverture.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

CLE_COMMUNE = "53541cf40fe2431b935cb4716ec16863"   # clé IndexNow commune des sites d'ASphere (publique : servie à la racine)
LANGUES = ("fr", "en", "es", "de", "it", "pt")
FERMES = ("/app", "/admin", "/auth", "/api", "/p/", "/invitation", "/connexion", "/inscription", "/mot-de-passe")
SIRETS = ("907 876 957 00016", "907 876 957 00024")
CODES_POSTAUX = ("57250", "91120")
PAGES_MIN = 63        # 10 pages × 6 langues + 3 pages légales en français, sans les articles
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "x": "http://www.w3.org/1999/xhtml"}


@dataclass
class Ligne:
    quoi: str
    ok: bool
    detail: str = ""


class Lecteur:
    """Lit les pages du site (GET seulement), une fois chacune."""

    def __init__(self, base: str, client) -> None:
        self.base = base.rstrip("/")
        self.client = client
        self.vues: dict[str, object] = {}

    def url(self, chemin: str) -> str:
        return chemin if "://" in chemin else self.base + chemin

    def get(self, chemin: str, **options):
        url = self.url(chemin)
        if options:
            return self.client.get(url, follow_redirects=False, **options)
        if url not in self.vues:
            self.vues[url] = self.client.get(url, follow_redirects=False)
        return self.vues[url]


def _alternates(page: str) -> dict[str, str]:
    """`{langue: adresse}` des balises `<link rel="alternate" hreflang>` de l'en-tête (pas les liens du menu)."""
    trouves = {}
    for balise in re.findall(r"<link\b[^>]*>", page):
        if 'rel="alternate"' in balise and "hreflang=" in balise:
            code, href = re.search(r'hreflang="([^"]+)"', balise), re.search(r'href="([^"]+)"', balise)
            if code and href:
                trouves[code.group(1)] = href.group(1)
    return trouves


def _canonique(page: str) -> str:
    m = re.search(r'<link rel="canonical" href="([^"]+)"', page)
    return m.group(1) if m else ""


def _noindex(reponse) -> str:
    """Ce qui ferme la page aux moteurs : la balise, l'en-tête, ou rien."""
    if re.search(r'<meta\s+name="robots"\s+content="[^"]*noindex', reponse.text, re.IGNORECASE):
        return "balise noindex"
    if "noindex" in reponse.headers.get("x-robots-tag", "").lower():
        return "en-tête X-Robots-Tag"
    return ""


def _graphe(page: str) -> list[dict]:
    noeuds: list[dict] = []
    for bloc in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.DOTALL):
        try:
            data = json.loads(bloc)
        except ValueError:
            continue
        noeuds += data.get("@graph", [data]) if isinstance(data, dict) else []
    return [n for n in noeuds if isinstance(n, dict)]


def _types(noeuds: list[dict]) -> Counter:
    return Counter(n.get("@type") for n in noeuds)


def controler(base: str, client, *, cle: str = CLE_COMMUNE, www: bool = True, court: bool = False,
              pages_min: int = PAGES_MIN) -> list[Ligne]:
    """Joue les contrôles contre `base` avec `client` (un `httpx.Client`, ou le client de test de l'application)."""
    site = Lecteur(base, client)
    base = site.base
    hote = urlsplit(base).netloc
    lignes: list[Ligne] = []

    def note(quoi: str, ok: bool, detail: str = "") -> bool:
        lignes.append(Ligne(quoi, bool(ok), detail))
        return bool(ok)

    # ---- codes et langues
    accueil = site.get("/")
    note("accueil : 200", accueil.status_code == 200, f"code {accueil.status_code}")
    html_pages = {"/": accueil}
    for code in LANGUES[1:]:
        r = site.get(f"/{code}")
        html_pages[f"/{code}"] = r
        lang = re.search(r'<html lang="([a-zA-Z-]+)"', r.text)
        note(f"version « {code} » : 200 et <html lang=\"{code}\">", r.status_code == 200 and bool(lang) and lang.group(1) == code,
             f"code {r.status_code}, lang {lang.group(1) if lang else 'absent'}")
    if www and not hote.startswith("www."):
        r = site.get(f"{urlsplit(base).scheme}://www.{hote}/tarifs")
        note("www redirige en 301 vers l'hôte canonique", r.status_code == 301 and r.headers.get("location") == f"{base}/tarifs",
             f"code {r.status_code}, location {r.headers.get('location', 'absente')}")

    # ---- robots.txt
    r = site.get("/robots.txt")
    robots = r.text if r.status_code == 200 else ""
    note("robots.txt : 200", r.status_code == 200, f"code {r.status_code}")
    ouvert = "Allow: /" in robots and not re.search(r"(?m)^Disallow: /\s*$", robots)
    note("robots.txt ouvert aux moteurs", ouvert, "Allow: /" if ouvert else "Disallow: / (site fermé aux moteurs)")
    note("robots.txt déclare le plan du site", f"Sitemap: {base}/sitemap.xml" in robots,
         "ligne Sitemap présente" if "Sitemap:" in robots else "aucune ligne Sitemap")
    fermes = [ligne.split(":", 1)[1].strip() for ligne in robots.splitlines() if ligne.startswith("Disallow:")]
    manquent = [chemin for chemin in FERMES if chemin not in fermes and "/" not in fermes]
    note("robots.txt ferme l'application et les pages de compte", not manquent,
         "tout est fermé" if not manquent else "non fermés : " + ", ".join(manquent))

    # ---- plan du site
    r = site.get("/sitemap.xml")
    adresses: list[str] = []
    note("sitemap.xml : 200", r.status_code == 200, f"code {r.status_code}")
    if r.status_code == 200:
        try:
            urls = ET.fromstring(r.text).findall("s:url", NS)
        except ET.ParseError as exc:
            urls = []
            note("sitemap.xml lisible", False, str(exc))
        adresses = [u.find("s:loc", NS).text or "" for u in urls]
        articles = [a for a in adresses if re.search(r"/blog/[^/]+$", a)]
        pages = len(adresses) - len(articles) - (1 if f"{base}/blog" in adresses else 0)
        note(f"plan du site : au moins {pages_min} pages", pages >= pages_min,
             f"{len(adresses)} adresses : {pages} pages, {len(articles)} article(s)")
        ailleurs = [a for a in adresses if not (a == base or a.startswith(base + "/"))]
        note("plan du site : toutes les adresses sur le bon domaine", not ailleurs,
             "toutes sur " + hote if not ailleurs else f"{len(ailleurs)} ailleurs, dont {ailleurs[0]}")
        traduites = [u for u in urls if u.findall("x:link", NS)]
        defaut = sum(1 for u in traduites for lien in u.findall("x:link", NS) if lien.get("hreflang") == "x-default")
        note("plan du site : versions de langue de chaque page traduite",
             bool(traduites) and len(traduites) % len(LANGUES) == 0 and defaut == len(traduites),
             f"{len(traduites)} adresses traduites ({len(traduites) // len(LANGUES)} pages × {len(LANGUES)} langues), "
             f"{defaut} x-default")
        note("plan du site : ni priority ni changefreq", "<priority>" not in r.text and "<changefreq>" not in r.text)
        dates = [u.find("s:lastmod", NS).text for u in urls if u.find("s:lastmod", NS) is not None]
        fausses = [d for d in dates if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d or "") or d > date.today().isoformat()]
        note("plan du site : dates lisibles, aucune dans le futur", not fausses,
             f"{len(dates)} dates sur {len(adresses)} adresses, {len(set(dates))} jours distincts"
             + (f" ; fausses : {fausses[:3]}" if fausses else ""))
        note("blog : au moins un article publié dans le plan", bool(articles), f"{len(articles)} article(s)")
        if not court:
            en_defaut = []
            for adresse in adresses:
                code = site.get(adresse).status_code
                if code != 200:
                    en_defaut.append(f"{adresse} ({code})")
            note("plan du site : chaque adresse répond 200", not en_defaut,
                 f"{len(adresses)} adresses lues" if not en_defaut else f"{len(en_defaut)} en défaut, dont {en_defaut[0]}")
    else:
        articles = []

    # ---- llms.txt
    r = site.get("/llms.txt")
    llms = r.text if r.status_code == 200 else ""
    note("llms.txt : 200, texte", r.status_code == 200 and r.headers.get("content-type", "").startswith("text/plain"),
         f"code {r.status_code}, {r.headers.get('content-type', '')}")
    manquent = [siret for siret in SIRETS if siret not in llms]
    note("llms.txt : l'entreprise et ses deux établissements", not manquent and "## Entreprise" in llms,
         "les deux SIRET y sont" if not manquent else "absents : " + ", ".join(manquent))
    sans = [code for code in LANGUES[1:] if f"({base}/{code})" not in llms]
    note("llms.txt : pages d'offre, tarifs et six langues", "## Pages d'offre" in llms and "## Tarifs" in llms and not sans,
         "complet" if not sans and "## Tarifs" in llms else "langues absentes : " + (", ".join(sans) or "aucune")
         + ("" if "## Tarifs" in llms else " ; pas de tarifs"))

    # ---- clé IndexNow
    r = site.get(f"/{cle}.txt")
    note("clé IndexNow servie à la racine", r.status_code == 200 and r.text.strip() == cle, f"code {r.status_code}")

    # ---- données structurées
    noeuds = _graphe(accueil.text)
    types = _types(noeuds)
    postaux = {n.get("address", {}).get("postalCode") for n in noeuds if n.get("@type") == "LocalBusiness"}
    note("JSON-LD : l'éditeur et ses deux établissements",
         types["Organization"] == 1 and types["LocalBusiness"] == 2 and postaux == set(CODES_POSTAUX),
         f"Organization {types['Organization']}, LocalBusiness {types['LocalBusiness']} ({', '.join(sorted(p or '?' for p in postaux)) or 'aucun'})")
    note("JSON-LD : application, site, questions de l'accueil",
         types["SoftwareApplication"] == 1 and types["WebSite"] == 1 and types["FAQPage"] == 1,
         ", ".join(f"{t} {n}" for t, n in sorted(types.items(), key=lambda kv: str(kv[0]))))
    note("JSON-LD : aucun téléphone", "telephone" not in json.dumps(noeuds))

    # ---- hreflang réciproques, canoniques, noindex
    for depart in ("/", "/tarifs"):
        page = site.get(depart)
        versions = _alternates(page.text)
        attendues = {*LANGUES, "x-default"}
        if not note(f"hreflang de {depart} : six langues et x-default", set(versions) == attendues,
                    f"{len(versions)} balises : {', '.join(sorted(versions))}"):
            continue
        ecarts = []
        for code in LANGUES:
            autre = site.get(versions[code])
            html_pages[versions[code].removeprefix(base) or "/"] = autre
            if autre.status_code != 200 or _alternates(autre.text) != versions or _canonique(autre.text) != versions[code]:
                ecarts.append(f"{code} ({autre.status_code})")
        note(f"hreflang de {depart} : réciproques, chaque version canonique d'elle-même", not ecarts,
             "les six versions se citent toutes" if not ecarts else "écarts : " + ", ".join(ecarts))
    ailleurs = [chemin for chemin, r in html_pages.items()
                if r.status_code == 200 and not _canonique(r.text).startswith(base)]
    note("adresses canoniques sur le bon domaine", not ailleurs,
         f"{len(html_pages)} pages lues" if not ailleurs else "ailleurs ou absentes : " + ", ".join(sorted(ailleurs)[:4]))
    fermees = {chemin: _noindex(r) for chemin, r in html_pages.items() if r.status_code == 200 and _noindex(r)}
    note("aucun noindex résiduel sur les pages publiques", not fermees,
         f"{len(html_pages)} pages lues" if not fermees
         else f"{len(fermees)} pages fermées ({', '.join(sorted(set(fermees.values())))}), dont {min(fermees)}")

    # ---- formulaire de contact, film, image de partage
    r = site.get("/contact")
    champs = set(re.findall(r'<(?:input|textarea)\b[^>]*\bname="([^"]+)"', r.text))
    formulaire = bool(re.search(r'<form\b[^>]*method="post"[^>]*action="/contact"', r.text))
    attendus = {"name", "email", "message", "website", "consent", "page", "source"}
    note("formulaire de contact présent (champs, piège, consentement)", r.status_code == 200 and formulaire and attendus <= champs,
         "complet" if formulaire and attendus <= champs else "manquent : " + (", ".join(sorted(attendus - champs)) or "le formulaire"))
    note("contact : ni téléphone ni adresse e-mail", not re.search(r'href="(?:tel|mailto):', r.text))
    film = re.search(r'<video\b[^>]*poster="([^"]+)"', accueil.text)
    sources = re.findall(r'<source src="(/static/film/[^"]+)"', accueil.text)
    if note("film d'accueil présent (lecture muette, en boucle)",
            bool(film) and bool(sources) and bool(re.search(r"<video\b[^>]*\bmuted\b[^>]*\bloop\b", accueil.text)),
            f"{len(sources)} source(s)" if film else "aucune balise <video>"):
        codes = [site.get(film.group(1)).status_code] + [site.get(src, headers={"Range": "bytes=0-0"}).status_code
                                                         for src in sources]
        note("film d'accueil : image et fichiers servis", all(c in (200, 206) for c in codes),
             "codes " + ", ".join(str(c) for c in codes))
    image = re.search(r'<meta property="og:image" content="([^"]+)"', accueil.text)
    if note("image de partage déclarée", bool(image) and image.group(1).startswith(base),
            image.group(1) if image else "aucune balise og:image"):
        r = site.get(image.group(1))
        note("image de partage servie", r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"),
             f"code {r.status_code}, {r.headers.get('content-type', '')}")

    # ---- blog
    r = site.get("/blog")
    note("blog : 200", r.status_code == 200, f"code {r.status_code}")
    if articles:
        r = site.get(articles[0])
        types = _types(_graphe(r.text))
        note("article : Article, FAQPage, BreadcrumbList et les deux établissements",
             r.status_code == 200 and types["Article"] == 1 and types["FAQPage"] == 1 and types["BreadcrumbList"] == 1
             and types["LocalBusiness"] == 2, ", ".join(f"{t} {n}" for t, n in sorted(types.items(), key=lambda kv: str(kv[0]))))
        note("article : appel à l'action vers l'inscription",
             bool(re.search(r'href="/inscription[^"]*"[^>]*data-track="clic_cta"', r.text)))
    return lignes


def tableau(lignes: list[Ligne]) -> str:
    largeur = max(len(ligne.quoi) for ligne in lignes)
    rendu = [f"{'réussi' if ligne.ok else 'ÉCHOUÉ':7} | {ligne.quoi:{largeur}} | {ligne.detail}".rstrip(" |")
             for ligne in lignes]
    echecs = sum(1 for ligne in lignes if not ligne.ok)
    return "\n".join([*rendu, "", f"{len(lignes) - echecs} réussi(s), {echecs} échoué(s) sur {len(lignes)} contrôles"])


def main(argv: list[str] | None = None) -> int:
    import httpx
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("adresse", help="adresse du site, par exemple https://voilaclip.fr")
    ap.add_argument("--cle", default=CLE_COMMUNE, help="clé IndexNow attendue à la racine (défaut : la clé commune)")
    ap.add_argument("--sans-www", action="store_true", help="ne pas contrôler la redirection de www (préproduction)")
    ap.add_argument("--court", action="store_true", help="ne pas relire chaque adresse du plan du site")
    ap.add_argument("--pages", type=int, default=PAGES_MIN, help="nombre de pages attendu au moins dans le plan")
    args = ap.parse_args(argv)
    with httpx.Client(timeout=30, headers={"User-Agent": "controle-site/1.0"}) as client:
        lignes = controler(args.adresse, client, cle=args.cle, www=not args.sans_www, court=args.court,
                           pages_min=args.pages)
    print(f"Contrôle de {args.adresse.rstrip('/')} — {date.today().isoformat()}\n")
    print(tableau(lignes))
    return 1 if any(not ligne.ok for ligne in lignes) else 0


if __name__ == "__main__":
    sys.exit(main())
