"""Le courriel « shorts prêts » : les trois meilleurs shorts mis en avant, dans la langue du streamer."""


def _video(s, user, potentiels):
    from voilaclip.models import Moment, Short, Source
    src = Source(account_id=user.account_id, kind="twitch_vod", status="ready", duration=3600.0,
                 title="Kacky <jour 2>")
    s.add(src)
    s.flush()
    for i, (pot, titre) in enumerate(potentiels):
        m = Moment(account_id=user.account_id, source_id=src.id, start=i * 100.0, end=i * 100.0 + 40, peak=i * 100.0 + 20,
                   potentiel=pot, avis={"sens": {"raison": f"raison {i}"}, "parole": {"titre": f"idée {i}"}})
        s.add(m)
        s.flush()
        s.add(Short(account_id=user.account_id, source_id=src.id, moment_id=m.id, status="ready", title=titre,
                    score=1.0))
    s.flush()
    return src


def test_les_trois_meilleurs_shorts_sont_mis_en_avant(env, monkeypatch):
    from voilaclip import db, revenueos, services
    envoyes = []
    monkeypatch.setattr(revenueos, "send", lambda *a: envoyes.append(a) or True)
    with db.session() as s:
        user = services.login_user(s, email="streamer@example.com", name="SuKoPlay")
        src = _video(s, user, [(40, "Moyen"), (96, "La cathédrale <enfin> vaincue"), (12, "Faible"), (88, ""),
                               (None, "Sans note")])
        assert revenueos.notify_shorts_ready(s, src)
    _, sujet, texte, html, cle, tag = envoyes[0]
    assert sujet == "5 shorts prêts : « La cathédrale <enfin> vaincue » en tête" and tag == "shorts-prets"
    assert cle == f"voilaclip:shorts-prets:{src.id}"
    # Dans l'ordre du potentiel ; un short sans titre prend l'idée du modèle.
    assert texte.index("La cathédrale") < texte.index("idée 3") < texte.index("Moyen") and "Faible" not in texte
    assert "1. La cathédrale <enfin> vaincue — raison 1" in texte and "/app/shorts/" in texte
    assert "5 shorts de « Kacky <jour 2> » t'attendent." in texte
    assert "&lt;enfin&gt;" in html and "<enfin>" not in html and html.count("<li") == 3


def test_le_courriel_parle_la_langue_du_streamer(env, monkeypatch):
    from voilaclip import db, revenueos, services
    envoyes = []
    monkeypatch.setattr(revenueos, "send", lambda *a: envoyes.append(a) or True)
    with db.session() as s:
        user = services.login_user(s, email="en@example.com", name="Zed")
        user.lang = "en"
        src = _video(s, user, [(70, "The flipper")])
        assert revenueos.notify_shorts_ready(s, src)
    _, sujet, texte, _, _, _ = envoyes[0]
    assert sujet == "1 short ready: “The flipper”"
    assert "Nothing is posted without your approval." in texte and "Salut" not in texte


def test_aucun_courriel_sans_short_pret(env, monkeypatch):
    from voilaclip import db, revenueos, services
    monkeypatch.setattr(revenueos, "send", lambda *a: (_ for _ in ()).throw(AssertionError("aucun envoi")))
    with db.session() as s:
        user = services.login_user(s, email="vide@example.com", name="Vide")
        src = _video(s, user, [])
        assert not revenueos.notify_shorts_ready(s, src)
