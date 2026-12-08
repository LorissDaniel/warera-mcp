"""Canonical domain models — the stable, LLM-facing output shapes.

These models are deliberately independent of upstream wire spelling: field names
are snake_case, identifiers are opaque strings, timestamps are RFC 3339 UTC with
a ``Z`` suffix, and percentages are normalised to fractions for arithmetic.

Two naming rules are applied consistently across every tool:

* ``warnings`` is the single diagnostics list (the design sketch sometimes calls
  it ``limitations``; one consistent name is required by the token-optimisation
  rules).
* ``None`` means "not observed / not verified". Absent numeric facts are never
  replaced with ``0``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer


def to_rfc3339_z(value: datetime) -> str:
    """Serialize an aware datetime as RFC 3339 UTC with a ``Z`` suffix."""
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


#: Timestamp type used by every canonical model.
UtcDateTime = Annotated[datetime, PlainSerializer(to_rfc3339_z, return_type=str)]


class DomainModel(BaseModel):
    """Base for canonical models: strict fields, no silent extras."""

    model_config = ConfigDict(extra="forbid")


class ToolResult(DomainModel):
    """Base envelope shared by every tool output."""

    observed_at: UtcDateTime
    warnings: list[str] = Field(default_factory=list)

    def to_structured(self) -> dict[str, Any]:
        """Compact structured content with a consistent null-omission policy."""
        return self.model_dump(mode="json", exclude_none=True)


class ConfigurationProvenance(DomainModel):
    source: str = "official_game_configuration"
    source_procedure: str
    source_url: str
    configuration_version: str
    observed_at: UtcDateTime
    freshness_seconds: int


class GameRulesResult(ToolResult):
    provenance: ConfigurationProvenance
    topic: str
    records: list[dict[str, Any]]
    offset: int
    limit: int
    total_count: int
    has_more: bool
    partial: bool = False


class SkillProgressionResult(ToolResult):
    provenance: ConfigurationProvenance
    skill_code: str
    levels: list[dict[str, Any]]
    offset: int
    limit: int
    total_count: int
    has_more: bool
    partial: bool = False


class ItemDetailsResult(ToolResult):
    provenance: ConfigurationProvenance
    item: dict[str, Any]
    partial: bool = False


class GameScheduleResult(ToolResult):
    provenance: ConfigurationProvenance
    schedule: dict[str, UtcDateTime]
    partial: bool = False


class PageInfo(DomainModel):
    """Opaque upstream cursor plus a best-effort continuation hint."""

    next_cursor: str | None = None
    has_more: bool = False


# --------------------------------------------------------------------------- players
class PlayerRef(DomainModel):
    """Minimal, stable player identity used inside composite results."""

    id: str
    username: str | None = None


class PlayerSkill(DomainModel):
    """Reported skill components; named percentage modifiers are fractions."""

    level: int | None = None
    current_bar_value: float | None = None
    value: float | None = None
    weapon: float | None = None
    equipment: float | None = None
    overflow: float | None = None
    limited: float | None = None
    total: float | None = None
    total_after_soft_cap: float | None = None
    hourly_bar_regen: float | None = None
    prestige: int | None = None
    modifiers_fraction: dict[str, float] = Field(default_factory=dict)
    additional_numeric_components: dict[str, float] = Field(default_factory=dict)


class EntityRanking(DomainModel):
    value: float | None = None
    rank: int | None = None
    tier: str | None = None


class PlayerProfile(DomainModel):
    """Public player profile projection."""

    id: str
    username: str | None = None
    level: int | None = None
    country_id: str | None = None
    region_id: str | None = None
    skills: dict[str, float] | None = None
    rankings: dict[str, float] | None = None
    skill_details: dict[str, PlayerSkill] | None = None
    ranking_details: dict[str, EntityRanking] | None = None
    military_unit_id: str | None = None
    military_rank: int | None = None
    is_active: bool | None = None
    created_at: UtcDateTime | None = None
    leveling: dict[str, float] | None = None
    stats: dict[str, float] | None = None
    wealth_breakdown: dict[str, float] | None = Field(
        default=None,
        description="Reported public stats.wealth components, "
        "not verified spendable balances or item quantities.",
    )
    activity_dates: dict[str, UtcDateTime] | None = None
    activity_date_lists: dict[str, list[UtcDateTime]] | None = None
    location_id: str | None = None
    company_id: str | None = None
    party_id: str | None = None
    updated_at: UtcDateTime | None = None
    military_unit_max_level_rewarded: int | None = None
    equipment_ids: dict[str, str] | None = None
    mission_statistics: dict[str, float] | None = None
    mission_claimed_at: dict[str, UtcDateTime] | None = None
    finished_tours: dict[str, bool] | None = None


class GetPlayerResult(ToolResult):
    """Output of ``get_player``."""

    player: PlayerProfile
    resolved_by: Literal["user_id", "username"]
    profile_source: Literal["lite", "full"] = "lite"
    partial: bool = False


class PlayerResourcesResult(ToolResult):
    """Available resources and market reservations, never inferred from wealth stats."""

    player: PlayerRef
    inventory_id: str
    money_available: float | None = None
    items_available: dict[str, float] | None = None
    money_reserved: float | None = None
    items_reserved_for_market: dict[str, float] | None = None
    sell_quantities: dict[str, float] | None = None
    money_in_buy_orders: float | None = None
    expected_sales_proceeds: float | None = None
    orders_observed_at: UtcDateTime | None = None
    orders_requested: bool
    gems: float | None = None
    estimated_values: dict[str, float] | None = None
    partial: bool = False


class RecommendedRegion(DomainModel):
    region_id: str
    region_name: str | None = None
    country_id: str | None = None
    country_name: str | None = None
    production_bonus: ProductionBonus
    tax_fraction: float | None = None


class RecommendedRegionsResult(ToolResult):
    item_code: str
    include_deposit: bool
    regions: list[RecommendedRegion]
    total_count: int
    has_more: bool
    source: Literal["game_recommendations"] = "game_recommendations"
    partial: bool = False


# ------------------------------------------------------------------------- companies
class CompanySummary(DomainModel):
    """One owned company with optional production bonus enrichment."""

    id: str
    name: str | None = None
    item_code: str | None = None
    region_id: str | None = None
    worker_count: int | None = None
    production_stored: float | None = None
    upgrade_levels: dict[str, float] | None = None
    production_bonus: float | None = None


class GetPlayerCompaniesResult(ToolResult):
    """Output of ``get_player_companies``."""

    player: PlayerRef
    companies: list[CompanySummary]
    total_count: int | None = None
    page: PageInfo = Field(default_factory=PageInfo)
    next_offset: int | None = None
    has_more: bool
    partial: bool = False


class ProductionBonus(DomainModel):
    """Production bonus components normalised to fractions of 1.0."""

    total_fraction: float | None = None
    components: dict[str, float] = Field(default_factory=dict)


class RecipeInput(DomainModel):
    """One required input of a production recipe."""

    item_code: str
    quantity: float | None = None


class Recipe(DomainModel):
    """Recipe facts from an explicit catalog or official configuration snapshot."""

    pp_per_unit: float | None = None
    inputs: list[RecipeInput] = Field(default_factory=list)
    source: str = "local_catalog"
    version: str | None = None
    observed_at: UtcDateTime | None = None
    source_procedure: str | None = None


class CompanyDetail(DomainModel):
    """Canonical company facts."""

    id: str
    name: str | None = None
    owner_id: str | None = None
    region_id: str | None = None
    item_code: str | None = None
    stored_production: float | None = None
    storage_level: int | None = None
    automated_engine_level: int | None = None
    worker_count: int | None = None
    created_at: UtcDateTime | None = None


class GetCompanyOverviewResult(ToolResult):
    """Output of ``get_company_overview``."""

    company: CompanyDetail
    production_bonus: ProductionBonus | None = None
    recipe: Recipe | None = None
    region: RegionSummary | None = None
    partial: bool = False


# ----------------------------------------------------------------------------- world
class CountryFacts(DomainModel):
    """Selected, verified country facts only."""

    id: str
    name: str | None = None
    code: str | None = None
    population: int | None = None
    development: float | None = None
    core_development: float | None = None
    average_development: float | None = None
    government_type: str | None = None
    ruling_party_id: str | None = None
    taxes: dict[str, float] | None = None
    hourly_income: dict[str, float] | None = None
    treasury: float | None = None
    wealth: float | None = None
    unrest_bar: float | None = None
    unrest_bar_max: float | None = None
    wars_with: list[str] | None = None
    allies: list[str] | None = None
    defensive_pacts: list[str] | None = None
    alliance_id: str | None = None
    enemy: str | None = None


class RegionSummary(DomainModel):
    """Compact region facts used inside country overviews."""

    id: str
    name: str | None = None
    population: int | None = None
    development: float | None = None
    climate: str | None = None
    biome: str | None = None
    strategic_resource: str | None = None
    income_total: float | None = None
    company_count: int | None = None
    employee_count: int | None = None
    is_core: bool | None = None
    initial_country_id: str | None = None


class LostCoreRegion(DomainModel):
    """A region the country started with that another country now holds."""

    id: str
    name: str | None = None
    held_by_country_id: str | None = None
    held_by_name: str | None = None
    income_total: float | None = None


class CountryEconomy(DomainModel):
    """Totals over every region the country holds, split into core and conquered."""

    region_count: int = 0
    core_region_count: int = 0
    conquered_region_count: int = 0
    income_total: float = 0
    core_income: float = 0
    conquered_income: float = 0
    income_breakdown: dict[str, float] = Field(default_factory=dict)
    company_count: int = 0
    employee_count: int = 0
    lost_core_regions: list[LostCoreRegion] = Field(default_factory=list)
    lost_core_income: float = 0


class GetCountryOverviewResult(ToolResult):
    """Output of ``get_country_overview``."""

    country: CountryFacts
    economy: CountryEconomy | None = None
    regions: list[RegionSummary] | None = None
    regions_page: PageInfo | None = None


class CountryRef(DomainModel):
    """Minimal country identity."""

    id: str
    name: str | None = None
    code: str | None = None


class RegionDetail(DomainModel):
    """Region detail projection."""

    id: str
    name: str | None = None
    country_id: str | None = None
    is_capital: bool | None = None
    climate: str | None = None
    biome: str | None = None
    initial_country_id: str | None = None
    is_linked_to_capital: bool | None = None
    population: int | None = None
    current_population: int | None = None
    residents: int | None = None
    development: float | None = None
    base_development: float | None = None
    hourly_income: dict[str, float] | None = None
    strategic_resource: str | None = None
    company_count: int | None = None
    employee_count: int | None = None
    neighbors: list[str] | None = None
    upgrades: dict[str, float] | None = None


class GetRegionResult(ToolResult):
    """Output of ``get_region``."""

    region: RegionDetail
    country: CountryRef | None = None


class OpponentCountry(DomainModel):
    """One current war counterparty; name may be unresolved."""

    country_id: str
    name: str | None = None


class BattleSideRef(DomainModel):
    """One side of a battle, compacted for list views."""

    country_id: str | None = None
    country_name: str | None = None
    region_id: str | None = None
    damages: float | None = None
    won_rounds: int | None = None
    hit_count: int | None = None
    military_unit_ids_with_orders: list[str] | None = None
    country_ids_with_orders: list[str] | None = None
    orders_truncated: bool = False


class BattleSummary(DomainModel):
    """Compact battle row for list views."""

    id: str
    type: str | None = None
    is_active: bool | None = None
    attacker: BattleSideRef | None = None
    defender: BattleSideRef | None = None
    war_id: str | None = None
    current_round: str | None = None
    created_at: UtcDateTime | None = None


class GetCountryWarsResult(ToolResult):
    """Output of ``get_country_wars``."""

    country: CountryRef
    opponents: list[OpponentCountry]
    active_battles: list[BattleSummary] | None = None
    page: PageInfo
    partial: bool = False


# ---------------------------------------------------------------------------- market
class MarketPrice(ToolResult):
    """Output of ``get_market_price``."""

    item_code: str
    price: float
    source: Literal["global_price"] = "global_price"
    freshness_seconds: float | None = None


class ItemCatalogResult(ToolResult):
    """Output of the local WarEra item-code catalog."""

    item_codes: list[str] = Field(default_factory=list)
    source: Literal["local_verified_catalog"] = "local_verified_catalog"
    catalog_version: str


class MarketPricesResult(ToolResult):
    """Output of ``get_market_prices``."""

    prices: dict[str, float] = Field(default_factory=dict)
    requested_item_codes: list[str] | None = None
    missing_item_codes: list[str] = Field(default_factory=list)
    truncated: bool = False
    partial: bool = False
    source: Literal["global_prices"] = "global_prices"
    freshness_seconds: float | None = None


class OrderBookLevel(DomainModel):
    """One visible price level; order owners are intentionally omitted."""

    price: float
    quantity: float | None = None
    offer_at: UtcDateTime | None = None


class OrderBookDepth(DomainModel):
    """Aggregate visible depth for one side of the book."""

    quantity: float
    estimated_vwap: float | None = None


class OrderBookResult(ToolResult):
    """Output of ``search_market``."""

    item_code: str
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    buy_orders: list[OrderBookLevel] = Field(default_factory=list)
    sell_orders: list[OrderBookLevel] = Field(default_factory=list)
    depth: OrderBookDepth | None = None


# --------------------------------------------------------------------------- battles
class RoundSummary(DomainModel):
    """Current-round numeric summary."""

    round_id: str | None = None
    battle_id: str | None = None
    number: int | None = None
    is_active: bool | None = None
    attacker_country_id: str | None = None
    defender_country_id: str | None = None
    attacker_hit_count: int | None = None
    defender_hit_count: int | None = None
    ticks_count: int | None = None
    actual_tick_points: float | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    attacker_damages: float | None = None
    defender_damages: float | None = None
    attacker_points: float | None = None
    defender_points: float | None = None
    next_tick_at: UtcDateTime | None = None


class BattleDetail(DomainModel):
    """Battle dossier without last-hits/equipment payloads."""

    id: str
    type: str | None = None
    is_active: bool | None = None
    attacker: BattleSideRef | None = None
    defender: BattleSideRef | None = None
    war_id: str | None = None
    round_ids: list[str] | None = None
    current_round: RoundSummary | None = None
    rounds_to_win: int | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    round_history: list[RoundSummary] | None = None


class BattleLiveStatus(RoundSummary):
    """Volatile round snapshot, always timestamped by its result envelope."""

    battle_is_active: bool | None = None
    round_ids: list[str] | None = None
    attacker_country_ids_with_orders: list[str] | None = None
    defender_country_ids_with_orders: list[str] | None = None
    round_history: list[RoundSummary] | None = None


class SearchBattlesResult(ToolResult):
    """Output of ``search_battles``."""

    battles: list[BattleSummary]
    partial: bool = False
    page: PageInfo


class GetBattleResult(ToolResult):
    """Output of ``get_battle``."""

    battle: BattleDetail
    live_status: BattleLiveStatus | None = None
    partial: bool = False


class BattleRankingEntry(DomainModel):
    """One ranked entity in a battle leaderboard."""

    rank: int | None = None
    entity_id: str | None = None
    name: str | None = None
    value: float | None = None


class BattleRankingResult(ToolResult):
    """Output of ``get_battle_ranking``."""

    battle_id: str | None = None
    war_id: str | None = None
    round_id: str | None = None
    entity_type: str
    side: str
    metric: str
    page: PageInfo = Field(default_factory=PageInfo)
    partial: bool = False
    item_count: int
    entries: list[BattleRankingEntry]
    truncated: bool = False


# -------------------------------------------------------------------- military units
class MilitaryUnitRanking(EntityRanking):
    pass


class MilitaryUnit(DomainModel):
    id: str
    name: str | None = None
    owner_id: str | None = None
    country_id: str | None = None
    region_id: str | None = None
    member_count: int | None = None
    manager_count: int | None = None
    commander_count: int | None = None
    manager_ids: list[str] | None = None
    commander_ids: list[str] | None = None
    roles_truncated: bool = False
    last_announcement_at: UtcDateTime | None = None
    level: int | None = None
    monthly_damages: float | None = None
    mercenary_reputation: float | None = None
    active_upgrade_levels: dict[str, int] = Field(default_factory=dict)
    rankings: dict[str, MilitaryUnitRanking] = Field(default_factory=dict)
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None


class SearchMilitaryUnitsResult(ToolResult):
    military_units: list[MilitaryUnit]
    page: PageInfo


class GetMilitaryUnitResult(ToolResult):
    military_unit: MilitaryUnit


class MilitaryUnitMember(DomainModel):
    user_id: str
    is_member: bool = True
    is_owner: bool | None = None
    is_manager: bool | None = None
    is_commander: bool | None = None


class MilitaryUnitMembersResult(ToolResult):
    military_unit_id: str
    members: list[MilitaryUnitMember]
    total_count: int
    offset: int
    limit: int
    has_more: bool


class MilitaryUnitRankingEntry(MilitaryUnitRanking):
    military_unit_id: str
    name: str | None = None


class MilitaryUnitRankingResult(ToolResult):
    ranking_type: str
    entries: list[MilitaryUnitRankingEntry]
    total_count: int
    offset: int
    limit: int
    has_more: bool


class MilitaryUnitUpgrade(DomainModel):
    id: str
    military_unit_id: str
    upgrade_type: str
    level: int | None = None
    status: str | None = None
    invested_money: float | None = None
    invested_concrete: float | None = None
    invested_steel: float | None = None
    status_changed_at: UtcDateTime | None = None
    will_be_active_at: UtcDateTime | None = None
    dependant_users_count: int | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None


class MilitaryUnitInvestment(DomainModel):
    user_id: str
    invested_money: float


class MilitaryUnitInvestmentsResult(ToolResult):
    military_unit_id: str
    available: bool
    investments: list[MilitaryUnitInvestment] | None = None
    total_count: int | None = None
    offset: int
    limit: int
    has_more: bool


class MilitaryUnitUpgradesResult(ToolResult):
    military_unit_id: str
    upgrades: list[MilitaryUnitUpgrade]
    partial: bool = False


# ---------------------------------------------------------------------------- events
class EventSummary(DomainModel):
    """One world event; ``summary`` is sanitized untrusted text."""

    id: str
    type: str | None = None
    occurred_at: UtcDateTime | None = None
    related_ids: list[str] = Field(default_factory=list)
    summary: str | None = None


class ArticleStats(DomainModel):
    likes: int | None = None
    dislikes: int | None = None
    score: int | None = None
    views: int | None = None
    comments: int | None = None


class Article(DomainModel):
    """Published article metadata and optionally sanitized, untrusted text."""

    id: str
    title: str | None = None
    author_id: str | None = None
    language: str | None = None
    category: str | None = None
    published_at: UtcDateTime | None = None
    stats: ArticleStats | None = None
    content: str | None = None
    content_truncated: bool = False


class SearchArticlesResult(ToolResult):
    articles: list[Article]
    page: PageInfo
    feed: str
    content_included: bool
    source_procedure: str = "article.getArticlesPaginated"


class GetArticleResult(ToolResult):
    article: Article
    source_procedure: str = "article.getArticleLiteById"


class SearchEventsResult(ToolResult):
    """Output of ``search_events``."""

    events: list[EventSummary]
    partial: bool = False
    page: PageInfo


__all__ = [
    "Article",
    "ArticleStats",
    "BattleDetail",
    "BattleLiveStatus",
    "BattleRankingEntry",
    "BattleRankingResult",
    "BattleSideRef",
    "BattleSummary",
    "CompanyDetail",
    "CompanySummary",
    "CountryFacts",
    "CountryRef",
    "DomainModel",
    "EntityRanking",
    "EventSummary",
    "GetArticleResult",
    "GetBattleResult",
    "GetCompanyOverviewResult",
    "GetCountryOverviewResult",
    "GetCountryWarsResult",
    "GetMilitaryUnitResult",
    "GetPlayerCompaniesResult",
    "GetPlayerResult",
    "GetRegionResult",
    "MarketPrice",
    "MilitaryUnit",
    "MilitaryUnitInvestment",
    "MilitaryUnitInvestmentsResult",
    "MilitaryUnitMember",
    "MilitaryUnitMembersResult",
    "MilitaryUnitRanking",
    "MilitaryUnitRankingEntry",
    "MilitaryUnitRankingResult",
    "MilitaryUnitUpgrade",
    "MilitaryUnitUpgradesResult",
    "OpponentCountry",
    "OrderBookDepth",
    "OrderBookLevel",
    "OrderBookResult",
    "PageInfo",
    "PlayerProfile",
    "PlayerRef",
    "PlayerResourcesResult",
    "PlayerSkill",
    "ProductionBonus",
    "Recipe",
    "RecipeInput",
    "RecommendedRegion",
    "RecommendedRegionsResult",
    "RegionDetail",
    "RegionSummary",
    "RoundSummary",
    "SearchArticlesResult",
    "SearchBattlesResult",
    "SearchEventsResult",
    "SearchMilitaryUnitsResult",
    "ToolResult",
    "UtcDateTime",
    "to_rfc3339_z",
]
