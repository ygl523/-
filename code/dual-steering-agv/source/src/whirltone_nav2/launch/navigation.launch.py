import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource

def generate_launch_description():

    # Include the URDF launch file
    urdf_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([os.path.join(
            get_package_share_directory('whirltone_3urdf_tool')),
             '/launch.py'])
    )

    # Include the robot driver launch file
    """
    robot_driver = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([os.path.join(
            get_package_share_directory('kinco_can')),
            '/can0.launch.py'])
    )"""

    # Include the sensor driver launch file (e.g., for the lidar)
    sensor_driver = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([os.path.join(
            get_package_share_directory('ros2_lidar'), 'launch'),
            '/ole2dv2_launch.py'])
    )

    imu_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('fdilink_ahrs'),
            '/launch/ahrs_driver.launch.py'
        ])
    )

    robot_localization_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            get_package_share_directory('robot_localization'),
            '/launch/ekf.launch.py'
        ])
    )

    # Include the Nav2 launch file
    nav2 = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([os.path.join(
            get_package_share_directory('whirltone_nav2'), 'launch'),
            '/nav2_launch.py'])
    )

    # Create the launch description and populate
    ld = LaunchDescription()

    # Add the actions to launch all of the navigation nodes
    ld.add_action(urdf_launch)
    #ld.add_action(robot_driver)
    ld.add_action(sensor_driver)
    ld.add_action(imu_launch)
    ld.add_action(robot_localization_launch)
    ld.add_action(nav2)

    return ld