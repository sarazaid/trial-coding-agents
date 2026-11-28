"""Jeux reconnus d'après les jeux les plus regardés sur Twitch (voilaclip/assets/jeux_twitch.json) en plus de la
liste écrite de voilaclip/jeux_connus.py : la liste écrite prime, rien n'est deviné, jamais deux jeux pour un titre.

Aucun appel réseau : le relevé est le fichier du dépôt ; `scripts/jeux_twitch.py` (qui le refait par l'API Helix)
n'est lancé par aucun test."""
import json
import re

from voilaclip import jeu, jeux_connus


def nom(titre):
    return getattr(jeux_connus.in_title(titre), "name", None)


# ------------------------------------------------------------------ le relevé rangé dans le dépôt

def test_le_releve_twitch_est_range_avec_sa_date_et_sa_source():
    releve = json.loads(jeux_connus.RELEVE.read_text(encoding="utf-8"))
    assert releve["date_du_releve"] == "2026-11-18"
    assert "Get Top Games" in releve["source"] and "helix/games/top" in releve["source"]
    jeux = releve["jeux"]
    assert len(jeux) == 371                                           # 400 catégories, 29 écartées
    assert jeux[0] == {"id": "1867279146", "nom": "Grand Theft Auto VI", "igdb": "52189"}   # l'ordre de Twitch
    assert len({j["id"] for j in jeux}) == len(jeux)                  # aucun doublon
    for j in jeux:
        assert set(j) == {"id", "nom", "igdb"} and re.fullmatch(r"\d+", j["id"]), j
        assert j["nom"] == " ".join(j["nom"].split()) and jeu.est_un_jeu(j["nom"]), j["nom"]
    noms = {j["nom"] for j in jeux}
    for pas_un_jeu in ("Just Chatting", "IRL", "Slots", "Virtual Casino", "Art", "ASMR", "Music", "Retro", "GRWM",
                       "Tabletop RPGs", "Kings League", "Games + Demos", "Food & Drink"):
        assert pas_un_jeu not in noms, pas_un_jeu
    assert {"SEKIRO: SHADOWS DIE TWICE", "Chess", "Trackmania", "Deadlock"} <= noms   # « SEKIRO » sans l'espace de tête


def test_les_categories_du_releve_qui_ne_sont_pas_des_jeux():
    for categorie in ("GRWM", "grwm", "Tabletop RPGs", "Kings League", "Jeux de rôle sur table"):
        assert not jeu.est_un_jeu(categorie) and jeu.de_la_categorie(categorie) is None, categorie
        assert jeux_connus.in_category(categorie) is None and nom(f"{categorie} | ce soir") is None, categorie
    for connu in jeux_connus.KNOWN:                                   # aucun jeu reconnu n'est une non-catégorie
        assert jeu.est_un_jeu(connu.name), connu.name


# ------------------------------------------------------------------ la liste reconnue : écrite + relevé

def test_la_liste_ecrite_prime_et_le_releve_complete():
    assert jeux_connus.KNOWN == jeux_connus.ECRITS + jeux_connus.TWITCH
    assert len(jeux_connus.TWITCH) == 248 and all(g.releve for g in jeux_connus.TWITCH)
    assert not any(g.releve for g in jeux_connus.ECRITS)
    ecrits = {jeux_connus._norm(g.name) for g in jeux_connus.ECRITS}
    for g in jeux_connus.TWITCH:
        assert jeux_connus._norm(g.name) not in ecrits and not jeux_connus.couvert(g.name), g.name
        assert (g.names, g.hashtags, g.twitch) == ((), (), ()), g.name
    # Chaque jeu du relevé que la liste écrite couvre y garde son nom, ses écritures et ses hashtags.
    for categorie, attendu in {"League of Legends": "League of Legends", "Grand Theft Auto V": "GTA V",
                               "Counter-Strike": "Counter-Strike 2", "ELDEN RING": "Elden Ring",
                               "The Binding of Isaac: Repentance": "The Binding of Isaac", "ROBLOX": "Roblox",
                               "PUBG: BATTLEGROUNDS": "PUBG", "Red Dead Redemption II": "Red Dead Redemption 2",
                               "Grand Theft Auto VI": "GTA VI", "The Sims 3": "Les Sims",
                               "The Outlast Trials": "Outlast", "Pokémon Platinum Version": "Pokémon"}.items():
        assert jeux_connus.in_category(categorie).name == attendu, categorie
        assert not jeux_connus.in_category(categorie).releve, categorie
    assert jeux_connus.couvert("Overwatch") and jeux_connus.in_category("Overwatch") is None   # écriture d'Overwatch 2
    # Chaque jeu se reconnaît sous son nom, dans un titre comme en catégorie, et n'y est que lui.
    for g in jeux_connus.KNOWN:
        assert jeux_connus.in_title(g.name) is g and jeux_connus.in_category(g.name) is g, g.name


def test_un_titre_qui_nomme_un_jeu_du_releve():
    for titre, attendu in {
        "On découvre Marvel Rivals ce soir": "Marvel Rivals",
        "ARC Raiders en duo avec le chat": "ARC Raiders",
        "Première fois sur Hogwarts Legacy !": "Hogwarts Legacy",
        "Kingdom Come: Deliverance II - épisode 3": "Kingdom Come: Deliverance II",
        "Diablo II: Resurrected, enfin": "Diablo II: Resurrected",          # pas Diablo IV de la liste écrite
        "speedrun grand theft auto: san andreas": "Grand Theft Auto: San Andreas",
        "The Elder Scrolls V: Skyrim - Special Edition moddé": "The Elder Scrolls V: Skyrim - Special Edition",
        "R.E.P.O. avec les potes": "R.E.P.O.",
        # La liste écrite garde ses écritures : « GTA 6 », « Red Dead Redemption II ».
        "GTA 6 ce soir": "GTA VI", "Grand Theft Auto VI enfin": "GTA VI", "Red Dead Redemption II": "Red Dead Redemption 2",
        "Overwatch ranked": "Overwatch 2", "Trackmania | Il faut finir quelques maps": "Trackmania",
    }.items():
        assert nom(titre) == attendu, titre
    marvel = jeux_connus.in_title("On découvre Marvel Rivals ce soir")
    assert jeux_connus.hashtags_of(marvel) == ["#marvelrivals"] and jeux_connus.written_short("Marvel Rivals", marvel) == ""
    assert jeux_connus.list_short(marvel) == ""
    heroes = jeux_connus.in_title("Heroes of Might and Magic III: The Restoration of Erathia")
    assert heroes.releve and jeux_connus.hashtags_of(heroes) == []      # nom trop long : aucun hashtag


def test_un_mot_court_du_releve_ne_compte_que_seul():
    for titre, attendu in {
        "Chess | entraînement": "Chess", "[PEAK] avec les potes": "PEAK", "Tibia !": "Tibia", "Soirée cartes #Poker": "Poker",
        "osu!": "osu!", "DayZ - survie": "DayZ",
        "Soirée Chess avec le chat": None, "On atteint le peak de viewers": None, "Un poker entre amis": None,
        "Le tibia en vrac": None,
    }.items():
        assert nom(titre) == attendu, titre
    assert jeux_connus.in_title("Chess | entraînement").short == ("Chess",)


def test_un_mot_de_tous_les_jours_du_releve_cede_la_place():
    for titre, attendu in {
        "MARATHON 24H | Trackmania": "Trackmania", "[MARATHON] Trackmania": "Trackmania",
        "Marathon de 12 h sur Celeste Classic": "Celeste", "Deadlock puis Fortnite": "Fortnite",
        "The finals de la coupe, ce soir": None, "Schedule: I'm live Monday": None, "Marathon du dimanche": None,
        "[Deadlock] ranked": "Deadlock", "THE FINALS | ranked": "THE FINALS",
        "[Marathon] [Deadlock]": None,                                      # deux mots de tous les jours : ambigu
    }.items():
        assert nom(titre) == attendu, titre


def test_jamais_deux_jeux_pour_un_titre_et_rien_n_est_devine():
    for titre in ("Marvel Rivals puis ARC Raiders", "Fortnite et Hogwarts Legacy", "Chess | Poker",
                  "Minecraft ou Marvel Rivals ?", "[PEAK] Fortnite"):
        assert nom(titre) is None, titre
    # Le streamer de référence : son titre ne nomme pas le jeu, rien n'est deviné.
    for titre in ("[MODE CHILL SANS CAM] Il faut finir quelques maps [1/75]", "Le meilleur Support que tu n'a jamais vu…",
                  "Soirée découverte d'un jeu indé", "Soirée détente", "Nouveau jeu découverte", "Silent Hill Homecoming",
                  "Just Chatting et GRWM", ""):
        assert nom(titre) is None, titre
    # Un nom qui en contient un autre : le plus long l'emporte (GTA VI de la liste écrite, épisode du relevé).
    assert nom("Grand Theft Auto IV, la nostalgie") == "Grand Theft Auto IV"
    assert nom("The Elder Scrolls V: Skyrim") == "The Elder Scrolls V: Skyrim"


def test_une_categorie_du_releve_se_compare_en_entier():
    assert jeux_connus.in_category("Marvel Rivals").name == "Marvel Rivals"
    assert jeux_connus.in_category("marvel   rivals").name == "Marvel Rivals"
    for categorie in ("Marvel Rivals 2", "Chess Ultra", "Deadlock Arena", "Grand Theft Auto VII"):
        assert jeux_connus.in_category(categorie) is None, categorie       # un autre jeu, qui commence pareil
    # Le chapitre d'une VOD garde le nom écrit par Twitch ; le hashtag n'en est tiré que s'il reste raisonnable.
    marvel = jeu.de_la_categorie("Marvel Rivals")
    assert (marvel.nom, marvel.hashtags, marvel.court(), marvel.connu.releve) == ("Marvel Rivals", ("#marvelrivals",),
                                                                                  "Marvel Rivals", True)
    skyrim = jeu.de_la_categorie("The Elder Scrolls V: Skyrim Special Edition")
    assert (skyrim.nom, skyrim.hashtags, skyrim.court()) == ("The Elder Scrolls V: Skyrim Special Edition", (), "")
    gta = jeu.de_la_categorie("Grand Theft Auto VI")
    assert (gta.nom, gta.hashtags[:2], gta.court()) == ("GTA VI", ("#gtavi", "#gta6"), "GTA VI")


def test_jeux_du_releve_ecarte_ce_que_la_liste_ecrite_couvre():
    entrees = [{"nom": "  Marvel   Rivals "}, {"nom": "Marvel Rivals"}, {"nom": "League of Legends"},
               {"nom": "Dark Souls III"}, {"nom": "Overwatch"}, {"nom": "Rust"}, {"nom": "原神"}, {"nom": "SILENT HILL ƒ"},
               {"nom": ""}, {"id": "1"}, "pas une entrée", None, {"nom": "Chess"}, {"nom": "Marathon"},
               {"nom": "Gaming Late at Night"}, {"nom": "Big Adventure Story"}]
    jeux = jeux_connus.jeux_du_releve(entrees)
    assert [(g.name, g.short) for g in jeux] == [("Marvel Rivals", ()), ("Chess", ("Chess",)), ("Marathon", ("Marathon",)),
                                                 ("Gaming Late at Night", ("Gaming Late at Night",)),
                                                 ("Big Adventure Story", ())]
    assert jeux_connus.jeux_du_releve(None) == () and jeux_connus.jeux_du_releve({"nom": "x"}) == ()


def test_un_releve_absent_ou_illisible_ne_casse_rien(tmp_path):
    assert jeux_connus.lire_releve(tmp_path / "absent.json") == {}
    casse = tmp_path / "casse.json"
    casse.write_text("{pas du json", encoding="utf-8")
    assert jeux_connus.lire_releve(casse) == {}
    casse.write_text("[1, 2]", encoding="utf-8")
    assert jeux_connus.lire_releve(casse) == {}
    assert jeux_connus.jeux_du_releve(jeux_connus.lire_releve(casse).get("jeux")) == ()
