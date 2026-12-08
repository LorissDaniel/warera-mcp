"""Phase 0 of the MU contract bot: validate the damage model, then estimate a MU.

    python -m mu_damage validate [--rounds 3 --interval 100] [--save out.json] [--load f.json ...]
    python -m mu_damage estimate --mu <MU id> [--bonus 105] [--food cookedFish]

Run from the ``scripts`` directory with the project venv. Only public, anonymous
GET reads against api2.warera.io (no API key); at most 2 requests in flight, 10 calls per request.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics as st
from collections import defaultdict
from dataclasses import asdict

import httpx

from mu_damage.api import MAX_BATTLE_BONUS, Api, snapshot
from mu_damage.model import (
    DEFAULT_FOOD,
    FOOD_HEALTH_PERCENT,
    MISS_DAMAGE_FACTOR,
    fighter_from_profile,
)

AMMO_PERCENT = {"lightAmmo": 10.0, "ammo": 20.0, "heavyAmmo": 40.0}


# ----------------------------------------------------------------- validate


def load_json(path: str) -> dict:
    with open(path) as fh:
        return json.load(fh)


def save_json(path: str, data: dict) -> None:
    with open(path, "w") as fh:
        json.dump(data, fh)


async def collect_once(api: Api) -> dict:
    battles, cursor = [], None
    for _ in range(10):
        inp: dict = {"isActive": True, "limit": 20}
        if cursor:
            inp["cursor"] = cursor
        page = await api.q("battle.getBattles", inp)
        battles += page["items"]
        cursor = page.get("nextCursor")
        if not cursor:
            break
    hits = []
    for b in battles:
        cr = b.get("currentRound") or {}
        for side in ("attacker", "defender"):
            meta = b.get(side) or {}
            for h in (cr.get(side) or {}).get("lastHits") or []:
                h.update(
                    _battle=b["_id"],
                    _side=side,
                    _muOrders=meta.get("muOrders") or [],
                    _countryOrders=meta.get("countryOrders") or [],
                )
                hits.append(h)
    profiles = await api.many("user.getUserById", "userId", sorted({h["user"] for h in hits}))
    mus = await api.many("mu.getById", "muId", sorted({h["mu"] for h in hits if h.get("mu")}))
    print(f"  {len(battles)} battaglie, {len(hits)} hit, {len(profiles)} profili, {len(mus)} MU")
    return {"hits": hits, "profiles": profiles, "mus": mus}


def merge(samples: list[dict]) -> dict:
    out: dict = {"hits": {}, "profiles": {}, "mus": {}}
    for s in samples:  # later samples win: their profiles are fresher
        out["hits"].update({h["_id"]: h for h in s["hits"]})
        out["profiles"].update(s["profiles"])
        out["mus"].update(s.get("mus") or {})
    out["hits"] = list(out["hits"].values())
    return out


def q(xs: list[float], n: int = 10) -> str:
    if len(xs) < 2:
        return str([round(x, 3) for x in xs])
    return "[" + ", ".join(f"{x:.2f}" for x in st.quantiles(xs, n=n)) + "]"


def analyze(data: dict) -> None:
    P, MU = data["profiles"], data["mus"]
    rows = []
    for h in data["hits"]:
        p = P.get(h["user"])
        if not p or not isinstance(h.get("damages"), (int, float)):
            continue
        f = fighter_from_profile(p)
        weapon = ((h.get("weapon") or {}).get("skills") or {}).get("attack", 0) or 0
        a_skill = (p.get("skills") or {}).get("attack") or {}
        base = (a_skill.get("value", 0) or 0) + weapon + (a_skill.get("overflow", 0) or 0)
        a_hit = (
            base
            * (1 + AMMO_PERCENT.get(h.get("ammo"), 0) / 100)
            * (1 + f.rank_percent / 100)
            * (1 + f.buff_percent / 100)
            * (1 - f.debuff_percent / 100)
        )
        kind = "miss" if h.get("isMissed") else ("crit" if h.get("isCriticalHit") else "norm")
        factor = {"norm": 1.0, "crit": 1 + f.crit_damages / 100, "miss": MISS_DAMAGE_FACTOR}[kind]
        if a_hit <= 0:
            continue
        hq = ((MU.get(h.get("mu")) or {}).get("activeUpgradeLevels") or {}).get(
            "headquarters", 0
        ) or 0
        rows.append(
            {
                "user": h["user"],
                "key": (h["user"], h["_battle"], h["_side"]),
                "kind": kind,
                "r": h["damages"] / (a_hit * factor),
                "f": f,
                "hq": hq,
                "mu_order": h.get("mu") in h["_muOrders"],
                "country_order": p.get("country") in h["_countryOrders"],
            }
        )
    print(
        f"\nHit utilizzabili: {len(rows)} "
        f"({sum(r['kind'] == 'norm' for r in rows)} normali, "
        f"{sum(r['kind'] == 'crit' for r in rows)} critici, "
        f"{sum(r['kind'] == 'miss' for r in rows)} mancati)"
    )

    # 1. structure: crit and miss collapse onto the normal-hit multiplier of the same player
    groups: dict = defaultdict(list)
    for r in rows:
        groups[r["key"]].append(r)
    crit_vs_norm, miss_vs_norm, spread = [], [], []
    for g in groups.values():
        med = {
            k: st.median([r["r"] for r in g if r["kind"] == k])
            for k in ("norm", "crit", "miss")
            if any(r["kind"] == k for r in g)
        }
        if "norm" in med and "crit" in med:
            crit_vs_norm.append(med["crit"] / med["norm"])
        if "norm" in med and "miss" in med:
            miss_vs_norm.append(med["miss"] / med["norm"])
        if len(g) >= 3:
            m = st.median([r["r"] for r in g])
            spread += [r["r"] / m for r in g]
    print("\n1) Struttura dell'hit (atteso ~1.00 se le formule sono giuste)")
    print(
        f"   critico/normale, stesso player e battaglia: n={len(crit_vs_norm)} "
        f"mediana={st.median(crit_vs_norm):.3f} decili={q(crit_vs_norm)}"
    )
    print(
        f"   mancato/normale (mancato = 50%):            n={len(miss_vs_norm)} "
        f"mediana={st.median(miss_vs_norm):.3f} decili={q(miss_vs_norm)}"
    )

    # 2. randomness around each player's own multiplier
    print("\n2) Variabilità casuale del singolo hit (hit / mediana del player)")
    print(f"   n={len(spread)} decili={q(spread)}  dev.std={st.pstdev(spread):.3f}")

    # 3. probabilities
    exp_miss = sum(1 - r["f"].precision / 100 for r in rows)
    obs_miss = sum(r["kind"] == "miss" for r in rows)
    landed = [r for r in rows if r["kind"] != "miss"]
    exp_crit = sum(r["f"].crit_chance / 100 for r in landed)
    obs_crit = sum(r["kind"] == "crit" for r in landed)
    print("\n3) Probabilità (atteso dal profilo vs osservato)")
    print(
        f"   mancati: atteso {exp_miss:.0f}, osservato {obs_miss} (±{exp_miss**0.5 * 2:.0f} al 95%)"
    )
    print(
        f"   critici: atteso {exp_crit:.0f}, osservato {obs_crit} (±{exp_crit**0.5 * 2:.0f} al 95%)"
    )

    # 4. expected per-hit formula vs observed mean, per player, at that player's battle multiplier
    errs = []
    for g in groups.values():
        if len(g) < 4:
            continue
        mult = st.median([r["r"] for r in g if r["kind"] == "norm"] or [r["r"] for r in g])
        f = g[0]["f"]
        p, c, cd = f.precision / 100, f.crit_chance / 100, f.crit_damages / 100
        observed = st.mean(
            [{"norm": 1, "crit": 1 + cd, "miss": MISS_DAMAGE_FACTOR}[r["kind"]] * r["r"] for r in g]
        )
        expected = mult * (p * (1 + c * cd) + (1 - p) * MISS_DAMAGE_FACTOR)
        errs.append(observed / expected)
    if errs:
        print("\n4) Danno medio osservato / atteso, per player con ≥4 hit")
        print(f"   n={len(errs)} mediana={st.median(errs):.3f} decili={q(errs)}")
        print(
            "   (su pochi hit pesa molto la fortuna sui critici: conta la mediana, non i singoli)"
        )

    # 5. battle multiplier = everything outside the profile (orders, HQ, base, patriotic...)
    mults = {}
    for key, g in groups.items():
        mults[key] = (st.median([r["r"] for r in g]), g[0])
    print("\n5) Moltiplicatore di battaglia osservato (bonus fuori dal profilo)")
    print(f"   tutti: n={len(mults)} decili={q([m for m, _ in mults.values()])}")
    by_hq: dict = defaultdict(list)
    for m, r in mults.values():
        by_hq[r["hq"]].append(m)
    for lvl in sorted(by_hq):
        print(
            f"   MU headquarters liv.{lvl} (+{5 * lvl}%): n={len(by_hq[lvl])} "
            f"mediana={st.median(by_hq[lvl]):.2f}"
        )
    no_order = [
        m
        for m, r in mults.values()
        if not r["mu_order"] and not r["country_order"] and r["hq"] == 0
    ]
    if no_order:
        print(
            f"   senza ordini né HQ: n={len(no_order)} "
            f"mediana={st.median(no_order):.2f} decili={q(no_order)}"
        )


async def cmd_validate(args: argparse.Namespace) -> None:
    samples = [load_json(p) for p in args.load or []]
    async with httpx.AsyncClient(timeout=30) as c:
        api = Api(c)
        for i in range(args.rounds):
            if i:
                await asyncio.sleep(args.interval)
            print(f"Raccolta {i + 1}/{args.rounds}")
            samples.append(await collect_once(api))
        data = merge(samples)
        missing = sorted({h["mu"] for h in data["hits"] if h.get("mu")} - set(data["mus"]))
        if missing:
            print(f"Lettura di {len(missing)} MU per il livello headquarters")
            data["mus"].update(await api.many("mu.getById", "muId", missing))
    if args.save:
        save_json(args.save, data)
    analyze(data)


# ----------------------------------------------------------------- estimate


def hm(hours: float) -> str:
    h, m = divmod(round(hours * 60), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def fmt(n: float) -> str:
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


async def cmd_estimate(args: argparse.Namespace) -> None:
    async with httpx.AsyncClient(timeout=30) as c:
        snap = await snapshot(
            Api(c), args.mu, battle_id=args.battle, bonus=args.bonus, food=args.food
        )
    if args.battle and snap.round is None:
        raise SystemExit("la battaglia non ha un round attivo")
    if args.json:
        print(json.dumps([asdict(e) for e in snap.estimates], indent=1, default=str))
        return
    print(
        f"MU {snap.mu_name} — {len(snap.estimates)}/{len(snap.mu_members)} membri letti, "
        f"{snap.now:%Y-%m-%d %H:%M} UTC"
    )
    source = (
        "letto in gioco"
        if args.bonus is not None
        else f"non inserito: solo MU headquarters liv.{snap.hq_level}, stima minima"
    )
    print(
        f"Bonus battaglia: +{snap.bonus:.0f}% ({source}); "
        f"cibo {args.food} ({FOOD_HEALTH_PERCENT[args.food]:.0f}% salute); situazione attuale"
    )
    rend = snap.round
    if rend:
        print(
            f"Fine round: tra {hm(rend.hours)} (il più breve dei due lati: attaccante "
            f"{hm(rend.attacker_hours)}, difensore {hm(rend.defender_hours)}; "
            f"punti {rend.attacker_points} a {rend.defender_points})"
        )
    rcol = f" {'fine round':>11}" if rend else ""
    head = f"{'player':<20} {'stato':<12} {'dmg/hit':>8} {'burst':>8} {'fine pill.':>10}"
    print(f"\n{head} {'ore':>5}{rcol}")
    cut = False
    for e in snap.active:
        rcell = ""
        if e.round is not None and rend is not None:
            short = e.round.hours < rend.hours
            cut |= short
            rcell = f" {fmt(e.round.damage) + ('*' if short else ' '):>11}"
        print(
            f"{e.username[:20]:<20} {e.pill_state:<12} {e.damage_per_hit:>8.0f} "
            f"{fmt(e.burst.damage):>8} {fmt(e.pill.damage):>10} {e.pill.hours:>5.1f}"
            + rcell
            + (f"  ⚠ {'; '.join(e.warnings)}" if e.warnings else "")
        )
    active = snap.active
    total = f"\nTOTALE ({len(active)} player) burst: {fmt(sum(e.burst.damage for e in active))}"
    total += f"   fino a fine pillola: {fmt(sum(e.pill.damage for e in active))}"
    if rend:
        total += f"   fino a fine round: {fmt(sum(e.round.damage for e in active if e.round))}"
    print(total)
    if cut:
        print("* la pillola finisce prima del round: contati solo i danni fino a fine pillola")
    if snap.excluded:
        names = ", ".join(
            f"{e.username} (ancora {hm(snap.debuff_hours_left.get(e.username, 0.0))})"
            for e in snap.excluded
        )
        print(f"Esclusi perché in debuff ({len(snap.excluded)}): {names}")
    print(
        "Ipotesi: tutti combattono con l'equip e le munizioni attuali, hanno cibo e munizioni "
        "a sufficienza e spendono la rigenerazione entro la finestra."
    )


def main() -> None:
    ap = argparse.ArgumentParser(prog="mu_damage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="confronta il modello con hit reali recenti")
    v.add_argument("--rounds", type=int, default=1, help="raccolte dal vivo (0 = solo --load)")
    v.add_argument("--interval", type=float, default=100, help="secondi tra raccolte")
    v.add_argument("--load", nargs="*", help="campioni salvati in precedenza")
    v.add_argument("--save", help="salva il campione unito")
    e = sub.add_parser("estimate", help="stima burst e danno fino a fine pillola di una MU")
    e.add_argument("--mu", required=True)
    e.add_argument(
        "--bonus",
        type=float,
        help="totale 'Danni bonus' %% letto nella pagina della battaglia (default: solo HQ)",
    )
    e.add_argument("--food", choices=sorted(FOOD_HEALTH_PERCENT), default=DEFAULT_FOOD)
    e.add_argument("--battle", help="id battaglia: aggiunge la stima fino a fine round")
    e.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if getattr(args, "bonus", None) is not None and not 0 <= args.bonus <= MAX_BATTLE_BONUS:
        ap.error(f"--bonus deve essere tra 0 e {MAX_BATTLE_BONUS:.0f} (tetto in rivolta)")
    asyncio.run(cmd_validate(args) if args.cmd == "validate" else cmd_estimate(args))


if __name__ == "__main__":
    main()
