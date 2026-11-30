// Local archives only. No polling, camera API, SSH proxy, or hardware endpoint.
(async () => {
  const $ = id => document.getElementById(id);
  try {
    const response = await fetch('/hand-reference.json', {cache:'no-store', signal:AbortSignal.timeout(3000)});
    if (!response.ok) throw Error('无法读取本地参考');
    const reference = await response.json();
    if (reference.mode !== 'offline' || reference.remote_paused !== true) throw Error('参考文件未标明离线状态');
    $('camera-meta').textContent = `${reference.image.captured_at} · ${reference.image.serial} · 非实时`;
    const image = $('camera-image');
    image.addEventListener('error', () => {image.hidden = true; $('camera-message').hidden = false; $('camera-message').textContent = '历史截图未能加载';});
    image.addEventListener('load', () => {image.hidden = false; $('camera-message').hidden = true;});
    // The reference cannot redirect the page to a live or remote image.
    image.src = '/hand-reference.jpg';
    $('hand-state').textContent = `${reference.state.captured_at} · 暂停前有限查询`;
    $('hand-values').textContent = `右手 ${reference.state.serial}\n固件 ${reference.state.firmware}\n通道 ${reference.state.channel}\n位置 raw [${reference.state.position_raw.join(', ')}]\n故障、温度：未取得有效结果\n实机动作：本轮未执行`;
  } catch (error) {
    $('camera-message').textContent = '本地参考不可用，仍可使用姿势预览';
    $('camera-meta').textContent = '远程操作保持暂停';
    $('hand-state').textContent = '没有可读取的历史记录';
    $('hand-values').textContent = '—';
  }
})();
