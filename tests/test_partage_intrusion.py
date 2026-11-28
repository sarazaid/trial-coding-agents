"""Partage : essais d'intrusion. Un visiteur sans session, un membre d'un autre espace, un fichier piégé.

Les premiers tests ont d'abord échoué : chacun décrit un trou réel, corrigé depuis. Le dernier verrouille les
attaques restées sans succès (pour qu'elles le restent).
"""
import dataclasses
import html
import logging
import re
import shutil
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.test_partage import (  # noqa: F401 — `_sans_limite_de_debit` est une fixture automatique
    VIDEO,
    _admin,
    _creer_lien,
    _espace,
    _lien,
    _modifier,
    _mp4,
    _sans_limite_de_debit,
    _short,
    _visiteur,
)

NAVIGATEUR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0"}


# ---------------------------------------------------------------- trous corrigés

def test_le_compteur_de_vues_ne_se_gonfle_pas_en_boucle(client):
    """Recharger la page en boucle ajoutait une vue par demande (60 par minute et par adresse)."""
    from voilaclip.web import partage as web

    espace = _espace(client, "Jérémy")
    source, a = _short(espace, "Short A")
    _, b = _short(espace, "Short B", source_id=source)
    jeton = _creer_lien(client, [a, b])
    visiteur = _visiteur(client)
    for _ in range(25):
        assert visiteur.get(f"/p/{jeton}", headers=NAVIGATEUR).status_code == 200
    # Passer d'un short à l'autre n'est pas une vue de plus, même pour un navigateur qui tait d'où il vient.
    assert visiteur.get(f"/p/{jeton}?v={a}", headers=NAVIGATEUR).status_code == 200
    assert visiteur.get(f"/p/{jeton}?v={b}", headers=NAVIGATEUR).status_code == 200
    assert _lien(jeton).views == 1
    # Une autre personne, un autre lien : chacun compte.
    ailleurs = TestClient(client.app, base_url="http://testserver", client=("203.0.113.7", 50000))
    assert ailleurs.get(f"/p/{jeton}", headers=NAVIGATEUR).status_code == 200
    assert _lien(jeton).views == 2
    second = _creer_lien(client, [a])
    visiteur.get(f"/p/{second}", headers=NAVIGATEUR)
    assert _lien(second).views == 1 and _lien(jeton).views == 2
    # La même personne qui revient plus tard compte de nouveau ; rien n'est gardé au-delà, et la mémoire est bornée.
    web.VUES.vider()
    visiteur.get(f"/p/{jeton}", headers=NAVIGATEUR)
    assert _lien(jeton).views == 3
    petite = web.Vues(fenetre=60.0, taille=3)
    assert [petite.nouvelle(str(i)) for i in range(10)] == [True] * 10 and len(petite) == 3
    assert petite.nouvelle("9") is False and petite.nouvelle("0") is True      # la plus ancienne a été oubliée


def test_l_adresse_secrete_ne_suit_pas_le_visiteur_sur_le_site(client):
    """« Referrer-Policy: same-origin » donnait l'adresse complète, donc le jeton, à toute page de notre site
    ouverte depuis la page partagée : le formulaire de contact joint `document.referrer` à la demande
    (static/js/site.js), qui est gardée en base et transmise ; le script de mesure lit le même référent."""
    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Le clutch")
    jeton = _creer_lien(client, [short], telechargement="1")
    visiteur = _visiteur(client)
    page = visiteur.get(f"/p/{jeton}")
    assert page.status_code == 200 and re.search(r'href="[^"]*/contact"', page.text)   # la page mène au formulaire
    for chemin in (f"/p/{jeton}", f"/p/{jeton}/video", f"/p/{jeton}/video?dl=1", f"/p/{jeton}/miniature"):
        r = visiteur.get(chemin)
        # « strict-origin » : jamais le chemin, même vers notre propre site ; l'origine suffit aux formulaires.
        assert r.status_code == 200 and r.headers["referrer-policy"] == "strict-origin", chemin


def test_une_erreur_sous_p_ne_charge_jamais_la_mesure(client, monkeypatch):
    """Un lien vivant peut répondre 404 : short en cours de remontage, ou adresse collée avec la ponctuation
    qui la suivait. La page d'erreur commune chargeait la mesure d'audience, qui envoie l'adresse de la page —
    donc le jeton, encore valable — à l'hôte de mesure."""
    from voilaclip import config
    from voilaclip.models import Short

    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings,
                                                                openpanel_client_id="client-de-test",
                                                                openpanel_api_url="https://mesure.example"))
    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Le clutch")
    jeton = _creer_lien(client, [short])
    visiteur = _visiteur(client)
    # Témoin : la mesure est bien proposée sur une page publique ordinaire (une page d'erreur n'en porte jamais).
    assert 'id="cookie"' in visiteur.get("/").text and 'id="cookie"' not in visiteur.get("/introuvable").text

    def sans_mesure(chemin: str) -> None:
        r = visiteur.get(chemin, follow_redirects=False)
        assert r.status_code == 404, (chemin, r.status_code)
        assert 'id="cookie"' not in r.text and "mesure.example" not in r.text, chemin
        assert "mesure.example" not in r.headers["content-security-policy"], chemin
        assert r.headers["referrer-policy"] == "strict-origin" and "noindex" in r.headers["x-robots-tag"], chemin
        assert r.headers["cache-control"] == "private, no-store" and jeton not in r.text, chemin

    for chemin in (f"/p/{jeton})", f"/p/{jeton}.", f"/p/{jeton}%22", f"/p/{jeton}/", f"/p/{jeton}/autre/chose",
                   f"/p/{jeton}/video/x/y", f"/p/{jeton}/miniature/", f"/p/{jeton}?v=inconnu"):
        sans_mesure(chemin)
    _modifier(Short, short, status="rendering")
    sans_mesure(f"/p/{jeton}")
    _modifier(Short, short, status="ready")
    assert visiteur.get(f"/p/{jeton}").status_code == 200


def test_le_journal_d_acces_ne_garde_pas_le_jeton(client):
    """Le serveur écrit chaque adresse demandée dans son journal : le jeton y était en clair, alors que la base
    n'en garde que le haché. Vrai serveur (uvicorn), vraies demandes, lignes lues à la sortie du journal."""
    import httpx
    import uvicorn

    espace = _espace(client, "Jérémy")
    _, short = _short(espace, "Le clutch")
    jeton = _creer_lien(client, [short], telechargement="1")
    prise = socket.socket()
    prise.bind(("127.0.0.1", 0))
    port = prise.getsockname()[1]
    prise.close()
    serveur = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=port, log_level="info",
                                            lifespan="off"))
    lignes: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lignes.append(self.format(record))

    journal, capture = logging.getLogger("uvicorn.access"), Capture()
    journal.addHandler(capture)
    fil = threading.Thread(target=serveur.run, daemon=True)
    fil.start()
    try:
        limite = time.monotonic() + 15
        while not serveur.started and time.monotonic() < limite:
            time.sleep(0.05)
        assert serveur.started, "le serveur d'essai n'a pas démarré"
        codes = [httpx.get(f"http://127.0.0.1:{port}{chemin}", headers={"Host": "testserver"}).status_code
                 for chemin in (f"/p/{jeton}", f"/p/{jeton}/video?dl=1", f"/p/{jeton}/miniature/{short}",
                                f"/p/{jeton})", "/sante")]
    finally:
        serveur.should_exit = True
        fil.join(15)
        journal.removeHandler(capture)
    assert codes == [200, 200, 200, 404, 200], codes
    assert len(lignes) == 5 and all("/p/" in ligne for ligne in lignes[:4]), lignes
    assert not [ligne.replace(jeton, "<LE JETON>") for ligne in lignes if jeton in ligne or jeton[:16] in ligne]
    # Le reste de la ligne reste lisible : nature du fichier, short, code de réponse.
    assert "/video?dl=1" in lignes[1] and f"/miniature/{short}" in lignes[2] and "404" in lignes[3]
    assert "/sante" in lignes[4]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent : pas de vrai MP4 à importer")
def test_import_sans_taille_annoncee_refuse_et_nom_piege(client, monkeypatch, tmp_path):
    """La borne de 500 Mo se lisait dans Content-Length ; un envoi par morceaux (sans taille annoncée) était
    écrit en entier dans le dossier temporaire avant tout contrôle."""
    from voilaclip import db, storage
    from voilaclip.models import Source

    entetes = _admin(monkeypatch)
    espace = _espace(client, "Jérémy")
    visiteur = _visiteur(client)
    fichier = tmp_path / "s.mp4"
    _mp4(fichier)
    video = fichier.read_bytes()

    def corps():
        for nom, valeur in (("compte", espace), ("titre", "Sans taille annoncée")):
            yield f'--limite\r\nContent-Disposition: form-data; name="{nom}"\r\n\r\n{valeur}\r\n'.encode()
        yield (b'--limite\r\nContent-Disposition: form-data; name="fichier"; filename="s.mp4"\r\n'
               b"Content-Type: video/mp4\r\n\r\n")
        yield video
        yield b"\r\n--limite--\r\n"

    r = visiteur.post("/api/admin/shorts/importer", content=corps(),
                      headers={**entetes, "Content-Type": "multipart/form-data; boundary=limite"})
    assert "content-length" not in r.request.headers
    assert r.status_code == 411, (r.status_code, r.text)
    with db.session() as s:
        assert s.scalar(select(Source.id)) is None
    assert not (storage.root() / "comptes" / espace).exists()

    # Nom de fichier piégé : il n'est qu'un texte (échappé), jamais un chemin.
    piege = "..\\..\\../../<svg onload=alert(1)>.mp4"
    r = visiteur.post("/api/admin/shorts/importer", data={"compte": espace, "titre": "Nom piégé"},
                      files={"fichier": (piege, video, "video/mp4")}, headers=entetes)
    assert r.status_code == 200, r.text
    recu = r.json()
    fichiers = sorted(p.relative_to(storage.root()).as_posix() for p in storage.root().rglob("*") if p.is_file())
    attendu = f"comptes/{espace}/{recu['source']}/shorts/{recu['short']}"
    assert fichiers and all(chemin.startswith(attendu) for chemin in fichiers), fichiers
    assert "<svg onload" not in client.get(f"/app/sources/{recu['source']}").text


# ---------------------------------------------------------------- attaques sans succès (verrouillées)

def test_attaques_sans_succes(client):
    from voilaclip import db, storage
    from voilaclip.models import Account, Short, User
    from voilaclip.models_partage import ShortOpinion

    autre = _espace(client, "Voisin")
    source_voisin, _short_voisin = _short(autre, "Short du voisin")
    espace = _espace(client, "Jérémy")
    source, a = _short(espace, "Short A")
    _, b = _short(espace, "Short B", source_id=source)
    seul = _creer_lien(client, [a], telechargement="1")
    visiteur = _visiteur(client)
    video = f"/p/{seul}/video"

    # Range hors bornes ou malformé : refus net ; plages répétées : jamais plus que le fichier.
    taille = len(VIDEO)
    hors = visiteur.get(video, headers={"Range": f"bytes={taille}-"})
    assert hors.status_code == 416 and not hors.content
    assert visiteur.get(video, headers={"Range": "bytes=0-" + "9" * 400}).content == VIDEO
    assert visiteur.get(video, headers={"Range": f"bytes={taille - 1}-{taille + 500}"}).content == VIDEO[-1:]
    for plage in ("bytes=5-2", "octets=0-1", "bytes=abc", "bytes=--1"):
        r = visiteur.get(video, headers={"Range": plage})
        assert r.status_code in (400, 416) and len(r.content) < 200, plage
    for plage in ("bytes=" + ",".join(["0-"] * 500), "bytes=" + "0-1," * 3000 + "0-"):
        assert len(visiteur.get(video, headers={"Range": plage}).content) <= taille, plage[:20]

    # Dossier des shorts remplacé par un lien symbolique vers celui d'un autre espace : rien n'est servi.
    dossier = storage.source_dir(espace, source) / "shorts"
    chez_le_voisin = storage.source_dir(autre, source_voisin) / "shorts"
    (chez_le_voisin / f"{a}.mp4").write_bytes(b"SECRET DU VOISIN")
    (chez_le_voisin / f"{a}-miniature-0-v.jpg").write_bytes(b"SECRET DU VOISIN")
    dossier.rename(dossier.with_name("shorts.vrai"))
    dossier.symlink_to(chez_le_voisin, target_is_directory=True)
    for chemin in (video, f"{video}/{a}", f"/p/{seul}/miniature", f"{video}?dl=1"):
        r = visiteur.get(chemin)
        assert r.status_code == 404 and b"SECRET" not in r.content, chemin
    dossier.unlink()
    dossier.with_name("shorts.vrai").rename(dossier)
    assert visiteur.get(video).content == VIDEO

    # Tout ce qu'une personne a saisi sort échappé sur la page publique (un short, puis une sélection).
    piege = '"><script>alert(1)</script><img src=x onerror=alert(2)>'
    _modifier(Short, a, title=piege, hook=piege[:120], description=piege, hashtags=[piege, "#ok"])
    _modifier(Account, espace, name=piege, settings={"streamer_name": piege})
    selection = _creer_lien(client, [a, b], nom=piege)
    for adresse in (f"/p/{seul}", f"/p/{selection}", f"/p/{selection}?v={a}"):
        page = visiteur.get(adresse).text
        assert "&lt;script&gt;alert(1)" in page, adresse
        assert "<script>alert" not in page and "<img src=x" not in page and '""><' not in page, adresse
        assert page.count("onerror=") == page.count("&lt;img src=x onerror=") > 0, adresse
    assert piege in html.unescape(client.get("/app/partages").text)
    assert "<script>alert" not in client.get("/app/partages").text

    # Avis en double : la base elle-même le refuse (deux clics partis ensemble).
    client.post(f"/app/shorts/{b}/avis", data={"valeur": "haut"})
    with pytest.raises(IntegrityError), db.session() as s:
        moi = s.scalar(select(User).where(User.name == "Jérémy"))
        s.add(ShortOpinion(account_id=espace, short_id=b, user_id=moi.id, value=-1))
        s.flush()
    with db.session() as s:
        assert [o.value for o in s.scalars(select(ShortOpinion).where(ShortOpinion.short_id == b))] == [1]

    # « suite » d'un formulaire : jamais une redirection hors du site.
    lien = _lien(seul).id
    for suite in ("//evil.example", "/\\evil.example", "https://evil.example/", "/app/x\r\nSet-Cookie: a=b",
                  "javascript:alert(1)"):
        for r in (client.post("/app/partages", data={"short": [], "suite": suite}, follow_redirects=False),
                  client.post(f"/app/partages/{lien}/revoquer", data={"suite": suite}, follow_redirects=False)):
            assert r.status_code == 303 and r.headers["location"] == "/app/partages", suite
