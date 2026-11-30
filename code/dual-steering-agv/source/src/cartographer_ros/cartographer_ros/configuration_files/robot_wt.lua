include "map_builder.lua"
include "trajectory_builder.lua"

options = {
  map_builder = MAP_BUILDER,
  trajectory_builder = TRAJECTORY_BUILDER,
  map_frame = "map",
  tracking_frame = "base_footprint",
  published_frame = "base_footprint",
  odom_frame = "odom",
  provide_odom_frame = true,
  publish_frame_projected_to_2d = true,
  use_pose_extrapolator = true,
  use_odometry = true,  -- 启用外部里程计
  use_nav_sat = false,  -- GPS
  use_landmarks = false,  -- 地标 二维码等
  num_laser_scans = 1,  -- 单回波激光雷达
  num_multi_echo_laser_scans = 0,
  num_subdivisions_per_laser_scan = 1,
  num_point_clouds = 0,
  lookup_transform_timeout_sec = 0.2,
  submap_publish_period_sec = 0.5,        --  源码 0.3  局部地图更新周期
  pose_publish_period_sec = 5e-3,          -- 0.005s   200hz
  trajectory_publish_period_sec = 30e-3,   -- 0.03s    33.3hz
  rangefinder_sampling_ratio = 1.0,
  odometry_sampling_ratio = 1.0,
  fixed_frame_pose_sampling_ratio = 1.0,
  imu_sampling_ratio = 1.0,
  landmarks_sampling_ratio = 1.0,
}

MAP_BUILDER.use_trajectory_builder_2d = true

-- TRAJECTORY_BUILDER_2D 参数
TRAJECTORY_BUILDER_2D.min_range = 0.1
TRAJECTORY_BUILDER_2D.max_range = 50.0
TRAJECTORY_BUILDER_2D.missing_data_ray_length = 40.0   -- 源码5
TRAJECTORY_BUILDER_2D.use_imu_data = false  -- 如果没有 IMU，设为 false
TRAJECTORY_BUILDER_2D.num_accumulated_range_data = 10    -- 源码10   10 * 0.04 < 0.5 (submap_publish_period_sec)

return options