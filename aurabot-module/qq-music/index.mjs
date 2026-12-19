import { shareSong } from './lib/card.mjs'
import { companionTools } from './lib/companion.mjs'
import { lookupSong } from './lib/catalog.mjs'
import { createNowPlaying, POLL_INTERVAL_MS, readNowPlaying } from './lib/now-playing.mjs'
import { PLAYER_ACTIONS, playerControl } from './lib/player.mjs'
import { failed, renderTool } from './lib/presentation.mjs'
import { createQqmRunner } from './lib/qqm-runner.mjs'
import { cliHealth, localRead } from './lib/status.mjs'

const VERSION = '0.3.1'
const HANDLED_REPLY = 'QQ 音乐请求已处理。'
const USER_CHATS = new Set(['private', 'group'])

function readSettings(api) {
  const saved = api.settings()
  return {
    enabled: saved.enabled === undefined || saved.enabled === true,
    cardMode: saved.cardMode === 'native' ? 'native' : 'link',
    nativeFallbackToLink: saved.nativeFallbackToLink === undefined || saved.nativeFallbackToLink === true,
    includeCover: saved.includeCover === true,
    enableNowPlayingContext: saved.enableNowPlayingContext === true,
    enableCompanion: saved.enableCompanion === true,
    allowCompanionFeedback: saved.enableCompanion === true && saved.allowCompanionFeedback === true,
    allowDesktopControl: saved.allowDesktopControl === true,
  }
}

export function setup(api, { runner = createQqmRunner(), clock = Date.now } = {}) {
  const stats = {
    cliCalls: 0,
    cliFailures: 0,
    lookups: 0,
    shareRequests: 0,
    cardAttempts: 0,
    cardFallbacks: 0,
    acknowledgedDeliveries: 0,
    unconfirmedDeliveries: 0,
    playerRequests: 0,
    polls: 0,
    contextInjections: 0,
  }
  const stop = new AbortController()
  const settings = () => readSettings(api)
  const enabled = () => !stop.signal.aborted && settings().enabled && api.config().enabled !== false
  const canSend = () => enabled() && api.config().dryRun !== true
  const canPoll = () => enabled() && settings().enableNowPlayingContext
  const run = async (args, options) => {
    stats.cliCalls++
    const result = await runner(args, { ...options, signal: stop.signal })
    if (!result.ok) stats.cliFailures++
    return result
  }
  const nowPlaying = createNowPlaying({ run, enabled: canPoll, stats, clock })
  const cli = cliHealth(run)
  const share = (chatId, track) => {
    stats.shareRequests++
    return shareSong({ api, run, settings, canSend, stats }, chatId, track)
  }

  api.tool(({ chat, level, sessionId }) => {
    if (!USER_CHATS.has(chat?.kind) || level === 'chat') return []
    return [
      ...companionTools({ api, chat, sessionId, run, settings, enabled }),
      api.defineTool({
        name: 'qqm_share_song',
        description: '对方明确请你分享 QQ 音乐时，发歌曲卡片到当前聊天。若找到多个版本，列出歌手与 MID，请先选一首。',
        properties: { track: { type: 'string', description: '歌名、歌曲 ID 或 MID' } },
        required: ['track'],
        execute: ({ track }) => share(chat.chatId, track),
        render: renderTool,
      }),
      api.defineTool({
        name: 'qqm_song_lookup',
        description: '只读查 QQ 音乐公开曲库，用于检索歌曲、核对翻唱版本、预览前几行有时间戳的歌词、查热评或榜单。搜歌用 search，详情、歌词和热评使用已确认的 ID 或 MID。',
        properties: {
          action: { type: 'string', enum: ['search', 'info', 'lyric', 'comments', 'chart_list', 'chart_show'] },
          track: { type: 'string', description: '搜索词，或歌曲 ID / MID' },
          chartId: { type: 'integer', description: '需要展开的榜单 ID' },
        },
        required: ['action'],
        execute: (args) => {
          if (!enabled()) return failed('MODULE_DISABLED', 'QQ 音乐模块当前已停用。')
          stats.lookups++
          return lookupSong(run, args)
        },
        render: renderTool,
      }),
      api.defineTool({
        name: 'qqm_player_control',
        description: '给主人查看或控制电脑 QQ 音乐。now 查在播。play 无曲目时恢复当前队列，带曲目时给出官方页。open_link 打开官方页。桌面操作须有主人明确请求且面板启用。主人私聊要求在电脑播放指定歌曲时用 play_track，优先传已核对的 MID。播放整张歌单时用 play_playlist，可以传个人歌单的准确名称或歌单 ID。超时或未确认时先查当前状态。',
        properties: {
          action: { type: 'string', enum: PLAYER_ACTIONS },
          target: { type: 'string', description: 'play、open_link 或 play_track 的目标歌曲，支持歌名、歌曲 ID 或 MID' },
          playlistId: { type: 'string', description: 'play_playlist 的正整数歌单 ID，例如 "12345"' },
          playlistName: { type: 'string', description: 'play_playlist 的个人歌单准确名称，例如「我喜欢」。名称与 ID 任选一个' },
          dryRun: { type: 'boolean', description: '仅生成操作计划' },
        },
        required: ['action'],
        execute: (args) => {
          stats.playerRequests++
          return playerControl({ api, run, enabled, settings }, chat, sessionId, args)
        },
        render: renderTool,
      }),
    ]
  })

  api.rule(() => enabled()
    ? '可以用 qqm_song_lookup 查公开资料。对方明确请你分享歌曲时用 qqm_share_song。请你唱歌时用已有的 qq_song_cover。'
    : '')

  // v1 commands consume a turn only if they return text. The send hook absorbs
  // this acknowledgement after a direct card attempt, including a missing receipt.
  api.on('send', (_segments, { note }) => note === HANDLED_REPLY ? null : undefined)

  api.command({
    name: '点歌',
    desc: '分享 QQ 音乐歌曲。用法 /点歌 <歌名或 MID>',
    async run(arg, msg) {
      if (!api.isOwner(msg.userId)) return ''
      if (!canSend()) return HANDLED_REPLY
      const result = await share(msg.chatId, arg)
      if (stop.signal.aborted) return ''
      return result.attempted || !canSend() ? HANDLED_REPLY : result.message
    },
  })
  api.command({
    name: '听啥',
    desc: '看看电脑上的 QQ 音乐正在放什么',
    async run(_arg, msg) {
      if (!api.isOwner(msg.userId)) return ''
      if (!canSend()) return HANDLED_REPLY
      const result = await readNowPlaying(run)
      if (stop.signal.aborted) return ''
      return canSend() ? result.message : HANDLED_REPLY
    },
  })

  api.context(({ chat }) => nowPlaying.context(chat, String(api.config().ownerQQ || '')))
  api.every(POLL_INTERVAL_MS, nowPlaying.poll, 'QQ 音乐在播状态')
  api.later(0, nowPlaying.poll)
  let polling = canPoll()
  api.on('config', () => {
    const next = canPoll()
    if (next === polling) return
    polling = next
    if (polling) return nowPlaying.poll()
    nowPlaying.clear()
  })

  const { http } = api.core
  api.route('/status', localRead(http, async () => {
    const [health, auth] = await Promise.all([cli.version(), cli.auth()])
    return {
      ok: true,
      id: 'qq-music',
      version: VERSION,
      apiVersion: api.apiVersion,
      settings: settings(),
      cli: health,
      auth,
      nowPlaying: nowPlaying.snapshot(),
      stats: { ...stats },
    }
  }))
  api.route('/doctor', localRead(http, cli.doctor))
  api.onDispose(() => {
    nowPlaying.clear()
    stop.abort()
  })
}

export default {
  id: 'qq-music',
  name: 'QQ 音乐',
  version: VERSION,
  api: 1,
  description: 'QQ 音乐曲库、点歌分享与 Windows 在播状态',
  panel: 'panel.js',
  // v1.2.1 persists module defaults on first load. Resolve them at read time
  // so installing this module only needs writes under its own directory.
  setup,
}
