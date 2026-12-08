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
from dataclasses import dataclass, field, replace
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

    async def many(
        self, proc: str, key: str, ids: Iterable[str], extra: dict | None = None
    ) -> dict[str, dict]:
        """One call per id, batched; ``extra`` is added to every call's input."""
        ids = list(ids)
        out: dict[str, dict] = {}

        async def chunk(part: list[str]) -> None:
            try:
                body = await self._get(
                    BASE + ",".join([proc] * len(part)),
                    {
                        "batch": "1",
                        "input": json.dumps(
                            {str(n): {key: i, **(extra or {})} for n, i in enumerate(part)}
                        ),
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
    plus_members: bool = False,
) -> Snapshot:
    """Estimate ``user_ids`` (default: every MU member) in their current situation.

    ``plus_members`` adds every MU member to ``user_ids``: :func:`split` then separates them.

    ``bonus`` is the battle's "Danni bonus" total read in game; without it only the MU
    headquarters bonus is certain, so the estimate is a floor.
    """
    rules = await api.rules()
    mu, members = await mu_members(api, mu_id)
    hq = int(((mu.get("activeUpgradeLevels") or {}).get("headquarters", 0)) or 0)
    wanted = list(dict.fromkeys([*(user_ids or []), *(members if plus_members else [])]))
    if user_ids is None:
        wanted = members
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


def split(snap: Snapshot, user_ids: Iterable[str]) -> tuple[Snapshot, list[Estimate]]:
    """The snapshot restricted to ``user_ids``, and the estimates of everyone else."""
    ids = set(user_ids)
    mine = [e for e in snap.estimates if e.user_id in ids]
    names = {e.username for e in mine}
    return (
        replace(
            snap,
            estimates=mine,
            debuff_hours_left={k: v for k, v in snap.debuff_hours_left.items() if k in names},
            missing=[u for u in snap.missing if u in ids],
        ),
        [e for e in snap.estimates if e.user_id not in ids],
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


BATTLE_KINDS = {"war": "guerra", "resistance": "resistenza", "revolt": "rivolta"}
MAX_BATTLE_PAGES = 5  # 100 active battles a page; the whole game had 21 in December 2026


@dataclass(frozen=True)
class Front:
    """An active battle where our country has issued a battle order for one side."""

    battle: BattleInfo
    we_attack: bool  # the order is for the attacking side
    country: str  # the country whose order it is; empty for a battle picked by link
    kind: str
    round_number: int | None
    attacker_points: int
    defender_points: int

    @classmethod
    def outside(cls, battle: BattleInfo) -> Front:
        """A battle picked by link, without an order of our country."""
        return cls(battle, False, "", "", None, 0, 0)

    @property
    def summary(self) -> str:
        if not self.country:
            return "senza ordine di battaglia"
        side = "attacco" if self.we_attack else "difesa"
        text = f"ordine {self.country}: {side} · {BATTLE_KINDS.get(self.kind, self.kind)}"
        if self.round_number:
            text += f" · round {self.round_number}: {self.attacker_points} a {self.defender_points}"
        return text


def _has_order(side: dict, country_id: str) -> bool:
    return any(
        (o.get("country") if isinstance(o, dict) else o) == country_id
        for o in side.get("countryOrders") or []
    )


def fronts_from(
    battles: Iterable[dict],
    home: str,
    countries: dict[str, str],
    regions: dict[str, str],
) -> list[Front]:
    """Active battles where ``home`` has an order on one side, newest first."""
    out: dict[str, tuple[float, Front]] = {}
    for b in battles:
        bid = b.get("_id")
        att, dfn = b.get("attacker") or {}, b.get("defender") or {}
        if not bid or not b.get("isActive"):
            continue
        we_attack = _has_order(att, home)
        if not we_attack and not _has_order(dfn, home):
            continue
        rnd = b.get("currentRound") or {}
        live = bool(rnd.get("isActive"))
        created = str(b.get("createdAt") or "1970-01-01T00:00:00Z").replace("Z", "+00:00")
        out[bid] = (
            datetime.fromisoformat(created).timestamp(),
            Front(
                battle=BattleInfo(
                    id=bid,
                    attacker=countries.get(att.get("country", ""), "?"),
                    defender=countries.get(dfn.get("country", ""), "?"),
                    region=regions.get(dfn.get("region", ""), "?"),
                ),
                we_attack=we_attack,
                country=countries.get(home, "?"),
                kind=str(b.get("type") or "battaglia"),
                round_number=int(rnd["number"]) if live and rnd.get("number") else None,
                attacker_points=int(((rnd.get("attacker") or {}).get("points")) or 0),
                defender_points=int(((rnd.get("defender") or {}).get("points")) or 0),
            ),
        )
    return [f for _, f in sorted(out.values(), key=lambda t: -t[0])]


async def active_battles(api: Api) -> list[dict]:
    """Every active battle in the game, following the cursor for a few pages."""
    items: list[dict] = []
    cursor = None
    for _ in range(MAX_BATTLE_PAGES):
        page = await api.q(
            "battle.getBattles",
            {"isActive": True, "limit": 100, **({"cursor": cursor} if cursor else {})},
        )
        items += (page or {}).get("items") or []
        cursor = (page or {}).get("nextCursor")
        if not cursor:
            break
    return items


async def order_fronts(api: Api, mu_id: str) -> tuple[str, list[Front]]:
    """Name of the MU's country and the active battles where it has a battle order."""
    mu = await api.q("mu.getById", {"muId": mu_id})
    home = str(mu.get("country") or "")
    battles = [
        b
        for b in await active_battles(api)
        if _has_order(b.get("attacker") or {}, home) or _has_order(b.get("defender") or {}, home)
    ]
    country_ids = {home} | {
        c
        for b in battles
        for c in (
            (b.get("attacker") or {}).get("country"),
            (b.get("defender") or {}).get("country"),
        )
        if c
    }
    region_ids = {r for b in battles if (r := (b.get("defender") or {}).get("region"))}
    countries = await api.many("country.getCountryById", "countryId", country_ids)
    regions = await api.many("region.getById", "regionId", region_ids)
    names = {k: str(v.get("name") or "?") for k, v in countries.items()}
    return names.get(home, "?"), fronts_from(
        battles, home, names, {k: str(v.get("name") or "?") for k, v in regions.items()}
    )
