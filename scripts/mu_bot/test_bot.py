"""Run from ``scripts``: .venv-bot/bin/python -m pytest mu_bot mu_damage -q"""

from datetime import UTC, datetime, timedelta

import discord
import pytest

from mu_bot.bot import ReconBot, cmd_link, cmd_quick, cmd_recon, cmd_unlink
from mu_bot.config import Settings, load_env_file
from mu_bot.render import parse_id, quick_embed, recon_embed
from mu_bot.store import LinkTaken, ReconAlreadyOpen, Store
from mu_damage.api import BattleInfo, RoundEnd, Snapshot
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
    recon_opts = [o["name"] for o in payload["ricognizione"]["options"]]
    assert recon_opts == ["battaglia", "bonus", "cibo", "nota"]
    bonus = next(o for o in payload["ricognizione"]["options"] if o["name"] == "bonus")
    assert (bonus["min_value"], bonus["max_value"]) == (0, 135)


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
