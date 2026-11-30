import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def launch_setup(context, *args, **kwargs):
    model_path = LaunchConfiguration('model').perform(context)

    with open(model_path, 'r') as urdf_file:
        robot_description = urdf_file.read()

    return [
        Node(
            package='saodi_urdf',
            executable='map_publisher.py',
            name='demo_map_publisher',
            output='screen',
            condition=IfCondition(LaunchConfiguration('use_map')),
            parameters=[{
                'frame_id': LaunchConfiguration('map_frame'),
            }],
        ),
        Node(
            package='joint_state_publisher_gui',
            executable='joint_state_publisher_gui',
            name='joint_state_publisher_gui',
            condition=IfCondition(LaunchConfiguration('use_gui')),
        ),
        Node(
            package='joint_state_publisher',
            executable='joint_state_publisher',
            name='joint_state_publisher',
            condition=IfCondition(LaunchConfiguration('use_joint_state_publisher')),
        ),
        Node(
            package='robot_state_publisher',
            executable='robot_state_publisher',
            name='robot_state_publisher',
            output='screen',
            parameters=[{'robot_description': robot_description}],
        ),
        Node(
            package='saodi_urdf',
            executable='simple_odom_publisher.py',
            name='simple_odom_publisher',
            output='screen',
            condition=IfCondition(LaunchConfiguration('use_odom')),
            parameters=[{
                'odom_frame': 'odom',
                'base_frame': 'base_link',
            }],
        ),
        Node(
            package='saodi_urdf',
            executable='keyboard_teleop.py',
            name='keyboard_teleop',
            output='screen',
            emulate_tty=True,
            condition=IfCondition(LaunchConfiguration('use_keyboard')),
        ),
        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            output='screen',
            arguments=['-d', LaunchConfiguration('rviz_config')],
            condition=IfCondition(LaunchConfiguration('use_rviz')),
        ),
    ]


def generate_launch_description():
    package_share_dir = get_package_share_directory('saodi_urdf')
    default_model_path = os.path.join(
        package_share_dir,
        'urdf',
        'saodi_urdf.urdf',
    )
    default_rviz_config_path = os.path.join(
        package_share_dir,
        'rviz',
        'display.rviz',
    )

    return LaunchDescription([
        DeclareLaunchArgument(
            'model',
            default_value=default_model_path,
            description='Absolute path to the URDF model file.',
        ),
        DeclareLaunchArgument(
            'use_gui',
            default_value='false',
            description='Start joint_state_publisher_gui when true.',
        ),
        DeclareLaunchArgument(
            'use_joint_state_publisher',
            default_value='false',
            description='Start joint_state_publisher when true.',
        ),
        DeclareLaunchArgument(
            'use_rviz',
            default_value='true',
            description='Start rviz2 when true.',
        ),
        DeclareLaunchArgument(
            'rviz_config',
            default_value=default_rviz_config_path,
            description='Absolute path to the RViz2 config file.',
        ),
        DeclareLaunchArgument(
            'use_map',
            default_value='true',
            description='Publish a demo occupancy grid map when true.',
        ),
        DeclareLaunchArgument(
            'map_frame',
            default_value='odom',
            description='Frame id used by the demo map.',
        ),
        DeclareLaunchArgument(
            'use_odom',
            default_value='true',
            description='Publish odom -> base_link transform when true.',
        ),
        DeclareLaunchArgument(
            'use_keyboard',
            default_value='false',
            description='Start keyboard teleop for cmd_vel control when true. Prefer running it in a separate terminal.',
        ),
        OpaqueFunction(function=launch_setup),
    ])
