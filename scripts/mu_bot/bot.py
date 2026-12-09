"""Discord bot: recon before asking for a mercenary contract.

A leader starts ``/ricognizione`` and answers three steps (a battle among those where our
country has a battle order, or any battle link; the "Danni bonus" read in game; confirm);
members press **Aderisco**; the message keeps a live estimate of each joined player and the
total (burst, until the pill ends, until the round ends), plus one total for the pilled
members who did not join. Food is always cookedFish. No privileged intents, outbound only.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Literal, cast

import discord
import httpx
from discord import app_commands
from discord.ext import tasks

from mu_bot.config import Settings
from mu_bot.render import md, parse_id, quick_embed, recon_embed
from mu_bot.store import LinkTaken, Recon, ReconAlreadyOpen, Store
from mu_damage.api import (
    MAX_BATTLE_BONUS,
    Api,
    Front,
    battle_info,
    mu_members,
    order_fronts,
    snapshot,
    split,
)
from mu_damage.model import DEFAULT_FOOD

log = logging.getLogger(__name__)

DEBOUNCE_S = 3.0  # coalesce bursts of clicks into one API round and one message edit
REFRESH_COOLDOWN_S = 30.0
AUTO_REFRESH_MIN = 10
ROSTER_TTL_S = 600.0
WIZARD_TIMEOUT_S = 600.0  # under the 15 minutes an interaction token can still edit
BUMP_AFTER_MESSAGES = 15  # messages by others below an open recon before it moves to the bottom
Mode = Literal["recon", "quick"]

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


def parse_bonus(text: str) -> float | None:
    """'42', '42%', '42,5' → 42.0 / 42.5; None when not a number in range."""
    try:
        value = float(text.strip().rstrip("%").strip().replace(",", "."))
    except ValueError:
        return None
    return value if 0 <= value <= MAX_BATTLE_BONUS else None


class BonusModal(discord.ui.Modal):
    def __init__(self, wizard: Wizard) -> None:
        super().__init__(title="Bonus della battaglia")
        self.wizard = wizard
        self.bonus: discord.ui.TextInput = discord.ui.TextInput(
            label="Danni bonus del nostro lato (%)",
            placeholder="Il totale «Danni bonus» mostrato in gioco, es. 42",
            default=f"{wizard.bonus:g}" if wizard.bonus is not None else None,
            max_length=6,
        )
        self.add_item(self.bonus)
        self.note: discord.ui.TextInput | None = None
        if wizard.mode == "recon":
            self.note = discord.ui.TextInput(
                label="Nota per i membri (facoltativa)",
                style=discord.TextStyle.paragraph,
                default=wizard.note,
                required=False,
                max_length=300,
            )
            self.add_item(self.note)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        w = self.wizard
        value = parse_bonus(str(self.bonus.value))
        if value is None:
            w.error = (
                f"«{self.bonus.value}» non è un bonus valido: "
                f"un numero da 0 a {MAX_BATTLE_BONUS:g}."
            )
        else:
            w.bonus, w.error = value, None
            if self.note is not None:
                w.note = str(self.note.value).strip() or None
        await w.show(interaction)


class OtherBattleModal(discord.ui.Modal, title="Altra battaglia"):
    battle: discord.ui.TextInput = discord.ui.TextInput(
        label="Link o id della battaglia",
        placeholder="Incolla il link della battaglia da WarEra",
        max_length=200,
    )

    def __init__(self, wizard: Wizard) -> None:
        super().__init__()
        self.wizard = wizard

    async def on_submit(self, interaction: discord.Interaction) -> None:
        w, text = self.wizard, str(self.battle.value)
        battle_id = parse_id(text)
        if battle_id is None:
            w.error = "non trovo l'id della battaglia: incolla il link della battaglia."
            await w.show(interaction)
            return
        await interaction.response.defer()
        try:
            info = await battle_info(w.bot.api, battle_id)
        except httpx.HTTPError:
            w.error = "battaglia non trovata."
        else:
            known = next((f for f in w.fronts if f.battle.id == battle_id), None)
            w.front, w.error = known or Front.outside(info), None
        w.build()
        await interaction.edit_original_response(content=w.text(), view=w)


class Wizard(discord.ui.View):
    """Ephemeral step-by-step setup: battle, then bonus (and note), then confirm.

    Food is always cookedFish (:data:`DEFAULT_FOOD`).
    """

    def __init__(
        self, bot: ReconBot, mode: Mode, owner: int, country: str, fronts: list[Front]
    ) -> None:
        super().__init__(timeout=WIZARD_TIMEOUT_S)
        self.bot, self.mode, self.owner = bot, mode, owner
        self.country, self.fronts = country, fronts[:25]  # a select holds 25 options
        self.front: Front | None = None
        self.bonus: float | None = None
        self.note: str | None = None
        self.food: str = DEFAULT_FOOD
        self.error: str | None = None
        self.origin: discord.Interaction | None = None
        self.build()

    @property
    def step(self) -> int:
        return 1 if self.front is None else 2 if self.bonus is None else 3

    @property
    def go_label(self) -> str:
        return "Apri ricognizione" if self.mode == "recon" else "Calcola stima"

    def text(self) -> str:
        what = "Nuova ricognizione" if self.mode == "recon" else "Stima rapida"
        lines = [f"**{what}** · passo {self.step} di 3"]
        if self.front:
            lines.append(f"Battaglia: **{self.front.battle.title}** ({self.front.summary})")
        if self.bonus is not None:
            lines.append(f"Bonus: **+{self.bonus:g}%**")
        if self.note:
            lines.append(f"Nota: {self.note}")
        if self.step == 1:
            lines.append(
                f"Scegli la battaglia tra quelle con un ordine di {self.country}, oppure "
                "**Altra battaglia** per incollarne il link."
                if self.fronts
                else f"Nessuna battaglia con un ordine di {self.country} in questo momento: "
                "usa **Altra battaglia** e incollane il link."
            )
        elif self.step == 2:
            lines.append(
                "Ora il bonus: il totale «Danni bonus» che vedi in gioco per il nostro lato."
            )
        else:
            lines.append(f"Controlla e premi **{self.go_label}**.")
        if self.error:
            lines.append(f"**Da correggere:** {self.error}")
        return "\n".join(lines)

    def build(self) -> None:
        self.clear_items()
        if self.step == 1:
            if self.fronts:
                pick = discord.ui.Select(
                    placeholder="Scegli la battaglia",
                    options=[
                        discord.SelectOption(
                            label=f.battle.title[:100], description=f.summary[:100], value=str(n)
                        )
                        for n, f in enumerate(self.fronts)
                    ],
                )
                pick.callback = self.on_battle  # type: ignore[method-assign]
                self.add_item(pick)
            self._button("Altra battaglia", discord.ButtonStyle.secondary, self.on_other)
        elif self.step == 2:
            self._button("Inserisci bonus", discord.ButtonStyle.primary, self.on_bonus)
            self._button("Cambia battaglia", discord.ButtonStyle.secondary, self.on_back)
        else:
            self._button(self.go_label, discord.ButtonStyle.success, self.on_confirm)
            self._button("Cambia bonus", discord.ButtonStyle.secondary, self.on_bonus)
            self._button("Cambia battaglia", discord.ButtonStyle.secondary, self.on_back)
        self._button("Annulla", discord.ButtonStyle.danger, self.on_cancel)

    def _button(self, label: str, style: discord.ButtonStyle, cb: object) -> None:
        b = discord.ui.Button(label=label, style=style)
        b.callback = cb  # type: ignore[assignment]
        self.add_item(b)

    async def show(self, interaction: discord.Interaction) -> None:
        self.build()
        await interaction.response.edit_message(content=self.text(), view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner

    async def on_battle(self, interaction: discord.Interaction) -> None:
        values = (interaction.data or {}).get("values") or ["0"]  # type: ignore[union-attr]
        self.front, self.error = self.fronts[int(values[0])], None
        await self.show(interaction)

    async def on_other(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(OtherBattleModal(self))

    async def on_bonus(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(BonusModal(self))

    async def on_back(self, interaction: discord.Interaction) -> None:
        self.front, self.error = None, None
        await self.show(interaction)

    async def on_cancel(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.edit_message(content="Annullato.", view=None)

    async def on_confirm(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.edit_message(
            content=self.text().replace(f"passo {self.step} di 3", "in corso…"), view=None
        )
        if self.mode == "recon":
            await self.bot.publish_recon(interaction, self)
        else:
            await self.bot.quick_estimate(interaction, self)

    async def on_timeout(self) -> None:
        if self.origin is not None:
            with contextlib.suppress(discord.HTTPException):
                await self.origin.edit_original_response(
                    content="Tempo scaduto: rilancia il comando.", view=None
                )


class ReconBot(discord.Client):
    def __init__(self, settings: Settings, store: Store) -> None:
        # guild_messages: only to count messages below the recon; their text is never read
        super().__init__(intents=discord.Intents(guilds=True, guild_messages=True))
        self.settings, self.store = settings, store
        self.tree = app_commands.CommandTree(self)
        self.http_client: httpx.AsyncClient | None = None
        self._api: Api | None = None
        self._locks: dict[int, asyncio.Lock] = {}
        self._dirty: set[int] = set()
        self._pending: dict[int, asyncio.Task] = {}
        self._last_refresh: dict[int, float] = {}
        self._roster: tuple[float, dict[str, str]] | None = None
        self._below: dict[int, int] = {}  # recon id → messages by others since it was posted
        self._embeds: dict[int, discord.Embed] = {}  # last embed shown, reused when reposting
        self._background: set[asyncio.Task] = set()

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
            embed = await self.render(recon, closed_by)
            channel = self.get_partial_messageable(recon.channel_id, guild_id=recon.guild_id)
            msg = channel.get_partial_message(recon.message_id)
            try:
                await msg.edit(embed=embed, view=recon_view(recon.id) if recon.is_open else None)
            except discord.NotFound:
                log.warning("messaggio della ricognizione #%d cancellato: la chiudo", recon_id)
                self.store.close_recon(recon_id)
            self._last_refresh[recon_id] = time.monotonic()

    async def render(self, recon: Recon, closed_by: str | None = None) -> discord.Embed:
        joined = list(self.store.participants(recon.id))
        everyone = await snapshot(
            self.api,
            self.settings.mu_id,
            user_ids=joined,
            battle_id=recon.battle_id,
            bonus=recon.bonus,
            food=recon.food,
            plus_members=True,
        )
        snap, others = split(everyone, joined)
        pilled = [e for e in others if e.pill_state == "pillato"]
        embed = recon_embed(recon, snap, closed_by=closed_by, pilled_out=pilled)
        self._embeds[recon.id] = embed
        return embed

    # ----------------------------------------------------------- keep in view

    async def on_message(self, message: discord.Message) -> None:
        """Count messages below the open recon; past a threshold, move it to the bottom."""
        if message.author.bot or message.guild is None:
            return
        recon = self.store.open_recon()
        if recon is None or recon.message_id is None or message.channel.id != recon.channel_id:
            return
        bump = self.count_below(recon.id)
        log.info(
            "ricognizione #%d: %d/%d messaggi sotto",
            recon.id,
            BUMP_AFTER_MESSAGES if bump else self._below[recon.id],
            BUMP_AFTER_MESSAGES,
        )
        if bump:
            task = asyncio.create_task(self.bump(recon.id))
            self._background.add(task)  # keep a reference until it is done
            task.add_done_callback(self._background.discard)

    def count_below(self, recon_id: int) -> bool:
        """One more message below the recon; True when it is time to repost it."""
        n = self._below.get(recon_id, 0) + 1
        self._below[recon_id] = 0 if n >= BUMP_AFTER_MESSAGES else n
        return n >= BUMP_AFTER_MESSAGES

    async def bump(self, recon_id: int) -> None:
        """Repost the open recon at the bottom of its channel and delete the old message."""
        async with self._locks.setdefault(recon_id, asyncio.Lock()):
            recon = self.store.get_recon(recon_id)
            if recon is None or not recon.is_open or recon.message_id is None:
                return
            try:
                embed = self._embeds.get(recon_id) or await self.render(recon)
            except httpx.HTTPError:
                log.exception("stima per ripubblicare la ricognizione #%d fallita", recon_id)
                return
            channel = self.get_partial_messageable(recon.channel_id, guild_id=recon.guild_id)
            try:
                new = await channel.send(
                    content=f"Ricognizione aperta da <@{recon.started_by}>: premete **Aderisco**.",
                    embed=embed,
                    view=recon_view(recon.id),
                    allowed_mentions=discord.AllowedMentions.none(),  # the ping was at opening
                )
            except discord.HTTPException as e:
                log.warning("ripubblicazione ricognizione #%d fallita: %s", recon_id, e)
                return
            self.store.set_message(recon_id, new.id)
            self._below[recon_id] = 0
            try:
                await channel.get_partial_message(recon.message_id).delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as e:
                log.warning("vecchio messaggio ricognizione #%d non cancellato: %s", recon_id, e)
            log.info("ricognizione #%d ripubblicata in fondo", recon_id)

    # -------------------------------------------------------------- actions

    async def open_wizard(self, interaction: discord.Interaction, mode: Mode) -> None:
        if interaction.guild_id is None or not isinstance(
            interaction.channel, discord.abc.Messageable
        ):
            await reply(interaction, "Usa il comando in un canale del server.")
            return
        if mode == "recon" and (current := self.store.open_recon()) is not None:
            await reply(interaction, already_open(current))
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            country, fronts = await order_fronts(self.api, self.settings.mu_id)
        except httpx.HTTPError:
            log.exception("lettura dei fronti fallita")
            await interaction.edit_original_response(
                content="Non riesco a leggere i fronti da WarEra. Riprova tra poco."
            )
            return
        wizard = Wizard(self, mode, interaction.user.id, country, fronts)
        wizard.origin = interaction
        await interaction.edit_original_response(content=wizard.text(), view=wizard)

    async def publish_recon(self, interaction: discord.Interaction, w: Wizard) -> None:
        """Last step of the wizard: create the recon and post it in the channel."""
        channel = interaction.channel
        if w.front is None or w.bonus is None or interaction.guild_id is None:
            return
        if not isinstance(channel, discord.abc.Messageable):
            return
        info = w.front.battle
        try:
            recon = self.store.create_recon(
                guild_id=interaction.guild_id,
                channel_id=channel.id,  # type: ignore[attr-defined]
                battle_id=info.id,
                title=info.title,
                bonus=w.bonus,
                food=w.food,
                note=w.note,
                started_by=interaction.user.id,
            )
        except ReconAlreadyOpen as e:  # opened by someone else meanwhile
            await interaction.edit_original_response(content=already_open(e.recon))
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
            await interaction.edit_original_response(
                content="Non riesco a scrivere in questo canale: controlla che il bot possa "
                "inviare messaggi e link incorporati."
            )
            return
        self.store.set_message(recon.id, msg.id)
        self._below[recon.id] = 0
        await interaction.edit_original_response(
            content=f"Ricognizione #{recon.id} aperta: {msg.jump_url}"
        )
        try:
            await self.refresh(recon.id)
        except httpx.HTTPError:
            log.exception("prima stima della ricognizione #%d fallita", recon.id)
            self.schedule(recon.id, delay=30)

    async def quick_estimate(self, interaction: discord.Interaction, w: Wizard) -> None:
        if w.front is None or w.bonus is None:
            return
        try:
            snap = await snapshot(
                self.api,
                self.settings.mu_id,
                battle_id=w.front.battle.id,
                bonus=w.bonus,
                food=w.food,
            )
        except httpx.HTTPError:
            log.exception("stima rapida fallita")
            await interaction.edit_original_response(
                content="WarEra non risponde: riprova tra poco."
            )
            return
        await interaction.edit_original_response(
            content=None, embed=quick_embed(w.front.battle.title, snap)
        )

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
                f"Ci sei come **{md(link.username)}**. La stima si aggiorna tra pochi secondi."
                if joined
                else f"Hai già aderito come **{md(link.username)}**.",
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
                f"**{md(name)}** è già collegato a <@{e.owner}>. Se è un errore chiedi a un "
                "comandante di usare `/scollega`.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        msg = f"Collegato a **{md(name)}**."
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


@app_commands.command(name="ricognizione", description="Apre una ricognizione, passo per passo")
@app_commands.guild_only()
@leader_only()
async def cmd_recon(interaction: discord.Interaction) -> None:
    await _bot(interaction).open_wizard(interaction, "recon")


@app_commands.command(
    name="stima", description="Stima privata di tutta la MU su una battaglia, senza ricognizione"
)
@app_commands.guild_only()
@leader_only()
async def cmd_quick(interaction: discord.Interaction) -> None:
    await _bot(interaction).open_wizard(interaction, "quick")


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
