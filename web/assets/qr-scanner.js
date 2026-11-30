// Camera frames and selected photos stay in this browser. Only the invitation key
// reaches the existing same-origin, read-only validation endpoint.
export function boothInvitation(value, origin) {
  if (typeof value !== 'string' || value.length > 2048) return null;
  try {
    const url = new URL(value);
    const params = new URLSearchParams(url.hash.slice(1));
    const key = params.get('key');
    if (url.origin !== origin || url.pathname !== '/join' || url.search ||
        url.username || url.password || params.size !== 1 ||
        !/^[A-Za-z0-9_-]{43}$/.test(key || '')) return null;
    return {key, target: '/join#key=' + encodeURIComponent(key)};
  } catch { return null; }
}

export function setupQrScanner({dialog, video, status, photo, photoButton, cameraButton,
                                closeButton, buttons, checkInvitation, navigate,
                                origin = globalThis.location?.origin}) {
  const canvas = document.createElement('canvas');
  let stream = null, timer = null, epoch = 0, reading = false, lastRead = '', lastAt = 0;
  const message = value => { status.textContent = value; };
  function stopMedia() {
    epoch++;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    if (stream) for (const track of stream.getTracks()) track.stop();
    stream = null;
    reading = false;
    video.pause?.(); video.srcObject = null;
    video.hidden = true;
    canvas.width = 0; canvas.height = 0;
    cameraButton.hidden = false;
  }
  function close() { stopMedia(); if (dialog.open) dialog.close(); }
  async function found(raw, stamp = epoch) {
    if (!dialog.open || stamp !== epoch || reading) return false;
    const now = Date.now();
    if (raw === lastRead && now - lastAt < 2000) return false;
    lastRead = raw; lastAt = now;
    const invitation = boothInvitation(raw, origin);
    if (!invitation) { message('That code is not for this booth. Point at the current booth QR.'); return false; }
    reading = true; message('Checking this invitation…');
    try {
      await checkInvitation(invitation.key);
      if (!dialog.open || stamp !== epoch) return false;
      close(); navigate(invitation.target); return true;
    } catch (error) {
      if (dialog.open && stamp === epoch) message(
        error.status === 409 || error.status === 422
          ? 'That invitation expired or was already used. Scan the current code on the booth monitor.'
          : error.status === 403
            ? 'The presenter has paused admission. Wait for the booth to reopen, then scan a fresh code.'
            : 'The invitation could not be checked. Try scanning again when your connection is ready.');
      return false;
    } finally { if (stamp === epoch) reading = false; }
  }
  function decode(image, width, height, limit = 1280) {
    if (!width || !height) return null;
    const scale = Math.min(1, limit / Math.max(width, height));
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    const context = canvas.getContext('2d', {willReadFrequently: true});
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const frame = context.getImageData(0, 0, canvas.width, canvas.height);
    return globalThis.jsQR(frame.data, frame.width, frame.height, {inversionAttempts: 'attemptBoth'})?.data || null;
  }
  async function tick(stamp) {
    if (!dialog.open || !stream || stamp !== epoch) return;
    try {
      if (video.readyState >= 2 && !reading) {
        const raw = decode(video, video.videoWidth, video.videoHeight);
        if (raw && await found(raw, stamp)) return;
      }
    } catch { message('Hold the QR steady inside the camera view, or take a QR photo.'); }
    if (dialog.open && stream && stamp === epoch) timer = setTimeout(() => tick(stamp), 220);
  }
  async function startCamera() {
    stopMedia();
    const stamp = epoch;
    lastRead = ''; lastAt = 0;
    if (!globalThis.isSecureContext || !globalThis.navigator?.mediaDevices?.getUserMedia) {
      message('Live camera is unavailable here. Take a QR photo below, or scan with your phone’s Camera app.'); return;
    }
    if (typeof globalThis.jsQR !== 'function') {
      message('The QR reader did not load. Refresh this page, or scan with your phone’s Camera app.'); return;
    }
    cameraButton.hidden = true; message('Allow camera access, then point at the current QR on the booth monitor.');
    try {
      const next = await navigator.mediaDevices.getUserMedia({audio: false,
        video: {facingMode: {ideal: 'environment'}, width: {ideal: 1280}, height: {ideal: 720}}});
      // Permission prompts may resolve after Cancel or after leaving the page.
      if (!dialog.open || stamp !== epoch) { for (const track of next.getTracks()) track.stop(); return; }
      stream = next; video.srcObject = stream; video.hidden = false;
      await video.play();
      if (!dialog.open || stamp !== epoch) return;
      message('Point at the booth QR. Scanning starts automatically.');
      tick(stamp);
    } catch {
      if (dialog.open && stamp === epoch) {
        stopMedia(); message('Camera access is unavailable. Take a QR photo below, or use your phone’s Camera app.');
      }
    }
  }
  async function open() {
    if (!dialog.open) dialog.showModal();
    await startCamera();
  }
  function loadPhoto(file) {
    return new Promise((resolve, reject) => {
      const image = new Image(), url = URL.createObjectURL(file);
      image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
      image.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Unreadable photo')); };
      image.src = url;
    });
  }
  photo.onchange = async () => {
    const file = photo.files?.[0]; photo.value = '';
    if (!file || !dialog.open) return;
    stopMedia(); const stamp = epoch; lastRead = ''; lastAt = 0;
    if (!file.type.startsWith('image/') || file.type === 'image/svg+xml' || file.size > 15 * 1024 * 1024) {
      message('Choose a camera photo under 15 MB.'); return;
    }
    if (typeof globalThis.jsQR !== 'function') { message('Refresh the page to load the QR reader, or use your phone’s Camera app.'); return; }
    message('Reading the QR photo on your device…');
    try {
      const image = await loadPhoto(file);
      if (!dialog.open || stamp !== epoch) return;
      const raw = decode(image, image.naturalWidth, image.naturalHeight, 1600);
      if (raw) await found(raw, stamp);
      else message('No QR found. Take a closer, well-lit photo of the code on the booth monitor.');
    } catch { if (dialog.open && stamp === epoch) message('This photo could not be read. Take another photo, or use your phone’s Camera app.'); }
  };
  photoButton.onclick = () => { stopMedia(); photo.click(); };
  cameraButton.onclick = startCamera;
  closeButton.onclick = close;
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('close', stopMedia);
  dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
  for (const button of buttons) button.onclick = open;
  window.addEventListener('pagehide', close);
  document.addEventListener?.('visibilitychange', () => {
    if (document.hidden && dialog.open) { stopMedia(); message('Camera paused. Choose Try live camera or take a QR photo.'); }
  });
  return {open, close, found};
}
