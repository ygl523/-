cmake_minimum_required(VERSION 3.8)
project(kinco_can)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# find dependencies
find_package(ament_cmake REQUIRED)
find_package(canopen REQUIRED)
find_package(canopen_core REQUIRED)
find_package(canopen_interfaces REQUIRED)
find_package(canopen_402_driver REQUIRED)
find_package(canopen_base_driver REQUIRED)
find_package(lely_core_libraries REQUIRED)
find_package(rclcpp REQUIRED)
find_package(std_srvs REQUIRED)
# find_package(canopen_proxy_driver REQUIRED)
# find_package(canopen_master_driver REQUIRED)

cogen_dcf(can0)
cogen_dcf(bus_travel)
cogen_dcf(bus_steering_1)
cogen_dcf(bus_steering_2)


add_executable(position_tick_client src/position_tick_motor.cpp)
ament_target_dependencies(position_tick_client
  rclcpp std_srvs canopen_interfaces)

install(TARGETS
position_tick_client
DESTINATION lib/${PROJECT_NAME})

install(DIRECTORY
launch/
DESTINATION share/${PROJECT_NAME}
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  # the following line skips the linter which checks for copyrights
  # comment the line when a copyright and license is added to all source files
  set(ament_cmake_copyright_FOUND TRUE)
  # the following line skips cpplint (only works in a git repo)
  # comment the line when this package is in a git repo and when
  # a copyright and license is added to all source files
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
