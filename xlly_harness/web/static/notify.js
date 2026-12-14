let _swReady = null;
async function ensureNotifyPermission() {
  if (!('Notification' in window)) return false;
  if (Notification.permission === 'granted') return true;
  if (Notification.permission === 'denied') return false;
  const p = await Notification.requestPermission();
  return p === 'granted';
}
async function registerSW() {
  if (!('serviceWorker' in navigator)) return null;
  if (_swReady) return _swReady;
  try {
    const reg = await navigator.serviceWorker.register('/sw.js');
    await navigator.serviceWorker.ready;
    _swReady = reg;
    return reg;
  } catch (e) { return null; }
}
async function pushNotify(title, body, tag) {
  const ok = await ensureNotifyPermission();
  if (!ok) return false;
  const reg = await registerSW();
  if (reg) {
    const target = reg.active || reg.waiting || reg.installing;
    if (target) {
      target.postMessage({type: 'notify', title, body, tag});
      return true;
    }
  }
  try { new Notification(title, {body, tag}); return true; }
  catch (e) { return false; }
}
window.pushNotify = pushNotify;
window.ensureNotifyPermission = ensureNotifyPermission;
