"""
Settings which can be changed on the website while the photobox is running.

They are kept in their own file next to CONFIG, so that CONFIG stays untouched.
Without that file the defaults apply, which equal the formerly fixed values.
"""
import json
import os
import threading

import assets.config
from assets import tools

logger = tools.get_logger("SETTINGS")

PATH = os.path.join(os.path.dirname(assets.config.PATH), "SETTINGS.json")

LEVEL_MIN = 1
LEVEL_MAX = 9
LEVEL_DEFAULT = 5

DEFAULTS = {
    "smile_sensitivity" : LEVEL_DEFAULT
}

_lock = threading.Lock()

def is_valid(key, value):
    return key in DEFAULTS and type(value) == int and LEVEL_MIN <= value <= LEVEL_MAX

def load():
    settings = dict(DEFAULTS)
    try:
        with open(PATH, "r") as f:
            stored = json.load(f)
        for key, value in stored.items():
            if(is_valid(key, value)):
                settings[key] = value
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as e:
        logger.error("Could not read {p}, using defaults: {err}".format(p = PATH, err = e))
    return settings

def save(changes):
    for key, value in changes.items():
        if(not is_valid(key, value)):
            raise ValueError("Invalid setting {k} = {v}".format(k = key, v = value))
    with _lock:
        settings = load()
        settings.update(changes)
        # Replace the file in one step, so that it is never read or left half written
        with open(PATH + ".part", "w") as f:
            json.dump(settings, f, indent = 4)
            f.flush()
            os.fsync(f.fileno())
        os.replace(PATH + ".part", PATH)
    return settings

def smile_threshold(level):
    # Output of the smile model has to exceed this value, 0 means "50 % sure"
    return float(LEVEL_DEFAULT - level)
