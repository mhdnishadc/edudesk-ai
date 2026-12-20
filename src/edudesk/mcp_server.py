"""MCP server: `edudesk mcp serve` exposes the support tools to MCP clients
(Claude Desktop, Claude Code, an IDE agent) for human support staff.

Bound to one tenant, authenticated by its API key (EDUDESK_API_KEY), so a client can
never reach another school's data. Only read-only tools are exposed: changes to money
go through a ticket and the approval workflow, never through an ad-hoc call. Every call
is written to the tool_calls audit log, like the agents' calls.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from edudesk.core.db import session_scope
from edudesk.modules.tenants.service import TenantContext, authenticate_api_key
from edudesk.modules.tools import catalog
from edudesk.modules.tools.registry import ToolContext, execute_read_only


def _call(tenant: TenantContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
    clean = {k: v for k, v in args.items() if v is not None}
    with session_scope() as s:
        call = execute_read_only(s, ToolContext(tenant=tenant, actor="mcp"), name, clean)
        return call.result or {}


def build_server(api_key: str) -> Any:
    from mcp.server.mcpserver import MCPServer

    with session_scope() as s:
        tenant = authenticate_api_key(s, api_key)
    if tenant is None:
        raise SystemExit("EDUDESK_API_KEY is not a valid tenant API key")

    server = MCPServer(
        "edudesk",
        instructions=(
            f"Support tools for school '{tenant.slug}'. Read-only: fee status, attendance, "
            "and recent tickets. Refunds and fee corrections are raised on a ticket and "
            "approved by a finance admin in the EduDesk console."
        ),
    )

    @server.tool(description=catalog.GET_FEE_STATUS.description)
    def get_fee_status(
        admission_no: Annotated[str | None, Field(description="e.g. GA-2291")] = None,
        payment_reference: Annotated[str | None, Field(description="e.g. PG-88412")] = None,
    ) -> dict[str, Any]:
        return _call(
            tenant,
            "get_fee_status",
            {"admission_no": admission_no, "payment_reference": payment_reference},
        )

    @server.tool(description=catalog.GET_ATTENDANCE.description)
    def get_attendance(
        admission_no: str | None = None,
        block: Literal["primary", "secondary"] | None = None,
        days: Annotated[int, Field(ge=1, le=120)] = 30,
    ) -> dict[str, Any]:
        return _call(
            tenant, "get_attendance", {"admission_no": admission_no, "block": block, "days": days}
        )

    @server.tool(description=catalog.SEARCH_TICKETS.description)
    def search_tickets(query: str, limit: Annotated[int, Field(ge=1, le=20)] = 5) -> dict[str, Any]:
        return _call(tenant, "search_tickets", {"query": query, "limit": limit})

    return server
