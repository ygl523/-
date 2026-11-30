"""Regression: variable upper cup-stack texture must not suppress bottom cup."""
from pathlib import Path
import unittest
import cv2
import numpy as np
from locate import Locator, StabilityGate, ROOT


class StackRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.locator=Locator()
        cls.image=cv2.imread(str(ROOT/'tests/regression-stack-changed.jpg'))
        if cls.image is None: raise ValueError('Missing actual failure frame')

    def test_actual_previous_failure_frame_detects_cup(self):
        result=self.locator.predict(self.image)
        self.assertTrue(result['candidate_valid_2d'],result)
        self.assertGreaterEqual(result['objects']['dispenser']['inliers'],10)
        self.assertGreaterEqual(result['objects']['exposed_cup']['appearance_ncc'],.9)

    def test_top_stack_change_does_not_suppress_bottom_cup(self):
        image=self.image.copy()
        image[:160,:215]=np.random.default_rng(3).integers(80,200,(160,215,3),dtype=np.uint8)
        self.assertTrue(self.locator.predict(image)['candidate_valid_2d'])

    def test_actual_failure_frame_without_cup_still_rejected(self):
        image=self.image.copy()
        image[285:312,147:209]=35
        result=self.locator.predict(image)
        self.assertTrue(result['objects']['dispenser']['detected'])
        self.assertFalse(result['candidate_valid_2d'])
        self.assertIsNone(result['visible_lower_rim_uv'])

    def test_missing_context_does_not_fall_back_to_identity(self):
        image=self.image.copy()
        image[150:284,50:390]=100
        result=self.locator.predict(image)
        self.assertFalse(result['candidate_valid_2d'])
        self.assertIsNone(result['visible_cup_center_uv'])

    def test_missing_cup_clears_stability_after_three_positives(self):
        gate=StabilityGate()
        for i in range(3):
            result=gate.update(self.locator.predict(self.image),100+i,1000+i)
        self.assertTrue(result['stable_2d'])
        image=self.image.copy();image[285:312,147:209]=35
        result=gate.update(self.locator.predict(image),103,1003)
        self.assertFalse(result['stable_2d'])
        self.assertIsNone(result['visible_lower_rim_uv'])


if __name__=='__main__': unittest.main()
