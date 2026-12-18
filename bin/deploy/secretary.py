#!/home/pi/venvs/photobox/bin/python

import ipc
import os
import subprocess
import threading
from multicast import get_ip
import assets.tools
import assets.config
import time
from xmlrpc.client import ServerProxy

logger = assets.tools.get_logger("HOUSEKEEPING")
server = ServerProxy("http://localhost:9001/RPC2")
msg = ipc.Messenger()
config = assets.config.load()

USB_DEVICE = "/dev/usbtop"
USB_MOUNTPOINT = "/mnt/usbtop"
umount_lock = threading.Lock()


def run_bash(cmd):
    process = subprocess.Popen(cmd.split(), stdout=subprocess.PIPE)
    output, error = process.communicate()
    return output.decode("utf-8", errors="replace")

def shutdown(payload):
    if(not config["Shutdown"]["Enabled"]):
        logger.warning("Shutdown requested by {s}, but it is disabled in the config.".format(s = payload))
        return
    logger.info("Shutdown requested by {s}.".format(s = payload))
    run_bash("sudo shutdown now")

def umntusbtop(payload):
    # Ignore further requests while one is still being processed
    if(not umount_lock.acquire(False)):
        return
    try:
        logger.info("Unmounting USB drive.")
        msg.publish("STATUSLED", "STARTBLINKING", ipc.CHANNELS.LOCAL)
        run_bash("/home/pi/photobox/bin/deploy/umntusbtop")
        if(os.path.ismount(USB_MOUNTPOINT)):
            # LED off: The drive must not be removed
            logger.error("USB drive could not be unmounted. Do not remove it.")
            msg.publish("STATUSLED", "STOP", ipc.CHANNELS.LOCAL)
            return
        # LED steady: The drive can be removed
        logger.info("USB drive can be removed.")
        msg.publish("STATUSLED", "STOPBLINKING", ipc.CHANNELS.LOCAL)
        while(os.path.exists(USB_DEVICE)):
            time.sleep(0.1)
        logger.info("USB drive has been removed.")
        msg.publish("STATUSLED", "STOP", ipc.CHANNELS.LOCAL)
    finally:
        umount_lock.release()

def supervisor_get_process_info(proc = None):
    if(proc is None):
        return server.supervisor.getAllProcessInfo()
    else:
        return server.supervisor.getProcessInfo(proc)
    
def supervisor_empty_log(proc):
    server.supervisor.clearProcessLogs(proc)
    return True


def supervisor_get_process_log(name):
    try:
        log = server.supervisor.readProcessStderrLog(name, 0, 0)
    except:
        log = "Kein Log vorhanden!"
    log = log.replace("\n", "<br />")
    return log

def supervisor_processcontrol(proc, cmd):
    ret = run_bash(f"supervisorctl {cmd} {proc}")
    ret = ret.split(": ")
    if(ret[0].startswith(proc) and ret[1].startswith(cmd)):
        return True
    return False

def get_wifi():
    ret = run_bash("iw dev wlan0 station dump")
    lines = ret.split("\n")
    info = {}
    for line in lines:
        if(line.startswith("\t") and ":" in line):
            line = line.replace("\t", "")
            key, value = line.split(":", 1)
            info[key] = value.strip()
    return info


if __name__ == "__main__":
    msg.subscribe("UMNTUSB", umntusbtop)
    msg.subscribe("SHUTDOWN", shutdown)
    hostname = config["Basic"]["Name"]
    while(True):
        time.sleep(1)
