"""Écrans du lot « montage » : le post prêt à publier de chaque réseau sur la page du short, le score en
clair partout (jamais le score brut), les séries et le plan de la semaine du calendrier.

Fil conducteur : RIEN ne part tout seul. Garder un short, valider un post, ouvrir une page, créer une série
ou lire le plan de la semaine ne créent aucune publication ; seuls « Programmer » et « Publier maintenant »,
sur un post validé, en créent une. Aucun appel réseau."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from conftest import login

NBSP = " "
SCORES = (1.58, 0.97)   # scores bruts des deux moments : ils ne doivent paraître nulle part


def _espace(client, nom: str = "Monteur", reseaux: tuple[str, ...] = ("youtube", "tiktok")) -> dict:
    """Un espace relié à deux réseaux, une vidéo et deux shorts prêts : « mesure » (potentiel 86, critères,
    raison, badges) et « force » (potentiel non mesuré : 0,97 / 1,58 = 61 % de force)."""
    from voilaclip import db, services
    from voilaclip.models import Account, Moment, Short, Source, User
    login(client, nom)
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        s.get(Account, acc).plan = "pro"       # deux réseaux de publication
        for reseau in reseaux:
            services.upsert_connection(s, acc, reseau, f"id-{reseau}", f"@{nom}", {"access_token": "x", "expires_in": 3600})
        src = Source(account_id=acc, kind="upload", title="Mon live", status="ready", duration=600, width=1920,
                     height=1080, file_path=f"comptes/{acc}/x/source.mp4", game="fortnite",
                     analysis={"curve": [0.2, 1.0, 0.4], "kept": 2, "candidates": 3, "webcam": None})
        s.add(src)
        s.flush()
        ids = {"acc": acc, "src": src.id}
        mesure = {"sens": {"source": "modele", "potentiel": 86, "raison": "On comprend tout de suite la situation.",
                           "criteres": {"accroche": 0.9, "chute": 0.8, "clarte": 0.7, "emotion": 0.95}},
                  "classement": {"important_motifs": ["score"], "vendeur_motifs": ["potentiel"]}}
        for cle, score, potentiel, avis, labels, signals in (
                ("mesure", SCORES[0], 86, mesure, ["death", "scream"], {"death": 0.9, "scream": 0.8, "chat": 0.5}),
                ("force", SCORES[1], None, {}, ["laugh"], {"laugh": 0.75})):
            m = Moment(account_id=acc, source_id=src.id, start=10, end=40, peak=30, labels=labels, signals=signals,
                       score=score, potentiel=potentiel, important=cle == "mesure",
                       vendeur=True if cle == "mesure" else None, avis=avis, auto_start=10, auto_end=40)
            s.add(m)
            s.flush()
            sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title=f"Titre {cle}",
                       video_path=f"comptes/{acc}/x/shorts/{cle}.mp4", score=score, duration=30.0,
                       thumbs=[{"landscape": f"l{i}.jpg", "vertical": f"v{i}.jpg", "t": 30 + i, "text": "REGARDE ÇA",
                                "key": "ABC"[i]} for i in range(3)], variants={"hooks": ["REGARDE ÇA"]})
            s.add(sh)
            s.flush()
            ids[cle] = sh.id
    return ids


def _etat(short_id: str) -> dict:
    """Ce qui existe en base pour un short : son état, ses posts, ses publications, les tâches d'envoi."""
    from voilaclip import db
    from voilaclip.models import Job, Publication, Short
    from voilaclip.models_posts import Post
    with db.session() as s:
        return {"short": s.get(Short, short_id).status,
                "posts": {p.network: p.status for p in s.query(Post).filter(Post.short_id == short_id)},
                "publications": [(p.provider, p.status, p.scheduled_at) for p in
                                 s.query(Publication).filter(Publication.short_id == short_id)],
                "envois": s.query(Job).filter(Job.kind == "publish").count()}


def _post(short_id: str, reseau: str):
    from voilaclip import db, posts
    with db.session() as s:
        post = posts.post_of(s, short_id, reseau)
        s.expunge(post)
        return post


def _champs(short_id: str, reseau: str, **autres) -> dict:
    """Le formulaire de l'onglet tel que la page le renvoie (champs du post inchangés), plus `autres`."""
    post = _post(short_id, reseau)
    corps = {"description": post.description} if reseau == "youtube" else {"caption": post.caption}
    return {"_champs": "1", "title": post.title, **corps, "hashtags": " ".join(post.hashtags or []),
            "keywords": ", ".join(post.keywords or []), "first_comment": post.first_comment or "",
            "cta": post.cta or "", **autres}


def _sans_score_brut(texte: str) -> None:
    for score in SCORES:
        brut = f"{score:.2f}"
        assert brut not in texte, texte[max(0, texte.find(brut) - 120):texte.find(brut) + 40]
    assert not re.search(r"score\s*:?\s*\d", texte, re.IGNORECASE) and "SCORE" not in texte


def test_le_post_pret_a_publier_un_onglet_par_reseau(client):
    ids = _espace(client)
    sid = ids["mesure"]
    page = client.get(f"/app/shorts/{sid}")
    assert page.status_code == 200
    t = page.text
    # Un onglet par réseau relié, le post YouTube ouvert, tous ses champs modifiables.
    for attendu in ('?reseau=youtube#post" aria-current="true"', "?reseau=tiktok#post", 'name="title"',
                    'name="title_choice"', 'name="description"', 'name="hashtags"', 'name="keywords"',
                    'name="first_comment"', 'name="cta"', 'name="sponsored"', 'name="partner"', 'name="cover"',
                    'value="enregistrer"', 'value="regenerer"', 'value="valider"', "data-compteur",
                    'id="f-post"', "Avis de l", "Garder ce short"):
        assert attendu in t, attendu
    assert t.count('name="cover"') == 3 and "/media/v0.jpg" in t        # trois miniatures, en vertical
    assert t.count("data-apercu-cible") == 3                               # aperçu à la taille d'un fil
    # YouTube reçoit aussi la miniature 16:9 : l'onglet YouTube la montre à sa taille de liste, et elle suit le choix.
    assert 'src="/media/l0.jpg" alt="" width="168" height="94" data-apercu-paysage-cible' in t
    assert "Miniature envoyée à YouTube" in t and t.count('data-apercu-paysage="/media/l') == 3
    assert re.search(r'name="title_choice" value="A" data-variante="[^"]+" checked', t)
    # Rien n'est décidé à la place du streamer : aucune date, aucun bouton d'envoi tant que le post n'est pas validé.
    assert 'name="quand"' not in t and 'value="publier"' not in t and 'name="reseau"' not in t
    etat = _etat(sid)
    assert etat["short"] == "ready" and set(etat["posts"]) == {"youtube", "tiktok"} and "valide" not in etat["posts"].values()
    assert etat["publications"] == [] and etat["envois"] == 0

    # TikTok : les accords et les choix ne sont jamais cochés d'office, et sans eux le post ne se valide pas.
    tk = client.get(f"/app/shorts/{sid}?reseau=tiktok").text
    assert 'name="caption"' in tk and 'name="keywords"' not in tk and 'name="_tiktok"' in tk
    assert "data-apercu-paysage-cible" not in tk and "Miniature envoyée à YouTube" not in tk   # verticale seulement
    assert not re.search(r'name="(allow_\w+|content_preview_confirmed|express_consent_given)" value="\w+" checked', tk)
    r = client.post(f"/app/shorts/{sid}/posts/tiktok", data=_champs(sid, "tiktok", action="valider", _tiktok="1"))
    assert r.status_code == 200 and "est pas validé" in r.text
    assert _etat(sid)["posts"]["tiktok"] != "valide"
    accords = {"_tiktok": "1", "allow_comment": "oui", "allow_duet": "non", "allow_stitch": "non",
               "content_preview_confirmed": "oui", "express_consent_given": "oui"}
    r = client.post(f"/app/shorts/{sid}/posts/tiktok", data=_champs(sid, "tiktok", action="valider", **accords))
    assert "Post TikTok validé" in r.text and 'name="allow_duet" value="non" checked' in r.text
    assert _post(sid, "tiktok").options["tiktok"]["allow_comment"] is True

    # Édition : titre écrit à la main, hashtags, mots-clés, miniature, collaboration commerciale.
    r = client.post(f"/app/shorts/{sid}/posts/youtube", data=_champs(
        sid, "youtube", action="enregistrer", title="Fortnite : la sortie de cachette qui tourne mal",
        hashtags="#shorts #fortnite #cachette", keywords="Fortnite, cachette, mort, fail, clip, live", cover="2",
        sponsored="oui", partner="Marque Démo"))
    assert r.status_code == 200 and "Post YouTube enregistré" in r.text
    post = _post(sid, "youtube")
    assert post.title == "Fortnite : la sortie de cachette qui tourne mal" and "title" in post.edited
    assert "#cachette" in post.hashtags and "cachette" in post.keywords and post.cover["thumb"] == 2
    assert post.options["sponsored"] is True and _post(sid, "tiktok").options["sponsored"] is True   # tout le short
    assert "Collaboration commerciale avec Marque Démo" in r.text                                      # texte qui partira
    assert _post(sid, "tiktok").status == "pret"       # un post validé qui change est à relire

    # Valider ce post, puis garder le short : toujours rien de publié, rien de programmé.
    r = client.post(f"/app/shorts/{sid}/posts/youtube", data=_champs(sid, "youtube", action="valider", sponsored="oui",
                                                                     partner="Marque Démo"))
    assert "Post YouTube validé" in r.text and 'name="quand" type="datetime-local" value=""' in r.text
    demain = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    r = client.post(f"/app/shorts/{sid}/valider", data={"reseau": "youtube", "quand": demain, "accord_tiktok": "oui"})
    assert r.status_code == 200 and "Short gardé" in r.text
    etat = _etat(sid)
    assert etat["short"] == "approved" and etat["posts"]["youtube"] == "valide"
    assert etat["publications"] == [] and etat["envois"] == 0

    # Programmer sans date : refusé. Avec une date : UNE publication, à cette heure-là (montre du compte).
    r = client.post(f"/app/shorts/{sid}/posts/youtube", data={"action": "programmer", "quand": ""})
    assert "Choisis une date" in r.text and _etat(sid)["publications"] == []
    r = client.post(f"/app/shorts/{sid}/posts/youtube", data={"action": "programmer", "quand": demain})
    assert "Post YouTube programmé" in r.text
    etat = _etat(sid)
    assert [(p, e) for p, e, _ in etat["publications"]] == [("youtube", "scheduled")] and etat["envois"] == 1
    assert "programmé" in r.text and 'value="programmer"' not in r.text      # déjà parti : plus de bouton d'envoi

    # Un post modifié après sa validation ne part pas : il redevient « prêt ».
    autre = ids["force"]
    client.get(f"/app/shorts/{autre}")
    client.post(f"/app/shorts/{autre}/posts/youtube", data=_champs(autre, "youtube", action="valider"))
    assert _etat(autre)["posts"]["youtube"] == "valide"
    r = client.post(f"/app/shorts/{autre}/posts/youtube", data=_champs(
        autre, "youtube", action="publier", description="Une autre description, écrite après la validation."))
    assert "abord le post YouTube" in r.text
    etat = _etat(autre)
    assert etat["short"] == "ready" and etat["publications"] == [] and etat["posts"]["youtube"] == "pret"
    # Régénérer (sans passerelle : gabarits, tout de suite) garde ce que le streamer a écrit.
    r = client.post(f"/app/shorts/{sid}/posts/tiktok", data={"action": "regenerer"})
    assert "Post TikTok réécrit" in r.text


def test_le_score_se_lit_en_pourcentage_partout(client):
    ids = _espace(client)
    pages = {chemin: client.get(chemin).text for chemin in (
        "/app", f"/app/sources/{ids['src']}", f"/app/shorts/{ids['mesure']}", f"/app/shorts/{ids['force']}",
        "/app/reglages", "/app/abonnement")}
    for texte in pages.values():
        _sans_score_brut(texte)
    carte = "<small>Potentiel</small>86&nbsp;%"
    assert carte in pages["/app"] and carte in pages[f"/app/sources/{ids['src']}"]
    assert "<small>Force</small>61&nbsp;%" in pages[f"/app/sources/{ids['src']}"]       # 0,97 / 1,58
    frise = pages[f"/app/sources/{ids['src']}"]
    assert f'title="Titre mesure — Potentiel 86{NBSP}%"' in frise and f"— Force 61{NBSP}%" in frise
    assert "Intensité" in frise and ">Score<" not in frise

    mesure = pages[f"/app/shorts/{ids['mesure']}"]
    assert mesure.count(f"Potentiel 86{NBSP}%") >= 3                 # en-tête, « Pourquoi ce moment ? », panneau du post
    for attendu in (f"Pourquoi ce moment{NBSP}?", ">mort<", ">cri<", "chat qui s'emballe".replace("'", "&#39;"),
                    "Accroche", "90&nbsp;%", "Chute", "Clarté", "Émotion",
                    "On comprend tout de suite la situation.", ">Important<", ">Vendeur<",
                    "potentiel de 70", "parmi les plus forts de la vidéo", "potentiel élevé"):
        assert attendu in mesure, attendu
    force = pages[f"/app/shorts/{ids['force']}"]
    assert f"Force 61{NBSP}%" in force and ">rires<" in force and "Les critères du potentiel" not in force

    # Le seuil de publication automatique : un pourcentage, jamais un score.
    reglages = pages["/app/reglages"]
    assert 'name="auto_percent"' in reglages and 'value="85"' in reglages and "auto_threshold" not in reglages
    r = client.post("/app/reglages", data={"game": "fortnite", "layout": "auto", "streamer_name": "M", "chat_offset": "6",
                                           "shorts_per_video": "0", "auto_percent": "90", "premiere_image": "1"})
    assert r.status_code == 200 and 'name="auto_percent" type="number" step="1" min="1" max="100" value="90"' in r.text
    from voilaclip import db
    from voilaclip.models import Account
    with db.session() as s:
        regle = s.get(Account, ids["acc"]).settings["autopublish"]
        assert regle["percent"] == 90 and regle["enabled"] is False and regle["threshold"] == 1.2
        assert s.get(Account, ids["acc"]).settings["premiere_image"] is True

    # En anglais aussi.
    client.post("/langue", data={"langue": "en", "suite": "/app"})
    en = client.get(f"/app/shorts/{ids['mesure']}").text
    assert "Potential 86%" in en and "Why this moment?" in en and "Post ready to publish" in en
    _sans_score_brut(en)


def test_le_seuil_automatique_en_pourcentage(env):
    """« Publier seul au-dessus de 80 % » : le potentiel mesuré, sinon la force — et un moment qui n'est fort
    que parce qu'il est le meilleur d'une vidéo faible ne part pas, pas plus qu'un potentiel sous le plancher."""
    from voilaclip import db, pipeline, services
    from voilaclip.models import Account, Moment, Publication, Short, Source
    with db.session() as s:
        acc = services.login_user(s, email="seuil@example.com", name="Seuil").account_id
        account = s.get(Account, acc)
        account.plan = "pro"
        services.update_settings(s, acc, {"autopublish": {"enabled": True, "percent": 80, "providers": ["youtube"]}})
        services.upsert_connection(s, acc, "youtube", "UC1", "YT", {"access_token": "yt", "expires_in": 3600})
        partis = {}
        for cle, scores in (("faible", ((1.0, None), (0.5, None))),               # force 100 %, mais score sous le plancher
                            ("forte", ((1.6, None), (1.5, None), (0.9, 95), (1.4, 60)))):
            src = Source(account_id=acc, kind="upload", status="ready", duration=100, file_path="x", game="fortnite")
            s.add(src)
            s.flush()
            shorts = []
            for score, potentiel in scores:
                m = Moment(account_id=acc, source_id=src.id, start=1, end=30, peak=10, labels=["victory"], score=score,
                           potentiel=potentiel)
                s.add(m)
                s.flush()
                sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="T", score=score,
                           video_path="v.mp4")
                s.add(sh)
                shorts.append(sh)
            s.flush()
            for sh in shorts:
                pipeline._maybe_autopublish(s, sh)
            partis[cle] = [sh.status == "scheduled" for sh in shorts]
        # vidéo forte : force 100 % (part), force 94 % (part), potentiel 95 mais score 0,9 sous le plancher (reste :
        # la note du juge ne publie jamais seule, audit du 16/11/2026), potentiel 60 (reste)
        assert partis == {"faible": [False, False], "forte": [True, True, False, False]}
        assert s.query(Publication).count() == 2 and all(p.automatic for p in s.query(Publication))


def test_series_et_plan_de_la_semaine(client):
    from voilaclip import db
    from voilaclip.models import Publication
    from voilaclip.models_posts import Serie
    ids = _espace(client)
    sid = ids["mesure"]
    vide = client.get("/app/calendrier")
    assert vide.status_code == 200 and "Aucune série pour l" in vide.text and "Aucun short gardé" in vide.text

    # Créer une série : jours, heure, réseaux, préfixe, hashtags ; un oubli est dit en clair.
    r = client.post("/app/series", data={"name": "Le clutch du jeudi", "heure": "18:30", "reseaux": ["youtube"]})
    assert "Choisis au moins un jour" in r.text
    r = client.post("/app/series", data={"name": "Le clutch du jeudi", "jours": ["3"], "heure": "18:30",
                                         "reseaux": ["youtube", "tiktok"], "prefixe": "Le clutch du jeudi :",
                                         "hashtags": "#ClutchDuJeudi, fortnite"})
    assert r.status_code == 200 and "créée" in r.text and "Le clutch du jeudi" in r.text and "Prochains rendez-vous" in r.text
    with db.session() as s:
        serie = s.query(Serie).one()
        assert serie.account_id == ids["acc"] and serie.active and serie.title_prefix == "Le clutch du jeudi :"
        assert serie.rule == {"days": [3], "time": "18:30", "networks": ["youtube", "tiktok"]}
        assert serie.hashtags == ["#clutchdujeudi", "#fortnite"]
        serie_id = serie.id
    # Modifier, suspendre, réactiver.
    r = client.post(f"/app/series/{serie_id}", data={"action": "enregistrer", "name": "Le clutch du vendredi",
                                                     "jours": ["4", "6"], "heure": "20:00", "reseaux": ["youtube"]})
    assert "enregistrée" in r.text
    r = client.post(f"/app/series/{serie_id}", data={"action": "suspendre"})
    assert "suspendue" in r.text and 'value="activer"' in r.text
    assert f'value="{serie_id}"' not in client.get(f"/app/shorts/{sid}").text     # une série suspendue ne se propose plus
    client.post(f"/app/series/{serie_id}", data={"action": "activer"})
    with db.session() as s:
        serie = s.get(Serie, serie_id)
        assert serie.name == "Le clutch du vendredi" and serie.active and serie.title_prefix == ""
        assert serie.rule == {"days": [4, 6], "time": "20:00", "networks": ["youtube"]}
    # Ranger le post dans la série, depuis l'onglet du réseau.
    assert f'<option value="{serie_id}"' in client.get(f"/app/shorts/{sid}").text
    client.post(f"/app/shorts/{sid}/posts/youtube", data=_champs(sid, "youtube", action="enregistrer", serie=serie_id))
    assert _post(sid, "youtube").serie_id == serie_id

    # Le plan de la semaine : rien tant qu'aucun short n'est gardé ; puis une PROPOSITION, sans rien programmer.
    assert "Titre mesure" not in client.get("/app/calendrier").text
    client.post(f"/app/shorts/{sid}/valider")
    plan = client.get("/app/calendrier").text
    assert plan.count(f"/app/shorts/{sid}?reseau=") >= 2 and "Relire le post" in plan and 'value="programmer"' not in plan
    assert f"Potentiel 86{NBSP}%" in plan
    _sans_score_brut(plan)
    with db.session() as s:
        assert s.query(Publication).count() == 0
    # Programmer une ligne du plan dont le post n'est pas validé : refusé.
    creneau = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT18:00")
    r = client.post(f"/app/shorts/{sid}/posts/youtube", data={"action": "programmer", "quand": creneau, "suite": "calendrier"})
    assert r.url.path == "/app/calendrier" and "abord le post YouTube" in r.text
    with db.session() as s:
        assert s.query(Publication).count() == 0
    # Post validé : la ligne propose « Programmer », avec le créneau proposé ; le clic programme CE créneau.
    client.post(f"/app/shorts/{sid}/posts/youtube", data=_champs(sid, "youtube", action="valider", serie=serie_id))
    plan = client.get("/app/calendrier").text
    ligne = re.search(rf'action="/app/shorts/{sid}/posts/youtube">\s*<input type="hidden" name="quand" value="([^"]+)"', plan)
    assert ligne and 'value="programmer"' in plan
    r = client.post(f"/app/shorts/{sid}/posts/youtube", data={"action": "programmer", "quand": ligne.group(1),
                                                              "suite": "calendrier"})
    assert r.url.path == "/app/calendrier" and "Post YouTube programmé" in r.text
    with db.session() as s:
        pub = s.query(Publication).one()
        assert pub.provider == "youtube" and pub.status == "scheduled" and not pub.automatic
        local = pub.scheduled_at.astimezone(__import__("voilaclip.posts", fromlist=["zone"]).zone("Europe/Paris"))
        assert local.strftime("%Y-%m-%dT%H:%M") == ligne.group(1)
    assert "programmé" in r.text and f"/app/shorts/{sid}?reseau=youtube#post" in r.text      # dans les 14 jours
    # Supprimer la série : le post garde son texte.
    r = client.post(f"/app/series/{serie_id}", data={"action": "supprimer"})
    assert "supprimée" in r.text
    assert _post(sid, "youtube").serie_id is None


def test_publier_partout_envoie_chaque_reseau_relie_et_dit_ce_qui_manque(client):
    """24/11/2026 (demande de Benjamin) : UN bouton valide et envoie le short sur tous les comptes reliés ; un réseau
    dont le post ne peut pas être validé (accords TikTok à donner) est dit, pas publié ; un réseau déjà parti n'est
    jamais renvoyé."""
    import html
    ids = _espace(client, "Partout", reseaux=("youtube", "tiktok", "x"))
    sid = ids["mesure"]
    page = html.unescape(client.get(f"/app/shorts/{sid}").text)
    assert "Publier partout (3 comptes)" in page and "YouTube, TikTok, X" in page
    assert _etat(sid)["publications"] == []                                 # ouvrir la page n'envoie rien
    r = html.unescape(client.post(f"/app/shorts/{sid}/publier-partout").text)
    etat = _etat(sid)
    envoyes = sorted(p for p, _e, _q in etat["publications"])
    assert "Envoi lancé sur :" in r and "YouTube" in r and etat["short"] in ("approved", "scheduled", "publishing")
    assert "youtube" in envoyes and all(e in ("scheduled", "uploading") for _p, e, _q in etat["publications"])
    if "tiktok" not in envoyes:                                             # accords TikTok à donner dans l'onglet
        assert "à revoir dans son onglet : TikTok (" in r
    deja = len(etat["publications"])
    # TikTok : ses choix et accords donnés dans le même formulaire, il part au geste suivant.
    if "tiktok" not in envoyes:
        page = html.unescape(client.get(f"/app/shorts/{sid}").text)
        assert 'name="express_consent_given"' in page and "Publier sur mon compte relié" in page
        client.post(f"/app/shorts/{sid}/publier-partout", data={
            "_tiktok": "1", "allow_comment": "oui", "allow_duet": "non", "allow_stitch": "non",
            "content_preview_confirmed": "oui", "express_consent_given": "oui"})
        assert "tiktok" in [p for p, _e, _q in _etat(sid)["publications"]], _etat(sid)
        deja = len(_etat(sid)["publications"])
    r = html.unescape(client.post(f"/app/shorts/{sid}/publier-partout").text)
    assert len(_etat(sid)["publications"]) == deja                           # rien n'est renvoyé deux fois
    assert "YouTube" not in r.split("Envoi lancé sur :")[-1][:40] if "Envoi lancé sur :" in r else True


def test_un_post_en_cours_est_relu_sans_attendre_le_passage_horaire(env, monkeypatch):
    """24/11/2026 : TikTok et Instagram traitent la vidéo quelques minutes ; le post est relu 1, 2, 3… min après l'envoi
    (avant : au passage horaire des statistiques, 1 à 2 h « en cours » pour Jérémy)."""
    from voilaclip import db, jobs, pipeline, services
    from voilaclip.integrations import zernio
    from voilaclip.models import Account, Job, Moment, Publication, Short, Source
    with db.session() as s:
        acc = Account(name="Suivi")
        s.add(acc)
        s.flush()
        conn = services.upsert_connection(s, acc.id, "tiktok", "compte-tiktok", "@suivi", {"access_token": "x"})
        conn.meta = {**(conn.meta or {}), "via": "zernio"}
        src = Source(account_id=acc.id, kind="upload", status="ready", duration=60)
        s.add(src)
        s.flush()
        m = Moment(account_id=acc.id, source_id=src.id, start=10, end=40, peak=30, labels=[], signals={}, score=1.0,
                   auto_start=10, auto_end=40)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc.id, source_id=src.id, moment_id=m.id, status="publishing", video_path="x.mp4",
                   duration=30.0)
        s.add(sh)
        s.flush()
        pub = Publication(account_id=acc.id, short_id=sh.id, connection_id=conn.id, provider="tiktok",
                          status="uploading", external_id="post-1", stats={"via": "zernio", "etat": "en_cours"})
        s.add(pub)
        s.flush()
        pub_id = pub.id
    etats = [{"etat": "en_cours"}, {"etat": "en_ligne", "url": "https://www.tiktok.com/@suivi/video/1"}]

    class Espace:
        def __init__(self, account_id):
            assert account_id == acc.id

        def comptes(self):
            return []

        def possede(self, compte):
            return compte == "compte-tiktok"

        def suivre(self, post_id, compte):
            assert (post_id, compte) == ("post-1", "compte-tiktok")
            return etats.pop(0)
    monkeypatch.setattr(zernio, "Espace", Espace)
    pipeline.HANDLERS["suivi_publication"]({"publication_id": pub_id, "rang": 0})
    with db.session() as s:
        assert s.get(Publication, pub_id).status == "uploading"
        suite = s.query(Job).filter(Job.kind == "suivi_publication").one()
        assert suite.payload == {"publication_id": pub_id, "rang": 1}
        assert jobs.utc(suite.run_after) > jobs.utc(pipeline.now()) + timedelta(seconds=90)
    pipeline.HANDLERS["suivi_publication"]({"publication_id": pub_id, "rang": 1})
    with db.session() as s:
        pub = s.get(Publication, pub_id)
        assert pub.status == "published" and pub.published_at is not None and pub.url.endswith("/video/1")
        assert s.get(Short, pub.short_id).status == "published"
        assert s.query(Job).filter(Job.kind == "suivi_publication").count() == 1    # plus de nouvelle lecture
