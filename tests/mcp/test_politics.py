"""Parties, alliances and elections, driven by anonymized live captures (v0.28.6-beta)."""

from __future__ import annotations

import json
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


def seed(stub: UpstreamStub) -> None:
    for procedure in (
        "party.getManyPaginated",
        "party.getById",
        "alliance.getById",
        "election.getElections",
    ):
        stub.route(procedure, LIVE[procedure]["data"])


def test_party_search_and_member_paging(settings: Settings, stub: UpstreamStub) -> None:
    seed(stub)
    party_id = LIVE["party.getById"]["input"]["partyId"]

    async def scenario(session: Any) -> None:
        found = await session.call_tool("search_parties", {"country_id": "c1", "search": "B.A"})
        parties = found.structuredContent["parties"]
        assert parties and parties[0]["member_count"] >= 1
        assert any("untrusted" in w for w in found.structuredContent["warnings"])
        first = await session.call_tool("get_party", {"party_id": party_id, "limit": 2})
        assert len(first.structuredContent["member_ids"]) == 2
        assert first.structuredContent["has_more"] is True
        rest = await session.call_tool("get_party", {"party_id": party_id, "offset": 2})
        assert rest.structuredContent["member_ids"]
        assert rest.structuredContent["has_more"] is False

    run_mcp(settings, stub, scenario)
    assert stub.inputs("party.getManyPaginated") == [
        {"limit": 10, "countryId": "c1", "search": "B.A"}
    ]
    assert len(stub.calls("party.getById")) == 1  # Member pages share one cached read.


def test_alliance_and_identity_checks(settings: Settings, stub: UpstreamStub) -> None:
    seed(stub)
    alliance_id = LIVE["alliance.getById"]["input"]["allianceId"]

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_alliance", {"alliance_id": alliance_id})
        data = result.structuredContent
        assert data["members"] and all(m["country_id"] for m in data["members"])
        assert data["rankings"]["allianceDevelopment"]["rank"] == 5
        wrong = await session.call_tool("get_alliance", {"alliance_id": "someone-else"})
        assert error_code(wrong) == "UPSTREAM_SCHEMA_CHANGED"

    run_mcp(settings, stub, scenario)


def test_elections_require_exactly_one_scope_and_keep_vote_totals(
    settings: Settings, stub: UpstreamStub
) -> None:
    seed(stub)

    async def scenario(session: Any) -> None:
        result = await session.call_tool("get_elections", {"country_id": "c1", "limit": 2})
        elections = result.structuredContent["elections"]
        assert [e["type"] for e in elections] == ["congressList", "president"]
        congress = elections[0]
        assert congress["elected_count"] == len(congress["elected_user_ids"])
        assert sum(item["seats"] for item in congress["lists"]) == congress["elected_count"]
        assert congress["votes_by_entity"]
        missing = await session.call_tool("get_elections", {})
        assert error_code(missing) == "INVALID_INPUT"

    run_mcp(settings, stub, scenario)
    assert stub.inputs("election.getElections") == [{"limit": 2, "countryId": "c1"}]
