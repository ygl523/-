"""Original-image target selection shared by task-three perception and planning."""
import numpy as np


def select_button(snapshot):
    if not snapshot.get('available'):raise ValueError('打印机 / 按钮模型尚未接入或观测不可用')
    if snapshot.get('mirrored') is not False:raise ValueError('任务三需要未镜像原图')
    detections=(snapshot.get('result') or {}).get('detections',[])
    def box(d):
        try:b=np.asarray(d.get('bbox_xyxy_px'),dtype=float)
        except (TypeError,ValueError):raise ValueError('无效检测框')
        if b.shape != (4,) or not np.isfinite(b).all():raise ValueError('无效检测框')
        if b[2] <= b[0] or b[3] <= b[1]:raise ValueError('无效检测框')
        return b
    printers=[d for d in detections if d.get('label') == 'printer']
    if len(printers) != 1:raise ValueError('等待唯一打印机')
    x1,y1,x2,y2=box(printers[0]);buttons=[]
    for d in detections:
        if d.get('label') != 'button':continue
        b=box(d);u,v=(b[:2]+b[2:])/2
        if x1 <= u <= x2 and y1 <= v <= y2:buttons.append(d)
    if len(buttons) != 2:raise ValueError('等待同一打印机上的两个按钮')
    buttons.sort(key=lambda d:(box(d)[0]+box(d)[2])/2)
    if box(buttons[0])[2] >= box(buttons[1])[0]:raise ValueError('两个按钮左右关系不明确')
    return buttons[1]


