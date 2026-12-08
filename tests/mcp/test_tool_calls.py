"""End-to-end tool calls through a real MCP client session against a stubbed host.

Every tool in the approved inventory is invoked at least once, plus the failure
modes that matter for model-facing usefulness: ambiguity, missing identifier,
unknown item, invalid bounds and partial composite results.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.conftest import UpstreamStub, error_code, run_mcp
from warera_mcp.config import Settings


def seed_public_routes(stub: UpstreamStub) -> None:
    stub.route(
        "user.getUserLite",
        {
            "_id": "u1",
            "username": "Kiro",
            "leveling": {"level": 12},
            "country": "c1",
            "region": "r1",
            "skills": {"production": 3.5, "management": 2},
        },
    )
    stub.route("search.searchUsers", ["u1"])
    stub.route("itemTrading.getPrices", {"iron": 12.5, "bread": 3.25})
    stub.route(
        "tradingOrder.getTopOrders",
        {
            "buyOrders": [{"price": 10, "quantity": 5}, {"price": 11, "quantity": 2}],
            "sellOrders": [{"price": 15, "quantity": 3}, {"price": 16, "quantity": 4}],
        },
    )
    stub.route(
        "country.getAllCountries",
        [
            {"_id": "c1", "name": "Italy", "code": "IT", "warsWith": ["c2"]},
            {"_id": "c2", "name": "Gaul", "code": "GA", "warsWith": ["c1"]},
        ],
    )
    stub.route(
        "country.getCountryById",
        {"_id": "c1", "name": "Italy", "code": "IT", "warsWith": ["c2"]},
    )
    stub.route(
        "region.getRegionsObject",
        {
            "r1": {"_id": "r1", "name": "Lazio", "country": "c1", "population": 500},
            "r2": {"_id": "r2", "name": "Lazio", "country": "c2", "population": 400},
        },
    )
    stub.route(
        "region.getById",
        {"_id": "r1", "name": "Lazio", "country": "c1", "population": 500, "development": 9.1},
    )
    stub.route("company.getCompanies", {"items": ["co1", "co2"]})
    stub.route(
        "company.getById",
        {
            "_id": "co1",
            "name": "Iron Works",
            "itemCode": "iron",
            "production": 250,
            "workerCount": 4,
            "user": "u1",
            "region": "r1",
        },
    )
    stub.route(
        "company.getProductionBonus", {"strategicBonus": 11, "depositBonus": 30, "total": 41}
    )
    stub.route(
        "managerOffer.getWageStats",
        {
            "allowedRange": {"min": 0.14, "max": 0.21, "average": 0.175, "source": "market"},
            "topOffer": 0.21,
            "topEligibleOffer": None,
        },
    )
    stub.route(
        "managerOffer.getManyPaginated",
        {
            "items": [
                {
                    "_id": "mo1",
                    "company": "co1",
                    "user": "u1",
                    "region": "r1",
                    "rateManagement": 0.0191,
                    "maxHourlyWage": 0.21,
                    "minManagement": 9,
                    "createdAt": "2026-12-07T17:55:28.233Z",
                }
            ],
            "nextCursor": "cursor-1",
        },
    )
    stub.route(
        "battle.getBattles",
        {
            "items": [
                {
                    "_id": "b1",
                    "type": "land",
                    "isActive": True,
                    "attacker": {"country": "c1", "damages": 100},
                    "defender": {"country": "c2", "damages": 90},
                }
            ],
            "nextCursor": "cursor-b",
        },
    )
    stub.route(
        "battle.getById",
        {
            "_id": "b1",
            "type": "land",
            "isActive": True,
            "attacker": {"country": "c1", "damages": 100, "wonRounds": 2},
            "defender": {"country": "c2", "damages": 90, "wonRounds": 1},
            "roundsToWin": 3,
        },
    )
    stub.route(
        "battle.getLiveBattleData",
        {
            "battle": "b1",
            "round": {
                "_id": "rnd1",
                "attackerDamages": 5,
                "defenderDamages": 4,
                "points": {"attacker": 2, "defender": 1},
                "nextTickAt": "2024-05-01T10:05:00Z",
            },
        },
    )
    stub.route(
        "battleRanking.getRanking",
        {
            "itemCount": 4,
            "items": [
                {"user": "u1", "rank": 1, "value": 100},
                {"user": "u2", "rank": 2, "value": 90},
                {"user": "u3", "rank": 3, "value": 80},
            ],
        },
    )
    stub.route(
        "event.getEventsPaginated",
        {
            "items": [
                {
                    "_id": "e1",
                    "type": "war",
                    "createdAt": "2024-05-01T09:00:00Z",
                    "countries": ["c1"],
                    "data": {"text": "<b>War</b> declared"},
                }
            ],
            "nextCursor": "cursor-e",
        },
    )


def test_get_player_by_id(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_player", {"user_id": "u1"})
        assert result.isError is False
        assert result.structuredContent["player"]["username"] == "Kiro"
        assert result.structuredContent["player"]["skills"] == {
            "production": 3.5,
            "management": 2.0,
        }
        assert result.structuredContent["resolved_by"] == "user_id"
        assert result.structuredContent["observed_at"].endswith("Z")

    run_mcp(settings, stub, scenario)
    assert stub.methods == {"GET"}


def test_get_player_projects_requested_fields(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_player", {"user_id": "u1", "fields": ["profile", "level"]}
        )
        player = result.structuredContent["player"]
        assert player["username"] == "Kiro"
        assert player["level"] == 12
        assert "country_id" not in player
        assert "skills" not in player

    run_mcp(settings, stub, scenario)


def test_get_player_by_username_requires_an_exact_match(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_player", {"username": "Kiro"})
        assert result.isError is False
        assert result.structuredContent["resolved_by"] == "username"

    run_mcp(settings, stub, scenario)


def test_get_player_reports_ambiguity_without_guessing(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("search.searchUsers", ["u1", "u2"])
    stub.route("user.getUserLite", {"username": "Twin"})

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_player", {"username": "Twin"})
        assert error_code(result) == "AMBIGUOUS_ENTITY"
        assert len(result.structuredContent["error"]["details"]["candidates"]) == 2

    run_mcp(settings, stub, scenario)


def test_get_player_reports_no_exact_match(settings: Settings, stub: UpstreamStub) -> None:
    stub.route("search.searchUsers", ["u1"])
    stub.route("user.getUserLite", {"_id": "u1", "username": "SomeoneElse"})

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_player", {"username": "Kiro"})
        assert error_code(result) == "NOT_FOUND"

    run_mcp(settings, stub, scenario)


def test_get_player_requires_exactly_one_identifier(settings: Settings, stub: UpstreamStub) -> None:
    async def scenario(session: Any) -> None:
        missing = await session.call_tool("get_player", {})
        assert error_code(missing) == "INVALID_INPUT"

        both = await session.call_tool("get_player", {"user_id": "u1", "username": "Kiro"})
        assert error_code(both) == "INVALID_INPUT"

    run_mcp(settings, stub, scenario)
    assert stub.requests == []


def test_get_player_companies_composes_details_and_bonus(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_player_companies", {"user_id": "u1"})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["total_count"] == 2
        assert payload["player"] == {"id": "u1", "username": "Kiro"}
        assert payload["companies"][0]["production_bonus"] == pytest.approx(0.41)

    run_mcp(settings, stub, scenario)
    assert len(stub.calls("company.getById")) == 2


def test_get_player_companies_degrades_to_partial_when_bonus_fails(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)
    stub.route_status("company.getProductionBonus", 500)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_player_companies", {"user_id": "u1"})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["partial"] is True
        assert "production_bonus" not in payload["companies"][0]
        assert any("bonus" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_get_company_overview_includes_bonus_and_region(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_company_overview",
            {"company_id": "co1", "include_region_context": True},
        )
        payload = result.structuredContent
        assert payload["company"]["item_code"] == "iron"
        assert payload["production_bonus"]["total_fraction"] == pytest.approx(0.41)
        assert payload["region"]["id"] == "r1"

    run_mcp(settings, stub, scenario)


def test_get_country_overview_with_regions(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_country_overview", {"country_id": "c1", "include_regions": True}
        )
        payload = result.structuredContent
        assert payload["country"]["name"] == "Italy"
        assert [region["id"] for region in payload["regions"]] == ["r1"]

    run_mcp(settings, stub, scenario)


def test_get_country_overview_economy_splits_core_conquered_and_lost(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)
    stub.route(
        "country.getCountryById",
        {
            "_id": "c1",
            "name": "Italy",
            "money": 250.5,
            "taxes": {"income": 10},
            "rankings": {"countryWealth": {"value": 9000.0, "rank": 3}},
        },
    )

    def region(rid: str, owner: str, initial: str, total: float, dev: float) -> dict[str, Any]:
        return {
            "_id": rid,
            "name": f"R-{rid}",
            "country": owner,
            "initialCountry": initial,
            "companyCount": 3,
            "employeeCount": 7,
            "income": {"development": dev, "employeeIncomeTax": total - dev, "total": total},
        }

    stub.route(
        "region.getRegionsObject",
        {
            "r1": region("r1", "c1", "c1", 2.0, 0.5),
            "r2": region("r2", "c1", "c2", 5.0, 1.0),
            "r3": region("r3", "c2", "c1", 4.0, 1.0),
            "r4": region("r4", "c2", "c2", 9.0, 2.0),
        },
    )

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_country_overview", {"country_id": "c1", "include_regions": True}
        )
        payload = result.structuredContent
        assert result.isError is False
        assert payload["country"]["treasury"] == pytest.approx(250.5)
        assert [r["id"] for r in payload["regions"]] == ["r2", "r1"]
        assert payload["regions"][0]["is_core"] is False
        assert payload["regions"][1]["is_core"] is True
        economy = payload["economy"]
        assert economy["region_count"] == 2
        assert economy["core_income"] == pytest.approx(2.0)
        assert economy["conquered_income"] == pytest.approx(5.0)
        assert economy["income_total"] == pytest.approx(7.0)
        assert economy["income_breakdown"] == {
            "development": pytest.approx(1.5),
            "employeeIncomeTax": pytest.approx(5.5),
        }
        assert economy["company_count"] == 6
        assert economy["employee_count"] == 14
        lost = economy["lost_core_regions"]
        assert [(r["id"], r["held_by_name"]) for r in lost] == [("r3", "Gaul")]
        assert economy["lost_core_income"] == pytest.approx(4.0)
        assert payload["country"]["wealth"] == pytest.approx(9000.0)
        assert any("coins per hour" in w for w in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_get_country_overview_by_name_is_exact(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        ok = await session.call_tool("get_country_overview", {"country_name": "italy"})
        assert ok.structuredContent["country"]["id"] == "c1"

        missing = await session.call_tool("get_country_overview", {"country_name": "Atlantis"})
        assert error_code(missing) == "NOT_FOUND"

    run_mcp(settings, stub, scenario)


def test_get_region_by_name_rejects_ambiguity(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_region", {"region_name": "Lazio"})
        assert error_code(result) == "AMBIGUOUS_ENTITY"

    run_mcp(settings, stub, scenario)


def test_get_region_by_id_includes_country(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_region", {"region_id": "r1"})
        payload = result.structuredContent
        assert payload["region"]["name"] == "Lazio"
        assert payload["country"]["name"] == "Italy"

    run_mcp(settings, stub, scenario)


def test_get_country_wars_lists_opponents_and_battles(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_wars", {"country_id": "c1"})
        payload = result.structuredContent
        assert payload["opponents"] == [{"country_id": "c2", "name": "Gaul"}]
        assert payload["active_battles"][0]["id"] == "b1"
        assert payload["active_battles"][0]["attacker"]["country_name"] == "Italy"
        assert payload["active_battles"][0]["defender"]["country_name"] == "Gaul"
        assert payload["partial"] is False

    run_mcp(settings, stub, scenario)


def test_get_country_wars_is_partial_when_battles_fail(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)
    stub.route_status("battle.getBattles", 503)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_wars", {"country_id": "c1"})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["partial"] is True
        assert payload["active_battles"] == []

    run_mcp(settings, stub, scenario)


def test_get_item_catalog_is_local_and_complete(settings: Settings, stub: UpstreamStub) -> None:
    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_item_catalog", {})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["source"] == "local_verified_catalog"
        assert payload["item_codes"] == [
            "ammo",
            "bread",
            "case1",
            "case2",
            "coca",
            "cocain",
            "concrete",
            "cookedFish",
            "fish",
            "grain",
            "heavyAmmo",
            "iron",
            "lead",
            "limestone",
            "lightAmmo",
            "livestock",
            "oil",
            "paper",
            "petroleum",
            "scraps",
            "steak",
            "steel",
            "wood",
            "woodenCase",
        ]
        assert stub.requests == []

    run_mcp(settings, stub, scenario)


def test_get_market_price_and_unknown_item(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        ok = await session.call_tool("get_market_price", {"item_code": "iron"})
        assert ok.structuredContent["price"] == 12.5
        assert ok.structuredContent["source"] == "global_price"
        assert ok.structuredContent["freshness_seconds"] >= 0

        unknown = await session.call_tool("get_market_price", {"item_code": "unobtainium"})
        assert error_code(unknown) == "NOT_FOUND"

    run_mcp(settings, stub, scenario)


def test_get_market_prices_returns_the_full_bounded_catalog(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)
    stub.route("itemTrading.getPrices", {"iron": 12.5, "bread": 3.25, "wood": 2.0})

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_market_prices", {"limit": 2})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["prices"] == {"iron": 12.5, "bread": 3.25}
        assert payload["source"] == "global_prices"
        assert any("truncated" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_search_market_reports_the_visible_book(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("search_market", {"item_code": "iron", "side": "both"})
        payload = result.structuredContent
        assert payload["best_bid"] == 11.0
        assert payload["best_ask"] == 15.0
        assert payload["spread"] == pytest.approx(4.0)
        assert [level["price"] for level in payload["buy_orders"]] == [11.0, 10.0]
        assert [level["price"] for level in payload["sell_orders"]] == [15.0, 16.0]
        assert any("not a full-market average" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_search_market_estimates_depth_for_one_side(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "search_market",
            {"item_code": "iron", "side": "sell", "depth_quantity": 4},
        )
        payload = result.structuredContent
        assert payload["best_ask"] == 15.0
        # A single-side view has no bid, so no spread can be derived.
        assert "best_bid" not in payload
        assert "spread" not in payload
        assert payload["depth"]["quantity"] == pytest.approx(4.0)
        assert payload["depth"]["estimated_vwap"] == pytest.approx(15.25)

    run_mcp(settings, stub, scenario)


def test_search_market_depth_requires_a_single_side(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "search_market", {"item_code": "iron", "side": "both", "depth_quantity": 4}
        )
        payload = result.structuredContent
        assert "depth" not in payload
        assert any("single side" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_get_manager_market_reports_hourly_wages(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_manager_market", {"country_id": "c1"})
        payload = result.structuredContent
        offer = payload["offers"][0]
        assert offer["employer_id"] == "u1" and offer["minimum_management"] == 9
        assert offer["hourly_wage_per_management_point"] == 0.0191
        assert payload["wage_range"]["average"] == 0.175
        assert payload["top_offer_hourly_wage"] == 0.21
        assert payload["page"] == {"next_cursor": "cursor-1", "has_more": True}

    run_mcp(settings, stub, scenario)
    assert stub.inputs("managerOffer.getManyPaginated") == [{"limit": 10, "countryId": "c1"}]


def test_search_battles_reports_unfiltered_page(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("search_battles", {"limit": 5})
        payload = result.structuredContent
        assert payload["battles"][0]["id"] == "b1"
        assert payload["battles"][0]["attacker"]["country_id"] == "c1"
        assert payload["battles"][0]["attacker"]["country_name"] == "Italy"
        assert payload["battles"][0]["defender"]["country_name"] == "Gaul"
        assert payload["page"]["has_more"] is True
        text = result.content[0].text
        assert "Italy vs Gaul" in text
        assert "danni 100-90" in text
        assert "next_cursor=" in text
        assert any("ordering is not guaranteed" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_search_battles_keeps_ids_when_country_name_lookup_fails(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)
    stub.route_status("country.getAllCountries", 500)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("search_battles", {"limit": 5})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["battles"][0]["attacker"]["country_id"] == "c1"
        assert "country_name" not in payload["battles"][0]["attacker"]
        assert any("country ids are returned" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_get_battle_combines_dossier_and_live(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_battle", {"battle_id": "b1"})
        payload = result.structuredContent
        assert payload["battle"]["rounds_to_win"] == 3
        assert payload["battle"]["attacker"]["country_name"] == "Italy"
        assert payload["battle"]["defender"]["country_name"] == "Gaul"
        assert "Italy vs Gaul" in result.content[0].text
        assert payload["live_status"]["round_id"] == "rnd1"
        assert payload["live_status"]["next_tick_at"].endswith("Z")
        assert payload["partial"] is False

    run_mcp(settings, stub, scenario)


def test_get_battle_returns_partial_when_live_data_fails(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)
    stub.route_status("battle.getLiveBattleData", 500)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_battle", {"battle_id": "b1"})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["partial"] is True
        assert payload["battle"]["id"] == "b1"
        assert "live_status" not in payload

    run_mcp(settings, stub, scenario)


def test_get_battle_ranking_is_truncated_locally(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_battle_ranking", {"battle_id": "b1", "limit": 2})
        payload = result.structuredContent
        assert [entry["rank"] for entry in payload["entries"]] == [1, 2]
        assert payload["item_count"] == 4
        assert payload["truncated"] is True
        assert payload["entries"][0]["name"] == "Kiro"

    run_mcp(settings, stub, scenario)


def test_search_events_sanitizes_text_and_pages(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("search_events", {"country_id": "c1"})
        payload = result.structuredContent
        assert payload["events"][0]["summary"] == "War declared"
        assert payload["page"]["next_cursor"] == "cursor-e"
        assert any("untrusted" in warning for warning in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_cursor_is_forwarded_to_the_upstream(settings: Settings, stub: UpstreamStub) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        await session.call_tool("search_events", {"limit": 3, "cursor": "opaque-cursor"})

    run_mcp(settings, stub, scenario)
    assert stub.inputs("event.getEventsPaginated") == [{"limit": 3, "cursor": "opaque-cursor"}]


def test_configuration_tools_are_anonymous_and_share_cached_snapshot(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route(
        "gameConfig.getGameConfig",
        {
            "items": {
                "bread": {
                    "type": "product",
                    "productionPoints": 10,
                    "productionNeeds": {"grain": 10},
                    "flatStats": {"healthRegenPercent": 10},
                },
                "grain": {},
            },
            "skills": {
                "production": {
                    "levels": {
                        "0": {"value": 10, "totalCost": 0, "isABar": True},
                        "1": {"value": 13, "cost": 1, "totalCost": 1},
                        "10": {"value": 40, "cost": 10, "totalCost": 55},
                    }
                }
            },
            "battle": {"healthCost": 10},
            "upgradesConfig": {
                "headquarters": {
                    "levels": {
                        "1": {
                            "level": 1,
                            "steelCost": 100,
                            "maintenanceCost": 1,
                            "stats": {"attackBonus": 5},
                        }
                    }
                }
            },
        },
    )

    async def scenario(session: Any) -> None:
        item = await session.call_tool("get_item_details", {"item_code": "bread"})
        rules = await session.call_tool("get_game_rules", {"topic": "combat"})
        skills = await session.call_tool(
            "get_skill_progression", {"skill_code": "production", "limit": 50}
        )
        upgrades = await session.call_tool("get_game_rules", {"topic": "upgrades"})
        assert item.isError is False
        assert rules.isError is False
        assert skills.isError is False
        assert upgrades.isError is False
        assert rules.structuredContent["records"][0]["id"] == "combat.health_cost"
        levels = skills.structuredContent["levels"]
        assert [level["level"] for level in levels] == [0, 1, 10]
        assert levels[0]["total_cost"] == 0
        assert "cost" not in levels[0]
        assert item.structuredContent["item"]["effects"]["health_regen_fraction"] == 0.1
        assert upgrades.structuredContent["records"][0]["steel_cost"] == 100

    run_mcp(settings, stub, scenario)
    assert len(stub.calls("gameConfig.getGameConfig")) == 1
    assert stub.methods == {"GET"}
    headers = stub.headers_for("gameConfig.getGameConfig")[0]
    assert "api-key" not in headers
    assert "authorization" not in headers


def test_company_overview_enriches_with_anonymous_official_recipe(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("company.getById", {"_id": "co-1", "itemCode": "bread"})
    stub.route("company.getProductionBonus", {"total": 0})
    stub.route(
        "gameConfig.getGameConfig",
        {
            "items": {
                "bread": {"productionPoints": 10, "productionNeeds": {"grain": 10}},
                "grain": {},
            }
        },
    )

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_company_overview", {"company_id": "co-1"})
        assert result.isError is False
        assert result.structuredContent["recipe"]["source"] == "official_game_configuration"
        assert result.structuredContent["recipe"]["inputs"] == [
            {"item_code": "grain", "quantity": 10}
        ]

    run_mcp(settings, stub, scenario)
    headers = stub.headers_for("gameConfig.getGameConfig")[0]
    assert "api-key" not in headers
    assert "authorization" not in headers


def test_raw_company_and_item_do_not_report_missing_recipes(
    settings: Settings, stub: UpstreamStub
) -> None:
    stub.route("company.getById", {"_id": "co-1", "itemCode": "fish"})
    stub.route("company.getProductionBonus", {"total": 0})
    stub.route(
        "gameConfig.getGameConfig", {"items": {"fish": {"type": "raw", "productionPoints": 40}}}
    )

    async def scenario(session: Any) -> None:
        overview = await session.call_tool("get_company_overview", {"company_id": "co-1"})
        assert overview.isError is False
        assert "recipe" not in overview.structuredContent
        assert overview.structuredContent["partial"] is False
        assert overview.structuredContent["warnings"] == []
        item = await session.call_tool("get_item_details", {"item_code": "fish"})
        assert item.isError is False
        assert item.structuredContent["item"]["production"] == {"production_points_per_unit": 40}
        assert item.structuredContent["partial"] is False

    run_mcp(settings, stub, scenario)


def test_every_v1_tool_accepts_optional_request_credentials(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed_public_routes(stub)

    async def scenario(session: Any) -> None:
        tools = await session.list_tools()
        for tool in tools.tools:
            if tool.name in {
                "get_game_rules",
                "get_skill_progression",
                "get_item_details",
                "get_game_schedule",
            }:
                assert "player_context" not in tool.inputSchema.get("properties", {}), tool.name
                continue
            assert "player_context" in tool.inputSchema.get("properties", {}), tool.name
            assert "player_context" not in tool.inputSchema.get("required", []), tool.name

        result = await session.call_tool("get_market_price", {"item_code": "iron"})
        assert result.isError is False

    run_mcp(settings, stub, scenario)


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_market", {"item_code": "iron", "side": "sideways"}),
        ("search_market", {"item_code": "iron", "max_orders": 0}),
        ("search_market", {"item_code": "iron", "max_orders": 101}),
        ("search_events", {"limit": 0}),
        ("search_events", {"limit": 500}),
        ("get_battle_ranking", {"battle_id": "b1", "entity_type": "guild"}),
        ("get_player_companies", {"user_id": "u1", "limit": 0}),
        ("get_player_companies", {"user_id": "u1", "offset": -1}),
        ("search_battles", {"limit": 11}),
        ("get_battle", {"battle_id": ""}),
    ],
)
def test_invalid_arguments_are_rejected_before_any_upstream_call(
    settings: Settings, stub: UpstreamStub, tool: str, arguments: dict[str, Any]
) -> None:
    async def scenario(session: Any) -> None:
        result = await session.call_tool(tool, arguments)
        assert result.isError is True, f"{tool} accepted {arguments}"

    run_mcp(settings, stub, scenario)
    assert stub.requests == [], f"{tool} must not reach the upstream with invalid input"
