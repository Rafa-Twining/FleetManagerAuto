"""Configuracao das rotas (limites minimos) partilhada pela GUI e pelo modo headless.

Vivia dentro de main.py, mas main.py importa flet -- e o runner headless
(run_headless.py, usado pelo GitHub Actions) nao pode arrastar a GUI toda so
para saber que limites usar. Este modulo nao tem dependencias de UI.

selecionar_melhor_rota_elite/_avioes (transport_bot.py) recebem os limites como
parametros, nunca leem ficheiros: route_params() e a ponte entre o JSON gravado
e esses parametros.
"""
import json
from pathlib import Path


ROUTE_CONFIG_DEFAULTS = {
    "ships": {"passengers": "25000", "km": "0.75", "profit": "0"},
    "planes": {"passengers": "45", "km": "0.75", "profit": "0"},
}


def get_route_config_path():
    candidates = [
        Path.home() / ".transport_empire_manager" / "route_settings.json",
        Path.cwd() / "route_settings.json",
    ]
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            return path
        except Exception:
            continue
    return Path("route_settings.json")


ROUTE_CONFIG_PATH = get_route_config_path()

# Limites versionados no repositorio. Num runner de CI o ficheiro do utilizador
# nao existe, e sem isto o bot cairia nos ROUTE_CONFIG_DEFAULTS (lucro minimo 0)
# e aceitaria rotas muito piores do que as que a GUI aceita na maquina local.
REPO_DEFAULTS_PATH = Path(__file__).resolve().parent / "route_settings.default.json"


def _sobrepor(config, path):
    """Aplica sobre `config` os valores de `path`, se o ficheiro existir e for
    legivel. Um ficheiro em falta ou corrompido nunca e erro: fica o que ja la
    estava.
    """
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return config

    for vehicle, values in config.items():
        saved_values = saved.get(vehicle, {})
        for key in values:
            if key in saved_values:
                values[key] = str(saved_values[key])
    return config


def load_route_config():
    """Defaults do codigo -> defaults do repositorio -> ficheiro do utilizador.

    O ficheiro local e o ultimo a ser aplicado, por isso o que o utilizador
    grava na GUI continua a mandar sobre tudo o resto.
    """
    config = {
        vehicle: values.copy()
        for vehicle, values in ROUTE_CONFIG_DEFAULTS.items()
    }

    _sobrepor(config, REPO_DEFAULTS_PATH)
    _sobrepor(config, ROUTE_CONFIG_PATH)
    return config


def write_route_config(config):
    ROUTE_CONFIG_PATH.write_text(
        json.dumps(config, indent=2),
        encoding="utf-8",
    )


def route_params(vehicle_key):
    """(min_passageiros, min_lucro_km, min_lucro_rota) ja tipados, prontos a
    passar a selecionar_melhor_rota_elite/_avioes.

    Mesma coercao e mesmos fallbacks de get_route_settings() em main.py -- a
    diferenca e a origem dos valores: aqui o ficheiro, la os TextField da GUI.
    Num runner de CI o ficheiro nao existe, load_route_config() devolve os
    defaults, e e isso mesmo que se pretende.
    """
    values = load_route_config()[vehicle_key]
    try:
        return (
            int(float(str(values["passengers"]).replace(",", "."))),
            float(str(values["km"]).replace(",", ".")),
            int(float(str(values["profit"]).replace(",", "."))),
        )
    except Exception:
        if vehicle_key == "ships":
            return 25000, 0.75, 0
        return 45, 0.75, 0
