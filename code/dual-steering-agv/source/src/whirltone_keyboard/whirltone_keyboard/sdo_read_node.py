#!/usr/bin/env python3

import rclpy
from rclpy.node import Node
from canopen_interfaces.srv import CORead
from std_msgs.msg import Float64MultiArray
import struct
import time

class SDOReadNode(Node):

    def __init__(self):
        super().__init__('sdo_read_node')

        # Define the nodes and their corresponding SDO indices
        self.nodes_sdos = {
            'travel_1': [{'index': 0x60FF, 'subindex': 0x0, 'desc': 'Actual Speed', 'unit': ' RPM'}],
            'travel_2': [{'index': 0x60FF, 'subindex': 0x0, 'desc': 'Actual Speed', 'unit': ' RPM'}],
            'steering_1': [{'index': 0x6063, 'subindex': 0x0, 'desc': 'Actual Position', 'unit': ' °'}],
            'steering_2': [{'index': 0x6063, 'subindex': 0x0, 'desc': 'Actual Position', 'unit': ' °'}],
        }

        self.cli = {}
        for node, sdos in self.nodes_sdos.items():
            self.cli[node] = []
            for sdo in sdos:
                self.cli[node].append(self.create_client(CORead, f'/{node}/sdo_read'))

        for client_list in self.cli.values():
            for client in client_list:
                while not client.wait_for_service(timeout_sec=1.0):
                    self.get_logger().info('Service not available, waiting again...')

        self.sdo_publisher = self.create_publisher(Float64MultiArray, 'sdo_values', 10)
        self.verbose_logging = False  # Set to True for detailed logs
        self.prev_sdo_values = [0.0] * len(self.nodes_sdos)

    def read_sdo(self, client, index, subindex):
        req = CORead.Request()
        req.index = index
        req.subindex = subindex
        future = client.call_async(req)
        rclpy.spin_until_future_complete(self, future)
        return future.result()

    def read_all_sdos(self):
        sdo_values = []
        for node, sdos in self.nodes_sdos.items():
            for sdo_index, sdo in enumerate(sdos):
                response = self.read_sdo(self.cli[node][sdo_index], sdo['index'], sdo['subindex'])
                if response.success:
                    if sdo['index'] == 0x60FF:  # Target Speed
                        signed_data = struct.unpack('i', struct.pack('I', response.data))[0]
                        rpm = float(signed_data) / 2730.748
                        sdo_values.append(rpm)
                        self.prev_sdo_values[len(sdo_values) - 1] = rpm
                    elif sdo['index'] == 0x6063:  # Actual Position
                        signed_data = struct.unpack('i', struct.pack('I', response.data))[0]
                        degree = float(signed_data) / 6111.11
                        sdo_values.append(degree)
                        self.prev_sdo_values[len(sdo_values) - 1] = degree
                else:
                    self.get_logger().error(f'Failed to read SDO {hex(sdo["index"])}, Subindex {sdo["subindex"]} ({sdo["desc"]})')
                    sdo_values.append(self.prev_sdo_values[len(sdo_values)])
        
        # Publish SDO values
        msg = Float64MultiArray()
        msg.data = sdo_values
        self.sdo_publisher.publish(msg)

        if self.verbose_logging:
            self.get_logger().info(f'SDO values published: {sdo_values}')

def main(args=None):
    rclpy.init(args=args)
    node = SDOReadNode()
    try:
        while rclpy.ok():
            start_time = time.time()   
            node.read_all_sdos()
            elapsed_time = time.time() - start_time
            sleep_time = max(0.04 - elapsed_time, 0)
            time.sleep(sleep_time)
            total_time = time.time() - start_time
            if node.verbose_logging:
                node.get_logger().info(f'Elapsed time for read_all_sdos and sleep: {total_time:.4f} seconds')
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()
