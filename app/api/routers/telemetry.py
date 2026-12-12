"""Real-user speed monitoring (Core Web Vitals).

The app reports LCP, INP, CLS, FCP and TTFB from real phones with POST /telemetry/vitals (anonymous, tiny, rate-limited). The latest samples per
metric and route are kept in Redis; admins with analytics:view read the percentiles at GET /admin/analytics/web-vitals.
"""
from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import rate_limit, require_admin_permission
from app.core.rate_limit import _get_client

router = APIRouter(tags=["Telemetry"])

_KEEP = 500          # samples kept per metric and per route
_TTL = 60 * 60 * 24 * 14
_THRESHOLDS = {"LCP": (2500, 4000), "INP": (200, 500), "CLS": (0.1, 0.25), "FCP": (1800, 3000), "TTFB": (800, 1800)}   # good / poor, Google's published limits


class Vital(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Literal["LCP", "INP", "CLS", "FCP", "TTFB"]
    value: float = Field(ge=0, le=600000)
    route: str = Field(default="/", max_length=80, pattern=r"^[A-Za-z0-9/_\-:.\[\]]*$")
    connection: str | None = Field(default=None, max_length=12)   # 4g / 3g / 2g / slow-2g


@router.post("/telemetry/vitals", status_code=204, response_class=Response, dependencies=[Depends(rate_limit(bucket="telemetry:vitals", max_requests=60, window_seconds=60, per="ip"))])
async def report_vital(payload: Vital) -> Response:
    try:
        r = _get_client()
        sample = f"{payload.value:.3f}"
        async with r.pipeline(transaction=False) as p:
            for key in (f"vitals:{payload.name}:*", f"vitals:{payload.name}:{payload.route}"):
                p.lpush(key, sample); p.ltrim(key, 0, _KEEP - 1); p.expire(key, _TTL)
            if payload.connection:
                key = f"vitals:{payload.name}:conn:{payload.connection}"
                p.lpush(key, sample); p.ltrim(key, 0, _KEEP - 1); p.expire(key, _TTL)
            p.sadd(f"vitals:routes:{payload.name}", payload.route); p.expire(f"vitals:routes:{payload.name}", _TTL)
            await p.execute()
    except Exception:  # noqa: BLE001 - monitoring must never break the app
        pass
    return Response(status_code=204)


def _pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def _summary(name: str, raw: list[str]) -> dict[str, Any]:
    vals = [float(x) for x in raw]
    good, poor = _THRESHOLDS[name]
    p75 = _pct(vals, 0.75)
    return {"samples": len(vals), "p50": round(_pct(vals, 0.5), 3), "p75": round(p75, 3), "p95": round(_pct(vals, 0.95), 3), "rating": "good" if p75 <= good else "poor" if p75 > poor else "needs-improvement"}


@router.get("/admin/analytics/web-vitals", dependencies=[Depends(require_admin_permission("analytics:view"))])
async def web_vitals(by: Literal["metric", "route", "connection"] = Query(default="metric")) -> dict[str, Any]:
    r = _get_client()
    out: dict[str, Any] = {}
    for name in _THRESHOLDS:
        overall = await r.lrange(f"vitals:{name}:*", 0, -1)
        if not overall:
            continue
        entry: dict[str, Any] = _summary(name, overall)
        if by == "route":
            routes = sorted(await r.smembers(f"vitals:routes:{name}"))
            entry["routes"] = {rt: _summary(name, v) for rt in routes if (v := await r.lrange(f"vitals:{name}:{rt}", 0, -1))}
        elif by == "connection":
            entry["connections"] = {c: _summary(name, v) for c in ("4g", "3g", "2g", "slow-2g") if (v := await r.lrange(f"vitals:{name}:conn:{c}", 0, -1))}
        out[name] = entry
    return {"metrics": out, "thresholds": {k: {"good": g, "poor": p} for k, (g, p) in _THRESHOLDS.items()}}
