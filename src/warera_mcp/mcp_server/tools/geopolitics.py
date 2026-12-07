"""Diplomacy, blocs, strategic resources, unrest and combat-buff MCP tools."""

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
    SAFE_TEXT_PATTERN,
    OpaqueCursor,
    OptionalIdentifier,
    PlayerContextInput,
    RequiredIdentifier,
)

#: Upper bound of player profiles one buff scan may read.
MAX_SCAN_PLAYERS = 3000


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="get_country_diplomacy",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get a country's diplomatic position with names resolved: alliance, sworn enemy, "
            "defensive pacts (damage bonus and damage dealt), allies, current wars and the "
            "game's still-running no-attack timers. Timers are not signed treaties, and "
            "player-made agreements outside the game are not visible."
        ),
    )
    @tool_errors("get_country_diplomacy")
    async def get_country_diplomacy(
        ctx: ToolContext, player_context: PlayerContextInput, country_id: RequiredIdentifier
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        result = await runtime.services.geopolitics.get_country_diplomacy(
            country_id=country_id, correlation_id=call_id(ctx)
        )
        summary = (
            f"Diplomacy of {result.country.name or country_id}: "
            f"{len(result.defensive_pacts)} pacts, {len(result.wars_with)} wars"
        )
        return success_result(
            result,
            summary=summary,
            operation="get_country_diplomacy",
            max_bytes=runtime.settings.max_output_bytes,
        )

    @mcp.tool(
        name="get_strategic_resources",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get the strategic-resource regions a country's bloc (or one alliance) holds, "
            "with region and owner names, and the bonuses the game grants for them (skills, "
            "production, development). Give exactly one of country_id or alliance_id. It does "
            "not rank which regions to conquer next."
        ),
    )
    @tool_errors("get_strategic_resources")
    async def get_strategic_resources(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        country_id: OptionalIdentifier = None,
        alliance_id: OptionalIdentifier = None,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        result = await runtime.services.geopolitics.get_strategic_resources(
            country_id=country_id, alliance_id=alliance_id, correlation_id=call_id(ctx)
        )
        return success_result(
            result,
            summary=f"{len(result.resources)} strategic resources held by the {result.scope} bloc",
            operation="get_strategic_resources",
            max_bytes=runtime.settings.max_output_bytes,
        )

    @mcp.tool(
        name="search_alliances",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "List alliances with their member countries (names resolved), leader and "
            "development, optionally filtered by name. include_unaligned adds every country "
            "in no alliance, for a whole-world bloc picture. It does not list wars between "
            "blocs; use get_country_diplomacy for that."
        ),
    )
    @tool_errors("search_alliances")
    async def search_alliances(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        search: Annotated[
            str | None, Field(default=None, max_length=64, pattern=SAFE_TEXT_PATTERN)
        ] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
        cursor: OpaqueCursor = None,
        include_unaligned: bool = False,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        result = await runtime.services.geopolitics.search_alliances(
            limit=limit,
            cursor=cursor,
            search=search,
            include_unaligned=include_unaligned,
            correlation_id=call_id(ctx),
        )
        return success_result(
            result,
            summary=f"{len(result.alliances)} alliances",
            operation="search_alliances",
            max_bytes=runtime.settings.max_output_bytes,
        )

    @mcp.tool(
        name="get_country_unrest",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Get a country's unrest bar (revolution pressure), its fill fraction and "
            "revolution cooldown, plus one page of 10 recent signed contributions with the "
            "contributing user IDs. Page totals cover only that page, not the whole history."
        ),
    )
    @tool_errors("get_country_unrest")
    async def get_country_unrest(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        country_id: RequiredIdentifier,
        page: Annotated[int, Field(ge=1, le=1000)] = 1,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        result = await runtime.services.geopolitics.get_country_unrest(
            country_id=country_id, page=page, correlation_id=call_id(ctx)
        )
        fill = f"{result.fill_fraction:.0%}" if result.fill_fraction is not None else "unknown"
        return success_result(
            result,
            summary=f"Unrest of {country_id}: {fill} full",
            operation="get_country_unrest",
            max_bytes=runtime.settings.max_output_bytes,
        )

    @mcp.tool(
        name="get_combat_buffs",
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Scan the citizens of a country, or of every country in an alliance, for active "
            "pill buffs and debuffs: counts among recently active players, share of active "
            "attack power that is buffed, when buffs and debuffs end, busiest military units "
            "and strongest affected players. Reads one profile per player (bounded by "
            "max_players), so it is slower than other tools and not a damage forecast."
        ),
    )
    @tool_errors("get_combat_buffs")
    async def get_combat_buffs(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        country_id: OptionalIdentifier = None,
        alliance_id: OptionalIdentifier = None,
        max_players: Annotated[int, Field(ge=1, le=MAX_SCAN_PLAYERS)] = 400,
        active_within_hours: Annotated[int, Field(ge=1, le=168)] = 24,
        top: Annotated[int, Field(ge=1, le=25)] = 10,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        result = await runtime.services.geopolitics.get_combat_buffs(
            country_id=country_id,
            alliance_id=alliance_id,
            max_players=max_players,
            active_within_hours=active_within_hours,
            top=top,
            correlation_id=call_id(ctx),
        )
        totals = result.totals
        return success_result(
            result,
            summary=(
                f"{totals.buffed_active} buffed and {totals.debuffed_active} debuffed of "
                f"{totals.active} active players ({totals.scanned} scanned)"
            ),
            operation="get_combat_buffs",
            max_bytes=runtime.settings.max_output_bytes,
        )


__all__ = ["MAX_SCAN_PLAYERS", "register"]
