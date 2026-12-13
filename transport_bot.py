import requests
import re
import os
import threading
import urllib.parse
import time
import unicodedata
from typing import NamedTuple

from bs4 import BeautifulSoup

import rotas
import stats_store

uuid = os.environ["UUID"]
username = os.environ["USERNAME"]
password = os.environ["PASSWORD"]

# === CONFIGURAÃ‡ÃƒO (Copia do teu Ãºltimo CURL) ===
COOKIES_STR = (
    "PHPSESSID={resultado}; "
    "uuid={uuid}; "
    "webview_language=PT; ultima_pagina_vehicule=3"
)
UUID_VAL = uuid
BASE_URL = "https://transportempiremanager.com/app-android-1"

HEADERS= {
    "User-Agent": "tem-android-15",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pt-PT,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://transportempiremanager.com",
    "Upgrade-Insecure-Requests": "1"
}
abort_event = threading.Event()
session = requests.Session()

get_total_vehicles = 0
get_total_trains = 0
get_total_ships = 0
get_total_planes = 0
get_total_ongoing = 0
get_total_arrived = 0
get_total_available = 0
get_total_stopped = 0
lucro_descarregado_total = 0

def normalizar(texto):
    """Lowercase + strip accents/diacritics and collapse whitespace.

    Used to match labels robustly despite encoding artifacts such as the soft
    hyphen in "Veí­culos" or the tilde in "Aviões".
    """
    texto = unicodedata.normalize("NFKD", texto or "")
    # Drop combining marks (accents) AND format/control chars such as the soft
    # hyphen (U+00AD) the site embeds inside "Veí\xadculos".
    texto = "".join(
        ch for ch in texto
        if not unicodedata.combining(ch) and unicodedata.category(ch)[0] != "C"
    )
    return re.sub(r"\s+", " ", texto).strip().lower()

def extrair_valor_lucro(html):
    soup = BeautifulSoup(html, "html.parser")
    texto = soup.get_text(" ", strip=True)
    padroes_contexto = [
        r"(?:castig|lucro|ganho|profit|incasat|primit)[^\d]{0,40}([\d.,]+)\s*(?:\u20ac|EUR)",
        r"([\d.,]+)\s*(?:\u20ac|EUR)[^\w]{0,20}(?:castig|lucro|ganho|profit|incasat|primit)",
    ]

    for padrao in padroes_contexto:
        match = re.search(padrao, texto, re.IGNORECASE)
        if match:
            return parse_valor(match.group(1))

    valores = re.findall(r"([\d.,]+)\s*(?:\u20ac|EUR)", texto, re.IGNORECASE)
    if valores:
        return parse_valor(valores[0])
    return 0

def formatar_euros(valor):
    return f"{int(valor):,}".replace(",", ".") + " €"

def extrair_lucros_potenciais(html, id_names):
    lucros = {}
    forms = re.findall(r"<form.*?</form>", html, re.DOTALL)
    for form in forms:
        item_id = None
        for id_name in id_names:
            match_id = re.search(rf'name="{id_name}" value="(\d+)"', form)
            if match_id:
                item_id = match_id.group(1)
                break

        if not item_id:
            continue

        match_lucro = re.search(
            r"Potencial\s+de\s+Lucro:\s*([\d.,\s]+)\s*(?:\u20ac|EUR)",
            form,
            re.IGNORECASE,
        )
        if match_lucro:
            lucros[item_id] = parse_valor(match_lucro.group(1))

    if lucros:
        return lucros

    blocos = re.split(r"<form", html, flags=re.IGNORECASE)
    for bloco in blocos:
        item_id = None
        for id_name in id_names:
            match_id = re.search(rf"{id_name}=(\d+)", bloco)
            if match_id:
                item_id = match_id.group(1)
                break

        match_lucro = re.search(
            r"Potencial\s+de\s+Lucro:\s*([\d.,\s]+)\s*(?:\u20ac|EUR)",
            bloco,
            re.IGNORECASE,
        )
        if item_id and match_lucro:
            lucros[item_id] = parse_valor(match_lucro.group(1))

    return lucros

def fazer_login(log_func):
    global lucro_descarregado_total
    url_login = f"{BASE_URL}/login.php"
    url_home = f"{BASE_URL}/home13.php"
    
    try:
        log_func("A configurar identidade (UUID)...")
        session.cookies.clear()
        
        # InjeÃ§ã dos cookies que descobriste na consola
        dominio = "transportempiremanager.com"
        session.cookies.set("uuid", UUID_VAL, domain=dominio)
        session.cookies.set("webview_language", "PT", domain=dominio)
        
        # 1. Pegar o Token
        res_get = session.get(url_login, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(res_get.text, 'html.parser')
        token_val = soup.find("input", {"name": "csrf_token"}).get("value")
        
        # 2. Login
        email_enc = urllib.parse.quote(username)
        pass_enc = urllib.parse.quote(password)
        payload = f"csrf_token={token_val}&email={email_enc}&password={pass_enc}&login=Autenticação"

        log_func("A submeter credenciais...")
        # Headers especÃ­ficos para o POST de login
        login_headers = HEADERS.copy()
        login_headers["Content-Type"] = "application/x-www-form-urlencoded"
        login_headers["Referer"] = url_login
        
        session.post(url_login, data=payload, headers=login_headers, timeout=15)
        
        # 3. Validar na Home
        res_home = session.get(url_home, headers=HEADERS, timeout=10)
        
        # Sem sessao, o jogo devolve home13.php em branco no mesmo URL, por isso
        # o URL nao prova nada: o cookie temkey1 so existe depois do login.
        # O valor nunca vai para o log -- os logs do Actions sao publicos.
        if session.cookies.get("temkey1") and "login.php" not in res_home.url:
            lucro_descarregado_total = 0
            log_func("SUCESSO! Sessao iniciada.", "green")
            return True
        else:
            log_func("[X] Falha no login.", "red")
            return False
    except Exception as e:
        log_func(f"Erro no processo: {e}")
        return False
    
def limpar_ecra(log_func):
    os.system('cls' if os.name == 'nt' else 'clear')

def manutencao_total_navios(log_func, progress_func=None):
    global lucro_descarregado_total
    abort_event.clear()
    lucro_total = 0
    # Vehicles already processed this run. The "ajuns" page is re-fetched every
    # iteration and a vehicle can linger in it (e.g. a slow status transition
    # after unload), so without this the same profit would be added again on
    # the next iteration -- this is what made "Lucro acumulado" overcount.
    ids_processados = set()

    url_ajuns = f"{BASE_URL}/gestioneaza-nave.php?uuid={UUID_VAL}&status=ajuns"

    try:
        while True:
            if abort_event.is_set():
                log_func("!!! OPERAÇÃO ABORTADA PELO UTILIZADOR !!!", "red")
                return

            res = session.get(url_ajuns, headers=HEADERS, timeout=15)

            if "login.php" in res.url:
                # Sem input() aqui: nao ha consola. Na GUI bloquearia a thread
                # do run_thread para sempre, e no GitHub Actions o stdin esta
                # fechado (EOFError mataria o job). O break ja sai correctamente.
                log_func("[-] Sessão expirada. Atualiza os cookies.","white")
                break

            # Encontrar IDs de naves que chegaram
            id_descarregar = re.findall(r'id_nave=(\d+)', res.text)
            lucros_potenciais = extrair_lucros_potenciais(res.text, ["id_nave"])

            ids_unicos = [nid for nid in dict.fromkeys(id_descarregar) if nid not in ids_processados]

            if not ids_unicos:
                log_func("[i] Tudo descarregado","white")
                break

            if progress_func:
                progress_func(0, len(ids_unicos), "Navios para descarregar")

            for index, nid in enumerate(ids_unicos, start=1):
                if abort_event.is_set(): return
                ids_processados.add(nid)
                log_func(f"\n[>] Navio {nid}:","white")

                # 1. ABASTECER (GET)
                url_abastece = f"{BASE_URL}/alimenteaza-nave.php?id_nave={nid}&uuid={UUID_VAL}"
                try:
                    r_ali = session.get(url_abastece, headers=HEADERS, timeout=10)
                    if r_ali.status_code == 200:
                        log_func(f"    [⛽] Abastecido","white")
                except: log_func(f"    [⛽] Abastecimento: ERRO","white")
                
                time.sleep(0.2)

                # 2. REPARAR (POST)
                url_repara = f"{BASE_URL}/repara-nave.php?uuid={UUID_VAL}"
                form_data = {'id_nave': (None, str(nid))}
                try:
                    r_rep = session.post(url_repara, headers=HEADERS, files=form_data, timeout=10)
                    if r_rep.status_code == 200:
                        log_func(f"    [🔧] Reparado","white")
                except: log_func(f"    [🔧] Reparação: ERRO","white")

                time.sleep(0.2)

                # 3. DESCARREGAR (GET)
                url_desc = f"{BASE_URL}/descarca-marfa-nave.php?id_nave={nid}&uuid={UUID_VAL}"
                try:
                    r_desc = session.get(url_desc, headers=HEADERS, timeout=10)
                    if r_desc.status_code == 200:
                        lucro = lucros_potenciais.get(nid, 0)
                        lucro_total += lucro
                        lucro_descarregado_total += lucro
                        log_func(f"    [🛳️] Descarregado","white")
                except: log_func(f"    [🛳️] Descarregar: ERRO","white")

                if progress_func:
                    progress_func(index, len(ids_unicos), f"Navio {nid} descarregado")
                time.sleep(0.2)

    finally:
        log_func(f"Lucro desta descarga: {formatar_euros(lucro_total)}", "warning")
        log_func(f"Lucro acumulado: {formatar_euros(lucro_descarregado_total)}", "warning")

def manutencao_total_avioes(log_func, progress_func=None):
    global lucro_descarregado_total
    abort_event.clear()
    lucro_total = 0
    # See manutencao_total_navios: without this, a plane lingering in "ajuns"
    # across iterations would have its profit added again on every refetch.
    ids_processados = set()

    url_ajuns = f"{BASE_URL}/gestioneaza-avioane.php?uuid={UUID_VAL}&status=ajuns"

    try:
        while True:
            if abort_event.is_set():
                log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
                return

            res = session.get(url_ajuns, headers=HEADERS, timeout=15)

            if "login.php" in res.url:
                log_func("[-] Sessao expirada. Atualiza os cookies.", "white")
                break

            id_descarregar = re.findall(r'id_avioane=(\d+)', res.text)
            if not id_descarregar:
                id_descarregar = re.findall(r'id_avion=(\d+)', res.text)
            lucros_potenciais = extrair_lucros_potenciais(res.text, ["id_avioane", "id_avion"])

            ids_unicos = [aid for aid in dict.fromkeys(id_descarregar) if aid not in ids_processados]

            if not ids_unicos:
                log_func("[i] Tudo descarregado", "white")
                break

            if progress_func:
                progress_func(0, len(ids_unicos), "Avioes para descarregar")

            for index, aid in enumerate(ids_unicos, start=1):
                if abort_event.is_set():
                    return

                ids_processados.add(aid)
                log_func(f"\n[>] Aviao {aid}:", "white")

                url_abastece = f"{BASE_URL}/alimenteaza-avioane.php?id_avioane={aid}&uuid={UUID_VAL}"
                try:
                    r_ali = session.get(url_abastece, headers=HEADERS, timeout=10)
                    if r_ali.status_code == 200:
                        log_func("    [⛽] Abastecido", "white")
                except Exception:
                    log_func("    [⛽] Abastecimento: ERRO", "red")

                time.sleep(0.2)

                url_repara = f"{BASE_URL}/repara-avioane.php?uuid={UUID_VAL}"
                form_data = {"id_avioane": (None, str(aid))}
                try:
                    r_rep = session.post(url_repara, headers=HEADERS, files=form_data, timeout=10)
                    if r_rep.status_code == 200:
                        log_func("    [🔧] Reparado", "white")
                except Exception:
                    log_func("    [🔧] Reparação: ERRO", "red")

                time.sleep(0.2)

                url_desc = f"{BASE_URL}/descarca-marfa-avioane.php?id_avioane={aid}&uuid={UUID_VAL}"
                try:
                    r_desc = session.get(url_desc, headers=HEADERS, timeout=10)
                    if r_desc.status_code == 200:
                        lucro = lucros_potenciais.get(aid, 0)
                        lucro_total += lucro
                        lucro_descarregado_total += lucro
                        log_func("    [✈️] Descarregado", "white")
                except Exception:
                    log_func("    [✈️] Descarregar: ERRO", "red")

                if progress_func:
                    progress_func(index, len(ids_unicos), f"Aviao {aid} descarregado")
                time.sleep(0.2)
    finally:
        log_func(f"Lucro desta descarga: {formatar_euros(lucro_total)}", "warning")
        log_func(f"Lucro acumulado: {formatar_euros(lucro_descarregado_total)}", "warning")

def retomar_rota_navios(log_func, progress_func=None):
    abort_event.clear()
    
    ids_processados = set()
    pagina_atual = 1
    trabalho_realizado = False
    progresso_atual = 0
    progresso_total = 0
    
    try:
        while True:   
            if abort_event.is_set():
                log_func("!!! OPERAÇÃO ABORTADA PELO UTILIZADOR !!!", "red")
                return    
             
            url_oprit = f"{BASE_URL}/gestioneaza-nave.php?page={pagina_atual}&status=oprit&uuid={UUID_VAL}"
            
            res = session.get(url_oprit, headers=HEADERS, timeout=15)
            
            if "login.php" in res.url:
                log_func("[-] Sessão expirada. A voltar ao menu...","white")
                return

            # Extrair blocos de cada navio
            blocos = re.findall(r'<form.*?</form>', res.text, re.DOTALL)
            
            # 1. Se a página nã existe ou estÃ¡ vazia, o trabalho acabou
            if not blocos:
                break # Sai do while True e vai para o final da função

            encontrou_botao_nesta_pagina = False

            for bloco in blocos:
                if abort_event.is_set(): return
                match_id = re.search(r'name="id_nave" value="(\d+)"', bloco)
                if not match_id: continue
                
                id_nave = match_id.group(1)

                # Ignora se jÃ¡ tentÃ¡mos este ID nesta execuÃ§ã
                if id_nave in ids_processados:
                    continue

                # Verifica se o botã "Retomar" existe (pela URL do script)
                if "reia_cursa-nave.php" in bloco:
                    encontrou_botao_nesta_pagina = True
                    trabalho_realizado = True
                    progresso_total += 1
                    if progress_func:
                        progress_func(progresso_atual, progresso_total, "Navios para retomar")
                    
                    url_post = f"{BASE_URL}/reia_cursa-nave.php?uuid={UUID_VAL}"
                    form_data = {'id_nave': (None, str(id_nave))}
                    
                    try:
                        r_post = session.post(url_post, headers=HEADERS, files=form_data, timeout=10)
                        if r_post.status_code == 200:
                            log_func(f"[🛳️] Navio {id_nave} em curso...","white")
                            progresso_atual += 1
                            if progress_func:
                                progress_func(progresso_atual, progresso_total, f"Navio {id_nave} retomado")
                        
                        ids_processados.add(id_nave)
                        time.sleep(0.2) # Delay para estabilidade
                    except:
                        log_func(f"    [X] Erro ao conectar com navio {id_nave}.","red")
                else:
                    # Se nã tem botã, apenas marca como lido para nã repetir logs
                    ids_processados.add(id_nave)

            # 2. LÃ³gica de NavegaÃ§ã entre Páginas
            if not encontrou_botao_nesta_pagina:
                # Se varremos os 20 navios da página e NENHUM tinha botã, 
                # passamos para a página seguinte para continuar a busca.
                pagina_atual += 1
                
                # SeguranÃ§a para nã ficar em loop infinito se o site for muito grande
                if pagina_atual > 50:
                    log_func("[!] Limite de 50 páginas atingido.","white")
                    break
            else:
                # Se encontramos e clicÃ¡mos em botÃµes, os navios das páginas seguintes 
                # "subiram" de posiÃ§ã. Refrescamos a mesma página para apanhar os novos.
                time.sleep(0.2)

        # FinalizaÃ§ã
        if trabalho_realizado:
            log_func("\nTodos os Navios estã em curso","white")
        else:
            log_func("\n[i] Nenhum navio disponível no momento.","white")

    except Exception as e:
        log_func(f"\n[X] Erro inesperado: {e}","red")

def retomar_rota_avioes(log_func, progress_func=None):
    abort_event.clear()

    ids_processados = set()
    pagina_atual = 1
    trabalho_realizado = False
    progresso_atual = 0
    progresso_total = 0

    try:
        while True:
            if abort_event.is_set():
                log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
                return

            url_oprit = f"{BASE_URL}/gestioneaza-avioane.php?page={pagina_atual}&status=oprit&uuid={UUID_VAL}"

            res = session.get(url_oprit, headers=HEADERS, timeout=15)

            if "login.php" in res.url:
                log_func("[-] Sessao expirada. A voltar ao menu...", "red")
                return

            soup = BeautifulSoup(res.text, "html.parser")
            forms = soup.find_all("form")

            if not forms:
                break

            encontrou_botao_nesta_pagina = False

            for form in forms:
                if abort_event.is_set():
                    return

                form_html = str(form)
                id_input = form.find("input", {"name": "id_avioane"})
                if not id_input:
                    id_input = form.find("input", {"name": "id_avion"})
                if not id_input:
                    continue

                id_aviao = id_input.get("value")
                id_name = id_input.get("name")
                if not id_aviao or id_aviao in ids_processados:
                    continue

                action = form.get("action") or ""
                if "reia_cursa" in action or "reia_cursa" in form_html:
                    encontrou_botao_nesta_pagina = True
                    trabalho_realizado = True
                    progresso_total += 1
                    if progress_func:
                        progress_func(progresso_atual, progresso_total, "Avioes para retomar")

                    if action:
                        url_post = urllib.parse.urljoin(BASE_URL + "/", action)
                        if "uuid=" not in url_post:
                            separador = "&" if "?" in url_post else "?"
                            url_post = f"{url_post}{separador}uuid={UUID_VAL}"
                    else:
                        url_post = f"{BASE_URL}/reia_cursa-avioane.php?uuid={UUID_VAL}"

                    form_data = {id_name: (None, str(id_aviao))}

                    try:
                        r_post = session.post(url_post, headers=HEADERS, files=form_data, timeout=10)
                        if r_post.status_code == 200 and "login.php" not in r_post.url:
                            log_func(f"[✈️] Avião {id_aviao} em curso...", "white")
                            progresso_atual += 1
                            if progress_func:
                                progress_func(progresso_atual, progresso_total, f"Aviao {id_aviao} retomado")
                        else:
                            log_func(f"    [X] Falha ao retomar avião {id_aviao}. HTTP {r_post.status_code}", "red")

                        ids_processados.add(id_aviao)
                        time.sleep(0.2)
                    except Exception as e:
                        log_func(f"    [X] Erro ao conectar com avião {id_aviao}: {e}", "red")
                else:
                    ids_processados.add(id_aviao)

            if not encontrou_botao_nesta_pagina:
                pagina_atual += 1

                if pagina_atual > 50:
                    log_func("[!] Limite de 50 paginas atingido.", "white")
                    break
            else:
                time.sleep(0.2)

        if trabalho_realizado:
            log_func("\nTodos os Avioes estao em curso", "green")
        else:
            log_func("\n[i] Nenhum aviao disponivel no momento.", "white")

    except Exception as e:
        log_func(f"\n[X] Erro inesperado: {e}", "red")

def _selecionar_melhor_opcao(html, min_passageiros, min_lucro_km, min_lucro_rota):
    """(melhor, tinha_cards) -- atalho sobre rotas.avaliar()."""
    avaliacao = rotas.avaliar(html, rotas.Limites(min_passageiros, min_lucro_km, min_lucro_rota))
    return avaliacao.melhor, avaliacao.total_cards > 0


MAX_PAGINAS = 50
# Veiculos servidos por cada leitura das rotas de uma cidade antes de a repetir.
MAX_USOS_CIDADE = 25
PAUSA_PEDIDOS = 0.3


class ResumoRotas(NamedTuple):
    """Resultado de uma passagem de atribuicao de rotas."""
    atribuidas: int = 0
    sem_rota: int = 0    # recusadas, pagina vazia ou confirmacao falhada
    ilegiveis: int = 0   # veiculos cuja pagina tinha cards impossiveis de ler
    erro: bool = False


class _TipoVeiculo(NamedTuple):
    chave: str
    nome: str
    emoji: str
    plural: str
    recurso: str         # sufixo dos endpoints: gestioneaza-<recurso>.php
    campos_id: tuple     # nomes possiveis do campo de id, por ordem
    rotas_por_cidade: bool  # todos os veiculos de uma cidade veem as mesmas rotas


_NAVIOS = _TipoVeiculo("ships", "Navio", "🛳️", "navios", "nave", ("id_nave",), False)
_AVIOES = _TipoVeiculo("planes", "Aviao", "✈️", "avioes", "avioane", ("id_avioane", "id_avion"), True)


def _veiculos_disponiveis(tipo, html):
    """(campo_id, {id: cidade}) dos veiculos com link para escolher rota."""
    for campo in tipo.campos_id:
        encontrados = re.findall(
            rf'preia-cursa-{tipo.recurso}\.php\?{campo}=(\d+)&(?:amp;)?oras=([^&"\'\s]+)', html
        )
        if encontrados:
            return campo, dict(encontrados)
    return tipo.campos_id[0], {}


def _confirmar_rota(tipo, campo_id, vid, rota):
    resposta = session.post(
        f"{BASE_URL}/confirma-cursa-{tipo.recurso}.php?uuid={UUID_VAL}",
        headers=HEADERS,
        files={
            campo_id: (None, str(vid)),
            "id_cursa": (None, rota["id_cursa"]),
            "distanta": (None, rota["dist"]),
            "pret_pe_km": (None, str(rota["p_km"])),
            "castig_potential": (None, str(rota["ganho"])),
        },
        timeout=10,
    )
    return resposta.status_code == 200 and "login.php" not in resposta.url


def _descrever_rota(rota):
    return f"{rota['p_km']:.2f}€/km | {rota['pass']} pass. | {formatar_euros(rota['ganho'])}"


class _RotasPorCidade:
    """Le a pagina de rotas uma vez por cidade em vez de uma vez por aviao.

    Verificado em paginas reais (2026-12-13): avioes na mesma cidade recebem
    exactamente as mesmas rotas, com os mesmos id_cursa. Assume capacidades
    iguais: os 10 avioes vistos tinham todos 50 lugares. Para os
    navios nao foi verificado, por isso continuam a ler uma pagina cada um.
    """

    def __init__(self, tipo, limites, log_func):
        self._tipo = tipo
        self._limites = limites
        self._log = log_func
        self._lidas = {}   # cidade -> (avaliacao, usos)

    def obter(self, campo_id, vid, cidade):
        avaliacao, usos = self._lidas.get(cidade, (None, MAX_USOS_CIDADE))
        if usos >= MAX_USOS_CIDADE or not self._tipo.rotas_por_cidade:
            avaliacao, usos = self._ler(campo_id, vid, cidade), 0
        self._lidas[cidade] = (avaliacao, usos + 1)
        return avaliacao

    def esquecer(self, cidade=None):
        if cidade is None:
            self._lidas = {}
        else:
            self._lidas.pop(cidade, None)

    def _ler(self, campo_id, vid, cidade):
        res = session.get(
            f"{BASE_URL}/preia-cursa-{self._tipo.recurso}.php?"
            f"{campo_id}={vid}&oras={cidade}&tip_marfa=persoane&uuid={UUID_VAL}",
            headers=HEADERS,
            timeout=15,
        )
        time.sleep(PAUSA_PEDIDOS)
        avaliacao = rotas.avaliar(res.text, self._limites)
        local = urllib.parse.unquote_plus(cidade)
        if avaliacao.recusada:
            self._log(
                f"[{self._tipo.emoji}] {local}: Recusada {_descrever_rota(avaliacao.recusada)}"
                f" -> abaixo do minimo: {', '.join(avaliacao.motivos)}",
                "white",
            )
        elif avaliacao.ilegiveis and not avaliacao.melhor:
            self._log(f"[X] {local}: {avaliacao.ilegiveis} rotas ilegiveis (o site mudou?)", "red")
        return avaliacao


def _atribuir_rota(tipo, campo_id, vid, rota, log_func):
    rotulo = f"{tipo.nome}: {str(vid):<8}"
    if not _confirmar_rota(tipo, campo_id, vid, rota):
        log_func(f"    [X] Falha ao confirmar rota: {rotulo}", "red")
        return False

    log_func(
        f"[{'🎪' if rota['evento'] else tipo.emoji}] {rotulo} | "
        f"{rota['p_km']:.2f} €/km | Lucro: {formatar_euros(rota['ganho'])}"
        + (" | EVENTO" if rota["evento"] else ""),
        "white",
    )
    stats_store.record_route_accepted(
        tipo.chave, rota["p_km"], rota["ganho"], rota["destino"].replace("+", " "), rota["evento"]
    )
    return True


def _resumir_rotas(tipo, avaliacoes, atribuidas, erro, log_func):
    resumo = ResumoRotas(
        atribuidas=atribuidas,
        sem_rota=len(avaliacoes) - atribuidas,
        ilegiveis=sum(1 for a in avaliacoes if a.ilegiveis),
        erro=erro,
    )
    log_func(
        f"\n[i] RESUMO {tipo.plural}: {resumo.atribuidas} atribuidas | {resumo.sem_rota} sem rota"
        f" | {resumo.ilegiveis} com rotas ilegiveis",
        "white",
    )
    com_rota = [a for a in avaliacoes if a.recusada]
    if com_rota:
        motivos = rotas.contar_motivos(com_rota).most_common()
        melhor = max((a.recusada for a in com_rota), key=lambda r: r["p_km"])
        log_func("    Motivos: " + ", ".join(f"{m} ({n})" for m, n in motivos), "warning")
        log_func(f"    Melhor recusada: {_descrever_rota(melhor)}", "warning")
    return resumo


def _selecionar_rotas(tipo, log_func, limites, progress_func=None):
    abort_event.clear()
    log_func(
        f"REQUISITOS [{tipo.emoji}]: Min {limites.passageiros} Pass. | "
        f"Min {limites.km:.2f}€/km | Min lucro {formatar_euros(limites.lucro)}",
        "white",
    )
    pagina = 1
    erro = False
    # Cada veiculo e tratado uma so vez por passagem, mesmo que o jogo responda
    # 200 e o deixe na lista -- senao a mesma pagina repetia-se para sempre.
    tratados = set()
    atribuidos = set()
    avaliacoes = []
    cidades = _RotasPorCidade(tipo, limites, log_func)

    try:
        while pagina <= MAX_PAGINAS:
            res = session.get(
                f"{BASE_URL}/gestioneaza-{tipo.recurso}.php?page={pagina}&status=disponibil&uuid={UUID_VAL}",
                headers=HEADERS,
                timeout=15,
            )
            if "login.php" in res.url:
                log_func("[-] Sessao expirada. A voltar...", "red")
                erro = True
                break

            campo_id, disponiveis = _veiculos_disponiveis(tipo, res.text)
            if not disponiveis:
                break

            # Continua "disponivel" depois de confirmado: a rota nao ficou.
            sem_efeito = atribuidos & disponiveis.keys()
            if sem_efeito:
                atribuidos -= sem_efeito
                cidades.esquecer()
                log_func(f"[X] {len(sem_efeito)} {tipo.plural} continuam parados apos confirmar", "red")

            pendentes = [(v, c) for v, c in disponiveis.items() if v not in tratados]
            atribuidas_na_pagina = 0
            for indice, (vid, cidade) in enumerate(pendentes, start=1):
                if abort_event.is_set():
                    log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
                    return _resumir_rotas(tipo, avaliacoes, len(atribuidos), erro, log_func)
                tratados.add(vid)
                avaliacao = cidades.obter(campo_id, vid, cidade)
                avaliacoes.append(avaliacao)
                if avaliacao.melhor:
                    if _atribuir_rota(tipo, campo_id, vid, avaliacao.melhor, log_func):
                        atribuidos.add(vid)
                        atribuidas_na_pagina += 1
                    else:
                        cidades.esquecer(cidade)
                    time.sleep(PAUSA_PEDIDOS)
                if progress_func:
                    progress_func(indice, len(pendentes), f"{tipo.nome} {vid} (pagina {pagina})")

            # Veiculos com rota saem da lista e os seguintes sobem, por isso a
            # mesma pagina so volta a ser lida quando algum saiu.
            if not atribuidas_na_pagina:
                pagina += 1
        else:
            log_func(f"[!] Limite de {MAX_PAGINAS} paginas atingido.", "white")
    except Exception as e:
        erro = True
        log_func(f"\n[X] Erro inesperado: {e}", "red")

    return _resumir_rotas(tipo, avaliacoes, len(atribuidos), erro, log_func)


def selecionar_melhor_rota_elite(log_func, min_passageiros=25000, min_lucro_km=0.75, min_lucro_rota=0, progress_func=None):
    limites = rotas.Limites(int(min_passageiros), float(min_lucro_km), int(min_lucro_rota))
    return _selecionar_rotas(_NAVIOS, log_func, limites, progress_func)


def selecionar_melhor_rota_avioes(log_func, min_passageiros=45, min_lucro_km=0.75, min_lucro_rota=0, progress_func=None):
    limites = rotas.Limites(int(min_passageiros), float(min_lucro_km), int(min_lucro_rota))
    return _selecionar_rotas(_AVIOES, log_func, limites, progress_func)


def exibir_menu(log_func):
    while True:
        log_func(" ","white")
        log_func(" ","white")
        log_func(" ","white")
        log_func("========================================","white")
        log_func("      TRANSPORT EMPIRE MANAGER BOT      ","white")
        log_func("========================================","white")
        log_func(f" UUID Ativo: {UUID_VAL[:10]}...","white")
        log_func("----------------------------------------","white")
        log_func(" 1. Retomar Rota dos Navios","white")
        log_func(" 2. Descarregar Navios","white")
        log_func(" 3. Selecionar Rotas Navios","white")
        log_func("----------------------------------------","white")
        log_func(" 0. Sair","white")
        log_func("========================================","white")
        
        opcao = input("Escolha uma opção: ")

        if opcao == "1": retomar_rota_navios()
        elif opcao == "2": manutencao_total_navios()
        elif opcao == "3": selecionar_melhor_rota_elite()
        elif opcao == "0": break
        else:
            log_func("\n[!] Opção inválida.","white")
            time.sleep(1.5)

def parse_valor(texto):
    texto = texto.strip().replace(" ", "")
    texto_lower = texto.lower()
    multiplicador = 1

    if "k" in texto_lower:
        multiplicador = 1000
        texto_lower = texto_lower.replace("k", "")
    elif "m" in texto_lower:
        multiplicador = 1000000
        texto_lower = texto_lower.replace("m", "")
    elif "b" in texto_lower:
        multiplicador = 1000000000
        texto_lower = texto_lower.replace("b", "")

    if "," in texto_lower and "." in texto_lower:
        texto_lower = texto_lower.replace(".", "").replace(",", ".")
    elif texto_lower.count(",") > 1:
        texto_lower = texto_lower.replace(",", "")
    elif "," in texto_lower:
        texto_lower = texto_lower.replace(",", ".")
    elif texto_lower.count(".") > 1:
        texto_lower = texto_lower.replace(".", "")
    elif "." in texto_lower:
        # European locale: a lone "." that groups exactly 3 trailing digits is a
        # thousands separator ("1.000" -> 1000), not a decimal point. Anything
        # else (e.g. "0.75", "1.5") is kept as a real decimal.
        inteiro, _, decimal = texto_lower.partition(".")
        if len(decimal) == 3 and decimal.isdigit():
            texto_lower = inteiro + decimal

    if texto_lower:
        # round(), not int(): float multiplication (e.g. 65.1 * 1000) can land a
        # hair under the intended integer (65099.999999999994), and truncating
        # would silently undercount by 1.
        return round(float(texto_lower) * multiplicador)
    else:
        return 0

def extrair_total_tipo_veiculo(html, labels):
    soup = BeautifulSoup(html, 'html.parser')
    stat_boxes = soup.select(".card-bottom .stat-box")
    for box in stat_boxes:
        p_tag = box.find("p")
        h6_tag = box.find("h6")
        if not p_tag or not h6_tag:
            continue

        label = p_tag.get_text(strip=True).lower()
        if label in labels:
            return parse_valor(h6_tag.get_text(strip=True))
    return 0

_BADGE_FILTRO_RE = re.compile(
    r'data-bs-target="#collapseFilters"[^>]*>.*?'
    r'<span[^>]*class="[^"]*badge[^"]*"[^>]*>\s*([\d.,\s]+)\s*</span>',
    re.DOTALL,
)

def extrair_contagem_filtro(html):
    """Total results for the currently applied ?status= filter.

    The filter-toggle button (data-bs-target="#collapseFilters") carries a
    badge showing the total count matching the current query across ALL
    pages (verified live: matches the deduplicated id count for small
    results, and exceeds one page's 20-item cap for larger ones). Confirmed
    the status filter buttons themselves are plain links with no per-status
    badge, so matching by label text (the old approach) never found anything.
    0-result pages appear to omit the badge entirely, so fall back to
    counting unique vehicle ids present on the page (0 when truly empty).
    """
    match = _BADGE_FILTRO_RE.search(html)
    if match:
        return parse_valor(match.group(1))
    ids = set(re.findall(r"id_(?:nave|avioane|avion)=(\d+)", html))
    return len(ids)

def contar_badge_status(endpoint, status, log_func):
    res = session.get(
        f"{BASE_URL}/{endpoint}",
        headers=HEADERS,
        params={"status": status, "uuid": UUID_VAL},
        timeout=15,
    )

    if "login.php" in res.url:
        log_func("[-] Sessao expirada ao contar estados.", "white")
        return None

    return extrair_contagem_filtro(res.text)

def contar_status_veiculos(log_func):
    global get_total_ongoing, get_total_arrived, get_total_available, get_total_stopped

    totais = {"ongoing": 0, "arrived": 0, "available": 0, "stopped": 0}
    status_por_chave = {
        "ongoing": "în cursă",
        "arrived": "ajuns",
        "available": "disponibil",
        "stopped": "oprit",
    }
    # Only query endpoints for vehicle types the account actually owns. Counting
    # totals runs before this, so get_total_ships/planes are fresh; a planes-only
    # account thus skips all four ship requests. If both are 0 (not yet counted)
    # we fall back to querying both.
    veiculos = []
    if get_total_ships or (not get_total_ships and not get_total_planes):
        veiculos.append("gestioneaza-nave.php")
    if get_total_planes or (not get_total_ships and not get_total_planes):
        veiculos.append("gestioneaza-avioane.php")

    try:
        for status_key, status in status_por_chave.items():
            for endpoint in veiculos:
                total = contar_badge_status(endpoint, status, log_func)
                if total is None:
                    return
                totais[status_key] += total

        get_total_ongoing = totais["ongoing"]
        get_total_arrived = totais["arrived"]
        get_total_available = totais["available"]
        get_total_stopped = totais["stopped"]
    except Exception as e:
        log_func(f"[X] Erro ao contar estados: {e}", "red")

def _parse_stat_boxes(html):
    """Return every .card-bottom .stat-box value on the page, keyed by
    normalized label.

    The page renders TWO such cards back to back: an activity summary
    (Viagens/Km/Exp/Dias, values like "1b" that parse_valor may not
    recognize) and the fleet totals (Veiculos/Comboios/Navios/Avioes) we
    actually want. Both share the "card-bottom" class so a single selector
    picks up all boxes; unrelated/malformed boxes are skipped individually
    so they can never prevent the fleet totals from being read.
    """
    soup = BeautifulSoup(html, "html.parser")
    valores = {}
    for box in soup.select(".card-bottom .stat-box"):
        p_tag = box.find("p")
        h6_tag = box.find("h6")
        if not p_tag or not h6_tag:
            continue
        try:
            valor = parse_valor(h6_tag.get_text(strip=True))
        except Exception:
            continue
        valores[normalizar(p_tag.get_text(strip=True))] = valor
    return valores

def get_total_number_vehicles(log_func):
    global get_total_vehicles, get_total_trains, get_total_ships, get_total_planes

    # The summary card is empty on a page whose vehicle type the account lacks
    # (e.g. the ships page with zero ships), so try ships first and fall back to
    # planes. Whichever page has content renders the full fleet summary.
    endpoints = ["gestioneaza-nave.php", "gestioneaza-avioane.php"]

    try:
        valores = {}
        for endpoint in endpoints:
            url = f"{BASE_URL}/{endpoint}?page=1&status=oprit&uuid={UUID_VAL}"
            res = session.get(url, headers=HEADERS, timeout=15)
            if "login.php" in res.url:
                log_func("[-] Sessao expirada ao contar veiculos.", "white")
                return
            valores = _parse_stat_boxes(res.text)
            if valores:
                break

        if not valores:
            log_func("[i] Resumo da frota nao encontrado.", "white")
            return get_total_vehicles, get_total_trains, get_total_ships, get_total_planes

        get_total_vehicles = valores.get("veiculos", get_total_vehicles)
        get_total_trains = valores.get("comboios", get_total_trains)
        get_total_ships = valores.get("navios", get_total_ships)
        get_total_planes = valores.get("avioes", get_total_planes)
    except Exception as e:
        log_func(f"[X] Erro ao contar veiculos: {e}", "red")

    return get_total_vehicles, get_total_trains, get_total_ships, get_total_planes

def extrair_saldo(html):
    """Scrape the player's current cash balance ("Saldo Atual") from a page.

    Returns 0 if the balance block isn't found on the page.
    """
    match = re.search(r"Saldo Atual\s*</p>\s*<h3>\s*([^<€]+?)\s*€", html)
    if not match:
        return 0
    return parse_valor(match.group(1))

def extrair_preco_upgrade(html):
    """Scrape the money price ("upgrade-right" block) of the next plane upgrade.

    Returns None if the page has no upgrade price (e.g. plane already maxed).
    """
    match = re.search(r'upgrade-right"?>\s*([^<€]+?)\s*€', html)
    if not match:
        return None
    return parse_valor(match.group(1))

def _pagina_avioes_maxima(html):
    """True if the plane detail page shows the max-level state."""
    if "nivel_actual" not in html:
        return True
    return "nivel maximo alcancado" in normalizar(html)

def upgrade_avioes(log_func, progress_func=None):
    abort_event.clear()

    ids = []
    ids_vistos = set()
    pagina_atual = 1

    try:
        while True:
            if abort_event.is_set():
                log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
                return

            url_lista = (
                f"{BASE_URL}/gestioneaza-avioane.php?page={pagina_atual}"
                f"&status=disponibil&sort=nivel_avioane_asc&uuid={UUID_VAL}"
            )
            res = session.get(url_lista, headers=HEADERS, timeout=15)

            if "login.php" in res.url:
                log_func("[-] Sessao expirada. A voltar ao menu...", "red")
                return

            novos = re.findall(r"administreaza-avioane\.php\?tip=avioane&(?:amp;)?id=(\d+)", res.text)
            novos_unicos = [aid for aid in novos if aid not in ids_vistos]

            if not novos_unicos:
                break

            for aid in novos_unicos:
                ids_vistos.add(aid)
                ids.append(aid)

            pagina_atual += 1
            if pagina_atual > 50:
                log_func("[!] Limite de 50 paginas atingido.", "white")
                break

            time.sleep(0.2)

        if not ids:
            log_func("[i] Nenhum aviao disponivel para upgrade.", "white")
            return

        total = len(ids)
        if progress_func:
            progress_func(0, total, "A preparar...")

        algum_upgrade = False

        for indice, aid in enumerate(ids):
            if abort_event.is_set():
                log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
                return

            url_detalhe = f"{BASE_URL}/administreaza-avioane.php?tip=avioane&id={aid}&uuid={UUID_VAL}"
            primeira_visita = True

            for _tentativa in range(5):  # planes only go from level 1 to 5
                if abort_event.is_set():
                    log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
                    return

                res = session.get(url_detalhe, headers=HEADERS, timeout=15)
                if "login.php" in res.url:
                    log_func("[-] Sessao expirada. A voltar ao menu...", "red")
                    return

                if _pagina_avioes_maxima(res.text):
                    if primeira_visita:
                        # Planes are listed lowest-level-first (sort=nivel_avioane_asc), so
                        # the first already-maxed plane means every remaining one is too.
                        log_func("[i] Restantes avioes ja no nivel maximo.", "green")
                        return
                    break

                nivel_match = re.search(r'name="nivel_actual"\s+value="(\d+)"', res.text)
                if not nivel_match:
                    break
                nivel_atual = nivel_match.group(1)
                primeira_visita = False

                preco = extrair_preco_upgrade(res.text) or 15_000_000
                saldo = extrair_saldo(res.text)

                if saldo < preco:
                    log_func(
                        f"[✈️] Saldo insuficiente ({formatar_euros(saldo)} < {formatar_euros(preco)}). "
                        f"A parar upgrades.",
                        "warning",
                    )
                    return

                post_headers = HEADERS.copy()
                post_headers["Content-Type"] = "application/x-www-form-urlencoded"
                post_headers["Referer"] = url_detalhe
                form_data = {
                    "id_avioane": aid,
                    "nivel_actual": nivel_atual,
                    "metoda_plata": "bani",
                }

                try:
                    r_post = session.post(
                        f"{BASE_URL}/upgrade-avioane.php?uuid={UUID_VAL}",
                        headers=post_headers,
                        data=form_data,
                        timeout=10,
                    )
                    if r_post.status_code == 200 and "login.php" not in r_post.url:
                        proximo_nivel = int(nivel_atual) + 1
                        log_func(f"[✈️] Aviao {aid} atualizado para o nivel {proximo_nivel}.", "white")
                        algum_upgrade = True
                    else:
                        log_func(f"    [X] Falha ao atualizar aviao {aid}. HTTP {r_post.status_code}", "red")
                        break
                except Exception as e:
                    log_func(f"    [X] Erro ao atualizar aviao {aid}: {e}", "red")
                    break

                time.sleep(0.3)

            if progress_func:
                progress_func(indice + 1, total, f"Aviao {aid} concluido")

        if algum_upgrade:
            log_func("\nUpgrades de avioes concluidos.", "green")
        else:
            log_func("\n[i] Nenhum aviao foi atualizado.", "white")

    except Exception as e:
        log_func(f"\n[X] Erro inesperado: {e}", "red")

def comprar_avioes(log_func):
    abort_event.clear()

    try:
        if abort_event.is_set():
            log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
            return

        url_comprar_avioes = f"{BASE_URL}/cumpara-avioane.php"
        res = session.get(url_comprar_avioes, headers=HEADERS, timeout=15)

        if "login.php" in res.url:
            log_func("[-] Sessao expirada. A voltar ao menu...", "white")
            return

        blocos = re.findall(r"<form.*?</form>", res.text, re.DOTALL)

        for bloco in blocos:
            if abort_event.is_set():
                return

            if 'name="id_avioane" value="14"' in bloco:
                post_headers = HEADERS.copy()
                post_headers["Content-Type"] = "application/x-www-form-urlencoded"
                post_headers["Referer"] = url_comprar_avioes
                form_data = {"id_avioane": "14"}

                for compra in range(1, 6):
                    if abort_event.is_set():
                        return

                    try:
                        r_post = session.post(
                            url_comprar_avioes,
                            headers=post_headers,
                            data=form_data,
                            timeout=10,
                        )
                        if r_post.status_code == 200 and "login.php" not in r_post.url:
                            log_func(f"[✈️] Aviao comprado!", "white")
                        else:
                            log_func(f"    [X] Compra falhou. HTTP {r_post.status_code}", "red")
                            return

                        if compra < 5:
                            time.sleep(1)
                    except Exception as e:
                        log_func(f"    [X] Erro ao comprar aviao: {e}", "red")
                        return
                return

        log_func("[i] Aviao id 14 nao encontrado para compra.", "red")
    except KeyboardInterrupt:
        log_func("\n[*] Cancelado. A voltar ao menu...", "red")
    except Exception as e:
        log_func(f"\n[X] Erro inesperado: {e}", "red")
    return

def comprar_navios(log_func):
    abort_event.clear()

    try:
        if abort_event.is_set():
            log_func("!!! OPERACAO ABORTADA PELO UTILIZADOR !!!", "red")
            return

        url_comprar_navios = f"{BASE_URL}/cumpara-nave.php"
        res = session.get(url_comprar_navios, headers=HEADERS, timeout=15)

        if "login.php" in res.url:
            log_func("[-] Sessao expirada. A voltar ao menu...", "white")
            return

        blocos = re.findall(r"<form.*?</form>", res.text, re.DOTALL)

        for bloco in blocos:
            if abort_event.is_set():
                return

            if 'name="id_nave" value="7"' in bloco:
                post_headers = HEADERS.copy()
                post_headers["Content-Type"] = "application/x-www-form-urlencoded"
                post_headers["Referer"] = url_comprar_navios
                form_data = {"id_nave": "7"}

                for compra in range(1, 6):
                    if abort_event.is_set():
                        return

                    try:
                        r_post = session.post(
                            url_comprar_navios,
                            headers=post_headers,
                            data=form_data,
                            timeout=10,
                        )
                        if r_post.status_code == 200 and "login.php" not in r_post.url:
                            log_func(f"[🛳️] Navio comprado!", "white")
                        else:
                            log_func(f"    [X] Compra falhou. HTTP {r_post.status_code}", "red")
                            return

                        if compra < 5:
                            time.sleep(1)
                    except Exception as e:
                        log_func(f"    [X] Erro ao comprar navio: {e}", "red")
                        return
                return

        log_func("[i] Navio id 7 nao encontrado para compra.", "red")
    except KeyboardInterrupt:
        log_func("\n[*] Cancelado. A voltar ao menu...", "red")
    except Exception as e:
        log_func(f"\n[X] Erro inesperado: {e}", "red")
    return

if __name__ == "__main__":
    resultado = fazer_login()
    exibir_menu()
