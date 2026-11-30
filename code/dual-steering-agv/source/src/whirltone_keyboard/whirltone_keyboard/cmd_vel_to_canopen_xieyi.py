#!/usr/bin/env python3
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from canopen_interfaces.srv import COWrite
import math
import time


class CmdVelToCANopen(Node):
    def __init__(self):
        super().__init__('cmd_vel_to_canopen_xieyi')

        # 订阅 /cmd_vel 话题（仅使用 x、y 做斜移/横移，忽略角速度）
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

        # 车辆参数
        self.wheel_radius = 0.0625  # 轮半径

        # 舵角状态：
        # last_applied_angle_deg 表示上一次允许驱动行走时的舵角（度）
        # last_commanded_angle_deg 表示最近一次下发到转向驱动的目标舵角（度）
        self.last_applied_angle_deg = 0.0
        self.last_commanded_angle_deg = 0.0
        # 舵角变化触发等待的阈值与等待定时器
        self.crab_wait_threshold_deg = 2.0
        self.crab_wait_timer = None
        self.turn_wait_deadline = None  # 单位：monotonic 秒时间戳
        self.turn_wait_start = None     # 单位：monotonic 秒时间戳
        self.pending_target_speed = 0
        # 等待时间 = k * 角度变化，限制在 [min, max]
        self.crab_wait_k = 4.0 / 90.0
        self.crab_wait_min = 0.2
        self.crab_wait_max = 4.0

        # 行走速度渐进（仅加速）配置与状态
        self.ramp_accel = 900000.0  # 速度加速度（单位：目标速度数值/秒^2）
        self.ramp_period = 0.02     # 定时器周期（秒）
        self.ramp_timer = None
        self.current_travel_speed = 0  # 上一次已下发到行走电机的速度
        self.desired_travel_speed = 0  # 期望的最终速度
        self.last_ramp_time = None

        # 初始化：复位转向驱动
        self.send_sdo_command(self.steering_1_cli, 0x6040, 0x0, 0x103F)
        self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0x103F)

        self.get_logger().info('CMD_vel to CANopen (crab-only) has been started')

    def wait_for_services(self):
        clients = [self.travel_1_cli, self.travel_2_cli, self.steering_1_cli, self.steering_2_cli]
        for client in clients:
            while not client.wait_for_service(timeout_sec=1.0):
                self.get_logger().info(f'{client.srv_name} service not available, waiting again...')

    def cmd_vel_callback(self, msg: Twist):
        vx = msg.linear.x
        vy = msg.linear.y

        # 当 x 和 y 都为 0：立即停止小车
        if abs(vx) < 1e-6 and abs(vy) < 1e-6:
            self.immediate_stop()
            return

        # 计算舵轮目标角度与速度
        delta_rad = math.atan2(vy, vx)
        delta_deg = math.degrees(delta_rad)
        delta_deg, speed_sign = self.normalize_delta_and_direction(delta_deg)

        # 角度 -> 编码器刻度（约 1 度 ≈ 6111.11）并限幅
        delta_deg = max(-90.0, min(90.0, delta_deg))
        ticks_front = int(delta_deg * 6111.11)
        ticks_front = max(-550000, min(550000, ticks_front))
        ticks_rear = ticks_front

        # 线速度合成 -> 轮速（RPM）-> 目标寄存器值
        speed_mps = math.hypot(vx, vy)
        wheel_speed_rpm = -(speed_mps * speed_sign) * 60 / (2 * math.pi * self.wheel_radius) * 29.86
        target_speed = int(wheel_speed_rpm * 2730.748)

        # 先确保转向/行走电机就绪
        self.enable_steering_operation()
        self.enable_travel_operation()

        # 下发舵角（两舵轮同角）
        self.send_sdo_command(self.steering_1_cli, 0x607A, 0x0, self.convert_to_uint32(ticks_front))
        self.send_sdo_command(self.steering_2_cli, 0x607A, 0x0, self.convert_to_uint32(ticks_rear))

        # 根据舵角变化决定是否等待后再下发驱动速度
        angle_change = abs(delta_deg - self.last_applied_angle_deg)
        # 记录当前已下发的目标舵角
        self.last_commanded_angle_deg = delta_deg

        if angle_change > self.crab_wait_threshold_deg:
            wait_sec = max(self.crab_wait_min, min(self.crab_wait_max, self.crab_wait_k * angle_change))
            self.schedule_crab_drive(target_speed, wait_sec)
        else:
            # 小角度变化：若仍处于等待转向到位，则不打断等待，仅更新目标速度
            if self.crab_wait_timer is not None:
                self.pending_target_speed = target_speed
                return
            # 无等待：使用加速渐进方式下发目标速度
            self.start_or_update_travel_ramp(target_speed)
            # 此时认为驱动已按该舵角开始运动，更新“已应用”的舵角
            self.last_applied_angle_deg = self.last_commanded_angle_deg

    def immediate_stop(self):
        # 立即发送 0 速度到两侧驱动
        self.cancel_crab_wait_timer()
        self.cancel_travel_ramp_timer()
        self.current_travel_speed = 0
        self.desired_travel_speed = 0
        self.send_travel_speed(0)
        # 导航结束回正舵角到 0 度（前后舵轮）
        try:
            self.enable_steering_operation()
        except Exception:
            pass
        self.send_sdo_command(self.steering_1_cli, 0x607A, 0x0, 0)
        self.send_sdo_command(self.steering_2_cli, 0x607A, 0x0, 0)
        # 同步内部状态，避免下一次运动被认为是大角度变化
        self.last_applied_angle_deg = 0.0
        self.last_commanded_angle_deg = 0.0

    def schedule_crab_drive(self, target_speed: int, wait_sec: float):
        # 基于“上次允许驱动的舵角”与当前目标舵角的差值，进行总等待。
        # 仅当需要更长的总等待时才延长截止时间；不会因新消息周期性刷新导致无限延后。
        now = time.monotonic()
        required = max(self.crab_wait_min, min(self.crab_wait_max, wait_sec))

        if self.crab_wait_timer is None:
            # 第一次进入等待，记录起始时间
            self.turn_wait_start = now
            proposed_deadline = self.turn_wait_start + required
            self.turn_wait_deadline = proposed_deadline
            remaining = max(0.01, self.turn_wait_deadline - now)
            self.crab_wait_timer = self.create_timer(remaining, self.send_crab_speed_now)
        else:
            # 已在等待：基于相同的起始时间计算可能更长的截止时间
            if self.turn_wait_start is None:
                self.turn_wait_start = now
            proposed_deadline = self.turn_wait_start + required
            if proposed_deadline > (self.turn_wait_deadline or 0):
                self.turn_wait_deadline = proposed_deadline
                remaining = max(0.01, self.turn_wait_deadline - now)
                # 重置计时器为新的剩余时长
                self.cancel_crab_wait_timer()
                self.crab_wait_timer = self.create_timer(remaining, self.send_crab_speed_now)

        self.pending_target_speed = target_speed

    def cancel_crab_wait_timer(self):
        if self.crab_wait_timer is not None:
            self.crab_wait_timer.cancel()
            self.crab_wait_timer = None
        self.turn_wait_deadline = None
        self.turn_wait_start = None

    def send_crab_speed_now(self):
        # 一次性下发速度并取消计时器
        self.cancel_crab_wait_timer()
        # 使用加速渐进方式下发目标速度
        self.start_or_update_travel_ramp(self.pending_target_speed)
        # 认为此刻开始按最新指令行驶，更新“已应用”的舵角
        self.last_applied_angle_deg = self.last_commanded_angle_deg

    def normalize_delta_and_direction(self, delta_deg: float):
        """将转角规范到 [-90, 90]，必要时反向速度。返回 (delta_deg_norm, speed_sign)"""
        speed_sign = 1
        while delta_deg > 180:
            delta_deg -= 360
        while delta_deg < -180:
            delta_deg += 360
        if delta_deg > 90:
            delta_deg = delta_deg - 180
            speed_sign = -1
        elif delta_deg < -90:
            delta_deg = delta_deg + 180
            speed_sign = -1
        return delta_deg, speed_sign

    def enable_travel_operation(self):
        """确保行走电机处于使能状态（按原实现习惯）"""
        try:
            self.send_sdo_command(self.travel_1_cli, 0x6040, 0x0, 0x2F)
        except Exception:
            pass

    def enable_steering_operation(self):
        """确保转向电机处于使能状态（按原实现习惯）"""
        try:
            self.send_sdo_command(self.steering_2_cli, 0x6040, 0x0, 0x103F)
        except Exception:
            pass

    def convert_to_uint32(self, value: int):
        if value < 0:
            return value & 0xFFFFFFFF
        return value

    def send_travel_speed(self, speed_value: int):
        val = self.convert_to_uint32(speed_value)
        self.send_sdo_command(self.travel_1_cli, 0x60FF, 0x0, val)
        self.send_sdo_command(self.travel_2_cli, 0x60FF, 0x0, val)

    def cancel_travel_ramp_timer(self):
        if self.ramp_timer is not None:
            self.ramp_timer.cancel()
            self.ramp_timer = None
        self.last_ramp_time = None

    def start_or_update_travel_ramp(self, target_speed: int):
        """仅对加速进行渐进处理：
        - 若 |target| <= |current| 或方向相反，则直接下发 target。
        - 否则，以加速度 self.ramp_accel 逐步逼近 target。
        """
        # 若为减速或反向，直接下发
        if (abs(target_speed) <= abs(self.current_travel_speed)) or (
            (target_speed > 0 and self.current_travel_speed < 0) or (target_speed < 0 and self.current_travel_speed > 0)
        ):
            self.cancel_travel_ramp_timer()
            self.desired_travel_speed = target_speed
            self.current_travel_speed = target_speed
            self.send_travel_speed(self.current_travel_speed)
            return

        # 加速场景：更新期望速度并开启/保持定时器
        self.desired_travel_speed = target_speed
        now = time.monotonic()
        if self.ramp_timer is None:
            self.last_ramp_time = now
            self.ramp_timer = self.create_timer(self.ramp_period, self._ramp_step)
        else:
            # 已在加速，更新时间以避免第一步过大
            self.last_ramp_time = now

    def _ramp_step(self):
        now = time.monotonic()
        if self.last_ramp_time is None:
            self.last_ramp_time = now
        dt = max(0.0, now - self.last_ramp_time)
        self.last_ramp_time = now

        # 计算本周期可增加的速度量
        max_increment = self.ramp_accel * dt
        delta = self.desired_travel_speed - self.current_travel_speed

        if delta == 0:
            # 已到达目标
            self.cancel_travel_ramp_timer()
            return

        step = int(math.copysign(min(abs(delta), max_increment), delta))
        new_speed = self.current_travel_speed + step

        # 防止由于取整导致停滞
        if new_speed == self.current_travel_speed and delta != 0:
            new_speed = self.desired_travel_speed

        self.current_travel_speed = new_speed
        self.send_travel_speed(self.current_travel_speed)

        if self.current_travel_speed == self.desired_travel_speed:
            self.cancel_travel_ramp_timer()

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
