"""Profil de l'analyse d'une vidéo : le temps de chaque étape, et ce que l'analyse a trouvé.

    python -m scripts.profil_analyse VIDEO --nom depart --passerelle enregistrer        # mesure de départ
    python -m scripts.profil_analyse VIDEO --nom apres --passerelle rejouer --reponses depart --comparer depart
    python -m scripts.profil_analyse --comparer depart --avec apres                      # comparaison seule

La vidéo est analysée par le vrai code (`pipeline.ingest` puis `pipeline.analyze`) dans une base et un
dossier de données jetables, créés à côté de la vidéo et effacés à la fin. Le script écrit
`data/profil/<nom>.json` (dossier ignoré par git) : durée de chaque étape, appels à la passerelle,
temps de calcul, et le résumé des moments trouvés (début, fin, pic, étiquettes, score).

Passerelle (`--passerelle`) :
- `reel` (défaut)  : vrais appels, comptés et chronométrés. Demande OPENAI_BASE_URL et OPENAI_API_KEY ;
- `enregistrer`    : vrais appels, et chaque réponse est gardée avec sa durée, dans un dossier au nom du
                     profil (`<dossier de la vidéo>/passerelle/<nom>/`, vidé d'abord) ;
- `rejouer`        : les réponses gardées du profil `--reponses` sont resservies (même demande, octet pour
                     octet), en attendant la durée d'origine de l'appel (`--sans-attente` pour ne pas
                     attendre). Une demande inconnue part à la vraie passerelle, sans être gardée : elle est
                     comptée à part (`inconnus`) ;
- `aucune`         : ni transcription ni avis du modèle (signaux locaux seulement).
`--webcam x,y,l,h` pose d'office la zone de la webcam (la recherche est sautée) : pour mesurer la lecture
du visage sur une vidéo qui n'en montre pas.
Le modèle de la passerelle ne répond jamais deux fois pareil : pour prouver qu'une optimisation ne
change rien, on enregistre une fois, puis on rejoue. Une demande qui change (une image décodée
autrement, un texte différent) ne retrouve pas sa réponse et se voit dans `inconnus`.

Comparaison : mêmes moments (pics à 0,5 s près), bornes à 0,5 s près, mêmes étiquettes, scores à
0,02 près, même courbe du score à 0,02 près. Code de sortie 1 au premier écart.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SORTIES = RACINE / "data" / "profil"
TOLERANCE_BORNES = 0.5
TOLERANCE_SCORE = 0.02


# ---------------------------------------------------------------- passerelle : compter, garder, rejouer

class _Reponse:
    """Réponse resservie : ce que le code lit d'une réponse httpx."""

    def __init__(self, status: int, corps) -> None:
        self.status_code = status
        self._corps = corps
        self.text = corps if isinstance(corps, str) else json.dumps(corps, ensure_ascii=False)

    def json(self):
        if isinstance(self._corps, str):
            return json.loads(self._corps)
        return self._corps

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"réponse {self.status_code} resservie")


class Passerelle:
    """Remplace `httpx.post` le temps du profil : compte les appels, garde ou ressert les réponses."""

    def __init__(self, mode: str, cache: Path, attente: bool = True) -> None:
        self.mode, self.cache, self.attente = mode, cache, attente
        self.appels: list[dict] = []
        self._verrou = threading.Lock()
        self._en_cours = 0
        self.simultanes = 0
        self._post = None

    def installer(self) -> None:
        import httpx
        self._post = httpx.post
        httpx.post = self.post   # le code appelle `httpx.post(...)` : l'attribut du module est lu à l'appel

    def retirer(self) -> None:
        if self._post is not None:
            import httpx
            httpx.post = self._post

    @staticmethod
    def _genre(url: str) -> str:
        return "transcription" if url.endswith("/audio/transcriptions") else (
            "avis" if url.endswith("/chat/completions") else "autre")

    @staticmethod
    def _cle(url: str, kwargs: dict) -> tuple[str, dict]:
        """Empreinte de la demande (son contenu, pas son en-tête) ; les fichiers sont lus une fois."""
        h = hashlib.sha256(url.rsplit("/", 2)[-2].encode() + b"/" + url.rsplit("/", 1)[-1].encode())
        if kwargs.get("json") is not None:
            h.update(json.dumps(kwargs["json"], sort_keys=True, ensure_ascii=False).encode())
        if kwargs.get("data") is not None:
            h.update(json.dumps(kwargs["data"], sort_keys=True, ensure_ascii=False, default=str).encode())
        if kwargs.get("files"):
            lus = {}
            for champ, (nom, contenu, genre) in kwargs["files"].items():
                octets = contenu if isinstance(contenu, bytes) else contenu.read()
                h.update(champ.encode() + hashlib.sha256(octets).digest())
                lus[champ] = (nom, octets, genre)
            kwargs = {**kwargs, "files": lus}
        return h.hexdigest()[:32], kwargs

    def post(self, url: str, **kwargs):
        genre = self._genre(url)
        cle, kwargs = self._cle(url, kwargs)
        fiche = self.cache / f"{genre}-{cle}.json"
        with self._verrou:
            self._en_cours += 1
            self.simultanes = max(self.simultanes, self._en_cours)
        debut = time.perf_counter()
        try:
            if self.mode == "rejouer" and fiche.exists():
                garde = json.loads(fiche.read_text(encoding="utf-8"))
                if self.attente:
                    time.sleep(float(garde.get("secondes") or 0))
                self._noter(genre, time.perf_counter() - debut, rejoue=True, status=garde["status"])
                return _Reponse(garde["status"], garde["corps"])
            try:
                reponse = self._post(url, **kwargs)
            except Exception:
                self._noter(genre, time.perf_counter() - debut, rejoue=False, status=599)
                raise
            duree = time.perf_counter() - debut
            self._noter(genre, duree, rejoue=False, status=reponse.status_code)
            if self.mode == "enregistrer":   # jamais en rejouant : un enregistrement ne change plus
                try:
                    corps = reponse.json()
                except ValueError:
                    corps = reponse.text
                self.cache.mkdir(parents=True, exist_ok=True)
                fiche.write_text(json.dumps({"status": reponse.status_code, "secondes": round(duree, 3),
                                             "corps": corps}, ensure_ascii=False), encoding="utf-8")
            return reponse
        finally:
            with self._verrou:
                self._en_cours -= 1

    def _noter(self, genre: str, secondes: float, *, rejoue: bool, status: int) -> None:
        with self._verrou:
            self.appels.append({"genre": genre, "secondes": round(secondes, 2), "rejoue": rejoue, "status": status})

    def bilan(self) -> dict:
        par_genre: dict[str, dict] = {}
        for a in self.appels:
            g = par_genre.setdefault(a["genre"], {"appels": 0, "secondes": 0.0, "le_plus_long": 0.0, "erreurs": 0})
            g["appels"] += 1
            g["secondes"] = round(g["secondes"] + a["secondes"], 2)
            g["le_plus_long"] = max(g["le_plus_long"], a["secondes"])
            g["erreurs"] += 1 if a["status"] >= 400 else 0
        rejoues = sum(1 for a in self.appels if a["rejoue"])
        return {"mode": self.mode, "appels": len(self.appels), "rejoues": rejoues,
                "inconnus": len(self.appels) - rejoues if self.mode == "rejouer" else 0,
                "en_meme_temps": self.simultanes, "par_genre": par_genre}


# ---------------------------------------------------------------- mesure

def mesurer(video: Path, *, nom: str, passerelle: str, cache: Path, attente: bool, jeu: str, shorts: int,
            garder: bool, webcam: list[float] | None = None) -> dict:
    base = video.parent / "bases" / f"{nom}-{os.getpid()}"
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    os.environ.update(DATA_DIR=str(base / "data"), DATABASE_URL=f"sqlite:///{(base / 'profil.db').as_posix()}",
                      VOILACLIP_ENV="dev", MIN_FREE_GB="0")
    if passerelle == "aucune":
        os.environ.update(TRANSCRIBE_BACKEND="none", SEMANTIC_JUDGE="0")
    elif not (os.environ.get("OPENAI_BASE_URL") and os.environ.get("OPENAI_API_KEY")) and passerelle != "rejouer":
        raise SystemExit("passerelle : OPENAI_BASE_URL et OPENAI_API_KEY manquent (set -a; . ~/.vc-essai.env; set +a)")
    elif passerelle == "rejouer":
        # Rejouer n'a pas besoin d'une vraie clé : une demande inconnue échouera, et se verra dans le bilan.
        os.environ.setdefault("OPENAI_BASE_URL", "http://passerelle.invalid/v1")
        os.environ.setdefault("OPENAI_API_KEY", "rejouer")

    from voilaclip import config, db, pipeline, services
    from voilaclip.models import Account, Moment, Source
    config.reload_settings()
    db.reset_engine()
    db.init_db()
    if passerelle == "enregistrer" and cache.exists():
        shutil.rmtree(cache)   # un enregistrement est celui d'UNE analyse : jamais un mélange de deux
    relais = Passerelle(passerelle, cache, attente)
    if passerelle != "aucune":
        relais.installer()
    from voilaclip.media import vision
    chercher_la_webcam = vision.find_webcam
    if webcam:
        # Webcam posée d'office (la vidéo d'essai n'en a pas) : la lecture du visage tourne sur cette zone.
        x, y, w, h = webcam
        vision.find_webcam = lambda path, info, samples=16: {
            "box": [x, y, w, h], "face": [x + w * 0.35, y + h * 0.25, w * 0.3, h * 0.4], "confidence": 0.9,
            "fullcam": False}
    try:
        with db.session() as s:
            compte = services.login_user(s, email="profil@example.com", name="Profil").account_id
            if shorts:
                account = s.get(Account, compte)
                account.settings = {**(account.settings or {}), "shorts_per_video": shorts}
            source_id = services.create_local_source(s, compte, video, game=jeu, link=True).id
        charge0 = os.getloadavg()[0] if hasattr(os, "getloadavg") else None
        cpu0, t0 = os.times(), time.perf_counter()
        pipeline.ingest({"source_id": source_id})
        t1 = time.perf_counter()
        pipeline.analyze({"source_id": source_id})
        t2, cpu1 = time.perf_counter(), os.times()
        with db.session() as s:
            src = s.get(Source, source_id)
            analyse = dict(src.analysis or {})
            moments = [{
                "debut": round(m.start, 2), "fin": round(m.end, 2), "pic": round(m.peak, 2),
                "etiquettes": list(m.labels or []), "score": round(m.score, 3), "rang": m.rank,
                "origine": m.origin, "classe": m.classe, "emotion": m.emotion, "potentiel": m.potentiel,
                "mots": len(m.transcript or []), "signaux": m.signals,
                "voix": ((m.avis or {}).get("voix") or {}).get("intensite"),
                "visage": (m.avis or {}).get("visage"),
            } for m in s.query(Moment).filter(Moment.source_id == source_id).order_by(Moment.peak).all()]
            resultat = {
                "nom": nom, "video": video.name, "duree_video": round(src.duration, 1),
                "image": f"{src.width}x{src.height} à {round(src.fps, 2)} images/s",
                "erreur": src.error, "etat": src.status,
                "secondes": {"ingest": round(t1 - t0, 1), "analyse": round(t2 - t1, 1),
                             "analyse_notee": analyse.get("seconds")},
                "etapes": analyse.get("etapes") or {},
                "etapes_detail": analyse.get("etapes_detail") or {},
                "parallele": analyse.get("parallele") or {"local": 1, "passerelle": 1},
                # Charge de la machine juste avant et juste après : au-delà de ~0,5 avant, d'autres travaux
                # tournaient en même temps et la mesure est à refaire.
                "charge": [round(charge0, 2) if charge0 is not None else None,
                           round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None],
                "calcul": {"processus": round(cpu1.user + cpu1.system - cpu0.user - cpu0.system, 1),
                           "enfants": round(cpu1.children_user + cpu1.children_system
                                            - cpu0.children_user - cpu0.children_system, 1)},
                "passerelle": relais.bilan(),
                "analyse": {k: analyse.get(k) for k in ("webcam", "ocr_calls", "sample_fps", "transcription",
                                                        "candidates", "kept", "median_db", "visage",
                                                        "compilations", "image_figee", "coupes")},
                "evenements": analyse.get("events") or [],
                "courbe": analyse.get("curve") or [],
                "moments": moments,
            }
    finally:
        vision.find_webcam = chercher_la_webcam
        relais.retirer()
        db.reset_engine()
        if not garder:
            shutil.rmtree(base, ignore_errors=True)
    SORTIES.mkdir(parents=True, exist_ok=True)
    (SORTIES / f"{nom}.json").write_text(json.dumps(resultat, ensure_ascii=False, indent=1), encoding="utf-8")
    return resultat


# ---------------------------------------------------------------- affichage et comparaison

def afficher(r: dict) -> None:
    print(f"== {r['nom']} : {r['video']} ({r['duree_video']} s, {r['image']})")
    print(f"analyse : {r['secondes']['analyse']} s (ingest {r['secondes']['ingest']} s) ; calcul : "
          f"{r['calcul']['processus']} s dans le processus, {r['calcul']['enfants']} s dans ffmpeg")
    para = r.get("parallele") or {}
    print(f"en même temps : {para.get('local', 1)} calcul(s) local(aux), {para.get('passerelle', 1)} appel(s) à la "
          f"passerelle ; charge de la machine avant → après : {r.get('charge')}")
    print("phases (elles se suivent) :")
    for nom, duree in r["etapes"].items():
        print(f"  {nom:<22}{duree:>9.1f} s")
    if r.get("etapes_detail"):
        print("détails (durées cumulées, dans tous les fils) :")
        for nom, duree in r["etapes_detail"].items():
            print(f"  {nom:<22}{duree:>9.1f} s")
    p = r["passerelle"]
    print(f"passerelle ({p['mode']}) : {p['appels']} appels, {p['rejoues']} resservis, {p['inconnus']} inconnus, "
          f"{p['en_meme_temps']} en même temps au plus")
    for genre, g in p["par_genre"].items():
        print(f"  {genre:<16}{g['appels']:>3} appels {g['secondes']:>8.1f} s (le plus long {g['le_plus_long']} s, "
              f"{g['erreurs']} en erreur)")
    a = r["analyse"]
    print(f"candidats : {a['candidates']} ; gardés : {a['kept']} ; lectures de texte à l'écran : {a['ocr_calls']} ; "
          f"visages lus : {(a['visage'] or {}).get('images')} ; transcription : {a['transcription']}")
    for m in r["moments"]:
        print(f"  {m['debut']:>8.2f} → {m['fin']:>8.2f}  pic {m['pic']:>8.2f}  score {m['score']:.3f}  "
              f"{','.join(m['etiquettes'])}  [{m['classe']}, {m['emotion']}, {m['potentiel']}]")


def comparer(reference: dict, autre: dict) -> list[str]:
    """Écarts entre deux profils ; liste vide : l'analyse a trouvé la même chose."""
    ecarts: list[str] = []
    a, b = reference["moments"], autre["moments"]
    if len(a) != len(b):
        ecarts.append(f"{len(a)} moments dans « {reference['nom']} », {len(b)} dans « {autre['nom']} »")
    restants = list(b)
    for m in a:
        proche = min(restants, key=lambda x: abs(x["pic"] - m["pic"]), default=None)
        if proche is None or abs(proche["pic"] - m["pic"]) > TOLERANCE_BORNES:
            ecarts.append(f"moment au pic {m['pic']} : absent")
            continue
        restants.remove(proche)
        for cle in ("debut", "fin"):
            if abs(proche[cle] - m[cle]) > TOLERANCE_BORNES:
                ecarts.append(f"moment au pic {m['pic']} : {cle} {m[cle]} → {proche[cle]}")
        if proche["etiquettes"] != m["etiquettes"]:
            ecarts.append(f"moment au pic {m['pic']} : étiquettes {m['etiquettes']} → {proche['etiquettes']}")
        if abs(proche["score"] - m["score"]) > TOLERANCE_SCORE:
            ecarts.append(f"moment au pic {m['pic']} : score {m['score']} → {proche['score']}")
        for cle in ("rang", "origine", "classe", "emotion", "potentiel", "visage"):
            if proche.get(cle) != m.get(cle):
                ecarts.append(f"moment au pic {m['pic']} : {cle} {m.get(cle)} → {proche.get(cle)}")
    for m in restants:
        ecarts.append(f"moment au pic {m['pic']} : en trop")
    ca, cb = reference.get("courbe") or [], autre.get("courbe") or []
    if len(ca) != len(cb):
        ecarts.append(f"courbe du score : {len(ca)} points → {len(cb)}")
    elif ca:
        pire = max(abs(x - y) for x, y in zip(ca, cb))
        if pire > TOLERANCE_SCORE:
            ecarts.append(f"courbe du score : écart de {pire:.3f}")
    ea = [(e["kind"], round(e["t"]), e.get("how")) for e in reference.get("evenements") or []]
    eb = [(e["kind"], round(e["t"]), e.get("how")) for e in autre.get("evenements") or []]
    if ea != eb:
        ecarts.append(f"événements : {len(ea)} → {len(eb)} ({sorted(set(ea) ^ set(eb))[:6]})")
    for cle in ("webcam", "candidates", "kept", "visage", "transcription", "compilations"):
        if reference["analyse"].get(cle) != autre["analyse"].get(cle):
            ecarts.append(f"{cle} : {reference['analyse'].get(cle)} → {autre['analyse'].get(cle)}")
    return ecarts


def details(reference: dict, autre: dict) -> str:
    """Le plus grand écart mesuré, même sous les tolérances (pour le compte rendu)."""
    pires = {"pic": 0.0, "debut": 0.0, "fin": 0.0, "score": 0.0}
    for m, n in zip(reference["moments"], autre["moments"]):
        for cle, pire in pires.items():
            pires[cle] = max(pire, abs(m[cle] - n[cle]))
    ca, cb = reference.get("courbe") or [], autre.get("courbe") or []
    courbe = max((abs(x - y) for x, y in zip(ca, cb)), default=0.0)
    return (f"plus grands écarts : pic {pires['pic']:.2f} s, début {pires['debut']:.2f} s, fin {pires['fin']:.2f} s, "
            f"score {pires['score']:.3f}, courbe {courbe:.3f}")


def charger(nom: str) -> dict:
    chemin = Path(nom) if nom.endswith(".json") else SORTIES / f"{nom}.json"
    return json.loads(chemin.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("video", nargs="?", help="fichier vidéo à analyser")
    ap.add_argument("--nom", default="profil", help="nom du profil : data/profil/<nom>.json")
    ap.add_argument("--passerelle", choices=("reel", "enregistrer", "rejouer", "aucune"), default="reel")
    ap.add_argument("--reponses", default="", help="rejouer : nom du profil enregistré dont on ressert les réponses")
    ap.add_argument("--sans-attente", action="store_true", help="rejouer sans attendre la durée d'origine")
    ap.add_argument("--jeu", default="generic")
    ap.add_argument("--shorts", type=int, default=0, help="nombre de shorts voulus (0 : selon la durée)")
    ap.add_argument("--garder", action="store_true", help="ne pas effacer la base jetable")
    ap.add_argument("--webcam", default="", help="zone de webcam posée d'office : x,y,l,h en fractions de l'image")
    ap.add_argument("--comparer", default="", help="profil de référence à comparer")
    ap.add_argument("--avec", default="", help="profil comparé (sans vidéo : comparaison seule)")
    args = ap.parse_args()

    if args.video:
        video = Path(args.video).resolve()
        if not video.is_file():
            raise SystemExit(f"vidéo introuvable : {video}")
        if args.passerelle == "rejouer" and not args.reponses:
            ap.error("--passerelle rejouer demande --reponses NOM (le profil enregistré)")
        cache = video.parent / "passerelle" / (args.reponses if args.passerelle == "rejouer" else args.nom)
        resultat = mesurer(video, nom=args.nom, passerelle=args.passerelle, cache=cache,
                           attente=not args.sans_attente, jeu=args.jeu, shorts=args.shorts, garder=args.garder,
                           webcam=[float(v) for v in args.webcam.split(",")] if args.webcam else None)
        afficher(resultat)
    elif args.comparer and args.avec:
        resultat = charger(args.avec)
    else:
        ap.error("donne une vidéo, ou --comparer REF --avec AUTRE")
    if args.comparer:
        reference = charger(args.comparer)
        ecarts = comparer(reference, resultat)
        print(f"== comparaison « {reference['nom']} » → « {resultat['nom']} » : "
              f"{reference['secondes']['analyse']} s → {resultat['secondes']['analyse']} s")
        print(details(reference, resultat))
        if ecarts:
            print(f"{len(ecarts)} ÉCART(S) :")
            for e in ecarts:
                print("  - " + e)
            return 1
        print(f"AUCUN ÉCART : {len(resultat['moments'])} moments identiques (bornes à {TOLERANCE_BORNES} s, "
              f"scores à {TOLERANCE_SCORE}, mêmes étiquettes, même courbe)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
