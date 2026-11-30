import test from 'node:test';
import assert from 'node:assert/strict';
import {selectRightButton} from '../web/task3-targets.mjs';

const printer={label:'printer',bbox_xyxy_px:[10,10,400,300]};
const left={label:'button',bbox_xyxy_px:[260,100,280,120]};
const right={label:'button',bbox_xyxy_px:[320,100,340,120]};
const frame=detections=>({detections,mirrored:false,source_frame_id:10,source_camera_serial:'335L'});
test('right side comes from original image u, independent of model candidate order',()=>{
  const distractor={label:'button',bbox_xyxy_px:[500,100,520,120]};
  for(const buttons of [[left,right],[right,left]]){
    const result=selectRightButton(frame([printer,...buttons,distractor]));
    assert.equal(result.selected,right);assert.deepEqual(result.center_uv,[330,110]);
  }
});
test('missing, extra or overlapping buttons cannot select an arbitrary target',()=>{
  for(const buttons of [[left],[],[left,right,{label:'button',bbox_xyxy_px:[200,100,220,120]}],
      [left,{label:'button',bbox_xyxy_px:[270,100,290,120]}]]){
    assert.throws(()=>selectRightButton(frame([printer,...buttons])));
  }
});
test('multiple printers, mirrored images and bad boxes fail selection',()=>{
  const f=frame([printer,left,right]);
  assert.throws(()=>selectRightButton({...f,mirrored:true}));
  assert.throws(()=>selectRightButton({...f,mirrored:undefined}));
  assert.throws(()=>selectRightButton({...f,source_frame_id:null}));
  assert.throws(()=>selectRightButton(frame([printer,printer,left,right])));
  assert.throws(()=>selectRightButton(frame([printer,left,{...right,bbox_xyxy_px:[NaN,0,1,2]}])));
});
