"""The documented layering must remain enforceable as features are added."""

import importlib.util
from pathlib import Path

script = Path(__file__).resolve().parents[1] / "scripts/check_architecture.py"
spec = importlib.util.spec_from_file_location("architecture_check", script)
assert spec and spec.loader
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def test_application_obeys_module_boundaries():
    assert checker.inspect(checker.APP) == []


def test_guard_detects_delayed_cycles_sql_and_public_reverse_dependencies(tmp_path):
    for path, content in {
        "modules/alpha/service.py": "def call():\n    from app.modules.beta.service import run\n    return select(Item)\n",
        "modules/beta/service.py": "from app.modules.alpha.service import call\n",
        "core/helper.py": "from app.modules.alpha.service import call\n",
    }.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    errors = checker.inspect(tmp_path)
    assert any("dependency cycle" in error for error in errors)
    assert any("SQL expression outside repository" in error for error in errors)
    assert any("public infrastructure imports business" in error for error in errors)
