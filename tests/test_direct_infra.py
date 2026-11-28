"""Machine « direct » : ce qui tourne autour de l'application (infra/direct/, deploy/), lot du 21/11/2026.

MediaMTX n'ouvre que ce qui sert (RTMP, RTMPS, SRT, API locale), sans lecteur, sans crochet, sans secret dans son
fichier ; il tourne en image épinglée, durcie ; le superviseur de la machine de calcul sert aussi la machine
« direct » sans rien changer pour la première ; le script de mise en production ne fait rien sans --appliquer.
Aucun appel au réseau : les scripts sont lus ou lancés avec de faux `docker`, `git` et `sleep`."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

RACINE = Path(__file__).resolve().parent.parent
DIRECT = RACINE / "infra" / "direct"
EMPREINTE = "sha256:c730bccdbc8739f8f0c13cefe9bea8b61926f599b88fa4d0d229baa91846c7bc"


def _conf(chemin: Path) -> dict:
    return yaml.safe_load(chemin.read_text(encoding="utf-8"))


@pytest.mark.parametrize("fichier", [DIRECT / "mediamtx.yml", RACINE / "deploy" / "mediamtx.yml"])
def test_mediamtx_n_ouvre_que_la_publication(fichier):
    conf = _conf(fichier)
    for coupe in ("rtsp", "hls", "webrtc", "moq", "playback", "metrics", "pprof"):
        assert conf[coupe] is False, coupe                       # MoQ est allumé par défaut en 1.21 : écrit « no »
    assert conf["rtmp"] is True and conf["srt"] is True and conf["api"] is True and conf["apiAddress"] == ":9997"
    assert conf["authMethod"] == "http" and conf["authHTTPExclude"] == [{"action": "api"}]
    defauts = conf["pathDefaults"]
    assert defauts["overridePublisher"] is False and defauts["record"] is True
    assert defauts["recordPath"] == "/data/live/%path/%Y-%m-%d_%H-%M-%S-%f" and defauts["recordFormat"] == "fmp4"
    assert defauts["recordSegmentDuration"] == "10s" and defauts["recordDeleteAfter"] == "24h"
    texte = fichier.read_text(encoding="utf-8")
    assert "runOn" not in texte and "wget" not in texte           # image minimale : aucun crochet
    assert "@" not in conf["authHTTPAddress"]                      # le secret vient de MTX_AUTHHTTPADDRESS


def test_la_reception_de_production_propose_rtmps():
    conf = _conf(DIRECT / "mediamtx.yml")
    assert conf["rtmpEncryption"] == "optional" and conf["rtmpsAddress"] == ":1936"
    assert conf["rtmpServerCert"] == "/certs/fullchain.pem" and conf["rtmpServerKey"] == "/certs/privkey.pem"


def test_le_lanceur_de_mediamtx_est_epingle_et_durci():
    lanceur = (DIRECT / "mtx-lancer.sh").read_text(encoding="utf-8")
    assert f"bluenviron/mediamtx@{EMPREINTE}" in lanceur and "RepoDigests" in lanceur
    for option in ("--read-only", "--cap-drop ALL", "--security-opt no-new-privileges", "--pids-limit",
                   "--memory", '--user "${MTX_UTILISATEUR:-10001:10001}"', "--env-file", "TZ=UTC",
                   "/etc/ssl/certs/ca-certificates.crt:ro", "max-size"):
        assert option in lanceur, option
    assert '-p "127.0.0.1:${MTX_PORT_API:-9997}:9997"' in lanceur      # l'API : jamais hors de la machine
    assert "--network host" not in lanceur                              # il ne voit pas le tunnel de la base
    assert "MTX_RTMPENCRYPTION=$chiffrement" in lanceur
    subprocess.run(["bash", "-n", str(DIRECT / "mtx-lancer.sh")], check=True)


def test_les_unites_attendent_le_volume_et_reglent_le_role():
    mtx = (DIRECT / "voilaclip-direct-mtx.service").read_text(encoding="utf-8")
    assert "Requires=docker.service srv-voilaclip-data.mount" in mtx
    service = (DIRECT / "voilaclip-direct.service").read_text(encoding="utf-8")
    for ligne in ("Environment=VOILACLIP_ROLE=direct", "Environment=VOILACLIP_NOM=voilaclip-direct",
                  "Environment=VOILACLIP_BUILD_ARGS=", "Environment=CALCUL_ENV=/etc/voilaclip/direct.env",
                  "ExecStart=/usr/local/bin/voilaclip-superviseur", "srv-voilaclip-data.mount"):
        assert ligne in service, ligne


def test_l_amorce_est_prudente():
    amorce = (DIRECT / "amorce.sh").read_text(encoding="utf-8")
    assert 'permitlisten="127.0.0.1:5432"' in amorce and "pam_succeed_if.so quiet user = tunnel" in amorce
    assert "StrictHostKeyChecking=yes" in amorce and "accept-new" not in amorce
    assert "nofail" in amorce and "LABEL=$ETIQUETTE" in amorce and "certbot" in amorce
    assert "porte déjà un système de fichiers" in amorce              # jamais un disque reformaté
    assert "cmp -s" in amorce
    subprocess.run(["bash", "-n", str(DIRECT / "amorce.sh")], check=True)
    subprocess.run(["bash", "-n", str(DIRECT / "certbot-deploy.sh")], check=True)
    crochet = (DIRECT / "certbot-deploy.sh").read_text(encoding="utf-8")
    assert "mv -f" in crochet and "640" in crochet and "MTX_RTMPENCRYPTION=no" in crochet


def test_le_compose_ne_partage_que_les_segments():
    compose = _conf(RACINE / "deploy" / "docker-compose.yml")
    mtx = compose["services"]["mediamtx"]
    assert mtx["image"] == f"bluenviron/mediamtx@{EMPREINTE}"
    assert mtx["volumes"] == ["./mediamtx.yml:/mediamtx.yml:ro", "live:/data/live"]
    assert mtx["read_only"] is True and mtx["cap_drop"] == ["ALL"] and mtx["user"] == "10001:10001"
    assert "MTX_AUTHHTTPADDRESS" in mtx["environment"] and "LIVE_HOOK_SECRET" not in mtx["environment"]
    assert "live:/data/live" in compose["services"]["web"]["volumes"]
    assert compose["services"]["web"]["environment"]["DIRECT"] == "local"


@pytest.fixture()
def superviseur(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash absent")
    faux = tmp_path / "bin"
    faux.mkdir()
    journal = tmp_path / "journal"
    (faux / "git").write_text(f"""#!/bin/sh
echo "git $*" >> {journal}
case "$*" in
  *cat-file*) exit 1 ;;
  *"rev-parse --short=12 HEAD"*) echo 1111111111111111 | cut -c1-12 ;;
  *"rev-parse HEAD"*) echo 1111111111111111 ;;
esac
exit 0
""")
    (faux / "docker").write_text(f"""#!/bin/sh
echo "docker $*" >> {journal}
case "$1" in
  image) [ "$2" = inspect ] && exit 1 ;;
  run) exit 75 ;;
esac
exit 0
""")
    (faux / "sleep").write_text(f'#!/bin/sh\necho "sleep $1" >> {journal}\n')
    (faux / "chown").write_text("#!/bin/sh\nexit 0\n")
    for f in faux.iterdir():
        f.chmod(0o755)
    depot = tmp_path / "depot"
    (depot / "infra" / "calcul").mkdir(parents=True)
    shutil.copy(RACINE / "infra" / "calcul" / "superviseur.sh", depot / "infra" / "calcul" / "superviseur.sh")
    installe = tmp_path / "voilaclip-superviseur"
    shutil.copy(RACINE / "infra" / "calcul" / "superviseur.sh", installe)
    (tmp_path / "data").mkdir()

    def lancer(**env):
        environnement = {**os.environ, "PATH": f"{faux}:{os.environ['PATH']}", "CALCUL_DEPOT": str(depot),
                         "CALCUL_ENV": str(tmp_path / "direct.env"), "CALCUL_DONNEES": str(tmp_path / "data"),
                         "CALCUL_INSTALLE": str(installe), "CALCUL_TOURS": "1", **env}
        journal.write_text("")
        sortie = subprocess.run(["bash", str(installe)], env=environnement, capture_output=True, text=True,
                                timeout=60, check=False)
        return sortie, journal.read_text().splitlines()
    return lancer


def test_le_superviseur_sert_la_machine_direct_sans_rien_changer_pour_le_calcul(superviseur):
    _sortie, journal = superviseur(VOILACLIP_ROLE="direct", VOILACLIP_NOM="voilaclip-direct", VOILACLIP_BUILD_ARGS="")
    construction = next(ligne for ligne in journal if ligne.startswith("docker build"))
    assert "TRANSCRIPTION_LOCALE" not in construction and "voilaclip-direct:111111111111" in construction
    lancement = next(ligne for ligne in journal if ligne.startswith("docker run"))
    assert "-e ROLE=direct" in lancement and "--name voilaclip-direct" in lancement and "--network host" in lancement
    _sortie, journal = superviseur()                                 # défauts : la machine de calcul, comme avant
    construction = next(ligne for ligne in journal if ligne.startswith("docker build"))
    assert "--build-arg TRANSCRIPTION_LOCALE=1" in construction and "voilaclip-calcul:" in construction
    assert "-e ROLE=calcul" in next(ligne for ligne in journal if ligne.startswith("docker run"))


def test_la_mise_en_production_ne_fait_rien_sans_appliquer(tmp_path):
    script = DIRECT / "mise-en-production.sh"
    subprocess.run(["bash", "-n", str(script)], check=True)
    faux = tmp_path / "bin"
    faux.mkdir()
    for outil in ("scw", "curl", "ssh", "scp"):
        (faux / outil).write_text(f"#!/bin/sh\necho APPEL-{outil} >> {tmp_path}/appels\nexit 0\n")
        (faux / outil).chmod(0o755)
    sortie = subprocess.run(["bash", str(script)], env={**os.environ, "PATH": f"{faux}:{os.environ['PATH']}"},
                            capture_output=True, text=True, timeout=60, check=False)
    assert sortie.returncode == 0, sortie.stderr
    assert not (tmp_path / "appels").exists()                       # rien d'appelé
    assert "--appliquer" in sortie.stdout and "PLAY2-NANO" in sortie.stdout and "live.voilaclip.fr" in sortie.stdout


def test_le_mode_d_emploi_dit_tout_sans_aucun_secret():
    readme = (DIRECT / "README.md").read_text(encoding="utf-8")
    for sujet in ("direct.env", "mediamtx.env", "MTX_AUTHHTTPADDRESS", "LIVE_HOOK_SECRET", "DIRECT=distant",
                  "DIRECT_ESSAI", "certbot", "amorce.sh", "voilaclip-direct-tunnel", "permitlisten", "1936", "8890",
                  "Retour arrière", "PLAY2-NANO", "sans effacement", "essai-faux-obs.sh"):
        assert sujet in readme, sujet
    assert "ni guillemets" in readme
    note = (RACINE / "docs" / "DIRECT.md").read_text(encoding="utf-8")
    assert "machine « direct »" in note and "infra/direct/README.md" in note
