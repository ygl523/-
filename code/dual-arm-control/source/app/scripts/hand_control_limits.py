"""O6 raw position encoding and the standard driver-direct speed mapping."""
NAMES = ('thumb_flex', 'thumb_abd', 'index', 'middle', 'ring', 'pinky')
LABELS = ('拇指屈伸', '拇指侧摆', '食指', '中指', '无名指', '小指')
MIN_RAW = (0, 0, 0, 0, 0, 0)
MAX_RAW = (255, 255, 255, 255, 255, 255)
ACTIVE_READ_INTERVAL_S = .04
IDLE_READ_INTERVAL_S = .1
POSITION_FEEDBACK_MAX_AGE_S = 1.0
GRASP_MIN_RAW = 100
DIRECT_SPEED_DEFAULT = 50
CHANNEL_LIMITS = [
    {'index': i, 'name': name, 'label': LABELS[i], 'min_raw': MIN_RAW[i], 'max_raw': MAX_RAW[i]}
    for i, name in enumerate(NAMES)
]


def direct_speed_raw(percent):
    if type(percent) is not int or not 1 <= percent <= 100:
        raise ValueError('驱动速度必须为 1–100 的整数百分比')
    return round(percent * 255 / 100)


def validate_raw(raw, subject='目标'):
    if (not isinstance(raw, list) or len(raw) != 6
            or any(type(v) is not int or not 0 <= v <= 255 for v in raw)):
        raise ValueError(f'{subject}必须是六个 0–255 整数 raw 值')
    outside = [f'{LABELS[i]} {v}（{MIN_RAW[i]}–{MAX_RAW[i]}）'
               for i, v in enumerate(raw) if not MIN_RAW[i] <= v <= MAX_RAW[i]]
    if outside:
        raise ValueError(f'{subject}超出设备 raw 范围：' + '、'.join(outside))
    return list(raw)
