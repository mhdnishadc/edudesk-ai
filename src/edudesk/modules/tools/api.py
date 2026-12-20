"""Read-only view of the tool catalogue for the console."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from edudesk.modules.tenants.deps import CurrentTenant
from edudesk.modules.tools import catalog  # noqa: F401 - registers the tools
from edudesk.modules.tools.registry import all_tools

router = APIRouter(prefix="/v1/tools", tags=["tools"])


@router.get("")
def list_tools(tenant: CurrentTenant) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "side_effecting": t.side_effecting,
            "parameters": t.json_schema(),
        }
        for t in all_tools()
    ]
