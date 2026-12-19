import { cleanText, cliFailure, SONG_RIGHTS } from './presentation.mjs'

export const POLL_INTERVAL_MS = 30_000
export const NOW_TIMEOUT_MS = 2_000
export const SNAPSHOT_TTL_MS = 45_000

const STATUS = {
  playing: '正在播放',
  paused: '已暂停',
  stopped: '已停止',
  closed: '未播放',
  opened: '已加载',
  changing: '切歌中',
  unknown: '状态未知',
}

export async function readNowPlaying(run) {
  const result = await run(['player', 'now'], { timeoutMs: NOW_TIMEOUT_MS })
  if (!result.ok) return cliFailure(result)
  const source = result.data
  const status = typeof source.status === 'string' && Object.hasOwn(STATUS, source.status) ? source.status : 'unknown'
  const data = {
    status,
    title: cleanText(source.title),
    artist: cleanText(source.artist, 80),
    rights: SONG_RIGHTS,
  }
  const label = data.title ? '《' + data.title + '》' + (data.artist ? ' · ' + data.artist : '') : ''
  const message = label
    ? '电脑 QQ 音乐' + STATUS[status] + '，' + label + '。'
    : '电脑 QQ 音乐' + STATUS[status] + '，暂时没有曲目信息。'
  return { ok: true, message, data }
}

export function createNowPlaying({ run, enabled, stats, clock = Date.now }) {
  let last = null
  let generation = 0
  let pending = false

  function clear() {
    generation++
    last = null
  }

  async function poll() {
    if (!enabled() || pending) return
    pending = true
    const revision = generation
    stats.polls++
    try {
      const result = await readNowPlaying(run)
      if (revision !== generation || !enabled()) return
      const checkedAt = clock()
      last = result.ok ? { ...result.data, checkedAt } : { status: 'unavailable', code: result.error.code, checkedAt }
    } catch {
      if (revision === generation && enabled()) last = { status: 'unavailable', code: 'CLI_EXEC_FAILED', checkedAt: clock() }
    } finally {
      pending = false
    }
  }

  function snapshot() {
    if (!enabled() || !last) return null
    const age = clock() - last.checkedAt
    if (age < 0 || age >= SNAPSHOT_TTL_MS) return { status: 'stale', checkedAt: last.checkedAt }
    return { ...last }
  }

  function context(chat, owner) {
    if (chat?.kind !== 'private' || !owner || String(chat.userId) !== owner) return ''
    const current = snapshot()
    if (current?.status !== 'playing' || !current.title) return ''
    stats.contextInjections++
    const artist = cleanText(current.artist, 24)
    return '用户正在听《' + cleanText(current.title, 44) + '》' + (artist ? ' · ' + artist : '') + '。'
  }

  return { clear, poll, snapshot, context }
}
