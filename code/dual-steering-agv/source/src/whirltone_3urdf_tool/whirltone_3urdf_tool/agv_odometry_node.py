import rclpy
from rclpy.node import Node
from std_msgs.msg import Float64MultiArray
from nav_msgs.msg import Odometry
from geometry_msgs.msg import Quaternion, TransformStamped
from tf2_ros import TransformBroadcaster
import math

def euler_to_quaternion(yaw, pitch, roll):
    qx = math.sin(roll/2) * math.cos(pitch/2) * math.cos(yaw/2) - math.cos(roll/2) * math.sin(pitch/2) * math.sin(yaw/2)
    qy = math.cos(roll/2) * math.sin(pitch/2) * math.cos(yaw/2) + math.sin(roll/2) * math.cos(pitch/2) * math.sin(yaw/2)
    qz = math.cos(roll/2) * math.cos(pitch/2) * math.sin(yaw/2) - math.sin(roll/2) * math.sin(pitch/2) * math.cos(yaw/2)
    qw = math.cos(roll/2) * math.cos(pitch/2) * math.cos(yaw/2) + math.sin(roll/2) * math.sin(pitch/2) * math.sin(yaw/2)
    return Quaternion(x=qx, y=qy, z=qz, w=qw)

class AGVOdometryNode(Node):
    def __init__(self):
        super().__init__('agv_odometry_node')
        
        # Subscribe to the sdo_values topic
        self.subscription = self.create_subscription(
            Float64MultiArray,
            'sdo_values',
            self.sdo_callback,
            10)
        
        # Create publishers
        self.odom_pub = self.create_publisher(Odometry, 'odom', 10)

        # Control whether this node publishes odom->base_footprint TF
        self.declare_parameter('publish_tf', False)
        self.publish_tf = self.get_parameter('publish_tf').get_parameter_value().bool_value
        self.tf_broadcaster = TransformBroadcaster(self) if self.publish_tf else None
        
        # AGV parameters (adjust these to match your AGV)
        self.wheelbase = 0.665  # Distance between front and rear axles
        self.wheel_radius = 0.0625  # Wheel radius
        
        # Odometry state
        self.x = 0.0
        self.y = 0.0
        self.theta = 0.0
        self.last_time = self.get_clock().now()
        
        self.get_logger().info('AGV Odometry Node has been started')
        #self.speed_threshold = 10  # 速度阈值，单位 m/s 电机转速20rpm，使用实际速度，由于有波动噪声。

    def sdo_callback(self, msg):
        current_time = self.get_clock().now()
        dt = (current_time - self.last_time).nanoseconds / 1e9  # Convert to seconds
    
        # Extract data from the message
        front_wheel_speed = msg.data[0] / 29.86 * (2 * math.pi * self.wheel_radius / 60)  # Convert RPM to m/s
        rear_wheel_speed = msg.data[1] / 29.86 * (2 * math.pi * self.wheel_radius / 60)  # Convert RPM to m/s
        front_wheel_angle = math.radians(msg.data[2])  # Convert degrees to radians
        rear_wheel_angle = math.radians(msg.data[3])  # Convert degrees to radians

        # Define velocity threshold to determine if the AGV is moving
        velocity_threshold = 0.0  # m/s, adjust as needed
    
        # Check if the vehicle is spinning in place
        spinning_in_place = (abs(front_wheel_angle - math.pi/2) < 1e-2 and abs(rear_wheel_angle + math.pi/2) < 1e-2) or \
                            (abs(front_wheel_angle + math.pi/2) < 1e-2 and abs(rear_wheel_angle - math.pi/2) < 1e-2)
    
        lateral_or_diagonal_motion = abs(front_wheel_angle - rear_wheel_angle) < 1e-2 and \
                                    (abs(front_wheel_speed) > velocity_threshold or abs(rear_wheel_speed) > velocity_threshold)

        # Calculate linear and angular velocities
        if spinning_in_place:
            # Spinning in place
            v = -(front_wheel_speed + rear_wheel_speed) / 2
            v_x = 0.0  
            v_y = 0.0
            omega = 2 * v / self.wheelbase
            theta_increment = omega * dt
            #max_increment = 0.05  # 限制单次增量为 0.1 弧度（约 5.73 度）
            #if abs(theta_increment) > max_increment:
                #self.get_logger().warn(f"Large theta increment: {theta_increment}, limiting to {max_increment}")
                #theta_increment = max(min(theta_increment, max_increment), -max_increment)
            self.theta += theta_increment            
            #self.theta += omega * dt
            #self.get_logger().info(f"dt: {dt}")
            #self.get_logger().info(f"self.theta: {self.theta}")
        elif lateral_or_diagonal_motion:
            v = -rear_wheel_speed
            v_x = v * math.cos(front_wheel_angle)
            v_y = v * math.sin(front_wheel_angle)
            omega = 0.0
            direction_angle = rear_wheel_angle  # Use rear wheel angle as reference
            self.x += v * math.cos(direction_angle + self.theta) * dt
            self.y += v * math.sin(direction_angle + self.theta) * dt
            #self.theta = direction_angle  # Only update theta when actually moving
        else:
            # Normal motion: Rear wheel fixed, front wheel steering
            v_rear = -rear_wheel_speed  # Rear wheel speed (m/s), negative due to sign convention
            theta_front = front_wheel_angle  # Front wheel steering angle (radians)
        
            # Linear velocity at the center of the chassis (base_link frame)
            v_x = v_rear  # Along x-axis (forward)
            v_y = v_rear * math.tan(theta_front) / 2  # Along y-axis (lateral due to steering)
            #v_y = 0.0
            # Angular velocity
            omega = v_rear * math.tan(theta_front) / self.wheelbase  # Positive for clockwise turn when theta_front > 0
        
            # Update position in odom frame only if moving
            if abs(v_rear) > velocity_threshold:  # Check if there's significant motion
                if abs(omega) > 1e-6:  # Moving in an arc
                    #r = math.sqrt((v_x / omega)**2 + 0.3325**2)  # Turning radius based on x-component
                    r = v_x / omega  # Turning radius based on x-component
                    delta_theta = omega * dt
                    self.x += r * (math.sin(self.theta + delta_theta) - math.sin(self.theta))
                    #self.y -= r * (math.cos(self.theta + delta_theta) - math.cos(self.theta))
                    
                    self.y += r * (math.cos(self.theta) - math.cos(self.theta + delta_theta))
                    self.theta += delta_theta
                else:  # Straight line motion (omega ≈ 0)
                    self.x += v_x * math.cos(self.theta) * dt
                    self.y += v_x * math.sin(self.theta) * dt
            else:
                # If not moving, keep velocities for odom message but don't update pose
                v_x = 0.0
                v_y = 0.0
                omega = 0.0
    
        # Normalize theta
        self.theta = math.atan2(math.sin(self.theta), math.cos(self.theta))
    
        # Create and publish odometry message
        odom = Odometry()
        odom.header.stamp = current_time.to_msg()
        odom.header.frame_id = 'odom'
        odom.child_frame_id = 'base_footprint'
    
        odom.pose.pose.position.x = self.x     #机器人当前位置在x方向上的坐标 参考odom frame  
        odom.pose.pose.position.y = self.y     #机器人当前位置在y方向上的坐标 参考odom frame
        odom.pose.pose.position.z = 0.0
    
        if lateral_or_diagonal_motion:
            odom.pose.pose.orientation = euler_to_quaternion(self.theta, 0, 0)  # Use current theta, not reset to 0
            odom.twist.twist.angular.z = 0.0    
        else:
            odom.twist.twist.angular.z = omega
            odom.pose.pose.orientation = euler_to_quaternion(self.theta, 0, 0)
    
        odom.twist.twist.linear.x = v_x
        odom.twist.twist.linear.y = v_y
    
        # Fill reasonable covariance (diagonal) to aid sensor fusion
        # pose.covariance order: x y z roll pitch yaw
        pose_cov = [0.0] * 36
        pose_cov[0] = 1e-3      # x
        pose_cov[7] = 1e-3      # y
        pose_cov[14] = 1e6      # z (unused in 2D)
        pose_cov[21] = 1e6      # roll (unused in 2D)
        pose_cov[28] = 1e6      # pitch (unused in 2D)
        pose_cov[35] = 1e-3     # yaw
        odom.pose.covariance = pose_cov

        # twist.covariance order: vx vy vz vroll vpitch vyaw
        twist_cov = [0.0] * 36
        twist_cov[0] = 1e-3     # vx  0.001
        twist_cov[7] = 1e-3     # vy
        twist_cov[14] = 1e6     # vz (unused in 2D)
        twist_cov[21] = 1e6     # vroll (unused in 2D)
        twist_cov[28] = 1e6     # vpitch (unused in 2D)
        twist_cov[35] = 1e-3    # vyaw
        odom.twist.covariance = twist_cov

        self.odom_pub.publish(odom)
    
        # Broadcast transform (optional, disabled when using robot_localization)
        if self.publish_tf:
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
    node = AGVOdometryNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()
