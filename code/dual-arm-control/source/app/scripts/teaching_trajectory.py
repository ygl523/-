"""Bounded continuous 14-axis replay. Pure planning: never accesses CAN."""
import math
import numpy as np
from scipy.interpolate import PchipInterpolator, CubicHermiteSpline

NAMES = tuple(f'arm_{side}_{letter}{i}_Joint' for side, letter in [('left', 'L'), ('right', 'R')] for i in range(1, 8))
MARGIN = math.radians(.2)
MAX_FRAMES = 90000  # 30 minutes at 50 Hz
FEEDBACK_ACCELERATION_FRACTION = .5  # Leave room for feedback-driven rate changes.


def number(value, low, high, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}应为{low}–{high}的有限数值')
    return value


def validate_points(points):
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_FRAMES:
        raise ValueError('轨迹需要2–90000帧')
    previous = -1.
    for point in points:
        if not isinstance(point, dict) or set(point) != {'t', 'q'}:
            raise ValueError('轨迹帧字段无效')
        t = number(point['t'], 0, 7200, '帧时间')
        if t <= previous:
            raise ValueError('帧时间必须严格递增')
        previous = t
        q = point['q']
        if not isinstance(q, list) or len(q) != 14:
            raise ValueError('轨迹需要完整双臂14轴')
        for value in q:
            number(value, -100, 100, '电机弧度')
    return points


def reconstruct_points(frames):
    """Interpolate native measurements, rather than repeating 10 Hz feedback
    as a staircase at 50 Hz. Preserve all raw frames in the recording; selected
    hand/seam endpoints are exact historical-frame anchors for each chunk.
    """
    if len(frames)==2:
        # A cut seam is a direct resting connection between its two anchors.
        return [{'t':f['t'],'q':[f['joints'][n]['position'] for n in NAMES]} for f in frames]
    # Polling can catch up after a delayed request: a 40 ms interval may be
    # followed by a 1 ms interval. Re-fitting PCHIP on those observation times
    # produces artificial derivative jumps on the tiny intervals, even though
    # the native feedback is smooth. Fit measurements once, then evaluate on a
    # uniform shared grid for the controller's bounded Hermite reconstruction.
    start,end=frames[0]['t'],frames[-1]['t']
    count=min(MAX_FRAMES,max(2,math.ceil((end-start)/.02)+1))
    t=np.linspace(start,end,count)
    q=np.empty((count,14))
    for j,name in enumerate(NAMES):
        knots=[float(t[0])];values=[frames[0]['joints'][name]['position']]
        last_stamp=None
        for frame in frames:
            sample=frame['joints'][name]
            stamp=sample.get('position_timestamp_unix',sample.get('timestamp_unix'))
            if stamp==last_stamp:continue
            last_stamp=stamp
            measured_t=frame['t']+(stamp-frame['observed_at_unix'])
            if knots[-1]+1e-6 < measured_t < t[-1]-1e-6:
                knots.append(measured_t);values.append(sample['position'])
        knots.append(float(t[-1]));values.append(frames[-1]['joints'][name]['position'])
        slopes=PchipInterpolator(knots,values).derivative()(knots)
        # Rest over the native endpoint intervals, rather than forcing an
        # abrupt stop/start over only the first/last resampled 20 ms interval.
        slopes[[0,-1]]=0.
        q[:,j]=CubicHermiteSpline(knots,values,slopes)(t)
        # Avoid roundoff at explicit action/bridge anchors.
        q[0,j]=values[0];q[-1,j]=values[-1]
    return [{'t':float(stamp),'q':row.tolist()} for stamp,row in zip(t,q)]


class ReplayCurve:
    """Shape-preserving C1 curve, resting endpoints and analytic time scaling.

    No spline overshoot: joint values stay in the convex interval between
    samples. A common time stretch preserves left/right coordination and
    satisfies every joint's speed and acceleration bounds over every segment.
    """
    def __init__(self, points, limits, settings, rate=1., acceleration_fraction=1.):
        validate_points(points)
        number(rate, .1, 2, '回放倍率')
        number(acceleration_fraction,.1,1.,'轨迹加速度预算')
        t = np.array([p['t'] for p in points], dtype=float)
        t -= t[0]
        original = np.array([p['q'] for p in points], dtype=float)
        lower = np.array([limits[n][0]+MARGIN for n in NAMES])
        upper = np.array([limits[n][1]-MARGIN for n in NAMES])
        if np.any(lower >= upper):
            raise ValueError('关节限位内侧余量无效')
        q = np.clip(original, lower, upper)
        self.clipped_values = int(np.count_nonzero(original != q))
        self.clipped_joints = [n for i,n in enumerate(NAMES) if np.any(original[:,i] != q[:,i])]
        slopes = PchipInterpolator(t, q, axis=0).derivative()(t)
        slopes[[0,-1]] = 0.
        curve = CubicHermiteSpline(t, q, slopes, axis=0)
        # Polynomial c0*x^3+c1*x^2+c2*x+c3; extrema are analytic.
        a,b,c,_ = curve.c
        h = np.diff(t)[:,None]
        endpoint_v = 3*a*h*h+2*b*h+c
        with np.errstate(divide='ignore', invalid='ignore'):
            vertex = np.where(a != 0, -b/(3*a), 0.)
        vertex = np.clip(vertex, 0, h)
        peak_v = np.maximum.reduce([np.abs(c), np.abs(endpoint_v), np.abs(3*a*vertex*vertex+2*b*vertex+c)]).max(axis=0)
        peak_a = np.maximum(np.abs(2*b), np.abs(6*a*h+2*b)).max(axis=0)
        vmax = np.array([settings[n]['speed_rad_s'] for n in NAMES])
        amax = np.array([settings[n]['acceleration_rad_s2'] for n in NAMES])*acceleration_fraction
        self.stretch = max(1/rate, float(np.max(peak_v/vmax))*1.02, float(np.sqrt(np.max(peak_a/amax)))*1.02)
        self.duration = float(t[-1]*self.stretch)
        self.source_duration = float(t[-1])
        self.acceleration_fraction=acceleration_fraction
        self.peak_velocity = dict(zip(NAMES, (peak_v/self.stretch).tolist()))
        self.peak_acceleration = dict(zip(NAMES, (peak_a/self.stretch**2).tolist()))
        self.curve = curve
        self.starts = dict(zip(NAMES, q[0].tolist()))
        self.targets = dict(zip(NAMES, q[-1].tolist()))

    def at(self, elapsed):
        t = min(self.source_duration, max(0., elapsed/self.stretch))
        position = self.curve(t).tolist()
        velocity = (self.curve(t, 1)/self.stretch).tolist()
        return dict(zip(NAMES, position)), dict(zip(NAMES, velocity))

    def summary(self):
        return {'duration_s': self.duration, 'source_duration_s': self.source_duration,
                'time_stretch': self.stretch, 'acceleration_fraction':self.acceleration_fraction,
                'clipped_values': self.clipped_values,
                'clipped_joints': self.clipped_joints, 'limit_margin_deg': math.degrees(MARGIN)}
