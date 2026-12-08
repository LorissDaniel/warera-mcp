"""Reviewed, read-only WarEra operation registry.

Every upstream operation the server may call is declared here with its
transport method, allowed inputs, credential requirement, cache class and the
evidence that justified its inclusion. The client accepts a
:class:`ProcedureSpec` — never a free-form procedure string — so there is no
path from tool input to an arbitrary upstream call.

Only operations reviewed as *read-game-state* operations are listed. Mutating
procedures are intentionally absent; the registry is the read-only allowlist
referenced by the security tests.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from warera_mcp.auth.requirements import AuthRequirement, CredentialKind


class Domain(StrEnum):
    """Coarse capability grouping used for metrics labels and docs."""

    MARKET = "market"
    WORLD = "world"
    PLAYERS = "players"
    COMPANIES = "companies"
    WORK = "work"
    BATTLES = "battles"
    EVENTS = "events"
    ARTICLES = "articles"
    MILITARY_UNITS = "military_units"
    CONFIGURATION = "configuration"
    RANKINGS = "rankings"
    GOVERNMENT = "government"
    TRANSACTIONS = "transactions"
    EQUIPMENT = "equipment"


class ProcedureParamError(ValueError):
    """Raised when caller params violate a procedure's declared input contract."""


class UnknownProcedureError(KeyError):
    """Raised when a name is not present in the read-only allowlist."""


@dataclass(frozen=True, slots=True)
class ProcedureSpec:
    """Declarative contract of one reviewed read-only operation."""

    name: str
    domain: Domain
    auth: AuthRequirement
    required_params: frozenset[str] = frozenset()
    optional_params: frozenset[str] = frozenset()
    ttl_seconds: float | None = None
    evidence: str = ""
    schema_version: int = 1

    @property
    def accepted_params(self) -> frozenset[str]:
        return self.required_params | self.optional_params

    @property
    def is_public(self) -> bool:
        return self.auth.is_public

    @property
    def cacheable(self) -> bool:
        """Only public, non-personal responses may be shared-cached."""
        return self.ttl_seconds is not None and self.is_public

    def validate_params(self, params: Mapping[str, object]) -> None:
        """Reject unknown keys and missing required keys.

        Values are not echoed in the message to avoid surfacing caller data.
        """
        unknown = set(params) - self.accepted_params
        if unknown:
            raise ProcedureParamError(
                f"procedure '{self.name}' received unsupported parameters: "
                f"{', '.join(sorted(unknown))}"
            )
        missing = self.required_params - set(params)
        if missing:
            raise ProcedureParamError(
                f"procedure '{self.name}' is missing required parameters: "
                f"{', '.join(sorted(missing))}"
            )


_PUBLIC: Final = AuthRequirement.public()


def _p(
    name: str,
    domain: Domain,
    *,
    auth: AuthRequirement = _PUBLIC,
    required: frozenset[str] = frozenset(),
    optional: frozenset[str] = frozenset(),
    ttl: float | None = None,
    evidence: str,
) -> ProcedureSpec:
    return ProcedureSpec(
        name=name,
        domain=domain,
        auth=auth,
        required_params=required,
        optional_params=optional,
        ttl_seconds=ttl,
        evidence=evidence,
    )


_PROCEDURES: Final[tuple[ProcedureSpec, ...]] = (
    # ---------------------------------------------------------------- market
    _p(
        "itemTrading.getPrices",
        Domain.MARKET,
        ttl=60,
        evidence="[L,D] public price snapshot; community notes optional itemCode is ignored",
    ),
    _p(
        "tradingOrder.getTopOrders",
        Domain.MARKET,
        required=frozenset({"itemCode"}),
        optional=frozenset({"limit"}),
        ttl=20,
        evidence="[OpenAPI, anonymous GET 2026-10-05] top order book; limit=25 returns 25 per side",
    ),
    _p(
        "tradingOrder.getAllOrdersByOwner",
        Domain.MARKET,
        auth=AuthRequirement.of(CredentialKind.JWT),
        required=frozenset({"userId"}),
        evidence=(
            "[official client, live 2026-10-05] GET owner aggregates; anonymous 401, "
            "API key 403, JWT 200 for authorized account; no shared cache"
        ),
    ),
    _p(
        "inventory.getById",
        Domain.PLAYERS,
        auth=AuthRequirement.of(CredentialKind.JWT),
        required=frozenset({"userId"}),
        evidence=(
            "[official client, live 2026-10-05] GET money/items.basics/market reservations; "
            "anonymous 401, API key 403, JWT 200 for authorized account; no shared cache"
        ),
    ),
    # ----------------------------------------------------------------- world
    _p(
        "country.getAllCountries",
        Domain.WORLD,
        ttl=900,
        evidence="[L,live] anonymous array; includes warsWith/allies/taxes/economy fields",
    ),
    _p(
        "country.getCountryById",
        Domain.WORLD,
        required=frozenset({"countryId"}),
        ttl=900,
        evidence="[D,live] anonymous detail with the same top-level shape as getAllCountries",
    ),
    _p(
        "region.getRegionsObject",
        Domain.WORLD,
        ttl=900,
        evidence="[L,D,live] anonymous map keyed by region id",
    ),
    _p(
        "region.getById",
        Domain.WORLD,
        required=frozenset({"regionId"}),
        ttl=900,
        evidence="[L,live] anonymous detail incl. deposit/neighbors/resistance",
    ),
    # --------------------------------------------------------------- players
    _p(
        "user.getUserLite",
        Domain.PLAYERS,
        required=frozenset({"userId"}),
        ttl=300,
        evidence="[L,D,live] anonymous public profile projection",
    ),
    _p(
        "user.getUserById",
        Domain.PLAYERS,
        required=frozenset({"userId"}),
        ttl=300,
        evidence="[OpenAPI, anonymous GET 2026-10-05] public full profile; reviewed fields only",
    ),
    _p(
        "search.searchUsers",
        Domain.PLAYERS,
        required=frozenset({"searchText"}),
        optional=frozenset({"limit"}),
        ttl=60,
        evidence="[live] anonymous id list; upstream returned 5 ids for limit:3",
    ),
    _p(
        "search.searchAnything",
        Domain.PLAYERS,
        required=frozenset({"searchText"}),
        ttl=60,
        evidence="[D,live] anonymous entity id groups incl. allianceIds",
    ),
    _p(
        "user.getUsersByCountry",
        Domain.PLAYERS,
        required=frozenset({"countryId"}),
        optional=frozenset({"limit", "cursor"}),
        ttl=300,
        evidence="[D,live] anonymous {items:[{_id,createdAt}],nextCursor}",
    ),
    # ------------------------------------------------------------- companies
    _p(
        "company.getById",
        Domain.COMPANIES,
        required=frozenset({"companyId"}),
        ttl=60,
        evidence="[L,live] anonymous detail; production is not a rate",
    ),
    _p(
        "company.getCompanies",
        Domain.COMPANIES,
        optional=frozenset({"userId", "perPage", "cursor"}),
        ttl=60,
        evidence="[OpenAPI, anonymous GET 2026-10-05] user/global pages; perPage/cursor verified",
    ),
    _p(
        "company.getProductionBonus",
        Domain.COMPANIES,
        required=frozenset({"companyId"}),
        ttl=600,
        evidence="[L,live] anonymous components in percentage points summing to total",
    ),
    _p(
        "company.getRecommendedRegionIdsByItemCode",
        Domain.COMPANIES,
        auth=AuthRequirement.of(CredentialKind.API_KEY),
        required=frozenset({"itemCode"}),
        optional=frozenset({"includeDeposit"}),
        ttl=600,
        evidence=(
            "[official client, live 2026-10-05] anonymous 401; API key and JWT each 200; "
            "includeDeposit:false returns ranked bonus components with deposit terms zero; "
            "integration permits API key only to minimize credential use"
        ),
    ),
    # ------------------------------------------------------- manager job market
    # v0.27 removed the worker job market (workOffer.*, worker.* now 404). Only
    # one manager slot per company remains; these reads replace the old ones.
    _p(
        "managerOffer.getManyPaginated",
        Domain.WORK,
        optional=frozenset({"limit", "cursor", "regionId", "countryId"}),
        ttl=60,
        evidence=(
            "[live anonymous GET 2026-12-07, v0.28.6-beta] open manager offers; "
            "zod accepts limit/cursor/regionId/countryId"
        ),
    ),
    _p(
        "managerOffer.getWageStats",
        Domain.WORK,
        ttl=300,
        evidence=(
            "[live anonymous GET 2026-12-07] allowedRange{min,max,average,source}, "
            "topOffer, topEligibleOffer; takes no input"
        ),
    ),
    _p(
        "managerOffer.getByCompanyId",
        Domain.WORK,
        required=frozenset({"companyId"}),
        ttl=30,
        evidence="[live anonymous GET 2026-12-07] open offer of one company or null",
    ),
    _p(
        "manager.getByCompanyId",
        Domain.WORK,
        required=frozenset({"companyId"}),
        ttl=30,
        evidence="[live anonymous GET 2026-12-07] hired manager of one company or null",
    ),
    # --------------------------------------------------------------- battles
    _p(
        "battle.getBattles",
        Domain.BATTLES,
        optional=frozenset(
            {"countryId", "isActive", "limit", "cursor", "warId", "defenderRegionId", "direction"}
        ),
        ttl=15,
        evidence="[D,live] anonymous page; country filter matched an active battle side",
    ),
    _p(
        "battle.getById",
        Domain.BATTLES,
        required=frozenset({"battleId"}),
        ttl=20,
        evidence="[D,live] anonymous detail with attacker/defender and round data",
    ),
    _p(
        "battle.getLiveBattleData",
        Domain.BATTLES,
        required=frozenset({"battleId"}),
        ttl=8,
        evidence="[live] anonymous {battle,round}; volatile, shortest cache",
    ),
    _p(
        "battleRanking.getRanking",
        Domain.BATTLES,
        required=frozenset({"type", "side", "dataType"}),
        optional=frozenset({"battleId", "warId", "roundId", "limit", "cursor"}),
        ttl=10,
        evidence=(
            "[official OpenAPI 0.17.4-beta, anonymous GET 2026-10-05] "
            "battle/round/war scopes, money metric and limit verified; "
            "type x side x dataType combinations succeeded anonymously"
        ),
    ),
    # --------------------------------------------------------- military units
    _p(
        "mu.getById",
        Domain.MILITARY_UNITS,
        required=frozenset({"muId"}),
        ttl=60,
        evidence="[official OpenAPI 0.17.4-beta, anonymous GET 2026-10-05] MU dossier",
    ),
    _p(
        "mu.getManyPaginated",
        Domain.MILITARY_UNITS,
        optional=frozenset({"limit", "cursor", "memberId", "userId", "search"}),
        ttl=30,
        evidence="[official OpenAPI 0.17.4-beta, anonymous GET 2026-10-05] MU page",
    ),
    _p(
        "ranking.getRanking",
        Domain.RANKINGS,
        required=frozenset({"rankingType"}),
        ttl=60,
        evidence="[official OpenAPI 0.17.4-beta, anonymous GET 2026-10-05] MU rankings",
    ),
    _p(
        "ranking.getRankingPage",
        Domain.RANKINGS,
        required=frozenset({"rankingType"}),
        optional=frozenset({"limit", "cursor", "countryId"}),
        ttl=60,
        evidence=(
            "[live anonymous GET 2026-12-07] cursor pages over the full ranking "
            "(getRanking stops at the top 100); ranking.count reports the total"
        ),
    ),
    _p(
        "ranking.getRankingAround",
        Domain.RANKINGS,
        required=frozenset({"rankingType", "entityId"}),
        optional=frozenset({"countryId"}),
        ttl=60,
        evidence="[live anonymous GET 2026-12-07] neighbouring rows around one entity",
    ),
    _p(
        "rankingSnapshot.getHistory",
        Domain.RANKINGS,
        required=frozenset({"rankingType", "entityId", "range"}),
        ttl=900,
        evidence="[live anon 2026-12-08] daily day/rank/value/count; range is 7d|30d|90d|1y",
    ),
    _p(
        "rankingSnapshot.getEntityRecentRanks",
        Domain.RANKINGS,
        required=frozenset({"entityId"}),
        ttl=900,
        evidence="[live anon 2026-12-08] last ~11 days of ranks for every ranking of one entity",
    ),
    _p(
        "upgrade.getUpgradeByTypeAndEntity",
        Domain.MILITARY_UNITS,
        required=frozenset({"upgradeType"}),
        optional=frozenset({"muId", "companyId", "regionId"}),
        ttl=60,
        evidence=(
            "[official OpenAPI 0.17.4-beta, anonymous GET 2026-10-05] "
            "headquarters/dormitories detail, including disabled status"
        ),
    ),
    # ---------------------------------------------------- additional read capabilities
    _p(
        "government.getByCountryId",
        Domain.GOVERNMENT,
        required=frozenset(["countryId"]),
        optional=frozenset([]),
        ttl=300,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "government.getCongressSeats",
        Domain.GOVERNMENT,
        required=frozenset({"countryId"}),
        ttl=300,
        evidence="[live anon 2026-12-08] congress seats as user/party/hasLeftParty rows",
    ),
    _p(
        "stateArmyExpense.getOverview",
        Domain.GOVERNMENT,
        required=frozenset({"countryId"}),
        ttl=300,
        evidence="[live anon 2026-12-08] byKind/byUnit/byDay totals; equal the whole ledger's sums",
    ),
    _p(
        "stateArmyExpense.getLedger",
        Domain.GOVERNMENT,
        required=frozenset({"countryId"}),
        optional=frozenset({"limit", "cursor"}),
        ttl=120,
        evidence="[live anon 2026-12-08] newest-first expense rows; limit/cursor verified",
    ),
    _p(
        "muSponsorship.getByCountry",
        Domain.GOVERNMENT,
        required=frozenset({"countryId"}),
        ttl=300,
        evidence="[live anon 2026-12-08] active/offered/past sponsorships plus an MU name map",
    ),
    _p(
        "donation.getTotalDonations",
        Domain.GOVERNMENT,
        optional=frozenset({"countryId", "partyId", "muId"}),
        ttl=300,
        evidence="[live anon 2026-12-08] totalAmount/donorCount for a country or a party",
    ),
    _p(
        "donation.getManyPaginated",
        Domain.GOVERNMENT,
        optional=frozenset({"countryId", "partyId", "muId", "limit", "cursor"}),
        ttl=300,
        evidence="[live anon 2026-12-08] donors by lifetime amount, largest first; cursor ok",
    ),
    _p(
        "party.getManyPaginated",
        Domain.GOVERNMENT,
        optional=frozenset({"limit", "cursor", "countryId", "regionId", "search"}),
        ttl=120,
        evidence="[live anonymous GET 2026-12-07] party pages; zod lists these inputs",
    ),
    _p(
        "party.getById",
        Domain.GOVERNMENT,
        required=frozenset({"partyId"}),
        ttl=120,
        evidence="[live anonymous GET 2026-12-07] party detail with member ID lists",
    ),
    _p(
        "alliance.getById",
        Domain.GOVERNMENT,
        required=frozenset({"allianceId"}),
        ttl=300,
        evidence="[live anonymous GET 2026-12-07] alliance with member countries and rankings",
    ),
    _p(
        "alliance.getManyPaginated",
        Domain.GOVERNMENT,
        optional=frozenset({"limit", "cursor", "search"}),
        ttl=300,
        evidence="[live anonymous GET 2026-12-07] alliance pages; zod lists limit/cursor/search",
    ),
    _p(
        "alliance.getStrategicResourceBonuses",
        Domain.WORLD,
        required=frozenset({"allianceId"}),
        ttl=300,
        evidence="[live anonymous GET 2026-12-07] bloc countries, SR region ids and bonuses",
    ),
    _p(
        "country.getStrategicResourceBonuses",
        Domain.WORLD,
        required=frozenset({"countryId"}),
        ttl=300,
        evidence="[live anonymous GET 2026-12-07] same shape as the alliance variant",
    ),
    _p(
        "countryDiplomacy.getByCountry",
        Domain.WORLD,
        required=frozenset({"countryId"}),
        ttl=120,
        evidence="[live anonymous GET 2026-12-07] swornEnemy and defensive pacts with bonus",
    ),
    _p(
        "country.getUnrestData",
        Domain.WORLD,
        required=frozenset({"countryId"}),
        ttl=60,
        evidence="[live anonymous GET 2026-12-07] unrest bar, max and revolution cooldown",
    ),
    _p(
        "contribution.getCountryUnrestContributions",
        Domain.WORLD,
        required=frozenset({"countryId"}),
        optional=frozenset({"page"}),
        ttl=60,
        evidence="[live anonymous GET 2026-12-07] 10 signed contributions per page; zod: page",
    ),
    _p(
        "election.getElections",
        Domain.GOVERNMENT,
        optional=frozenset({"countryId", "partyId", "limit", "cursor"}),
        ttl=60,
        evidence=(
            "[live anonymous GET 2026-12-07] congress/president elections; upstream "
            "500s unless countryId or partyId is given"
        ),
    ),
    _p(
        "inventory.fetchCurrentEquipment",
        Domain.EQUIPMENT,
        required=frozenset(["userId"]),
        optional=frozenset([]),
        ttl=30,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "round.getById",
        Domain.BATTLES,
        required=frozenset(["roundId"]),
        optional=frozenset([]),
        ttl=8,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "round.getLastHits",
        Domain.BATTLES,
        required=frozenset(["roundId"]),
        optional=frozenset([]),
        ttl=5,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "battleOrder.getByBattle",
        Domain.BATTLES,
        required=frozenset(["battleId", "side"]),
        optional=frozenset([]),
        ttl=15,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "battleLootSummary.getByBattleAndUser",
        Domain.BATTLES,
        required=frozenset(["battleId", "userId"]),
        optional=frozenset([]),
        ttl=15,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "mercenaryContractAuction.getPaginatedAuctions",
        Domain.MILITARY_UNITS,
        required=frozenset([]),
        optional=frozenset(["countryId", "battleId", "status", "cursor", "limit"]),
        ttl=10,
        evidence="[OpenAPI, live GET 2026-10-05] anonymous 200; reviewed game facts",
    ),
    _p(
        "transaction.getPaginatedTransactions",
        Domain.TRANSACTIONS,
        auth=AuthRequirement.of(CredentialKind.API_KEY),
        required=frozenset([]),
        optional=frozenset(
            [
                "userId",
                "muId",
                "countryId",
                "partyId",
                "itemCode",
                "transactionType",
                "limit",
                "cursor",
            ]
        ),
        ttl=None,
        evidence="[OpenAPI, live GET 2026-10-05] API key 200; anonymous 401; no shared cache",
    ),
    # ---------------------------------------------------------------- events
    _p(
        "event.getEventsPaginated",
        Domain.EVENTS,
        optional=frozenset({"limit", "cursor", "countryId", "eventTypes"}),
        ttl=30,
        evidence="[OpenAPI, anonymous GET 2026-10-05] country/type filters and cursor",
    ),
    _p(
        "gameConfig.getGameConfig",
        Domain.CONFIGURATION,
        ttl=300,
        evidence="[anonymous GET, verified] official game configuration snapshot",
    ),
    _p(
        "gameConfig.getDates",
        Domain.CONFIGURATION,
        ttl=30,
        evidence="[anonymous GET, verified] official UTC game schedule",
    ),
    _p(
        "article.getArticlesPaginated",
        Domain.ARTICLES,
        required=frozenset({"type"}),
        optional=frozenset(
            {
                "limit",
                "cursor",
                "userId",
                "categories",
                "languages",
                "positiveScoreOnly",
            }
        ),
        ttl=30,
        evidence=(
            "[official docs, live anonymous GET] last feed includes content; languages:it verified"
        ),
    ),
    _p(
        "article.getArticleLiteById",
        Domain.ARTICLES,
        required=frozenset({"articleId"}),
        ttl=30,
        evidence="[official docs, live anonymous GET] title/stats without counting a view",
    ),
    # getArticleById is deliberately absent: it may count a view. The paginated
    # feed already includes article content for summaries without that endpoint.
)

PROCEDURES: Final[Mapping[str, ProcedureSpec]] = MappingProxyType(
    {spec.name: spec for spec in _PROCEDURES}
)

#: Names of every operation the production client may call.
READ_ONLY_PROCEDURES: Final[frozenset[str]] = frozenset(PROCEDURES)

#: Transport method. GET is the only verified read transport; v1 excludes POST
#: batching entirely.
ALLOWED_HTTP_METHOD: Final[str] = "GET"


def get_procedure(name: str) -> ProcedureSpec:
    """Return the reviewed spec for *name* or raise :class:`UnknownProcedureError`."""
    try:
        return PROCEDURES[name]
    except KeyError:
        raise UnknownProcedureError(
            f"procedure {name!r} is not in the reviewed read-only allowlist"
        ) from None


__all__ = [
    "ALLOWED_HTTP_METHOD",
    "PROCEDURES",
    "READ_ONLY_PROCEDURES",
    "Domain",
    "ProcedureParamError",
    "ProcedureSpec",
    "UnknownProcedureError",
    "get_procedure",
]
