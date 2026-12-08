"""Anonymous WarEra API reads and the MU snapshot shared by the CLI and the Discord bot.

Only public GET reads against api2.warera.io: none of the procedures used here needs a
credential. A credential is added per procedure only when the game requires it, never
globally.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from mu_damage.model import (
    DEFAULT_FOOD,
    Estimate,
    GameRules,
    estimate,
    fighter_from_profile,
    round_hours_left,
)

BASE = "https://api2.warera.io/trpc/"
MAX_BATTLE_BONUS = 135.0  # 105% normally, 135% during revolts (community guide, v0.25)
log = logging.getLogger(__name__)


class Api:
    """At most ``concurrency`` requests in flight, ``BATCH`` tRPC calls per request."""

    BATCH = 10

    def __init__(self, client: httpx.AsyncClient, concurrency: int = 2) -> None:
        self._c, self._sem = client, asyncio.Semaphore(concurrency)
        self._rules: tuple[float, GameRules] | None = None

    async def _get(self, url: str, params: dict) -> object:
        async with self._sem:
            for attempt in range(6):
                r = await self._c.get(url, params=params)
                if r.status_code == 429 and attempt < 5:
                    retry = r.headers.get("retry-after", "")
                    await asyncio.sleep(float(retry) if retry.isdigit() else 2.0 * 2**attempt)
                    continue
                r.raise_for_status()
                return r.json()
        raise RuntimeError("unreachable")

    async def q(self, proc: str, inp: dict) -> object:
        return (await self._get(BASE + proc, {"input": json.dumps(inp)}))["result"]["data"]

    async def many(self, proc: str, key: str, ids: Iterable[str]) -> dict[str, dict]:
        ids = list(ids)
        out: dict[str, dict] = {}

        async def chunk(part: list[str]) -> None:
            try:
                body = await self._get(
                    BASE + ",".join([proc] * len(part)),
                    {
                        "batch": "1",
                        "input": json.dumps({str(n): {key: i} for n, i in enumerate(part)}),
                    },
                )
            except httpx.HTTPError as e:
                log.warning("%s x%d: %s", proc, len(part), e)
                return
            for i, item in zip(part, body, strict=True):
                data = (item.get("result") or {}).get("data")
                if isinstance(data, dict):
                    out[i] = data
                else:
                    log.warning("%s %s: nessun dato", proc, i)

        await asyncio.gather(
            *(chunk(ids[n : n + self.BATCH]) for n in range(0, len(ids), self.BATCH))
        )
        return out

    async def rules(self, max_age_s: float = 3600) -> GameRules:
        """Game constants from the config, cached for ``max_age_s``."""
        if self._rules and time.monotonic() - self._rules[0] < max_age_s:
            return self._rules[1]
        cfg = await self.q("gameConfig.getGameConfig", {})
        pill = (((cfg.get("items") or {}).get("cocain") or {}).get("flatStats")) or {}
        battle = cfg.get("battle") or {}
        d = GameRules()
        ticks = battle.get("tickPoints")
        rules = GameRules(
            health_cost_per_hit=float(battle.get("healthCost", d.health_cost_per_hit)),
            pill_buff_hours=float(pill.get("buffDurationHours", d.pill_buff_hours)),
            points_to_win_round=int(battle.get("pointsToWinRound", d.points_to_win_round)),
            tick_points=tuple(sorted((int(k), int(v)) for k, v in ticks.items()))
            if isinstance(ticks, dict) and ticks
            else d.tick_points,
        )
        self._rules = (time.monotonic(), rules)
        return rules

    async def round_end(self, battle_id: str, rules: GameRules, now: datetime) -> RoundEnd | None:
        """Earliest end of the current round per side; None when no round is active."""
        live = await self.q("battle.getLiveBattleData", {"battleId": battle_id})
        r = (live or {}).get("round") or {}
        if not r.get("isActive") or not r.get("nextTickAt"):
            return None
        nxt = datetime.fromisoformat(str(r["nextTickAt"]).replace("Z", "+00:00"))
        a, d = int(r.get("attackerPoints") or 0), int(r.get("defenderPoints") or 0)
        sides = round_hours_left(a, d, max(0.0, (nxt - now).total_seconds() / 3600), rules)
        return RoundEnd(a, d, sides["attacker"], sides["defender"])


@dataclass(frozen=True)
class RoundEnd:
    attacker_points: int
    defender_points: int
    attacker_hours: float
    defender_hours: float

    @property
    def hours(self) -> float:
        """The shorter of the two sides, for safety."""
        return min(self.attacker_hours, self.defender_hours)


@dataclass
class Snapshot:
    now: datetime
    mu_name: str
    mu_members: list[str]  # WarEra user ids, owner included
    hq_level: int
    bonus: float
    food: str
    round: RoundEnd | None
    estimates: list[Estimate]  # sorted by damage until the pill ends
    debuff_hours_left: dict[str, float] = field(default_factory=dict)  # by username
    missing: list[str] = field(default_factory=list)  # requested ids not found

    @property
    def active(self) -> list[Estimate]:
        return [e for e in self.estimates if not e.excluded]

    @property
    def excluded(self) -> list[Estimate]:
        return [e for e in self.estimates if e.excluded]


async def mu_members(api: Api, mu_id: str) -> tuple[dict, list[str]]:
    mu = await api.q("mu.getById", {"muId": mu_id})
    # the owner is not guaranteed to be listed among members
    ids = [*(mu.get("members") or []), *([mu["user"]] if mu.get("user") else [])]
    return mu, list(dict.fromkeys(ids))


async def snapshot(
    api: Api,
    mu_id: str,
    *,
    user_ids: Iterable[str] | None = None,
    battle_id: str | None = None,
    bonus: float | None = None,
    food: str = DEFAULT_FOOD,
) -> Snapshot:
    """Estimate ``user_ids`` (default: every MU member) in their current situation.

    ``bonus`` is the battle's "Danni bonus" total read in game; without it only the MU
    headquarters bonus is certain, so the estimate is a floor.
    """
    rules = await api.rules()
    mu, members = await mu_members(api, mu_id)
    hq = int(((mu.get("activeUpgradeLevels") or {}).get("headquarters", 0)) or 0)
    wanted = list(dict.fromkeys(user_ids)) if user_ids is not None else members
    profiles = await api.many("user.getUserById", "userId", wanted) if wanted else {}
    now = datetime.now(UTC)
    rend = await api.round_end(battle_id, rules, now) if battle_id else None
    used_bonus = bonus if bonus is not None else 5.0 * hq
    ests, debuff_left = [], {}
    for uid in wanted:
        if uid not in profiles:
            continue
        f = fighter_from_profile(profiles[uid])
        if f.is_debuffed(now) and f.debuff_end is not None:
            debuff_left[f.username] = (f.debuff_end - now).total_seconds() / 3600
        e = estimate(
            f,
            now,
            battle_bonus_percent=used_bonus,
            food=food,
            round_hours=rend.hours if rend else None,
            rules=rules,
        )
        if bonus is not None and profiles[uid].get("country") != mu.get("country"):
            # order, alliance, pact and patriotic bonuses follow citizenship
            e.warnings.append("cittadinanza diversa dalla MU: il bonus inserito può non valere")
        if uid not in members:
            e.warnings.append("non è nella MU")
        ests.append(e)
    ests.sort(key=lambda e: -e.pill.damage)
    return Snapshot(
        now=now,
        mu_name=str(mu.get("name") or mu_id),
        mu_members=members,
        hq_level=hq,
        bonus=used_bonus,
        food=food,
        round=rend,
        estimates=ests,
        debuff_hours_left=debuff_left,
        missing=[u for u in wanted if u not in profiles],
    )


@dataclass(frozen=True)
class BattleInfo:
    id: str
    attacker: str  # country names
    defender: str
    region: str

    @property
    def title(self) -> str:
        return f"{self.attacker} → {self.region} ({self.defender})"


async def battle_info(api: Api, battle_id: str) -> BattleInfo:
    """Country and region names of a battle, for display. Raises on an unknown battle."""
    b = await api.q("battle.getById", {"battleId": battle_id})
    att, dfn = (b or {}).get("attacker") or {}, (b or {}).get("defender") or {}
    countries = await api.many(
        "country.getCountryById",
        "countryId",
        [c for c in (att.get("country"), dfn.get("country")) if c],
    )
    region = await api.q("region.getById", {"regionId": dfn["region"]}) if dfn.get("region") else {}

    def name(d: dict | None, fallback: str) -> str:
        return str((d or {}).get("name") or fallback)

    return BattleInfo(
        id=battle_id,
        attacker=name(countries.get(att.get("country", "")), "?"),
        defender=name(countries.get(dfn.get("country", "")), "?"),
        region=name(region, battle_id),
    )
