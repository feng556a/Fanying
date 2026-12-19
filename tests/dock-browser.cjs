// Run from the project root with playwright-core and an installed Chromium browser.
const { chromium } = require('playwright-core');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH
    ? {executablePath: process.env.CHROMIUM_PATH} : {channel: 'msedge'});
  try {
    const page = await browser.newPage({viewport: {width: 1200, height: 900}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(4000);
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    page.on('request', req => { if (!req.url().startsWith('file:')) errors.push(req.url()); });
    await page.goto(pathToFileURL('docs/xiya-dock-preview.html').href);
    const dock = page.locator('xiya-dock');
    const button = name => dock.locator('[data-action=' + name + ']');
    const caption = dock.locator('.scene bdi');
    const note = dock.locator('p');
    const card = dock.locator('#card');
    const agent = page.locator('#agent');
    const composer = page.locator('.composer');
    const original = await composer.boundingBox();
    const settings = async (alias, mode) => {
      await button('settings').click();
      await dock.locator('.prefs input[autocomplete]').fill(alias);
      await dock.locator('input[value=' + mode + ']').check();
      await button('save').click();
    };

    await button('listen').click();
    assert.equal(await caption.innerText(), 'Codex · 陪听');
    const firstLine = await note.innerText();
    await settings('海风', 'chat');
    assert.equal(await button('pick').innerText(), '让 海风 选一首');
    await button('discuss').click();
    assert.match(await composer.innerText(), /海风，《晴天》/);
    assert.deepEqual(await composer.boundingBox(), original);
    await agent.selectOption('personal');
    assert.equal(await caption.innerText(), '小岛 · 陪听');
    assert.doesNotMatch(await composer.innerText(), /海风/);
    assert.notEqual(await note.innerText(), firstLine);
    const oldAgent = await dock.evaluate(el => el.setComment({
      agentId:'codex', trackKey:'demo-0', text:'wrong-agent'
    }));
    assert.equal(oldAgent, false);
    await settings('风铃', 'quiet');
    assert(await note.isHidden() && await button('pick').isHidden() && await button('discuss').isHidden());
    await agent.selectOption('codex');
    assert.equal(await caption.innerText(), '海风 · 陪听');
    assert.equal(await note.innerText(), firstLine);
    await page.reload();
    await button('listen').click();
    assert.equal(await caption.innerText(), '海风 · 陪听');
    await settings('海风', 'brief');
    assert.match(await note.innerText(), /叶惠美/);
    assert(await button('pick').isVisible() && await button('discuss').isHidden());
    await button('settings').click();
    await button('reset').click();
    assert.equal(await caption.innerText(), 'Codex · 陪听');
    assert.equal(await note.innerText(), firstLine);
    await agent.selectOption('unnamed');
    assert.equal(await caption.innerText(), '一起听');
    assert.equal(await button('pick').innerText(), '换首推荐');
    assert(await button('discuss').isHidden());
    await agent.selectOption('claude');
    await settings('  <b>海鸥</b>  ', 'chat');
    assert.equal(await caption.textContent(), '<b>海鸥</b> · 陪听');
    assert.equal(await caption.locator('b').count(), 0);
    await button('next').click();
    const oldTrack = await dock.evaluate(el => el.setComment({
      agentId:'claude', trackKey:'demo-0', text:'wrong-track'
    }));
    assert.equal(oldTrack, false);
    assert.doesNotMatch(await note.innerText(), /wrong-/);
    await button('settings').click();
    await page.keyboard.press('Escape');
    assert(await card.isVisible() && await dock.locator('.prefs').isHidden());
    await page.keyboard.press('Escape');
    assert(await card.isHidden());
    await page.locator('#dark').click();
    for (const width of [1200, 560, 390, 330, 290, 230]) {
      await page.setViewportSize({width, height:800});
      await button('listen').click();
      await button('settings').click();
      assert((await card.boundingBox()).y > 0);
      assert(await card.evaluate(el => el.scrollWidth <= el.clientWidth));
      assert(await dock.locator('.bar').evaluate(el => el.scrollWidth <= el.clientWidth));
      await button('close').click();
    }
    assert.deepEqual(errors, []);
    console.log('Dock profiles, interaction modes, draft, isolation and layout passed.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
