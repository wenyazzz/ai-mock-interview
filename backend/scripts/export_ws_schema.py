"""Export the actual backend WebSocket data contract for TypeScript generation."""

import json
from pathlib import Path

from app.modules.interviews.schemas import ServerMessageOutput

path = Path(__file__).resolve().parent.parent / "ws-schema.json"
path.write_text(
    json.dumps(ServerMessageOutput.model_json_schema(), ensure_ascii=False, indent=2) + "\n"
)
print(path)
