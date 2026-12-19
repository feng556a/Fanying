import assert from 'node:assert/strict'
import test from 'node:test'
import def, { setup } from '../index.mjs'
import { NOW_TIMEOUT_MS, POLL_INTERVAL_MS, SNAPSHOT_TTL_MS } from '../lib/now-playing.mjs'

const OWNER = '10001'
const ownerChat = { kind: 'private', chatId: 'private:10001', userId: OWNER }
const otherChat = { kind: 'private', chatId: 'private:10002', userId: '10002' }
const groupChat = { kind: 'group', chatId: 'group:20201', userId: OWNER, groupId: '20201' }
const systemChat = { kind: 'system', chatId: 'system:daily', userId: OWNER }

const song = {
  songmid: '0039MnYb0qxYhV',
  songid: '97773',
  title: '晴天',
  artists: ['周杰伦'],
  album: '叶惠美',
  cover_url: 'https://y.gtimg.cn/music/photo_new/T002R300x300M000004FJ7rM0qbyg5.jpg',
  url: 'https://not-the-official-url.invalid/',
}
const alternate = { ...song, songmid: '0029MnYb0qxYhV', songid: '12345678901234567', artists: ['另一位歌手'] }
const media = { title: '晴天', artist: '周杰伦', status: 'playing', source_app_user_model_id: 'synthetic-source' }
const doctorData = {
  python: { version: '3.12.10', architecture: 'AMD64' },
  dependencies: { 'qqmusic-api-python': '0.9.0', 'winrt-Windows.Media.Control': '3.2.1' },
  smtc: { available: true, qq_sources: ['synthetic-source'] },
  qqmusic: { executable: 'C:\\Synthetic\\QQMusic.exe', running: false },
  cache: { state: 'ok' },
}

function ok(data) {
  return { ok: true, data, meta: { source: 'test', cached: false } }
}

function no(code, details) {
  return { ok: false, error: { code, message: 'synthetic diagnostic', hint: 'synthetic hint', details } }
}

function gatewayRejection(overrides = {}) {
  return Object.assign(new Error('synthetic gateway error'), {
    action: 'send_private_msg',
    data: { status: 'failed', retcode: 1400, message: 'Unsupported message type: music', data: null },
    transport: false,
    uncertain: false,
  }, overrides)
}

function harness(options = {}) {
  const config = { enabled: true, dryRun: false, ownerQQ: OWNER, ...options.config }
  const settings = { ...options.settings }
  const messages = []
  const calls = []
  const ownerChecks = []
  const commands = new Map()
  const routes = new Map()
  const events = new Map()
  let clock = 1000
  let inject
  let buildTools
  let periodic
  let initial
  let dispose
  function send(chatId, segments, note, opts) {
    messages.push({ chatId, segments, note, opts })
    return options.send ? options.send(segments, opts) : { message_id: messages.length }
  }
  const api = {
    apiVersion: 1,
    config: () => config,
    settings: () => settings,
    isOwner: (userId) => String(userId) === String(config.ownerQQ),
    core: {
      hub: {
        sendSegments: send,
        turnHasOwner: () => true,
        turnSendersAllOwner(sessionId) {
          ownerChecks.push(sessionId)
          return options.ownerCheck ? options.ownerCheck(sessionId) : sessionId === 'owner'
        },
      },
      http: { send(res, code, body) { res.code = code; res.body = body } },
    },
    lib(path) {
      assert.equal(path, 'onebot/client.js')
      return { isDefiniteFailure: (error) => error.data?.status === 'failed' }
    },
    sendSegments: (chatId, segments, note) => send(chatId, segments, note),
    defineTool: (spec) => spec,
    tool: (fn) => { buildTools = fn },
    rule: () => {},
    command: (command) => commands.set(command.name, command.run),
    context: (fn) => { inject = fn },
    every: (ms, fn) => { periodic = { ms, fn } },
    later: (ms, fn) => { initial = { ms, fn } },
    on: (event, fn) => events.set(event, fn),
    onDispose: (fn) => { dispose = fn },
    route: (route, handler) => routes.set(route, handler),
  }
  setup(api, {
    clock: () => clock,
    runner: async (argv, params) => {
      assert.ok(!params.signal.aborted)
      calls.push({ argv, params })
      if (options.run) return options.run(argv, params)
      if (argv[0] === 'search') return ok({ items: [song], total: 1 })
      if (argv[0] === 'song' && argv[1] === 'info') return ok(song)
      if (argv[0] === 'player' && argv[1] === 'now') return ok(media)
      if (argv[0] === '--version') return ok({ version: '0.1.0', schema_version: 1 })
      if (argv[0] === 'auth' && argv[1] === 'status') return ok(options.auth ?? { structure_complete: false })
      if (argv[0] === 'doctor') return ok(doctorData)
      if (argv[0] === '--dry-run') return ok({ planned: true, arguments: {}, route: 'smtc' })
      if (argv[0] === 'player') return ok({ status: 'accepted', action: argv[1] })
      throw new Error('Unexpected CLI argv ' + JSON.stringify(argv))
    },
  })
  return {
    config, settings, messages, calls, ownerChecks, commands, initial, periodic, dispose,
    time(ms) { clock += ms },
    context: (chat) => inject({ chat }),
    configChanged: () => events.get('config')(),
    tools: (chat, sessionId) => buildTools({ chat, level: 'full', sessionId }),
    tool(name, chat = ownerChat, sessionId = 'owner') {
      return this.tools(chat, sessionId).find((entry) => entry.name === name)
    },
    async command(name, arg, chat = ownerChat) {
      // Aurabot v1.2.1 replies if the command returns a truthy string.
      const text = await commands.get(name)(arg, chat)
      if (!text) return { consumed: false }
      const segments = [{ type: 'text', data: { text } }]
      const next = events.get('send')(segments, { chatId: chat.chatId, note: text.slice(0, 60), force: true })
      if (next !== null) send(chat.chatId, next ?? segments, text)
      return { consumed: true }
    },
    async request(path, req = {}) {
      const headers = { host: '127.0.0.1:49407' }
      const res = { code: 200, headers: {}, setHeader(name, value) { this.headers[name] = value } }
      const body = await routes.get(path)({ method: 'GET', socket: { remoteAddress: '127.0.0.1' }, headers, ...req }, res)
      return { code: res.code, body: res.body ?? body, headers: res.headers }
    },
  }
}

test('the module registers the documented v1 API without persisted defaults', () => {
  assert.equal(def.id, 'qq-music')
  assert.equal(def.api, 1)
  assert.equal(def.panel, 'panel.js')
  assert.equal(def.defaults, undefined)
  const h = harness()
  assert.deepEqual([...h.commands.keys()], ['点歌', '听啥'])
  assert.deepEqual(h.tools(systemChat, 'system'), [])
  assert.deepEqual(h.tools(ownerChat, 'owner').map((tool) => tool.name), ['qqm_share_song', 'qqm_song_lookup', 'qqm_player_control'])
})

test('/点歌 gives the owner one official link with title, artist and album', async () => {
  const h = harness()
  assert.deepEqual(await h.command('点歌', song.songmid, otherChat), { consumed: false })
  assert.deepEqual(await h.command('点歌', song.songmid), { consumed: true })
  assert.deepEqual(h.calls.map((item) => item.argv), [['song', 'info', 'mid:' + song.songmid]])
  assert.equal(h.messages.length, 1)
  assert.equal(h.messages[0].chatId, ownerChat.chatId)
  assert.deepEqual(h.messages[0].segments, [{
    type: 'text',
    data: { text: '《晴天》 · 周杰伦\n专辑《叶惠美》\nhttps://y.qq.com/n/ryqq/songDetail/' + song.songmid },
  }])
})

test('the cover switch uses only the projected QQ Music cover template', async () => {
  for (const [cover_url, expected] of [[song.cover_url, 2], ['https://y.gtimg.cn.example.com/test.jpg', 1]]) {
    const h = harness({ settings: { includeCover: true }, run: () => ok({ ...song, cover_url }) })
    await h.command('点歌', song.songmid)
    assert.equal(h.messages[0].segments.length, expected)
    if (expected === 2) assert.deepEqual(h.messages[0].segments[1], { type: 'image', data: { file: cover_url } })
  }
})

test('native mode keeps the decimal song ID as a string and consumes the command', async () => {
  const h = harness({ settings: { cardMode: 'native' }, run: () => ok(alternate) })
  assert.deepEqual(await h.command('点歌', alternate.songmid), { consumed: true })
  assert.equal(h.messages.length, 1)
  assert.deepEqual(h.messages[0].segments, [{ type: 'music', data: { type: 'qq', id: alternate.songid } }])
  assert.equal(h.messages[0].opts.throwOnError, true)
  assert.ok(!h.messages[0].opts.force)
})

test('native rejection before delivery downgrades exactly once', async () => {
  const h = harness({
    settings: { cardMode: 'native' },
    send(segments, opts) {
      if (segments[0].type === 'music' && opts?.throwOnError) throw gatewayRejection()
      return { message_id: 'qq-link' }
    },
  })
  const result = await h.tool('qqm_share_song').execute({ track: song.songmid })
  assert.equal(result.ok, true)
  assert.equal(result.data.mode, 'link')
  assert.deepEqual(h.messages.map((message) => message.segments[0].type), ['music', 'text'])
  assert.equal((await h.request('/status')).body.stats.cardFallbacks, 1)
})

test('does not retry if the replacement link has no receipt either', async () => {
  const h = harness({
    settings: { cardMode: 'native' },
    send(segments) {
      if (segments[0].type === 'music') throw gatewayRejection()
      return null
    },
  })
  await h.command('点歌', song.songmid)
  assert.deepEqual(h.messages.map((message) => message.segments[0].type), ['music', 'text'])
})

test('a null receipt consumes /点歌 with exactly one native attempt', async () => {
  const h = harness({ settings: { cardMode: 'native' }, send: () => null })
  assert.deepEqual(await h.command('点歌', song.songmid), { consumed: true })
  assert.equal(h.messages.length, 1)
  assert.equal(h.messages[0].segments[0].type, 'music')
  assert.equal((await h.request('/status')).body.stats.unconfirmedDeliveries, 1)
})

test('timeouts, transport errors, non-specific errors and ambiguous acknowledgements do not downgrade', async () => {
  for (const error of [
    new Error('unsupported music segment'),
    gatewayRejection({ uncertain: true }),
    gatewayRejection({ transport: true }),
    gatewayRejection({ data: { status: 'failed', message: 'Unsupported message type: music; delivery timeout' } }),
    gatewayRejection({ data: { status: 'failed', message: 'Gateway failure' } }),
    gatewayRejection({ data: { status: 'failed', message: 'Unsupported message type: music', data: { message_id: 23 } } }),
  ]) {
    const h = harness({ settings: { cardMode: 'native' }, send: () => { throw error } })
    const result = await h.tool('qqm_share_song').execute({ track: song.songmid })
    assert.equal(result.error.code, 'QQ_DELIVERY_UNCONFIRMED')
    assert.equal(h.messages.length, 1)
  }
})

test('disabling fallback uses the ordinary send API and leaves a single attempt', async () => {
  const h = harness({ settings: { cardMode: 'native', nativeFallbackToLink: false }, send: () => { throw gatewayRejection() } })
  await h.command('点歌', song.songmid)
  assert.equal(h.messages.length, 1)
  assert.equal(h.messages[0].opts, undefined)
})

test('ambiguous search results and CLI selection errors list artists and MID without a card send', async () => {
  const outcomes = [ok({ items: [song, alternate], total: 2 }), no('TRACK_SELECTION_REQUIRED', { candidates: [song, alternate] })]
  for (const outcome of outcomes) {
    const h = harness({ settings: { cardMode: 'native' }, run: () => outcome })
    await h.command('点歌', '晴天')
    assert.deepEqual(h.calls.map(({ argv }) => argv), [['search', '--type', 'song', '--limit', '5', '--', '晴天']])
    assert.equal(h.messages.length, 1)
    const [segment] = h.messages[0].segments
    assert.equal(segment.type, 'text')
    assert.match(segment.data.text, /周杰伦 · MID 0039MnYb0qxYhV/)
    assert.match(segment.data.text, /另一位歌手 · MID 0029MnYb0qxYhV/)
    assert.doesNotMatch(segment.data.text, /https:\/\//)
  }
})

test('anonymous auth challenges and rate limits do not retry or send an unconfirmed track', async () => {
  for (const [code, details] of [['AUTH_REQUIRED', { upstream_code: 2001 }], ['RATE_LIMITED', { retry_after_seconds: 30 }]]) {
    const h = harness({ run: () => no(code, details) })
    const result = await h.tool('qqm_share_song').execute({ track: '--open-link' })
    assert.equal(result.error.code, code)
    assert.deepEqual(h.calls.map(({ argv }) => argv), [['search', '--type', 'song', '--limit', '5', '--', '--open-link']])
    assert.equal(h.messages.length, 0)
    if (code === 'RATE_LIMITED') assert.match(result.message, /30 秒/)
  }
})

test('a known MID keeps an offline official link when anonymous metadata is challenged', async () => {
  const h = harness({ settings: { cardMode: 'native' }, run: () => no('AUTH_REQUIRED', { upstream_code: 2001 }) })
  const result = await h.tool('qqm_share_song').execute({ track: song.songmid })
  assert.equal(result.data.metadataError, 'AUTH_REQUIRED')
  assert.equal(result.data.mode, 'link')
  assert.deepEqual(h.messages[0].segments, [{
    type: 'text', data: { text: 'QQ 音乐\nhttps://y.qq.com/n/ryqq/songDetail/' + song.songmid },
  }])
  assert.equal(h.calls.length, 1)
})

test('/听啥 only reads player now with a two-second budget and reports inactive playback', async () => {
  const h = harness({ run: () => no('PLAYER_NOT_RUNNING') })
  assert.deepEqual(await h.command('听啥', '', otherChat), { consumed: false })
  assert.deepEqual(await h.command('听啥', ''), { consumed: true })
  assert.deepEqual(h.calls[0].argv, ['player', 'now'])
  assert.equal(h.calls[0].params.timeoutMs, NOW_TIMEOUT_MS)
  assert.match(h.messages[0].segments[0].data.text, /QQ 音乐还没开/)
})

test('Aurabot trial or disabled mode cannot use the forced command reply to send', async () => {
  for (const config of [{ dryRun: true }, { enabled: false }]) {
    const h = harness({ config })
    assert.deepEqual(await h.command('点歌', song.songmid), { consumed: true })
    assert.deepEqual(await h.command('听啥', ''), { consumed: true })
    assert.equal(h.messages.length, 0)
    assert.equal(h.calls.length, 0)
  }
})

test('the pending shared-track lookup rechecks enablement before producing any message', async () => {
  let done
  const h = harness({ run: () => new Promise((resolve) => { done = resolve }) })
  const pending = h.command('点歌', song.songmid)
  h.settings.enabled = false
  done(ok(song))
  assert.deepEqual(await pending, { consumed: true })
  assert.equal(h.messages.length, 0)
})

test('player control checks the current whole-turn owner gate on every invocation', async () => {
  const h = harness({ settings: { allowDesktopControl: true } })
  const nonOwner = h.tool('qqm_player_control', otherChat, 'other')
  const mixedGroup = h.tool('qqm_player_control', groupChat, 'mixed')
  assert.equal((await nonOwner.execute({ action: 'now' })).error.code, 'NOT_OWNER')
  assert.equal((await mixedGroup.execute({ action: 'play' })).error.code, 'NOT_OWNER')
  assert.deepEqual(h.ownerChecks, ['other', 'mixed'])
  assert.equal(h.calls.length, 0)
})

test('desktop writes require opt-in while an owner can always ask for current status', async () => {
  const h = harness()
  const player = h.tool('qqm_player_control')
  for (const action of ['pause', 'toggle', 'next', 'prev', 'play', 'launch', 'open_link', 'play_track', 'play_playlist']) {
    assert.equal((await player.execute({ action })).error.code, 'DESKTOP_CONTROL_DISABLED')
  }
  assert.equal(h.calls.length, 0)
  const result = await player.execute({ action: 'now' })
  assert.equal(result.data.status, 'playing')
  assert.equal(result.data.source_app_user_model_id, undefined)
  assert.deepEqual(h.calls[0].argv, ['player', 'now'])
  assert.equal(h.messages.length, 0)
})

test('opted-in owner operations build exact CLI args and dry-run browser handoff', async () => {
  const h = harness({ settings: { allowDesktopControl: true } })
  const player = h.tool('qqm_player_control')
  await player.execute({ action: 'pause' })
  const result = await player.execute({ action: 'open_link', target: song.songmid, dryRun: true })
  assert.equal(result.data.planned, true)
  await player.execute({ action: 'play', target: '--open-link' })
  assert.deepEqual(h.calls.map(({ argv }) => argv), [
    ['player', 'pause'], ['--dry-run', 'player', 'play', '--open-link', '--', 'mid:' + song.songmid],
    ['player', 'play', '--', '--open-link'],
  ])
  assert.equal(h.messages.length, 0)
})

test('Aurabot trial mode and its panel simulation force an opted-in desktop action to remain a dry run', async () => {
  const trial = harness({ settings: { allowDesktopControl: true }, config: { dryRun: true } })
  const sim = harness({ settings: { allowDesktopControl: true }, ownerCheck: (sessionId) => sessionId === 'sim' })
  for (const [h, sessionId] of [[trial, 'owner'], [sim, 'sim']]) {
    const result = await h.tool('qqm_player_control', ownerChat, sessionId).execute({ action: 'launch' })
    assert.equal(result.data.planned, true)
    assert.deepEqual(h.calls[0].argv, ['--dry-run', 'player', 'launch'])
  }
})

const DESKTOP_RESULT = {
  route: 'qqmusic_desktop_uia', status: 'playing_verified', played: true, evidence: { observed: 'offline_fixture' },
}
const PLAYLIST_ID = '9007199254740993'

test('only owner private chat can request a specific track or playlist on the desktop', async () => {
  const h = harness({ settings: { allowDesktopControl: true }, ownerCheck: (sessionId) => sessionId !== 'mixed' })
  for (const chat of [groupChat, otherChat]) {
    const player = h.tool('qqm_player_control', chat, 'owner')
    assert.equal((await player.execute({ action: 'play_track', target: song.songmid })).error.code, 'OWNER_PRIVATE_REQUIRED')
    assert.equal((await player.execute({ action: 'play_playlist', playlistId: PLAYLIST_ID })).error.code, 'OWNER_PRIVATE_REQUIRED')
  }
  const mixed = h.tool('qqm_player_control', ownerChat, 'mixed')
  assert.equal((await mixed.execute({ action: 'play_playlist', playlistId: PLAYLIST_ID })).error.code, 'NOT_OWNER')
  assert.equal(h.calls.length, 0)
})

test('desktop track and playlist calls use explicit CLI args and a longer budget', async () => {
  const h = harness({ settings: { allowDesktopControl: true }, run: () => ok(DESKTOP_RESULT) })
  const player = h.tool('qqm_player_control')
  const track = await player.execute({ action: 'play_track', target: song.songmid })
  const playlist = await player.execute({ action: 'play_playlist', playlistId: PLAYLIST_ID })
  assert.deepEqual(track.data, DESKTOP_RESULT)
  assert.deepEqual(playlist.data, DESKTOP_RESULT)
  assert.match(track.message, /已确认/)
  assert.deepEqual(h.calls.map(({ argv, params }) => [argv, params.timeoutMs]), [
    [['player', 'play', '--desktop', '--', 'mid:' + song.songmid], 120_000],
    [['player', 'play-playlist', PLAYLIST_ID], 120_000],
  ])
  assert.equal(h.messages.length, 0)
})

test('owner playlist names resolve to one exact personal playlist before playback', async () => {
  const h = harness({
    settings: { allowDesktopControl: true },
    run: argv => argv[0] === 'me' ? ok({ items: [
      { title: '我喜欢', playlist_id: PLAYLIST_ID },
      { title: '我喜欢的纯音', playlist_id: '456' },
    ] }) : ok(DESKTOP_RESULT),
  })
  const tool = h.tool('qqm_player_control')
  const preview = await tool.execute({ action: 'play_playlist', playlistName: '我喜欢', dryRun: true })
  assert.equal(preview.data.planned, true)
  assert.equal(h.calls.length, 0)
  assert.equal((await tool.execute({ action: 'play_playlist', playlistName: '我喜欢' })).data.played, true)
  assert.deepEqual(h.calls.map(call => call.argv), [
    ['me', 'playlists', '--kind', 'all', '--limit', '50'], ['player', 'play-playlist', PLAYLIST_ID],
  ])
  assert.equal((await tool.execute({ action: 'play_playlist', playlistName: '喜欢' })).error.code, 'PLAYLIST_NOT_FOUND')
  assert.equal(h.calls.length, 3)
})

test('duplicate personal playlist names never trigger playback', async () => {
  const h = harness({ settings: { allowDesktopControl: true }, run: () => ok({ items: [
    { title: '夜听', playlist_id: PLAYLIST_ID }, { title: '夜听', playlist_id: '123' },
  ] }) })
  const result = await h.tool('qqm_player_control').execute({ action: 'play_playlist', playlistName: '夜听' })
  assert.equal(result.error.code, 'PLAYLIST_SELECTION_REQUIRED')
  assert.equal(h.calls.length, 1)
})

test('invalid or conflicting desktop target inputs never launch the CLI', async () => {
  const h = harness({ settings: { allowDesktopControl: true } })
  const player = h.tool('qqm_player_control')
  for (const args of [
    { action: 'play_playlist', playlistId: 12 },
    { action: 'play_playlist', playlistId: '9223372036854775808' },
    { action: 'play_playlist', playlistId: '0' },
    { action: 'play_playlist', playlistId: '--open-link' },
    { action: 'play_playlist', playlistId: PLAYLIST_ID, target: song.songmid },
    { action: 'play_track', playlistId: PLAYLIST_ID, target: song.songmid },
    { action: 'play_track' },
  ]) assert.equal((await player.execute(args)).error.code, 'INVALID_ARGUMENT')
  assert.equal(h.calls.length, 0)
})

test('desktop dry-run and simulated calls keep user text beyond the option delimiter', async () => {
  const h = harness({ settings: { allowDesktopControl: true }, ownerCheck: () => true })
  const preview = await h.tool('qqm_player_control').execute({ action: 'play_track', target: '--open-link', dryRun: true })
  const simulated = await h.tool('qqm_player_control', ownerChat, 'sim').execute({ action: 'play_playlist', playlistId: PLAYLIST_ID })
  assert.equal(preview.data.planned, true)
  assert.equal(simulated.data.planned, true)
  assert.deepEqual(h.calls.map(({ argv }) => argv), [
    ['--dry-run', 'player', 'play', '--desktop', '--', '--open-link'],
    ['--dry-run', 'player', 'play-playlist', PLAYLIST_ID],
  ])
})

test('desktop actions report unconfirmed state and never repeat a timed-out or failed invocation', async () => {
  for (const [result, code] of [
    [ok({ ...DESKTOP_RESULT, played: false }), 'DESKTOP_PLAYBACK_UNCONFIRMED'],
    [no('DESKTOP_BUSY'), 'DESKTOP_BUSY'],
    [no('CLI_TIMEOUT'), 'CLI_TIMEOUT'],
  ]) {
    const h = harness({ settings: { allowDesktopControl: true }, run: () => result })
    const playback = await h.tool('qqm_player_control').execute({ action: 'play_track', target: song.songmid })
    assert.equal(playback.error.code, code)
    assert.equal(h.calls.length, 1)
    assert.equal(h.messages.length, 0)
  }
})

test('public lookup exposes bounded reference lyrics and routes the other read-only lookups', async () => {
  const lrc = '[ti:晴天]\n' + Array.from({ length: 15 }, (_, i) => '[00:' + String(i).padStart(2, '0') + '.00]测试行').join('\n')
  const h = harness({ run(argv) {
    if (argv[1] === 'lyric') return ok({ lrc, track_ref: 'mid:' + song.songmid })
    if (argv[1] === 'comments') return ok({ songid: song.songid, items: Array(6).fill({ content: 'synthetic remark', praise_num: 2 }) })
    if (argv[0] === 'chart') return ok({ groups: [{ name: '测试榜单', charts: [] }], chart: { id: 26 }, items: [song] })
    return ok(song)
  } })
  const lookup = h.tool('qqm_song_lookup', otherChat, 'other')
  const reference = await lookup.execute({ action: 'lyric', track: song.songmid })
  assert.equal(reference.data.excerpt.split('\n').length, 8)
  assert.equal(reference.data.truncated, true)
  assert.equal(reference.data.rights, 'personal_streaming_only')
  assert.deepEqual((await lookup.execute({ action: 'info', track: song.songmid })).data.artists, song.artists)
  assert.equal((await lookup.execute({ action: 'comments', track: song.songid })).data.items.length, 3)
  assert.equal((await lookup.execute({ action: 'chart_list' })).data.groups.length, 1)
  assert.equal((await lookup.execute({ action: 'chart_show', chartId: 26 })).data.items[0].songmid, song.songmid)
  assert.deepEqual(h.calls.map(({ argv }) => argv), [
    ['song', 'lyric', 'mid:' + song.songmid], ['song', 'info', 'mid:' + song.songmid],
    ['song', 'comments', 'id:' + song.songid], ['chart', 'list'], ['chart', 'show', '26', '--limit', '10'],
  ])
  assert.match(lookup.render({}, reference)[0].text, /excerpt/)
  assert.equal(h.messages.length, 0)
})

test('the default poll is idle and a live opt-in starts only read-only sampling', async () => {
  const h = harness()
  assert.equal(h.periodic.ms, POLL_INTERVAL_MS)
  assert.equal(h.initial.ms, 0)
  await h.initial.fn()
  await h.periodic.fn()
  assert.equal(h.calls.length, 0)
  assert.equal(h.context(ownerChat), '')
  h.settings.enableNowPlayingContext = true
  await h.configChanged()
  assert.equal(h.context(ownerChat), '用户正在听《晴天》 · 周杰伦。')
  assert.deepEqual(h.calls.map(({ argv, params }) => [argv, params.timeoutMs]), [[['player', 'now'], 2_000]])
})

test('only a playing, fresh snapshot in the configured owner private chat injects a single short line', async () => {
  const h = harness({
    settings: { enableNowPlayingContext: true },
    run: () => ok({ ...media, title: '<tag>\n>' + '🎵'.repeat(42), artist: '🎙️'.repeat(47) }),
  })
  await h.periodic.fn()
  const text = h.context(ownerChat)
  assert.match(text, /^用户正在听《/)
  assert.ok(text.length <= 80)
  assert.doesNotMatch(text, /[<>\r\n]/)
  for (const chat of [otherChat, groupChat, systemChat, null]) assert.equal(h.context(chat), '')
  h.config.ownerQQ = ''
  assert.equal(h.context({ kind: 'private', userId: '' }), '')
  h.config.ownerQQ = OWNER
  h.time(SNAPSHOT_TTL_MS)
  assert.equal(h.context(ownerChat), '')
  assert.equal(h.calls.length, 1)
})

test('pause, empty media and a read failure replace the playing snapshot with zero context', async () => {
  let observation = ok(media)
  const h = harness({ settings: { enableNowPlayingContext: true }, run: () => observation })
  for (const outcome of [ok({ ...media, status: 'paused' }), ok({ ...media, title: '' }), no('PLAYER_NOT_RUNNING')]) {
    observation = ok(media)
    await h.periodic.fn()
    assert.ok(h.context(ownerChat))
    observation = outcome
    await h.periodic.fn()
    assert.equal(h.context(ownerChat), '')
  }
})

test('an in-flight sample cannot revive a cleared snapshot and overlapping samples are skipped', async () => {
  let done
  const h = harness({
    settings: { enableNowPlayingContext: true },
    run: () => new Promise((resolve) => { done = resolve }),
  })
  const pending = h.periodic.fn()
  await h.periodic.fn()
  h.settings.enableNowPlayingContext = false
  await h.configChanged()
  h.settings.enableNowPlayingContext = true
  await h.configChanged()
  done(ok(media))
  await pending
  assert.equal(h.context(ownerChat), '')
  assert.equal(h.calls.length, 1)
  h.dispose()
  await h.periodic.fn()
  assert.equal(h.context(ownerChat), '')
  assert.equal(h.calls.length, 1)
  assert.equal(h.calls[0].params.signal.aborted, true)
})

test('status returns only current settings, sanitized snapshot, cached CLI health and counters', async () => {
  const h = harness({ settings: { enableNowPlayingContext: true, extra: 'configuration fixture' } })
  await h.periodic.fn()
  const status = await h.request('/status')
  const next = await h.request('/status')
  assert.equal(status.code, 200)
  assert.equal(status.headers['Cache-Control'], 'no-store')
  assert.equal(status.body.nowPlaying.status, 'playing')
  assert.equal(status.body.nowPlaying.title, '晴天')
  assert.equal(status.body.stats.polls, 1)
  assert.deepEqual(status.body.cli, { available: true, version: '0.1.0', schemaVersion: 1 })
  assert.deepEqual(next.body, { ...status.body, stats: { ...status.body.stats, cliCalls: status.body.stats.cliCalls + 1 } })
  assert.doesNotMatch(JSON.stringify(status.body), /configuration fixture|synthetic-source|10001/)
  assert.deepEqual(status.body.auth, { structureComplete: false })
  assert.deepEqual(h.calls.map(({ argv }) => argv), [['player', 'now'], ['--version'], ['auth', 'status'], ['auth', 'status']])
})

test('status reads the local auth structure and projects exactly one boolean', async () => {
  const auth = { structure_complete: true, authentication: 'unchecked', internal: 'DO_NOT_FORWARD' }
  const h = harness({ auth })
  const { body } = await h.request('/status')
  assert.deepEqual(body.auth, { structureComplete: true })
  assert.doesNotMatch(JSON.stringify(body), /DO_NOT_FORWARD|unchecked/)
  assert.deepEqual(h.calls.map(({ argv }) => argv), [['--version'], ['auth', 'status']])
  auth.structure_complete = false
  assert.deepEqual((await h.request('/status')).body.auth, { structureComplete: false })
})

test('status and doctor refuse remote, forwarded, cross-origin and non-GET requests', async () => {
  const h = harness()
  for (const path of ['/status', '/doctor']) {
    for (const req of [
      { socket: { remoteAddress: '192.0.2.1' } },
      { headers: { host: 'foreign.invalid' } },
      { headers: { host: '127.0.0.1:49407', 'x-forwarded-for': '192.0.2.1' } },
      { headers: { host: '127.0.0.1:49407', origin: 'https://foreign.invalid', 'sec-fetch-site': 'cross-site' } },
    ]) {
      assert.equal((await h.request(path, req)).code, 403)
    }
    const post = await h.request(path, { method: 'POST' })
    assert.equal(post.code, 405)
    assert.equal(post.headers.Allow, 'GET')
  }
  assert.equal(h.calls.length, 0)
})

test('doctor has no inputs, coalesces simultaneous GETs and omits paths and media source IDs', async () => {
  const h = harness()
  const [first, second] = await Promise.all([h.request('/doctor'), h.request('/doctor')])
  assert.deepEqual(first, second)
  assert.equal(first.body.ok, true)
  assert.equal(first.body.qqMusicInstalled, true)
  assert.equal(first.body.qqMusicRunning, false)
  assert.equal(first.body.cacheState, 'ok')
  assert.doesNotMatch(JSON.stringify(first), /Synthetic|synthetic-source/)
  assert.deepEqual(h.calls.map(({ argv }) => argv), [['doctor']])
})

test('listening summaries require explicit opt-in and an owner-only private turn', async () => {
  const name = 'qqm_companion'
  assert.equal(harness().tool(name), undefined)
  const h = harness({ settings: { enableCompanion: true } })
  assert.equal(h.tool(name, groupChat), undefined)
  assert.equal(h.tool(name, otherChat), undefined)
  assert.equal(h.tool(name, ownerChat, 'sim'), undefined)
  assert.equal((await h.tool(name, ownerChat, 'mixed').execute({ action:'report' })).ok, false)
  const tool = h.tool(name)
  assert.equal((await tool.execute({ action:'react' })).ok, false)
  assert.equal((await tool.execute({ action:'pick', offset: -1 })).ok, false)
  h.settings.enableCompanion = false
  assert.equal((await tool.execute({ action:'report' })).ok, false)
  assert.equal(h.calls.length, 0)
})

test('music tool exposes only aggregate fields and one sanitized pick, with no automatic messages', async () => {
  const period = { plays: 5, together: 3, tagged: 0, artists: [{name:'晴天歌手'}], late: 0, note: 'private-note' }
  const h = harness({ settings: { enableCompanion: true }, run: async argv => argv[1] === 'report'
    ? ok({ week: period, previous: period, month: period, all: period, observation:'听了五次。', history:['private-note'] })
    : ok({ song: { ...song, artist:'歌手', mid:song.songmid, bridge:'最近喜欢', reason:'理由', note:'private-note' } }) })
  const tool = h.tool('qqm_companion')
  const report = await tool.execute({ action: 'report' })
  const pick = await tool.execute({ action:'pick', offset:2 })
  assert.equal(report.data.week.artist, '晴天歌手')
  assert.equal(pick.data.mid, song.songmid)
  assert.doesNotMatch(JSON.stringify([report,pick]), /private-note|not-the-official-url/)
  assert.deepEqual(h.calls.map(c=>c.argv), [['companion','report'],['companion','pick','--offset','2']])
  assert.equal(h.messages.length, 0)
})

test('disabling companion mid-request discards the result', async () => {
  let finish
  const h = harness({ settings: { enableCompanion: true }, run: () => new Promise(resolve => { finish = resolve }) })
  const request = h.tool('qqm_companion').execute({ action:'pick' })
  h.settings.enableCompanion = false
  finish(ok({ song }))
  assert.equal((await request).error.code, 'COMPANION_PRIVATE')
})

test('feedback is a second permission, limited to the current song or an exact MID', async () => {
  const name = 'qqm_companion_feedback'
  const h = harness({ settings: { enableCompanion: true }, run: () => ok({title:song.title, artist:'歌手', note:'hidden'}) })
  assert.equal(h.tool(name), undefined)
  h.settings.allowCompanionFeedback = true
  assert.equal(h.tool(name, groupChat), undefined)
  const tool = h.tool(name)
  assert.equal((await tool.execute({ action:'like', mid:'--version' })).ok, false)
  assert.equal((await tool.execute({ action:'erase' })).ok, false)
  const offer = await tool.execute({ action:'offer' })
  assert.equal(offer.data.title, song.title)
  assert.doesNotMatch(JSON.stringify(offer), /hidden/)
  assert.equal((await tool.execute({ action:'pass', mid:song.songmid })).ok, true)
  h.config.dryRun = true
  assert.equal((await tool.execute({ action:'like' })).ok, false)
  h.config.dryRun = false
  h.settings.allowCompanionFeedback = false
  assert.equal((await tool.execute({ action:'reset' })).ok, false)
  assert.deepEqual(h.calls.map(c=>c.argv), [
    ['companion','react','offer'], ['companion','react','pass','--mid',song.songmid],
  ])
})

test('companion discover and shelf project sanitized motives, evolution and fallback status', async () => {
  const period = { plays: 5, together: 3, tagged: 4, artists: [{ name: '米津玄師' }], late: 0 }
  const h = harness({
    settings: { enableCompanion: true },
    run: async (argv) => {
      if (argv[1] === 'discover') {
        return ok({
          lane: 'xiya',
          source_mode: 'public_catalog',
          degraded: false,
          has_personal_taste: true,
          items: [{
            title: '群青', artist: 'YOASOBI', album: 'THE BOOK 2', mid: song.songmid,
            lane: 'xiya', lane_label: '唱片架偏好', local_status_label: '本地没见过',
            reason: '编曲很对胃口', evidence: '来源：日本榜 #2', note: 'hidden-private',
          }],
        })
      }
      if (argv[1] === 'shelf') {
        return ok({
          total: 9, available: 9,
          growth: { seed: 8, from_offer: 0, from_discover: 1 },
          items: [{ title: '群青', artist: 'YOASOBI', mid: song.songmid, origin: 'discover', source_name: '日本榜' }],
        })
      }
      return ok({
        week: period, previous: period, month: period, all: period, observation: '近七天听了 5 首。',
        evolution: {
          status: 'ready', summary: '近 7 天新冒头常听的是 米津玄師。',
          emerging_artists: [{ name: '米津玄師', current: 3, previous: 0 }],
          shelf_growth: { seed: 8, from_offer: 0, from_discover: 1, total: 9 },
        },
      })
    },
  })
  const tool = h.tool('qqm_companion')
  assert.equal((await tool.execute({ action: 'discover', lane: 'invalid' })).ok, false)
  assert.equal((await tool.execute({ action: 'discover', limit: 99 })).ok, false)
  const disc = await tool.execute({ action: 'discover', lane: 'xiya', limit: 3, refresh: true })
  assert.equal(disc.ok, true)
  assert.equal(disc.data.items[0].mid, song.songmid)
  assert.equal(disc.data.items[0].laneLabel, '唱片架偏好')
  assert.doesNotMatch(JSON.stringify(disc), /hidden-private/)
  const shelf = await tool.execute({ action: 'shelf' })
  assert.equal(shelf.data.growth.fromDiscover, 1)
  const report = await tool.execute({ action: 'report' })
  assert.equal(report.data.evolution.emergingArtist, '米津玄師')
  assert.deepEqual(h.calls.map(c => [c.argv, c.params.timeoutMs]), [
    [['companion', 'discover', '--lane', 'xiya', '--limit', '3', '--refresh', '--no-save'], 25_000],
    [['companion', 'shelf'], undefined],
    [['companion', 'report'], undefined],
  ])
})

test('companion discover passes --no-save when allowCompanionFeedback is disabled', async () => {
  const h = harness({
    settings: { enableCompanion: true, allowCompanionFeedback: false },
    run: async () => ok({ lane: 'auto', source_mode: 'public_catalog', degraded: false, has_personal_taste: false, items: [] }),
  })
  const res = await h.tool('qqm_companion').execute({ action: 'discover', lane: 'bridge', limit: 2 })
  assert.equal(res.ok, true)
  assert.deepEqual(h.calls.map(c => c.argv), [
    ['companion', 'discover', '--lane', 'bridge', '--limit', '2', '--no-save'],
  ])
})

test('companion discover omits --no-save when allowCompanionFeedback is enabled', async () => {
  const h = harness({
    settings: { enableCompanion: true, allowCompanionFeedback: true },
    run: async () => ok({ lane: 'auto', source_mode: 'public_catalog', degraded: false, has_personal_taste: true, items: [] }),
  })
  const res = await h.tool('qqm_companion').execute({ action: 'discover', lane: 'explore', limit: 4, refresh: true })
  assert.equal(res.ok, true)
  assert.deepEqual(h.calls.map(c => c.argv), [
    ['companion', 'discover', '--lane', 'explore', '--limit', '4', '--refresh'],
  ])
})
