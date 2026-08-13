"""Persistent event log + aggregation for the stats page.

Every route accepted by ``selecionar_melhor_rota_elite``/``selecionar_melhor_rota_avioes``
(transport_bot.py) is appended here as one JSON line. main.py's stats page reads it
back and aggregates it into the three charts (money/day, trips/day, best hours).

No history existed before this module: money/trip counters in transport_bot.py are
live-only and reset on login, so this is the first source of historical data.
"""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

# How many days of raw per-event rows are kept in stats.jsonl before being
# folded into the hourly aggregate and deleted (see compactar()). Comfortably
# covers the 10-day window money_per_day()/trips_per_day() ever look at.
RAW_RETENTION_DAYS = 30

# Re-run compactar()'s file rewrite at most this often -- record_route_accepted
# calls it on every event, so this keeps the common case a cheap no-op read.
COMPACT_INTERVAL = timedelta(days=1)


def get_stats_path():
    """Writable location for the event log.

    Mirrors main.py's get_route_config_path(): prefer a per-user config dir,
    fall back to the current working directory if that isn't writable.
    """
    candidates = [
        Path.home() / ".transport_empire_manager" / "stats.jsonl",
        Path.cwd() / "stats.jsonl",
    ]
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            return path
        except Exception:
            continue
    return Path("stats.jsonl")


def get_hourly_path():
    """Sibling file holding the long-term hour-of-day aggregate (see
    compactar()). Always next to STATS_PATH so both live in the same
    writable directory.
    """
    return STATS_PATH.parent / "stats_hourly.json"


# Module-level so tests can monkeypatch (stats_store.STATS_PATH = tmp_path) and
# so functions always resolve the *current* value rather than a stale default.
STATS_PATH = get_stats_path()
HOURLY_PATH = get_hourly_path()


def record_route_accepted(vehicle, p_km, ganho, destino, evento, ts=None):
    """Append one accepted-route event. Never raises: a stats-logging failure
    must never break the route-selection loop that calls it.
    """
    event = {
        "ts": (ts or datetime.now()).isoformat(timespec="seconds"),
        "vehicle": vehicle,
        "p_km": float(p_km),
        "ganho": int(ganho),
        "destino": destino,
        "evento": bool(evento),
    }
    try:
        with open(STATS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except Exception:
        pass

    try:
        compactar()
    except Exception:
        pass


def load_events():
    """Read all events, silently skipping malformed lines."""
    events = []
    try:
        with open(STATS_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        return []
    except Exception:
        return []
    return events


def _parse_ts(event):
    try:
        return datetime.fromisoformat(event["ts"])
    except Exception:
        return None


def _load_hourly():
    """Read the hourly aggregate, defaulting to an empty state on a
    missing/corrupt file (never raises).
    """
    default = {"hourly_totals": {}, "last_compact_at": None}
    try:
        with open(HOURLY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return default
        data.setdefault("hourly_totals", {})
        data.setdefault("last_compact_at", None)
        return data
    except Exception:
        return default


def _save_hourly(data):
    """Atomically overwrite the hourly aggregate (write to a temp file, then
    os.replace) so a crash mid-write can't corrupt or truncate it -- unlike
    record_route_accepted's append, this rewrites the whole file.
    """
    temp_path = HOURLY_PATH.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(temp_path, HOURLY_PATH)


def compactar(retention_days=RAW_RETENTION_DAYS, now=None, force=False):
    """Fold accepted-route rows older than `retention_days` into the hourly
    aggregate (stats_hourly.json), then delete them from stats.jsonl.

    money_per_day()/trips_per_day() only ever look at the last 10 days, and
    best_hours() only needs a sum+count per hour, so nothing downstream loses
    accuracy -- this just stops the raw log from growing forever. Gated to
    run at most once per COMPACT_INTERVAL (unless force=True) since it's
    called from every record_route_accepted(), and the common case should be
    a cheap no-op.

    Returns True if stats.jsonl was actually rewritten, False otherwise
    (nothing old enough to compact, or skipped by the time gate).
    """
    now = now or datetime.now()
    hourly = _load_hourly()

    if not force:
        last_compact_at = _parse_ts({"ts": hourly["last_compact_at"]}) if hourly["last_compact_at"] else None
        if last_compact_at is not None and now - last_compact_at < COMPACT_INTERVAL:
            return False

    eventos = load_events()
    corte = now - timedelta(days=retention_days)

    recentes = []
    antigos = []
    for event in eventos:
        ts = _parse_ts(event)
        # Unparseable timestamps are kept rather than silently discarded --
        # compaction should never be the thing that loses data it can't
        # even classify.
        if ts is None or ts >= corte:
            recentes.append(event)
        else:
            antigos.append(event)

    if not antigos:
        hourly["last_compact_at"] = now.isoformat(timespec="seconds")
        _save_hourly(hourly)
        return False

    hourly_totals = hourly["hourly_totals"]
    for event in antigos:
        ts = _parse_ts(event)
        hora = str(ts.hour)
        soma, contagem = hourly_totals.get(hora, [0, 0])
        hourly_totals[hora] = [soma + event.get("ganho", 0), contagem + 1]

    temp_path = STATS_PATH.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        for event in recentes:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    os.replace(temp_path, STATS_PATH)

    hourly["last_compact_at"] = now.isoformat(timespec="seconds")
    _save_hourly(hourly)
    return True


def tem_dados():
    """True if there's anything to show on the stats page at all -- recent
    raw events OR long-term compacted history. A plain `not load_events()`
    check would be wrong once old data has been compacted away: the raw log
    can be empty while stats_hourly.json still holds real history.
    """
    if load_events():
        return True
    hourly_totals = _load_hourly()["hourly_totals"]
    return any(contagem for _soma, contagem in hourly_totals.values())


def reset_stats():
    """Delete all recorded stats (raw log + compacted hourly aggregate).
    Each file is removed independently so a missing file, or a failure
    removing one, never blocks the other.
    """
    for path in (STATS_PATH, HOURLY_PATH):
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass


def money_per_day(days=10, events=None, now=None):
    """[(date_label, total_ganho)] for the last `days` days, oldest first,
    zero-filled for days with no accepted routes.
    """
    events = load_events() if events is None else events
    now = now or datetime.now()

    ordered_days = [(now - timedelta(days=i)).date() for i in range(days - 1, -1, -1)]
    totals = {d: 0 for d in ordered_days}

    for event in events:
        ts = _parse_ts(event)
        if ts is None:
            continue
        d = ts.date()
        if d in totals:
            totals[d] += event.get("ganho", 0)

    return [(d.strftime("%d/%m"), totals[d]) for d in ordered_days]


def trips_per_day(days=10, events=None, now=None):
    """[(date_label, count)] for the last `days` days, oldest first,
    zero-filled for days with no accepted routes.
    """
    events = load_events() if events is None else events
    now = now or datetime.now()

    ordered_days = [(now - timedelta(days=i)).date() for i in range(days - 1, -1, -1)]
    counts = {d: 0 for d in ordered_days}

    for event in events:
        ts = _parse_ts(event)
        if ts is None:
            continue
        d = ts.date()
        if d in counts:
            counts[d] += 1

    return [(d.strftime("%d/%m"), counts[d]) for d in ordered_days]


def best_hours(top=5, events=None, incluir_compactado=None):
    """[(hour_label, avg_ganho, count)] for the `top` hours-of-day with the
    highest average accepted-route profit. Only hours with at least one
    accepted route are considered; sorted best-average first.

    incluir_compactado controls whether the long-term hourly aggregate
    produced by compactar() is folded in on top of `events`. It defaults to
    `events is None` -- i.e. the normal call (no `events=` argument) is
    compaction-aware and reflects all history ever recorded, while callers
    that pass `events` explicitly (tests, or a caller with its own pre-
    loaded list) get pure in-memory aggregation with no file access, exactly
    as before this parameter existed.
    """
    if incluir_compactado is None:
        incluir_compactado = events is None
    events = load_events() if events is None else events

    buckets = {}  # hour -> [sum_ganho, count]
    for event in events:
        ts = _parse_ts(event)
        if ts is None:
            continue
        hour = ts.hour
        soma, contagem = buckets.get(hour, (0, 0))
        buckets[hour] = (soma + event.get("ganho", 0), contagem + 1)

    if incluir_compactado:
        for hora_str, (soma_h, contagem_h) in _load_hourly()["hourly_totals"].items():
            hour = int(hora_str)
            soma, contagem = buckets.get(hour, (0, 0))
            buckets[hour] = (soma + soma_h, contagem + contagem_h)

    medias = [
        (hour, soma / contagem, contagem)
        for hour, (soma, contagem) in buckets.items()
        if contagem > 0
    ]
    medias.sort(key=lambda item: item[1], reverse=True)

    return [(f"{hour:02d}h", media, contagem) for hour, media, contagem in medias[:top]]
