import { packager } from '@electron/packager';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';

const mac = process.platform === 'darwin';
const target = process.platform + '-' + process.arch;
const version = '45.8.2';
const hashes = {
  'darwin-arm64': '4b70082b29acbb746d1a0d4f20290ca7f988f2c07a29a2082b2b3b88bac79b1e',
  'win32-x64': '995589212d0daceb6e37e828dcc565765c343aba9bf2b7acbc4f912c8b1be3b3',
};
if (!hashes[target]) throw Error('Build on Apple Silicon or Windows x64');
const zip = 'electron-v' + version + '-' + target + '.zip';
const file = path.resolve('build', zip);
if (!fs.existsSync(file)) execFileSync('curl', ['-fL', '--retry', '3', '-o', file,
  'https://github.com/electron/electron/releases/download/v' + version + '/' + zip]);
if (createHash('sha256').update(fs.readFileSync(file)).digest('hex') !== hashes[target])
  throw Error('Invalid Electron archive: ' + file);
const source = 'build/ui';
fs.mkdirSync(source, {recursive: true});
for (const name of ['package.json', 'main.cjs', 'preload.cjs', 'smoke.cjs', 'acceptance.cjs'])
  fs.copyFileSync('desktop/' + name, source + '/' + name);
const icon = path.resolve('build/Attune' + (mac ? '.icns' : '.ico'));
const earth = 'static/earth-day.png';
if (mac) {
  const dir = 'build/Attune.iconset';
  fs.mkdirSync(dir, {recursive:true});
  for (const size of [16,32,128,256,512]) for (const scale of [1,2]) {
    const pixels = String(size * scale);
    const name = 'icon_' + size + 'x' + size + (scale === 2 ? '@2x' : '') + '.png';
    execFileSync('sips', ['-z', pixels, pixels, earth, '--out', path.join(dir, name)]);
  }
  execFileSync('iconutil', ['-c', 'icns', dir, '-o', icon]);
} else {
  const png = fs.readFileSync(earth);
  const header = Buffer.from([0,0,1,0,1,0,168,168,0,0,1,0,32,0,0,0,0,0,22,0,0,0]);
  header.writeUInt32LE(png.length,14);
  fs.writeFileSync(icon, Buffer.concat([header,png]));
}
const [out] = await packager({
  dir: source, name: 'Attune', out: 'dist', overwrite: true, prune: false,
  appBundleId: 'org.attune.focus', electronVersion: version, electronZipDir: path.resolve('build'),
  asar: true, icon,
  extendInfo: { LSMinimumSystemVersion: '14.5', NSCameraUsageDescription: 'Attune processes eye movement locally when you enable the camera.' },
});
// Keep PyInstaller's relative dylib links portable across computers.
const resources = mac ? 'Attune.app/Contents/Resources' : 'resources';
fs.cpSync('dist/attune-server', path.join(out, resources, 'attune-server'),
  { recursive: true, verbatimSymlinks: true });
if (mac) {
  const bundle = path.join(out, 'Attune.app');
  execFileSync('codesign', ['--force', '--deep', '--sign', '-', bundle], {stdio:'inherit'});
  execFileSync('codesign', ['--verify', '--deep', '--strict', bundle], {stdio:'inherit'});
}
console.log(out);
