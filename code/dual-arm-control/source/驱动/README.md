# 驱动交付位置

| 部件 | 文件 | 安装方式 |
| --- | --- | --- |
| PEAK PCAN-USB | 接收方 Linux 内核的 `peak_usb` | 安装脚本加载；模块需匹配目标内核 |
| SocketCAN | 接收方内核 `can` / `can_raw`，Python `python-can` wheel | 系统模块 + 控制虚拟环境 |
| CAN 权限助手 | `ccf-local-can.template` | 为当前目录生成，安装到 `/usr/local/sbin/ccf-local-can` |
| Orbbec 相机 | `../app/.tools/wheels/pyorbbecsdk2-2.1.2-*.whl` | 安装进控制虚拟环境 |
| P7/O6 SDK | `../app/repos/linkerbot-python-sdk` | 离线 editable 安装 |
| 原 ROS2 SDK | `../app/repos/linkerhand-ros2-sdk` | 保留源码供查阅，当前控制流程不使用 ROS |

权限生成器使用当前登录用户名和当前包路径，sudo 仅免密开放固定助手的 up/down 两个动作，不授予任意 shell 或 Python 命令。助手验证四个 PEAK USB-CAN 设备，拒绝接管已经启用的接口。
