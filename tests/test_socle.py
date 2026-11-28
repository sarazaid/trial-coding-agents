"""Socle commun des lots : modules de modèles, routeurs, colonnes ajoutées, reprises de données."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_lot_model_modules_are_loaded_with_the_models():
    code = ("import sys, voilaclip.models\n"
            "print(' '.join(sorted(m.split('_', 1)[1] for m in sys.modules if m.startswith('voilaclip.models_'))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out.split() == ["admin", "ambassadeur", "blog", "calcul", "courriel", "creatif", "croissance", "equipe",
                           "import", "mesure", "partage", "posts", "proprio", "prospection"]
    from voilaclip import models
    for lot in out.split():
        doc = getattr(models, f"models_{lot}").__doc__
        assert doc and "\n" not in doc.strip()


def test_a_table_declared_in_a_lot_module_is_created_with_the_others(tmp_path):
    """Un lot ajoute une table dans son module : `init_db()` la crée, sans rien toucher d'autre."""
    module = tmp_path / "voilaclip" / "models_equipe.py"
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "import voilaclip\n"
        # Le module du lot, remplacé pour l'essai par un module qui déclare une table.
        f"voilaclip.__path__.insert(0, {str(module.parent)!r})\n"
        "from sqlalchemy import inspect\n"
        "from voilaclip import db\n"
        "db.init_db()\n"
        "print(sorted(t for t in inspect(db.engine()).get_table_names() if t in ('essai_membres', 'users')))\n")
    module.parent.mkdir(parents=True)
    module.write_text(
        '"""Tables du lot « équipe » (essai)."""\n'
        "from sqlalchemy import String\n"
        "from sqlalchemy.orm import Mapped, mapped_column\n\n"
        "from voilaclip.db import Base\n"
        "from voilaclip.models import new_id\n\n\n"
        "class Membre(Base):\n"
        '    __tablename__ = "essai_membres"\n'
        "    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)\n", encoding="utf-8")
    env = {"DATA_DIR": str(tmp_path / "data"), "DATABASE_URL": f"sqlite:///{(tmp_path / 'essai.db').as_posix()}"}
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=True,
                         env={**os.environ, **env}).stdout
    assert out.strip() == "['essai_membres', 'users']"


def test_lot_routers_are_included_in_the_application(env):
    from fastapi.testclient import TestClient

    from voilaclip.web import admin, createur, equipe, inscription, partage, posts
    from voilaclip.web.app import create_app
    lots = {"admin": admin, "createur": createur, "equipe": equipe, "inscription": inscription, "partage": partage,
            "posts": posts}
    added = []
    try:
        for name, module in lots.items():
            assert module.__doc__ and not module.router.prefix
            module.router.add_api_route(f"/essai-du-socle/{name}", lambda: {"ok": True}, methods=["GET"])
            added.append(module.router)
        with TestClient(create_app()) as c:
            for name in lots:
                assert c.get(f"/essai-du-socle/{name}").json() == {"ok": True}, name
    finally:
        for router in added:
            router.routes.pop()


def test_user_lang_column_is_added_by_the_additive_migration(env):
    from sqlalchemy import inspect, text

    from voilaclip import db, services
    with db.engine().begin() as conn:
        conn.execute(text("ALTER TABLE users DROP COLUMN lang"))  # une base d'avant le socle
    assert "lang" not in {c["name"] for c in inspect(db.engine()).get_columns("users")}
    db.init_db()
    assert "lang" in {c["name"] for c in inspect(db.engine()).get_columns("users")}
    assert db.ensure_columns() == []  # rejouable
    with db.session() as s:
        assert services.login_user(s, email="l@example.com", name="L").lang is None


def test_backfills_run_at_every_initialisation_and_must_be_idempotent(env):
    from voilaclip import db, services
    from voilaclip.models import User
    calls = []

    @db.backfill
    def default_language(s):
        calls.append(s.query(User).filter(User.lang.is_(None)).update({"lang": "fr"}))

    def broken(s):
        s.query(User).update({"lang": "en"})
        raise RuntimeError("panne")

    try:
        with db.session() as s:
            services.login_user(s, email="a@example.com", name="A")
        db.init_db()
        db.init_db()
        assert calls == [1, 0]  # relancée à chaque initialisation, sans rien refaire
        with db.session() as s:
            assert s.query(User).one().lang == "fr"
        # Une reprise qui échoue arrête l'initialisation, et rien de ce qu'elle a écrit n'est gardé.
        assert db.backfill(broken) is broken
        with pytest.raises(RuntimeError):
            db.init_db()
        with db.session() as s:
            assert s.query(User).one().lang == "fr"
    finally:
        for function in (default_language, broken):
            if function in db._backfills:
                db._backfills.remove(function)
