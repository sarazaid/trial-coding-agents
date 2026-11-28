import dataclasses

import pytest


def _body(links=True, extra=""):
    para = ("Un live dure souvent plusieurs heures et les meilleurs passages se perdent dans la masse. "
            "Garder seulement les réactions fortes, les fins de partie et les échanges avec le chat suffit. ") * 40
    offers = "Voir [la page Twitch](/streamers-twitch) et [les shorts YouTube](/youtube-shorts)." if links else ""
    return f"## Pourquoi couper ses lives ?\n{para}\n- un point\n- **un autre**\n\n{offers} {extra}"


def test_blog_checks():
    from voilaclip import blog
    title, desc = "Monter ses lives Twitch en shorts sans y passer la nuit", "x" * 150
    assert blog.check(title, desc, _body(), []) == []
    assert any("titre" in p for p in blog.check("x" * 70, desc, _body(), []))
    assert any("description" in p for p in blog.check(title, "court", _body(), []))
    assert any("pages d'offre" in p for p in blog.check(title, desc, _body(links=False), []))
    assert any("interdit" in p for p in blog.check(title, desc, _body(extra="73 % des streamers"), []))
    assert any("interdit" in p for p in blog.check(title, desc, _body(extra="grâce à OpenAI"), []))
    assert any("lien externe" in p for p in blog.check(title, desc, _body(extra="[x](https://pub.example.com)"), []))


def test_markdown_render_is_safe():
    from voilaclip import blog
    out = blog.to_html("## Titre\n<script>alert(1)</script> [ok](/tarifs) [bad](javascript:alert(1))\n- **gras**")
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert '<a href="/tarifs">ok</a>' in out and "javascript" not in out.split("bad")[1][:20]
    assert "<h2>Titre</h2>" in out and "<li><strong>gras</strong></li>" in out


def test_published_article_is_served_and_indexed(client):
    from voilaclip import blog, db
    with db.session() as s:
        a = blog.save_draft(s, {"titre": "Monter ses lives Twitch en shorts sans y passer la nuit",
                                "description": "d" * 150, "corps": _body(), "faq": [{"q": "Combien ?", "a": "Peu."}],
                                "tldr": "En bref."}, "Metz")
        slug = a.slug
    assert client.get(f"/blog/{slug}").status_code == 404  # brouillon : invisible
    with db.session() as s:
        blog.publish(s, slug)
    html = client.get(f"/blog/{slug}").text
    assert "FAQPage" in html and "BreadcrumbList" in html and "Essayer gratuitement" in html
    assert f"/inscription?depuis=blog-{slug}" in html
    assert slug in client.get("/blog").text
    sitemap = client.get("/sitemap.xml").text
    assert f"/blog/{slug}</loc><lastmod>" in sitemap and "/blog</loc><lastmod>" in sitemap
    assert slug in client.get("/llms.txt").text


def test_revenueos_synthesis_and_mail_guard(client, monkeypatch):
    from voilaclip import config, db, revenueos, services
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, revenueos_sync_key="ros-key"))
    with db.session() as s:
        services.login_user(s, email="r@example.com", name="R")
    assert client.get("/api/integrations/revenueos/synthese").status_code == 401
    assert client.get("/api/integrations/revenueos/synthese", headers={"Authorization": "Bearer x"}).status_code == 403
    data = client.get("/api/integrations/revenueos/synthese", headers={"Authorization": "Bearer ros-key"}).json()
    assert data["streamers"][0]["formule"] == "essai" and "vues" in data["streamers"][0]
    # Jamais d'e-mail sans configuration, ni vers une adresse d'essai.
    assert revenueos.send("r@example.com", "s", "t", "<p>t</p>", "k", "tag") is False
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, revenueos_api_key="k",
                                                                revenueos_from="noreply@voilaclip.fr"))
    assert revenueos.send("r@example.com", "s", "t", "<p>t</p>", "k", "tag") is False
    sent = {}

    class R:
        status_code = 200
        text = ""

    monkeypatch.setattr(revenueos.httpx, "post", lambda url, json, timeout, headers: sent.update(json=json, h=headers) or R())
    assert revenueos.send("jeremy@sukoplay.fr", "Sujet", "texte", "<p>texte</p>", "voilaclip:k1", "shorts-prets")
    assert sent["h"]["Idempotency-Key"] == "voilaclip:k1" and sent["json"]["from"] == "noreply@voilaclip.fr"


def test_blog_generation_needs_gateway(env):
    from voilaclip import blog
    with pytest.raises(blog.ArticleRefused):
        blog.generate("sujet", "Metz")
