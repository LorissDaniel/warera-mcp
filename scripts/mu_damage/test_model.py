"""Run from ``scripts``: python -m pytest mu_damage -q"""

from datetime import UTC, datetime, timedelta

import pytest

from mu_damage.model import (
    attack,
    estimate,
    fighter_from_profile,
    health_per_hit,
    hit_factor,
    round_hours_left,
)

NOW = datetime(2026, 12, 8, 18, 0, tzinfo=UTC)

# Skill block observed on a live profile on 2026-12-08 (pilled, sniper, light ammo).
PROFILE = {
    "_id": "u1",
    "username": "tester",
    "buffs": {"buffCodes": ["cocain"], "buffEndAt": (NOW + timedelta(hours=4)).isoformat()},
    "skills": {
        "attack": {
            "value": 225,
            "weapon": 111,
            "overflow": 24,
            "ammoPercent": 10,
            "buffsPercent": 60,
            "debuffsPercent": 0,
            "militaryRankPercent": 50,
            "total": 950,
        },
        "precision": {"total": 100},
        "criticalChance": {"total": 57},
        "criticalDamages": {"total": 272},
        "armor": {"total": 75, "totalAfterSoftCap": 65},
        "dodge": {"total": 50, "totalAfterSoftCap": 56},
        "health": {"currentBarValue": 100, "total": 150, "hourlyBarRegen": 15},
        "hunger": {"currentBarValue": 2.7, "total": 7, "hourlyBarRegen": 0.7},
    },
}


def test_attack_matches_profile_total() -> None:
    f = fighter_from_profile(PROFILE)
    assert attack(f) == pytest.approx(950, abs=1)


def test_hit_factor_full_precision() -> None:
    f = fighter_from_profile(PROFILE)
    assert hit_factor(f) == pytest.approx(1 + 0.57 * 2.72)


def test_miss_is_half_damage_without_crit() -> None:
    f = fighter_from_profile(
        {
            **PROFILE,
            "skills": {
                **PROFILE["skills"],
                "precision": {"total": 50},
                "criticalChance": {"total": 0},
            },
        }
    )
    assert hit_factor(f) == pytest.approx(0.5 * 1 + 0.5 * 0.5)


def test_health_per_hit_uses_armor_and_dodge() -> None:
    f = fighter_from_profile(PROFILE)
    assert health_per_hit(f) == pytest.approx(10 * (1 - 75 / 115) * (1 - 50 / 90))


def test_burst_and_horizon() -> None:
    f = fighter_from_profile(PROFILE)
    e = estimate(f, NOW, food="bread")
    hph = 10 * (1 - 75 / 115) * (1 - 50 / 90)
    assert e.pill_state == "pillato"
    assert e.pill.hours == pytest.approx(4)
    assert e.burst.hits == pytest.approx((100 + 2 * 15) / hph)  # 2 whole food items of 10%
    # 100 health + 4 h x 15 regen + floor(2.7 + 4 x 0.7) = 5 whole bread of 15
    assert e.pill.hits == pytest.approx((100 + 60 + 5 * 15) / hph)


def test_matches_intel_warera_wiki_formula() -> None:
    """Same inputs as intel.warera.wiki's simulator (chunk 0yz5uh4w5g9a8.js, 2026-12-08)."""
    p = PROFILE["skills"]
    dmg = 950 * 1 * (1 + 0.57 * 2.72)  # precision 100: no misses
    hph = 10 * (1 - 75 / 115) * (1 - 50 / 90)
    food = 5  # floor(2.7 + 0.7 x 4)
    intel_window = dmg * (100 + 15 * 4 + 0.2 * food * p["health"]["total"]) / hph * 2.05
    e = estimate(fighter_from_profile(PROFILE), NOW, battle_bonus_percent=105, food="cookedFish")
    assert e.pill.damage == pytest.approx(intel_window, rel=1e-3)


def test_no_burst_without_health_or_food() -> None:
    skills = {
        **PROFILE["skills"],
        "health": {"currentBarValue": 1, "total": 150, "hourlyBarRegen": 15},
        "hunger": {"currentBarValue": 0.5, "total": 7, "hourlyBarRegen": 0.7},
    }
    e = estimate(fighter_from_profile({**PROFILE, "skills": skills}), NOW)
    assert e.burst.hits == 0


def test_round_window_stops_when_the_pill_ends() -> None:
    """Round ends 6 h from now, pill in 4 h: the 2 h of debuff are not counted."""
    f = fighter_from_profile(PROFILE)
    e = estimate(f, NOW, food="bread", round_hours=6)
    assert e.round is not None
    assert e.round.hours == pytest.approx(4)
    assert e.round.damage == pytest.approx(e.pill.damage)


def test_round_window_shorter_than_the_pill() -> None:
    f = fighter_from_profile(PROFILE)
    e = estimate(f, NOW, food="bread", round_hours=1)
    hph = 10 * (1 - 75 / 115) * (1 - 50 / 90)
    # 100 health + 2 bread now + 1 h x 15 regen; floor(2.7 + 0.7) = 3 bread, 1 more later
    assert e.round is not None
    assert e.round.hits == pytest.approx((100 + 2 * 15 + 15 + 1 * 15) / hph)


def test_player_in_debuff_is_excluded() -> None:
    skills = {
        **PROFILE["skills"],
        "attack": {**PROFILE["skills"]["attack"], "buffsPercent": 0, "debuffsPercent": 60},
    }
    debuffed = {
        **PROFILE,
        "skills": skills,
        "buffs": {"debuffEndAt": (NOW + timedelta(hours=10)).isoformat()},
    }
    e = estimate(fighter_from_profile(debuffed), NOW, round_hours=3)
    assert e.pill_state == "in debuff"
    assert e.excluded
    assert e.burst.damage == e.pill.damage == 0
    assert e.round is not None and e.round.damage == 0


def test_player_without_pill_counts_for_the_whole_round() -> None:
    clean = {
        **PROFILE,
        "buffs": {},
        "skills": {
            **PROFILE["skills"],
            "attack": {**PROFILE["skills"]["attack"], "buffsPercent": 0},
        },
    }
    e = estimate(fighter_from_profile(clean), NOW, round_hours=12)
    assert not e.excluded
    assert e.pill.hours == 8
    assert e.round is not None and e.round.hours == 12


def test_round_hours_left_takes_both_sides() -> None:
    # 67-1 after 68 points: the attacker needs 233 more, 1 point per tick until 100 total,
    # then 2 per tick until 200 total, then 3: 32 + 50 + 34 = 116 ticks of 2 minutes.
    sides = round_hours_left(67, 1, hours_to_next_tick=0.5)
    assert sides["attacker"] == pytest.approx(0.5 + 115 * 2 / 60)
    assert sides["defender"] > sides["attacker"]
