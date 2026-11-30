import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Imu


class ImuCovRepublisher(Node):
    def __init__(self):
        super().__init__('imu_cov_republisher')

        # Parameters
        self.declare_parameter('input_topic', '/imu')
        self.declare_parameter('output_topic', '/imu_cov')
        self.declare_parameter('orientation_enable', False)
        self.declare_parameter('orientation_std_deg', 9999.0)
        self.declare_parameter('gyro_std', 0.02)  # rad/s
        self.declare_parameter('accel_std', 0.2)  # m/s^2
        self.declare_parameter('gyro_deadband_z', 0.005)  # rad/s, zero-out small z-rate

        input_topic = self.get_parameter('input_topic').get_parameter_value().string_value
        self.output_topic = self.get_parameter('output_topic').get_parameter_value().string_value
        self.orientation_enable = self.get_parameter('orientation_enable').get_parameter_value().bool_value
        self.orientation_std_deg = self.get_parameter('orientation_std_deg').get_parameter_value().double_value
        self.gyro_std = self.get_parameter('gyro_std').get_parameter_value().double_value
        self.accel_std = self.get_parameter('accel_std').get_parameter_value().double_value
        self.gyro_deadband_z = self.get_parameter('gyro_deadband_z').get_parameter_value().double_value

        self.sub = self.create_subscription(Imu, input_topic, self.cb, 50)
        self.pub = self.create_publisher(Imu, self.output_topic, 10)

    def cb(self, msg: Imu):
        out = Imu()
        out.header = msg.header
        out.orientation = msg.orientation
        out.angular_velocity = msg.angular_velocity
        out.linear_acceleration = msg.linear_acceleration

        # Orientation covariance
        out.orientation_covariance = [0.0] * 9
        if self.orientation_enable:
            var = (self.orientation_std_deg * 3.141592653589793 / 180.0) ** 2
        else:
            var = 1e12  # effectively disable orientation fusion
        out.orientation_covariance[0] = var
        out.orientation_covariance[4] = var
        out.orientation_covariance[8] = var

        # Gyro covariance (rad/s)^2
        gvar = self.gyro_std ** 2
        out.angular_velocity_covariance = [0.0] * 9
        out.angular_velocity_covariance[0] = gvar
        out.angular_velocity_covariance[4] = gvar
        out.angular_velocity_covariance[8] = gvar

        # Apply deadband on z gyro to reduce drift when stationary
        if abs(out.angular_velocity.z) < self.gyro_deadband_z:
            out.angular_velocity.z = 0.0

        # Accel covariance (m/s^2)^2
        avar = self.accel_std ** 2
        out.linear_acceleration_covariance = [0.0] * 9
        out.linear_acceleration_covariance[0] = avar
        out.linear_acceleration_covariance[4] = avar
        out.linear_acceleration_covariance[8] = avar

        self.pub.publish(out)


def main(args=None):
    rclpy.init(args=args)
    node = ImuCovRepublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()


