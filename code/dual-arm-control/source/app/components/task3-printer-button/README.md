# 任务三打印机 / 按钮识别：本机集成

上游为 `NKU-ISAN-LAB/ccf-` 的 `artifacts/task3-label-printer-button-yolo-20261010`，提交 `769fc4b9c448b47a7029d35012f612730270abc5`。本次在干净工作副本执行 `git pull --ff-only` 后部署；原始说明见 [README.upstream.md](README.upstream.md)，来源及识别代码校验值见 [UPSTREAM.json](UPSTREAM.json)。`recognize.py`、配套配置、PT/ONNX 权重均保持上游字节不变。

本机使用上游 `Detector.predict` 完整流程，包含全图检测及预测打印机局部图中的小按钮细化。沿用配套类别阈值 `label_printer=0.475`、`button=0.40`，不重新设阈值。`scripts/task3_perception.py` 只将 `label_printer` 显式映射到系统类别 `printer`，保留原类别、全部候选、置信度、局部识别来源及父打印机置信度。两个按钮仍同属 `button`，功能未由模型识别。

## 发布与任务三消费

`publish_dashboard.py` 复用固定头部 Gemini 335L 的原始 `/rgbd.zip`，不旋转、不镜像、不重复打开相机。原子发布 `web/task3-perception-state.json`，检测框、标注图、帧号、相机序列号、时间、运行批次和三维观测来自同一 RGB-D 帧。右侧按钮用粉色框标出，位置按未镜像原图中心 u 排序；须有唯一打印机及其框内恰好两个左右可区分的按钮。

打印机与左右按钮分别累积三帧稳定观测；左右按钮不会共用历史。三维使用现有相机内参、RGB-D 配准与 `deploy/handeye-gemini335l-result.json` 外参，要求至少10个有效深度点。框内主深度簇中位点是实测观测，不是物理按钮接触中心；按压与夹取 TCP、参考位和微调仍由任务三配置。漏检、歧义、遮挡、过期、缺深度或标定不符时，不编造目标。

任务三管理器读取该文件，封口杯继续读取独立的任务二感知状态。页面显示模型版本、阈值、右侧目标和深度稳定状态。现有 B 方案规划及参考状态 fallback 保留，识别发布器不发送机器人指令，输出 `robot_motion_ready=false`。

## 生命周期和运行环境

完整系统及仅观测模式会自动启动该发布器；模拟模式不启动模型。进程绑定系统监督器 PID 与运行批次，在父进程退出或批次变化时停止，并清空可用识别状态。当前已运行的系统可添加同样带父进程参数的发布器，无需重启硬件服务。日志为 `reports/local-task3-perception.log`，`scripts/local_status.py` 报告有效识别进程。

使用现有 `.perception-venv` CPU 环境，未重装依赖。上游 `requirements.txt` 保留其训练/验证环境记录；本机实际依赖版本记录在 `reports/2026-10-10-task3-perception/runtime-versions.json`，模型已通过加载、权重绑定校验及真实相机推理。

上游已记录笔记本区域被误报为打印机和截断视角漏检的情况，详见原始说明。现场验证不能用上游训练图回放成绩替代。本次真实画面识别到打印机及两个按钮，右侧按钮有效深度与三帧稳定观测通过任务三消费契约；没有运行按压、取标或贴签。检查证据见 `reports/2026-10-10-task3-perception/`。
