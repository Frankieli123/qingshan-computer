const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const page=fs.readFileSync(__dirname+'/../docs/index.html','utf8');
assert.match(page,/<title>晴山文件连接 · 更新中心<\/title>/);
assert.match(page,/<\/svg>晴山文件连接<\/a>/);
const nodes={};
function element(name) {
  return nodes[name]??={querySelector:k=>element(name+k),addEventListener(){},removeAttribute(k){delete this[k]}};
}
const context=vm.createContext({setTimeout,clearTimeout,AbortController,fetch:async()=>{throw Error("offline");}});
vm.runInContext(fs.readFileSync(__dirname+'/../docs/update.js','utf8'),context);
const valid=JSON.parse(vm.runInContext('JSON.stringify(baseline)',context));
(async()=>{
  assert.equal(context.resolveDownloads(valid).downloads.length,2);
  for(const patch of [{draft:true},{prerelease:true},{tag_name:'v01.0.0'},{assets:[]}]){
    assert.throws(()=>context.resolveDownloads({...valid,...patch}));
  }
  const wrong=JSON.parse(JSON.stringify(valid));
  wrong.assets[0].browser_download_url='https://example.org/wrong.pkg';
  assert.throws(()=>context.resolveDownloads(wrong));
  context.document={querySelector:element,getElementById:element};
  await context.refresh();
  assert.equal(nodes['mac.download'].href,valid.assets[0].browser_download_url);
  assert.equal(nodes['pc.download'].href,valid.assets[1].browser_download_url);
  assert.match(nodes['#status'].textContent,/已核验/);
  context.fetch=async()=>({ok:true,json:async()=>valid});
  await context.refresh();
  assert.match(nodes['#status'].textContent,/最新/);
  const v=JSON.parse(JSON.stringify(valid).replaceAll(valid.tag_name.slice(1),'4.10.0'));
  context.fetch=async url=>url.includes('api.github.com')?{ok:false,status:403}:{ok:true,json:async()=>v};
  await context.refresh();
  assert.match(nodes['#when'].textContent,/403/);
  assert.match(nodes['#status'].textContent,/4\.10\.0/);
  assert.equal(nodes['mac.alternate'].href,'https://raw.githubusercontent.com/Frankieli123/qingshan-computer/updates/v4.10.0/Qingshan-Mac-4.10.0.pkg');
  assert.equal(nodes['pc.alternate'].hidden,false);
  context.fetch=async()=>({ok:true,json:async()=>valid});
  await context.refresh();
  assert.match(nodes['#status'].textContent,/4\.10\.0/);
  const conflict=JSON.parse(JSON.stringify(v));
  conflict.assets[0].size++;
  context.fetch=async()=>({ok:true,json:async()=>conflict});
  await context.refresh();
  assert.match(nodes['#status'].textContent,/不一致/);
  assert.equal(nodes['mac.download'].href,undefined);
  assert.equal(nodes['pc.alternate'].hidden,true);
  console.log("PASS update center live feed, fallback, integrity metadata and platform URLs");
})().catch(e=>{console.error(e);process.exitCode=1;});
