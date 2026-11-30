#!/usr/bin/env python3

import rclpy
from rclpy.node import Node
from canopen_interfaces.srv import CORead
from std_msgs.msg import Float64MultiArray
import struct
import time

class SDOReadNode(Node):

    def __init__(self):
        super().__init__('see_sdo_node')

        # 定义需要读取的节点和SDO索引，按照指定顺序
        self.nodes = ['travel_1', 'travel_2', 'steering_1', 'steering_2']
        self.sdos = [
            {'index': 0x6040, 'subindex': 0x0, 'desc': '控制字'},
            {'index': 0x6060, 'subindex': 0x0, 'desc': '工作模式'},
            {'index': 0x6061, 'subindex': 0x0, 'desc': '有效工作模式'},
            {'index': 0x60FF, 'subindex': 0x0, 'desc': '目标速度', 'unit': ' RPM'},
            {'index': 0x606C, 'subindex': 0x0, 'desc': '实际速度', 'unit': ' RPM'},
            {'index': 0x6081, 'subindex': 0x0, 'desc': '梯形速度', 'unit': ' RPM'},
            {'index': 0x607A, 'subindex': 0x0, 'desc': '目标位置', 'unit': ' °'},
            {'index': 0x6063, 'subindex': 0x0, 'desc': '实际位置', 'unit': ' °'}
        ]

        self.cli = []
        for node in self.nodes:
            client_list = []
            for sdo in self.sdos:
                client_list.append(self.create_client(CORead, f'/{node}/sdo_read'))
            self.cli.append(client_list)

        for client_list in self.cli:
            for client in client_list:
                while not client.wait_for_service(timeout_sec=1.0):
                    self.get_logger().info('service not available, waiting again...')

        self.sdo_publisher = self.create_publisher(Float64MultiArray, 'sdo_values', 10)

    def read_sdo(self, client, index, subindex):
        req = CORead.Request()
        req.index = index
        req.subindex = subindex
        future = client.call_async(req)
        rclpy.spin_until_future_complete(self, future)
        return future.result()

    def read_all_sdos(self):
        sdo_values = []
        for node_index, node in enumerate(self.nodes):
            self.get_logger().info(f'Reading SDOs for {node}')
            for sdo_index, sdo in enumerate(self.sdos):
                response = self.read_sdo(self.cli[node_index][sdo_index], sdo['index'], sdo['subindex'])
                if response.success:
                    if sdo['index'] in [0x60FF, 0x606C]:  # 处理目标速度和实际速度
                        signed_data = struct.unpack('i', struct.pack('I', response.data))[0]
                        rpm = float(signed_data) / 2730.748
                        if sdo['index'] == 0x606C:  # 只将index为606C的值添加到sdo_values
                            sdo_values.append(rpm)
                        self.get_logger().info(f'SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]}): {rpm:.2f} {sdo.get("unit", "")}')
                    elif sdo['index'] == 0x6081:  # 处理梯形速度
                        rpm = response.data / 2730.667
                        self.get_logger().info(f'SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]}): {rpm:.2f} {sdo.get("unit", "")}')
                    elif sdo['index'] in [0x607A, 0x6063]:  # 处理目标位置和实际位置
                        signed_data = struct.unpack('i', struct.pack('I', response.data))[0]
                        degree = float(signed_data) / 6111.11
                        if sdo['index'] == 0x6063:  # 只将index为6063的值添加到sdo_values
                            sdo_values.append(degree)
                        self.get_logger().info(f'SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]}): {degree:.2f} {sdo.get("unit", "")}')
                    elif sdo['index'] == 0x6060:  # 处理工作模式
                        signed_data = struct.unpack('b', struct.pack('B', response.data))[0]
                        self.get_logger().info(f'SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]}): {signed_data}')
                    elif sdo['index'] == 0x6061:  # 处理有效工作模式
                        signed_data = struct.unpack('b', struct.pack('B', response.data))[0]
                        effective_mode = -3 if response.data == 253 else signed_data
                        self.get_logger().info(f'SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]}): {effective_mode}')
                    else:  # 处理控制字
                        hex_data = hex(response.data)
                        self.get_logger().info(f'SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]}): {hex_data}')
                else:
                    self.get_logger().error(f'Failed to read SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]})')

       # Publish SDO values
        msg = Float64MultiArray()
        msg.data = sdo_values
        self.sdo_publisher.publish(msg)

def main(args=None):
    rclpy.init(args=args)
    node = SDOReadNode()
    try:
        while rclpy.ok():
            start_time = time.time()
            node.read_all_sdos()
            time.sleep(1)  # 每1秒读取一次，可以根据需要调整频率
            end_time = time.time()
            elapsed_time = end_time - start_time
            node.get_logger().info(f'Elapsed time for read_all_sdos and sleep: {elapsed_time:.4f} seconds')
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()