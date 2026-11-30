# 本机 v6 杯沿识别

来源：NKU-ISAN-LAB/ccf-，提交 `5849e1c`。完整来源见 `UPSTREAM.json`，发布方原始说明保存在 `README.upstream.md`。

默认由 `scripts/local_pipeline.py` 启动，使用已有 Gemini 335L 彩色图服务 `http://127.0.0.1:8771`，不重复打开 USB。输出文件 `web/cup-perception-v6-state.json`，总界面展示当前标注、二维候选点和连续帧状态。运行环境沿用本机 NumPy 2.2.6 / OpenCV 4.11，无需新依赖。

相机序列号仅记录来源，不参与拒绝。已按用户此前要求移除上游重新引入的相机身份检查；图像格式和实际视觉判断沿用 v6。

v6 保留原工位配准，增加下部机架平面配准，以及原图中蓝色杯身、白色弧形下沿的识别和细化。返回完整 `registration_diagnostics`、`input_diagnostics` 和 `implementation`，可查看各参考的失败环节与实际执行版本。仍然输出二维像素；未生成三维或机器人抓取命令。

## 开发

```bash
cd /home/kxd/ccf-ws
OPENBLAS_NUM_THREADS=1 .perception-venv/bin/python components/cup-perception-v6/recognize.py \
  components/cup-perception-v6/reference/0001.jpg --output /tmp/cup-v6.jpg
OPENBLAS_NUM_THREADS=1 .perception-venv/bin/python components/cup-perception-v6/verify.py \
  --data datasets/gemini335l/20261008-120100 --output reports/2026-10-08-perception-v6
```

回放输出另存报告目录，不覆盖上游统计。当前运行中的旧 supervisor 无需退出：只替换感知进程，临时 v6 发布器通过 `--parent-pid` 和 `--parent-run-id` 跟随它的生命周期，停止整个系统时自动退出；后续完整启动由新版 supervisor 直接管理 v6。`local_pipeline.sh status` 显示实际 v6 发布进程。历史 v5 包保留用于回溯。

本机回放：49/50，非参考图 42/43；0031 因多个参考给出的杯沿位置不一致而拒绝输出。56 个负例和 2 个身份兼容检查通过，11 项单元检查通过。该数据属于同批开发回放，不能当作独立准确率；上游 50/50 统计保留在包内，本机统计以 `reports/2026-10-08-perception-v6/verification.json` 为准。
