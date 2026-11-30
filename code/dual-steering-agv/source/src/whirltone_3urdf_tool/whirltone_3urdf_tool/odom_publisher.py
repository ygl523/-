import rclpy
from rclpy.node import Node
from nav_msgs.msg import Odometry
from geometry_msgs.msg import Quaternion, TransformStamped
from tf2_ros import TransformBroadcaster
from std_msgs.msg import Float64MultiArray
import math

def euler_to_quaternion(yaw, pitch, roll):
    qx = math.sin(roll/2) * math.cos(pitch/2) * math.cos(yaw/2) - math.cos(roll/2) * math.sin(pitch/2) * math.sin(yaw/2)
    qy = math.cos(roll/2) * math.sin(pitch/2) * math.cos(yaw/2) + math.sin(roll/2) * math.cos(pitch/2) * math.sin(yaw/2)
    qz = math.cos(roll/2) * math.cos(pitch/2) * math.sin(yaw/2) - math.sin(roll/2) * math.sin(pitch/2) * math.cos(yaw/2)
    qw = math.cos(roll/2) * math.cos(pitch/2) * math.cos(yaw/2) + math.sin(roll/2) * math.sin(pitch/2) * math.sin(yaw/2)
    return Quaternion(x=qx, y=qy, z=qz, w=qw)

class OdomNode(Node):
    def __init__(self):
        super().__init__('odom_publisher')

        self.tf_broadcaster = TransformBroadcaster(self)
        self.publisher = self.create_publisher(Odometry, 'odom', 10)
        self.subscription = self.create_subscription(
            Float64MultiArray,
            'sdo_values',
            self.sdo_callback,
            10)
        
        self.x = 0.0
        self.y = 0.0
        self.theta = 0.0        
        self.last_time = self.get_clock().now()
        #self.target_frequency = 20.0  # 目标频率，与 SDO 读取节点一致
        #self.min_update_interval = 1.0 / self.target_frequency

        self.get_logger().info('odom_publisher Node has been started')

        # self.speed_threshold = 0.0045  # 速度阈值，单位 m/s 电机转速20rpm，使用实际速度，由于有波动噪声。

    def sdo_callback(self, msg):
        current_time = self.get_clock().now()
        dt = (current_time - self.last_time).nanoseconds / 1e9  # 转换为秒

        #self.get_logger().info(f'Time interval (dt): {dt:.6f} seconds')

        wheel_radius = 62.5 / 1000  # 将半径从毫米转换为米
        front_wheel_speed = -(msg.data[0] / 29.86 / 60)  * 2 * math.pi * wheel_radius
        back_wheel_speed = -(msg.data[1] / 29.86 / 60)  * 2   * math.pi * wheel_radius
        
        linear_velocity = (front_wheel_speed + back_wheel_speed) / 2
        
        #self.get_logger().info(f'Front wheel speed: {front_wheel_speed} m/s, Back wheel speed: {back_wheel_speed} m/s')
        #self.get_logger().info(f'Linear velocity: {linear_velocity} m/s, Front wheel angle: {self.front_wheel_angle} °, Back wheel angle: {self.back_wheel_angle} °')
        
        average_angle = (msg.data[2] + msg.data[3]) / 2
        direction_angle = math.radians(average_angle)

        #if abs(linear_velocity) < self.speed_threshold:
        #    linear_velocity = 0.0
        
        if abs(msg.data[2] - msg.data[3]) > 1:  # 允许1°的误差，若误差大于1°则打印消息
            self.get_logger().warn('Wheels are not aligned correctly!')
        
        delta_x = linear_velocity * dt * math.cos(direction_angle)
        delta_y = linear_velocity * dt * math.sin(direction_angle)
        
        self.x += delta_x
        #self.get_logger().info(f'odom_x: {self.x} m')
        self.y += delta_y
        #self.get_logger().info(f'odom_y: {self.y} m')
        
        self.theta = direction_angle  # 更新theta

        # Create and publish odometry message
        odom = Odometry()
        odom.header.stamp = current_time.to_msg()
        odom.header.frame_id = 'odom'
        odom.child_frame_id = 'base_footprint'
        
        odom.pose.pose.position.x = self.x
        odom.pose.pose.position.y = self.y
        odom.pose.pose.position.z = 0.0
        odom.pose.pose.orientation = euler_to_quaternion(0, 0, 0)
        
        odom.twist.twist.linear.x = linear_velocity
        odom.twist.twist.angular.z = 0.0
        
        self.publisher.publish(odom)
        
        # Broadcast transform
        t = TransformStamped()
        t.header.stamp = current_time.to_msg()
        t.header.frame_id = 'odom'
        t.child_frame_id = 'base_footprint'
        t.transform.translation.x = self.x
        t.transform.translation.y = self.y
        t.transform.translation.z = 0.0
        t.transform.rotation = odom.pose.pose.orientation
        
        self.tf_broadcaster.sendTransform(t)
        
        self.last_time = current_time


def main(args=None):
    rclpy.init(args=args)
    node = OdomNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()