"""Global ranking reads: cursor pages over the full ranking and an entity's position."""

from __future__ import annotations

from warera_mcp import errors
from warera_mcp.application.common import (
    ServiceRuntime,
    UpstreamCaller,
)
from warera_mcp.auth.credentials import PlayerRequestContext
from warera_mcp.domain.extended_models import (
    GlobalRankingResult,
    RankingPositionResult,
)
from warera_mcp.domain.extended_normalization import (
    global_ranking_entry,
    object_rows,
    overflow_warning,
    ranking_entity_kind,
    require_object,
)
from warera_mcp.domain.normalization import page_info, profile_numeric_map
from warera_mcp.warera.client import UpstreamRead


class GlobalRankingService:
    def __init__(self, caller: UpstreamCaller, runtime: ServiceRuntime) -> None:
        self._caller = caller
        self._runtime = runtime

    async def _read(
        self,
        operation: str,
        procedure: str,
        params: dict[str, object],
        credentials: PlayerRequestContext | None,
        correlation_id: str | None,
    ) -> UpstreamRead:
        return await self._caller.read(
            operation, procedure, params, credentials=credentials, correlation_id=correlation_id
        )

    @staticmethod
    def _entity(ranking_type: str, operation: str) -> str:
        entity = ranking_entity_kind(ranking_type)
        if entity is None:
            raise errors.invalid_input("unknown ranking type", operation)
        return entity

    async def get_global_ranking(
        self,
        *,
        ranking_type: str,
        limit: int,
        cursor: str | None = None,
        country_id: str | None = None,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> GlobalRankingResult:
        entity = self._entity(ranking_type, "get_global_ranking")
        params: dict[str, object] = {"rankingType": ranking_type, "limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        if country_id is not None:
            params["countryId"] = country_id
        read = await self._read(
            "get_global_ranking", "ranking.getRankingPage", params, credentials, correlation_id
        )
        r = require_object(read.data)
        rows = object_rows(r.raw("items"))
        meta = r.child("ranking")
        return GlobalRankingResult(
            observed_at=read.observed_at,
            warnings=[overflow_warning("ranking")] if len(rows) > limit else [],
            partial=len(rows) > limit,
            ranking_type=ranking_type,
            entity_type=entity,
            country_id=country_id,
            entries=[global_ranking_entry(row, entity) for row in rows[:limit]],
            tier_values=profile_numeric_map(meta.raw("tierValues")) if meta else None,
            reported_total_count=meta.integer("count") if meta else None,
            ranking_updated_at=meta.timestamp("updatedAt") if meta else None,
            page=page_info(read.data),
        )

    async def get_ranking_position(
        self,
        *,
        ranking_type: str,
        entity_id: str,
        country_id: str | None = None,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> RankingPositionResult:
        entity = self._entity(ranking_type, "get_ranking_position")
        params: dict[str, object] = {"rankingType": ranking_type, "entityId": entity_id}
        if country_id is not None:
            params["countryId"] = country_id
        read = await self._read(
            "get_ranking_position",
            "ranking.getRankingAround",
            params,
            credentials,
            correlation_id,
        )
        rows = [global_ranking_entry(row, entity) for row in object_rows(read.data)]
        own = next((row for row in rows if row.entity_id == entity_id), None)
        warnings = []
        if own is None:
            warnings.append(
                "entity is not ranked in this ranking (or not in the country filter); "
                "neighbours, if any, are the closest reported rows"
            )
        return RankingPositionResult(
            observed_at=read.observed_at,
            warnings=warnings,
            ranking_type=ranking_type,
            entity_type=entity,
            entity_id=entity_id,
            entity_entry=own,
            neighbours=[row for row in rows if row.entity_id != entity_id],
        )
