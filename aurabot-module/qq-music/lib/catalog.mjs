import { cleanText, cliFailure, failed, queryText, SONG_RIGHTS } from './presentation.mjs'

const MID = /^[A-Za-z0-9]{14}$/
const ID = /^[1-9][0-9]{0,18}$/
const DECIMAL = /^[0-9]{1,19}$/
const MAX_ID = 2n ** 63n - 1n
export const COVER = /^https:\/\/y\.gtimg\.cn\/music\/photo_new\/T002R300x300M000[A-Za-z0-9]{14}\.jpg$/
const SEARCH_LIMIT = '5'

export function officialLink(mid) {
  return 'https://y.qq.com/n/ryqq/songDetail/' + mid
}

export function trackRef(query) {
  const lower = query.toLowerCase()
  if (lower.startsWith('mid:') && MID.test(query.slice(4))) return 'mid:' + query.slice(4)
  const digits = lower.startsWith('id:') ? query.slice(3) : query
  if (DECIMAL.test(digits)) {
    const id = BigInt(digits)
    if (id > 0n && id <= MAX_ID) return 'id:' + id.toString()
    return ''
  }
  if (MID.test(query)) return 'mid:' + query
  return ''
}

export function songView(data) {
  if (typeof data?.songmid !== 'string' || !MID.test(data.songmid)) return null
  return {
    songmid: data.songmid,
    songid: typeof data.songid === 'string' && ID.test(data.songid) ? data.songid : null,
    title: cleanText(data.title),
    artists: Array.isArray(data.artists) ? data.artists.slice(0, 5).map((name) => cleanText(name, 40)).filter(Boolean) : [],
    album: cleanText(data.album),
    duration_seconds: Number.isInteger(data.duration_seconds) ? data.duration_seconds : null,
    url: officialLink(data.songmid),
    cover_url: typeof data.cover_url === 'string' && COVER.test(data.cover_url) ? data.cover_url : null,
    rights: SONG_RIGHTS,
  }
}

function songs(items) {
  return Array.isArray(items) ? items.map(songView).filter(Boolean) : []
}

function selection(items) {
  const candidates = [...new Map(songs(items).map((song) => [song.songmid, song])).values()].slice(0, Number(SEARCH_LIMIT))
  if (!candidates.length) return failed('TRACK_NOT_FOUND', '没有找到这首歌。可以换个歌名或指定歌曲 MID。')
  const lines = candidates.map((song) => '《' + (song.title || '未标注歌名') + '》'
    + (song.artists.length ? ' · ' + song.artists.join('、') : '') + ' · MID ' + song.songmid)
  return failed('TRACK_SELECTION_REQUIRED', ['找到这些版本。请选一个 MID 再继续。', ...lines].join('\n'), { candidates })
}

export function catalogFailure(result) {
  if (result.error.code === 'TRACK_SELECTION_REQUIRED') return selection(result.error.details?.candidates)
  return cliFailure(result)
}

function search(run, query) {
  return run(['search', '--type', 'song', '--limit', SEARCH_LIMIT, '--', query])
}

export async function resolveShare(run, input) {
  const query = queryText(input)
  if (!query) return failed('INVALID_ARGUMENT', '用法是 /点歌 <歌名或 MID>。')
  const ref = trackRef(query)
  const result = ref ? await run(['song', 'info', ref]) : await search(run, query)
  if (!result.ok) {
    if (ref.startsWith('mid:') && ['AUTH_REQUIRED', 'RATE_LIMITED', 'NETWORK_UNAVAILABLE', 'UPSTREAM_TIMEOUT'].includes(result.error.code)) {
      return {
        ok: true,
        track: songView({ songmid: ref.slice(4) }),
        metadataError: result.error.code,
      }
    }
    return catalogFailure(result)
  }
  if (ref) {
    const track = songView(result.data)
    const matchingRef = track && (ref.startsWith('mid:') ? 'mid:' + track.songmid : 'id:' + track.songid)
    return matchingRef === ref
      ? { ok: true, track }
      : failed('INVALID_CLI_RESPONSE', '曲库详情返回了不匹配的歌曲 ID 或 MID。')
  }
  const items = Array.isArray(result.data.items) ? result.data.items : []
  const track = items.length === 1 ? songView(items[0]) : null
  return track ? { ok: true, track } : selection(items)
}

const TIMED_LINE = /^\[[0-9]{1,3}:[0-5][0-9](?:[.:][0-9]{1,3})?\]/

function lookupView(action, data) {
  switch (action) {
    case 'info':
      return songView(data)
    case 'search':
      return { items: songs(data.items), total: Number.isInteger(data.total) ? data.total : null }
    case 'lyric': {
      const lines = typeof data.lrc === 'string' ? data.lrc.split(/\r?\n/).filter((line) => TIMED_LINE.test(line)) : []
      return { track_ref: data.track_ref, format: 'lrc', excerpt: lines.slice(0, 8).map((line) => cleanText(line, 160)).join('\n'), line_count: lines.length, truncated: lines.length > 8, rights: SONG_RIGHTS }
    }
    case 'comments':
      return {
        songid: data.songid,
        items: (Array.isArray(data.items) ? data.items : []).slice(0, 3).map((item) => ({
          content: cleanText(item?.content, 160),
          praise_num: Number.isInteger(item?.praise_num) ? item.praise_num : null,
        })),
        has_more: data.has_more === true || data.items?.length > 3,
        rights: SONG_RIGHTS,
      }
    case 'chart_list':
      return { groups: data.groups }
    case 'chart_show':
      return { chart: data.chart, items: songs(data.items) }
    default:
      return null
  }
}

export async function lookupSong(run, { action, track, chartId }) {
  const query = queryText(track)
  let result
  if (action === 'search') {
    if (!query) return failed('INVALID_ARGUMENT', '请提供一个歌名或歌手名。')
    result = await search(run, query)
  } else if (action === 'chart_list') {
    result = await run(['chart', 'list'])
  } else if (action === 'chart_show') {
    if (!Number.isInteger(chartId) || chartId < 1 || chartId > 2 ** 31 - 1) return failed('INVALID_ARGUMENT', '请提供有效的榜单 ID。')
    result = await run(['chart', 'show', String(chartId), '--limit', '10'])
  } else if (['info', 'lyric', 'comments'].includes(action)) {
    const ref = trackRef(query)
    if (!ref) return failed('INVALID_ARGUMENT', '请指定歌曲 ID 或 MID，也可以先用 search 查歌。')
    result = await run(['song', action, ref])
  } else {
    return failed('INVALID_ARGUMENT', '请指定要查的歌曲资料或榜单。')
  }
  if (!result.ok) return catalogFailure(result)
  const data = lookupView(action, result.data)
  if (!data) return failed('INVALID_CLI_RESPONSE', 'QQ 音乐曲库返回格式有误。')
  return { ok: true, message: '查到了 QQ 音乐曲库资料。', data }
}
