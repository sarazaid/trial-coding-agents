"""Troisième passe des langues : Statistiques, Vidéos, la page d'une vidéo, la page d'un short.

- chaque page rendue en anglais sur les données de démonstration ne garde aucun texte français d'interface (les
  données du streamer, titres et posts, restent telles quelles) ; aucune clé nue dans aucune des six langues ;
- le français ne change pas : son texte est comparé à celui d'avant la passe (tests/donnees/reference_langues3.json,
  écrit sur c243c22), seuls les pluriels justes et les nombres à virgule ont le droit de bouger ;
- les messages gardés EN BASE (échecs de publication, refus, note de miniature, « espace supprimé ») sont reconnus
  par le filtre `erreur`, variables comprises, et un parcours du code vérifie qu'aucun message montré n'y échappe ;
- les messages des règles des réseaux (voilaclip/copywriter.py) viennent des dictionnaires, dans chaque langue ;
- les formats : milliers, nombres à virgule, dates, pourcentages ; la version des scripts.
"""
import ast
import json
import re
from pathlib import Path

import pages_langues3
from conftest import login

from voilaclip import i18n

LOT = "espace3"
ROOT = Path(__file__).resolve().parent.parent


def _lot(langue: str) -> dict[str, object]:
    """Les clés du lot « espace3 » d'une langue, à plat (un pluriel reste un dictionnaire de formes)."""
    brut = json.loads((i18n.LOCALES_DIR / f"{langue}.{LOT}.json").read_text(encoding="utf-8"))
    plat: dict[str, object] = {}

    def descendre(noeud: dict, prefixe: str) -> None:
        for nom, valeur in noeud.items():
            if isinstance(valeur, dict) and not set(valeur) <= set(i18n.PLURAL_FORMS):
                descendre(valeur, f"{prefixe}{nom}.")
            else:
                plat[prefixe + nom] = valeur

    descendre(brut, "")
    return plat


def _present(texte: str, page: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(texte)}(?![\w-])", page) is not None


CLE_NUE = re.compile(r"\b(?:app|commun)\.[a-z0-9_]+\.[a-z0-9_.]+")


# ---------------------------------------------------------------- le lot

def test_le_lot_espace3_existe_en_francais_et_en_anglais_avec_les_memes_cles():
    fr, en = _lot("fr"), _lot("en")
    assert set(fr) == set(en) and len(fr) > 100
    assert all(cle.startswith("app.espace3.") for cle in fr)
    for cle, valeur in fr.items():
        formes_fr = valeur if isinstance(valeur, dict) else {"": valeur}
        formes_en = en[cle] if isinstance(en[cle], dict) else {"": en[cle]}
        assert set(formes_fr) == set(formes_en), cle
        for forme, texte in formes_fr.items():
            assert texte.strip() and formes_en[forme].strip(), (cle, forme)
            assert i18n.placeholders(texte) == i18n.placeholders(formes_en[forme]), (cle, forme)


# ---------------------------------------------------------------- les pages en anglais

# Le français d'origine des quatre gabarits (inventaire de scripts/textes_en_dur.py avant la passe) : plus un seul
# en anglais. Les mots que les données de démonstration emploient aussi (« joie », « live »…) n'y sont pas.
FRANCAIS_DES_PAGES = (
    # Statistiques
    "Tableau de bord", "Les 30 derniers jours", "vues sur tes shorts", "shorts proposés", "abonnés gagnés",
    "à valider", "clics sur tes liens", "revenus déclarés", "Vues par réseau", "Tes meilleurs shorts",
    "Pas encore de vues mesurées", "Par réseau", "Réseau", "Vues", "Abonnés gagnés", "Meilleure heure",
    "La meilleure heure est apprise", "Par live", "Moments trouvés", "Validés", "Publiés", "Tes liens", "Lien",
    "Clics (30 j)", "Revenu déclaré", "partenaire", "Ajoute ta boutique", "Titres A/B", "Sur YouTube, un short publié",
    "Titre A", "Titre B", "Résultat", "passé au titre B", "titre A gardé", "Pas encore de test", "Abonnement",
    "Formule :", "Gérer l'abonnement",
    # Une vidéo
    "Fil d'Ariane", "Mes vidéos", "vidéo d'origine supprimée", "La page se met à jour toute seule.",
    "Le live en un coup d'œil", "Frise du live", "proposé", "gardé", "refusé", "retenus sur", "candidats", "chat :",
    "marqueurs :", "webcam :", "trouvée", "non trouvée", "transcription :", "Shorts proposés",
    "Aucun short pour l'instant.", "Outils", "Relancer l'analyse", "Change de jeu ou de nombre de shorts", "Jeu",
    "Nombre de shorts", "(0 = automatique)", "Relancer", "Ajouter un moment à la main", "Début (s)", "Fin (s)",
    "Monter ce moment", "Importer le chat de cette vidéo", "Fichier JSON", "Fichier de chat", "Importer",
    "Autre jeu (mode générique)", "aucune piste vidéo dans ce fichier",
    # Un short
    "la vidéo", "Télécharger le short", "Montage en cours…", "Ce que l'outil a perçu", "Sens", "Émotion lue",
    "d'après les mots", "Voix", "Voix :", "nettement plus marquée", "plus marquée", "pas plus marquée",
    "que dans le reste de la vidéo", "Visage", "Visage :", "Ajuster la coupe", "pic à",
    "Dans la vidéo d'origine", "Le pic du moment", "Tes corrections apprennent tes préférences", "Mise en page",
    "automatique", "webcam + jeu", "jeu sur fond flouté", "vertical d'origine", "Début −2 s", "Début +2 s",
    "Fin −2 s", "Fin +2 s", "Remonter le short", "Retirer :", "colère", "tristesse", "La publication n'a pas pu partir",
)


def _texte(lignes: list[str]) -> str:
    return "\n".join(lignes)


def test_les_quatre_pages_n_ont_plus_un_mot_de_francais_en_anglais(client):
    pages = pages_langues3.textes(client, "en")
    restes = {page: [fr for fr in FRANCAIS_DES_PAGES if _present(fr, _texte(lignes))] for page, lignes in pages.items()}
    assert {page: r for page, r in restes.items() if r} == {}
    for page, lignes in pages.items():
        assert not CLE_NUE.search(_texte(lignes)), page
    # Toute ligne entière d'un texte français du lot qui diffère de l'anglais : absente des pages anglaises.
    fr, en = _lot("fr"), _lot("en")
    lignes_fr = {texte for cle, valeur in fr.items() for texte in (valeur.values() if isinstance(valeur, dict) else
                                                                    [valeur])
                 if not i18n.placeholders(texte) and "<" not in texte and texte not in json.dumps(en[cle])}
    for page, lignes in pages.items():
        assert not lignes_fr & set(lignes), (page, lignes_fr & set(lignes))

    tableau, videos = _texte(pages["/app/tableau-de-bord"]), _texte(pages["/app/videos"])
    for repere in ("Stats", "The last 30 days.", "views on your shorts", "shorts suggested (", "followers gained",
                   "to review", "declared revenue (", "Views by network", "Your best shorts", "By network",
                   "Followers gained", "Best time", "By stream", "Moments found", "Approved", "Your links", "A/B titles",
                   "Title A", "Result", "Manage subscription"):
        assert repere in tableau, repere
    assert re.search(r"\b\d{1,3},\d{3}\b", tableau)                        # milliers à l'anglaise : « 95,444 »
    assert re.search(r"€\d+", tableau)                                     # « €246 »
    assert re.search(r"Pro plan: \d+(\.\d)? h of video used out of 60 h this month\.", videos)
    assert re.search(r"list read on [A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M", videos)   # date_heure
    assert "no video track in this file" in videos                          # src.error | erreur (« Mes vidéos »)

    source = _texte(pages["/app/sources/{source}"])
    for repere in ("The stream at a glance", "Stream timeline", "suggested", "kept", "rejected",
                   "moments kept out of", "chat:", "markers:", "webcam:", "transcript:", "done", "Suggested shorts",
                   "Tools", "Run the analysis again", "I want", "Shorts", "Automatic memes", "Retry",
                   "Add a moment by hand", "Start (s)", "End (s)", "Make a short from this moment",
                   "Import this video's chat", "@Chat file", "Import", "My videos", "@Breadcrumb"):
        assert repere in source, repere
    assert re.search(r"\d+%", source) and not re.search(r"\d+\xa0%", source)    # « 92% » sur les cartes
    assert "no video track in this file" in _texte(pages["/app/sources/{source_echec}"])
    assert "This page updates on its own." in _texte(pages["/app/sources/{source_analyse}"])

    short = _texte(pages["/app/shorts/{short_publie}"])
    for repere in ("Download the short", "What the tool picked up", "Meaning", "Emotion detected: epic",
                   "Voice: joy, much stronger than in the rest of the video", "Face: surprise", "Adjust the cut",
                   "In the original video.", "Layout", "automatic", "webcam + game", "game on a blurred background",
                   "original vertical", "Start −2 s", "Start +2 s", "End −2 s", "End +2 s", "Re-edit the short"):
        assert repere in short, repere
    assert re.search(r"peak at \d+\.\d s", short)                           # nombre à l'anglaise
    assert re.search(r"/ 5,000", short)                                    # compteur de la description
    assert re.search(r"until [A-Z][a-z]{2} \d{1,2}, \d{4}", short)          # échéance d'un lien de partage : `jour`
    echec = _texte(pages["/app/shorts/{short_echec_publication}"])
    assert "The post could not go out: try again in a few minutes." in echec   # x.pub.error | erreur
    tous_les_shorts = "\n".join(_texte(lignes) for page, lignes in pages.items() if page.startswith("/app/shorts/"))
    assert "@Remove: " in tous_les_shorts and "Remove :" not in tous_les_shorts   # effets posés (lot « créatif »)


def _sans_le_bloc_activite(lignes: list[str]) -> list[str]:
    """Le bloc « Ton activité » du tableau de bord (voilaclip/activite.py, 18/11/2026) est venu APRÈS la passe : ni
    lui ni le titre « Tes résultats » qui le suit ne sont dans la référence. Ses dates d'axe (« 9 nov. ») changent
    avec le mois du test : on le retire avant de comparer (tests/test_activite.py le vérifie)."""
    if "Ton activité" in lignes and "Tes résultats" in lignes:
        debut, fin = lignes.index("Ton activité"), lignes.index("Tes résultats")
        if debut < fin:
            return lignes[:debut] + lignes[fin + 1:]
    return lignes


def _sans_les_onglets_a_la_main(lignes: list[str]) -> list[str]:
    """Les onglets « À la main » de la page d'un short (publication assistée de Snapchat et de Reddit,
    voilaclip/assiste.py, 21/11/2026) sont venus APRÈS la passe : retirés avant de comparer (tests/test_assiste.py
    les vérifie)."""
    out: list[str] = []
    for ligne in lignes:
        if ligne == "À la main" and out and out[-1] in ("Snapchat", "Reddit"):
            out.pop()
            continue
        out.append(ligne)
    return out


def _sans_publier_partout(lignes: list[str]) -> list[str]:
    """Le bloc « Publier partout » de la page d'un short (24/11/2026) est venu APRÈS la passe : retiré avant de comparer,
    avec les libellés de ses choix TikTok (tests/test_montage_ecrans.py le vérifie)."""
    debut = next((i for i, x in enumerate(lignes) if x.startswith("Valide le post de chaque réseau et envoie")), None)
    if debut is None:
        return lignes
    fin = next((i for i in range(debut, len(lignes))
                if lignes[i].startswith(("Publier partout (", "Publier sur mon compte relié"))), debut)
    tiktok = any(x == "Accords TikTok" for x in lignes[debut:fin + 1])
    out = lignes[:debut] + lignes[fin + 1:]
    triple = ["@Commentaires", "@Duos", "@Collages"]
    if tiktok:
        for i in range(len(out) - 2):
            if out[i:i + 3] == triple:
                return out[:i] + out[i + 3:]
    return out


def test_le_francais_des_quatre_pages_n_a_pas_change(client):
    """Le texte des pages en français, comparé à celui d'avant la passe (c243c22) : dates, heures, jours et
    nombres effacés (ils changent avec le jour du test, et « 1865.0 » devient « 1865,0 »). Seuls les pluriels
    justes ont le droit de changer, et ils sont listés ici, avec le nom de l'étiquette « voix » : depuis le
    21/11/2026, la voix ne donne plus d'émotion, seulement son intensité (media/audio.py, prosodie)."""
    import difflib

    reference = json.loads(pages_langues3.REFERENCE.read_text(encoding="utf-8"))
    pluriels_justes = (("moment(s) retenus sur", "moments retenus sur"),       # 11 moments retenus sur le seed
                       ("émotion dans la voix", "voix intense"))
    pages = pages_langues3.textes(client, "fr")
    assert set(pages) == set(reference)
    ecarts = {}
    for page, lignes in pages.items():
        attendu = []
        for ligne in reference[page]:
            for avant, apres in pluriels_justes:
                ligne = ligne.replace(avant, apres)
            attendu.append(ligne)
        obtenu = [pages_langues3.normaliser(x) for x in
                  _sans_publier_partout(_sans_les_onglets_a_la_main(_sans_le_bloc_activite(lignes)))]
        if obtenu != attendu:
            ecarts[page] = "\n".join(difflib.unified_diff(attendu, obtenu, lineterm="", n=1))
    assert ecarts == {}, "\n\n".join(f"{page}\n{diff}" for page, diff in ecarts.items())


def test_les_pages_se_rendent_dans_les_six_langues_sans_cle_nue(client):
    from scripts import captures, seed_demo
    from voilaclip import db

    with db.session() as s:
        seed_demo.seed(s, medias=False)
    login(client, seed_demo.NOM_DEMO)
    for langue in i18n.LANGS:
        client.post("/langue", data={"langue": langue})
        for chemin in ("/app/tableau-de-bord", "/app/videos", "/app/sources/{source}", "/app/shorts/{short_publie}",
                       "/app/shorts/{short_echec_publication}"):
            page = client.get(captures.resoudre(chemin)).text
            assert f'<html lang="{langue}">' in page, (langue, chemin)
            assert not CLE_NUE.search(_texte(pages_langues3.visible(page))), (langue, chemin)
            if langue != "fr":
                assert "Ajuster la coupe" not in page and "Vues par réseau" not in page, (langue, chemin)


def test_les_messages_gardes_s_affichent_traduits_sur_les_pages(client):
    """Un échec de publication (motif de l'agrégateur), une erreur de montage et des refus d'import gardés en
    base, lus en anglais : traduits ; en français : tels quels."""
    from scripts import captures, seed_demo
    from voilaclip import billing, chaines, db, pipeline
    from voilaclip.integrations import zernio
    from voilaclip.models import Publication, Short, User

    with db.session() as s:
        seed_demo.seed(s, medias=False)
        compte = s.query(User).filter(User.name == seed_demo.NOM_DEMO).one().account
        short_id = seed_demo.REPERES["short_echec_publication"]
        pub = s.query(Publication).filter(Publication.short_id == short_id).first()
        pub.error = zernio.HorsProfil.public
        s.get(Short, seed_demo.REPERES["short_echec"]).error = pipeline.FAILURE_MESSAGES["render"]
        quota = str(billing.QuotaError.dit("app.espace.quota.heures", formule=i18n.Cle("app.espace.formule.pro"),
                                           utilisees=i18n.Nombre(59.5), heures=60))
        garde = dict(compte.settings.get(chaines.CLE) or {})
        garde["import"] = {"demandees": 3, "faites": 1, "deja": 0, "doublons": 0, "fini": True,
                           "refus": [{"titre": "Live A", "motif": quota}, {"titre": "Live B", "motif": quota}]}
        compte.settings = {**compte.settings, chaines.CLE: garde}
    login(client, seed_demo.NOM_DEMO)
    attendus = {
        "en": ("This account is no longer linked to your workspace: link it again from “Linked accounts”.",
               "Rendering this short did not finish: run it again in a few minutes.",
               "Pro plan quota reached (59.5 h out of 60 h this month).",
               "Import done: 1 video out of 3 added to “My videos”.", "2 videos refused"),
        "fr": (zernio.HorsProfil.public, pipeline.FAILURE_MESSAGES["render"], quota,
               "Import terminé : 1 vidéo sur 3 ajoutée à « Mes vidéos ».", "2 vidéos refusées"),
    }
    for langue, (publication, montage, motif, fini, refusees) in attendus.items():
        client.post("/langue", data={"langue": langue})
        assert publication in _texte(pages_langues3.visible(
            client.get(captures.resoudre("/app/shorts/{short_echec_publication}")).text)), langue
        assert montage in _texte(pages_langues3.visible(
            client.get(captures.resoudre("/app/shorts/{short_echec}")).text)), langue
        videos = _texte(pages_langues3.visible(client.get("/app/videos").text))
        assert f"{refusees} — {motif}" in videos, (langue, videos[:200])
        assert fini in videos, langue


# ---------------------------------------------------------------- messages gardés en base : tout le code

# Où un texte part vers l'écran du streamer : motif d'échec d'une tâche de traitement (`jobs.Permanent`, lu par
# `pipeline.on_failure`), erreur d'une vidéo, d'un short ou d'une publication (`error=…`, `x.error = …`), refus
# d'une publication (`refus = …`, `_echec_publication(…, texte)`), message public de l'agrégateur (`public`), raison
# d'un refus du réseau (`RAISONS`), note d'une miniature refusée (`set_thumbnail`).
# Tâches SANS écran : leur `jobs.Permanent` ne finit que dans le journal des tâches (administration).
SANS_ECRAN = {
    ("voilaclip/comptes.py", "delete_account_files"),   # fichiers d'un espace déjà supprimé
    ("voilaclip/contact.py", "forward"),                 # demande de contact transmise au backend des sites
    # Fin d'un direct : `on_failure` montre le message gardé de `live.echec`, jamais le texte de ces refus.
    ("voilaclip/live.py", "live_finish"),
    ("voilaclip/live.py", "_place_pour"),
    ("voilaclip/worker.py", "_run"),                     # tâche inconnue
}
# Journal des tâches (`Job.error`), lu par l'administration seulement.
FICHIERS_SANS_ECRAN = ("voilaclip/jobs.py", "voilaclip/worker.py", "voilaclip/web/admin")
# Expressions non littérales qu'on sait d'où elles viennent (texte déjà vérifié ailleurs, ou vide).
NON_LITTERALES = {
    "str(exc)",                                   # refus et quotas : clés app.espace.refus|quota (test_langues2)
    "message[:500]",                              # `public_message` : FAILURE_MESSAGES ou un Permanent ci-dessus
    "exc.public",                                 # ZernioError.public / HorsProfil.public : vérifiés ci-dessous
    "getattr(exc, 'public', None)",
    "_media_retire_texte()",                      # clé app.espace.erreur.annulee_media_retire
    "note",                                       # google.set_thumbnail : vérifié ci-dessous
    "result.get('raison')",                       # zernio.RAISONS : vérifiées ci-dessous
    "zernio.HorsProfil.public",
    "refus",                                      # `jobs.Permanent(refus)` : ses valeurs sont lues à part
    "bloque",                                     # reseaux_sociaux.motif : clés app.espace.refus.reseau_* (vérifiées
                                                  # par tests/test_reseaux_nouveaux.py)
}


def _fonction_englobante(arbre: ast.AST) -> dict[ast.AST, str]:
    parents: dict[ast.AST, str] = {}
    for noeud in ast.walk(arbre):
        if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for enfant in ast.walk(noeud):
                if enfant is not noeud:
                    parents.setdefault(enfant, noeud.name)     # la fonction la plus extérieure
    return parents


def _constantes(arbre: ast.Module) -> dict[str, str]:
    sortie = {}
    for noeud in arbre.body:
        if isinstance(noeud, ast.Assign) and len(noeud.targets) == 1 and isinstance(noeud.targets[0], ast.Name) \
                and isinstance(noeud.value, ast.Constant) and isinstance(noeud.value.value, str):
            sortie[noeud.targets[0].id] = noeud.value.value
    return sortie


def _resoudre(noeud: ast.AST, constantes: dict[str, str], inconnues: list[str]) -> list[str]:
    """Les textes qu'une expression peut valoir (une f-chaîne a ses trous remplis par « 12 »)."""
    if isinstance(noeud, ast.Constant):
        return [noeud.value] if isinstance(noeud.value, str) and noeud.value.strip() else []
    if isinstance(noeud, ast.JoinedStr):
        return ["".join(v.value if isinstance(v, ast.Constant) else "12" for v in noeud.values)]
    if isinstance(noeud, ast.Name) and noeud.id in constantes:
        return [constantes[noeud.id]]
    if isinstance(noeud, ast.BoolOp):
        return [texte for valeur in noeud.values for texte in _resoudre(valeur, constantes, inconnues)]
    if isinstance(noeud, ast.IfExp):
        return _resoudre(noeud.body, constantes, inconnues) + _resoudre(noeud.orelse, constantes, inconnues)
    if isinstance(noeud, ast.Call) and getattr(noeud.func, "attr", "") == "t" and noeud.args \
            and isinstance(noeud.args[0], ast.Constant):
        return [i18n.t(noeud.args[0].value, "fr")]          # déjà une clé : son français
    inconnues.append(ast.unparse(noeud))
    return []


def _messages_montres() -> tuple[list[tuple[str, str]], list[str]]:
    """(endroit, texte) de chaque message que le code peut montrer au streamer, et les expressions inconnues."""
    trouves: list[tuple[str, str]] = []
    inconnues: list[str] = []
    for chemin in sorted((ROOT / "voilaclip").rglob("*.py")):
        nom = chemin.relative_to(ROOT).as_posix()
        if nom.startswith(FICHIERS_SANS_ECRAN):
            continue
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        constantes = _constantes(arbre)
        fonctions = _fonction_englobante(arbre)
        classes = {enfant for c in ast.walk(arbre) if isinstance(c, ast.ClassDef) for enfant in c.body}

        def noter(expression: ast.AST, ligne: int, nom: str = nom, constantes: dict = constantes) -> None:
            avant = len(inconnues)
            for texte in _resoudre(expression, constantes, inconnues):
                trouves.append((f"{nom}:{ligne}", texte))
            inconnues[avant:] = [f"{nom}:{ligne} {x}" for x in inconnues[avant:]]

        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Call):
                appel = getattr(noeud.func, "attr", None) or getattr(noeud.func, "id", None)
                if appel == "Permanent" and noeud.args and (nom, fonctions.get(noeud)) not in SANS_ECRAN:
                    noter(noeud.args[0], noeud.lineno)
                if appel == "_echec_publication" and len(noeud.args) >= 2:
                    noter(noeud.args[1], noeud.lineno)
                for mot in noeud.keywords:
                    # `_set(source_id, error=…)`, `update(Job)….values(error=…)`, `ZernioError(…, public=…)`
                    if (mot.arg == "error" and appel in ("_set", "values")) or \
                            (mot.arg == "public" and str(appel).endswith(("Error", "HorsProfil"))):
                        noter(mot.value, noeud.lineno)
            elif isinstance(noeud, ast.Assign):
                for cible in noeud.targets:
                    elements = cible.elts if isinstance(cible, ast.Tuple) else [cible]
                    valeurs = noeud.value.elts if isinstance(noeud.value, ast.Tuple) and len(noeud.value.elts) == \
                        len(elements) else None
                    for rang, element in enumerate(elements):
                        # `x.error = …` ; `refus = …` dans `pipeline.publish` ; `public = …` d'une classe d'erreur
                        montre = (isinstance(element, ast.Attribute) and element.attr == "error") or \
                                 (isinstance(element, ast.Name) and element.id == "refus"
                                  and fonctions.get(noeud) == "publish") or \
                                 (isinstance(element, ast.Name) and element.id == "public" and noeud in classes)
                        if montre:
                            noter(valeurs[rang] if valeurs is not None else noeud.value, noeud.lineno)
                    if isinstance(cible, ast.Name) and cible.id == "RAISONS" and isinstance(noeud.value, ast.Dict):
                        for valeur in noeud.value.values:
                            noter(valeur, noeud.lineno)
            elif isinstance(noeud, ast.Return) and fonctions.get(noeud) == "set_thumbnail" and noeud.value is not None:
                noter(noeud.value, noeud.lineno)
    return trouves, inconnues


def test_aucun_message_montre_au_streamer_n_echappe_au_filtre_erreur():
    """Parcours du code : chaque message qui peut finir à l'écran d'un streamer (motif d'échec, refus et échec de
    publication, raison de l'agrégateur, note de miniature) est reconnu par le filtre `erreur` et traduit en anglais.
    Un message ajouté au code sans sa clé — ou écrit sous une forme que ce test ne sait pas lire — le fait échouer."""
    from voilaclip.web import deps

    trouves, inconnues = _messages_montres()
    restes = [x for x in inconnues if x.split(" ", 1)[1] not in NON_LITTERALES]
    assert restes == [], restes
    textes = {texte for _endroit, texte in trouves}
    assert len(textes) >= 25, len(textes)
    fautes = []
    for endroit, texte in trouves:
        anglais = deps.erreur(texte, "en")
        if deps.erreur(texte, "fr") != texte or anglais == texte or re.search(r"[éèàùçê]|vidéo|réseau", anglais):
            fautes.append((endroit, texte, anglais))
    assert fautes == []
    # Les messages de chaque famille sont bien dans le parcours.
    from voilaclip import pipeline
    from voilaclip.integrations import zernio
    for attendu in (pipeline.PUBLICATION_ECHEC, pipeline.POST_NON_VALIDE, pipeline.BLOQUE_PAR_YOUTUBE,
                    pipeline.VIDEO_NON_PUBLIQUE, pipeline.EN_ATTENTE_DU_RESEAU, zernio.ZernioError.public,
                    zernio.HorsProfil.public, *zernio.RAISONS.values(), "miniature refusée (12)", "espace supprimé",
                    "Compte délié avant la publication.", "Ce réseau n'est pas encore ouvert à la publication."):
        assert attendu in textes, attendu


def test_les_messages_de_publication_gardent_leurs_variables():
    from voilaclip.integrations import zernio
    from voilaclip.web import deps

    assert deps.erreur("miniature refusée (403)", "en") == "thumbnail refused (403)"
    brut = 'YouTube a refusé l\'envoi (403) : {"error": {"code": 403, "message": "quota {x}"}}'
    assert deps.erreur(brut, "en") == 'YouTube refused the upload (403): {"error": {"code": 403, "message": "quota {x}"}}'
    assert deps.erreur(brut, "fr") == brut
    assert deps.erreur(zernio.ZernioError("x").public, "en") == \
        "The publishing service is not responding: try again in a few minutes."
    assert deps.erreur(zernio.RAISONS["auth_expired"], "en") == \
        "This account needs to be linked again from “Linked accounts”."
    assert deps.erreur("espace supprimé", "en") == "workspace deleted"
    # Dans une langue encore sans traduction (repli), jamais une clé nue ni le français.
    for langue in ("es", "de", "it", "pt"):
        texte = deps.erreur("Compte délié avant la publication.", langue)
        assert texte == i18n.t("app.espace3.erreur.compte_delie", langue) and not texte.startswith("app.")


def test_la_note_de_miniature_et_les_motifs_sont_ceux_du_dictionnaire():
    """Le français des clés est exactement celui du code (une retouche d'un côté sans l'autre casse la traduction)."""
    from voilaclip import comptes, pipeline
    from voilaclip.integrations import google, zernio

    fr = _lot("fr")
    assert f'refus = "{fr["app.espace3.erreur.compte_delie"]}"' in Path(pipeline.__file__).read_text("utf-8")
    assert fr["app.espace3.erreur.hors_profil"] == zernio.HorsProfil.public
    assert fr["app.espace3.erreur.service_publication"] == zernio.ZernioError.public
    assert fr["app.espace3.erreur.relier_de_nouveau"] == zernio.RAISONS["auth_expired"]
    assert fr["app.espace3.erreur.compte_refuse"] == zernio.RAISONS["account_issue"]
    assert fr["app.espace3.erreur.video_refusee"] == zernio.RAISONS["user_content"] == zernio.RAISONS["platform_rejected"]
    assert zernio.ECHEC == pipeline.PUBLICATION_ECHEC == i18n.t("app.espace.erreur.publication_echec", "fr")
    assert fr["app.espace3.erreur.miniature_refusee"].replace("{code}", "{resp.status_code}") in \
        Path(google.__file__).read_text("utf-8")
    assert f'error="{fr["app.espace3.erreur.espace_supprime"]}"' in Path(comptes.__file__).read_text("utf-8")


# ---------------------------------------------------------------- règles des réseaux (rédacteur)

def test_les_messages_des_regles_des_reseaux_viennent_des_dictionnaires():
    from voilaclip import copywriter, posts

    codes = [cle.rsplit(".", 1)[1] for cle in _lot("fr") if cle.startswith("app.espace3.regle.")]
    assert len(codes) == 35
    for langue in i18n.LANGS:
        for code in codes:
            attendu = i18n.t(f"app.espace3.regle.{code}", langue, n=5, k=7, a=1, b=2, tag="#shorts", mot="clutch")
            assert copywriter._msg(code, langue, n=5, k=7, a=1, b=2, tag="#shorts", mot="clutch") == attendu
    # Le français d'avant (copywriter.MESSAGES) : inchangé.
    assert copywriter._msg("titre_long", "fr", k=120, n=100) == "Titre trop long : 120 caractères pour 100 au plus."
    assert copywriter._msg("premiere_ligne", "en", n=125) == \
        "First line cut to 125 characters: it is what people read before \"more\"."
    assert copywriter._msg("titre_vide", "") == "Il manque le titre."
    # Les écarts d'un post vide, dans la langue demandée (es, de, it, pt : leurs textes dès qu'ils sont écrits).
    for langue in i18n.LANGS:
        ecarts = copywriter.check_fields("youtube", {"title": "", "description": "", "hashtags": []}, lang=langue)
        assert ecarts[0] == i18n.t("app.espace3.regle.titre_vide", langue)
        assert i18n.t("app.espace3.regle.description_vide", langue) in ecarts
    # Le message TikTok de `posts.check` passe aussi par `_msg`.
    assert copywriter._msg("tiktok_accords", "en") == i18n.t("app.espace3.regle.tiktok_accords", "en")
    assert callable(posts.check)


# ---------------------------------------------------------------- formats et versions

def test_milliers_nombres_dates_et_pourcentages_dans_la_langue():
    from datetime import UTC, datetime

    from voilaclip.web import deps

    assert [i18n.milliers(95444, langue) for langue in i18n.LANGS] == \
        ["95 444", "95,444", "95.444", "95.444", "95.444", "95 444"]
    assert i18n.milliers(0, "en") == "0" and i18n.milliers(999, "fr") == "999" and i18n.milliers(None, "fr") == "0"
    assert i18n.t("app.espace3.format.pourcent_html", "fr", n=86) == "86&nbsp;%"
    assert i18n.t("app.espace3.format.pourcent_html", "en", n=86) == "86%"
    quand = datetime(2026, 11, 15, 15, 55, tzinfo=UTC)
    environnement = deps.templates.env
    gabarit = environnement.from_string("{{ q | date_heure }}|{{ q | date }}|{{ q | jour }}")
    for langue, attendu in (("fr", "15/11/2026 16:55|15/11/2026 16:55|15/11/2026"),
                            ("en", "Nov 15, 2026, 4:55 PM|15/11/2026 16:55|Nov 15, 2026")):
        assert gabarit.render(q=quand, lang=langue, fuseau="Europe/Paris") == attendu, langue
    assert deps.emotion("colère", "en") == "anger" and deps.emotion("colère", "fr") == "colère"
    assert deps.emotion("joie", "en") == i18n.t("app.espace.etiquette.joie", "en")
    assert deps.emotion("neutre", "fr") == "neutre" and deps.emotion("inconnue", "en") == "inconnue"


def test_les_pages_chargent_la_version_en_cours_des_scripts():
    gabarits = ROOT / "voilaclip" / "web" / "templates"
    for nom in ("app/videos.html", "app/source.html", "app/short.html", "app/dashboard.html"):
        texte = (gabarits / nom).read_text(encoding="utf-8")
        assert "/static/js/app.js?v=3" in texte and "app.js?v=2" not in texte, nom
    assert not [p for p in gabarits.rglob("*.html") if "app.js?v=2" in p.read_text(encoding="utf-8")]


def test_les_gabarits_de_la_passe_sont_declares_traduits():
    from scripts import textes_en_dur

    for nom in ("tableau.html", "videos.html", "_mes_videos.html", "_import_liste.html", "_import_auto.html",
                "_shorts_lot.html", "_case_short.html", "_date_ligne.html", "source.html", "short.html",
                "_short_partage.html", "_conseils_short.html"):
        assert f"voilaclip/web/templates/app/{nom}" in textes_en_dur.TRADUITS, nom
    assert textes_en_dur.controler() == []
