import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction, TimerAction
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def launch_setup(context, *args, **kwargs):
    gazebo_share_dir = get_package_share_directory('gazebo_ros')

    model_path = LaunchConfiguration('model').perform(context)

    with open(model_path, 'r') as urdf_file:
        robot_description = urdf_file.read()

    gazebo_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(gazebo_share_dir, 'launch', 'gazebo.launch.py')
        ),
        launch_arguments={
            'world': LaunchConfiguration('world'),
            'gui': LaunchConfiguration('gui'),
            'pause': LaunchConfiguration('paused'),
        }.items(),
    )

    return [
        gazebo_launch,
        Node(
            package='robot_state_publisher',
            executable='robot_state_publisher',
            name='robot_state_publisher',
            output='screen',
            parameters=[{
                'robot_description': robot_description,
                'use_sim_time': LaunchConfiguration('use_sim_time'),
            }],
        ),
        TimerAction(
            period=3.0,
            actions=[
                Node(
                    package='gazebo_ros',
                    executable='spawn_entity.py',
                    name='spawn_saodi_urdf',
                    output='screen',
                    arguments=[
                        '-file', model_path,
                        '-entity', LaunchConfiguration('entity'),
                        '-x', LaunchConfiguration('x'),
                        '-y', LaunchConfiguration('y'),
                        '-z', LaunchConfiguration('z'),
                        '-Y', LaunchConfiguration('yaw'),
                    ],
                ),
            ],
        ),
        Node(
            package='saodi_urdf',
            executable='gazebo_follow_odom.py',
            name='gazebo_follow_odom',
            output='screen',
            condition=IfCondition(LaunchConfiguration('follow_odom')),
            parameters=[{
                'entity_name': LaunchConfiguration('entity'),
                'odom_topic': LaunchConfiguration('odom_topic'),
                'z': LaunchConfiguration('z'),
                'publish_rate': LaunchConfiguration('follow_rate'),
            }],
        ),
    ]


def generate_launch_description():
    package_share_dir = get_package_share_directory('saodi_urdf')
    default_model_path = os.path.join(package_share_dir, 'urdf', 'saodi_gazebo.urdf')
    default_world_path = os.path.join(package_share_dir, 'worlds', 'empty.world')

    return LaunchDescription([
        DeclareLaunchArgument(
            'model',
            default_value=default_model_path,
            description='Absolute path to the URDF model file.',
        ),
        DeclareLaunchArgument(
            'world',
            default_value=default_world_path,
            description='Absolute path to the Gazebo world file.',
        ),
        DeclareLaunchArgument(
            'entity',
            default_value='saodi_urdf',
            description='Gazebo entity name for the spawned robot.',
        ),
        DeclareLaunchArgument(
            'x',
            default_value='0.0',
            description='Initial X position in Gazebo.',
        ),
        DeclareLaunchArgument(
            'y',
            default_value='0.0',
            description='Initial Y position in Gazebo.',
        ),
        DeclareLaunchArgument(
            'z',
            default_value='0.05',
            description='Initial Z position in Gazebo.',
        ),
        DeclareLaunchArgument(
            'yaw',
            default_value='0.0',
            description='Initial yaw angle in radians.',
        ),
        DeclareLaunchArgument(
            'gui',
            default_value='true',
            description='Start the Gazebo graphical client when true.',
        ),
        DeclareLaunchArgument(
            'paused',
            default_value='false',
            description='Start Gazebo paused when true.',
        ),
        DeclareLaunchArgument(
            'use_sim_time',
            default_value='true',
            description='Use Gazebo /clock for ROS time.',
        ),
        DeclareLaunchArgument(
            'follow_odom',
            default_value='true',
            description='Make the Gazebo entity follow the /odom pose published for RViz.',
        ),
        DeclareLaunchArgument(
            'odom_topic',
            default_value='/odom',
            description='Odometry topic used to drive the Gazebo entity pose.',
        ),
        DeclareLaunchArgument(
            'follow_rate',
            default_value='30.0',
            description='Rate used to update the Gazebo entity pose from odometry.',
        ),
        OpaqueFunction(function=launch_setup),
    ])
