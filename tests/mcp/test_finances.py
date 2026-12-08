"""Country finances, ranking history and congress seats (v0.28.6 live shapes)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import UpstreamStub, run_mcp
from warera_mcp.config import Settings

LIVE = {
    entry["procedure"]: entry
    for entry in json.loads(
        (Path(__file__).parents[1] / "contract/fixtures/live_2026_12_finances.json").read_text()
    )["entries"]
}
COUNTRY = LIVE["stateArmyExpense.getOverview"]["input"]["countryId"]


def seed(stub: UpstreamStub) -> None:
    for procedure, entry in LIVE.items():
        stub.route(procedure, entry["data"])
    stub.route(
        "country.getCountryById",
        {
            "_id": COUNTRY,
            "name": "Lowlands",
            "money": 200.69,
            "taxes": {"income": 17, "market": 0, "manager": 0},
            "income": {"development": 87.33, "employeeIncomeTax": 296.37, "total": 383.7},
            "rankings": {"countryWealth": {"value": 75111.95, "rank": 13}},
        },
    )


def test_country_finances_combines_income_spending_and_donations(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed(stub)
    overview = LIVE["stateArmyExpense.getOverview"]["data"]
    totals = LIVE["donation.getTotalDonations"]["data"]

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_country_finances", {"country_id": COUNTRY, "top_donors": 2, "top_units": 3}
        )
        payload = result.structuredContent
        assert result.isError is False
        assert payload["partial"] is False
        assert payload["country"]["name"] == "Lowlands"
        assert payload["treasury"] == pytest.approx(200.69)
        assert payload["wealth"] == pytest.approx(75111.95)
        assert payload["projected_daily_income"] == pytest.approx(383.7 * 24)
        kinds = {row["kind"]: row for row in payload["army_spending_by_kind"]}
        assert set(kinds) == {row["kind"] for row in overview["byKind"]}
        assert len(payload["army_spending_by_unit"]) == 3
        money = [row.get("money") or 0 for row in payload["army_spending_by_unit"]]
        assert money == sorted(money, reverse=True)
        assert payload["recent_army_expenses"]
        assert payload["active_sponsorships"][0]["mu_name"] == "Anonymized name"
        assert payload["donations_total"] == pytest.approx(totals["totalAmount"])
        assert payload["donor_count"] == totals["donorCount"]
        assert len(payload["top_donors"]) == 2
        assert payload["top_donors"][0]["amount"] >= payload["top_donors"][1]["amount"]

    run_mcp(settings, stub, scenario)


def test_country_finances_degrades_when_spending_is_unavailable(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed(stub)
    stub.route_status("stateArmyExpense.getOverview", 500)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_finances", {"country_id": COUNTRY})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["partial"] is True
        assert payload["army_spending_by_kind"] == []
        assert any("state-army spending totals" in w for w in payload["warnings"])

    run_mcp(settings, stub, scenario)


def test_ranking_history_reports_change_and_other_rankings(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed(stub)
    points = sorted(LIVE["rankingSnapshot.getHistory"]["data"], key=lambda p: p["day"])

    async def scenario(session: Any) -> None:
        result = await session.call_tool(
            "get_ranking_history",
            {
                "ranking_type": "countryWealth",
                "entity_id": COUNTRY,
                "range": "7d",
                "include_all_rankings": True,
            },
        )
        payload = result.structuredContent
        assert result.isError is False
        assert [p["day"] for p in payload["points"]] == [p["day"] for p in points]
        assert payload["first_value"] == pytest.approx(points[0]["value"])
        assert payload["last_value"] == pytest.approx(points[-1]["value"])
        assert payload["value_change"] == pytest.approx(points[-1]["value"] - points[0]["value"])
        assert payload["best_rank"] == min(p["rank"] for p in points)
        assert "countryWealth" in payload["recent_ranks"]
        assert len(payload["recent_days"]) == len(payload["recent_ranks"]["countryWealth"])

        bad = await session.call_tool(
            "get_ranking_history",
            {"ranking_type": "countryWealth", "entity_id": COUNTRY, "range": "2d"},
        )
        assert bad.isError is True

    run_mcp(settings, stub, scenario)


def test_country_government_counts_congress_seats_by_party(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed(stub)
    seats = LIVE["government.getCongressSeats"]["data"]
    stub.route("government.getByCountryId", {"_id": "gov1", "country": COUNTRY})
    stub.route("party.getById", {"_id": seats[0]["party"], "name": "Blue Party"})

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_government", {"country_id": COUNTRY})
        payload = result.structuredContent
        assert result.isError is False
        assert payload["congress_seats_total"] == len(seats)
        by_party = payload["congress_seats_by_party"]
        assert sum(p["seats"] for p in by_party) == len(seats)
        assert [p["seats"] for p in by_party] == sorted(
            (p["seats"] for p in by_party), reverse=True
        )
        named = [p for p in by_party if p.get("party_name") == "Blue Party"]
        assert named and named[0]["party_id"] == seats[0]["party"]

    run_mcp(settings, stub, scenario)


def test_country_finances_requires_a_country(settings: Settings, stub: UpstreamStub) -> None:
    seed(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_country_finances", {})
        assert result.isError is True

    run_mcp(settings, stub, scenario)
