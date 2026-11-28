"""Migration de l'existant : range dans le stockage objet les fichiers durables déjà sur le disque.

    python -m scripts.vers_stockage                       # essai à blanc (défaut) : dit ce qui partirait, n'envoie rien
    python -m scripts.vers_stockage --appliquer           # envoie, à 20 Mo/s au plus
    python -m scripts.vers_stockage --appliquer --debit 50 --compte <identifiant>
    python -m scripts.vers_stockage --rapatrier [--appliquer]   # retour arrière : ramène sur le disque ce qui n'y est plus
                                                                # (refusé, code 1, si le disque ne peut pas tout garder)
    python -m scripts.vers_stockage --orphelins [--appliquer]   # efface les objets que la base dit supprimés

Lit la configuration de l'application (S3_ENDPOINT, S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY, DATA_DIR ; STOCKAGE n'a
pas besoin d'être déjà sur « objet » : on migre AVANT de basculer). Fichiers durables : tout ce qui est sous
`DATA_DIR/comptes/` sauf les fichiers de travail (`…/w/…`), les fichiers provisoires (envoi, téléchargement en
cours) et les vidéos dont l'envoi par le streamer n'est pas fini. Chaque fichier va à la clé de son chemin relatif
(celle que la base garde déjà).

- Reprise : un fichier déjà rangé à la même taille et à la même date est sauté ; relancer reprend où l'on en était.
- Vérification : la taille de chaque objet est relue après l'envoi.
- Débit borné (`--debit`, en Mo/s) : le disque et le réseau du serveur restent à l'application.
- Rien n'est supprimé du disque. Journal lisible, sans aucune clé ni adresse signée.
- Stockage injoignable : arrêt après ERREURS_D_AFFILEE erreurs de suite (relancer plus tard : reprise).
- Code de sortie : 0 si tout est rangé (ou rangeable, à blanc), 1 s'il reste des fichiers non rangés.
- Orphelins (`--orphelins`) : entre la migration et la bascule, l'application tourne encore en « local » ; ses
  suppressions (purge RGPD, vidéo retirée, doublon écarté, espace supprimé, short remplacé) n'effacent que le disque.
  Les objets déjà rangés de ces fichiers resteraient sans fin dans le bucket : ce passage les efface, d'après la BASE
  seulement (jamais d'après le disque, qui n'est qu'un cache en « objet »), jamais un objet de moins de
  `ORPHELIN_HEURES` (écriture en cours), jamais une clé qu'il ne sait pas lire. À blanc sans `--appliquer`.

Sans terminal dans le conteneur, les mêmes opérations se lancent en tâches de fond par l'API d'administration
(`voilaclip/migration.py`, qui réemploie les fonctions de ce script : `fichiers_durables`, `envois_en_cours`,
`deja_range`, `envoyer_un`, `main`).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ERREURS_D_AFFILEE = 5
ORPHELIN_HEURES = 1
_IDENTIFIANT = re.compile(r"[0-9a-f]{32}")


def _go(octets: float) -> str:
    return f"{octets / 1024 ** 3:.2f} Go"


def _mo(octets: float) -> str:
    return f"{octets / 1024 ** 2:.1f} Mo"


def fichiers_durables(racine: Path, envois_en_cours: set[str], compte: str = "") -> list[tuple[Path, str, int]]:
    """(chemin, clé, taille) des fichiers à ranger, les plus petits d'abord (miniatures et shorts tout de suite)."""
    from voilaclip import storage
    base = racine.resolve()
    dossier = base / "comptes" / compte if compte else base / "comptes"
    rendus = []
    if not dossier.is_dir():
        return rendus
    for chemin in dossier.rglob("*"):
        if chemin.is_symlink() or not chemin.is_file():
            continue
        cle = chemin.relative_to(base).as_posix()
        if storage._travail(cle) or storage._provisoire(cle):
            continue
        parts = cle.split("/")
        if len(parts) >= 4 and f"{parts[1]}/{parts[2]}" in envois_en_cours and parts[3].startswith("source"):
            continue        # envoi du streamer pas fini : la vidéo sera rangée par sa récupération
        try:
            rendus.append((chemin, cle, chemin.stat().st_size))
        except OSError:     # supprimé pendant la liste (purge, short retiré) : plus rien à ranger
            continue
    return sorted(rendus, key=lambda r: (r[2], r[1]))


class BaseIllisible(Exception):
    """La base ne répond pas : on ne range rien de douteux (un envoi du streamer pourrait être en cours)."""


def envois_en_cours() -> set[str]:
    """`<compte>/<vidéo>` des envois en cours (statut « uploading ») ; `BaseIllisible` sans base lisible."""
    from sqlalchemy import select

    from voilaclip import db
    from voilaclip.models import Source
    try:
        with db.session() as s:
            return {f"{a}/{i}" for a, i in s.execute(select(Source.account_id, Source.id)
                                                     .where(Source.status == "uploading"))}
    except Exception as exc:  # noqa: BLE001 — sans base lisible, on ne range rien de douteux : on s'arrête
        raise BaseIllisible(f"base illisible ({type(exc).__name__}) : migration arrêtée") from None


def envois_inacheves() -> set[str]:
    """Comme `envois_en_cours`, pour la ligne de commande : sans base lisible, le script s'arrête."""
    try:
        return envois_en_cours()
    except BaseIllisible as exc:
        raise SystemExit(str(exc)) from None


def manquants(s) -> list[str]:
    """Variables du stockage objet qui manquent à la configuration `s` (vide : configuré)."""
    return [n for n, v in (("S3_ENDPOINT", s.s3_endpoint), ("S3_BUCKET", s.s3_bucket),
                           ("S3_ACCESS_KEY", s.s3_access_key), ("S3_SECRET_KEY", s.s3_secret_key)) if not v]


def deja_range(tete: dict | None, taille: int, mtime: str) -> bool:
    """L'objet lu (`objets.tete`) est-il ce fichier : même taille ET même date de modification (métadonnée) ?"""
    return tete is not None and tete["taille"] == taille and (tete.get("meta") or {}).get("mtime-ns") == mtime


def envoyer_un(objets, chemin: Path, cle: str, mtime: str, debit: int | None) -> int:
    """Range le fichier à sa clé, avec sa date de modification (ce que `storage.sur` relit), au débit `debit`
    (octets par seconde) au plus ; taille relue après l'envoi (`Objets.envoyer`), rendue. `Indisponible` sinon."""
    from voilaclip.objets import type_de
    return objets.envoyer(chemin, cle, meta={"mtime-ns": mtime}, type_contenu=type_de(chemin), max_bandwidth=debit)


def place_pour_rapatrier(octets: int, racine: Path) -> str:
    """« » si le disque peut recevoir `octets` de plus et les GARDER ; sinon ce qui manque, dit en clair.

    - Le disque garde au moins MIN_FREE_GB de libre (au-dessous, l'application refuse toute nouvelle vidéo).
    - Rangement « objet » encore en service (retour arrière commencé avant de repasser en « local ») : l'entretien
      du cache (chaque heure, et avant chaque rapatriement) retirerait aussitôt ce qui est ramené dès que le cache
      dépasse CACHE_MAX_GO, ou que la place libre passe sous MIN_FREE_GB + la marge du cache. Il faut donc d'abord
      poser un CACHE_MAX_GO assez grand (relecture de la fusion, 16/11 : sans cela, le retour arrière ramenait des
      fichiers que l'application retirait dans l'heure)."""
    import shutil

    from voilaclip import config, storage
    s = config.settings
    try:
        libre = shutil.disk_usage(racine).free
    except OSError:
        return "place libre du disque illisible"
    marge = storage.MARGE_GO if s.stockage == "objet" and s.min_free_gb > 0 else 0
    garde = (s.min_free_gb + marge) * 1024 ** 3
    manques = []
    if libre - octets < garde:
        manques.append(f"il faut {_go(octets + garde)} libres ({_go(octets)} à ramener + {_go(garde)} à garder "
                       f"libres), le disque en a {_go(libre)}")
    if s.stockage == "objet":
        cache = storage.taille_cache()
        limite = int(s.cache_max_go * 1024 ** 3)
        if cache + octets > limite:
            besoin = int((cache + octets) / 1024 ** 3) + 1
            manques.append(f"rangement « objet » encore en service : poser d'abord CACHE_MAX_GO={besoin} au moins "
                           f"(aujourd'hui {s.cache_max_go:g}, cache {_go(cache)}), sinon l'entretien du cache retire "
                           "ce qui est ramené")
    return " ; ".join(manques)


PASSE_FINIE = 3     # code de `rapatrier` (et de `main`) : passage borné dans le temps fini, il reste des fichiers


def _a_ramener(objets, cle: str, taille: int, chemin: Path) -> str:
    """« » si l'objet est à ramener sur le disque ; sinon pourquoi pas : « présent » (même taille), « plus récent »
    (le fichier du disque a une autre taille et n'est pas plus ancien que l'objet : short remonté depuis, ou objet
    rangé pendant que le fichier s'écrivait). Un fichier du disque n'est JAMAIS écrasé par une version plus ancienne
    (relecture du 16/11 : toute autre taille était « à ramener », le short remonté repartait en arrière)."""
    try:
        st = chemin.stat()
    except FileNotFoundError:
        return ""
    if st.st_size == taille:
        return "présent"
    mtime = str(((objets.tete(cle) or {}).get("meta") or {}).get("mtime-ns") or "")
    return "" if mtime.isdigit() and int(mtime) > st.st_mtime_ns else "plus récent"


def rapatrier(objets, racine: Path, args, *, jusqua: float | None = None, interrompre=None) -> int:
    """Retour arrière vers le rangement « local » : chaque objet de `comptes/` absent du disque (ou plus récent que
    le fichier du disque, voir `_a_ramener`) y est ramené, à sa place, avec sa date d'origine. À blanc sans
    `--appliquer`. Ne supprime rien. Place vérifiée d'abord (`place_pour_rapatrier`) : rien n'est ramené si le
    disque ne peut pas tout garder.
    `jusqua` (instant de `time.monotonic`, tâche de fond par passes) : aucun nouveau fichier n'est commencé après ;
    `interrompre` (fonction, même usage) : vraie quand la passe doit s'arrêter avant le fichier suivant (arrêt
    demandé, tâche courte en attente) ; code PASSE_FINIE s'il en reste (le passage suivant reprend : ce qui est
    déjà ramené est sur le disque)."""
    import os

    from voilaclip.objets import Indisponible
    base = racine.resolve()
    prefixe = f"comptes/{args.compte}/" if args.compte else "comptes/"
    manquants, gardes, presents, erreurs, octets = [], [], 0, 0, 0
    for cle, taille in objets.lister(prefixe):
        chemin = (base / cle).resolve()
        if base not in chemin.parents:
            continue
        raison = _a_ramener(objets, cle, taille, chemin)
        if raison == "présent":
            presents += 1
        elif raison:
            gardes.append(cle)
        else:
            manquants.append((cle, taille, chemin))
            octets += taille
    print(f"{'RETOUR' if args.appliquer else 'RETOUR À BLANC'} : {presents} fichier(s) déjà sur le disque, "
          f"{len(manquants)} à ramener ({_go(octets)})"
          + (f" ; {len(gardes)} gardé(s) : le fichier du disque est plus récent que l'objet rangé" if gardes else ""),
          flush=True)
    for cle in gardes[:20]:
        print(f"gardé    {cle} (plus récent sur le disque)", flush=True)
    manque = place_pour_rapatrier(octets, racine) if manquants else ""
    if manque:
        print(f"PLACE INSUFFISANTE : {manque}. Rien n'est ramené.", flush=True)
        return 1
    ramenes = apparus = 0
    for n, (cle, taille, chemin) in enumerate(manquants):
        if not args.appliquer:
            print(f"à ramener {cle} ({_mo(taille)})", flush=True)
            continue
        if ramenes and ((jusqua is not None and time.monotonic() >= jusqua) or (interrompre and interrompre())):
            reste = manquants[n:]
            print(f"PASSE FINIE : {ramenes} ramené(s), {erreurs} erreur(s) ; {len(reste)} fichier(s) encore à ramener "
                  f"({_go(sum(t for _, t, _ in reste))}) au passage suivant.", flush=True)
            return 1 if erreurs else PASSE_FINIE
        try:
            if _a_ramener(objets, cle, taille, chemin):      # écrit sur le disque depuis la liste : jamais écrasé
                apparus += 1
                print(f"apparu   {cle} : écrit sur le disque depuis la liste, laissé tel quel", flush=True)
                continue
            tete = objets.tete(cle) or {}
            # Reçu à côté, mis en place d'un coup après un dernier contrôle : un fichier écrit sur le disque PENDANT
            # la réception (short remonté) n'est pas écrasé par l'objet plus ancien.
            provisoire = chemin.with_name(f"{chemin.name}.{os.getpid()}-{time.time_ns()}.dl")
            try:
                objets.recevoir(cle, provisoire, attendu=taille)
                mtime = (tete.get("meta") or {}).get("mtime-ns")
                if mtime:   # date de modification d'origine ; usage : maintenant (le cache retire d'abord les anciens)
                    os.utime(provisoire, ns=(time.time_ns(), int(mtime)))
                if _a_ramener(objets, cle, taille, chemin):
                    apparus += 1
                    print(f"apparu   {cle} : écrit sur le disque pendant la réception, laissé tel quel", flush=True)
                    continue
                os.replace(provisoire, chemin)
            finally:
                provisoire.unlink(missing_ok=True)
            ramenes += 1
            print(f"ramené   {cle} ({_mo(taille)})", flush=True)
        except (Indisponible, OSError, ValueError) as exc:
            erreurs += 1
            print(f"ERREUR   {cle} : {exc}", flush=True)
    print(f"FIN : {ramenes} ramené(s), {erreurs} erreur(s)"
          + (f", {apparus} écrit(s) sur le disque entre-temps (laissés)" if apparus else "") + ".", flush=True)
    return 0 if erreurs == 0 and (ramenes + apparus == len(manquants) or not args.appliquer) else 1


def raison_d_orphelin(cle: str, comptes: set[str], sources: dict[str, tuple[str, bool]], shorts: set[str],
                      medias: set[str] | None = None) -> str:
    """Pourquoi l'objet `cle` n'a plus lieu d'être d'après la base, ou « » (gardé : tout ce qui n'est pas prouvé).
    `sources` : identifiant → (espace, purgée). `medias` : chemins des médias de bibliothèque encore utilisables
    (ni supprimés, ni retirés) ; None : inconnus, aucun objet de bibliothèque n'est alors touché."""
    parts = cle.split("/")
    if len(parts) < 3 or parts[0] != "comptes" or not _IDENTIFIANT.fullmatch(parts[1]):
        return ""
    if parts[1] not in comptes:
        return "espace supprimé"
    if parts[2] == "bibliotheque":
        # Bibliothèque du streamer (voilaclip/bibliotheque.py) : un média supprimé par lui ou retiré par
        # l'administration n'a plus de fichier ; son objet ne doit pas rester (stockage injoignable ce jour-là).
        return ("média supprimé ou retiré de la bibliothèque"
                if medias is not None and len(parts) == 4 and cle not in medias else "")
    if len(parts) < 4 or not _IDENTIFIANT.fullmatch(parts[2]):
        return ""
    ligne = sources.get(parts[2])
    if ligne is None or ligne[0] != parts[1]:
        return "vidéo retirée ou déplacée"
    if parts[3] == "shorts":
        ident = parts[4][:32] if len(parts) == 5 else ""
        return "short supprimé" if _IDENTIFIANT.fullmatch(ident) and ident not in shorts else ""
    return "vidéo d'origine purgée" if ligne[1] else ""


def orphelins(objets, args) -> int:
    """Efface (avec `--appliquer`) les objets sous `comptes/` que la base dit supprimés ; à blanc, les nomme."""
    from sqlalchemy import select

    from voilaclip import db
    from voilaclip.models import Account, Short, Source
    from voilaclip.objets import Indisponible
    try:
        with db.session() as s:
            comptes = set(s.scalars(select(Account.id)))
            sources = {i: (a, p is not None) for i, a, p in s.execute(select(Source.id, Source.account_id,
                                                                              Source.purged_at))}
            shorts = set(s.scalars(select(Short.id)))
            from voilaclip.models_creatif import MediaPerso
            medias = set(s.scalars(select(MediaPerso.path).where(MediaPerso.retire_at.is_(None))))
    except Exception as exc:  # noqa: BLE001 — sans base lisible, rien n'est effacé
        raise SystemExit(f"base illisible ({type(exc).__name__}) : rien n'est effacé") from None
    prefixe = f"comptes/{args.compte}/" if args.compte else "comptes/"
    limite = datetime.now(UTC) - timedelta(hours=ORPHELIN_HEURES)
    vus, trouves, recents = 0, [], 0
    try:
        for cle, taille in objets.lister(prefixe):
            vus += 1
            raison = raison_d_orphelin(cle, comptes, sources, shorts, medias)
            if not raison:
                continue
            modifie = (objets.tete(cle) or {}).get("modifie")
            if modifie is None or (modifie if modifie.tzinfo else modifie.replace(tzinfo=UTC)) > limite:
                recents += 1         # écrit il y a moins d'une heure (ou disparu entre-temps) : pas touché
                continue
            trouves.append((cle, taille, raison))
    except Indisponible as exc:
        print(f"ARRÊT : le stockage ne répond pas ({exc}) ; rien n'a été effacé.", flush=True)
        return 1
    octets = sum(t for _, t, _ in trouves)
    par_raison: dict[str, int] = {}
    for _, _, raison in trouves:
        par_raison[raison] = par_raison.get(raison, 0) + 1
    # Le détail fichier par fichier n'arrive au journal qu'en partie (tâche de fond) : les raisons y sont comptées.
    print(f"{'ORPHELINS' if args.appliquer else 'ORPHELINS À BLANC'} : {vus} objet(s) lu(s), {len(trouves)} orphelin(s) "
          f"({_go(octets)}), {recents} récent(s) laissé(s)"
          + (" ; " + ", ".join(f"{r} : {n}" for r, n in sorted(par_raison.items(), key=lambda x: -x[1]))
             if par_raison else ""), flush=True)
    for cle, taille, raison in trouves:
        print(f"{'efface ' if args.appliquer else 'orphelin'} {cle} ({_mo(taille)}, {raison})", flush=True)
    if not args.appliquer or not trouves:
        return 0
    try:
        n = objets.supprimer_cles([cle for cle, _, _ in trouves])
    except Indisponible as exc:
        print(f"ERREUR : {exc} ; relancer (reprise : ce qui est déjà effacé n'est plus listé).", flush=True)
        return 1
    print(f"FIN : {n} objet(s) orphelin(s) effacé(s) ({_go(octets)}).", flush=True)
    return 0


def main(argv: list[str] | None = None, *, objets=None, jusqua: float | None = None, interrompre=None) -> int:
    """La ligne de commande. `objets` (tâche de fond : le client du processus, `storage.objets()`), `jusqua` et
    `interrompre` (rapatriement par passes, voir `rapatrier`) ne servent qu'aux appels depuis `voilaclip/migration.py`."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--appliquer", action="store_true", help="envoyer pour de bon (sinon : essai à blanc)")
    ap.add_argument("--debit", type=float, default=20.0, help="débit d'envoi au plus, en Mo/s (défaut 20)")
    ap.add_argument("--compte", default="", help="un seul espace (identifiant)")
    ap.add_argument("--max", type=int, default=0, help="au plus N fichiers envoyés lors de ce passage (0 : tous)")
    ap.add_argument("--rapatrier", action="store_true",
                    help="sens inverse (retour arrière) : ramener sur le disque les fichiers rangés qui n'y sont plus")
    ap.add_argument("--orphelins", action="store_true",
                    help="effacer du stockage les objets que la base dit supprimés (suppressions faites en « local »)")
    args = ap.parse_args(argv)

    from voilaclip import config
    from voilaclip.objets import Indisponible, Objets
    s = config.settings
    manque = manquants(s)
    if manque:
        print(f"stockage objet non configuré : {', '.join(manque)} manquant(s)")
        return 2
    objets = objets if objets is not None else Objets.depuis_reglages(s)
    debit = max(1, int(args.debit * 1024 ** 2))
    if args.rapatrier:
        return rapatrier(objets, s.data_dir, args, jusqua=jusqua, interrompre=interrompre)
    if args.orphelins:
        return orphelins(objets, args)
    liste = fichiers_durables(s.data_dir, envois_inacheves(), args.compte)
    total = sum(t for _, _, t in liste)
    print(f"{'ESSAI À BLANC' if not args.appliquer else 'MIGRATION'} : {len(liste)} fichier(s) durable(s), "
          f"{_go(total)}, sous {s.data_dir / 'comptes'} (rangement en service : {s.stockage})", flush=True)

    deja = envoyes = erreurs = de_suite = 0
    octets_deja = octets_envoyes = octets_restants = 0
    debut = time.monotonic()
    for n, (chemin, cle, taille) in enumerate(liste):
        if de_suite >= ERREURS_D_AFFILEE:
            reste = liste[n:]
            octets_restants += sum(t for _, _, t in reste)
            print(f"ARRÊT : {de_suite} erreurs de suite, le stockage ne répond pas ; {len(reste)} fichier(s) non "
                  "essayé(s). Relancer plus tard : la migration reprend où elle en est.", flush=True)
            break
        try:
            tete = objets.tete(cle)
        except Indisponible as exc:
            print(f"ERREUR   {cle} : {exc}", flush=True)
            erreurs += 1
            de_suite += 1
            octets_restants += taille
            continue
        de_suite = 0
        try:
            mtime = str(chemin.stat().st_mtime_ns)
        except OSError:      # disparu depuis la liste (fichier provisoire renommé…) : rien à ranger
            continue
        if deja_range(tete, taille, mtime):
            deja += 1
            octets_deja += taille
            continue
        if not args.appliquer or (args.max and envoyes >= args.max):
            print(f"à ranger {cle} ({_mo(taille)})", flush=True)
            octets_restants += taille
            continue
        t0 = time.monotonic()
        try:
            envoyer_un(objets, chemin, cle, mtime, debit)
        except (Indisponible, OSError) as exc:
            print(f"ERREUR   {cle} : {exc}", flush=True)
            erreurs += 1
            de_suite += 1
            octets_restants += taille
            continue
        de_suite = 0
        duree = max(0.001, time.monotonic() - t0)
        envoyes += 1
        octets_envoyes += taille
        print(f"rangé    {cle} ({_mo(taille)} en {duree:.1f} s, {_mo(taille / duree)}/s)", flush=True)

    duree = time.monotonic() - debut
    print(f"FIN : {deja} déjà rangé(s) ({_go(octets_deja)}), {envoyes} envoyé(s) ({_go(octets_envoyes)} en "
          f"{duree:.0f} s), {erreurs} erreur(s) ; reste à ranger : {_go(octets_restants)}. Rien n'a été supprimé "
          "du disque.", flush=True)
    return 0 if octets_restants == 0 or (not args.appliquer and erreurs == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
