const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const page=fs.readFileSync(__dirname+'/../docs/index.html','utf8');
assert.match(page,/<title>晴山文件连接 · 更新中心<\/title>/);
assert.match(page,/<\/svg>晴山文件连接<\/a>/);
const nodes={};
function element(name) {
  return nodes[name]??={querySelector:k=>element(name+k),addEventListener(){}};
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
  console.log("PASS update center live feed, fallback, integrity metadata and platform URLs");
})().catch(e=>{console.error(e);process.exitCode=1;});
