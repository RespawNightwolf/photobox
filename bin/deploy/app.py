#!/home/pi/venvs/photobox/bin/python
import flask
import ipc
import secretary
import logging
import threading
import time
from assets import tools
import assets.config
import assets.settings

config = assets.config.load()
messenger = ipc.Messenger()
app = flask.Flask(__name__, template_folder="www/templateFiles", static_folder="www/staticFiles")

STATE_COLORS = {
    "FATAL"         : "red",
    "RUNNING"       : "green",
    "RESTARTING"    : "orange"
}

@app.route("/")
def index():
    title = config["Basic"]["Name"]
    rows = [{
        "text"  : "Befehle",
        "url"   : "commands"
    },{
        "text"  : "Lächeln",
        "url"   : "smile"
    },{
        "text"  : "Prozesse",
        "url"   : "procs"
    },{
        "text"  : "Wifi",
        "url"   : "wifi"
    }]
    elems = [{
            "href"  : flask.url_for(row["url"]),
            "labels": [{
                "text" : row["text"],
                "class": "title rowLeft",
                "style": ""
            },{
                "text" : ">",
                "class": "info rowRight"
            }]
        } for row in rows]
    sections = [{
        "sectiontype"   : "rows",
        "elems"         : elems
    }]
    return flask.render_template("standard_page.html", sections=sections, title=title)

@app.route("/commands")
def commands():
    title = "Befehle"
    sections = [{
        "sectiontype"   : "tiles",
        "elems"         : [{
            "onclick"   : f"Exec('toggle')",
            "title"     : "Husch!",
            "subtitle"  : "Schalte die Slideshow um."
        },{
            "onclick"   : f"Exec('shutter')",
            "title"     : "Snap!",
            "subtitle"  : "Schieße ein Photo."
        },{
            "onclick"   : f"Exec('countdown')",
            "title"     : "3..2..1..",
            "subtitle"  : "Starte den Countdown."
        },{
            "onclick"   : f"Exec('shutdown')",
            "title"     : "Bye!",
            "subtitle"  : "Fahre das System herunter."
        },{
            "onclick"   : f"Exec('umntusb')",
            "title"     : "Rauswerfen!",
            "subtitle"  : "USB Stick sicher entfernen."
        }]
    }]

    return flask.render_template("standard_page.html", sections=sections, title=title, ret="index")

@app.route("/smile")
def smile():
    title = "Lächeln"
    settings = assets.settings.load()
    sliders = [{
        "key"   : "smile_sensitivity",
        "text"  : "Empfindlichkeit",
        "low"   : "nur bei deutlichem Lächeln",
        "high"  : "schon bei leichtem Lächeln"
    }]
    for slider in sliders:
        slider["value"] = settings[slider["key"]]
        slider["min"] = assets.settings.LEVEL_MIN
        slider["max"] = assets.settings.LEVEL_MAX
        slider["default"] = assets.settings.LEVEL_DEFAULT
    sections = [{
        "sectiontype"   : "live"
    },{
        "sectiontype"   : "sliders",
        "elems"         : sliders
    },{
        "sectiontype"   : "tiles",
        "elems"         : [{
            "onclick"   : "Reset_Settings()",
            "title"     : "Standard!",
            "subtitle"  : "Setze den Regler zurück."
        }]
    }]
    return flask.render_template("standard_page.html", sections=sections, title=title, ret="index")

# Live view: The page polls /smile/live, which passes the request on to smiletrigger.
# smiletrigger only answers (and pauses) as long as these requests keep coming.
LIVE_MAX_AGE = 2
smile_status = None
smile_status_time = 0

def on_smile_status(message):
    global smile_status, smile_status_time
    faces, smiles, trigger, paused = message.split(",")
    smile_status = {
        "faces"     : int(faces),
        "smiles"    : int(smiles),
        "trigger"   : trigger == "1",
        "paused"    : paused == "1"
    }
    smile_status_time = time.monotonic()

messenger.subscribe("SMILESTATUS", on_smile_status, channels = ipc.CHANNELS.LOCAL)

class LiveRequestFilter(logging.Filter):
    """Keeps the frequent requests of the live view out of the log"""
    def filter(self, record):
        return "/smile/live" not in record.getMessage()

logging.getLogger("werkzeug").addFilter(LiveRequestFilter())

@app.route("/smile/live", methods=["POST"])
def smile_live():
    paused = flask.request.args.get("pause") == "1"
    messenger.publish("SMILELIVE", "PAUSE" if paused else "WATCH", ipc.CHANNELS.LOCAL)
    if(smile_status is None or time.monotonic() > smile_status_time + LIVE_MAX_AGE):
        return {"running" : False}
    return dict(smile_status, running = True)

@app.route("/settings", methods=["POST"])
def save_settings():
    try:
        return assets.settings.save(flask.request.get_json())
    except (ValueError, AttributeError):
        return "Ungültiger Wert", 400
    except OSError as e:
        assets.settings.logger.error("Could not save settings: {err}".format(err = e))
        return "Speichern fehlgeschlagen", 500

@app.route("/settings/reset", methods=["POST"])
def reset_settings():
    return assets.settings.save(assets.settings.DEFAULTS)

@app.route("/procs")
def procs():
    title = "Prozesse"
    procs = secretary.supervisor_get_process_info()
    elems = []
    for proc in procs:
        elems.append({
            "href"  : flask.url_for("proc_info", proc=proc["name"]),
            "labels": [{
                "text" : proc["name"],
                "class": "title rowLeft",
                "style": ""
            },{
                "text" : proc["statename"],
                "class": "info rowRight",
                "style": "color : " + STATE_COLORS.get(proc["statename"], "black")
            }]
        })
    sections = [{
        "sectiontype"   : "rows",
        "elems"         : elems
    }]

    return flask.render_template("standard_page.html", sections=sections, title=title, ret="index")

@app.route("/wifi")
def wifi():
    title = "Wifi"
    wifi_status = secretary.get_wifi()
    rows = [{
        "text"  :   "Download",
        "value" :   wifi_status.get("rx bitrate", "-")
    },{
        "text"  :   "Upload",
        "value" :   wifi_status.get("tx bitrate", "-")  
    },{
        "text"  :   "Signal Stärke",
        "value" :   wifi_status.get("signal", "-")  
    }]
    sections = [{
        "sectiontype"   : "rows",
        "elems"         : [{
            "href"  : "",
            "labels": [{
                "text" : row["text"],
                "class": "info rowLeft",
                "style": ""
            },{
                "text" : row["value"],
                "class": "info rowRight"
            }]
        } for row in rows]
    }]
    return flask.render_template("standard_page.html", sections=sections, title=title, ret="index")

@app.route("/proc_info/<proc>")
def proc_info(proc):
    procname = proc
    proc = secretary.supervisor_get_process_info(proc)
    uptime = ""
    startttile = "An!"
    startsubtitle = "Starte das Programm."
    startcmd = "start"
    bRunning = False
    if(proc["state"] == 20):
        bRunning = True
        uptime = tools.seconds2hms(proc["now"] - proc["start"])
        startttile = "Mach Neu!"
        startsubtitle = "Starte das Programm erneut."
        startcmd = "restart"
    sections = [{
        "sectiontype"   : "rows",
        "elems"         : [{
            "href"  : "",
            "labels": [{
                "text" : "Status",
                "class": "info rowLeft",
                "style": ""
            },{
                "text" : proc["statename"],
                "class": "info rowRight",
                "style": "color : " + STATE_COLORS.get(proc["statename"], "black")
            }]
        },{
            "href"  : "",
            "labels": [{
                "text" : "Uptime",
                "class": "info rowLeft",
                "style": ""
            },{
                "text" : uptime,
                "class": "info rowRight"
            }]
        },{
            "href"  : flask.url_for("proc_log", proc=procname),
            "labels": [{
                "text" : "Log",
                "class": "info rowLeft",
                "style": ""
            },{
                "text" : ">",
                "class": "info rowRight"
            }]
        }]
    },{
        "sectiontype"   : "tiles",
        "elems"         : [{
            "onclick"   : f"Exec_Proc('{procname}', 'clearlog')",
            "title"     : "Putzen bitte!",
            "subtitle"  : "Lösche den Log."
        } if bRunning else None,{
            "onclick"   : f"Exec_Proc('{procname}', '{startcmd}')",
            "title"     : startttile,
            "subtitle"  : startsubtitle
        },{
            "onclick"   : f"Exec_Proc('{procname}', 'stop')" if bRunning else "",
            "title"     : "Aus!",
            "subtitle"  : "Beende das Programm.",
            "style"     : "opacity : 1;" if bRunning else "opacity : 0.3;"
        }]
    }]

    return flask.render_template("standard_page.html", sections=sections, title=procname, ret="procs")

@app.route("/proc_log/<proc>")
def proc_log(proc):
    procname = proc
    log = secretary.supervisor_get_process_log(proc)

    return flask.render_template("process_log.html", procname=procname, log=log, ret="procs")

@app.route("/proc_cmd/<proc>/<cmd>")
def proc_cmd(proc, cmd):
    if cmd in ["start", "restart", "stop"]:
        secretary.supervisor_processcontrol(proc, cmd)
    elif(cmd == "clearlog"):
        secretary.supervisor_empty_log(proc)

    return ""

@app.route("/publish/<cmd>")
def publish(cmd):
    if(cmd == "toggle"):
        messenger.publish("TOGGLESCREEN", "Website")
    elif(cmd == "shutdown"):
        messenger.publish("SHUTDOWN", "Website")
    elif(cmd == "countdown"):
        messenger.publish("SHUTTER", "COUNTDOWN")
    elif(cmd == "shutter"):
        messenger.publish("SHUTTER", "NOW")
    elif(cmd == "umntusb"):
        messenger.publish("UMNTUSB", "Website")
    return ""


if(__name__ == "__main__"):
    
    app.run(debug = False, host="0.0.0.0", port=80)
