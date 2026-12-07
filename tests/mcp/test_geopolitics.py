"""Diplomacy, blocs, strategic resources, unrest and pill scans (v0.28.6 live shapes)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from tests.conftest import UpstreamStub, error_code, run_mcp
from warera_mcp.config import Settings

LIVE = {
    entry["procedure"]: entry
    for entry in json.loads(
        (Path(__file__).parents[1] / "contract/fixtures/live_2026_12.json").read_text()
    )["entries"]
}


def iso(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat().replace("+00:00", "Z")


def countries() -> list[dict[str, Any]]:
    return [
        {
            "_id": "anon-geo-1",
            "name": "Home",
            "allianceId": "al1",
            "allies": ["anon-geo-2"],
            "warsWith": ["enemy"],
            "nonAggressionUntil": {
                "anon-geo-3": iso(timedelta(hours=5)),
                "anon-geo-4": iso(timedelta(days=-30)),
            },
        },
        {"_id": "anon-geo-2", "name": "Friend", "allianceId": "al1"},
        {"_id": "anon-geo-3", "name": "Neighbour"},
        {"_id": "enemy", "name": "Foe"},
    ]


def test_diplomacy_resolves_names_and_keeps_only_running_timers(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("countryDiplomacy.getByCountry", LIVE["countryDiplomacy.getByCountry"]["data"])
    stub.route("country.getAllCountries", countries())
    stub.route("alliance.getById", {"_id": "al1", "name": "Bloc"})

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_diplomacy", {"country_id": "anon-geo-1"})
        data = result.structuredContent
        assert data["country"]["name"] == "Home"
        assert data["alliance_name"] == "Bloc"
        pacts = data["defensive_pacts"]
        assert len(pacts) == 13 and pacts[0]["name"] == "Friend"
        assert pacts[0]["bonus_fraction"] == 0.1 and pacts[0]["damage_dealt"] == 23438802
        assert [b["name"] for b in data["attack_blocked_until"]] == ["Neighbour"]
        assert data["expired_attack_blocks"] == 1
        assert data["wars_with"] == [{"country_id": "enemy", "name": "Foe"}]
        assert "sworn_enemy" not in data
        assert any("not proof of a signed" in w for w in data["warnings"])
        missing = await session.call_tool("get_country_diplomacy", {"country_id": "nowhere"})
        assert error_code(missing) == "NOT_FOUND"

    run_mcp(settings, stub, scenario)


def test_strategic_resources_name_regions_and_need_one_scope(
    settings: Settings, stub: UpstreamStub
) -> None:
    payload = LIVE["alliance.getStrategicResourceBonuses"]["data"]
    stub.route("alliance.getStrategicResourceBonuses", payload)
    stub.route("country.getAllCountries", countries())
    stub.route(
        "region.getRegionsObject", {"anon-geo-52": {"name": "Ore Hills", "country": "anon-geo-2"}}
    )

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_strategic_resources", {"alliance_id": "anon-geo-47"})
        data = result.structuredContent
        assert data["scope"] == "alliance" and len(data["countries"]) == 17
        gold = next(r for r in data["resources"] if r["code"] == "gold")
        assert gold["region_count"] == 3
        assert gold["regions"][0] == {
            "region_id": "anon-geo-52",
            "name": "Ore Hills",
            "country_id": "anon-geo-2",
            "country_name": "Friend",
        }
        assert data["skill_bonuses"]["energy"] == 10
        assert data["development_bonus_fraction"] == 0.4
        both = await session.call_tool(
            "get_strategic_resources", {"alliance_id": "a", "country_id": "c"}
        )
        assert error_code(both) == "INVALID_INPUT"

    run_mcp(settings, stub, scenario)


def test_alliance_search_lists_members_and_unaligned_countries(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("alliance.getManyPaginated", LIVE["alliance.getManyPaginated"]["data"])
    stub.route("country.getAllCountries", countries())

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "search_alliances", {"limit": 3, "search": "FA", "include_unaligned": True}
        )
        data = result.structuredContent
        assert len(data["alliances"]) == 3
        first = data["alliances"][0]
        assert first["member_count"] == len(first["members"]) > 0
        assert data["page"]["has_more"] is True
        assert [c["name"] for c in data["unaligned_countries"]] == ["Foe", "Neighbour"]

    run_mcp(settings, stub, scenario)
    assert stub.inputs("alliance.getManyPaginated") == [{"limit": 3, "search": "FA"}]


def test_unrest_reports_fill_and_signed_page_totals(settings: Settings, stub: UpstreamStub) -> None:
    stub.route("country.getUnrestData", LIVE["country.getUnrestData"]["data"])
    contributions = LIVE["contribution.getCountryUnrestContributions"]["data"]
    stub.route("contribution.getCountryUnrestContributions", contributions)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_unrest", {"country_id": "c1", "page": 2})
        data = result.structuredContent
        assert round(data["fill_fraction"], 3) == round(10917 / 59603, 3)
        assert len(data["contributions"]) == 10
        amounts = [c["amount"] for c in contributions["results"]]
        assert data["page_raised"] == sum(a for a in amounts if a > 0)
        assert data["page_lowered"] == -sum(a for a in amounts if a < 0)
        assert data["total_contributions"] == contributions["count"]

    run_mcp(settings, stub, scenario)
    assert stub.inputs("contribution.getCountryUnrestContributions") == [
        {"countryId": "c1", "page": 2}
    ]


def profile(user_id: str) -> dict[str, Any]:
    """Synthetic profiles: u0-u3 buffed, u4 debuffed, u5 expired buff, u6 inactive buffed."""
    index = int(user_id[1:])
    buffs: dict[str, Any] | None = None
    if index <= 3 or index == 6:
        buffs = {"buffCodes": ["cocain"], "buffEndAt": iso(timedelta(hours=index + 0.5))}
    elif index == 4:
        buffs = {"debuffCodes": ["cocain"], "debuffEndAt": iso(timedelta(hours=10))}
    elif index == 5:
        buffs = {"buffCodes": ["cocain"], "buffEndAt": iso(timedelta(hours=-1))}
    seen = timedelta(days=-3) if index == 6 else timedelta(minutes=-5)
    record: dict[str, Any] = {
        "_id": user_id,
        "username": f"player{index}",
        "mu": "mu-a" if index % 2 == 0 else "mu-b",
        "dates": {"lastConnectionAt": iso(seen)},
        "skills": {
            "attack": {
                "total": 100 * (index + 1),
                "buffsPercent": 60 if buffs and "buffCodes" in buffs else 0,
                "debuffsPercent": 60 if index == 4 else 0,
            }
        },
    }
    if buffs is not None:
        record["buffs"] = buffs
    return record


def test_combat_buffs_count_active_pills_debuffs_and_expiries(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("country.getAllCountries", countries())
    stub.route(
        "user.getUsersByCountry",
        {"items": [{"_id": f"u{i}"} for i in range(8)], "nextCursor": None},
    )
    stub.route_by_input("user.getUserById", lambda params: profile(params["userId"]))

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_combat_buffs", {"country_id": "anon-geo-1", "top": 2})
        data = result.structuredContent
        totals = data["totals"]
        assert totals["scanned"] == 8 and totals["active"] == 7
        assert totals["buffed"] == 5 and totals["buffed_active"] == 4
        assert totals["debuffed_active"] == 1
        assert data["buffed_share_of_active"] == 4 / 7
        active_attack = sum(100 * (i + 1) for i in range(8) if i != 6)
        assert data["buffed_attack_share_of_active"] == 1000 / active_attack
        assert data["buff_codes"] == {"cocain": 6}
        assert data["buffs_ending_within"]["1h"] == 1
        assert data["buffs_ending_within"]["24h"] == 5
        assert data["debuffs_ending_within"] == {"1h": 0, "3h": 0, "6h": 0, "12h": 1, "24h": 1}
        assert [p["username"] for p in data["strongest_buffed"]] == ["player6", "player3"]
        assert data["strongest_debuffed"][0]["effect_percent"] == 60
        assert data["military_units"][0] == {
            "mu_id": "mu-a",
            "scanned": 4,
            "buffed": 3,
            "debuffed": 1,
        }
        assert data["countries"][0]["name"] == "Home" and data["partial"] is False

    run_mcp(settings, stub, scenario)


def test_alliance_buff_scan_stops_at_the_player_budget(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("country.getAllCountries", countries())
    stub.route(
        "alliance.getById",
        {
            "_id": "al1",
            "memberCountries": [
                {"country": "anon-geo-1", "suspended": False},
                {"country": "anon-geo-2", "suspended": False},
                {"country": "gone", "suspended": True},
            ],
        },
    )
    stub.route(
        "user.getUsersByCountry", {"items": [{"_id": f"u{i}"} for i in range(4)], "nextCursor": "n"}
    )
    stub.route_by_input("user.getUserById", lambda params: profile(params["userId"]))

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_combat_buffs", {"alliance_id": "al1", "max_players": 3}
        )
        data = result.structuredContent
        assert data["scope"] == "alliance" and data["totals"]["scanned"] == 3
        assert [(c["country_id"], c["truncated"]) for c in data["countries"]] == [
            ("anon-geo-1", True),
            ("anon-geo-2", True),
        ]
        assert data["partial"] is True
        assert any("time budget was reached" in w for w in data["warnings"])

    run_mcp(settings, stub, scenario)
    # Countries are listed concurrently (one page each), then trimmed to the budget.
    assert len(stub.calls("user.getUsersByCountry")) == 2


async def test_buff_scan_marks_a_country_still_listing_at_the_deadline(
    stub: UpstreamStub, cache: Any, monkeypatch: Any
) -> None:
    """A listing cut off by the time budget is reported as truncated, not raised."""
    import asyncio

    from warera_mcp.application import ServiceRuntime, build_services
    from warera_mcp.application.geopolitics import GeopoliticsService
    from warera_mcp.warera.client import WareraQueryClient

    settings = Settings(
        batch_window_seconds=0.005,
        max_retries=0,
        outbound_rate_per_second=1000,
        outbound_rate_burst=1000,
        tool_deadline_seconds=3.0,
    )
    stub.route("country.getAllCountries", countries())
    stub.route(
        "alliance.getById",
        {
            "_id": "al1",
            "memberCountries": [
                {"country": "anon-geo-1", "suspended": False},
                {"country": "anon-geo-2", "suspended": False},
            ],
        },
    )
    stub.route_by_input("user.getUserById", lambda params: profile(params["userId"]))

    original = GeopoliticsService._scan_country

    async def slow_second_country(
        self: GeopoliticsService, operation: str, state: Any, entry: Any, cid: str | None
    ) -> None:
        if entry.country_id == "anon-geo-2":
            await asyncio.sleep(60)
        await original(self, operation, state, entry, cid)

    stub.route(
        "user.getUsersByCountry", {"items": [{"_id": "u0"}, {"_id": "u1"}], "nextCursor": None}
    )
    monkeypatch.setattr(GeopoliticsService, "_scan_country", slow_second_country)
    client = WareraQueryClient(settings, cache=cache, transport=stub.transport())
    try:
        services = build_services(ServiceRuntime(client=client, settings=settings))
        result = await services.geopolitics.get_combat_buffs(
            country_id=None, alliance_id="al1", max_players=100, active_within_hours=24, top=5
        )
    finally:
        await client.aclose()
    assert result.totals.scanned == 2 and result.partial is True
    assert [(c.country_id, c.listed, c.truncated) for c in result.countries] == [
        ("anon-geo-1", 2, False),
        ("anon-geo-2", 0, True),
    ]
