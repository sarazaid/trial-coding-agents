"""La propriété des chaînes (voilaclip/propriete.py) : un espace n'importe que les vidéos des chaînes qu'il a
prouvées — reliées chez le réseau par le compte de la chaîne. Demande du 16/11/2026 : « qu'on ne puisse pas aller
prendre les vidéos d'un autre créateur ». Aucun appel réseau : Twitch, le service de publication et la lecture des
métadonnées publiques sont remplacés."""
import html
from urllib.parse import urlparse

import httpx
import pytest
from conftest import login
from test_durci_reseaux import faux  # noqa: F401 — le service de publication simulé (fixture)
from test_securite import _retour_twitch

CHAINE = "UCo6e1fUdYC2-8mBw381DUXg"
AUTRE = "UC" + "a" * 22
VIDEO = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
BADGE_POUR_PUBLIER = '<span class="st">reliée pour publier</span>'      # l'étiquette d'une liaison YouTube qui ne prouve rien


def _espace(nom="Créatrice", formule="pro") -> str:
    from voilaclip import db, services
    from voilaclip.models import Account
    with db.session() as s:
        acc = services.login_user(s, email=f"{nom.lower()}@example.com", name=nom).account_id
        s.get(Account, acc).plan = formule
        return acc


def _youtube(acc: str, ident: str = "yt-1", nom: str = "Ma chaîne", **meta) -> str:
    """Une chaîne YouTube reliée par le service de publication ; `chaine=` : l'identifiant que le service a donné."""
    from voilaclip import db, services
    with db.session() as s:
        return services.upsert_connection(s, acc, "youtube", ident, nom, {},
                                          meta={"via": "zernio", "profile_id": "peu-importe", **meta}).id


def _meta(chaine: str, pseudo: str = "moi", titre: str = "Ma chaîne", **plus) -> dict:
    """Fausse sortie de `beta.video_channel` pour une vidéo YouTube."""
    return {"extractor": "youtube", "uploader_id": pseudo, "channel_id": chaine, "uploader": titre,
            "title": "Mon live", "duration": 3600.0, "timestamp": 1762000000, "id": "aaaaaaaaaaa", **plus}


# ---------------------------------------------------------------- YouTube : la liaison prouve la chaîne

def test_une_chaine_youtube_reliee_par_le_service_est_prouvee(env, monkeypatch):
    from voilaclip import beta, db, propriete, services
    from voilaclip.models import Job
    acc = _espace()
    _youtube(acc, chaine=CHAINE)
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta(CHAINE))
    with db.session() as s:
        prouvees = propriete.youtube(s, acc)
        assert [(p.chaine, p.directe, p.url) for p in prouvees] == \
            [(CHAINE, False, f"https://www.youtube.com/channel/{CHAINE}")]
        src = services.import_url(s, acc, VIDEO)
        assert (src.kind, src.title, src.duration) == ("youtube", "Mon live", 3600.0)
        assert s.query(Job).filter_by(kind="ingest").count() == 1
    # La vidéo d'un AUTRE créateur : refusée, même si sa chaîne porte le même titre et le même nom affiché.
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta(AUTRE))
    with db.session() as s:
        with pytest.raises(services.Refused, match="n'est pas sur ta chaîne YouTube"):
            services.import_url(s, acc, "https://www.youtube.com/watch?v=bbbbbbbbbbb")
        assert s.query(Job).filter_by(kind="ingest").count() == 1


def test_l_adresse_lue_et_telechargee_est_ecrite_a_partir_de_l_identifiant_reconnu(env, monkeypatch):
    """Le texte collé n'est jamais donné tel quel à la lecture ni au téléchargement : il suffirait qu'il CONTIENNE
    une adresse de vidéo pour faire lire à notre serveur un autre site ou une machine du réseau interne."""
    from voilaclip import beta, db, services
    acc = _espace()
    _youtube(acc, chaine=CHAINE)
    with db.session() as s:
        beta.declare_channels(s, acc, ["sukoplay"], [])
    lues = []
    monkeypatch.setattr(beta, "video_channel", lambda url: (lues.append(url), _meta(CHAINE))[1])
    with db.session() as s:
        src = services.import_url(s, acc, " http://10.0.0.5:8000/admin?u=https://www.youtube.com/watch?v=aaaaaaaaaaa&list=PL1 ")
        assert src.original_url == "https://www.youtube.com/watch?v=aaaaaaaaaaa" == lues[-1]
        src = services.import_url(s, acc, "https://youtu.be/bbbbbbbbbbb?t=42")
        assert src.original_url == "https://www.youtube.com/watch?v=bbbbbbbbbbb" == lues[-1]
    monkeypatch.setattr(beta, "video_channel", lambda url: (lues.append(url), {
        "extractor": "twitch:vod", "uploader_id": "sukoplay", "channel_id": "", "uploader": "SuKoPlay",
        "title": "Live", "duration": 3600.0, "timestamp": 1762000000, "id": "v2916068554"})[1])
    with db.session() as s:
        src = services.import_url(s, acc, "https://exemple.test/?x=twitch.tv/videos/2916068554#fin")
        assert src.original_url == "https://www.twitch.tv/videos/2916068554" == lues[-1]
    assert all(url.startswith(("https://www.youtube.com/watch?v=", "https://www.twitch.tv/videos/")) for url in lues)


def test_rien_de_ce_que_le_service_dit_mal_ne_prouve_une_chaine():
    from voilaclip import propriete
    assert propriete.meta_du_service("youtube", {"platformUserId": CHAINE}) == {"chaine": CHAINE}
    # à défaut, l'identifiant de l'adresse de la chaîne — seulement sous sa forme exacte
    assert propriete.meta_du_service("youtube", {"platformUserId": "1175530911",
                                                 "profileUrl": f"https://www.youtube.com/channel/{CHAINE}"}) \
        == {"chaine": CHAINE}
    for douteux in ({}, {"platformUserId": "1175530911"}, {"platformUserId": CHAINE + "x"}, {"platformUserId": None},
                    {"username": CHAINE}, {"profileUrl": f"https://www.youtube.com/@{CHAINE}"},
                    {"profileUrl": f"https://exemple.test/channel/{CHAINE}"},
                    {"profileUrl": f"https://www.youtube.com/channel/{CHAINE}/../{AUTRE}"}):
        assert propriete.meta_du_service("youtube", douteux) == {"chaine": ""}, douteux    # écrit vide, jamais absent
    assert propriete.meta_du_service("tiktok", {"platformUserId": CHAINE}) == {}      # YouTube seulement
    assert propriete.meta_du_service("youtube", None) == {"chaine": ""}


def test_le_journal_garde_la_forme_de_ce_que_le_service_a_donne_jamais_sa_valeur(caplog):
    from voilaclip import propriete
    with caplog.at_level("WARNING"):
        propriete.meta_du_service("youtube", {"platformUserId": "117553091112345678901",
                                              "profileUrl": "https://www.youtube.com/@MaChaineSecrete"})
    assert "21 caractères, chiffres" in caplog.text and "www.youtube.com/@…" in caplog.text
    assert "117553091112345678901" not in caplog.text and "MaChaineSecrete" not in caplog.text


def _espace_ouvert(client, nom="Streamer A") -> str:
    from voilaclip import db
    from voilaclip.models import Account, User
    login(client, nom)
    with db.session() as s:
        acc = s.query(User).filter(User.name == nom).one().account_id
        s.get(Account, acc).plan = "pro"
    return acc


def _liaison(client, faux, pendant=None, **retour):  # noqa: F811
    """Une liaison YouTube par le service : départ, ce qui se passe chez Google et le service (`pendant`), retour
    du navigateur avec les paramètres que le service y ajoute (`retour`)."""
    client.get("/auth/reseau/youtube", follow_redirects=False)
    adresse = urlparse(faux.faits("GET", "/connect/")[-1]["params"]["redirect_url"])
    if pendant is not None:
        pendant()
    suite = "".join(f"&{cle}={valeur}" for cle, valeur in retour.items())
    r = client.get(f"{adresse.path}?{adresse.query}{suite}", follow_redirects=False)
    assert r.status_code == 303
    return r


def test_le_retour_de_liaison_garde_l_identifiant_de_la_chaine(client, faux):  # noqa: F811
    from voilaclip import db, propriete
    from voilaclip.models import Connection, User
    acc = _espace_ouvert(client)
    # Le navigateur ne prouve rien d'autre que LEQUEL des comptes du profil vient d'être autorisé : un identifiant
    # de chaîne glissé dans l'adresse de retour n'est pas lu.
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-a", platformUserId=CHAINE),
             connected="youtube", accountId="yt-a", platformUserId=AUTRE, chaine=AUTRE)
    with db.session() as s:
        conn = s.query(Connection).filter_by(account_id=acc, provider="youtube").one()
        personne = s.query(User).filter(User.name == "Streamer A").one().id
        assert conn.meta["chaine"] == CHAINE and conn.meta["via"] == "zernio" and conn.meta["par"] == personne
        assert conn.meta["retour_le"] and [p.chaine for p in propriete.youtube(s, acc)] == [CHAINE]
    page = client.get("/app").text
    assert f'href="https://www.youtube.com/channel/{CHAINE}"' in page and "reliée" in page
    connexions = client.get("/app/connexions").text
    assert BADGE_POUR_PUBLIER not in connexions and '<span class="st st--ok">relié</span>' in connexions


def test_faire_ouvrir_son_lien_de_liaison_a_un_createur_ne_prouve_pas_sa_chaine(client, faux):  # noqa: F811
    """Relecture du 16/11/2026. Mallory envoie SON lien de liaison à Bob, qui autorise chez Google : le compte de
    Bob entre dans le profil de Mallory, mais c'est le navigateur de Bob qui reçoit le nom du compte. Mallory, qui
    ouvre elle-même le retour, n'obtient qu'une liaison qui ne prouve rien — et rien ne la lui donnera plus tard."""
    from voilaclip import beta, db, pipeline, propriete, services
    acc = _espace_ouvert(client, "Mallory")
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-bob", platformUserId=CHAINE))     # sans accountId
    with db.session() as s:
        assert propriete.youtube(s, acc) == [] and len(propriete.sans_preuve(s, acc)) == 1
        assert propriete.demander_les_rattrapages(s) == 0                     # pas une liaison d'avant le lot
    pipeline.HANDLERS["chaines_preuves"]({"account_id": acc})                 # le rattrapage ne la prouve pas non plus
    with db.session() as s:
        assert propriete.rattraper(s, acc, force=True) == 0 and propriete.youtube(s, acc) == []
        with pytest.raises(services.Refused, match="reliée pour publier"):
            services.import_url(s, acc, VIDEO)
    # Elle recommence en nommant le compte (son identifiant, deviné ou vu) : il était déjà là avant cette liaison.
    _liaison(client, faux, connected="youtube", accountId="yt-bob")
    # Un autre compte nommé que celui qui est apparu, ou un nom qui n'est pas dans son profil : rien non plus.
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-bob-2", platformUserId=AUTRE), accountId="yt-bob")
    _liaison(client, faux, accountId="perso-ig")
    with db.session() as s:
        assert propriete.youtube(s, acc) == [] and len(propriete.sans_preuve(s, acc)) == 2
    _ = beta


def test_une_liaison_refaite_ne_touche_pas_a_la_preuve_des_autres_comptes(client, faux):  # noqa: F811
    from voilaclip import db, propriete
    acc = _espace_ouvert(client)
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-a", platformUserId=CHAINE), accountId="yt-a")
    # Une seconde chaîne, reliée ensuite : la première, vue au passage, garde sa preuve.
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-b", platformUserId=AUTRE), accountId="yt-b")
    with db.session() as s:
        assert sorted(p.chaine for p in propriete.youtube(s, acc)) == sorted([CHAINE, AUTRE])
    # « Relier » encore, sans rien changer chez le service : rien ne bouge.
    _liaison(client, faux, accountId="yt-a")
    with db.session() as s:
        assert sorted(p.chaine for p in propriete.youtube(s, acc)) == sorted([CHAINE, AUTRE])


def test_une_liaison_refaite_qui_ne_prouve_plus_rien_efface_la_preuve_d_avant(client, faux):  # noqa: F811
    from voilaclip import db, propriete
    acc = _espace_ouvert(client)
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-a", platformUserId=CHAINE), accountId="yt-a")
    with db.session() as s:
        assert [p.chaine for p in propriete.youtube(s, acc)] == [CHAINE]
    # Le compte disparaît chez le service (délié là-bas), puis revient sous le même identifiant, sans preuve lisible.
    faux.comptes = [c for c in faux.comptes if c["_id"] != "yt-a"]
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-a", platformUserId="117553091112345678901"),
             accountId="yt-a")
    with db.session() as s:
        assert propriete.youtube(s, acc) == [] and len(propriete.sans_preuve(s, acc)) == 1


def test_une_liaison_d_avant_le_lot_est_relue_aupres_du_service(faux):  # noqa: F811
    from voilaclip import db, pipeline, propriete
    from voilaclip.models import Connection, Job
    acc, sans = _espace("Ancienne"), _espace("Sans rien")
    faux.relier(acc, "youtube", "yt-1", platformUserId=CHAINE)
    faux.relier(sans, "youtube", "yt-2", platformUserId=AUTRE)          # un autre espace : jamais lu pour celui-ci
    _youtube(acc, "yt-1")
    with db.session() as s:
        assert propriete.youtube(s, acc) == [] and len(propriete.sans_preuve(s, acc)) == 1
        assert propriete.demander_les_rattrapages(s) == 1
        assert propriete.demander_les_rattrapages(s) == 1               # relancée : toujours une seule tâche
        assert s.query(Job).filter_by(kind="chaines_preuves").count() == 1
    pipeline.HANDLERS["chaines_preuves"]({"account_id": acc})
    with db.session() as s:
        assert [p.chaine for p in propriete.youtube(s, acc)] == [CHAINE]
        assert s.query(Connection).filter_by(account_id=acc).one().meta["preuve_lue_le"]
        assert propriete.demander_les_rattrapages(s) == 0               # plus rien à reprendre
    assert all(a["params"].get("profileId") == faux.profil_de(acc) for a in faux.faits("GET", "/accounts"))


def test_un_identifiant_illisible_n_est_relu_ni_en_boucle_ni_pris_pour_une_preuve(faux, monkeypatch):  # noqa: F811
    from voilaclip import beta, db, pipeline, propriete, services
    acc = _espace("Douteuse")
    compte = faux.relier(acc, "youtube", "yt-1", platformUserId="1175530911")       # pas un identifiant de chaîne
    _youtube(acc, "yt-1")
    pipeline.HANDLERS["chaines_preuves"]({"account_id": acc})
    with db.session() as s:
        assert propriete.youtube(s, acc) == [] and propriete.demander_les_rattrapages(s) == 0     # relue une fois
    lectures = len(faux.faits("GET", "/accounts"))
    # Une demande d'import ne lit JAMAIS le service (relecture du 16/11/2026) : ni pour refuser…
    monkeypatch.setattr(beta, "video_channel", lambda url: pytest.fail("aucune lecture : rien ne prouve la chaîne"))
    for _ in range(3):
        with db.session() as s, pytest.raises(services.Refused, match="reliée pour publier"):
            services.import_url(s, acc, VIDEO)
    assert len(faux.faits("GET", "/accounts")) == lectures
    # … ni quand une chaîne déclarée suffit : le premier utilisateur n'attend pas un service qui peine.
    with db.session() as s:
        beta.declare_channels(s, acc, [], [CHAINE])
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta(CHAINE))
    with db.session() as s:
        assert services.import_url(s, acc, VIDEO).kind == "youtube"
    assert len(faux.faits("GET", "/accounts")) == lectures
    compte["platformUserId"] = CHAINE                                              # le service la donne enfin :
    with db.session() as s:                                                         # seul le rattrapage forcé la relit
        assert propriete.rattraper(s, acc) == 0 and propriete.rattraper(s, acc, force=True) == 1
        assert [p.chaine for p in propriete.youtube(s, acc)] == [CHAINE]


def test_un_service_en_panne_ne_prouve_rien_et_ne_casse_rien(faux, monkeypatch):  # noqa: F811
    from voilaclip import db, pipeline, propriete
    from voilaclip.integrations import zernio
    acc = _espace("Panne")
    faux.relier(acc, "youtube", "yt-1", platformUserId=CHAINE)
    _youtube(acc, "yt-1")

    def en_panne(method, url, **kw):
        raise httpx.ConnectError("réseau coupé")
    monkeypatch.setattr(zernio.httpx, "request", en_panne)
    pipeline.HANDLERS["chaines_preuves"]({"account_id": acc})           # ne lève pas
    pipeline.HANDLERS["chaines_preuves"]({"account_id": "inconnu"})
    with db.session() as s:
        assert propriete.youtube(s, acc) == []
        assert propriete.demander_les_rattrapages(s) == 1               # jamais relue : elle le sera


# ---------------------------------------------------------------- liaison pour publier et chaînes déclarées

def test_une_liaison_pour_publier_ne_casse_pas_l_import_d_une_chaine_declaree(env, monkeypatch):
    """Avant ce lot, relier YouTube pour PUBLIER faisait refuser les imports de la chaîne déclarée : la liaison
    était prise pour une chaîne reliée par notre client Google (« doit être reliée de nouveau »)."""
    from voilaclip import beta, db, services
    acc = _espace()
    with db.session() as s:
        beta.declare_channels(s, acc, [], [CHAINE])
    _youtube(acc)                                                       # aucune preuve : elle sert à publier
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta(CHAINE))
    with db.session() as s:
        assert services.import_url(s, acc, VIDEO).kind == "youtube"
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta(AUTRE))
    with db.session() as s, pytest.raises(services.Refused, match="chaîne déclarée"):
        services.import_url(s, acc, "https://www.youtube.com/watch?v=bbbbbbbbbbb")


def test_chaine_prouvee_et_chaine_declaree_s_ajoutent(env, monkeypatch):
    from voilaclip import beta, chaines, db, services
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        beta.declare_channels(s, acc, [], [AUTRE, "@Principale"])       # la chaîne principale, déclarée (bêta)
    _youtube(acc, chaine=CHAINE)                                        # la chaîne des shorts, reliée pour publier
    with db.session() as s:
        listes = chaines.chaines_de(s, s.get(Account, acc))
    assert [c["reseau"] for c in listes] == ["youtube"] and listes[0]["nom"] == "Ma chaîne + youtube.com/@Principale"
    assert listes[0]["listes"] == [f"https://www.youtube.com/channel/{CHAINE}/streams",
                                   f"https://www.youtube.com/channel/{CHAINE}/videos",
                                   f"https://www.youtube.com/channel/{AUTRE}/streams",
                                   f"https://www.youtube.com/channel/{AUTRE}/videos"]
    for chaine in (CHAINE, AUTRE):
        monkeypatch.setattr(beta, "video_channel", lambda url, c=chaine: _meta(c, id=c[-11:]))
        with db.session() as s:
            assert services.import_url(s, acc, f"https://www.youtube.com/watch?v={chaine[-11:]}").kind == "youtube"
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta("UC" + "z" * 22))
    with db.session() as s, pytest.raises(services.Refused, match="n'est pas sur ta chaîne YouTube"):
        services.import_url(s, acc, "https://www.youtube.com/watch?v=ccccccccccc")


def test_le_titre_d_une_chaine_ne_la_declare_pas(env, monkeypatch):
    """Une chaîne YouTube se reconnaît à son identifiant ou à son nom « @… », uniques — jamais à son titre, que
    n'importe quelle autre chaîne peut porter."""
    from voilaclip import beta, db, propriete, services
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        beta.declare_channels(s, acc, ["SuKoPlay"], ["@SuKoPlayy", "SuKoPlay Gaming"])
        compte = s.get(Account, acc)
        assert propriete.est_declaree(compte, _meta(AUTRE, pseudo="sukoplayy"))            # par son nom « @… »
        assert propriete.est_declaree(compte, _meta(AUTRE, pseudo="@SuKoPlayy"))
        assert not propriete.est_declaree(compte, _meta(AUTRE, pseudo="quelquun", titre="SuKoPlay Gaming"))
        assert not propriete.est_declaree(compte, _meta("", pseudo="", titre=""))
        assert propriete.est_declaree(compte, {"extractor": "twitch:vod", "uploader_id": "sukoplay", "uploader": "X"})
        assert not propriete.est_declaree(compte, {"extractor": "twitch:vod", "uploader_id": "autre", "uploader": ""})
        assert not propriete.est_declaree(None, _meta(CHAINE))
    monkeypatch.setattr(beta, "video_channel", lambda url: _meta(AUTRE, pseudo="quelquun", titre="SuKoPlay Gaming"))
    with db.session() as s, pytest.raises(services.Refused, match="chaîne déclarée"):
        services.import_url(s, acc, VIDEO)


def test_une_chaine_declaree_par_son_identifiant_ne_se_reconnait_qu_a_lui(env):
    """Un nom « @… » change de mains (YouTube le libère au bout de quatorze jours) ; l'identifiant, jamais."""
    from voilaclip import beta, db, propriete
    from voilaclip.models import Account
    acc = _espace()
    with db.session() as s:
        beta.declare_channels(s, acc, [], [CHAINE, "@SuKoPlayy"])
        compte = s.get(Account, acc)
        assert propriete.est_declaree(compte, _meta(CHAINE, pseudo="nouveau-nom"))             # renommée : toujours elle
        assert not propriete.est_declaree(compte, _meta(AUTRE, pseudo="sukoplayy"))            # le nom, repris par un autre
        assert not propriete.est_declaree(compte, _meta(CHAINE.lower(), pseudo="sukoplayy"))   # à la casse près : non


def test_sans_preuve_ni_declaration_le_refus_et_les_ecrans_disent_quoi_faire(client, monkeypatch):
    from voilaclip import beta, db, services
    from voilaclip.models import User
    login(client, "Streamer A")
    with db.session() as s:
        acc = s.query(User).filter(User.name == "Streamer A").one().account_id
    monkeypatch.setattr(beta, "video_channel", lambda url: pytest.fail("aucune lecture : rien ne prouve la chaîne"))
    with db.session() as s, pytest.raises(services.Refused, match="Relie d'abord ta chaîne YouTube"):
        services.import_url(s, acc, VIDEO)
    _youtube(acc, nom="Chaîne des shorts")
    with db.session() as s, pytest.raises(services.Refused, match="reliée pour publier"):
        services.import_url(s, acc, VIDEO)
    page = html.unescape(client.get("/app").text)
    assert "Chaîne des shorts" in page and "reliée pour publier" in page
    assert "youtube.com/channel/yt-1" not in page                       # jamais une adresse faite d'un autre identifiant
    assert "N'envoie que des vidéos qui sont à toi." in page
    connexions = html.unescape(client.get("/app/connexions").text)
    assert "reliée pour publier" in connexions and "{marque}" not in connexions
    assert "VoilaClip doit savoir qu'elle est à toi" in connexions
    # Le motif est dit, et jamais le conseil de délier quand il ne servirait à rien (il annule les publications).
    assert "Nous n'avons pas pu vérifier laquelle c'est" in connexions and "Nous n'avons pas pu vérifier" in page
    assert BADGE_POUR_PUBLIER in connexions and "la délier, puis la relier" not in connexions
    assert '<span class="st st--ok">relié</span>' not in connexions.split('id="youtube"')[1].split("</section>")[0]


def test_les_textes_du_lot_existent_dans_les_six_langues():
    from voilaclip import i18n
    for cle in ("bref", "twitch", "youtube", "youtube_service_aide", "etat.source_publication", "etat.a_prouver",
                "motif.declaree", "motif.ailleurs", "motif.a_relier", "motif.illisible", "declaree_aide", "envoi",
                "refus.youtube_sans_preuve"):
        textes = {lang: i18n.t(f"app.proprio.{cle}", lang, marque="VoilaClip") for lang in i18n.LANGS}
        assert len(set(textes.values())) == len(i18n.LANGS), cle        # six textes, tous différents
        assert all(t and "app.proprio" not in t and "{marque}" not in t for t in textes.values()), cle


# ---------------------------------------------------------------- Twitch

def _twitch(acc: str, ident: str = "4242", login_: str = "sukoplay") -> None:
    from voilaclip import db, services
    with db.session() as s:
        services.upsert_connection(s, acc, "twitch", ident, login_.title(), {}, meta={"login": login_})


def test_les_vod_d_une_chaine_twitch_reliee_viennent_de_l_api_de_twitch(env, monkeypatch):
    from voilaclip import beta, chaines, db
    from voilaclip.integrations import twitch
    from voilaclip.models import Account
    acc = _espace()
    _twitch(acc)
    with db.session() as s:
        beta.declare_channels(s, acc, ["SuKoPlay"], [])                 # la même chaîne, déclarée avant : une seule liste
    vod = {"id": "2301234567", "title": "Live du dimanche", "duration": "2h0m10s",
           "created_at": "2026-11-08T19:00:00Z", "user_id": "4242"}
    demandes = []
    monkeypatch.setattr(twitch, "list_videos", lambda user_id, first=20: (demandes.append((user_id, first)), [vod])[1])
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: pytest.fail(f"lecture inutile : {url}"))
    with db.session() as s:
        compte = s.get(Account, acc)
        assert chaines.chaines_de(s, compte) == [{"reseau": "twitch", "nom": "twitch.tv/sukoplay", "api": ["4242"],
                                                  "listes": []}]
        garde = chaines.lister(s, compte)
    assert demandes == [("4242", chaines.MAX_PAR_CHAINE)]
    assert garde["chaines"] == [{"reseau": "twitch", "nom": "twitch.tv/sukoplay", "videos": [
        {"id": "2301234567", "titre": "Live du dimanche", "duree": 7210.0,
         "url": "https://www.twitch.tv/videos/2301234567", "le": "2026-11-08T19:00:00+00:00", "genre": "live"}]}]
    # L'API en panne : la liste gardée reste (une fois), rien ne lève.
    monkeypatch.setattr(twitch, "list_videos", lambda user_id, first=20: (_ for _ in ()).throw(twitch.TwitchError("503")))
    monkeypatch.setattr(chaines.time, "sleep", lambda secondes: None)
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, acc))
    assert [v["id"] for v in garde["chaines"][0]["videos"]] == ["2301234567"]


def test_une_chaine_declaree_d_un_autre_nom_reste_listee_a_cote_de_la_chaine_reliee(env):
    from voilaclip import beta, chaines, db
    from voilaclip.models import Account
    acc = _espace()
    _twitch(acc, "4242", "machaine")
    with db.session() as s:
        beta.declare_channels(s, acc, ["SuKoPlay"], [])
        assert chaines.chaines_de(s, s.get(Account, acc)) == [{
            "reseau": "twitch", "nom": "twitch.tv/machaine + twitch.tv/sukoplay", "api": ["4242"],
            "listes": ["https://www.twitch.tv/sukoplay/videos?filter=archives&sort=time"]}]


def test_une_vod_n_est_acceptee_que_sur_une_chaine_twitch_reliee(env, monkeypatch):
    from voilaclip import beta, db, services
    from voilaclip.integrations import twitch
    from voilaclip.models import Source
    acc = _espace()
    _twitch(acc, "4242", "principale")
    _twitch(acc, "4343", "secondaire")                                  # deux chaînes reliées au même espace
    vods = {"111111111": "4242", "222222222": "4343", "333333333": "9999"}
    monkeypatch.setattr(twitch, "get_video", lambda vod_id: {
        "id": vod_id, "user_id": vods[vod_id], "title": f"VOD {vod_id}", "duration": "1h0m0s",
        "created_at": "2026-11-08T19:00:00Z"})
    monkeypatch.setattr(twitch, "clips_for_video", lambda *a, **k: [])
    monkeypatch.setattr(beta, "video_channel", lambda url: pytest.fail("aucune chaîne déclarée : aucune lecture"))
    with db.session() as s:
        for vod_id, chaine in (("111111111", "4242"), ("222222222", "4343")):
            src = services.import_url(s, acc, f"https://www.twitch.tv/videos/{vod_id}")
            assert (src.kind, src.channel_id, src.recorded_kind) == ("twitch_vod", chaine, "live")
        with pytest.raises(services.Refused, match="n'est pas sur ta chaîne"):
            services.import_url(s, acc, "https://www.twitch.tv/videos/333333333")
        assert s.query(Source).count() == 2
    # Avec une chaîne déclarée (bêta) : la VOD d'une chaîne ni reliée ni déclarée reste refusée, sans autre message.
    with db.session() as s:
        beta.declare_channels(s, acc, ["ancienne"], [])
    monkeypatch.setattr(beta, "video_channel", lambda url: {
        "extractor": "twitch:vod", "uploader_id": "inconnue", "channel_id": "", "uploader": "Inconnue",
        "title": "VOD d'un autre", "duration": 3600.0, "timestamp": 1762000000, "id": "v333333333"})
    with db.session() as s, pytest.raises(services.Refused, match="n'est pas sur ta chaîne"):
        services.import_url(s, acc, "https://www.twitch.tv/videos/333333333")
    monkeypatch.setattr(beta, "video_channel", lambda url: {
        "extractor": "twitch:vod", "uploader_id": "ancienne", "channel_id": "", "uploader": "Ancienne",
        "title": "VOD de la chaîne déclarée", "duration": 3600.0, "timestamp": 1762000000, "id": "v333333333"})
    with db.session() as s:
        assert services.import_url(s, acc, "https://www.twitch.tv/videos/333333333").kind == "twitch_vod"


def test_une_chaine_n_est_reliee_qu_a_un_seul_espace(env):
    from voilaclip import db, propriete, services
    premier, second = _espace("Première"), _espace("Second")
    _twitch(premier)
    _youtube(premier, chaine=CHAINE)
    with db.session() as s:
        with pytest.raises(services.Refused, match="déjà reliée"):
            services.upsert_connection(s, second, "twitch", "4242", "Sukoplay", {}, meta={"login": "sukoplay"})
        # YouTube : c'est la chaîne elle-même qui n'est PROUVÉE qu'une fois. Par notre client Google, la liaison est
        # la preuve : refusée. Par le service de publication (chaque espace y a son propre identifiant de compte) :
        # reliée pour publier, sans preuve — la refuser laissait le compte chez le service, où il faisait échouer
        # toutes les liaisons YouTube suivantes de l'espace.
        with pytest.raises(services.Refused, match="Cette chaîne YouTube est déjà reliée à un autre espace"):
            services.upsert_connection(s, second, "youtube", CHAINE, "Ma chaîne", {})
        pour_publier = services.upsert_connection(s, second, "youtube", "yt-2", "Ma chaîne", {},
                                                  meta={"via": "zernio", "chaine": CHAINE})
        assert pour_publier.meta["chaine"] == "" and pour_publier.meta["ailleurs"] is True
        assert propriete.youtube(s, second) == [] and propriete.prouvee_dans_un_autre_espace(pour_publier)
        assert [p.chaine for p in propriete.youtube(s, premier)] == [CHAINE]
        services.upsert_connection(s, second, "youtube", "yt-3", "Une autre", {}, meta={"via": "zernio", "chaine": AUTRE})
        services.upsert_connection(s, premier, "youtube", "yt-1", "Ma chaîne", {},        # la sienne : relue sans refus
                                   meta={"via": "zernio", "chaine": CHAINE})


def test_une_liaison_ancienne_ne_prouve_pas_une_chaine_deja_prouvee_ailleurs(faux):  # noqa: F811
    from voilaclip import db, pipeline, propriete
    premier, second = _espace("Première"), _espace("Second")
    _youtube(premier, "yt-1", chaine=CHAINE)
    faux.relier(second, "youtube", "yt-2", platformUserId=CHAINE)
    _youtube(second, "yt-2")                                            # reliée avant le lot, sans identifiant
    pipeline.HANDLERS["chaines_preuves"]({"account_id": second})
    with db.session() as s:
        assert propriete.youtube(s, second) == [] and [p.chaine for p in propriete.youtube(s, premier)] == [CHAINE]


# ---------------------------------------------------------------- la preuve est celle d'une personne

def _personne(nom: str) -> tuple[str, str]:
    from voilaclip import db
    from voilaclip.models import User
    with db.session() as s:
        u = s.query(User).filter(User.name == nom).one()
        return u.id, u.account_id


def _rejoindre(nom: str, account_id: str) -> None:
    from voilaclip import db, equipe
    from voilaclip.models import User
    with db.session() as s:
        equipe.move_user(s, s.query(User).filter(User.name == nom).one(), account_id)


def test_se_connecter_avec_twitch_ne_relie_pas_sa_chaine_a_l_espace_d_un_autre(client, monkeypatch):
    """Relecture du 16/11/2026. Bob, membre de l'espace de Mallory, se connecte avec Twitch : avant, sa chaîne se
    reliait à l'espace de Mallory sans qu'il ait rien demandé, et Mallory importait ses VOD."""
    from voilaclip import db, propriete
    from voilaclip.models import Connection
    bob = {"id": "4242", "login": "bob", "display_name": "Bob", "email": "bob@example.org"}
    assert _retour_twitch(client, monkeypatch, bob).status_code == 303          # Bob s'inscrit par Twitch
    bob_id, chez_bob = _personne("Bob")
    with db.session() as s:
        assert [p.chaine for p in propriete.twitch(s, chez_bob)] == ["4242"]    # son espace : sa chaîne y est reliée
        assert s.query(Connection).one().meta["par"] == bob_id
    chez_mallory = _espace("Mallory")
    _rejoindre("Bob", chez_mallory)                                             # il entre dans l'équipe de Mallory
    with db.session() as s:
        assert s.query(Connection).count() == 0                                 # sa chaîne ne reste pas derrière lui
    client.post("/auth/deconnexion")
    assert _retour_twitch(client, monkeypatch, bob).status_code == 303          # il se reconnecte : rien n'est relié
    with db.session() as s:
        assert s.query(Connection).count() == 0 and propriete.twitch(s, chez_mallory) == []
    # Il relie lui-même sa chaîne à l'espace de l'équipe (session ouverte, « Relier ma chaîne Twitch ») : prouvée.
    assert _retour_twitch(client, monkeypatch, bob).status_code == 303
    with db.session() as s:
        assert [p.chaine for p in propriete.twitch(s, chez_mallory)] == ["4242"]
        assert s.query(Connection).one().meta["par"] == bob_id
    client.post("/auth/deconnexion")
    assert _retour_twitch(client, monkeypatch, bob).status_code == 303          # déjà reliée par lui : rafraîchie
    with db.session() as s:
        assert s.query(Connection).count() == 1


def test_la_chaine_d_une_personne_quitte_l_espace_avec_elle(env, monkeypatch):
    from voilaclip import db, equipe, propriete, services
    from voilaclip.integrations import twitch
    from voilaclip.models import Connection, User
    chez_mallory = _espace("Mallory")
    with db.session() as s:
        bob = services.login_user(s, email="bob@example.org", name="Bob", twitch_id="4242")
        equipe.move_user(s, bob, chez_mallory)
        services.upsert_connection(s, chez_mallory, "twitch", "4242", "Bob", {}, meta={"login": "bob", "par": bob.id})
        services.upsert_connection(s, chez_mallory, "youtube", "yt-bob", "Bob TV", {},
                                   meta={"via": "zernio", "chaine": CHAINE, "par": bob.id})
        services.upsert_connection(s, chez_mallory, "youtube", "yt-m", "Mallory TV", {},
                                   meta={"via": "zernio", "chaine": AUTRE})       # une liaison de l'espace, sans auteur connu
        assert [p.chaine for p in propriete.twitch(s, chez_mallory)] == ["4242"]
        assert sorted(p.chaine for p in propriete.youtube(s, chez_mallory)) == sorted([CHAINE, AUTRE])
        bob_id = bob.id
    with db.session() as s:
        equipe.leave(s, s.get(User, bob_id))                                    # Bob quitte l'équipe
    monkeypatch.setattr(twitch, "get_video", lambda vod_id: {"id": vod_id, "user_id": "4242", "title": "VOD de Bob",
                                                             "duration": "1h0m0s", "created_at": "2026-11-08T19:00:00Z"})
    with db.session() as s:
        assert propriete.twitch(s, chez_mallory) == []
        assert [p.chaine for p in propriete.youtube(s, chez_mallory)] == [AUTRE]
        assert {c.external_id for c in s.query(Connection)} == {"yt-m"}          # ses deux liaisons sont parties
        with pytest.raises(services.Refused, match="Relie d'abord ta chaîne Twitch"):
            services.import_url(s, chez_mallory, "https://www.twitch.tv/videos/111111111")
        chez_bob = s.get(User, bob_id).account_id
        services.upsert_connection(s, chez_bob, "twitch", "4242", "Bob", {}, meta={"login": "bob", "par": bob_id})
        services.upsert_connection(s, chez_bob, "youtube", "yt-bob-2", "Bob TV", {},
                                   meta={"via": "zernio", "chaine": CHAINE, "par": bob_id})
        assert [p.chaine for p in propriete.twitch(s, chez_bob)] == ["4242"]


@pytest.mark.parametrize("depart", ["retire", "autre_equipe", "supprime"])
def test_une_liaison_restee_derriere_une_personne_partie_ne_prouve_plus_rien(env, depart):
    """Liaisons d'avant ce suivi (aucun auteur noté) et tout chemin de départ : une chaîne Twitch est celle de la
    personne dont c'est l'identité de connexion ; partie, la liaison ne vaut plus rien et ne bloque plus personne."""
    from voilaclip import comptes, db, equipe, propriete, services
    from voilaclip.models import Connection, User
    chez_mallory, ailleurs = _espace("Mallory"), _espace("Ailleurs")
    with db.session() as s:
        bob = services.login_user(s, email="bob@example.org", name="Bob", twitch_id="4242")
        equipe.move_user(s, bob, chez_mallory)
        bob_id = bob.id
        services.upsert_connection(s, chez_mallory, "twitch", "4242", "Bob", {}, meta={"login": "bob"})
    with db.session() as s:      # la liaison reste derrière lui (comme avant ce lot) : on la remet après son départ
        bob = s.get(User, bob_id)
        mallory = s.query(User).filter(User.name == "Mallory").one()
        if depart == "retire":
            equipe.remove_member(s, mallory, bob_id)
        elif depart == "autre_equipe":
            equipe.move_user(s, bob, ailleurs)
        else:
            comptes.delete_user(s, bob)
        assert s.query(Connection).count() == 0                                 # partie avec lui, quel que soit le chemin
    if depart == "supprime":
        return
    with db.session() as s:      # une liaison oubliée par un ancien départ (ligne restée dans l'espace quitté)
        s.add(Connection(account_id=chez_mallory, provider="twitch", external_id="4242", display_name="Bob", meta={}))
    with db.session() as s:
        assert propriete.twitch(s, chez_mallory) == []                          # elle ne prouve plus rien…
        chez_bob = s.get(User, bob_id).account_id
        services.upsert_connection(s, chez_bob, "twitch", "4242", "Bob", {}, meta={"login": "bob", "par": bob_id})
        assert [c.account_id for c in s.query(Connection)] == [chez_bob]        # … et ne l'empêche pas de la relier chez lui


def test_une_chaine_reliee_ailleurs_par_quelqu_un_qui_y_est_encore_reste_refusee(env):
    from voilaclip import db, services
    premier, second = _espace("Première"), _espace("Second")
    with db.session() as s:
        from voilaclip.models import User
        titulaire = s.query(User).filter(User.name == "Première").one()
        titulaire.twitch_id = "4242"
        services.upsert_connection(s, premier, "twitch", "4242", "Première", {}, meta={"login": "premiere"})
        with pytest.raises(services.Refused, match="déjà reliée"):
            services.upsert_connection(s, second, "twitch", "4242", "Première", {}, meta={"login": "premiere"})
        services.upsert_connection(s, premier, "tiktok", "tt-1", "Première", {}, meta={"via": "zernio"})
        with pytest.raises(services.Refused, match="déjà reliée"):      # les autres réseaux : comme avant
            services.upsert_connection(s, second, "tiktok", "tt-1", "Première", {}, meta={"via": "zernio"})


# ---------------------------------------------------------------- déclarer des chaînes : à qui vont-elles ?

def test_des_chaines_ne_se_declarent_pas_pour_une_adresse_que_n_importe_qui_a_pu_prendre(client, monkeypatch):
    """Relecture du 16/11/2026. Mallory s'inscrit d'avance avec l'adresse d'un créateur de la bêta, sans la
    confirmer ; l'administrateur déclare les chaînes du créateur « pour cette adresse » : elles allaient chez elle."""
    import dataclasses

    from voilaclip import comptes, config, db
    from voilaclip.models import Account, User
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, admin_api_token="a" * 32))
    cle = {"Authorization": "Bearer " + "a" * 32}
    with db.session() as s:
        mallory = comptes.signup(s, "createur@example.org", "Un-mot-de-passe-long-42", "Mallory", "fr")
        chez_mallory = mallory.account_id
    corps = {"email": "Createur@Example.org", "twitch": ["sukoplay"], "youtube": [CHAINE]}
    r = client.post("/api/admin/chaines", json=corps, headers=cle)
    assert r.status_code == 409 and "jamais confirmée" in r.json()["erreur"]
    with db.session() as s:
        assert "chaines" not in (s.get(Account, chez_mallory).settings or {})
        s.query(User).filter(User.email == "createur@example.org").one().email_verified_at = comptes.now()
    r = client.post("/api/admin/chaines", json=corps, headers=cle)                 # adresse confirmée : la sienne
    assert r.status_code == 200 and r.json()["compte"] == chez_mallory and r.json()["personnes"] == 1
    assert r.json()["espace"] and r.json()["cree_le"] and r.json()["chaines"]["twitch"] == ["sukoplay"]
    # Par l'identifiant de l'espace : sans ambiguïté, quel que soit l'état de l'adresse.
    autre = _espace("Créateur")
    r = client.post("/api/admin/chaines", json={"compte": autre, "twitch": ["Autre"]}, headers=cle)
    assert r.status_code == 200 and r.json()["compte"] == autre and r.json()["chaines"]["twitch"] == ["autre"]
    assert client.post("/api/admin/chaines", json={"compte": "inconnu"}, headers=cle).status_code == 404
    assert client.post("/api/admin/chaines", json={"email": "personne@example.org"}, headers=cle).status_code == 404
    assert client.post("/api/admin/chaines", json={}, headers=cle).status_code == 404


def test_l_import_groupe_et_l_import_automatique_demandent_une_adresse_verifiee(client, monkeypatch):
    from voilaclip import comptes, db
    from voilaclip.models import Job, User
    login(client, "Streamer A")
    with db.session() as s:
        s.query(User).filter(User.name == "Streamer A").one().password_hash = "x"      # compte à mot de passe…
    monkeypatch.setattr(comptes, "mail_enabled", lambda: True)                          # … adresse jamais confirmée
    r = client.post("/app/videos/importer", data={"action": "nouvelles"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/compte"
    r = client.post("/app/videos/auto", data={"actif": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app/compte"
    r = client.post("/app/videos/auto", data={}, follow_redirects=False)               # l'éteindre reste permis
    assert r.headers["location"] == "/app/videos#auto"
    with db.session() as s:
        assert s.query(Job).filter(Job.kind.in_(("chaines_import", "chaines_auto"))).count() == 0


# ---------------------------------------------------------------- l'adresse des vidéos d'avant le lot

def test_les_videos_d_avant_le_lot_reprennent_l_adresse_de_leur_identifiant(env):
    from voilaclip import db, models_proprio
    from voilaclip.models import Source
    acc = _espace()
    attendu = {}
    with db.session() as s:
        for kind, identifiant, adresse, voulue in (
                ("youtube", "aaaaaaaaaaa", "https://exemple.test/r?x=youtube.com/watch?v=aaaaaaaaaaa",
                 "https://www.youtube.com/watch?v=aaaaaaaaaaa"),
                ("youtube", "bbbbbbbbbbb", "https://youtu.be/bbbbbbbbbbb?t=42", "https://www.youtube.com/watch?v=bbbbbbbbbbb"),
                ("twitch_vod", "v2916068554", "http://10.0.0.5/?u=twitch.tv/videos/2916068554",
                 "https://www.twitch.tv/videos/2916068554"),
                ("twitch_vod", "2301234567", "https://www.twitch.tv/videos/2301234567?t=1h", None),     # déjà la nôtre
                ("youtube", "ccccccccccc", "https://www.youtube.com/watch?v=ccccccccccc", None),
                ("youtube", "pas un identifiant", "https://exemple.test/x", None),                    # inexploitable
                ("upload", "", "", None)):
            src = Source(account_id=acc, kind=kind, external_id=identifiant, original_url=adresse, status="ready")
            s.add(src)
            s.flush()
            attendu[src.id] = voulue or adresse
        assert models_proprio.l_adresse_d_une_video_est_celle_de_son_identifiant(s) == 3
        assert models_proprio.l_adresse_d_une_video_est_celle_de_son_identifiant(s) == 0      # idempotente
        assert {src.id: src.original_url for src in s.query(Source)} == attendu


def test_une_chaine_deja_prouvee_ailleurs_se_relie_pour_publier_et_ne_bloque_pas_les_suivantes(client, faux):  # noqa: F811
    """Relecture du 16/11/2026 : le refus laissait le compte dans le profil du service, et TOUTE liaison YouTube
    suivante de l'espace échouait (« déjà reliée »), sans moyen de s'en sortir depuis l'interface."""
    import html as h

    from voilaclip import db, propriete
    from voilaclip.models import Connection
    _youtube(_espace("Première"), "yt-premiere", chaine=CHAINE)                     # X, prouvée dans un autre espace
    acc = _espace_ouvert(client, "Second")
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-x", platformUserId=CHAINE), accountId="yt-x")
    with db.session() as s:
        assert propriete.youtube(s, acc) == [] and s.query(Connection).filter_by(account_id=acc).count() == 1
    page = h.unescape(client.get("/app/connexions").text)
    assert "déjà reliée à un autre espace" in page and "délie-la puis relie-la" not in page
    assert "déjà reliée à un autre espace" in h.unescape(client.get("/app").text)
    # Sa propre chaîne Y, reliée ensuite : elle passe, et elle est prouvée.
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-y", platformUserId=AUTRE), accountId="yt-y")
    with db.session() as s:
        assert [p.chaine for p in propriete.youtube(s, acc)] == [AUTRE]
        assert s.query(Connection).filter_by(account_id=acc).count() == 2


def test_chaque_chaine_d_une_entree_a_ses_trente_places(env, monkeypatch):
    """Relecture du 16/11/2026 : une entrée réunit une chaîne Twitch reliée (30 VOD) et une chaîne déclarée ; le
    plafond valait pour l'entrée, et la chaîne déclarée n'était jamais listée."""
    from voilaclip import beta, chaines, db
    from voilaclip.integrations import twitch
    from voilaclip.models import Account
    acc = _espace()
    _twitch(acc, "4242", "machaine")
    with db.session() as s:
        beta.declare_channels(s, acc, ["SuKoPlay"], [])
    vod = [{"id": str(2300000000 + n), "title": f"Live {n}", "duration": "1h0m0s",
            "created_at": "2026-11-08T19:00:00Z"} for n in range(40)]
    monkeypatch.setattr(twitch, "list_videos", lambda user_id, first=20: vod[:first])
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: [
        {"id": f"v{2400000000 + n}", "titre": f"Déclarée {n}", "duree": 3600.0} for n in range(35)])
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, acc))
    videos = garde["chaines"][0]["videos"]
    assert len(videos) == 60                                                       # 30 de chacune, pas 30 en tout
    assert sum(v["titre"].startswith("Live") for v in videos) == 30
    assert sum(v["titre"].startswith("Déclarée") for v in videos) == 30


def test_une_panne_de_l_api_de_twitch_ne_fait_pas_oublier_les_vod_de_la_chaine_reliee(env, monkeypatch):
    """Relecture du 16/11/2026 : l'API en panne rendait « aucune VOD » ; les vidéos de la chaîne déclarée, lues à
    côté, faisaient alors oublier d'un coup celles de la chaîne reliée."""
    from voilaclip import beta, chaines, db
    from voilaclip.integrations import twitch
    from voilaclip.models import Account
    acc = _espace()
    _twitch(acc, "4242", "machaine")
    with db.session() as s:
        beta.declare_channels(s, acc, ["SuKoPlay"], [])
    monkeypatch.setattr(chaines.time, "sleep", lambda secondes: None)
    monkeypatch.setattr(twitch, "list_videos", lambda user_id, first=20: [
        {"id": "2301234567", "title": "Live relié", "duration": "2h0m0s", "created_at": "2026-11-08T19:00:00Z"}])
    monkeypatch.setattr(chaines, "lire_liste", lambda url, limite=30: [
        {"id": "v2409999999", "titre": "Live déclaré", "duree": 3600.0}])
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, acc))
    assert sorted(v["titre"] for v in garde["chaines"][0]["videos"]) == ["Live déclaré", "Live relié"]
    assert chaines.lire_twitch("4242") is not None

    def en_panne(user_id, first=20):
        raise twitch.TwitchError("503")
    monkeypatch.setattr(twitch, "list_videos", en_panne)
    assert chaines.lire_twitch("4242") is None                                     # une panne n'est pas « aucune VOD »
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, acc))                             # la liste d'avant est gardée, une fois
    assert sorted(v["titre"] for v in garde["chaines"][0]["videos"]) == ["Live déclaré", "Live relié"]
    with db.session() as s:
        garde = chaines.lister(s, s.get(Account, acc))                             # encore en panne : ce qui se lit
    assert [v["titre"] for v in garde["chaines"][0]["videos"]] == ["Live déclaré"]


# ---------------------------------------------------------------- l'écran dit POURQUOI une liaison ne prouve rien

def test_chaque_liaison_youtube_dit_ce_qu_elle_prouve_ou_pourquoi_elle_ne_prouve_rien(client, faux):  # noqa: F811
    """Relecture du 16/11/2026 : un seul conseil (« délie-la puis relie-la ») s'affichait dans tous les cas ; il ne
    pouvait pas apporter la preuve, et délier annule les publications programmées."""
    import html as h

    from voilaclip import beta, db, propriete
    from voilaclip.models import Connection
    acc = _espace_ouvert(client)
    # 1. La liaison n'a pas été finie dans ce navigateur (retour sans compte nommé) : à relier par son propriétaire.
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-a", platformUserId=CHAINE))
    page = h.unescape(client.get("/app/connexions").text)
    assert "la délier, puis la relier" in page and "annule les publications programmées" in page
    assert page.count("/supprimer") >= 1 and BADGE_POUR_PUBLIER in page                     # pas de badge vert
    assert "YouTube</b> — publication" in page                                             # ni « source de tes vidéos »
    # 2. Une seconde chaîne, reliée et nommée : prouvée. Les DEUX liaisons sont listées, chacune avec son « Délier ».
    _liaison(client, faux, lambda: faux.relier(acc, "youtube", "yt-b", platformUserId=AUTRE), accountId="yt-b")
    page = h.unescape(client.get("/app/connexions").text)
    with db.session() as s:
        liaisons = {c.external_id: c.id for c in s.query(Connection).filter_by(account_id=acc, provider="youtube")}
        assert [propriete.motif_sans_preuve(s, None, s.get(Connection, liaisons[i])) for i in ("yt-a", "yt-b")] == \
            ["a_relier", ""]
    assert all(f'/app/connexions/{ident}/supprimer' in page for ident in liaisons.values())
    assert "YT-A" in page and "YT-B" in page and "source de tes vidéos et publication" in page
    assert f'href="https://www.youtube.com/channel/{AUTRE}"' in client.get("/app").text       # le tableau de bord : la prouvée
    # 3. Chaîne ajoutée par l'équipe : ses vidéos s'importent déjà, la liaison sert à publier — rien à refaire.
    with db.session() as s:
        s.delete(s.get(Connection, liaisons["yt-b"]))
        beta.declare_channels(s, acc, [], [CHAINE])
    page = h.unescape(client.get("/app/connexions").text)
    assert "s'importent déjà" in page and "la délier, puis la relier" not in page
    tableau = h.unescape(client.get("/app").text)
    assert "déclarée" in tableau and "Tu peux aussi la relier toi-même" not in tableau      # elle est déjà reliée


def test_relier_youtube_par_le_seul_service_ne_promet_pas_l_import(client, faux):  # noqa: F811
    """Relecture du 16/11/2026 : le bouton « Relier ma chaîne YouTube » du tableau de bord promettait « importe tes
    vidéos et tes lives » alors que la preuve dépend de ce que le service donne de la chaîne."""
    import html as h
    _espace_ouvert(client)
    page = h.unescape(client.get("/app").text)
    assert "Relier ma chaîne YouTube" in page and "si la liaison permet de vérifier qu'elle est à toi" in page
    assert "importe tes vidéos et tes lives, puis publie" not in page
