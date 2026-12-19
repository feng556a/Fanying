'use strict'

const $ = id => document.getElementById(id)
const SVG_NS = 'http://www.w3.org/2000/svg'

const urlParams = new URLSearchParams(location.search)
const token = location.hash.slice(1) || sessionStorage.getItem('room') || ''
if (token) sessionStorage.setItem('room', token)
if (urlParams.get('embed') === '1') {
  document.documentElement.dataset.embed = 'true'
}
if (urlParams.get('desktop') === '1') {
  document.documentElement.dataset.desktop = 'true'
}
if (urlParams.get('mode') === 'mini') {
  document.documentElement.dataset.mini = 'true'
}
if (location.hash) {
  history.replaceState(null, '', '/' + (location.search || ''))
}

function loadTheme() {
  try {
    const saved = localStorage.getItem('xiya-theme')
    if (saved === 'day' || saved === 'dusk') {
      document.documentElement.dataset.theme = saved
    }
  } catch (_) {}
}
loadTheme()

$('themeToggle').onclick = () => {
  const next = document.documentElement.dataset.theme === 'day' ? 'dusk' : 'day'
  document.documentElement.dataset.theme = next
  try { localStorage.setItem('xiya-theme', next) } catch (_) {}
  if (data?.desktop) api('settings', { theme: next }).catch(e => notify(e.message))
}

const modal = $('modal')
let data = null
let demo = false
let desktop = urlParams.get('desktop') === '1'
let miniMode = urlParams.get('mode') === 'mini'
let engine = 'qqmusic'
let capabilities = null
let hostReadySent = false
let companionName = '音乐搭子'
let song = null
let current = null
let lastNowCode = null
let toastTimer = null
let page = 1
let running = false
let recording = null
let activeTab = 'room'
let activeRange = 'week'
let shelfFilter = 'all'
let memoryFilter = 'all'
let memoryQuery = ''
let choiceFilter = 'all'
let discoverLane = 'auto'
let discoverResult = null
let discoverBusy = false
let qrActive = false

// Explore / Search / Playlists / Local library state
let searchItems = []
let searchQuery = ''
let searchSearched = false
let searchBusy = false
let searchRequest = 0
let searchTotal = 0
let localCount = 0
let playlists = []
let playlistsLoaded = false
let playlistsAuthNeeded = false
let activePlaylist = null // { id, name, items }
let localLoadedOnce = false
let localTrackKeys = new Set()

const GENRE_PRESETS = ['Pop', 'Rock', 'Animation', 'Folk', 'R&B', 'Jazz', 'Electronic', 'Soundtrack', 'Indie']
const LANG_PRESETS = ['国语', '日语', '英语', '粤语', '纯音乐']

const ENGINE_META = {
  qqmusic: { label: 'QQ 音乐', short: 'QQ 音乐', channel: '左耳 · 你的播放器', playBtn: '用 QQ 音乐播放' },
  local: { label: '本地音乐', short: '本地音乐', channel: '左耳 · 本地播放器', playBtn: '播放本地曲目' },
  demo: { label: '离线演示', short: '离线演示', channel: '左耳 · 模拟播放器', playBtn: '模拟切歌' },
}

const CAP_LABELS = {
  search: '搜索曲库',
  now: '读取在播',
  control: '播放控制',
  play: '曲目点播',
  launch: '启动客户端',
  library: '个人歌单',
  choose_folder: '选择本地目录',
}

function hasCap(name) {
  if (Array.isArray(capabilities)) return capabilities.includes(name)
  if (name === 'now' || name === 'play') return true
  return false
}

function webviewBridge() {
  return window.chrome?.webview && typeof window.chrome.webview.postMessage === 'function'
    ? window.chrome.webview
    : null
}

function hostPost(payload) {
  const bridge = webviewBridge()
  if (bridge) {
    bridge.postMessage(payload)
    return true
  }
  if (payload?.action === 'mini') {
    applyMiniMode(true)
    return true
  }
  if (payload?.action === 'restore') {
    applyMiniMode(false)
    return true
  }
  return false
}

function closeEngineMenu() {
  $('engineMenu').hidden = true
  $('engineBtn').setAttribute('aria-expanded', 'false')
}

function applyMiniMode(isMini) {
  miniMode = Boolean(isMini)
  document.documentElement.dataset.mini = miniMode ? 'true' : 'false'
  if (miniMode) {
    if (modal.open) {
      qrActive = false
      modal.close()
    }
    window.scrollTo(0, 0)
  }
  closeEngineMenu()
}

function setupHostListener() {
  const bridge = webviewBridge()
  if (!bridge?.addEventListener) return
  bridge.addEventListener('message', event => {
    let msg = event?.data
    if (typeof msg === 'string') {
      try { msg = JSON.parse(msg) } catch (_) { return }
    }
    if (!msg || typeof msg !== 'object') return
    if (msg.type === 'mode') {
      applyMiniMode(Boolean(msg.mini))
    } else if (msg.type === 'reload') {
      location.reload()
    }
  })
}
setupHostListener()

function el(tag, text, cls) {
  const node = document.createElement(tag)
  if (text != null) node.textContent = text
  if (cls) node.className = cls
  return node
}

function box(cls, ...nodes) {
  const node = el('div', null, cls)
  node.append(...nodes.filter(Boolean))
  return node
}

function svgEl(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag)
  for (const [k, v] of Object.entries(attrs)) {
    if (v != null) node.setAttribute(k, String(v))
  }
  for (const child of children) {
    if (child) node.append(child)
  }
  return node
}

function notify(text) {
  if (modal.open) {
    $('content').querySelector('.modal-alert')?.remove()
    $('content').append(el('div', text, 'modal-alert'))
    modal.scrollTop = modal.scrollHeight
    return
  }
  clearTimeout(toastTimer)
  $('toast').textContent = text
  $('toast').hidden = false
  toastTimer = setTimeout(() => { $('toast').hidden = true }, 4200)
}

async function api(name, args = {}) {
  const res = await fetch('/' + name, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Room': token },
    body: JSON.stringify(args),
  }).catch(() => null)
  if (!res?.ok) throw Error('本地连接已关闭，请重新启动陪听室。')
  const json = await res.json()
  if (!json.ok) {
    const msg = json.code === 'AUTH_REQUIRED' && engine === 'qqmusic' && !demo
      ? '需要本人登录授权。请在「导入与设置」中用手机 QQ 扫码。'
      : (json.message || '操作未完成，请稍后重试。')
    const err = Error(msg)
    err.code = json.code || null
    throw err
  }
  return json.data
}

function bind(button, fn) {
  button.onclick = async () => {
    button.disabled = true
    try { await fn() } catch (e) { notify(e.message) }
    finally { button.disabled = false }
  }
  return button
}

function btn(text, fn, cls = 'btn-surface') {
  const b = el('button', text, cls)
  b.type = 'button'
  return bind(b, fn)
}

function confirmAction(label, confirmLabel, fn, triggerCls = 'row-btn danger-text') {
  const wrap = box('row-actions')
  let resetTimer = null
  const reset = () => {
    clearTimeout(resetTimer)
    const trigger = el('button', label, triggerCls)
    trigger.type = 'button'
    trigger.onclick = () => {
      const go = btn(confirmLabel, async () => {
        clearTimeout(resetTimer)
        await fn()
      }, 'btn-danger-sm')
      const cancel = el('button', '取消', 'btn-ghost-sm')
      cancel.type = 'button'
      cancel.onclick = reset
      wrap.replaceChildren(go, cancel)
      resetTimer = setTimeout(reset, 4500)
    }
    wrap.replaceChildren(trigger)
  }
  reset()
  return wrap
}

function showModal(title, ...nodes) {
  qrActive = false
  $('modalTitle').textContent = title
  $('content').replaceChildren(...nodes)
  if (!modal.open) modal.showModal()
  modal.scrollTop = 0
}

$('close').onclick = () => {
  qrActive = false
  modal.close()
}

modal.addEventListener('click', e => {
  if (e.target === modal && !qrActive) modal.close()
})

function switchTab(id) {
  if (id === 'explore' && $('exploreTab').hidden) id = 'room'
  activeTab = id
  for (const b of document.querySelectorAll('[data-tab]')) {
    const isCurrent = b.dataset.tab === id
    b.classList.toggle('active', isCurrent)
    $(b.dataset.tab).hidden = !isCurrent
  }
  closeEngineMenu()
  if (id === 'explore') {
    onEnterExplore()
  }
  if (qqWindowMissing()) updateEngineNotice({ code: lastNowCode })
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

for (const b of document.querySelectorAll('[data-tab],[data-go]')) {
  b.onclick = () => switchTab(b.dataset.tab || b.dataset.go)
}

$('miniLive').onclick = () => {
  if (activeTab !== 'room') switchTab('room')
  $('youDeck').scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}

$('dockTrackJump').onclick = () => {
  if (activeTab !== 'room') switchTab('room')
  $('youDeck').scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}

// Engine Switcher Popover & Desktop Window Controls
$('engineBtn').onclick = e => {
  e.stopPropagation()
  const open = $('engineMenu').hidden
  $('engineMenu').hidden = !open
  $('engineBtn').setAttribute('aria-expanded', String(open))
}

document.addEventListener('click', e => {
  if (!$('engineMenu').hidden && !$('engineWrap').contains(e.target)) {
    closeEngineMenu()
  }
})

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !$('engineMenu').hidden) {
    closeEngineMenu()
  }
})

function switchEngine(target) {
  if (!desktop || !target || target === engine) {
    closeEngineMenu()
    return
  }
  closeEngineMenu()
  const label = ENGINE_META[target]?.label || target
  notify(`正在切换到「${label}」…`)
  hostPost({ action: 'switch', engine: target })
}

for (const opt of $('engineMenu').querySelectorAll('[data-switch-engine]')) {
  opt.onclick = () => switchEngine(opt.dataset.switchEngine)
}

$('toMiniBtn').onclick = () => hostPost({ action: 'mini' })
$('dockMiniBtn').onclick = () => hostPost({ action: 'mini' })
$('toTrayBtn').onclick = () => hostPost({ action: 'tray' })
$('miniRestoreBtn').onclick = () => hostPost({ action: 'restore' })
$('miniExpandInfo').onclick = () => hostPost({ action: 'restore' })
$('miniTrayBtn').onclick = () => hostPost({ action: 'tray' })
$('demoToQqBtn').onclick = () => switchEngine('qqmusic')
$('demoToLocalBtn').onclick = () => switchEngine('local')

function requestFolderPick() {
  if (!desktop) return notify('请在桌面客户端中选择本地音乐目录。')
  hostPost({ action: 'folder' })
}

$('chooseFolderBtn').onclick = requestFolderPick
$('localQuickFolderBtn').onclick = requestFolderPick

function toneForSong(s) {
  if (!s || !data?.shelf) return 0
  const idx = data.shelf.findIndex(item => item.key === s.key)
  if (idx >= 0) return idx % 8
  let hash = 0
  for (let i = 0; i < s.key.length; i++) hash = (hash * 31 + s.key.charCodeAt(i)) >>> 0
  return hash % 8
}

function sleeveArtwork(tone) {
  const patterns = [
    () => [
      svgEl('circle', { cx: 18, cy: 18, r: 9, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5 }),
      svgEl('path', { d: 'M6 27 Q18 19 30 27', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5, 'stroke-linecap': 'round' }),
    ],
    () => [
      svgEl('path', { d: 'M8 25 V13 M14 27 V9 M20 24 V14 M26 26 V11', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round' }),
    ],
    () => [
      svgEl('circle', { cx: 18, cy: 18, r: 10, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.4, 'stroke-dasharray': '3 2.5' }),
      svgEl('circle', { cx: 18, cy: 18, r: 3.5, fill: 'currentColor' }),
    ],
    () => [
      svgEl('path', { d: 'M6 25 L15 13 L21 20 L26 15 L31 25 Z', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5, 'stroke-linejoin': 'round' }),
    ],
  ]
  return svgEl('svg', { viewBox: '0 0 36 36', width: 32, height: 32, 'aria-hidden': 'true' }, ...patterns[tone % 4]())
}

function triggerDeckMotion() {
  const disc = $('vinylDisc')
  const arm = $('tonearm')
  disc.classList.add('is-switching')
  arm.classList.add('is-lifting')
  setTimeout(() => {
    disc.classList.remove('is-switching')
    arm.classList.remove('is-lifting')
  }, 210)
}

function qqWindowMissing() {
  return engine === 'qqmusic' && ['PLAYER_NOT_RUNNING', 'PLAYER_NOT_INSTALLED'].includes(lastNowCode)
}

function updateDeckPlayLabel() {
  const span = $('play').querySelector('span')
  if (!span) return
  if (demo) {
    span.textContent = '模拟切歌'
  } else if (engine === 'local') {
    span.textContent = song && (song.local_key || localTrackKeys.has(song.key)) ? '播放本地曲目' : '打开本地曲库'
  } else {
    span.textContent = qqWindowMissing() ? '浏览曲库' : '用 QQ 音乐播放'
  }
}

function displayPick(nextSong, animate = false) {
  const changed = song?.key !== nextSong?.key
  song = nextSong || null
  $('playConfirm').hidden = true

  const deck = $('xiyaDeck')
  const tone = toneForSong(song)
  deck.dataset.tone = String(tone)
  deck.dataset.ready = song ? 'true' : 'false'
  if (animate && changed) triggerDeckMotion()

  const index = data.picks.findIndex(v => v.key === song?.key)
  $('title').textContent = song?.title || '唱片架上的推荐都已略过'
  $('artist').textContent = song
    ? song.artist + (song.album && song.album !== song.title ? '  ·  ' + song.album : '')
    : '可以从下方唱片架点选任意唱片恢复，或前往「音乐记忆」撤销略过'
  $('line').textContent = song?.reason || '等你想听的时候，点一下架子上的唱片，我就把它重新放回唱盘。'
  $('basis').textContent = song
    ? '选曲契机：' + (song.evidence || song.bridge || '来自陪听唱片架')
    : ''
  $('counter').textContent = index < 0
    ? (song?.lane_label ? song.lane_label : '00 / ' + String(data.picks.length).padStart(2, '0'))
    : String(index + 1).padStart(2, '0') + ' / ' + String(data.picks.length).padStart(2, '0')
  $('discLang').textContent = song?.language || 'SIDE A'

  const liked = Boolean(song && data.choices.some(c => c.key === song.key && c.vote === 'like'))
  const badges = []
  if (song?.lane_label) badges.push(el('span', song.lane_label, 'lane-chip lane-' + (song.lane || 'explore')))
  if (song?.local_status_label) badges.push(el('span', song.local_status_label, 'meta-chip'))
  if (song?.language) badges.push(el('span', song.language, 'meta-chip'))
  if (song?.genre) badges.push(el('span', song.genre, 'meta-chip'))
  if (song?.learned) {
    badges.push(el('span', song.origin === 'discover' ? '发现共鸣收录' : '来自你的安利', 'meta-chip chip-learned'))
  }
  if (liked) badges.push(el('span', '你喜欢这首', 'meta-chip chip-liked'))
  $('pickBadges').replaceChildren(...badges)

  const hideLink = demo || engine === 'local' || !song?.url
  $('link').hidden = hideLink
  if (!hideLink) $('link').href = song.url
  else $('link').removeAttribute('href')

  const canPlayDeck = Boolean(song) && (demo || engine === 'local' || hasCap('play'))
  $('play').disabled = !canPlayDeck
  $('like').disabled = $('pass').disabled = !song
  updateDeckPlayLabel()

  const discItems = visibleDiscoverItems()
  const onDiscDeck = Boolean(song && index < 0 && discItems.some(d => d.key === song.key))
  const canStep = onDiscDeck ? (discItems.length >= 2 || data.picks.length >= 1) : data.picks.length >= (song ? 2 : 1)
  $('change').disabled = $('prevPick').disabled = $('shuffleNext').disabled = !canStep

  $('like').classList.toggle('is-liked', liked)
  $('likeIcon').textContent = liked ? '♥' : '♡'
  $('likeText').textContent = liked ? '已喜欢' : '喜欢'
  $('like').title = liked ? '撤销喜欢' : '喜欢这首歌'
  $('like').setAttribute('aria-label', $('like').title)

  syncShelfHighlight()
}

function syncShelfHighlight() {
  for (const card of $('shelf').querySelectorAll('.sleeve-card')) {
    const isOnDeck = Boolean(song && card.dataset.key === song.key)
    card.classList.toggle('is-active', isOnDeck)
    const onTag = card.querySelector('.tag-on')
    if (isOnDeck && !onTag) {
      card.querySelector('.sleeve-tags')?.prepend(el('span', '在台', 'tiny-tag tag-on'))
    } else if (!isOnDeck && onTag) {
      onTag.remove()
    }
  }
  for (const card of $('discoverList').querySelectorAll('.discover-card')) {
    card.classList.toggle('is-on-deck', Boolean(song && card.dataset.key === song.key))
  }
}

function visibleDiscoverItems() {
  if (!data || engine === 'local') return []
  const passedKeys = new Set(data.choices.filter(c => c.vote === 'pass').map(c => c.key))
  const shelfKeys = new Set(data.shelf.map(s => s.key))
  if (discoverResult) {
    return (discoverResult.items || []).filter(item =>
      discoverResult.source_mode === 'local_shelf_fallback' || (!passedKeys.has(item.key) && !shelfKeys.has(item.key))
    )
  }
  return (data.discoveries || []).filter(item => !passedKeys.has(item.key) && !shelfKeys.has(item.key))
}

function stepPick(delta) {
  if (!data) return
  const pickIdx = data.picks.findIndex(s => s.key === song?.key)
  if (pickIdx >= 0 && data.picks.length) {
    const nextIdx = (pickIdx + delta + data.picks.length) % data.picks.length
    displayPick(data.picks[nextIdx], true)
    return
  }
  const discItems = visibleDiscoverItems()
  const discIdx = discItems.findIndex(s => s.key === song?.key)
  if (discIdx >= 0 && discItems.length >= 2) {
    const nextIdx = (discIdx + delta + discItems.length) % discItems.length
    displayPick(discItems[nextIdx], true)
    return
  }
  if (data.picks.length) {
    displayPick(data.picks[0], true)
  }
}

$('change').onclick = () => stepPick(1)
$('shuffleNext').onclick = () => stepPick(1)
$('prevPick').onclick = () => stepPick(-1)

document.addEventListener('keydown', e => {
  if (modal.open || miniMode || activeTab !== 'room') return
  const tag = document.activeElement?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (e.key === 'ArrowRight') {
    e.preventDefault()
    stepPick(1)
  } else if (e.key === 'ArrowLeft') {
    e.preventDefault()
    stepPick(-1)
  }
})

function renderCrate() {
  const passedCount = data.shelf.filter(s => !data.picks.some(p => p.key === s.key)).length
  $('passedFilterBtn').hidden = passedCount === 0
  if (shelfFilter === 'passed' && passedCount === 0) {
    shelfFilter = 'all'
    for (const b of $('shelfFilters').querySelectorAll('[data-filter]')) {
      b.classList.toggle('active', b.dataset.filter === 'all')
    }
  }

  const likedKeys = new Set(
    data.choices
      .filter(c => c.vote === 'like' || (c.favorite && c.vote !== 'pass'))
      .map(c => c.key)
  )

  const filtered = data.shelf.filter(s => {
    const inPicks = data.picks.some(p => p.key === s.key)
    if (shelfFilter === 'liked') return likedKeys.has(s.key)
    if (shelfFilter === 'learned') return Boolean(s.learned)
    if (shelfFilter === 'passed') return !inPicks
    if (shelfFilter === '日语' || shelfFilter === '国语') return s.language === shelfFilter
    return true
  })

  $('shelfCount').textContent = `共 ${data.shelf.length} 首收藏 · 点选唱片即可放上唱盘`

  if (!filtered.length) {
    $('shelf').replaceChildren(el('div', `当前筛选条件下还没有唱片，试试切换到「全部」或把喜欢的歌安利给${companionName}。`, 'empty-state surface-card'))
    return
  }

  $('shelf').replaceChildren(...filtered.map(s => {
    const pick = data.picks.find(p => p.key === s.key)
    const tone = toneForSong(s)
    const isLiked = likedKeys.has(s.key)
    const isOnDeck = Boolean(song && song.key === s.key)

    const card = btn('', async () => {
      if (!pick) {
        await api('rate', { key: s.key, vote: 'reset' })
        await refresh()
        notify(`已把《${s.title}》重新放回推荐架。`)
      }
      const target = data.picks.find(p => p.key === s.key)
      if (target) {
        displayPick(target, true)
        $('xiyaDeck').scrollIntoView({ behavior: 'smooth', block: 'nearest' })
      }
    }, 'sleeve-card')

    card.dataset.key = s.key
    card.dataset.tone = String(tone)
    if (isOnDeck) card.classList.add('is-active')
    if (!pick) card.classList.add('is-passed')

    const artWrap = box(
      'sleeve-art-wrap',
      el('span', null, 'mini-disc'),
      box('sleeve-jacket', sleeveArtwork(tone))
    )

    const tags = box('sleeve-tags')
    if (isOnDeck) tags.append(el('span', '在台', 'tiny-tag tag-on'))
    if (!pick) {
      tags.append(el('span', '已略过 · 点击取回', 'tiny-tag'))
    } else {
      if (isLiked) tags.append(el('span', '♥ 喜欢', 'tiny-tag tag-heart'))
      if (s.learned) tags.append(el('span', s.origin === 'discover' ? '发现共鸣' : '来自安利', 'tiny-tag tag-gift'))
      if (s.language) tags.append(el('span', s.language, 'tiny-tag'))
      if (s.genre) tags.append(el('span', s.genre, 'tiny-tag'))
    }

    const meta = box(
      'sleeve-meta',
      box('sleeve-title-row', el('strong', s.title, 'sleeve-title')),
      el('span', s.artist + (s.album && s.album !== s.title ? ' · ' + s.album : ''), 'sleeve-artist'),
      tags
    )

    card.replaceChildren(artWrap, meta)
    return card
  }))
}

for (const b of $('shelfFilters').querySelectorAll('[data-filter]')) {
  b.onclick = () => {
    shelfFilter = b.dataset.filter
    for (const x of $('shelfFilters').querySelectorAll('[data-filter]')) {
      x.classList.toggle('active', x === b)
    }
    if (data) renderCrate()
  }
}

function renderDiscover() {
  if (engine === 'local') return
  const meta = $('discoverMeta')
  const list = $('discoverList')
  const passedKeys = new Set(data.choices.filter(c => c.vote === 'pass').map(c => c.key))
  const shelfKeys = new Set(data.shelf.map(s => s.key))

  let items = []
  if (discoverResult) {
    items = (discoverResult.items || []).filter(item =>
      discoverResult.source_mode === 'local_shelf_fallback' || (!passedKeys.has(item.key) && !shelfKeys.has(item.key))
    )
    const sources = (discoverResult.sources_queried || []).map(s => s.name + (s.cached ? '（缓存）' : '')).join(' · ')
    meta.hidden = false
    meta.classList.toggle('is-degraded', Boolean(discoverResult.degraded))
    if (demo) {
      meta.textContent = discoverResult.degraded ? '这批示例听完了，先回到唱片架。' : '示例曲库 · ' + sources
    } else if (discoverResult.source_mode === 'local_shelf_fallback') {
      meta.textContent = `公开曲库暂时不可用（${discoverResult.fallback_reason || 'OFFLINE'}），已切换到本地唱片架。`
    } else {
      const note = !discoverResult.has_personal_taste
        ? ' · 当前本机个人记录较少，贴近口味线索会随着一起听歌逐步变准'
        : ''
      meta.textContent = `本次参考来源：${sources || '公开曲库'}${note}`
    }
    $('discoverBtnText').textContent = discoverBusy ? '正在淘歌…' : '换一批新歌'
  } else {
    items = (data.discoveries || []).filter(item => !passedKeys.has(item.key) && !shelfKeys.has(item.key))
    if (items.length) {
      meta.hidden = false
      meta.classList.remove('is-degraded')
      meta.textContent = `已恢复上次发现的 ${items.length} 首候选。换个方向，再挑一批吧。`
      $('discoverBtnText').textContent = discoverBusy ? '正在淘歌…' : '再淘一批新歌'
    } else {
      meta.hidden = true
      $('discoverBtnText').textContent = discoverBusy ? '正在淘歌…' : '淘一批新歌'
    }
  }

  if (!items.length) {
    list.replaceChildren(el(
      'div',
      demo ? '点「淘一批新歌」，喜欢哪首就收进唱片架。试试不同选曲方向会带来什么变化。'
        : `点一下「淘一批新歌」，${companionName}会从 QQ 音乐公开榜单与歌手线索里，替你找本地还没见过的新歌。`,
      'discover-empty'
    ))
    return
  }

  list.replaceChildren(...items.map(item => {
    const lane = item.lane || 'explore'
    const card = el('article', null, 'discover-card')
    card.dataset.key = item.key
    if (song && song.key === item.key) card.classList.add('is-on-deck')

    const badges = box(
      'discover-badges',
      el('span', item.lane_label || '一起尝鲜', 'lane-chip lane-' + lane),
      el('span', item.local_status_label || '本地没见过', 'tiny-tag'),
      item.language ? el('span', item.language, 'tiny-tag') : null,
      item.genre ? el('span', item.genre, 'tiny-tag') : null
    )

    const head = box(
      'discover-head-block',
      badges,
      box('discover-title-row', el('strong', item.title, 'discover-title')),
      el('div', item.artist + (item.album && item.album !== item.title ? '  ·  ' + item.album : ''), 'discover-artist')
    )

    const copy = box(
      'discover-copy',
      el('p', item.reason || '', 'discover-reason'),
      el('p', item.evidence || '', 'discover-evidence')
    )

    const actions = box(
      'discover-actions',
      btn('放上唱盘', () => {
        displayPick(item, true)
        $('xiyaDeck').scrollIntoView({ behavior: 'smooth', block: 'nearest' })
      }, 'row-btn'),
      btn('♥ 喜欢并收架', async () => {
        await api('rate', { key: item.key, vote: 'like' })
        await refresh()
        notify(`《${item.title}》已标记喜欢，并收进${companionName}的唱片架。`)
      }, 'row-btn'),
      btn('暂时少推', async () => {
        await api('rate', { key: item.key, vote: 'pass' })
        await refresh()
        notify(`已记下少推《${item.title}》，后续发现会避开这首并降低该歌手权重。`)
      }, 'row-btn danger-text')
    )
    if (!demo && item.url) {
      const a = el('a', '官方页 ↗', 'text-action')
      a.href = item.url
      a.target = '_blank'
      a.rel = 'noreferrer'
      actions.append(a)
    }

    card.append(head, copy, actions)
    return card
  }))
}

async function runDiscover(refreshBatch = false) {
  if (discoverBusy || engine === 'local') return
  discoverBusy = true
  $('discoverBtn').disabled = true
  for (const x of $('discoverLanes').querySelectorAll('[data-lane]')) x.disabled = true
  $('discoverBtnText').textContent = '正在淘歌…'
  try {
    discoverResult = await api('discover', { lane: discoverLane, limit: 6, refresh: refreshBatch })
    await refresh()
    if (discoverResult.items?.length) {
      displayPick(discoverResult.items[0], true)
      notify(discoverResult.source_mode === 'local_shelf_fallback'
        ? '公开曲库暂不可用，已先从本地唱片架挑了一首放上唱盘。'
        : `${companionName}新淘了 ${discoverResult.items.length} 首候选，已把第一首放上左舱唱盘。`)
    }
  } finally {
    discoverBusy = false
    $('discoverBtn').disabled = false
    for (const x of $('discoverLanes').querySelectorAll('[data-lane]')) x.disabled = false
    renderDiscover()
  }
}

for (const b of $('discoverLanes').querySelectorAll('[data-lane]')) {
  b.onclick = () => {
    if (discoverBusy) return
    discoverLane = b.dataset.lane
    for (const x of $('discoverLanes').querySelectorAll('[data-lane]')) {
      x.classList.toggle('active', x === b)
    }
    if (discoverResult || data?.discoveries?.length) {
      runDiscover(false).catch(e => notify(e.message))
    }
  }
}

bind($('discoverBtn'), () => runDiscover(Boolean(discoverResult)))

function renderRoom() {
  const discoveredPool = [...(discoverResult?.items || []), ...(data.discoveries || [])]
  const currentPick = data.picks.find(s => song?.key === s.key)
    || discoveredPool.find(s => song?.key === s.key && !data.choices.some(c => c.key === s.key && c.vote === 'pass'))
    || data.picks[0]
    || null
  displayPick(currentPick, false)
  $('observation').textContent = data.report.observation
  renderDiscover()
  renderCrate()
}

// ============================================================================
// View 2: Explore (Search, Playlists & Local Library)
// ============================================================================

async function playSearchResult(item, button) {
  const orig = button.textContent
  button.disabled = true
  button.textContent = demo ? '切换中…' : (engine === 'local' ? '载入中…' : '确认中…')
  try {
    const res = await api('play-result', { key: item.key, confirm: true })
    await tick()
    renderExploreResults()
    if (res?.simulated) {
      notify(`已模拟切换到《${item.title}》，不会发出声音。`)
    } else if (res?.played) {
      notify(engine === 'local'
        ? `正在播放本地曲目《${item.title}》。`
        : `已在 QQ 音乐确认播放《${item.title}》。`)
    } else {
      notify(`已提交《${item.title}》的播放请求，请确认播放器状态。`)
    }
  } catch (e) {
    notify(e.message)
  } finally {
    button.disabled = false
    button.textContent = orig
  }
}

function renderExploreResults() {
  const list = $('searchResults')
  const items = activePlaylist ? activePlaylist.items : searchItems
  $('backToSearchBtn').hidden = !activePlaylist

  if (activePlaylist) {
    $('resultsHeading').textContent = `歌单 · ${activePlaylist.name}`
    $('resultsCount').textContent = `共 ${items.length} 首`
  } else if (engine === 'local') {
    $('resultsHeading').textContent = searchQuery ? `筛选「${searchQuery}」` : '本地音乐目录'
    $('resultsCount').textContent = searchTotal > items.length
      ? `共 ${searchTotal} 首，显示前 ${items.length} 首` : `共 ${items.length} 首`
  } else if (demo) {
    $('resultsHeading').textContent = searchQuery ? `示例搜索「${searchQuery}」` : '全部示例曲目'
    $('resultsCount').textContent = `共 ${items.length} 首`
  } else {
    $('resultsHeading').textContent = searchQuery ? `搜索「${searchQuery}」` : '搜索结果'
    $('resultsCount').textContent = searchSearched ? `共 ${items.length} 首` : ''
  }

  if (searchBusy) {
    list.replaceChildren(el('div', '正在加载曲目列表…', 'explore-empty'))
    return
  }

  if (!items.length) {
    const emptyNodes = []
    if (engine === 'local') {
      if (searchQuery) {
        emptyNodes.push(el('span', `本地目录中没有匹配「${searchQuery}」的音频文件。`))
        emptyNodes.push(btn('查看全部本地曲目', () => {
          $('searchInput').value = ''
          return runSearch('')
        }, 'btn-surface'))
      } else {
        emptyNodes.push(el('span', '尚未找到可播放的本地音频文件。请选择一个包含 MP3 或 WAV 的文件夹。'))
        if (desktop && hasCap('choose_folder')) {
          emptyNodes.push(btn('选择音乐目录', () => requestFolderPick(), 'btn-amber-sm'))
        }
      }
    } else if (activePlaylist) {
      emptyNodes.push(el('span', '这张歌单当前没有可显示的曲目。'))
    } else if (!searchSearched) {
      emptyNodes.push(el('span', '输入歌名或歌手搜索。未启动 QQ 音乐时也能浏览曲目。'))
    } else {
      emptyNodes.push(el('span', `没有找到匹配「${searchQuery}」的歌曲，试试换个关键词。`))
    }
    list.replaceChildren(box('explore-empty', ...emptyNodes))
    return
  }

  list.replaceChildren(...items.map((item, idx) => {
    const isNow = isCurrentTrack(item.key)
    const row = el('div', null, 'track-row' + (isNow ? ' is-playing' : ''))
    row.dataset.key = item.key || ''

    const artistText = (item.artist || (engine === 'local' ? '本地音频' : '未知歌手'))
      + (item.album && item.album !== item.title ? ' · ' + item.album : '')

    const left = box(
      'track-row-left',
      el('span', isNow ? '♪' : String(idx + 1).padStart(2, '0'), 'track-idx'),
      box(
        'track-row-meta',
        el('strong', item.title || '未命名曲目', 'track-row-title'),
        el('span', artistText, 'track-row-sub')
      )
    )

    const actions = box('track-row-actions')
    if (!demo && engine === 'qqmusic' && /^https:\/\/y\.qq\.com\/n\/ryqq\/songDetail\/[A-Za-z0-9]{14}$/.test(item.url)) {
      const link = el('a', '官方页 ↗', 'text-action')
      link.href = item.url
      link.target = '_blank'
      link.rel = 'noreferrer'
      link.setAttribute('aria-label', '在浏览器打开《' + item.title + '》官方歌曲页')
      actions.append(link)
    }
    if ((hasCap('play') || demo) && !qqWindowMissing()) {
      const playLabel = demo ? '模拟播放' : (isNow ? '重新播放' : '播放')
      const playBtn = el('button', playLabel, isNow ? 'btn-surface' : 'btn-amber-sm')
      playBtn.type = 'button'
      playBtn.onclick = () => playSearchResult(item, playBtn)
      actions.append(playBtn)
    }

    row.append(left, actions)
    return row
  }))
}

function isCurrentTrack(key) {
  return Boolean(key && current && (current.key === key ||
    (engine === 'local' && current.ref === 'local:track:' + key)))
}

async function runSearch(query) {
  if (!hasCap('search')) return
  const q = String(query ?? '').trim()
  if (!q && engine === 'qqmusic') {
    notify('请输入要搜索的歌名或歌手。')
    return
  }
  const request = ++searchRequest
  activePlaylist = null
  searchQuery = q
  searchBusy = true
  $('searchClear').hidden = !q
  renderExploreResults()
  try {
    const res = await api('search', { query: q })
    if (request !== searchRequest) return
    searchItems = Array.isArray(res?.items) ? res.items : []
    searchTotal = res?.total ?? searchItems.length
    searchSearched = true
    if (engine === 'local' && !q) {
      localLoadedOnce = true
      localCount = searchTotal
      localTrackKeys = new Set(searchItems.map(i => i.key).filter(Boolean))
      updateLocalQuickCard()
      updateDeckPlayLabel()
    }
  } catch (e) {
    if (request !== searchRequest) return
    searchItems = []
    searchTotal = 0
    notify(e.message)
  } finally {
    if (request !== searchRequest) return
    searchBusy = false
    renderExploreResults()
    renderPlaylistsBlock()
  }
}

function updateLocalQuickCard() {
  if (engine !== 'local') return
  const count = localCount
  $('localQuickCount').textContent = count > 0 ? `已扫描 ${count} 首本地音频` : '尚未选择目录或目录为空'
  $('localQuickHint').textContent = count > 0
    ? '本机直接播放 MP3 / WAV，无需 QQ 音乐账号或联网；可在「本地曲库」筛选与点播。'
    : '点击「选择音乐目录」指向包含 MP3 / WAV 的文件夹，即可离线播放与陪听。'
  $('localQuickFolderBtn').hidden = !(desktop && hasCap('choose_folder'))
}

function renderPlaylistsBlock() {
  const show = hasCap('library') && engine === 'qqmusic' && !demo
  $('playlistsBlock').hidden = !show
  $('refreshPlaylistsBtn').hidden = !show
  $('refreshPlaylistsBtn').textContent = playlistsLoaded ? '刷新我的歌单' : '加载我的歌单'
  if (!show) return

  const wrap = $('playlistChips')
  if (playlistsAuthNeeded) {
    $('playlistsHint').textContent = '扫码登录后可读取本人歌单'
    wrap.replaceChildren(btn('手机 QQ 扫码授权', startQrLogin, 'btn-surface'))
    return
  }
  if (!playlistsLoaded) {
    $('playlistsHint').textContent = '点击「加载我的歌单」查看个人歌单'
    wrap.replaceChildren()
    return
  }
  if (!playlists.length) {
    $('playlistsHint').textContent = '暂未读取到可用歌单'
    wrap.replaceChildren()
    return
  }
  $('playlistsHint').textContent = `共 ${playlists.length} 张歌单 · 点击展开曲目`
  wrap.replaceChildren(...playlists.map(pl => {
    const isAct = Boolean(activePlaylist && activePlaylist.id === pl.id)
    const chip = btn(pl.name, () => openPlaylist(pl), 'playlist-chip' + (isAct ? ' is-active' : ''))
    return chip
  }))
}

async function loadPlaylists() {
  if (!hasCap('library') || engine !== 'qqmusic' || demo) return
  playlistsAuthNeeded = false
  try {
    const res = await api('playlists', {})
    playlists = Array.isArray(res?.items) ? res.items : []
    playlistsLoaded = true
  } catch (e) {
    if (e.code === 'AUTH_REQUIRED') {
      playlistsAuthNeeded = true
    } else {
      notify(e.message)
    }
  }
  renderPlaylistsBlock()
}

async function openPlaylist(pl) {
  const request = ++searchRequest
  searchBusy = true
  activePlaylist = { id: pl.id, name: pl.name, items: [] }
  renderPlaylistsBlock()
  renderExploreResults()
  try {
    const res = await api('playlist', { id: pl.id })
    if (request !== searchRequest) return
    activePlaylist = { id: pl.id, name: pl.name, items: Array.isArray(res?.items) ? res.items : [] }
  } catch (e) {
    if (request !== searchRequest) return
    activePlaylist = null
    notify(e.message)
  } finally {
    if (request !== searchRequest) return
    searchBusy = false
    renderPlaylistsBlock()
    renderExploreResults()
  }
}

function onEnterExplore() {
  if ((engine === 'local' || demo) && hasCap('search') && !searchSearched) {
    runSearch('')
  } else {
    renderExploreResults()
  }
  // A catalog visit should not automatically request the user's private playlists.
  renderPlaylistsBlock()
}

$('searchForm').onsubmit = e => {
  e.preventDefault()
  runSearch($('searchInput').value)
}

$('searchClear').onclick = () => {
  $('searchInput').value = ''
  $('searchClear').hidden = true
  if (engine === 'local' || demo) {
    runSearch('')
  } else {
    searchRequest++
    searchBusy = false
    searchQuery = ''
    searchItems = []
    searchSearched = false
    activePlaylist = null
    renderExploreResults()
  }
}

$('backToSearchBtn').onclick = () => {
  if (engine === 'qqmusic' && searchQuery) return runSearch(searchQuery)
  searchRequest++
  searchBusy = false
  activePlaylist = null
  renderPlaylistsBlock()
  renderExploreResults()
}

bind($('refreshPlaylistsBtn'), loadPlaylists)

// ============================================================================
// View 3: Taste Report & Evolution
// ============================================================================

function buildOverlapSvg(r) {
  const pct = r.overlap_percent
  const ratio = pct == null ? 0 : Math.min(1, Math.max(0, pct / 100))
  const shift = Math.round(ratio * 26)
  const cx1 = 74 + shift
  const cx2 = 146 - shift
  const centerText = pct == null ? '待解锁' : pct + '%'

  return svgEl(
    'svg',
    { viewBox: '0 0 220 124', class: 'overlap-svg', role: 'img', 'aria-label': '品味交集示意图' },
    svgEl('circle', { cx: cx1, cy: 56, r: 40, class: 'venn-you' }),
    svgEl('circle', { cx: cx2, cy: 56, r: 40, class: 'venn-xiya' }),
    svgEl('rect', { x: 78, y: 43, width: 64, height: 24, rx: 12, class: 'venn-pill' }),
    svgEl('text', { x: 110, y: 60, 'text-anchor': 'middle', class: 'venn-label' }, centerText),
    svgEl('text', { x: 54, y: 114, 'text-anchor': 'middle', class: 'venn-caption' }, `你的喜欢 ${r.likes}`),
    svgEl('text', { x: 166, y: 114, 'text-anchor': 'middle', class: 'venn-caption' }, `唱片架 ${r.collection}`)
  )
}

function renderRankingColumn(label, items, totalPlays) {
  const max = items[0]?.count || 1
  const rows = items.map(item => {
    const barWidth = Math.max(8, Math.round((item.count / max) * 200))
    const pct = totalPlays > 0 ? Math.round((item.count / totalPlays) * 100) + '%' : ''
    return box(
      'rank-item',
      box(
        'rank-row-head',
        el('span', item.name),
        el('span', `${item.count} 次` + (pct ? ` · ${pct}` : ''), 'mono-readout')
      ),
      svgEl(
        'svg',
        { viewBox: '0 0 200 5', preserveAspectRatio: 'none', class: 'rank-bar-svg', 'aria-hidden': 'true' },
        svgEl('rect', { x: 0, y: 0, width: 200, height: 5, rx: 2.5, class: 'rank-bar-bg' }),
        svgEl('rect', { x: 0, y: 0, width: barWidth, height: 5, rx: 2.5, class: 'rank-bar-fg' })
      )
    )
  })

  return box(
    'surface-card',
    el('h3', label, 'rank-title'),
    ...(rows.length ? rows : [el('p', '这个时间段还没有对应记录', 'muted-line')])
  )
}

function renderReport() {
  const r = data.report
  const w = r[activeRange]

  $('weeklyQuote').textContent = r.observation
  $('weeklyMeta').textContent = `近 7 天记录 ${r.week.plays} 次个人播放（其中一起听 ${r.week.together} 次），前 7 天为 ${r.previous.plays} 次。` +
    (w.most ? ` 当前窗口最常听：《${w.most.title}》（${w.most.count} 次）。` : '')

  const metric = (label, val, sub) => box(
    'metric-box',
    el('span', label, 'metric-label'),
    el('strong', String(val), 'metric-val'),
    el('span', sub, 'metric-sub')
  )

  $('metricsGrid').replaceChildren(
    metric('个人播放', w.plays, '有效计次总和'),
    metric('不同曲目', w.distinct, '去重后的歌曲数'),
    metric('一起听过', w.together, '开启陪听采样记录'),
    metric('凌晨 0–5 时', w.late, '深夜时段收听次数')
  )

  $('overlapViz').replaceChildren(buildOverlapSvg(r))
  $('overlapHeading').textContent = `你的喜欢 ${r.likes} 首  ·  ${companionName}收藏 ${r.collection} 首  ·  共同喜欢 ${r.mutual} 首`
  $('overlapDesc').textContent = r.overlap_percent == null
    ? '在交换耳机时给喜欢的歌点一颗心，或在设置中导入收藏，就能计算出你们的收藏重合度。'
    : `当前收藏重合度 ${r.overlap_percent}%（按共同喜欢首数除以双方收藏并集计算）。`
  $('overlapRule').textContent = `你已向${companionName}安利过 ${r.offered} 首歌。分两天一起听过的安利曲，以及发现后你点过喜欢的新歌，都会收入唱片架。`

  $('likedArtistsBox').replaceChildren(
    ...(r.liked_artists.length
      ? r.liked_artists.map(v => el('span', `${v.name} × ${v.count}`, 'meta-chip'))
      : [el('span', '偏爱歌手：等待你的第一首喜欢收藏', 'muted-line')])
  )

  const evo = r.evolution
  if (evo) {
    $('evolutionStatus').textContent = evo.status === 'ready'
      ? `对比基线：近 7 天 ${evo.week_plays} 次 vs 前 7 天 ${evo.previous_plays} 次`
      : '基线样本积累中'
    $('evolutionSummary').textContent = evo.summary || ''

    const makeEvoBox = (title, chips, emptyText) => box(
      'evo-box',
      el('h4', title, 'evo-title'),
      box('evo-chips', ...(chips.length ? chips : [el('span', emptyText, 'muted-line')]))
    )

    const emergingChips = (evo.emerging_artists || []).map(a =>
      el('span', `${a.name} (${a.previous}→${a.current})`, 'meta-chip chip-learned')
    )
    const fadingChips = (evo.fading_artists || []).map(a =>
      el('span', `${a.name} (${a.previous}→0)`, 'meta-chip')
    )
    const shiftChips = [
      ...(evo.language_shifts || []).map(s =>
        el('span', `${s.name} ${s.delta_pp > 0 ? '+' : ''}${s.delta_pp}%`, 'meta-chip')
      ),
      ...(evo.genre_shifts || []).map(s =>
        el('span', `${s.name} ${s.delta_pp > 0 ? '+' : ''}${s.delta_pp}%`, 'meta-chip')
      ),
    ]

    $('evolutionSignals').replaceChildren(
      makeEvoBox('近期新冒头歌手', emergingChips, '暂无显著新增常听歌手'),
      makeEvoBox('暂时淡出歌手', fadingChips, '前 7 天常听歌手大多仍在循环'),
      makeEvoBox('语种 / 曲风偏移', shiftChips, '整体分布平稳或标注覆盖率尚不足 60%')
    )

    const g = evo.shelf_growth || { seed: 8, from_offer: 0, from_discover: 0, total: r.collection, recent_additions: [] }
    const additions = (g.recent_additions || []).map(item =>
      el('span', `《${item.title}》· ${item.origin === 'discover' ? '发现共鸣' : '共同安利'}`, 'tiny-tag tag-gift')
    )
    $('shelfGrowthBox').replaceChildren(
      el('span', `唱片架成长：初始 ${g.seed} 首 + 共同安利 ${g.from_offer} 首 + 发现共鸣 ${g.from_discover} 首 = 共 ${g.total} 首`),
      box('evo-chips', ...(additions.length ? additions : [el('span', '等你安利或从新歌发现里点亮第一首成长唱片', 'muted-line')]))
    )
  }

  $('rankingColumns').replaceChildren(
    renderRankingColumn('常听歌手', w.artists, w.plays),
    renderRankingColumn('曲风分布', w.genres, w.plays),
    renderRankingColumn('语言分布', w.languages, w.plays)
  )

  $('tagCoverage').textContent = `当前窗口已标注曲风 ${w.tagged} / ${w.plays} 次 · 本机另有 ${r.excluded_work} 条工作选曲已自动排除在画像统计之外。`
}

for (const b of $('rangeTabs').querySelectorAll('[data-range]')) {
  b.onclick = () => {
    activeRange = b.dataset.range
    for (const x of $('rangeTabs').querySelectorAll('[data-range]')) {
      x.classList.toggle('active', x === b)
    }
    if (data) renderReport()
  }
}

// ============================================================================
// View 4: Memory & Choices
// ============================================================================

function formatStamp(epochSec) {
  return new Date(epochSec * 1000).toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false
  })
}

function historyRow(r) {
  const badges = [
    el('span', formatStamp(r.at), 'mono-readout'),
    el('span', r.origin === 'import' ? '历史导入' : '一起听', r.origin === 'import' ? 'badge-import' : 'badge-together'),
  ]
  if (r.context === 'work') badges.push(el('span', '工作选曲 · 不计入画像', 'badge-work'))
  if (r.genre) badges.push(el('span', r.genre, 'tiny-tag'))
  if (r.language) badges.push(el('span', r.language, 'tiny-tag'))
  if (!r.genre && r.context === 'personal') badges.push(el('span', '待补曲风', 'tiny-tag'))

  const editBtn = el('button', r.note ? '编辑故事' : '写故事 / 标签', 'row-btn')
  editBtn.type = 'button'
  editBtn.onclick = () => openEditModal(r)

  const delAction = confirmAction('删除', '确认删除', async () => {
    await api('delete', { id: r.id })
    await refresh()
    notify('已删除该条听歌记忆。')
  })

  return box(
    'memory-item',
    box(
      'memory-main',
      box(
        'memory-title-line',
        el('strong', r.title, 'memory-song'),
        el('span', r.artist + (r.album ? ' · ' + r.album : ''), 'memory-artist')
      ),
      box('memory-meta-row', ...badges),
      r.note ? el('div', r.note, 'memory-story') : null
    ),
    box('row-actions', editBtn, delAction)
  )
}

function renderHistory() {
  const badge = $('memoryBadge')
  badge.hidden = !data.total
  badge.textContent = String(data.total)

  const pages = Math.max(1, Math.ceil(data.total / 30))
  $('page').textContent = `第 ${page} / ${pages} 页  ·  共 ${data.total} 条`
  $('prev').hidden = page <= 1
  $('next').hidden = page >= pages

  const q = memoryQuery.trim().toLowerCase()
  const visibleHistory = data.history.filter(r => {
    if (memoryFilter === 'together' && r.origin !== 'together') return false
    if (memoryFilter === 'import' && r.origin !== 'import') return false
    if (memoryFilter === 'noted' && !r.note) return false
    if (memoryFilter === 'untagged' && r.genre) return false
    if (memoryFilter === 'work' && r.context !== 'work') return false
    if (q) {
      const hay = `${r.title} ${r.artist} ${r.album} ${r.note} ${r.genre} ${r.language}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })

  if (!data.total) {
    $('history').replaceChildren(el('div', '还没有听歌记忆。开启右舱「个人陪听」一起听满 15 秒，或导入一份历史记录，第一首歌就会留在这里。', 'empty-state'))
  } else if (!visibleHistory.length) {
    $('history').replaceChildren(el('div', '本页没有匹配当前筛选条件的记录，可清空搜索词或翻页查看。', 'empty-state'))
  } else {
    $('history').replaceChildren(...visibleHistory.map(historyRow))
  }

  const visibleChoices = data.choices.filter(c => {
    if (choiceFilter === 'like') return c.vote === 'like'
    if (choiceFilter === 'offered') return Boolean(c.offered)
    if (choiceFilter === 'favorite') return Boolean(c.favorite)
    if (choiceFilter === 'pass') return c.vote === 'pass'
    return true
  })

  if (!data.choices.length) {
    $('choices').replaceChildren(el('div', `这里会收好你点过的红心、递给${companionName}的安利和略过标记。`, 'empty-state'))
  } else if (!visibleChoices.length) {
    $('choices').replaceChildren(el('div', '该分类下暂无歌曲反馈记录。', 'empty-state'))
  } else {
    $('choices').replaceChildren(...visibleChoices.map(c => {
      const tags = []
      if (c.vote === 'like') tags.push(el('span', '♥ 喜欢', 'tiny-tag tag-heart'))
      if (c.offered) tags.push(el('span', `安利给${companionName}`, 'tiny-tag tag-gift'))
      if (c.favorite) tags.push(el('span', '导入的喜欢', 'tiny-tag'))
      if (c.vote === 'pass') tags.push(el('span', '暂时略过', 'tiny-tag'))
      if (c.language) tags.push(el('span', c.language, 'tiny-tag'))
      if (c.genre) tags.push(el('span', c.genre, 'tiny-tag'))

      const actions = box('row-actions')
      if (c.vote) {
        actions.append(btn(c.vote === 'pass' ? '恢复推荐' : '撤销评价', () => rate(c.key, 'reset'), 'row-btn'))
      }
      actions.append(confirmAction('移除', '确认移除', async () => {
        await api('forget', { key: c.key })
        await refresh()
        notify('已从本机移除该条收藏与评价记录。')
      }))

      return box(
        'memory-item',
        box(
          'memory-main',
          box(
            'memory-title-line',
            el('strong', c.title, 'memory-song'),
            el('span', c.artist + (c.album ? ' · ' + c.album : ''), 'memory-artist')
          ),
          box('memory-meta-row', ...tags)
        ),
        actions
      )
    }))
  }
}

$('memorySearch').oninput = e => {
  memoryQuery = e.target.value
  if (data) renderHistory()
}

for (const b of $('memoryFilters').querySelectorAll('[data-mfilter]')) {
  b.onclick = () => {
    memoryFilter = b.dataset.mfilter
    for (const x of $('memoryFilters').querySelectorAll('[data-mfilter]')) {
      x.classList.toggle('active', x === b)
    }
    if (data) renderHistory()
  }
}

for (const b of $('choiceFilters').querySelectorAll('[data-cfilter]')) {
  b.onclick = () => {
    choiceFilter = b.dataset.cfilter
    for (const x of $('choiceFilters').querySelectorAll('[data-cfilter]')) {
      x.classList.toggle('active', x === b)
    }
    if (data) renderHistory()
  }
}

// ============================================================================
// Engine & Mode Synchronization
// ============================================================================

function syncEngineUI() {
  const meta = ENGINE_META[engine] || ENGINE_META.qqmusic
  document.documentElement.dataset.desktop = desktop ? 'true' : 'false'
  document.documentElement.dataset.engine = engine

  $('brandSub').textContent = desktop ? '帆影音乐' : '陪听室'
  $('footerBrand').textContent = desktop ? `帆影音乐 · ${meta.label}` : '音乐陪听室 · 本地运行'
  $('youChannelLabel').textContent = meta.channel
  $('manageLabel').textContent = desktop ? '设置' : '导入与设置'

  // Topbar desktop controls
  $('engineWrap').hidden = !desktop
  $('desktopWinActions').hidden = !desktop
  $('dockMiniBtn').hidden = !desktop
  $('engineLabel').textContent = meta.short
  $('dockEngineTag').textContent = meta.short
  $('miniEngineTag').textContent = meta.short

  for (const opt of $('engineMenu').querySelectorAll('[data-switch-engine]')) {
    const active = opt.dataset.switchEngine === engine
    opt.classList.toggle('is-active', active)
    opt.setAttribute('aria-checked', String(active))
  }

  const extra = $('engineMenuExtra')
  const extraBtns = []
  if (desktop && hasCap('choose_folder')) {
    extraBtns.push(btn('选择本地音乐目录…', () => {
      closeEngineMenu()
      requestFolderPick()
    }, 'engine-extra-btn'))
  }
  if (engine === 'qqmusic' && hasCap('launch')) {
    extraBtns.push(btn('启动 QQ 音乐客户端', () => {
      closeEngineMenu()
      return runTransport('launch')
    }, 'engine-extra-btn'))
  }
  extra.hidden = !extraBtns.length
  extra.replaceChildren(...extraBtns)

  // Demo isolation (keep #manage, #import, #autoTags hidden in demo!)
  $('demoBanner').hidden = !demo
  $('demoSwitchActions').hidden = !(demo && desktop)
  $('manage').hidden = demo
  $('import').hidden = demo

  const showAutoTags = !demo && engine === 'qqmusic'
  $('autoTags').closest('label').hidden = !showAutoTags
  if (!showAutoTags) $('autoTags').checked = false

  // Discover vs Local quick section
  $('discoverSection').hidden = engine === 'local'
  $('localQuickSection').hidden = engine !== 'local'
  if (engine === 'local') {
    updateLocalQuickCard()
  }

  // Explore tab visibility & copy
  const showExplore = hasCap('search') || hasCap('library') || hasCap('choose_folder')
  $('exploreTab').hidden = !showExplore
  if (engine === 'local') {
    $('exploreTab').textContent = '本地曲库'
    $('exploreHeading').textContent = '本地曲库'
    $('exploreSub').textContent = '直接播放所选目录中的 MP3 / WAV 文件，支持按文件名或关键词筛选。'
    $('searchInput').placeholder = '筛选本地歌名或歌手（最多展示 200 首）…'
  } else if (demo) {
    $('exploreTab').textContent = '示例曲库'
    $('exploreHeading').textContent = '示例曲库'
    $('exploreSub').textContent = '离线演示内全部虚构示例曲目，点选后无声模拟切换。'
    $('searchInput').placeholder = '筛选示例曲目（留空显示全部）…'
  } else {
    $('exploreTab').textContent = '搜索曲库'
    $('exploreHeading').textContent = '搜索与曲库'
    $('exploreSub').textContent = '浏览曲库无需启动 QQ 音乐。点「官方页」会打开浏览器，桌面点播需已运行的官方客户端。'
    $('searchInput').placeholder = '搜索歌名、歌手或专辑…'
  }
  $('chooseFolderBtn').hidden = !(desktop && hasCap('choose_folder'))

  // Review & Memory subtitles in demo
  if (demo) {
    $('discoverHint').textContent = '从示例曲库挑选，试试不同的选曲方向'
    document.querySelector('#review .section-sub').textContent = '比较两周的示例记录，工作选曲不参与统计。'
    document.querySelector('#memory .section-sub').textContent = '可编辑示例记录。修改只在本次演示中保留。'
  } else if (engine === 'local') {
    document.querySelector('#review .section-sub').textContent = '基于本机个人听歌记录与明确反馈统计，工作选曲自动排除在外。'
    document.querySelector('#memory .section-sub').textContent = '全部数据只留在这台电脑上。本地音乐与跨引擎听歌记录统一留档。'
  }

  // Persistent Bottom Player Dock (desktop or control-capable, hidden in embed)
  const isEmbed = document.documentElement.dataset.embed === 'true'
  const showDock = !isEmbed && (desktop || hasCap('control'))
  $('playerDock').hidden = !showDock
  document.documentElement.dataset.hasDock = showDock ? 'true' : 'false'
  $('deckTransport').hidden = !hasCap('control')

  updateDeckPlayLabel()
  renderPlaylistsBlock()

  if (desktop && !hostReadySent) {
    hostReadySent = true
    hostPost({ action: 'ready' })
  }
}

$('demoHelp').onclick = () => showModal(
  '试着交换一只耳机',
  box('modal-section', el('h3', '把《末班渡轮》安利给搭子'),
    el('p', '示例里你们已经在三个不同的日子一起听过它。安利后，去唱片架点「成长收录」看看。')),
  box('modal-section', el('h3', '一起挑下一首'),
    el('p', '点「淘一批新歌」，喜欢就收架。选好唱片后点「模拟切歌」，看看右边的播放器。')),
  box('modal-section', el('h3', '翻翻两周的记录'),
    el('p', '在「听歌画像」里比较两周的常听歌手。你还可以在「音乐记忆」里把工作选曲改成个人听歌，观察统计如何变化。')),
  el('p', desktop ? '演示使用独立的临时库。点击顶栏引擎按钮即可随时切回 QQ 音乐或本地音乐。' : '演示使用独立的临时库。要接入自己的播放器和记忆，请关闭页面，运行不带 --demo 的 qqm-companion。', 'modal-hint')
)

async function refresh(targetPage = page) {
  const snapshot = await api('state', { page: targetPage })
  if (!snapshot.history.length && targetPage > 1) return refresh(1)
  if (!data && ['day', 'dusk'].includes(snapshot.theme)) {
    document.documentElement.dataset.theme = snapshot.theme
  }
  data = snapshot
  demo = Boolean(data.demo)
  desktop = Boolean(data.desktop) || urlParams.get('desktop') === '1'
  engine = data.engine || (demo ? 'demo' : 'qqmusic')
  capabilities = Array.isArray(data.capabilities) ? data.capabilities : null
  companionName = data.companion_name || '音乐搭子'

  const suffix = demo ? '离线演示' : (desktop ? '帆影音乐' : '陪听室')
  document.title = companionName + ' · ' + suffix
  for (const element of document.querySelectorAll('[data-companion]')) {
    element.textContent = companionName
    element.title = companionName
  }

  page = data.page
  syncEngineUI()
  renderRoom()
  renderReport()
  renderHistory()
  applyRecordingMode(data.context)
  syncHeartButtons()

  if (engine === 'local' && hasCap('search') && !localLoadedOnce) {
    runSearch('')
  }
}

bind($('prev'), () => refresh(page - 1))
bind($('next'), () => refresh(page + 1))

function openEditModal(r) {
  const context = el('select', null, 'form-select')
  context.add(new Option('个人听歌 · 参与听歌画像与选歌', 'personal'))
  context.add(new Option('工作选曲 · 仅留档，不计入画像', 'work'))
  context.value = r.context

  const genre = el('input', null, 'form-input')
  genre.value = r.genre
  genre.placeholder = '例如 Pop / Rock / Animation'

  const genreChips = box('preset-chips', ...GENRE_PRESETS.map(g => {
    const chip = el('button', g, 'preset-chip')
    chip.type = 'button'
    chip.onclick = () => { genre.value = g }
    return chip
  }))

  const language = el('input', null, 'form-input')
  language.value = r.language
  language.placeholder = '例如 国语 / 日语 / 英语'

  const langChips = box('preset-chips', ...LANG_PRESETS.map(l => {
    const chip = el('button', l, 'preset-chip')
    chip.type = 'button'
    chip.onclick = () => { language.value = l }
    return chip
  }))

  const note = el('textarea', null, 'form-textarea')
  note.value = r.note
  note.maxLength = 300
  note.placeholder = '写下听到这首歌时的画面、心情或共同记忆（仅保存在本机）…'
  const countHint = el('small', `${note.value.length} / 300`, 'mono-readout')
  note.oninput = () => { countHint.textContent = `${note.value.length} / 300` }

  const field = (labelText, ...children) => {
    const wrap = el('label', null, 'form-field')
    wrap.append(el('span', labelText), ...children)
    return wrap
  }

  const allowOnlineMatch = !demo && engine === 'qqmusic'

  showModal(
    '编辑听歌记忆',
    box(
      'modal-section',
      el('strong', r.title + ' · ' + r.artist),
      el('span', formatStamp(r.at) + (r.album ? '  ·  ' + r.album : ''), 'modal-hint')
    ),
    field('听歌场景', context),
    field('曲风标签（保持统一命名以便统计）', genre, genreChips),
    field('语种', language, langChips),
    field(demo ? '示例备注 · 退出演示后清除' : '此刻的故事或备注 · 仅存本机', note, countHint),
    box(
      'modal-actions',
      btn('保存修改', async () => {
        await api('edit', {
          id: r.id,
          context: context.value,
          genre: genre.value,
          language: language.value,
          note: note.value,
        })
        modal.close()
        await refresh()
        notify('已保存这条音乐记忆。')
      }, 'btn-amber'),
      allowOnlineMatch ? btn('向曲库查标签', async () => {
        const matched = await api('match', { id: r.id })
        genre.value = matched.genre || genre.value
        language.value = matched.language || language.value
        notify(matched.genre || matched.language ? '已填入匹配到的曲库标签，请点击保存修改。' : '公开曲库暂未提供这首歌的标签。')
      }, 'btn-surface') : null
    ),
    el('p', allowOnlineMatch
      ? '查标签仅在歌名、歌手与专辑版本唯一匹配时填入，不会上传你的私人备注。'
      : '离线与本地模式下标签仅在本机手动调整，不联网查询。', 'modal-hint')
  )
}

function applyRecordingMode(context) {
  recording = context
  const activeMode = context || 'off'
  for (const b of $('modeSwitch').querySelectorAll('[data-mode]')) {
    b.classList.toggle('active', b.dataset.mode === activeMode)
  }

  const badge = $('sampleBadge')
  badge.className = 'sample-badge' + (context === 'personal' ? ' is-personal' : context === 'work' ? ' is-work' : '')
  badge.textContent = context === 'personal'
    ? '个人陪听采样中'
    : context === 'work'
      ? '工作选曲记录中'
      : '只读未记录'

  if (demo) {
    $('privacy').textContent = '离线演示 · 退出服务后重置'
    $('recordNote').textContent = context
      ? '只记录模拟进度。满 15 秒后，到「音乐记忆」查看新增的示例。'
      : '试试把这首歌安利给搭子，或在左侧唱盘选择「模拟切歌」。'
    return
  }

  $('privacy').textContent = '本机保存 · ' + (
    context === 'personal' ? '个人陪听记录中' : context === 'work' ? '工作选曲记录中' : '陪听记录已关闭'
  )

  $('recordNote').textContent = context === 'personal'
    ? '正在观察播放进度：同一首累计播放满 15 秒自动记入记忆，暂停或拖进度不重复计次。'
    : context === 'work'
      ? '工作选曲会保存在音乐记忆列表中，但不会混入你的听歌画像与陪听推荐权重。'
      : '当前仅实时显示在播曲目，不写入任何本地历史。点击上方模式即可随时开启陪听。'
}

async function setRecordingMode(mode) {
  const context = mode === 'off' ? null : mode
  const tags = !demo && engine === 'qqmusic' && context === 'personal' && $('autoTags').checked
  const res = await api('record', { context, tags })
  applyRecordingMode(res.context)
  await tick()
}

for (const b of $('modeSwitch').querySelectorAll('[data-mode]')) {
  bind(b, async () => {
    const target = b.dataset.mode
    if ((recording || 'off') === target) return
    await setRecordingMode(target)
    notify(
      target === 'personal' ? '已开启个人陪听记录。'
        : target === 'work' ? '已切换为工作选曲记录（不计入画像）。'
          : '已暂停陪听记录。'
    )
  })
}

$('autoTags').onchange = async () => {
  if (recording === 'personal' && engine === 'qqmusic' && !demo) {
    try {
      await setRecordingMode('personal')
      notify($('autoTags').checked ? '已开启个人陪听自动补全标签。' : '已关闭自动查标签。')
    } catch (e) {
      notify(e.message)
    }
  }
}

function formatMs(ms) {
  const sec = Math.max(0, Math.floor((ms || 0) / 1000))
  return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0')
}

function syncHeartButtons() {
  const hasCur = Boolean(current && current.key)
  const liked = Boolean(hasCur && data?.choices?.some(c => c.key === current.key && c.vote === 'like'))
  for (const id of ['dockHeart', 'miniHeart']) {
    const node = $(id)
    node.disabled = !hasCur
    node.setAttribute('aria-pressed', String(liked))
    node.title = liked ? '已标记喜欢或安利' : '喜欢当前歌曲'
  }
}

async function toggleCurrentHeart() {
  if (!current?.key) return
  const key = current.key
  const liked = Boolean(data?.choices?.some(c => c.key === key && c.vote === 'like'))
  await rate(key, liked ? 'reset' : 'like')
  syncHeartButtons()
}

bind($('dockHeart'), toggleCurrentHeart)
bind($('miniHeart'), toggleCurrentHeart)

async function runTransport(action) {
  if (action === 'launch') {
    await api('control', { action: 'launch' })
    notify('已请求启动 QQ 音乐客户端，正在等待播放器就绪…')
    setTimeout(() => { tick().catch(() => {}) }, 1800)
    return
  }
  if (hasCap('control')) {
    await api('control', { action })
    setTimeout(() => { tick().catch(() => {}) }, 280)
    return
  }
  if (demo && (action === 'next' || action === 'prev') && data?.picks?.length) {
    const idx = data.picks.findIndex(s => s.key === current?.key)
    const nextIdx = (idx + (action === 'next' ? 1 : -1) + data.picks.length) % data.picks.length
    const target = data.picks[nextIdx]
    await api('simulate', { key: target.key })
    await tick()
    notify(`已模拟切换到《${target.title}》。`)
  }
}

function bindTransportButtons() {
  const playToggle = () => runTransport(current?.status === 'playing' ? 'pause' : 'play')
  bind($('deckPrev'), () => runTransport('prev'))
  bind($('deckPlayPause'), playToggle)
  bind($('deckNext'), () => runTransport('next'))
  bind($('dockPrev'), () => runTransport('prev'))
  bind($('dockPlayPause'), playToggle)
  bind($('dockNext'), () => runTransport('next'))
  bind($('miniPrev'), () => runTransport('prev'))
  bind($('miniPlayPause'), playToggle)
  bind($('miniNext'), () => runTransport('next'))
}
bindTransportButtons()

function updateEngineNotice(nowResp) {
  const notice = $('engineNotice')
  const quickDeck = $('deckQuickBtn')
  const quickMini = $('miniQuickBtn')
  quickDeck.hidden = true
  quickMini.hidden = true

  if (demo || nowResp?.current) {
    notice.hidden = true
    return
  }

  const code = nowResp?.code || null
  const msg = nowResp?.message || ''
  let title = ''
  let text = ''
  const actions = []

  if (engine === 'local') {
    if (localLoadedOnce && localTrackKeys.size === 0) {
      title = '尚未选择本地音乐目录'
      text = '选择一个包含 MP3 或 WAV 音频的本地文件夹，即可直接播放与开启陪听。'
    } else if (code) {
      title = '本地播放器待机中'
      text = msg || '在「本地曲库」点击任意歌曲即可开始播放。'
    }
    if (desktop && hasCap('choose_folder')) {
      actions.push(btn('选择音乐目录', () => requestFolderPick(), 'btn-amber-sm'))
      quickDeck.textContent = '选择目录'
      quickDeck.onclick = requestFolderPick
      quickDeck.hidden = false
      quickMini.textContent = '选目录'
      quickMini.onclick = requestFolderPick
      quickMini.hidden = false
    }
    if (localTrackKeys.size > 0 && hasCap('search')) {
      actions.push(btn('打开本地曲库', () => switchTab('explore'), 'btn-surface'))
    }
  } else if (engine === 'qqmusic') {
    if (code === 'PLAYER_NOT_RUNNING' || code === 'PLAYER_NOT_INSTALLED') {
      title = code === 'PLAYER_NOT_INSTALLED' ? '未检测到 QQ 音乐客户端' : 'QQ 音乐尚未运行'
      text = '可以直接搜歌、查看官方歌曲页，或用帆影播放本地音乐。桌面点播需要启动 QQ 音乐。'
      if (hasCap('search') && activeTab !== 'explore') {
        actions.push(btn('浏览曲库', () => switchTab('explore'), 'btn-amber-sm'))
      }
      if (hasCap('launch') && code !== 'PLAYER_NOT_INSTALLED') {
        actions.push(btn('启动 QQ 音乐', () => runTransport('launch'), 'btn-surface'))
        quickDeck.textContent = '启动 QQ 音乐'
        quickDeck.onclick = () => runTransport('launch').catch(e => notify(e.message))
        quickDeck.hidden = false
        quickMini.textContent = '启动 QQ'
        quickMini.onclick = () => runTransport('launch').catch(e => notify(e.message))
        quickMini.hidden = false
      }
      if (desktop) {
        actions.push(btn('先试离线演示', () => switchEngine('demo'), 'btn-surface'))
        actions.push(btn('切到本地音乐', () => switchEngine('local'), 'btn-surface'))
      }
    } else if (code === 'PLAYER_NO_SESSION') {
      title = '等待 QQ 音乐加载歌曲'
      text = msg || '在 QQ 音乐播放一首歌即可同步进度，也可以直接去「搜索曲库」点播。'
      if (hasCap('search')) {
        actions.push(btn('前往搜索曲库', () => switchTab('explore'), 'btn-amber-sm'))
      }
    } else if (code) {
      title = '播放器暂未就绪'
      text = msg || '请确认官方客户端状态，或切换其他可用引擎。'
      if (desktop) {
        actions.push(btn('切换引擎', () => $('engineBtn').click(), 'btn-surface'))
      }
    }
  }

  if (!title) {
    notice.hidden = true
    return
  }
  $('engineNoticeTitle').textContent = title
  $('engineNoticeText').textContent = text
  $('engineNoticeActions').replaceChildren(...actions)
  notice.hidden = false
}

function syncPlayPauseVisuals(isPlaying, canControl) {
  const canStep = canControl || (demo && Boolean(data?.picks?.length))
  const ctrls = current?.controls || null
  const allowPrev = canControl ? (ctrls ? Boolean(ctrls.prev) : Boolean(current)) : canStep
  const allowNext = canControl ? (ctrls ? Boolean(ctrls.next) : Boolean(current)) : canStep
  const allowPlay = canControl
    ? (ctrls ? Boolean(isPlaying ? ctrls.pause : ctrls.play) : Boolean(current))
    : false

  for (const [playId, pauseId, btnId] of [
    ['deckPlayIcon', 'deckPauseIcon', 'deckPlayPause'],
    ['dockPlayIcon', 'dockPauseIcon', 'dockPlayPause'],
    ['miniPlayIcon', 'miniPauseIcon', 'miniPlayPause'],
  ]) {
    $(playId).toggleAttribute('hidden', Boolean(isPlaying))
    $(pauseId).toggleAttribute('hidden', !isPlaying)
    $(btnId).disabled = !allowPlay
    $(btnId).title = isPlaying ? '暂停' : '播放'
    $(btnId).setAttribute('aria-label', $(btnId).title)
  }

  for (const id of ['deckPrev', 'dockPrev', 'miniPrev']) $(id).disabled = !allowPrev
  for (const id of ['deckNext', 'dockNext', 'miniNext']) $(id).disabled = !allowNext

  $('dockVinyl').classList.toggle('is-playing', Boolean(isPlaying))
  $('miniVinyl').classList.toggle('is-playing', Boolean(isPlaying))
}

async function tick() {
  if (running) return
  running = true
  try {
    const t = await api('now')
    current = t.current
    const wasMissing = qqWindowMissing()
    lastNowCode = t.code || null
    if (wasMissing !== qqWindowMissing()) {
      $('playConfirm').hidden = true
      updateDeckPlayLabel()
      if (activeTab === 'explore') renderExploreResults()
    }
    applyRecordingMode(t.context)

    const isPlaying = current?.status === 'playing'
    const meta = ENGINE_META[engine] || ENGINE_META.qqmusic
    $('eqBars').classList.toggle('is-playing', Boolean(isPlaying))
    $('engineDot').className = 'signal-dot' + (recording ? ' is-rec' : (isPlaying || current) ? ' is-live' : '')

    if (current) {
      const artistFull = current.artist + (current.album ? '  ·  ' + current.album : '')
      $('playing').textContent = current.title
      $('playingArtist').textContent = artistFull
      $('status').textContent = demo
        ? '模拟进度 · 无声'
        : meta.short + ' · ' + (isPlaying ? '正在播放' : '已暂停')
      $('miniTrack').textContent = current.title + ' · ' + current.artist
      $('miniDot').className = 'signal-dot' + (recording ? ' is-rec' : isPlaying ? ' is-live' : '')

      const end = Math.max(1, current.end_ms || 1)
      const pos = Math.min(end, Math.max(0, current.position_ms || 0))
      const pct = Math.min(100, Math.max(0, (pos / end) * 100))
      const nowStr = formatMs(pos)
      const totalStr = formatMs(current.end_ms || 0)

      $('bar').max = end
      $('bar').value = pos
      $('barSvgFill').setAttribute('width', String(Math.round((pos / end) * 300)))
      $('timeNow').textContent = nowStr
      $('timeTotal').textContent = totalStr

      // Sync bottom dock & mini bar
      $('dockTitle').textContent = current.title
      $('dockSub').textContent = current.artist
      $('dockTimeNow').textContent = nowStr
      $('dockTimeTotal').textContent = totalStr
      $('dockBarFill').style.width = pct + '%'

      $('miniSongTitle').textContent = current.title
      $('miniSongSub').textContent = current.artist
      $('miniTime').textContent = current.end_ms ? `${nowStr} / ${totalStr}` : ''
      $('miniRing').style.strokeDasharray = `${pct} 100`
      $('miniProgressFill').style.width = pct + '%'

      const alreadyOffered = Boolean(data?.choices?.some(c => c.key === current.key && c.offered))
      $('offerLabel').textContent = alreadyOffered ? `已安利给${companionName} · 再递一次` : `把这首安利给${companionName}`
      const onShelf = Boolean(data?.shelf?.some(s => s.key === current.key))
      $('offerHint').textContent = alreadyOffered
        ? (onShelf ? '已收进唱片架' : '分两天一起听过即可收入唱片架')
        : `${companionName}会挑一首不同的歌回应你`
    } else {
      const idleHint = engine === 'local'
        ? '在「本地曲库」点选 MP3 / WAV 即可开始播放'
        : '可直接浏览曲库。启动官方客户端并播放歌曲后，这里会同步在播。'
      $('playing').textContent = t.message || `等待 ${meta.short} 播放会话`
      $('playingArtist').textContent = idleHint
      $('status').textContent = `${meta.short} · 待机`
      $('miniTrack').textContent = recording ? '陪听开启 · 等待播放' : '等待播放器'
      $('miniDot').className = 'signal-dot' + (recording ? ' is-rec' : '')
      $('bar').max = 1
      $('bar').value = 0
      $('barSvgFill').setAttribute('width', '0')
      $('timeNow').textContent = '0:00'
      $('timeTotal').textContent = '0:00'

      $('dockTitle').textContent = t.message || '等待播放'
      $('dockSub').textContent = meta.short + ' · 待机'
      $('dockTimeNow').textContent = '0:00'
      $('dockTimeTotal').textContent = '0:00'
      $('dockBarFill').style.width = '0%'

      $('miniSongTitle').textContent = t.message || '等待音乐'
      $('miniSongSub').textContent = meta.short + ' · 待机'
      $('miniTime').textContent = ''
      $('miniRing').style.strokeDasharray = '0 100'
      $('miniProgressFill').style.width = '0%'

      $('offerLabel').textContent = `把这首安利给${companionName}`
      $('offerHint').textContent = '播放歌曲后即可递过耳机'
    }

    $('offer').disabled = !current
    syncHeartButtons()
    syncPlayPauseVisuals(isPlaying, hasCap('control'))
    updateEngineNotice(t)
    if (activeTab === 'explore') {
      for (const row of $('searchResults').querySelectorAll('.track-row')) {
        row.classList.toggle('is-playing', isCurrentTrack(row.dataset.key))
      }
    }

    if (t.added) await refresh()
    if (t.enrich && !demo && engine === 'qqmusic') {
      api('enrich', { id: t.added }).then(result => {
        if (result.message) {
          $('autoTags').checked = false
          notify(result.message)
        }
        if (result.updated) return refresh()
      }).catch(e => notify(e.message))
    }
  } catch (e) {
    $('status').textContent = '连接已断开'
    $('playing').textContent = e.message
    $('dockTitle').textContent = '连接已断开'
    $('miniSongTitle').textContent = '连接已断开'
    $('eqBars').classList.remove('is-playing')
    $('offer').disabled = true
    syncPlayPauseVisuals(false, false)
  } finally {
    running = false
  }
}

bind($('offer'), async () => {
  if (!current) return
  const key = current.key
  await api('offer', { key })
  await refresh()
  await tick()
  const reply = data.picks.find(s => s.key !== key)
  if (reply) displayPick(reply, true)
  notify('收到你的安利了。' + (reply ? `换我递给你这首《${reply.title}》。` : '暂时没有其他可换的选曲。'))
})

async function rate(key, vote) {
  await api('rate', { key, vote })
  await refresh()
  notify(({
    like: '记下了这颗红心，画像和选曲权重已更新。',
    pass: '这首暂时收进架子深处，随时可在下方唱片架或音乐记忆里取回。',
    reset: '已恢复这首歌的默认状态。',
  })[vote])
}

bind($('like'), () => {
  if (!song) return
  const liked = data.choices.some(c => c.key === song.key && c.vote === 'like')
  return rate(song.key, liked ? 'reset' : 'like')
})

bind($('pass'), () => song && rate(song.key, 'pass'))

bind($('play'), async () => {
  if (!song) return
  if (demo) {
    const chosen = song
    await api('simulate', { key: chosen.key })
    await tick()
    notify(`已模拟切换到《${chosen.title}》，不会发出声音。`)
    return
  }
  if (engine === 'local') {
    if (song.local_key || localTrackKeys.has(song.key)) {
      const chosen = song
      await api('play-result', { key: chosen.local_key || chosen.key, confirm: true })
      await tick()
      notify(`正在播放本地曲目《${chosen.title}》。`)
    } else {
      switchTab('explore')
      notify('请从本地曲库选择目录中的音频文件播放。')
    }
    return
  }
  if (qqWindowMissing()) {
    switchTab('explore')
    $('searchInput').value = song.title
    await runSearch(song.title)
    return
  }
  $('confirmTitle').textContent = song.title
  $('playConfirm').hidden = false
  $('confirmPlayGo').focus()
})

$('confirmPlayCancel').onclick = () => {
  $('playConfirm').hidden = true
}

bind($('confirmPlayGo'), async () => {
  if (!song) return
  const chosen = song
  $('playConfirm').hidden = true
  notify(`正在请求 QQ 音乐播放《${chosen.title}》…`)
  await api('play', { key: chosen.key })
  await tick()
  notify(`已在 QQ 音乐确认播放《${chosen.title}》。`)
})

async function startQrLogin() {
  if (demo || engine !== 'qqmusic') return
  const { image } = await api('login')
  if (!modal.open) return
  const qr = el('img')
  qr.src = 'data:image/png;base64,' + image
  qr.alt = 'QQ 音乐本人登录二维码'
  const desc = el('p', '请本人使用手机 QQ 扫码确认授权，二维码有效期约两分钟。', 'modal-hint')
  const backBtn = el('button', '返回设置', 'btn-surface')
  backBtn.type = 'button'
  backBtn.onclick = () => {
    qrActive = false
    openManageModal()
  }

  showModal(
    '手机 QQ 扫码授权',
    box('modal-section', box('qr-frame', qr), desc),
    box('modal-actions', backBtn)
  )
  qrActive = true

  while (qr.isConnected && modal.open && qrActive) {
    await new Promise(resolve => setTimeout(resolve, 2800))
    if (!qr.isConnected || !modal.open || !qrActive) return
    const { status } = await api('poll')
    if (!qr.isConnected || !modal.open || !qrActive) return
    if (status === 'DONE') {
      qrActive = false
      playlistsAuthNeeded = false
      openManageModal()
      notify('登录授权已更新，现在可以同步「我喜欢」和个人歌单了。')
      return
    }
    if (status === 'CONF') {
      desc.textContent = '已扫码，请在手机 QQ 上点击确认登录…'
    }
    if (status === 'TIMEOUT' || status === 'REFUSE') {
      qrActive = false
      openManageModal()
      notify('本次扫码已结束或过期，需要时可重新发起。')
      return
    }
  }
}

function openManageModal() {
  if (demo) return

  const sections = []

  // Section 1 (Desktop): Companion Name, Window & Engine Controls
  if (desktop) {
    const nameInput = el('input', null, 'form-input')
    nameInput.maxLength = 32
    nameInput.value = companionName
    nameInput.placeholder = '默认显示「音乐搭子」'
    nameInput.setAttribute('aria-label', '陪听者名称')

    const engineCards = [
      ['qqmusic', 'QQ 音乐', '搜歌、歌单、SMTC 与桌面点播'],
      ['local', '本地音乐', '直接播放本机 MP3 / WAV 目录'],
      ['demo', '离线演示', '临时示例库，无声体验'],
    ].map(([id, title, sub]) => {
      const card = el('button', null, 'engine-card' + (engine === id ? ' is-active' : ''))
      card.type = 'button'
      card.append(el('strong', title), el('small', sub))
      card.onclick = () => {
        if (engine !== id) {
          modal.close()
          switchEngine(id)
        }
      }
      return card
    })

    const capChips = (Array.isArray(capabilities) ? capabilities : []).map(c =>
      el('span', CAP_LABELS[c] || c, 'tiny-tag')
    )

    const engineActions = []
    if (hasCap('choose_folder')) {
      engineActions.push(btn('选择本地音乐目录', () => {
        modal.close()
        requestFolderPick()
      }, 'btn-amber-sm'))
    }
    if (engine === 'qqmusic' && hasCap('launch')) {
      engineActions.push(btn('启动 QQ 音乐', () => runTransport('launch'), 'btn-surface'))
    }

    sections.push(
      box(
        'modal-section',
        el('h3', '陪听者与桌面窗口'),
        box(
          'inline-row',
          nameInput,
          btn('保存名称', async () => {
            const res = await api('settings', { name: nameInput.value.trim() })
            companionName = res?.companion_name || nameInput.value.trim() || '音乐搭子'
            await refresh()
            notify(`已将陪听者名称保存为「${companionName}」。`)
          }, 'btn-amber-sm')
        ),
        box(
          'modal-actions',
          btn('切换迷你条', () => { modal.close(); hostPost({ action: 'mini' }) }, 'btn-surface'),
          btn('收至托盘', () => { modal.close(); hostPost({ action: 'tray' }) }, 'btn-surface'),
          btn('DSH Go 停靠栏', () => { hostPost({ action: 'dock' }); notify('已向桌面宿主发送 DSH Go 停靠栏请求。') }, 'btn-surface'),
          confirmAction('完全退出', '确认退出帆影', () => { hostPost({ action: 'exit' }) }, 'row-btn danger-text')
        ),
        el('p', '关闭主窗默认收至系统托盘；可在托盘菜单随时恢复、切迷你条或完全退出。', 'modal-hint')
      ),
      box(
        'modal-section',
        el('h3', '音乐引擎与能力'),
        box('engine-card-grid', ...engineCards),
        capChips.length ? box('cap-chips', el('span', '当前引擎能力：', 'modal-hint'), ...capChips) : null,
        engineActions.length ? box('modal-actions', ...engineActions) : null
      )
    )
  }

  // Section 2: Import History (CSV / JSON)
  const fileInput = el('input')
  fileInput.type = 'file'
  fileInput.accept = '.json,.csv'
  fileInput.hidden = true
  fileInput.setAttribute('aria-label', '选择听歌历史文件')

  let pickedFile = null
  const dropTitle = el('div', '点击选择或将 CSV / JSON 历史文件拖入此处', 'dropzone-title')
  const dropSub = el('div', 'UTF-8 编码 · 单次上限 4 MB / 10,000 条 · 必填 played_at, title, artist', 'dropzone-sub')
  const dropzone = box('dropzone', dropTitle, dropSub, fileInput)

  const selectFile = f => {
    if (!f) return
    pickedFile = f
    const kb = Math.max(1, Math.round(f.size / 1024))
    dropTitle.textContent = `已就绪：${f.name}（${kb} KB）`
    dropSub.textContent = '点击下方「开始导入」写入本机记忆，重复时间戳会自动跳过'
  }

  dropzone.onclick = () => fileInput.click()
  fileInput.onchange = () => selectFile(fileInput.files[0])
  dropzone.ondragover = e => {
    e.preventDefault()
    dropzone.classList.add('is-dragover')
  }
  dropzone.ondragleave = () => dropzone.classList.remove('is-dragover')
  dropzone.ondrop = e => {
    e.preventDefault()
    dropzone.classList.remove('is-dragover')
    if (e.dataTransfer?.files?.[0]) selectFile(e.dataTransfer.files[0])
  }

  sections.push(
    box(
      'modal-section',
      el('h3', '导入过去听过的歌'),
      dropzone,
      box(
        'modal-actions',
        btn('开始导入', async () => {
          const f = pickedFile || fileInput.files[0]
          if (!f || f.size > 4194304) return notify('请先选择 4 MB 以内的 UTF-8 CSV 或 JSON 文件。')
          let text
          try {
            text = new TextDecoder('utf-8', { fatal: true }).decode(await f.arrayBuffer())
          } catch (_) {
            return notify('文件不是有效的 UTF-8 编码，请另存为 UTF-8 后重试。')
          }
          const r = await api('import', { text })
          modal.close()
          await refresh(1)
          switchTab('memory')
          notify(`成功导入 ${r.added} 条记录，跳过重复 ${r.duplicates} 条。`)
        }, 'btn-amber'),
        btn('下载空白 CSV 模板', () => {
          const link = el('a')
          link.download = '听歌历史模板.csv'
          link.href = URL.createObjectURL(new Blob(['\ufeffplayed_at,title,artist,album,genre,language,context,note\r\n']))
          link.click()
          setTimeout(() => URL.revokeObjectURL(link.href), 1000)
        }, 'btn-surface')
      ),
      el('p', '时间格式如 2026-12-15 21:30:00；context 留空记为个人听歌，填 work 记为工作选曲。任一行格式有误时整批不写入。', 'modal-hint')
    )
  )

  // Section 3: QQ Music QR Login & Likes Sync (ONLY in qqmusic engine!)
  if (engine === 'qqmusic') {
    const pageNum = el('input', null, 'form-input page-num-input')
    pageNum.type = 'number'
    pageNum.min = '1'
    pageNum.value = '1'
    pageNum.setAttribute('aria-label', '我喜欢的页码')

    sections.push(
      box(
        'modal-section',
        el('h3', '同步 QQ 音乐 · 我喜欢'),
        el('p', '每次按页读取 50 首红心收藏保存在本地，只标记喜欢，不会算作播放次数，也不会反向修改 QQ 音乐。', 'modal-hint'),
        box(
          'inline-row',
          el('span', '页码', 'modal-hint'),
          pageNum,
          btn('导入此页', async () => {
            const r = await api('likes', { page: Number(pageNum.value) })
            if (r.has_more) pageNum.value = String(Number(pageNum.value) + 1)
            await refresh()
            notify(`已同步 ${r.processed} 首收藏。` + (r.has_more ? '页码已自动翻到下一页。' : '已到达最后一页。'))
          }, 'btn-amber'),
          btn('QQ 扫码授权', startQrLogin, 'btn-surface')
        )
      )
    )
  }

  // Section 4: Local Privacy & Reset
  const clearConfirmWrap = confirmAction(
    '清空全部本机音乐记忆',
    '确认永久清空',
    async () => {
      await api('clear', { confirm: 'clear' })
      modal.close()
      await refresh(1)
      await tick()
      notify('已清空本机全部听歌记忆与评价。')
    },
    'row-btn danger-text'
  )

  sections.push(
    box(
      'modal-section',
      el('h3', '本地隐私与重置'),
      el('p', '所有记录保存在当前 Windows 账户本地 SQLite 中，不加载任何外部资源。清空将停止当前采样并移除本机历史、导入收藏、安利与评价（不影响第三方音乐账号数据）。', 'modal-hint'),
      clearConfirmWrap
    )
  )

  showModal(desktop ? '设置与本机数据' : '导入与本机设置', ...sections)
}

$('manage').onclick = $('import').onclick = openManageModal

refresh().then(() => {
  tick()
  setInterval(tick, 4000)
  window.addEventListener('focus', () => {
    if (!modal.open && !miniMode) refresh().catch(e => notify(e.message))
  })
}).catch(e => notify(e.message))
