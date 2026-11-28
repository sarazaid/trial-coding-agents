"""Mesure avant / après des accroches (titres de posts), à lancer sur la machine de développement.

    set -a; . ~/.vc-essai.env; set +a
    python -m scripts.essai_accroches                    # tableau + duel, avec le modèle (clé D'ESSAI)
    python -m scripts.essai_accroches --sans-modele      # gabarits seulement : aucun appel
    python -m scripts.essai_accroches --montrer          # écrit aussi les titres dans le terminal

Matière : les vrais moments d'une copie de recette (`--dump`, hors dépôt : le contenu d'un utilisateur ne
sort jamais de `data/`) et les moments fictifs de `scripts/seed_demo.py`.

Pour chaque moment, quatre rédactions du titre : ANCIEN rédacteur (le fichier `voilaclip/copywriter.py`
du commit `--base`, lu par `git show`) et NOUVEAU (celui de l'arbre), chacun par gabarits puis avec le
modèle. Le tableau donne les trois variantes, le choix par défaut, sa longueur, la voix (« je », neutre,
« tiers » = on y parle du streamer), les gros mots, la fin racontée. Puis un duel à l'aveugle : le
modèle voit deux titres dans un ordre tiré au sort et dit lequel donne envie de regarder.

Sorties dans `data/essai-accroches/` (ignoré par git) : `rapport.md`, `rapport.json`, `appels.json`
(décompte des appels au modèle, plafonné par `--plafond`) et `cache.json` (une même question n'est
jamais payée deux fois). Jamais de paramètre `temperature`.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import random
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

from voilaclip import copywriter, jeux_connus
from voilaclip.media import transcribe

SORTIE = Path("data/essai-accroches")
DUMP = Path("/srv/cache/vc-recette/prod-dump.json")
BASE = "59441bc"
PLAFOND = 150
CIBLE = copywriter.TITLE_TARGET      # la cible du produit, même quand `--cible` en essaie une autre
REDACTIONS = ("ancien_gabarits", "nouveau_gabarits", "ancien_modele", "nouveau_modele")
NOMS = {"ancien_gabarits": "ancien, gabarits", "nouveau_gabarits": "nouveau, gabarits",
        "ancien_modele": "ancien, modèle", "nouveau_modele": "nouveau, modèle"}
JUGE = {
    "fr": ("Tu fais défiler des Shorts de jeux vidéo sur ton téléphone. On te montre deux titres possibles pour le "
           "même short, A et B. Lequel te donne le plus envie de regarder ? Rends UNIQUEMENT un objet JSON : "
           '{"choix": "A" ou "B", "raison": "une phrase"}.'),
    "en": ("You are scrolling through gaming Shorts on your phone. You are shown two possible titles for the same "
           "short, A and B. Which one makes you want to watch more? Return ONLY a JSON object: "
           '{"choix": "A" or "B", "raison": "one sentence"}.'),
}


class Plafond(RuntimeError):
    """Le plafond d'appels au modèle est atteint : on s'arrête là."""


class Passerelle:
    """Appels au modèle, comptés et gardés en cache dans le dossier de sortie."""

    def __init__(self, sortie: Path, plafond: int):
        self.url = (os.environ.get("LLM_BASE_URL") or "").rstrip("/")
        self.cle = os.environ.get("LLM_API_KEY") or ""
        self.modele = os.environ.get("LLM_MODEL") or ""
        self.plafond = plafond
        self.f_appels, self.f_cache = sortie / "appels.json", sortie / "cache.json"
        self.appels = json.loads(self.f_appels.read_text(encoding="utf-8")) if self.f_appels.exists() else \
            {"total": 0, "journal": []}
        self.cache = json.loads(self.f_cache.read_text(encoding="utf-8")) if self.f_cache.exists() else {}
        self.nouveaux = 0

    @property
    def prete(self) -> bool:
        return bool(self.url and self.cle and self.modele)

    def demander(self, systeme: str, question: str, objet: str) -> dict | None:
        """Réponse JSON du modèle (ou `None`). Une question déjà posée est relue du cache, sans appel."""
        cle = hashlib.sha256(f"{self.modele}\n{systeme}\n{question}".encode()).hexdigest()
        if cle in self.cache:
            return self.cache[cle]
        if self.appels["total"] >= self.plafond:
            raise Plafond(f"plafond de {self.plafond} appels atteint")
        self.appels["total"] += 1
        self.nouveaux += 1
        self.appels["journal"].append({"le": datetime.now(UTC).isoformat(timespec="seconds"), "objet": objet})
        self.f_appels.write_text(json.dumps(self.appels, ensure_ascii=False, indent=1), encoding="utf-8")
        corps = {"model": self.modele,      # jamais de `temperature` (règle maison)
                 "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": question}],
                 "response_format": {"type": "json_object"}}
        try:
            reponse = httpx.post(f"{self.url}/chat/completions", json=corps,
                                 headers={"Authorization": f"Bearer {self.cle}"}, timeout=120)
            reponse.raise_for_status()
            texte = reponse.json()["choices"][0]["message"]["content"]
            donnees = json.loads(copywriter._json_part(texte))
        except Exception as exc:   # noqa: BLE001 — une panne compte comme un appel et laisse la rédaction aux gabarits
            print(f"  [passerelle] {objet} : échec ({type(exc).__name__})", file=sys.stderr)
            return None
        if not isinstance(donnees, dict):
            return None
        self.cache[cle] = donnees
        self.f_cache.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        return donnees


def ancien_redacteur(base: str, sortie: Path):
    """Le module `copywriter` du commit `base`, chargé à côté du module actuel (sans rien installer)."""
    dossier = sortie / "ancien"
    dossier.mkdir(parents=True, exist_ok=True)
    source = subprocess.run(["git", "show", f"{base}:voilaclip/copywriter.py"], check=True, capture_output=True).stdout
    fichier = dossier / "copywriter_ancien.py"
    fichier.write_bytes(source)
    spec = importlib.util.spec_from_file_location("copywriter_ancien", fichier)
    module = importlib.util.module_from_spec(spec)
    sys.modules["copywriter_ancien"] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- matière

def moments_reels(dump: Path) -> list[dict]:
    """Les moments de la copie de recette : mots dits, étiquettes, avis, accroches du short, titre du live."""
    if not dump.exists():
        return []
    data = json.loads(dump.read_text(encoding="utf-8"))
    comptes = {c.get("id"): c.get("nom") or "" for c in data.get("comptes") or []}
    out = []
    for source in data.get("sources") or []:
        for i, m in enumerate(source.get("moments") or []):
            short = m.get("short") or {}
            variants = short.get("variants") or {}
            out.append({
                "nom": f"réel {i + 1}", "reel": True, "game_key": source.get("game") or "generic",
                "labels": list(m.get("labels") or []),
                "transcript": transcribe.text_of(m.get("transcript") or [], m.get("start"), m.get("end")),
                "description": ((m.get("avis") or {}).get("sens") or {}).get("description") or "",
                "streamer": comptes.get(source.get("compte")) or "",
                "hooks": [h for h in (variants.get("hooks") or [short.get("hook")]) if h],
                "live_title": source.get("titre") or "", "seed": short.get("id") or m.get("id") or f"reel-{i}"})
    return out


def moments_fictifs(nombre: int) -> list[dict]:
    """Les moments fictifs de la démonstration (scripts/seed_demo.py) qui portent des paroles et des accroches."""
    from scripts import seed_demo
    out = []
    for d in seed_demo.MOMENTS:
        if not d.get("accroches") or not d.get("paroles") or len(out) >= nombre:
            continue
        out.append({"nom": f"fictif {d['n']}", "reel": False, "game_key": seed_demo.JEU,
                    "labels": list(d.get("etiquettes") or []), "transcript": d["paroles"],
                    "description": (d.get("sens") or ("", 0, 0, 0, ""))[4], "streamer": seed_demo.COMPTE_DEMO,
                    "hooks": list(d["accroches"]), "live_title": "Soirée classé avec les abonnés | Fortnite",
                    "seed": f"fictif-{d['n']}"})
    return out


def brief_ancien(module, m: dict):
    """Le brief tel que l'ancien rédacteur le recevait : ni titre du live, ni jeu reconnu dans ce titre."""
    return module.Brief(game_key=m["game_key"], labels=m["labels"], transcript=m["transcript"],
                        description=m["description"], streamer=m["streamer"], hooks=m["hooks"], seed=m["seed"])


def brief_nouveau(m: dict) -> copywriter.Brief:
    connu = jeux_connus.in_title(m["live_title"]) if m["game_key"] == "generic" else None
    return copywriter.Brief(game_key=m["game_key"], labels=m["labels"], transcript=m["transcript"],
                            description=m["description"], streamer=m["streamer"], hooks=m["hooks"], seed=m["seed"],
                            live_title=m["live_title"], game_name=connu.name if connu else "",
                            game_short=jeux_connus.written_short(m["live_title"], connu) if connu else "",
                            game_tags=jeux_connus.hashtags_of(connu) if connu else [])


# ---------------------------------------------------------------- rédactions et lecture

def rediger(module, brief, donnees: dict | None) -> dict:
    """Ce que le rédacteur `module` fait de la réponse `donnees` (ou des gabarits) : titres bruts, source,
    et les champs de YouTube et de TikTok tels qu'ils partiraient."""
    mat = module.material(brief, donnees)
    champs = {reseau: module.conform(reseau, module._network_fields(reseau, mat, brief), lang=brief.lang,
                                     generated=True)[0] for reseau in ("youtube", "tiktok")}
    return {"titres": [{"formule": t["formula"], "texte": t["text"]} for t in mat["titles"]], "source": mat["source"],
            "ecartes": [r for r in mat.get("rejected", [])], "description": champs["youtube"]["description"],
            "titre_youtube": champs["youtube"]["title"], "titre_tiktok": champs["tiktok"]["title"],
            "legende_tiktok": champs["tiktok"]["caption"],
            "hashtags": champs["youtube"]["hashtags"], "appel": champs["youtube"]["cta"]}


def lire(texte: str, brief: copywriter.Brief) -> dict:
    """Un titre, lu avec les critères du NOUVEAU classement (les mêmes pour l'ancien et le nouveau)."""
    note, raisons = copywriter.title_score(texte, brief)
    return {"longueur": len(texte), "voix": copywriter.voice(texte, brief),
            "gros_mot": copywriter.profane(texte, brief.lang), "fin_racontee": copywriter.spoils(texte, brief.lang),
            "exclamation": "!" in texte, "dans_la_cible": CIBLE[0] <= len(texte) <= CIBLE[1],
            "note": note, "raisons": raisons}


def colle(legende: str, accroche: str) -> bool:
    """La légende colle-t-elle l'accroche et la suite sur une même ligne, sans ponctuation entre elles ?"""
    premiere = legende.split("\n", 1)[0]
    return bool(accroche) and premiere.startswith(f"{accroche} ") and accroche[-1:].isalnum()


def resume(lignes: list[dict], cle: str, nombre: int) -> dict:
    """Les chiffres d'une rédaction sur tous les moments (titre par défaut, description, légende)."""
    defauts = [ligne[cle]["lecture"][0] for ligne in lignes if ligne.get(cle)]
    tous = [x for ligne in lignes if ligne.get(cle) for x in ligne[cle]["lecture"]]
    faits = [ligne[cle] for ligne in lignes if ligne.get(cle)]
    if not defauts:
        return {}
    longueurs = sorted(d["longueur"] for d in defauts)
    return {
        "moments": len(defauts), "sur": nombre,
        "longueur_mediane_du_defaut": longueurs[len(longueurs) // 2],
        "defauts_dans_la_cible_25_45": sum(d["dans_la_cible"] for d in defauts),
        "defauts_de_plus_de_60": sum(d["longueur"] > 60 for d in defauts),
        "defauts_voix_je": sum(d["voix"] == "je" for d in defauts),
        "defauts_voix_tiers": sum(d["voix"] == "tiers" for d in defauts),
        "defauts_gros_mot": sum(d["gros_mot"] for d in defauts),
        "defauts_fin_racontee": sum(d["fin_racontee"] for d in defauts),
        "defauts_exclamation": sum(d["exclamation"] for d in defauts),
        "variantes_gros_mot": sum(d["gros_mot"] for d in tous), "variantes": len(tous),
        "variantes_voix_tiers": sum(d["voix"] == "tiers" for d in tous),
        "descriptions_voix_tiers": sum(f["description_voix"] == "tiers" for f in faits),
        "legendes_tiktok_collees": sum(f["legende_collee"] for f in faits),
        "note_moyenne_du_defaut": round(sum(d["note"] for d in defauts) / len(defauts), 2),
    }


def duel(passerelle: Passerelle, brief: copywriter.Brief, ancien: str, nouveau: str, rng: random.Random,
         objet: str, ordres: int) -> list[str]:
    """Le modèle choisit entre deux titres montrés dans un ordre tiré au sort (`ordres` = 2 : les deux
    ordres, pour annuler la préférence de place). Rend « nouveau », « ancien » ou « nul » par jugement."""
    if copywriter._norm(ancien) == copywriter._norm(nouveau):
        return ["egal"]
    premier = rng.random() < 0.5
    verdicts = []
    for tour in range(ordres):
        nouveau_en_a = premier if tour == 0 else not premier
        a, b = (nouveau, ancien) if nouveau_en_a else (ancien, nouveau)
        jeu = brief.game or ("jeu non précisé" if brief.lang == "fr" else "unknown game")
        question = f"{'Jeu' if brief.lang == 'fr' else 'Game'} : {jeu}\nA : {a}\nB : {b}"
        rep = passerelle.demander(JUGE[brief.lang], question, f"duel {objet} ({'N/A' if nouveau_en_a else 'A/N'})")
        choix = str((rep or {}).get("choix") or "").strip().upper()[:1]
        if choix not in ("A", "B"):
            verdicts.append("nul")
        else:
            verdicts.append("nouveau" if (choix == "A") == nouveau_en_a else "ancien")
    return verdicts


def autre_cible(minimum: int, maximum: int) -> None:
    """ESSAI : une autre longueur visée pour ce lancement seulement (consigne et classement en mémoire)."""
    copywriter.TITLE_TARGET = (minimum, maximum)
    copywriter.TITLE_SOFT = (copywriter.TITLE_SOFT[0], max(copywriter.TITLE_SOFT[1], maximum + 15))
    lignes = {"fr": ("- COURT : 30 à 45 caractères, 4 à 8 mots. Jamais plus de 60 caractères.",
                     f"- COURT : {minimum} à {maximum} caractères. Jamais plus de {maximum + 15} caractères."),
              "en": ("- SHORT: 30 to 45 characters, 4 to 8 words. Never more than 60 characters.",
                     f"- SHORT: {minimum} to {maximum} characters. Never more than {maximum + 15} characters.")}
    for lang, (avant, apres) in lignes.items():
        if avant not in copywriter.POSTS_SYSTEM[lang]:
            raise SystemExit(f"--cible : la ligne « COURT » de la consigne ({lang}) a changé, essai impossible")
        copywriter.POSTS_SYSTEM[lang] = copywriter.POSTS_SYSTEM[lang].replace(avant, apres)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", default=str(DUMP), help="copie de recette (vrais moments), hors dépôt")
    ap.add_argument("--base", default=BASE, help="commit de l'ancien rédacteur")
    ap.add_argument("--sortie", default=str(SORTIE))
    ap.add_argument("--fictifs", type=int, default=6, help="nombre de moments fictifs du seed")
    ap.add_argument("--plafond", type=int, default=PLAFOND, help="appels au modèle, en tout, pour ce dossier de sortie")
    ap.add_argument("--sans-modele", action="store_true", help="gabarits seulement : aucun appel")
    ap.add_argument("--sans-duel", action="store_true")
    ap.add_argument("--ordres", type=int, default=2, choices=(1, 2), help="jugements par duel « modèle » (2 : les deux ordres)")
    ap.add_argument("--graine", type=int, default=20261115, help="graine du tirage de l'ordre des duels")
    ap.add_argument("--montrer", action="store_true", help="écrit aussi les titres dans le terminal")
    ap.add_argument("--duels", default="tous", choices=("tous", "modele"), help="« modele » : pas de duel des gabarits")
    ap.add_argument("--cible", default="", metavar="MIN,MAX",
                    help="ESSAI seulement : une autre longueur visée (ex. 40,55), dans la consigne et le classement "
                         "de ce lancement ; le produit ne change pas")
    ap.add_argument("--nom", default="", help="suffixe des fichiers du rapport (rapport-<nom>.md)")
    args = ap.parse_args(argv)
    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    if args.cible:
        autre_cible(*(int(x) for x in args.cible.split(",")))
    ancien = ancien_redacteur(args.base, sortie)
    passerelle = Passerelle(sortie, args.plafond)
    avec_modele = not args.sans_modele and passerelle.prete
    if not args.sans_modele and not passerelle.prete:
        print("LLM_BASE_URL, LLM_API_KEY ou LLM_MODEL manquent : gabarits seulement.", file=sys.stderr)
    moments = moments_reels(Path(args.dump)) + moments_fictifs(args.fictifs)
    rng = random.Random(args.graine)
    lignes: list[dict] = []
    duels = {"modele": {"nouveau": 0, "ancien": 0, "nul": 0, "egal": 0},
             "gabarits": {"nouveau": 0, "ancien": 0, "nul": 0, "egal": 0}}
    arret = ""
    for m in moments:
        b_old, b_new = brief_ancien(ancien, m), brief_nouveau(m)
        ligne: dict = {"nom": m["nom"], "reel": m["reel"], "jeu": b_new.game, "jeu_ancien": b_old.game}
        try:
            reponses = {"ancien_gabarits": None, "nouveau_gabarits": None}
            if avec_modele:
                reponses["ancien_modele"] = passerelle.demander(ancien.POSTS_SYSTEM[b_old.lang],
                                                                ancien._posts_context(b_old), f"ancien {m['nom']}")
                reponses["nouveau_modele"] = passerelle.demander(copywriter.POSTS_SYSTEM[b_new.lang],
                                                                 copywriter._posts_context(b_new), f"nouveau {m['nom']}")
            for cle, donnees in reponses.items():
                module, brief = (ancien, b_old) if cle.startswith("ancien") else (copywriter, b_new)
                fait = rediger(module, brief, donnees)
                fait["lecture"] = [lire(t["texte"], b_new) for t in fait["titres"]]
                fait["description_voix"] = copywriter.voice(fait["description"], b_new)
                fait["legende_collee"] = colle(fait["legende_tiktok"], fait["titre_tiktok"])
                ligne[cle] = fait
            if not args.sans_duel and avec_modele:
                for genre, a, n, ordres in (("modele", "ancien_modele", "nouveau_modele", args.ordres),
                                            ("gabarits", "ancien_gabarits", "nouveau_gabarits", 1)):
                    if genre == "gabarits" and args.duels == "modele":
                        continue
                    verdicts = duel(passerelle, b_new, ligne[a]["titres"][0]["texte"], ligne[n]["titres"][0]["texte"],
                                    rng, f"{genre} {m['nom']}", ordres)
                    ligne[f"duel_{genre}"] = verdicts
                    for v in verdicts:
                        duels[genre][v] += 1
        except Plafond as exc:
            arret = str(exc)
            break
        lignes.append(ligne)

    bilan = {cle: resume(lignes, cle, len(moments)) for cle in REDACTIONS}
    rapport = {"le": datetime.now(UTC).isoformat(timespec="seconds"), "base": args.base, "modele": bool(avec_modele),
               "moments": len(moments), "reels": sum(m["reel"] for m in moments), "bilan": bilan, "duels": duels,
               "appels_de_ce_lancement": passerelle.nouveaux, "appels_en_tout": passerelle.appels["total"],
               "plafond": args.plafond, "arret": arret, "cible_essayee": args.cible, "lignes": lignes}
    suffixe = f"-{args.nom}" if args.nom else ""
    (sortie / f"rapport{suffixe}.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")

    chapo = (f"{len(moments)} moments ({rapport['reels']} réels, {len(moments) - rapport['reels']} fictifs). "
             f"Appels au modèle : {passerelle.nouveaux} pour ce lancement, {passerelle.appels['total']} en tout "
             f"(plafond {args.plafond}).")
    md = [f"# Accroches : ancien rédacteur ({args.base}) / nouveau", "", chapo, ""]
    for ligne in lignes:
        md += [f"## {ligne['nom']} — jeu : {ligne['jeu'] or 'non reconnu'}", "",
               "| Rédaction | Défaut | Long. | Voix | Gros mot | Fin racontée | Variantes B et C |",
               "| --- | --- | --- | --- | --- | --- | --- |"]
        for cle in REDACTIONS:
            fait = ligne.get(cle)
            if not fait:
                continue
            d = fait["lecture"][0]
            autres = " · ".join(t["texte"] for t in fait["titres"][1:])
            md.append(f"| {NOMS[cle]} | {fait['titres'][0]['texte']} | {d['longueur']} | {d['voix']} | "
                      f"{'oui' if d['gros_mot'] else 'non'} | {'oui' if d['fin_racontee'] else 'non'} | {autres} |")
        md += ["", f"Duel modèle : {ligne.get('duel_modele', '—')} ; duel gabarits : {ligne.get('duel_gabarits', '—')}", ""]
    entete = "| Mesure | " + " | ".join(NOMS[c] for c in REDACTIONS) + " |"
    md += ["## Bilan", "", entete, "| --- |" + " --- |" * len(REDACTIONS)]
    for mesure in next((b for b in bilan.values() if b), {}):
        md.append(f"| {mesure} | " + " | ".join(str(bilan[c].get(mesure, "—")) for c in REDACTIONS) + " |")
    md += ["", f"Duels (titre par défaut, ordre tiré au sort) : {json.dumps(duels, ensure_ascii=False)}", ""]
    (sortie / f"rapport{suffixe}.md").write_text("\n".join(md), encoding="utf-8")

    print(json.dumps({"bilan": bilan, "duels": duels, "appels_de_ce_lancement": passerelle.nouveaux,
                      "appels_en_tout": passerelle.appels["total"], "moments": len(lignes), "arret": arret},
                     ensure_ascii=False, indent=1))
    if args.montrer:
        for ligne in lignes:
            print(f"\n== {ligne['nom']} (jeu : {ligne['jeu'] or '—'})")
            for cle in REDACTIONS:
                fait = ligne.get(cle)
                if fait:
                    print(f"  {NOMS[cle]:<18} [{fait['source']}] " + " | ".join(
                        f"{t['texte']} ({l['note']})" for t, l in zip(fait["titres"], fait["lecture"], strict=False)))
                    print(f"  {'':<18} description ({fait['description_voix']}) : {fait['description'][:140]}")
                    print(f"  {'':<18} TikTok : {fait['legende_tiktok'][:140]!r}")
            print(f"  duels : modèle {ligne.get('duel_modele')} ; gabarits {ligne.get('duel_gabarits')}")
    print(f"\nRapport : {sortie / f'rapport{suffixe}.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
