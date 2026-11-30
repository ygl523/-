"""Feedback-governed common joint progress; no motor gains or CAN changes."""
from collections import deque
import math
from feedback_clock import sample_age


def blend(t):
    return 10*t**3 - 15*t**4 + 6*t**5


def inverse_blend(progress):
    lo, hi = 0., 1.
    for _ in range(45):
        middle = (lo+hi)/2
        if blend(middle) < progress:
            lo = middle
        else:
            hi = middle
    return (lo+hi)/2


class JointSynchronizer:
    # A deadband avoids slowing for quantisation and normal small tracking error.
    SOFT_ERROR = math.radians(1.)
    PAUSE_ERROR = math.radians(3.)
    MAX_STEP_S = .05

    def __init__(self, starts, targets, settings, duration, monotonic, wall):
        self.starts, self.targets, self.duration = starts, targets, duration
        self.deltas = {n: target-starts[n] for n, target in targets.items()}
        moving = {n: abs(delta) for n, delta in self.deltas.items() if abs(delta) > 1e-12}
        self.speed_limit = min((settings[n]['speed_rad_s']/d for n, d in moving.items()), default=math.inf)
        self.acceleration_limit = min((settings[n]['acceleration_rad_s2']/d for n, d in moving.items()), default=math.inf)
        self.last_tick, self.began = monotonic, monotonic
        self.virtual_elapsed = self.progress = self.velocity = 0.
        self.history = deque([(monotonic, 0.)])
        self.limited_time = self.max_error = 0.
        self.status = {'rate': 1., 'progress': 0., 'limiting_joint': None,
                       'max_tracking_error_deg': 0., 'limited_time_s': 0.}

    def reference_at(self, stamp):
        previous_time, previous = self.history[0]
        if stamp <= previous_time:
            return previous
        for current_time, current in self.history:
            if stamp <= current_time:
                span = current_time-previous_time
                return previous+(current-previous)*(stamp-previous_time)/span if span > 0 else current
            previous_time, previous = current_time, current
        # A target stays constant between control ticks; don't extrapolate a
        # future command into an already received measurement.
        return previous

    def advance(self, monotonic, wall, samples):
        dt = min(self.MAX_STEP_S, max(0., monotonic-self.last_tick))
        self.last_tick = monotonic
        errors, observed = {}, {}
        for name, delta in self.deltas.items():
            sample = samples[name]
            stamp = monotonic-sample_age(sample, wall=wall, mono=monotonic)
            expected = self.starts[name]+delta*self.reference_at(stamp)
            error = abs(expected-sample['position'])
            if abs(delta) > 1e-12:
                errors[name] = error
            observed[name] = {'position': sample['position'], 'timestamp_unix': sample['timestamp_unix'],
                              'reference_at_sample': expected}
        worst = max(errors, key=errors.get) if errors else None
        error = errors.get(worst, 0.)
        rate = max(0., min(1., (self.PAUSE_ERROR-error)/(self.PAUSE_ERROR-self.SOFT_ERROR)))
        self.max_error = max(self.max_error, error)
        if dt > 0:
            candidate_time = min(self.duration, self.virtual_elapsed+dt*rate)
            desired = blend(candidate_time/self.duration)
            if math.isfinite(self.acceleration_limit):
                # Bound finite command differences as well as the nominal
                # polynomial. Governor engagement/release cannot cause a
                # catch-up jump or violate any axis's selected speed/accel.
                acceleration = self.acceleration_limit
                lower = max(0., self.velocity-acceleration*dt)
                upper = min(self.speed_limit, self.velocity+acceleration*dt)
                requested = max(0., (desired-self.progress)/dt)
                velocity = min(upper, max(lower, requested))
                # Keep sufficient distance to decelerate at the endpoint.
                remaining = max(0., 1.-self.progress)
                stopping = math.sqrt((acceleration*dt)**2+2*acceleration*remaining)-acceleration*dt
                velocity = min(velocity, max(0., stopping))
                progress = min(1., self.progress+velocity*dt)
                if abs(progress-desired) < 1e-12:
                    progress, self.virtual_elapsed = desired, candidate_time
                else:
                    self.virtual_elapsed = inverse_blend(progress)*self.duration
                self.progress, self.velocity = progress, velocity
            else:
                self.progress, self.virtual_elapsed = desired, candidate_time
            if rate < 1.-1e-9:
                self.limited_time += dt
        self.history.append((monotonic, self.progress))
        # More than the engine's allowed feedback age, with one older anchor
        # retained for interpolation. Memory stays bounded during long holds.
        while len(self.history) > 2 and self.history[1][0] < monotonic-1.:
            self.history.popleft()
        self.status = {'rate': rate, 'progress': self.progress,
                       'limiting_joint': worst if rate < 1. else None,
                       'max_tracking_error_deg': math.degrees(error),
                       'peak_tracking_error_deg': math.degrees(self.max_error),
                       'limited_time_s': self.limited_time,
                       'elapsed_s': monotonic-self.began,
                       'remaining_nominal_s': max(0., self.duration-self.virtual_elapsed)}
        positions = {n: self.targets[n] if self.progress >= 1. else self.starts[n]+d*self.progress
                     for n, d in self.deltas.items()}
        velocities = {n: d*self.velocity for n, d in self.deltas.items()}
        for name, value in positions.items():
            observed[name]['target'] = value
        return positions, velocities, observed


class ReplaySynchronizer:
    """One feedback-governed clock for an arbitrary, bounded 14-axis curve.

    Never skips ahead to recover wall time. Command-history timestamps remove
    feedback-reporting delay from the tracking error. A shared rate with a
    bounded derivative preserves the path and the hardware acceleration budget.
    """
    SOFT_ERROR=math.radians(.5)
    WAIT_ERROR=math.radians(1.5)
    HARD_ERROR=math.radians(3.)
    LEAD_BUDGET=math.radians(2.5)
    STALL_TIMEOUT_S=30.

    def __init__(self,curve,settings,monotonic,wall):
        self.curve=curve
        self.virtual_elapsed=0.;self.rate=0.
        self.feedback_waiting=False
        self.last_tick=self.began=self.last_advance=monotonic
        self.limited_time=self.max_error=0.
        self.history=deque([(monotonic,dict(curve.starts))])
        self.positions=dict(curve.starts)
        self.rate_acceleration=min([10.]+[
            (settings[n]['acceleration_rad_s2']-curve.peak_acceleration[n])/v
            for n,v in curve.peak_velocity.items() if v>1e-12])
        if self.rate_acceleration<=0:raise ValueError('反馈回放缺少加速度调整余量')
        self.status={'mode':'continuous_feedback','rate':0.,'progress':0.,'waiting':False,
                     'virtual_elapsed_s':0.,'remaining_nominal_s':curve.duration,
                     'max_tracking_error_deg':0.,'limiting_joint':None,'limited_time_s':0.}

    def reference_at(self,stamp,name):
        previous_time,previous=self.history[0]
        if stamp<=previous_time:return previous[name]
        for current_time,current in self.history:
            if stamp<=current_time:
                span=current_time-previous_time
                return previous[name]+(current[name]-previous[name])*(stamp-previous_time)/span if span>0 else current[name]
            previous_time,previous=current_time,current
        return previous[name]

    def advance(self,monotonic,wall,samples):
        dt=max(0.,monotonic-self.last_tick);self.last_tick=monotonic
        errors={};observed={}
        for n in self.positions:
            sample=samples[n];stamp=sample.get('position_timestamp_unix',sample['timestamp_unix'])
            age=sample_age(sample, wall=wall, mono=monotonic)
            if not 0<=age<=.5:raise ValueError(n+'连续回放位置反馈过期，已保持')
            expected=self.reference_at(monotonic-age,n)
            error=abs(sample['position']-expected);errors[n]=error
            observed[n]={'position':sample['position'],'position_timestamp_unix':stamp,
                         'reference_at_sample':expected,'tracking_error_deg':math.degrees(error)}
        worst=max(errors,key=errors.get);error=errors[worst]
        self.max_error=max(self.max_error,error)
        if error>self.HARD_ERROR:
            raise ValueError(f'{worst}连续回放跟踪误差超过3°（实测{math.degrees(error):.2f}°）')
        # Hysteresis avoids infinitesimal creeping at the zero-rate boundary
        # and flickering between wait/run under encoder quantisation.
        if error>=self.WAIT_ERROR-math.radians(.02):self.feedback_waiting=True
        elif error<=self.WAIT_ERROR-math.radians(.25):self.feedback_waiting=False
        desired=0. if self.feedback_waiting else max(0.,min(1.,(self.WAIT_ERROR-error)/(self.WAIT_ERROR-self.SOFT_ERROR)))
        limiting=worst if desired<1. else None
        # Reserve enough path distance to brake the common clock even when a
        # motor stops following. Include the next tick's trapezoidal advance
        # in the braking budget; all axes share the most conservative result.
        a=self.rate_acceleration
        for n,v in self.curve.peak_velocity.items():
            if v<=1e-12:continue
            remaining=max(0.,self.LEAD_BUDGET-abs(self.positions[n]-samples[n]['position']))/v
            discriminant=(a*dt)**2-4*(a*dt*self.rate-2*a*remaining)
            cap=max(0.,(-a*dt+math.sqrt(max(0.,discriminant)))/2)
            if cap<desired:desired=cap;limiting=n
        previous_rate=self.rate
        self.rate=min(1.,max(0.,min(previous_rate+a*dt,max(previous_rate-a*dt,desired))))
        advance=dt*(previous_rate+self.rate)/2
        self.virtual_elapsed=min(self.curve.duration,self.virtual_elapsed+advance)
        if advance>1e-5:self.last_advance=monotonic
        if self.rate<1.-1e-6:self.limited_time+=dt
        positions,velocities=self.curve.at(self.virtual_elapsed)
        if self.virtual_elapsed>=self.curve.duration:positions=dict(self.curve.targets)
        velocities={n:v*self.rate for n,v in velocities.items()}
        self.positions=positions
        self.history.append((monotonic,dict(positions)))
        while len(self.history)>2 and self.history[1][0]<monotonic-1.:self.history.popleft()
        self.status={'mode':'continuous_feedback','rate':self.rate,
            'progress':self.virtual_elapsed/self.curve.duration,'virtual_elapsed_s':self.virtual_elapsed,
            'source_elapsed_s':self.virtual_elapsed/self.curve.stretch,
            'remaining_nominal_s':max(0.,self.curve.duration-self.virtual_elapsed),
            'waiting':desired<1e-6 and self.rate<1e-4,'limiting_joint':limiting,
            'max_tracking_error_deg':math.degrees(error),'peak_tracking_error_deg':math.degrees(self.max_error),
            'limited_time_s':self.limited_time,'elapsed_s':monotonic-self.began,
            'stall_s':monotonic-self.last_advance}
        for n in observed:observed[n]['target']=positions[n]
        if monotonic-self.last_advance>self.STALL_TIMEOUT_S:
            raise ValueError(f'连续回放等待{limiting or worst}跟随超过30秒，已保持；请检查阻挡或负载')
        return positions,velocities,observed
