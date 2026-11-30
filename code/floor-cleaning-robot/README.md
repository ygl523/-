# 扫地机器人

由 `扫地机器人.zip` 整理的 ROS 2 模型与仿真工作空间。独立归档，未与原有差速无人车项目混合。

- [浏览源码](source/src/saodi_urdf/)
- [完整工作空间](https://github.com/ygl523/-/releases/download/portfolio-2026-12-01/floor-cleaning-robot-workspace.zip)

源码包含 URDF、STL 模型、RViz/Gazebo 启动文件、键盘控制、演示地图、里程计与路径驱动脚本。

在已安装相应 ROS 2、Gazebo 与依赖的 Linux 环境中，可在工作空间根目录构建并加载环境：

```bash
colcon build --symlink-install
source install/setup.bash
ros2 launch saodi_urdf display.launch.py
# Gazebo 入口：ros2 launch saodi_urdf gazebo.launch.py
```

清除了原压缩包中的 `build/`、`install/`、`log/` 和导出日志，可重新构建生成。本次未在 ROS 环境中运行验证；本批资料未包含明确对应的演示视频。
