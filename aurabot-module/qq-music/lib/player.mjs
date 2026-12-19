import { catalogFailure, trackRef } from './catalog.mjs'
import { NOW_TIMEOUT_MS, readNowPlaying } from './now-playing.mjs'
import { failed, queryText } from './presentation.mjs'

export const PLAYER_ACTIONS = ['now', 'pause', 'toggle', 'next', 'prev', 'play', 'launch', 'open_link', 'play_track', 'play_playlist']

// Name/ID resolution plus the detail lookup can take two catalog requests.
// Leave the desktop adapter time to start the client and verify playback.
const DESKTOP_TIMEOUT_MS = 120_000
const DESKTOP_ROUTE = 'qqmusic_desktop_uia'
const PLAYER_VERBS = { play_track: 'play', play_playlist: 'play-playlist', open_link: 'play' }

function playlistIdArg(value) {
  if (typeof value !== 'string' || !/^[0-9]{1,19}$/.test(value.trim())) return ''
  const id = BigInt(value.trim())
  return id > 0n && id < 2n ** 63n ? id.toString() : ''
}

async function resolvePlaylist(run, name) {
  const result = await run(['me', 'playlists', '--kind', 'all', '--limit', '50'])
  if (!result.ok) return catalogFailure(result)
  const needle = name.normalize('NFKC').toLowerCase()
  const candidates = Array.isArray(result.data.items) ? result.data.items : []
  const ids = new Set(candidates.filter(item => queryText(item.title).normalize('NFKC').toLowerCase() === needle)
    .map(item => playlistIdArg(item.playlist_id)).filter(Boolean))
  if (ids.size === 0) return failed('PLAYLIST_NOT_FOUND', '个人歌单中没有这个名称。请核对名称或给我歌单 ID。')
  if (ids.size > 1) return failed('PLAYLIST_SELECTION_REQUIRED', '个人歌单中有重名歌单。请告诉我歌单 ID。')
  return { ok: true, id: ids.values().next().value }
}

export async function playerControl({ api, run, enabled, settings }, chat, sessionId, args) {
  if (!enabled()) return failed('MODULE_DISABLED', 'QQ 音乐模块当前已停用。')
  if (!sessionId || api.core.hub.turnSendersAllOwner(sessionId) !== true) {
    return failed('NOT_OWNER', '只有主人单独发起的回合能操作电脑上的 QQ 音乐。')
  }
  const { action, target, playlistId, playlistName, dryRun } = args
  if (!PLAYER_ACTIONS.includes(action)) return failed('INVALID_ARGUMENT', '请指定有效的 QQ 音乐操作。')
  const desktop = action === 'play_track' || action === 'play_playlist'
  if (desktop && (chat?.kind !== 'private' || !api.isOwner(chat.userId))) {
    return failed('OWNER_PRIVATE_REQUIRED', '指定曲和歌单播放只接受主人私聊指令。')
  }
  if ((playlistId !== undefined || playlistName !== undefined) && action !== 'play_playlist') {
    return failed('INVALID_ARGUMENT', '歌单名称或 ID 请配合 play_playlist 使用。')
  }
  if (action === 'now' && dryRun !== true) return readNowPlaying(run)
  if (action !== 'now' && !settings().allowDesktopControl) {
    return failed('DESKTOP_CONTROL_DISABLED', '面板中的桌面控制开关还没开启。')
  }

  // Aurabot's panel simulator captures QQ messages, but does not sandbox child processes.
  const planned = dryRun === true || api.config().dryRun === true || sessionId === 'sim'
  const verb = PLAYER_VERBS[action] ?? action
  const command = ['player', verb]
  if (planned) command.unshift('--dry-run')
  if (action === 'open_link') command.push('--open-link')
  if (action === 'play_track') command.push('--desktop')
  if (action === 'play_playlist') {
    const byName = playlistName !== undefined
    if (target !== undefined || (byName && playlistId !== undefined)) {
      return failed('INVALID_ARGUMENT', '请提供一个歌单名称或 ID。')
    }
    if (byName) {
      const name = queryText(playlistName)
      if (!name) return failed('INVALID_ARGUMENT', '请提供有效的个人歌单名称。')
      if (planned) return { ok: true, message: '已生成按个人歌单名称播放的预览。', data: { planned: true, playlistName: name } }
      const resolved = await resolvePlaylist(run, name)
      if (!resolved.ok) return resolved
      command.push(resolved.id)
    } else {
      const id = playlistIdArg(playlistId)
      if (!id) return failed('INVALID_ARGUMENT', '请提供正整数歌单 ID 字符串。')
      command.push(id)
    }
  } else if (verb === 'play' && (target !== undefined || action !== 'play')) {
    const query = queryText(target)
    if (!query) return failed('INVALID_ARGUMENT', '请指定歌名、歌曲 ID 或 MID。')
    command.push('--', trackRef(query) || query)
  }
  const timeoutMs = desktop && !planned ? DESKTOP_TIMEOUT_MS : action === 'now' ? NOW_TIMEOUT_MS : undefined
  const result = await run(command, timeoutMs ? { timeoutMs } : undefined)
  if (!result.ok) return catalogFailure(result)
  if (desktop && !planned && (result.data.status !== 'playing_verified'
      || result.data.played !== true || result.data.route !== DESKTOP_ROUTE)) {
    return failed('DESKTOP_PLAYBACK_UNCONFIRMED', '请先查看 QQ 音乐客户端的当前曲目和队列。')
  }
  const messages = {
    accepted: 'QQ 音乐媒体会话已接受操作请求。',
    playing_verified: '已确认 QQ 音乐桌面端正在播放指定目标。',
    launch_requested: '已请求启动 QQ 音乐。',
    link_ready: '官方歌曲页已就绪，可以在页面上选择播放。',
    open_requested: '已请求打开官方歌曲页。',
  }
  const message = planned ? '已生成 QQ 音乐操作预览。' : (messages[result.data.status] ?? 'QQ 音乐已返回操作结果。')
  return { ok: true, message, data: result.data }
}
