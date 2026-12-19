// Build the Windows adapter before testing. Stub WebView2 messages, never touch the user's composer.
const { chromium } = require('playwright-core');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH
    ? {executablePath:process.env.CHROMIUM_PATH} : {channel:'msedge'});
  try {
    const p = await browser.newPage({viewport:{width:376,height:478}, reducedMotion:'reduce'});
    const errors = [];
    p.setDefaultTimeout(4500);
    p.on('pageerror', e => errors.push(e.message));
    await p.addInitScript(() => {
      window.collected = [];
      window.chrome.webview = {
        postMessage(msg){collected.push(msg)},
        addEventListener(name, listener){window.reply = data => listener({data})}
      };
    });
    await p.goto(pathToFileURL('.cache/go-dock/bin/web/index.html').href);
    const button = action => p.locator('[data-action=' + action + ']');
    const prompt = p.locator('.prompt');
    const result = (id,code) => p.evaluate(({id,code}) => reply({type:'draftResult',id,code}),{id,code});
    await p.evaluate(() => {
      reply({type:'host',name:'Antigravity',scale:1,dark:false});
      window.track = {title:'海风',artist:'海岛',key:'fixture',album:'海',controls:{play:true,pause:false,next:true,prev:true},liked:false,elapsed:4,duration:100,playing:false};
      reply({track});
    });
    for (const key of ['play','heart','prev','next','listen','pick']) await button(key).click();
    const first = await p.evaluate(() => collected.find(v=>v.type==='draft'));
    assert.equal(first.agent,'Antigravity');
    assert.equal(first.key,'fixture');
    assert.match(first.text,/适合接在《海风》/);
    assert(await button('pick').isDisabled());
    assert.match(await prompt.innerText(),/正在填入/);
    await result(first.id,'occupied');
    await p.evaluate(() => reply({track:{...track,elapsed:5}}));
    assert.match(await prompt.innerText(),/已保留原草稿/);
    assert((await prompt.innerText()).includes(first.text));
    await prompt.locator('button').click();
    assert(await p.evaluate(() => collected.some(v=>v.type==='copyDraft')));
    await result(first.id,'copied');
    assert.match(await prompt.innerText(),/已复制/);
    await button('discuss').click();
    const second = await p.evaluate(() => collected.filter(v=>v.type==='draft').at(-1));
    assert.match(second.text,/最想和我一起听/);
    await result(first.id,'changed');
    assert.match(await prompt.innerText(),/正在填入/);
    await p.evaluate(() => reply({type:'host',name:'',busy:false,compact:false,scale:1,dark:false}));
    await result(second.id,'filled');
    assert(await prompt.isVisible());
    assert.match(await prompt.innerText(),/已填入对话框/);
    await p.evaluate(() => reply({type:'host',name:'Antigravity',scale:1,dark:false}));
    await button('listen').click();
    await button('pick').click();
    await p.getByText('没有收到回执，请检查输入框').waitFor();
    assert(await button('pick').isEnabled());
    await p.evaluate(() => reply({type:'host',name:'',busy:true,compact:true,scale:1,dark:false}));
    assert.equal((await p.locator('.bar').boundingBox()).width,42);
    await button('details').click();
    assert.equal(await button('pick').innerText(),'起草选歌请求');
    await button('pick').click();
    const manual = await p.evaluate(() => collected.filter(v=>v.type==='draft').at(-1));
    assert.equal(manual.agent,'');
    assert.doesNotMatch(manual.text,/Antigravity/);
    await result(manual.id, 'manual');
    assert.match(await prompt.innerText(),/请复制草稿/);
    await p.evaluate(() => reply({type:'host',name:'Codex',scale:1,dark:true}));
    assert(await prompt.isHidden());
    assert.equal(await prompt.locator('.words').textContent(),'');
    await button('listen').click();
    await button('settings').click();
    await p.locator('input[value=brief]').check();
    await button('save').click();
    await button('pick').click();
    assert(await p.evaluate(()=>collected.some(e=>e.type==='music'&&e.action==='pick')));
    await p.evaluate(()=>reply({snapshot:true,error:'no-session'}));
    assert(await button('play').isDisabled());
    assert.deepEqual(errors,[]);
    console.log('PASS: draft preview, no overwrite, copy, late reply, confirmation, timeout, agent switch and local pick');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
