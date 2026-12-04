import math
from pathlib import Path

import cantools
import rclpy

from rclpy.node import Node
from can_msgs.msg import Frame
from visualization_msgs.msg import Marker, MarkerArray


class MRR1Visualization(Node):

    def __init__(self):
        super().__init__('mrr1_visualization')

        self.declare_parameter(
            'dbc_path',
            str(
                Path.home()
                / 'radar_ws/src/mrr1_can_driver/config/'
                / 'MRR_PCAN_Core_v07_02.dbc'
            )
        )

        self.declare_parameter('frame_id', 'mrr1_frame')
        self.declare_parameter('detection_start_id', 0x120)
        self.declare_parameter('max_detections', 64)

        dbc_path = self.get_parameter('dbc_path').value
        self.frame_id = self.get_parameter('frame_id').value
        self.start_id = self.get_parameter(
            'detection_start_id'
        ).value
        self.max_detections = self.get_parameter(
            'max_detections'
        ).value

        self.db = cantools.database.load_file(dbc_path)

        self.marker_pub = self.create_publisher(
            MarkerArray,
            '/mrr1/markers',
            10
        )

        self.sub = self.create_subscription(
            Frame,
            '/mrr1/can_rx',
            self.can_callback,
            100
        )

        self.get_logger().info(
            f'Loaded DBC: {dbc_path}'
        )

        self.get_logger().info(
            'MRR1 visualization node ready'
        )

    def make_marker(self, marker_id, action, stamp):

        marker = Marker()

        marker.header.frame_id = self.frame_id
        marker.header.stamp = stamp

        marker.ns = 'mrr1_detections'
        marker.id = marker_id
        marker.type = Marker.SPHERE
        marker.action = action

        marker.pose.orientation.w = 1.0

        marker.scale.x = 0.45
        marker.scale.y = 0.45
        marker.scale.z = 0.45

        marker.color.r = 0.1
        marker.color.g = 0.9
        marker.color.b = 0.2
        marker.color.a = 1.0

        # Automatically remove stale targets.
        marker.lifetime.sec = 0
        marker.lifetime.nanosec = 300000000

        return marker

    def can_callback(self, frame):

        # MRR detection slots occupy IDs 0x120 to 0x15F.
        detection_index = frame.id - self.start_id

        if not (0 <= detection_index < self.max_detections):
            return

        try:
            message = self.db.get_message_by_frame_id(frame.id)

            decoded = message.decode(
                bytes(frame.data[:frame.dlc]),
                decode_choices=False
            )

            suffix = f'{detection_index + 1:02d}'

            valid_name = f'CAN_DET_VALID_LEVEL_{suffix}'
            range_name = f'CAN_DET_RANGE_{suffix}'
            azimuth_name = f'CAN_DET_AZIMUTH_{suffix}'
            velocity_name = f'CAN_DET_RANGE_RATE_{suffix}'

            valid = decoded.get(valid_name, 0)

            markers = MarkerArray()

            if not valid:
                markers.markers.append(
                    self.make_marker(
                        detection_index,
                        Marker.DELETE,
                        frame.header.stamp
                    )
                )

                self.marker_pub.publish(markers)
                return

            distance = decoded[range_name]
            azimuth = decoded[azimuth_name]
            velocity = decoded[velocity_name]

            # Ignore invalid or out-of-range values.
            if not (
                math.isfinite(distance)
                and math.isfinite(azimuth)
                and math.isfinite(velocity)
                and 0.1 < distance < 256.0
            ):
                return

            # Polar to Cartesian conversion.
            x = distance * math.cos(azimuth)
            y = distance * math.sin(azimuth)

            marker = self.make_marker(
                detection_index,
                Marker.ADD,
                frame.header.stamp
            )

            marker.pose.position.x = x
            marker.pose.position.y = y
            marker.pose.position.z = 0.0

            # Colour based on radial velocity.
            if velocity < -1.0:
                marker.color.r = 1.0
                marker.color.g = 0.1
                marker.color.b = 0.1
            elif velocity > 1.0:
                marker.color.r = 0.1
                marker.color.g = 0.3
                marker.color.b = 1.0

            markers.markers.append(marker)

            self.marker_pub.publish(markers)

        except KeyError as error:
            self.get_logger().warning(
                f'Missing DBC signal: {error}'
            )

        except Exception as error:
            self.get_logger().error(
                f'Decoding error for CAN ID '
                f'0x{frame.id:X}: {error}'
            )


def main(args=None):

    rclpy.init(args=args)

    node = MRR1Visualization()

    try:
        rclpy.spin(node)

    except KeyboardInterrupt:
        pass

    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
