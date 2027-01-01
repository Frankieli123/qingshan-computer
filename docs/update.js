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
async function refresh() {
  const button = document.querySelector('#check');
  const label = document.querySelector('#status');
  button.disabled = true;
  label.textContent = '正在查询正式版…';
  const ctrl = new AbortController();
  const timeout = setTimeout(() => ctrl.abort(), 12000);
  try {
    const res = await fetch('https://api.github.com/repos/' + repo + '/releases/latest',
      {headers:{Accept:'application/vnd.github+json'},redirect:'error',credentials:'omit',cache:'no-store',signal:ctrl.signal});
    if (!res.ok) throw Error();
    const data = await res.json();
    const {version,downloads} = resolveDownloads(data);
    label.textContent = '正式版  ·  v' + version;
    document.querySelector('#when').textContent = data.published_at.slice(0,10) + ' 发布';
    for (const info of downloads) {
      const root = document.getElementById(info.id);
      const link = root.querySelector('.download');
      link.textContent = '下载 ' + (info.id === 'mac' ? 'Mac 版' : 'Windows 版') + '  ·  ' + info.mb + ' MiB';
      link.href = info.url;
      root.querySelector('details').hidden = false;
      root.querySelector('code').textContent = info.digest;
    }
  } catch {
    label.textContent = '暂时无法核实正式版，请查看发布记录。';
    document.querySelector('#when').textContent = '';
    for (const link of document.querySelectorAll('.download')) {
      link.href = historyURL;
      link.textContent = '查看发布记录 ↗';
      link.parentNode.querySelector('details').hidden = true;
    }
  } finally {
    clearTimeout(timeout);
    button.disabled = false;
  }
}
if (typeof document !== 'undefined') {
  document.querySelector('#check').addEventListener('click',refresh);
  refresh();
}
