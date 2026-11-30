import json
from pathlib import Path
import tempfile
import time
import unittest
import cv2
import numpy as np
from locate import ROOT, Locator, StabilityGate
from publish_dashboard import atomic_publish, build_state, unavailable


class PublisherTests(unittest.TestCase):
    def test_publication_is_bounded_json_and_atomic(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json'
            atomic_publish(path,unavailable('启动中','test'))
            self.assertFalse(json.loads(path.read_text())['available'])
            atomic_publish(path,{'value':2})
            self.assertEqual(json.loads(path.read_text()),{'value':2})
            self.assertEqual([p.name for p in path.parent.iterdir()],['state.json'])
            with self.assertRaises(ValueError):
                atomic_publish(path,{'oversize':'a'*(2*1024*1024)})
            self.assertEqual(json.loads(path.read_text()),{'value':2})

    def test_state_contains_v4_only_and_no_robot_command(self):
        ok,depth=cv2.imencode('.png',np.full((480,640),1000,np.uint16))
        self.assertTrue(ok)
        frame={'jpeg':(ROOT/'checks/fresh.jpg').read_bytes(),'depth_png':depth.tobytes(),
               'observed_at_unix':time.time(),'observed_monotonic':time.monotonic(),
               'source_frame_id':123,'calibration':{'depth_aligned_to_color':False},
               'synchronized':True,'pair_skew_ms':0,
               'health':{'serial':'different-camera'}}
        state=build_state(frame,Locator(),StabilityGate(),'unit-test')
        self.assertTrue(state['available'])
        self.assertEqual(state['source_camera_serial'],'different-camera')
        self.assertEqual(state['algorithm_version'],'v4-user-confirmed')
        self.assertNotIn('coarse',state)
        self.assertNotIn('v2',state)
        self.assertTrue(state['result']['candidate_valid_2d'])
        self.assertIsNone(state['result']['camera_surface_xyz_m'])
        self.assertFalse(state['robot_motion_ready'])

    def test_stopped_state_has_no_old_image_or_result(self):
        state=unavailable('stopped','test')
        self.assertFalse(state['available'])
        self.assertIsNone(state['image_jpeg_base64'])
        self.assertIsNone(state['result'])


if __name__=='__main__': unittest.main()
