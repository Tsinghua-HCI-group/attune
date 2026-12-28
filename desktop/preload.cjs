const { contextBridge, ipcRenderer } = require('electron');
const widget = process.argv.includes('--attune-widget');
contextBridge.exposeInMainWorld('attuneDesktop', {
  widget,
  inspectCamera: () => ipcRenderer.send('inspect-camera'),
  onInspectCamera: callback => ipcRenderer.on('inspect-camera', () => callback()),
  onWidgetInput: callback => ipcRenderer.on('widget-input', () => callback()),
  onCameraNotice: callback => ipcRenderer.on('camera-notice', () => callback()),
  cameraNotice: () => ipcRenderer.send('camera-notice'),
  float: () => ipcRenderer.send('float'),
  minimize: () => ipcRenderer.send('minimize'),
  active: value => ipcRenderer.send('active', Boolean(value)),
  resize: (width, height) => ipcRenderer.send('fit', width, height),
});
if (widget) window.addEventListener('DOMContentLoaded', () => {
  let lastPulse = -Infinity;
  const pulse = () => {
    if (!document.querySelector('.indicator.on') || performance.now() - lastPulse < 100) return;
    lastPulse = performance.now();
    ipcRenderer.send('widget-input');
  };
  for (const type of ['keydown','pointermove','pointerdown','wheel'])
    window.addEventListener(type, pulse, { passive: true });
  const bar = document.createElement('div');
  bar.className = 'desktop-grip';
  bar.innerHTML = '<span>⠿　Attune</span><button title="Back to main window" aria-label="Back to main window">↗</button>';
  bar.querySelector('button').onclick = () => ipcRenderer.send('return');
  document.body.prepend(bar);
});
