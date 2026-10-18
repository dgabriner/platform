"""core.search (P3.5): LIKE escaping, query normalizing and source checks (no HTTP)."""
import pytest

from platform_app.core.search import ESCAPE, SearchSource, escape_like, normalize_query


def test_escape_like_makes_wildcards_and_escape_literal():
    assert ESCAPE == "\\"
    assert escape_like("%") == "\\%"
    assert escape_like("_") == "\\_"
    assert escape_like("\\") == "\\\\"
    assert escape_like("a%b_c\\d") == "a\\%b\\_c\\\\d"
    assert escape_like("plain text") == "plain text"


def test_normalize_query_trims_collapses_and_caps():
    assert normalize_query("  wheat   flour ") == "wheat flour"
    assert normalize_query(None) == ""
    assert len(normalize_query("x" * 500)) == 100


def test_source_check_rejects_unknown_or_unscoped(app):
    from platform_app.apps.demo.models.greeting import Greeting
    from platform_app.core.models import Counter
    ok = SearchSource(app="demo", label="G", model=Greeting, columns=("name",), title="name", endpoint="demo.home",
                       scope="greetings:read")
    assert ok.check() is ok
    with pytest.raises(ValueError):
        SearchSource(app="demo", label="G", model=Greeting, columns=("nope",), title="name", endpoint="demo.home",
                       scope="greetings:read").check()
    with pytest.raises(ValueError):
        SearchSource(app="demo", label="C", model=Counter, columns=("name",), title="name", endpoint="demo.home",
                       scope="greetings:read").check()


def test_sources_cover_every_app_main_table(app):
    from platform_app.core.search import sources
    with app.test_request_context("/"):
        got = {(s.app, s.model.__tablename__) for s in sources()}
    assert got == {
        ("commodities", "cmd_commodities"), ("portfolio", "pf_holdings"),
        ("realestate", "re_properties"), ("meals", "meal_recipes"),
        ("projects", "pb_projects"), ("projects", "pb_tasks"), ("demo", "greetings"),
        ("worlddata", "wd_theses"), ("worlddata", "wd_claims"), ("worlddata", "wd_evidence"),
        ("worlddata", "wd_series_links"), ("worlddata", "wd_news_items"),
    }
