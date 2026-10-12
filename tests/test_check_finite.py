"""scripts/check_finite.py: rules, allow comments and the content-matched baseline (tmp trees)."""
import importlib.util
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_finite", REPO / "scripts" / "check_finite.py")
cf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cf)


def _tree(tmp_path, files):
    for rel, body in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(body), encoding="utf-8")
    return tmp_path


def _rules(tmp_path):
    return [(h[0].rsplit("/", 1)[-1], h[1], h[2]) for h in cf.scan(tmp_path)]


def test_flags_bare_float_in_apps_and_core(tmp_path):
    _tree(tmp_path, {
        "platform_app/apps/x/imp.py": "def f(raw):\n    return float(raw)\n",
        "platform_app/core/y.py": "v = float(input())\n",
    })
    assert _rules(tmp_path) == [("imp.py", 2, "float"), ("y.py", 1, "float")]


def test_does_not_flag_literals_helpers_or_out_of_scope_files(tmp_path):
    _tree(tmp_path, {
        "platform_app/apps/x/ok.py": """\
            from platform_app.core.ui import optional_float
            INF = float("inf")
            ZERO = float()
            a = optional_float("price")
            s = "float(raw) in a string"
            """,
        "platform_app/apps/x/tests/test_imp.py": "float(raw)\n",
        "platform_app/apps/x/test_more.py": "float(raw)\n",
        "platform_app/core/numbers.py": "float(raw)\n",
        "platform_app/core/conftest.py": "float(raw)\n",
        "scripts/tool.py": "float(raw)\n",
        "tests/test_z.py": "float(raw)\n",
    })
    assert cf.scan(tmp_path) == []


def test_allow_comment_on_the_line_or_the_comment_line_above(tmp_path):
    _tree(tmp_path, {"platform_app/apps/x/a.py": """\
        a = float(db_value)  # finite-ok: Float column, already finite
        # finite-ok: config default, not user input
        b = float(cfg)
        c = float(raw)  # finite-ok:
        d = float(  # finite-ok: multi-line call
            raw)
        e = 1  # finite-ok: wrong line
        f = float(raw)
        """})
    assert [h[1] for h in cf.scan(tmp_path)] == [4, 8]


def test_flags_number_fields_without_finite(tmp_path):
    _tree(tmp_path, {"platform_app/apps/x/forms.py": """\
        from wtforms import DecimalField, FloatField, fields
        from wtforms.validators import Optional
        from platform_app.core.numbers import Finite
        a = FloatField("A")
        b = DecimalField("B", validators=[Optional()])
        c = fields.FloatField("C", validators=[Optional()])
        d = FloatField("D", validators=[Optional(), Finite(min=0)])
        e = DecimalField("E", validators=[Finite()])
        class AdminFloat(FloatField):
            pass
        f = FloatField(**kw)  # finite-ok: Finite() added to kw above
        """})
    assert [(h[1], h[2]) for h in cf.scan(tmp_path)] == [(4, "field"), (5, "field"), (6, "field")]


def test_flags_json_loads_in_apps_only(tmp_path):
    _tree(tmp_path, {
        "platform_app/apps/x/fdc.py": """\
            import json
            from platform_app.core.numbers import loads_finite
            a = json.loads(body)
            b = json.load(fh)
            c = loads_finite(body)
            d = json.loads(cfg)  # finite-ok: our own config file
            e = json.dumps(a)
            """,
        "platform_app/core/z.py": "import json\nx = json.loads(body)\n",
    })
    assert _rules(tmp_path) == [("fdc.py", 3, "json"), ("fdc.py", 4, "json")]


def test_baseline_covers_known_hits_by_content_and_fails_new_ones(tmp_path, capsys):
    root = _tree(tmp_path, {"platform_app/apps/x/imp.py": "def f(raw):\n    return float(raw)\n"})
    baseline = tmp_path / "base.txt"
    assert cf.main(["--root", str(root), "--baseline", str(baseline)]) == 1
    assert "imp.py:2: float: return float(raw)" in capsys.readouterr().out
    assert cf.main(["--root", str(root), "--baseline", str(baseline), "--write-baseline"]) == 0
    assert "platform_app/apps/x/imp.py\tfloat\treturn float(raw)" in baseline.read_text()
    assert cf.main(["--root", str(root), "--baseline", str(baseline)]) == 0
    # the known line moves: still covered (content match, not line number)
    (root / "platform_app/apps/x/imp.py").write_text("import math\n\n\ndef f(raw):\n    return float(raw)\n")
    assert cf.main(["--root", str(root), "--baseline", str(baseline)]) == 0
    # a second identical line is a new hit: the baseline counts each entry once
    (root / "platform_app/apps/x/imp.py").write_text("def f(raw):\n    return float(raw)\n\n\ndef g(raw):\n"
                                                     "    return float(raw)\n")
    capsys.readouterr()
    assert cf.main(["--root", str(root), "--baseline", str(baseline)]) == 1
    assert "imp.py:6: float" in capsys.readouterr().out


def test_fixed_hit_is_reported_as_stale_but_does_not_fail(tmp_path, capsys):
    root = _tree(tmp_path, {"platform_app/apps/x/imp.py": "def f(raw):\n    return float(raw)\n"})
    baseline = tmp_path / "base.txt"
    cf.main(["--root", str(root), "--baseline", str(baseline), "--write-baseline"])
    (root / "platform_app/apps/x/imp.py").write_text("from platform_app.core.numbers import parse_finite\n"
                                                     "def f(raw):\n    return parse_finite(raw)\n")
    capsys.readouterr()
    assert cf.main(["--root", str(root), "--baseline", str(baseline)]) == 0
    out = capsys.readouterr().out
    assert "no longer match" in out and "return float(raw)" in out


def test_syntax_error_fails_the_gate(tmp_path):
    root = _tree(tmp_path, {"platform_app/apps/x/broken.py": "def f(:\n"})
    assert cf.main(["--root", str(root), "--baseline", str(tmp_path / "b.txt")]) == 1


@pytest.mark.parametrize("rel", ["platform_app/core/numbers.py", "platform_app/core/admin/converter.py",
                                 "platform_app/core/ui/forms.py"])
def test_repo_files_this_branch_cleaned_have_no_hits(rel):
    assert cf.scan_source(rel, (REPO / rel).read_text(encoding="utf-8")) == []


def test_repo_tree_passes_with_its_baseline():
    assert cf.main(["--root", str(REPO)]) == 0


def test_flags_float_and_json_import_aliases(tmp_path):
    _tree(tmp_path, {
        "platform_app/apps/x/alias.py": """\
            import builtins
            import json as j
            from json import loads
            from builtins import float as to_float
            a = builtins.float(raw)
            b = to_float(raw)
            c = j.loads(body)
            d = loads(body)
            e = builtins.float("inf")
            """,
        "platform_app/core/alias.py": """\
            import builtins
            import json as j
            from json import loads
            a = builtins.float(raw)
            b = j.loads(body)
            c = loads(body)
            """,
    })
    assert _rules(tmp_path) == [
        ("alias.py", 5, "float"), ("alias.py", 6, "float"), ("alias.py", 7, "json"), ("alias.py", 8, "json"),
        ("alias.py", 4, "float"),
    ]


def test_flags_decimal_of_non_literal_input(tmp_path):
    _tree(tmp_path, {"platform_app/core/money.py": """\
        import decimal
        from decimal import Decimal
        from decimal import Decimal as D
        a = Decimal("1")
        b = Decimal(1)
        c = Decimal(-2)
        d = Decimal(raw)
        e = decimal.Decimal(raw)
        f = D(raw)
        g = D("1.5")
        """})
    assert [(h[1], h[2]) for h in cf.scan(tmp_path)] == [(7, "decimal"), (8, "decimal"), (9, "decimal")]


def test_pragma_inside_a_string_does_not_count(tmp_path):
    _tree(tmp_path, {"platform_app/apps/x/a.py": """\
        note = " # finite-ok: not a comment"
        a = float(raw)
        b = float(raw + " # finite-ok: still a call")
        c = "# finite-ok: nope"; d = float(raw)
        def f(raw):
            \"\"\"
            # finite-ok: inside a docstring
            \"\"\"
            return float(raw)
        e = float(db)  # finite-ok: real comment
        """})
    assert [h[1] for h in cf.scan(tmp_path)] == [2, 3, 4, 9]
