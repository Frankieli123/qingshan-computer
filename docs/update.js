'use strict';
const repo = 'Frankieli123/qingshan-computer';
const historyURL = 'https://github.com/' + repo + '/releases';
function resolveDownloads(meta) {
  if (!meta || meta.draft !== false || meta.prerelease !== false ||
      !/^v(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}$/.test(meta.tag_name)) throw Error();
  const version = meta.tag_name.slice(1);
  const packages = {mac: 'Qingshan-Mac-' + version + '.pkg', pc: 'Qingshan-Windows-' + version + '-Setup.exe'};
  const downloads = Object.entries(packages).map(([id, name]) => {
    const matches = meta.assets.filter(a => a.name === name);
    const a = matches[0];
    const url = historyURL + '/download/' + meta.tag_name + '/' + name;
    if (matches.length !== 1 || a.browser_download_url !== url || a.state !== 'uploaded' ||
        !Number.isSafeInteger(a.size) || a.size <= 0 || a.size > 96 * 1024 * 1024 ||
        !/^sha256:[a-f0-9]{64}$/.test(a.digest)) throw Error();
    return {id, url, digest:a.digest.slice(7), mb:(a.size/1048576).toFixed(1)};
  });
  return {version, downloads};
}
// Last verified public release. Render immediately, even if the GitHub API is unavailable.
const baseline = {
  "tag_name": "v4.4.0",
  "draft": false,
  "prerelease": false,
  "published_at": "2027-01-01",
  "assets": [
    {
      "name": "Qingshan-Mac-4.4.0.pkg",
      "size": 532777,
      "state": "uploaded",
      "digest": "sha256:575d8dbfead7560b3bd0d5329aaf0effbaab3f77e58123b356f2cdd0a4b59c0b",
      "browser_download_url": "https://github.com/Frankieli123/qingshan-computer/releases/download/v4.4.0/Qingshan-Mac-4.4.0.pkg"
    },
    {
      "name": "Qingshan-Windows-4.4.0-Setup.exe",
      "size": 12372677,
      "state": "uploaded",
      "digest": "sha256:da8a0b833f5b178adea0c80074b9a01366b300a9a9a960cb460bdf2a6c3573dd",
      "browser_download_url": "https://github.com/Frankieli123/qingshan-computer/releases/download/v4.4.0/Qingshan-Windows-4.4.0-Setup.exe"
    }
  ]
};
function show(data, caption) {
  const {version,downloads} = resolveDownloads(data);
  document.querySelector('#status').textContent = caption + '  ·  v' + version;
  document.querySelector('#when').textContent = data.published_at.slice(0,10) + ' 发布';
  for (const info of downloads) {
    const root = document.getElementById(info.id);
    const link = root.querySelector('.download');
    link.textContent = '下载 ' + (info.id === 'mac' ? 'Mac 版' : 'Windows 版') + '  ·  ' + info.mb + ' MiB';
    link.href = info.url;
    root.querySelector('details').hidden = false;
    root.querySelector('code').textContent = info.digest;
  }
}
let verified = baseline;
async function refresh() {
  const button = document.querySelector('#check');
  button.disabled = true;
  button.textContent = '检查中…';
  const ctrl = new AbortController();
  const timeout = setTimeout(() => ctrl.abort(), 8000);
  try {
    const res = await fetch('https://api.github.com/repos/' + repo + '/releases/latest',
      {redirect:'error',credentials:'omit',signal:ctrl.signal});
    if (!res.ok) throw Error();
    const data = await res.json();
    const candidate = resolveDownloads(data);
    const numeric = v => v.split('.').reduce((n, part) => n * 1000000n + BigInt(part), 0n);
    if(numeric(candidate.version) < numeric(resolveDownloads(verified).version)) throw Error();
    show(data,'最新正式版');
    verified=data;
  } catch {
    show(verified,'已核验版本');
    document.querySelector('#when').textContent='未能实时查询，显示上次核验结果';
  } finally {
    clearTimeout(timeout);
    button.disabled=false;
    button.textContent='重新检查';
  }
}
if (typeof document !== 'undefined') {
  show(verified,'已核验版本');
  document.querySelector('#check').addEventListener('click',refresh);
  refresh();
}
