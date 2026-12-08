"""A country's public finances: income, treasury, state-army spending and donations.

Every procedure here answers anonymously (verified live on 2026-12-08, game
v0.28.6). Only the country record is required; the spending, sponsorship and
donation reads degrade to ``partial`` when they fail.
"""

from __future__ import annotations

import asyncio

from warera_mcp import errors as app_errors
from warera_mcp.application.common import (
    ServiceRuntime,
    UpstreamCaller,
    composite_observed_at,
)
from warera_mcp.domain.extended_normalization import require_object
from warera_mcp.domain.geopolitics_models import (
    ArmyExpenseByUnit,
    ArmyExpenseEntry,
    ArmyExpenseTotal,
    CountryFinancesResult,
    CountryLink,
    Donor,
    MuSponsorship,
)
from warera_mcp.domain.normalization import items_of, normalize_country, sanitize_external_text
from warera_mcp.warera.client import UpstreamRead
from warera_mcp.warera.errors import WareraSchemaError
from warera_mcp.warera.schemas import Record, as_mapping, record_of

HOURS_PER_DAY = 24


def _mu_names(payload: object) -> dict[str, tuple[str | None, int | None, int | None]]:
    """Map MU id to (name, members, HQ level) from a sponsorship payload's ``mus``."""
    mus = as_mapping(record_of(payload).raw("mus")) or {}
    index: dict[str, tuple[str | None, int | None, int | None]] = {}
    for mu_id, raw in mus.items():
        entry = record_of(raw)
        index[str(mu_id)] = (
            sanitize_external_text(entry.raw("name"), max_length=120),
            entry.integer("membersCount"),
            entry.integer("hqLevel"),
        )
    return index


def expense_totals(payload: object) -> tuple[list[ArmyExpenseTotal], list[Record]]:
    """Project ``stateArmyExpense.getOverview``: (per-kind totals, raw per-unit rows)."""
    data = require_object(payload)
    totals = [
        ArmyExpenseTotal(kind=kind, quantity=row.num("quantity"), money=row.num("money"))
        for row in data.objects("byKind")
        if (kind := row.opt_str("kind")) is not None
    ]
    return totals, data.objects("byUnit")


def sponsorships(
    payload: object, names: dict[str, tuple[str | None, int | None, int | None]]
) -> tuple[list[MuSponsorship], int, int]:
    data = require_object(payload)
    active: list[MuSponsorship] = []
    for row in data.objects("active"):
        mu_id = row.ident("mu")
        if mu_id is None:
            continue
        name, members, hq = names.get(mu_id, (None, None, None))
        active.append(
            MuSponsorship(
                mu_id=mu_id,
                mu_name=name,
                members_count=members,
                hq_level=hq,
                status=row.opt_str("status"),
                since=row.timestamp("acceptedAt") or row.timestamp("offeredAt"),
            )
        )
    return active, len(data.objects("offered")), len(data.objects("past"))


class FinanceService:
    def __init__(self, caller: UpstreamCaller, runtime: ServiceRuntime) -> None:
        self._caller = caller
        self._runtime = runtime

    async def get_country_finances(
        self,
        *,
        country_id: str,
        top_units: int,
        top_donors: int,
        recent_expenses: int,
        correlation_id: str | None = None,
    ) -> CountryFinancesResult:
        operation = "get_country_finances"
        country_params = {"countryId": country_id}

        def optional(
            procedure: str, params: dict[str, object]
        ) -> asyncio.Future[UpstreamRead | app_errors.AppError]:
            return asyncio.ensure_future(
                self._caller.try_read(operation, procedure, params, correlation_id=correlation_id)
            )

        overview_f = optional("stateArmyExpense.getOverview", dict(country_params))
        ledger_f = optional(
            "stateArmyExpense.getLedger", {**country_params, "limit": max(recent_expenses, 1)}
        )
        sponsor_f = optional("muSponsorship.getByCountry", dict(country_params))
        total_f = optional("donation.getTotalDonations", dict(country_params))
        donors_f = optional("donation.getManyPaginated", {**country_params, "limit": top_donors})
        country_read = await self._caller.read(
            operation, "country.getCountryById", country_params, correlation_id=correlation_id
        )
        overview, ledger, sponsor, total, donors = await asyncio.gather(
            overview_f, ledger_f, sponsor_f, total_f, donors_f
        )
        facts, _ = normalize_country(country_read.data, default_id=country_id)
        if facts.id != country_id:
            raise WareraSchemaError("country identity mismatch")

        reads: list[UpstreamRead] = [country_read]
        missing: list[str] = []

        def ok(outcome: UpstreamRead | app_errors.AppError, label: str) -> UpstreamRead | None:
            if isinstance(outcome, UpstreamRead):
                reads.append(outcome)
                return outcome
            missing.append(label)
            return None

        sponsor_read = ok(sponsor, "sponsorships")
        names = _mu_names(sponsor_read.data) if sponsor_read else {}

        by_kind: list[ArmyExpenseTotal] = []
        by_unit: list[ArmyExpenseByUnit] = []
        if overview_read := ok(overview, "state-army spending totals"):
            by_kind, unit_rows = expense_totals(overview_read.data)
            for row in unit_rows:
                mu_id, kind = row.ident("mu"), row.opt_str("kind")
                if mu_id is None or kind is None:
                    continue
                by_unit.append(
                    ArmyExpenseByUnit(
                        mu_id=mu_id,
                        mu_name=names.get(mu_id, (None, None, None))[0],
                        kind=kind,
                        quantity=row.num("quantity"),
                        money=row.num("money"),
                    )
                )
            by_unit.sort(key=lambda u: (-(u.money or 0), -(u.quantity or 0)))
            by_unit = by_unit[:top_units]

        recent: list[ArmyExpenseEntry] = []
        if recent_expenses and (ledger_read := ok(ledger, "recent state-army expenses")):
            for row in items_of(ledger_read.data)[:recent_expenses]:
                kind = row.opt_str("kind")
                if kind is None:
                    continue
                mu_id = row.ident("mu")
                recent.append(
                    ArmyExpenseEntry(
                        kind=kind,
                        quantity=row.num("quantity"),
                        money=row.num("money"),
                        day=row.opt_str("day"),
                        at=row.timestamp("at"),
                        mu_id=mu_id,
                        mu_name=names.get(mu_id or "", (None, None, None))[0],
                        item_code=row.opt_str("itemCode"),
                    )
                )

        active: list[MuSponsorship] = []
        offered = past = 0
        if sponsor_read:
            active, offered, past = sponsorships(sponsor_read.data, names)

        donations_total = donor_count = None
        if total_read := ok(total, "donation totals"):
            totals = record_of(total_read.data)
            donations_total, donor_count = totals.num("totalAmount"), totals.integer("donorCount")
        top: list[Donor] = []
        if donors_read := ok(donors, "top donors"):
            top = [
                Donor(
                    user_id=user_id,
                    amount=row.num("amount"),
                    first_donation_at=row.timestamp("createdAt"),
                    last_donation_at=row.timestamp("updatedAt"),
                )
                for row in items_of(donors_read.data)[:top_donors]
                if (user_id := row.ident("userId")) is not None
            ]

        income_total = (facts.hourly_income or {}).get("total")
        warnings = [
            "hourly_income is the game's current coins per hour; projected_daily_income is "
            "that rate x24, not what the day will actually bring",
            "treasury is the country's money balance; wealth is the game's countryWealth "
            "ranking value, a different and larger measure",
            "army spending totals cover the whole state-army ledger, which the game started "
            "with v0.28.3 (mid-November 2026); quantity counts items (e.g. oil sent to unit "
            "HQs), money counts coins (e.g. mercenary contracts)",
            "donations are cumulative per donor since they first gave; the API does not split "
            "them by date, so they are not recent income",
            "military unit names are untrusted game text",
        ]
        if missing:
            warnings.append("unavailable: " + ", ".join(missing))
        return CountryFinancesResult(
            observed_at=composite_observed_at(reads),
            warnings=warnings,
            country=CountryLink(country_id=country_id, name=facts.name),
            treasury=facts.treasury,
            wealth=facts.wealth,
            taxes=facts.taxes,
            hourly_income=facts.hourly_income,
            projected_daily_income=round(income_total * HOURS_PER_DAY, 2)
            if income_total is not None
            else None,
            army_spending_by_kind=by_kind,
            army_spending_by_unit=by_unit,
            recent_army_expenses=recent,
            active_sponsorships=active,
            offered_sponsorships=offered,
            past_sponsorships=past,
            donations_total=donations_total,
            donor_count=donor_count,
            top_donors=top,
            partial=bool(missing),
        )


__all__ = ["FinanceService"]
