"""Budget and loop-limit enforcement helpers."""

from __future__ import annotations

import time

from maintidoc.agent.state import BudgetDict


def init_budget(
    max_mcp_calls: int = 3,
    max_llm_calls: int = 6,
    max_auto_seconds: float = 60.0,
) -> BudgetDict:
    return {
        "mcp_calls": 0,
        "llm_calls": 0,
        "started_at": time.monotonic(),
        "max_mcp_calls": max_mcp_calls,
        "max_llm_calls": max_llm_calls,
        "max_auto_seconds": max_auto_seconds,
        "exceeded_reason": None,
    }


def check_llm_budget(budget: BudgetDict, needed: int = 1) -> tuple[bool, str | None]:
    elapsed = time.monotonic() - budget["started_at"]
    if elapsed >= budget["max_auto_seconds"]:
        return False, f"Budget temps dépassé ({elapsed:.1f}s >= {budget['max_auto_seconds']}s)."
    if budget["llm_calls"] + needed > budget["max_llm_calls"]:
        return False, f"Budget appels modèle dépassé ({budget['llm_calls']}/{budget['max_llm_calls']})."
    return True, None


def check_mcp_budget(budget: BudgetDict, needed: int = 1) -> tuple[bool, str | None]:
    elapsed = time.monotonic() - budget["started_at"]
    if elapsed >= budget["max_auto_seconds"]:
        return False, f"Budget temps dépassé ({elapsed:.1f}s >= {budget['max_auto_seconds']}s)."
    if budget["mcp_calls"] + needed > budget["max_mcp_calls"]:
        return False, f"Budget appels MCP dépassé ({budget['mcp_calls']}/{budget['max_mcp_calls']})."
    return True, None
