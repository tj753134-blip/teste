#!/usr/bin/env python3
"""
Relógio Completo — Tema Escuro Minimalista
Compatível com Windows e Linux
Funcionalidades: Relógio, Alarme, Temporizador, Cronômetro, Calendário com Eventos
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import subprocess
import os
import sys
import platform
import calendar
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

try:
    import requests
    REQUESTS_OK = True
except ImportError:
    REQUESTS_OK = False

try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_OK = True
except Exception:
    TRAY_OK = False

# ─────────────────────────── CONFIGURAÇÕES VISUAIS ────────────────────────────
BG        = "#0a0a0a"
BG2       = "#111111"
BG3       = "#1a1a1a"
ACCENT    = "#00e5ff"
ACCENT2   = "#ff4081"
TEXT      = "#e8e8e8"
TEXT_DIM  = "#555555"
GREEN     = "#00e676"
ORANGE    = "#ff9100"
RED       = "#ff1744"

FONT_CLOCK  = ("Courier New", 56, "bold")
FONT_TAB    = ("Courier New", 11, "bold")
FONT_LABEL  = ("Courier New", 12)
FONT_SMALL  = ("Courier New", 10)
FONT_BIG    = ("Courier New", 14, "bold")
FONT_STATUS = ("Courier New", 11)
FONT_WORLD_TIME = ("Courier New", 22, "bold")
FONT_WORLD_CITY = ("Courier New", 11, "bold")

MESES_PT = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
            "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]
DIAS_SEMANA_PT = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

# ───────────────────────── RELÓGIO MUNDIAL ────────────────────────────────────
WORLD_CITIES = [
    ("Luanda",      "Africa/Luanda"),
    ("Lisboa",      "Europe/Lisbon"),
    ("Nova Iorque", "America/New_York"),
    ("Londres",     "Europe/London"),
    ("Tóquio",      "Asia/Tokyo"),
    ("Brasília",    "America/Sao_Paulo"),
]

# ────────────────────── API DE JOGOS DO MUNDIAL (TheSportsDB) ────────────────
SPORTSDB_KEY      = "123"   # chave pública de teste, sem necessidade de registo
SPORTSDB_URL      = f"https://www.thesportsdb.com/api/v1/json/{SPORTSDB_KEY}/eventsday.php"
MUNDIAL_LEAGUE_ID = "4429"  # FIFA World Cup (TheSportsDB)
mundial_last_fetch = None
mundial_auto_ids    = set()  # ids de eventos já criados automaticamente

# ─────────────────────────────── ESTADO GLOBAL ────────────────────────────────
alarm_time        = None
alarm_active      = False
alarm_stop_event  = threading.Event()

timer_running     = False
timer_seconds     = 0
timer_thread      = None
timer_stop_event  = threading.Event()

stopwatch_running = False
stopwatch_elapsed = 0.0
stopwatch_thread  = None
stopwatch_stop    = threading.Event()

calendar_events   = []   # lista de dicts: {id, date, time_str, label, triggered}
event_id_counter  = [0]

# Protege calendar_events / mundial_auto_ids / event_id_counter, que são
# lidos e escritos tanto pela thread do relógio como pela do Mundial e pela
# UI (thread principal).
state_lock        = threading.Lock()


# ──────────────────────────────── UTILITÁRIOS ─────────────────────────────────
IS_WINDOWS = platform.system() == "Windows"

if IS_WINDOWS:
    try:
        import winsound
        WINSOUND_OK = True
    except ImportError:
        WINSOUND_OK = False
else:
    WINSOUND_OK = False


def _beep_linux():
    """Toca um beep gerando PCM RAW e enviando para aplay (Linux)."""
    try:
        sample_rate = 44100
        duration    = 0.6
        freq        = 880
        import struct, math
        n_samples = int(sample_rate * duration)
        data = bytes()
        for i in range(n_samples):
            val = int(32767 * math.sin(2 * math.pi * freq * i / sample_rate))
            data += struct.pack('<h', val)
        proc = subprocess.Popen(
            ["aplay", "-r", str(sample_rate), "-f", "S16_LE", "-c", "1", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        proc.communicate(data)
    except Exception:
        pass


def _beep_windows():
    """Toca um beep usando winsound (Windows)."""
    try:
        winsound.Beep(880, 600)  # frequência 880Hz, 600ms — igual ao som do Linux
    except Exception:
        try:
            # Fallback: som de sistema padrão, caso Beep() falhe (ex: sem alto-falante PC)
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass


def beep():
    """Toca um beep — usa winsound no Windows e aplay no Linux."""
    def _play():
        if IS_WINDOWS and WINSOUND_OK:
            _beep_windows()
        else:
            _beep_linux()
    threading.Thread(target=_play, daemon=True).start()


def beep_loop(stop_event, count=8):
    for _ in range(count):
        if stop_event.is_set():
            break
        beep()
        time.sleep(0.7)


def set_status(msg, color=ACCENT):
    status_var.set(msg)
    status_label.config(fg=color)


def validate_hhmm(s):
    parts = s.strip().split(":")
    if len(parts) != 2:
        return False
    try:
        h, m = int(parts[0]), int(parts[1])
        return 0 <= h <= 23 and 0 <= m <= 59
    except ValueError:
        return False


def validate_date(day, month, year):
    try:
        date(int(year), int(month), int(day))
        return True
    except (ValueError, TypeError):
        return False


tray_icon = None


def resource_path(filename):
    """Resolve o caminho de um recurso (ex: ícone), tanto a correr do código
    fonte como já empacotado num executável PyInstaller (--onefile)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, filename)


def make_tray_image():
    """Carrega o ícone fixo do relógio para a bandeja do sistema.
    Se o ficheiro não existir por algum motivo, desenha um ícone simples
    como último recurso, para o programa nunca falhar por causa disto."""
    try:
        return Image.open(resource_path("icon.png")).convert("RGBA")
    except Exception:
        size = 64
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse((4, 4, size - 4, size - 4), fill=(10, 10, 10, 255),
                     outline=(0, 229, 255, 255), width=4)
        cx, cy = size // 2, size // 2
        draw.line((cx, cy, cx, cy - 18), fill=(0, 229, 255, 255), width=3)
        draw.line((cx, cy, cx + 12, cy + 6), fill=(0, 229, 255, 255), width=3)
        return img


def show_window(icon=None, item=None):
    root.after(0, lambda: (root.deiconify(), root.lift(), root.focus_force()))


def quit_app(icon=None, item=None):
    if tray_icon:
        tray_icon.stop()
    root.after(0, root.destroy)
    os._exit(0)


def hide_to_tray():
    """Chamado ao clicar no X — esconde a janela em vez de terminar o processo."""
    if not TRAY_OK:
        # Sem suporte de bandeja disponível no sistema: fecha normalmente.
        quit_app()
        return
    root.withdraw()
    set_status("ℹ Programa minimizado para a bandeja do sistema.", TEXT_DIM)


def start_tray_icon():
    """Cria e corre o ícone da bandeja numa thread separada."""
    global tray_icon
    if not TRAY_OK:
        return
    menu = pystray.Menu(
        pystray.MenuItem("Mostrar Relógio", show_window, default=True),
        pystray.MenuItem("Sair", quit_app),
    )
    tray_icon = pystray.Icon("relogio", make_tray_image(), "Relógio", menu)
    tray_icon.run()



def fetch_mundial_for_date(target_date):
    """Consulta a TheSportsDB e devolve lista de jogos do Mundial para um dia específico.

    Devolve sempre uma lista (vazia em caso de erro), mas actualiza o status
    com uma mensagem específica sobre o que correu mal, em vez de falhar
    silenciosamente.
    """
    if not REQUESTS_OK:
        return []
    date_str = target_date.strftime("%Y-%m-%d")
    try:
        resp = requests.get(
            SPORTSDB_URL,
            params={"d": date_str, "l": MUNDIAL_LEAGUE_ID},
            timeout=6,
        )
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError:
            root.after(0, lambda: set_status(
                "⚠ Resposta inválida da API de jogos (não é JSON).", ORANGE))
            return []

        events = data.get("events") or []
        jogos = []
        for ev in events:
            try:
                h, m = ev["strTime"].split(":")[:2]
            except Exception:
                continue
            jogos.append({
                "id":    ev.get("idEvent"),
                "time":  f"{int(h):02d}:{int(m):02d}",
                "home":  ev.get("strHomeTeam", "?"),
                "away":  ev.get("strAwayTeam", "?"),
            })
        return jogos
    except requests.exceptions.Timeout:
        root.after(0, lambda: set_status(
            "⚠ Tempo esgotado ao contactar a API de jogos.", ORANGE))
        return []
    except requests.exceptions.ConnectionError:
        root.after(0, lambda: set_status(
            "⚠ Sem ligação à internet para buscar jogos do Mundial.", ORANGE))
        return []
    except requests.exceptions.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        root.after(0, lambda c=code: set_status(
            f"⚠ API de jogos respondeu com erro {c}.", ORANGE))
        return []
    except Exception:
        root.after(0, lambda: set_status(
            "⚠ Erro inesperado ao buscar jogos do Mundial.", ORANGE))
        return []


def auto_schedule_mundial(jogos, target_date):
    """Cria automaticamente eventos de alarme 10 min antes de cada jogo, num dia específico."""
    added = 0
    with state_lock:
        for j in jogos:
            if j["id"] in mundial_auto_ids:
                continue
            try:
                hh, mm = map(int, j["time"].split(":"))
            except ValueError:
                continue
            kickoff = datetime.combine(target_date, datetime.min.time()).replace(hour=hh, minute=mm)
            aviso = kickoff - timedelta(minutes=10)

            event_id_counter[0] += 1
            ev = {
                "id":          event_id_counter[0],
                "sportsdb_id": j["id"],
                "date":        target_date,
                "time_str":    aviso.strftime("%H:%M"),
                "label":       f"⚽ {j['home']} x {j['away']}",
                "triggered":   False,
            }
            calendar_events.append(ev)
            mundial_auto_ids.add(j["id"])
            added += 1
    return added


def mundial_watcher_loop():
    """Thread em background: actualiza jogos do Mundial periodicamente (só hoje)."""
    global mundial_last_fetch
    while True:
        jogos = fetch_mundial_for_date(date.today())
        if jogos:
            added = auto_schedule_mundial(jogos, date.today())
            mundial_last_fetch = datetime.now()
            if added:
                root.after(0, refresh_event_list)
                root.after(0, lambda n=added: set_status(
                    f"⚽ {n} jogo(s) do Mundial agendado(s) automaticamente", GREEN))
        time.sleep(1800)  # actualiza a cada 30 minutos


def refresh_mundial_offset(days_offset=0):
    """Botão manual: busca jogos de hoje (+0), amanhã (+1), depois de amanhã (+2), etc."""
    target_date = date.today() + timedelta(days=days_offset)
    label_dia = {
        0: "hoje",
        1: "de amanhã",
        2: "de depois de amanhã",
    }.get(days_offset, f"de {target_date.strftime('%d/%m')}")

    def _run():
        jogos = fetch_mundial_for_date(target_date)
        if not jogos:
            root.after(0, lambda: set_status(
                f"⚠ Sem jogos {label_dia} ou sem ligação à internet", ORANGE))
            return
        added = auto_schedule_mundial(jogos, target_date)
        root.after(0, refresh_event_list)
        if added:
            root.after(0, lambda: set_status(
                f"⚽ {added} jogo(s) {label_dia} agendado(s)!", GREEN))
        else:
            root.after(0, lambda: set_status(
                f"✓ Jogos {label_dia} já estavam agendados", ACCENT))
    threading.Thread(target=_run, daemon=True).start()




def update_clock():
    while True:
        now = datetime.now()
        clock_var.set(now.strftime("%H:%M:%S"))
        date_var.set(now.strftime("%a, %d %b %Y"))
        check_alarm(now)
        check_calendar_events(now)
        update_world_clocks()
        time.sleep(0.5)


# ───────────────────────────────── ALARME ─────────────────────────────────────
def check_alarm(now):
    global alarm_active, alarm_time
    if alarm_time and not alarm_active:
        try:
            h, m = map(int, alarm_time.split(":"))
        except ValueError:
            return
        alarm_dt = now.replace(hour=h, minute=m, second=0, microsecond=0)
        # Tolerante a pequenos atrasos: dispara se "now" já passou da hora marcada,
        # mas ainda dentro de uma janela de 60s (evita disparo tardio incorrecto
        # caso o programa fique preso/atrasado por muito tempo).
        delta = (now - alarm_dt).total_seconds()
        if 0 <= delta < 60:
            alarm_active = True
            alarm_stop_event.clear()
            set_status(f"🔔 ALARME DISPARADO! {alarm_time}", RED)
            threading.Thread(target=beep_loop, args=(alarm_stop_event,), daemon=True).start()
            root.after(0, flash_alarm)


def flash_alarm():
    if alarm_active:
        cur = clock_label.cget("fg")
        clock_label.config(fg=RED if cur != RED else ACCENT)
        root.after(400, flash_alarm)
    else:
        clock_label.config(fg=ACCENT)


def set_alarm():
    global alarm_time, alarm_active
    val = alarm_entry.get().strip()
    if not validate_hhmm(val):
        set_status("⚠  Formato inválido. Use HH:MM", ORANGE)
        return
    alarm_time   = val
    alarm_active = False
    alarm_stop_event.set()
    set_status(f"✓ Alarme definido: {alarm_time}", GREEN)


def stop_alarm():
    global alarm_active, alarm_time
    alarm_active = False
    alarm_time   = None
    alarm_stop_event.set()
    clock_label.config(fg=ACCENT)
    set_status("Alarme parado.", TEXT_DIM)


# ─────────────────────────────── TEMPORIZADOR ─────────────────────────────────
def start_timer():
    global timer_running, timer_seconds, timer_thread
    if timer_running:
        return
    try:
        secs = int(timer_entry.get().strip())
        if secs <= 0:
            raise ValueError
    except ValueError:
        set_status("⚠  Informe segundos válidos (> 0)", ORANGE)
        return
    timer_seconds = secs
    timer_running = True
    timer_stop_event.clear()
    timer_thread = threading.Thread(target=_run_timer, daemon=True)
    timer_thread.start()
    set_status(f"⏱ Temporizador: {secs}s iniciado", ACCENT)


def _run_timer():
    global timer_running, timer_seconds
    while timer_seconds > 0 and not timer_stop_event.is_set():
        root.after(0, lambda s=timer_seconds: timer_var.set(f"{s:04d}s"))
        time.sleep(1)
        timer_seconds -= 1
    if not timer_stop_event.is_set():
        root.after(0, lambda: timer_var.set("0000s"))
        root.after(0, lambda: set_status("⏱ TEMPO ESGOTADO!", RED))
        beep_loop(timer_stop_event, count=5)
    timer_running = False


def stop_timer():
    global timer_running
    timer_running = False
    timer_stop_event.set()
    set_status("Temporizador parado.", TEXT_DIM)


def reset_timer():
    stop_timer()
    timer_var.set("0000s")
    timer_entry.delete(0, tk.END)


# ─────────────────────────────── CRONÔMETRO ──────────────────────────────────
def start_stopwatch():
    global stopwatch_running, stopwatch_thread
    if stopwatch_running:
        return
    stopwatch_running = True
    stopwatch_stop.clear()
    stopwatch_thread = threading.Thread(target=_run_stopwatch, daemon=True)
    stopwatch_thread.start()
    set_status("▶ Cronômetro iniciado", GREEN)


def _run_stopwatch():
    global stopwatch_elapsed
    start = time.time() - stopwatch_elapsed
    while stopwatch_running and not stopwatch_stop.is_set():
        stopwatch_elapsed = time.time() - start
        e = stopwatch_elapsed
        h = int(e // 3600)
        m = int((e % 3600) // 60)
        s = int(e % 60)
        ms = int((e - int(e)) * 100)
        root.after(0, lambda t=f"{h:02d}:{m:02d}:{s:02d}.{ms:02d}": sw_var.set(t))
        time.sleep(0.05)


def pause_stopwatch():
    global stopwatch_running
    stopwatch_running = False
    stopwatch_stop.set()
    set_status("⏸ Cronômetro pausado", ORANGE)


def reset_stopwatch():
    global stopwatch_running, stopwatch_elapsed
    stopwatch_running = False
    stopwatch_stop.set()
    stopwatch_elapsed = 0.0
    sw_var.set("00:00:00.00")
    set_status("↺ Cronômetro zerado", TEXT_DIM)


# ────────────────────────── CALENDÁRIO / EVENTOS ─────────────────────────────
def add_event():
    if cal_selected_date is None:
        set_status("⚠  Selecione um dia no calendário", ORANGE)
        return
    t_str = cal_time.get().strip()
    label = cal_label.get().strip() or "Evento"

    if not validate_hhmm(t_str):
        set_status("⚠  Hora inválida. Use HH:MM", ORANGE)
        return

    with state_lock:
        event_id_counter[0] += 1
        ev = {
            "id":        event_id_counter[0],
            "date":      cal_selected_date,
            "time_str":  t_str,
            "label":     label,
            "triggered": False,
        }
        calendar_events.append(ev)
    refresh_event_list()
    set_status(f"✓ Evento '{label}' adicionado em {cal_selected_date.strftime('%d/%m/%Y')}", GREEN)
    cal_label.delete(0, tk.END)


def remove_selected_event():
    sel = event_listbox.curselection()
    if not sel:
        set_status("Selecione um evento para remover.", ORANGE)
        return
    idx = sel[0]
    with state_lock:
        if 0 <= idx < len(calendar_events):
            ev = calendar_events.pop(idx)
            # Se era um jogo do Mundial agendado automaticamente, esquece o ID
            # para que volte a ser proposto na próxima actualização.
            sdb_id = ev.get("sportsdb_id")
            if sdb_id is not None:
                mundial_auto_ids.discard(sdb_id)
        else:
            ev = None
    if ev is not None:
        refresh_event_list()
        set_status(f"Evento '{ev['label']}' removido.", TEXT_DIM)


def refresh_event_list():
    with state_lock:
        snapshot = list(calendar_events)
    event_listbox.delete(0, tk.END)
    for ev in snapshot:
        status = "✓" if ev["triggered"] else "○"
        line = f"{status} {ev['date'].strftime('%d/%m/%Y')} {ev['time_str']}  {ev['label']}"
        event_listbox.insert(tk.END, line)
        if ev["triggered"]:
            event_listbox.itemconfig(tk.END, fg=TEXT_DIM)
        else:
            event_listbox.itemconfig(tk.END, fg=TEXT)


def check_calendar_events(now):
    changed = False
    with state_lock:
        snapshot = list(calendar_events)
    for ev in snapshot:
        if ev["triggered"]:
            continue
        try:
            hh, mm = map(int, ev["time_str"].split(":"))
        except ValueError:
            continue
        ev_dt = datetime.combine(ev["date"], datetime.min.time()).replace(hour=hh, minute=mm)
        # Janela de tolerância de 60s, igual ao alarme — evita perder o evento
        # caso a thread do relógio atrase momentaneamente.
        delta = (now - ev_dt).total_seconds()
        if 0 <= delta < 60:
            with state_lock:
                ev["triggered"] = True
            changed = True
            lbl = ev["label"]
            root.after(0, lambda l=lbl: set_status(f"📅 EVENTO: {l}", ACCENT2))
            threading.Thread(target=beep_loop,
                             args=(threading.Event(),), daemon=True).start()
    if changed:
        root.after(0, refresh_event_list)


# ────────────────────────── RELÓGIO MUNDIAL (ABA) ─────────────────────────────
world_city_var = None   # cidade actualmente seleccionada no dropdown
world_time_var = None   # hora exibida no relógio grande
world_date_var = None   # data (com desfasamento de dia, se aplicável) na cidade seleccionada


def build_world_tab(tab):
    global world_city_var, world_time_var, world_date_var

    section(tab, "RELÓGIO MUNDIAL")

    world_time_var = tk.StringVar(value="--:--:--")
    world_date_var = tk.StringVar(value="")

    tk.Label(tab, textvariable=world_date_var, font=FONT_SMALL,
             bg=BG, fg=TEXT_DIM).pack(pady=(10, 0))
    tk.Label(tab, textvariable=world_time_var, font=FONT_CLOCK,
             bg=BG, fg=ACCENT).pack(pady=(4, 10))

    city_names = [c for c, _ in WORLD_CITIES]
    world_city_var = tk.StringVar(value=city_names[0])

    picker = frame(tab)
    tk.Label(picker, text="Cidade:", font=FONT_LABEL, bg=BG2, fg=TEXT_DIM).pack(side=tk.LEFT, padx=6)
    combo = ttk.Combobox(
        picker, textvariable=world_city_var, values=city_names,
        state="readonly", font=FONT_LABEL, width=16,
    )
    combo.pack(side=tk.LEFT, padx=4)
    combo.bind("<<ComboboxSelected>>", lambda e: update_world_clocks())
    picker.pack(pady=6)

    sep(tab)
    section(tab, "ALARME DE JOGOS DO MUNDIAL")

    info = tk.Label(
        tab,
        text="Hoje actualiza automaticamente a cada 30 min.\n"
             "Usa os botões para agendar jogos de dias seguintes.",
        font=FONT_SMALL, bg=BG, fg=TEXT_DIM, justify="center",
    )
    info.pack(pady=(4, 8))

    f = frame(tab)
    btn(f, "⚽ HOJE",   lambda: refresh_mundial_offset(0), GREEN).pack(side=tk.LEFT, padx=3)
    btn(f, "+1 DIA",   lambda: refresh_mundial_offset(1), ACCENT).pack(side=tk.LEFT, padx=3)
    btn(f, "+2 DIAS",  lambda: refresh_mundial_offset(2), ACCENT).pack(side=tk.LEFT, padx=3)
    btn(f, "+3 DIAS",  lambda: refresh_mundial_offset(3), ACCENT).pack(side=tk.LEFT, padx=3)
    f.pack(pady=4)

    if not REQUESTS_OK:
        tk.Label(
            tab,
            text="⚠ Biblioteca 'requests' não encontrada — função de jogos desativada.",
            font=FONT_SMALL, bg=BG, fg=ORANGE,
        ).pack(pady=6)



WORLD_TZ_BY_CITY = dict(WORLD_CITIES)


def update_world_clocks():
    if world_city_var is None:
        return  # aba ainda não construída
    city = world_city_var.get()
    tz = WORLD_TZ_BY_CITY.get(city)
    if not tz:
        return
    try:
        now_utc = datetime.now(ZoneInfo("UTC"))
        local = now_utc.astimezone(ZoneInfo(tz))
        world_time_var.set(local.strftime("%H:%M:%S"))
        world_date_var.set(f"{city} — {local.strftime('%a, %d %b %Y')}")
    except Exception:
        world_time_var.set("--:--:--")
        world_date_var.set(city)



def build_clock_tab(tab):
    global clock_var, date_var, clock_label

    clock_var = tk.StringVar(value="--:--:--")
    date_var  = tk.StringVar(value="")

    tk.Label(tab, textvariable=date_var, font=FONT_SMALL,
             bg=BG, fg=TEXT_DIM).pack(pady=(30, 0))

    clock_label = tk.Label(tab, textvariable=clock_var, font=FONT_CLOCK,
                           bg=BG, fg=ACCENT)
    clock_label.pack(pady=10)

    sep(tab)

    # ── Alarme ──
    section(tab, "ALARME")
    f = frame(tab)
    tk.Label(f, text="HH:MM", font=FONT_SMALL, bg=BG2, fg=TEXT_DIM).pack(side=tk.LEFT, padx=6)
    global alarm_entry
    alarm_entry = entry(f, width=8)
    alarm_entry.pack(side=tk.LEFT, padx=4)
    btn(f, "DEFINIR",  set_alarm,  ACCENT).pack(side=tk.LEFT, padx=4)
    btn(f, "PARAR",    stop_alarm, RED).pack(side=tk.LEFT, padx=4)
    f.pack(pady=6)


def build_timer_tab(tab):
    global timer_var

    timer_var = tk.StringVar(value="0000s")
    tk.Label(tab, textvariable=timer_var, font=FONT_CLOCK,
             bg=BG, fg=ORANGE).pack(pady=(40, 10))

    sep(tab)
    section(tab, "TEMPORIZADOR")

    f = frame(tab)
    tk.Label(f, text="Segundos:", font=FONT_LABEL, bg=BG2, fg=TEXT_DIM).pack(side=tk.LEFT, padx=6)
    global timer_entry
    timer_entry = entry(f, width=8)
    timer_entry.pack(side=tk.LEFT, padx=4)
    f.pack(pady=6)

    f2 = frame(tab)
    btn(f2, "▶ INICIAR",  start_timer, GREEN).pack(side=tk.LEFT, padx=4)
    btn(f2, "■ PARAR",    stop_timer,  RED).pack(side=tk.LEFT, padx=4)
    btn(f2, "↺ RESETAR",  reset_timer, TEXT_DIM).pack(side=tk.LEFT, padx=4)
    f2.pack(pady=6)


def build_stopwatch_tab(tab):
    global sw_var

    sw_var = tk.StringVar(value="00:00:00.00")
    tk.Label(tab, textvariable=sw_var, font=FONT_CLOCK,
             bg=BG, fg=GREEN).pack(pady=(40, 10))

    sep(tab)
    section(tab, "CRONÔMETRO")

    f = frame(tab)
    btn(f, "▶ INICIAR", start_stopwatch, GREEN).pack(side=tk.LEFT, padx=4)
    btn(f, "⏸ PAUSAR",  pause_stopwatch, ORANGE).pack(side=tk.LEFT, padx=4)
    btn(f, "↺ ZERAR",   reset_stopwatch, RED).pack(side=tk.LEFT, padx=4)
    f.pack(pady=10)


# Estado do calendário visual (mês/ano em exibição e dia seleccionado)
cal_view_year     = None
cal_view_month    = None
cal_selected_date = None
cal_header_var    = None
cal_year_entry    = None
cal_grid_frame    = None


def render_calendar_grid():
    """(Re)desenha a grelha de dias do mês/ano actualmente em exibição."""
    for w in cal_grid_frame.winfo_children():
        w.destroy()

    cal_header_var.set(f"{MESES_PT[cal_view_month - 1]} {cal_view_year}")

    cal_obj = calendar.Calendar(firstweekday=0)  # semana começa em Segunda
    weeks = cal_obj.monthdayscalendar(cal_view_year, cal_view_month)
    today = date.today()

    for r, week in enumerate(weeks):
        for c, day in enumerate(week):
            if day == 0:
                tk.Label(cal_grid_frame, text="", bg=BG, width=4).grid(
                    row=r, column=c, padx=1, pady=1)
                continue

            this_date = date(cal_view_year, cal_view_month, day)
            is_selected = (cal_selected_date == this_date)
            is_today = (this_date == today)

            if is_selected:
                bgc, fg = ACCENT, BG
            elif is_today:
                bgc, fg = BG3, GREEN
            else:
                bgc, fg = BG2, TEXT

            b = tk.Button(
                cal_grid_frame, text=str(day), font=FONT_SMALL,
                bg=bgc, fg=fg, activebackground=BG3, activeforeground=ACCENT,
                relief=tk.FLAT, bd=0, width=4, cursor="hand2",
                command=lambda d=day: select_day(d),
            )
            b.grid(row=r, column=c, padx=1, pady=1)


def select_day(day):
    global cal_selected_date
    cal_selected_date = date(cal_view_year, cal_view_month, day)
    render_calendar_grid()


def change_month(delta):
    global cal_view_month, cal_view_year
    cal_view_month += delta
    if cal_view_month > 12:
        cal_view_month = 1
        cal_view_year += 1
    elif cal_view_month < 1:
        cal_view_month = 12
        cal_view_year -= 1
    cal_year_entry.delete(0, tk.END)
    cal_year_entry.insert(0, str(cal_view_year))
    render_calendar_grid()


def jump_to_year():
    global cal_view_year
    val = cal_year_entry.get().strip()
    try:
        y = int(val)
        if not (1 <= y <= 9999):
            raise ValueError
    except ValueError:
        set_status("⚠  Ano inválido (use 1–9999)", ORANGE)
        return
    cal_view_year = y
    render_calendar_grid()


def build_calendar_tab(tab):
    global cal_time, cal_label, event_listbox
    global cal_view_year, cal_view_month, cal_selected_date
    global cal_header_var, cal_year_entry, cal_grid_frame

    today = date.today()
    cal_view_year     = today.year
    cal_view_month    = today.month
    cal_selected_date = today

    section(tab, "NOVO EVENTO")

    # Navegação de mês/ano
    nav = frame(tab)
    btn(nav, "◀", lambda: change_month(-1), ACCENT).pack(side=tk.LEFT, padx=2)
    cal_header_var = tk.StringVar()
    tk.Label(nav, textvariable=cal_header_var, font=FONT_BIG, bg=BG2,
              fg=TEXT, width=16, anchor="center").pack(side=tk.LEFT, padx=6)
    btn(nav, "▶", lambda: change_month(1), ACCENT).pack(side=tk.LEFT, padx=2)

    tk.Label(nav, text="Ano:", font=FONT_SMALL, bg=BG2, fg=TEXT_DIM).pack(side=tk.LEFT, padx=(16, 2))
    cal_year_entry = entry(nav, width=6)
    cal_year_entry.insert(0, str(today.year))
    cal_year_entry.pack(side=tk.LEFT, padx=2)
    btn(nav, "IR", jump_to_year, ACCENT).pack(side=tk.LEFT, padx=4)
    nav.pack(pady=6)

    # Cabeçalho dos dias da semana
    week_hdr = tk.Frame(tab, bg=BG)
    for i, d in enumerate(DIAS_SEMANA_PT):
        tk.Label(week_hdr, text=d, font=FONT_SMALL, bg=BG,
                  fg=TEXT_DIM, width=4).grid(row=0, column=i, padx=1, pady=2)
    week_hdr.pack(pady=(6, 0))

    # Grelha de dias (clicável)
    cal_grid_frame = tk.Frame(tab, bg=BG)
    cal_grid_frame.pack(pady=2)
    render_calendar_grid()

    # Hora e label
    fh = frame(tab)
    tk.Label(fh, text="Hora HH:MM", font=FONT_SMALL, bg=BG2, fg=TEXT_DIM).pack(side=tk.LEFT, padx=3)
    cal_time = entry(fh, width=8)
    cal_time.pack(side=tk.LEFT, padx=2)
    tk.Label(fh, text="Descrição", font=FONT_SMALL, bg=BG2, fg=TEXT_DIM).pack(side=tk.LEFT, padx=6)
    cal_label = entry(fh, width=18)
    cal_label.pack(side=tk.LEFT, padx=2)
    fh.pack(pady=4)

    fb = frame(tab)
    btn(fb, "+ ADICIONAR",    add_event,              ACCENT).pack(side=tk.LEFT, padx=4)
    btn(fb, "✕ REMOVER SEL", remove_selected_event,  RED).pack(side=tk.LEFT, padx=4)
    fb.pack(pady=6)

    sep(tab)
    section(tab, "EVENTOS AGENDADOS")

    # Listbox de eventos
    lf = tk.Frame(tab, bg=BG3, bd=0)
    lf.pack(fill=tk.BOTH, expand=True, padx=20, pady=6)

    scrollbar = tk.Scrollbar(lf, bg=BG3, troughcolor=BG2, activebackground=ACCENT)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    event_listbox = tk.Listbox(
        lf,
        font=FONT_SMALL,
        bg=BG3,
        fg=TEXT,
        selectbackground=BG2,
        selectforeground=ACCENT,
        activestyle="none",
        relief=tk.FLAT,
        bd=0,
        highlightthickness=0,
        yscrollcommand=scrollbar.set,
    )
    event_listbox.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
    scrollbar.config(command=event_listbox.yview)


# ──────────────────────── WIDGETS UTILITÁRIOS ─────────────────────────────────
def frame(parent):
    return tk.Frame(parent, bg=BG2, padx=8, pady=4)


def sep(parent):
    tk.Frame(parent, bg=BG3, height=1).pack(fill=tk.X, padx=20, pady=8)


def section(parent, text):
    tk.Label(parent, text=text, font=FONT_TAB,
             bg=BG, fg=TEXT_DIM).pack(pady=(4, 0))


def entry(parent, width=12):
    e = tk.Entry(
        parent,
        font=FONT_LABEL,
        bg=BG3,
        fg=TEXT,
        insertbackground=ACCENT,
        relief=tk.FLAT,
        bd=4,
        highlightthickness=1,
        highlightcolor=ACCENT,
        highlightbackground=BG3,
        width=width,
    )
    return e


def btn(parent, text, command, color=ACCENT):
    return tk.Button(
        parent,
        text=text,
        command=command,
        font=FONT_BIG,
        bg=BG3,
        fg=color,
        activebackground=BG2,
        activeforeground=color,
        relief=tk.FLAT,
        bd=0,
        padx=14,
        pady=8,
        cursor="hand2",
    )


# ───────────────────────────────── MAIN ───────────────────────────────────────
def main():
    global root, status_var, status_label

    root = tk.Tk()
    root.title("RELÓGIO")
    root.configure(bg=BG)
    root.geometry("520x660")
    root.resizable(False, False)
    root.option_add("*tearOff", False)

    # Ícone da janela (barra de título / barra de tarefas)
    try:
        icon_img = tk.PhotoImage(file=resource_path("icon_64.png"))
        root.iconphoto(True, icon_img)
    except Exception:
        pass  # se o ficheiro não existir, segue com o ícone por defeito do sistema

    # ── Estilo do Notebook ──
    style = ttk.Style(root)
    style.theme_use("default")
    style.configure(
        "TNotebook",
        background=BG,
        borderwidth=0,
        tabmargins=[0, 0, 0, 0],
    )
    style.configure(
        "TNotebook.Tab",
        background=BG2,
        foreground=TEXT_DIM,
        font=FONT_TAB,
        padding=[16, 8],
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", BG3)],
        foreground=[("selected", ACCENT)],
    )
    style.configure("TFrame", background=BG)

    notebook = ttk.Notebook(root)
    notebook.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)

    tabs = {}
    for name in ["Relógio", "Timer", "Cronômetro", "Calendário", "Mundo"]:
        t = tk.Frame(notebook, bg=BG)
        notebook.add(t, text=f"  {name}  ")
        tabs[name] = t

    build_clock_tab(tabs["Relógio"])
    build_timer_tab(tabs["Timer"])
    build_stopwatch_tab(tabs["Cronômetro"])
    build_calendar_tab(tabs["Calendário"])
    build_world_tab(tabs["Mundo"])

    # ── Barra de Status ──
    status_bar = tk.Frame(root, bg=BG2, height=36)
    status_bar.pack(fill=tk.X, side=tk.BOTTOM)
    status_var = tk.StringVar(value="Sistema pronto.")
    status_label = tk.Label(
        status_bar,
        textvariable=status_var,
        font=FONT_STATUS,
        bg=BG2,
        fg=TEXT_DIM,
        anchor="w",
        padx=14,
    )
    status_label.pack(fill=tk.X, pady=6)

    # ── Thread do Relógio ──
    threading.Thread(target=update_clock, daemon=True).start()

    # ── Thread de busca automática dos jogos do Mundial ──
    if REQUESTS_OK:
        threading.Thread(target=mundial_watcher_loop, daemon=True).start()

    # ── Bandeja do sistema: ao fechar a janela, esconde em vez de terminar ──
    root.protocol("WM_DELETE_WINDOW", hide_to_tray)
    if TRAY_OK:
        threading.Thread(target=start_tray_icon, daemon=True).start()
    else:
        set_status("ℹ Bandeja do sistema indisponível neste ambiente.", TEXT_DIM)

    root.mainloop()


if __name__ == "__main__":
    main()