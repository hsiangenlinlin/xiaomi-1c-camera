'use strict';

const element = id => document.getElementById(id);
const base = new URL('./', location.href);
const camera = element('camera');
const stateNames = {
  waiting: '等待影像', starting: '連接影像', streaming: '即時影像', stale: '影像過期',
  offline: '機器離線', occupied: '其他接收器使用中', needs_key: '尚未設定 SSH 金鑰',
  preparing: '正在準備相機', waiting_install: '等待安裝相機程式', waiting_stationary: '等待停靠或待機',
  preparation_blocked: '相機準備失敗', unsupported_state: '機器狀態不支援',
};
const robotNames = {
  docked: '停靠', idle: '待機', cleaning: '清掃', returning: '回充', paused: '暫停',
  manual_control: '手動操作中',
};

let session = null;
let viewing = true;
let generation = 0;
let pollTimer;
let streamFailed = false;

function displayState(label, live = false) {
  element('badge').textContent = label;
  element('overlay').textContent = label;
  element('overlay').hidden = live;
}

function closePreview() {
  camera.removeAttribute('src');
  element('fps').textContent = '—';
  element('age').textContent = '—';
  element('robot').textContent = '—';
  element('message').hidden = true;
  streamFailed = false;
}

camera.addEventListener('error', () => {
  if (!camera.hasAttribute('src')) return;
  streamFailed = true;
  displayState('正在重新連接影像');
});

async function fetchJson(path, headers = {}) {
  const response = await fetch(new URL(path, base), {
    headers, cache: 'no-store', signal: AbortSignal.timeout(4000),
  });
  if (!response.ok) throw new Error('連線中斷');
  return response.json();
}

async function poll(current) {
  try {
    if (!session) {
      const result = await fetchJson('session', {'X-Preview-UI': '1'});
      if (current !== generation) return;
      session = result;
      element('keySetup').hidden = session.key_configured || session.demo;
      element('demo').hidden = !session.demo;
    }
    if (!session.key_configured && !session.demo) {
      displayState(stateNames.needs_key);
      return;
    }

    // The MJPEG request counts as a viewer. Status requests never start capture.
    if (streamFailed || !camera.hasAttribute('src')) {
      streamFailed = false;
      camera.src = new URL('stream.mjpeg', base).href;
    }
    const status = await fetchJson('status.json');
    if (current !== generation) return;
    const label = stateNames[status.state] || status.state;
    const live = status.state === 'streaming' && !streamFailed && camera.naturalWidth > 0;
    displayState(!live && status.state === 'streaming' ? stateNames.starting : label, live);
    element('fps').textContent = status.fps + ' fps';
    element('age').textContent = status.age_ms === null ? '—' : Math.round(status.age_ms) + ' ms';
    element('robot').textContent = robotNames[status.robot_status] || status.robot_status || '—';
    element('message').hidden = !status.preparation_error;
    element('message').textContent = status.preparation_error ? '相機準備失敗：' + status.preparation_error : '';
  } catch {
    if (current !== generation) return;
    session = null;
    closePreview();
    displayState('連線中斷，正在重試');
  } finally {
    if (current === generation) pollTimer = setTimeout(() => poll(current), 1000);
  }
}

function refreshPreview() {
  const current = ++generation;
  clearTimeout(pollTimer);
  closePreview();
  element('toggleView').textContent = viewing ? '停止觀看' : '開始觀看';
  if (!viewing || document.hidden) {
    displayState('已停止觀看');
    return;
  }
  session = null;
  displayState('正在連接相機…');
  poll(current);
}

element('toggleView').addEventListener('click', () => {
  viewing = !viewing;
  refreshPreview();
});
document.addEventListener('visibilitychange', refreshPreview);
window.addEventListener('pagehide', () => {
  ++generation;
  clearTimeout(pollTimer);
  closePreview();
});
window.addEventListener('pageshow', event => {
  if (event.persisted) refreshPreview();
});

element('uploadKey').addEventListener('click', async () => {
  const file = element('sshKey').files[0];
  if (!file || !session) {
    element('keyMessage').textContent = file ? '請先重新連線。' : '請先選擇 SSH 私鑰檔案。';
    return;
  }
  const button = element('uploadKey');
  button.disabled = true;
  element('keyMessage').textContent = '正在驗證金鑰…';
  try {
    const body = new FormData();
    body.append('key', file, file.name);
    const response = await fetch(new URL('setup/ssh-key', base), {
      method: 'POST', headers: {'X-Preview-UI': '1', 'X-CSRF-Token': session.csrf}, body,
      signal: AbortSignal.timeout(10000),
    });
    if (!response.ok) throw new Error(await response.text());
    element('sshKey').value = '';
    element('keyMessage').textContent = '金鑰已儲存。';
    element('keySetup').hidden = true;
    refreshPreview();
  } catch (error) {
    element('keyMessage').textContent = '無法匯入：' + (error.message || '未知錯誤');
  } finally {
    button.disabled = false;
  }
});

refreshPreview();
