# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A Flet (Python) app that automates the browser game **Transport Empire Manager**
(`transportempiremanager.com`) by driving its PHP endpoints over HTTP. It manages two vehicle
types — **ships** (`navios`/`nave`) and **planes** (`avioes`/`avioane`) — performing four
actions each: resume stopped routes, unload/maintain arrived vehicles, assign the best new
routes, and bulk-buy vehicles. The GUI is a dark, monospace "fleet console" with Portuguese
labels; the game's own endpoints and query values are in Romanian (`oprit`, `ajuns`,
`disponibil`, `gestioneaza-nave.php`).

## Commands

```bash
pip install -r requirements.txt   # deps: flet, requests, beautifulsoup4
flet run main.py                  # run the GUI app (entry point is main.py -> ft.app(main))
flet build apk                    # package as Android APK (output: build/apk/fleet_manager.apk)
python tests/test_rotas.py        # route parsing/selection, login and headless result tests
python diagnostico.py             # read-only: compare live routes with the configured limits
python tests/test_parsing.py      # regression tests for HTML/number parsing (no framework, plain asserts)
```

There is no linter or CI configured. `tests/test_parsing.py` covers `parse_valor`, `normalizar`,
and stat-box/badge extraction against `tests/fixtures/Example.html`, a real (live-verified)
saved copy of `gestioneaza-avioane.php`. Project metadata lives in `pyproject.toml`
(`[tool.flet]`, product name "Fleet manager").

## Architecture

**Engine and GUI, strict separation of concerns:**

- `transport_bot.py` — the automation engine. Stateless-looking functions that all take a
  `log_func(message, level)` callback (and often a `progress_func(current, total, detail)`
  callback) so they stay UI-agnostic. Holds a single module-level `requests.Session`,
  module-level global counters (`get_total_ships`, `get_total_ongoing`, `get_total_stopped`,
  etc.) that are mutated in place by the counting functions, and a global
  `abort_event` (`threading.Event`) used as the cancellation signal for every long operation.
- `rotas.py` — pure parsing/ranking of route-option cards (no network, no UI). Each card is
  parsed in isolation so fields of two routes can never be mixed; it also reports *why* the best
  refused route failed (`passageiros`, `€/km`, `lucro`). Routes are ranked by profit per hour,
  rounded up to the hourly run (`CICLO_MINUTOS`), not by €/km. Planes in one city see identical
  routes, so `_RotasPorCidade` reads the page once per city (ships: unverified, one read each).
- `run_headless.py` — GitHub Actions runner. Exits 1 when vehicles are available but none got a
  route, so an idle fleet is never reported as a green run.
- `diagnostico.py` — read-only check of live route pages against the configured limits.
- `main.py` — the Flet GUI. Builds the widget tree, wires buttons to `transport_bot`
  functions, and manages concurrency.

**Concurrency model (important):** Flet's `page.update()` is only safe called from a single
thread. Every action runs in a **daemon thread** (`run_thread`, guarded by a `busy` flag so only
one operation runs at a time — overlapping runs would corrupt the shared `session`/counters).
Bot code never touches widgets and never calls `page.update()` directly — it only ever enqueues
typed events (`("log", ...)`, `("progress", ...)`, `("stats",)`, etc.) onto `ui_queue`. The async
`tick_async` loop (`page.run_task`) is the **sole** consumer: it drains the queue every 0.15s,
applies every event to the widgets, and calls `page.update()` once per non-empty batch — this
includes the progress-panel's pulsing border, driven by a tick counter inside the loop rather
than a separate thread. When adding a new bot action or any new UI-visible state, follow this
producer/consumer split: worker threads only `ui_queue.put(...)`; only `tick_async`'s `_apply_*`
helpers touch `ft` controls.

**Action wiring:** `main.py` maps everything through the `actions` dict (keyed
`[vehicle_key][action_key]`) and the `vehicles` dict. General actions iterate ships then planes
over the same per-vehicle functions.

**Auth / scraping flow:** `fazer_login` sets a hardcoded `uuid` cookie, GETs `login.php` to
scrape the `csrf_token`, POSTs credentials, then confirms that the
`temkey1` cookie was set (`home13.php` is served blank, at the same URL, when logged out). The `uuid` (`UUID_VAL`) is appended to nearly every game URL. Sessions expire;
functions detect this by checking `"login.php" in res.url` after a request and bail out.

**Scraping is regex-first, BeautifulSoup-second.** HTML is parsed with `re.findall` over
`<form>...</form>` blocks and `data-*` attributes; `BeautifulSoup` is used for stat boxes and
status badges. `parse_valor` normalizes number formats: `,`/`.` as thousands/decimal separators
(locale-sensitive heuristics — see its docstring) and `k`/`m`/`b` magnitude suffixes; it
`round()`s rather than truncates, since float multiplication (`65.1 * 1000`) can land a hair
under the intended integer. Route selection scrapes candidate "cards" (`data-pret_pe_km`,
`data-castig`), filters by min passengers / min €-per-km / min profit, sorts, and confirms the
best one.

**Site markup gotchas (verified against a real page capture, `tests/fixtures/Example.html`):**
- Every vehicle management page renders **two** `.card-bottom .stat-box` groups back to back: an
  activity summary (Viagens/Km/Exp/Dias — includes values like `"1b"`) and the fleet totals
  (`Veículos`/`Comboios`/`Navios`/`Aviões` — four *distinct* categories, not a sum). Both share
  the `card-bottom` class, so `_parse_stat_boxes` reads both indiscriminately and skips
  individual boxes that fail to parse rather than aborting the whole scrape.
- Per-status vehicle counts do **not** come from a badge on the status filter buttons (those are
  plain `<a>` links with no count attached). They come from the filter-toggle button
  (`data-bs-target="#collapseFilters"`)'s badge, which reflects the **total result count for
  whatever `?status=` is currently applied** — confirmed live to match paginated results exactly,
  including totals that span more than one page. See `extrair_contagem_filtro`.
- Labels can contain a soft hyphen (U+00AD) or other invisible format characters (e.g.
  `"Veí\xadculos"`); `normalizar` strips Unicode category `C` (format/control) chars in addition
  to accents before matching.

## Conventions & gotchas

- **Language mix:** UI strings and code comments are Portuguese; game endpoints/statuses are
  Romanian. Keep new user-facing text Portuguese to match.
- **Log levels** passed to `log_func` map to colors in `main.py`'s `add_log_line`:
  `info`, `success`/`green`, `error`/`red`, `warning`, `white`. The log view is capped at 50 lines.
- **Hardcoded state:** credentials and `uuid` are constants at the top of `transport_bot.py`
  (a commented-out second account exists). `comprar_navios`/`comprar_avioes` hardcode the
  purchasable vehicle IDs (`7`, `14`) and buy 5 in a loop.
- **Route settings** persist to `~/.transport_empire_manager/route_settings.json` (falls back
  to CWD); defaults in `ROUTE_CONFIG_DEFAULTS`. Saved on every field change.
- **CLI leftovers:** `exibir_menu` / `limpar_ecra` and the `__main__` block in
  `transport_bot.py` are legacy console entry points that call functions without required args
  and use `input()` — dead in the GUI app; don't wire them into GUI paths.
- Pacing: bot loops `time.sleep(~0.2-0.3s)` between requests and cap pagination at 50 pages.
