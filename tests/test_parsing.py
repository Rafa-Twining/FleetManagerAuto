"""Regression tests for the HTML/number parsing in transport_bot.py.

No test framework is used (none is a project dependency) — run directly:
    python tests/test_parsing.py

tests/fixtures/Example.html is a real saved copy of gestioneaza-avioane.php,
captured 2026-07 and cross-checked against the live site: the fleet-summary
card matched the site (Aviões=1000, others=0), and the filter-toggle badge
(1000) matched what a live ?status= request returns for that filter.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import transport_bot as tb

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "Example.html"
FIXTURE_UPGRADE_LV1 = pathlib.Path(__file__).parent / "fixtures" / "2.html"
FIXTURE_UPGRADE_MAX = pathlib.Path(__file__).parent / "fixtures" / "7.html"


def test_parse_valor_suffixes():
    assert tb.parse_valor("2k") == 2000
    assert tb.parse_valor("1.5k") == 1500
    assert tb.parse_valor("65.1k") == 65100  # was 65099 before the round() fix
    assert tb.parse_valor("110.9m") == 110_900_000
    assert tb.parse_valor("1b") == 1_000_000_000  # previously unhandled -> crash


def test_parse_valor_locale_numbers():
    assert tb.parse_valor("1000") == 1000
    assert tb.parse_valor("1.234.567") == 1234567
    assert tb.parse_valor("1.234,56") == 1235  # rounds, doesn't truncate
    assert tb.parse_valor("45") == 45


def test_normalizar_strips_accents_and_format_chars():
    assert tb.normalizar("Veí\xadculos") == "veiculos"  # soft hyphen (U+00AD)
    assert tb.normalizar("Aviões") == "avioes"


def test_stat_boxes_survive_unrelated_billion_suffixed_box():
    html = FIXTURE.read_text(encoding="utf-8", errors="replace")
    valores = tb._parse_stat_boxes(html)
    # The page also has an "Exp: 1b" box in a sibling .card-bottom; parsing it
    # must not prevent the fleet totals below from being read.
    assert valores["veiculos"] == 0
    assert valores["comboios"] == 0
    assert valores["navios"] == 0
    assert valores["avioes"] == 1000


def test_filtro_badge_matches_live_confirmed_value():
    html = FIXTURE.read_text(encoding="utf-8", errors="replace")
    assert tb.extrair_contagem_filtro(html) == 1000


def test_extrair_saldo_reads_abbreviated_balance():
    html = FIXTURE_UPGRADE_LV1.read_text(encoding="utf-8", errors="replace")
    assert tb.extrair_saldo(html) == 19_700_000_000  # "19.7b €"


def test_extrair_preco_upgrade_reads_level_price():
    html = FIXTURE_UPGRADE_LV1.read_text(encoding="utf-8", errors="replace")
    assert tb.extrair_preco_upgrade(html) == 15_000_000


def test_pagina_avioes_maxima_detects_upgradeable_vs_maxed():
    html_upgradeable = FIXTURE_UPGRADE_LV1.read_text(encoding="utf-8", errors="replace")
    html_max = FIXTURE_UPGRADE_MAX.read_text(encoding="utf-8", errors="replace")
    assert tb._pagina_avioes_maxima(html_upgradeable) is False
    assert tb._pagina_avioes_maxima(html_max) is True
    assert tb.extrair_preco_upgrade(html_max) is None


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
