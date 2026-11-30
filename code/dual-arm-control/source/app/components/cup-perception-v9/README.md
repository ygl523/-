# 任务一 exposed_cup v9 · 本机部署

来源：`NKU-ISAN-LAB/ccf-` 的提交 `c0a192d23b270ab855a3d2d1b0963a4b97b8126a`，上游包 `artifacts/cup-perception-v9-20261009`。作者说明完整保留为 [README.upstream.md](README.upstream.md)，代码来源见 [UPSTREAM.json](UPSTREAM.json)。

`recognize.py`、`runtime-config.json` 和 PT / ONNX 权重与该提交逐字节一致。默认 CPU 使用 `weights/best.pt`，类别为 `exposed_cup`，配套置信度阈值 **0.30**；权重 SHA-256 为 `ad2b1e27e2ba8e146c80697e1be53b9302e70e5fbb4b331c294f549c9899eafc`。

## 系统接入

完整启动及 `vision` 模式均由 `scripts/local_pipeline.py` 启动本目录的 `publish_dashboard.py`。发布器复用现有相机 `/rgbd.zip`，延续同帧 RGB-D、连续三帧稳定性和已标定肩心点云接口。

为兼容现有任务一、状态页和观测台，结果文件仍名为 `web/cup-perception-v7-state.json`，但 `algorithm_version` 与 `result.recognition_revision` 均如实标为 `v9-supplement-direct-exposed-cup-20261009`。观测台显示 v9，前端保留对 v7 的兼容。场景文件继续使用 `web/scene-state.json`，日志为 `reports/local-perception.log`。

本机继续使用既有 CPU 环境：Ultralytics 8.4.158、Torch 2.14.1+cpu、torchvision 0.29.1+cpu、numpy 2.2.6、OpenCV 4.11。本机依赖见 `requirements.txt`，作者环境见 `requirements-upstream.txt`；此次未升级或重装环境。

部署时系统处于停止状态，未启动相机、CAN、机械臂或灵巧手。下次操作员显式启动系统时自动加载 v9，不自动使能或执行任务。

## 检查范围与原基准

按操作员“暂时不需要验证效果”的要求，此次仅检查源码/权重一致性、CPU模型加载、类别与阈值、发布器导入、启动路径，以及前端版本兼容和过期帧清除。没有调用图像推理、回放数据或实时效果测试。检查记录在 `reports/2026-10-09-task1-v9-deploy/`。

旧 `components/cup-perception-v7/`、任务二组件、任务一参数/路线/标定及上午实测快照保持原样。上午成功流程使用的是 v7；它不是 v9 的实机验收记录。上游 README 中的离线结果属于作者记录，不是本机本次验证。

需要回退识别时，在系统停止后将 `scripts/local_pipeline.py` 中任务一发布器路径改回 `components/cup-perception-v7/publish_dashboard.py`；bootstrap 的依赖路径也可改回旧目录。前端已兼容 v7，结果接口不变。仍须操作员显式启动系统。
