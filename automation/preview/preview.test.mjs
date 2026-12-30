import test from 'node:test';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import assert from 'node:assert/strict';
import {monthFromDate,latestCsvMonth,monthLabel,imageName,updateSharingImages,captureHtml} from './preview.mjs';

test('monthly dates support dashboard CSV formats and ignore empty trailing rows',()=>{
  for(const raw of ['2026-10','2026m10','2026-10-01T12:00:00Z','801']) assert.equal(monthFromDate(raw),'2026-10');
  assert.equal(latestCsvMonth('date,value\r\n2026m9,1\r\n2026m10,2\r\n2026m11,\r\n'),'2026-10');
  assert.equal(monthLabel('2026-10'),'October 2026');
  assert.throws(()=>monthFromDate('2026m13'));
  assert.throws(()=>latestCsvMonth('date,value\n2026m10,\n'));
});

test('new image bytes get a fresh immutable filename',()=>{
  const a=imageName(Buffer.from('October'));
  assert.equal(a,imageName(Buffer.from('October')));
  assert.notEqual(a,imageName(Buffer.from('November')));
  assert.match(a,/^preview-[a-f0-9]{20}\.png$/);
});

test('sharing metadata changes without altering public app code or body',()=>{
  const html='<head><meta property="og:image" content="old"><meta property="og:image:alt" content="October 2026"><meta name="twitter:image" content="old"></head><body><canvas></canvas><script>const x=1;</script></body>';
  const output=updateSharingImages(html,'https://example.com/preview-new.png','Supply & Demand — data through November 2026');
  assert.equal(output.split('<body')[1],html.split('<body')[1]);
  assert.equal((output.match(/https:\/\/example.com\/preview-new.png/g)||[]).length,2);
  assert(output.includes('Supply &amp; Demand — data through November 2026'));
  assert(!output.includes('October 2026'));
  assert.throws(()=>updateSharingImages('<body>no tags</body>','url'));
});

test('capture uses fresh CSV month and escaped title, not hard-coded metadata',()=>{
  const html='<head></head><body><script data-goatcounter="count" src="external"></script></body>';
  const output=captureHtml(html,{title:'Supply & Demand',caption:'Headline'},'2026-11');
  assert(output.includes('November 2026'));
  assert(output.includes('Supply &amp; Demand'));
  assert(!output.includes('data-goatcounter'));
});

test('only normal production visits load this dashboard’s counter',()=>{
  const html=readFileSync(new URL('../../ism_webapp.html',import.meta.url),'utf8');
  const source=html.match(/<script id="dashboard-analytics">([\s\S]*?)<\/script>/)?.[1];
  assert.ok(source);
  assert.doesNotMatch(html,/<script\b[^>]*\bsrc=["'][^"']*(?:gc\.zgo\.at|goatcounter\.com)/i);
  function visit(hostname,webdriver,optOut,blocked=false) {
    const scripts=[];
    runInNewContext(source,{
      location:{hostname}, navigator:{webdriver},
      localStorage:{getItem(key){
        assert.equal(key,'skipgc');
        if(blocked) throw new Error('Storage disabled');
        return optOut?'t':null;
      }},
      document:{createElement:()=>({dataset:{}}),head:{append:s=>scripts.push(s)}}
    });
    return scripts;
  }
  assert.deepEqual(visit('localhost',false,false),[]);
  for(const host of ['econheatmap.org','www.econheatmap.org','adamshap.github.io']){
    assert.deepEqual(visit(host,true,false),[]);
    assert.deepEqual(visit(host,true,false,true),[]);
    assert.deepEqual(visit(host,false,true),[]);
    for(const blocked of [false,true]){
      const scripts=visit(host,false,false,blocked);
      assert.equal(scripts.length,1);
      assert.equal(scripts[0].src,'https://gc.zgo.at/count.js');
      assert.equal(scripts[0].dataset.goatcounter,'https://ismi.goatcounter.com/count');
    }
  }
  const preview=captureHtml(html,{title:'Dashboard',caption:'Headline'},'2026-11');
  assert.doesNotMatch(preview,/gc\.zgo\.at|goatcounter\.com/);
});
