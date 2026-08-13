import asyncio
import queue
import threading
import time

import flet as ft
import flet.canvas as cv

import stats_store
import transport_bot
# Vive em route_config.py (sem dependencias de UI) para o runner headless do
# GitHub Actions poder reutilizar os mesmos limites sem importar flet.
from route_config import load_route_config, write_route_config


def main(page: ft.Page):
    page.title = "Fleet manager"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0
    page.bgcolor = "#080c14"

    # Single queue for ALL UI mutations. Worker threads only enqueue typed
    # events here; the async tick loop is the ONLY place that touches widgets
    # and calls page.update(), so page.update() is never called concurrently.
    ui_queue = queue.Queue()
    status_text = ft.Text("INATIVO", size=10, weight="bold", color="#3d5066")
    status_dot = ft.Container(width=7, height=7, bgcolor="#3d5066", border_radius=4)

    stats = {
        "ships": {"total": transport_bot.get_total_ships, "label": "NAVIOS"},
        "planes": {"total": transport_bot.get_total_planes, "label": "AVIOES"},
    }

    ship_total_text = ft.Text(str(stats["ships"]["total"]), size=16, weight="bold",
                              color="#c8d8e8", font_family="monospace")
    plane_total_text = ft.Text(str(stats["planes"]["total"]), size=16, weight="bold",
                               color="#c8d8e8", font_family="monospace")

    total_texts = {
        "ships": ship_total_text,
        "planes": plane_total_text,
    }

    ongoing_total_text = ft.Text(str(transport_bot.get_total_ongoing), size=14,
                                 weight="bold", color="#c8d8e8",
                                 font_family="monospace")
    arrived_total_text = ft.Text(str(transport_bot.get_total_arrived), size=14,
                                 weight="bold", color="#c8d8e8",
                                 font_family="monospace")
    available_total_text = ft.Text(str(transport_bot.get_total_available), size=14,
                                   weight="bold", color="#c8d8e8",
                                   font_family="monospace")

    vehicles = {
        "ships": {
            "label": "NAVIOS",
            "icon": ft.Icons.DIRECTIONS_BOAT,
            "color": "#4a9eca",
        },
        "planes": {
            "label": "AVIOES",
            "icon": ft.Icons.FLIGHT,
            "color": "#3dba6f",
        },
    }

    saved_route_config = load_route_config()

    route_inputs = {
        "ships": {
            "passengers": ft.TextField(value=saved_route_config["ships"]["passengers"], label="Min passageiros", height=48),
            "km": ft.TextField(value=saved_route_config["ships"]["km"], label="Min EUR/km", height=48),
            "profit": ft.TextField(value=saved_route_config["ships"]["profit"], label="Min lucro", height=48),
        },
        "planes": {
            "passengers": ft.TextField(value=saved_route_config["planes"]["passengers"], label="Min passageiros", height=48),
            "km": ft.TextField(value=saved_route_config["planes"]["km"], label="Min EUR/km", height=48),
            "profit": ft.TextField(value=saved_route_config["planes"]["profit"], label="Min lucro", height=48),
        },
    }

    def save_route_config(e=None):
        config = {}
        for vehicle_key, inputs in route_inputs.items():
            config[vehicle_key] = {
                "passengers": inputs["passengers"].value,
                "km": inputs["km"].value,
                "profit": inputs["profit"].value,
            }

        try:
            write_route_config(config)
        except Exception:
            pass

    for inputs in route_inputs.values():
        for field in inputs.values():
            field.on_change = save_route_config

    log_lines = ft.ListView(spacing=0, expand=True, auto_scroll=True)
    content_area = ft.Container(expand=False, padding=10)

    def progress_border(color):
        return ft.Border(
            left=ft.BorderSide(2, color),
            top=ft.BorderSide(2, color),
            right=ft.BorderSide(2, color),
            bottom=ft.BorderSide(2, color),
        )

    progress_title_text = ft.Text("OPERACAO", size=11, weight="bold",
                                  color="#f0c95a", font_family="monospace")
    progress_count_text = ft.Text("0/0", size=10, color="#9ab0c8",
                                  font_family="monospace")
    progress_detail_text = ft.Text("", size=10, color="#6a8099",
                                   font_family="monospace")
    progress_bar = ft.ProgressBar(value=0, color="#f0c95a", bgcolor="#172033")
    progress_panel = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [progress_title_text, progress_count_text],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                progress_bar,
                progress_detail_text,
            ],
            spacing=6,
        ),
        bgcolor="#080d18",
        border_radius=8,
        padding=10,
        margin=ft.Margin(left=10, top=0, right=10, bottom=8),
        border=progress_border("#f0c95a"),
    )

    def add_log_line(message, level="info"):
        color_map = {
            "info": "#4a9eca",
            "success": "#3dba6f",
            "error": "#d95f5f",
            "warning": "#d4a017",
            "white": "#9ab0c8",
            "red": "#d95f5f",
            "green": "#3dba6f",
        }
        prefix_map = {
            "success": ">",
            "error": "x",
            "warning": "!",
            "red": "x",
            "green": ">",
        }
        msg_color = color_map.get(level, "#9ab0c8")
        prefix = prefix_map.get(level, ".")

        row = ft.Container(
            content=ft.Row(
                [
                    ft.Text(prefix, size=10, color=msg_color,
                            font_family="monospace", width=14),
                    ft.Text(message, size=10, color=msg_color,
                            font_family="monospace", expand=True),
                ],
                spacing=2,
            ),
            padding=ft.Padding(left=4, top=1, right=4, bottom=1),
        )

        if len(log_lines.controls) >= 50:
            log_lines.controls.pop(0)
        log_lines.controls.append(row)

    def gui_logger(message, color="white"):
        ui_queue.put(("log", message, color))

    # --- UI-thread appliers: only ever called from tick_async ----------------
    def _apply_stats():
        stats["ships"]["total"] = transport_bot.get_total_ships
        stats["planes"]["total"] = transport_bot.get_total_planes
        ship_total_text.value = str(stats["ships"]["total"])
        plane_total_text.value = str(stats["planes"]["total"])
        ongoing_total_text.value = str(transport_bot.get_total_ongoing)
        arrived_total_text.value = str(transport_bot.get_total_arrived)
        available_total_text.value = str(transport_bot.get_total_available)

    def _apply_running(active):
        status_dot.bgcolor = "#3dba6f" if active else "#3d5066"
        status_text.value = "A CORRER" if active else "INATIVO"
        status_text.color = "#3dba6f" if active else "#3d5066"

    def _apply_loading():
        ongoing_total_text.value = "..."
        arrived_total_text.value = "..."
        available_total_text.value = "..."

    def _apply_progress_show(title):
        progress_title_text.value = title
        progress_count_text.value = "0/0"
        progress_detail_text.value = "A preparar..."
        progress_bar.value = 0
        progress_bar.color = "#f0c95a"
        progress_panel.border = progress_border("#f0c95a")
        progress_panel.visible = True

    def _apply_progress(current, total, detail):
        total = max(int(total or 0), 0)
        current = max(int(current or 0), 0)
        progress_count_text.value = f"{current}/{total}"
        progress_detail_text.value = detail
        progress_bar.value = min(current / total, 1) if total else 0

    def _apply_progress_finish():
        progress_panel.border = progress_border("#3dba6f")
        progress_bar.color = "#3dba6f"
        progress_detail_text.value = "Concluido"

    async def tick_async():
        # Interval kept deliberately gentle: this loop runs for the entire
        # app lifetime, and during long operations every event (one per
        # vehicle/request) makes it call page.update(), which forces a
        # Flutter re-render. That sustained redraw rate -- not the bot's own
        # HTTP pacing in transport_bot.py, which stays untouched -- is what
        # was keeping the CPU/GPU busy (and the phone hot) for the whole
        # duration of a run. ~3 updates/sec is still smooth to a human.
        while True:
            await asyncio.sleep(0.35)
            dirty = False
            try:
                while True:
                    event = ui_queue.get_nowait()
                    dirty = True
                    kind = event[0]
                    if kind == "log":
                        add_log_line(event[1], event[2])
                    elif kind == "clear_log":
                        log_lines.controls.clear()
                    elif kind == "stats":
                        _apply_stats()
                    elif kind == "loading":
                        _apply_loading()
                    elif kind == "running":
                        _apply_running(event[1])
                    elif kind == "progress_show":
                        _apply_progress_show(event[1])
                    elif kind == "progress":
                        _apply_progress(event[1], event[2], event[3])
                    elif kind == "progress_finish":
                        _apply_progress_finish()
            except queue.Empty:
                pass

            if dirty and page.controls:
                page.update()

    page.run_task(tick_async)

    def set_running(active: bool):
        ui_queue.put(("running", bool(active)))

    def update_stats():
        ui_queue.put(("stats",))

    def refresh_stats_after_action():
        # Independent so a failure in one counter never blocks the other or the
        # on-screen update.
        try:
            transport_bot.get_total_number_vehicles(gui_logger)
        except Exception as e:
            gui_logger(f"[X] Erro ao contar veiculos: {e}", "red")
        try:
            transport_bot.contar_status_veiculos(gui_logger)
        except Exception as e:
            gui_logger(f"[X] Erro ao contar estados: {e}", "red")
        update_stats()

    def show_progress(title):
        ui_queue.put(("progress_show", title))

    def update_progress(current, total, detail=""):
        ui_queue.put(("progress", current, total, detail))

    def get_expected_progress_total(action_key, vehicle_key=None):
        if vehicle_key:
            status_por_acao = {
                "resume": "oprit",
                "unload": "ajuns",
                "routes": "disponibil",
            }
            endpoints = {
                "ships": "gestioneaza-nave.php",
                "planes": "gestioneaza-avioane.php",
            }
            status = status_por_acao.get(action_key)
            endpoint = endpoints.get(vehicle_key)
            if status and endpoint:
                total = transport_bot.contar_badge_status(
                    endpoint, status, gui_logger
                )
                return max(int(total or 0), 0)

        totals = {
            "resume": transport_bot.get_total_stopped,
            "unload": transport_bot.get_total_arrived,
            "routes": transport_bot.get_total_available,
        }
        return max(int(totals.get(action_key, 0) or 0), 0)

    def make_fixed_total_progress(total):
        state = {"current": 0}

        def fixed_progress(current, _total, detail=""):
            current = int(current or 0)
            if current > 0:
                state["current"] += 1
            update_progress(min(state["current"], total), total, detail)

        return fixed_progress

    def finish_progress():
        ui_queue.put(("progress_finish",))

    def get_route_settings(vehicle_key):
        save_route_config()
        inputs = route_inputs[vehicle_key]
        try:
            return (
                int(float(inputs["passengers"].value.replace(",", "."))),
                float(inputs["km"].value.replace(",", ".")),
                int(float(inputs["profit"].value.replace(",", "."))),
            )
        except Exception:
            gui_logger("Configuracao de rota invalida. A usar valores por defeito.", "warning")
            if vehicle_key == "ships":
                return 25000, 0.75, 0
            return 45, 0.75, 0

    # Only one operation may run at a time. Every worker shares the same
    # requests.Session, the module-level counters, and abort_event, so
    # overlapping runs would corrupt shared state.
    busy = threading.Event()

    def try_begin_operation():
        if busy.is_set():
            gui_logger("Operacao em curso. Aguarda o fim.", "warning")
            return False
        busy.set()
        return True

    def end_operation():
        busy.clear()

    def run_thread(task):
        if not try_begin_operation():
            return

        def runner():
            transport_bot.abort_event.clear()
            set_running(True)
            try:
                task()
            finally:
                set_running(False)
                end_operation()

        threading.Thread(target=runner, daemon=True).start()

    def run_vehicle_action(vehicle_key, action_key):
        def task():
            vehicle_label = vehicles[vehicle_key]["label"]
            show_progress(f"{vehicle_label} - {action_key.upper()}")
            progress = update_progress
            if action_key in ("resume", "unload", "routes"):
                total = get_expected_progress_total(action_key, vehicle_key)
                progress = make_fixed_total_progress(total)
                update_progress(0, total, "A preparar...")
            try:
                actions[vehicle_key][action_key](vehicle_label, progress)
                if action_key != "noop":
                    refresh_stats_after_action()
            finally:
                finish_progress()

        run_thread(task)

    def run_general_action(action_key):
        order = ["ships", "planes"]

        def task():
            labels = {
                "resume": "RETOMAR GERAL",
                "unload": "DESCARREGAR GERAL",
                "routes": "ROTAS GERAIS",
            }
            try:
                gui_logger(f"=== {labels[action_key]} ===", "white")
                show_progress(labels[action_key])
                total = get_expected_progress_total(action_key)
                progress = make_fixed_total_progress(total)
                update_progress(0, total, "A preparar...")
                for vehicle_key in order:
                    if transport_bot.abort_event.is_set():
                        gui_logger("Operacao geral abortada.", "red")
                        return
                    gui_logger(f"A processar {vehicles[vehicle_key]['label']}...", "white")
                    actions[vehicle_key][action_key](vehicles[vehicle_key]["label"], progress)
                refresh_stats_after_action()
                gui_logger("Operacao geral concluida.", "green")
            finally:
                finish_progress()

        run_thread(task)

    def login_and_update_stats():
        set_running(True)
        try:
            if transport_bot.fazer_login(gui_logger):
                gui_logger("A contar veiculos e estados...", "info")
                refresh_stats_after_action()
                gui_logger("Contagens atualizadas.", "green")
        finally:
            set_running(False)

    def run_login(e=None):
        if not try_begin_operation():
            return
        ui_queue.put(("clear_log",))
        transport_bot.abort_event.clear()

        def worker():
            try:
                login_and_update_stats()
            finally:
                end_operation()

        threading.Thread(target=worker, daemon=True).start()

    def abortar_comando(e):
        transport_bot.abort_event.set()
        gui_logger("OPERACAO ABORTADA", "error")
        set_running(False)

    actions = {
        "ships": {
            "resume": lambda label, progress: transport_bot.retomar_rota_navios(gui_logger, progress),
            "unload": lambda label, progress: transport_bot.manutencao_total_navios(gui_logger, progress),
            "routes": lambda label, progress: transport_bot.selecionar_melhor_rota_elite(
                gui_logger, *get_route_settings("ships"), progress
            ),
            "buy": lambda label, progress: transport_bot.comprar_navios(gui_logger),
        },
        "planes": {
            "resume": lambda label, progress: transport_bot.retomar_rota_avioes(gui_logger, progress),
            "unload": lambda label, progress: transport_bot.manutencao_total_avioes(gui_logger, progress),
            "routes": lambda label, progress: transport_bot.selecionar_melhor_rota_avioes(
                gui_logger, *get_route_settings("planes"), progress
            ),
            "buy": lambda label, progress: transport_bot.comprar_avioes(gui_logger),
            "upgrade": lambda label, progress: transport_bot.upgrade_avioes(gui_logger, progress),
        },
    }

    def menu_button(label, icon, color, on_click):
        return ft.Container(
            content=ft.Row(
                [
                    ft.Icon(icon, size=20, color=color),
                    ft.Text(label, size=11, weight="bold", color="#c8d8e8",
                            font_family="monospace", expand=True),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            on_click=on_click,
            bgcolor="#0a1020",
            border_radius=8,
            padding=ft.Padding(left=12, top=13, right=12, bottom=13),
            border=ft.Border(
                left=ft.BorderSide(1, "#162035"),
                top=ft.BorderSide(1, "#162035"),
                right=ft.BorderSide(1, "#162035"),
                bottom=ft.BorderSide(1, "#162035"),
            ),
            ink=True,
        )

    def vehicle_menu_button(vehicle_key):
        vehicle = vehicles[vehicle_key]
        return ft.Container(
            content=ft.Row(
                [
                    ft.Container(
                        content=ft.Icon(vehicle["icon"], size=20, color=vehicle["color"]),
                        bgcolor="#0d1525",
                        border_radius=8,
                        padding=8,
                        border=ft.Border(
                            left=ft.BorderSide(1, "#162035"),
                            top=ft.BorderSide(1, "#162035"),
                            right=ft.BorderSide(1, "#162035"),
                            bottom=ft.BorderSide(1, "#162035"),
                        ),
                    ),
                    ft.Column(
                        [
                            ft.Text(vehicle["label"], size=11, weight="bold",
                                    color=vehicle["color"], font_family="monospace"),
                            ft.Row(
                                [
                                    total_texts[vehicle_key],
                                    ft.Text(" total", size=9, color="#3d5066",
                                            font_family="monospace"),
                                ],
                                spacing=2,
                                vertical_alignment=ft.CrossAxisAlignment.END,
                            ),
                        ],
                        spacing=1,
                        expand=True,
                    ),
                    ft.Icon(ft.Icons.CHEVRON_RIGHT, size=18, color="#3d5066"),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            on_click=lambda e, key=vehicle_key: show_vehicle_page(key),
            bgcolor="#0a1020",
            border_radius=8,
            padding=12,
            border=ft.Border(
                left=ft.BorderSide(1, "#1a2a40"),
                top=ft.BorderSide(1, "#1a2a40"),
                right=ft.BorderSide(1, "#1a2a40"),
                bottom=ft.BorderSide(1, "#1a2a40"),
            ),
            ink=True,
            expand=True,
            height=78,
        )

    def route_settings_section(vehicle_key):
        inputs = route_inputs[vehicle_key]
        return ft.Container(
            content=ft.Column(
                [
                    ft.Text("CONFIGURACAO ROTAS", size=10, weight="bold",
                            color="#6a8099", font_family="monospace"),
                    ft.Row(
                        [
                            ft.Container(content=inputs["passengers"], expand=True),
                            ft.Container(content=inputs["km"], expand=True),
                        ],
                        spacing=8,
                    ),
                    inputs["profit"],
                ],
                spacing=8,
            ),
            bgcolor="#070d18",
            border_radius=8,
            padding=10,
            border=ft.Border(
                left=ft.BorderSide(1, "#162035"),
                top=ft.BorderSide(1, "#162035"),
                right=ft.BorderSide(1, "#162035"),
                bottom=ft.BorderSide(1, "#162035"),
            ),
        )

    def status_badge(label, value_control, color):
        return ft.Container(
            content=ft.Column(
                [
                    ft.Text(label, size=8, weight="bold", color=color,
                            font_family="monospace", text_align=ft.TextAlign.CENTER),
                    value_control,
                ],
                spacing=2,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor="#0a1020",
            border_radius=6,
            padding=ft.Padding(left=8, top=7, right=8, bottom=7),
            border=ft.Border(
                left=ft.BorderSide(1, "#162035"),
                top=ft.BorderSide(1, "#162035"),
                right=ft.BorderSide(1, "#162035"),
                bottom=ft.BorderSide(1, "#162035"),
            ),
            expand=True,
        )

    def status_summary_row():
        return ft.Row(
            [
                status_badge("ON GOING", ongoing_total_text, "#4a9eca"),
                status_badge("ARRIVED", arrived_total_text, "#e0873a"),
                status_badge("AVAILABLE", available_total_text, "#3dba6f"),
            ],
            spacing=8,
        )

    def _grafico_colunas(dados, cor, altura=170, formatar_valor=None, on_selecionar=None):
        """Homemade bar/column chart: one bar per (label, valor) pair, height
        proportional to the largest value. Flet 0.85.1 has no BarChart
        control, so this is built from the same Container/Column primitives
        the rest of the UI already uses. Each bar is clickable when
        on_selecionar is given, so the section's highlight text can show the
        exact value larger -- the labels here stay small by necessity.
        """
        formatar_valor = formatar_valor or (lambda v: str(int(v)))
        maximo = max((valor for _, valor in dados), default=0) or 1

        colunas = []
        for label, valor in dados:
            altura_barra = max(round((valor / maximo) * altura), 2) if valor else 2

            def tocar(e, label=label, valor=valor):
                if on_selecionar:
                    on_selecionar(label, formatar_valor(valor))

            colunas.append(
                ft.Column(
                    [
                        ft.Container(
                            content=ft.Column(
                                [
                                    ft.Text(formatar_valor(valor), size=12, color="#c8d8e8",
                                            weight="bold", font_family="monospace",
                                            text_align=ft.TextAlign.CENTER),
                                    ft.Container(height=altura_barra, bgcolor=cor, border_radius=3),
                                ],
                                height=altura + 20,
                                spacing=2,
                                alignment=ft.MainAxisAlignment.END,
                                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                            ),
                            on_click=tocar,
                            ink=True,
                        ),
                        ft.Text(label, size=10, color="#9ab0c8", font_family="monospace",
                                text_align=ft.TextAlign.CENTER),
                    ],
                    spacing=4,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                )
            )

        return ft.Row(colunas, spacing=6, vertical_alignment=ft.CrossAxisAlignment.END)

    def _grafico_linha(dados, cor, largura=340, altura=170, formatar_valor=None, on_selecionar=None):
        """Homemade line chart via flet.canvas (Line/Circle/Text shapes) --
        Flet 0.85.1 has no LineChart control. Coordinates are pre-computed
        in Python from a fixed pixel size rather than reacting to layout, to
        keep this simple for a single-user desktop/mobile console app.

        canvas.Circle has no on_click of its own (checked against the
        installed package), so tappability is done by overlaying invisible
        Containers at each point's coordinates in a Stack on top of the
        canvas -- each one calls on_selecionar so the section's highlight
        text can show that point's value larger.
        """
        formatar_valor = formatar_valor or (lambda v: str(int(v)))
        valores = [valor for _, valor in dados]
        maximo = max(valores) if valores else 0
        maximo = max(maximo, 1)
        n = len(dados)

        def ponto(indice, valor):
            x = (indice / (n - 1)) * largura if n > 1 else largura / 2
            y = altura - (valor / maximo) * (altura - 16) - 4
            return x, y

        pontos = [ponto(i, valor) for i, (_, valor) in enumerate(dados)]

        shapes = []
        for (x1, y1), (x2, y2) in zip(pontos, pontos[1:]):
            shapes.append(cv.Line(
                x1=x1, y1=y1, x2=x2, y2=y2,
                paint=ft.Paint(color=cor, stroke_width=3),
            ))
        for (x, y), (_, valor) in zip(pontos, dados):
            shapes.append(cv.Circle(
                x=x, y=y, radius=5,
                paint=ft.Paint(color=cor, style=ft.PaintingStyle.FILL),
            ))
            if valor:
                shapes.append(cv.Text(
                    x=max(x - 12, 0), y=max(y - 18, 0), value=formatar_valor(valor),
                    style=ft.TextStyle(size=9, color="#c8d8e8", weight=ft.FontWeight.BOLD),
                ))

        canvas = cv.Canvas(shapes=shapes, width=largura, height=altura)

        alvos_toque = []
        for (x, y), (label, valor) in zip(pontos, dados):
            def tocar(e, label=label, valor=valor):
                if on_selecionar:
                    on_selecionar(label, formatar_valor(valor))

            alvos_toque.append(
                ft.Container(
                    left=max(x - 14, 0), top=max(y - 14, 0),
                    width=28, height=28,
                    on_click=tocar,
                )
            )

        grafico = ft.Stack([canvas, *alvos_toque], width=largura, height=altura)

        rotulos = ft.Row(
            [
                ft.Text(label, size=10, color="#9ab0c8", font_family="monospace",
                        expand=True, text_align=ft.TextAlign.CENTER)
                for label, _ in dados
            ],
            spacing=0,
        )

        return ft.Column([grafico, rotulos], spacing=4)

    def _stats_section(titulo, cor, construir_grafico, texto_inicial):
        """construir_grafico(on_selecionar) builds the chart control, wired
        to call on_selecionar(label, valor_formatado) when a bar/point is
        tapped -- that value is then shown here, large, in `destaque`, since
        the bars/points themselves are too small to carry readable text.
        """
        destaque = ft.Text(
            texto_inicial, size=13, color="#6a8099", font_family="monospace",
        )

        def selecionar(label, valor_formatado):
            destaque.value = f"{label}: {valor_formatado}"
            destaque.size = 22
            destaque.weight = "bold"
            destaque.color = cor
            page.update()

        return ft.Container(
            content=ft.Column(
                [
                    ft.Text(titulo, size=10, weight="bold", color=cor, font_family="monospace"),
                    construir_grafico(selecionar),
                    destaque,
                ],
                spacing=8,
            ),
            bgcolor="#070d18",
            border_radius=8,
            padding=10,
            border=ft.Border(
                left=ft.BorderSide(1, "#162035"),
                top=ft.BorderSide(1, "#162035"),
                right=ft.BorderSide(1, "#162035"),
                bottom=ft.BorderSide(1, "#162035"),
            ),
        )

    def _stats_icon_button(icon, cor, on_click):
        return ft.Container(
            content=ft.Icon(icon, size=18, color=cor),
            on_click=on_click,
            bgcolor="#0a1020",
            border_radius=8,
            padding=10,
            border=ft.Border(
                left=ft.BorderSide(1, "#162035"),
                top=ft.BorderSide(1, "#162035"),
                right=ft.BorderSide(1, "#162035"),
                bottom=ft.BorderSide(1, "#162035"),
            ),
            ink=True,
        )

    def confirmar_reset_stats(e):
        def apagar(e):
            page.pop_dialog()
            stats_store.reset_stats()
            show_stats_page()

        def cancelar(e):
            page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Apagar estatisticas?", font_family="monospace", color="#c8d8e8"),
            content=ft.Text(
                "Esta acao apaga todo o historico de estatisticas e nao pode ser desfeita.",
                font_family="monospace", size=12, color="#9ab0c8",
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=cancelar),
                ft.TextButton("Apagar", on_click=apagar, style=ft.ButtonStyle(color="#d95f5f")),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.show_dialog(dialog)

    def _stats_header(titulo):
        return ft.Row(
            [
                _stats_icon_button(ft.Icons.ARROW_BACK, "#9ab0c8", lambda e: show_main_page()),
                ft.Icon(ft.Icons.BAR_CHART, size=22, color="#f0c95a"),
                ft.Text(titulo, size=14, weight="bold", color="#f0c95a",
                        font_family="monospace", expand=True),
                _stats_icon_button(ft.Icons.REFRESH, "#9ab0c8", lambda e: show_stats_page()),
                _stats_icon_button(ft.Icons.DELETE_OUTLINE, "#d95f5f", confirmar_reset_stats),
            ],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def show_stats_page():
        # Log + STOP are dead weight here (this page never runs a bot
        # action) -- hide them so the charts get that space, and let
        # content_area grow into it (it's expand=False everywhere else so
        # the log panel keeps its room there).
        stop_row.visible = False
        log_panel.visible = False
        content_area.expand = True

        if not stats_store.tem_dados():
            content_area.content = ft.Column(
                [
                    _stats_header("ESTATISTICAS"),
                    ft.Container(
                        content=ft.Text(
                            "Ainda sem dados. Aceita rotas para comecar a recolher estatisticas.",
                            size=11, color="#6a8099", font_family="monospace",
                        ),
                        padding=20,
                    ),
                ],
                spacing=8,
            )
            ui_queue.put(("refresh",))
            return

        eventos = stats_store.load_events()
        dinheiro = stats_store.money_per_day(days=10, events=eventos)
        viagens = stats_store.trips_per_day(days=10, events=eventos)
        # No events= here: best_hours() then reads its compacted long-term
        # aggregate too (see stats_store.compactar()), so old data folded
        # away from the raw log still counts toward "Melhores Horas".
        horas = stats_store.best_hours(top=5)

        content_area.content = ft.Column(
            [
                _stats_header("ESTATISTICAS"),
                _stats_section(
                    "DINHEIRO / DIA (10 DIAS)", "#4a9eca",
                    lambda on_sel: _grafico_linha(
                        dinheiro, "#4a9eca",
                        formatar_valor=transport_bot.formatar_euros,
                        on_selecionar=on_sel,
                    ),
                    "Toca num ponto para veres o valor.",
                ),
                _stats_section(
                    "VIAGENS ACEITES / DIA", "#3dba6f",
                    lambda on_sel: _grafico_colunas(
                        viagens, "#3dba6f", on_selecionar=on_sel,
                    ),
                    "Toca numa coluna para veres o valor.",
                ),
                _stats_section(
                    "MELHORES HORAS (LUCRO MEDIO)", "#f0c95a",
                    lambda on_sel: _grafico_colunas(
                        [(label, media) for label, media, _contagem in horas],
                        "#f0c95a",
                        formatar_valor=lambda v: transport_bot.formatar_euros(round(v)),
                        on_selecionar=on_sel,
                    ),
                    "Toca numa coluna para veres o valor.",
                ),
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
        )
        ui_queue.put(("refresh",))

    def show_main_page():
        stop_row.visible = True
        log_panel.visible = True
        content_area.expand = False
        content_area.content = ft.Column(
            [
                ft.Row(
                    [
                        vehicle_menu_button("ships"),
                        vehicle_menu_button("planes"),
                    ],
                    spacing=8,
                ),
                status_summary_row(),
                ft.Container(height=1, bgcolor="#0f1a28",
                             margin=ft.Margin(left=0, top=2, right=0, bottom=2)),
                menu_button("RETOMAR GERAL", ft.Icons.PLAY_ARROW, "#3dba6f",
                            lambda e: run_general_action("resume")),
                menu_button("DESCARREGAR GERAL", ft.Icons.DOWNLOAD, "#e0873a",
                            lambda e: run_general_action("unload")),
                menu_button("ROTAS GERAIS", ft.Icons.ALT_ROUTE, "#4a9eca",
                            lambda e: run_general_action("routes")),
                ft.Container(height=1, bgcolor="#0f1a28",
                             margin=ft.Margin(left=0, top=2, right=0, bottom=2)),
                menu_button("ESTATISTICAS", ft.Icons.BAR_CHART, "#f0c95a",
                            lambda e: show_stats_page()),
            ],
            spacing=8,
        )
        ui_queue.put(("refresh",))

    def show_vehicle_page(vehicle_key):
        stop_row.visible = True
        log_panel.visible = True
        content_area.expand = False
        vehicle = vehicles[vehicle_key]
        menu_buttons = [
            menu_button("RETOMAR", ft.Icons.PLAY_ARROW, "#3dba6f",
                        lambda e: run_vehicle_action(vehicle_key, "resume")),
            menu_button("DESCARREGAR", ft.Icons.DOWNLOAD, "#e0873a",
                        lambda e: run_vehicle_action(vehicle_key, "unload")),
            menu_button("ROTAS", ft.Icons.ALT_ROUTE, "#4a9eca",
                        lambda e: run_vehicle_action(vehicle_key, "routes")),
            menu_button("COMPRAR", ft.Icons.ADD_SHOPPING_CART, "#9b6fd4",
                        lambda e: run_vehicle_action(vehicle_key, "buy")),
        ]
        if vehicle_key == "planes":
            menu_buttons.append(
                menu_button("UPGRADE", ft.Icons.UPGRADE, "#f0c95a",
                            lambda e: run_vehicle_action(vehicle_key, "upgrade"))
            )
        content_area.content = ft.Column(
            [
                ft.Row(
                    [
                        ft.Container(
                            content=ft.Icon(ft.Icons.ARROW_BACK, size=18,
                                            color="#9ab0c8"),
                            on_click=lambda e: show_main_page(),
                            bgcolor="#0a1020",
                            border_radius=8,
                            padding=10,
                            border=ft.Border(
                                left=ft.BorderSide(1, "#162035"),
                                top=ft.BorderSide(1, "#162035"),
                                right=ft.BorderSide(1, "#162035"),
                                bottom=ft.BorderSide(1, "#162035"),
                            ),
                            ink=True,
                        ),
                        ft.Icon(vehicle["icon"], size=22, color=vehicle["color"]),
                        ft.Text(vehicle["label"], size=14, weight="bold",
                                color=vehicle["color"], font_family="monospace",
                                expand=True),
                        total_texts[vehicle_key],
                    ],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                route_settings_section(vehicle_key),
                *menu_buttons,
            ],
            spacing=8,
        )
        ui_queue.put(("refresh",))

    # Global chrome shared by every page except Estatisticas (which hides
    # both to give the charts more room -- see show_stats_page/show_main_page/
    # show_vehicle_page). Named here so their .visible can be toggled. Must
    # be defined before show_main_page() runs below: that closure reads
    # stop_row/log_panel as free variables, which Python only resolves once
    # they're actually bound in this enclosing scope.
    stop_row = ft.Container(
        content=ft.Row(
            [
                ft.Container(expand=True, height=1, bgcolor="#0f1a28"),
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.STOP, size=11,
                                    color="#8b2020"),
                            ft.Text("STOP", size=9, weight="bold",
                                    color="#8b2020",
                                    font_family="monospace"),
                        ],
                        spacing=5,
                    ),
                    on_click=abortar_comando,
                    bgcolor="#120808",
                    border_radius=6,
                    padding=ft.Padding(left=12, top=5, right=12, bottom=5),
                    border=ft.Border(
                        left=ft.BorderSide(1, "#2a0f0f"),
                        top=ft.BorderSide(1, "#2a0f0f"),
                        right=ft.BorderSide(1, "#2a0f0f"),
                        bottom=ft.BorderSide(1, "#2a0f0f"),
                    ),
                    ink=True,
                ),
                ft.Container(expand=True, height=1, bgcolor="#0f1a28"),
            ],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=ft.Padding(left=10, top=0, right=10, bottom=0),
    )

    log_panel = ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Container(width=6, height=6, bgcolor="#ff5f57",
                                     border_radius=3),
                        ft.Container(width=6, height=6, bgcolor="#febc2e",
                                     border_radius=3),
                        ft.Container(width=6, height=6, bgcolor="#28c840",
                                     border_radius=3),
                        ft.Text("LOG", size=9, color="#2a3f55",
                                font_family="monospace"),
                    ],
                    spacing=5,
                ),
                ft.Container(
                    content=log_lines,
                    expand=True,
                    bgcolor="#040810",
                    border_radius=6,
                    padding=6,
                ),
            ],
            spacing=6,
            expand=True,
        ),
        bgcolor="#080c14",
        border_radius=10,
        padding=10,
        border=ft.Border(
            left=ft.BorderSide(1, "#0f1a28"),
            top=ft.BorderSide(1, "#0f1a28"),
            right=ft.BorderSide(1, "#0f1a28"),
            bottom=ft.BorderSide(1, "#0f1a28"),
        ),
        margin=ft.Margin(left=10, top=0, right=10, bottom=10),
        expand=True,
    )

    show_main_page()

    page.add(
        ft.Column(
            [
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Column(
                                [
                                    ft.Text("FLEET MANAGER", size=16, weight="bold",
                                            color="#4a9eca", font_family="monospace"),
                                    ft.Text("FLEET AUTOMATION MANAGER", size=8,
                                            color="#1e3a55", font_family="monospace"),
                                ],
                                spacing=0,
                                expand=True,
                            ),
                            ft.Column(
                                [
                                    ft.Row([status_dot, status_text], spacing=5),
                                    ft.Container(
                                        content=ft.Row(
                                            [
                                                ft.Icon(ft.Icons.FINGERPRINT, size=11,
                                                        color="#3d4f6a"),
                                                ft.Text("LOGIN", size=9, color="#3d4f6a",
                                                        font_family="monospace"),
                                            ],
                                            spacing=4,
                                        ),
                                        on_click=run_login,
                                        bgcolor="#0a1020",
                                        border_radius=6,
                                        padding=ft.Padding(left=8, top=5,
                                                           right=8, bottom=5),
                                        border=ft.Border(
                                            left=ft.BorderSide(1, "#162035"),
                                            top=ft.BorderSide(1, "#162035"),
                                            right=ft.BorderSide(1, "#162035"),
                                            bottom=ft.BorderSide(1, "#162035"),
                                        ),
                                        ink=True,
                                    ),
                                ],
                                spacing=5,
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    padding=ft.Padding(left=14, top=38, right=14, bottom=10),
                    bgcolor="#080c14",
                    border=ft.Border(bottom=ft.BorderSide(1, "#0f1a28")),
                ),
                content_area,
                progress_panel,
                stop_row,
                log_panel,
            ],
            spacing=0,
            expand=True,
        )
    )

    def start_auto_login():
        time.sleep(0.5)
        if not try_begin_operation():
            return
        gui_logger("A iniciar login automatico...", "info")
        ui_queue.put(("loading",))
        transport_bot.abort_event.clear()
        try:
            login_and_update_stats()
        finally:
            end_operation()

    threading.Thread(target=start_auto_login, daemon=True).start()


if __name__ == "__main__":
    ft.app(main)
