from launch import LaunchDescription
from launch_ros.actions import Node
from launch.substitutions import EnvironmentVariable
import launch.actions
import launch_ros.actions
from ament_index_python.packages import get_package_share_directory
import os
from launch.actions import  IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource

def generate_launch_description():
    use_sim_time = launch.substitutions.LaunchConfiguration('use_sim_time', default='false')
    
    # Include lidar launch file
    lidar_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('ros2_lidar'),
            '/launch/ole2dv2_launch.py'
        ])
    )
    
    # Include chassis launch file (commented out)
    """
    chassis_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('kinco_can'),
            '/can0.launch.py'
        ])
    )
    """
    
    # Include URDF launch file
    urdf_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('whirltone_3urdf_tool'),
            '/launch.py'
        ])
    )

    robot_localization_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('robot_localization'),
            '/launch/ekf.launch.py'
        ])
    )

    imu_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('fdilink_ahrs'),
            '/launch/ahrs_driver.launch.py'
        ])
    )
    
    return LaunchDescription([
        Node(
            package='slam_gmapping',
            executable='slam_gmapping',
            name='slam_gmapping',
            output='screen',
            #remappings=[
            #    ('scan', '/scan_merged')
            #],
            parameters=[{
                'queue_size': 100,  # Set queue_size parameter
                'use_sim_time': use_sim_time,
            }],
        ),
        lidar_launch,
        #chassis_launch,
        urdf_launch,
        robot_localization_launch,
        imu_launch,
        
        
        # Adding sdo_read_node.py from whirltone_keyboard package
        Node(
            package='whirltone_keyboard',
            executable='sdo_read_node',
            name='sdo_read_node',
            output='screen'
        ),
        
        # Adding agv_odometry_node.py from whirltone_3urdf_tool package
        Node(
            package='whirltone_3urdf_tool',
            executable='agv_odometry_node',
            name='agv_odometry_node',
            output='screen'
        ),

        Node(
            package='whirltone_3urdf_tool',
            executable='imu_cov_republisher',
            name='imu_cov_republisher',
            output='screen'
        ),

        #Node(
        #    package='whirltone_3urdf_tool',
        #    executable='scan_filter_node',
        #    name='scan_filter_node',
        #    output='screen'
        #)
    ])