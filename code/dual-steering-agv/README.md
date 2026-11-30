# AGV 双舵轮仓储机器人

ROS 2 工作空间，包含双舵轮底盘通信、机器人模型、定位、建图与导航相关代码。

- [浏览工作空间源码](source/src/)
- [演示视频](../../videos/dual-steering-agv/)
- [完整工作空间](https://github.com/ygl523/-/releases/download/portfolio-2026-12-01/dual-steering-agv-workspace.zip)（包含大文件与原始数据包）

## 源码导航

- `kinco_can`：CAN 通信相关包。
- `nav2_custom_planner`：自定义规划器。
- `navigation2`：Nav2 源码及项目中的控制器实现。
- `whirltone_nav2`、`whirltone_3urdf_tool`、`whirltone_keyboard`：导航配置、模型与键盘控制。
- `cartographer`、`cartographer_ros`、`robot_localization`、`ros2_canopen` 等：工作空间中随附的第三方组件，保留原有许可证和说明。

## 使用说明

按实际 ROS 2 发行版核对依赖后，在工作空间根目录使用 `colcon build --symlink-install` 构建。原资料未提供统一启动说明，具体入口请查看各包的 `launch/` 与配置文件。

在线源码省略了 ROS bag、大型二进制资源和嵌套 Git 历史；完整项目包保留运行数据，移除了嵌套 Git 历史与生成文件。本次未在 ROS 或实机环境中构建验证。
