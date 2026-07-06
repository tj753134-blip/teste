#!/usr/bin/env python3
"""
Relógio Completo — Tema Escuro Minimalista
Compatível com Windows e Linux
Funcionalidades: Relógio, Alarme, Temporizador, Cronômetro, Calendário com Eventos
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import time
import subprocess
import os
import sys
import platform
import calendar
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

import persistence
import assistant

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

time_format_24h   = True
show_seconds      = True
beep_sound        = "default"
wakeword_enabled  = True
mic_permission    = None  # None = nunca perguntado; True/False = já decidido pelo usuário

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


BEEP_SOUND_OPTIONS = [
    ("Padrão", "default"),
    ("Curto", "short"),
    ("Longo", "long"),
    ("Duplo", "double"),
    ("Ascendente", "ascending"),
]
BEEP_SOUND_MAP = {label: value for label, value in BEEP_SOUND_OPTIONS}
BEEP_SOUND_LABELS = [label for label, _ in BEEP_SOUND_OPTIONS]


def _beep_linux_tone(freq, duration):
    try:
        sample_rate = 44100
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


def _beep_windows_tone(freq, duration):
    try:
        winsound.Beep(freq, int(duration * 1000))
    except Exception:
        try:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass


def play_beep_variant(sound_name):
    # If sound_name is a path to a file, try to play it
    try:
        if isinstance(sound_name, str) and os.path.isfile(sound_name):
            if IS_WINDOWS and WINSOUND_OK:
                try:
                    winsound.PlaySound(sound_name, winsound.SND_FILENAME | winsound.SND_ASYNC)
                    return
                except Exception:
                    pass
            # Try common Linux players non-blocking
            for player in ("aplay", "paplay", "ffplay", "play"):
                try:
                    subprocess.Popen([player, sound_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
                except Exception:
                    continue

    except Exception:
        pass

    # Fallback to synthesized tones
    if sound_name == "short":
        patterns = [(880, 0.18)]
    elif sound_name == "long":
        patterns = [(880, 0.9)]
    elif sound_name == "double":
        patterns = [(880, 0.18), (880, 0.18)]
    elif sound_name == "ascending":
        patterns = [(520, 0.12), (660, 0.12), (880, 0.16)]
    else:
        patterns = [(880, 0.6)]

    for idx, (freq, duration) in enumerate(patterns):
        if IS_WINDOWS and WINSOUND_OK:
            _beep_windows_tone(freq, duration)
        else:
            _beep_linux_tone(freq, duration)
        if idx < len(patterns) - 1:
            time.sleep(0.12)


def beep():
    """Toca um beep — usa winsound no Windows e aplay no Linux."""
    def _play():
        play_beep_variant(beep_sound)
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
voice_button = None
settings_window = None
settings_beep_option_var = None
settings_beep_path_var = None
settings_time_format_var = None
settings_show_seconds_var = None
settings_wakeword_var = None
settings_mic_var = None


def resource_path(filename):
    """Resolve o caminho de um recurso (ex: ícone), tanto a correr do código
    fonte como já empacotado num executável PyInstaller (--onefile)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, filename)


def set_status_and_speak(msg, color=ACCENT):
    set_status(msg, color)
    assistant.speak(msg)


def save_config_state():
    try:
        persistence.save_config(alarm_time, time_format_24h, show_seconds, beep_sound,
                                 wakeword_enabled, mic_permission)
    except Exception:
        pass


def save_agenda_state():
    with state_lock:
        try:
            persistence.save_agenda(calendar_events, mundial_auto_ids, event_id_counter[0])
        except Exception:
            pass


def load_saved_state():
    global alarm_time, calendar_events, mundial_auto_ids, event_id_counter
    global time_format_24h, show_seconds
    config = persistence.load_config()
    alarm_time = config.get("alarm_time")
    time_format_24h = config.get("time_format_24h", True)
    show_seconds = config.get("show_seconds", True)
    global beep_sound
    beep_sound = config.get("beep_sound", "default")
    global wakeword_enabled
    wakeword_enabled = config.get("wakeword_enabled", True)
    global mic_permission
    mic_permission = config.get("mic_permission", None)
    agenda = persistence.load_agenda()
    with state_lock:
        calendar_events[:] = agenda.get("calendar_events", [])
        mundial_auto_ids.clear()
        mundial_auto_ids.update(agenda.get("mundial_auto_ids", []))
        event_id_counter[0] = max(agenda.get("event_id_counter", 0), event_id_counter[0])


# ────────────────────────── PERMISSÃO DO MICROFONE ────────────────────────────
# O Windows/Linux não mostram um pop-up de permissão automático para programas
# de secretária (isso só existe em apps de loja/celular/navegador). Por isso o
# próprio programa pergunta uma vez, guarda a escolha, e só liga o microfone
# se o usuário tiver aceitado.
MIC_EXPLANATION = (
    "Este programa quer aceder ao microfone para ativar o assistente de voz "
    "(comandos falados e escuta da palavra de ativação).\n\nPermitir o uso do microfone?"
)


def request_mic_permission():
    """Pergunta ao usuário (se ainda não foi perguntado) e devolve True/False.
    A resposta fica guardada — não volta a perguntar sozinho depois disso."""
    global mic_permission
    granted = messagebox.askyesno("Permissão de microfone", MIC_EXPLANATION)
    mic_permission = bool(granted)
    save_config_state()
    if settings_mic_var is not None:
        try:
            settings_mic_var.set(mic_permission)
        except Exception:
            pass
    if granted:
        set_status("🎙 Microfone autorizado.", GREEN)
    else:
        set_status("🎙 Microfone não autorizado. Pode ativar depois em Configurações.", TEXT_DIM)
    return granted


def mic_access_allowed():
    """Gate central: chame isto antes de qualquer código que ligue o microfone.
    - Ainda não perguntado (None) -> pergunta agora.
    - Já autorizado (True) -> liga direto, sem incomodar de novo.
    - Já negado (False) -> não pergunta de novo sozinho; respeita a escolha
      (o usuário pode reativar manualmente em Configurações)."""
    global mic_permission
    if mic_permission is None:
        return request_mic_permission()
    return bool(mic_permission)


def set_mic_permission(value):
    """Usado pelo interruptor nas Configurações — ação explícita do usuário,
    por isso não pede confirmação extra."""
    global mic_permission, wakeword_enabled
    mic_permission = bool(value)
    if not mic_permission and wakeword_enabled:
        # Sem microfone não há como manter a escuta em 2.º plano ligada.
        wakeword_enabled = False
        try:
            assistant.stop_wakeword_listener()
        except Exception:
            pass
        if settings_wakeword_var is not None:
            settings_wakeword_var.set(False)
    save_config_state()
    if mic_permission:
        set_status("🎙 Microfone autorizado.", GREEN)
    else:
        set_status("🎙 Microfone desativado.", TEXT_DIM)


def format_clock(now):
    if show_seconds:
        if time_format_24h:
            return now.strftime("%H:%M:%S")
        return now.strftime("%I:%M:%S %p")
    if time_format_24h:
        return now.strftime("%H:%M")
    return now.strftime("%I:%M %p")


def refresh_clock_display():
    now = datetime.now()
    clock_var.set(format_clock(now))


def apply_settings():
    global time_format_24h, show_seconds, wakeword_enabled
    if settings_time_format_var is None or settings_show_seconds_var is None or settings_wakeword_var is None:
        return
    time_format_24h = settings_time_format_var.get()
    show_seconds = settings_show_seconds_var.get()
    # wakeword
    prev = wakeword_enabled
    wanted = bool(settings_wakeword_var.get())
    if wanted and not prev:
        if mic_access_allowed():
            wakeword_enabled = True
            try:
                assistant.start_wakeword_listener(lambda: root.after(0, start_voice_assistant_from_wake))
            except Exception:
                pass
        else:
            wakeword_enabled = False
            settings_wakeword_var.set(False)
    elif not wanted and prev:
        wakeword_enabled = False
        try:
            assistant.stop_wakeword_listener()
        except Exception:
            pass
    else:
        wakeword_enabled = wanted
    save_config_state()
    refresh_clock_display()
    set_status("✓ Configurações atualizadas", ACCENT)


def open_settings_dialog():
    global settings_window, settings_time_format_var, settings_show_seconds_var
    if settings_window is not None and tk.Toplevel.winfo_exists(settings_window):
        settings_window.lift()
        return

    settings_window = tk.Toplevel(root)
    settings_window.title("Configurações")
    settings_window.configure(bg=BG)
    settings_window.resizable(False, False)
    settings_window.grab_set()

    frame_inner = tk.Frame(settings_window, bg=BG, padx=12, pady=12)
    frame_inner.pack(fill=tk.BOTH, expand=True)

    settings_time_format_var = tk.BooleanVar(value=time_format_24h)
    settings_show_seconds_var = tk.BooleanVar(value=show_seconds)
    # beep settings
    global settings_beep_option_var, settings_beep_path_var
    settings_beep_option_var = tk.StringVar(value=beep_sound if beep_sound in BEEP_SOUND_MAP.values() else "custom")
    settings_beep_path_var = tk.StringVar(value=beep_sound if beep_sound not in BEEP_SOUND_MAP.values() else "")

    tk.Label(frame_inner, text="Formato de hora", font=FONT_BIG,
             bg=BG, fg=TEXT).pack(anchor="w", pady=(0, 8))

    tk.Radiobutton(
        frame_inner,
        text="24 horas",
        variable=settings_time_format_var,
        value=True,
        font=FONT_LABEL,
        bg=BG,
        fg=TEXT,
        selectcolor=BG2,
        activebackground=BG,
        activeforeground=TEXT,
        command=apply_settings,
    ).pack(anchor="w", pady=2)

    tk.Radiobutton(
        frame_inner,
        text="12 horas",
        variable=settings_time_format_var,
        value=False,
        font=FONT_LABEL,
        bg=BG,
        fg=TEXT,
        selectcolor=BG2,
        activebackground=BG,
        activeforeground=TEXT,
        command=apply_settings,
    ).pack(anchor="w", pady=2)

    tk.Checkbutton(
        frame_inner,
        text="Mostrar segundos",
        variable=settings_show_seconds_var,
        font=FONT_LABEL,
        bg=BG,
        fg=TEXT,
        selectcolor=BG2,
        activebackground=BG,
        activeforeground=TEXT,
        command=apply_settings,
    ).pack(anchor="w", pady=(10, 2))

    # Wakeword enable/disable
    global settings_wakeword_var
    settings_wakeword_var = tk.BooleanVar(value=wakeword_enabled)
    tk.Checkbutton(
        frame_inner,
        text="Ativar escuta em 2.º plano",
        variable=settings_wakeword_var,
        font=FONT_LABEL,
        bg=BG,
        fg=TEXT,
        selectcolor=BG2,
        activebackground=BG,
        activeforeground=TEXT,
        command=apply_settings,
    ).pack(anchor="w", pady=(6, 2))

    # Permissão de microfone (independente do wakeword — controla o botão de voz também)
    global settings_mic_var
    settings_mic_var = tk.BooleanVar(value=bool(mic_permission))
    tk.Checkbutton(
        frame_inner,
        text="Permitir uso do microfone",
        variable=settings_mic_var,
        font=FONT_LABEL,
        bg=BG,
        fg=TEXT,
        selectcolor=BG2,
        activebackground=BG,
        activeforeground=TEXT,
        command=lambda: set_mic_permission(settings_mic_var.get()),
    ).pack(anchor="w", pady=(6, 2))
    tk.Label(
        frame_inner,
        text="Necessário para comandos de voz e escuta em 2.º plano.",
        font=FONT_SMALL,
        bg=BG,
        fg=TEXT_DIM,
        wraplength=260,
        justify="left",
    ).pack(anchor="w", pady=(0, 4))

    sep(frame_inner)
    tk.Label(frame_inner, text="Som do beep", font=FONT_BIG, bg=BG, fg=TEXT).pack(anchor="w", pady=(8, 6))
    # Radio options for built-in sounds
    for label, val in BEEP_SOUND_OPTIONS:
        tk.Radiobutton(
            frame_inner,
            text=label,
            variable=settings_beep_option_var,
            value=val,
            font=FONT_LABEL,
            bg=BG,
            fg=TEXT,
            selectcolor=BG2,
            activebackground=BG,
            activeforeground=TEXT,
            command=lambda: apply_beep_selection(False),
        ).pack(anchor="w", pady=2)

    # Custom file selection
    custom_frame = tk.Frame(frame_inner, bg=BG)
    tk.Entry(custom_frame, textvariable=settings_beep_path_var, width=28,
             font=FONT_SMALL, bg=BG3, fg=TEXT).pack(side=tk.LEFT, padx=(0,6))
    tk.Button(custom_frame, text="Escolher...", command=lambda: choose_beep_file(),
              font=FONT_SMALL, bg=BG2, fg=TEXT).pack(side=tk.LEFT)
    custom_frame.pack(anchor="w", pady=(6,0))

    btn(frame_inner, "SALVAR", lambda: [apply_settings(), settings_window.destroy()], ACCENT).pack(pady=(14, 0))

def choose_beep_file():
    global settings_beep_path_var, settings_beep_option_var
    fp = filedialog.askopenfilename(title="Escolha um ficheiro de som", filetypes=[("WAV files","*.wav;*.WAV;*.mp3;*.ogg;*.flac"), ("All files","*")])
    if fp:
        settings_beep_path_var.set(fp)
        settings_beep_option_var.set("custom")
        apply_beep_selection(True)

def apply_beep_selection(save_and_update=True):
    global beep_sound
    opt = settings_beep_option_var.get()
    if opt == "custom":
        path = settings_beep_path_var.get().strip()
        if path and os.path.isfile(path):
            beep_sound = path
        else:
            beep_sound = "default"
    else:
        beep_sound = opt
    if save_and_update:
        save_config_state()
        set_status("✓ Som de beep atualizado", ACCENT)


def set_voice_button_state(active):
    if voice_button is None:
        return
    if active:
        voice_button.config(bg=ORANGE, fg=BG, text="🎙 ESCUTANDO")
    else:
        voice_button.config(bg=ACCENT2, fg=TEXT, text="🎙 VOZ")


def start_voice_assistant():
    if not mic_access_allowed():
        return

    def _run():
        root.after(0, lambda: set_voice_button_state(True))
        root.after(0, lambda: set_status("🎙 Ouvindo comando...", ACCENT2))
        beep()
        try:
            text, error = assistant.listen_and_parse()
            if error:
                set_status_and_speak(error, ORANGE)
                return
            response, _ = assistant.process_voice_command(text, {
                "stop_alarm": stop_alarm,
                "stop_timer": stop_timer,
                "start_stopwatch": start_stopwatch,
                "pause_stopwatch": pause_stopwatch,
                "refresh_mundial": lambda: refresh_mundial_offset(0),
                "add_event_from_voice": add_event_from_voice,
            })
            set_status_and_speak(response, ACCENT2)
        finally:
            root.after(0, lambda: set_voice_button_state(False))
    threading.Thread(target=_run, daemon=True).start()


def start_voice_assistant_from_wake():
    if not mic_access_allowed():
        return

    def _run():
        root.after(0, lambda: set_voice_button_state(True))
        root.after(0, lambda: set_status("🎙 Assistente ativado", ACCENT2))
        assistant.speak("Assistente ativado")
        try:
            text, error = assistant.listen_and_parse()
            if error:
                set_status_and_speak(error, ORANGE)
                return
            response, _ = assistant.process_voice_command(text, {
                "stop_alarm": stop_alarm,
                "stop_timer": stop_timer,
                "start_stopwatch": start_stopwatch,
                "pause_stopwatch": pause_stopwatch,
                "refresh_mundial": lambda: refresh_mundial_offset(0),
                "add_event_from_voice": add_event_from_voice,
            })
            set_status_and_speak(response, ACCENT2)
        finally:
            root.after(0, lambda: set_voice_button_state(False))
    threading.Thread(target=_run, daemon=True).start()


def show_window(icon=None, item=None):
    root.after(0, lambda: (root.deiconify(), root.lift(), root.focus_force()))


def quit_app(icon=None, item=None):
    if tray_icon:
        tray_icon.stop()
    try:
        assistant.stop_wakeword_listener()
    except Exception:
        pass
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
    if added:
        save_agenda_state()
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
        clock_var.set(format_clock(now))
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
    save_config_state()
    set_status(f"✓ Alarme definido: {alarm_time}", GREEN)


def stop_alarm():
    global alarm_active, alarm_time
    alarm_active = False
    alarm_time   = None
    alarm_stop_event.set()
    save_config_state()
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
        save_agenda_state()
    refresh_event_list()
    set_status(f"✓ Evento '{label}' adicionado em {cal_selected_date.strftime('%d/%m/%Y')}", GREEN)
    cal_label.delete(0, tk.END)


def add_event_from_voice(time_str, label):
    global cal_selected_date
    cal_selected_date = date.today()
    if not validate_hhmm(time_str):
        set_status("⚠  Hora inválida para evento de voz.", ORANGE)
        return

    with state_lock:
        event_id_counter[0] += 1
        ev = {
            "id":        event_id_counter[0],
            "date":      cal_selected_date,
            "time_str":  time_str,
            "label":     label,
            "triggered": False,
        }
        calendar_events.append(ev)
        save_agenda_state()
    refresh_event_list()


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
            save_agenda_state()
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
    global voice_button
    voice_button = btn(f, "🎙 VOZ",   start_voice_assistant, ACCENT2)
    voice_button.pack(side=tk.LEFT, padx=4)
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


def icon_button(parent, text, command, color=ACCENT):
    return tk.Button(
        parent,
        text=text,
        command=command,
        font=("Courier New", 12, "bold"),
        bg=BG3,
        fg=color,
        activebackground=BG2,
        activeforeground=color,
        relief=tk.FLAT,
        bd=0,
        padx=6,
        pady=4,
        cursor="hand2",
    )


# ───────────────────────────────── MAIN ───────────────────────────────────────
def main():
    global root, status_var, status_label, wakeword_enabled

    root = tk.Tk()
    root.title("RELÓGIO")
    root.configure(bg=BG)
    root.geometry("520x660")
    root.minsize(520, 660)
    root.resizable(True, True)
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

    load_saved_state()
    build_clock_tab(tabs["Relógio"])
    if alarm_time:
        alarm_entry.insert(0, alarm_time)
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

    # ── Wakeword listener: ativa assistente por frase-chave mesmo em segundo plano
    try:
        if wakeword_enabled:
            if mic_access_allowed():
                assistant.start_wakeword_listener(lambda: root.after(0, start_voice_assistant_from_wake))
            else:
                wakeword_enabled = False
                set_status("🎙 Escuta em 2.º plano desativada (sem permissão de microfone).", TEXT_DIM)
    except Exception:
        pass

    # ── Bandeja do sistema: ao fechar a janela, esconde em vez de terminar ──
    root.protocol("WM_DELETE_WINDOW", hide_to_tray)
    if TRAY_OK:
        threading.Thread(target=start_tray_icon, daemon=True).start()
    else:
        set_status("ℹ Bandeja do sistema indisponível neste ambiente.", TEXT_DIM)

    settings_btn_frame = tk.Frame(root, bg=BG)
    settings_btn_frame.pack(fill=tk.X, side=tk.BOTTOM, anchor="sw", padx=8, pady=4)
    icon_button(settings_btn_frame, "⚙", open_settings_dialog, ACCENT).pack(side=tk.LEFT)

    root.mainloop()


if __name__ == "__main__":
    main()