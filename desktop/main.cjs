const { app, BrowserWindow, Menu, dialog, ipcMain, screen, session } = require('electron');
const { spawn } = require('node:child_process');
const { createInterface } = require('node:readline');
const path = require('node:path');
const fs = require('node:fs');
const mac = process.platform === 'darwin';
const smoke = process.argv.includes('--attune-smoke-test');
if (smoke) process.exitCode = 1;
if (smoke) app.setPath('userData', fs.mkdtempSync(path.join(app.getPath('temp'), 'attune-test-')));
let main, widget, studio, origin, server, active = false, quitting = false;

function reveal() {
  if (!main) return;
  if (main.isMinimized()) main.restore();
  main.show();
  main.focus();
}

function createWindow(options, floating = false) {
  const win = new BrowserWindow({
    backgroundColor: '#eef3f6', autoHideMenuBar: false, ...options,
    webPreferences: {
      sandbox: true, contextIsolation: true, nodeIntegration: false,
      backgroundThrottling: false, preload: path.join(__dirname, 'preload.cjs'),
      additionalArguments: floating ? ['--attune-widget'] : [],
    },
  });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, url) => {
    if (!origin || new URL(url).origin !== origin) event.preventDefault();
  });
  return win;
}

function showFloat() {
  if (!active) return reveal();
  if (widget) return widget.show();
  const area = screen.getDisplayMatching(main.getBounds()).workArea;
  widget = createWindow({
    width: 500, height: 320, x: area.x + area.width - 525, y: area.y + 30,
    frame: false, resizable: false, show: false, alwaysOnTop: true, skipTaskbar: true,
  }, true);
  widget.setAlwaysOnTop(true, 'floating');
  if (mac) widget.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  widget.setMenuBarVisibility(false);
  widget.on('closed', () => {
    widget = null;
    if (!quitting) reveal();
  });
  widget.loadURL(origin + '/?mode=widget');
}

ipcMain.on('active', ({ sender }, value) => {
  if (sender !== main?.webContents) return;
  if (active === value) return;
  active = value;
  // Float on a new session only. Returning to the main window is sticky until the next start.
  if (active) showFloat();
  else widget?.close();
});
ipcMain.on('float', ({ sender }) => {
  if (sender === main?.webContents) showFloat();
});
// Only the main Earth renderer opens the device, even when the timer floats.
ipcMain.on('inspect-camera', ({ sender }) => {
  if (sender !== widget?.webContents || !active) return;
  widget.close();
  reveal();
  main.webContents.send('inspect-camera');
});
ipcMain.on('widget-input', ({sender}) => {
  if (sender === widget?.webContents && active) main.webContents.send('widget-input');
});
ipcMain.on('camera-notice', ({ sender }) => {
  if (sender === main?.webContents) widget?.webContents.send('camera-notice');
});
ipcMain.on('return', ({ sender }) => {
  if (sender === widget?.webContents) widget.close();
});
ipcMain.on('minimize', ({ sender }) => {
  if (sender === main?.webContents) main.minimize();
  else if (sender === widget?.webContents) widget.close();
});
ipcMain.on('fit', ({ sender }, width, height) => {
  if (sender !== widget?.webContents || !active || !Number.isFinite(width + height)) return;
  const old = widget.getBounds();
  const area = screen.getDisplayMatching(old).workArea;
  width = Math.min(area.width, Math.max(178, Math.min(540, Math.round(width))));
  height = Math.min(area.height, Math.max(180, Math.round(height)));
  const leftEdge = old.x + old.width / 2 < area.x + area.width / 2;
  const x = Math.max(area.x, Math.min(area.x + area.width - width,
    leftEdge ? old.x : old.x + old.width - width));
  const y = Math.max(area.y, Math.min(old.y, area.y + area.height - height));
  widget.setBounds({ x, y, width, height });
  if (!widget.isVisible()) {
    widget.show();
    main.hide();
  }
});

function setupMenu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(mac ? [{ role: 'appMenu' }] : []),
    { label: 'Attune', submenu: [
      { label: 'Focus', accelerator: 'CmdOrCtrl+1', click: reveal },
      { label: 'Float during session', accelerator: 'CmdOrCtrl+Shift+F', click: showFloat },
      { label: 'Study Studio', accelerator: 'CmdOrCtrl+2', click() {
        if (!origin) return;
        if (studio) return studio.show();
        studio = createWindow({ width: 1150, height: 800 });
        studio.on('closed', () => { studio = null; });
        studio.loadURL(origin + '/?mode=studio');
      }},
      { role: 'quit' },
    ]},
    { role: 'editMenu' }, { role: 'windowMenu' },
  ]));
}

function fail(message) {
  if (quitting) return;
  if (smoke && !server) { console.error(message); return app.exit(1); }
  if (smoke) { console.error(message); process.exitCode = 1; }
  else dialog.showErrorBox('Attune', message);
  active = false;
  app.quit();
}

async function start() {
  setupMenu();
  main = createWindow({ width: 1080, height: 780, minWidth: 560, minHeight: 480 });
  main.on('close', e => {
    if (quitting) return;
    e.preventDefault();
    if (widget) main.hide();
    else app.quit();
  });
  await main.loadURL('data:text/html,' + encodeURIComponent(
    '<body style="display:grid;place-content:center;height:90vh;text-align:center;color:#102b45;font:16px system-ui"><h1>Attune</h1>Starting local eye tracking…</body>'));
  if (quitting) return;
  const trusted = wc => origin && (wc === main.webContents || wc === studio?.webContents || wc === widget?.webContents)
    && wc.getURL().startsWith(origin + '/');
  session.defaultSession.setPermissionCheckHandler((wc, permission, _, details) =>
    !!trusted(wc) && permission === 'media' && details.mediaType === 'video');
  session.defaultSession.setPermissionRequestHandler((wc, permission, callback, details) =>
    callback(!!trusted(wc) && permission === 'media' && details.mediaTypes?.join() === 'video'));
  session.defaultSession.on('will-download', (event, item, wc) => {
    if (smoke || !trusted(wc)) return;
    const extension = new Map([
      [origin + '/api/earth/study.zip', 'zip'],
      [origin + '/api/earth/fatigue.pdf', 'pdf'],
      [origin + '/api/earth/fatigue.png', 'png'],
    ]).get(item.getURL());
    if (!extension) return;
    item.setSaveDialogOptions({
      title: extension === 'zip' ? 'Save study data' : 'Save fatigue report',
      defaultPath: path.join(app.getPath('downloads'), item.getFilename()),
      filters: [{ name: extension.toUpperCase(), extensions: [extension] }],
    });
    item.once('done', (_, status) => {
      if (status === 'interrupted') dialog.showErrorBox('Attune', 'Export interrupted. Please try again.');
    });
  });
  const exe = 'attune-server' + (mac ? '' : '.exe');
  const data = app.getPath('userData');
  const log = fs.openSync(path.join(data, 'server.log'), 'w');
  server = spawn(path.join(process.resourcesPath, 'attune-server', exe), [data], {
    windowsHide: true, stdio: ['pipe', 'pipe', log], cwd: data,
  });
  fs.closeSync(log);
  const timeout = setTimeout(() => fail('Startup timed out. See ' + path.join(data, 'server.log')), 150000);
  server.once('error', e => { server = null; fail(e.message); });
  server.once('exit', () => {
    clearTimeout(timeout);
    server = null;
    if (quitting) app.exit(process.exitCode || 0);
    else fail('Local service stopped. See ' + path.join(data, 'server.log'));
  });
  createInterface({ input: server.stdout }).on('line', async line => {
    const match = /^READY (127\.0\.0\.1:\d+) (\w+)$/.exec(line);
    if (!match || origin || quitting) return;
    clearTimeout(timeout);
    origin = 'http://' + match[1];
    try {
      await main.loadURL(origin + '/');
      if (smoke) await require('./smoke.cjs')(main, () => widget, match[2], origin);
    } catch (err) { fail(String(err)); }
  });
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  function focusCurrent() {
    if (widget?.isVisible() && !main?.isVisible()) widget.focus();
    else reveal();
  }
  app.on('second-instance', focusCurrent);
  app.on('activate', focusCurrent);
  app.on('before-quit', event => {
    if (quitting) { if (server) event.preventDefault(); return; }
    if (active && !smoke && dialog.showMessageBoxSync(widget || main, {
      message: 'Quit Attune and end this session?', buttons: ['Keep working', 'Quit'],
      defaultId: 0, cancelId: 0,
    }) !== 1) return event.preventDefault();
    quitting = true;
    if (server) {
      event.preventDefault();
      server.stdin.end();
      setTimeout(() => server?.kill(), 5000);
    }
  });
  app.whenReady().then(start).catch(err => fail(String(err)));
}
