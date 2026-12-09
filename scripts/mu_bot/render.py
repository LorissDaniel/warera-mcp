"""Recon message: pure functions from a snapshot to a Discord embed."""

from __future__ import annotations

import re

import discord

from mu_bot.store import Recon
from mu_damage.api import Snapshot
from mu_damage.model import FOOD_HEALTH_PERCENT, Estimate

MAX_ROWS = 40  # keeps the table well under the 4096-character embed description
_ID = re.compile(r"\b([0-9a-f]{24})\b")
OPEN_COLOR, CLOSED_COLOR = discord.Color.blue(), discord.Color.dark_grey()


def parse_id(text: str) -> str | None:
    """A 24-hex WarEra id, bare or inside a link (battle, user, MU)."""
    m = _ID.search(text.strip().lower())
    return m.group(1) if m else None


def md(text: str) -> str:
    """Player names as plain text: underscores and asterisks must not turn into markdown."""
    return discord.utils.escape_markdown(text)


def hm(hours: float) -> str:
    h, m = divmod(round(hours * 60), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def fmt(n: float) -> str:
    if n >= 1e6:
        return f"{n / 1e6:.2f}M"
    return f"{n / 1e3:.0f}k" if n >= 1e3 else f"{n:.0f}"


def table(snap: Snapshot) -> tuple[str, bool]:
    """Code-block table of the counted players, and whether a pill ends before the round."""
    has_round = snap.round is not None
    head = f"{'player':<14} {'pill':>4} {'burst':>6} {'f.pill':>6}"
    head += f" {'f.round':>7}" if has_round else ""
    lines, cut = [head], False
    rows = snap.active
    for e in rows[:MAX_ROWS]:
        pill = f"{e.pill.hours:.1f}" if e.pill_state == "pillato" else "—"
        line = f"{e.username[:14]:<14} {pill:>4} {fmt(e.burst.damage):>6} {fmt(e.pill.damage):>6}"
        if has_round and e.round is not None and snap.round is not None:
            short = e.round.hours < snap.round.hours
            cut |= short
            line += f" {fmt(e.round.damage) + ('*' if short else ' '):>7}"
        lines.append(line)
    if len(rows) > MAX_ROWS:
        lines.append(f"… e altri {len(rows) - MAX_ROWS} (inclusi nei totali)")
    return "```\n" + "\n".join(lines) + "\n```", cut


def estimate_embed(
    *,
    title: str,
    snap: Snapshot,
    note: str | None,
    color: discord.Color,
    footer: str,
    empty_text: str,
    pilled_out: list[Estimate] | None = None,
) -> discord.Embed:
    e = discord.Embed(title=title[:256], color=color, timestamp=snap.now)
    rinfo = (
        f"fine round tra **{hm(snap.round.hours)}** "
        f"(punti {snap.round.attacker_points} a {snap.round.defender_points}, il lato più veloce)"
        if snap.round
        else "nessun round attivo: colonna fine round assente"
    )
    lines = [
        f"Bonus battaglia **+{snap.bonus:.0f}%** · cibo {snap.food} "
        f"({FOOD_HEALTH_PERCENT[snap.food]:.0f}% salute)",
        rinfo[0].upper() + rinfo[1:],
    ]
    if note:
        lines.append(f"> {note[:300]}")
    active = snap.active
    if active:
        tab, cut = table(snap)
        lines.append(tab)
        if cut:
            lines.append("`*` la pillola finisce prima del round: contato solo fino a fine pillola")
    else:
        lines.append(f"\n{empty_text}")
    e.description = "\n".join(lines)

    totals = f"Burst **{fmt(sum(x.burst.damage for x in active))}**"
    totals += f" · fino a fine pillola **{fmt(sum(x.pill.damage for x in active))}**"
    if snap.round:
        totals += f" · fino a fine round **{fmt(sum(x.round.damage for x in active if x.round))}**"
    e.add_field(name=f"Totale ({len(active)} player)", value=totals, inline=False)

    if pilled_out is not None:
        if pilled_out:
            out = f"Burst **{fmt(sum(x.burst.damage for x in pilled_out))}**"
            out += f" · fino a fine pillola **{fmt(sum(x.pill.damage for x in pilled_out))}**"
            if snap.round:
                rounds = sum(x.round.damage for x in pilled_out if x.round)
                out += f" · fino a fine round **{fmt(rounds)}**"
        else:
            out = "Nessun altro membro pillato."
        e.add_field(
            name=f"Pillati che non hanno aderito ({len(pilled_out)})", value=out, inline=False
        )

    if snap.excluded:
        names = ", ".join(
            f"{md(x.username)} (ancora {hm(snap.debuff_hours_left.get(x.username, 0.0))})"
            for x in snap.excluded
        )
        e.add_field(name="Esclusi: in debuff", value=names[:1024], inline=False)
    warns = [f"{md(x.username)}: {'; '.join(x.warnings)}" for x in snap.estimates if x.warnings]
    if snap.missing:
        warns.append(f"{len(snap.missing)} profili non letti dall'API")
    if warns:
        e.add_field(name="Avvisi", value="\n".join(warns)[:1024], inline=False)
    e.set_footer(text=f"{footer} · situazione attuale, nessuna nuova pillola, debuff non contato")
    return e


def recon_embed(
    recon: Recon,
    snap: Snapshot,
    closed_by: str | None = None,
    pilled_out: list[Estimate] | None = None,
) -> discord.Embed:
    status = "aperta" if recon.is_open else f"chiusa{f' da {closed_by}' if closed_by else ''}"
    return estimate_embed(
        title=f"Ricognizione #{recon.id} — {recon.title}",
        snap=snap,
        note=recon.note,
        color=OPEN_COLOR if recon.is_open else CLOSED_COLOR,
        footer=f"Ricognizione {status}",
        empty_text="Nessuna adesione conteggiata. Premi **Aderisco** per entrare.",
        pilled_out=pilled_out,
    )


def quick_embed(title: str, snap: Snapshot) -> discord.Embed:
    return estimate_embed(
        title=f"Stima rapida — {title}",
        snap=snap,
        note=None,
        color=discord.Color.teal(),
        footer=f"Tutti i {len(snap.mu_members)} membri della MU, senza adesioni",
        empty_text="Nessun membro letto.",
    )
