# 迁移 SOP

适用场景：将工程迁移到新电脑，或同时更换新设备（机械臂、灵巧手、相机）。

**所有命令均在工程根目录下执行，即 `可视化界面V1/可视化界面/` 所在目录，除非另有说明。**

## 前提

新电脑满足以下条件：
- Ubuntu 24.04 x86\_64
- 有 sudo 权限
- 可访问互联网（`安装.sh` 需要 apt 安装系统包）

---

## 第一步：在旧电脑停止服务并清理工程

```bash
# 在旧电脑的工程目录下执行
bash 停止.sh --all

# 删除虚拟环境（不能跨机器复用，新机重建）
rm -rf app/.venv app/.venv.bak app/.perception-venv app/.perception-venv.bak
rm -f app/.installed-python-root
```

清理后工程约 1.6 GB。

---

## 第二步：将工程拷贝到新电脑

**以下命令在旧电脑上、`可视化界面V1/` 的上级目录执行。**

```bash
# 通过网络（推荐）
rsync -av --progress 可视化界面V1/ 新电脑用户名@新电脑IP:/目标路径/可视化界面V1/

# 或打包后 U 盘拷贝
tar -czf 可视化界面V1.tar.gz 可视化界面V1/
# 新电脑解压
tar -xzf 可视化界面V1.tar.gz
```

拷贝完成后，在新电脑进入工程目录：

```bash
cd /目标路径/可视化界面V1/可视化界面
```

**后续所有命令均在此目录下执行。**

---

## 第三步：安装依赖

```bash
bash 安装.sh
```

需要 sudo 权限；全程离线安装 Python 依赖，系统包需联网。约 5–10 分钟。

末尾出现 `"passed": true` 且显示 `安装完成` 即可。

---

## 第四步：查看并更新新设备身份

### 4.1 查看当前已保存的设备配置

```bash
python3 工具/配置设备.py
```

本机当前值供参考：

| 设备 | 序列号 | 固件 |
|---|---|---|
| 右手 | `LHO6-04-077-R-Z-1-D` | `3.0.2` |
| 左手 | `LHO6-04.1-281-L-Z-1-E` | `3.1.1` |
| 主相机 | `CP2L8630008L` | — |
| 相机 A | `AY6M86300B4` | — |
| 相机 B | `AY6M863006F` | — |

**设备不变则跳过 4.2 和 4.3，直接到第五步。**

### 4.2 从探测报告读取新设备身份

连接新设备后，先尝试启动一次（即使报错），系统会自动生成探测报告，然后运行：

```bash
python3 -I - <<'PY'
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path('app/scripts').resolve()))
from joint_telemetry import decode_serial
from probe_can_readonly import parse_response

path = Path('app/reports/local-device-discovery.json')
if not path.exists():
    raise SystemExit('尚无探测报告，请先连接设备并执行 bash 启动.sh hardware')
report = json.loads(path.read_text())
print('报告时间：', report.get('started_at'))
for entry in (report.get('attempts') or [[]])[-1]:
    for query in entry['queries']:
        if query['id'] not in (39, 40) or not query['responses']:
            continue
        side = '左手' if query['id'] == 40 else '右手'
        if query['request'] == 'c0':
            print(entry['channel'], side, '序列号：', decode_serial(query))
        elif query['request'] == 'c2':
            for response in query['responses']:
                value = parse_response(query['id'], bytes.fromhex(query['request']),
                                       bytes.fromhex(response['data']))
                if value and value['kind'] == 'hand_firmware':
                    print(entry['channel'], side, '固件：', '.'.join(map(str, value['version'])))
PY
```

相机序列号从设备铭牌读取，或查看 `app/reports/local-device-discovery.json`。

### 4.3 写入新设备配置

需要先执行 `bash 停止.sh --all`，再运行配置命令。**更新同一只手时序列号和固件必须同时提供。**

```bash
# 换了左手（将占位符替换为实际值，A.B.C 例如 3.1.1）
python3 工具/配置设备.py --left-serial '新左手序列号' --left-firmware A.B.C

# 换了右手
python3 工具/配置设备.py --right-serial '新右手序列号' --right-firmware A.B.C

# 换了相机（三个必须同时填，顺序：主相机 → A → B）
python3 工具/配置设备.py --cameras '主相机序列号' '相机A序列号' '相机B序列号'
```

写入后确认：

```bash
python3 工具/配置设备.py
```

---

## 第五步：离线检查

```bash
bash 工具/检查.sh --offline
```

末尾出现 `"passed": true` 再进行下一步，不要跳过。

---

## 第六步：启动验证

```bash
bash 启动.sh hardware
```

应看到 `启动成功: hardware`，在浏览器（http://127.0.0.1:8765/）确认：

- 双臂 14 轴反馈持续刷新，无故障
- 三路相机画面正常
- 超软限位的关节界面标红（属于提示，不影响服务运行）

启动失败时查看日志：

```bash
tail -n 50 app/reports/local-supervisor.log
tail -n 50 app/reports/local-arm.log
```

---

## 注意事项

| 事项 | 说明 |
|---|---|
| 虚拟环境不可复用 | 迁移前必须删除 `.venv` / `.perception-venv`，新机重装，不能只改 `.installed-python-root` |
| CAN 通道编号 | can0–can3 每次启动自动识别，不需要手改配置 |
| 示教任务 | `app/deploy/continuous-teaching/` 随工程迁移，但须在新机重新核对姿态后再执行 |
| 换整台机器人 | 需重新核对关节方向、限位、安全位，并重新完成手眼标定 |
| 图形化编程项目 | 保存在浏览器本地，迁移前在旧机「更多 → 导出项目」备份，新机手动导入 |
| 配置保存密码 | 在「⚙ 设置」页保存参数时需要密码 `you` |
