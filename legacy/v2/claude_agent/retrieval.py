"""Retrieval layer: pick relevant table metadata + jargon by keyword match.

Why this exists (and the root agent.py doesn't have it):
  * `metadata/index.yaml` was *designed* for retrieval — its header says
    "Planner loads ONLY this file at startup". We honor that.
  * Substring matching the data dictionary is deterministic, free, instant —
    no need for an LLM call to do what `synonyms` lists already encode.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
# Override via env so the agent can point at bootstrap-generated metadata
# without touching the curated `metadata/` folder.
METADATA_DIR = Path(os.getenv("METADATA_DIR") or (ROOT / "metadata"))
INDEX_PATH = METADATA_DIR / "index.yaml"
DICT_PATH = Path(os.getenv("DATA_DICT_PATH") or (ROOT / "data_dictionary.json"))

_WORD = re.compile(r"[a-z0-9_]+")


def _tokenize(s: str) -> set[str]:
    return set(_WORD.findall(s.lower()))


# ---------------------------------------------------------------------------
# Table routing
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_index() -> list[dict]:
    with INDEX_PATH.open() as f:
        return yaml.safe_load(f)["tables"]


def pick_tables(question: str, max_tables: int = 3) -> list[str]:
    """Score each table by keyword overlap with the question, return top-N.

    Always returns at least one table — if zero match, return the two fact
    tables most likely to be relevant (sts_dsr_meeting and sts_dsr_sales).
    """
    q_tokens = _tokenize(question)
    scored: list[tuple[int, str]] = []
    for t in load_index():
        kws = {k.lower() for k in t.get("keywords", [])}
        # token-level overlap on keyword strings
        kw_tokens = set()
        for k in kws:
            kw_tokens |= _tokenize(k)
        score = len(q_tokens & kw_tokens)
        # +1 if table name itself appears in the question
        if t["name"] in question.lower():
            score += 2
        if score > 0:
            scored.append((score, t["name"]))
    scored.sort(reverse=True)
    if not scored:
        # safe default — fact tables that cover the most common questions
        return ["sts_dsr_meeting", "sts_dsr_sales", "employee"][:max_tables]
    picked = [name for _, name in scored[:max_tables]]
    # employee is needed whenever the question mentions a person/rep/manager
    if any(w in question.lower() for w in ["rep", "name", "who", "manager", "employee", "person"]):
        if "employee" not in picked and len(picked) < max_tables:
            picked.append("employee")
    return picked


@lru_cache(maxsize=16)
def load_table_yaml(name: str) -> str:
    """Return the raw YAML text for a single table — cheap, file-system cached."""
    path = METADATA_DIR / "tables" / f"{name}.yaml"
    return path.read_text() if path.exists() else ""


def build_table_context(tables: list[str]) -> str:
    """Concatenate the relevant table YAMLs for the SQL prompt."""
    chunks = []
    for t in tables:
        body = load_table_yaml(t)
        if body:
            chunks.append(f"# --- {t} ---\n{body}")
    return "\n\n".join(chunks)


# ---------------------------------------------------------------------------
# Jargon — pure substring match, no LLM call
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_dictionary() -> dict[str, dict]:
    with DICT_PATH.open() as f:
        raw = json.load(f)
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def match_jargon(question: str) -> list[dict[str, Any]]:
    """Find dictionary entries whose phrase or synonym appears in the question."""
    q = f" {question.lower()} "
    matches: list[dict[str, Any]] = []
    for phrase, entry in load_dictionary().items():
        candidates = [phrase] + entry.get("synonyms", [])
        for c in candidates:
            # word-ish boundary on either side to avoid 'today' matching 'todays'
            if re.search(rf"(?<![a-z]){re.escape(c.lower())}(?![a-z])", q):
                matches.append({
                    "phrase": phrase,
                    "matched_via": c,
                    "sql_fragment": entry["sql_fragment"],
                    "applies_to": entry["applies_to"],
                    "description": entry.get("description", ""),
                })
                break
    return matches
