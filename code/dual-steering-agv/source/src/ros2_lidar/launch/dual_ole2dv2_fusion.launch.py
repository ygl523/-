#!/usr/bin/env python3
from ament_index_python.packages import get_package_share_directory

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import LifecycleNode, Node
from launch.actions import EmitEvent, RegisterEventHandler
from launch_ros.events.lifecycle import ChangeState
from launch_ros.events.lifecycle import matches_node_name
from launch.events import matches_action
from launch_ros.event_handlers import OnStateTransition
from launch.actions import LogInfo
from launch.event_handlers.on_shutdown import OnShutdown

import lifecycle_msgs.msg
import os


def lifecycle_events_for(node_action, node_name):
    configure_event = EmitEvent(
        event=ChangeState(
            lifecycle_node_matcher=matches_action(node_action),
            transition_id=lifecycle_msgs.msg.Transition.TRANSITION_CONFIGURE,
        )
    )

    activate_event = RegisterEventHandler(
        OnStateTransition(
            target_lifecycle_node=node_action, goal_state='inactive',
            entities=[
                LogInfo(msg=f"[LifecycleLaunch] {node_name} is activating."),
                EmitEvent(event=ChangeState(
                    lifecycle_node_matcher=matches_action(node_action),
                    transition_id=lifecycle_msgs.msg.Transition.TRANSITION_ACTIVATE,
                )),
            ],
        )
    )

    shutdown_event = RegisterEventHandler(
        OnShutdown(
            on_shutdown=[
                EmitEvent(event=ChangeState(
                  lifecycle_node_matcher=matches_node_name(node_name=node_name),
                  transition_id=lifecycle_msgs.msg.Transition.TRANSITION_ACTIVE_SHUTDOWN,
                )),
                LogInfo(msg=f"[LifecycleLaunch] {node_name} is exiting."),
            ],
        )
    )

    return [configure_event, activate_event, shutdown_event]


def generate_launch_description():
    share_dir = get_package_share_directory('ros2_lidar')

    # Parameters for two OLE2D V2 lidars
    front_param = LaunchConfiguration('front_param_file')
    rear_param = LaunchConfiguration('rear_param_file')

    front_param_arg = DeclareLaunchArgument(
        'front_param_file',
        default_value=os.path.join(share_dir, 'params', 'ole2dv2.yaml'),
        description='Front lidar parameters file.'
    )
    rear_param_arg = DeclareLaunchArgument(
        'rear_param_file',
        default_value=os.path.join(share_dir, 'params', 'rear_2dv2.yaml'),
        description='Rear lidar parameters file.'
    )

    # Front lidar lifecycle node
    front_node_name = 'front_lidar_driver'
    front_driver = LifecycleNode(
        package='ros2_lidar',
        executable='lidar_driver',
        name=front_node_name,
        output='screen',
        emulate_tty=True,
        parameters=[front_param, {'laser_frame': 'laser_data_frame', 'sensor_frame': 'front_sensor_frame', 'os1_proc_mask': 'SCAN', 'use_system_default_qos': False}],
        namespace='/front'
    )

    # Rear lidar lifecycle node
    rear_node_name = 'rear_lidar_driver'
    rear_driver = LifecycleNode(
        package='ros2_lidar',
        executable='lidar_driver',
        name=rear_node_name,
        output='screen',
        emulate_tty=True,
        parameters=[rear_param, {
            'laser_frame': 'laser_data_frame2',
            'sensor_frame': 'rear_sensor_frame',
            'os1_proc_mask': 'SCAN',
            'use_system_default_qos': False,
            'lidar_port': 2369,
            'imu_port': 9867,
        }],
        namespace='/rear'
    )

    front_events = lifecycle_events_for(front_driver, front_node_name)
    rear_events = lifecycle_events_for(rear_driver, rear_node_name)

    # Static TFs from base_link to each lidar frame (adjust xyz/rpy as needed)
    # Example: x y z yaw pitch roll
    #front_tf = Node(
    #    package='tf2_ros', executable='static_transform_publisher', output='screen',
    #    arguments=['0.3', '0.0', '0.2', '0', '0', '0', 'base_link', 'laser_data_frame']
    #)
    #rear_tf = Node(
    #    package='tf2_ros', executable='static_transform_publisher', output='screen',
    #    arguments=['-0.3', '0.0', '0.2', '3.14159', '0', '0', 'base_link', 'laser_data_frame2']
    #)

    # Laser scan merger (expects topics /front/scan and /rear/scan)
    merger = Node(
        package='ira_laser_tools', executable='laserscan_multi_merger', output='screen',
        parameters=[{
            'destination_frame': 'base_link',
            'scan_destination_topic': '/scan_merged',
            'cloud_destination_topic': '/merged_cloud',
            'laserscan_topics': '/front/scan /rear/scan',
            'angle_min': -3.14,
            'angle_max': 3.14,
            'angle_increment': 0.00437,
            'range_min': 0.08,
            'range_max': 25.0,
        }]
    )

    return LaunchDescription([
        front_param_arg,
        rear_param_arg,

        front_driver,
        *front_events,

        rear_driver,
        *rear_events,

        #front_tf,
        #rear_tf,
        merger,
    ])


