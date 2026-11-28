#!/usr/bin/env python3
"""garde.py — la garde de la machine de calcul. Tourne sur le SERVEUR DE L'APPLICATION, chaque minute (minuterie
systemd voilaclip-calcul-garde, unité durcie : utilisateur éphémère, réglages passés en « credential »). Python
seul, aucune dépendance. Mode d'emploi : infra/calcul/README.md.

À chaque passage :
1. lit l'état de la machine chez le fournisseur (« running », « stopped », « stopped in place »…) et VÉRIFIE que le
   serveur lu est bien la machine de calcul (nom ET étiquette attendus) — sinon elle n'agit jamais ;
2. le rapporte à l'application (POST /api/admin/calcul), qui DÉCIDE (voilaclip/calcul.py) : allumer, éteindre, rien.
   Une lecture refusée chez le fournisseur est rapportée aussi (« illisible », avec son code) : le site prévient les
   administrateurs si cela dure ;
3. exécute l'ordre chez le fournisseur.

Filet de sécurité : si l'application ne répond plus (ou répond autre chose qu'un ordre) depuis `SANS_REPONSE_MAX`
secondes et que la machine est allumée, la garde l'éteint (une machine allumée sans personne pour décider coûte pour
rien). Une seule garde à la fois (verrou) : deux passages ne se chevauchent jamais.

Deux interrupteurs sur le serveur de l'application, sans redéploiement (README) :
- `ARRET` présent : arrêt d'urgence — la machine est éteinte si elle est allumée, jamais rallumée ;
- `MAINTENANCE` contenant une heure de fin (ISO 8601, au plus `MAINTENANCE_MAX` plus tard) : jusque-là, la garde
  rapporte (les heures restent comptées) mais ne touche pas à la machine ; ensuite elle reprend.

Réglages : /etc/voilaclip/garde.env (root, 600 ; passé à l'unité comme « credential »), des lignes CLÉ=valeur, sans
guillemets ni « export » :
  SCW_SECRET_KEY   clé de l'application IAM « voilaclip-calcul-garde », dont la politique est bornée au projet
                   Scaleway de VoilaClip (où la machine de calcul est le seul serveur) ;
  SCW_ZONE, SCW_SERVER_ID   la machine de calcul ;
  SCW_SERVER_NAME  son nom attendu (défaut voilaclip-calcul) ; elle doit aussi porter l'étiquette « calcul » ;
  APP_URL, CALCUL_GARDE_TOKEN   l'application et la clé propre à la garde (elle n'ouvre que /api/admin/calcul).
Rien de ces valeurs n'est affiché ni journalisé.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

REGLAGES = Path("/etc/voilaclip/garde.env")
ETAT = Path(os.environ.get("STATE_DIRECTORY") or "/var/lib/voilaclip-calcul-garde")
TEMOIN = ETAT / "temoin.json"            # dernier passage où l'application a répondu (survit au redémarrage)
VERROU = ETAT / "verrou"
ARRET = Path("/etc/voilaclip-calcul/arret")          # interrupteurs : dossier 755, fichiers 644 (lisibles par la garde)
MAINTENANCE = Path("/etc/voilaclip-calcul/maintenance")
MAINTENANCE_MAX = 12 * 3600
SANS_REPONSE_MAX = 15 * 60
ACTIONS = {"allumer": "poweron", "eteindre": "poweroff"}
ALLUMEE = ("running", "starting", "stopped in place")
ETIQUETTE = "calcul"
OBLIGATOIRES = ("SCW_SECRET_KEY", "SCW_ZONE", "SCW_SERVER_ID", "APP_URL", "CALCUL_GARDE_TOKEN")


class Refus(RuntimeError):
    """Le serveur lu n'est pas la machine de calcul : la garde n'agit pas."""


def lire_reglages() -> dict:
    """garde.env : depuis le dossier des « credentials » de systemd s'il existe, sinon /etc/voilaclip."""
    source = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "garde.env" if os.environ.get("CREDENTIALS_DIRECTORY") \
        else REGLAGES
    out = {}
    for ligne in source.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if ligne and not ligne.startswith("#") and "=" in ligne:
            cle, valeur = ligne.split("=", 1)
            valeur = valeur.strip()
            if len(valeur) >= 2 and valeur[0] == valeur[-1] and valeur[0] in "\"'":
                valeur = valeur[1:-1]     # guillemets tolérés (docker --env-file, lui, les garderait)
            out[cle.strip().removeprefix("export ").strip()] = valeur
    manquantes = [c for c in OBLIGATOIRES if not out.get(c)]
    if manquantes:
        raise SystemExit(f"garde : réglages manquants : {', '.join(manquantes)}")
    out.setdefault("SCW_SERVER_NAME", "voilaclip-calcul")
    return out


def appeler(methode: str, url: str, entetes: dict, corps: dict | None = None, delai: float = 20.0) -> tuple[int, object]:
    """(code HTTP, corps JSON décodé ou {}) ; 0 si le serveur n'a pas répondu. Jamais d'exception réseau."""
    donnees = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(url, data=donnees, method=methode,
                                     headers={**entetes, "Content-Type": "application/json", "User-Agent": "garde-calcul"})
    try:
        with urllib.request.urlopen(requete, timeout=delai) as reponse:      # noqa: S310 — adresses des réglages
            brut = reponse.read()
            try:
                return reponse.status, (json.loads(brut) if brut else {})
            except ValueError:
                return reponse.status, {}
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, {}


def etat_de_la_machine(r: dict) -> tuple[str, str, str]:
    """`(état, type commercial, erreur)` chez le fournisseur : « absente » si le serveur n'existe pas, « illisible »
    si la lecture est refusée ou n'aboutit pas (erreur : le code, « 403 » par exemple). `Refus` si le serveur lu
    n'est pas la machine de calcul (nom ou étiquette inattendus)."""
    url = f"https://api.scaleway.com/instance/v1/zones/{r['SCW_ZONE']}/servers/{r['SCW_SERVER_ID']}"
    code, corps = appeler("GET", url, {"X-Auth-Token": r["SCW_SECRET_KEY"]})
    if code == 404:
        return "absente", "", ""
    if code != 200 or not isinstance(corps, dict) or not isinstance(corps.get("server"), dict):
        return "illisible", "", str(code or "injoignable")
    serveur = corps["server"]
    nom, etiquettes = str(serveur.get("name") or ""), [str(t) for t in serveur.get("tags") or []]
    if nom != r["SCW_SERVER_NAME"] or ETIQUETTE not in etiquettes:
        raise Refus(f"serveur « {nom[:40]} » sans le nom ou l'étiquette de la machine de calcul")
    return str(serveur.get("state") or "inconnu"), str(serveur.get("commercial_type") or ""), ""


def agir(r: dict, action: str) -> int:
    url = f"https://api.scaleway.com/instance/v1/zones/{r['SCW_ZONE']}/servers/{r['SCW_SERVER_ID']}/action"
    code, _ = appeler("POST", url, {"X-Auth-Token": r["SCW_SECRET_KEY"]}, {"action": action})
    return code


def maintenance_jusqua(maintenant: float) -> float | None:
    """Fin de la maintenance (secondes), ou None : fichier absent, illisible, échu ou trop lointain."""
    try:
        texte = MAINTENANCE.read_text(encoding="utf-8").strip()
        fin = datetime.fromisoformat(texte)
    except (OSError, ValueError):
        return None
    if fin.tzinfo is None:
        fin = fin.replace(tzinfo=UTC)
    fin_s = fin.timestamp()
    if fin_s <= maintenant:
        return None
    return min(fin_s, maintenant + MAINTENANCE_MAX)


def _lire_temoin(maintenant: float) -> float:
    try:
        return float(json.loads(TEMOIN.read_text()).get("le") or 0) or maintenant
    except (OSError, ValueError, AttributeError):
        _ecrire_temoin(maintenant)        # premier passage : on compte à partir d'ici
        return maintenant


def _ecrire_temoin(maintenant: float) -> None:
    try:
        TEMOIN.write_text(json.dumps({"le": maintenant}))
    except OSError as exc:
        print(f"garde : témoin non écrit ({type(exc).__name__})")


def passage(r: dict) -> int:
    maintenant = time.time()
    arret = ARRET.exists()
    fin_maintenance = None if arret else maintenance_jusqua(maintenant)
    try:
        etat, type_, erreur = etat_de_la_machine(r)
    except Refus as exc:
        # Jamais d'action sur un serveur qui n'est pas la machine de calcul (identifiant copié du mauvais serveur).
        print(f"garde : REFUS d'agir : {exc}")
        appeler("POST", r["APP_URL"].rstrip("/") + "/api/admin/calcul",
                {"Authorization": "Bearer " + r["CALCUL_GARDE_TOKEN"]}, {"etat": "refusee", "erreur": str(exc)[:80]})
        return 2
    if erreur:
        print(f"garde : lecture de la machine chez le fournisseur refusée ou impossible ({erreur})"
              + (" : clé refusée, à renouveler" if erreur in ("401", "403") else ""))
    if arret:
        print(f"garde : ARRÊT D'URGENCE (fichier {ARRET}) ; machine « {etat} »")
        if etat in ALLUMEE:
            print(f"garde : extinction → {agir(r, 'poweroff')}")
    code, reponse = appeler("POST", r["APP_URL"].rstrip("/") + "/api/admin/calcul",
                            {"Authorization": "Bearer " + r["CALCUL_GARDE_TOKEN"]},
                            {"etat": etat, "type": type_, "erreur": erreur, "maintenance": fin_maintenance is not None,
                             "arret": arret})
    ordre = reponse.get("ordre") if isinstance(reponse, dict) else None
    if code != 200 or ordre not in ("allumer", "eteindre", "rien"):
        muet = maintenant - _lire_temoin(maintenant)
        cause = "clé de la garde refusée (CALCUL_GARDE_TOKEN)" if code in (401, 403) else "ne répond pas"
        print(f"garde : l'application {cause} ({code}) depuis {muet:.0f} s ; machine « {etat} »")
        if etat in ALLUMEE and muet >= SANS_REPONSE_MAX and fin_maintenance is None and not arret:
            print(f"garde : extinction de sécurité → {agir(r, 'poweroff')}")
        return 1
    _ecrire_temoin(maintenant)
    if arret:
        return 0
    if fin_maintenance is not None:
        print(f"garde : maintenance jusqu'à {datetime.fromtimestamp(fin_maintenance, UTC).isoformat()} : "
              f"rien n'est fait (ordre « {ordre} »)")
        return 0
    if ordre == "rien" or etat in ("illisible", "absente"):
        return 0
    resultat = agir(r, ACTIONS[ordre])
    # 202 : accepté. 412 à l'allumage : plus de stock pour ce type de machine — on réessaiera au passage suivant.
    print(f"garde : machine « {etat} », ordre « {ordre} » ({str(reponse.get('raison', ''))[:200]}) → {resultat}")
    return 0 if resultat in (200, 202) else 1


def main() -> int:
    try:
        import fcntl
    except ImportError:      # pas de verrou hors de Linux (essais sur un poste)
        return passage(lire_reglages())
    ETAT.mkdir(parents=True, exist_ok=True)
    with open(VERROU, "a") as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("garde : un autre passage est en cours : rien")
            return 0
        return passage(lire_reglages())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 — une garde ne laisse jamais une trace avec une valeur secrète
        print(f"garde : échec ({type(exc).__name__})")
        sys.exit(1)
