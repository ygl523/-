"""Pre-settled fixture for trajectory tests, not enable-interlock tests.

The real sampling/time gate is exercised with a virtual clock in test_arm_safety.
These older trajectory tests start with its explicit successful postcondition.
"""
from arm_control_engine import ControlEngine


class SettledControlEngine(ControlEngine):
    def _enable_one(self, name, sample):
        super()._enable_one(name, sample)
        self.enable_guards[name]['ready'] = True
