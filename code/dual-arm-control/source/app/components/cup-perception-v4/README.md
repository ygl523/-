# 杯子定位 v4：以用户红框为目标

本机：`/home/vnv/cup-perception-v4-20260929`。
虚拟机：`/home/user/cup-perception-v4-20260929-0VqDkF`。

## 本次纠正

用户已明确确认红框位置为杯子。原图为 640×480，截图显示图像左上角约在
`(52,96)`、100% 缩放；红框对应原图约 `(148,285)–(207,310)`。
目标仅为杯筒下方露出的最底部杯子区域，**不包含上方印花区域和支架**。
参考图片使用用户圈选的原始 `camera-8771.jpg`，不是带红色笔迹的截图。

新标注绑定相机 `CP2L863000KV`、参考原图 SHA256、用户确认的区域及证据。
v2 的错误参考没有恢复；v3 的拒绝历史没有改写。

## 算法与边界

- 先用固定安装座及工位框架的特征估计小幅位置/尺度变化，不依赖杯筒内
  会变化的杯子堆叠纹理；该步骤只确定搜索区域，不证明有杯子。
- 在用户确认的小区域中进行独立模板匹配、边缘匹配和可见底边检查。
- 验证不通过就输出未检出，不回退到杯筒框或旧的印花区域。
- 支持三帧稳定性检查、序列号/尺寸/帧新鲜度检查。
- 画面只绘制杯子框，避免把大范围上下文框误认为杯子。

这是特定场景下的参考外观定位改进，不是新训练的通用 YOLO 模型。
合成移动/缩放/光照测试不能替代真实换视角、遮挡、取杯全过程验证。
一次红框确认能确定目标身份和参考区域，不能验证毫米级精度或抓取成功率。

## 输出

| 字段 | 含义 |
|---|---|
| `cup_bbox_xyxy_px` | 原始彩色图中的杯子目标区域 |
| `visible_cup_center_uv` | 该可见区域的中心，不是完整杯子的三维中心 |
| `visible_lower_rim_uv` | 参考图上约 `(176,302)` 的可见底边候选点，人工近似定位 |
| `candidate_valid_2d` / `stable_2d` | 单帧验证 / 三个新帧稳定 |
| `camera_surface_xyz_m` / `robot_surface_xyz_m` | 现有未配准深度条件下为 null |
| `grasp_pose` / `robot_motion_ready` | null / false，不可直接用于控制 |

`annotation_uncertainty_px=5` 只是未测量的粗略标注不确定度提示，不是误差保证。
外观相似度也不是杯子识别准确率。三维坐标缺失原因按帧记录，不填假值。

## 运行

在虚拟机执行，输出目录需要是新目录：

```bash
cd /home/user/cup-perception-v4-20260929-0VqDkF
bash run.sh --frames 5 --output "$PWD/checks/my-test-01"
```

每秒一次，有限帧数后自动退出。原图、标记图、深度、内参及结果保存在输出
目录内。直接读取现有 HTTP 相机服务，不打开新相机连接，不访问 CAN。

`checks/live-20/summary.json` 为新采集画面的验证记录。
`verify.py` 会保存单元测试报告，覆盖：目标正样本、原图真实新帧、合成位移/
缩放/亮度、杯子移除而保留支架和印花、底边遮挡、印花区域替代杯子、纯蓝块、
另外两台相机、错误身份/尺寸、未配准深度以及重复/过期帧。

## 部署边界

2026-09-29 经用户授权，已切换现有观测台的识别模块。刷新现有观测台即可
显示 v4；无需新建 SSH 隧道。页面不再显示旧 YOLO 粗框。

原工程仅改 `web/perception.js` 和 `web/index.html` 的识别文字/脚本版本号，
新增 `web/cup-perception-v4-state.json`（原子更新的识别结果，只有一份，不累积）。
原有相机、模型、控制、依赖及部署配置均未更改，没有重启原服务或操作机器人。
前后文件摘要记录于本机 `integration/before.json`、`after.json`、`preservation.json`。
21 项 Python 检查、9 项浏览器模块检查通过，真实页面已验证候选点显示。

识别进程独立运行于 tmux 会话 `ccf-cup-v4`。只读现有 RGB-D HTTP 数据，
每秒更新一次，使用前一个识别组件的独立 Python 环境，不安装新依赖。
页面按源时间戳、VM HTTP Date、帧编号判断过期；不能仅依据状态文件里保存的
`age_s` 判断新鲜度。停止或断连后页面清除旧坐标。静态文件路径的设计使此次
切换不需要重启会同时管理相机的观测台进程。

旧 `/api/perception` 是启动时禁用的旧后端，仍返回禁用状态；**新版页面读取
`/cup-perception-v4-state.json`**，不再调用旧接口。这是有意保留旧服务状态。

## 识别服务重启与回滚

没有改动开机自启配置。虚拟机重启后，待原相机服务启动，再单独启动识别：

```bash
tmux new-session -d -s ccf-cup-v4 -c /home/user/cup-perception-v4-20260929-0VqDkF \
  'exec bash /home/user/cup-perception-v4-20260929-0VqDkF/start_dashboard_recognition.sh >> /home/user/cup-perception-v4-20260929-0VqDkF/dashboard-publisher.log 2>&1'
```

现有会话或识别锁会阻止重复启动。不要为重启识别而停止 `ccf-camera` 或控制会话。

旧页面文件备份：
`integration/backups/before-v4-1pox4177/`（位于虚拟机 v4 目录内）。

如需回滚，仅停止本识别会话，并恢复两个文件：

```bash
tmux send-keys -t ccf-cup-v4 C-c
PYTHONDONTWRITEBYTECODE=1 python3 \
  /home/user/cup-perception-v4-20260929-0VqDkF/integration/deploy_ui.py \
  --rollback /home/user/cup-perception-v4-20260929-0VqDkF/integration/backups/before-v4-1pox4177
```

回滚脚本校验当前文件哈希；若另一位调试者修改过文件则拒绝覆盖。历史识别
版本和本次新增识别目录仍保留，回滚不删除它们。

## 静止画面偶发识别问题修复（2026-09-29）

症状已在线复现：最初 25 次检查只有 1 次检出，其余因杯筒几何匹配不足而
没有进入杯子验证。杯筒内的堆叠纹理变化使原参考的稀疏特征不稳定。

修复只修改 `locate.py` 和 `reference/annotation.json`：独立定义辅助定位
区域 `registration_polygon`，覆盖下部安装座和工位框架，排除大部分可变
杯子堆叠。区域和特征只负责配准，不把工位或支架当成杯子。
杯子区域、用户确认记录、外观/边缘/底边阈值、缺失/遮挡拒绝规则均未降低。

验证记录：

- 同一批 30 张现场图：旧逻辑 0/30 通过，新逻辑 30/30 通过。
- 上线后另一批 60 个不同的新帧：60/60 检出、60/60 稳定、60/60 新鲜。
- 26 项测试通过，新增上部堆叠纹理变化、实际失败图、实际图杯子消失、
  辅助定位区域消失、连续正样本后杯子消失的回归测试。
- 这些数字仅描述本次固定视角测试，不是通用识别准确率或毫米级精度。

仅重启识别进程；相机、观测台和控制进程没有重启。原算法及标注备份位于
虚拟机 `integration/stability-Exii5Y/backup/`，对应哈希见同目录 `manifest.json`。
原始对照及在线记录见本机 `/home/vnv/cup-stability-audit-Exii5Y/`。
文件核对发现其他调试过程同时修改了手部页面的三个文件；本次未写入、覆盖
或回滚那些文件，核对结果原样保留在 `preservation.json`。
