import { cleanText, cliFailure } from './presentation.mjs'

const LOOPBACK = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1'])
const LOCAL_HOST = /^(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]+)?$/i
const PROXY_HEADERS = ['forwarded', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto', 'x-real-ip']
const VERSION_TTL_MS = 60_000

function isLocal(req) {
  const { host, origin, 'sec-fetch-site': site } = req.headers
  if (!LOOPBACK.has(req.socket?.remoteAddress) || !LOCAL_HOST.test(host)) return false
  if (PROXY_HEADERS.some((key) => req.headers[key] !== undefined)) return false
  if (site && site !== 'same-origin' && site !== 'none') return false
  if (origin && origin !== 'http://' + host && origin !== 'https://' + host) return false
  return true
}

export function localRead(http, handler) {
  return (req, res) => {
    res.setHeader('Cache-Control', 'no-store')
    if (!isLocal(req)) {
      http.send(res, 403, { ok: false, message: '此接口限本机面板访问。' })
      return
    }
    if (req.method !== 'GET') {
      res.setHeader('Allow', 'GET')
      http.send(res, 405, { ok: false, message: '请使用 GET。' })
      return
    }
    return handler()
  }
}

export function cliHealth(run) {
  let versionCheck = null
  let checkedAt = 0
  let doctorCheck = null
  let authCheck = null

  function version() {
    if (versionCheck && Date.now() - checkedAt < VERSION_TTL_MS) return versionCheck
    checkedAt = Date.now()
    versionCheck = run(['--version'], { timeoutMs: 3_000 }).then((result) => {
      if (!result.ok) return { available: false, code: result.error.code }
      const version = cleanText(result.data.version, 32)
      const schemaVersion = result.data.schema_version
      if (!version || schemaVersion !== 1) return { available: false, code: 'CLI_SCHEMA_UNSUPPORTED' }
      return { available: true, version, schemaVersion }
    })
    return versionCheck
  }

  function doctor() {
    if (doctorCheck) return doctorCheck
    doctorCheck = run(['doctor'], { timeoutMs: 18_000 }).then((result) => {
      if (!result.ok) return cliFailure(result)
      const { python, dependencies, smtc, qqmusic, cache } = result.data
      return {
        ok: true,
        pythonVersion: cleanText(python?.version, 32),
        dependencies: {
          catalog: cleanText(dependencies?.['qqmusic-api-python'], 32),
          winrt: cleanText(dependencies?.['winrt-Windows.Media.Control'], 32),
        },
        smtcAvailable: smtc?.available === true,
        qqMusicInstalled: typeof qqmusic?.executable === 'string' && qqmusic.executable.length > 0,
        qqMusicRunning: typeof qqmusic?.running === 'boolean' ? qqmusic.running : null,
        cacheState: cleanText(cache?.state, 24),
      }
    }).finally(() => { doctorCheck = null })
    return doctorCheck
  }

  function auth() {
    if (authCheck) return authCheck
    authCheck = run(['auth', 'status'], { timeoutMs: 3_000 }).then((result) => ({
      structureComplete: result.ok === true && result.data.structure_complete === true,
    })).finally(() => { authCheck = null })
    return authCheck
  }

  return { version, doctor, auth }
}
