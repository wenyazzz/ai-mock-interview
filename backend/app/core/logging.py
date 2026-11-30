import json
import logging


class JsonFormatter(logging.Formatter):
    def format(self, record):
        # Deliberately omit exception text and request content; provider errors may contain secrets.
        return json.dumps(
            {
                "level": record.levelname,
                "logger": record.name,
                "event": record.getMessage(),
                "request_id": getattr(record, "request_id", None),
                "job_id": getattr(record, "job_id", None),
                "kind": getattr(record, "kind", None),
                "status": getattr(record, "status", None),
                "duration_ms": getattr(record, "duration_ms", None),
            },
            ensure_ascii=False,
        )


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.getLogger("app").addHandler(handler)
logging.getLogger("app").setLevel(logging.INFO)
logger = logging.getLogger("app.http")
