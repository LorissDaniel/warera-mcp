"""Discord bot: recon before asking for a mercenary contract.

A leader starts ``/ricognizione`` on a battle with the "Danni bonus" read in game; members
press **Aderisco**; the message keeps a live estimate of each joined player and the total
(burst, until the pill ends, until the round ends). No privileged intents, outbound only.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Literal, cast

import discord
import httpx
from discord import app_commands
from discord.ext import tasks

from mu_bot.config import Settings
from mu_bot.render import parse_id, quick_embed, recon_embed
from mu_bot.store import LinkTaken, Recon, ReconAlreadyOpen, Store
from mu_damage.api import Api, BattleInfo, battle_info, mu_members, snapshot
from mu_damage.model import DEFAULT_FOOD

log = logging.getLogger(__name__)

DEBOUNCE_S = 3.0  # coalesce bursts of clicks into one API round and one message edit
REFRESH_COOLDOWN_S = 30.0
AUTO_REFRESH_MIN = 10
ROSTER_TTL_S = 600.0
Food = Literal["cookedFish", "steak", "bread"]

BUTTONS = {
    "join": ("Aderisco", discord.ButtonStyle.success),
    "leave": ("Ritiro", discord.ButtonStyle.secondary),
    "refresh": ("Aggiorna", discord.ButtonStyle.primary),
    "close": ("Chiudi", discord.ButtonStyle.danger),
}


class ReconButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"recon:(?P<action>join|leave|refresh|close):(?P<rid>[0-9]+)",
):
    """Buttons keyed by recon id in the custom_id, so they keep working after a restart."""

    def __init__(self, action: str, recon_id: int) -> None:
        label, style = BUTTONS[action]
        super().__init__(
            discord.ui.Button(label=label, style=style, custom_id=f"recon:{action}:{recon_id}")
        )
        self.action, self.recon_id = action, recon_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Button, match: object
    ) -> ReconButton:
        return cls(match["action"], int(match["rid"]))  # type: ignore[index]

    async def callback(self, interaction: discord.Interaction) -> None:
        await _bot(interaction).on_button(interaction, self.action, self.recon_id)


def recon_view(recon_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for action in BUTTONS:
        view.add_item(ReconButton(action, recon_id))
    return view


class LinkModal(discord.ui.Modal, title="Collega il tuo account WarEra"):
    account: discord.ui.TextInput = discord.ui.TextInput(
        label="Username WarEra o link del profilo", max_length=120
    )

    def __init__(self, bot: ReconBot, recon_id: int) -> None:
        super().__init__()
        self.bot, self.recon_id = bot, recon_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.bot.link_then_join(interaction, str(self.account.value), self.recon_id)


class ReconBot(discord.Client):
    def __init__(self, settings: Settings, store: Store) -> None:
        super().__init__(intents=discord.Intents(guilds=True))
        self.settings, self.store = settings, store
        self.tree = app_commands.CommandTree(self)
        self.http_client: httpx.AsyncClient | None = None
        self._api: Api | None = None
        self._locks: dict[int, asyncio.Lock] = {}
        self._dirty: set[int] = set()
        self._pending: dict[int, asyncio.Task] = {}
        self._last_refresh: dict[int, float] = {}
        self._roster: tuple[float, dict[str, str]] | None = None

    @property
    def api(self) -> Api:
        if self._api is None:
            raise RuntimeError("bot not started")
        return self._api

    # --------------------------------------------------------------- lifecycle

    async def setup_hook(self) -> None:
        self.http_client = httpx.AsyncClient(timeout=30, headers={"User-Agent": "mu-recon-bot/0.1"})
        self._api = Api(self.http_client)
        self.add_dynamic_items(ReconButton)
        for cmd in (cmd_recon, cmd_quick, cmd_link, cmd_unlink):
            self.tree.add_command(cmd)
        self.tree.on_error = self.on_command_error
        if self.settings.guild_id:
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        self.auto_refresh.start()

    async def close(self) -> None:
        self.auto_refresh.cancel()
        if self.http_client:
            await self.http_client.aclose()
        await super().close()

    async def on_ready(self) -> None:
        log.info(
            "connesso come %s; ricognizioni aperte: %d", self.user, len(self.store.open_recons())
        )

    @tasks.loop(minutes=AUTO_REFRESH_MIN)
    async def auto_refresh(self) -> None:
        """Times, health and pills change on their own: keep open recons current."""
        for recon in self.store.open_recons():
            self.schedule(recon.id)

    @auto_refresh.before_loop
    async def _wait_ready(self) -> None:
        await self.wait_until_ready()

    async def on_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.CheckFailure):
            msg = str(error) or "Non hai i permessi per questo comando."
        else:
            log.exception("errore nel comando", exc_info=error)
            msg = "Qualcosa è andato storto. Riprova tra poco."
        await reply(interaction, msg)

    # -------------------------------------------------------------- helpers

    def is_leader(self, user: discord.abc.User) -> bool:
        if not isinstance(user, discord.Member):
            return False
        if user.guild_permissions.manage_guild:
            return True
        return any(r.id in self.settings.leader_role_ids for r in user.roles)

    async def roster(self) -> dict[str, str]:
        """MU members: WarEra id → username, cached for a few minutes."""
        if self._roster and time.monotonic() - self._roster[0] < ROSTER_TTL_S:
            return self._roster[1]
        _, ids = await mu_members(self.api, self.settings.mu_id)
        profiles = await self.api.many("user.getUserById", "userId", ids)
        names = {i: str(p.get("username") or i) for i, p in profiles.items()}
        self._roster = (time.monotonic(), names)
        return names

    async def resolve(self, text: str) -> tuple[str, str] | None:
        """Username or profile link → (WarEra id, username), only among MU members."""
        members = await self.roster()
        wid = parse_id(text)
        if wid:
            return (wid, members[wid]) if wid in members else None
        key = text.strip().lstrip("@").lower()
        return next(((i, n) for i, n in members.items() if n.lower() == key), None)

    # -------------------------------------------------------------- refresh

    def schedule(self, recon_id: int, delay: float = DEBOUNCE_S) -> None:
        self._dirty.add(recon_id)
        task = self._pending.get(recon_id)
        if task is None or task.done():
            self._pending[recon_id] = asyncio.create_task(self._refresh_loop(recon_id, delay))

    async def _refresh_loop(self, recon_id: int, delay: float) -> None:
        while recon_id in self._dirty:
            await asyncio.sleep(delay)
            self._dirty.discard(recon_id)
            try:
                await self.refresh(recon_id)
            except Exception:
                log.exception("aggiornamento ricognizione #%d fallito", recon_id)

    async def refresh(self, recon_id: int, closed_by: str | None = None) -> None:
        async with self._locks.setdefault(recon_id, asyncio.Lock()):
            recon = self.store.get_recon(recon_id)
            if recon is None or recon.message_id is None:
                return
            snap = await snapshot(
                self.api,
                self.settings.mu_id,
                user_ids=list(self.store.participants(recon_id)),
                battle_id=recon.battle_id,
                bonus=recon.bonus,
                food=recon.food,
            )
            embed = recon_embed(recon, snap, closed_by=closed_by)
            channel = self.get_partial_messageable(recon.channel_id, guild_id=recon.guild_id)
            msg = channel.get_partial_message(recon.message_id)
            try:
                await msg.edit(embed=embed, view=recon_view(recon.id) if recon.is_open else None)
            except discord.NotFound:
                log.warning("messaggio della ricognizione #%d cancellato: la chiudo", recon_id)
                self.store.close_recon(recon_id)
            self._last_refresh[recon_id] = time.monotonic()

    # -------------------------------------------------------------- actions

    async def _battle(self, interaction: discord.Interaction, text: str) -> BattleInfo | None:
        """Defers the interaction, then resolves the battle or answers with the error."""
        battle_id = parse_id(text)
        if battle_id is None:
            await reply(
                interaction, "Non trovo l'id della battaglia: incolla il link della battaglia."
            )
            return None
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            return await battle_info(self.api, battle_id)
        except httpx.HTTPError:
            await interaction.followup.send("Battaglia non trovata.", ephemeral=True)
            return None

    async def start_recon(
        self,
        interaction: discord.Interaction,
        battle: str,
        bonus: float,
        food: str,
        note: str | None,
    ) -> None:
        channel = interaction.channel
        if interaction.guild_id is None or not isinstance(channel, discord.abc.Messageable):
            await reply(interaction, "Usa il comando in un canale del server.")
            return
        current = self.store.open_recon()
        if current is not None:
            await reply(interaction, already_open(current))
            return
        info = await self._battle(interaction, battle)
        if info is None:
            return
        try:
            recon = self.store.create_recon(
                guild_id=interaction.guild_id,
                channel_id=channel.id,  # type: ignore[attr-defined]
                battle_id=info.id,
                title=info.title,
                bonus=bonus,
                food=food,
                note=note,
                started_by=interaction.user.id,
            )
        except ReconAlreadyOpen as e:  # opened by someone else meanwhile
            await interaction.followup.send(already_open(e.recon), ephemeral=True)
            return
        ping = self.settings.ping_role_id
        content = f"Ricognizione aperta da {interaction.user.mention}: premete **Aderisco**."
        try:
            msg = await channel.send(
                content=f"<@&{ping}> {content}" if ping else content,
                embed=discord.Embed(
                    title=f"Ricognizione #{recon.id} — {info.title}", description="…"
                ),
                view=recon_view(recon.id),
                allowed_mentions=discord.AllowedMentions(
                    everyone=False, users=False, roles=[discord.Object(id=ping)] if ping else False
                ),
            )
        except discord.HTTPException as e:
            self.store.close_recon(recon.id)  # never leave an open recon without its message
            log.warning("pubblicazione ricognizione #%d fallita: %s", recon.id, e)
            await interaction.followup.send(
                "Non riesco a scrivere in questo canale: controlla che il bot possa inviare "
                "messaggi e link incorporati.",
                ephemeral=True,
            )
            return
        self.store.set_message(recon.id, msg.id)
        try:
            await self.refresh(recon.id)
        except httpx.HTTPError:
            log.exception("prima stima della ricognizione #%d fallita", recon.id)
            self.schedule(recon.id, delay=30)
        await interaction.followup.send(f"Ricognizione #{recon.id} aperta.", ephemeral=True)

    async def quick_estimate(
        self, interaction: discord.Interaction, battle: str, bonus: float, food: str
    ) -> None:
        info = await self._battle(interaction, battle)
        if info is None:
            return
        snap = await snapshot(
            self.api, self.settings.mu_id, battle_id=info.id, bonus=bonus, food=food
        )
        await interaction.followup.send(embed=quick_embed(info.title, snap), ephemeral=True)

    async def on_button(self, interaction: discord.Interaction, action: str, rid: int) -> None:
        recon = self.store.get_recon(rid)
        if recon is None:
            await reply(interaction, "Ricognizione non trovata.")
            return
        if not recon.is_open and action != "refresh":
            await reply(interaction, "Questa ricognizione è chiusa.")
            return
        user = interaction.user
        if action == "join":
            link = self.store.get_link(user.id)
            if link is None:
                await interaction.response.send_modal(LinkModal(self, rid))
                return
            joined = self.store.join(rid, user.id, link.warera_id)
            await reply(
                interaction,
                f"Ci sei come **{link.username}**. La stima si aggiorna tra pochi secondi."
                if joined
                else f"Hai già aderito come **{link.username}**.",
            )
            if joined:
                self.schedule(rid)
        elif action == "leave":
            left = self.store.leave(rid, user.id)
            await reply(interaction, "Adesione ritirata." if left else "Non avevi aderito.")
            if left:
                self.schedule(rid)
        elif action == "refresh":
            age = time.monotonic() - self._last_refresh.get(rid, 0.0)
            if age < REFRESH_COOLDOWN_S:
                await reply(interaction, f"Aggiornata {age:.0f} s fa: riprova tra poco.")
                return
            await reply(interaction, "Aggiorno la stima.")
            self.schedule(rid, delay=0.5)
        elif action == "close":
            if not (self.is_leader(user) or user.id == recon.started_by):
                await reply(interaction, "Può chiuderla solo chi l'ha avviata o un comandante.")
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            self.store.close_recon(rid)
            await self.refresh(rid, closed_by=user.display_name)
            await interaction.followup.send(
                "Ricognizione chiusa: la stima nel messaggio è quella finale.", ephemeral=True
            )

    async def link_then_join(
        self, interaction: discord.Interaction, text: str, recon_id: int | None
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        found = await self.resolve(text)
        if found is None:
            await interaction.followup.send(
                f"Non trovo **{discord.utils.escape_markdown(text)}** tra i membri della MU. "
                "Scrivi lo username esatto o incolla il link del tuo profilo.",
                ephemeral=True,
            )
            return
        wid, name = found
        try:
            self.store.link(interaction.user.id, wid, name)
        except LinkTaken as e:
            await interaction.followup.send(
                f"**{name}** è già collegato a <@{e.owner}>. Se è un errore chiedi a un "
                "comandante di usare `/scollega`.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        msg = f"Collegato a **{name}**."
        recon = self.store.get_recon(recon_id) if recon_id is not None else None
        if recon_id is not None and recon is not None and not recon.is_open:
            msg += " La ricognizione però è stata chiusa nel frattempo."
        elif recon_id is not None:
            self.store.join(recon_id, interaction.user.id, wid)
            self.schedule(recon_id)
            msg += " Adesione registrata: la stima si aggiorna tra pochi secondi."
        await interaction.followup.send(msg, ephemeral=True)


def message_link(recon: Recon) -> str:
    return f"https://discord.com/channels/{recon.guild_id}/{recon.channel_id}/{recon.message_id}"


def already_open(recon: Recon) -> str:
    where = f" ({message_link(recon)})" if recon.message_id else ""
    return (
        f"C'è già una ricognizione aperta: #{recon.id} — {recon.title}{where}. "
        "Chiudila con il bottone **Chiudi** prima di aprirne un'altra."
    )


async def reply(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


def _bot(interaction: discord.Interaction) -> ReconBot:
    return cast(ReconBot, interaction.client)


def leader_only() -> app_commands.Check:  # type: ignore[type-arg]
    async def predicate(interaction: discord.Interaction) -> bool:
        if _bot(interaction).is_leader(interaction.user):
            return True
        raise app_commands.CheckFailure("Comando riservato ai comandanti.")

    return app_commands.check(predicate)


BATTLE_PARAMS = {
    "battaglia": "Link o id della battaglia",
    "bonus": "Totale 'Danni bonus' mostrato in gioco per il lato su cui combatteremo (%)",
    "cibo": "Cibo usato nella stima (predefinito cookedFish)",
}


@app_commands.command(name="ricognizione", description="Apre una ricognizione su una battaglia")
@app_commands.describe(**BATTLE_PARAMS, nota="Nota per i membri (facoltativa)")
@app_commands.guild_only()
@leader_only()
async def cmd_recon(
    interaction: discord.Interaction,
    battaglia: str,
    bonus: app_commands.Range[float, 0, 135],
    cibo: Food = DEFAULT_FOOD,  # type: ignore[assignment]
    nota: str | None = None,
) -> None:
    await _bot(interaction).start_recon(interaction, battaglia, float(bonus), cibo, nota)


@app_commands.command(
    name="stima", description="Stima privata di tutta la MU su una battaglia, senza ricognizione"
)
@app_commands.describe(**BATTLE_PARAMS)
@app_commands.guild_only()
@leader_only()
async def cmd_quick(
    interaction: discord.Interaction,
    battaglia: str,
    bonus: app_commands.Range[float, 0, 135],
    cibo: Food = DEFAULT_FOOD,  # type: ignore[assignment]
) -> None:
    await _bot(interaction).quick_estimate(interaction, battaglia, float(bonus), cibo)


@app_commands.command(name="collega", description="Collega il tuo account WarEra")
@app_commands.describe(account="Il tuo username WarEra o il link del tuo profilo")
@app_commands.guild_only()
async def cmd_link(interaction: discord.Interaction, account: str) -> None:
    await _bot(interaction).link_then_join(interaction, account, None)


@app_commands.command(name="scollega", description="Scollega un account WarEra")
@app_commands.describe(utente="Solo per i comandanti: scollega un altro membro")
@app_commands.guild_only()
async def cmd_unlink(
    interaction: discord.Interaction, utente: discord.Member | None = None
) -> None:
    bot = _bot(interaction)
    target = utente or interaction.user
    if target.id != interaction.user.id and not bot.is_leader(interaction.user):
        await reply(interaction, "Solo i comandanti possono scollegare altri membri.")
        return
    done = bot.store.unlink(target.id)
    await reply(interaction, "Account scollegato." if done else "Nessun account collegato.")
