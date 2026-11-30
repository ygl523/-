#!/usr/bin/env python3
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from canopen_interfaces.srv import COWrite
import math
import time

class CmdVelToCANopen(Node):
    def __init__(self):
        super().__init__('cmd_vel_to_canopen')
        
        # 订阅 /cmd_vel 话题
        self.cmd_vel_sub = self.create_subscription(
            Twist,
            'cmd_vel',
            self.cmd_vel_callback,
            10)
        
        # 创建 CANopen 服务客户端
        self.travel_1_cli = self.create_client(COWrite, '/travel_1/sdo_write')
        self.travel_2_cli = self.create_client(COWrite, '/travel_2/sdo_write')
        self.steering_1_cli = self.create_client(COWrite, '/steering_1/sdo_write')
        self.steering_2_cli = self.create_client(COWrite, '/steering_2/sdo_write')

        self.wait_for_services()
        
        # 小车参数
        self.wheelbase = 0.665  # 轴距
        self.wheel_radius = 0.0625  # 轮半径

        # 状态机变量
        self.state = "IDLE"
        self.non_rotation_start_time = None
        self.rotation_start_time = None
        self.last_angular_z = 0.0  # 上一次的 angular.z

        # 添加原地旋转的渐进速度控制变量
        self.current_rotation_speed = 0  # 当前旋转速度
        self.target_rotation_speed = 0   # 目标旋转速度
        self.rotation_acceleration = 4000000  # 旋转加速度（每个周期的速度增量）
        self.rotation_timer = None  # 旋转速度更新定时器
        
        # 添加正常行驶(akermann)的渐进速度控制变量
        self.current_rear_speed = 0  # 当前后轮速度
        self.target_rear_speed = 0   # 目标后轮速度
        self.normal_acceleration = 400000  # 正常行驶加速度
        self.normal_timer = None  # 正常行驶速度更新定时器

        self.send_sdo_command(self.steering_1_cli, 0x6040, 0x0, 0X103F)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0X103F)
        
        self.get_logger().info('CMD_vel to CANopen node has been started')

    def wait_for_services(self):
        clients = [self.travel_1_cli, self.travel_2_cli, self.steering_1_cli, self.steering_2_cli]
        for client in clients:
            while not client.wait_for_service(timeout_sec=1.0):
                self.get_logger().info(f'{client.srv_name} service not available, waiting again...')

    def cmd_vel_callback(self, msg):
        linear_vel_x = msg.linear.x
        angular_vel = msg.angular.z
        self.last_angular_z = angular_vel

        if self.state == "IDLE":
            if linear_vel_x == 0 and abs(angular_vel) > 1e-6:
                # 检测到旋转指令，立即停止所有运动并进入准备阶段
                self.stop_all_motion()
                self.state = "PREPARING_ROTATION"
                self.rotation_start_time = self.get_clock().now()
                self.prepare_for_rotation()
                self.timer = self.create_timer(4.8, self.start_rotation)
            else:
                # 处理正常行驶
                self.send_normal_commands(linear_vel_x, angular_vel)

        elif self.state == "ROTATING":
            if linear_vel_x == 0 and abs(angular_vel) > 1e-6:
                # 持续旋转
                self.send_rotation_commands(angular_vel)
                self.non_rotation_start_time = None
            else:
                if self.non_rotation_start_time is None:
                    self.non_rotation_start_time = self.get_clock().now()
                duration = (self.get_clock().now() - self.non_rotation_start_time).nanoseconds / 1e9
                if duration > 0.5:
                    self.state = "RECOVERING_STEERING"
                    self.stop_all_motion()  # 立即停止所有运动
                    self.recover_steering()
                    self.timer = self.create_timer(3.4, self.finish_recovery)

        elif self.state == "RECOVERING_STEERING":
            # 恢复阶段不响应新的指令，确保完全停止
            pass

    def start_rotation(self):
        self.send_sdo_command(self.travel_1_cli, 0x6040, 0x0, 0x2F)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0X103F)
        self.timer.cancel()
        self.state = "ROTATING"
        self.send_rotation_commands(self.last_angular_z)
    
    def finish_recovery(self):
        self.timer.cancel()
        self.state = "IDLE"

    def prepare_for_rotation(self):
        """设置舵轮为旋转姿态"""
        # 确保完全停止后再设置舵轮角度
        self.send_sdo_command(self.travel_1_cli, 0x6040, 0x0, 0x2F)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0X103F)
        time.sleep(0.1)
        self.send_sdo_command(self.steering_1_cli, 0x607A, 0x0, self.convert_to_uint32(550000))
        self.send_sdo_command(self.steering_2_cli, 0x607A, 0x0, self.convert_to_uint32(-550000))

    def recover_steering(self):
        """恢复舵轮到0度"""
        self.send_sdo_command(self.travel_1_cli, 0x6040, 0x0, 0x2F)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0X103F)
        time.sleep(0.1)
        
        # 恢复舵轮角度到0度
        self.send_sdo_command(self.steering_1_cli, 0x607A, 0x0, 0)
        self.send_sdo_command(self.steering_2_cli, 0x607A, 0x0, 0)

    def send_rotation_commands(self, angular_vel):
        """发送旋转速度指令"""
        wheel_speed = (-angular_vel * self.wheelbase / 2) * 60 / (2 * math.pi * self.wheel_radius) * 29.86
        self.target_rotation_speed = int(wheel_speed * 2730.748)
        
        self.send_sdo_command(self.travel_1_cli, 0x6040, 0x0, 0x2F)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0X103F)
        # 启动渐进速度控制
        if self.rotation_timer is None:
            self.rotation_timer = self.create_timer(0.05, self.update_rotation_speed)  # 50ms更新一次

    def update_rotation_speed(self):
        """渐进更新旋转速度"""
        # 只在ROTATING状态下更新速度
        if self.state != "ROTATING":
            if self.rotation_timer is not None:
                self.rotation_timer.cancel()
                self.rotation_timer = None
            self.current_rotation_speed = 0
            return
            
        if self.current_rotation_speed != self.target_rotation_speed:
            if self.current_rotation_speed < self.target_rotation_speed:
                self.current_rotation_speed = min(
                    self.current_rotation_speed + self.rotation_acceleration, 
                    self.target_rotation_speed
                )
            else:
                self.current_rotation_speed = max(
                    self.current_rotation_speed - self.rotation_acceleration, 
                    self.target_rotation_speed
                )
            
            # 发送当前速度
            self.send_sdo_command(self.travel_1_cli, 0x60FF, 0x0, self.convert_to_uint32(self.current_rotation_speed))
            self.send_sdo_command(self.travel_2_cli, 0x60FF, 0x0, self.convert_to_uint32(self.current_rotation_speed))

    def send_normal_commands(self, linear_vel_x, angular_vel):
        """处理正常行驶逻辑，后驱前转向"""
        self.send_sdo_command(self.travel_1_cli, 0x6040, 0x0, 0x06)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0X06)
        if linear_vel_x == 0:    
            # 立即停止小车
            front_wheel_angle = 0
            self.target_rear_speed = 0
            self.current_rear_speed = 0  # 立即设置当前速度为0
            
            # 立即发送0速度命令
            self.send_sdo_command(self.travel_2_cli, 0x60FF, 0x0, 0)
            self.send_sdo_command(self.steering_1_cli, 0x607A, 0x0, 0)
            # 停止正常行驶定时器
            #if self.normal_timer is not None:
            #    self.normal_timer.cancel()
            #    self.normal_timer = None
                
            #self.get_logger().info('检测到停止指令，立即停车')
        else:
            front_wheel_angle = math.atan(angular_vel * self.wheelbase / linear_vel_x)
            rear_speed = -linear_vel_x * 60 / (2 * math.pi * self.wheel_radius) * 29.86
            self.target_rear_speed = int(rear_speed * 2730.748)

            target_angle = int(math.degrees(front_wheel_angle) * 6111.11)
           
            self.send_sdo_command(self.steering_1_cli, 0x607A, 0x0, self.convert_to_uint32(target_angle))
            self.send_sdo_command(self.steering_2_cli, 0x607A, 0x0, 0)
            
            # 启动渐进速度控制
            if self.normal_timer is None:
                self.normal_timer = self.create_timer(0.05, self.update_normal_speed)

    def update_normal_speed(self):
        """渐进更新正常行驶速度"""
        # 只在IDLE状态下更新速度
        if self.state != "IDLE":
            if self.normal_timer is not None:
                self.normal_timer.cancel()
                self.normal_timer = None
            self.current_rear_speed = 0
            return
            
        if self.current_rear_speed != self.target_rear_speed:
            if self.current_rear_speed < self.target_rear_speed:
                self.current_rear_speed = min(
                    self.current_rear_speed + self.normal_acceleration, 
                    self.target_rear_speed
                )
            else:
                self.current_rear_speed = max(
                    self.current_rear_speed - self.normal_acceleration, 
                    self.target_rear_speed
                )
            
            # 发送当前速度
            self.send_sdo_command(self.travel_2_cli, 0x60FF, 0x0, self.convert_to_uint32(self.current_rear_speed))

    def stop_all_motion(self):
        """立即停止所有运动"""
        # 重置所有速度变量
        self.target_rotation_speed = 0
        self.current_rotation_speed = 0
        self.target_rear_speed = 0
        self.current_rear_speed = 0
        
        # 停止所有定时器
        if self.rotation_timer is not None:
            self.rotation_timer.cancel()
            self.rotation_timer = None
        
        if self.normal_timer is not None:
            self.normal_timer.cancel()
            self.normal_timer = None
        
        # 立即发送0速度命令
        self.send_sdo_command(self.travel_1_cli, 0x60FF, 0x0, 0)
        self.send_sdo_command(self.travel_2_cli, 0x60FF, 0x0, 0)

    def convert_to_uint32(self, value):
        if value < 0:
            return value & 0xFFFFFFFF
        return value

    def send_sdo_command(self, client, index, subindex, data):
        req = COWrite.Request()
        req.index = index
        req.subindex = subindex
        req.data = data
        future = client.call_async(req)
        future.add_done_callback(self.sdo_response_callback)

    def sdo_response_callback(self, future):
        try:
            response = future.result()
            if not response.success:
                self.get_logger().warning('SDO write command failed')
        except Exception as e:
            self.get_logger().error(f'Service call failed: {str(e)}')

def main(args=None):
    rclpy.init(args=args)
    node = CmdVelToCANopen()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()