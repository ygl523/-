"""Actual changed-view regression plus synthetic absence/occlusion checks.

Synthetic negatives do not establish an operational false-positive rate.
"""
import unittest
import cv2
import numpy as np
from locate import Locator, ROOT, StabilityGate
from fixed_station import register_station


class FixedStationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.locator=Locator()
        cls.image=cv2.imread(str(ROOT/'tests/regression-fixed-station.jpg'))
        if cls.image is None: raise ValueError('Missing failure image')

    def assert_absent(self,image):
        result=self.locator.predict(image)
        self.assertFalse(result['candidate_valid_2d'],result)
        self.assertIsNone(result['visible_lower_rim_uv'])
        self.assertIsNone(result['grasp_pose'])

    def test_actual_new_state(self):
        r=self.locator.predict(self.image)
        self.assertTrue(r['candidate_valid_2d'],r)
        self.assertEqual(r['objects']['exposed_cup']['method'],'fixed_station_observed_curved_rim')
        x,y=r['visible_lower_rim_uv']
        self.assertTrue(188<x<208 and 287<y<304,(x,y))
        self.assertFalse(r['robot_motion_ready'])
        self.assertIsNone(r['grasp_pose'])

    def test_dense_registration_requires_observed_station(self):
        a=self.locator
        gray=cv2.cvtColor(self.image,cv2.COLOR_BGR2GRAY)
        polygon=a.annotation['objects']['dispenser']['registration_polygon']
        self.assertIsNotNone(register_station(a.reference,gray,polygon))
        self.assertIsNone(register_station(a.reference,np.full_like(gray,100),polygon))

    def test_absent_outlet_cup_despite_table_cups(self):
        image=self.image.copy();image[270:313,163:234]=40
        self.assert_absent(image)

    def test_occluded_lower_rim(self):
        image=self.image.copy();image[289:310,169:225]=40
        self.assert_absent(image)

    def test_blue_rectangle_not_cup(self):
        image=self.image.copy();image[270:313,163:234]=(95,40,35)
        self.assert_absent(image)

    def test_bright_straight_edge_not_cup_rim(self):
        image=self.image.copy();image[270:313,163:234]=40
        cv2.line(image,(171,297),(222,297),(230,230,230),3)
        self.assert_absent(image)

    def test_removed_station_no_coordinate_fallback(self):
        image=self.image.copy();image[145:283,45:407]=100
        self.assert_absent(image)

    def test_moderate_light_change(self):
        image=np.clip(self.image.astype(float)*.8+8,0,255).astype(np.uint8)
        self.assertTrue(self.locator.predict(image)['candidate_valid_2d'])

    def test_no_stale_point_after_removal(self):
        gate=StabilityGate()
        for i in range(3):
            r=gate.update(self.locator.predict(self.image),i,100+i)
        self.assertTrue(r['stable_2d'])
        image=self.image.copy();image[270:313,163:234]=40
        r=gate.update(self.locator.predict(image),3,103)
        self.assertFalse(r['stable_2d']);self.assertIsNone(r['visible_lower_rim_uv'])
