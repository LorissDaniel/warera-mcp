"""Canonical outputs of the diplomacy, bloc, unrest and combat-buff tools."""

from __future__ import annotations

from pydantic import Field

from warera_mcp.domain.models import DomainModel, PageInfo, ToolResult, UtcDateTime


class CountryLink(DomainModel):
    country_id: str
    name: str | None = None


class DefensivePact(CountryLink):
    bonus_fraction: float | None = None
    damage_dealt: float | None = None


class AttackBlock(CountryLink):
    until: UtcDateTime


class CountryDiplomacyResult(ToolResult):
    country: CountryLink
    alliance_id: str | None = None
    alliance_name: str | None = None
    sworn_enemy: CountryLink | None = None
    defensive_pacts: list[DefensivePact] = Field(default_factory=list)
    allies: list[CountryLink] = Field(default_factory=list)
    wars_with: list[CountryLink] = Field(default_factory=list)
    attack_blocked_until: list[AttackBlock] = Field(default_factory=list)
    expired_attack_blocks: int = 0
    partial: bool = False


class StrategicRegion(DomainModel):
    region_id: str
    name: str | None = None
    country_id: str | None = None
    country_name: str | None = None


class StrategicResourceHolding(DomainModel):
    code: str
    region_count: int
    regions: list[StrategicRegion]


class StrategicResourcesResult(ToolResult):
    scope: str
    alliance_id: str | None = None
    countries: list[CountryLink] = Field(default_factory=list)
    resources: list[StrategicResourceHolding] = Field(default_factory=list)
    skill_bonuses: dict[str, float] = Field(default_factory=dict)
    production_bonus_fraction: float | None = None
    development_bonus_fraction: float | None = None
    partial: bool = False


class AllianceSummary(DomainModel):
    id: str
    name: str | None = None
    leader_id: str | None = None
    members: list[CountryLink] = Field(default_factory=list)
    member_count: int = 0
    current_development: float | None = None
    core_development: float | None = None
    average_development: float | None = None


class AllianceListResult(ToolResult):
    alliances: list[AllianceSummary]
    page: PageInfo
    unaligned_countries: list[CountryLink] | None = None
    partial: bool = False


class UnrestContribution(DomainModel):
    user_id: str | None = None
    amount: float | None = None
    resource: str | None = None
    at: UtcDateTime | None = None


class CountryUnrestResult(ToolResult):
    country_id: str
    bar: float | None = None
    bar_max: float | None = None
    fill_fraction: float | None = None
    is_full: bool | None = None
    on_revolution_cooldown: bool | None = None
    last_contribution_at: UtcDateTime | None = None
    contributions: list[UnrestContribution] = Field(default_factory=list)
    page_raised: float = 0
    page_lowered: float = 0
    total_contributions: int | None = None
    page: int
    pages: int | None = None
    partial: bool = False


class BuffedPlayer(DomainModel):
    user_id: str
    username: str | None = None
    country_id: str | None = None
    mu_id: str | None = None
    attack_total: float | None = None
    effect_percent: float | None = None
    ends_at: UtcDateTime | None = None


class BuffCounts(DomainModel):
    scanned: int = 0
    active: int = 0
    buffed: int = 0
    debuffed: int = 0
    buffed_active: int = 0
    debuffed_active: int = 0
    active_attack_total: float = 0
    buffed_attack_total: float = 0
    debuffed_attack_total: float = 0


class CountryBuffCoverage(BuffCounts):
    country_id: str
    name: str | None = None
    listed: int = 0
    truncated: bool = False


class MilitaryUnitBuffs(DomainModel):
    mu_id: str
    scanned: int = 0
    buffed: int = 0
    debuffed: int = 0


class CombatBuffScanResult(ToolResult):
    scope: str
    scope_id: str
    active_within_hours: int
    totals: BuffCounts
    buffed_share_of_active: float | None = None
    buffed_attack_share_of_active: float | None = None
    buff_codes: dict[str, int] = Field(default_factory=dict)
    buffs_ending_within: dict[str, int] = Field(default_factory=dict)
    debuffs_ending_within: dict[str, int] = Field(default_factory=dict)
    countries: list[CountryBuffCoverage] = Field(default_factory=list)
    military_units: list[MilitaryUnitBuffs] = Field(default_factory=list)
    strongest_buffed: list[BuffedPlayer] = Field(default_factory=list)
    strongest_debuffed: list[BuffedPlayer] = Field(default_factory=list)
    partial: bool = False


class ArmyExpenseTotal(DomainModel):
    kind: str
    quantity: float | None = None
    money: float | None = None


class ArmyExpenseByUnit(ArmyExpenseTotal):
    mu_id: str
    mu_name: str | None = None


class ArmyExpenseEntry(ArmyExpenseTotal):
    day: str | None = None
    at: UtcDateTime | None = None
    mu_id: str | None = None
    mu_name: str | None = None
    item_code: str | None = None


class MuSponsorship(DomainModel):
    mu_id: str
    mu_name: str | None = None
    members_count: int | None = None
    hq_level: int | None = None
    status: str | None = None
    since: UtcDateTime | None = None


class Donor(DomainModel):
    user_id: str
    amount: float | None = None
    first_donation_at: UtcDateTime | None = None
    last_donation_at: UtcDateTime | None = None


class CountryFinancesResult(ToolResult):
    country: CountryLink
    treasury: float | None = None
    wealth: float | None = None
    taxes: dict[str, float] | None = None
    hourly_income: dict[str, float] | None = None
    projected_daily_income: float | None = None
    army_spending_by_kind: list[ArmyExpenseTotal] = Field(default_factory=list)
    army_spending_by_unit: list[ArmyExpenseByUnit] = Field(default_factory=list)
    recent_army_expenses: list[ArmyExpenseEntry] = Field(default_factory=list)
    active_sponsorships: list[MuSponsorship] = Field(default_factory=list)
    offered_sponsorships: int = 0
    past_sponsorships: int = 0
    donations_total: float | None = None
    donor_count: int | None = None
    top_donors: list[Donor] = Field(default_factory=list)
    partial: bool = False
