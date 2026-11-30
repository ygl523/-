// Pure selection for the future detector adapter. Input must be one UNMIRRORED
// RGB frame; candidates have already passed the model's confidence threshold.
// No inferred button is created when either of the two detections is missing.
export function selectRightButton({detections, mirrored, source_frame_id, source_camera_serial}) {
  if (mirrored !== false || source_frame_id == null || !source_camera_serial)
    throw Error('需要同帧、未镜像原图及相机标识');
  if (!Array.isArray(detections)) throw Error('缺少检测候选');
  const validBox = d => Array.isArray(d.bbox_xyxy_px) && d.bbox_xyxy_px.length === 4 &&
    d.bbox_xyxy_px.every(Number.isFinite) && d.bbox_xyxy_px[2] > d.bbox_xyxy_px[0] &&
    d.bbox_xyxy_px[3] > d.bbox_xyxy_px[1];
  const relevant = detections.filter(d => ['printer', 'button'].includes(d.label));
  if (relevant.some(d => !validBox(d))) throw Error('打印机或按钮检测框无效');
  const printers = relevant.filter(d => d.label === 'printer');
  if (printers.length !== 1) throw Error('等待唯一打印机');
  const printer = printers[0], [x1,y1,x2,y2] = printer.bbox_xyxy_px;
  const center = d => [(d.bbox_xyxy_px[0]+d.bbox_xyxy_px[2])/2,
                      (d.bbox_xyxy_px[1]+d.bbox_xyxy_px[3])/2];
  const buttons = relevant.filter(d => d.label === 'button').filter(d => {
    const [u,v] = center(d); return u >= x1 && u <= x2 && v >= y1 && v <= y2;
  });
  if (buttons.length !== 2) throw Error('等待同一打印机上的两个按钮');
  const [left,right] = [...buttons].sort((a,b) => center(a)[0]-center(b)[0]);
  // Require non-overlapping horizontal extents, rather than guessing from a
  // duplicate detection or a nearly vertical pair with indistinguishable u.
  if (left.bbox_xyxy_px[2] >= right.bbox_xyxy_px[0]) throw Error('两个按钮左右关系不明确');
  return {printer, left, right, selected: right, center_uv: center(right),
          selection_rule:'rightmost_u_in_printer_roi', source_frame_id, source_camera_serial};
}
