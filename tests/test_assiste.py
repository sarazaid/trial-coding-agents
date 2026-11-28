"""Publication assistée de Snapchat et de Reddit (voilaclip/assiste.py, décision de Benjamin du 21/11/2026) : la vidéo au
bon format (version de 60 s coupée sur une pause de la voix, ou la raison de l'impossibilité), le texte prêt, le réseau
ouvert, « J'ai publié ». Aucun appel à Snapchat, à Reddit ni à l'agrégateur ; aucun identifiant, aucun mot de passe."""
from __future__ import annotations

import html
import shutil
import subprocess
from urllib.parse import parse_qs, urlparse

import httpx
import numpy as np
import pytest
from conftest import login


@pytest.fixture()
def sans_reseau(monkeypatch):
    """Tout appel sortant fait échouer le test : la publication assistée ne parle à aucun réseau."""
    def interdit(*a, **kw):
        raise AssertionError(f"appel sortant interdit : {a[:2]}")
    for nom in ("request", "post", "get", "put"):
        monkeypatch.setattr(httpx, nom, interdit)


def _compte_de(nom: str) -> str:
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        return s.query(User).filter(User.name == nom).one().account_id


def _short(acc: str, *, duree: float = 30.0, debut: float = 3600.0, pic: float = 3610.0, kind: str = "clip",
           statut: str = "ready") -> str:
    from voilaclip import db, storage
    from voilaclip.models import Moment, Short, Source
    with db.session() as s:
        src = Source(account_id=acc, kind="upload", status="ready", duration=7200, file_path="x", title="Mon live")
        s.add(src)
        s.flush()
        m = Moment(account_id=acc, source_id=src.id, start=debut, end=debut + duree, peak=pic)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status=statut, title="Le clutch du soir",
                   duration=duree, kind=kind)
        s.add(sh)
        s.flush()
        video = storage.source_dir(acc, src.id) / "shorts" / sh.id / "v1.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"0" * 64)
        sh.video_path = storage.rel(video)
        return sh.id


def _voix(iles: list[tuple[float, float]], fin: float):
    """Une voix posée à la main : ses îles (passages de parole), sur `fin` secondes."""
    from voilaclip.media import bornes
    n = int(fin / bornes.HOP)
    return bornes.Voice(0.0, np.zeros(n), np.zeros(n, dtype=bool), iles, -20.0)


# ---------------------------------------------------------------- la coupe

def test_la_coupe_tombe_sur_la_derniere_prise_de_parole_avant_60_s():
    from voilaclip import assiste
    voix = _voix([(0.5, 10.0), (10.6, 30.0), (31.0, 57.0), (58.2, 75.0)], 75.0)
    assert assiste.point_de_coupe(voix, 75.0, pic=12.0) == (57.3, "parole")    # 0,30 s après le dernier mot
    # Le moment fort juste avant : la coupe ne tombe jamais à moins de 2 s après lui ; la pause [57 ; 58,2] contient
    # cette fin (58 s), la coupe s'y pose (relecture du 21/11/2026 : « aucune pause », faux).
    assert assiste.point_de_coupe(voix, 75.0, pic=56.0) == (58.0, "parole")
    assert assiste.point_de_coupe(voix, 75.0, pic=58.5) == (None, "pic")


def test_a_defaut_de_prise_de_parole_une_pause_entre_deux_mots():
    from voilaclip import assiste
    # Des creux de 0,2 s seulement (entre deux mots) : la coupe s'y pose, faute de mieux.
    voix = _voix([(0.0, 40.0), (40.2, 52.0), (52.2, 59.0), (59.2, 80.0)], 80.0)
    fin, motif = assiste.point_de_coupe(voix, 80.0, pic=20.0)
    assert motif == "creux" and 59.0 < fin <= 59.7
    # Une voix continue de 30 s à 80 s : aucune coupe propre avant 60 s, la raison est dite.
    assert assiste.point_de_coupe(_voix([(0.0, 30.0), (30.1, 80.0)], 80.0), 80.0, pic=10.0) == (None, "voix")


def test_une_compilation_ou_un_moment_fort_tardif_ne_se_recoupent_pas(env):
    from voilaclip import assiste, db, services
    from voilaclip.models import Moment, Short
    with db.session() as s:
        acc = services.login_user(s, email="compil@example.com", name="Compil").account_id
    compil, tardif = _short(acc, duree=75, kind="compilation"), _short(acc, duree=75, pic=3661)
    with db.session() as s:
        for ident, cle in ((compil, "compilation"), (tardif, "pic")):
            sh = s.get(Short, ident)
            gene = assiste.empechement(sh, s.get(Moment, sh.moment_id))
            assert gene[0] == f"app.assiste.video.impossible.{cle}"
        assert assiste.empechement(s.get(Short, tardif), s.get(Moment, s.get(Short, tardif).moment_id))[1] == {"pic": 61}


# ---------------------------------------------------------------- l'onglet du short

def test_onglets_a_la_main_et_bloc_de_publication_assistee(client, sans_reseau):
    from voilaclip import db
    from voilaclip.models_posts import Post
    login(client, "Assiste")
    acc = _compte_de("Assiste")
    sh = _short(acc)
    page = html.unescape(client.get(f"/app/shorts/{sh}").text)
    # Deux onglets « À la main » de plus, sans post préparé tant qu'ils ne sont pas ouverts.
    assert f"/app/shorts/{sh}?reseau=snapchat#post" in page and f"/app/shorts/{sh}?reseau=reddit#post" in page
    assert page.count("À la main") == 2 and 'id="assiste"' not in page
    with db.session() as s:
        assert not s.query(Post).filter(Post.short_id == sh, Post.network.in_(("snapchat", "reddit"))).count()

    snap = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert 'id="assiste"' in snap and "Publication assistée" in snap
    assert "il tient dans les 60 s de Spotlight" in snap and "Préparer une version de 60 s" not in snap
    assert 'href="https://profile.snapchat.com/"' in snap and "Snapchat se publie à la main" in snap
    assert "mot de passe" in snap and 'type="password"' not in snap
    with db.session() as s:
        post = s.query(Post).filter(Post.short_id == sh, Post.network == "snapchat").one()
        from voilaclip import posts
        texte = posts.payload(post)["text"]
    assert texte and texte in snap and len(texte) <= 160          # règle de Snapchat (copywriter.RULES)
    assert 'data-copier-de="as-texte"' in snap and "/static/js/copier.js" in snap


def test_un_short_trop_long_recoit_sa_version_de_60_s(client, sans_reseau, monkeypatch):
    from voilaclip import assiste, db, storage
    from voilaclip.models import Job
    from voilaclip.models_posts import Post
    login(client, "Long")
    acc = _compte_de("Long")
    sh = _short(acc, duree=75.0, pic=3612.0)
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "Ton short dure 75 s, et Spotlight prend 60 s au plus." in page and "Préparer une version de 60 s" in page

    r = client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/app/shorts/{sh}?reseau=snapchat#assiste"
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})      # redemandé : rien de plus
    with db.session() as s:
        assert [j.payload for j in s.query(Job).filter(Job.kind == "assiste_couper")] == [{"short_id": sh}]
    assert "data-recharger" in client.get(f"/app/shorts/{sh}?reseau=snapchat").text

    # Le worker : écoute (simulée), coupe (simulée), range, note.
    vues = []
    monkeypatch.setattr(assiste, "_ecouter", lambda video, travail: _voix([(0, 20), (20.6, 55.0), (56.0, 75)], 75.0))

    def coupe(video, sortie, fin):
        vues.append(fin)
        sortie.write_bytes(b"1" * 32)
        return sortie
    monkeypatch.setattr(assiste, "couper", coupe)
    assiste.tache_couper({"short_id": sh})
    assert vues == [55.3]
    with db.session() as s:
        etat = s.query(Post).filter(Post.short_id == sh, Post.network == "snapchat").one().options["coupe60"]
    assert etat["etat"] == "prete" and etat["fin"] == 55.3 and etat["fichier"].endswith("v1-60s.mp4")
    assert storage.abs_path(etat["fichier"]).is_file()
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "Version prête : coupée à 55 s, à la fin d'une prise de parole." in page
    assert f'href="/media/{etat["fichier"]}" download' in page and "data-recharger" not in page


def test_sans_pause_de_la_voix_la_raison_est_dite(client, sans_reseau, monkeypatch):
    from voilaclip import assiste
    login(client, "Bavard")
    sh = _short(_compte_de("Bavard"), duree=80.0)
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
    monkeypatch.setattr(assiste, "_ecouter", lambda video, travail: _voix([(0, 30), (30.1, 80)], 80.0))
    monkeypatch.setattr(assiste, "couper", lambda *a: pytest.fail("aucune coupe sans pause"))
    assiste.tache_couper({"short_id": sh})
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "La voix ne fait aucune pause entre 35 s et 60 s" in page and "Préparer une version" not in page


def test_une_compilation_trop_longue_dit_pourquoi_sans_bouton(client, sans_reseau):
    login(client, "Compilation")
    sh = _short(_compte_de("Compilation"), duree=90.0, kind="compilation")
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "Une compilation finit sur sa chute" in page and "Préparer une version de 60 s" not in page
    r = client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
    from voilaclip import db
    from voilaclip.models import Job
    with db.session() as s:
        assert r.status_code == 200 and not s.query(Job).filter(Job.kind == "assiste_couper").count()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_la_version_de_60_s_est_une_vraie_video_coupee_dans_un_silence(env, tmp_path):
    """Bout à bout, avec ffmpeg : un son de 8 s suivi de 2 s de silence, sur 72 s ; la version courte s'arrête dans le
    silence de 58 à 60 s."""
    from voilaclip import assiste, db, posts, services, storage
    from voilaclip.media import ffmpeg
    from voilaclip.models import Short
    from voilaclip.models_posts import Post
    with db.session() as s:
        acc = services.login_user(s, email="vraie@example.com", name="Vraie").account_id
    sh = _short(acc, duree=72.0, pic=3605.0)
    with db.session() as s:
        short = s.get(Short, sh)
        video = storage.abs_path(short.video_path)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=gray:s=108x192:r=10:d=72",
                        "-f", "lavfi", "-i", "aevalsrc=0.4*sin(2*PI*440*t)*lt(mod(t\\,10)\\,8):s=16000:d=72",
                        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(video)], check=True)
        post = posts.ensure(s, short, ["snapchat"], gateway=False)[0]
        assert assiste.demander_coupe(s, short, post)
    assiste.tache_couper({"short_id": sh})
    with db.session() as s:
        etat = s.query(Post).filter(Post.short_id == sh, Post.network == "snapchat").one().options["coupe60"]
    assert etat["etat"] == "prete" and 58.0 < etat["fin"] <= 59.7, etat
    duree = ffmpeg.probe(storage.abs_path(etat["fichier"])).duration
    assert 57.5 < duree <= 60.0, duree


# ---------------------------------------------------------------- Reddit

def test_reddit_sous_forum_page_d_envoi_et_rappel_des_regles(client, sans_reseau):
    from voilaclip import db
    from voilaclip.models import Account
    login(client, "Redditeur")
    acc = _compte_de("Redditeur")
    sh = _short(acc)
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=reddit").text)
    assert "Indique d'abord le sous-forum où tu publies." in page and "reddit.com/r/" not in page
    assert "La plupart des sous-forums encadrent l'autopromotion" in page and "Reddit prend ton short tel quel." in page

    client.post(f"/app/shorts/{sh}/assiste/reddit", data={"action": "sous_forum", "sous_forum": "r/a b;<x>"})
    with db.session() as s:
        assert "assiste" not in (s.get(Account, acc).settings or {})
    client.post(f"/app/shorts/{sh}/assiste/reddit",
                data={"action": "sous_forum", "sous_forum": "https://www.reddit.com/r/Streamers_FR/"})
    with db.session() as s:
        assert s.get(Account, acc).settings["assiste"] == {"reddit": {"sous_forum": "Streamers_FR"}}
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=reddit").text)
    envoi = next(u for u in __import__("re").findall(r'href="([^"]+)"', page) if "/submit" in u)
    adresse = urlparse(envoi)
    assert (adresse.netloc, adresse.path) == ("www.reddit.com", "/r/Streamers_FR/submit")
    with db.session() as s:
        from voilaclip.models_posts import Post
        titre = s.query(Post).filter(Post.short_id == sh, Post.network == "reddit").one().title
    assert parse_qs(adresse.query)["title"] == [titre] and titre
    assert 'href="https://www.reddit.com/r/Streamers_FR/about/rules"' in page
    assert 'data-copier-de="as-titre"' in page


# ---------------------------------------------------------------- « J'ai publié »

def test_j_ai_publie_note_une_publication_manuelle(client, sans_reseau):
    from voilaclip import db, stats
    from voilaclip.models import Publication, Short
    from voilaclip.models_mesure import Event
    login(client, "Manuel")
    acc = _compte_de("Manuel")
    sh = _short(acc)
    client.get(f"/app/shorts/{sh}?reseau=snapchat")
    # Une adresse d'un autre site n'est jamais gardée.
    page = html.unescape(client.post(f"/app/shorts/{sh}/assiste/snapchat",
                                     data={"action": "publie", "adresse": "https://exemple.test/x"}).text)
    assert "n'est pas celle d'un post Snapchat" in page
    with db.session() as s:
        assert not s.query(Publication).count()
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "publie", "adresse": ""})
    client.post(f"/app/shorts/{sh}/assiste/snapchat",
                data={"action": "publie", "adresse": "https://www.snapchat.com/spotlight/W7_abc"})
    with db.session() as s:
        pub = s.query(Publication).one()
        assert (pub.provider, pub.status, pub.connection_id, pub.external_id) == ("snapchat", "published", None, "")
        assert pub.options["manuelle"] is True and pub.url == "https://www.snapchat.com/spotlight/W7_abc"
        assert s.get(Short, sh).status == "published"
        tableau = stats.dashboard(s, acc)
        assert tableau["reseaux"]["snapchat"]["publications"] == 1 and tableau["kpi"]["publies"] == 1
        assert [e.props for e in s.query(Event).filter(Event.name == "publication_faite")] == [
            {"short_id": sh, "reseau": "snapchat", "manuelle": True}]
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "Publié à la main le" in page and 'href="https://www.snapchat.com/spotlight/W7_abc"' in page


def test_l_onglet_d_un_autre_espace_reste_ferme(client, sans_reseau):
    from voilaclip import db
    from voilaclip.models import Publication
    login(client, "Proprietaire")
    sh = _short(_compte_de("Proprietaire"))
    client.post("/auth/deconnexion")
    login(client, "Intrus")
    assert client.get(f"/app/shorts/{sh}?reseau=snapchat").status_code == 404
    assert client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "publie"}).status_code == 404
    assert client.post(f"/app/shorts/{sh}/assiste/youtube", data={"action": "publie"}).status_code == 404
    with db.session() as s:
        assert not s.query(Publication).count()


# ---------------------------------------------------------------- relecture du 21/11/2026

def test_une_demande_restee_31_min_dans_la_file_est_quand_meme_faite(client, sans_reseau, monkeypatch):
    """Le worker du site enchaîne des analyses : la tâche démarre 31 min après la demande. Elle lit l'état ENREGISTRÉ
    (jamais celui de l'écran, qui expirait) et coupe ; tant que la tâche est en file, l'écran attend sans « échec »."""
    from datetime import timedelta

    from voilaclip import assiste, db
    from voilaclip.models import Job
    from voilaclip.models_posts import Post
    login(client, "Patient")
    sh = _short(_compte_de("Patient"), duree=75.0, pic=3612.0)
    client.get(f"/app/shorts/{sh}?reseau=snapchat")
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
    plus_tard = assiste.now() + timedelta(minutes=31)
    monkeypatch.setattr(assiste, "now", lambda: plus_tard)
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "data-recharger" in page and "Préparer une version de 60 s" not in page       # en file : on attend

    monkeypatch.setattr(assiste, "_ecouter", lambda video, travail: _voix([(0, 20), (20.6, 55.0), (56.0, 75)], 75.0))
    vues = []

    def coupe(video, sortie, fin):
        vues.append(fin)
        sortie.write_bytes(b"1" * 32)
        return sortie
    monkeypatch.setattr(assiste, "couper", coupe)
    assiste.tache_couper({"short_id": sh})
    assert vues == [55.3]
    with db.session() as s:
        assert s.query(Post).filter(Post.short_id == sh, Post.network == "snapchat").one() \
            .options["coupe60"]["etat"] == "prete"
        for j in s.query(Job).filter(Job.kind == "assiste_couper"):
            j.status, j.dedup_key = "done", None


def test_une_tache_finie_sans_resultat_se_dit_en_echec_et_se_redemande(client, sans_reseau):
    from voilaclip import db
    from voilaclip.models import Job
    login(client, "Interrompu")
    sh = _short(_compte_de("Interrompu"), duree=75.0, pic=3612.0)
    client.get(f"/app/shorts/{sh}?reseau=snapchat")
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
    with db.session() as s:
        for j in s.query(Job).filter(Job.kind == "assiste_couper"):
            j.status, j.dedup_key = "failed", None
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "data-recharger" not in page and "Préparer une version de 60 s" in page
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "assiste_couper", Job.status == "queued").count() == 1


def test_le_moment_fort_est_compte_dans_le_temps_du_short_monte():
    """Le passage creux qu'`effets.creux` accélère est AVANT le pic ; un gel au pic allonge les 2 s qui le suivent.
    Le montage note l'un et l'autre dans le temps du short (`variants["pic"]`)."""
    from voilaclip import assiste
    from voilaclip.media import effets, montage
    plan = [montage.Piece("clip", 0.0, 90.0, 70.0)]
    recette = [{"nom": "accelere", "t": 10.0, "reglages": {"de": 10.0, "a": 40.0, "vitesse": 3.0}},
               {"nom": "gel", "t": 70.0, "reglages": {"duree": 0.7}}]
    temps = {0: effets.ligne_de_temps(recette, 0.0, 90.0)}
    pic = assiste.pic_du_short(plan, temps, 70.0, 90.0, intro=0.6)
    # 0,6 s de première image, 10 s à vitesse normale, 30 s à ×3 (10 s), 30 s : le pic à 50,6 s, et non 70,6 s.
    assert pic == {"t": 50.6, "fin": 53.3}                      # 2 s après lui, plus le gel de 0,7 s
    assert assiste.pic_du_short([montage.Piece("clip", 0.0, 90.0, 70.0)], {}, 70.0, 90.0, 0.6) == \
        {"t": 70.6, "fin": 72.6}                                # sans recette : le calcul d'avant
    # La coupe ne tombe jamais avant la fin du moment fort dans le temps du short.
    voix = _voix([(0.5, 10.0), (10.6, 30.0), (31.0, 57.0), (58.2, 75.0)], 75.0)
    assert assiste.point_de_coupe(voix, 75.0, pic=50.6, apres=53.3) == (57.3, "parole")
    assert assiste.point_de_coupe(voix, 75.0, pic=55.0, apres=58.0) == (58.0, "parole")
    assert assiste.point_de_coupe(voix, 75.0, pic=55.0, apres=58.15) == (None, "pic")    # 0,05 s du son qui reprend


def test_un_short_accelere_avant_le_pic_se_recoupe_et_un_ancien_montage_s_estime_prudemment(env):
    from voilaclip import assiste, db, services
    from voilaclip.models import Moment, Short
    with db.session() as s:
        acc = services.login_user(s, email="accelere@example.com", name="Accelere").account_id
    # Le moment fort à 61 s du début du moment : sans le montage, « trop tard » ; noté à 41 s dans le short monté.
    ident = _short(acc, duree=75.0, pic=3661.0)
    with db.session() as s:
        sh = s.get(Short, ident)
        moment = s.get(Moment, sh.moment_id)
        assert assiste.empechement(sh, moment)[0] == "app.assiste.video.impossible.pic"
        sh.variants = {"pic": {"t": 41.0, "fin": 43.0}}
        assert assiste.empechement(sh, moment) is None and assiste._moment_fort(sh, moment) == (41.0, 43.0)
        # Monté avant que le montage note le pic : un gel au pic et un ralenti juste avant allongent l'estimation ;
        # l'accélération n'est pas déduite (le moment fort ne tombe jamais plus tôt qu'en vrai).
        sh.variants = {"montage": {"effets": [
            {"nom": "accelere", "t": 3605.0, "reglages": {"de": 3605.0, "a": 3625.0, "vitesse": 3.0}},
            {"nom": "ralenti", "t": 3630.0, "reglages": {"avant": 0.5, "apres": 0.7, "vitesse": 0.5}},
            {"nom": "gel", "t": 3641.0, "reglages": {"duree": 0.7}},
            {"nom": "gel", "t": 3635.0, "ignore": "conflit", "reglages": {"duree": 5.0}}]}}
        moment.peak = 3640.0
        t, fin = assiste._moment_fort(sh, moment)
        # 40 s du début du moment au pic, plus le ralenti (1,2 s à moitié vitesse : +1,2 s) ; la fin des 2 s qui
        # suivent prend aussi le gel posé entre le pic et elle (+0,7 s). Le gel ignoré ne compte pas.
        assert t == pytest.approx(41.2) and fin == pytest.approx(43.9)


# ---------------------------------------------------------------- seconde relecture du 21/11/2026

def test_une_pause_qui_contient_la_fin_du_moment_fort_se_coupe_et_la_raison_dit_le_vrai():
    """La coupe se pose dans la pause qui contient la fin du moment fort (à cette fin, jamais à moins de 0,10 s du son
    qui reprend). Quand aucune ne tient après elle mais qu'une pause aurait servi sans elle, c'est le moment fort qui
    empêche la coupe (« pic »), pas la voix : « aucune pause entre 35 s et 60 s » serait faux."""
    from voilaclip import assiste
    voix = _voix([(0.5, 10.0), (10.6, 30.0), (31.0, 57.0), (58.2, 75.0)], 75.0)
    assert assiste.point_de_coupe(voix, 75.0, pic=56.0) == (58.0, "parole")
    assert assiste.point_de_coupe(voix, 75.0, pic=56.1) == (58.1, "parole")
    assert assiste.point_de_coupe(voix, 75.0, pic=56.2) == (None, "pic")
    # Une simple pause entre deux mots qui contient la fin du moment fort : de même, à défaut de prise de parole.
    creux = _voix([(0.0, 40.0), (40.6, 57.9), (58.2, 80.0)], 80.0)
    assert assiste.point_de_coupe(creux, 80.0, pic=56.0) == (58.05, "creux")
    # Aucune pause du tout après 30 s : c'est bien la voix.
    assert assiste.point_de_coupe(_voix([(0.0, 30.0), (30.1, 80.0)], 80.0), 80.0, pic=56.0) == (None, "voix")


def test_quand_le_moment_fort_empeche_la_coupe_l_ecran_le_dit(client, sans_reseau, monkeypatch):
    from voilaclip import assiste
    login(client, "Tardif")
    sh = _short(_compte_de("Tardif"), duree=75.0, pic=3656.0)          # moment fort à 56 s, ses 2 s jusqu'à 58 s
    client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
    monkeypatch.setattr(assiste, "_ecouter", lambda video, travail: _voix([(0, 20), (20.6, 57.0), (57.5, 75)], 75.0))
    monkeypatch.setattr(assiste, "couper", lambda *a: pytest.fail("aucune coupe dans les 2 s du moment fort"))
    assiste.tache_couper({"short_id": sh})
    page = html.unescape(client.get(f"/app/shorts/{sh}?reseau=snapchat").text)
    assert "Le moment fort tombe à 56 s" in page and "La voix ne fait aucune pause" not in page


def test_une_nouvelle_version_de_60_s_efface_l_ancienne_et_le_remontage_aussi(client, sans_reseau, monkeypatch):
    """La demande garde l'ancienne version (« ancien ») : la tâche l'efface une fois la nouvelle rangée. Le montage qui
    remplace le short efface aussi les versions de 60 s notées pour lui (`assiste.versions_courtes`)."""
    from voilaclip import assiste, db, storage
    from voilaclip.models import Job, Short
    from voilaclip.models_posts import Post
    login(client, "Remonte")
    sh = _short(_compte_de("Remonte"), duree=75.0, pic=3612.0)
    monkeypatch.setattr(assiste, "_ecouter", lambda video, travail: _voix([(0, 20), (20.6, 55.0), (56.0, 75)], 75.0))

    def coupe(video, sortie, fin):
        sortie.write_bytes(b"1" * 32)
        return sortie
    monkeypatch.setattr(assiste, "couper", coupe)

    def demander_et_couper():
        client.get(f"/app/shorts/{sh}?reseau=snapchat")
        client.post(f"/app/shorts/{sh}/assiste/snapchat", data={"action": "couper"})
        assiste.tache_couper({"short_id": sh})
        with db.session() as s:
            for j in s.query(Job).filter(Job.kind == "assiste_couper"):
                j.status, j.dedup_key = "done", None
            return dict(s.query(Post).filter(Post.short_id == sh, Post.network == "snapchat").one().options["coupe60"])

    premiere = demander_et_couper()
    assert premiere["etat"] == "prete" and premiere["fichier"].endswith("/v1-60s.mp4")
    assert storage.abs_path(premiere["fichier"]).is_file()
    with db.session() as s:
        short = s.get(Short, sh)
        assert assiste.versions_courtes(s, short) == {premiere["fichier"]}     # ce que le montage efface avec v1
        nouvelle = storage.abs_path(short.video_path).with_name("v2.mp4")
        nouvelle.write_bytes(b"2" * 64)
        short.video_path = storage.rel(nouvelle)                              # remonté (le montage n'est pas joué)
    seconde = demander_et_couper()
    assert seconde["etat"] == "prete" and seconde["fichier"].endswith("/v2-60s.mp4") and "ancien" not in seconde
    assert storage.abs_path(seconde["fichier"]).is_file()
    assert not storage.abs_path(premiere["fichier"]).exists()                 # l'ancienne : effacée
    # Jamais un fichier hors du dossier du short, même noté là par erreur.
    with db.session() as s:
        short = s.get(Short, sh)
        assert not assiste._a_effacer(short, "comptes/autre/x/shorts/y-60s.mp4")
        assert not assiste._a_effacer(short, short.video_path)
