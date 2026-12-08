"""Global ranking reads: cursor pages over the full ranking and an entity's position."""

from __future__ import annotations

from warera_mcp import errors
from warera_mcp.application.common import (
    ServiceRuntime,
    UpstreamCaller,
    composite_observed_at,
)
from warera_mcp.auth.credentials import PlayerRequestContext
from warera_mcp.domain.extended_models import (
    GlobalRankingResult,
    RankingHistoryPoint,
    RankingHistoryResult,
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
from warera_mcp.warera.schemas import as_mapping, as_sequence, record_of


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

    async def get_ranking_history(
        self,
        *,
        ranking_type: str,
        entity_id: str,
        range_: str,
        include_all_rankings: bool,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> RankingHistoryResult:
        operation = "get_ranking_history"
        entity = self._entity(ranking_type, operation)
        read = await self._read(
            operation,
            "rankingSnapshot.getHistory",
            {"rankingType": ranking_type, "entityId": entity_id, "range": range_},
            credentials,
            correlation_id,
        )
        reads = [read]
        warnings = [
            "one point per day from the game's daily ranking snapshots; value keeps the "
            "ranking's own unit (wealth, damage, development...)"
        ]
        days: list[str] | None = None
        ranks: dict[str, list[int | None]] | None = None
        if include_all_rankings:
            recent = await self._caller.try_read(
                operation,
                "rankingSnapshot.getEntityRecentRanks",
                {"entityId": entity_id},
                credentials=credentials,
                correlation_id=correlation_id,
            )
            if isinstance(recent, UpstreamRead):
                reads.append(recent)
                days, ranks = recent_ranks(recent.data)
            else:
                warnings.append("ranks in the other rankings were unavailable")
        points = history_points(read.data)
        values = [p.value for p in points if p.value is not None]
        rank_values = [p.rank for p in points if p.rank is not None]
        first = values[0] if values else None
        last = values[-1] if values else None
        change = last - first if first is not None and last is not None else None
        if not points:
            warnings.append("no snapshots: the entity is unranked here or the id is wrong")
        return RankingHistoryResult(
            observed_at=composite_observed_at(reads),
            warnings=warnings,
            ranking_type=ranking_type,
            entity_type=entity,
            entity_id=entity_id,
            range=range_,
            points=points,
            first_value=first,
            last_value=last,
            value_change=change,
            value_change_fraction=change / abs(first) if change is not None and first else None,
            best_rank=min(rank_values) if rank_values else None,
            worst_rank=max(rank_values) if rank_values else None,
            recent_days=days,
            recent_ranks=ranks,
        )


def history_points(payload: object) -> list[RankingHistoryPoint]:
    points: list[RankingHistoryPoint] = []
    for raw in as_sequence(payload) or []:
        row = record_of(raw)
        day = row.opt_str("day")
        if day is None:
            continue
        points.append(
            RankingHistoryPoint(
                day=day,
                rank=row.integer("rank"),
                value=row.num("value"),
                ranked_count=row.integer("count"),
            )
        )
    points.sort(key=lambda point: point.day)
    return points


def recent_ranks(payload: object) -> tuple[list[str], dict[str, list[int | None]]]:
    data = record_of(payload)
    days = [d for d in as_sequence(data.raw("days")) or [] if isinstance(d, str)]
    ranks: dict[str, list[int | None]] = {}
    for key, raw in (as_mapping(data.raw("ranks")) or {}).items():
        values = as_sequence(raw)
        if values is None:
            continue
        ranks[str(key)] = [
            int(v) if isinstance(v, int | float) and not isinstance(v, bool) else None
            for v in values
        ]
    return days, ranks
