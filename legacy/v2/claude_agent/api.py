"""HTTP wrapper around execute_sql so other services / teammates can call the DB.

Run:
    uvicorn claude_agent.api:app --host 0.0.0.0 --port 8000 --reload

Endpoints:
    GET  /health         → {"ok": true, "rows_cap": 500, "timeout_ms": 5000}
    GET  /schema         → live DDL text (one shot, cached)
    POST /sql            → run a SELECT/WITH, return rows + cols + error

Auth (optional but recommended): set API_TOKEN in .env. If set, every request
to /sql and /schema must include  Authorization: Bearer <API_TOKEN>.
If API_TOKEN is empty, the API is open (fine for hackathon LAN, NOT for prod).

Open API docs: http://<host>:8000/docs  (FastAPI generates this for free).
"""
from __future__ import annotations

import os
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .db import ROW_LIMIT, STATEMENT_TIMEOUT_MS, execute_sql, live_schema

load_dotenv()

API_TOKEN = os.getenv("API_TOKEN", "").strip()

app = FastAPI(
    title="ADA · DB Exposure API",
    description="Read-only SQL execution endpoint for the Autonomous Data Analyst.",
    version="1.0.0",
)

# Allow any origin during the hackathon. Lock down before prod.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def auth(authorization: str | None = Header(default=None)) -> None:
    """Bearer-token check. No-op if API_TOKEN is unset."""
    if not API_TOKEN:
        return
    expected = f"Bearer {API_TOKEN}"
    if authorization != expected:
        raise HTTPException(status_code=401, detail="Missing or invalid bearer token.")


class SQLRequest(BaseModel):
    query: str = Field(..., description="A single SELECT or WITH query.", min_length=1)


class SQLResponse(BaseModel):
    ok: bool
    rows: list[dict[str, Any]] = []
    columns: list[str] = []
    row_count: int = 0
    truncated: bool = False
    error: str | None = None


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "rows_cap": ROW_LIMIT,
        "timeout_ms": STATEMENT_TIMEOUT_MS,
        "auth_required": bool(API_TOKEN),
    }


@app.get("/schema", dependencies=[Depends(auth)])
def schema() -> dict:
    """Live DDL text — handy for the retrieval / SQL-generation side."""
    return {"schema": live_schema()}


@app.post("/sql", response_model=SQLResponse, dependencies=[Depends(auth)])
def sql(req: SQLRequest) -> SQLResponse:
    """Run one read-only SQL query. The same execute_sql the in-process agent uses."""
    return SQLResponse(**execute_sql(req.query))
