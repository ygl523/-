from launch import LaunchDescription
from launch_ros.actions import Node
from launch.substitutions import LaunchConfiguration
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from ament_index_python.packages import get_package_share_directory
import os

def generate_launch_description():
    use_sim_time = LaunchConfiguration('use_sim_time', default='false')
    map_dir = LaunchConfiguration(
        'map',
        default=os.path.join(
            get_package_share_directory('whirltone_nav2'),
            'maps',
            'my_map1105.yaml'))
    
    nav2_bringup_dir = get_package_share_directory('nav2_bringup')
    nav2_launch_file_dir = os.path.join(nav2_bringup_dir, 'launch')
    
    return LaunchDescription([
        DeclareLaunchArgument(
            'use_sim_time',
            default_value='false',
            description='Use simulation (Gazebo) clock if true'),
        DeclareLaunchArgument(
            'map',
            default_value=map_dir,
            description='Full path to map file to load'),

        # Include the Nav2 launch file
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource([nav2_launch_file_dir, '/bringup_launch.py']),
            launch_arguments={
                'map': map_dir,
                'use_sim_time': use_sim_time,
                'params_file': os.path.join(get_package_share_directory('whirltone_nav2'), 'params', 'nav2_params_bzier.yaml')
            }.items(),
        ),

        # Your custom nodes
        Node(
            package='whirltone_keyboard',
            executable='sdo_read_node',
            name='sdo_read_node',
            output='screen'),
        
        # Velocity smoother: 平滑速度变化，避免突然的加速/减速
        # 数据流: controller -> /cmd_vel -> velocity_smoother -> /cmd_vel_smoothed -> 电机驱动
        #Node(
        #    package='nav2_velocity_smoother',
        #    executable='velocity_smoother',
        #    name='velocity_smoother',
        #    output='screen',
        #    parameters=[os.path.join(get_package_share_directory('whirltone_nav2'), 'params', 'nav2_params_bzier.yaml')]
        #),
        
        # cmd_vel_to_canopen 订阅平滑后的速度命令
        Node(
            package='whirltone_keyboard',
            executable='cmd_vel_to_canopen',
            name='cmd_vel_to_canopen',
            output='screen'
            #remappings=[('cmd_vel', 'cmd_vel_smoothed')]  # 订阅平滑后的速度
        ),
        Node(
            package='whirltone_3urdf_tool',
            executable='agv_odometry_node',
            name='agv_odometry_node',
            output='screen'),
        
        Node(
            package='whirltone_3urdf_tool',
            executable='imu_cov_republisher',
            name='imu_cov_republisher',
            output='screen'
        ),

        # Optional: Add rviz2 for visualization
        #Node(
            #package='rviz2',
            #executable='rviz2',
            #name='rviz2',
            #arguments=['-d', os.path.join(get_package_share_directory('nav2_bringup'), 'rviz', 'nav2_default_view.rviz')],
            #parameters=[{'use_sim_time': use_sim_time}],
            #output='screen'),
    ])
