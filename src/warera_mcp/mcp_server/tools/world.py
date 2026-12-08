"""World-facing MCP tools: country overview, region detail, current wars."""

from __future__ import annotations

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from pydantic import Field

from warera_mcp.mcp_server.context import ToolContext, call_id, runtime_of
from warera_mcp.mcp_server.errors import tool_errors
from warera_mcp.mcp_server.responses import quoted, success_result
from warera_mcp.mcp_server.tools.base import (
    READ_ONLY_ANNOTATIONS,
    SAFE_TEXT_PATTERN,
    OptionalIdentifier,
    PlayerContextInput,
    player_context_credentials,
)

GET_COUNTRY_OVERVIEW_DESCRIPTION = (
    "Get selected verified facts about a country (taxes, hourly income breakdown, treasury, "
    "wealth, development, unrest) plus, optionally, its regions. With include_regions it also "
    "returns an economy summary over every held region: income split into core and conquered "
    "regions, companies and employees, and the country's core regions now held by others. Regions "
    "are listed highest income first. Names are matched exactly and case-insensitively, and this "
    "is a current snapshot only. It does not report war relationships — use get_country_wars for "
    "those."
)

GET_REGION_DESCRIPTION = (
    "Get a region's detail by id or exact name: population, residents, development, hourly "
    "income breakdown, strategic resource, company/employee counts, climate and optionally its "
    "country. Region names repeat across countries, so ambiguous matches are "
    "rejected and reported instead of guessed. It does not recommend where to build."
)

GET_COUNTRY_WARS_DESCRIPTION = (
    "Show the countries this country is currently listed as at war with, plus its active battles. "
    "This is a current snapshot from the country's war relationship field, not a war-history or "
    "treaty report; an empty result is not proof that no battles ever occurred."
)


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        name="get_country_overview",
        description=GET_COUNTRY_OVERVIEW_DESCRIPTION,
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @tool_errors("get_country_overview")
    async def get_country_overview(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        country_id: OptionalIdentifier = None,
        country_name: Annotated[
            str | None,
            Field(
                default=None,
                max_length=64,
                pattern=SAFE_TEXT_PATTERN,
                description="Exact country name.",
            ),
        ] = None,
        include_regions: Annotated[
            bool,
            Field(
                default=False,
                description="Also list the country's regions and its economy summary.",
            ),
        ] = False,
        limit_regions: Annotated[
            int, Field(ge=1, le=20, default=10, description="Maximum regions to list (1-20).")
        ] = 10,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        credentials = player_context_credentials(player_context)
        result = await runtime.services.world.get_country_overview(
            country_id=country_id,
            country_name=country_name,
            include_regions=include_regions,
            limit_regions=limit_regions,
            credentials=credentials,
            correlation_id=call_id(ctx),
        )
        summary = f"Country {quoted(result.country.name or result.country.id)}"
        if result.country.population is not None:
            summary += f" (population {result.country.population})"
        if result.regions is not None:
            summary += f"; {len(result.regions)} regions listed"
        return success_result(
            result,
            summary=summary,
            operation="get_country_overview",
            max_bytes=runtime.settings.max_output_bytes,
        )

    @mcp.tool(
        name="get_region", description=GET_REGION_DESCRIPTION, annotations=READ_ONLY_ANNOTATIONS
    )
    @tool_errors("get_region")
    async def get_region(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        region_id: OptionalIdentifier = None,
        region_name: Annotated[
            str | None,
            Field(
                default=None,
                max_length=64,
                pattern=SAFE_TEXT_PATTERN,
                description="Exact region name.",
            ),
        ] = None,
        include_country: Annotated[
            bool, Field(default=True, description="Also resolve the linked country.")
        ] = True,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        credentials = player_context_credentials(player_context)
        result = await runtime.services.world.get_region(
            region_id=region_id,
            region_name=region_name,
            include_country=include_country,
            credentials=credentials,
            correlation_id=call_id(ctx),
        )
        summary = f"Region {quoted(result.region.name or result.region.id)}"
        if result.country is not None and result.country.name:
            summary += f" in {quoted(result.country.name)}"
        return success_result(
            result,
            summary=summary,
            operation="get_region",
            max_bytes=runtime.settings.max_output_bytes,
        )

    @mcp.tool(
        name="get_country_wars",
        description=GET_COUNTRY_WARS_DESCRIPTION,
        annotations=READ_ONLY_ANNOTATIONS,
    )
    @tool_errors("get_country_wars")
    async def get_country_wars(
        ctx: ToolContext,
        player_context: PlayerContextInput,
        country_id: OptionalIdentifier = None,
        country_name: Annotated[
            str | None,
            Field(
                default=None,
                max_length=64,
                pattern=SAFE_TEXT_PATTERN,
                description="Exact country name.",
            ),
        ] = None,
        include_active_battles: Annotated[
            bool,
            Field(default=True, description="Also fetch active battles involving the country."),
        ] = True,
        limit_battles: Annotated[
            int, Field(ge=1, le=10, default=5, description="Maximum active battles (1-10).")
        ] = 5,
    ) -> CallToolResult:
        runtime = runtime_of(ctx)
        credentials = player_context_credentials(player_context)
        result = await runtime.services.world.get_country_wars(
            country_id=country_id,
            country_name=country_name,
            include_active_battles=include_active_battles,
            limit_battles=limit_battles,
            credentials=credentials,
            correlation_id=call_id(ctx),
        )
        summary = (
            f"{quoted(result.country.name or result.country.id)} is at war with "
            f"{len(result.opponents)} countr{'y' if len(result.opponents) == 1 else 'ies'}"
        )
        if result.active_battles is not None:
            summary += f"; {len(result.active_battles)} active battles in this page"
            battle_lines: list[str] = []
            for battle in result.active_battles:
                attacker = battle.attacker
                defender = battle.defender
                attacker_name = (attacker.country_name if attacker else None) or (
                    attacker.country_id if attacker else "?"
                )
                defender_name = (defender.country_name if defender else None) or (
                    defender.country_id if defender else "?"
                )
                battle_lines.append(f"{attacker_name} vs {defender_name}")
            if battle_lines:
                summary += ": " + "; ".join(battle_lines)
        return success_result(
            result,
            summary=summary,
            operation="get_country_wars",
            max_bytes=runtime.settings.max_output_bytes,
            summary_limit=4_000,
        )


__all__ = [
    "GET_COUNTRY_OVERVIEW_DESCRIPTION",
    "GET_COUNTRY_WARS_DESCRIPTION",
    "GET_REGION_DESCRIPTION",
    "register",
]
