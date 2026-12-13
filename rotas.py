"""Leitura dos cards de rota (preia-cursa-*.php) e escolha da melhor.

Cada card e lido isoladamente. Antes, uma unica regex percorria a pagina toda:
quando um card nao encaixava, ela continuava pelo card seguinte e juntava o
preco de uma rota com o id_cursa de outra.

Sem rede nem UI -- so texto a entrada, dados a saida.
"""
import math
import re
from collections import Counter
from typing import NamedTuple, Optional

_INICIO_CARD = re.compile(r'<[^<>]*\bdata-pret_pe_km=')
_P_KM = re.compile(r'data-pret_pe_km="([\d.,]+)"')
_GANHO = re.compile(r'data-castig="([\d.,]+)"')
_DESTINO = re.compile(r'bi-signpost"></i>\s*([^<]+)')
# Numero tal como aparece no ecra: "1000", "1.000", "1 000" ou "1.2k". O sufixo
# so conta colado ao numero e sem letras a seguir ("50 bilhetes" sao 50).
_PASSAGEIROS = re.compile(
    r'bi-box2"></i>\s*(\d{1,3}(?:[.,\s]\d{3})+(?!\d)|\d+(?:[.,]\d+)?)([kKmM](?![^\W\d_]))?'
)
_ID_CURSA = re.compile(r'name="id_cursa"\s+value="(\d+)"')
_DISTANCIA = re.compile(r'name="distanta"\s+value="([\d.]+)"')

_DURACAO = re.compile(r'bi-alarm"></i>\s*([^<]+)')
_UNIDADES_MINUTOS = {"dia": 1440, "hora": 60, "minuto": 1}

# O bot corre de hora a hora, por isso um aviao que chega a meio da hora espera
# pela execucao seguinte. A margem cobre o tempo que a propria execucao demora.
CICLO_MINUTOS = 60
MARGEM_MINUTOS = 10

_AGRUPADO = re.compile(r'\d{1,3}(?:[.,\s]\d{3})+')
_MULTIPLICADOR = {"": 1, "k": 1_000, "m": 1_000_000}


class Limites(NamedTuple):
    passageiros: int
    km: float
    lucro: int


class Avaliacao(NamedTuple):
    melhor: Optional[dict]
    recusada: Optional[dict]   # a melhor das que falharam os limites
    motivos: tuple             # limites que a `recusada` falhou
    total_cards: int
    ilegiveis: int


def _ler_numero(numero, sufixo=None):
    """"1.000" e "1 000" sao mil; "900000.50" e "1.2" (k) sao decimais."""
    sufixo = (sufixo or "").lower()
    if not sufixo and _AGRUPADO.fullmatch(numero):
        return int(re.sub(r"\D", "", numero))
    return int(round(float(numero.replace(",", ".")) * _MULTIPLICADOR[sufixo], 6))


def _ler_minutos(bloco):
    """"4 horas, 24 minutos" -> 264; None se o card nao mostrar a duracao."""
    duracao = _DURACAO.search(bloco)
    partes = re.findall(r"(\d+)\s*(dia|hora|minuto)", duracao.group(1)) if duracao else []
    return sum(int(n) * _UNIDADES_MINUTOS[u] for n, u in partes) or None


def _ler_card(bloco):
    """Devolve o card como dict, ou None se lhe faltar algum campo."""
    campos = [p.search(bloco) for p in (_P_KM, _GANHO, _DESTINO, _PASSAGEIROS, _ID_CURSA, _DISTANCIA)]
    if not all(campos):
        return None
    p_km, ganho, destino, passageiros, id_cursa, dist = campos
    try:
        return {
            "p_km": float(p_km.group(1).replace(",", ".")),
            "ganho": _ler_numero(ganho.group(1)),
            "destino": destino.group(1),
            "pass": _ler_numero(*passageiros.groups()),
            "id_cursa": id_cursa.group(1),
            "dist": dist.group(1),
            "minutos": _ler_minutos(bloco),
            "evento": "🎪" in destino.group(1),
        }
    except ValueError:
        return None


def ler_cards(html):
    """(cards legiveis, numero de cards ilegiveis)."""
    inicios = [m.start() for m in _INICIO_CARD.finditer(html)]
    blocos = [html[a:b] for a, b in zip(inicios, inicios[1:] + [len(html)])]
    cards = [_ler_card(b) for b in blocos]
    return [c for c in cards if c], cards.count(None)


def motivos_recusa(card, limites):
    """Limites que o card nao cumpre. Eventos (🎪) sao sempre aceites."""
    if card["evento"]:
        return ()
    falhas = (
        ("passageiros", card["pass"] < limites.passageiros),
        ("€/km", card["p_km"] < limites.km),
        ("lucro", card["ganho"] < limites.lucro),
    )
    return tuple(nome for nome, falhou in falhas if falhou)


def lucro_por_hora(card):
    """Lucro por hora ate o bot voltar a poder usar o veiculo."""
    ciclos = math.ceil((card["minutos"] + MARGEM_MINUTOS) / CICLO_MINUTOS)
    return card["ganho"] * 60 / (ciclos * CICLO_MINUTOS)


def _ordenar(cards):
    """Eventos primeiro, depois lucro por hora; sem duracoes, maior €/km."""
    com_duracao = all(c["minutos"] for c in cards)
    return sorted(
        cards,
        key=lambda c: (c["evento"], lucro_por_hora(c) if com_duracao else 0, c["p_km"], c["ganho"]),
        reverse=True,
    )


def avaliar(html, limites):
    cards, ilegiveis = ler_cards(html)
    ordenados = _ordenar(cards)
    melhor = next((c for c in ordenados if not motivos_recusa(c, limites)), None)
    recusada = ordenados[0] if ordenados and not melhor else None
    return Avaliacao(
        melhor=melhor,
        recusada=recusada,
        motivos=motivos_recusa(recusada, limites) if recusada else (),
        total_cards=len(cards) + ilegiveis,
        ilegiveis=ilegiveis,
    )


def contar_motivos(avaliacoes):
    return Counter(m for a in avaliacoes for m in a.motivos)
