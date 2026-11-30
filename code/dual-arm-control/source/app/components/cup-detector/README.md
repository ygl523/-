# 杯筒检测：独立部署交接

部署位置：`/home/user/cup-dispenser-addon-20260922-tO7ga4`。

这是与当前 `/home/user/ccf-official` 调试环境隔离的检测组件。原工程、SDK、
依赖、相机进程和控制服务均无需修改或重启。此组件只读相机 HTTP 截图，
不打开摄像头、不访问 CAN、不发送机器人指令；默认不启动常驻进程。

## 在虚拟机使用

```bash
ADDON=/home/user/cup-dispenser-addon-20260922-tO7ga4
bash "$ADDON/run.sh" http://127.0.0.1:8771/snapshot.jpg \
  --output "$ADDON/checks/current.jpg"
```

标准输出是单行 JSON，`ok` 为执行状态，`detected` 表示本次是否检出；
默认置信度阈值为 0.70，可用 `--confidence` 显式修改。
`detections` 包含类别、置信度和原始图像像素框。检不出是正常结果
（退出码 0）；输入/模型/连接错误为 `ok=false` 且退出码 2。
没有深度或机器人坐标输出，也不将检测框底边中点标成真实抓取点。

当前只读接口（2026-09-22 检查，换设备后以观测台配置为准）：

| 相机 | 已有截图接口 | 说明 |
| --- | --- | --- |
| Gemini 335L / CP2L863000KL | http://127.0.0.1:8771/snapshot.jpg | 此次画面包含杯筒 |
| Gemini 2 A / AY6M86300GH | http://127.0.0.1:8772/snapshot.jpg | 未假定左右归属 |
| Gemini 2 B / AY6M8630086 | http://127.0.0.1:8773/snapshot.jpg | 原始图未旋转；观测台预览旋转 180° |

脚本保留原始图像坐标。如果把 B 的框画到已旋转的预览上，需由调用端同时
变换图像与框；不要直接把原始像素叠到旋转画面。深度尚未对齐彩色图，不能
直接从未对齐的深度图同一像素读取抓取距离。

## 调试程序调用示例（只供接入方选择，无需粘贴修改现有工程）

```python
import json
import subprocess

addon = "/home/user/cup-dispenser-addon-20260922-tO7ga4"
completed = subprocess.run(
    ["bash", f"{addon}/run.sh", "http://127.0.0.1:8771/snapshot.jpg"],
    text=True, capture_output=True, timeout=15,
)
result = json.loads(completed.stdout)
if completed.returncode == 0 and result["ok"] and result["detected"]:
    bbox = result["detections"][0]["bbox_xyxy_px"]
    # 仅记录/显示框；控制逻辑需单独完成几何标定和现场验证。
```

相机停止时入口会返回错误，不负责启动/恢复相机。建议调试中按需取一次；
若自行轮询，先从 1 Hz 开始。ONNX Runtime 强制单线程、关闭等待自旋，
`run.sh` 将进程 nice 设为 10，避免默认抢占两核虚拟机。

## 模型来源和限制

- `best.pt`：本机训练的 YOLO11n 单类别 `cup_dispenser` 权重。
- `model.onnx`：同一权重导出的 FP32、opset 17、静态 1×3×640×640 模型。
- 训练来自 step_01 100 段视频，600 帧，按 episode 划分 480/120。
- 所有训练和验证框均来自固定矩形伪标注 `[0,0,225,310]`。
  原数据集没有人工检测框，验证 mAP 0.995 主要反映固定区域拟合，
  不能解释为泛化准确率或机器人定位精度。常量矩形预测在该验证集也可得高分。
- 现场杯筒外观、位置和背景发生变化，真实框可能偏离轮廓；置信度不是
  定位误差保证。此版本可用于画面粗定位，须补充现场人工标注后评估。
- 现场验证：335L 检出约 0.91；A 相机曾将非杯筒背景误报为 0.515。
  将默认阈值从 0.50 改为 0.70 过滤了此次误报，但不代表其他场景不会误检。
  原始证据保留于 `checks/verification-threshold-0.5.json`。优先使用 335L。

部署检查结果在 `checks/`，原有工程文件摘要在 `before.json`、`after.json`。
审计排除持续变化的日志、reports、缓存、`.git` 和 `.tools`，包含现有源码、
配置、模型和 `.venv` 的非缓存文件。另一位调试者并发改动也可能导致差异；
不得为使审计一致而恢复/覆盖这些变化。
