"""Envoi transactionnel : délai de 60 s et reprises avec la même clé d'idempotence (consigne de Revenue OS du
21/11/2026 : un 409 « in_progress » ou un délai dépassé veut dire « peut-être en vol », jamais « perdu »)."""
import dataclasses

import httpx
import pytest


@pytest.fixture
def envoi(env, monkeypatch):
    from voilaclip import config, revenueos
    monkeypatch.setattr(config, "settings", dataclasses.replace(
        config.settings, revenueos_api_key="ros_essai", revenueos_from="bonjour@voilaclip.fr",
        revenueos_base_url="https://ros.example"))
    attentes = []
    monkeypatch.setattr("time.sleep", lambda s: attentes.append(s))
    appels = []

    def regler(reponses):
        def post(url, json=None, timeout=None, headers=None):
            appels.append({"cle": headers["Idempotency-Key"], "api": headers["Authorization"], "timeout": timeout})
            r = reponses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        monkeypatch.setattr(revenueos.httpx, "post", post)
    return revenueos, regler, appels, attentes


def _r(code, corps=None, entetes=None):
    return httpx.Response(code, json=corps or {}, headers=entetes or {},
                          request=httpx.Request("POST", "https://ros.example/v1/mail/transactional"))


def test_un_envoi_en_vol_est_repris_avec_la_meme_cle(envoi):
    revenueos, regler, appels, attentes = envoi
    regler([httpx.ReadTimeout("lent"), _r(409, {"code": "in_progress"}, {"Retry-After": "2"}), _r(201, {"id": "x"})])
    assert revenueos.send("streamer@exemple.org", "Sujet", "texte", "<p>t</p>", "voilaclip:k1", "shorts-prets")
    assert len(appels) == 3 and {a["cle"] for a in appels} == {"voilaclip:k1"} and {a["api"] for a in appels} == {
        "Bearer ros_essai"}
    assert all(a["timeout"] == 60.0 for a in appels) and attentes == [2.0, 2.0]


def test_les_reprises_s_arretent(envoi):
    revenueos, regler, appels, _ = envoi
    regler([_r(409, {"code": "in_progress"})] * 4)
    assert not revenueos.send("streamer@exemple.org", "Sujet", "texte", "<p>t</p>", "voilaclip:k2", "shorts-prets")
    assert len(appels) == 4


def test_un_refus_n_est_jamais_repris(envoi):
    revenueos, regler, appels, attentes = envoi
    regler([_r(422, {"code": "invalid"})])
    assert not revenueos.send("streamer@exemple.org", "Sujet", "texte", "<p>t</p>", "voilaclip:k3", "shorts-prets")
    regler([_r(409, {"code": "conflict"})])
    assert not revenueos.send("streamer@exemple.org", "Sujet", "texte", "<p>t</p>", "voilaclip:k4", "shorts-prets")
    assert len(appels) == 2 and attentes == []
