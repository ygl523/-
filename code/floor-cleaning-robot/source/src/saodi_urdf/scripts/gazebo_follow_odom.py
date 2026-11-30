#!/usr/bin/env python3

from gazebo_msgs.msg import EntityState
from gazebo_msgs.srv import SetEntityState
from nav_msgs.msg import Odometry
from rclpy.node import Node

import rclpy


class GazeboFollowOdom(Node):
    def __init__(self):
        super().__init__('gazebo_follow_odom')
        self.declare_parameter('entity_name', 'saodi_urdf')
        self.declare_parameter('odom_topic', '/odom')
        self.declare_parameter('service_name', '/set_entity_state')
        self.declare_parameter('z', 0.05)
        self.declare_parameter('publish_rate', 30.0)

        self.entity_name = self.get_parameter('entity_name').value
        self.z = float(self.get_parameter('z').value)
        publish_rate = float(self.get_parameter('publish_rate').value)

        self.latest_odom = None
        self.pending_future = None
        self.warned_waiting_for_service = False

        odom_topic = self.get_parameter('odom_topic').value
        service_name = self.get_parameter('service_name').value
        self.odom_sub = self.create_subscription(Odometry, odom_topic, self.odom_callback, 10)
        self.client = self.create_client(SetEntityState, service_name)
        self.timer = self.create_timer(1.0 / publish_rate, self.update_gazebo_pose)

        self.get_logger().info(
            f'Following {odom_topic} and updating Gazebo entity "{self.entity_name}"'
        )

    def odom_callback(self, msg):
        self.latest_odom = msg

    def update_gazebo_pose(self):
        if self.latest_odom is None:
            return

        if not self.client.service_is_ready():
            if not self.warned_waiting_for_service:
                self.get_logger().info('Waiting for /set_entity_state service...')
                self.warned_waiting_for_service = True
            self.client.wait_for_service(timeout_sec=0.0)
            return

        if self.pending_future is not None and not self.pending_future.done():
            return

        state = EntityState()
        state.name = self.entity_name
        state.reference_frame = 'world'
        state.pose = self.latest_odom.pose.pose
        state.pose.position.z = self.z
        state.twist = self.latest_odom.twist.twist

        request = SetEntityState.Request()
        request.state = state
        self.pending_future = self.client.call_async(request)


def main():
    rclpy.init()
    node = GazeboFollowOdom()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
