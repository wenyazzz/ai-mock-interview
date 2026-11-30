"""Export FastAPI's contract without starting background jobs or making model calls."""

import json
import sys
from pathlib import Path

task_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(task_root / "backend"))
from app.main import app  # noqa: E402

(task_root / "backend" / "openapi.json").write_text(
    json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
