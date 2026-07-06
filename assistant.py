import threading
import re
import sys
import time
import platform
from datetime import date, datetime

try:
    import pyttsx3
    TTS_AVAILABLE = True
except ImportError:
    TTS_AVAILABLE = False

try:
    import speech_recognition as sr
    STT_AVAILABLE = True
except ImportError:
    STT_AVAILABLE = False

try:
    import sounddevice as sd
    import numpy as np
    SOUNDDEVICE_AVAILABLE = True
except (ImportError, OSError):
    # OSError acontece quando a biblioteca de sistema PortAudio não está instalada
    # (ex: falta libportaudio2 no Linux) — sem isso o import do sounddevice falha
    # mesmo com o pacote pip instalado. Tratamos como "sem microfone disponível".
    SOUNDDEVICE_AVAILABLE = False

VOICE_LOCK = threading.Lock()
VOICE_ENGINE = None

# Wakeword listener globals
WAKEWORD_STOP = None

COMMANDS = {
    "help": [
        "ajuda", "o que posso dizer", "quais são os comandos", "comandos",
    ],
    "today": [
        "que dia é hoje", "qual é a data de hoje", "data de hoje", "hoje é"
    ],
    "time": [
        "que horas são", "horas", "que horas tem", "que horas são agora"
    ],
    "alarm_off": [
        "desligar alarme", "cancelar alarme", "parar alarme",
    ],
    "timer_off": [
        "cancelar temporizador", "parar temporizador", "desligar temporizador",
    ],
    "stopwatch_start": [
        "iniciar cronômetro", "começar cronômetro", "iniciar cronometro",
    ],
    "stopwatch_stop": [
        "parar cronômetro", "parar cronometro", "cancelar cronômetro",
    ],
    "world_games": [
        "jogos de hoje", "jogos de hoje", "mundial hoje", "jogos hoje",
    ],
}

ERROR_MESSAGES = {
    "no_stt": "Sem biblioteca de reconhecimento de voz. Não foi possível ouvir o comando.",
    "no_tts": "Sem biblioteca de síntese de voz. A resposta não será falada.",
    "no_mic": "Microfone indisponível. Verifique se está ligado e com permissão.",
    "no_internet": "Sem ligação à internet. O reconhecimento de voz online não está disponível.",
    "unknown": "Não entendi o comando. Diga ajuda para ouvir os comandos disponíveis.",
}


def init_tts():
    global VOICE_ENGINE
    if VOICE_ENGINE is not None:
        return
    if not TTS_AVAILABLE:
        return
    try:
        VOICE_ENGINE = pyttsx3.init()
        if platform.system() == "Windows":
            VOICE_ENGINE.setProperty("rate", 170)
        else:
            VOICE_ENGINE.setProperty("rate", 160)
    except Exception:
        VOICE_ENGINE = None


def speak(text):
    if not TTS_AVAILABLE:
        return
    init_tts()
    if VOICE_ENGINE is None:
        return

    def _task():
        with VOICE_LOCK:
            try:
                VOICE_ENGINE.say(text)
                VOICE_ENGINE.runAndWait()
            except Exception:
                pass

    threading.Thread(target=_task, daemon=True).start()


def normalize(text):
    return re.sub(r"[^a-z0-9çáéíóúâêîôûãõàèìòùäëïöüç ]+", "", text.lower())


def match_command(text):
    normal = normalize(text)

    # Cancelamento tem prioridade sobre criação/consulta.
    if any(keyword in normal for keyword in ["desligar", "cancelar", "parar"]):
        if "alarme" in normal:
            return "alarm_off"
        if "temporizador" in normal or "timer" in normal:
            return "timer_off"
        if "cronômetro" in normal or "cronometro" in normal:
            return "stopwatch_stop"

    for command, patterns in COMMANDS.items():
        for pattern in patterns:
            if pattern in normal:
                return command

    if "criar evento" in normal or "adicionar evento" in normal or "evento" in normal:
        return "create_event"

    return None


def create_event_from_text(text):
    original = text.strip()
    normal = normalize(original)
    time_match = re.search(r"(\d{1,2})[:h](\d{2})", normal)
    if not time_match:
        return None, None

    hour = int(time_match.group(1))
    minute = int(time_match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None, None

    description = original
    description = re.sub(r"(?i)criar evento", "", description)
    description = re.sub(r"(?i)adicionar evento", "", description)
    description = re.sub(r"(?i)às?\s*\d{1,2}[:h]\d{2}", "", description)
    description = description.strip()
    if not description:
        description = "Evento"

    return f"{hour:02d}:{minute:02d}", description


WEEKDAYS_PT = [
    "segunda-feira", "terça-feira", "quarta-feira",
    "quinta-feira", "sexta-feira", "sábado", "domingo",
]
MONTHS_PT = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def format_today_date():
    today = date.today()
    weekday = WEEKDAYS_PT[today.weekday()]
    day = today.day
    month = MONTHS_PT[today.month - 1]
    return f"Hoje é {weekday}, {day} de {month}."


def format_local_time():
    now = datetime.now()
    hour = now.hour
    minute = now.minute
    minute_text = f"{minute} minuto" if minute == 1 else f"{minute} minutos"
    return f"Agora são {hour} horas e {minute_text}."


def get_help_text():
    commands = [
        "Hoje é...",
        "Que horas são",
        "Desligar alarme",
        "Cancelar temporizador",
        "Iniciar cronômetro",
        "Parar cronômetro",
        "Jogos de hoje",
        "Criar evento [descrição] às HH:MM",
    ]
    return "Comandos disponíveis: " + ", ".join(commands) + "."


def record_audio(duration=7, sample_rate=16000):
    if not SOUNDDEVICE_AVAILABLE:
        return None
    try:
        recording = sd.rec(int(duration * sample_rate), samplerate=sample_rate, channels=1, dtype="int16")
        sd.wait()
        audio_bytes = recording.tobytes()
        return audio_bytes, sample_rate
    except Exception:
        return None


def listen_and_parse():
    if not STT_AVAILABLE:
        return None, ERROR_MESSAGES["no_stt"]
    if not SOUNDDEVICE_AVAILABLE:
        return None, ERROR_MESSAGES["no_mic"]

    try:
        result = record_audio(duration=7, sample_rate=16000)
        if result is None:
            return None, ERROR_MESSAGES["no_mic"]
        audio_bytes, sample_rate = result
        audio_data = sr.AudioData(audio_bytes, sample_rate, 2)
        text = sr.Recognizer().recognize_google(audio_data, language="pt-PT")
        return text, None
    except sr.RequestError:
        return None, ERROR_MESSAGES["no_internet"]
    except sr.UnknownValueError:
        return None, ERROR_MESSAGES["unknown"]
    except Exception:
        return None, ERROR_MESSAGES["unknown"]


def _normalize_for_wake(text):
    if not text:
        return ""
    return re.sub(r"[^a-z0-9 ]+", "", text.lower())


def wakeword_loop(stop_event, on_activate=None, duration=3, sample_rate=16000):
    if not STT_AVAILABLE or not SOUNDDEVICE_AVAILABLE:
        return
    recog = sr.Recognizer()
    while not stop_event.is_set():
        try:
            result = record_audio(duration=duration, sample_rate=sample_rate)
            if result is None:
                time.sleep(0.5)
                continue
            audio_bytes, sr_rate = result
            audio_data = sr.AudioData(audio_bytes, sr_rate, 2)
            try:
                text = recog.recognize_google(audio_data, language="pt-PT")
            except Exception:
                text = None
            normal = _normalize_for_wake(text)
            if normal:
                # detect variants: ativar/activar + relogio/relógio
                if text and (
                        "ativar relogio" in normal or "activar relogio" in normal or
                        "ativar relgio" in normal or "activar relgio" in normal or
                        "ativar relógio" in text.lower()):
                    # call activation callback
                    if on_activate:
                        try:
                            on_activate()
                        except Exception:
                            pass
                    # sleep a bit to avoid immediate re-triggers
                    time.sleep(1.0)
        except Exception:
            time.sleep(0.5)


def start_wakeword_listener(on_activate=None):
    global WAKEWORD_STOP
    if WAKEWORD_STOP is not None:
        return WAKEWORD_STOP
    stop_event = threading.Event()
    t = threading.Thread(target=wakeword_loop, args=(stop_event, on_activate), daemon=True)
    t.start()
    WAKEWORD_STOP = stop_event
    return stop_event


def stop_wakeword_listener():
    global WAKEWORD_STOP
    if WAKEWORD_STOP is not None:
        WAKEWORD_STOP.set()
        WAKEWORD_STOP = None


def process_voice_command(text, callbacks):
    if not text:
        return "", ERROR_MESSAGES["unknown"]

    cmd = match_command(text)
    if cmd == "help":
        response = get_help_text()
        return response, None
    if cmd == "today":
        response = format_today_date()
        return response, None
    if cmd == "time":
        response = format_local_time()
        return response, None
    if cmd == "world_games":
        callbacks.get("refresh_mundial", lambda: None)()
        response = "Atualizando jogos de hoje." 
        return response, None
    if cmd == "alarm_off":
        callbacks.get("stop_alarm", lambda: None)()
        return "Alarme desligado.", None
    if cmd == "timer_off":
        callbacks.get("stop_timer", lambda: None)()
        return "Temporizador cancelado.", None
    if cmd == "stopwatch_start":
        callbacks.get("start_stopwatch", lambda: None)()
        return "Cronômetro iniciado.", None
    if cmd == "stopwatch_stop":
        callbacks.get("pause_stopwatch", lambda: None)()
        return "Cronômetro parado.", None
    if cmd == "create_event":
        hora, descricao = create_event_from_text(text)
        if not hora:
            return "Não consegui ler a hora do evento. Diga algo como criar evento reunião às 15:30.", None
        callbacks.get("add_event_from_voice", lambda *_: None)(hora, descricao)
        return f"Evento {descricao} às {hora} criado para hoje.", None

    return "Não entendi o comando. Diga ajuda para ouvir os comandos disponíveis.", None