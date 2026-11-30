# 任务二：杯子、目标点位与封膜杯识别

2026-10-09部署，上游提交 `a4340c0`，来源 `artifacts/task2-cup-target-yolo-20261008`。现已另外接入独立 `cup_covered v2`（上游 `8528985`，`components/task2-cup-covered-v2/`，阈值0.40），本目录原模型仍只识别cup/target。

本目录 `publish_dashboard.py` 使用 `scripts/task2_perception.py` 分别加载两个未经修改的模型，对同一RGB-D帧汇总三类结果。`cup_covered` 明确映射到任务二编排旧拼写 `cup_coverd`，绘框仅绘原类别一次；多个封膜杯保留全部候选且不选择抓取目标。同帧肩心三维观测内嵌于识别状态并写入 `web/task2-observations.json`，只对唯一且深度有效的类别生成测量。管理页8786与感知详情页均使用同帧标注图。运行与检查见仓库根目录 `任务二编排与识别接口-2026-10-09.md`。

- 页面：<http://127.0.0.1:8765/task2-perception.html>；主页顶部有独立入口。
- 结果：`web/task2-perception-state.json`，保留完整上游 `objects.cup` / `objects.target` 与候选列表。
- 模型：本目录 `recognize.py`、`weights/best.pt`、`runtime-config.json`；cup 0.20、target 0.25，未沿用任务一阈值。
- 发布器：`publish_dashboard.py`，独立进程、锁和状态文件；复用相机8771的同帧RGB-D HTTP流，不重复打开USB。
- 生命周期：`local_pipeline.py` 在完整模式和相机观测模式下分别启动任务一、任务二；`bash scripts/local_pipeline.sh status` 分开显示。
- 日志：`reports/local-task2-perception.log`；部署验证：`reports/2026-10-09-task2-deploy/`。

原有v7识别包、权重、阈值、发布器和 `scene-state.json` 写入路径保持原样。任务二不会覆盖任务一结果，发布器本身不发送机械臂或灵巧手命令；任务二编排服务可读取其同帧三维观测。

当前沿用已安装的 `.perception-venv` CPU依赖，没有升级或重装任务一运行环境。原作者依赖在 `requirements-upstream.txt`，本机兼容版本在 `requirements.txt`，已验证模型加载和真实留存相机图推理。

点位为检测框中心原图像素，不是杯托精确几何中心或三维位姿。原模型的 `stable_2d=false` 等二维结果保留；本机三维观测分别统计最近三个不同来源帧，要求坐标变化不超过10mm。两框重叠不确认放置完成。训练及开发验证数据口径见 [README.upstream.md](README.upstream.md)。

## 手动运行

```bash
# 单图推理
cd /home/kxd/ccf-ws/components/task2-cup-target
env -u PYTHONPATH -u LD_LIBRARY_PATH ../../.perception-venv/bin/python recognize.py /path/to/image.jpg --output /tmp/task2-preview.jpg --json-output /tmp/task2-result.json

# 相机+两个识别服务（不启动电机）
cd /home/kxd/ccf-ws
bash scripts/local_pipeline.sh vision
bash scripts/local_pipeline.sh status
```

若已运行旧supervisor，可以单独启动本发布器并传 `--parent-pid`、`--parent-run-id` 跟随其生命周期；不要再启动一套相机采集。连接335L后当前图会自动用于两个独立识别服务。
