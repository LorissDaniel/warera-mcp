"""Damage model for one WarEra player, built from the public profile.

Every formula here is either read from the game configuration or checked against
live hits by ``python -m mu_damage validate``. Pure functions only: no I/O.

Sources:
- attack total = (skill + weapon + precision overflow) x ammo x pill x rank, all
  multiplicative; matched the profile's own ``attack.total`` on 87/87 players.
- hit outcome: a miss deals 50% and cannot crit; a crit deals x(1 + critDamages%).
- health per hit = healthCost x (1 - armor_eff) x (1 - dodge_eff), with
  armor_eff/dodge_eff = v / (v + 40), which the profile reports as
  ``totalAfterSoftCap``.
- pill (cocain): +60% attack for 8 h, then -60% for 15.5 h (game config). Damage in
  debuff is not counted: a player in debuff is excluded, a pilled one stops at pill end.
- health and hunger regenerate 10% of their maximum per hour (profile
  ``hourlyBarRegen``); one food item uses 1 hunger and restores a share of max health.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

FOOD_HEALTH_PERCENT = {"bread": 10.0, "steak": 15.0, "cookedFish": 20.0}
DEFAULT_FOOD = "cookedFish"  # same default as intel.warera.wiki
MISS_DAMAGE_FACTOR = 0.5
INACTIVE_AFTER_HOURS = 24


@dataclass(frozen=True)
class GameRules:
    health_cost_per_hit: float = 10.0
    pill_buff_hours: float = 8.0
    points_to_win_round: int = 300
    # round points per tick, keyed by points already awarded in the round (both sides)
    tick_points: tuple[tuple[int, int], ...] = (
        (1, 1),
        (100, 2),
        (200, 3),
        (300, 4),
        (400, 5),
        (500, 6),
    )
    tick_minutes: float = 2.0


@dataclass(frozen=True)
class Fighter:
    user_id: str
    username: str
    attack_base: float  # skill + weapon + precision overflow
    ammo_percent: float
    rank_percent: float
    buff_percent: float  # active pill bonus now
    debuff_percent: float  # active post-pill malus now
    precision: float  # percent, capped at 100
    crit_chance: float  # percent, capped at 100
    crit_damages: float  # percent
    armor_eff: float  # percent after soft cap
    dodge_eff: float  # percent after soft cap
    health_now: float
    health_max: float
    health_regen_h: float
    hunger_now: float
    hunger_max: float
    hunger_regen_h: float
    buff_end: datetime | None
    debuff_end: datetime | None
    last_seen: datetime | None = None
    warnings: list[str] = field(default_factory=list)

    def is_buffed(self, now: datetime) -> bool:
        return self.buff_end is not None and self.buff_end > now

    def is_debuffed(self, now: datetime) -> bool:
        return self.debuff_end is not None and self.debuff_end > now


def _num(d: dict, key: str, default: float = 0.0) -> float:
    v = d.get(key)
    return float(v) if isinstance(v, (int, float)) else default


def _ts(v: object) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def fighter_from_profile(profile: dict) -> Fighter:
    s = profile.get("skills") or {}
    atk, hp, hun = s.get("attack") or {}, s.get("health") or {}, s.get("hunger") or {}
    armor, dodge = s.get("armor") or {}, s.get("dodge") or {}
    buffs = profile.get("buffs") or {}
    warnings = []
    if not s:
        warnings.append("profilo senza skill")
    return Fighter(
        user_id=str(profile.get("_id")),
        username=str(profile.get("username") or profile.get("_id")),
        attack_base=_num(atk, "value") + _num(atk, "weapon") + _num(atk, "overflow"),
        ammo_percent=_num(atk, "ammoPercent"),
        rank_percent=_num(atk, "militaryRankPercent"),
        buff_percent=_num(atk, "buffsPercent"),
        debuff_percent=_num(atk, "debuffsPercent"),
        precision=min(_num(s.get("precision") or {}, "total", 50.0), 100.0),
        crit_chance=min(_num(s.get("criticalChance") or {}, "total", 10.0), 100.0),
        crit_damages=_num(s.get("criticalDamages") or {}, "total", 100.0),
        # exact v/(v+40) from the raw total; the profile's totalAfterSoftCap is rounded
        armor_eff=_soft_cap(_num(armor, "total"))
        if "total" in armor
        else _num(armor, "totalAfterSoftCap"),
        dodge_eff=_soft_cap(_num(dodge, "total"))
        if "total" in dodge
        else _num(dodge, "totalAfterSoftCap"),
        health_now=_num(hp, "currentBarValue"),
        health_max=_num(hp, "total", 100.0),
        health_regen_h=_num(hp, "hourlyBarRegen"),
        hunger_now=_num(hun, "currentBarValue"),
        hunger_max=_num(hun, "total", 4.0),
        hunger_regen_h=_num(hun, "hourlyBarRegen"),
        buff_end=_ts(buffs.get("buffEndAt")),
        debuff_end=_ts(buffs.get("debuffEndAt")),
        last_seen=_ts((profile.get("dates") or {}).get("lastConnectionAt")),
        warnings=warnings,
    )


def _soft_cap(total: float) -> float:
    return 100.0 * total / (total + 40.0) if total > 0 else 0.0


def attack(f: Fighter) -> float:
    """Attack before battle bonuses, with the pill buff or debuff active right now."""
    return (
        f.attack_base
        * (1 + f.ammo_percent / 100)
        * (1 + f.rank_percent / 100)
        * (1 + f.buff_percent / 100)
        * (1 - f.debuff_percent / 100)
    )


def hit_factor(f: Fighter) -> float:
    """Expected damage per hit as a multiple of attack (precision and crit mix)."""
    p, c, cd = f.precision / 100, f.crit_chance / 100, f.crit_damages / 100
    return p * (1 + c * cd) + (1 - p) * MISS_DAMAGE_FACTOR


def health_per_hit(f: Fighter, rules: GameRules = GameRules()) -> float:
    return rules.health_cost_per_hit * (1 - f.armor_eff / 100) * (1 - f.dodge_eff / 100)


def _hours_until(t: datetime | None, now: datetime) -> float:
    return max(0.0, (t - now).total_seconds() / 3600) if t is not None else 0.0


def active_hours(f: Fighter, now: datetime) -> float:
    """Hours of damage we count from now: debuff damage is never counted.

    Pilled: until the pill ends. In debuff: excluded (0 h). Not pilled: no limit.
    """
    if f.is_buffed(now):
        return _hours_until(f.buff_end, now)
    if f.is_debuffed(now):
        return 0.0
    return math.inf


@dataclass(frozen=True)
class Window:
    hours: float  # hours actually counted (the pill may end before the window)
    hits: float
    damage: float


def _window(f: Fighter, hours: float, food_hp: float, dph: float, rules: GameRules) -> Window:
    """Hits and damage within ``hours`` from now at the current damage per hit.

    Health and food on hand are spent now; health and whole food items regenerated later
    are spent as they come.
    """
    hph = health_per_hit(f, rules)
    if hph <= 0:
        return Window(hours, 0.0, 0.0)
    food_now = math.floor(max(0.0, f.hunger_now))
    health = max(0.0, f.health_now) + food_now * food_hp
    if hours == 0 and f.health_now < hph and food_now == 0:
        health = 0.0  # not enough health for a single hit and nothing to eat
    food_later = math.floor(max(0.0, f.hunger_now) + f.hunger_regen_h * hours) - food_now
    health += f.health_regen_h * hours + food_later * food_hp
    hits = health / hph
    return Window(hours, hits, hits * dph)


@dataclass(frozen=True)
class Estimate:
    user_id: str
    username: str
    pill_state: str  # "pillato", "in debuff", "non pillato"
    excluded: bool  # in debuff: left out of every window and of the totals
    damage_per_hit: float  # right now
    burst: Window
    pill: Window  # until the pill ends; 8 h when not pilled
    round: Window | None  # until the end of the selected battle round
    warnings: list[str]


def estimate(
    f: Fighter,
    now: datetime,
    *,
    battle_bonus_percent: float = 0.0,
    food: str = DEFAULT_FOOD,
    round_hours: float | None = None,
    rules: GameRules = GameRules(),
) -> Estimate:
    """Burst, damage until the pill ends and, if given, until the round ends.

    Current state only: nobody is assumed to take a new pill, and damage in debuff is
    not counted (a pilled player stops counting when the pill ends).
    """
    warnings = list(f.warnings)
    if (
        f.last_seen is not None
        and (now - f.last_seen).total_seconds() > INACTIVE_AFTER_HOURS * 3600
    ):
        warnings.append(f"inattivo da {(now - f.last_seen).total_seconds() / 3600:.0f} h")
    active = active_hours(f, now)
    excluded = active == 0
    if f.is_buffed(now):
        state, pill_hours = "pillato", active
    elif excluded:
        state, pill_hours = "in debuff", 0.0
    else:
        state, pill_hours = "non pillato", rules.pill_buff_hours
    dph = attack(f) * (1 + battle_bonus_percent / 100) * hit_factor(f)
    count_dph = 0.0 if excluded else dph
    food_hp = FOOD_HEALTH_PERCENT[food] / 100 * f.health_max
    return Estimate(
        user_id=f.user_id,
        username=f.username,
        pill_state=state,
        excluded=excluded,
        damage_per_hit=dph,
        burst=_window(f, 0.0, food_hp, count_dph, rules),
        pill=_window(f, pill_hours, food_hp, count_dph, rules),
        round=_window(f, min(round_hours, active), food_hp, count_dph, rules)
        if round_hours is not None
        else None,
        warnings=warnings,
    )


def round_hours_left(
    attacker_points: int,
    defender_points: int,
    hours_to_next_tick: float,
    rules: GameRules = GameRules(),
) -> dict[str, float]:
    """Earliest end of the round for each side, if that side won every tick from now.

    One tick every ``tick_minutes``; each awards points to one side according to the
    points already awarded in the round (``battle.tickPoints``, checked on 24 live rounds).
    """
    table = sorted(rules.tick_points)
    out = {}
    for side, own, other in (
        ("attacker", attacker_points, defender_points),
        ("defender", defender_points, attacker_points),
    ):
        ticks, total = 0, own + other
        while own < rules.points_to_win_round:
            step = next((p for k, p in reversed(table) if total >= k), table[0][1])
            own, total, ticks = own + step, total + step, ticks + 1
        out[side] = hours_to_next_tick + max(0, ticks - 1) * rules.tick_minutes / 60
    return out
