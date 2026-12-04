import serial
from glob import glob
import rclpy
from rclpy.node import Node
import math
import queue
import socket
from sensor_msgs.msg import Joy
from packager_msgs.msg import MotorControl, Gps

import sys
import threading

try:
    import RPi.GPIO as GPIO
except ImportError:  # e.g. developing off-Pi
    GPIO = None


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


class WriterWrapper:
    def __init__(self, writer, writer_cb):
        self.writer = writer
        self.writer_cb = writer_cb

    def __call__(self, input):
        return self.writer_cb(input)


class MinimalSubscriber(Node):
    reversing = 1  # B button
    auto_button = 0  # A button
    throttle = 5  # RT
    steering = 0  # left stick horizontal axis
    gps_button = 2

    # Safety light relays (BCM numbering), same wiring as light_test.py
    #   green (manual): BCM 6,  energizes on LOW  (active low), solid while auto is False
    #   red   (auto):   BCM 26, energizes on HIGH (active high), flashing while auto is True
    GREEN_PIN = 6
    RED_PIN = 26
    GREEN_ON, GREEN_OFF = 0, 1
    RED_ON, RED_OFF = 1, 0
    FLASH_HALF_PERIOD = 0.5  # seconds red is on, then off

    def __init__(self):
        super().__init__("arduino_control")
        self._auto = None  # unknown until first set, so lights always get driven
        self._init_lights()
        self.joy = self.create_subscription(Joy, "joy", self.listener_callback, 1)
        self.joy
        self.motor_control = self.create_subscription(
            MotorControl, "motor_control", self.motor_control_callback, 1
        )
        self.gps_sub = self.create_subscription(
            Gps, "gps", self.gps_callback, 1
        )
        self.declare_parameter("testing", "false")
        self.testing_timer = self.create_timer(1, self.check_params)
        self.joy
        self.ser = serial.Serial("/dev/arduino", 115200, timeout=0)
        self.auto = False  # setter drives the lights
        self.gps = False
        self.prev_auto_button = False
        self.prev_gps_button = False

    def _init_lights(self):
        self.lights_ready = False
        self._flash_stop = None
        self._flash_thread = None
        if GPIO is None:
            self.get_logger().warn("RPi.GPIO not installed; safety lights disabled")
            return
        try:
            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)  # avoid "channel already in use" after a crash
            # Start in the manual state (auto starts False) so the relays
            # don't drop if the pins were already in that state.
            GPIO.setup(self.GREEN_PIN, GPIO.OUT, initial=self.GREEN_ON)
            GPIO.setup(self.RED_PIN, GPIO.OUT, initial=self.RED_OFF)
            self.lights_ready = True
        except Exception as e:
            self.get_logger().error(f"Could not set up safety lights: {e}")

    def _flash_loop(self, stop):
        while not stop.is_set():
            GPIO.output(self.RED_PIN, self.RED_ON)
            if stop.wait(self.FLASH_HALF_PERIOD):
                break
            GPIO.output(self.RED_PIN, self.RED_OFF)
            stop.wait(self.FLASH_HALF_PERIOD)

    def _stop_flashing(self):
        if self._flash_thread is not None:
            self._flash_stop.set()
            self._flash_thread.join()
            self._flash_thread = None
            self._flash_stop = None

    def _update_lights(self):
        if not self.lights_ready:
            return
        self._stop_flashing()
        if self._auto:
            GPIO.output(self.GREEN_PIN, self.GREEN_OFF)
            self._flash_stop = threading.Event()
            self._flash_thread = threading.Thread(
                target=self._flash_loop, args=(self._flash_stop,), daemon=True
            )
            self._flash_thread.start()
        else:
            GPIO.output(self.RED_PIN, self.RED_OFF)
            GPIO.output(self.GREEN_PIN, self.GREEN_ON)

    @property
    def auto(self):
        return self._auto

    @auto.setter
    def auto(self, value):
        value = bool(value)
        if value == self._auto:
            return
        self._auto = value
        self._update_lights()

    def destroy_node(self):
        # Stop the flasher thread first, then release the pins. Note that
        # cleanup() turns both pins back into inputs, so both relays
        # de-energize (no light) once the node is gone.
        if self.lights_ready:
            self._stop_flashing()
            GPIO.output(self.RED_PIN, self.RED_OFF)
            GPIO.output(self.GREEN_PIN, self.GREEN_OFF)
            GPIO.cleanup([self.GREEN_PIN, self.RED_PIN])
            self.lights_ready = False
        super().destroy_node()

    def check_params(self):
        if self.get_parameter("testing").get_parameter_value().string_value == "true":
            self.auto = True
            
        self.testing_timer.cancel()


    def getMotor0(self, throttle, steering, reversing):
        # Convert values to match equation notation
        a = -(throttle - 1.0) / 2 * (-2 * reversing + 1)
        b = -steering

        result = (-(a / 4) * (b + math.sqrt(b * b)) * b) + ((a + 1) / 2)
        return result * 100  # percentage

    def getMotor1(self, throttle, steering, reversing):
        # Convert values to match equation notation
        a = -(throttle - 1.0) / 2 * (-2 * reversing + 1)
        b = -steering

        result = (-(a / 4) * (b - math.sqrt(b * b)) * b) + ((a + 1) / 2)
        return result * 100  # percentage

    @staticmethod
    def get_serial():
        try:
            return serial.Serial("/dev/arduino", 115200)
        except:
            eprint("Could not find serial port. Exiting.")
            exit(-1)

    def get_writer(self):
        if self.get_parameter("testing").get_parameter_value().string_value == "false":
            ser = MinimalSubscriber.get_serial()
            return WriterWrapper(ser, ser.write)
        else:
            self.auto = True
            return WriterWrapper(None, eprint)

    def driveMotors(self, dutyCycle_M0, dutyCycle_M1):
        try:
            eprint("Connecting to device...")
            writer = self.get_writer()
            #ser = serial.Serial('/dev/arduino', 115200)
            dutyCycle_M0 = int(dutyCycle_M0)
            dutyCycle_M1 = int(dutyCycle_M1)

            message = "<motor, " + str(dutyCycle_M0) + ", " + str(dutyCycle_M1) + ">"
            eprint(f"Sending message: {message}")
            #ser.write(message.encode("UTF-8"))
            writer(message.encode("UTF-8"))

        except Exception as e:
            eprint(f"Error with sending motor values {e}")

    def gps_callback(self, gps):
        if self.gps:
            throttle = self.gps.throttle
            steering = self.gps.steering
            dutyCycle_M0 = int(self.getMotor0(throttle, steering, False))
            dutyCycle_M1 = int(self.getMotor1(throttle, steering, False))

            self.driveMotors(dutyCycle_M0, dutyCycle_M1)

    def motor_control_callback(self, controls):
        if self.auto:
            eprint('Running motor control callback...')
            eprint('Recieved motor control')
            a = controls.throttle
            b = controls.steering
            eprint(f'Got: {a}, {b}')
            m0 = (-(a / 4) * (b + math.sqrt(b * b)) * b) + ((a + 1) / 2)
            m1 = (-(a / 4) * (b - math.sqrt(b * b)) * b) + ((a + 1) / 2)
            dutyCycle_M0 = int(m0 * 100)
            dutyCycle_M1 = int(m1 * 100)

            self.driveMotors(dutyCycle_M0, dutyCycle_M1)

    def listener_callback(self, controls):
        eprint("Callback called auto_button ",self.auto_button)
        # if button is pressed
        if controls.buttons[self.auto_button]:
            self.prev_auto_button = True
            eprint("Callback auto button pressed")

        # once button is released
        elif self.prev_auto_button == True and not controls.buttons[self.auto_button]:
            self.auto = not self.auto
            self.prev_auto_button = False

        # if button is pressed
        if controls.buttons[self.gps_button]:
            self.prev_gps_button = True
        # once button is released
        elif self.prev_gps_button == True and not controls.buttons[self.gps_button]:
            self.gps = not self.gps
            self.prev_gps_button = False

        if not self.auto and not self.gps:
            throttle = controls.axes[self.throttle]
            steering = controls.axes[self.steering]
            reverse = controls.buttons[self.reversing]
            dutyCycle_M0 = int(self.getMotor0(throttle, steering, reverse))
            dutyCycle_M1 = int(self.getMotor1(throttle, steering, reverse))
            eprint(f"Sending duty cycles: {dutyCycle_M0}, {dutyCycle_M1}")

            self.driveMotors(dutyCycle_M0, dutyCycle_M1)


def main(args=None):
    rclpy.init(args=args)

    minimal_subscriber = MinimalSubscriber()

    try:
        rclpy.spin(minimal_subscriber)
    except KeyboardInterrupt:
        pass
    finally:
        # Runs on Ctrl-C / launch shutdown too, so the lights end in a known state
        minimal_subscriber.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
