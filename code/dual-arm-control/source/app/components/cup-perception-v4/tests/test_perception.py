import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from locate import Locator, StabilityGate, transform
from geometry import measure_surface
from live_check import valid_health


class CupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.locator=Locator()
        cls.image=cv2.imread(str(ROOT/'reference/color.jpg'))

    def assert_target(self,result,expected=(177.5,297.5),tolerance=2):
        self.assertTrue(result['candidate_valid_2d'],result)
        self.assertTrue(result['objects']['exposed_cup']['detected'])
        self.assertLess(np.linalg.norm(np.array(result['visible_cup_center_uv'])-expected),tolerance)
        self.assertIsNone(result['grasp_pose'])
        self.assertFalse(result['robot_motion_ready'])

    def assert_no_target(self,result):
        self.assertFalse(result['candidate_valid_2d'],result)
        self.assertIsNone(result['visible_cup_center_uv'])
        self.assertIsNone(result['visible_lower_rim_uv'])
        self.assertIsNone(result['cup_bbox_xyxy_px'])

    def test_user_confirmed_box_reference(self):
        result=self.locator.predict(self.image)
        self.assert_target(result)
        self.assertGreaterEqual(result['cup_bbox_xyxy_px'][1],284)
        self.assertLessEqual(result['cup_bbox_xyxy_px'][3],311)

    def test_independent_fresh_camera_image(self):
        self.assert_target(self.locator.predict(cv2.imread(str(ROOT/'checks/fresh.jpg'))))

    def test_translation_tracks_actual_cup_not_fixed_pixels(self):
        matrix=np.float64([[1,0,32],[0,1,19]])
        image=cv2.warpAffine(self.image,matrix,(640,480))
        self.assert_target(self.locator.predict(image),transform([[177.5,297.5]],matrix)[0])

    def test_mild_scale_change(self):
        matrix=np.float64([[.95,0,20],[0,.95,15]])
        image=cv2.warpAffine(self.image,matrix,(640,480))
        self.assert_target(self.locator.predict(image),transform([[177.5,297.5]],matrix)[0])

    def test_lighting_change(self):
        image=np.clip(self.image.astype(float)*.8+8,0,255).astype(np.uint8)
        self.assert_target(self.locator.predict(image))

    def test_user_cup_removed_but_holder_and_old_printed_region_remain(self):
        image=self.image.copy()
        cv2.rectangle(image,(147,285),(208,311),(35,35,35),-1)
        result=self.locator.predict(image)
        self.assertTrue(result['objects']['dispenser']['detected'])
        self.assert_no_target(result)

    def test_lower_cup_edge_occluded(self):
        image=self.image.copy()
        cv2.rectangle(image,(152,297),(201,311),(25,25,25),-1)
        self.assert_no_target(self.locator.predict(image))

    def test_upper_printed_region_cannot_substitute_for_cup(self):
        image=self.image.copy()
        image[285:310,148:207]=self.image[257:282,148:207]
        self.assert_no_target(self.locator.predict(image))

    def test_just_plain_blue_rectangle_is_not_cup(self):
        image=self.image.copy()
        image[285:310,148:207]=(85,40,35)
        self.assert_no_target(self.locator.predict(image))

    def test_other_cameras_rejected_by_visual_checks(self):
        for name in ['negative-camera-a.jpg','negative-camera-b.jpg']:
            self.assert_no_target(self.locator.predict(cv2.imread(str(ROOT/'tests'/name))))

    def test_blank_noise_and_rotated_views(self):
        for image in [np.zeros_like(self.image),np.full_like(self.image,255),
                      np.random.default_rng(2).integers(0,256,self.image.shape,dtype=np.uint8),
                      cv2.rotate(self.image,cv2.ROTATE_180)]:
            self.assert_no_target(self.locator.predict(image))

    def test_serial_is_metadata_and_resolution_mismatch(self):
        self.assert_target(self.locator.predict(self.image,'CP2L863000KL'))
        self.assert_no_target(self.locator.predict(self.image[::2,::2]))

    def test_approval_cannot_be_reused_for_other_image_or_region(self):
        for change in ['rejected','unreviewed','image_hash','region']:
            annotation=copy.deepcopy(self.locator.annotation)
            review=annotation['objects']['exposed_cup']['semantic_review']
            if change=='rejected': review['status']='rejected'
            elif change=='unreviewed': review.clear()
            elif change=='image_hash': review['reference_sha256']='different'
            else: annotation['objects']['exposed_cup']['bbox_xyxy_px']=[120,240,220,280]
            with tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/'annotation.json'
                path.write_text(json.dumps(annotation))
                result=Locator(annotation=path).predict(self.image)
                self.assert_no_target(result)


class Boundaries(unittest.TestCase):
    def candidate(self):
        return {'candidate_valid_2d':True,'visible_lower_rim_uv':[176,302]}

    def test_stability_needs_three_distinct_frames(self):
        gate=StabilityGate()
        for i in range(3):
            self.assertEqual(gate.update(self.candidate(),10+i,100+i)['stable_2d'],i==2)

    def test_missing_or_duplicate_frame_clears_stability(self):
        gate=StabilityGate()
        gate.update(self.candidate(),10,100)
        gate.update(self.candidate(),11,101)
        self.assertFalse(gate.update(self.candidate(),11,102)['stable_2d'])
        self.assertFalse(gate.update({'candidate_valid_2d':False},12,103)['stable_2d'])
        self.assertFalse(gate.update(self.candidate(),13,104)['stable_2d'])

    def test_unaligned_depth_never_produces_xyz(self):
        result=measure_surface([176,302],np.full((480,640),1000,np.uint16),
                               {'depth_aligned_to_color':False},True)
        self.assertFalse(result['valid'])
        self.assertIsNone(result['camera_surface_xyz_m'])

    def test_unsynchronized_depth_rejected(self):
        self.assertFalse(measure_surface([176,302],None,{},False)['valid'])

    def test_stale_health_rejected_regardless_of_camera_serial(self):
        health={'serial':'CP2L863000KV','error':None,'last_frame_age_s':.1,'frames':3}
        self.assertTrue(valid_health(health,'CP2L863000KV'))
        self.assertTrue(valid_health(health,'CP2L863000KL'))
        health['last_frame_age_s']=5
        self.assertFalse(valid_health(health,'CP2L863000KV'))


if __name__=='__main__': unittest.main(verbosity=2)
