import { COVER, resolveShare } from './catalog.mjs'
import { failed } from './presentation.mjs'

const NOTE = '[QQ 音乐分享]'
const ACTIONS = new Set(['send_private_msg', 'send_group_msg'])
const UNSUPPORTED_SEGMENT = /(?:不支持|未知)(?:的)?\s*(?:音乐(?:卡片|消息段)?|消息(?:类型|段)|music)|(?:unsupported|unknown|invalid)\s+(?:(?:onebot|music)\s+)?(?:message\s+type|(?:message\s+)?segment|music\s+card)|(?:music\s+(?:segment|card)|消息类型.{0,12}music).{0,20}(?:not\s+supported|不支持)/iu
const AMBIGUOUS_FAILURE = /超时|timeout|timed?\s*out|超出时限|回执|acknowledg|delivery\s+unknown/iu

export function linkSegments(track, includeCover) {
  const title = track.title ? '《' + track.title + '》' : 'QQ 音乐'
  const artist = track.artists.length ? ' · ' + track.artists.join('、') : ''
  const lines = [title + artist]
  if (track.album) lines.push('专辑《' + track.album + '》')
  lines.push(track.url)
  const message = [{ type: 'text', data: { text: lines.join('\n') } }]
  if (includeCover && typeof track.cover_url === 'string' && COVER.test(track.cover_url)) {
    message.push({ type: 'image', data: { file: track.cover_url } })
  }
  return message
}

export function canDowngrade(error, isDefiniteFailure) {
  if (!error || error.transport !== false || error.uncertain !== false || !ACTIONS.has(error.action)) return false
  const data = error.data
  if (!data || data.message_id != null || data.data?.message_id != null || !isDefiniteFailure?.(error)) return false
  const reason = [data.message, data.wording].filter((value) => typeof value === 'string').join(' ')
  return UNSUPPORTED_SEGMENT.test(reason) && !AMBIGUOUS_FAILURE.test(reason)
}

export async function shareSong({ api, run, settings, canSend, stats }, chatId, query) {
  if (!canSend() || !/^(?:private|group):[0-9]+$/.test(chatId)) {
    return failed('SHARE_UNAVAILABLE', '当前会话的 QQ 分享不可用。')
  }
  const resolved = await resolveShare(run, query)
  if (!resolved.ok) return resolved
  if (!canSend()) return failed('SHARE_UNAVAILABLE', '当前会话的 QQ 分享不可用。')

  const { track, metadataError } = resolved
  const config = settings()
  let mode = config.cardMode === 'native' && track.songid ? 'native' : 'link'
  const link = () => linkSegments(track, config.includeCover)
  const native = [{ type: 'music', data: { type: 'qq', id: track.songid } }]
  let isDefiniteFailure
  if (mode === 'native' && config.nativeFallbackToLink) {
    try {
      isDefiniteFailure = api.lib('onebot/client.js').isDefiniteFailure
    } catch {
      // The normal send path stays available if a newer host moves the classifier.
    }
  }
  const fallbackEnabled = typeof isDefiniteFailure === 'function'
  let receipt
  stats.cardAttempts++
  try {
    if (fallbackEnabled) {
      // The extension shortcut drops the fourth argument in v1.2.1. The hub uses
      // the same sending pipeline and can preserve the gateway's error here.
      receipt = await api.core.hub.sendSegments(chatId, native, NOTE, { throwOnError: true, isCurrent: canSend })
    } else {
      receipt = await api.sendSegments(chatId, mode === 'native' ? native : link(), NOTE)
    }
  } catch (error) {
    if (fallbackEnabled && canDowngrade(error, isDefiniteFailure) && canSend()) {
      mode = 'link'
      stats.cardFallbacks++
      stats.cardAttempts++
      try {
        receipt = await api.sendSegments(chatId, link(), NOTE)
      } catch {
        // Once attempted, the link has the same uncertainty rules as the card.
      }
    }
  }
  if (receipt?.message_id == null) {
    stats.unconfirmedDeliveries++
    return {
      ...failed('QQ_DELIVERY_UNCONFIRMED', '这次没有收到 QQ 的投递回执，请先看聊天记录。'),
      attempted: true,
    }
  }
  stats.acknowledgedDeliveries++
  const message = mode === 'native' ? 'QQ 已接受原生音乐卡片。' : 'QQ 已接受官方歌曲链接。'
  return { ok: true, attempted: true, message, data: { mode, track, ...(metadataError ? { metadataError } : {}) } }
}
