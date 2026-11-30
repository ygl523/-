#include "nav2_util/node_utils.hpp"
#include <cmath>
#include <memory>
#include <string>
#include <mutex>
#include <optional>
#include <thread>

#include "nav2_core/exceptions.hpp"
#include "nav2_custom_planner/nav2_custom_planner.hpp"
#include <nlohmann/json.hpp>
#include <mqtt/async_client.h>

namespace nav2_custom_planner
{

// 前向声明，供弧长重采样使用
Point compute_bezier_point(double t, const std::vector<Point> &points);

static bool is_finite(double v) { return std::isfinite(v); }

static bool validate_control_points(const std::vector<Point>& pts)
{
  if (pts.size() < 2) return false;
  for (const auto& p : pts) {
    if (!is_finite(p.x) || !is_finite(p.y)) return false;
  }
  return true;
}

// 新的基于间距的贝塞尔曲线采样函数
static std::vector<Point> resample_bezier_by_spacing(const std::vector<Point>& cps, double spacing)
{
  std::vector<Point> out;
  if (spacing <= 0.0) {
    RCLCPP_ERROR(rclcpp::get_logger("bezier"), "采样间距必须大于0");
    return out;
  }
  
  // 粗采样构建弧长表
  const int coarse = 500;
  std::vector<double> cumlen(coarse + 1, 0.0);
  std::vector<Point> coarse_pts(coarse + 1);
  coarse_pts[0] = compute_bezier_point(0.0, cps);
  
  for (int i = 1; i <= coarse; ++i) {
    double t = static_cast<double>(i) / coarse;
    coarse_pts[i] = compute_bezier_point(t, cps);
    cumlen[i] = cumlen[i-1] + std::hypot(coarse_pts[i].x - coarse_pts[i-1].x,
                                         coarse_pts[i].y - coarse_pts[i-1].y);
  }
  
  double total_length = cumlen.back();
  if (total_length <= 0.0 || !std::isfinite(total_length)) {
    out.push_back(coarse_pts.front());
    out.push_back(coarse_pts.back());
    return out;
  }
  
  // 根据总长度和间距计算采样点数
  int num_samples = std::max(2, static_cast<int>(std::ceil(total_length / spacing)) + 1);
  
  // 限制最大点数，避免内存问题
  const int max_points = 2000;
  if (num_samples > max_points) {
    RCLCPP_WARN(rclcpp::get_logger("bezier"), 
                "曲线采样点数过多(%d)，截断为%d，考虑增大采样间距", 
                num_samples, max_points);
    num_samples = max_points;
  }
  
  // 二分查找函数
  auto find_t_for_s = [&](double s)->double {
    int lo = 0, hi = coarse;
    while (lo < hi) {
      int mid = (lo + hi) / 2;
      if (cumlen[mid] < s) lo = mid + 1; 
      else hi = mid;
    }
    int i = std::min(std::max(1, lo), coarse);
    double s0 = cumlen[i-1], s1 = cumlen[i];
    double t0 = static_cast<double>(i-1) / coarse;
    double t1 = static_cast<double>(i) / coarse;
    double ratio = (s1 > s0) ? (s - s0) / (s1 - s0) : 0.0;
    return t0 + ratio * (t1 - t0);
  };
  
  out.reserve(num_samples);
  // 按指定间距采样
  for (int k = 0; k < num_samples; ++k) {
    double s = (num_samples == 1) ? 0.0 : (static_cast<double>(k) / (num_samples - 1)) * total_length;
    double t = find_t_for_s(s);
    out.push_back(compute_bezier_point(t, cps));
  }
  
  RCLCPP_INFO(rclcpp::get_logger("bezier"), 
              "曲线采样：总长度=%.2fm，间距=%.2fm，点数=%d", 
              total_length, spacing, num_samples);
  
  return out;
}

class mqtt_callback : public virtual mqtt::callback
{
public:
  explicit mqtt_callback(CustomPlanner *planner) : planner_(planner) {}

  void message_arrived(mqtt::const_message_ptr msg) override
  {
    std::lock_guard<std::mutex> lock(planner_->data_mutex_);
    try
    {
      auto j = nlohmann::json::parse(msg->get_payload_str());
      auto traj = j.at("trajectory");
      BezierData data;
      data.degree = traj.at("degree").get<double>();
      data.knot_vector = traj.at("knotVector").get<std::vector<double>>();
      auto cps = traj.at("controlPoints");
      data.control_points.clear();
      for (const auto &cp : cps)
      {
        data.control_points.push_back({cp.at("x").get<double>(), cp.at("y").get<double>()});
      }
      planner_->bezier_data_ = data;
      RCLCPP_INFO(planner_->node_->get_logger(), "Received Bezier data from MQTT, points=%zu", data.control_points.size());
    }
    catch (const std::exception &e)
    {
      RCLCPP_ERROR(planner_->node_->get_logger(), "Failed to parse MQTT JSON: %s", e.what());
    }
  }

private:
  CustomPlanner *planner_;
};

unsigned long binomial(size_t n, size_t k)
{
  if (k > n)
    return 0;
  if (k > n - k)
    k = n - k;
  unsigned long c = 1;
  for (size_t i = 1; i <= k; ++i)
  {
    c *= (n - i + 1);
    c /= i;
  }
  return c;
}

Point compute_bezier_point(double t, const std::vector<Point> &points)
{
  if (points.empty()) {
    RCLCPP_ERROR(rclcpp::get_logger("bezier"), "贝塞尔曲线控制点为空");
    return {0.0, 0.0};
  }
  
  size_t n = points.size() - 1;
  double x = 0.0, y = 0.0;
  for (size_t i = 0; i <= n; ++i)
  {
    double bern = static_cast<double>(binomial(n, i)) * std::pow(t, static_cast<int>(i)) * std::pow(1.0 - t, static_cast<int>(n - i));
    x += bern * points[i].x;
    y += bern * points[i].y;
  }
  return {x, y};
}

double approximate_bezier_length(const std::vector<Point> &points, int steps = 100)
{
  if (points.size() < 2) {
    return 0.0;
  }
  
  double length = 0.0;
  Point prev = compute_bezier_point(0.0, points);
  for (int i = 1; i <= steps; ++i)
  {
    double t = static_cast<double>(i) / steps;
    Point curr = compute_bezier_point(t, points);
    length += std::hypot(curr.x - prev.x, curr.y - prev.y);
    prev = curr;
  }
  return length;
}

void CustomPlanner::configure(
    const rclcpp_lifecycle::LifecycleNode::WeakPtr &parent, std::string name,
    std::shared_ptr<tf2_ros::Buffer> tf,
    std::shared_ptr<nav2_costmap_2d::Costmap2DROS> costmap_ros)
{
  tf_ = tf;
  node_ = parent.lock();
  name_ = name;
  costmap_ = costmap_ros->getCostmap();
  global_frame_ = costmap_ros->getGlobalFrameID();
  
  // 参数初始化
  nav2_util::declare_parameter_if_not_declared(
      node_, name_ + ".interpolation_resolution", rclcpp::ParameterValue(0.1));
  node_->get_parameter(name_ + ".interpolation_resolution",
                       interpolation_resolution_);
                       
  // 曲线采样间距参数（替代原来的固定点数）
  nav2_util::declare_parameter_if_not_declared(
      node_, name_ + ".curve_sample_spacing", rclcpp::ParameterValue(0.1));
  node_->get_parameter(name_ + ".curve_sample_spacing", curve_sample_spacing_);
  
  nav2_util::declare_parameter_if_not_declared(
      node_, name_ + ".start_end_tolerance", rclcpp::ParameterValue(0.1));
  node_->get_parameter(name_ + ".start_end_tolerance", start_end_tolerance_);
  
  nav2_util::declare_parameter_if_not_declared(
      node_, name_ + ".goal_reach_tolerance", rclcpp::ParameterValue(0.15));
  node_->get_parameter(name_ + ".goal_reach_tolerance", goal_reach_tolerance_);
  nav2_util::declare_parameter_if_not_declared(
      node_, name_ + ".freeze_replans", rclcpp::ParameterValue(false));
  node_->get_parameter(name_ + ".freeze_replans", freeze_replans_);
  
  // 参数验证
  if (curve_sample_spacing_ < 0.01) {
    RCLCPP_WARN(node_->get_logger(), "曲线采样间距过小(%.3f)，调整到0.05m", curve_sample_spacing_);
    curve_sample_spacing_ = 0.05;
  }
  if (curve_sample_spacing_ > 1.0) {
    RCLCPP_WARN(node_->get_logger(), "曲线采样间距过大(%.3f)，调整到1.0m", curve_sample_spacing_);
    curve_sample_spacing_ = 1.0;
  }
  if (interpolation_resolution_ < 0.005) {
    RCLCPP_WARN(node_->get_logger(), "插值分辨率过小(%f)，提升到下限0.01m", interpolation_resolution_);
    interpolation_resolution_ = 0.01;
  }
  if (start_end_tolerance_ < 0.01) {
    RCLCPP_WARN(node_->get_logger(), "匹配容差过小(%f)，提升到下限0.05m", start_end_tolerance_);
    start_end_tolerance_ = 0.05;
  }
  if (goal_reach_tolerance_ < 0.01) {
    RCLCPP_WARN(node_->get_logger(), "目标可达容差过小(%f)，提升到下限0.05m", goal_reach_tolerance_);
    goal_reach_tolerance_ = 0.05;
  }

  // 初始化MQTT
  try {
    mqtt_client_ = std::make_unique<mqtt::async_client>("tcp://localhost:1883", "nav2_custom_planner");
    mqtt_cb_ = std::make_unique<mqtt_callback>(this);
    mqtt_client_->set_callback(*mqtt_cb_);
  auto connOpts = mqtt::connect_options_builder().clean_session(true).finalize();
    auto token = mqtt_client_->connect(connOpts);
    token->wait();
    RCLCPP_INFO(node_->get_logger(), "MQTT连接成功");
  mqtt_client_->subscribe("uagv/v2/acme/1/bezier", 1)->wait();
    RCLCPP_INFO(node_->get_logger(), "MQTT订阅成功");
  } catch (const std::exception& e) {
    RCLCPP_ERROR(node_->get_logger(), "MQTT初始化失败: %s", e.what());
    mqtt_client_.reset();
    mqtt_cb_.reset();
  }

  RCLCPP_INFO(node_->get_logger(), "CustomPlanner配置完成，插值分辨率: %f", interpolation_resolution_);
}

void CustomPlanner::cleanup()
{
  if (mqtt_client_) {
    try {
    mqtt_client_->disconnect()->wait();
      RCLCPP_INFO(node_->get_logger(), "MQTT连接已断开");
    } catch (const std::exception& e) {
      RCLCPP_WARN(node_->get_logger(), "MQTT断开连接时出错: %s", e.what());
    }
  }
  mqtt_cb_.reset();
  mqtt_client_.reset();
  RCLCPP_INFO(node_->get_logger(), "正在清理类型为 CustomPlanner 的插件 %s",
              name_.c_str());
}

void CustomPlanner::activate()
{
  //RCLCPP_INFO(node_->get_logger(), "正在激活类型为 CustomPlanner 的插件 %s",
  //            name_.c_str());
}

void CustomPlanner::deactivate()
{
  RCLCPP_INFO(node_->get_logger(), "正在停用类型为 CustomPlanner 的插件 %s",
              name_.c_str());
}

nav_msgs::msg::Path
CustomPlanner::createPlan(const geometry_msgs::msg::PoseStamped &start,
                          const geometry_msgs::msg::PoseStamped &goal)
{
  try {
  // 1.声明并初始化 global_path
  nav_msgs::msg::Path global_path;
  global_path.poses.clear();
  global_path.header.stamp = node_->now();
  global_path.header.frame_id = global_frame_;

    // 如果启用冻结且已有冻结路径，且目标一致，则复用冻结路径
    if (freeze_replans_ && has_frozen_path_) {
      double goal_dx = std::hypot(frozen_goal_x_ - goal.pose.position.x, frozen_goal_y_ - goal.pose.position.y);
      if (goal_dx < 1e-3 && !frozen_path_.empty()) {
        // 从冻结路径中找到与当前起点最近的索引，返回其后的子路径
        size_t nearest_idx = 0;
        double best = std::numeric_limits<double>::infinity();
        for (size_t i = 0; i < frozen_path_.size(); ++i) {
          double d = std::hypot(frozen_path_[i].pose.position.x - start.pose.position.x,
                                frozen_path_[i].pose.position.y - start.pose.position.y);
          if (d < best) { best = d; nearest_idx = i; }
        }
        for (size_t i = nearest_idx; i < frozen_path_.size(); ++i) {
          auto p = frozen_path_[i];
          p.header.stamp = node_->now();
          p.header.frame_id = global_frame_;
          global_path.poses.push_back(p);
        }
        //RCLCPP_INFO(node_->get_logger(), "冻结路径复用: 最近索引=%zu, 返回点数=%zu", nearest_idx, global_path.poses.size());
        return global_path;
      }
    }

  // 2.检查目标和起始状态是否在全局坐标系中
  if (start.header.frame_id != global_frame_)
  {
    RCLCPP_ERROR(node_->get_logger(), "规划器仅接受来自 %s 坐标系的起始位置",
                 global_frame_.c_str());
    return global_path;
  }

  if (goal.header.frame_id != global_frame_)
  {
    //RCLCPP_INFO(node_->get_logger(), "规划器仅接受来自 %s 坐标系的目标位置",
    //            global_frame_.c_str());
    return global_path;
  }

    // 尝试使用外部下发的贝塞尔曲线
  bool use_bezier = false;
  std::vector<Point> control_points;

    // 若已有活动曲线，且目标未变且未到达，则复用（不再吸附首点）
    if (has_active_bezier_) {
      double goal_dx = std::hypot(active_goal_x_ - goal.pose.position.x, active_goal_y_ - goal.pose.position.y);
      double reach = std::hypot(goal.pose.position.x - start.pose.position.x, goal.pose.position.y - start.pose.position.y);
      if (goal_dx < 1e-3 && reach > goal_reach_tolerance_) {
        control_points = active_bezier_control_points_;
        use_bezier = true;
        //RCLCPP_INFO(node_->get_logger(), "复用活动曲线（不吸附首点）");
      } else {
        has_active_bezier_ = false;
        active_bezier_control_points_.clear();
        //RCLCPP_INFO(node_->get_logger(), "目标变化或已到达，清理活动曲线");
      }
    }

    if (!use_bezier) {
      // 从MQTT数据中激活一条新曲线
      std::lock_guard<std::mutex> lock(data_mutex_);
      if (bezier_data_.has_value()) {
        const auto &data = bezier_data_.value();
        //RCLCPP_INFO(node_->get_logger(), "收到的控制点数量: %zu", data.control_points.size());
        if (!data.control_points.empty()) {
          auto front = data.control_points.front();
          auto back = data.control_points.back();
          double dxs = std::hypot(front.x - start.pose.position.x, front.y - start.pose.position.y);
          double dxg = std::hypot(back.x - goal.pose.position.x, back.y - goal.pose.position.y);
          if (dxs <= start_end_tolerance_ && dxg <= start_end_tolerance_) {
            control_points = data.control_points;
            // 吸附首尾
            control_points.front().x = start.pose.position.x;
            control_points.front().y = start.pose.position.y;
            control_points.back().x = goal.pose.position.x;
            control_points.back().y = goal.pose.position.y;
            use_bezier = true;
            // 激活缓存
            has_active_bezier_ = true;
            active_bezier_control_points_ = control_points;
            active_goal_x_ = goal.pose.position.x;
            active_goal_y_ = goal.pose.position.y;
            //RCLCPP_INFO(node_->get_logger(), "激活新曲线，已吸附首尾并缓存为活动曲线");
            // 成功使用后再消费本次MQTT数据
            bezier_data_.reset();
          } else {
            //RCLCPP_INFO(node_->get_logger(), "首尾与起终点偏差(%.3f, %.3f)超出容差%.3f，保留曲线以便后续目标尝试", dxs, dxg, start_end_tolerance_);
            // 注意：未匹配时不reset，留待下次目标匹配再用
          }
      }
    }
  }

  if (use_bezier)
  {
      //RCLCPP_INFO(node_->get_logger(), "选择了曲线规划，控制点数=%zu", control_points.size());
      if (!validate_control_points(control_points)) {
        //RCLCPP_WARN(node_->get_logger(), "贝塞尔曲线控制点无效或不足，回退到直线规划");
        use_bezier = false;
      } else {
        // 使用基于间距的采样替代固定点数采样
        auto sampled = resample_bezier_by_spacing(control_points, curve_sample_spacing_);
        for (const auto& pt : sampled)
        {
          geometry_msgs::msg::PoseStamped pose;
          pose.pose.position.x = pt.x;
          pose.pose.position.y = pt.y;
          pose.pose.position.z = 0.0;
          pose.pose.orientation.w = 1.0;
          pose.header.stamp = node_->now();
          pose.header.frame_id = global_frame_;
          global_path.poses.push_back(pose);
        }
        //RCLCPP_INFO(node_->get_logger(), "曲线间距采样：间距=%.2fm，生成点数=%zu", 
        //            curve_sample_spacing_, sampled.size());
      }
  }
    
    if (!use_bezier)
  {
    //RCLCPP_INFO(node_->get_logger(), "选择了直线规划");
    // 3.计算当前插值分辨率 interpolation_resolution_ 下的循环次数和步进值
      double distance = std::hypot(goal.pose.position.x - start.pose.position.x,
                                   goal.pose.position.y - start.pose.position.y);
      
      // 防止除零错误
      if (!std::isfinite(distance) || distance < 0.001) {
        //RCLCPP_WARN(node_->get_logger(), "起点和终点过于接近或距离异常，直接返回起点");
        geometry_msgs::msg::PoseStamped start_pose = start;
        start_pose.header.stamp = node_->now();
        start_pose.header.frame_id = global_frame_;
        global_path.poses.push_back(start_pose);
        return global_path;
      }
      
      int total_number_of_loop = std::max(1, static_cast<int>(distance / interpolation_resolution_));
      constexpr int kMaxPointsLine = 2000;
      if (total_number_of_loop > kMaxPointsLine) {
        //RCLCPP_WARN(node_->get_logger(), "直线路径点数过多(%d)被截断为%d，考虑增大分辨率", total_number_of_loop, kMaxPointsLine);
        total_number_of_loop = kMaxPointsLine;
      }
      double x_increment = (goal.pose.position.x - start.pose.position.x) / total_number_of_loop;
      double y_increment = (goal.pose.position.y - start.pose.position.y) / total_number_of_loop;

    // 4. 生成路径
    for (int i = 0; i < total_number_of_loop; ++i)
    {
      geometry_msgs::msg::PoseStamped pose; // 生成一个点
      pose.pose.position.x = start.pose.position.x + x_increment * i;
      pose.pose.position.y = start.pose.position.y + y_increment * i;
      pose.pose.position.z = 0.0;
      pose.header.stamp = node_->now();
      pose.header.frame_id = global_frame_;
      // 将该点放到路径中
      global_path.poses.push_back(pose);
    }

      // 5.收尾，将目标点作为路径的最后一个点
    geometry_msgs::msg::PoseStamped goal_pose = goal;
    goal_pose.header.stamp = node_->now();
    goal_pose.header.frame_id = global_frame_;
    global_path.poses.push_back(goal_pose);
  }

    // 6.使用 costmap 检查该条路径是否经过致命障碍物
  for (geometry_msgs::msg::PoseStamped pose : global_path.poses)
  {
    unsigned int mx, my; // 将点的坐标转换为栅格坐标
    if (costmap_->worldToMap(pose.pose.position.x, pose.pose.position.y, mx, my))
    {
      unsigned char cost = costmap_->getCost(mx, my); // 获取对应栅格的代价值
      if (cost == nav2_costmap_2d::LETHAL_OBSTACLE)
      {
        //RCLCPP_WARN(node_->get_logger(),"在(%f,%f)检测到致命障碍物，规划失败。",
        //            pose.pose.position.x, pose.pose.position.y);
        throw nav2_core::PlannerException(
            "无法创建目标规划: " + std::to_string(goal.pose.position.x) + "," +
            std::to_string(goal.pose.position.y));
      }
    }
  }

    // 生成路径逻辑（曲线或直线）结束后：
    //RCLCPP_INFO(node_->get_logger(), "成功生成路径，包含 %zu 个路径点", global_path.poses.size());
    // 若启用冻结且尚未冻结，则仅在曲线模式下缓存此次路径
    if (freeze_replans_ && !has_frozen_path_ && !global_path.poses.empty() && use_bezier) {
      has_frozen_path_ = true;
      frozen_path_ = global_path.poses;
      frozen_goal_x_ = goal.pose.position.x;
      frozen_goal_y_ = goal.pose.position.y;
      //RCLCPP_INFO(node_->get_logger(), "已缓存首次曲线路径用于冻结复用，点数=%zu", frozen_path_.size());
    }
  return global_path;
  } catch (const std::exception& e) {
    //RCLCPP_ERROR(node_->get_logger(), "createPlan异常: %s，回退直线规划", e.what());
    // 回退到最简单的单段直线，避免上层崩溃
    nav_msgs::msg::Path fallback;
    fallback.header.stamp = node_->now();
    fallback.header.frame_id = global_frame_;
    geometry_msgs::msg::PoseStamped s = start;
    s.header.stamp = node_->now();
    geometry_msgs::msg::PoseStamped g = goal;
    g.header.stamp = node_->now();
    fallback.poses.push_back(s);
    fallback.poses.push_back(g);
    return fallback;
  }
}

} // namespace nav2_custom_planner

#include "pluginlib/class_list_macros.hpp"
PLUGINLIB_EXPORT_CLASS(nav2_custom_planner::CustomPlanner,
                       nav2_core::GlobalPlanner)