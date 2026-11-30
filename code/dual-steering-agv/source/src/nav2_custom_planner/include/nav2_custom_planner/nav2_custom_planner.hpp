#ifndef NAV2_CUSTOM_PLANNER__NAV2_CUSTOM_PLANNER_HPP_
#define NAV2_CUSTOM_PLANNER__NAV2_CUSTOM_PLANNER_HPP_
#include <memory>
#include <string>
#include <mutex>
#include <optional>
#include <vector>
#include "geometry_msgs/msg/point.hpp"
#include "geometry_msgs/msg/pose_stamped.hpp"
#include "rclcpp/rclcpp.hpp"
#include "nav2_core/global_planner.hpp"
#include "nav2_costmap_2d/costmap_2d_ros.hpp"
#include "nav2_util/lifecycle_node.hpp"
#include "nav2_util/robot_utils.hpp"
#include "nav_msgs/msg/path.hpp"

namespace mqtt { class async_client; }

namespace nav2_custom_planner {

class mqtt_callback; // 前向声明

// 贝塞尔曲线数据结构
struct Point
{
  double x, y;
};

struct BezierData
{
  double degree;
  std::vector<double> knot_vector;
  std::vector<Point> control_points;
};

// 自定义导航规划器类
class CustomPlanner : public nav2_core::GlobalPlanner {
public:
  CustomPlanner() = default;
  ~CustomPlanner() = default;
  // 插件配置方法
  void configure(
      const rclcpp_lifecycle::LifecycleNode::WeakPtr &parent, std::string name,
      std::shared_ptr<tf2_ros::Buffer> tf,
      std::shared_ptr<nav2_costmap_2d::Costmap2DROS> costmap_ros) override;
  // 插件清理方法
  void cleanup() override;
  // 插件激活方法
  void activate() override;
  // 插件停用方法
  void deactivate() override;
  // 为给定的起始和目标位姿创建路径的方法
  nav_msgs::msg::Path
  createPlan(const geometry_msgs::msg::PoseStamped &start,
             const geometry_msgs::msg::PoseStamped &goal) override;

  friend class mqtt_callback;

private:
  // 坐标变换缓存指针，可用于查询坐标关系
  std::shared_ptr<tf2_ros::Buffer> tf_;
  // 节点指针
  nav2_util::LifecycleNode::SharedPtr node_;
  // 全局代价地图
  nav2_costmap_2d::Costmap2D *costmap_;
  // 全局代价地图的坐标系
  std::string global_frame_, name_;
  // 插值分辨率（直线使用），曲线采用间距采样
  double interpolation_resolution_;
  // 曲线采样间距（米），每10cm一个点
  double curve_sample_spacing_ = 0.1;
  // 首尾匹配容差（米）
  double start_end_tolerance_;
  // 认为到达目标的容差（米），用于清理活动曲线
  double goal_reach_tolerance_;
  // 冻结重规划：使后续规划复用首次路径
  bool freeze_replans_ = false;

  // 数据保护互斥锁
  mutable std::mutex data_mutex_;
  // 最新一次接收到（但未必激活）的贝塞尔曲线数据
  std::optional<BezierData> bezier_data_;
  // 活动中的贝塞尔控制点（粘住的曲线）
  bool has_active_bezier_ = false;
  std::vector<Point> active_bezier_control_points_;
  double active_goal_x_ = 0.0;
  double active_goal_y_ = 0.0;

  // 冻结的首次全路径缓存
  bool has_frozen_path_ = false;
  std::vector<geometry_msgs::msg::PoseStamped> frozen_path_;
  double frozen_goal_x_ = 0.0;
  double frozen_goal_y_ = 0.0;

  // MQTT客户端与回调（保持回调对象生命周期）
  std::unique_ptr<mqtt::async_client> mqtt_client_;
  std::unique_ptr<mqtt_callback> mqtt_cb_;
};

} // namespace nav2_custom_planner

#endif // NAV2_CUSTOM_PLANNER__NAV2_CUSTOM_PLANNER_HPP_