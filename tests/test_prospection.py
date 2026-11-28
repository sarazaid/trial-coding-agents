"""Prospection des streamers (voilaclip/prospection.py, voilaclip/prospection_youtube.py, /admin/prospection), sans
aucun appel réel : YouTube et Revenue OS répondent par un faux transport httpx (`prospection.TRANSPORT`).

Éprouvé ici :
- la découverte YouTube : la clé dans l'en-tête (jamais dans l'adresse), les paramètres de recherche, le budget du
  jour, une seule découverte quotidienne, les fiches gardées (adresse pro et sa preuve, mesures, score, 30 jours) ;
- les exclusions d'office (mineurs, refus du démarchage, adultes, e-sport, enfants, clients, opposés, contactés,
  adresse masquée ou absente) : rien n'est gardé des chaînes écartées ;
- le score sur 100 ; la saisie manuelle Twitch et Kick, sans aucun appel réseau ni à l'API de Twitch ;
- la validation obligatoire (case + détail vrai) ; l'export : contacts PUIS campagne « cold » en brouillon, avec la
  clé de prospection, jamais /prepare ni /confirm, jamais la clé transactionnelle ; le plafond de la semaine ;
- le refus sans clé ni domaine ; la purge à 30 jours ; l'opposition ; la page d'administration (404 pour les
  autres) ; le paragraphe de la politique de confidentialité dans les six langues ; les messages des six langues ;
- les correctifs de la relecture du 20/11 : l'opposition transmise à Revenue OS (opt_out) ou, à défaut, dite à
  désinscrire à la main ; le nom « @… » d'une chaîne YouTube ; la fiche fermée quand la chaîne relue devient exclue ;
  la langue choisie gardée ; la recherche pour un autre jeu signalée ; l'export réservé (double clic, appel raté,
  export interrompu) ; la clé transactionnelle reconnue même mal collée.
"""
import ast
import dataclasses
import html
import json
import re
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from conftest import login
from interdits import trouves

CLE_YOUTUBE = "cle-youtube-de-test-0123456789"
CLE_PROSPECTION = "cle-prospection-de-test-0123456789"
CLE_TRANSACTIONNELLE = "cle-transactionnelle-de-test-0123456789"
REVENUEOS = "https://api.revenueos.test"
DOMAINE = "prospection-fictive.fr"
CLE_NUE = re.compile(r"admin\.[a-z0-9_]+\.[a-z0-9_.]+")
RACINE = Path(__file__).resolve().parent.parent


def uc(lettre: str) -> str:
    return "UC" + lettre * 22


@pytest.fixture()
def reglages(env, monkeypatch):
    """Réglages de la prospection pour un test ; par défaut, ni clé YouTube ni clé de prospection."""
    from voilaclip import config

    def poser(**valeurs):
        monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, **valeurs))
    poser(youtube_api_key="", revenueos_prospection_key="", revenueos_cold_domain="", revenueos_api_key="",
          prospection_recherches_jour=8, prospection_jeux=("GTA VI",))
    return poser


@pytest.fixture()
def reseau(monkeypatch):
    """Faux transport : `reseau.reponses` répond par chemin ; chaque requête est gardée dans `reseau.vues`."""
    from voilaclip import prospection

    class Reseau:
        def __init__(self):
            self.vues: list[httpx.Request] = []
            self.repondre = None

        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.vues.append(request)
            if self.repondre is None:
                raise AssertionError(f"aucun appel réseau attendu : {request.method} {request.url}")
            return self.repondre(request)

    r = Reseau()
    monkeypatch.setattr(prospection, "TRANSPORT", httpx.MockTransport(r))
    return r


def _admin(client, nom: str = "Régie") -> str:
    from voilaclip import db
    from voilaclip.models import User

    login(client, nom)
    with db.session() as s:
        user = s.query(User).filter(User.name == nom).one()
        user.is_admin = True
        return user.id


def _fiche(s, **valeurs):
    from voilaclip import prospection
    from voilaclip.models import now
    from voilaclip.models_prospection import Candidat

    quand = valeurs.pop("quand", None) or now()
    champs = {"plateforme": "youtube", "chaine_id": uc("a"), "nom": "Chaîne fictive", "url": "", "langue": "fr",
              "jeu": "GTA VI", "email": "pro@chaine-fictive.fr", "preuve": "Contact pro : pro@chaine-fictive.fr",
              "source": "youtube_api", "collecte_le": quand, "expire_le": quand + prospection.RETENTION,
              "statut": "candidat", **valeurs}
    c = Candidat(**champs)
    s.add(c)
    s.flush()
    return c


def _valider(s, c, par="personne"):
    from voilaclip import prospection
    prospection.valider(s, c, adresse_publiee=True, detail="Son fou rire après la course-poursuite du live de mardi.",
                        langue=c.langue, par=par)


# ---------------------------------------------------------------- textes : adresse pro, exclusions, score

def test_une_adresse_n_est_retenue_que_publiee_pour_les_contacts_pro(env):
    from voilaclip import prospection

    a = prospection.adresse_pro
    assert a("Lives GTA 6 le soir\nContact pro : Pro.Streamer@chaine-fictive.fr") == (
        "pro.streamer@chaine-fictive.fr", "Contact pro : Pro.Streamer@chaine-fictive.fr")
    assert a("📩 Business\n\nboite@chaine-fictive.fr")[0] == "boite@chaine-fictive.fr"   # le mot juste au-dessus
    assert a("Pour les partenariats → partenariats@chaine-fictive.fr")[0] == "partenariats@chaine-fictive.fr"
    assert a("collab@chaine-fictive.fr")[0] == "collab@chaine-fictive.fr"                  # dans l'adresse elle-même
    for texte in ("Mon mail perso : jean@chaine-fictive.fr",                                # aucun mot « pro »
                  "Contact pro : jean [at] chaine-fictive.fr",                              # masquée : jamais démasquée
                  "Contact pro : jean arobase chaine-fictive point fr",
                  "Business : contact@example.com",                                         # adresse d'essai
                  "Contact : noreply@chaine-fictive.fr",
                  ""):
        assert a(texte) is None, texte


def test_exclusions_lues_dans_le_texte(env):
    from voilaclip import prospection

    e = prospection.exclusion_texte
    for texte, motif in (
            ("J'ai 14 ans et je stream GTA", "mineur"), ("je suis en 4e", "mineur"), ("En 3ème, au collège", "mineur"),
            ("I'm 16 and I love GTA", "mineur"), ("15 yo streamer", "mineur"), ("révisions du brevet", "mineur"),
            ("Pas de démarchage svp", "refus_demarchage"), ("NO PROMO, no spam", "refus_demarchage"),
            ("Aucune sollicitation commerciale", "refus_demarchage"), ("Do not contact for sponsorship", "refus_demarchage"),
            ("Contenu NSFW, 18+", "adulte"), ("Lien OnlyFans en bio", "adulte"),
            ("Club e-sport de Lyon", "esport"), ("Structure esport fondée en 2019", "esport"),
            ("Je stream depuis 10 ans", ""), ("15 ans de jeu vidéo derrière moi", ""), ("GTA 6 (PEGI 18)", ""),
            ("college student from Ohio", ""), ("Streamer GTA RP, contact pro en bas", "")):
        assert e(texte) == motif, (texte, e(texte))
    assert e("", nom="Alpha Esports") == "esport" and e("", nom="Team Bravo") == "esport"
    assert e("", nom="Teamfight Tactics FR") == ""


def test_score_sur_100_et_ses_baremes(env):
    from voilaclip import prospection

    n = prospection.noter
    assert n(abonnes=None, spectateurs=120, lives_7j=3, shorts=0) == (
        97, {"taille": 40, "regularite": 22, "volume": 15, "shorts": 20, "heures": 39})
    assert n(abonnes=None, spectateurs=None, lives_7j=None, shorts=None)[0] == 10 + 10 + 7 + 10
    assert n(abonnes=1_000_000, spectateurs=None, lives_7j=7, shorts=200) == (
        47, {"taille": 10, "regularite": 25, "volume": 10, "shorts": 2, "heures": 91})
    assert n(abonnes=40_000, spectateurs=None, lives_7j=0, shorts=12)[0] == 40 + 0 + 3 + 8
    # Les spectateurs, quand on les a, passent avant les abonnés.
    assert n(abonnes=1_000_000, spectateurs=30, lives_7j=1, shorts=None)[1]["taille"] == 30
    for abonnes in (0, 600, 5_000, 50_000, 200_000, 10**7):
        for lives in (None, 0, 1, 2, 4, 7):
            for shorts in (None, 0, 5, 30, 500):
                assert 0 <= n(abonnes=abonnes, spectateurs=None, lives_7j=lives, shorts=shorts)[0] <= 100


# ---------------------------------------------------------------- découverte YouTube

def _faux_youtube(reseau, chaines: dict, *, live=("A",), terminees=("A", "B", "C", "D", "E", "F", "G", "H", "I"),
                  spectateurs="120", shorts=3):
    """Un faux YouTube : `chaines` {lettre: (titre, description, abonnés, pour_enfants)} ; le nom « @… » de la
    chaîne A est « @chainea ». Les lives terminés sont d'hier : avec le live en cours, la chaîne A a deux jours de
    live sur sept."""
    from voilaclip.models import now
    hier = (now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def repondre(request: httpx.Request) -> httpx.Response:
        chemin, p = request.url.path, dict(request.url.params)
        assert request.url.host == "www.googleapis.com" and chemin.startswith("/youtube/v3/")
        assert request.headers.get("x-goog-api-key") == CLE_YOUTUBE and CLE_YOUTUBE not in str(request.url)
        if chemin.endswith("/search"):
            assert p["type"] == "video" and p["regionCode"] == "FR" and p["relevanceLanguage"] == "fr"
            assert "GTA 6" in p["q"] and "|" in p["q"] and p["eventType"] in ("live", "completed")
            assert ("publishedAfter" in p) == (p["eventType"] == "completed")
            lettres = live if p["eventType"] == "live" else terminees
            items = [{"id": {"videoId": f"v-{p['eventType']}-{x}"}, "snippet": {
                "channelId": uc(x.lower()), "publishedAt": hier,
                "liveBroadcastContent": "live" if p["eventType"] == "live" else "none"}} for x in lettres]
            return httpx.Response(200, json={"items": items})
        if chemin.endswith("/channels"):
            items = []
            for ident in p["id"].split(","):
                lettre = ident[2].upper()
                if lettre in chaines:
                    titre, description, abonnes, enfants = chaines[lettre]
                    items.append({"id": ident, "snippet": {"title": titre, "description": description,
                                                           "defaultLanguage": "fr",
                                                           "customUrl": f"@chaine{lettre.lower()}"},
                                  "statistics": {"subscriberCount": str(abonnes), "videoCount": "300"},
                                  "status": {"madeForKids": enfants}})
            return httpx.Response(200, json={"items": items})
        if chemin.endswith("/videos"):
            return httpx.Response(200, json={"items": [{"id": v, "liveStreamingDetails": {"concurrentViewers": spectateurs}}
                                                       for v in p["id"].split(",")]})
        if chemin.endswith("/playlistItems"):
            assert p["playlistId"].startswith("UUSH")
            return httpx.Response(200, json={"pageInfo": {"totalResults": shorts}})
        raise AssertionError(chemin)
    reseau.repondre = repondre


CHAINES = {
    "A": ("Streamer GTA FR", "Lives GTA 6 tous les soirs\nContact pro : pro.streamer@chaine-fictive.fr", 12000, False),
    "B": ("Petit joueur", "J'ai 14 ans et je stream GTA\nBusiness : ado@chaine-fictive.fr", 300, False),
    "C": ("Sans démarchage", "Pas de démarchage svp.\nContact : c@chaine-fictive.fr", 5000, False),
    "D": ("Sans adresse", "Je stream GTA 6 le soir.", 800, False),
    "E": ("Déjà cliente", "Contact pro : client@chaine-fictive.fr", 9000, False),
    "F": ("Pour les petits", "Contact pro : f@chaine-fictive.fr", 9000, True),
    "G": ("Adresse masquée", "Contact pro : g [at] chaine-fictive.fr", 9000, False),
    "H": ("Alpha Esports", "Club e-sport. Partenariats : h@chaine-fictive.fr", 90000, False),
    "I": ("Nuit", "Contenu NSFW. Business : i@chaine-fictive.fr", 9000, False),
}


def _client_en_base(email: str) -> None:
    from voilaclip import db
    from voilaclip.models import Account, User

    with db.session() as s:
        compte = Account(name="Client fictif")
        s.add(compte)
        s.flush()
        s.add(User(account_id=compte.id, email=email, name="Client fictif"))


def test_decouverte_youtube_garde_les_bonnes_chaines_et_rien_des_autres(reglages, reseau):
    from sqlalchemy import select

    from voilaclip import db, prospection
    from voilaclip.models import now
    from voilaclip.models_prospection import Candidat, Passage

    reglages(youtube_api_key=CLE_YOUTUBE)
    _client_en_base("client@chaine-fictive.fr")
    _faux_youtube(reseau, CHAINES)
    bilan = prospection.tache({})
    d = bilan["decouverte"]
    assert (d["recherches"], d["chaines"], d["nouvelles"], d["rafraichies"], d["erreur"]) == (2, 9, 1, 0, "")
    assert d["exclues"] == {"mineur": 1, "refus_demarchage": 1, "sans_adresse": 2, "client": 1, "pour_enfants": 1,
                            "esport": 1, "adulte": 1}
    with db.session() as s:
        (c,) = s.scalars(select(Candidat)).all()   # rien n'est gardé des chaînes écartées
        assert (c.plateforme, c.chaine_id, c.nom, c.email, c.statut, c.source) == (
            "youtube", uc("a"), "Streamer GTA FR", "pro.streamer@chaine-fictive.fr", "candidat", "youtube_api")
        assert c.preuve == "Contact pro : pro.streamer@chaine-fictive.fr" and c.jeu == "GTA VI" and c.langue == "fr"
        assert c.pseudo == "chainea"   # son nom « @… » : une opposition ou un client le donne souvent seul
        assert (c.abonnes, c.spectateurs, c.observations, c.lives_7j, c.shorts) == (12000, 120, 1, 2, 3)
        assert c.url == f"https://www.youtube.com/channel/{uc('a')}"
        assert c.score == prospection.noter(abonnes=12000, spectateurs=120, lives_7j=2, shorts=3)[0]
        assert c.expire_le - c.collecte_le == timedelta(days=30) and abs(c.collecte_le - now()) < timedelta(minutes=1)
        (p,) = s.scalars(select(Passage)).all()
        assert (p.origine, p.recherches, p.jeux) == ("auto", 2, ["GTA VI"])
        assert "chaine-fictive" not in json.dumps(p.exclues) and not p.par
    assert len([r for r in reseau.vues if r.url.path.endswith("/search")]) == 2
    # Une seule découverte quotidienne : le passage suivant du jour ne cherche rien.
    vues = len(reseau.vues)
    assert prospection.tache({})["decouverte"] == "deja_faite" and len(reseau.vues) == vues


def test_decouverte_rafraichit_et_respecte_le_budget_du_jour(reglages, reseau):
    from sqlalchemy import select

    from voilaclip import db, prospection
    from voilaclip.models import now
    from voilaclip.models_prospection import Candidat

    reglages(youtube_api_key=CLE_YOUTUBE, prospection_recherches_jour=3)
    _faux_youtube(reseau, {"A": CHAINES["A"]}, terminees=("A",))
    assert prospection.tache({})["decouverte"]["nouvelles"] == 1
    with db.session() as s:
        c = s.scalars(select(Candidat)).one()
        c.collecte_le = c.expire_le = now() - timedelta(days=10)   # vue il y a longtemps
        c.expire_le = c.collecte_le + prospection.RETENTION
    _faux_youtube(reseau, {"A": CHAINES["A"]}, terminees=("A",), spectateurs="60")
    # À la demande : il reste une recherche sur trois ; le rafraîchissement redonne 30 jours et moyenne les relevés.
    d = prospection.tache({"sur_demande": True, "jeu": "GTA VI", "par": "personne"})["decouverte"]
    assert (d["recherches"], d["rafraichies"]) == (1, 1)
    with db.session() as s:
        c = s.scalars(select(Candidat)).one()
        assert (c.spectateurs, c.observations) == (90, 2) and c.expire_le > now() + timedelta(days=29)
    vues = len(reseau.vues)
    d = prospection.tache({"sur_demande": True, "jeu": "GTA VI"})["decouverte"]
    assert d["erreur"] == "budget du jour épuisé" and len(reseau.vues) == vues


def test_quota_epuise_le_passage_s_arrete_sans_rien_casser(reglages, reseau):
    from voilaclip import prospection

    reglages(youtube_api_key=CLE_YOUTUBE)
    reseau.repondre = lambda request: httpx.Response(403, json={"error": {"code": 403, "errors": [
        {"reason": "quotaExceeded"}], "message": "quota"}})
    d = prospection.tache({})["decouverte"]
    assert "quotaExceeded" in d["erreur"] and d["nouvelles"] == 0 and CLE_YOUTUBE not in d["erreur"]


def test_sans_cle_youtube_la_decouverte_est_inerte(reglages, reseau, client):
    from voilaclip import db, prospection
    from voilaclip.models import Job

    assert prospection.tache({}) == {"effacees": 0, "decouverte": "inerte"} and not reseau.vues
    _admin(client)
    page = html.unescape(client.get("/admin/prospection").text)
    assert "Découverte YouTube inerte" in page and "YOUTUBE_API_KEY" in page
    assert re.search(r"<button[^>]*disabled[^>]*>Chercher sur YouTube maintenant</button>", page)
    r = client.post("/admin/prospection/decouvrir", data={"jeu": "GTA VI"}, follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        assert s.query(Job).filter(Job.kind == "prospection").count() == 0


def test_la_decouverte_a_la_demande_passe_par_le_worker(reglages, client):
    from voilaclip import db, jobs, pipeline
    from voilaclip.models import Job

    assert "prospection" in jobs.PERIODIC and jobs.PERIODIC["prospection"][0] <= timedelta(hours=24)
    assert "prospection" in pipeline.HANDLERS
    reglages(youtube_api_key=CLE_YOUTUBE)
    _admin(client)
    assert client.post("/admin/prospection/decouvrir", data={"jeu": "Jeu qui n'existe pas"}).status_code == 200
    client.post("/admin/prospection/decouvrir", data={"jeu": "gta 6"})
    with db.session() as s:
        (job,) = s.query(Job).filter(Job.kind == "prospection").all()
        assert job.payload["sur_demande"] is True and job.payload["jeu"] == "GTA VI"


def test_aucun_appel_reseau_en_test_sans_faux_transport(env, monkeypatch):
    from voilaclip import prospection

    monkeypatch.setattr(prospection, "TRANSPORT", None)
    with pytest.raises(RuntimeError):
        prospection.client_http()


# ---------------------------------------------------------------- saisie manuelle Twitch et Kick

def test_la_prospection_n_appelle_jamais_l_api_de_twitch():
    for nom in ("prospection.py", "prospection_youtube.py", "web/admin_prospection.py"):
        source = (RACINE / "voilaclip" / nom).read_text(encoding="utf-8")
        modules = {n.module or "" for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ImportFrom)} | {
            a.name for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Import) for a in n.names}
        assert not any("integrations" in m or "twitch" in m for m in modules), (nom, modules)
        assert "api.twitch.tv" not in source and "id.twitch.tv" not in source and "helix" not in source.lower()
        assert "twitch_client" not in source


def test_saisie_manuelle_twitch_et_kick_sans_appel_reseau(reglages, reseau, client):
    from sqlalchemy import select

    from voilaclip import db
    from voilaclip.models import Account, Connection
    from voilaclip.models_prospection import Candidat

    _admin(client)
    r = client.post("/admin/prospection/saisir", data={
        "plateforme": "twitch", "adresse": "https://www.twitch.tv/StreamerFictif", "jeu": "GTA VI", "langue": "fr",
        "spectateurs": "45", "lives_7j": "4", "email": "Pro@Chaine-Fictive.fr",
        "preuve": "panneau « Business » sous le live, vu le 20/11", "description": "Lives GTA RP"},
        follow_redirects=False)
    assert r.status_code == 303 and "#c-" in r.headers["location"]
    client.post("/admin/prospection/saisir", data={"plateforme": "kick", "adresse": "kick.com/autre-chaine",
                                                   "jeu": "Fortnite", "nom": "Autre chaîne"})
    with db.session() as s:
        t, k = (s.scalar(select(Candidat).where(Candidat.plateforme == p)) for p in ("twitch", "kick"))
        assert (t.chaine_id, t.url, t.email, t.spectateurs, t.lives_7j, t.source) == (
            "streamerfictif", "https://www.twitch.tv/streamerfictif", "pro@chaine-fictive.fr", 45, 4, "saisie")
        assert t.score > 0 and t.saisi_par and t.expire_le > t.collecte_le
        assert (k.chaine_id, k.url, k.email, k.nom) == ("autre-chaine", "https://kick.com/autre-chaine", None,
                                                        "Autre chaîne")
        compte = Account(name="Cliente Twitch")
        s.add(compte)
        s.flush()
        s.add(Connection(account_id=compte.id, provider="twitch", external_id="999", display_name="ClienteTwitch",
                         meta={"login": "clientetwitch"}))
    refus = (
        ({"adresse": "https://www.twitch.tv/clientetwitch"}, "client ou ancien client"),
        ({"adresse": "twitch.tv/mineur", "description": "J'ai 13 ans"}, "mineur probable"),
        ({"adresse": "twitch.tv/nopromo", "description": "Pas de démarchage"}, "refuse le démarchage"),
        ({"adresse": "twitch.tv/sanspreuve", "email": "x@chaine-fictive.fr"}, "Dis où le streamer publie"),
        ({"adresse": "https://www.youtube.com/@pasici"}, "illisible"),
        ({"adresse": "twitch.tv/streamerfictif"}, "déjà une fiche"),
        ({"adresse": "twitch.tv/autre", "spectateurs": "beaucoup"}, "Nombre invalide"),
        ({"plateforme": "youtube", "adresse": uc("z")}, "Twitch et Kick"),
    )
    for champs, attendu in refus:
        donnees = {"plateforme": "twitch", "jeu": "GTA VI", **champs}
        page = html.unescape(client.post("/admin/prospection/saisir", data=donnees).text)
        assert attendu in page, (champs, attendu)
    with db.session() as s:
        assert s.query(Candidat).count() == 2
    assert not reseau.vues   # ni Twitch, ni Kick, ni personne : la saisie est manuelle


# ---------------------------------------------------------------- validation obligatoire

def test_validation_par_une_personne_obligatoire(reglages, client):
    from voilaclip import db
    from voilaclip.models_prospection import Candidat

    admin = _admin(client)
    with db.session() as s:
        ident = _fiche(s).id
        sans = _fiche(s, chaine_id=uc("b"), email=None, preuve="").id
    for donnees, attendu in (({"detail": "Un moment précis et vrai de son live."}, "Coche la case"),
                             ({"adresse_publiee": "1", "detail": "trop court"}, "20 signes au moins"),
                             ({"adresse_publiee": "1", "detail": " "}, "20 signes au moins")):
        page = html.unescape(client.post(f"/admin/prospection/{ident}/valider", data=donnees).text)
        assert attendu in page, donnees
    page = html.unescape(client.post(f"/admin/prospection/{sans}/valider", data={
        "adresse_publiee": "1", "detail": "Un moment précis et vrai de son live."}).text)
    assert "ne peut pas être validée" in page
    with db.session() as s:
        assert {c.statut for c in s.query(Candidat)} == {"candidat"}
    client.post(f"/admin/prospection/{ident}/valider", data={
        "adresse_publiee": "1", "detail": "Son fou rire après la course-poursuite de mardi.", "langue": "en"})
    with db.session() as s:
        c = s.get(Candidat, ident)
        assert (c.statut, c.adresse_publiee, c.valide_par, c.langue) == ("valide", True, admin, "en")
        assert c.detail_vrai.startswith("Son fou rire") and c.valide_le is not None
    client.post(f"/admin/prospection/{ident}/revoir", data={})
    with db.session() as s:
        c = s.get(Candidat, ident)
        assert (c.statut, c.adresse_publiee, c.detail_vrai, c.valide_par) == ("candidat", False, "", None)
    client.post(f"/admin/prospection/{ident}/ecarter", data={"raison": "Ne parle pas de jeux"})
    with db.session() as s:
        assert (s.get(Candidat, ident).statut, s.get(Candidat, ident).raison) == ("ecarte", "Ne parle pas de jeux")


# ---------------------------------------------------------------- export vers Revenue OS

def _revenueos(reglages, **plus):
    reglages(revenueos_prospection_key=CLE_PROSPECTION, revenueos_cold_domain=DOMAINE,
             revenueos_api_key=CLE_TRANSACTIONNELLE, revenueos_base_url=REVENUEOS, **plus)


def _faux_revenueos(reseau, *, exclus: dict | None = None, contacts: int = 200, campagnes: int = 201,
                    desinscriptions: int = 200, pendant=None):
    """Un faux Revenue OS. `contacts`, `campagnes`, `desinscriptions` : le code rendu (≥ 400 : une panne) ;
    `reseau.desinscrites` : les adresses reçues avec `opt_out` ; `pendant` : appelé une fois, pendant le premier
    envoi des contacts d'un lot (un second export lancé à ce moment-là, par exemple)."""
    numeros = iter(range(41, 100))
    reseau.desinscrites = []
    attente = [pendant] if pendant else []

    def repondre(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.host == "api.revenueos.test"
        assert request.headers["authorization"] == f"Bearer {CLE_PROSPECTION}"
        if request.url.path == "/v1/mail/contacts":
            corps = json.loads(request.content)
            if corps.get("opt_out"):
                assert set(corps) == {"opt_out", "contacts", "source"}
                assert corps["source"] == "voilaclip:prospection:opposition"
                if desinscriptions >= 400:
                    return httpx.Response(desinscriptions, json={"detail": "panne"})
                reseau.desinscrites += [c["email"] for c in corps["contacts"]]
                return httpx.Response(200, json={"crees": 0, "fusionnes": len(corps["contacts"])})
            while attente:
                attente.pop()()
            if contacts >= 400:
                return httpx.Response(contacts, json={"detail": "panne"})
            return httpx.Response(200, json={"crees": len(corps["contacts"]), "fusionnes": 0})
        if request.url.path == "/v1/mail/campaigns":
            if campagnes >= 400:
                return httpx.Response(campagnes, json={"detail": "panne"})
            corps = json.loads(request.content)
            n = next(numeros)
            refuses = {e: m for e, m in (exclus or {}).items() if e in corps["contact_emails"]}
            return httpx.Response(201, json={"id": n, "type": "cold", "status": "draft",
                                             "audience": len(corps["contact_emails"]) - len(refuses),
                                             "excluded": refuses, "unknown_emails": [],
                                             "next": [f"POST /v1/campaigns/{n}/prepare", f"POST /v1/campaigns/{n}/confirm"]})
        raise AssertionError(f"route inattendue : {request.url.path}")
    reseau.repondre = repondre


def test_export_contacts_puis_campagne_brouillon_jamais_lancee(reglages, reseau, client):
    from sqlalchemy import select

    from voilaclip import db, prospection
    from voilaclip.models import now
    from voilaclip.models_prospection import Candidat, Empreinte

    _revenueos(reglages)
    _faux_revenueos(reseau)
    admin = _admin(client)
    with db.session() as s:
        fr = _fiche(s, nom="Chaîne FR", email="fr@chaine-fictive.fr", score=80)
        en = _fiche(s, chaine_id=uc("b"), nom="Chaîne EN", email="en@chaine-fictive.fr", langue="en", score=60)
        _valider(s, fr, admin)
        _valider(s, en, admin)
        attente = _fiche(s, chaine_id=uc("c"), email="attente@chaine-fictive.fr").id   # pas validée : ne part pas
        twitch = _fiche(s, plateforme="twitch", chaine_id="autre", email="tw@chaine-fictive.fr")
        _valider(s, twitch, admin)
        ids = (fr.id, en.id, twitch.id)
    r = client.post("/admin/prospection/exporter", data={"plateforme": "youtube", "confirmer": "1"})
    page = html.unescape(r.text)
    assert "Campagne brouillon 41 créée" in page and "Campagne brouillon 42 créée" in page

    chemins = [q.url.path for q in reseau.vues]
    assert chemins == ["/v1/mail/contacts", "/v1/mail/campaigns", "/v1/mail/campaigns"]   # contacts d'abord
    assert not any(m in str(q.url) for q in reseau.vues for m in ("prepare", "confirm"))
    assert all(CLE_TRANSACTIONNELLE not in json.dumps(dict(q.headers)) for q in reseau.vues)
    contacts = json.loads(reseau.vues[0].content)
    assert contacts["source"] == f"voilaclip:prospection:youtube:{now().date().isoformat()}"
    assert sorted(contacts["contacts"], key=lambda c: c["email"]) == [
        {"email": "en@chaine-fictive.fr", "full_name": "Chaîne EN", "company": "Chaîne EN"},
        {"email": "fr@chaine-fictive.fr", "full_name": "Chaîne FR", "company": "Chaîne FR"}]
    campagnes = [json.loads(q.content) for q in reseau.vues[1:]]
    par_langue = {c["contact_emails"][0].split("@")[0]: c for c in campagnes}
    for langue, c in par_langue.items():
        assert (c["type"], c["reply_mode"], c["sender_domain"]) == ("cold", "manual", DOMAINE)
        assert set(c) == {"type", "name", "sender_domain", "steps", "contact_emails", "reply_mode"}   # ni lancement
        assert [st["delay_days"] for st in c["steps"]] == [0, 7] and len(c["steps"]) == 2
        for st in c["steps"]:
            assert "{company}" in st["body"] and "http://testserver/confidentialite#prospection" in st["body"]
            assert "ASPHERE SAS" in st["body"] and "VoilaClip" in st["body"] and "ASphere" in st["body"]
            assert not re.search(r"\{(?!company\})", st["body"] + st["subject"])   # aucun champ oublié
            assert "@" not in st["body"] and trouves(st["body"], langue) == []
    assert "ta chaîne YouTube" in par_langue["fr"]["steps"][0]["body"] and "stop" in par_langue["fr"]["steps"][0]["body"]
    assert "your YouTube channel" in par_langue["en"]["steps"][0]["body"]

    with db.session() as s:
        fr, en, twitch = (s.get(Candidat, i) for i in ids)
        assert {(fr.statut, fr.campagne), (en.statut, en.campagne)} == {("exporte", "41"), ("exporte", "42")}
        assert s.get(Candidat, attente).statut == "candidat" and twitch.statut == "valide"
        genres = sorted(e.genre for e in s.scalars(select(Empreinte)))
        assert genres == ["adresse_contactee"] * 2 + ["chaine_contactee"] * 2
        # Une chaîne contactée ne l'est plus jamais, même après la purge de sa fiche.
        refs = prospection.connus(s)
        assert prospection.exclusion_connue(refs, "youtube", uc("a"), None) == "deja_contactee"
        assert prospection.exclusion_connue(refs, "kick", "x", "fr@chaine-fictive.fr") == "deja_contactee"
    vues = len(reseau.vues)
    page = html.unescape(client.post("/admin/prospection/exporter", data={"plateforme": "youtube", "confirmer": "1"}).text)
    assert "Aucune fiche validée" in page and len(reseau.vues) == vues


def test_export_plafond_de_la_semaine_et_refus_de_revenue_os(reglages, reseau, env):
    from voilaclip import db, prospection
    from voilaclip.models_prospection import Candidat, Empreinte

    _revenueos(reglages)
    _faux_revenueos(reseau, exclus={"deux@chaine-fictive.fr": "déjà sollicitée ou exclue dans l'espace"})
    with db.session() as s:
        un, deux = _fiche(s, email="un@chaine-fictive.fr"), _fiche(s, chaine_id=uc("b"), email="deux@chaine-fictive.fr")
        _valider(s, un)
        _valider(s, deux)
        bilan = prospection.exporter(s, "youtube", "personne")
        assert (bilan["exportes"], bilan["ecartes"]) == (1, 1)
        assert s.get(Candidat, deux.id).statut == "ecarte" and "Revenue OS" in s.get(Candidat, deux.id).raison
        for i in range(prospection.LOT_SEMAINE):
            s.add(Empreinte(genre="chaine_contactee", empreinte=f"{i:064d}"))
        trois = _fiche(s, chaine_id=uc("c"), email="trois@chaine-fictive.fr")
        _valider(s, trois)
        vues = len(reseau.vues)
        with pytest.raises(prospection.Refus, match="Plafond atteint"):
            prospection.exporter(s, "youtube", "personne")
        assert len(reseau.vues) == vues


@pytest.mark.parametrize("valeurs,attendu", [
    ({}, "REVENUEOS_PROSPECTION_KEY est absent"),
    ({"revenueos_prospection_key": CLE_TRANSACTIONNELLE, "revenueos_api_key": CLE_TRANSACTIONNELLE},
     "est la clé des e-mails du produit"),
    # La même clé, collée avec un retour à la ligne dans REVENUEOS_API_KEY (lue sans nettoyage) : toujours refusée.
    ({"revenueos_prospection_key": CLE_TRANSACTIONNELLE, "revenueos_api_key": f" {CLE_TRANSACTIONNELLE}\n"},
     "est la clé des e-mails du produit"),
    ({"revenueos_prospection_key": CLE_PROSPECTION}, "REVENUEOS_COLD_DOMAIN est absent"),
])
def test_sans_cle_ni_domaine_de_prospection_rien_ne_s_exporte(reglages, reseau, client, valeurs, attendu):
    from voilaclip import db
    from voilaclip.models_prospection import Candidat

    reglages(**{"revenueos_api_key": CLE_TRANSACTIONNELLE, "revenueos_base_url": REVENUEOS, **valeurs})
    _admin(client)
    with db.session() as s:
        c = _fiche(s)
        _valider(s, c)
    page = html.unescape(client.get("/admin/prospection").text)
    assert attendu in page and re.search(r"<button[^>]*disabled[^>]*>Exporter le lot</button>", page)
    page = html.unescape(client.post("/admin/prospection/exporter", data={"plateforme": "youtube", "confirmer": "1"}).text)
    assert attendu in page and not reseau.vues
    with db.session() as s:
        assert s.query(Candidat).one().statut == "valide"


def test_export_demande_une_confirmation(reglages, reseau, client):
    _revenueos(reglages)
    _admin(client)
    page = html.unescape(client.post("/admin/prospection/exporter", data={"plateforme": "youtube"}).text)
    assert "Coche la case de confirmation" in page and not reseau.vues


# ---------------------------------------------------------------- purge à 30 jours, opposition

def test_purge_a_30_jours(reglages, client):
    from voilaclip import db, prospection
    from voilaclip.models import now
    from voilaclip.models_prospection import Candidat, Empreinte, Passage

    _admin(client)
    with db.session() as s:
        vieille = _fiche(s, nom="Vieille chaîne", quand=now() - timedelta(days=31))
        exportee = _fiche(s, chaine_id=uc("b"), nom="Exportée il y a longtemps", statut="exporte",
                          quand=now() - timedelta(days=30, minutes=1))
        _fiche(s, chaine_id=uc("c"), nom="Chaîne récente")
        s.add(Empreinte(genre="adresse_opposee", empreinte="0" * 64))
        s.add(Passage(jour="2026-08-01", created_at=now() - timedelta(days=100)))
        s.add(Passage(jour="2026-11-19", created_at=now() - timedelta(days=1)))
        ids = (vieille.id, exportee.id)
    page = html.unescape(client.get("/admin/prospection?statut=tous").text)
    assert "Chaîne récente" in page and "Vieille chaîne" not in page   # une fiche échue ne s'affiche plus
    assert prospection.tache({})["effacees"] == 2
    with db.session() as s:
        assert [c.nom for c in s.query(Candidat)] == ["Chaîne récente"] and not any(s.get(Candidat, i) for i in ids)
        assert s.query(Empreinte).count() == 1 and s.query(Passage).count() == 1   # empreintes gardées


def test_opposition_vide_la_fiche_et_tient_pour_toujours(reglages, reseau, client):
    from voilaclip import db, prospection
    from voilaclip.models_prospection import Candidat

    reglages(youtube_api_key=CLE_YOUTUBE)
    _admin(client)
    with db.session() as s:
        ident = _fiche(s, nom="Streamer GTA FR", email="pro.streamer@chaine-fictive.fr").id
    page = html.unescape(client.post(f"/admin/prospection/{ident}/opposer", data={}).text)
    assert "Coche la case de confirmation" in page
    client.post(f"/admin/prospection/{ident}/opposer", data={"confirmer": "1"})
    with db.session() as s:
        c = s.get(Candidat, ident)
        assert (c.statut, c.nom, c.email, c.preuve, c.url) == ("oppose", "", None, "", "")
        assert c.chaine_id.startswith("#") and uc("a") not in c.chaine_id
    # La découverte la retrouve : elle est écartée (son adresse est opposée), sans fiche nouvelle.
    _faux_youtube(reseau, {"A": CHAINES["A"]}, terminees=("A",))
    d = prospection.tache({})["decouverte"]
    assert d["nouvelles"] == 0 and d["exclues"] == {"adresse_opposee": 1}
    with db.session() as s:
        refs = prospection.connus(s)
        assert prospection.exclusion_connue(refs, "youtube", uc("a"), "nouvelle@chaine-fictive.fr") == "chaine_opposee"
    # Une opposition reçue ailleurs (formulaire, réponse « stop ») : l'adresse ne repasse plus, même à la main.
    client.post("/admin/prospection/opposition", data={"email": "Autre@Chaine-Fictive.fr", "plateforme": "twitch",
                                                       "chaine": "https://www.twitch.tv/autrechaine", "confirmer": "1"})
    page = html.unescape(client.post("/admin/prospection/saisir", data={
        "plateforme": "kick", "adresse": "kick.com/nouvelle", "jeu": "GTA VI", "email": "autre@chaine-fictive.fr",
        "preuve": "bio de la chaîne"}).text)
    assert "adresse opposée" in page
    page = html.unescape(client.post("/admin/prospection/saisir", data={
        "plateforme": "twitch", "adresse": "twitch.tv/autrechaine", "jeu": "GTA VI"}).text)
    assert "chaîne opposée" in page
    with db.session() as s:
        assert s.query(Candidat).count() == 1


# ---------------------------------------------------------------- page d'administration

def test_la_page_est_reservee_a_l_administration_et_se_rend_propre(reglages, client):
    from voilaclip import db
    from voilaclip.models import now
    from voilaclip.models_prospection import Passage

    login(client, "Streamer ordinaire")
    assert client.get("/admin/prospection").status_code == 404
    assert client.post("/admin/prospection/exporter", data={"plateforme": "youtube", "confirmer": "1"}).status_code == 404
    client.post("/auth/deconnexion")
    _admin(client)
    with db.session() as s:
        _fiche(s, nom="Chaîne YouTube", score=70)
        _fiche(s, plateforme="twitch", chaine_id="chainetwitch", nom="Chaîne Twitch", jeu="Fortnite", email=None)
        v = _fiche(s, chaine_id=uc("v"), nom="Chaîne validée")
        _valider(s, v)
        en_route = _fiche(s, chaine_id=uc("e"), nom="Chaîne en route", email="route@chaine-fictive.fr")
        _valider(s, en_route)
        en_route.statut, en_route.exporte_le = "envoi", now()
        s.add(Passage(jour="2026-11-20", recherches=2, appels=5, chaines=9, nouvelles=1,
                      exclues={"mineur": 1, "sans_adresse": 2}))
    r = client.get("/admin/prospection")
    assert r.status_code == 200
    page = html.unescape(r.text)
    assert not CLE_NUE.search(re.sub(r'(href|action|src)="[^"]*"', "", page)), CLE_NUE.search(page)
    assert "<style" not in r.text and not re.search(r"\son[a-z]+=", r.text)
    for balise in re.findall(r"<script\b[^>]*>", r.text):
        assert 'src="/static/js/' in balise
    assert "Chaîne YouTube" in page and "Chaîne Twitch" in page and "Chaîne validée" in page
    assert "mineur probable : 1" in page and "Score 70/100" in page and "Prospection" in page
    assert "Pas d'adresse publiée pour les contacts pro" in page   # la fiche Twitch sans adresse
    assert "Chaîne en route" in page and "Envoi en cours" in page and "remise à Revenue OS en cours depuis" in page
    # Export et recherche ne partent qu'une fois : le bouton se désactive à l'envoi (prospection.js).
    assert 'src="/static/js/prospection.js?v=1"' in r.text
    assert re.search(r'<form[^>]*action="/admin/prospection/exporter"[^>]*data-un-envoi', r.text)
    assert re.search(r'<form[^>]*action="/admin/prospection/decouvrir"[^>]*data-un-envoi', r.text)
    assert client.get("/static/js/prospection.js").status_code == 200
    assert 'href="/admin/prospection"' in r.text   # dans le sous-menu
    twitch = html.unescape(client.get("/admin/prospection?plateforme=twitch").text)
    assert "Chaîne Twitch" in twitch and "Chaîne YouTube" not in twitch
    valides = html.unescape(client.get("/admin/prospection?statut=valide").text)
    assert "Chaîne validée" in valides and "Chaîne YouTube" not in valides
    jeu = html.unescape(client.get("/admin/prospection?jeu=Fortnite").text)
    assert "Chaîne Twitch" in jeu and "Chaîne validée" not in jeu
    assert client.get("/static/css/prospection.css").status_code == 200


# ---------------------------------------------------------------- textes publics : politique, messages

def test_politique_de_confidentialite_prospection_dans_les_six_langues(reglages, client):
    texte = html.unescape(client.get("/confidentialite").text)
    assert 'id="prospection"' in texte and "Prospection des créateurs" in texte
    for code, titre in (("en", "Creator outreach"), ("es", "Prospección de creadores"),
                        ("de", "Ansprache von Creators"), ("it", "Contatto dei creator"),
                        ("pt", "Prospeção de criadores")):
        assert f'<details lang="{code}">' in texte and titre in texte, code
    for attendu in ("intérêt légitime", "30 jours après leur collecte", "réponds « stop »", "Twitch et Kick",
                    "empreinte non réversible", "mineurs"):
        assert attendu in texte.replace(" ", " "), attendu
    assert 'href="/en/contact"' in texte and 'href="/contact"' in texte
    # Après un premier message, l'empreinte reste sans limite de durée : la page le dit (tableau et paragraphe).
    assert texte.count("sans limite de durée") >= 2 and "with no time limit" in texte
    for attendu in ("sin límite de tiempo", "ohne zeitliche Begrenzung", "senza limiti di tempo", "sem limite de tempo"):
        assert attendu in texte, attendu
    assert "Sur YouTube" not in texte   # sans clé YouTube, rien n'est lu sur YouTube : la page ne le dit pas
    assert trouves(texte) == []
    reglages(youtube_api_key=CLE_YOUTUBE)
    texte = html.unescape(client.get("/confidentialite").text)
    assert "Sur YouTube" in texte and "On YouTube" in texte and "interface officielle de YouTube" in texte


def test_messages_de_la_campagne_dans_les_six_langues(env):
    from voilaclip import i18n, prospection

    for lang in i18n.LANGS:
        for plateforme in ("youtube", "twitch", "kick"):
            m1, m2 = prospection.messages(lang, plateforme, "GTA VI")
            assert (m1["delay_days"], m2["delay_days"]) == (0, prospection.DELAI_DERNIER)
            for m in (m1, m2):
                corps = m["body"]
                assert m["subject"] and "{company}" in corps and "/confidentialite#prospection" in corps
                assert "stop" in corps and "ASPHERE SAS" in corps and "@" not in corps
                assert not re.search(r"\{(?!company\})", corps + m["subject"]), (lang, plateforme)
                assert trouves(corps, lang) == [] and "courriel.prospection" not in corps
            assert "GTA VI" in m1["body"]
        # Chaque langue a SES textes (pas un repli sur l'anglais ou le français).
        assert prospection.messages(lang, "youtube", "GTA VI") != prospection.messages(
            "en" if lang != "en" else "fr", "youtube", "GTA VI")


# ---------------------------------------------------------------- correctifs de la relecture du 20/11/2026

def test_opposition_apres_export_desinscrit_l_adresse_chez_revenue_os(reglages, reseau, client):
    """Bloquant : une opposition sur une fiche exportée arrête aussi la campagne de Revenue OS (opt_out)."""
    from voilaclip import db
    from voilaclip.models_prospection import Candidat

    _revenueos(reglages)
    _faux_revenueos(reseau)
    admin = _admin(client)
    with db.session() as s:
        c = _fiche(s, nom="Chaîne exportée", email="exportee@chaine-fictive.fr")
        _valider(s, c, admin)
        ident = c.id
    client.post("/admin/prospection/exporter", data={"plateforme": "youtube", "confirmer": "1"})
    assert reseau.desinscrites == []
    page = html.unescape(client.post(f"/admin/prospection/{ident}/opposer", data={"confirmer": "1"}).text)
    assert json.loads(reseau.vues[-1].content) == {
        "opt_out": True, "contacts": [{"email": "exportee@chaine-fictive.fr"}],
        "source": "voilaclip:prospection:opposition"}
    assert reseau.desinscrites == ["exportee@chaine-fictive.fr"]
    assert "Revenue OS a enregistré 1 adresse(s) comme désinscrite(s)" in page and "plus jamais contactées" in page
    with db.session() as s:
        c = s.get(Candidat, ident)
        assert (c.statut, c.email) == ("oppose", None)


def test_opposition_sans_revenue_os_ne_promet_rien(reglages, reseau, client):
    """Revenue OS en panne ou clé absente : l'écran donne l'adresse à désinscrire à la main, sans « plus jamais »."""
    from voilaclip import db, prospection

    _revenueos(reglages)
    _faux_revenueos(reseau, desinscriptions=503)
    _admin(client)
    with db.session() as s:   # contactée il y a plus de 30 jours : la fiche est effacée, les empreintes restent
        prospection.ajouter_empreinte(s, "adresse_contactee", "partie@chaine-fictive.fr")
        prospection.ajouter_empreinte(s, "chaine_contactee", prospection.cle_chaine("youtube", uc("q")))
        prospection.ajouter_empreinte(s, "nom_contacte", prospection.cle_chaine("youtube", "chainepartie"))

    def opposer(**champs):
        return html.unescape(client.post("/admin/prospection/opposition", data={**champs, "confirmer": "1"}).text)

    page = opposer(email="Partie@Chaine-Fictive.fr")
    assert "Revenue OS n'a pas été prévenu" in page and "503" in page and "partie@chaine-fictive.fr" in page
    assert "plus jamais contactées" not in page and "Revenue OS reste à prévenir" in page
    # Revenue OS répond : l'adresse y est désinscrite.
    _faux_revenueos(reseau)
    page = opposer(email="partie@chaine-fictive.fr")
    assert reseau.desinscrites == ["partie@chaine-fictive.fr"] and "plus jamais contactées" in page
    # Une adresse jamais remise à Revenue OS n'y part pas : seule son empreinte reste, chez nous.
    vues = len(reseau.vues)
    assert "plus jamais contactées" in opposer(email="jamais@chaine-fictive.fr") and len(reseau.vues) == vues
    # Une chaîne contactée donnée seule (identifiant « UC… » ou nom « @… ») dont l'adresse n'est plus ici : signalée.
    for chaine in (f"https://www.youtube.com/channel/{uc('q')}", "https://www.youtube.com/@ChainePartie"):
        page = opposer(plateforme="youtube", chaine=chaine)
        assert "déjà été contactée, mais son adresse n'est plus ici" in page and "plus jamais contactées" not in page
    # Sans clé de prospection : rien ne part, et l'écran le dit.
    reglages(revenueos_prospection_key="", revenueos_api_key=CLE_TRANSACTIONNELLE, revenueos_base_url=REVENUEOS)
    page = opposer(email="partie@chaine-fictive.fr")
    assert "Revenue OS n'a pas été prévenu (le réglage REVENUEOS_PROSPECTION_KEY est absent)" in page
    assert "partie@chaine-fictive.fr" in page
    assert len(reseau.vues) == vues


def test_une_chaine_youtube_se_reconnait_a_son_nom(reglages, reseau, client):
    """Une opposition ou un client désigné par le nom « @… » d'une chaîne YouTube vaut pour sa fiche « UC… »."""
    from sqlalchemy import select

    from voilaclip import db, prospection
    from voilaclip.models import Account
    from voilaclip.models_prospection import Candidat

    _revenueos(reglages, youtube_api_key=CLE_YOUTUBE)
    chaines = {x: (f"Chaîne {x}", f"Contact pro : {x.lower()}@chaine-fictive.fr", 5000, False) for x in "ABC"}
    _faux_youtube(reseau, chaines, terminees=tuple(chaines))
    assert prospection.tache({})["decouverte"]["nouvelles"] == 3
    with db.session() as s:
        a, b, c = (s.scalar(select(Candidat).where(Candidat.chaine_id == uc(x))) for x in "abc")
        assert (a.pseudo, b.pseudo, c.pseudo) == ("chainea", "chaineb", "chainec")
        _valider(s, a)
        _valider(s, c)
        ids = a.id, b.id, c.id
        # Devenues clientes depuis, déclarées par leur nom « @… » (réglages de l'espace).
        s.add(Account(name="Cliente YouTube", settings={"chaines": {"youtube": ["@ChaineB", "chainec"]}}))
    _admin(client)
    page = html.unescape(client.post("/admin/prospection/opposition", data={
        "plateforme": "youtube", "chaine": "https://www.youtube.com/@ChaineA", "confirmer": "1"}).text)
    assert "1 fiche(s) vidée(s)" in page
    page = html.unescape(client.post(f"/admin/prospection/{ids[1]}/valider", data={
        "adresse_publiee": "1", "detail": "Un moment précis et vrai de son live."}).text)
    assert "client ou ancien client" in page
    with db.session() as s:
        assert [s.get(Candidat, i).statut for i in ids] == ["oppose", "ecarte", "valide"]
        assert not s.get(Candidat, ids[0]).pseudo
        with pytest.raises(prospection.Refus, match="Aucune fiche validée"):   # la cliente validée ne part pas
            prospection.exporter(s, "youtube", "personne")
        assert s.get(Candidat, ids[2]).statut == "ecarte"
    assert not [q for q in reseau.vues if q.url.host == "api.revenueos.test"]


def test_une_chaine_relue_qui_devient_exclue_ferme_sa_fiche(reglages, reseau, env):
    """Validée, puis relue : refus du démarchage ajouté, « pour enfants », adresse retirée → la fiche ne part plus."""
    from sqlalchemy import select

    from voilaclip import db, prospection
    from voilaclip.models_prospection import Candidat

    reglages(youtube_api_key=CLE_YOUTUBE)
    avant = {"A": CHAINES["A"], "B": ("Chaîne B", "Contact pro : b@chaine-fictive.fr", 5000, False),
             "C": ("Chaîne C", "Business : c@chaine-fictive.fr", 5000, False)}
    _faux_youtube(reseau, avant, terminees=("A", "B", "C"))
    assert prospection.tache({})["decouverte"]["nouvelles"] == 3
    with db.session() as s:
        for c in s.scalars(select(Candidat)).all():
            _valider(s, c)
    apres = {"A": (CHAINES["A"][0], CHAINES["A"][1] + "\nPas de démarchage.", 12000, False),
             "B": avant["B"][:3] + (True,),                       # devenue « conçue pour les enfants »
             "C": ("Chaîne C", "Je stream GTA 6 le soir.", 5000, False)}   # adresse pro retirée
    _faux_youtube(reseau, apres, terminees=("A", "B", "C"))
    d = prospection.tache({"sur_demande": True, "jeu": "GTA VI"})["decouverte"]
    assert d["fermees"] == 3 and d["exclues"] == {"refus_demarchage": 1, "pour_enfants": 1, "sans_adresse": 1}
    with db.session() as s:
        fiches = {c.chaine_id: c for c in s.scalars(select(Candidat))}
        assert {c.statut for c in fiches.values()} == {"ecarte"} and not prospection.pretes(s, "youtube")
        assert all(c.email is None and not c.preuve and not c.valide_par for c in fiches.values())
        assert "refuse le démarchage" in fiches[uc("a")].raison and "enfants" in fiches[uc("b")].raison
        assert "sans adresse pro publiée" in fiches[uc("c")].raison


def test_la_langue_choisie_a_la_validation_survit_a_la_decouverte(reglages, reseau, env):
    from sqlalchemy import select

    from voilaclip import db, prospection
    from voilaclip.models_prospection import Candidat

    reglages(youtube_api_key=CLE_YOUTUBE)
    _faux_youtube(reseau, {"A": CHAINES["A"]}, terminees=("A",))
    prospection.tache({})
    with db.session() as s:
        prospection.valider(s, s.scalars(select(Candidat)).one(), adresse_publiee=True, langue="en",
                            detail="Son fou rire après la course-poursuite de mardi.", par="personne")
    d = prospection.tache({"sur_demande": True, "jeu": "GTA VI"})["decouverte"]
    assert d["rafraichies"] == 1
    with db.session() as s:
        c = s.scalars(select(Candidat)).one()
        assert (c.statut, c.langue) == ("valide", "en")


def test_une_recherche_pour_un_autre_jeu_n_est_pas_avalee(reglages, client):
    from voilaclip import db
    from voilaclip.models import Job

    reglages(youtube_api_key=CLE_YOUTUBE)
    _admin(client)
    page = html.unescape(client.post("/admin/prospection/decouvrir", data={"jeu": "GTA VI"}).text)
    assert "Recherche YouTube demandée pour GTA VI" in page
    page = html.unescape(client.post("/admin/prospection/decouvrir", data={"jeu": "Fortnite"}).text)
    assert "déjà en cours pour GTA VI" in page and "celle pour Fortnite n'est pas lancée" in page
    assert "Recherche YouTube demandée pour Fortnite" not in page
    with db.session() as s:
        (job,) = s.query(Job).filter(Job.kind == "prospection").all()
        assert job.payload["jeu"] == "GTA VI"


def test_un_second_export_pendant_le_premier_ne_double_rien(reglages, reseau, env):
    """Double clic : le second export, lancé pendant les appels du premier, trouve les fiches réservées."""
    from voilaclip import db, prospection
    from voilaclip.models_prospection import Candidat

    _revenueos(reglages)
    seconds = []

    def second_export():
        with db.session() as s2:
            with pytest.raises(prospection.Refus) as refus:
                prospection.exporter(s2, "youtube", "double clic")
            seconds.append(str(refus.value))

    _faux_revenueos(reseau, pendant=second_export)
    with db.session() as s:   # validées plus tôt : en base, visibles de tout export
        for lettre in "ab":
            c = _fiche(s, chaine_id=uc(lettre), email=f"{lettre}@chaine-fictive.fr")
            _valider(s, c)
    with db.session() as s:
        bilan = prospection.exporter(s, "youtube", "personne")
    assert bilan["exportes"] == 2 and len(bilan["campagnes"]) == 1
    assert len(seconds) == 1 and "Un export est déjà en cours" in seconds[0]
    assert [q.url.path for q in reseau.vues] == ["/v1/mail/contacts", "/v1/mail/campaigns"]
    with db.session() as s:
        assert {c.statut for c in s.query(Candidat)} == {"exporte"}


def test_un_export_rate_rend_ses_fiches(reglages, reseau, env):
    from voilaclip import db, prospection
    from voilaclip.jobs import utc
    from voilaclip.models import now
    from voilaclip.models_prospection import Candidat

    _revenueos(reglages)
    _faux_revenueos(reseau, contacts=503)
    with db.session() as s:
        c = _fiche(s, email="panne@chaine-fictive.fr")
        _valider(s, c)
        ident = c.id
        with pytest.raises(prospection.Refus, match="Revenue OS a refusé"):
            prospection.exporter(s, "youtube", "personne")
    with db.session() as s:   # rien n'est entré dans Revenue OS : la fiche redevient validée, sans trace d'export
        c = s.get(Candidat, ident)
        assert (c.statut, c.exporte_le) == ("valide", None)
    _faux_revenueos(reseau, campagnes=500)
    with db.session() as s:
        bilan = prospection.exporter(s, "youtube", "personne")
        assert bilan["exportes"] == 0 and len(bilan["erreurs"]) == 1
    with db.session() as s:   # ses contacts sont entrés dans Revenue OS : `exporte_le` le garde
        c = s.get(Candidat, ident)
        assert c.statut == "valide" and c.exporte_le is not None
        _faux_revenueos(reseau)
        opposition = prospection.opposer(s, c, "personne")
        assert opposition.prevenues == ["panne@chaine-fictive.fr"] and opposition.complete
    # Un export interrompu (serveur arrêté pendant les appels) : au bout de 30 minutes, ses fiches repartent.
    with db.session() as s:
        recente = _fiche(s, chaine_id=uc("r"), email="recente@chaine-fictive.fr")
        vieille = _fiche(s, chaine_id=uc("v"), email="vieille@chaine-fictive.fr")
        for f, depuis in ((recente, timedelta(minutes=5)), (vieille, timedelta(minutes=31))):
            _valider(s, f)
            f.statut, f.exporte_le = "envoi", now() - depuis
        ids = recente.id, vieille.id
    with db.session() as s:
        bilan = prospection.exporter(s, "youtube", "personne")
        assert bilan["exportes"] == 1
    with db.session() as s:
        recente, vieille = (s.get(Candidat, i) for i in ids)
        assert (recente.statut, vieille.statut) == ("envoi", "exporte")
        assert utc(vieille.exporte_le) > now() - timedelta(minutes=1)
