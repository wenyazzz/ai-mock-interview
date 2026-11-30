"""Validate and import collected source packs into one explicitly resolved account."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def run(root: Path, user_id: str | None, check_only: bool) -> None:
    from app.core.database import async_session, engine
    from app.modules.accounts.service import resolve_import_user
    from app.modules.knowledge.service import import_pack, load_pack

    packs = [load_pack(path.parent) for path in sorted(root.glob("*/manifest.json"))]
    if not packs:
        raise ValueError("没有找到资料包 manifest.json")
    if len({pack.pack_id for pack in packs}) != len(packs):
        raise ValueError("资料包标识重复")
    if check_only:
        print(
            json.dumps(
                {
                    "validated": [
                        {
                            "pack_id": pack.pack_id,
                            "documents": len(pack.documents) + 1,
                            "questions": len(pack.questions),
                        }
                        for pack in packs
                    ]
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    try:
        async with async_session() as db:
            async with db.begin():
                user_id = await resolve_import_user(db, user_id)
                results = [await import_pack(db, user_id, pack) for pack in packs]
            print(
                json.dumps(
                    {"imported": results, "question_status": "draft"}, ensure_ascii=False, indent=2
                )
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "app/modules/knowledge/content/library_packs",
    )
    parser.add_argument("--user-id")
    parser.add_argument(
        "--check", action="store_true", help="Only validate local files without writing data"
    )
    arguments = parser.parse_args()
    asyncio.run(run(arguments.root, arguments.user_id, arguments.check))
