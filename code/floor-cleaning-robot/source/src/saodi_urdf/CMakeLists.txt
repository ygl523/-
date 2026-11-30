cmake_minimum_required(VERSION 3.8)
project(saodi_urdf)

find_package(ament_cmake REQUIRED)

install(
  PROGRAMS
    scripts/gazebo_follow_odom.py
    scripts/keyboard_teleop.py
    scripts/map_publisher.py
    scripts/path_driver.py
    scripts/simple_odom_publisher.py
  DESTINATION lib/${PROJECT_NAME}
)

install(
  DIRECTORY config launch meshes rviz textures urdf worlds
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
