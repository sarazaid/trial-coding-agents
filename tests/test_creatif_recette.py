"""Lot « créatif » : la recette d'effets calculée pour chaque type de moment, son dosage, ses modifications par
le streamer, sa ligne de temps (gel, ralenti, accéléré, coupe) et son graphe. Fonctions pures : ni ffmpeg, ni
base. Le rendu réel est dans tests/test_creatif_ecrans.py ; le montage d'avant, figé, dans tests/test_creatif.py."""
from __future__ import annotations

from itertools import pairwise

import pytest

from voilaclip.media import effets, montage, render, subtitles

FORTS = {nom for nom, e in effets.CATALOGUE.items() if e.fort}
MOTS = [{"w": "Non", "s": 10.2, "e": 10.5}, {"w": "non", "s": 10.6, "e": 10.9}, {"w": "c'est", "s": 11.4, "e": 11.6},
        {"w": "pas", "s": 11.6, "e": 11.8}, {"w": "possible", "s": 11.8, "e": 12.4}]


def mots(*paires):
    """Mots horodatés : ("texte", début) ; chaque mot dure 0,3 s."""
    return [{"w": w, "s": s, "e": s + 0.3} for w, s in paires]


def ctx(labels, **kw):
    base = {"start": 10.0, "end": 40.0, "peak": 26.0, "labels": list(labels), "lang": "fr"}
    base.update(kw)
    return effets.Contexte(**base)


def noms(recette):
    return [e["nom"] for e in recette]


def le(recette, nom):
    return next(e for e in recette if e["nom"] == nom)


# ---------------------------------------------------------------- la recette calculée

def test_sobre_est_le_montage_de_toujours():
    sobre = effets.calculer(ctx(["death"], rejouer=True), "sobre")
    assert noms(sobre) == ["zoom_lent", "rejouer"] and le(sobre, "zoom_lent")["reglages"] == {}
    assert noms(effets.calculer(ctx(["laugh"]), "sobre")) == ["zoom_lent"]
    # Le morceau d'une recette sobre ne demande rien de plus que le montage d'origine : graphe d'origine.
    stack = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3], action_x=0.42)
    assert effets.composer(sobre, start=10.0, end=40.0, layout=stack, mots=MOTS) is None


def test_un_moment_sans_pic_net_reste_sobre_dans_tous_les_styles():
    plat = ctx(["motion"], signals={"motion": 0.4, "loud": 0.3})
    assert effets.genre(plat) == ""
    for style in effets.STYLES:
        assert noms(effets.calculer(plat, style)) == ["zoom_lent"]
    # Un marqueur du streamer, lui, dit qu'il y a quelque chose : un zoom d'appui, sans rien inventer d'autre.
    assert sorted(noms(effets.calculer(ctx(["marker"]), "dynamique"))) == ["zoom_appui", "zoom_lent"]


def test_dynamique_chaque_signal_a_son_effet():
    # Mort lue à l'écran : gel d'image au pic, étiquette « RIP », pas de moment rejoué.
    mort = effets.calculer(ctx(["death"], rejouer=True), "dynamique")
    assert set(noms(mort)) == {"zoom_lent", "gel", "mot"} and le(mort, "gel")["repere"] == "pic"
    assert le(mort, "mot")["reglages"]["texte"] == "RIP" and le(mort, "zoom_lent")["reglages"]["montee"] == 2.5
    # Le cercle : seulement quand le point d'action est connu, et le gel se cale sur l'instant de l'action.
    vise = effets.calculer(ctx(["death"], action=(540.0, 1300.0), action_t=25.4), "dynamique")
    assert le(vise, "cercle")["reglages"]["x"] == 540 and le(vise, "gel")["t"] == le(vise, "cercle")["t"] == 25.4
    assert "cercle" not in noms(mort) and "fleche" not in noms(mort)
    # Victoire : ralenti AU pic si personne ne parle, sinon zoom d'appui (jamais de ralenti sur la voix).
    gagne = effets.calculer(ctx(["victory"]), "dynamique")
    assert {"ralenti", "mot", "emoji"} <= set(noms(gagne)) and le(gagne, "mot")["reglages"]["texte"] == "GG"
    assert le(gagne, "emoji")["reglages"]["emoji"] == "trophee"
    parle = effets.calculer(ctx(["victory"], words=mots(("on", 25.7), ("gagne", 26.1))), "dynamique")
    assert "ralenti" not in noms(parle) and "zoom_appui" in noms(parle)
    assert le(parle, "mot")["reglages"]["texte"] == "GAGNÉ !"            # le mot réellement dit l'emporte
    # Cri : secousse et zoom d'appui au même instant ; aucun mot si personne n'en a dit.
    cri = effets.calculer(ctx(["scream"], visage=True), "dynamique")
    assert {"secousse", "zoom_appui", "emoji"} <= set(noms(cri)) and "mot" not in noms(cri)
    assert le(cri, "secousse")["t"] == le(cri, "zoom_appui")["t"] == 26.0
    assert le(cri, "zoom_appui")["reglages"]["foyer"] == "visage" and le(cri, "emoji")["reglages"]["emoji"] == "peur"
    dit = effets.calculer(ctx(["rage"], words=mots(("mais", 25.2), ("quoi", 25.6))), "dynamique")
    assert le(dit, "mot")["reglages"]["texte"] == "QUOI ?!" and le(dit, "emoji")["reglages"]["emoji"] == "rage"
    # Rire : zoom sur le visage et un émoji.
    rire = effets.calculer(ctx(["drole", "laugh"], visage=True), "dynamique")
    assert sorted(noms(rire)) == ["emoji", "zoom_appui", "zoom_lent"]
    assert le(rire, "emoji")["reglages"]["emoji"] == "rire" and le(rire, "zoom_appui")["reglages"]["foyer"] == "visage"


def test_dejante_plus_d_effets_memes_plafonds():
    mort = effets.calculer(ctx(["death"], rejouer=True, action=(500.0, 1200.0), action_t=26.0), "dejante")
    assert {"flash", "gel", "fleche", "mot", "emoji", "rejouer"} <= set(noms(mort))
    assert le(mort, "emoji")["reglages"] == {"emoji": "mort", "nombre": 3, "duree": 0.9}
    gagne = effets.calculer(ctx(["victory"], rejouer=True), "dejante")
    assert "ralenti" in noms(gagne) and "rejouer" not in noms(gagne)      # jamais deux ralentis du même instant


def test_compilation_carton_calcule_et_passage_creux():
    compilation = ctx(["compilation", "death", "victory"], compilation=True, essais=3, start=91.0, end=105.0,
                      peak=100.0)
    carton = le(effets.calculer(compilation, "dynamique"), "carton")
    assert carton["repere"] == "compilation" and carton["reglages"]["texte"] == "3 essais plus tard…"
    assert le(effets.calculer(compilation, "sobre"), "carton")["reglages"]["texte"] == ""    # le carton d'origine
    en = ctx(["compilation", "death", "victory"], compilation=True, essais=4, lang="en", start=91.0, end=105.0,
             peak=100.0)
    assert le(effets.calculer(en, "dynamique"), "carton")["reglages"]["texte"] == "4 tries later…"
    # Un moment long avec 7 s sans un mot avant le pic : accéléré (dynamique), coupé derrière un carton (déjanté).
    long = {"start": 0.0, "end": 40.0, "peak": 30.0,
            "words": mots(("bon", 1.0), ("on", 4.0), ("y", 4.4), ("va", 4.8), ("attends", 13.0), ("regarde", 18.0),
                          ("ça", 22.5), ("non", 29.6))}
    assert effets.creux(ctx(["death"], **long)) == (5.5, 12.6)
    vite = le(effets.calculer(ctx(["death"], **long), "dynamique"), "accelere")
    assert vite["reglages"] == {"de": 5.5, "a": 12.6, "vitesse": 2.5}
    ellipse = le(effets.calculer(ctx(["death"], **long), "dejante"), "carton")
    assert ellipse["reglages"]["coupe"] == [5.5, 12.6]
    assert ellipse["reglages"]["texte"] == "Quelques instants plus tard…"
    assert effets.creux(ctx(["death"], start=0.0, end=40.0, peak=30.0)) is None      # sans transcription : rien
    court = dict(long, end=25.0, peak=20.0)
    assert effets.creux(ctx(["death"], **court)) is None                              # moment court : rien


def test_dosage_budget_ecart_eclairs_emojis():
    """Même saturé d'événements et de mots forts, un short tient son budget : pas plus d'effets forts que le
    style n'en permet, jamais deux gestes forts à moins de 3 s, un éclair par seconde au plus."""
    evenements = [{"t": 11.0 + 1.3 * k, "kind": "death" if k % 2 else "kill", "conf": 0.9} for k in range(22)]
    paroles = mots(*[("quoi", 10.5 + 1.7 * k) for k in range(17)])
    for labels in (["death"], ["victory"], ["scream"], ["laugh"], ["marker"]):
        for style, plafond in (("dynamique", 4), ("dejante", 8)):
            recette = effets.calculer(ctx(labels, events=evenements, words=paroles, rejouer=True, visage=True), style)
            forts = [e for e in recette if e["nom"] in FORTS]
            assert 1 <= len(forts) <= plafond == effets.budget(style, 30.0), (labels, style, noms(recette))
            instants = sorted({e["t"] for e in forts if e["nom"] != "rejouer"})
            assert all(b - a >= effets.ECART_FORTS for a, b in pairwise(instants))
            eclairs = sorted(e["t"] for e in recette if e["nom"] == "flash")
            assert all(b - a >= 1.0 for a, b in pairwise(eclairs))
            assert sum(1 for e in recette if e["nom"] == "emoji") <= effets.MAX_EMOJIS[style]
            assert all(10.0 <= e["t"] <= 40.0 for e in recette)
    assert [effets.budget("sobre", 30), effets.budget("dynamique", 20), effets.budget("dynamique", 62),
            effets.budget("dejante", 20), effets.budget("dejante", 40)] == [0, 3, 5, 6, 8]


def test_un_mot_d_appui_n_est_jamais_invente():
    assert effets.mot_du_pic(ctx(["scream", "loud"]), 26.0) == ""                    # ni dit, ni montré par le jeu
    assert effets.mot_du_pic(ctx(["scream", "death"]), 26.0) == "RIP"                # le jeu l'a montré
    assert effets.mot_du_pic(ctx(["fail"], lang="en"), 26.0) == "FAIL!"
    assert effets.mot_du_pic(ctx(["death"], words=mots(("let's", 26.2), ("go", 26.5))), 26.0) == "LET'S GO !"
    assert effets.mot_du_pic(ctx(["death"], words=mots(("quoi", 12.0))), 26.0) == "RIP"   # dit trop loin du pic
    saisi = effets.reglages_d_ajout("mot", {"texte": "  trop   fort   les gars vraiment  "})
    assert saisi["texte"] == "TROP FORT LES GA"


# ---------------------------------------------------------------- la recette gardée et modifiée

def test_recette_du_short_style_retrait_ajout():
    assert effets.lire({}) is None and effets.lire({"hooks": ["X"]}) is None      # short d'avant : pas de recette
    assert effets.style_de(None, {}) == "dynamique" and effets.style_de(None, {"montage_style": "sobre"}) == "sobre"
    assert effets.style_de({"style": "dejante"}, {"montage_style": "sobre"}) == "dejante"
    contexte = ctx(["death"], rejouer=True)
    recette = effets.preparer(effets.nouvelle(), contexte, "dynamique")
    assert recette["applique"] == "dynamique" and recette["net"] and not recette["attente"]
    assert {"zoom_lent", "gel", "mot"} == set(noms(recette["effets"]))
    # Retirer un effet fige la liste : le prochain montage ne le repose pas.
    gel = le(recette["effets"], "gel")["id"]
    sans = effets.retirer(recette, gel)
    assert sans["modifie"] and sans["attente"] and "gel" not in noms(sans["effets"])
    assert "gel" not in noms(effets.preparer(sans, contexte, "dynamique")["effets"])
    assert effets.retirer(recette, "inconnu") is recette
    # Ajouter à un repère : l'instant est résolu au montage, dans la fenêtre du moment.
    plus = effets.ajouter(sans, "flash", "avant_pic")
    plus = effets.ajouter(plus, "mot", "fin", {"texte": "gg wp"})
    monte = effets.preparer(plus, contexte, "dynamique")
    ajoutes = [e for e in monte["effets"] if not e["auto"]]
    assert [(e["nom"], e["t"]) for e in ajoutes] == [("flash", 23.5), ("mot", 38.8)]
    assert ajoutes[1]["reglages"]["texte"] == "GG WP" and all(e["son"] == "" for e in monte["effets"])
    # Changer de style : les effets automatiques sont recalculés, les ajouts du streamer restent.
    autre = effets.preparer(effets.changer_style(monte, "sobre"), contexte, "sobre")
    assert sorted(noms(autre["effets"])) == ["flash", "mot", "rejouer", "zoom_lent"] and not autre["modifie"]
    # Refus : effet qui ne s'ajoute pas à la main, repère inconnu, mot vide, trop d'ajouts.
    for nom, repere, saisie in (("accelere", "pic", {}), ("gel", "milieu", {}), ("mot", "pic", {"texte": " "})):
        with pytest.raises(ValueError):
            effets.ajouter(recette, nom, repere, saisie)
    pleine = recette
    for _ in range(effets.MAX_AJOUTS):
        pleine = effets.ajouter(pleine, "flash", "debut")
    with pytest.raises(ValueError, match="trop"):
        effets.ajouter(pleine, "flash", "fin")
    assert effets.instant("debut", 10, 40, 26) == 10.8 and effets.instant("fin", 10, 40, 26) == 38.8
    assert effets.instant("avant_pic", 10, 40, 11) == 10.5 and effets.instant("apres_pic", 10, 40, 39.5) == 39.5


def test_un_insert_dont_le_media_est_supprime_quitte_la_recette():
    contexte = ctx(["laugh"])
    recette = effets.ajouter(effets.nouvelle("sobre"), "insert", "apres_pic", {"media": "abc", "mode": "incrustation"})
    assert "insert" in noms(effets.preparer(recette, contexte, "sobre", {"abc": {"kind": "image"}})["effets"])
    assert "insert" not in noms(effets.preparer(recette, contexte, "sobre", {})["effets"])
    with pytest.raises(ValueError, match="media"):
        effets.ajouter(effets.nouvelle(), "insert", "pic", {})


# ---------------------------------------------------------------- la ligne de temps

def test_ligne_de_temps_gel_ralenti_accelere_coupe():
    t = effets.ligne_de_temps([effets._effet("gel", 26.0, "pic", duree=0.7)], 10.0, 40.0)
    assert not t.simple and t.duree == 30.7 and t.sortie(26.0) == 16.0 and t.sortie(26.5) == 17.2
    assert [(s.a, s.b, s.pause) for s in t.segments] == [(10.0, 26.0, 0.7), (26.0, 40.0, 0.0)]
    # Un gel ne coupe pas un mot : il glisse au bord du mot en cours.
    dedans = [effets._effet("gel", 26.0, "pic", duree=0.7)]
    assert effets.ligne_de_temps(dedans, 10.0, 40.0, [{"w": "non", "s": 25.9, "e": 26.3}]).segments[0].b == 25.88
    ralenti = [effets._effet("ralenti", 26.0, "pic", avant=0.5, apres=0.7, vitesse=0.5)]
    t = effets.ligne_de_temps(ralenti, 10.0, 40.0)
    assert t.duree == 31.2 and t.sortie(25.5) == 15.5 and t.sortie(26.0) == 16.5 and t.sortie(26.7) == 17.9
    vite = [effets._effet("accelere", 15.0, de=15.0, a=20.0, vitesse=2.5)]
    assert effets.ligne_de_temps(vite, 10.0, 40.0).duree == 27.0
    coupe = [effets._effet("carton", 15.0, coupe=[15.0, 21.0], duree=1.3, texte="Plus tard…")]
    t = effets.ligne_de_temps(coupe, 10.0, 40.0)
    assert t.coupes and t.duree == 25.3 and t.sortie(15.0) == 5.0 and t.sortie(18.0) == 6.3 and t.sortie(21.0) == 6.3
    # Les mots suivent : décalés après une pause, perdus dans une coupe.
    paroles = mots(("avant", 14.0), ("coupe", 17.0), ("apres", 22.0))
    assert [(w["w"], w["s"]) for w in t.mots(paroles)] == [("avant", 4.0), ("apres", 7.3)]
    # Deux effets de temps qui se marchent dessus : le premier posé reste, l'autre est écarté (et dit pourquoi).
    conflit = [effets._effet("ralenti", 26.0, "pic", avant=0.5, apres=0.7, vitesse=0.5),
               effets._effet("gel", 26.2, duree=0.7)]
    t = effets.ligne_de_temps(conflit, 10.0, 40.0)
    assert conflit[1]["ignore"] == "conflit" and t.duree == 31.2
    assert effets.ligne_de_temps([], 10.0, 40.0).simple


def test_instant_du_short_avec_la_ligne_de_temps():
    plan = [montage.Piece("clip", 10.0, 40.0, 26.0), montage.replay_piece(26.0, 600.0)]
    t = effets.ligne_de_temps([effets._effet("gel", 20.0, duree=0.7)], 10.0, 40.0)
    assert effets.instant_short(plan, {}, 26.0, 0.6) == montage.short_time(plan, 26.0, 0.6) == 16.6
    assert effets.instant_short(plan, {0: t}, 26.0, 0.6) == 17.3
    assert effets.instant_short(plan, {0: t}, 15.0, 0.6) == 5.6
    recette = {"effets": [{**effets._effet("gel", 20.0, duree=0.7), "ts_morceau": 10.0},
                          effets._effet("rejouer", 40.0, "fin")]}
    dates = {e["nom"]: e.get("ts") for e in effets.dater(recette, plan, {0: t}, 0.6)["effets"]}
    assert dates == {"gel": 10.6, "rejouer": 31.3}
    # Le plan suit la recette : le moment rejoué seulement si elle le porte ; le carton d'une compilation, son texte.
    rejoue = montage.replay_piece(26.0, 600.0)
    sobre = {"effets": effets.calculer(ctx(["death"], rejouer=True), "sobre")}
    dynamique = {"effets": effets.calculer(ctx(["death"], rejouer=True), "dynamique")}
    assert [p.role for p in effets.ajuster_plan(plan, sobre, rejoue)] == ["clip", "ralenti"]
    assert [p.role for p in effets.ajuster_plan(plan, dynamique, rejoue)] == ["clip"]
    compilation = montage.plan_compilation([
        {"role": "mort", "start": 10.0, "end": 14.0, "peak": 12.6}, {"role": "mort", "start": 40.0, "end": 44.0,
                                                                      "peak": 42.6},
        {"role": "mort", "start": 70.0, "end": 74.0, "peak": 72.6},
        {"role": "reussite", "start": 91.0, "end": 105.0, "peak": 100.0}])
    recette = {"effets": effets.calculer(ctx(["compilation", "death", "victory"], compilation=True, essais=3,
                                             start=91.0, end=105.0, peak=100.0), "dynamique")}
    carton = next(p for p in effets.ajuster_plan(compilation, recette) if p.role == "carton")
    assert carton.text == "3 essais plus tard…"
    sans_carton = effets.retirer(recette, le(recette["effets"], "carton")["id"])
    assert "carton" not in [p.role for p in effets.ajuster_plan(compilation, sans_carton)]


# ---------------------------------------------------------------- le graphe et les dessins

def test_graphe_des_effets_et_emplacements():
    stack = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3], action_x=0.42)
    recette = effets.calculer(ctx(["death"], action=(540.0, 1300.0), action_t=26.0, visage=True), "dejante")
    m = effets.composer(recette, start=10.0, end=40.0, layout=stack, mots=MOTS, action=(540.0, 1300.0))
    assert m is not None and m.duree == 30.9
    graphe = effets.graphe(m, stack, 1920, 1080, action_x=0.42, ass_name="p0.ass")
    for attendu in ("setpts='(if(lt(T,16.0000)", "fps=30", "zoompan=z='1+", "hue=s=0.15:enable='between(t,16.000",
                    "drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85", "overlay=x=", "subtitles=p0.ass:fontsdir=fonts",
                    "asplit=2", "apad=pad_dur=0.900", "concat=n=2:v=0:a=1", "loudnorm=I=-14"):
        assert attendu in graphe, attendu
    assert graphe.count("drawbox") == 3 and len(m.calques) == 3            # un éclair, trois émojis
    # Le son d'origine n'est mêlé à rien tant qu'aucun effet ne porte de son (lot « son »).
    assert "amix" not in graphe and m.sons == []
    ass = m.habiller(subtitles.build_ass(m.temps.mots(MOTS), 0.0, m.duree, subtitle_y=stack.subtitle_y))
    assert "Style: Mot," in ass and "RIP" in ass and "\\p1" in ass
    # Rien sur les sous-titres ni sur la webcam : le mot et l'émoji sont dans le jeu, sous les sous-titres.
    z = effets.zones(stack)
    for cle in ("mot", "emoji"):
        assert z[cle][1] - 100 > stack.subtitle_y + 110 and z[cle][1] > stack.cam_out_h
    for mise in (render.choose_layout(1920, 1080, None), render.choose_layout(1080, 1920, None)):
        z = effets.zones(mise)
        for cle in ("mot", "mot_tot", "emoji", "emoji_tot"):
            assert abs(z[cle][1] - mise.subtitle_y) >= 180, (mise.kind, cle)
    # Un point d'action n'est montré que s'il est dans le cadre du jeu.
    assert effets.point_du_short(stack, 1920, 1080, (0.42, 0.5), 0.42) is not None
    assert effets.point_du_short(stack, 1920, 1080, (0.99, 0.5), 0.42) is None
    assert effets.point_du_short(stack, 1920, 1080, None) is None


def test_le_point_d_entree_du_mixage_est_pret_pour_le_lot_son(env):
    """Chaque effet porte une clé `son`, vide ici. Dès qu'elle nomme un effet sonore de media.sfx, il est mêlé
    au morceau à l'instant de l'effet, sous la voix."""
    stack = render.choose_layout(1920, 1080, [0.75, 0.0, 0.25, 0.3])
    recette = effets.calculer(ctx(["scream"]), "dynamique")
    assert all(e["son"] == "" for e in recette)
    le(recette, "zoom_appui")["son"] = "whoosh"
    le(recette, "secousse")["son"] = "inconnu"
    m = effets.composer(recette, start=10.0, end=40.0, layout=stack, mots=[])
    assert [(round(s.t, 2), s.volume) for s in m.sons] == [(16.0, 0.6)]
    graphe = effets.graphe(m, stack, 1920, 1080, ass_name=None, premier=1)
    entree = 1 + len(m.calques)              # après les calques du morceau (ici : l'émoji du cri)
    assert f"[{entree}:a]aresample=48000" in graphe and "adelay=16000|16000[son0]" in graphe
    assert "amix=inputs=2" in graphe
