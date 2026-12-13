"""Diagnostico so de leitura: porque e que os avioes nao recebem rotas?

Faz login, abre as paginas de rotas de alguns avioes disponiveis e mostra cada
rota ao lado dos limites configurados. Nao confirma rotas nem altera a frota.

Uso: python diagnostico.py
Pede o email, a password e o UUID no terminal; nada disso e gravado. As paginas
ficam em diagnostico_saida/ (ignorada pelo git), sem o UUID nem os tokens.
"""
import importlib.util
import os
import re
import sys
import time
from getpass import getpass
from pathlib import Path

import rotas
from route_config import route_params

PASTA = Path(__file__).resolve().parent / "diagnostico_saida"
MAX_PAGINAS = 10
MAX_CIDADES = 5
# Dois avioes por cidade: se virem as mesmas rotas, o bot pode pedir a pagina
# uma vez por cidade em vez de uma vez por aviao.
AVIOES_POR_CIDADE = 2


def pedir_credenciais():
    # USERNAME e sempre pedido: no Windows essa variavel ja existe e contem o
    # nome do utilizador do sistema, nao o email do jogo.
    os.environ["USERNAME"] = input("Email do jogo: ").strip()
    os.environ["PASSWORD"] = getpass("Password (nao aparece): ")
    os.environ["UUID"] = getpass("UUID (nao aparece): ").strip()


def pacotes_em_falta():
    return [p for p in ("requests", "bs4") if importlib.util.find_spec(p) is None]


def limpar(html, uuid):
    html = html.replace(uuid, "UUID") if uuid else html
    return re.sub(r"\b[0-9a-f]{16,}\b", "TOKEN", html)


def recolher_avioes(bot):
    """(campo_id, {cidade: [ids]}) dos avioes disponiveis."""
    por_cidade, campo = {}, "id_avioane"
    for pagina in range(1, MAX_PAGINAS + 1):
        res = bot.session.get(
            f"{bot.BASE_URL}/gestioneaza-avioane.php?page={pagina}&status=disponibil&uuid={bot.UUID_VAL}",
            headers=bot.HEADERS, timeout=15,
        )
        campo_pagina, disponiveis = bot._veiculos_disponiveis(bot._AVIOES, res.text)
        if not disponiveis:
            break
        campo = campo_pagina
        for aviao, cidade in disponiveis.items():
            por_cidade.setdefault(cidade, []).append(aviao)
        time.sleep(0.3)
    return campo, por_cidade


def mostrar_rotas(html, limites):
    cards, ilegiveis = rotas.ler_cards(html)
    for c in sorted(cards, key=lambda c: c["p_km"], reverse=True):
        motivos = rotas.motivos_recusa(c, limites)
        estado = "OK" if not motivos else "RECUSADA: " + ", ".join(motivos)
        print(f"    {c['p_km']:.2f} €/km | {c['pass']:>7} pass. | {c['ganho']:>10,} € | {estado}")
    if ilegiveis:
        print(f"    !! {ilegiveis} rotas que o bot nao conseguiu ler")
    if not cards and not ilegiveis:
        print("    (nenhuma rota na pagina)")
    return {c["id_cursa"] for c in cards}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    em_falta = pacotes_em_falta()
    if em_falta:
        print(f"Este Python ({sys.executable}) nao tem: {', '.join(em_falta)}")
        print("Corre com 'python diagnostico.py' em vez de 'py'.")
        return 1

    pedir_credenciais()
    import transport_bot as bot  # le as credenciais do ambiente ao importar

    if not bot.fazer_login(lambda m, *_: print(m)):
        print("Login falhou.")
        return 1

    limites = rotas.Limites(*route_params("planes"))
    print(f"\nLimites: {limites.passageiros} pass. | {limites.km} €/km | {limites.lucro:,} €")
    campo, por_cidade = recolher_avioes(bot)
    print(f"Avioes disponiveis lidos: {sum(map(len, por_cidade.values()))} em {len(por_cidade)} cidades")

    PASTA.mkdir(exist_ok=True)
    maiores = sorted(por_cidade.items(), key=lambda x: len(x[1]), reverse=True)[:MAX_CIDADES]
    for cidade, avioes in maiores:
        vistos = []
        for aviao in avioes[:AVIOES_POR_CIDADE]:
            res = bot.session.get(
                f"{bot.BASE_URL}/preia-cursa-avioane.php?{campo}={aviao}&oras={cidade}"
                f"&tip_marfa=persoane&uuid={bot.UUID_VAL}",
                headers=bot.HEADERS, timeout=15,
            )
            (PASTA / f"rotas_{aviao}.html").write_text(limpar(res.text, bot.UUID_VAL), encoding="utf-8")
            print(f"\n[{cidade}] aviao {aviao} ({len(avioes)} avioes nesta cidade)")
            vistos.append(mostrar_rotas(res.text, limites))
            time.sleep(0.3)
        if len(vistos) == AVIOES_POR_CIDADE:
            print(f"  -> mesmas rotas para os dois avioes: {'sim' if vistos[0] == vistos[1] else 'nao'}")

    print(f"\nPaginas guardadas em {PASTA.name}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
