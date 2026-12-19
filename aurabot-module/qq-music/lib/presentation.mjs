export const SONG_RIGHTS = 'personal_streaming_only'

export function cleanText(value, limit = 100) {
  if (typeof value !== 'string') return ''
  const text = value.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\s]+/gu, ' ').replace(/[<>]/g, '').trim()
  if (text.length <= limit) return text
  return text.slice(0, limit - 1).replace(/[\uD800-\uDBFF]$/, '') + '…'
}

export function queryText(value) {
  if (typeof value !== 'string' || /[\p{Cc}\p{Zl}\p{Zp}]/u.test(value)) return ''
  const query = value.trim()
  return query && Array.from(query).length <= 120 ? query : ''
}

export function failed(code, message, data) {
  return { ok: false, error: { code }, message, ...(data ? { data } : {}) }
}

const CLI_MESSAGES = {
  INVALID_ARGUMENT: '参数有误。请核对歌名、歌曲 ID 或 MID。',
  TRACK_NOT_FOUND: '没有找到这首歌。可以换个歌名或指定歌曲 MID。',
  LYRIC_UNAVAILABLE: '这个版本没有可用的明文 LRC。',
  AUTH_REQUIRED: 'QQ 音乐要求登录或安全验证。可以到官方客户端或网页查歌。',
  RATE_LIMITED: 'QQ 音乐曲库暂时限流。',
  NETWORK_UNAVAILABLE: '现在连不上 QQ 音乐曲库。',
  UPSTREAM_TIMEOUT: 'QQ 音乐曲库查询超时，请稍后再查。',
  PLAYER_NOT_RUNNING: '电脑上的 QQ 音乐还没开。',
  PLAYER_NOT_INSTALLED: '电脑上找不到 QQ 音乐客户端。',
  PLAYER_NO_SESSION: '还没有识别到 QQ 音乐的媒体会话。可以在客户端选一首歌后再查。',
  PLAYER_AMBIGUOUS: '识别到多个 QQ 音乐媒体会话。请在电脑上确认要用的会话。',
  PLAYER_CONTROL_UNAVAILABLE: '当前 QQ 音乐会话不支持这个操作。',
  PLAYER_CONTROL_REJECTED: 'QQ 音乐没有接受这次操作。',
  DESKTOP_UNAVAILABLE: '当前 QQ 音乐桌面播放通道不可用。',
  DESKTOP_TARGET_NOT_FOUND: '在 QQ 音乐桌面端找不到指定曲目或歌单。',
  DESKTOP_TARGET_AMBIGUOUS: '桌面端有多个可能匹配的结果，请核对 MID 或歌单 ID。',
  DESKTOP_PLAYBACK_UNCONFIRMED: '暂未确认桌面端播放。请先查看客户端当前曲目和队列。',
  DESKTOP_BUSY: '桌面端正在处理另一个播放操作，请先查看当前状态。',
  PLAYER_TIMEOUT: '媒体会话响应超时。先在电脑上看看当前状态。',
  PLAYER_ACCESS_DENIED: 'Windows 拒绝访问这个媒体会话。',
  SMTC_UNAVAILABLE: 'Windows 媒体会话目前不可用。',
  CLI_UNAVAILABLE: 'QQ 音乐 CLI 不可用，请在模块面板运行自检。',
  CLI_TIMEOUT: 'QQ 音乐操作超时。请先核对当前状态。',
  CLI_CANCELLED: 'QQ 音乐操作已取消。',
  INVALID_CLI_RESPONSE: 'QQ 音乐 CLI 的输出格式有误，请在模块面板运行自检。',
  OPEN_LINK_FAILED: '没能打开官方歌曲页。可以将歌曲链接粘贴到浏览器。',
}

export function cliFailure(result) {
  const code = result.error.code
  const seconds = result.error.details?.retry_after_seconds
  if (code === 'RATE_LIMITED' && Number.isFinite(seconds) && seconds > 0) {
    const wait = Math.ceil(seconds)
    return failed(code, 'QQ 音乐曲库暂时限流，约 ' + wait + ' 秒后再查。', { retry_after_seconds: wait })
  }
  return failed(code, CLI_MESSAGES[code] ?? 'QQ 音乐暂时没能完成操作。')
}

export function renderTool(_args, result) {
  const extra = result.ok && result.data ? '\n' + JSON.stringify(result.data) : ''
  return [{ type: 'text', text: result.message + extra }]
}
