#!/home/pi/venvs/photobox/bin/python
import time
import sys
import numpy as np
import cv2
import os
import ipc

import tflite_runtime.interpreter as tflite
from assets.yunet import YuNet

import assets.config
import assets.settings
import assets.tools

os.environ["DISPLAY"] = ":0.0"

config = assets.config.load()

# --- CONFIG ---
# Hides the preview window if set to yes
DEPLOY = config["Basic"]["Deployment"]
# Camera Resolution for Face Detection (height follows from the camera's aspect ratio)
FACE_DETECTION_RES_W = 400
FACE_DETECTION_RES_H = 225

# Anti Spam Gap
SECONDS_BETWEEN_TRIGGERS = 3
time_of_last_trigger = time.time()
# Maximum Index to look for devices
CAMERA_MAX_IDX = 10
# Number of consecutive missing images after which the camera is considered lost
CAMERA_MAX_FAILS = 50
# Seconds between checks for settings changed on the website
SETTINGS_INTERVAL = 1
# The live view on the website has to renew its request within this time (seconds).
# Afterwards smiles trigger the shutter again, even if the phone was just switched off.
LIVE_TIMEOUT = 3
# Seconds between two updates of the live view
LIVE_INTERVAL = 0.4
# Face Resolution (model dependent!)
SMILE_EVALUATION_RES_W = 32
SMILE_EVALUATION_RES_H = 32
# Directory of script
DIR = os.path.dirname(os.path.realpath(sys.argv[0]))
# ---
# --- Logging Config ---
logger = assets.tools.get_logger("SMILETRIGGER")
# ---
# --- IPC ---
messenger = ipc.Messenger()
live_until = 0
paused_until = 0

def on_live_request(message):
    global live_until, paused_until
    live_until = time.monotonic() + LIVE_TIMEOUT
    if(message == "PAUSE"):
        paused_until = live_until

messenger.subscribe("SMILELIVE", on_live_request, channels = ipc.CHANNELS.LOCAL)
# ---
logger.info("Starting up")
# --- Loading ML Modules ---
# YuNet from opencv_zoo for face detection
modelPath = os.path.join(DIR, "assets", "face_detection_yunet_2022mar.onnx")
face_detection = YuNet(
    modelPath = modelPath,
    inputSize = [FACE_DETECTION_RES_W, FACE_DETECTION_RES_H],
    confThreshold = 0.9,
    nmsThreshold = 0.3,
    topK = 5000,
    backendId = cv2.dnn.DNN_BACKEND_OPENCV,
    targetId = cv2.dnn.DNN_TARGET_CPU)
logger.debug("Loaded YuNet for Face Detection successfully")
# Smile evaluation
modelPath = os.path.join(DIR, "assets", "model_32_lite")
smile_evaluation = tflite.Interpreter(model_path = modelPath)
smile_evaluation_input_details = smile_evaluation.get_input_details()
smile_evaluation_output_details = smile_evaluation.get_output_details()
smile_evaluation.allocate_tensors()
logger.debug("Loaded tflite Model for Smile Evaluation successfully")
# ---
# --- Finding the camera
# Looping over all camera devices, taking the first one which returns an image
bCamFound = False
idxCamera = 0
while(not bCamFound):
    camera = cv2.VideoCapture(idxCamera)
    (bCamFound, frame) = camera.read()
    if(not bCamFound):
        if(idxCamera < CAMERA_MAX_IDX):
            idxCamera += 1
        else:
            logger.error("No camera found (CAMERA_MAX_IDX = {idx} reached)".format(idx = idxCamera))
            sys.exit()


logger.info("Camera found on index {idx}".format(idx = idxCamera))
(input_height, input_width, _) = frame.shape
logger.debug("Camera Resolution: {w}x{h}".format(
    w = input_width, h = input_height
))
# Use the aspect ratio of the camera, YuNet only accepts images of exactly the given size
FACE_DETECTION_RES_H = int(np.round(FACE_DETECTION_RES_W * input_height / input_width))
face_detection.setInputSize([FACE_DETECTION_RES_W, FACE_DETECTION_RES_H])
logger.info("Using {w}x{h} Resolution for Face Detection".format(
    w = FACE_DETECTION_RES_W,
    h = FACE_DETECTION_RES_H
))
# Calculating "Zoom Level" for Smile Evaluation
w_zoom = FACE_DETECTION_RES_W / input_width
h_zoom = FACE_DETECTION_RES_H / input_height
logger.debug("Using Zoom level {w_z} (w) and {h_z} (h) for Smile Evaluation".format(
    w_z = np.round(1 / w_zoom, 2),
    h_z = np.round(1 / h_zoom, 2)
))
# --- Main Loop
bRun = True
logger.info("Starting image processing")
# Starting the clock for FPS measurement
last_frame = time.time()
camera_fails = 0
settings = None
last_settings_check = 0
smile_threshold = 0
last_live_update = 0
live_trigger = None
while(bRun):
    # Apply settings from the website without a restart
    if(settings is None or time.time() > last_settings_check + SETTINGS_INTERVAL):
        last_settings_check = time.time()
        new_settings = assets.settings.load()
        if(new_settings != settings):
            settings = new_settings
            smile_threshold = assets.settings.smile_threshold(settings["smile_sensitivity"])
            logger.info("Smile sensitivity {s} (> {st})".format(
                s = settings["smile_sensitivity"], st = smile_threshold
            ))
    # Get next image
    (grabbed, frame) = camera.read()
    if(not grabbed):
        camera_fails += 1
        if(camera_fails >= CAMERA_MAX_FAILS):
            logger.error("Camera does not deliver images anymore.")
            # Exit code 1 makes supervisor restart the program
            sys.exit(1)
        time.sleep(0.1)
        continue
    camera_fails = 0
    # Shrink it for Face Detection
    frame_face_detection = cv2.resize(frame,
        (FACE_DETECTION_RES_W, FACE_DETECTION_RES_H), interpolation = cv2.INTER_AREA)
    # Make it Black and White for Smile Evaluation
    frame_smile_evaluation = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    
    # Detect Faces with YuNet
    faces = face_detection.infer(frame_face_detection)
    if(faces is None): faces = []
    num_faces = 0
    num_smiles = 0
    for face in faces:
        num_faces += 1
        fX, fY, fW, fH = face[0:4].astype(np.int32)
        # Make sure it is not a phantom face
        if(fW * fH > 0 and fX > 0 and fY > 0):
            # "Zoom" into the face
            fX_zoom = int(np.round(fX / w_zoom))
            fY_zoom = int(np.round(fY / h_zoom))
            fW_zoom = int(np.round(fW / w_zoom))
            fH_zoom = int(np.round(fH / h_zoom))
            # Extract Region of Interest (Face)
            roi = frame_smile_evaluation[
                fY_zoom:fY_zoom + fH_zoom,
                fX_zoom:fX_zoom + fW_zoom]
            # Resize Face for Input in Model
            roi = cv2.resize(roi, (SMILE_EVALUATION_RES_W, SMILE_EVALUATION_RES_H))
            # And make it fit for the model
            roi = roi.astype("float32") / 255.0
            roi = np.array([np.expand_dims(roi, axis=2)])
            # Infer Smile Evaluation
            smile_evaluation.set_tensor(smile_evaluation_input_details[0]['index'], roi)
            smile_evaluation.invoke()
            output_data = smile_evaluation.get_tensor(smile_evaluation_output_details[0]['index'])
            smile = output_data[0][0]
            # Check if smiling
            if(smile > smile_threshold):
                label = "smiling"
                num_smiles += 1
                color = (0, 255, 0)
            else:
                label = "not_smiling"
                color = (0, 0, 255)
            label += " ({:.4f})".format(smile)
            # Set up preview image
            if(not DEPLOY):
                cv2.rectangle(frame, (fX_zoom, fY_zoom),
                    (fX_zoom + fW_zoom, fY_zoom + fH_zoom),
                    color, 2)
                cv2.putText(frame, label, (fX_zoom, fY_zoom - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 2)
    # Do FPS measurement
    this_frame = time.time()
    fps = 1/(this_frame - last_frame)
    last_frame = this_frame
    if(not DEPLOY):
        cv2.imshow("Debug View", frame)
        # Stop if ESC is pressed
        if cv2.waitKey(1) == 27: 
            bRun = False

        print("FACES: {faces} SMILING: {smiles} FPS: {fps} ".format(
            fps = "{:5.2f}".format(fps),
            faces = num_faces,
            smiles = num_smiles), end="\r")
        
    is_trigger = num_faces > 0 and num_smiles/num_faces >= 0.5
    is_paused = time.monotonic() < paused_until

    if(time.monotonic() < live_until):
        # Keep a trigger between two updates, otherwise short smiles would not be shown
        if(is_trigger):
            live_trigger = (num_faces, num_smiles)
        if(time.monotonic() >= last_live_update + LIVE_INTERVAL):
            last_live_update = time.monotonic()
            live_faces, live_smiles = live_trigger or (num_faces, num_smiles)
            messenger.publish("SMILESTATUS", "{f},{s},{t},{p}".format(
                f = live_faces, s = live_smiles,
                t = int(live_trigger is not None), p = int(is_paused)
            ), ipc.CHANNELS.LOCAL)
            live_trigger = None
    else:
        live_trigger = None

    if(is_trigger and not is_paused and
       time.time() > time_of_last_trigger + SECONDS_BETWEEN_TRIGGERS):
        messenger.publish("SHUTTER", "NOW")
        time_of_last_trigger = time.time()
# ---
