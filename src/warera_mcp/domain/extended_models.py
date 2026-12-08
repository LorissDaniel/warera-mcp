"""Typed, bounded projections for additional read-only game capabilities."""

from __future__ import annotations

from pydantic import Field

from warera_mcp.domain.models import (
    DomainModel,
    EntityRanking,
    PageInfo,
    RoundSummary,
    ToolResult,
    UtcDateTime,
)


class EquipmentItem(DomainModel):
    id: str | None = None
    code: str | None = None
    type: str | None = None
    skills: dict[str, float] | None = None
    state: float | None = None
    max_state: float | None = None
    quantity: float | None = None
    last_acquisition_at: UtcDateTime | None = None


class EquipmentResult(ToolResult):
    user_id: str
    equipment: dict[str, EquipmentItem]
    empty_slots: list[str] = Field(default_factory=list)
    partial: bool = False


class EntityUpgrade(DomainModel):
    id: str
    company_id: str | None = None
    region_id: str | None = None
    upgrade_type: str
    level: int | None = None
    status: str | None = None
    invested_money: float | None = None
    invested_concrete: float | None = None
    invested_steel: float | None = None
    dependant_users_count: int | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    status_changed_at: UtcDateTime | None = None
    will_be_active_at: UtcDateTime | None = None
    last_upgrade_at: UtcDateTime | None = None
    last_downgrade_at: UtcDateTime | None = None


class EntityUpgradesResult(ToolResult):
    entity_type: str
    entity_id: str
    upgrades: list[EntityUpgrade]
    absent_upgrade_types: list[str] = Field(default_factory=list)
    unavailable_upgrade_types: list[str] = Field(default_factory=list)
    partial: bool = False


class RoundResult(ToolResult):
    round: RoundSummary


class BattleHit(DomainModel):
    id: str | None = None
    user_id: str | None = None
    military_unit_id: str | None = None
    damages: float | None = None
    is_critical_hit: bool | None = None
    is_missed: bool | None = None
    hit_at: UtcDateTime | None = None
    weapon: EquipmentItem | None = None
    equipment: list[EquipmentItem] | None = None
    ammo: str | None = None
    equipment_truncated: bool = False


class RoundHitsResult(ToolResult):
    round_id: str
    hits: dict[str, list[BattleHit]]
    snapshot_counts: dict[str, int]
    has_more: dict[str, bool]
    offset: int
    limit: int
    equipment_included: bool
    partial: bool = False


class BattleOrder(DomainModel):
    id: str
    battle_id: str
    side: str
    country_id: str | None = None
    military_unit_id: str | None = None
    user_id: str | None = None
    side_country_id: str | None = None
    priority: str | None = None
    is_active: bool | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    text_and_rank_visibility: str = "restricted_in_anonymous_view"
    text: str | None = None
    rank: int | None = None


class BattleOrdersResult(ToolResult):
    battle_id: str
    side: str
    orders: list[BattleOrder]
    snapshot_count: int
    offset: int
    limit: int
    has_more: bool


class LootEntry(DomainModel):
    type: str | None = None
    item_code: str | None = None
    numeric_values: dict[str, float] = Field(default_factory=dict)
    references: dict[str, str] = Field(default_factory=dict)


class BattleLootResult(ToolResult):
    id: str
    battle_id: str
    user_id: str
    case_counts: dict[str, float] | None = None
    hits: float | None = None
    total_damages: float | None = None
    total_money_from_bounty: float | None = None
    total_money_from_contract: float | None = None
    pool_loot: list[LootEntry] | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    partial: bool = False


class MercenaryBid(DomainModel):
    military_unit_id: str | None = None
    user_id: str | None = None
    per_k: float | None = None
    payout: float | None = None
    bid_at: UtcDateTime | None = None


class MercenaryAuction(DomainModel):
    round_id: str | None = None
    round_number: int | None = None
    id: str
    country_id: str | None = None
    created_by_user_id: str | None = None
    battle_id: str | None = None
    for_country_id: str | None = None
    for_country_side: str | None = None
    minimum_damage: float | None = None
    budget: float | None = None
    initial_per_k: float | None = None
    current_per_k: float | None = None
    current_payout: float | None = None
    duration: float | None = None
    professionals_only: bool | None = None
    expires_at: UtcDateTime | None = None
    status: str | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    current_winner_military_unit_id: str | None = None
    current_winner_user_id: str | None = None
    bids: list[MercenaryBid] | None = None
    bid_count: int | None = None
    bids_truncated: bool = False
    additional_numeric_fields: dict[str, float] = Field(default_factory=dict)


class MercenaryAuctionsResult(ToolResult):
    auctions: list[MercenaryAuction]
    page: PageInfo
    bids_included: bool
    partial: bool = False


class CongressPartySeats(DomainModel):
    party_id: str | None = None
    party_name: str | None = None
    seats: int
    members_who_left_party: int = 0


class GovernmentResult(ToolResult):
    id: str
    country_id: str
    roles: dict[str, str]
    congress_member_ids: list[str] | None = None
    congress_member_count: int | None = None
    offset: int
    limit: int
    has_more: bool
    activity_dates: dict[str, UtcDateTime] = Field(default_factory=dict)
    announcement_created_ats: list[UtcDateTime] | None = None
    dates_truncated: bool = False
    congress_seats_total: int | None = None
    congress_seats_by_party: list[CongressPartySeats] | None = None


class GlobalRankingEntry(DomainModel):
    entity_id: str
    country_id: str | None = None
    military_unit_id: str | None = None
    rank: int | None = None
    value: float | None = None
    tier: str | None = None


class GlobalRankingResult(ToolResult):
    ranking_type: str
    entity_type: str
    country_id: str | None = None
    entries: list[GlobalRankingEntry]
    tier_values: dict[str, float] | None = None
    reported_total_count: int | None = None
    ranking_updated_at: UtcDateTime | None = None
    page: PageInfo | None = None
    partial: bool = False


class ManagerWageRange(DomainModel):
    """Allowed hourly manager wage range, in money per hour, as the game reports it."""

    min: float | None = None
    max: float | None = None
    average: float | None = None
    source: str | None = None


class ManagerOffer(DomainModel):
    """One open manager position (v0.27+: the only player job market left)."""

    id: str
    company_id: str | None = None
    employer_id: str | None = None
    region_id: str | None = None
    hourly_wage_per_management_point: float | None = None
    max_hourly_wage: float | None = None
    minimum_management: int | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None


class ManagerMarketResult(ToolResult):
    wage_range: ManagerWageRange | None = None
    top_offer_hourly_wage: float | None = None
    offers: list[ManagerOffer] = Field(default_factory=list)
    page: PageInfo | None = None
    partial: bool = False


class CompanyManager(DomainModel):
    """The player hired as a company's manager."""

    id: str
    user_id: str | None = None
    company_id: str | None = None
    employer_id: str | None = None
    management_level: int | None = None
    hourly_wage: float | None = None
    max_hourly_wage: float | None = None
    hourly_wage_per_management_point: float | None = None
    production_bonus_fraction: float | None = None
    accrued_wage: float | None = None
    unpaid_hours: int | None = None
    total_earned: float | None = None
    is_inactive: bool | None = None
    has_pending_rate_reduction: bool | None = None
    hired_at: UtcDateTime | None = None
    locked_until: UtcDateTime | None = None
    can_end_at: UtcDateTime | None = None
    last_accrued_at: UtcDateTime | None = None


class CompanyManagerResult(ToolResult):
    company_id: str
    manager: CompanyManager | None = None
    open_offer: ManagerOffer | None = None
    partial: bool = False


class Party(DomainModel):
    id: str
    name: str | None = None
    description: str | None = None
    country_id: str | None = None
    region_id: str | None = None
    leader_id: str | None = None
    member_count: int | None = None
    council_member_ids: list[str] | None = None
    congress_list_ids: list[str] | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None


class PartySearchResult(ToolResult):
    parties: list[Party]
    page: PageInfo | None = None
    partial: bool = False


class PartyResult(ToolResult):
    party: Party
    member_ids: list[str]
    offset: int
    limit: int
    has_more: bool


class AllianceMember(DomainModel):
    country_id: str
    core_development: float | None = None
    average_development: float | None = None
    suspended: bool | None = None


class AllianceResult(ToolResult):
    id: str
    name: str | None = None
    leader_id: str | None = None
    current_development: float | None = None
    core_development: float | None = None
    average_development: float | None = None
    members: list[AllianceMember]
    rankings: dict[str, EntityRanking] = Field(default_factory=dict)
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None


class ElectionCandidate(DomainModel):
    user_id: str
    party_id: str | None = None
    vote_count: int | None = None
    is_elected: bool | None = None


class ElectionList(DomainModel):
    party_id: str
    member_ids: list[str] = Field(default_factory=list)
    seats: int | None = None
    registered_at: UtcDateTime | None = None


class Election(DomainModel):
    id: str
    country_id: str | None = None
    type: str | None = None
    status: str | None = None
    is_active: bool | None = None
    votes_start_at: UtcDateTime | None = None
    votes_end_at: UtcDateTime | None = None
    votes_count: int | None = None
    elected_count: int | None = None
    elected_user_ids: list[str] = Field(default_factory=list)
    candidates: list[ElectionCandidate] = Field(default_factory=list)
    candidates_truncated: bool = False
    lists: list[ElectionList] = Field(default_factory=list)
    votes_by_entity: dict[str, int] = Field(default_factory=dict)
    created_at: UtcDateTime | None = None


class ElectionsResult(ToolResult):
    elections: list[Election]
    page: PageInfo | None = None
    partial: bool = False


class RankingPositionResult(ToolResult):
    ranking_type: str
    entity_type: str
    entity_id: str
    entity_entry: GlobalRankingEntry | None = None
    neighbours: list[GlobalRankingEntry]


class RankingHistoryPoint(DomainModel):
    day: str
    rank: int | None = None
    value: float | None = None
    ranked_count: int | None = None


class RankingHistoryResult(ToolResult):
    ranking_type: str
    entity_type: str
    entity_id: str
    range: str
    points: list[RankingHistoryPoint]
    first_value: float | None = None
    last_value: float | None = None
    value_change: float | None = None
    value_change_fraction: float | None = None
    best_rank: int | None = None
    worst_rank: int | None = None
    recent_days: list[str] | None = None
    recent_ranks: dict[str, list[int | None]] | None = None


class Transaction(DomainModel):
    id: str
    transaction_type: str | None = None
    item_code: str | None = None
    money: float | None = None
    quantity: float | None = None
    buyer_user_id: str | None = None
    seller_user_id: str | None = None
    buyer_military_unit_id: str | None = None
    seller_military_unit_id: str | None = None
    buyer_country_id: str | None = None
    seller_country_id: str | None = None
    buyer_party_id: str | None = None
    seller_party_id: str | None = None
    item: EquipmentItem | None = None
    created_at: UtcDateTime | None = None
    updated_at: UtcDateTime | None = None
    offer_created_at: UtcDateTime | None = None
    additional_numeric_fields: dict[str, float] = Field(default_factory=dict)


class TransactionsResult(ToolResult):
    transactions: list[Transaction]
    page: PageInfo
    partial: bool = False


class CountryPlayerReference(DomainModel):
    user_id: str
    created_at: UtcDateTime | None = None


class CountryPlayersResult(ToolResult):
    country_id: str
    players: list[CountryPlayerReference]
    page: PageInfo
    partial: bool = False


class EntitySearchResult(ToolResult):
    search: str
    entity_ids: dict[str, list[str]]
    snapshot_counts: dict[str, int]
    has_more: dict[str, bool]
    has_data: bool | None = None
    offset: int
    limit: int
