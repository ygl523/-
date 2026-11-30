#!/usr/bin/env python3

from nav_msgs.msg import OccupancyGrid
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy
from rclpy.qos import HistoryPolicy
from rclpy.qos import QoSProfile
from rclpy.qos import ReliabilityPolicy

import rclpy


class DemoMapPublisher(Node):
    def __init__(self):
        super().__init__('demo_map_publisher')
        self.declare_parameter('frame_id', 'odom')
        self.declare_parameter('resolution', 0.05)
        self.declare_parameter('width', 200)
        self.declare_parameter('height', 200)

        qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.publisher = self.create_publisher(OccupancyGrid, 'map', qos)
        self.map_msg = self.create_map()
        self.timer = self.create_timer(1.0, self.publish_map)
        self.publish_map()

    def create_map(self):
        frame_id = self.get_parameter('frame_id').value
        resolution = float(self.get_parameter('resolution').value)
        width = int(self.get_parameter('width').value)
        height = int(self.get_parameter('height').value)

        msg = OccupancyGrid()
        msg.header.frame_id = frame_id
        msg.info.resolution = resolution
        msg.info.width = width
        msg.info.height = height
        msg.info.origin.position.x = -width * resolution * 0.5
        msg.info.origin.position.y = -height * resolution * 0.5
        msg.info.origin.orientation.w = 1.0

        data = [0] * (width * height)

        def set_cell(x, y, value):
            if 0 <= x < width and 0 <= y < height:
                data[y * width + x] = value

        def draw_rect(x0, y0, x1, y1, value):
            for y in range(max(0, y0), min(height, y1)):
                for x in range(max(0, x0), min(width, x1)):
                    set_cell(x, y, value)

        # Border walls.
        draw_rect(0, 0, width, 4, 100)
        draw_rect(0, height - 4, width, height, 100)
        draw_rect(0, 0, 4, height, 100)
        draw_rect(width - 4, 0, width, height, 100)

        # A few arbitrary obstacles and partial walls.
        draw_rect(45, 35, 58, 135, 100)
        draw_rect(95, 65, 145, 78, 100)
        draw_rect(132, 110, 155, 150, 100)
        draw_rect(70, 145, 118, 158, 100)

        # Light gray unknown-looking patch for visual contrast.
        draw_rect(20, 155, 44, 180, -1)

        msg.data = data
        return msg

    def publish_map(self):
        self.map_msg.header.stamp = self.get_clock().now().to_msg()
        self.publisher.publish(self.map_msg)


def main():
    rclpy.init()
    node = DemoMapPublisher()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
