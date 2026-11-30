import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from geometry import measure_surface, validate_rigid_transform
from live_check import valid_health
from locate import Locator, StabilityGate, polygon_mask, transform


class LocalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.locator = Locator()
        cls.image = cv2.imread(str(ROOT / "reference/color.jpg"))

    def test_old_false_reference_no_longer_outputs_cup_or_coordinate(self):
        result = self.locator.predict(self.image)
        self.assertFalse(result["candidate_valid_2d"])
        self.assertFalse(result["objects"]["exposed_cup"]["detected"])
        self.assertIsNone(result["visible_lower_rim_uv"])
        self.assertEqual(result["reasons"], ["cup_reference_rejected_by_user"])

    def test_dispenser_match_follows_translation_but_never_confirms_cup(self):
        matrix = np.float64([[1,0,40],[0,1,25]])
        image = cv2.warpAffine(self.image, matrix, (640,480))
        result = self.locator.predict(image)
        self.assertFalse(result["candidate_valid_2d"], result)
        self.assertTrue(result["objects"]["dispenser"]["detected"])
        expected = transform([[178,272]],matrix)[0]
        actual = transform([[178,272]],np.array(result["objects"]["dispenser"]["reference_to_image_affine"]))[0]
        self.assertLess(np.linalg.norm(actual-expected), 1.5)

    def test_small_scale_change(self):
        matrix = np.float64([[.9,0,35],[0,.9,25]])
        image = cv2.warpAffine(self.image, matrix, (640,480))
        result = self.locator.predict(image)
        self.assertFalse(result["candidate_valid_2d"], result)
        self.assertTrue(result["objects"]["dispenser"]["detected"])

    def test_lighting_change(self):
        image = np.clip(self.image.astype(float)*.8+10,0,255).astype(np.uint8)
        self.assertFalse(self.locator.predict(image)["candidate_valid_2d"])

    def test_missing_review_and_mismatched_review_cannot_enable_cup(self):
        for review in (None, {"status":"confirmed"},
                       {"status":"confirmed","reviewed_by":"unit-test",
                        "evidence":"TEST INVALID IMAGE HASH","reference_sha256":"wrong"}):
            annotation = copy.deepcopy(self.locator.annotation)
            if review is None:
                annotation["objects"]["exposed_cup"].pop("semantic_review")
            else:
                annotation["objects"]["exposed_cup"]["semantic_review"] = review
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory)/"annotation.json"
                path.write_text(json.dumps(annotation))
                locator = Locator(annotation=path)
                result = locator.predict(self.image)
                self.assertFalse(result["objects"]["exposed_cup"]["detected"])
                self.assertIsNone(result["visible_lower_rim_uv"])

    def test_direct_match_cannot_bypass_reference_rejection(self):
        result = self.locator.match_object("exposed_cup", None, None, None)
        self.assertFalse(result["detected"])
        self.assertEqual(result["reason"], "cup_reference_rejected_by_user")

    def test_two_other_camera_views_rejected_by_visuals_without_serial_shortcut(self):
        for name in ["negative-camera-a.jpg", "negative-camera-b.jpg"]:
            with self.subTest(name=name):
                image = cv2.imread(str(ROOT / "tests" / name))
                result = self.locator.predict(image)
                self.assertFalse(result["candidate_valid_2d"])
                self.assertIsNone(result["visible_lower_rim_uv"])

    def test_blank_and_noise_rejected(self):
        rng = np.random.default_rng(42)
        for image in (np.zeros_like(self.image), np.full_like(self.image,255),
                      rng.integers(0,256,self.image.shape,dtype=np.uint8)):
            self.assertFalse(self.locator.predict(image)["candidate_valid_2d"])

    def test_cup_removed_despite_visible_dispenser(self):
        image = self.image.copy()
        cv2.rectangle(image, (116,243), (218,285), (35,35,35), -1)
        result = self.locator.predict(image)
        self.assertFalse(result["candidate_valid_2d"])
        self.assertIsNone(result["visible_lower_rim_uv"])

    def test_lower_rim_occlusion_rejected(self):
        image = self.image.copy()
        cv2.rectangle(image, (154,263), (211,282), (0,0,0), -1)
        result = self.locator.predict(image)
        self.assertFalse(result["candidate_valid_2d"], result)

    def test_cup_only_without_dispenser_rejected(self):
        image = np.zeros_like(self.image)
        mask = polygon_mask(image.shape, self.locator.annotation["objects"]["exposed_cup"]["polygon"])
        image[mask>0] = self.image[mask>0]
        self.assertFalse(self.locator.predict(image)["candidate_valid_2d"])

    def test_large_rotation_rejected(self):
        image = cv2.rotate(self.image, cv2.ROTATE_180)
        self.assertFalse(self.locator.predict(image)["candidate_valid_2d"])

    def test_wrong_serial_or_resolution_rejected(self):
        self.assertEqual(self.locator.predict(self.image, "wrong")["reasons"], ["wrong_camera_serial"])
        self.assertEqual(self.locator.predict(self.image[::2,::2])["reasons"], ["unexpected_image_resolution"])

    def test_no_motion_or_grasp_output_for_any_image(self):
        for image in (self.image, np.zeros_like(self.image)):
            result = self.locator.predict(image)
            self.assertIsNone(result["grasp_pose"])
            self.assertIsNone(result["robot_surface_xyz_m"])
            self.assertFalse(result["robot_motion_ready"])


class StabilityTests(unittest.TestCase):
    def candidate(self, xy=(178,272)):
        return {"candidate_valid_2d": True,"visible_lower_rim_uv":list(xy)}

    def test_requires_three_distinct_frames(self):
        gate=StabilityGate()
        for i in range(3):
            result=gate.update(self.candidate(),i,10+i)
            self.assertEqual(result["stable_2d"],i==2)

    def test_duplicate_frames_reset(self):
        gate=StabilityGate()
        for i in range(4):
            result=gate.update(self.candidate(),1,10+i)
            self.assertFalse(result["stable_2d"])

    def test_missing_detection_resets_history(self):
        gate=StabilityGate()
        gate.update(self.candidate(),1,10)
        gate.update(self.candidate(),2,11)
        gate.update({"candidate_valid_2d":False},3,12)
        self.assertFalse(gate.update(self.candidate(),4,13)["stable_2d"])

    def test_large_jump_not_stable(self):
        gate=StabilityGate()
        gate.update(self.candidate(),1,10)
        gate.update(self.candidate(),2,11)
        self.assertFalse(gate.update(self.candidate((220,280)),3,12)["stable_2d"])

    def test_gap_resets(self):
        gate=StabilityGate()
        gate.update(self.candidate(),1,10)
        gate.update(self.candidate(),2,11)
        self.assertFalse(gate.update(self.candidate(),3,18)["stable_2d"])


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.depth=np.full((100,100),1000,np.uint16)
        self.cal={"serial":"test","depth_aligned_to_color":True,
                  "aligned_depth_frame":"color_optical", "aligned_depth_value":"color_optical_z",
                  "color_rectified":True,"depth_scale_mm":1,
                  "color":{"intrinsic":{"width":100,"height":100,"fx":100,"fy":100,"cx":50,"cy":50}}}

    def test_current_camera_calibration_rejects_xyz(self):
        cal=json.loads((ROOT/"reference/calibration.json").read_text())
        depth=cv2.imread(str(ROOT/"reference/depth.png"),cv2.IMREAD_UNCHANGED)
        result=measure_surface([178,272],depth,cal,True)
        self.assertFalse(result["valid"])
        self.assertIsNone(result["camera_surface_xyz_m"])
        self.assertIn("not_aligned",result["reason"])

    def test_analytic_deprojection(self):
        result=measure_surface([60,40],self.depth,self.cal,True)
        self.assertTrue(result["valid"],result)
        np.testing.assert_allclose(result["camera_surface_xyz_m"],[.1,-.1,1])
        self.assertIsNone(result["grasp_pose"])

    def test_nonunit_depth_scale(self):
        self.cal["depth_scale_mm"]=.5
        result=measure_surface([60,40],self.depth,self.cal,True)
        np.testing.assert_allclose(result["camera_surface_xyz_m"],[.05,-.05,.5])

    def test_unsynchronized_rejected(self):
        self.assertFalse(measure_surface([50,50],self.depth,self.cal,False)["valid"])

    def test_unverified_projection_rejected(self):
        del self.cal["color_rectified"]
        self.assertFalse(measure_surface([50,50],self.depth,self.cal,True)["valid"])

    def test_zero_and_discontinuous_depth_rejected(self):
        self.depth[50,50]=0
        self.assertFalse(measure_surface([50,50],self.depth,self.cal,True)["valid"])
        self.depth[:,50:]=2000
        self.assertFalse(measure_surface([50,50],self.depth,self.cal,True)["valid"])

    def test_bad_intrinsics_and_units_rejected(self):
        for value in (0,-1,float('nan')):
            self.cal["color"]["intrinsic"]["fx"]=value
            self.assertFalse(measure_surface([50,50],self.depth,self.cal,True)["valid"])

    def test_invalid_point_and_shape_rejected(self):
        for point in ([0,0],[99,99],[float('nan'),20],[20]):
            self.assertFalse(measure_surface(point,self.depth,self.cal,True)["valid"])
        self.assertFalse(measure_surface([50,50],self.depth[:50],self.cal,True)["valid"])

    def test_validated_transform_direction_and_unit(self):
        matrix=np.eye(4)
        matrix[:3,3]=[.1,.2,.3]
        config={"camera_serial":"test","source_frame":"color_optical","target_frame":"base_link",
                "translation_unit":"m","validated_for_current_setup":True,"provenance":"SYNTHETIC UNIT TEST ONLY",
                "T_target_from_color":matrix.tolist()}
        result=measure_surface([60,40],self.depth,self.cal,True,config)
        np.testing.assert_allclose(result["robot_surface_xyz_m"],[.2,.1,1.3])
        config["camera_serial"]="other"
        self.assertIsNone(measure_surface([60,40],self.depth,self.cal,True,config)["robot_surface_xyz_m"])

    def test_nonrigid_transform_rejected(self):
        matrix=np.eye(4);matrix[0,0]=2
        with self.assertRaises(ValueError):
            validate_rigid_transform(matrix)


class HealthTests(unittest.TestCase):
    def test_health_stale_error_and_wrong_identity(self):
        health={"serial":"test","error":None,"last_frame_age_s":.1,"frames":2}
        self.assertTrue(valid_health(health,"test"))
        self.assertFalse(valid_health(health,"other"))
        for key,value in [("error","disconnected"),("last_frame_age_s",1.0),("frames",0),
                          ("last_frame_age_s",None),("last_frame_age_s",float('nan'))]:
            bad=copy.deepcopy(health);bad[key]=value
            self.assertFalse(valid_health(bad,"test"))


if __name__=="__main__":
    unittest.main(verbosity=2)
