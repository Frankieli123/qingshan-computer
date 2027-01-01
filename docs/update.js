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
    return {id, url, name, size:a.size, digest:a.digest.slice(7), mb:(a.size/1048576).toFixed(1)};
  });
  return {version, downloads};
}
// Last verified public release. Render immediately, even if the GitHub API is unavailable.
const baseline = {
  "tag_name": "v4.5.3",
  "draft": false,
  "prerelease": false,
  "published_at": "2027-01-01T16:22:41Z",
  "assets": [
    {
      "name": "Qingshan-Mac-4.5.3.pkg",
      "size": 667437,
      "state": "uploaded",
      "digest": "sha256:a3781fc65020bcade11ae7483d622a1608108db6f3fd0dd7f54d2dc798e7f216",
      "browser_download_url": "https://github.com/Frankieli123/qingshan-computer/releases/download/v4.5.3/Qingshan-Mac-4.5.3.pkg"
    },
    {
      "name": "Qingshan-Windows-4.5.3-Setup.exe",
      "size": 12374833,
      "state": "uploaded",
      "digest": "sha256:8dab44e7fe041478a8dc08b0a492e80b834fd514481273939c22582bcb1d29aa",
      "browser_download_url": "https://github.com/Frankieli123/qingshan-computer/releases/download/v4.5.3/Qingshan-Windows-4.5.3-Setup.exe"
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
    const alt=root.querySelector('.alternate');
    alt.href=mirror+'v'+version+'/'+info.name;
    alt.hidden=numeric(version)<numeric('4.5.1');
    root.querySelector('details').hidden = false;
    root.querySelector('code').textContent = info.digest;
  }
}
const mirror='https://raw.githubusercontent.com/'+repo+'/updates/';
const numeric=v=>v.split('.').reduce((n,part)=>n*1000000n+BigInt(part),0n);
let verified=baseline;
async function refresh() {
  const button=document.querySelector('#check');
  button.disabled=true;
  button.textContent='检查中…';
  const ctrl=new AbortController();
  const timeout=setTimeout(()=>ctrl.abort(),7000);
  const sources=[
    ['GitHub','https://api.github.com/repos/'+repo+'/releases/latest'],
    ['更新中心','./latest.json'],
    ['备用清单',mirror+'latest.json']
  ];
  try {
    const replies=await Promise.allSettled(sources.map(async ([label,url])=>{
      const res=await fetch(url,{redirect:'error',credentials:'omit',cache:'no-store',signal:ctrl.signal});
      if(!res.ok)throw Error('HTTP '+res.status);
      const data=await res.json();
      if(typeof data.published_at!=='string')throw Error('date');
      return {label,data,...resolveDownloads(data)};
    }));
    const results=replies.filter(r=>r.status==='fulfilled').map(r=>r.value);
    results.push({label:'已核验版本',data:verified,...resolveDownloads(verified)});
    const top=results.reduce((a,b)=>numeric(b.version)>numeric(a.version)?b:a);
    const same=results.filter(k=>k.version===top.version);
    if(same.some(k=>k.downloads.some((asset,i)=>asset.digest!==top.downloads[i].digest||asset.size!==top.downloads[i].size))){
      document.querySelector('#status').textContent='同一版本的校验信息不一致';
      document.querySelector('#when').textContent='已暂停下载，请查看发布记录';
      for(const id of ['mac','pc']){
        const root=document.getElementById(id);
        root.querySelector('.download').removeAttribute('href');
        root.querySelector('.download').textContent='下载已暂停';
        root.querySelector('.alternate').hidden=true;
        root.querySelector('details').hidden=true;
      }
      return;
    }
    verified=top.data;
    show(verified,top.label==='GitHub'?'最新正式版':top.label);
    const primary=replies[0];
    if(top.label==='已核验版本'){
      document.querySelector('#when').textContent='未取得更新的清单，显示上次核验结果';
    }else if(top.label!=='GitHub'){
      const reason=primary.status==='rejected'?String(primary.reason?.message):'';
      document.querySelector('#when').textContent=(/^HTTP [0-9]{3}$/.test(reason)?'GitHub '+reason+' · ':'')+'已通过'+top.label+'核对版本';
    }
  }finally{
    clearTimeout(timeout);
    button.disabled=false;
    button.textContent='重新检查';
  }
}
if(typeof document!=='undefined'){
  show(verified,'已核验版本');
  document.querySelector('#check').addEventListener('click',refresh);
  refresh();
}
