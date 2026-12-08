"""Country public-finance MCP tool."""

from __future__ import annotations

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from pydantic import Field

from warera_mcp.mcp_server.context import ToolContext, call_id, runtime_of
from warera_mcp.mcp_server.errors import tool_errors
from warera_mcp.mcp_server.responses import success_result
from warera_mcp.mcp_server.tools.base import (
    READ_ONLY_ANNOTATIONS,
    PlayerContextInput,
    RequiredIdentifier,
)


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="get_country_finances",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get a country's public finances in one call: treasury, wealth, tax rates, hourly "
            "income breakdown, state-army spending (totals by kind, biggest military units, "
            "latest ledger rows), sponsored military units, and cumulative donations with the "
            "largest donors. Spending totals cover the ledger since mid-November 2026; "
            "donations are lifetime totals per donor, not recent income. For region-level "
            "income use get_country_overview with include_regions."
        ),
    )
    @tool_errors("get_country_finances")
    async def get_country_finances(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        country_id: RequiredIdentifier,
        top_units: Annotated[int, Field(ge=1, le=50)] = 10,
        top_donors: Annotated[int, Field(ge=1, le=50)] = 10,
        recent_expenses: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        result = await runtime.services.finances.get_country_finances(
            country_id=country_id,
            top_units=top_units,
            top_donors=top_donors,
            recent_expenses=recent_expenses,
            correlation_id=call_id(ctx),
        )
        income = (result.hourly_income or {}).get("total")
        summary = f"Finances of {result.country.name or country_id}"
        if income is not None:
            summary += f": {income:.1f} coins/hour income"
        if result.treasury is not None:
            summary += f", treasury {result.treasury:.0f}"
        return success_result(
            result,
            summary=summary,
            operation="get_country_finances",
            max_bytes=runtime.settings.max_output_bytes,
        )


__all__ = ["register"]
