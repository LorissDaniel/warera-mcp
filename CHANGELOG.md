# Changelog

## Unreleased

Aligned with WarEra v0.27–v0.28 (verified against the live API on 2026-12-07).

- **Removed** `get_work_market`, `get_work_offer` and `get_workers`: wage labour is gone
  upstream (companies use NPC employees) and the work-offer/worker endpoints now
  return 404.
- **Added** `get_manager_market` and `get_company_manager` for the manager job market.
- **Added** `search_parties`, `get_party`, `get_alliance` and `get_elections`.
- **Added** geopolitics tools: `get_country_diplomacy` (pacts with bonus, sworn enemy,
  allies, wars, running no-attack timers), `search_alliances` (blocs, optionally with
  unaligned countries), `get_strategic_resources` (bloc SR regions and bonuses),
  `get_country_unrest` (unrest bar and contributions) and `get_combat_buffs` (pill
  buffs/debuffs across a country's or an alliance's players, with expiries, units and
  strongest affected players).
- **Added** `get_country_finances`: treasury, wealth, taxes, hourly income, state-army
  spending (by kind, by unit, latest ledger rows), sponsored military units and
  lifetime donations with the largest donors.
- **Added** `get_ranking_history`: daily rank and value of a country, player, alliance or
  MU over 7d/30d/90d/1y, optionally with its recent rank in every ranking.
- `get_country_government` now counts congress seats per party, with party names.
- **Renamed** `daily_income` to `hourly_income` in country and region results: the game's
  income figures are coins per hour (verified against the regions' daily development
  pay). Country results also report `wealth` (the countryWealth ranking value).
- `get_country_overview` now reports the country's `treasury`. With `include_regions`
  it adds an `economy` summary over every held region (income split into core and
  conquered regions, income breakdown, companies, employees, and core regions now held
  by other countries) and lists regions highest income first, each with its income,
  company and employee counts and core status.
- **Removed** the public hosted endpoint from the README; run the server locally.
- Faster batching for large scans: `batch_max_size` now defaults to 50 (WarEra counts
  HTTP requests, not batched calls, against its 100/min anonymous limit) and
  `max_pending_requests` to 256. `get_combat_buffs` lists every country at once and
  reads profiles while later pages arrive: a 3000-player alliance scan now takes about
  7 s and 64 requests instead of timing out.
- **Added** `get_ranking_position`; `get_global_ranking` now pages the full ranking
  with a cursor and an optional `country_id` instead of offsetting the top-100 snapshot.
  Ranking types follow the live enum (new mercenary-earnings and welcome-gift rankings;
  `countryProductionBonus` removed).
- Country and region facts follow the new shapes: current/core/average development,
  government type, ruling party, daily income, unrest, defensive pacts, strategic
  resources, residents and company/employee counts. Region deposits were dropped
  (deposits are switched off in game).
- Missing upgrades, now reported by the game as `NOT_FOUND`, are listed in
  `absent_upgrade_types` instead of making the result partial.
- `get_recommended_regions` explains an empty answer (observed for every item on
  v0.28) instead of returning a bare empty list. Transaction types are unchanged.
- `get_player_resources` now also returns `gems` and the game's `estimated_values`
  for the inventory.
- `get_player_resources` treats a float residue such as `lockedMoney = -2.8e-13` as zero
  instead of marking the inventory partial.
- Game rules catalogue refreshed: five retired keys removed, feature-unlock levels,
  skill presets and president/vice-president wage and nomination rules added; the
  `workers` topic was removed.

- Expose concrete construction units and the verified company-cost formula,
  including the sixth-company case, and instruct clients to ask for an in-game
  username when personalized lookups require one.
- Include the complete projected facts as JSON text alongside `structuredContent` in
  successful tool results, so clients that consume only `content` receive values,
  recipes, warnings and pagination rather than just a summary heading.

## 1.0.0 — 2026-10-05

First public release, shared with the WarEra community. Project status: beta.

- 44 purpose-built, read-only MCP tools for players, companies, markets, world data,
  battles, military units, rankings, work, transactions, events and articles.
- Official game configuration, verified item recipes, skill progression and schedules.
- Local stdio and remote Streamable HTTP transports.
- Structured snapshots with stable identifiers, observation times, pagination,
  warnings and explicit partial results.
- Anonymous public reads and request-scoped WarEra credentials for selected tools.
- Bounded requests and responses, public-data caching, rate limiting and optional
  MCP client authentication.

This is an unofficial community project. It does not modify game state.
