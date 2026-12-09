"""Run from ``scripts``: .venv-bot/bin/python -m pytest mu_bot mu_damage -q"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from mu_bot.bot import (
    BUMP_AFTER_MESSAGES,
    ReconBot,
    Wizard,
    cmd_link,
    cmd_quick,
    cmd_recon,
    cmd_unlink,
    parse_bonus,
)
from mu_bot.config import Settings, load_env_file
from mu_bot.render import parse_id, quick_embed, recon_embed
from mu_bot.store import LinkTaken, ReconAlreadyOpen, Store
from mu_damage.api import BattleInfo, Front, RoundEnd, Snapshot, fronts_from, split
from mu_damage.model import estimate, fighter_from_profile
from mu_damage.test_model import PROFILE

NOW = datetime(2026, 12, 8, 18, 0, tzinfo=UTC)
SETTINGS = Settings(
    token="x",  # noqa: S106 - fake
    mu_id="6a63a8d30eec697c8d40bfcf",
    guild_id=1,
    leader_role_ids=frozenset({42}),
    ping_role_id=None,
    db_path=":memory:",
)


@pytest.fixture
def store() -> Store:
    return Store(":memory:")


def new_recon(store: Store, **kw: object):
    args = {
        "guild_id": 1,
        "channel_id": 2,
        "battle_id": "6b1772fe81b079da7132f8e9",
        "title": "Tunisia → Sfax (Libya)",
        "bonus": 105.0,
        "food": "cookedFish",
        "note": None,
        "started_by": 7,
        **kw,
    }
    return store.create_recon(**args)  # type: ignore[arg-type]


def snap_of(profiles: list[dict], round_hours: float | None = 3.0) -> Snapshot:
    rend = RoundEnd(70, 1, round_hours, round_hours + 0.5) if round_hours else None
    ests = [
        estimate(
            fighter_from_profile(p),
            NOW,
            battle_bonus_percent=105,
            round_hours=rend.hours if rend else None,
        )
        for p in profiles
    ]
    return Snapshot(
        now=NOW,
        mu_name="Brigata Okami",
        mu_members=[p["_id"] for p in profiles],
        hq_level=4,
        bonus=105,
        food="cookedFish",
        round=rend,
        estimates=ests,
    )


# ------------------------------------------------------------------- store


def test_link_is_one_to_one(store: Store) -> None:
    store.link(1, "w1", "alice")
    store.link(1, "w2", "alice2")  # relinking yourself to another account is allowed
    assert store.get_link(1).warera_id == "w2"  # type: ignore[union-attr]
    with pytest.raises(LinkTaken) as e:
        store.link(2, "w2", "mallory")
    assert e.value.owner == 1
    assert store.unlink(1)
    assert store.get_link(1) is None


def test_join_leave_and_close(store: Store) -> None:
    r = new_recon(store)
    assert r.is_open
    assert store.join(r.id, 10, "w1")
    assert not store.join(r.id, 10, "w1")  # already in
    assert store.join(r.id, 11, "w2")
    assert store.participants(r.id) == {"w1": 10, "w2": 11}
    assert store.leave(r.id, 10)
    assert not store.leave(r.id, 10)
    store.close_recon(r.id)
    assert not store.get_recon(r.id).is_open  # type: ignore[union-attr]
    assert store.open_recons() == []


def test_only_one_open_recon(store: Store) -> None:
    first = new_recon(store)
    with pytest.raises(ReconAlreadyOpen) as e:
        new_recon(store)
    assert e.value.recon.id == first.id
    assert store.open_recon() == first
    store.close_recon(first.id)
    second = new_recon(store)  # allowed once the first is closed
    assert store.open_recon() == second


# ------------------------------------------------------------------ render


def test_parse_id_from_links() -> None:
    bid = "6b1772fe81b079da7132f8e9"
    assert parse_id(f"https://app.warera.io/battle/{bid}") == bid
    assert parse_id(bid.upper()) == bid
    assert parse_id("Sfax") is None


def test_battle_title() -> None:
    assert BattleInfo("b", "Tunisia", "Libya", "Sfax").title == "Tunisia → Sfax (Libya)"


def test_recon_embed_counts_only_players_out_of_debuff(store: Store) -> None:
    debuffed = {
        **PROFILE,
        "_id": "u2",
        "username": "stanco",
        "buffs": {"debuffEndAt": (NOW + timedelta(hours=5)).isoformat()},
    }
    snap = snap_of([PROFILE, debuffed])
    snap.debuff_hours_left["stanco"] = 5
    e = recon_embed(new_recon(store, note="Tutti in Tunisia"), snap)
    assert "tester" in (e.description or "")
    assert "stanco" not in (e.description or "")
    fields = {f.name: f.value for f in e.fields}
    assert fields["Totale (1 player)"].count("**") == 6  # burst, pill, round
    assert "stanco (ancora 5h00)" in fields["Esclusi: in debuff"]
    assert len(e) <= 6000


def test_player_names_are_not_markdown(store: Store) -> None:
    def tired(uid: str, name: str) -> dict:
        end = (NOW + timedelta(hours=4)).isoformat()
        return {**PROFILE, "_id": uid, "username": name, "buffs": {"debuffEndAt": end}}

    snap = snap_of([PROFILE, tired("u2", "Luke_Skywalker"), tired("u3", "denyse_")])
    snap.debuff_hours_left.update({"Luke_Skywalker": 4, "denyse_": 4})
    fields = {f.name: f.value for f in recon_embed(new_recon(store), snap).fields}
    assert fields["Esclusi: in debuff"] == (
        r"Luke\_Skywalker (ancora 4h00), denyse\_ (ancora 4h00)"
    )


def test_recon_embed_without_round_and_many_players(store: Store) -> None:
    many = [{**PROFILE, "_id": f"u{i}", "username": f"player{i:03d}"} for i in range(60)]
    e = recon_embed(new_recon(store), snap_of(many, round_hours=None))
    assert "Nessun round attivo" in (e.description or "")
    assert "f.round" not in (e.description or "")
    assert "e altri 20" in (e.description or "")
    assert len(e.description or "") <= 4096 and len(e) <= 6000


def test_quick_embed_mentions_whole_mu() -> None:
    e = quick_embed("Tunisia → Sfax (Libya)", snap_of([PROFILE]))
    assert e.title == "Stima rapida — Tunisia → Sfax (Libya)"
    assert "Tutti i 1 membri" in (e.footer.text or "")


# ------------------------------------------------------------- bot wiring


def test_commands_are_valid_for_discord() -> None:
    bot = ReconBot(SETTINGS, Store(":memory:"))
    for cmd in (cmd_recon, cmd_quick, cmd_link, cmd_unlink):
        bot.tree.add_command(cmd)
    payload = {c["name"]: c for c in (cmd.to_dict(bot.tree) for cmd in bot.tree.get_commands())}
    assert set(payload) == {"ricognizione", "stima", "collega", "scollega"}
    # the battle, bonus and food are asked step by step, not as inline options
    assert not payload["ricognizione"].get("options")
    assert not payload["stima"].get("options")


def test_leader_check() -> None:
    bot = ReconBot(SETTINGS, Store(":memory:"))

    class FakeMember(discord.Member):
        def __init__(self, role_ids: list[int], manage: bool) -> None:
            self._r, self._m = role_ids, manage

        @property
        def roles(self):
            return [discord.Object(id=i) for i in self._r]

        @property
        def guild_permissions(self) -> discord.Permissions:
            return discord.Permissions(manage_guild=self._m)

    assert bot.is_leader(FakeMember([42], False))
    assert bot.is_leader(FakeMember([], True))
    assert not bot.is_leader(FakeMember([7], False))


def test_env_file_does_not_override_real_env(tmp_path, monkeypatch) -> None:
    f = tmp_path / ".env"
    f.write_text("# comment\nMU_ID='abc'\nGUILD_ID=5\n")
    monkeypatch.setenv("GUILD_ID", "9")
    monkeypatch.delenv("MU_ID", raising=False)
    load_env_file(f)
    import os

    assert os.environ["MU_ID"] == "abc"
    assert os.environ["GUILD_ID"] == "9"


def test_ids_must_be_plain_discord_ids(monkeypatch) -> None:
    from mu_bot.config import _id, _ids

    monkeypatch.setenv("LEADER_ROLE_IDS", "111111111111111111, 222222222222222222")
    assert _ids("LEADER_ROLE_IDS") == {111111111111111111, 222222222222222222}
    for bad in ("<@&222222222222222222>", "6a63a8d30eec697c8d40bfcf"):
        monkeypatch.setenv("GUILD_ID", bad)
        with pytest.raises(SystemExit):
            _id("GUILD_ID")


# ---------------------------------------------------------- wizard, fronts


def test_parse_bonus() -> None:
    assert parse_bonus("42") == 42
    assert parse_bonus(" 42,5 % ") == 42.5
    assert parse_bonus("0") == 0
    assert parse_bonus("136") is None
    assert parse_bonus("-1") is None
    assert parse_bonus("tanto") is None


def battle(
    bid: str,
    att: str,
    dfn: str,
    created: str,
    *,
    active: bool = True,
    att_orders: tuple[str, ...] = (),
    def_orders: tuple[str, ...] = (),
) -> dict:
    return {
        "_id": bid,
        "type": "war",
        "isActive": active,
        "createdAt": created,
        "attacker": {"country": att, "countryOrders": list(att_orders)},
        "defender": {"country": dfn, "region": "r-" + dfn, "countryOrders": list(def_orders)},
        "currentRound": {
            "isActive": True,
            "number": 2,
            "attacker": {"points": 40},
            "defender": {"points": 12},
        },
    }


def test_fronts_are_battles_with_our_order() -> None:
    names = {"it": "Italy", "tn": "Tunisia", "ly": "Libya", "eg": "Egypt"}
    battles = [
        battle("b1", "tn", "ly", "2026-12-08T10:00:00Z", att_orders=("tn", "it")),
        battle("b2", "eg", "tn", "2026-12-08T11:00:00Z", def_orders=("it",)),  # we defend
        battle("b3", "it", "ly", "2026-12-08T12:00:00Z"),  # Italy fights, but no order
        battle("b4", "tn", "ly", "2026-12-08T13:00:00Z", att_orders=("it",), active=False),
    ]
    fronts = fronts_from(battles, "it", names, {"r-ly": "Sfax", "r-tn": "Tunis"})
    assert [f.battle.id for f in fronts] == ["b2", "b1"]  # newest first
    assert fronts[0].battle.title == "Egypt → Tunis (Tunisia)"
    assert fronts[0].summary == "ordine Italy: difesa · guerra · round 2: 40 a 12"
    assert fronts[1].we_attack


def test_wizard_goes_step_by_step() -> None:
    async def run() -> None:
        names = {"it": "Italy", "ly": "Libya"}
        fronts = fronts_from(
            [battle("b1", "it", "ly", "2026-12-08T10:00:00Z", att_orders=("it",))],
            "it",
            names,
            {"r-ly": "Sfax"},
        )
        w = Wizard(ReconBot(SETTINGS, Store(":memory:")), "recon", 7, "Italy", fronts)
        assert w.step == 1 and "con un ordine di Italy" in w.text()
        select = w.children[0]
        assert isinstance(select, discord.ui.Select)
        assert select.options[0].label == "Italy → Sfax (Libya)"
        assert labels(w) == ["Altra battaglia", "Annulla"]
        w.front = fronts[0]
        w.build()
        assert w.step == 2
        assert labels(w) == ["Inserisci bonus", "Cambia battaglia", "Annulla"]
        w.bonus = 42
        w.build()
        assert w.step == 3 and "Bonus: **+42%**" in w.text()
        assert labels(w) == ["Apri ricognizione", "Cambia bonus", "Cambia battaglia", "Annulla"]
        assert w.food == "cookedFish"  # never asked

    asyncio.run(run())


def test_wizard_without_orders_offers_another_battle() -> None:
    async def run() -> None:
        w = Wizard(ReconBot(SETTINGS, Store(":memory:")), "quick", 7, "Italy", [])
        assert labels(w) == ["Altra battaglia", "Annulla"]
        assert "Nessuna battaglia con un ordine di Italy" in w.text()
        w.front = Front.outside(BattleInfo("b9", "Spain", "France", "Paris"))
        w.bonus = 10
        w.build()
        assert "(senza ordine di battaglia)" in w.text()
        assert labels(w)[0] == "Calcola stima"

    asyncio.run(run())


def labels(w: Wizard) -> list[str]:
    return [c.label for c in w.children if isinstance(c, discord.ui.Button)]  # type: ignore[misc]


def test_pilled_members_who_did_not_join(store: Store) -> None:
    pilled = {
        **PROFILE,
        "_id": "u2",
        "username": "fuori",
        "buffs": {"buffEndAt": (NOW + timedelta(hours=4)).isoformat()},
    }
    plain = {
        **PROFILE,
        "_id": "u3",
        "username": "senza_pill",
        "buffs": {},
        "skills": {
            **PROFILE["skills"],
            "attack": {**PROFILE["skills"]["attack"], "buffsPercent": 0},
        },
    }
    everyone = snap_of([PROFILE, pilled, plain])
    snap, others = split(everyone, [PROFILE["_id"]])
    assert [e.username for e in snap.estimates] == ["tester"]
    out = [e for e in others if e.pill_state == "pillato"]
    assert [e.username for e in out] == ["fuori"]
    recon = new_recon(store)
    e = recon_embed(recon, snap, pilled_out=out)
    fields = {f.name: f.value for f in e.fields}
    assert fields["Pillati che non hanno aderito (1)"].count("**") == 6
    assert "fuori" not in (e.description or "")
    none = recon_embed(recon, snap, pilled_out=[])
    assert {f.name: f.value for f in none.fields}["Pillati che non hanno aderito (0)"] == (
        "Nessun altro membro pillato."
    )


def message(channel_id: int, bot: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        author=SimpleNamespace(bot=bot), guild=object(), channel=SimpleNamespace(id=channel_id)
    )


def test_open_recon_moves_down_after_enough_messages(store: Store) -> None:
    recon = new_recon(store)
    store.set_message(recon.id, 100)
    bot = ReconBot(SETTINGS, store)
    bumped: list[int] = []

    async def fake_bump(rid: int) -> None:
        bumped.append(rid)

    bot.bump = fake_bump  # type: ignore[method-assign]

    async def run() -> None:
        await bot.on_message(message(99))  # another channel
        await bot.on_message(message(2, bot=True))  # bots, the recon bot included
        for _ in range(BUMP_AFTER_MESSAGES - 1):
            await bot.on_message(message(2))
        await asyncio.sleep(0)
        assert bumped == []
        await bot.on_message(message(2))
        await asyncio.sleep(0)
        assert bumped == [recon.id]
        for _ in range(BUMP_AFTER_MESSAGES - 1):  # the count starts again
            await bot.on_message(message(2))
        await asyncio.sleep(0)
        assert bumped == [recon.id]
        store.close_recon(recon.id)
        for _ in range(BUMP_AFTER_MESSAGES):
            await bot.on_message(message(2))
        await asyncio.sleep(0)
        assert bumped == [recon.id]

    asyncio.run(run())


def test_bump_reposts_without_ping_and_deletes_the_old_message(store: Store) -> None:
    recon = new_recon(store)
    store.set_message(recon.id, 100)
    bot = ReconBot(SETTINGS, store)
    bot._embeds[recon.id] = discord.Embed(title="stima")
    sent: list[dict] = []
    deleted: list[int] = []

    class Old:
        def __init__(self, mid: int) -> None:
            self.mid = mid

        async def delete(self) -> None:
            deleted.append(self.mid)

    class Channel:
        async def send(self, **kw: object) -> SimpleNamespace:
            sent.append(kw)
            return SimpleNamespace(id=200)

        def get_partial_message(self, mid: int) -> Old:
            return Old(mid)

    bot.get_partial_messageable = lambda *a, **k: Channel()  # type: ignore[method-assign]
    asyncio.run(bot.bump(recon.id))
    assert store.get_recon(recon.id).message_id == 200  # type: ignore[union-attr]
    assert deleted == [100]
    (kw,) = sent
    assert kw["embed"].title == "stima"
    assert kw["view"] is not None
    mentions = kw["allowed_mentions"]
    assert not (mentions.everyone or mentions.users or mentions.roles)
