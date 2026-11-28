"""Machine de calcul : ce qui tourne autour de l'application (infra/calcul/), relecture du 16/11/2026.

- la garde (garde.py) : n'agit que sur la machine de calcul (nom ET étiquette), rapporte une lecture refusée au
  lieu de se taire, tient son filet même quand l'application répond n'importe quoi, a ses interrupteurs d'arrêt et
  de maintenance, un seul passage à la fois, sa propre clé ;
- le superviseur (superviseur.sh) : construit le commit que le SITE fait tourner, recule quand le même 75 revient,
  fait le ménage de ses constructions ; amorce, unités et Dockerfile.
Aucun appel au fournisseur ni au réseau : la garde est essayée avec des réponses simulées, le superviseur avec de
faux `git`, `docker` et `sleep`."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parent.parent / "infra" / "calcul"
SERVEUR = {"name": "voilaclip-calcul", "tags": ["voilaclip", "calcul"], "state": "running",
           "commercial_type": "POP2-HC-8C-16G"}


@pytest.fixture()
def garde(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("garde_calcul", INFRA / "garde.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "cred").mkdir()
    (tmp_path / "cred" / "garde.env").write_text(
        "# réglages\nSCW_SECRET_KEY=cle-scw\nSCW_ZONE=fr-par-2\nSCW_SERVER_ID=id-calcul\n"
        'APP_URL=https://app.test\nCALCUL_GARDE_TOKEN="jeton-de-la-garde"\n')
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path / "cred"))
    for nom, valeur in (("ETAT", tmp_path / "etat"), ("TEMOIN", tmp_path / "etat" / "temoin.json"),
                        ("VERROU", tmp_path / "etat" / "verrou"), ("ARRET", tmp_path / "arret"),
                        ("MAINTENANCE", tmp_path / "maintenance")):
        monkeypatch.setattr(module, nom, valeur)
    module.appels = []
    module.reponses = {"scw": (200, {"server": dict(SERVEUR)}), "app": (200, {"ordre": "rien", "raison": "x"}),
                       "action": (202, {})}

    def appeler(methode, url, entetes, corps=None, delai=20.0):
        module.appels.append((methode, url, corps, dict(entetes)))
        if url.endswith("/action"):
            return module.reponses["action"]
        return module.reponses["scw" if "scaleway" in url else "app"]
    monkeypatch.setattr(module, "appeler", appeler)
    return module


def _actions(garde):
    return [corps["action"] for methode, url, corps, _ in garde.appels if url.endswith("/action")]


def _rapports(garde):
    return [corps for methode, url, corps, _ in garde.appels if url.endswith("/api/admin/calcul")]


def test_la_garde_n_agit_jamais_sur_un_autre_serveur(garde):
    garde.reponses["scw"] = (200, {"server": {**SERVEUR, "name": "coolify-prod", "tags": []}})
    garde.reponses["app"] = (200, {"ordre": "eteindre"})            # CALCUL=0 : « une machine allumée est éteinte »
    assert garde.main() == 2
    assert _actions(garde) == []
    assert _rapports(garde)[0]["etat"] == "refusee" and "coolify-prod" in _rapports(garde)[0]["erreur"]
    garde.appels.clear()
    garde.reponses["scw"] = (200, {"server": {**SERVEUR, "tags": ["voilaclip"]}})    # le bon nom, pas l'étiquette
    assert garde.main() == 2 and _actions(garde) == []


def test_la_garde_rapporte_une_lecture_refusee_au_lieu_de_se_taire(garde, capsys):
    garde.reponses["scw"] = (403, {})
    assert garde.main() == 0
    assert _rapports(garde) == [{"etat": "illisible", "type": "", "erreur": "403", "maintenance": False,
                                 "arret": False}]
    assert "clé refusée" in capsys.readouterr().out and _actions(garde) == []
    garde.appels.clear()
    garde.reponses["scw"] = (0, {})                                  # fournisseur injoignable
    garde.main()
    assert _rapports(garde)[0]["erreur"] == "injoignable"


def test_le_filet_joue_aussi_quand_l_application_repond_n_importe_quoi(garde, capsys):
    garde.ETAT.mkdir()
    garde.TEMOIN.write_text(json.dumps({"le": 1.0}))                 # dernier ordre reçu il y a très longtemps
    for reponse in ((200, ["running"]), (200, {"ordre": "danser"}), (503, {}), (403, {})):
        garde.appels.clear()
        garde.reponses["app"] = reponse
        assert garde.main() == 1
        assert _actions(garde) == ["poweroff"], reponse
    assert "clé de la garde refusée" in capsys.readouterr().out
    garde.appels.clear()
    garde.reponses["app"] = (200, {"ordre": "eteindre", "raison": "repos"})
    assert garde.main() == 0 and _actions(garde) == ["poweroff"]
    assert _rapports(garde)[0]["etat"] == "running"
    assert garde.appels[1][3]["Authorization"] == "Bearer jeton-de-la-garde"     # sa clé, guillemets ôtés


def test_arret_d_urgence_et_maintenance_sans_redeploiement(garde):
    garde.ARRET.write_text("")
    garde.reponses["app"] = (200, {"ordre": "allumer"})
    garde.reponses["scw"] = (200, {"server": {**SERVEUR, "state": "stopped"}})
    assert garde.main() == 0 and _actions(garde) == []              # jamais rallumée
    assert _rapports(garde)[0]["arret"] is True                       # le site le sait : il ne demande rien
    garde.appels.clear()
    garde.reponses["scw"] = (200, {"server": dict(SERVEUR)})
    garde.reponses["app"] = (200, {"ordre": "rien"})
    garde.main()
    assert _actions(garde) == ["poweroff"]                            # allumée : éteinte
    garde.ARRET.unlink()
    garde.appels.clear()
    fin = datetime.now(UTC) + timedelta(hours=1)
    garde.MAINTENANCE.write_text(fin.isoformat())
    garde.reponses["app"] = (200, {"ordre": "eteindre"})
    assert garde.main() == 0 and _actions(garde) == []                # en maintenance : on ne touche à rien…
    assert _rapports(garde)[0]["maintenance"] is True                  # … mais les heures restent comptées
    garde.TEMOIN.write_text(json.dumps({"le": 1.0}))
    garde.reponses["app"] = (503, {})
    garde.appels.clear()
    garde.main()
    assert _actions(garde) == []                                      # même le filet attend la fin de la maintenance
    garde.MAINTENANCE.write_text((datetime.now(UTC) - timedelta(minutes=1)).isoformat())   # échue : reprise
    garde.reponses["app"] = (200, {"ordre": "eteindre"})
    garde.appels.clear()
    garde.main()
    assert _actions(garde) == ["poweroff"]


def test_un_seul_passage_de_la_garde_a_la_fois(garde, capsys):
    import fcntl
    garde.ETAT.mkdir()
    with open(garde.VERROU, "a") as tenu:
        fcntl.flock(tenu, fcntl.LOCK_EX)
        assert garde.main() == 0 and garde.appels == []
    assert "un autre passage est en cours" in capsys.readouterr().out
    assert garde.main() == 0 and garde.appels


def test_la_garde_exige_sa_propre_cle_et_ne_l_affiche_jamais(garde, tmp_path, capsys):
    (tmp_path / "cred" / "garde.env").write_text("SCW_SECRET_KEY=x\nSCW_ZONE=z\nSCW_SERVER_ID=i\nAPP_URL=u\n"
                                                 "ADMIN_API_TOKEN=cle-complete\n")
    with pytest.raises(SystemExit, match="CALCUL_GARDE_TOKEN"):
        garde.lire_reglages()
    unite = (INFRA / "voilaclip-calcul-garde.service").read_text()
    for ligne in ("DynamicUser=yes", "LoadCredential=garde.env:/etc/voilaclip/garde.env",
                  "StateDirectory=voilaclip-calcul-garde", "ProtectSystem=strict", "NoNewPrivileges=yes"):
        assert ligne in unite


# ---------------------------------------------------------------- le superviseur de la machine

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
  *checkout*) for a in "$@"; do cible="$a"; done; echo "$cible" > {tmp_path}/tete ;;
  *"rev-parse --short=12 HEAD"*) c="$(cat {tmp_path}/tete)"; [ "$c" = "origin/main" ] && c=1111111111111111; \
     [ "$c" = "origin/preprod" ] && c=2222222222222222; echo "$c" | cut -c1-12 ;;
  *"rev-parse HEAD"*) cat {tmp_path}/tete ;;
esac
exit 0
""")
    (faux / "docker").write_text(f"""#!/bin/sh
echo "docker $*" >> {journal}
case "$1" in
  image) [ "$2" = inspect ] && exit 1 ;;
  run) exit "${{CODE_RUN:-75}}" ;;
esac
exit 0
""")
    (faux / "sleep").write_text(f'#!/bin/sh\necho "sleep $1" >> {journal}\n')
    (faux / "chown").write_text("#!/bin/sh\nexit 0\n")
    for f in faux.iterdir():
        f.chmod(0o755)
    depot = tmp_path / "depot"
    (depot / "infra" / "calcul").mkdir(parents=True)
    shutil.copy(INFRA / "superviseur.sh", depot / "infra" / "calcul" / "superviseur.sh")
    installe = tmp_path / "voilaclip-superviseur"
    shutil.copy(INFRA / "superviseur.sh", installe)
    (tmp_path / "data").mkdir()

    def lancer(tours=1, **env):
        environnement = {**os.environ, "PATH": f"{faux}:{os.environ['PATH']}", "CALCUL_DEPOT": str(depot),
                         "CALCUL_ENV": str(tmp_path / "calcul.env"), "CALCUL_DONNEES": str(tmp_path / "data"),
                         "CALCUL_INSTALLE": str(installe), "CALCUL_TOURS": str(tours), **env}
        journal.write_text("")
        sortie = subprocess.run(["bash", str(installe)], env=environnement, capture_output=True, text=True,
                                timeout=60, check=False)
        return sortie, journal.read_text().splitlines()
    lancer.data = tmp_path / "data"
    return lancer


def test_le_superviseur_construit_le_commit_du_site_et_non_la_tete_de_main(superviseur):
    sha = "abcdef0123456789abcdef0123456789abcdef01"
    (superviseur.data / "attendu").write_text(sha + "\n")
    sortie, journal = superviseur()
    assert sortie.returncode == 75, sortie.stderr
    assert f"git -C {superviseur.data.parent}/depot fetch -q origin {sha}" in journal
    assert any("checkout -q --force --detach " + sha in ligne for ligne in journal)
    assert not any("origin/main" in ligne for ligne in journal)
    construction = next(ligne for ligne in journal if ligne.startswith("docker build"))
    assert "--force-rm" in construction and f"SOURCE_COMMIT={sha}" in construction
    assert "TRANSCRIPTION_LOCALE=1" in construction      # la transcription locale : dans l'image de la machine seule
    assert "docker container prune -f" in journal and "docker image prune -f" in journal
    assert any(ligne.startswith("docker run") and "voilaclip-calcul:abcdef012345" in ligne for ligne in journal)


def test_sans_commit_connu_la_branche_du_service_et_pas_main_d_office(superviseur):
    _sortie, journal = superviseur(CALCUL_BRANCHE="preprod")
    assert f"git -C {superviseur.data.parent}/depot fetch -q origin preprod" in journal
    assert any(ligne.endswith("--detach origin/preprod") for ligne in journal)
    unite = (INFRA / "voilaclip-calcul.service").read_text()
    assert "EnvironmentFile=-/etc/voilaclip/superviseur.env" in unite      # CALCUL_BRANCHE atteint le service
    assert "superviseur.env" in (INFRA / "amorce.sh").read_text()


def test_un_commit_du_site_introuvable_ne_bloque_pas_la_machine_pour_toujours(superviseur, tmp_path):
    """Relecture du 17/11 : le commit écrit dans « attendu » n'est plus dans le dépôt (poussée forcée, autre branche).
    Sans repli, aucun worker ne tournerait plus jamais pour lire le NOUVEAU commit du site : « attendu » est retiré et
    le tour suivant construit la branche, dont les workers réécriront le commit du site."""
    faux_git = tmp_path / "bin" / "git"
    faux_git.write_text(faux_git.read_text().replace(
        '*checkout*) for a', '*"checkout -q --force --detach dead"*) exit 1 ;;\n  *checkout*) for a'))
    (superviseur.data / "attendu").write_text("deadbeef0123456789\n")
    sortie, journal = superviseur(tours=2)
    assert not (superviseur.data / "attendu").exists()
    assert "repli sur la branche main" in sortie.stdout
    assert any(ligne.endswith("--detach origin/main") for ligne in journal)
    assert any(ligne.startswith("docker run") for ligne in journal)


def test_le_meme_75_sur_le_meme_commit_fait_reculer_le_superviseur(superviseur):
    (superviseur.data / "attendu").write_text("abcdef0123456789\n")
    sortie, journal = superviseur(tours=4)
    assert [ligne for ligne in journal if ligne.startswith("sleep")] == ["sleep 20", "sleep 40", "sleep 80", "sleep 160"]
    assert "n'a toujours pas le code" in sortie.stdout
    sortie, journal = superviseur(tours=2, CODE_RUN="78")
    assert [ligne for ligne in journal if ligne.startswith("sleep")] == ["sleep 300", "sleep 300"]   # mal réglée


def test_le_superviseur_se_tient_a_jour_lui_meme(superviseur, tmp_path):
    neuf = tmp_path / "depot" / "infra" / "calcul" / "superviseur.sh"
    neuf.write_text("#!/usr/bin/env bash\necho NOUVEAU-SUPERVISEUR\nexit 0\n")
    sortie, _journal = superviseur()
    assert "nouvelle version du superviseur installée" in sortie.stdout and "NOUVEAU-SUPERVISEUR" in sortie.stdout
    assert (tmp_path / "voilaclip-superviseur").read_text() == neuf.read_text()


def test_amorce_epingle_github_et_ne_relance_que_si_quelque_chose_change():
    amorce = (INFRA / "amorce.sh").read_text()
    assert "StrictHostKeyChecking=yes" in amorce and "accept-new" not in amorce
    assert "UserKnownHostsFile=/root/.ssh/known_hosts_github" in (INFRA / "superviseur.sh").read_text()
    assert "SHA256" not in amorce and "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5" \
                                      "C9okWi0dh2l9GKJl" in amorce
    assert "cmp -s" in amorce and 'if [ "$change" = 1 ]' in amorce and "docker-buildx" in amorce
    subprocess.run(["bash", "-n", str(INFRA / "amorce.sh")], check=True)


def test_dockerfile_modeles_avant_le_code_et_commit_publie():
    lignes = (INFRA.parent.parent / "Dockerfile").read_text().splitlines()
    modeles = next(i for i, ligne in enumerate(lignes) if ligne.startswith("RUN") and "telecharger_modeles" in ligne)
    code = next(i for i, ligne in enumerate(lignes) if ligne.startswith("COPY voilaclip"))
    assert modeles < code
    assert "ARG SOURCE_COMMIT" in "\n".join(lignes) and "ENV SOURCE_COMMIT=$SOURCE_COMMIT" in lignes


def test_le_mode_d_emploi_dit_tout_sans_aucun_secret():
    readme = (INFRA / "README.md").read_text()
    for sujet in ("garde.env", "calcul.env", "CALCUL_GARDE_TOKEN", "systemctl enable --now voilaclip-calcul-garde.timer",
                  "/etc/voilaclip-calcul/arret", "/etc/voilaclip-calcul/maintenance", "STOCKAGE=objet", "BASE_URL",
                  "SOURCE_COMMIT", "CALCUL=maintenance", "ni guillemets"):
        assert sujet in readme, sujet
    # Un ordre d'installation : la minuterie de la garde est la DERNIÈRE étape avant CALCUL=1.
    assert readme.index("amorce.sh") < readme.index("systemctl enable --now voilaclip-calcul-garde.timer") \
        < readme.rindex("CALCUL=1")
    exemple = (INFRA.parent.parent / ".env.example").read_text()
    assert "CALCUL=0" in exemple and "CALCUL_GARDE_TOKEN=" in exemple
