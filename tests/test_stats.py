"""Regression tests for stats_store.py and transport_bot._selecionar_melhor_opcao.

No test framework is used (matches tests/test_parsing.py) -- run directly:
    python tests/test_stats.py
"""
import contextlib
import json
import pathlib
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import stats_store as ss
import transport_bot as tb


@contextlib.contextmanager
def diretorio_temporario():
    """Point stats_store at a fresh temp dir for the duration of a test,
    restoring the original paths afterward. Both STATS_PATH and HOURLY_PATH
    must be swapped together since compactar()/reset_stats() touch both.
    """
    original_stats = ss.STATS_PATH
    original_hourly = ss.HOURLY_PATH
    with tempfile.TemporaryDirectory() as tmp:
        ss.STATS_PATH = pathlib.Path(tmp) / "stats.jsonl"
        ss.HOURLY_PATH = pathlib.Path(tmp) / "stats_hourly.json"
        try:
            yield
        finally:
            ss.STATS_PATH = original_stats
            ss.HOURLY_PATH = original_hourly


def escrever_evento_bruto(vehicle, ganho, ts):
    """Append one event line directly to STATS_PATH, bypassing
    record_route_accepted()'s auto-compaction -- lets tests set up an exact
    "before compaction" state.
    """
    evento = {
        "ts": ts.isoformat(timespec="seconds"),
        "vehicle": vehicle,
        "p_km": 1.0,
        "ganho": ganho,
        "destino": "Teste",
        "evento": False,
    }
    with open(ss.STATS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False) + "\n")


def make_card(p_km, ganho, destino, passageiros, id_cursa, dist):
    """Build one synthetic route-option card matching the markup shape that
    transport_bot._PADRAO_CARD_ROTA expects (data-pret_pe_km/data-castig on
    the card container, bi-signpost destination, bi-box2 passenger count,
    hidden id_cursa/distanta inputs).
    """
    return (
        f'<div class="card" data-pret_pe_km="{p_km}" data-castig="{ganho}">'
        f'<i class="bi-signpost"></i> {destino} '
        f'<i class="bi-box2"></i> {passageiros} '
        f'<input type="hidden" name="id_cursa" value="{id_cursa}">'
        f'<input type="hidden" name="distanta" value="{dist}">'
        f'</div>'
    )


# --- _selecionar_melhor_opcao ------------------------------------------------

def test_sem_cards_retorna_none_e_tinha_cards_false():
    melhor, tinha_cards = tb._selecionar_melhor_opcao("<html>sem rotas</html>", 100, 0.5, 0)
    assert melhor is None
    assert tinha_cards is False


def test_cards_abaixo_do_minimo_retorna_none_mas_tinha_cards_true():
    html = make_card(0.10, 100, "Lisboa", 10, "1", "50")
    melhor, tinha_cards = tb._selecionar_melhor_opcao(html, min_passageiros=1000, min_lucro_km=0.5, min_lucro_rota=0)
    assert melhor is None
    assert tinha_cards is True


def test_escolhe_melhor_por_p_km_depois_ganho():
    html = (
        make_card(0.80, 1000, "Porto", 100, "1", "50")
        + make_card(1.50, 500, "Lisboa", 100, "2", "60")
        + make_card(1.50, 900, "Faro", 100, "3", "70")
    )
    melhor, tinha_cards = tb._selecionar_melhor_opcao(html, min_passageiros=50, min_lucro_km=0.5, min_lucro_rota=0)
    assert tinha_cards is True
    assert melhor["id_cursa"] == "3"  # ties on p_km (1.50) broken by higher ganho
    assert melhor["evento"] is False


def test_evento_aceite_abaixo_dos_minimos_e_prioritario():
    evento_html = make_card(0.01, 1, "Reykjavik 🎪 Festival", 1, "99", "10")
    normal_html = make_card(5.00, 999999, "Porto", 999999, "1", "50")
    melhor, tinha_cards = tb._selecionar_melhor_opcao(
        normal_html + evento_html, min_passageiros=1000, min_lucro_km=0.5, min_lucro_rota=0
    )
    assert tinha_cards is True
    assert melhor["id_cursa"] == "99"
    assert melhor["evento"] is True


def test_entre_eventos_escolhe_melhor_p_km():
    html = (
        make_card(0.50, 100, "Porto 🎪", 1, "1", "10")
        + make_card(0.90, 100, "Faro 🎪", 1, "2", "10")
    )
    melhor, tinha_cards = tb._selecionar_melhor_opcao(html, min_passageiros=1000, min_lucro_km=5, min_lucro_rota=0)
    assert melhor["id_cursa"] == "2"
    assert melhor["evento"] is True


# --- stats_store: record/load round trip -------------------------------------

def test_record_and_load_round_trip():
    with diretorio_temporario():
        ss.record_route_accepted("ships", 1.25, 5000, "Lisboa", False, ts=datetime(2026, 7, 20, 10, 15))
        ss.record_route_accepted("planes", 2.0, 8000, "Porto", True, ts=datetime(2026, 7, 20, 10, 45))
        events = ss.load_events()
        assert len(events) == 2
        assert events[0]["vehicle"] == "ships"
        assert events[0]["ganho"] == 5000
        assert events[0]["evento"] is False
        assert events[1]["evento"] is True


def test_load_events_skips_malformed_lines():
    with diretorio_temporario():
        ss.STATS_PATH.write_text(
            '{"ts": "2026-07-20T10:00:00", "vehicle": "ships", "ganho": 100}\n'
            "not json at all\n"
            '{"ts": "2026-07-20T11:00:00", "vehicle": "planes", "ganho": 200}\n',
            encoding="utf-8",
        )
        events = ss.load_events()
        assert len(events) == 2


def test_load_events_missing_file_returns_empty():
    with diretorio_temporario():
        ss.STATS_PATH = ss.STATS_PATH.parent / "does_not_exist.jsonl"
        assert ss.load_events() == []


# --- stats_store: compaction ---------------------------------------------------

def test_compactar_move_eventos_antigos_para_horario_e_apaga_do_raw():
    with diretorio_temporario():
        agora = datetime(2026, 7, 24, 12, 0, 0)
        antigo = agora - timedelta(days=40)
        recente = agora - timedelta(days=5)

        escrever_evento_bruto("ships", 1000, antigo.replace(hour=10))
        escrever_evento_bruto("planes", 2000, antigo.replace(hour=10))
        escrever_evento_bruto("ships", 500, recente)

        assert ss.compactar(retention_days=30, now=agora, force=True) is True

        restantes = ss.load_events()
        assert len(restantes) == 1
        assert restantes[0]["ganho"] == 500

        hourly = ss._load_hourly()
        assert hourly["hourly_totals"]["10"] == [3000, 2]


def test_compactar_sem_eventos_antigos_nao_reescreve():
    with diretorio_temporario():
        agora = datetime(2026, 7, 24, 12, 0, 0)
        escrever_evento_bruto("ships", 100, agora - timedelta(days=1))

        assert ss.compactar(retention_days=30, now=agora, force=True) is False
        assert len(ss.load_events()) == 1


def test_compactar_respeita_intervalo_a_menos_que_force():
    with diretorio_temporario():
        agora = datetime(2026, 7, 24, 12, 0, 0)
        escrever_evento_bruto("ships", 100, agora - timedelta(days=40))

        assert ss.compactar(retention_days=30, now=agora, force=True) is True
        assert len(ss.load_events()) == 0

        escrever_evento_bruto("planes", 200, agora - timedelta(days=41))
        # Within COMPACT_INTERVAL (1 day) of the last run: skipped even
        # though there IS an old event waiting to be folded in.
        assert ss.compactar(retention_days=30, now=agora + timedelta(hours=1)) is False
        assert len(ss.load_events()) == 1

        # Once the interval has elapsed, it runs normally again.
        assert ss.compactar(retention_days=30, now=agora + timedelta(days=2)) is True
        assert len(ss.load_events()) == 0


def test_best_hours_sem_events_arg_inclui_historico_compactado():
    with diretorio_temporario():
        agora = datetime(2026, 7, 24, 12, 0, 0)
        escrever_evento_bruto("ships", 9000, (agora - timedelta(days=40)).replace(hour=20))
        ss.compactar(retention_days=30, now=agora, force=True)
        assert ss.load_events() == []  # folded into the hourly aggregate, no longer raw

        ss.record_route_accepted("planes", 1.0, 100, "Recente", False, ts=agora - timedelta(hours=1))

        # events= passed explicitly: pure in-memory aggregation, no file access.
        puro = {h: media for h, media, _ in ss.best_hours(top=5, events=ss.load_events())}
        assert "20h" not in puro

        # No events=: folds in the compacted long-term aggregate too.
        completo = {h: media for h, media, _ in ss.best_hours(top=5)}
        assert completo.get("20h") == 9000


def test_reset_stats_apaga_ambos_os_ficheiros():
    with diretorio_temporario():
        ss.record_route_accepted("ships", 1.0, 100, "Teste", False)
        ss.compactar(force=True)
        assert ss.STATS_PATH.exists()

        ss.reset_stats()

        assert not ss.STATS_PATH.exists()
        assert not ss.HOURLY_PATH.exists()
        assert ss.load_events() == []


def test_tem_dados_cobre_raw_compactado_e_vazio():
    with diretorio_temporario():
        assert ss.tem_dados() is False

        agora = datetime(2026, 7, 24, 12, 0, 0)
        escrever_evento_bruto("ships", 100, agora - timedelta(days=40))
        assert ss.tem_dados() is True  # still raw

        ss.compactar(retention_days=30, now=agora, force=True)
        assert ss.load_events() == []
        assert ss.tem_dados() is True  # only in the compacted aggregate now

        ss.reset_stats()
        assert ss.tem_dados() is False


# --- stats_store: aggregation --------------------------------------------------

def test_money_per_day_sums_and_zero_fills():
    now = datetime(2026, 7, 24, 12, 0, 0)
    events = [
        {"ts": "2026-07-24T09:00:00", "ganho": 1000},
        {"ts": "2026-07-24T15:00:00", "ganho": 500},
        {"ts": "2026-07-23T09:00:00", "ganho": 200},
        {"ts": "2026-07-01T09:00:00", "ganho": 999999},  # outside the 10-day window
    ]
    result = ss.money_per_day(days=10, events=events, now=now)
    assert len(result) == 10
    assert result[0] == ("15/07", 0)  # oldest day in window, no events
    assert result[-2] == ("23/07", 200)
    assert result[-1] == ("24/07", 1500)


def test_trips_per_day_counts_and_zero_fills():
    now = datetime(2026, 7, 24, 12, 0, 0)
    events = [
        {"ts": "2026-07-24T09:00:00", "ganho": 1},
        {"ts": "2026-07-24T15:00:00", "ganho": 1},
        {"ts": "2026-07-23T09:00:00", "ganho": 1},
    ]
    result = ss.trips_per_day(days=10, events=events, now=now)
    assert len(result) == 10
    assert result[0] == ("15/07", 0)
    assert result[-2] == ("23/07", 1)
    assert result[-1] == ("24/07", 2)


def test_best_hours_averages_sorts_and_limits_to_top():
    events = [
        {"ts": "2026-07-20T10:15:00", "ganho": 1000},
        {"ts": "2026-07-21T10:45:00", "ganho": 3000},  # hour 10 avg = 2000 (n=2)
        {"ts": "2026-07-20T13:00:00", "ganho": 500},   # hour 13 avg = 500
        {"ts": "2026-07-20T20:00:00", "ganho": 9000},  # hour 20 avg = 9000 (best)
        {"ts": "2026-07-20T21:00:00", "ganho": 100},
        {"ts": "2026-07-20T22:00:00", "ganho": 100},
        {"ts": "2026-07-20T23:00:00", "ganho": 100},   # 6th bucket, drops out of top 5
    ]
    result = ss.best_hours(top=5, events=events)
    assert len(result) == 5
    assert result[0] == ("20h", 9000, 1)
    assert result[1][0] == "10h"
    assert abs(result[1][1] - 2000) < 1e-9
    assert result[1][2] == 2
    assert "23h" not in [r[0] for r in result]


def run_all():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    failures = 0
    for test in tests:
        try:
            test()
            print(f"PASS {test.__name__}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL {test.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    return failures == 0


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)
