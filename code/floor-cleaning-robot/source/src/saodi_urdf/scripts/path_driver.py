#!/usr/bin/env python3

import math

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node


class PathDriver(Node):
    def __init__(self):
        super().__init__('path_driver')
        self.declare_parameter('pattern', 'obstacle_loop')
        self.declare_parameter('loop_size', 0.0)
        self.declare_parameter('ring_radius', 0.35)
        self.declare_parameter('points_per_circle', 72)
        self.declare_parameter('goal_tolerance', 0.06)
        self.declare_parameter('max_linear', 0.18)
        self.declare_parameter('max_angular', 0.9)
        self.declare_parameter('olympic_max_linear', 0.26)
        self.declare_parameter('olympic_max_angular', 1.1)
        self.declare_parameter('cruise_max_linear', 0.32)
        self.declare_parameter('cruise_max_angular', 1.2)
        self.declare_parameter('linear_gain', 0.8)
        self.declare_parameter('angular_gain', 2.5)
        self.declare_parameter('publish_rate', 30.0)
        self.declare_parameter('safety_margin', 0.25)

        self.pattern = self.get_parameter('pattern').value
        self.loop_size = float(self.get_parameter('loop_size').value)
        self.ring_radius = float(self.get_parameter('ring_radius').value)
        self.points_per_circle = max(12, int(self.get_parameter('points_per_circle').value))
        self.goal_tolerance = float(self.get_parameter('goal_tolerance').value)
        self.max_linear = float(self.get_parameter('max_linear').value)
        self.max_angular = float(self.get_parameter('max_angular').value)
        self.olympic_max_linear = float(self.get_parameter('olympic_max_linear').value)
        self.olympic_max_angular = float(self.get_parameter('olympic_max_angular').value)
        self.cruise_max_linear = float(self.get_parameter('cruise_max_linear').value)
        self.cruise_max_angular = float(self.get_parameter('cruise_max_angular').value)
        self.linear_gain = float(self.get_parameter('linear_gain').value)
        self.angular_gain = float(self.get_parameter('angular_gain').value)
        self.safety_margin = float(self.get_parameter('safety_margin').value)
        publish_rate = float(self.get_parameter('publish_rate').value)
        self.obstacles = [
            (-2.75, -3.25, -2.10, 1.75),
            (-0.25, -1.75, 2.25, -1.10),
            (1.60, 0.50, 2.75, 2.50),
            (-1.50, 2.25, 0.90, 2.90),
        ]
        self.map_min = -4.8 + self.safety_margin
        self.map_max = 4.8 - self.safety_margin

        self.pose = None
        self.start_pose = None
        self.waypoints = []
        self.target_index = 0
        self.finished = False

        self.cmd_vel_publishers = [
            self.create_publisher(Twist, '/cmd_vel', 10),
            self.create_publisher(Twist, '/saodi_urdf/cmd_vel', 10),
        ]
        self.odom_sub = self.create_subscription(Odometry, '/odom', self.odom_callback, 10)
        self.timer = self.create_timer(1.0 / publish_rate, self.control_loop)

        self.get_logger().info(
            f'Path driver started, pattern="{self.pattern}". Waiting for /odom...'
        )

    def odom_callback(self, msg):
        position = msg.pose.pose.position
        orientation = msg.pose.pose.orientation
        yaw = self.yaw_from_quaternion(orientation.z, orientation.w)
        self.pose = (position.x, position.y, yaw)

        if self.start_pose is None:
            self.start_pose = self.pose
            self.waypoints = self.create_waypoints()
            if not self.path_is_safe(self.waypoints):
                self.finished = True
                self.get_logger().error(
                    'Generated path is too close to a wall or obstacle. '
                    'Reduce ring_radius/loop_size or safety_margin.'
                )
                return
            self.get_logger().info(f'Loaded {len(self.waypoints)} safe waypoints.')

    def yaw_from_quaternion(self, z, w):
        return math.atan2(2.0 * w * z, 1.0 - 2.0 * z * z)

    def create_waypoints(self):
        if self.pattern == 'obstacle_loop':
            return self.create_obstacle_loop()
        if self.pattern == 'olympic_rings':
            return self.create_olympic_rings()
        if self.pattern == 'whole_house_cruise':
            return self.create_whole_house_cruise()
        raise RuntimeError(
            f'Unsupported pattern "{self.pattern}". '
            'Use obstacle_loop, olympic_rings, or whole_house_cruise.'
        )

    def create_obstacle_loop(self):
        start_x, start_y, _ = self.start_pose
        if self.loop_size > 0.0:
            size = self.loop_size
            return [
                (start_x + size, start_y),
                (start_x + size, start_y + size),
                (start_x, start_y + size),
                (start_x, start_y),
            ]

        return [
            (start_x - 0.70, start_y - 0.35),
            (start_x - 0.70, start_y - 2.35),
            (start_x + 2.95, start_y - 2.35),
            (start_x + 2.95, start_y - 0.35),
            (start_x, start_y),
        ]

    def create_olympic_rings(self):
        start_x, start_y, _ = self.start_pose
        radius = self.ring_radius
        vertical_offset = -0.9 * radius
        base_x = start_x - 0.70
        base_y = start_y - 2.65
        centers = [
            (base_x + 0.0, base_y + 0.0),
            (base_x + 2.2 * radius, base_y + 0.0),
            (base_x + 4.4 * radius, base_y + 0.0),
            (base_x + 1.1 * radius, base_y + vertical_offset),
            (base_x + 3.3 * radius, base_y + vertical_offset),
        ]

        waypoints = [
            (start_x - 0.70, start_y - 0.35),
            (start_x - 0.70, start_y - 2.65),
        ]
        for center_x, center_y in centers:
            waypoints.append((center_x + radius, center_y))
            for index in range(1, self.points_per_circle + 1):
                angle = 2.0 * math.pi * index / self.points_per_circle
                waypoints.append((
                    center_x + radius * math.cos(angle),
                    center_y + radius * math.sin(angle),
                ))
        return waypoints

    def create_whole_house_cruise(self):
        start_x, start_y, _ = self.start_pose
        return [
            (start_x + 1.25, start_y + 0.00),
            (start_x + 1.25, start_y + 3.55),
            (start_x + 3.60, start_y + 3.55),
            (start_x + 3.60, start_y - 3.60),
            (start_x - 1.60, start_y - 3.60),
            (start_x - 3.60, start_y - 3.60),
            (start_x - 3.60, start_y + 3.60),
            (start_x + 1.25, start_y + 3.60),
            (start_x + 3.55, start_y + 3.60),
            (start_x + 3.55, start_y + 0.00),
            (start_x + 3.55, start_y - 3.20),
            (start_x - 1.60, start_y - 3.20),
            (start_x - 1.60, start_y + 1.80),
            (start_x + 1.20, start_y + 1.80),
            (start_x + 1.20, start_y + 0.00),
            (start_x, start_y),
        ]

    def path_is_safe(self, waypoints):
        previous_x, previous_y, _ = self.start_pose
        for target_x, target_y in waypoints:
            if not self.segment_is_safe(previous_x, previous_y, target_x, target_y):
                self.get_logger().error(
                    f'Unsafe segment: ({previous_x:.2f}, {previous_y:.2f}) -> '
                    f'({target_x:.2f}, {target_y:.2f})'
                )
                return False
            previous_x, previous_y = target_x, target_y
        return True

    def segment_is_safe(self, start_x, start_y, target_x, target_y):
        length = math.hypot(target_x - start_x, target_y - start_y)
        steps = max(1, int(length / 0.03))
        for step in range(steps + 1):
            ratio = step / steps
            x = start_x + (target_x - start_x) * ratio
            y = start_y + (target_y - start_y) * ratio
            if not self.point_is_safe(x, y):
                return False
        return True

    def point_is_safe(self, x, y):
        if x < self.map_min or x > self.map_max or y < self.map_min or y > self.map_max:
            return False

        for min_x, min_y, max_x, max_y in self.obstacles:
            if (
                min_x - self.safety_margin <= x <= max_x + self.safety_margin
                and min_y - self.safety_margin <= y <= max_y + self.safety_margin
            ):
                return False
        return True

    def control_loop(self):
        if self.pose is None or self.finished:
            return

        if self.target_index >= len(self.waypoints):
            self.stop()
            self.finished = True
            self.get_logger().info('Path finished. Robot stopped.')
            return

        x, y, yaw = self.pose
        target_x, target_y = self.waypoints[self.target_index]
        dx = target_x - x
        dy = target_y - y
        distance = math.hypot(dx, dy)

        if distance <= self.goal_tolerance:
            self.target_index += 1
            return

        target_yaw = math.atan2(dy, dx)
        yaw_error = self.normalize_angle(target_yaw - yaw)

        twist = Twist()
        if abs(yaw_error) < 1.0:
            twist.linear.x = min(self.active_max_linear(), self.linear_gain * distance)
        twist.angular.z = self.clamp(
            self.angular_gain * yaw_error,
            -self.active_max_angular(),
            self.active_max_angular(),
        )
        self.publish_twist(twist)

    def active_max_linear(self):
        if self.pattern == 'olympic_rings':
            return self.olympic_max_linear
        if self.pattern == 'whole_house_cruise':
            return self.cruise_max_linear
        return self.max_linear

    def active_max_angular(self):
        if self.pattern == 'olympic_rings':
            return self.olympic_max_angular
        if self.pattern == 'whole_house_cruise':
            return self.cruise_max_angular
        return self.max_angular

    def normalize_angle(self, angle):
        while angle > math.pi:
            angle -= 2.0 * math.pi
        while angle < -math.pi:
            angle += 2.0 * math.pi
        return angle

    def clamp(self, value, minimum, maximum):
        return max(minimum, min(maximum, value))

    def stop(self):
        self.publish_twist(Twist())

    def publish_twist(self, twist):
        for publisher in self.cmd_vel_publishers:
            publisher.publish(twist)


def main():
    rclpy.init()
    node = PathDriver()
    try:
        rclpy.spin(node)
    except RuntimeError as error:
        node.get_logger().error(str(error))
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
