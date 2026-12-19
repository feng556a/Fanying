// Exercise the public demo with an isolated browser. Never print the private launch URL.
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { once } = require('node:events')
const { createInterface } = require('node:readline')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright-core')

const root = path.resolve(__dirname, '..')
const local = path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const python = process.env.QQM_TEST_PYTHON || (fs.existsSync(local) ? local : 'python')
const captures = process.env.QQM_TEST_SCREENSHOTS

async function main() {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH } : { channel: 'msedge' })
  const proc = spawn(python, ['-B', '-S', '-m', 'qqm_agent.companion', '--demo',
    '--no-browser', '--print-ready-json', '--idle-seconds', '6'], {
    cwd: path.join(root, 'src'), windowsHide: true,
    env: { ...process.env, PYTHONPATH: '', PYTHONUTF8: '1' },
    stdio: ['ignore', 'pipe', 'inherit'],
  })
  const exited = once(proc, 'exit')
  const lines = createInterface({ input: proc.stdout })
  try {
    const [line] = await Promise.race([
      once(lines, 'line'), exited.then(() => { throw Error('Demo exited before it was ready') }),
    ])
    const ready = JSON.parse(line)
    assert(ready.ok && ready.demo && ready.host.startsWith('127.0.0.1:'))
    const origin = 'http://' + ready.host
    const page = await browser.newPage({ viewport: { width: 1420, height: 870 }, reducedMotion: 'reduce' })
    const errors = []
    const requests = new Set()
    page.on('pageerror', error => errors.push(error.message))
    page.setDefaultTimeout(6000)
    await page.route('**/*', route => {
      const url = new URL(route.request().url())
      if (url.origin !== origin) {
        errors.push('unexpected external request')
        return route.abort()
      }
      requests.add(url.pathname)
      return route.continue()
    })
    const shot = async name => {
      if (!captures) return
      fs.mkdirSync(captures, { recursive: true })
      await page.screenshot({ path: path.join(captures, name + '.png'), animations: 'disabled' })
    }
    const waitText = (selector, text) => page.locator(selector).filter({ hasText: text }).first().waitFor()
    await page.goto(ready.url)
    await waitText('#playing', '末班渡轮')
    await waitText('#shelfCount', '共 8 首')
    assert(!page.url().includes('#'))
    assert(await page.locator('#demoBanner').isVisible())
    assert(await page.locator('#manage').isHidden())
    assert(await page.locator('#autoTags').isHidden())
    await shot('room')
    await page.click('#demoHelp')
    await waitText('#modalTitle', '交换')
    await page.click('#close')
    await page.click('#offer')
    await waitText('#shelfCount', '共 9 首')
    await page.click('[data-filter="learned"]')
    await waitText('#shelf', '末班渡轮')
    await page.click('#discoverBtn')
    await page.waitForSelector('.discover-card')
    assert.equal(await page.locator('.discover-card').count(), 6)
    const first = page.locator('.discover-card').first()
    const title = await first.locator('.discover-title').innerText()
    await first.getByText('放上唱盘').click()
    await page.click('#play')
    await waitText('#playing', title)
    assert(await page.locator('#playConfirm').isHidden())
    assert.equal(await page.locator('a[href]').count(), 0)
    await first.getByText('喜欢并收架').click()
    await waitText('#shelfCount', '共 10 首')
    await waitText('#shelf', title)
    await page.click('[data-tab="review"]')
    await waitText('#evolutionStatus', '近 7 天 6 次')
    await waitText('#shelfGrowthBox', '共 10 首')
    if (captures) {
      await page.locator('#toast').waitFor({ state: 'hidden' })
      await shot('review')
    }
    await page.click('[data-tab="memory"]')
    await page.click('[data-mfilter="work"]')
    await waitText('#history', '片头试剪')
    assert.equal(await page.locator('#history .memory-item').count(), 1)
    await page.click('[data-tab="room"]')
    await page.click('#themeToggle')
    await page.setViewportSize({ width: 380, height: 844 })
    await page.locator('#toast').waitFor({ state: 'hidden' })
    for (const tab of ['review', 'memory', 'room']) {
      await page.click('[data-tab="' + tab + '"]')
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), tab)
    }
    await shot('mobile')
    // A browser may restore a hidden checkbox from an earlier form session.
    await page.locator('#autoTags').evaluate(box => { box.checked = true })
    await page.click('#modeSwitch [data-mode="personal"]')
    await waitText('#sampleBadge', '个人陪听采样中')
    await page.click('#modeSwitch [data-mode="off"]')
    await waitText('#sampleBadge', '只读未记录')
    assert(requests.has('/simulate') && requests.has('/discover'))
    for (const op of ['/login', '/likes', '/poll', '/play', '/match', '/enrich']) assert(!requests.has(op))
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
    const [code] = await exited
    assert.equal(code, 0)
  }
  console.log('PASS: offline exchange, silent simulation, shelf growth, weekly review and 380px layout')
}

main().catch(error => {
  console.error(String(error.stack).replace(/#[\w-]{32,}/g, '#[redacted]'))
  process.exitCode = 1
})
