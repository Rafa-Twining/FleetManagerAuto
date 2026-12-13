"""Testes da leitura e escolha de rotas (rotas.py + transport_bot).

Sem framework, como os restantes -- correr directamente:
    python tests/test_rotas.py
"""
import os
import pathlib
import sys

for _nome in ("UUID", "USERNAME", "PASSWORD"):
    os.environ[_nome] = "teste"

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import rotas
import run_headless
import transport_bot as tb


def card(km="0.80", ganho="900000", destino="Porto", passageiros="1000", id_cursa="2", dist="1500"):
    return (
        f'<div class="card" data-pret_pe_km="{km}" data-castig="{ganho}">'
        f'<i class="bi bi-signpost"></i> {destino} '
        f'<i class="bi bi-box2"></i> {passageiros} '
        f'<input type="hidden" name="id_cursa" value="{id_cursa}">'
        f'<input type="hidden" name="distanta" value="{dist}"></div>'
    )


def escolher(html):
    return tb._selecionar_melhor_opcao(html, 45, 0.7, 500000)


class Resposta:
    status_code = 200

    def __init__(self, text="", url="https://jogo/pagina.php"):
        self.text = text
        self.url = url


class SessaoFalsa:
    """Servidor minimo: lista de disponiveis, pagina de opcoes e confirmacao."""

    def __init__(self, avioes, opcoes, confirmar_remove=True):
        self.avioes = dict(avioes)
        self.opcoes = opcoes
        self.confirmar_remove = confirmar_remove
        self.confirmados = []
        self.paginas_de_rotas = 0

    def get(self, url, **_):
        if "gestioneaza" in url:
            if "page=1&" not in url:
                return Resposta()
            return Resposta("".join(
                f'<a href="preia-cursa-avioane.php?id_avioane={i}&oras={c}">x</a>'
                for i, c in self.avioes.items()
            ))
        self.paginas_de_rotas += 1
        cidade = url.split("oras=")[1].split("&")[0]
        return Resposta(self.opcoes[cidade])

    def post(self, url, files=None, **_):
        aviao = files["id_avioane"][1]
        self.confirmados.append((aviao, files["id_cursa"][1]))
        if len(self.confirmados) > 20:
            raise AssertionError("ciclo infinito")
        if self.confirmar_remove:
            self.avioes.pop(aviao)
        return Resposta()


def correr_avioes(sessao):
    linhas = []
    originais = tb.session, tb.time.sleep, tb.stats_store.record_route_accepted
    tb.session, tb.time.sleep = sessao, lambda *_: None
    tb.stats_store.record_route_accepted = lambda *_a, **_k: None
    try:
        resumo = tb.selecionar_melhor_rota_avioes(lambda m, *_: linhas.append(m), 45, 0.7, 500000)
    finally:
        tb.session, tb.time.sleep, tb.stats_store.record_route_accepted = originais
    return resumo, "\n".join(linhas)


# --- leitura dos cards -------------------------------------------------------

def test_passageiros_com_separador_ou_sufixo():
    for texto in ("1000", "1.000", "1,000", "1 000", "1 000", "1k", "1.0k"):
        melhor, _ = escolher(card(passageiros=texto))
        assert melhor and melhor["pass"] == 1000, texto


def test_texto_a_seguir_aos_passageiros_nao_e_sufixo():
    melhor, _ = escolher(card(passageiros="50 bilhetes"))
    assert melhor["pass"] == 50


def test_valores_decimais_nos_atributos():
    melhor, _ = escolher(card(ganho="900000.50", dist="1500.5"))
    assert melhor["ganho"] == 900000
    assert melhor["dist"] == "1500.5"


def test_lucro_com_separador_de_milhares():
    for texto in ("900000", "900.000", "900,000"):
        melhor, _ = escolher(card(ganho=texto))
        assert melhor and melhor["ganho"] == 900000, texto
    assert escolher(card(ganho="1.234.567"))[0]["ganho"] == 1234567


def test_nunca_mistura_dados_de_dois_cards():
    html = card(km="0.95", id_cursa="") + card(km="0.10", ganho="600000", id_cursa="3", dist="9")
    melhor, tinha_cards = escolher(html)
    assert melhor is None
    assert tinha_cards is True


# --- cards reais (capturados a 2026-12-13, sem dados da conta) ----------------

CARDS_REAIS = (pathlib.Path(__file__).parent / "fixtures" / "rotas_reais.html").read_text(encoding="utf-8")


def test_cards_reais_sao_todos_lidos():
    cards, ilegiveis = rotas.ler_cards(CARDS_REAIS)
    assert (len(cards), ilegiveis) == (5, 0)
    poitiers = next(c for c in cards if c["destino"].strip() == "Poitiers")
    assert (poitiers["p_km"], poitiers["pass"], poitiers["ganho"], poitiers["minutos"]) == (0.29, 50, 355087, 264)


def test_prefere_lucro_por_hora_a_preco_por_km():
    # Kaunas paga 0.92€/km mas so 189k/h; Sheffield paga 0.88€/km e 233k/h.
    assert escolher(CARDS_REAIS)[0]["destino"].strip() == "Sheffield"


def test_voo_que_chega_em_cima_da_hora_conta_o_ciclo_seguinte():
    assert rotas.lucro_por_hora({"ganho": 300, "minutos": 118}) == 100
    assert rotas.lucro_por_hora({"ganho": 300, "minutos": 100}) == 150


# --- ciclo de atribuicao -----------------------------------------------------

def test_atribui_e_resume():
    sessao = SessaoFalsa({"1": "Lisboa", "2": "Faro"}, {"Lisboa": card(), "Faro": card(km="0.10")})
    resumo, _ = correr_avioes(sessao)
    assert sessao.confirmados == [("1", "2")]
    assert (resumo.atribuidas, resumo.sem_rota, resumo.erro) == (1, 1, False)


def test_log_explica_porque_recusou():
    sessao = SessaoFalsa({"1": "Faro"}, {"Faro": card(ganho="400000")})
    _, log = correr_avioes(sessao)
    assert "0.80" in log and "lucro" in log.lower(), log


def test_card_ilegivel_e_assinalado():
    sessao = SessaoFalsa({"1": "Faro"}, {"Faro": card(id_cursa="")})
    resumo, log = correr_avioes(sessao)
    assert resumo.ilegiveis == 1
    assert "ilegiv" in log.lower()


def test_confirmacao_sem_efeito_nao_repete_para_sempre():
    sessao = SessaoFalsa({"1": "Lisboa"}, {"Lisboa": card()}, confirmar_remove=False)
    resumo, _ = correr_avioes(sessao)
    assert len(sessao.confirmados) == 1
    assert resumo.atribuidas == 0


def test_sessao_expirada_e_erro():
    class Expirada(SessaoFalsa):
        def get(self, url, **_):
            return Resposta(url="https://jogo/login.php")
    resumo, _ = correr_avioes(Expirada({}, {}))
    assert resumo.erro is True


def test_uma_leitura_por_cidade():
    sessao = SessaoFalsa({str(i): "Lisboa" if i % 2 else "Faro" for i in range(10)},
                         {"Lisboa": card(), "Faro": card(km="0.10")})
    resumo, _ = correr_avioes(sessao)
    assert sessao.paginas_de_rotas == 2
    assert (resumo.atribuidas, resumo.sem_rota) == (5, 5)


def test_volta_a_ler_a_cidade_apos_confirmacao_falhada():
    class Recusa(SessaoFalsa):
        def post(self, url, files=None, **_):
            self.confirmados.append(files["id_avioane"][1])
            return Resposta(url="https://jogo/login.php")
    sessao = Recusa({"1": "Lisboa", "2": "Lisboa"}, {"Lisboa": card()})
    resumo, _ = correr_avioes(sessao)
    assert sessao.paginas_de_rotas == 2
    assert resumo.atribuidas == 0


def test_pagina_de_opcoes_vazia_conta_como_sem_rota():
    resumo, _ = correr_avioes(SessaoFalsa({"1": "Faro"}, {"Faro": ""}))
    assert run_headless.resultado_falhou(resumo) is True


# --- login -------------------------------------------------------------------

class SessaoLogin:
    def __init__(self, cookie):
        self.cookies = tb.requests.cookies.RequestsCookieJar()
        self.cookie = cookie

    def get(self, url, **_):
        return Resposta('<input name="csrf_token" value="x">', url)

    def post(self, url, **_):
        if self.cookie:
            self.cookies.set("temkey1", self.cookie)
        return Resposta(url=url)


def fazer_login_com(cookie):
    linhas, original = [], tb.session
    tb.session = SessaoLogin(cookie)
    try:
        return tb.fazer_login(lambda m, *_: linhas.append(m)), " ".join(linhas)
    finally:
        tb.session = original


def test_login_recusado_nao_passa_por_sucesso():
    assert fazer_login_com(None)[0] is False


def test_login_nao_escreve_a_chave_no_log():
    ok, log = fazer_login_com("segredo123")
    assert ok is True and "segredo" not in log


# --- runner headless ---------------------------------------------------------

def test_headless_falha_quando_nenhum_veiculo_recebe_rota():
    R = tb.ResumoRotas
    assert run_headless.resultado_falhou(R(atribuidas=0, sem_rota=1000)) is True
    assert run_headless.resultado_falhou(R(atribuidas=5, sem_rota=995)) is False
    assert run_headless.resultado_falhou(R(atribuidas=0, sem_rota=0)) is False
    assert run_headless.resultado_falhou(R(atribuidas=5, erro=True)) is True
    assert run_headless.resultado_falhou(None) is False


def run_all():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    falhas = 0
    for test in tests:
        try:
            test()
            print(f"PASS {test.__name__}")
        except Exception as e:
            falhas += 1
            print(f"FAIL {test.__name__}: {type(e).__name__}: {str(e)[:150]}")
    print(f"\n{len(tests) - falhas}/{len(tests)} passed")
    return falhas == 0


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)
