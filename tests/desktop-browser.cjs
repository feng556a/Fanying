// Verify the unified desktop UI (main window, mini 460x100, qqmusic/local/demo engines, WebView2 bridge).
// Runs entirely offline against an isolated local HTTP mock server — never touches real accounts, network or players.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { chromium } = require('playwright-core')

const root = path.resolve(__dirname, '..')
const webDir = path.join(root, 'src', 'qqm_agent', 'companion', 'web')
const captures = process.env.QQM_TEST_SCREENSHOTS || ''
const TOKEN = 'desktop-test-token-0123456789abcdef0123456789'

const ASSETS = {
  '/': ['index.html', 'text/html; charset=utf-8'],
  '/app.js': ['app.js', 'text/javascript; charset=utf-8'],
  '/style.css': ['style.css', 'text/css; charset=utf-8'],
  '/xiya-dock.js': ['xiya-dock.js', 'text/javascript; charset=utf-8'],
  '/xiya-dock.css': ['xiya-dock.css', 'text/css; charset=utf-8'],
  '/tide.svg': ['tide.svg', 'image/svg+xml; charset=utf-8'],
}

function baseState(overrides = {}) {
  const shelf = [
    { key: 'k-seed-1', title: '晴天', artist: '周杰伦', album: '叶惠美', genre: 'Pop', language: '国语', mid: '0039MnYb0qxYhV', learned: false },
    { key: 'k-seed-2', title: 'First Love', artist: '宇多田光', album: 'First Love', genre: 'Pop', language: '日语', mid: '001testmid0002', learned: false },
  ]
  const picks = shelf.map((s, i) => ({
    ...s,
    score: 10 - i,
    bridge: '来自陪听唱片架',
    reason: '示例选曲理由，温和耐听。',
    url: overrides.demo || overrides.engine === 'local' ? null : 'https://y.qq.com/n/ryqq/songDetail/' + s.mid,
  }))
  const win = { plays: 6, distinct: 4, together: 3, artists: [{ name: '周杰伦', count: 3 }], genres: [{ name: 'Pop', count: 5 }], languages: [{ name: '国语', count: 4 }], tagged: 5, late: 1, most: { title: '晴天', count: 3 } }
  return {
    desktop: true,
    demo: false,
    engine: 'qqmusic',
    capabilities: ['search', 'now', 'control', 'play', 'launch', 'library'],
    companion_name: '音乐搭子',
    context: null,
    page: 1,
    total: 1,
    history: [
      { id: 1, key: 'k-seed-1', at: Math.floor(Date.now() / 1000) - 3600, title: '晴天', artist: '周杰伦', album: '叶惠美', genre: 'Pop', language: '国语', origin: 'together', context: 'personal', note: '雨后散步' },
    ],
    choices: [],
    shelf,
    picks,
    discoveries: [],
    report: {
      today: win, week: win, previous: win, month: win, all: win,
      observation: '近七天常听周杰伦。',
      evolution: { status: 'ready', week_plays: 6, previous_plays: 6, summary: '口味稳定。', emerging_artists: [], fading_artists: [], language_shifts: [], genre_shifts: [], shelf_growth: { seed: 2, from_offer: 0, from_discover: 0, total: 2, recent_additions: [] } },
      discoveries_count: 0, excluded_work: 0, favorites: 0, likes: 0,
      liked_artists: [], collection: 2, mutual: 0, overlap_percent: null, offered: 0,
    },
    ...overrides,
  }
}

function createMockServer(handler) {
  const server = http.createServer((req, res) => {
    const pathname = (req.url || '/').split('?')[0]
    if (req.method === 'GET' && ASSETS[pathname]) {
      const [file, mime] = ASSETS[pathname]
      const body = fs.readFileSync(path.join(webDir, file))
      res.writeHead(200, {
        'Content-Type': mime,
        'Cache-Control': 'no-store',
        'Content-Security-Policy': "default-src 'self'; img-src data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
      })
      res.end(body)
      return
    }
    if (req.method === 'POST') {
      if (req.headers['x-room'] !== TOKEN) {
        res.writeHead(403)
        res.end()
        return
      }
      let raw = ''
      req.on('data', chunk => { raw += chunk })
      req.on('end', () => {
        try {
          const payload = raw ? JSON.parse(raw) : {}
          const result = handler(pathname.slice(1), payload)
          res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
          res.end(JSON.stringify(result))
        } catch (err) {
          res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
          res.end(JSON.stringify({ ok: false, message: err.message, code: err.code || 'INTERNAL_ERROR' }))
        }
      })
      return
    }
    res.writeHead(404)
    res.end()
  })
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve(server)))
}

async function createDesktopPage(browser, origin, viewport = { width: 1280, height: 820 }) {
  const page = await browser.newPage({ viewport, reducedMotion: 'reduce' })
  const errors = []
  const posted = []
  page.setDefaultTimeout(6000)
  page.on('pageerror', err => errors.push('pageerror: ' + err.message))
  page.on('console', msg => { if (msg.type() === 'error') errors.push('console.error: ' + msg.text()) })
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) {
      errors.push('external request: ' + url.href)
      return route.abort()
    }
    return route.continue()
  })
  await page.exposeFunction('__recordPost', msg => posted.push(msg))
  await page.addInitScript(() => {
    const listeners = []
    window.__pushHostMessage = data => {
      for (const fn of listeners) fn({ data })
    }
    window.chrome = {
      webview: {
        postMessage(msg) { window.__recordPost(msg) },
        addEventListener(type, fn) { if (type === 'message') listeners.push(fn) },
      },
    }
  })
  return { page, errors, posted }
}

async function snap(page, name) {
  if (!captures) return
  fs.mkdirSync(captures, { recursive: true })
  await page.screenshot({ path: path.join(captures, name + '.png'), animations: 'disabled' })
}

async function runQqMusicScenario(browser) {
  const calls = []
  let companionName = '音乐搭子'
  let nowTrack = null
  let nowCode = 'PLAYER_NOT_RUNNING'
  let nowMsg = '未检测到 QQ 音乐进程'

  const searchCatalog = [
    { key: 'k-seed-1', title: '晴天', artist: '周杰伦', album: '叶惠美', mid: '0039MnYb0qxYhV', url: 'https://y.qq.com/n/ryqq/songDetail/0039MnYb0qxYhV' },
    { key: 'k-q-2', title: '稻香', artist: '周杰伦', album: '魔杰座', mid: '003aAYrm3GE0Ac' },
  ]
  const playlistTracks = [
    { key: 'k-pl-1', title: '七里香', artist: '周杰伦', album: '七里香', mid: '004Z8Ihr0JIu5s' },
  ]

  const server = await createMockServer((action, payload) => {
    calls.push({ action, payload })
    if (action === 'state') {
      return { ok: true, data: baseState({ companion_name: companionName }) }
    }
    if (action === 'now') {
      return { ok: true, data: { current: nowTrack, message: nowTrack ? null : nowMsg, code: nowTrack ? null : nowCode, context: null, added: null, enrich: false } }
    }
    if (action === 'control') {
      if (payload.action === 'launch') {
        nowTrack = { key: 'k-seed-1', title: '晴天', artist: '周杰伦', album: '叶惠美', status: 'playing', position_ms: 82000, end_ms: 269000, controls: { play: true, pause: true, next: true, prev: true } }
        nowCode = null
      } else if (payload.action === 'pause' && nowTrack) {
        nowTrack = { ...nowTrack, status: 'paused' }
      } else if (payload.action === 'play' && nowTrack) {
        nowTrack = { ...nowTrack, status: 'playing' }
      } else if (payload.action === 'next') {
        nowTrack = { key: 'k-q-2', title: '稻香', artist: '周杰伦', album: '魔杰座', status: 'playing', position_ms: 15000, end_ms: 223000, controls: { play: true, pause: true, next: true, prev: true } }
      }
      return { ok: true, data: { status: 'accepted', action: payload.action } }
    }
    if (action === 'search') {
      return { ok: true, data: { items: searchCatalog.filter(i => !payload.query || i.title.includes(payload.query) || i.artist.includes(payload.query)) } }
    }
    if (action === 'playlists') {
      return { ok: true, data: { items: [{ id: 'pl-1', name: '夏日夜行' }, { id: 'pl-2', name: '工作背景' }] } }
    }
    if (action === 'playlist') {
      return { ok: true, data: { items: playlistTracks } }
    }
    if (action === 'play-result') {
      const found = [...searchCatalog, ...playlistTracks].find(i => i.key === payload.key)
      assert(payload.confirm === true, 'play-result must pass confirm:true')
      nowTrack = { ...found, status: 'playing', position_ms: 1000, end_ms: 240000, controls: { play: true, pause: true, next: true, prev: true } }
      return { ok: true, data: { played: true } }
    }
    if (action === 'settings') {
      companionName = payload.name || '音乐搭子'
      return { ok: true, data: { companion_name: companionName } }
    }
    return { ok: true, data: {} }
  })

  const origin = `http://127.0.0.1:${server.address().port}`
  const { page, errors, posted } = await createDesktopPage(browser, origin)
  try {
    await page.goto(`${origin}/?desktop=1#${TOKEN}`)
    await page.locator('#engineNotice').waitFor({ state: 'visible' })
    assert(!page.url().includes('#'), 'hash token must be stripped')
    assert(page.url().includes('desktop=1'), 'desktop query must be preserved')
    assert(posted.some(m => m.action === 'ready'), 'must post ready to desktop host')
    await page.evaluate(() => window.__pushHostMessage({ type: 'mode', mini: false }))

    // Browsing with the player absent must never start a client or open an external page.
    await page.locator('#engineNoticeActions button', { hasText: '浏览曲库' }).click()
    await page.fill('#searchInput', '晴天')
    await page.click('#searchSubmit')
    const offlineRow = page.locator('.track-row', { hasText: '晴天' })
    await offlineRow.waitFor({ state: 'visible' })
    assert.equal(await offlineRow.locator('a').getAttribute('href'), searchCatalog[0].url)
    assert.equal(await offlineRow.locator('a').getAttribute('rel'), 'noreferrer')
    assert.equal(await offlineRow.locator('button').count(), 0)
    assert(!calls.some(c => ['control', 'play', 'play-result', 'playlists', 'login', 'likes'].includes(c.action)))
    assert(!posted.some(m => m.action === 'switch'))
    await snap(page, 'desktop-browse-only')
    await page.click('[data-tab="room"]')

    // Click launch QQ Music from actionable notice
    await page.locator('#engineNoticeActions button', { hasText: '启动 QQ 音乐' }).click()
    await page.locator('#dockTitle', { hasText: '晴天' }).waitFor({ state: 'visible' })
    assert(await page.locator('#engineNotice').isHidden())
    await snap(page, 'desktop-qq-main')

    // Explore: playlists & search + play-result
    await page.click('[data-tab="explore"]')
    await page.click('#refreshPlaylistsBtn')
    await page.locator('.playlist-chip', { hasText: '夏日夜行' }).waitFor({ state: 'visible' })
    await page.locator('.playlist-chip', { hasText: '夏日夜行' }).click()
    await page.locator('.track-row', { hasText: '七里香' }).waitFor({ state: 'visible' })
    await page.click('#backToSearchBtn')
    await page.fill('#searchInput', '稻香')
    await page.click('#searchSubmit')
    const row = page.locator('.track-row', { hasText: '稻香' })
    await row.waitFor({ state: 'visible' })
    await snap(page, 'desktop-qq-explore')
    await row.locator('button', { hasText: '播放' }).click()
    await page.locator('#dockTitle', { hasText: '稻香' }).waitFor({ state: 'visible' })
    assert(calls.some(c => c.action === 'play-result' && c.payload.key === 'k-q-2' && c.payload.confirm === true))

    // Transport pause via bottom dock
    await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/control')),
      page.click('#dockPlayPause'),
    ])
    await page.locator('#dockPlayIcon').waitFor({ state: 'visible' })
    assert(calls.some(c => c.action === 'control' && c.payload.action === 'pause'))

    // Settings: rename companion + verify QQ sync visible + dock trigger
    await page.click('#manage')
    await page.locator('#modal h3', { hasText: '同步 QQ 音乐' }).waitFor({ state: 'visible' })
    await page.fill('#modal input[aria-label="陪听者名称"]', '帆影搭子')
    await page.locator('#modal button', { hasText: '保存名称' }).click()
    await page.locator('.brand-name', { hasText: '帆影搭子' }).waitFor({ state: 'visible' })
    await page.locator('#modal button', { hasText: 'DSH Go 停靠栏' }).click()
    assert(posted.some(m => m.action === 'dock'))
    await page.click('#close')

    // Resume so spinning vinyl shows in mini mode
    await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/control')),
      page.click('#dockPlayPause'),
    ])
    await page.locator('#dockPauseIcon').waitFor({ state: 'visible' })

    // Mini mode 460x100 (dusk & day) + responsive 340x90
    await page.click('#toMiniBtn')
    assert(posted.some(m => m.action === 'mini'))
    await page.setViewportSize({ width: 460, height: 100 })
    await page.evaluate(() => window.__pushHostMessage({ type: 'mode', mini: true }))
    await page.locator('#miniShell').waitFor({ state: 'visible' })
    await page.locator('#miniSongTitle', { hasText: '稻香' }).waitFor({ state: 'visible' })
    assert(await page.locator('.topbar').isHidden())
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))
    const mBox = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth, iw: innerWidth,
      sh: document.documentElement.scrollHeight, ih: innerHeight,
    }))
    assert(mBox.sw <= mBox.iw + 1 && mBox.sh <= mBox.ih + 1, '460x100 mini overflow: ' + JSON.stringify(mBox))
    await page.locator('#toast').waitFor({ state: 'hidden' })
    await snap(page, 'desktop-mini-dusk')
    await page.evaluate(() => { document.documentElement.dataset.theme = 'day' })
    await snap(page, 'desktop-mini-day')
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dusk' })

    // Narrow mini 340x90
    await page.setViewportSize({ width: 340, height: 90 })
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))
    const mNarrow = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth, iw: innerWidth,
      sh: document.documentElement.scrollHeight, ih: innerHeight,
    }))
    assert(mNarrow.sw <= mNarrow.iw + 1 && mNarrow.sh <= mNarrow.ih + 1, '340x90 mini overflow: ' + JSON.stringify(mNarrow))

    // Mini restore + tray postMessages
    await page.setViewportSize({ width: 460, height: 100 })
    await page.click('#miniTrayBtn')
    assert(posted.some(m => m.action === 'tray'))
    await page.click('#miniRestoreBtn')
    assert(posted.some(m => m.action === 'restore'))
    await page.evaluate(() => window.__pushHostMessage({ type: 'mode', mini: false }))
    await page.setViewportSize({ width: 1280, height: 820 })
    await page.locator('.topbar').waitFor({ state: 'visible' })

    // Host reload preserves sessionStorage token
    await Promise.all([
      page.waitForNavigation({ waitUntil: 'load' }),
      page.evaluate(() => window.__pushHostMessage({ type: 'reload' })),
    ])
    await page.locator('.brand-name', { hasText: '帆影搭子' }).waitFor({ state: 'visible' })

    // Switch engine via topbar menu
    await page.click('#engineBtn')
    await page.locator('#engineMenu [data-switch-engine="local"]').click()
    assert(posted.some(m => m.action === 'switch' && m.engine === 'local'))

    assert.deepEqual(errors, [])
  } finally {
    await page.close()
    server.close()
  }
}

async function runLocalScenario(browser) {
  const calls = []
  let folderPicked = false
  let nowTrack = null
  const localSongs = [
    { key: 'loc-1', title: '夜海电台.mp3', artist: '本地专辑', album: 'DemoTape', mid: '' },
    { key: 'loc-2', title: '晴空练习.wav', artist: '吉他草稿', album: '', mid: '' },
    { key: 'loc-3', title: '灯塔回声.mp3', artist: '本地专辑', album: 'DemoTape', mid: '' },
  ]

  const server = await createMockServer((action, payload) => {
    calls.push({ action, payload })
    if (action === 'state') {
      return {
        ok: true,
        data: baseState({
          engine: 'local',
          capabilities: ['search', 'now', 'control', 'play', 'choose_folder'],
        }),
      }
    }
    if (action === 'now') {
      return {
        ok: true,
        data: {
          current: nowTrack,
          message: nowTrack ? null : (folderPicked ? '点击本地曲库播放歌曲' : '尚未选择本地音乐目录'),
          code: nowTrack ? null : (folderPicked ? null : 'LOCAL_FOLDER_EMPTY'),
          context: null, added: null, enrich: false,
        },
      }
    }
    if (action === 'search') {
      const pool = folderPicked ? localSongs : []
      const q = (payload.query || '').trim().toLowerCase()
      return { ok: true, data: { items: q ? pool.filter(s => s.title.toLowerCase().includes(q) || s.artist.toLowerCase().includes(q)) : pool } }
    }
    if (action === 'play-result') {
      const hit = localSongs.find(s => s.key === payload.key)
      nowTrack = { ...hit, status: 'playing', position_ms: 12000, end_ms: 195000, controls: { play: true, pause: true, next: true, prev: true } }
      return { ok: true, data: { played: true } }
    }
    if (action === 'control') {
      return { ok: true, data: { status: 'accepted' } }
    }
    throw Object.assign(Error('disallowed action in local: ' + action), { code: 'INVALID_ARGUMENT' })
  })

  const origin = `http://127.0.0.1:${server.address().port}`
  const { page, errors, posted } = await createDesktopPage(browser, origin)
  try {
    await page.goto(`${origin}/?desktop=1#${TOKEN}`)
    await page.locator('#localQuickSection').waitFor({ state: 'visible' })
    assert(await page.locator('#discoverSection').isHidden(), 'local must hide online discover')
    assert(await page.locator('#autoTags').isHidden(), 'local must hide online autoTags')
    assert.equal(await page.locator('#exploreTab').innerText(), '本地曲库')

    // Settings in local mode must NEVER show QQ login / likes sync
    await page.click('#manage')
    assert.equal(await page.locator('#modal h3', { hasText: '同步 QQ 音乐' }).count(), 0)
    assert.equal(await page.locator('#modal button', { hasText: 'QQ 扫码授权' }).count(), 0)
    await page.click('#close')

    // Click choose folder -> host triggers reload after setting folder
    await page.click('#localQuickFolderBtn')
    assert(posted.some(m => m.action === 'folder'))
    folderPicked = true
    await Promise.all([
      page.waitForNavigation({ waitUntil: 'load' }),
      page.evaluate(() => window.__pushHostMessage({ type: 'reload' })),
    ])
    await page.locator('#localQuickCount', { hasText: '已扫描 3 首本地音频' }).waitFor({ state: 'visible' })
    await page.click('[data-tab="explore"]')
    assert.equal(await page.locator('#searchResults .track-row').count(), 3)
    await page.locator('.track-row', { hasText: '夜海电台.mp3' }).locator('button', { hasText: '播放' }).click()
    await page.locator('#dockTitle', { hasText: '夜海电台.mp3' }).waitFor({ state: 'visible' })
    await snap(page, 'desktop-local-library')

    // Verify local mode never hits online/account actions
    for (const forbidden of ['login', 'likes', 'poll', 'discover', 'match', 'enrich', 'playlists']) {
      assert(!calls.some(c => c.action === forbidden), 'local called forbidden endpoint: ' + forbidden)
    }
    assert.deepEqual(errors, [])
  } finally {
    await page.close()
    server.close()
  }
}

async function runDesktopDemoScenario(browser) {
  const calls = []
  let nowTrack = { key: 'demo-ferry', title: '末班渡轮', artist: '潮汐邮局', album: '岸灯', status: 'playing', position_ms: 45000, end_ms: 210000 }
  const demoCatalog = [
    { key: 'demo-1', title: '汽水与风铃', artist: '七月庭院', album: '汽水与风铃', mid: '' },
    { key: 'demo-2', title: '蓝色信号灯', artist: '折纸列车', album: '蓝色信号灯', mid: '' },
  ]

  const server = await createMockServer((action, payload) => {
    calls.push({ action, payload })
    if (action === 'state') {
      return {
        ok: true,
        data: baseState({
          desktop: true,
          demo: true,
          engine: 'demo',
          capabilities: ['search', 'now', 'play'],
        }),
      }
    }
    if (action === 'now') {
      return { ok: true, data: { current: nowTrack, context: null, added: null, enrich: false } }
    }
    if (action === 'search') {
      return { ok: true, data: { items: demoCatalog } }
    }
    if (action === 'play-result') {
      const hit = demoCatalog.find(s => s.key === payload.key)
      nowTrack = { ...hit, status: 'playing', position_ms: 0, end_ms: 210000 }
      return { ok: true, data: { simulated: true } }
    }
    throw Object.assign(Error('disallowed action in demo: ' + action), { code: 'INVALID_ARGUMENT' })
  })

  const origin = `http://127.0.0.1:${server.address().port}`
  const { page, errors, posted } = await createDesktopPage(browser, origin)
  try {
    await page.goto(`${origin}/?desktop=1#${TOKEN}`)
    await page.locator('#demoBanner').waitFor({ state: 'visible' })
    assert(await page.locator('#manage').isHidden(), 'demo must hide manage')
    assert(await page.locator('#autoTags').isHidden(), 'demo must hide autoTags')
    assert(await page.locator('#demoSwitchActions').isVisible(), 'desktop demo must show switch-back buttons')
    assert.equal(await page.locator('a[href]').count(), 0, 'demo must not render external links')

    // Demo catalog search + silent simulate play-result
    await page.click('[data-tab="explore"]')
    await page.locator('.track-row', { hasText: '汽水与风铃' }).waitFor({ state: 'visible' })
    await page.locator('.track-row', { hasText: '汽水与风铃' }).locator('button', { hasText: '模拟播放' }).click()
    await page.locator('#dockTitle', { hasText: '汽水与风铃' }).waitFor({ state: 'visible' })

    // Narrow 380px responsiveness check across all 4 tabs
    await page.setViewportSize({ width: 380, height: 844 })
    for (const tab of ['room', 'explore', 'review', 'memory']) {
      await page.click(`[data-tab="${tab}"]`)
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), '380px overflow on ' + tab)
    }

    // Switch back from demo banner
    await page.click('#demoToQqBtn')
    assert(posted.some(m => m.action === 'switch' && m.engine === 'qqmusic'))

    for (const forbidden of ['login', 'likes', 'poll', 'play', 'match', 'enrich', 'control']) {
      assert(!calls.some(c => c.action === forbidden), 'demo called forbidden endpoint: ' + forbidden)
    }
    assert.deepEqual(errors, [])
  } finally {
    await page.close()
    server.close()
  }
}

async function main() {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH } : { channel: 'msedge' })
  try {
    await runQqMusicScenario(browser)
    await runLocalScenario(browser)
    await runDesktopDemoScenario(browser)
  } finally {
    await browser.close()
  }
  console.log('PASS: unified desktop UI (qqmusic, local, demo, 460x100 mini, bridge, reload, 380px layout)')
}

main().catch(err => {
  console.error(err)
  process.exitCode = 1
})
