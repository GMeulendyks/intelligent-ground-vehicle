
import can

import rclpy
from rclpy.node import Node
from can_msgs.msg import Frame


class MRRCanReceiver(Node):

    def __init__(self):
        super().__init__('mrr1_can_receiver')

        self.declare_parameter('interface', 'can1')
        self.declare_parameter('topic', '/mrr1/can_rx')

        interface = self.get_parameter('interface').value
        topic = self.get_parameter('topic').value

        self.publisher = self.create_publisher(
            Frame,
            topic,
            100
        )

        self.bus = can.Bus(
            interface='socketcan',
            channel=interface
        )

        self.frame_count = 0

        self.timer = self.create_timer(
            0.001,
            self.receive_can
        )

        self.get_logger().info(
            f'Listening on {interface}, publishing to {topic}'
        )

    def receive_can(self):

        try:
            message = self.bus.recv(timeout=0.0)

            if message is None:
                return

            frame = Frame()

            frame.header.stamp = self.get_clock().now().to_msg()

            frame.id = message.arbitration_id
            frame.is_rtr = message.is_remote_frame
            frame.is_extended = message.is_extended_id
            frame.is_error = message.is_error_frame

            frame.dlc = message.dlc

            # ROS can_msgs Frame uses an 8-byte data array.
            data = list(message.data[:8])
            data.extend([0] * (8 - len(data)))
            frame.data = data

            self.publisher.publish(frame)

            self.frame_count += 1

            if self.frame_count % 100 == 0:
                self.get_logger().info(
                    f'Received {self.frame_count} CAN frames'
                )

        except can.CanError as error:
            self.get_logger().error(
                f'CAN receive error: {error}'
            )

    def destroy_node(self):
        if hasattr(self, 'bus'):
            self.bus.shutdown()

        super().destroy_node()


def main(args=None):

    rclpy.init(args=args)

    node = MRRCanReceiver()

    try:
        rclpy.spin(node)

    except KeyboardInterrupt:
        pass

    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()

