"""Manager job market MCP tools (v0.27+ replacement of the worker job market)."""

from __future__ import annotations

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from pydantic import Field

from warera_mcp.domain.models import ToolResult
from warera_mcp.mcp_server.context import ToolContext, call_id, runtime_of
from warera_mcp.mcp_server.errors import tool_errors
from warera_mcp.mcp_server.responses import success_result
from warera_mcp.mcp_server.tools.base import (
    READ_ONLY_ANNOTATIONS,
    OpaqueCursor,
    OptionalIdentifier,
    PlayerContextInput,
    RequiredIdentifier,
    player_context_credentials,
)


def respond(ctx: ToolContext, result: ToolResult, operation: str, summary: str) -> CallToolResult:
    return success_result(
        result,
        operation=operation,
        summary=summary,
        max_bytes=runtime_of(ctx).settings.max_output_bytes,
    )


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="get_manager_market",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get one page of open MANAGER positions plus the game's allowed hourly manager wage "
            "range. Since v0.27 the worker job market no longer exists: companies run on NPC "
            "employees, and managing another player's company is the only player job. Each "
            "offer reports hourly wage per Management skill point, the max hourly wage and the "
            "minimum Management level. Wages are money per hour as reported. Filter by "
            "region_id or country_id; follow page.next_cursor with identical filters. Offers do "
            "not prove a player is eligible; use get_company_manager for one company."
        ),
    )
    @tool_errors("get_manager_market")
    async def get_manager_market(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        region_id: OptionalIdentifier = None,
        country_id: OptionalIdentifier = None,
        cursor: OpaqueCursor = None,
        limit: Annotated[int, Field(ge=1, le=20, description="Offers per page (1-20).")] = 10,
    ) -> CallToolResult:
        result = await runtime_of(ctx).services.workforce.get_manager_market(
            limit=limit,
            region_id=region_id,
            country_id=country_id,
            cursor=cursor,
            credentials=player_context_credentials(player_context),
            correlation_id=call_id(ctx),
        )
        summary = f"{len(result.offers)} manager offers"
        if result.wage_range is not None and result.wage_range.average is not None:
            summary += f" (average hourly wage {result.wage_range.average})"
        return respond(ctx, result, "get_manager_market", summary)

    @mcp.tool(
        name="get_company_manager",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get the manager hired by one company and/or its open manager offer. The manager "
            "record reports Management level, hourly wage, production bonus (fraction), accrued "
            "and total earnings, unpaid hours and contract lock dates. Neither side can end the "
            "contract before can_end_at. Both empty means the company has no manager and is not "
            "hiring one. NPC employees are not exposed by the public API."
        ),
    )
    @tool_errors("get_company_manager")
    async def get_company_manager(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        company_id: RequiredIdentifier,
    ) -> CallToolResult:
        result = await runtime_of(ctx).services.workforce.get_company_manager(
            company_id=company_id,
            credentials=player_context_credentials(player_context),
            correlation_id=call_id(ctx),
        )
        state = (
            "hired manager"
            if result.manager
            else "open manager offer"
            if result.open_offer
            else "no manager"
        )
        return respond(ctx, result, "get_company_manager", f"Company {company_id}: {state}")
