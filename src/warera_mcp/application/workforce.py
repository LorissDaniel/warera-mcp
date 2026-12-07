"""Manager job market reads.

WarEra v0.27 removed the worker job market: companies now run on NPC employees
hired from daily candidates, and the only job a player can take at another
player's company is the single manager slot. The old ``workOffer.*`` and
``worker.*`` procedures answer 404 upstream, so these reads replace them.
"""

from __future__ import annotations

import asyncio

from warera_mcp.application.common import (
    ServiceRuntime,
    UpstreamCaller,
    composite_observed_at,
)
from warera_mcp.auth.credentials import PlayerRequestContext
from warera_mcp.domain.extended_models import (
    CompanyManagerResult,
    ManagerMarketResult,
)
from warera_mcp.domain.extended_normalization import (
    company_manager,
    manager_offer,
    manager_wage_range,
    overflow_warning,
    require_object,
)
from warera_mcp.domain.normalization import items_of, page_info
from warera_mcp.warera.client import UpstreamRead
from warera_mcp.warera.errors import WareraSchemaError

MANAGER_OFFERS_PROCEDURE = "managerOffer.getManyPaginated"
MANAGER_WAGE_STATS_PROCEDURE = "managerOffer.getWageStats"
MANAGER_OFFER_BY_COMPANY_PROCEDURE = "managerOffer.getByCompanyId"
MANAGER_BY_COMPANY_PROCEDURE = "manager.getByCompanyId"


class WorkforceService:
    def __init__(self, caller: UpstreamCaller, runtime: ServiceRuntime) -> None:
        self._caller = caller
        self._runtime = runtime

    async def get_manager_market(
        self,
        *,
        limit: int,
        region_id: str | None = None,
        country_id: str | None = None,
        cursor: str | None = None,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> ManagerMarketResult:
        operation = "get_manager_market"
        params: dict[str, object] = {"limit": limit}
        for key, value in (("regionId", region_id), ("countryId", country_id), ("cursor", cursor)):
            if value is not None:
                params[key] = value
        stats_outcome, offers_outcome = await asyncio.gather(
            self._caller.try_read(
                operation,
                MANAGER_WAGE_STATS_PROCEDURE,
                credentials=credentials,
                correlation_id=correlation_id,
            ),
            self._caller.try_read(
                operation,
                MANAGER_OFFERS_PROCEDURE,
                params,
                credentials=credentials,
                correlation_id=correlation_id,
            ),
        )
        reads: list[UpstreamRead] = []
        warnings: list[str] = []
        partial = False
        wage_range = top_offer = None
        if isinstance(stats_outcome, UpstreamRead):
            wage_range, top_offer = manager_wage_range(stats_outcome.data)
            reads.append(stats_outcome)
        else:
            partial = True
            warnings.append("manager wage statistics were unavailable")
        offers = []
        page = None
        if isinstance(offers_outcome, UpstreamRead):
            reads.append(offers_outcome)
            rows = items_of(offers_outcome.data)
            offers = [manager_offer(row) for row in rows[:limit]]
            if len(rows) > limit:
                partial = True
                warnings.append(overflow_warning("manager offer"))
            page = page_info(offers_outcome.data)
            if page.has_more:
                warnings.append(
                    "more manager offers are available; pass page.next_cursor with the same filters"
                )
        else:
            partial = True
            warnings.append("manager offers were unavailable")
        return ManagerMarketResult(
            observed_at=composite_observed_at(reads),
            warnings=warnings,
            wage_range=wage_range,
            top_offer_hourly_wage=top_offer,
            offers=offers,
            page=page,
            partial=partial,
        )

    async def get_company_manager(
        self,
        *,
        company_id: str,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> CompanyManagerResult:
        operation = "get_company_manager"
        manager_outcome, offer_outcome = await asyncio.gather(
            self._caller.try_read(
                operation,
                MANAGER_BY_COMPANY_PROCEDURE,
                {"companyId": company_id},
                credentials=credentials,
                correlation_id=correlation_id,
            ),
            self._caller.try_read(
                operation,
                MANAGER_OFFER_BY_COMPANY_PROCEDURE,
                {"companyId": company_id},
                credentials=credentials,
                correlation_id=correlation_id,
            ),
        )
        if not isinstance(manager_outcome, UpstreamRead) and not isinstance(
            offer_outcome, UpstreamRead
        ):
            raise manager_outcome
        reads: list[UpstreamRead] = []
        warnings: list[str] = []
        partial = False
        manager = None
        if isinstance(manager_outcome, UpstreamRead):
            reads.append(manager_outcome)
            if manager_outcome.data is not None:
                manager = company_manager(require_object(manager_outcome.data))
                if manager.company_id not in (None, company_id):
                    raise WareraSchemaError("manager company does not match request")
        else:
            partial = True
            warnings.append("hired manager could not be read")
        offer = None
        if isinstance(offer_outcome, UpstreamRead):
            reads.append(offer_outcome)
            if offer_outcome.data is not None:
                offer = manager_offer(require_object(offer_outcome.data))
                if offer.company_id not in (None, company_id):
                    raise WareraSchemaError("manager offer company does not match request")
        else:
            partial = True
            warnings.append("open manager offer could not be read")
        if manager is None and offer is None and not partial:
            warnings.append("company has no hired manager and no open manager offer")
        return CompanyManagerResult(
            observed_at=composite_observed_at(reads),
            warnings=warnings,
            company_id=company_id,
            manager=manager,
            open_offer=offer,
            partial=partial,
        )
