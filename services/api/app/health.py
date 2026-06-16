from typing import Any

import httpx
import psycopg
from fastapi import APIRouter, HTTPException

from app.config import settings

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def health_live() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/ready")
async def health_ready() -> dict[str, str]:
    db_ok = False
    llm_ok = False
    graphrag_ok = not settings.USE_GRAPHRAG_PROXY

    try:
        with psycopg.connect(settings.DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        db_ok = True
    except Exception:
        db_ok = False

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            res = await client.get(
                f"{settings.LLM_BASE_URL}/health",
                timeout=5.0,
            )
        llm_ok = res.status_code == 200
    except Exception:
        llm_ok = False

    if settings.USE_GRAPHRAG_PROXY:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.get(
                    f"{settings.GRAPHRAG_API_BASE_URL}/health",
                    timeout=5.0,
                )
            graphrag_ok = res.status_code == 200
        except Exception:
            graphrag_ok = False

    if not (db_ok and llm_ok and graphrag_ok):
        raise HTTPException(status_code=503, detail="not ready")

    return {"status": "ready"}


@router.get("/deps")
async def health_deps() -> dict[str, Any]:
    if not settings.EXPOSE_DETAILED_HEALTH:
        raise HTTPException(status_code=404, detail="Not Found")

    result: dict[str, Any] = {
        "db": "unknown",
        "llm": "unknown",
        "graphrag": "disabled" if not settings.USE_GRAPHRAG_PROXY else "unknown",
        "model": settings.LLM_MODEL,
    }

    try:
        with psycopg.connect(settings.DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        result["db"] = "ok"
    except Exception as e:
        result["db"] = repr(e)

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            res = await client.get(f"{settings.LLM_BASE_URL}/health")
        result["llm"] = "ok" if res.status_code == 200 else f"status:{res.status_code}"
    except Exception as e:
        result["llm"] = repr(e)

    if settings.USE_GRAPHRAG_PROXY:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.get(f"{settings.GRAPHRAG_API_BASE_URL}/health")
            result["graphrag"] = (
                "ok" if res.status_code == 200 else f"status:{res.status_code}"
            )
        except Exception as e:
            result["graphrag"] = repr(e)

    return result
