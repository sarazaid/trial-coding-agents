"""Récupération par parties d'une VOD Twitch (voilaclip/integrations/download.py).

Constat du 15/11/2026 sur les 38 VOD du premier utilisateur : 5 étaient irrécupérables (« Initialization
fragment found after media fragments »), et ffmpeg lancé naïvement rendait SANS erreur des fichiers tronqués
(tout ce qui suit le changement de segment d'initialisation perdu ; 10 minutes d'un live de 3 heures après
quelques segments vides ; qualité « source » vide à 94 % quand la 720p était entière). Chaque piège a son test.
Aucun réseau ici : yt-dlp, ffmpeg et httpx sont joués."""
import json
from pathlib import Path

import pytest

LISTE = """#EXTM3U
#EXT-X-VERSION:6
#EXT-X-TARGETDURATION:13
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-TWITCH-TOTAL-SECS:46.900
#EXT-X-MAP:URI="init-0.mp4"
#EXT-X-PROGRAM-DATE-TIME:2026-09-29T19:09:38.951Z
#EXTINF:10.000,
0.mp4
#EXTINF:10.000,
1.mp4
#EXTINF:10.000,
2.mp4
#EXT-X-DISCONTINUITY
#EXT-X-MAP:URI="init-1.mp4"
#EXTINF:12.201,
3.mp4
#EXTINF:4.701,
https://autre.example/chemin/4.mp4
#EXT-X-ENDLIST
"""
ADRESSE = "https://cdn.example/vod/chunked/index-dvr.m3u8"
BASE = "https://cdn.example/vod/chunked/"
ADRESSE_720 = "https://cdn.example/vod/720p30/index-dvr.m3u8"
BASE_720 = "https://cdn.example/vod/720p30/"
SOURCE = {"nom": "1080p", "hauteur": 1080, "adresse": ADRESSE}
MOYENNE = {"nom": "720p", "hauteur": 720, "adresse": ADRESSE_720}


def test_la_liste_se_decoupe_en_une_partie_par_segment_d_initialisation():
    from voilaclip.integrations import download
    parties = download.parties_de(LISTE, ADRESSE)
    assert [(p.init, len(p.segments), round(p.duree, 3)) for p in parties] == [
        (BASE + "init-0.mp4", 3, 30.0), (BASE + "init-1.mp4", 2, 16.902)]
    assert parties[1].segments == [(BASE + "3.mp4", 12.201), ("https://autre.example/chemin/4.mp4", 4.701)]   # relatives et absolues
    # la liste locale d'une partie : adresses absolues, son seul segment d'initialisation, aucune discontinuité
    locale = download.liste_locale(parties[1])
    assert f'#EXT-X-MAP:URI="{BASE}init-1.mp4"' in locale and "init-0" not in locale and "DISCONTINUITY" not in locale
    assert locale.count("#EXTINF:") == 2 and locale.strip().endswith("#EXT-X-ENDLIST") and "#EXTINF:12.201,\n" + BASE + "3.mp4" in locale
    # segments MPEG-TS, sans segment d'initialisation : une seule partie
    ts = download.parties_de("#EXTM3U\n#EXTINF:10.0,\n0.ts\n#EXTINF:8.5,\n1.ts\n#EXT-X-ENDLIST\n", ADRESSE)
    assert [(p.init, [a for a, _ in p.segments]) for p in ts] == [(None, [BASE + "0.ts", BASE + "1.ts"])]
    assert "#EXT-X-MAP" not in download.liste_locale(ts[0])
    assert download.parties_de("#EXTM3U\n#EXT-X-ENDLIST\n", ADRESSE) == []


def test_une_discontinuite_sans_nouveau_segment_d_initialisation_ouvre_aussi_une_partie():
    """Les horodatages peuvent repartir après une discontinuité : chaque partie doit rester continue."""
    from voilaclip.integrations import download
    texte = ('#EXTM3U\n#EXT-X-DISCONTINUITY-SEQUENCE:0\n#EXT-X-MAP:URI="init-0.mp4"\n#EXTINF:10.0,\n0.mp4\n'
             "#EXT-X-DISCONTINUITY\n#EXTINF:9.0,\n1.mp4\n#EXTINF:8.0,\n2.mp4\n#EXT-X-ENDLIST\n")
    parties = download.parties_de(texte, ADRESSE)
    assert [(p.init, [a.rsplit("/", 1)[1] for a, _ in p.segments]) for p in parties] == [
        (BASE + "init-0.mp4", ["0.mp4"]), (BASE + "init-0.mp4", ["1.mp4", "2.mp4"])]
    sans_init = download.parties_de("#EXTM3U\n#EXTINF:10.0,\n0.ts\n#EXT-X-DISCONTINUITY\n#EXTINF:9.0,\n1.ts\n", ADRESSE)
    assert [(p.init, len(p.segments)) for p in sans_init] == [(None, 1), (None, 1)]


@pytest.mark.parametrize("ligne", ['#EXT-X-KEY:METHOD=AES-128,URI="cle"', "#EXT-X-BYTERANGE:1000@0",
                                   '#EXT-X-MAP:URI="init.mp4",BYTERANGE="720@0"'])
def test_ce_qu_on_ne_sait_pas_assembler_est_refuse(ligne):
    from voilaclip.integrations import download
    with pytest.raises(download.DownloadError):
        download.parties_de(f"#EXTM3U\n{ligne}\n#EXTINF:10.0,\n0.mp4\n", ADRESSE)
    assert download.parties_de('#EXTM3U\n#EXT-X-KEY:METHOD=NONE\n#EXTINF:10.0,\n0.ts\n', ADRESSE)       # « aucune clé » passe


def test_le_plafond_de_ffmpeg_est_leve_avant_de_redemander_un_segment(monkeypatch):
    from voilaclip.integrations import download
    monkeypatch.setattr(download, "_aide_hls", lambda: "  -max_reload <int>\n  -seg_max_retry <int>\n")
    assert download._options_hls(1057) == ["-max_reload", "5228", "-seg_max_retry", "2"]
    # un ffmpeg qui ne sait pas lever le plafond : surtout pas de `seg_max_retry` seul (il coupe la suite)
    monkeypatch.setattr(download, "_aide_hls", lambda: "  -seg_max_retry <int>\n")
    assert download._options_hls(1057) == []
    monkeypatch.setattr(download, "_aide_hls", lambda: "  -max_reload <int>\n")
    assert download._options_hls(10) == ["-max_reload", "1040"]


def test_les_qualites_lues_dans_la_fiche_de_la_video(monkeypatch):
    import subprocess

    from voilaclip.integrations import download
    fiche = {"formats": [
        {"format_id": "sb0", "protocol": "mhtml", "vcodec": "none", "url": "https://x/sb"},
        {"format_id": "Audio_Only", "protocol": "m3u8", "vcodec": "none", "acodec": "mp4a.40.2", "url": "https://x/a"},
        {"format_id": "360p", "protocol": "m3u8", "vcodec": "avc1", "acodec": "mp4a.40.2", "height": 360, "tbr": 477, "url": "https://x/360"},
        {"format_id": "1440p", "protocol": "m3u8", "vcodec": "hev1", "acodec": "mp4a.40.2", "height": 1440, "tbr": 9000, "url": "https://x/1440"},
        {"format_id": "1080p", "protocol": "m3u8_native", "vcodec": "avc1", "acodec": "mp4a.40.2", "height": 1080, "tbr": 4330, "url": "https://x/1080"},
        {"format_id": "720p", "protocol": "m3u8", "vcodec": "avc1", "acodec": "mp4a.40.2", "height": 720, "tbr": 2140, "url": "https://x/720"},
        {"format_id": "dash", "protocol": "https", "vcodec": "avc1", "acodec": "none", "height": 1080, "url": "https://x/dash"}]}

    class Rendu:
        returncode, stdout = 0, ("WARNING: bruit\n" + json.dumps(fiche)).encode()
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: Rendu())
    assert download._rendus("https://www.twitch.tv/videos/1", 1080) == [                     # la meilleure d'abord, sous le plafond
        {"nom": "1080p", "hauteur": 1080, "adresse": "https://x/1080"},
        {"nom": "720p", "hauteur": 720, "adresse": "https://x/720"},
        {"nom": "360p", "hauteur": 360, "adresse": "https://x/360"}]
    Rendu.returncode = 1
    with pytest.raises(download.DownloadError, match="qualités"):
        download._rendus("https://www.twitch.tv/videos/1", 1080)


class _Faux:
    """yt-dlp qui refuse la liste, puis ffmpeg qui écrit ses sorties : tout ce que `fetch` lance."""

    def __init__(self, monkeypatch, tmp_path, *, rendus=(SOURCE,), sautes=None, vides=(), durees=None, assemblee=None,
                 yt_dlp=None):
        from voilaclip.integrations import download
        self.download, self.appels, self.listes, self.avancement = download, [], {}, []
        self.sautes, self.vides = sautes or {}, set(vides)
        self.durees = {"partie-0.ts": 30.0, "partie-1.ts": 16.9, **(durees or {})}
        self.assemblee, self.interroges, self.ordre = assemblee, [], ""
        self.out = tmp_path / "comptes" / "a" / "v" / "source.mp4"
        self.out.parent.mkdir(parents=True)
        monkeypatch.setattr(download, "_yt_dlp", yt_dlp or self.yt_dlp)
        monkeypatch.setattr(download, "_rendus", lambda url, max_height: list(rendus))
        monkeypatch.setattr(download, "_lire", lambda adresse: LISTE)
        monkeypatch.setattr(download, "_ffmpeg", self.ffmpeg)
        monkeypatch.setattr(download, "_vides", self.segments_vides)
        monkeypatch.setattr(download, "_duree", self.duree)
        monkeypatch.setattr(download, "_aide_hls", lambda: "-max_reload -seg_max_retry")

    def segments_vides(self, adresses):
        self.interroges.append(list(adresses))
        return {a for a in adresses if a in self.vides}

    def duree(self, fichier):
        if fichier.name == "source.mp4":
            return self.assemblee if self.assemblee is not None else sum(
                self.durees[f"partie-{i}.ts"] for i in (0, 1) if f"partie-{i}" in self.ordre)
        return self.durees[fichier.name]

    def yt_dlp(self, cmd, progress=None):
        self.appels.append("yt-dlp")
        self.out.write_bytes(b"")                                         # ce que yt-dlp laisse derrière lui
        self.out.with_name("source.mp4.ytdl").write_text("{}")
        return 1, ["[hlsnative] Total fragments: 5", "ERROR: " + self.download.INIT_EN_COURS + ", unable to download"]

    def ffmpeg(self, args, suivi=None):
        sortie = Path(args[-1])
        entree = Path(args[args.index("-i") + 1])
        if entree.suffix == ".m3u8":
            i = int(entree.stem.split("-")[1])
            self.appels.append(f"partie {i}")
            self.listes[i] = entree.read_text(encoding="utf-8")
            assert args[args.index("-c") + 1] == "copy" and "mpegts" in args
            assert args.index("-max_reload") < args.index("-seg_max_retry") < args.index("-i")      # jamais l'un sans l'autre
            if suivi:
                suivi(5.0)
            sortie.write_bytes(b"ts" * 10)
            return [], self.sautes.get(i, [])
        self.appels.append("assemblage")
        self.ordre = entree.read_text(encoding="utf-8")
        assert args[:4] == ["-f", "concat", "-safe", "0"]
        sortie.write_bytes(b"mp4" * 100)
        return [], []


def test_une_liste_refusee_par_yt_dlp_est_recuperee_par_parties(monkeypatch, tmp_path):
    faux = _Faux(monkeypatch, tmp_path)
    rendu = faux.download.fetch("https://www.twitch.tv/videos/1", faux.out, progress=faux.avancement.append)
    assert rendu == faux.out and faux.out.read_bytes() == b"mp4" * 100
    assert faux.appels == ["yt-dlp", "partie 0", "partie 1", "assemblage"]
    assert faux.ordre == "file 'partie-0.ts'\nfile 'partie-1.ts'\n"
    assert "init-0.mp4" in faux.listes[0] and "init-1.mp4" in faux.listes[1] and faux.listes[0].count("#EXTINF") == 3
    # l'avancement suit les durées annoncées (5 s sur 46,9 ; puis 30 + 5 s), et finit à 1 ; rien ne traîne
    assert faux.avancement == [pytest.approx(5 / 46.902 * 0.95), pytest.approx(35 / 46.902 * 0.95), 1.0]
    assert sorted(p.name for p in faux.out.parent.iterdir()) == ["source.mp4"]
    assert len(faux.interroges) == 1 and len(faux.interroges[0]) == 5     # chaque segment interrogé une fois, avant de récupérer


def test_une_autre_erreur_de_yt_dlp_reste_une_erreur(monkeypatch, tmp_path):
    from voilaclip.integrations import download
    out = tmp_path / "source.mp4"
    monkeypatch.setattr(download, "_yt_dlp", lambda cmd, progress=None: (1, ["ERROR: This video is only available to subscribers"]))
    monkeypatch.setattr(download, "_fetch_par_parties", lambda *a, **k: pytest.fail("pas de récupération par parties ici"))
    with pytest.raises(download.DownloadError, match="only available to subscribers"):
        download.fetch("https://www.twitch.tv/videos/1", out)


def test_les_segments_vides_sont_ecartes_avant_la_recuperation(monkeypatch, tmp_path):
    """L'encodeur n'envoyait plus rien : Twitch garde des segments de 0 octet. ffmpeg ne les voit jamais."""
    faux = _Faux(monkeypatch, tmp_path, vides={BASE + "1.mp4", BASE + "2.mp4"}, durees={"partie-0.ts": 10.0})
    faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert faux.listes[0].count("#EXTINF") == 1 and "1.mp4" not in faux.listes[0] and "2.mp4" not in faux.listes[0]
    assert faux.appels[-1] == "assemblage" and faux.out.exists()
    # une partie entièrement vide disparaît, la suite est gardée
    faux = _Faux(monkeypatch, tmp_path / "bis", vides={BASE + "3.mp4", "https://autre.example/chemin/4.mp4"})
    faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert faux.appels == ["yt-dlp", "partie 0", "assemblage"] and faux.ordre == "file 'partie-0.ts'\n"


def test_un_segment_saute_par_ffmpeg_est_une_panne(monkeypatch, tmp_path):
    """Les segments vides étant écartés, un segment sauté est une panne de réseau : la vidéo aurait un trou."""
    faux = _Faux(monkeypatch, tmp_path, sautes={0: [1]})
    with pytest.raises(faux.download.DownloadError, match="segment 1 de la partie 1 illisible"):
        faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert "assemblage" not in faux.appels and list(faux.out.parent.iterdir()) == []


def test_une_partie_tronquee_sans_erreur_de_ffmpeg_est_refusee(monkeypatch, tmp_path):
    """Le cas du 15/11 : ffmpeg sort avec le code 0 et un fichier court."""
    faux = _Faux(monkeypatch, tmp_path, durees={"partie-0.ts": 10.0})                 # 10 s récupérées sur 30 annoncées
    with pytest.raises(faux.download.DownloadError, match=r"partie 1 incomplète \(10 s récupérées sur 30 s annoncées\)"):
        faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert "assemblage" not in faux.appels and list(faux.out.parent.iterdir()) == []
    # du son livré en retard dans la partie suivante (plus long qu'annoncé) n'est pas un défaut
    faux = _Faux(monkeypatch, tmp_path / "bis", durees={"partie-1.ts": 46.3})
    faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert faux.out.exists()


def test_un_assemblage_plus_court_que_ses_parties_est_refuse(monkeypatch, tmp_path):
    faux = _Faux(monkeypatch, tmp_path, assemblee=20.0)                   # 46,9 s de parties, 20 s assemblées
    with pytest.raises(faux.download.DownloadError, match="assemblage incomplet"):
        faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert list(faux.out.parent.iterdir()) == []


def test_la_qualite_source_presque_vide_laisse_la_place_a_la_suivante(monkeypatch, tmp_path):
    """Un live dont la qualité source était vide à 94 % chez Twitch, quand la 720p était entière."""
    vides_source = {BASE + "1.mp4", BASE + "2.mp4", BASE + "3.mp4"}                     # 32 s vides sur 47
    faux = _Faux(monkeypatch, tmp_path, rendus=(SOURCE, MOYENNE), vides=vides_source)
    monkeypatch.setattr(faux.download, "VIDE_ADMIS", 5.0)
    faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert BASE_720 + "0.mp4" in faux.listes[0] and BASE + "0.mp4" not in faux.listes[0]      # la 720p est récupérée
    assert faux.listes[0].count("#EXTINF") == 3 and len(faux.interroges) == 2
    # aucune qualité entière : celle qui garde le plus de vidéo (ici la 720p, 37 s contre 15 s)
    faux = _Faux(monkeypatch, tmp_path / "bis", rendus=(SOURCE, MOYENNE), vides=vides_source | {BASE_720 + "1.mp4"},
                 durees={"partie-0.ts": 20.0})
    monkeypatch.setattr(faux.download, "VIDE_ADMIS", 5.0)
    faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert BASE_720 + "0.mp4" in faux.listes[0] and BASE_720 + "1.mp4" not in faux.listes[0]
    # quelques segments vides seulement : la qualité source reste la bonne
    faux = _Faux(monkeypatch, tmp_path / "ter", rendus=(SOURCE, MOYENNE), vides={BASE + "2.mp4"}, durees={"partie-0.ts": 20.0})
    monkeypatch.setattr(faux.download, "VIDE_ADMIS", 60.0)                # le réglage d'origine
    faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)
    assert BASE + "0.mp4" in faux.listes[0] and len(faux.interroges) == 1
    # aucune qualité lisible du tout
    faux = _Faux(monkeypatch, tmp_path / "quater", rendus=())
    with pytest.raises(faux.download.DownloadError, match="aucune qualité lisible"):
        faux.download.fetch("https://www.twitch.tv/videos/1", faux.out)


@pytest.mark.parametrize(("url", "annoncee", "recuperee", "par_parties"), [
    ("https://www.twitch.tv/videos/1", 11048.0, 644.0, True),        # 10 minutes d'un live de 3 heures
    ("https://www.twitch.tv/videos/1", 11048.0, 10500.0, False),     # à 5 % près : rien à redire
    ("https://www.twitch.tv/videos/1", 0.0, 644.0, False),           # durée annoncée inconnue
    ("https://www.youtube.com/watch?v=aaaaaaaaaaa", 11048.0, 644.0, False),
])
def test_une_vod_recuperee_trop_courte_repasse_par_la_recuperation_par_parties(monkeypatch, tmp_path, url, annoncee,
                                                                                recuperee, par_parties):
    from voilaclip.integrations import download
    out = tmp_path / "source.mp4"

    def reussi(cmd, progress=None):
        out.write_bytes(b"mp4")
        return 0, ["[download] 100%"]
    appels = []
    monkeypatch.setattr(download, "_yt_dlp", reussi)
    monkeypatch.setattr(download, "_duree", lambda fichier: recuperee)
    monkeypatch.setattr(download, "_fetch_par_parties", lambda u, o, h, p: (appels.append(u), o)[1])
    assert download.fetch(url, out, duree_annoncee=annoncee) == out
    assert appels == ([url] if par_parties else [])


def test_le_journal_de_ffmpeg_donne_tous_les_segments_sautes(monkeypatch):
    """Le vrai `_ffmpeg`, sur un faux processus : avancement lu, segments sautés relevés même noyés dans le journal."""
    import subprocess

    from voilaclip.integrations import download
    lignes = ["frame=10", "out_time_us=2500000", "progress=continue"]
    lignes += ["[https @ 0x1] HTTP error 416 Requested Range Not Satisfiable", "[hls @ 0x2] Failed to open segment 134 of playlist 0"] * 60
    lignes += ["[hls @ 0x2] Segment 134 of playlist 0 failed too many times, skipping",
               "[hls @ 0x2] Failed to open segment 135 of playlist 0",
               "[hls @ 0x2] Segment 135 of playlist 0 failed too many times, skipping",
               "[hls @ 0x2] Failed to open segment 140 of playlist 0",      # raté une fois, puis lu : pas un saut
               "out_time_ms=9000000", "progress=end"]

    class Processus:
        def __init__(self, code):
            self.stdout, self.returncode = [(x + "\n").encode() for x in lignes], code

        def wait(self):
            return self.returncode

    vus = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: Processus(0))
    journal, sautes = download._ffmpeg(["-i", "x.m3u8", "x.ts"], suivi=vus.append)
    assert sautes == [134, 135] and vus == [2.5, 9.0] and len(journal) <= 40
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: Processus(1))
    with pytest.raises(download.DownloadError, match="Failed to open segment 140"):
        download._ffmpeg(["-i", "x.m3u8", "x.ts"])
