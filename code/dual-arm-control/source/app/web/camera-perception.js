// The annotated bitmap and detections come from the same captured frame.
// Raw camera endpoints and downloaded RGB/depth remain untouched.
export function acceptPerception(state, data, now = performance.now()) {
  if (!state.perceptionOption) {
    const option = document.createElement('option');
    option.value = 'perception';
    option.textContent = '识别叠加';
    state.select.prepend(option);
    state.perceptionOption = true;
    state.mode = 'perception';
    state.select.value = 'perception';
    state.version++; // Reject an already in-flight unannotated RGB response.
  }
  state.perception = {
    image: `data:image/jpeg;base64,${data.image_jpeg_base64}`,
    expiresAt: now + Math.max(0, 3-data.age_s)*1000,
    frame: data.source_frame_id
  };
  if (state.mode === 'perception') renderPerception(state, now);
}

export function clearPerception(state, reason = '识别结果暂不可用') {
  state.perception = null;
  state.perceptionReason = reason;
  if (state.mode === 'perception') renderPerception(state);
}

export function renderPerception(state, now = performance.now()) {
  const image = state.card.querySelector('img');
  const overlay = state.card.querySelector('.camera-overlay');
  const data = state.perception;
  if (!state.healthy || !data || now >= data.expiresAt) {
    image.classList.add('hidden');
    image.removeAttribute('src');
    overlay.textContent = !state.healthy ? '相机离线' : data ? '识别结果已过期，等待新帧' : state.perceptionReason || '等待识别结果';
    overlay.classList.remove('hidden');
    return;
  }
  if (image.src !== data.image) image.src = data.image;
  image.alt = 'Gemini 335L 杯筒识别叠加';
  image.classList.remove('hidden');
  overlay.classList.add('hidden');
  if (state.objectURL) URL.revokeObjectURL(state.objectURL);
  state.objectURL = null;
}
