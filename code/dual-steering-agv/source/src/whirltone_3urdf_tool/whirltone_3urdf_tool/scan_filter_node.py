import rclpy
from rclpy.node import Node
from sensor_msgs.msg import LaserScan
from nav_msgs.msg import Odometry
from geometry_msgs.msg import Twist

class ScanFilterNode(Node):
    def __init__(self):
        super().__init__('scan_filter_node')
        
        # 定义参数
        self.declare_parameter('linear_threshold', 0.01)
        self.declare_parameter('angular_threshold', 0.01)
        
        self.linear_threshold = self.get_parameter('linear_threshold').value
        self.angular_threshold = self.get_parameter('angular_threshold').value
        
        # 订阅里程计数据，检测小车是否静止
        self.odom_sub = self.create_subscription(
            Odometry,
            '/odom',
            self.odom_callback,
            10)
            
        # 订阅激光雷达数据
        self.scan_sub = self.create_subscription(
            LaserScan,
            '/scan',
            self.scan_callback,
            10)
            
        # 发布过滤后的激光雷达数据
        self.scan_pub = self.create_publisher(LaserScan, '/scan_filtered', 10)
        
        # 初始化静止状态
        self.is_stationary = False
        
        self.get_logger().info('Scan Filter Node started with thresholds: '
                              f'linear={self.linear_threshold}, '
                              f'angular={self.angular_threshold}')
    
    def odom_callback(self, msg):
        # 从里程计消息中提取速度
        twist = msg.twist.twist
        
        # 计算线速度和角速度的模
        linear_speed = (twist.linear.x**2 + twist.linear.y**2 + twist.linear.z**2)**0.5
        angular_speed = (twist.angular.x**2 + twist.angular.y**2 + twist.angular.z**2)**0.5
        
        # 保存旧状态用于比较
        old_state = self.is_stationary
        
        # 判断小车是否静止
        self.is_stationary = (linear_speed == 0 and 
                             angular_speed == 0)
        
        # 只在状态变化时打印日志
        if old_state != self.is_stationary:
            self.get_logger().info(f'Robot state changed to: {"stationary" if self.is_stationary else "moving"}')
    
    def scan_callback(self, msg):
        # 如果小车未静止，将激光雷达数据转发到 /scan_filtered
        if not self.is_stationary:
            self.scan_pub.publish(msg)

def main(args=None):
    rclpy.init(args=args)
    node = ScanFilterNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()