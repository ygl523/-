#!/usr/bin/env python3

import rclpy
from rclpy.node import Node
from canopen_interfaces.srv import COWrite
from std_msgs.msg import Float64MultiArray
import sys, select, termios, tty
import math

class TeleopKeyboard(Node):
    def __init__(self):
        super().__init__('teleop_keyboard')
        # 创建服务客户端
        self.travel_1_cli = self.create_client(COWrite, '/travel_1/sdo_write')
        self.travel_2_cli = self.create_client(COWrite, '/travel_2/sdo_write')
        self.steering_1_cli = self.create_client(COWrite, '/steering_1/sdo_write')
        self.steering_2_cli = self.create_client(COWrite, '/steering_2/sdo_write')
        self.travel_1_control_cli = self.create_client(COWrite, '/travel_1/sdo_write')
        self.travel_2_control_cli = self.create_client(COWrite, '/travel_2/sdo_write')
        self.steering_1_control_cli = self.create_client(COWrite, '/steering_1/sdo_write')
        self.steering_2_control_cli = self.create_client(COWrite, '/steering_2/sdo_write')

        while not self.travel_1_cli.wait_for_service(timeout_sec=1.0):
            self.get_logger().info('travel_1 service not available, waiting again...')
        # ... 其他服务等待 ...

        self.travel_req = COWrite.Request()
        self.steering_req = COWrite.Request()
        self.control_req = COWrite.Request()

        self.settings = termios.tcgetattr(sys.stdin)
        self.front_speed = 0  # 前轮速度
        self.rear_speed = 0   # 后轮速度
        self.speed_change = 200000  # 每次增减速步长（约20rpm）
        
        # 添加渐进加速相关变量
        self.target_rear_speed = 0  # 目标后轮速度
        self.target_front_speed = 0  # 目标前轮速度
        self.max_speed = 15000000  # 最大速度
        self.acceleration = 3000000  # 每个周期的加速度
        
        # 添加原地旋转专用参数
        self.max_rotation_speed = 1200000  # 原地旋转最大速度（比直线行驶慢）
        self.rotation_acceleration = 300000  # 原地旋转加速度（比直线行驶慢）
        
        self.is_accelerating = False  # 是否正在加速过程中
        self.is_rotation_mode = False  # 是否为原地旋转模式
        
        self.counterclockwise_angle = 50000
        self.clockwise_angle = -50000
        self.current_angle = 0
        self.current_theta_deg = 0.0  # 当前前轮转角（单位：度）
        self.current_theta_deg2 = 0.0  # 当前后轮转角（单位：度）
        self.sdo_sub = self.create_subscription(
            Float64MultiArray,
            'sdo_values',
            self.sdo_callback,
            10
        )

        # 初始化时停止电机和舵轮
        self.send_travel_command(0, 0)
        self.send_steering_command(0)

        # 创建定时器
        self.timer = self.create_timer(0.1, self.timer_callback)
        self.print_usage()

    def sdo_callback(self, msg):
        if len(msg.data) >= 4:
            self.current_theta_deg = msg.data[2]
            self.current_theta_deg2 = msg.data[3]
            # self.get_logger().info(f'Current theta: {self.current_theta_deg}°')
        else:
            self.get_logger().warn('Received incomplete sdo_values data')

    def get_key(self):
        tty.setraw(sys.stdin.fileno())
        rlist, _, _ = select.select([sys.stdin], [], [], 0.1)
        if rlist:
            key = sys.stdin.read(1)
        else:
            key = ''
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.settings)
        return key

    def send_travel_command(self, speed_1, speed_2):
        self.travel_req.index = 0x60FF
        self.travel_req.subindex = 0x0
        speed_1 = int(speed_1)
        if speed_1 < 0:
            speed_1 = speed_1 & 0xFFFFFFFF
        self.travel_req.data = speed_1
        self.travel_1_cli.call_async(self.travel_req)
        speed_2 = int(speed_2)
        if speed_2 < 0:
            speed_2 = speed_2 & 0xFFFFFFFF
        self.travel_req.data = speed_2
        self.travel_2_cli.call_async(self.travel_req)

    def send_steering_command(self, angle):
        self.steering_req.index = 0x607A
        self.steering_req.subindex = 0x0
        if angle < 0:
            angle = angle & 0xFFFFFFFF
        self.steering_req.data = angle
        self.steering_1_cli.call_async(self.steering_req)
        self.steering_2_cli.call_async(self.steering_req)

    def send_control_command(self, node, value):
        self.control_req.index = 0x6040
        self.control_req.subindex = 0x0
        self.control_req.data = value
        node.call_async(self.control_req)

    def print_usage(self):
        usage_message = """
        启动键盘控制:
        ---------------------------
        移动控制:
        f : 四个电机均使能，全向轮模式
        g : 后驱前转向（后轮不转向）
        w : 前进
        s : 后退
        a : 逆时针转向
        d : 顺时针转向
        r : 逆时针转向90°
        t : 顺时针转向90°
        v : 前轮逆时针90°,后轮顺时针90°
        b : 前轮顺时针90°,后轮逆时针90°
        z : 前轮-100000,后轮100000
        x : 前轮100000,后轮-100000
        q : 增加速度
        e : 减少速度
        j : 设置转速为0
        k : 停止并重置
        CTRL-C : 退出
        """
        print(usage_message)

    def timer_callback(self):
        key = self.get_key()
        if key == 'f':
            self.send_control_command(self.travel_1_control_cli, 0x2F)
            self.send_control_command(self.travel_2_control_cli, 0x2F)
            self.send_control_command(self.steering_1_control_cli, 0x103F)
            self.send_control_command(self.steering_2_control_cli, 0x103F)
            self.get_logger().info('已切换为斜移模式')
        elif key == 'g':
            self.send_control_command(self.travel_1_control_cli, 0x06)
            self.send_control_command(self.travel_2_control_cli, 0x2F)
            self.send_control_command(self.steering_1_control_cli, 0x103F)
            self.send_control_command(self.steering_2_control_cli, 0x06)
            self.get_logger().info('已切换为后驱前转向模式')
        elif key == 'w':  # 前进 - 修改为渐进加速
            if self.is_rotation_mode:
                self.target_rear_speed = -self.max_rotation_speed
                self.get_logger().info('开始原地旋转（逆时针）')
            else:
                self.target_rear_speed = -self.max_speed
                self.get_logger().info('开始前进加速')
            self.is_accelerating = True
        elif key == 's':  # 后退 - 修改为渐进加速
            if self.is_rotation_mode:
                self.target_rear_speed = self.max_rotation_speed
                self.get_logger().info('开始原地旋转（顺时针）')
            else:
                self.target_rear_speed = self.max_speed
                self.get_logger().info('开始后退加速')
            self.is_accelerating = True
        elif key == 'a':
            self.current_angle += self.counterclockwise_angle
            self.send_steering_command(self.current_angle)
        elif key == 'd':
            self.current_angle += self.clockwise_angle
            self.send_steering_command(self.current_angle)
        elif key == 'r':
            self.current_angle = 550000
            self.send_steering_command(self.current_angle)
        elif key == 't':
            self.current_angle = -550000
            self.send_steering_command(self.current_angle)
        elif key == 'v':
            self.steering_req.data = 550000
            self.steering_1_cli.call_async(self.steering_req)
            self.steering_req.data = int(-550000 & 0xFFFFFFFF)
            self.steering_2_cli.call_async(self.steering_req)
            self.is_rotation_mode = True  # 设置为旋转模式
            self.get_logger().info('已设置为原地旋转模式')
        elif key == 'b':
            self.steering_req.data = int(-550000 & 0xFFFFFFFF)
            self.steering_1_cli.call_async(self.steering_req)
            self.steering_req.data = 550000
            self.steering_2_cli.call_async(self.steering_req)
            self.is_rotation_mode = True  # 设置为旋转模式
            self.get_logger().info('已设置为原地旋转模式')
        elif key == 'z':
            self.front_speed = -100000
            self.rear_speed = 100000
            self.send_travel_command(self.front_speed, self.rear_speed)
        elif key == 'x':
            self.front_speed = 100000
            self.rear_speed = -100000
            self.send_travel_command(self.front_speed, self.rear_speed)
        #elif key == 'q':  # 增加速度
        #    if self.rear_speed >= 0:  # 后退方向，增加正值
        #        self.rear_speed += self.speed_change
        #    else:  # 前进方向，减小负值
        #        self.rear_speed -= self.speed_change
        #    theta_rad = math.radians(self.current_theta_deg)
        #    theta_rad2 = math.radians(self.current_theta_deg2)
        #    if abs(math.cos(theta_rad)) > 0.01 and abs(theta_rad2) < 0.01:
        #        self.front_speed = self.rear_speed / math.cos(theta_rad)
        #    else:
        #        self.front_speed = self.rear_speed
        #    self.send_travel_command(self.front_speed, self.rear_speed)
        #    self.get_logger().info(f'Speed increased: theta={self.current_theta_deg}°, front_speed={self.front_speed}, rear_speed={self.rear_speed}')
        #elif key == 'e':  # 减少速度
        #    if self.rear_speed >= 0:  # 后退方向，减小正值
        #        self.rear_speed = max(0, self.rear_speed - self.speed_change)
        #    else:  # 前进方向，增加负值
        #        self.rear_speed = min(0, self.rear_speed + self.speed_change)
        #    theta_rad = math.radians(self.current_theta_deg)
        #    theta_rad2 = math.radians(self.current_theta_deg2)
        #    if abs(math.cos(theta_rad)) > 0.01 and abs(theta_rad2) < 0.01:
        #        self.front_speed = self.rear_speed / math.cos(theta_rad)
        #    else:
        #        self.front_speed = self.rear_speed
        #    self.send_travel_command(self.front_speed, self.rear_speed)
        #    self.get_logger().info(f'Speed decreased: theta={self.current_theta_deg}°, front_speed={self.front_speed}, rear_speed={self.rear_speed}')
        elif key == 'j':
            self.target_rear_speed = 0
            self.target_front_speed = 0
            self.is_accelerating = True
            self.get_logger().info('开始减速停止')
        elif key == 'k':
            #self.front_speed = 0
            #self.rear_speed = 0
            self.target_rear_speed = 0
            self.target_front_speed = 0
            self.current_angle = 0
            self.is_accelerating = True
            #self.send_travel_command(0, 0)
            self.send_steering_command(0)
            self.is_rotation_mode = False
        
        # 添加速度更新逻辑
        self.update_speed()

    def update_speed(self):
        """渐进更新速度"""
        if self.is_accelerating:
            speed_changed = False
            
            # 根据模式选择加速度
            current_acceleration = self.rotation_acceleration if self.is_rotation_mode else self.acceleration
            
            # 更新后轮速度
            if self.rear_speed != self.target_rear_speed:
                if self.rear_speed < self.target_rear_speed:
                    self.rear_speed = min(self.rear_speed + current_acceleration, self.target_rear_speed)
                else:
                    self.rear_speed = max(self.rear_speed - current_acceleration, self.target_rear_speed)
                speed_changed = True
            
            # 发送速度命令
            if speed_changed:
                self.send_travel_command(self.rear_speed, self.rear_speed)
            
            # 检查是否达到目标速度
            if self.rear_speed == self.target_rear_speed:
                self.is_accelerating = False
                if self.target_rear_speed != 0:
                    mode_str = "原地旋转" if self.is_rotation_mode else "直线行驶"
                    self.get_logger().info(f'达到目标速度: {mode_str}, rear={self.rear_speed}')

def main(args=None):
    rclpy.init(args=args)
    node = TeleopKeyboard()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        node.send_travel_command(0, 0)
        node.send_steering_command(0)
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()
