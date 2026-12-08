"""Additional semantic MCP reads, with explicit visibility, units and pagination."""

from __future__ import annotations

from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from pydantic import Field

from warera_mcp.domain.models import ToolResult
from warera_mcp.mcp_server.context import ToolContext, call_id, runtime_of
from warera_mcp.mcp_server.errors import tool_errors
from warera_mcp.mcp_server.responses import success_result
from warera_mcp.mcp_server.tools.base import (
    READ_ONLY_ANNOTATIONS,
    MediumLimit,
    OpaqueCursor,
    OptionalIdentifier,
    PlayerContextInput,
    RequiredIdentifier,
    player_context_credentials,
)

Offset = Annotated[
    int,
    Field(
        ge=0, le=100_000, description="Local offset in the returned snapshot; not an API cursor."
    ),
]
GlobalRankingType = Literal[
    "weeklyCountryDamages",
    "weeklyCountryDamagesPerCitizen",
    "countryRegionDiff",
    "countryDevelopment",
    "countryActivePopulation",
    "countryDamages",
    "countryWealth",
    "countryBounty",
    "weeklyUserDamages",
    "userDamages",
    "userWealth",
    "userLevel",
    "userReferrals",
    "userSubscribers",
    "userTerrain",
    "userPremiumMonths",
    "userPremiumGifts",
    "userCasesOpened",
    "userGemsPurchased",
    "userBounty",
    "userMercenaryEarnings",
    "userSkinsOwned",
    "userMilestoneTiers",
    "userMissionsClaimed",
    "userWelcomeGifts",
    "muWeeklyDamages",
    "muDamages",
    "muTerrain",
    "muWealth",
    "muBounty",
    "muMercenaryEarnings",
    "muReputation",
    "allianceInitialDevelopment",
    "allianceDevelopment",
    "allianceWeeklyDamages",
    "allianceDamages",
    "alliancePopulation",
    "allianceWeeklyDamagesPerCitizen",
]


def respond(ctx: ToolContext, result: ToolResult, operation: str, summary: str) -> CallToolResult:
    return success_result(
        result,
        operation=operation,
        summary=summary,
        max_bytes=runtime_of(ctx).settings.max_output_bytes,
    )


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="get_global_ranking",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Page a global country/user/alliance/MU ranking by ranking_type, best first. "
            "Returns entity IDs, reported value/rank/tier, tier thresholds and the reported "
            "total number of ranked entities. Pages cover the WHOLE ranking: follow "
            "page.next_cursor with the same ranking_type and country_id. country_id restricts "
            "user/MU rankings to one country. No historical week selector exists. Wealth is not "
            "inventory, and per-citizen metrics keep their own units. Use get_ranking_position "
            "to find where one entity stands."
        ),
    )
    @tool_errors("get_global_ranking")
    async def get_global_ranking(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        ranking_type: GlobalRankingType,
        country_id: OptionalIdentifier = None,
        cursor: OpaqueCursor = None,
        limit: MediumLimit = 10,
    ) -> CallToolResult:
        result = await runtime_of(ctx).services.global_rankings.get_global_ranking(
            ranking_type=ranking_type,
            limit=limit,
            cursor=cursor,
            country_id=country_id,
            credentials=player_context_credentials(player_context),
            correlation_id=call_id(ctx),
        )
        total = (
            f" of {result.reported_total_count}" if result.reported_total_count is not None else ""
        )
        return respond(ctx, result, "get_global_ranking", f"{len(result.entries)} entries{total}")

    @mcp.tool(
        name="get_ranking_position",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Find where one entity (country, player, alliance or MU ID matching ranking_type) "
            "stands in a global ranking, with the neighbouring rows above and below. "
            "entity_entry is absent when the entity is not ranked. country_id restricts "
            "user/MU rankings to one country."
        ),
    )
    @tool_errors("get_ranking_position")
    async def get_ranking_position(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        ranking_type: GlobalRankingType,
        entity_id: RequiredIdentifier,
        country_id: OptionalIdentifier = None,
    ) -> CallToolResult:
        result = await runtime_of(ctx).services.global_rankings.get_ranking_position(
            ranking_type=ranking_type,
            entity_id=entity_id,
            country_id=country_id,
            credentials=player_context_credentials(player_context),
            correlation_id=call_id(ctx),
        )
        rank = result.entity_entry.rank if result.entity_entry else None
        summary = f"{entity_id} rank {rank}" if rank is not None else f"{entity_id} not ranked"
        return respond(ctx, result, "get_ranking_position", summary)

    @mcp.tool(
        name="get_ranking_history",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get one entity's daily history in a global ranking (country, player, alliance "
            "or MU ID matching ranking_type) over 7d, 30d, 90d or 1y: rank and value per day, "
            "first/last value, change and best/worst rank. include_all_rankings adds the "
            "entity's rank in every other ranking for about the last 11 days. Use it for "
            "trends such as a country's wealth or development over time; it does not give "
            "intraday values."
        ),
    )
    @tool_errors("get_ranking_history")
    async def get_ranking_history(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        ranking_type: GlobalRankingType,
        entity_id: RequiredIdentifier,
        range: Literal["7d", "30d", "90d", "1y"] = "30d",
        include_all_rankings: bool = False,
    ) -> CallToolResult:
        result = await runtime_of(ctx).services.global_rankings.get_ranking_history(
            ranking_type=ranking_type,
            entity_id=entity_id,
            range_=range,
            include_all_rankings=include_all_rankings,
            credentials=player_context_credentials(player_context),
            correlation_id=call_id(ctx),
        )
        summary = f"{len(result.points)} daily points of {ranking_type} for {entity_id}"
        if result.value_change_fraction is not None:
            summary += f" ({result.value_change_fraction:+.0%})"
        return respond(ctx, result, "get_ranking_history", summary)
