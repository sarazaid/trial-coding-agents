"""Isolation de l'agrégateur de publication : VoilaClip ne lit, ne liste et ne publie que dans le profil
`voilaclip:<compte>` du streamer. Le transport est simulé, et il renvoie EXPRÈS des comptes d'autres
profils et des comptes sans profil (la clé réelle est partagée avec d'autres projets)."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlparse

import httpx
import pytest
from conftest import login, post_valide

FOURNISSEUR = "zernio"


class FauxAgregateur:
    """Agrégateur simulé. Il ignore les filtres de liste : toute lecture rend TOUT ce qu'il connaît."""

    def __init__(self):
        self.appels: list[dict] = []
        self.profils: list[dict] = [{"_id": "prof-ros", "externalId": "revenueos:1", "name": "Autre projet"}]
        self.comptes: list[dict] = [
            {"_id": "perso-ig", "platform": "instagram", "profileId": "prof-ros", "username": "fondateur",
             "isActive": True},
            {"_id": "perso-tt", "platform": "tiktok", "profileId": {"_id": "prof-ros"}, "username": "fondateur",
             "isActive": True},
            {"_id": "orphelin-tt", "platform": "tiktok", "username": "sans-profil", "isActive": True},
            {"_id": "orphelin-ig", "platform": "instagram", "profileId": None, "username": "sans-profil",
             "isActive": True},
        ]
        self.posts: dict[str, dict] = {}
        self.par_cle: dict[str, dict] = {}
        self.depots: list[str] = []
        self.forme_du_post = None   # fonction(corps) -> (code HTTP, post) ; défaut : en ligne
        self.panne_au_post = 0      # nombre de POST /posts qui expirent côté client (le post existe quand même)
        self.abonnes = {"perso-ig": 99000, "perso-tt": 88000}

    # ------------------------------------------------------------ données
    def profil_de(self, account_id: str) -> str:
        ref = f"voilaclip:{account_id}"
        for p in self.profils:
            if p["externalId"] == ref:
                return p["_id"]
        p = {"_id": f"prof-{len(self.profils)}", "externalId": ref, "name": "Streamer"}
        self.profils.append(p)
        return p["_id"]

    def relier(self, account_id: str, platform: str, ident: str, *, objet: bool = False, **extra) -> dict:
        profil = self.profil_de(account_id)
        compte = {"_id": ident, "platform": platform, "profileId": {"_id": profil} if objet else profil,
                  "username": ident, "displayName": ident.upper(), "isActive": True, **extra}
        self.comptes.append(compte)
        return compte

    def faits(self, method: str, debut: str) -> list[dict]:
        return [a for a in self.appels if a["method"] == method and a["path"].startswith(debut)]

    # ------------------------------------------------------------ transport
    def request(self, method, url, **kw):
        path = urlparse(url).path.removeprefix("/api/v1")
        appel = {"method": method, "path": path, "params": dict(kw.get("params") or {}),
                 "headers": dict(kw.get("headers") or {}), "json": kw.get("json")}
        self.appels.append(appel)
        code, corps = self._repondre(appel)
        return httpx.Response(code, json=corps, request=httpx.Request(method, url))

    def put(self, url, **kw):
        self.depots.append(url)
        return httpx.Response(200, request=httpx.Request("PUT", url))

    def _repondre(self, a: dict):
        method, path, corps = a["method"], a["path"], a["json"] or {}
        if (method, path) == ("GET", "/profiles"):
            return 200, {"profiles": self.profils}
        if (method, path) == ("POST", "/profiles"):
            p = {"_id": f"prof-{len(self.profils)}", "externalId": corps["externalId"], "name": corps["name"]}
            self.profils.append(p)
            return 201, {"profile": p}
        if method == "GET" and path.startswith("/connect/"):
            return 200, {"authUrl": "https://agregateur.example/oauth", "state": "x"}
        if (method, path) == ("GET", "/accounts"):
            return 200, {"accounts": self.comptes}
        if (method, path) == ("GET", "/accounts/follower-stats"):
            return 200, {"accounts": [{"_id": k, "currentFollowers": v} for k, v in self.abonnes.items()]}
        if method == "DELETE" and path.startswith("/accounts/"):
            ident = path.rsplit("/", 1)[-1]
            self.comptes = [c for c in self.comptes if c["_id"] != ident]
            return 200, {"message": "ok"}
        if (method, path) == ("POST", "/media/presign"):
            return 200, {"uploadUrl": "https://depot.example/u", "publicUrl": "https://cdn.example/v.mp4"}
        if (method, path) == ("POST", "/posts"):
            cle = a["headers"].get("Idempotency-Key", "")
            if cle and cle in self.par_cle:
                return 200, {"post": self.par_cle[cle]}
            cible = corps["platforms"][0]
            code, post = (self.forme_du_post or self._en_ligne)(corps)
            post.setdefault("_id", f"post-{len(self.posts) + 1}")
            post.setdefault("platforms", [{**cible, "status": "published",
                                           "platformPostUrl": "https://reseau.example/v/1"}])
            self.posts[post["_id"]] = post
            if cle:
                self.par_cle[cle] = post
            if self.panne_au_post:
                self.panne_au_post -= 1
                raise httpx.ReadTimeout("délai dépassé")
            return code, {"post": post}
        if method == "GET" and path.startswith("/posts/"):
            post = self.posts.get(path.rsplit("/", 1)[-1])
            return (200, {"post": post}) if post else (404, {"error": "not found"})
        if (method, path) == ("GET", "/analytics"):
            return 200, {"analytics": {"views": 1234, "likes": 56}}
        return 404, {"error": f"{FOURNISSEUR.title()} : route inconnue"}

    @staticmethod
    def _en_ligne(corps: dict):
        return 201, {"status": "published"}


@pytest.fixture()
def faux(env, monkeypatch):
    from voilaclip import config
    from voilaclip.integrations import zernio

    monkeypatch.setenv("ZERNIO_API_KEY", "cle-de-test")
    config.reload_settings()
    agregateur = FauxAgregateur()
    monkeypatch.setattr(zernio.httpx, "request", agregateur.request)
    monkeypatch.setattr(zernio.httpx, "put", agregateur.put)
    return agregateur


def _compte(nom: str, formule: str = "pro") -> str:
    from voilaclip import db, services
    from voilaclip.models import Account

    with db.session() as s:
        acc = services.login_user(s, email=f"{nom}@example.com", name=nom).account_id
        s.get(Account, acc).plan = formule
        return acc


def _compte_de(nom: str) -> str:
    from voilaclip import db
    from voilaclip.models import Account, User

    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        s.get(Account, acc).plan = "pro"
        return acc


def _connexion(acc: str, provider: str, external_id: str) -> str:
    from voilaclip import db, services

    with db.session() as s:
        return services.upsert_connection(s, acc, provider, external_id, provider.upper(), {},
                                          meta={"via": "zernio", "profile_id": "peu-importe"}).id


def _short_valide(acc: str, **short) -> str:
    """Un short validé avec son fichier, prêt à publier."""
    from voilaclip import db, services, storage
    from voilaclip.models import Moment, Short, Source

    with db.session() as s:
        src = Source(account_id=acc, kind="upload", status="ready", duration=7200, file_path="x")
        s.add(src)
        s.flush()
        video = storage.source_dir(acc, src.id) / "shorts" / "s.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"0" * 64)
        m = Moment(account_id=acc, source_id=src.id, start=3600, end=3630, peak=3610)
        s.add(m)
        s.flush()
        sh = Short(account_id=acc, source_id=src.id, moment_id=m.id, status="ready", title="Titre du short",
                   video_path=storage.rel(video), duration=30.0, **short)
        s.add(sh)
        s.flush()
        services.approve(s, acc, sh.id)
        return sh.id


def _demander(acc: str, short_id: str, provider: str, quand=None, **champs) -> str:
    """Le streamer valide le post du réseau (`champs` : ses corrections), puis demande la publication."""
    from voilaclip import db, services

    with db.session() as s:
        post_valide(s, short_id, provider, **champs)
        return services.request_publication(s, acc, short_id, provider, quand).id


def _publier(pub_id: str):
    """Exécute la tâche de publication comme le worker ; rend l'exception éventuelle."""
    from voilaclip import jobs, pipeline

    try:
        pipeline.publish({"publication_id": pub_id})
    except (jobs.Permanent, RuntimeError) as exc:  # le worker la note et rejoue la tâche
        return exc
    return None


def _publication(pub_id: str):
    from voilaclip import db
    from voilaclip.models import Publication, Short

    with db.session() as s:
        pub = s.get(Publication, pub_id)
        return pub, s.get(Short, pub.short_id)


# ---------------------------------------------------------------- liaison

def test_la_liaison_demande_le_strict_necessaire(client, faux):
    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    r = client.get("/auth/reseau/instagram", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://agregateur.example/oauth"
    appel = faux.faits("GET", "/connect/")[-1]
    assert appel["path"] == "/connect/instagram"
    assert appel["params"]["profileId"] == faux.profil_de(acc)
    portees = set(appel["params"]["scopes"].split(","))
    # Publier, lire les chiffres, écrire le premier commentaire : ni messages privés, ni publicité, ni « tout ».
    assert portees == {"posting", "analytics", "comments"}
    assert str(appel["params"].get("forceReauth")).lower() == "true"   # jamais le compte Instagram déjà ouvert
    assert "headless" not in appel["params"]
    # Le profil a été créé avec NOTRE référence, sous une clé d'idempotence.
    creation = faux.faits("POST", "/profiles")[-1]
    assert creation["json"]["externalId"] == f"voilaclip:{acc}" and creation["headers"]["Idempotency-Key"]
    client.get("/auth/reseau/tiktok", follow_redirects=False)
    assert "forceReauth" not in faux.faits("GET", "/connect/")[-1]["params"]


def test_le_retour_de_liaison_ne_rattache_que_les_comptes_du_profil(client, faux):
    from voilaclip import db
    from voilaclip.models import Connection

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "tiktok", "tt-a")
    faux.relier(acc, "tiktok", "tt-a2", objet=True)      # `profileId` peuplé : accepté s'il est le nôtre
    faux.relier(acc, "tiktok", "tt-coupe", isActive=False)
    client.get("/auth/reseau/tiktok", follow_redirects=False)
    retour = urlparse(faux.faits("GET", "/connect/")[-1]["params"]["redirect_url"])
    # Le navigateur revient avec des identifiants qu'on ne croit jamais : ceux d'un autre profil.
    r = client.get(f"{retour.path}?{retour.query}&profileId=prof-ros&accountId=perso-tt&username=fondateur",
                   follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        lies = {c.external_id: c for c in s.query(Connection).filter(Connection.account_id == acc)}
        assert set(lies) == {"tt-a", "tt-a2"}            # ni autre profil, ni compte sans profil, ni compte coupé
        assert all(c.meta["profile_id"] == faux.profil_de(acc) for c in lies.values())
    assert all(a["params"].get("profileId") == faux.profil_de(acc) for a in faux.faits("GET", "/accounts"))


def test_un_autre_utilisateur_ne_finit_pas_la_liaison_commencee(client, faux):
    from voilaclip import db
    from voilaclip.models import Connection

    login(client, "Streamer A")
    acc_a = _compte_de("Streamer A")
    faux.relier(acc_a, "tiktok", "tt-a")
    client.get("/auth/reseau/tiktok", follow_redirects=False)
    retour = urlparse(faux.faits("GET", "/connect/")[-1]["params"]["redirect_url"])
    client.post("/auth/deconnexion")
    login(client, "Streamer B")
    r = client.get(f"{retour.path}?{retour.query}", follow_redirects=False)
    assert r.status_code == 303
    with db.session() as s:
        assert s.query(Connection).count() == 0          # ni chez B, ni chez A


def test_profil_ambigu_ou_etranger_jamais_adopte(faux):
    from voilaclip.integrations import zernio

    acc = _compte("ambigu")
    with pytest.raises(zernio.HorsProfil):               # pas de profil : on n'en adopte pas un autre
        zernio.Espace(acc)
    assert not faux.faits("POST", "/profiles")
    faux.profils += [{"_id": "p1", "externalId": f"voilaclip:{acc}"}, {"_id": "p2", "externalId": f"voilaclip:{acc}"}]
    with pytest.raises(zernio.HorsProfil):               # deux profils pour une référence : arrêt
        zernio.Espace(acc, name="Ambigu", create=True)
    assert not faux.faits("POST", "/profiles")


def test_aucune_route_hors_liste_ni_liste_sans_filtre(faux):
    from voilaclip.integrations import zernio

    for method, path, params in (("GET", "/accounts", None), ("GET", "/accounts", {"profileId": ""}),
                                 ("GET", "/accounts", {"profileId": "all"}), ("GET", "/profiles", None),
                                 ("GET", "/posts", None), ("GET", "/analytics", None),
                                 ("GET", "/accounts/follower-stats", None), ("GET", "/inbox/comments", None),
                                 ("PATCH", "/accounts/perso-ig", None), ("DELETE", "/profiles/prof-ros", None),
                                 ("POST", "/ads/campaigns", None), ("POST", "/posts/p1/unpublish", None)):
        with pytest.raises(zernio.ZernioError):
            zernio._request(method, path, params=params)
    assert faux.appels == []                             # refusé AVANT tout envoi


# ---------------------------------------------------------------- publication

def test_la_publication_reverifie_le_compte_et_ne_touche_pas_un_autre_profil(faux, caplog):
    acc = _compte("pub")
    faux.profil_de(acc)
    faux.relier(acc, "tiktok", "tt-pub")
    sh = _short_valide(acc)
    # Lignes fausses en base (correctif à la main, bogue futur) : comptes d'un autre profil ou sans profil.
    for provider, etranger in (("tiktok", "perso-tt"), ("instagram", "orphelin-ig")):
        conn = _connexion(acc, provider, etranger)
        pub_id = _demander(acc, sh, provider)
        exc = _publier(pub_id)
        assert exc is not None and type(exc).__name__ == "Permanent"   # pas de nouvel essai
        pub, _ = _publication(pub_id)
        assert pub.status == "failed" and FOURNISSEUR not in pub.error.lower() and "réessaie" not in pub.error
        assert pub.external_id == ""
        from voilaclip import db
        from voilaclip.models import Connection
        with db.session() as s:
            s.delete(s.get(Connection, conn))
    assert not faux.faits("POST", "/posts") and not faux.depots       # rien n'est parti, rien n'a été déposé


def test_publication_en_ligne_cle_d_idempotence_et_marque(faux):
    acc = _compte("ok")
    faux.relier(acc, "tiktok", "tt-ok")
    _connexion(acc, "tiktok", "tt-ok")
    sh = _short_valide(acc)
    pub_id = _demander(acc, sh, "tiktok", caption="Légende TikTok")
    assert _publier(pub_id) is None
    envoi = faux.faits("POST", "/posts")[-1]
    assert envoi["headers"]["Idempotency-Key"] == f"voilaclip-pub-{pub_id}"
    assert envoi["json"]["metadata"] == {"produit": "voilaclip", "compte": acc, "publication": pub_id}
    cible = envoi["json"]["platforms"][0]
    assert cible["accountId"] == "tt-ok" and cible["platformSpecificData"]["expressConsentGiven"] is True
    assert "Légende TikTok" in envoi["json"]["content"]
    # L'appartenance a été relue juste avant, avec le filtre du profil.
    index = faux.appels.index(envoi)
    assert any(a["path"] == "/accounts" and a["params"]["profileId"] == faux.profil_de(acc)
               for a in faux.appels[:index])
    pub, short = _publication(pub_id)
    assert pub.status == "published" and pub.published_at and pub.url == "https://reseau.example/v/1"
    assert pub.stats["etat"] == "en_ligne" and short.status == "published"


def test_tache_rejouee_meme_cle_un_seul_post(faux):
    acc = _compte("rejeu")
    faux.relier(acc, "instagram", "ig-r")
    _connexion(acc, "instagram", "ig-r")
    pub_id = _demander(acc, _short_valide(acc), "instagram")
    faux.panne_au_post = 1                                # le post est créé, mais notre appel expire
    exc = _publier(pub_id)
    assert exc is not None and type(exc).__name__ != "Permanent"
    pub, _ = _publication(pub_id)
    assert pub.status == "failed" and FOURNISSEUR not in pub.error.lower() and "délai" not in pub.error
    assert _publier(pub_id) is None                       # le worker rejoue la tâche
    cles = {a["headers"].get("Idempotency-Key") for a in faux.faits("POST", "/posts")}
    assert cles == {f"voilaclip-pub-{pub_id}"} and len(faux.posts) == 1
    assert len(faux.depots) == 1                          # le fichier n'est pas redéposé à la reprise
    pub, short = _publication(pub_id)
    assert pub.status == "published" and short.status == "published"
    assert _publier(pub_id) is None and len(faux.faits("POST", "/posts")) == 2   # déjà en ligne : plus rien


@pytest.mark.parametrize("code, statut_post, statut_cible, attendu", [
    (207, "failed", "failed", ("failed", "echec", "failed")),
    (207, "partial", "failed", ("failed", "echec", "failed")),
    (201, "scheduled", "pending", ("scheduled", "programme", "scheduled")),
    (207, "scheduled", "pending", ("scheduled", "programme", "scheduled")),
    (201, "published", "uploading", ("uploading", "en_cours", "publishing")),
    (201, "published", "published", ("published", "en_ligne", "published")),
])
def test_un_post_est_note_pour_ce_qu_il_est(faux, code, statut_post, statut_cible, attendu):
    from voilaclip.models import now

    acc = _compte("etats")
    faux.relier(acc, "facebook", "fb-e")
    _connexion(acc, "facebook", "fb-e")
    quand = now() + timedelta(days=2) if statut_post == "scheduled" else None
    pub_id = _demander(acc, _short_valide(acc), "facebook", quand)

    def forme(corps):
        cible = {**corps["platforms"][0], "status": statut_cible, "platformPostUrl": "",
                 "errorMessage": f"{FOURNISSEUR.title()} : Meta a refusé (code 190)" if statut_cible == "failed" else ""}
        return code, {"status": statut_post, "platforms": [cible]}
    faux.forme_du_post = forme
    assert _publier(pub_id) is None                       # le post existe : la tâche ne se rejoue pas
    pub, short = _publication(pub_id)
    assert (pub.status, pub.stats["etat"], short.status) == attendu
    assert pub.external_id == "post-1"
    assert (pub.published_at is not None) == (attendu[0] == "published")
    if attendu[0] == "failed":
        assert pub.error and FOURNISSEUR not in pub.error.lower() and "190" not in pub.error
    if quand is not None:
        assert faux.faits("POST", "/posts")[-1]["json"]["scheduledFor"].startswith(f"{quand:%Y-%m-%d}")
        # Programmé chez le réseau : la tâche rejouée ne renvoie rien, et le short ne se refuse plus en silence.
        assert _publier(pub_id) is None and len(faux.faits("POST", "/posts")) == 1
        from voilaclip import db, services
        with db.session() as s, pytest.raises(services.Refused):
            services.reject(s, acc, short.id)


def test_facebook_part_en_reel_et_couverture_dans_le_temps_du_short(faux):
    acc = _compte("reel")
    for provider, ident in (("facebook", "fb-r"), ("tiktok", "tt-r"), ("instagram", "ig-r")):
        faux.relier(acc, provider, ident)
        _connexion(acc, provider, ident)
    # Le moment est à 1 h du début du live (3600-3630 s) ; l'image choisie est à 3612,5 s de la SOURCE.
    sh = _short_valide(acc, thumbs=[{"landscape": "a.jpg", "vertical": "b.jpg", "t": 3612.5, "text": "x"}])
    donnees = {}
    for provider in ("facebook", "tiktok", "instagram"):
        # Le streamer choisit la première miniature (sans choix, la couverture proposée est la première image).
        champs = {"cover": 0, **({"title": "Titre du short"} if provider == "facebook" else {})}
        assert _publier(_demander(acc, sh, provider, **champs)) is None
        donnees[provider] = faux.faits("POST", "/posts")[-1]["json"]["platforms"][0]["platformSpecificData"]
    assert donnees["facebook"]["contentType"] == "reel" and donnees["facebook"]["title"] == "Titre du short"
    assert donnees["tiktok"]["videoCoverTimestampMs"] == 12500      # 12,5 s après le début du SHORT de 30 s
    assert donnees["instagram"]["thumbOffset"] == 12500


def test_instant_de_couverture_borne_au_short():
    from types import SimpleNamespace as N

    from voilaclip import pipeline

    clip = N(start=3600.0, end=3630.0, clip_path=None, clip_offset=None, segments=[])
    assert pipeline.cover_instant_ms(3612.5, clip, 30.0) == 12500
    assert pipeline.cover_instant_ms(3700.0, clip, 30.0) is None          # hors du short : défaut du réseau
    assert pipeline.cover_instant_ms(None, clip, 30.0) is None
    direct = N(start=3600.0, end=3630.0, clip_path="c.mp4", clip_offset=3590.0, segments=[])
    assert pipeline.cover_instant_ms(14.0, direct, 30.0) == 4000          # image à 14 s de l'EXTRAIT du direct
    # Compilation : la réussite est le dernier morceau du short, après les morts accélérées et le carton.
    compilation = N(start=100.0, end=905.0, clip_path=None, clip_offset=None, segments=[
        {"role": "mort", "start": 100.0, "end": 104.0, "peak": 102.6},
        {"role": "reussite", "start": 891.0, "end": 905.0, "peak": 900.0}])
    assert pipeline.cover_instant_ms(900.0, compilation, 20.0) == 15000   # 5 s avant la fin d'un short de 20 s
    assert pipeline.cover_instant_ms(102.0, compilation, 20.0) is None


# ---------------------------------------------------------------- lectures

def test_les_releves_ne_lisent_que_les_comptes_du_profil(faux):
    from voilaclip import db, pipeline
    from voilaclip.models import Publication, StatSnapshot, now

    acc = _compte("lect")
    faux.relier(acc, "tiktok", "tt-l")
    faux.abonnes["tt-l"] = 321
    _connexion(acc, "tiktok", "tt-l")
    etrangere = _connexion(acc, "instagram", "perso-ig")      # ligne fausse : compte d'un autre profil
    sh = _short_valide(acc)
    pub_ok = _demander(acc, sh, "tiktok")
    assert _publier(pub_ok) is None
    with db.session() as s:
        from voilaclip.models import Short
        short = s.get(Short, sh)
        fausse = Publication(account_id=acc, short_id=short.id, connection_id=etrangere, provider="instagram",
                             status="published", published_at=now(), external_id="post-etranger",
                             stats={"via": "zernio", "etat": "en_ligne"})
        s.add(fausse)
        s.flush()
        fausse_id = fausse.id
    faux.appels.clear()
    pipeline.refresh_stats({})
    lus = [a["params"].get("postId") for a in faux.faits("GET", "/analytics")]
    assert lus == ["post-1"]                                  # jamais le post d'un compte hors profil
    with db.session() as s:
        assert s.get(Publication, pub_ok).stats["views"] == 1234
        assert "views" not in s.get(Publication, fausse_id).stats
    faux.appels.clear()
    pipeline.snapshots({})
    for a in faux.faits("GET", "/accounts/follower-stats"):
        assert a["params"]["accountIds"] == "tt-l"            # jamais « tous les comptes », jamais l'étranger
    with db.session() as s:
        releves = {r.provider: r.followers for r in s.query(StatSnapshot).filter(StatSnapshot.account_id == acc)}
    assert releves.get("tiktok") == 321 and releves.get("instagram") is None   # pas les 99 000 du fondateur


# ---------------------------------------------------------------- déliaison

def test_delier_delie_chez_l_agregateur_et_seulement_son_compte(client, faux):
    from voilaclip import db
    from voilaclip.models import Connection

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "tiktok", "tt-d")
    mien = _connexion(acc, "tiktok", "tt-d")
    faux_rang = _connexion(acc, "instagram", "perso-ig")      # ligne fausse : compte d'un autre profil
    for conn in (mien, faux_rang):
        r = client.post(f"/app/connexions/{conn}/supprimer", follow_redirects=False)
        assert r.status_code == 303
    assert [a["path"] for a in faux.faits("DELETE", "/accounts/")] == ["/accounts/tt-d"]
    assert "perso-ig" in {c["_id"] for c in faux.comptes}     # le compte du fondateur n'a pas été touché
    with db.session() as s:
        assert s.query(Connection).filter(Connection.account_id == acc).count() == 0


def test_delier_en_panne_ne_pretend_pas(client, faux, monkeypatch):
    from voilaclip import db
    from voilaclip.integrations import zernio
    from voilaclip.models import Connection

    login(client, "Streamer A")
    acc = _compte_de("Streamer A")
    faux.relier(acc, "tiktok", "tt-p")
    conn = _connexion(acc, "tiktok", "tt-p")

    def en_panne(method, url, **kw):
        return httpx.Response(503, text=f"{FOURNISSEUR} indisponible", request=httpx.Request(method, url))
    monkeypatch.setattr(zernio.httpx, "request", en_panne)
    client.post(f"/app/connexions/{conn}/supprimer", follow_redirects=False)
    page = client.get("/app/connexions").text
    assert FOURNISSEUR not in page.lower() and "503" not in page
    with db.session() as s:
        assert s.get(Connection, conn) is not None            # toujours relié là-bas : on ne dit pas le contraire


def test_erreur_de_liaison_sans_nom_de_fournisseur(client, faux, monkeypatch):
    from voilaclip.integrations import zernio

    def en_panne(method, url, **kw):
        return httpx.Response(500, text=f"{FOURNISSEUR} internal error", request=httpx.Request(method, url))
    monkeypatch.setattr(zernio.httpx, "request", en_panne)
    login(client, "Streamer A")
    r = client.get("/auth/reseau/tiktok", follow_redirects=True)
    assert r.status_code == 200 and FOURNISSEUR not in r.text.lower() and "internal error" not in r.text
    assert "réessaie" in r.text


# ---------------------------------------------------------------- relevés : cadence et plafond

def _en_ligne(acc: str, conn_id: str, short_id: str, n: int, *, age=timedelta(hours=2), releve=None) -> list[str]:
    """`n` publications en ligne passées par l'agrégateur, publiées il y a `age`, relevées il y a `releve`."""
    from voilaclip import db
    from voilaclip.models import Publication, now

    with db.session() as s:
        rows = []
        for i in range(n):
            stats = {"via": "zernio", "etat": "en_ligne"}
            if releve is not None:
                stats["updated"] = (now() - releve).isoformat()
            rows.append(Publication(account_id=acc, short_id=short_id, connection_id=conn_id, provider="tiktok",
                                    status="published", published_at=now() - age, external_id=f"p-{age.days}-{i}",
                                    stats=stats))
        s.add_all(rows)
        s.flush()
        return [r.id for r in rows]


def _lus(faux) -> list[str]:
    return [a["params"]["postId"] for a in faux.faits("GET", "/analytics")]


def test_un_releve_par_publication_et_par_six_heures(faux):
    from voilaclip import pipeline

    acc = _compte("cadence")
    faux.relier(acc, "tiktok", "tt-c")
    conn = _connexion(acc, "tiktok", "tt-c")
    sh = _short_valide(acc)
    _en_ligne(acc, conn, sh, 1)                                          # jamais relevée
    _en_ligne(acc, conn, sh, 1, age=timedelta(days=3), releve=timedelta(hours=5))    # relevée il y a 5 h
    _en_ligne(acc, conn, sh, 1, age=timedelta(days=4), releve=timedelta(hours=7))    # il y a 7 h : due
    _en_ligne(acc, conn, sh, 1, age=timedelta(days=40), releve=timedelta(hours=7))   # vieille : 1 par jour
    _en_ligne(acc, conn, sh, 1, age=timedelta(days=41), releve=timedelta(hours=25))  # vieille et due
    _en_ligne(acc, conn, sh, 1, age=timedelta(days=200), releve=timedelta(days=2))   # très vieille : 1 par semaine
    _en_ligne(acc, conn, sh, 1, age=timedelta(days=201), releve=timedelta(days=8))   # très vieille et due
    pipeline.refresh_stats({})
    assert sorted(_lus(faux)) == ["p-0-0", "p-201-0", "p-4-0", "p-41-0"]
    for _ in range(3):                                                   # la tâche repasse : plus aucun appel
        faux.appels.clear()
        pipeline.refresh_stats({})
        assert faux.appels == []


def test_un_releve_en_echec_n_est_pas_retente_a_chaque_tour(faux, monkeypatch):
    from voilaclip import pipeline
    from voilaclip.integrations import zernio

    acc = _compte("echec")
    faux.relier(acc, "tiktok", "tt-e")
    _en_ligne(acc, _connexion(acc, "tiktok", "tt-e"), _short_valide(acc), 3)
    appels = []

    def analytics_en_panne(method, url, **kw):
        appels.append(url)
        if url.endswith("/analytics"):
            return httpx.Response(424, text="sync failed", request=httpx.Request(method, url))
        return faux.request(method, url, **kw)
    monkeypatch.setattr(zernio.httpx, "request", analytics_en_panne)
    pipeline.refresh_stats({})
    assert sum(1 for u in appels if u.endswith("/analytics")) == 3
    appels.clear()
    pipeline.refresh_stats({})
    assert appels == []


def test_plafond_d_appels_externes_par_tour(faux):
    from voilaclip import pipeline

    acc = _compte("plafond")
    faux.relier(acc, "tiktok", "tt-p")
    ids = _en_ligne(acc, _connexion(acc, "tiktok", "tt-p"), _short_valide(acc), 150)
    pipeline.refresh_stats({})
    assert 0 < len(_lus(faux)) and len(faux.appels) <= pipeline.STATS_MAX_CALLS
    premier = set(_lus(faux))
    faux.appels.clear()
    pipeline.refresh_stats({})                                           # le tour suivant continue avec les autres
    assert len(faux.appels) <= pipeline.STATS_MAX_CALLS and not premier & set(_lus(faux))
    faux.appels.clear()
    pipeline.refresh_stats({})
    assert len(premier) * 2 + len(_lus(faux)) == len(ids)


def test_un_post_programme_passe_en_ligne_quand_le_reseau_le_confirme(faux):
    from voilaclip import db, pipeline
    from voilaclip.models import Publication, now

    acc = _compte("suivi")
    faux.relier(acc, "instagram", "ig-s")
    _connexion(acc, "instagram", "ig-s")
    quand = now() + timedelta(days=1)
    pub_id = _demander(acc, _short_valide(acc), "instagram", quand)
    faux.forme_du_post = lambda corps: (201, {"status": "scheduled",
                                              "platforms": [{**corps["platforms"][0], "status": "pending"}]})
    assert _publier(pub_id) is None
    faux.appels.clear()
    pipeline.refresh_stats({})
    assert not faux.faits("GET", "/posts/")                              # avant l'heure : rien à demander
    with db.session() as s:                                              # l'heure est passée
        pub = s.get(Publication, pub_id)
        pub.scheduled_at = now() - timedelta(hours=2)
        pub.stats = {**pub.stats, "verifie_le": (now() - timedelta(hours=3)).isoformat()}
    pipeline.refresh_stats({})                                           # le réseau n'a pas encore publié
    assert len(faux.faits("GET", "/posts/")) == 1 and _publication(pub_id)[0].status == "scheduled"
    pipeline.refresh_stats({})                                           # pas deux vérifications dans l'heure
    assert len(faux.faits("GET", "/posts/")) == 1
    cible = faux.posts["post-1"]["platforms"][0]
    faux.posts["post-1"]["status"] = "published"
    cible.update(status="published", platformPostUrl="https://reseau.example/reel/9")
    with db.session() as s:
        pub = s.get(Publication, pub_id)
        pub.stats = {**pub.stats, "verifie_le": (now() - timedelta(hours=2)).isoformat()}
    pipeline.refresh_stats({})
    pub, short = _publication(pub_id)
    assert (pub.status, pub.stats["etat"], short.status) == ("published", "en_ligne", "published")
    assert pub.url == "https://reseau.example/reel/9" and pub.published_at is not None


def test_le_suivi_refuse_un_post_qui_vise_un_autre_profil(faux):
    from voilaclip import db, pipeline
    from voilaclip.models import Publication

    acc = _compte("suivi2")
    faux.relier(acc, "tiktok", "tt-s")
    conn = _connexion(acc, "tiktok", "tt-s")
    sh = _short_valide(acc)
    faux.posts["post-du-fondateur"] = {"_id": "post-du-fondateur", "status": "published", "platforms": [
        {"platform": "tiktok", "accountId": "perso-tt", "status": "published",
         "platformPostUrl": "https://reseau.example/prive"}]}
    with db.session() as s:
        pub = Publication(account_id=acc, short_id=sh, connection_id=conn, provider="tiktok", status="uploading",
                          external_id="post-du-fondateur", stats={"via": "zernio", "etat": "en_cours"})
        s.add(pub)
        s.flush()
        pub_id = pub.id
    pipeline.refresh_stats({})
    assert len(faux.faits("GET", "/posts/")) == 1
    pub, _ = _publication(pub_id)
    assert pub.status == "uploading" and pub.url == ""                   # réponse jetée : rien n'est noté
