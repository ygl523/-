# 2026-10-08 杯筒出口识别包

## 本机集成（2026-10-08）

当前运行位置为 `/home/kxd/ccf-ws/components/cup-perception-v5`，已接入 `scripts/local_pipeline.py`，通过现有 Gemini 335L 的 `8771` 彩色图服务持续识别，结果发布到 `web/cup-perception-v5-state.json`，总界面自动展示标注与候选像素点。无需安装上传环境的新版本依赖；已在本机 numpy 2.2.6 / OpenCV 4.11 验证运行。

**相机序列号仅记录来源，不参与识别拒绝或授权。** 按用户此前要求，已移除上游 `Detector.predict` 的身份检查；下面原始说明中要求相机身份匹配的部分不适用于本机版本。匹配是否成立仍由图像、工位和杯子下沿判断。

识别进程由完整 pipeline 管理，使用 `bash scripts/local_pipeline.sh start` 启动。手动开发运行：`../../.perception-venv/bin/python publish_dashboard.py --base-url http://127.0.0.1:8771`。它只复用当前图像服务，保持上游的二维输出，不触发机械臂与灵巧手动作。

上游来源：`https://github.com/NKU-ISAN-LAB/ccf-`，提交 `a3b0d35e1a959ab0de893da4ec1f311b15c69378`。原始依赖声明保留在 `requirements.upstream.txt`，来源记录在 `UPSTREAM.json`。本机回放报告输出到 `reports/2026-10-08-perception-v5/`，不覆盖上游发布的统计文件。


这是 CPU 参考图匹配算法，不是 YOLO 训练权重。没有 `.pt` 或 `.onnx`
新权重；实际运行需要 `recognize.py` 和 `reference/` 中的图片及清单。

只寻找杯筒出口下方的蓝色杯子下部及其可见下沿。不将杯筒、印刷区、
支架或桌面杯子当作目标。新数据相机序列号是 `CP2L863000RG`，
640×480。其他机位是否适用由视觉匹配决定，不核验序列号。

## 运行

在本目录下执行（验证环境为 Python 3.12）：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python recognize.py reference/0001.jpg \
  --camera-serial CP2L863000RG --output preview.jpg
.venv/bin/python -m unittest test_boundaries -v
```

其他画面同样通过位置参数输入，`--camera-serial` 可省略，仅记录实际来源。
返回 JSON 中 `candidate_valid_2d` 为是否检出，`visible_lower_rim_uv`
为大约 5 像素标注不确定度的可见下沿候选像素点，不是杯底三维中心。

单图调用不会宣称连续帧稳定：`stable_2d` 为 false。序列消费者需调用
`StabilityGate.update(result, frame_id, observed_time)`：3 个递增新帧、
间隔不超过 2 秒、位置偏差不超过 2 像素才稳定。重复、无效或间断帧
会清空历史。消费者仍须核对源图像新鲜度，不能重新发布旧点。

## 数据与验证

原始数据名：`CCF数据集-20261008-120100`。共 50 组彩色图、深度及元数据，
2026-10-08 12:05:28–12:06:53 采集。原数据无目标框；7 张参考图的框由
助手逐图视觉检查标注，沿用用户之前红框指定的语义。新坐标不是用户
再次审核的标注。图片 SHA-256 写入 `reference/manifest.json`。

参考帧：0001、0033、0034、0040、0041、0043、0046。

以下为上游发布时的原始统计。本机 OpenCV 4.11 回放检出 46/50、非参考画面 39/43，拒绝 0032、0038、0045、0049；53/53 个负例检查和 2/2 个身份信息兼容检查通过。运行依赖版本与上游不同，参考资料与匹配阈值保持原实现。

| 项目 | 上游开发回放结果 |
|---|---:|
| 旧版视觉算法 | 0/50 |
| 新版全部画面 | 45/50 |
| 新版非参考画面 | 38/43 |
| 前 30 张固定视角 | 30/30 |
| 固定序列稳定输出（扣除前两帧） | 28/28 |
| 负例与输入检查 | 54/54 |
| 连续帧边界单元测试 | 4/4 |

尚未通过 0032、0038、0045、0047、0049，输出无候选点。
不能把这些数字称为泛化准确率：参考帧在开发过程中选择，前 30 张高度
相似，整批不是独立测试集。45 个移除杯子的负例是基于已检查检出框的
合成遮挡；其余检查覆盖格式、空白、噪声、倒置和其他视角。上游错误相机
检查已改为本机身份信息兼容检查。
没有真实空杯筒、机械手遮挡或不同杯型的充分验证。

没有上传完整原始数据集。持有原始数据时可复现：

```bash
OPENBLAS_NUM_THREADS=1 .venv/bin/python verify.py --data /path/to/CCF数据集-20261008-120100
# 只有需要从原数据重建参考副本时执行：
.venv/bin/python prepare.py --data /path/to/CCF数据集-20261008-120100
```

`verify.py` 默认重新生成本目录的回放报告及 `previews/`；传入 `--output /path/to/report` 可单独保存，不覆盖上游报告。不修改原始数据。

## 方法与边界

机架双向特征匹配、RANSAC 单应配准与几何/外观检查后，独立搜索杯子
局部平移、旋转和缩放。杯子灰度相关系数至少 0.82，整体边缘和下沿
边缘相关系数分别至少 0.65。多个参考给出互相矛盾的位置时拒绝输出。
没有“找不到就用固定坐标”的分支。

原始深度标记为 `depth_aligned_to_color=false`，没有可靠的机器人外参。
所有三维及抓取输出为 null，`robot_motion_ready=false`，不调用硬件。
本机已用 v5 替换原 v4 常驻发布器；旧组件保留用于历史回溯，当前运行入口为本机 pipeline。

## 文件

- `recognize.py`：识别与连续帧判定；`reference/`：运行参考资料。
- `reference_specs.json`：框、锚点与标注来源。
- `verification.json` / `replay.json`：统计与逐帧诊断。
- `baseline.json`：旧版回放；`negative-checks.json`：负例记录。
- `review-crops-0.jpg` / `review-crops-1.jpg`：全部画面的检测局部汇总。
- `test_assets/`：两张其他相机视角的负例；`test_boundaries.py`：状态测试。

本包不授予来源数据任何额外许可；使用参考图片时应遵守原数据和赛事的授权要求。
