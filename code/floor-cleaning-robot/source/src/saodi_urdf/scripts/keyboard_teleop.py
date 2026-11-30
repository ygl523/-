#!/usr/bin/env python3

import select
import sys
import termios
import tty

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node

HELP = '''
Keyboard control for saodi_urdf
-------------------------------
w or ↑ : move forward
s or ↓ : move backward
a or ← : turn left
d or → : turn right
i      : increase linear speed
k      : decrease linear speed
o      : increase angular speed
l      : decrease angular speed
x/space: stop
q/Ctrl+C: quit
'''

KEY_UP = '\x1b[A'
KEY_DOWN = '\x1b[B'
KEY_RIGHT = '\x1b[C'
KEY_LEFT = '\x1b[D'


class KeyboardTeleop(Node):
    def __init__(self):
        super().__init__('keyboard_teleop')
        self.declare_parameter('linear_step', 0.05)
        self.declare_parameter('angular_step', 0.2)
        self.declare_parameter('max_linear', 0.5)
        self.declare_parameter('max_angular', 2.0)
        self.declare_parameter('default_linear', 0.15)
        self.declare_parameter('default_angular', 0.6)
        self.declare_parameter('publish_rate', 10.0)

        self.linear_step = float(self.get_parameter('linear_step').value)
        self.angular_step = float(self.get_parameter('angular_step').value)
        self.max_linear = float(self.get_parameter('max_linear').value)
        self.max_angular = float(self.get_parameter('max_angular').value)
        self.linear_speed = self.clamp(
            float(self.get_parameter('default_linear').value),
            self.max_linear,
        )
        self.angular_speed = self.clamp(
            float(self.get_parameter('default_angular').value),
            self.max_angular,
        )
        publish_rate = float(self.get_parameter('publish_rate').value)

        self.linear_velocity = 0.0
        self.angular_velocity = 0.0
        self.motion = 'stop'
        self.cmd_vel_publishers = [
            self.create_publisher(Twist, '/cmd_vel', 10),
            self.create_publisher(Twist, '/saodi_urdf/cmd_vel', 10),
        ]
        self.timer = self.create_timer(1.0 / publish_rate, self.publish_cmd_vel)

        self.get_logger().info(HELP)

    def clamp(self, value, limit):
        return max(-limit, min(limit, value))

    def handle_key(self, key):
        if key in ('w', 'W', KEY_UP):
            self.motion = 'forward'
        elif key in ('s', 'S', KEY_DOWN):
            self.motion = 'backward'
        elif key in ('a', 'A', KEY_LEFT):
            self.motion = 'left'
        elif key in ('d', 'D', KEY_RIGHT):
            self.motion = 'right'
        elif key in ('i', 'I'):
            self.linear_speed = self.clamp(self.linear_speed + self.linear_step, self.max_linear)
        elif key in ('k', 'K'):
            self.linear_speed = self.clamp(self.linear_speed - self.linear_step, self.max_linear)
        elif key in ('o', 'O'):
            self.angular_speed = self.clamp(self.angular_speed + self.angular_step, self.max_angular)
        elif key in ('l', 'L'):
            self.angular_speed = self.clamp(self.angular_speed - self.angular_step, self.max_angular)
        elif key in ('x', 'X', ' '):
            self.motion = 'stop'
        elif key in ('q', 'Q', '\x03'):
            self.stop()
            self.publish_cmd_vel()
            return False
        else:
            return True

        self.apply_motion()
        self.get_logger().info(
            f'motion: {self.motion}, linear speed: {self.linear_speed:.2f} m/s, '
            f'angular speed: {self.angular_speed:.2f} rad/s'
        )
        return True

    def apply_motion(self):
        self.linear_velocity = 0.0
        self.angular_velocity = 0.0

        if self.motion == 'forward':
            self.linear_velocity = self.linear_speed
        elif self.motion == 'backward':
            self.linear_velocity = -self.linear_speed
        elif self.motion == 'left':
            self.angular_velocity = self.angular_speed
        elif self.motion == 'right':
            self.angular_velocity = -self.angular_speed

    def stop(self):
        self.motion = 'stop'
        self.linear_velocity = 0.0
        self.angular_velocity = 0.0

    def publish_cmd_vel(self):
        twist = Twist()
        twist.linear.x = self.linear_velocity
        twist.angular.z = self.angular_velocity
        for publisher in self.cmd_vel_publishers:
            publisher.publish(twist)


def get_key(settings):
    tty.setraw(sys.stdin.fileno())
    ready, _, _ = select.select([sys.stdin], [], [], 0.1)
    key = ''
    if ready:
        key = sys.stdin.read(1)
        if key == '\x1b':
            ready, _, _ = select.select([sys.stdin], [], [], 0.01)
            if ready:
                key += sys.stdin.read(1)
            ready, _, _ = select.select([sys.stdin], [], [], 0.01)
            if ready:
                key += sys.stdin.read(1)
    termios.tcsetattr(sys.stdin, termios.TCSADRAIN, settings)
    return key


def main():
    settings = termios.tcgetattr(sys.stdin)
    rclpy.init()
    node = KeyboardTeleop()
    running = True
    try:
        while rclpy.ok() and running:
            rclpy.spin_once(node, timeout_sec=0.0)
            key = get_key(settings)
            if key:
                running = node.handle_key(key)
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        node.publish_cmd_vel()
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, settings)
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
