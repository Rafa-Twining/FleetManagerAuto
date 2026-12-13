"""Runner sem interface: RETOMAR GERAL -> DESCARREGAR GERAL -> ROTAS GERAIS.

Equivalente headless do run_general_action() de main.py, para o GitHub Actions
(.github/workflows/fleet-bot.yml) poder correr as tres accoes gerais sem GUI.

Nao importa main.py de proposito -- main.py importa flet, que o runner nao tem
nem precisa. So transport_bot (requests + bs4) e route_config sao usados.

Uso: python run_headless.py
Saida: 0 se tudo correu, 1 se o login falhou, alguma accao rebentou ou nenhum
veiculo disponivel recebeu rota.
"""
import sys
import time

import transport_bot
from route_config import route_params

# Pausa entre accoes, em linha com o pacing que o proprio motor ja usa entre
# pedidos (time.sleep(0.2-0.3)).
PAUSA_ENTRE_PASSOS = 1


def log(mensagem, nivel="info"):
    """Callback que o transport_bot espera.

    O motor chama tanto log_func("...") como log_func("...", "red"), por isso o
    segundo parametro tem de ser opcional. flush=True porque o GitHub Actions
    so mostra os logs a medida que saem se nao ficarem em buffer.
    """
    print(f"[{nivel}] {mensagem}", flush=True)


# Ordem pedida: para cada accao geral, primeiro navios e depois avioes -- tal
# como main.py itera order = ["ships", "planes"].
SEQUENCIA = [
    ("RETOMAR GERAL", [
        ("NAVIOS", lambda: transport_bot.retomar_rota_navios(log)),
        ("AVIOES", lambda: transport_bot.retomar_rota_avioes(log)),
    ]),
    ("DESCARREGAR GERAL", [
        ("NAVIOS", lambda: transport_bot.manutencao_total_navios(log)),
        ("AVIOES", lambda: transport_bot.manutencao_total_avioes(log)),
    ]),
    ("ROTAS GERAIS", [
        ("NAVIOS", lambda: transport_bot.selecionar_melhor_rota_elite(
            log, *route_params("ships")
        )),
        ("AVIOES", lambda: transport_bot.selecionar_melhor_rota_avioes(
            log, *route_params("planes")
        )),
    ]),
]


def resultado_falhou(resumo):
    """True se a accao correu mal sem levantar excepcao.

    Havia veiculos disponiveis e nenhum recebeu rota: durante duas
    semanas isso deu sempre verde, com a frota inteira parada.
    """
    if resumo is None:
        return False
    return resumo.erro or (resumo.sem_rota > 0 and resumo.atribuidas == 0)


def main():
    log("=== FLEET MANAGER (headless) ===")

    if not transport_bot.fazer_login(log):
        log("Login falhou. Nada a fazer.", "red")
        return 1

    houve_erro = False

    for nome_accao, veiculos in SEQUENCIA:
        log("")
        log(f"===== {nome_accao} =====")

        for nome_veiculo, executar in veiculos:
            # Verificacao entre veiculos, como em main.py. E necessaria aqui
            # porque cada funcao do motor faz abort_event.clear() como primeira
            # instrucao: um abort levantado durante os navios seria apagado
            # assim que os avioes arrancassem.
            if transport_bot.abort_event.is_set():
                log(f"{nome_accao} abortada.", "red")
                return 1

            log(f"--- {nome_accao} / {nome_veiculo} ---")
            try:
                if resultado_falhou(executar()):
                    houve_erro = True
                    log(f"{nome_accao} / {nome_veiculo}: nenhuma rota atribuida ou erro.", "red")
            except Exception as erro:
                # Uma accao falhada nao pode impedir as restantes de correr; o
                # job e que fica vermelho no fim.
                houve_erro = True
                log(f"Erro em {nome_accao} / {nome_veiculo}: {erro!r}", "red")

        time.sleep(PAUSA_ENTRE_PASSOS)

    log("")
    if houve_erro:
        log("Terminado com erros.", "red")
        return 1

    log("Terminado com sucesso.", "green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
