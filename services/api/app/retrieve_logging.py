import json
import logging
import sys
import time

logger = logging.getLogger("clinic.retrieve")

if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def log_event(event: str, **kwargs):
    payload = {
        "event": event,
        "ts": time.time(),
        **kwargs,
    }
    logger.info(json.dumps(payload, ensure_ascii=False))
