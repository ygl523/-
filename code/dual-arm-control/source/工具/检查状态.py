from pathlib import Path
import json,time,os
root=Path(__file__).resolve().parents[1]/'app'
for _ in range(60):
    d=json.loads((root/'reports/local-pipeline.json').read_text())
    failed={k:v for k,v in d.get('worker_exit_codes',{}).items() if v is not None}
    if failed:raise SystemExit(f'服务退出: {failed}，请查看 app/reports/local-*.log')
    if d.get('stopped'):raise SystemExit('服务已停止')
    if d.get('ready') and 0<=time.time()-d['updated_unix']<3:
        print(f"启动成功: {d['mode']}，相机 {d.get('cameras_online',0)} 路，关节反馈 {d.get('telemetry_ready')}")
        break
    time.sleep(1)
else:raise SystemExit('服务已启动但未就绪，请检查 app/reports/local-pipeline.json 和设备连接。')
