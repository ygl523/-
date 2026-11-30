from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare
from launch.launch_description_sources import PythonLaunchDescriptionSource
import os

def generate_launch_description():
    # ***** 启动参数 *****
    use_sim_time_arg = DeclareLaunchArgument('use_sim_time', default_value='false')
    use_sim_time = LaunchConfiguration('use_sim_time')

    # ***** 文件路径 *****
    # 设置 URDF 文件路径，需替换为你的实际 URDF 文件
    #pkg_share = FindPackageShare('whirltone_3urdf_tool').find('whirltone_3urdf_tool')
    #urdf_dir = os.path.join(pkg_share, 'urdf')
    #urdf_file = os.path.join(urdf_dir, 'whirltone_3urdf.urdf')  # 请将 'your_robot.urdf' 替换为实际文件名
    #with open(urdf_file, 'r') as infp:
        #robot_desc = infp.read()

    # ***** 包含其他 launch 文件 *****
    # 包含激光雷达 launch 文件
    lidar_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            FindPackageShare('ros2_lidar').find('ros2_lidar'),
            '/launch/ole2dv2_launch.py'
        ])
    )

    # 包含 URDF launch 文件
    urdf_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            FindPackageShare('whirltone_3urdf_tool').find('whirltone_3urdf_tool'),
            '/launch.py'
        ])
    )

    # ***** 节点配置 *****
    # 机器人状态发布节点
    #robot_state_publisher_node = Node(
        #package='robot_state_publisher',
        #executable='robot_state_publisher',
        #parameters=[
            #{'robot_description': robot_desc},
            #{'use_sim_time': use_sim_time}
        #],
        #output='screen'
    #)

    # Cartographer 节点
    cartographer_node = Node(
        package='cartographer_ros',
        executable='cartographer_node',
        parameters=[{'use_sim_time': use_sim_time}],
        arguments=[
            '-configuration_directory', FindPackageShare('cartographer_ros').find('cartographer_ros') + '/configuration_files',
            '-configuration_basename', 'robot_wt.lua'  # 替换为你的 Lua 配置文件
        ],
        remappings=[
            ('scan', '/scan'),  # 激光雷达话题，需根据实际调整
            ('odom', '/odom'),  # 里程计话题，需根据实际调整
            #('imu', '/imu/data')  # IMU 话题，需根据实际调整
        ],
        output='screen'
    )

    # Cartographer 占用栅格地图节点
    cartographer_occupancy_grid_node = Node(
        package='cartographer_ros',
        executable='cartographer_occupancy_grid_node',
        parameters=[
            {'use_sim_time': use_sim_time},
            {'resolution': 0.05}  # 地图分辨率，可根据需要调整
        ],
        output='screen'
    )

    # 其他节点（来自你的 gmapping 配置）
    sdo_read_node = Node(
        package='whirltone_keyboard',
        executable='sdo_read_node',
        name='sdo_read_node',
        output='screen'
    )

    agv_odometry_node = Node(
        package='whirltone_3urdf_tool',
        executable='agv_odometry_node',
        name='agv_odometry_node',
        output='screen'
    )

    # ***** 返回 LaunchDescription *****
    return LaunchDescription([
        use_sim_time_arg,
        lidar_launch,
        urdf_launch,
        #robot_state_publisher_node,
        cartographer_node,
        cartographer_occupancy_grid_node,
        sdo_read_node,
        agv_odometry_node,
    ])