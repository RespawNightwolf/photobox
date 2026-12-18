#!/home/pi/venvs/photobox/bin/python
import assets.config
import assets.tools as tools

import cv2
import os
import numpy as np
import random
import glob
import sys
import ipc
import time

os.environ["DISPLAY"] = ":0.0"

logger = tools.get_logger("SLIDESHOW")
config = assets.config.load()
DIR = os.path.dirname(os.path.realpath(sys.argv[0]))
REACTION_TIME = 0.1

class Slideshow():

    # SCREEN_TIME = 5000
    # FPS = 30
    # TRANSITION_SPEED = 0.02
    # SCREEN_WIDTH = 1920
    # SCREEN_HEIGHT = 1080
    IMAGE_PATH = config["Slideshow"]["ImagePath"]
    SCREEN_TIME = config["Slideshow"]["Screen_Time"]
    TRANSIT_TIME = config["Slideshow"]["Transit_Time"]
    FPS = config["Slideshow"]["FPS"]
    SCREEN_WIDTH = config["Slideshow"]["SCREEN_WIDTH"]
    SCREEN_HEIGHT = config["Slideshow"]["SCREEN_HEIGHT"]
    TRANSIT_SPEED = 1 / (TRANSIT_TIME * FPS)
    DEFAULT_IMAGES = os.path.join(DIR, "assets", "SCREENSAVER")
    SCREEN_RATIO = SCREEN_WIDTH / SCREEN_HEIGHT
    SCREEN_NAME = "Slideshow"
    
    index = 0
    running = True
    current_image = None
    images = []
    seen_image_list= []
    last_image_list = []

    def load_image(self, src):
        img = cv2.imread(src)
        if(img is None):
            raise ValueError("File is not a readable image.")
        h, w = img.shape[:2]
        new_h = max(1, round(self.SCREEN_WIDTH * h / w))
        img = cv2.resize(img, (self.SCREEN_WIDTH, new_h), interpolation=cv2.INTER_LINEAR)
    
        if(new_h > self.SCREEN_HEIGHT):
            crop_upper = (new_h - self.SCREEN_HEIGHT) // 2
            img = img[crop_upper:crop_upper + self.SCREEN_HEIGHT, :]
        elif(new_h < self.SCREEN_HEIGHT):
            # Wider than the screen: Add black bars, all images need the same size for the transition
            bar_upper = (self.SCREEN_HEIGHT - new_h) // 2
            bar_lower = self.SCREEN_HEIGHT - new_h - bar_upper
            img = cv2.copyMakeBorder(img, bar_upper, bar_lower, 0, 0,
                cv2.BORDER_CONSTANT, value = (0, 0, 0))
        return img

    def load_default_image(self):
        # Falls back to a black screen if there is no usable default image
        default_images = self.get_default_image_list()
        if(default_images):
            path = random.choice(default_images)
            try:
                return self.load_image(path)
            except Exception as e:
                logger.error("Could not load default image {img}: {err}".format(img = path, err = e))
        else:
            logger.warning("No default images found in {p}.".format(p = self.DEFAULT_IMAGES))
        return np.zeros((self.SCREEN_HEIGHT, self.SCREEN_WIDTH, 3), dtype = np.uint8)

    def get_list(self, path):
        image_list = []
        for search_term in ["*.JPG", "*.jpg", "*.PNG", "*.png"]:
            image_list.extend(glob.glob(os.path.join(path, search_term)))
        return image_list

    def get_image_list(self):
        return self.get_list(self.IMAGE_PATH)

    def get_default_image_list(self):
        return self.get_list(self.DEFAULT_IMAGES)

    def transit_to_image(self, image, state):
        if(self.current_image is not None):
            current_alpha = 0
            transit_start = self.current_image
            while(current_alpha < 1 and (self.running == state)):
                transition_image = cv2.addWeighted(
                    transit_start, 1 - current_alpha,
                    image, current_alpha, 0)
                current_alpha += self.TRANSIT_SPEED
                self.current_image = transition_image
                cv2.imshow(self.SCREEN_NAME, transition_image)
                cv2.waitKey(int(1000/self.FPS))

    def show_image(self, image, state):
        if(self.running == state):
            self.current_image = image
            cv2.imshow(self.SCREEN_NAME, self.current_image)
            cv2.waitKey(1)
        tshown = 0
        while(tshown < self.SCREEN_TIME and (self.running == state)):
            time.sleep(REACTION_TIME)
            tshown += REACTION_TIME

    def get_list_to_pick_from(self, state):
        if(state):
            new_image_list = self.get_image_list()
            if(not new_image_list):
                logger.debug("No images found in directory.")
                list_to_pick_from = self.get_default_image_list()
            else: 
                brand_new_images = tools.subtract_lists(new_image_list, self.last_image_list)
                if(not brand_new_images):
                    logger.debug("Found no new images in directory.")
                    list_to_pick_from = new_image_list
                else:
                    logger.debug("Found {n} new image(s) in directory.".format(n = len(brand_new_images)))
                    list_to_pick_from = brand_new_images
            self.last_image_list = new_image_list
        else:
            list_to_pick_from = self.get_default_image_list()


        return list_to_pick_from
    
    def toggle(self, message):
        logger.debug("New TOGGLESCREEN command received from {s}.".format(s = message))
        if(self.running):
            logger.debug("Switching off display")
        else:
            logger.debug("Switching on display")
        self.running = not self.running

    def __init__(self):
        logger.info("Starting up.")
        logger.debug("Initializing window.")
        cv2.namedWindow(self.SCREEN_NAME, cv2.WND_PROP_FULLSCREEN)
        cv2.setWindowProperty(self.SCREEN_NAME,cv2.WND_PROP_FULLSCREEN,cv2.WINDOW_FULLSCREEN)
        logger.info("Setting up IPC.")
        self.messenger = ipc.Messenger()
        self.messenger.subscribe("TOGGLESCREEN", self.toggle)
        logger.debug("Starting up initial Screensaver.")
        default_image = self.load_default_image()
        self.show_image(default_image, self.running)
        self._main_loop()

    def _main_loop(self):
        logger.info("Starting main loop.")
        while(True):
            state = self.running
            list_to_pick_from = self.get_list_to_pick_from(state = state)
            if(not list_to_pick_from):
                # Neither photos nor default images available
                image = self.load_default_image()
                self.transit_to_image(image, state)
                self.show_image(image, state)
                continue
            unseen_images = tools.subtract_lists(list_to_pick_from, self.seen_image_list)
            if(not unseen_images):
                logger.debug("All pictures have been shown, beginning new set.")
                self.seen_image_list = []
                unseen_images = list_to_pick_from
            image_path = random.choice(unseen_images)
            logger.debug("Picked {img} for display.".format(img = image_path))
            try:
                image = self.load_image(image_path)
            except Exception as e:
                logger.error("Could not load image {img}: {err}".format(img = image_path, err = e))
                image = self.load_default_image()
            
            self.seen_image_list.append(image_path)
            self.transit_to_image(image, state)
            self.show_image(image, state)

Slideshow()