import json
import os
import sys
import tempfile
from datetime import date

APP_NAME = "relogio-app"
CONFIG_FILENAME = "config.json"
AGENDA_FILENAME = "agenda.json"


def get_data_dir():
    if sys.platform.startswith("win"):
        base = os.getenv("APPDATA") or os.path.expanduser("~")
    else:
        base = os.path.expanduser("~/.config")
    return os.path.join(base, APP_NAME)


def ensure_data_dir():
    data_dir = get_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    return data_dir


def atomic_write(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


def serialize_event(ev):
    serialized = ev.copy()
    if isinstance(serialized.get("date"), date):
        serialized["date"] = serialized["date"].isoformat()
    return serialized


def deserialize_event(ev):
    deserialized = ev.copy()
    date_value = deserialized.get("date")
    if isinstance(date_value, str):
        try:
            deserialized["date"] = date.fromisoformat(date_value)
        except ValueError:
            pass
    return deserialized


def load_config():
    path = os.path.join(ensure_data_dir(), CONFIG_FILENAME)
    if not os.path.exists(path):
        return {
            "alarm_time": None,
            "time_format_24h": True,
            "show_seconds": True,
            "beep_sound": "default",
            "wakeword_enabled": True,
            "mic_permission": None,
        }
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
            return {
                "alarm_time": data.get("alarm_time"),
                "time_format_24h": data.get("time_format_24h", True),
                "show_seconds": data.get("show_seconds", True),
                "beep_sound": data.get("beep_sound", "default"),
                "wakeword_enabled": data.get("wakeword_enabled", True),
                "mic_permission": data.get("mic_permission", None),
            }
    except Exception:
        return {
            "alarm_time": None,
            "time_format_24h": True,
            "show_seconds": True,
            "beep_sound": "default",
            "wakeword_enabled": True,
            "mic_permission": None,
        }


def save_config(alarm_time, time_format_24h=True, show_seconds=True, beep_sound="default",
                wakeword_enabled=True, mic_permission=None):
    path = os.path.join(ensure_data_dir(), CONFIG_FILENAME)
    atomic_write(path, {
        "alarm_time": alarm_time,
        "time_format_24h": bool(time_format_24h),
        "show_seconds": bool(show_seconds),
        "beep_sound": beep_sound,
        "wakeword_enabled": bool(wakeword_enabled),
        "mic_permission": mic_permission,
    })


def load_agenda():
    path = os.path.join(ensure_data_dir(), AGENDA_FILENAME)
    if not os.path.exists(path):
        return {
            "calendar_events": [],
            "mundial_auto_ids": [],
            "event_id_counter": 0,
        }
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        events = [deserialize_event(ev) for ev in data.get("calendar_events", []) if isinstance(ev, dict)]
        return {
            "calendar_events": events,
            "mundial_auto_ids": list(data.get("mundial_auto_ids", [])),
            "event_id_counter": int(data.get("event_id_counter", 0)),
        }
    except Exception:
        return {
            "calendar_events": [],
            "mundial_auto_ids": [],
            "event_id_counter": 0,
        }


def save_agenda(calendar_events, mundial_auto_ids, event_id_counter):
    path = os.path.join(ensure_data_dir(), AGENDA_FILENAME)
    data = {
        "calendar_events": [serialize_event(ev) for ev in calendar_events],
        "mundial_auto_ids": list(mundial_auto_ids),
        "event_id_counter": event_id_counter,
    }
    atomic_write(path, data)