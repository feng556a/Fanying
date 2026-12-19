import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const MODULE_DIR = path.dirname(fileURLToPath(import.meta.url))
const SOURCE_ROOT = path.resolve(MODULE_DIR, '..', '..', '..')
const QQM_EXE_REL = process.platform === 'win32'
  ? path.join('.venv', 'Scripts', 'qqm.exe')
  : path.join('.venv', 'bin', 'qqm')

export const QQM_EXE = path.join(SOURCE_ROOT, QQM_EXE_REL)
export const CLI_TIMEOUT_MS = 32_000

const DEFAULT_HINT = '请在 QQ 音乐模块面板运行自检。'
const MISSING_ROOT_HINT = `请设置环境变量 QQM_AGENT_ROOT 指向包含 ${QQM_EXE_REL} 的 qqmusic-agent 目录，并在 QQ 音乐模块面板运行自检。`

export function resolveQqmRoot({ env = process.env, exists = existsSync, moduleDir = MODULE_DIR } = {}) {
  const configured = env.QQM_AGENT_ROOT?.trim()
  if (configured) return path.isAbsolute(configured) ? path.resolve(configured) : null

  const sourceRoot = path.resolve(moduleDir, '..', '..', '..')
  const sourceLib = path.join(sourceRoot, 'aurabot-module', 'qq-music', 'lib')
  if (path.resolve(moduleDir) === sourceLib && exists(path.join(sourceRoot, QQM_EXE_REL))) return sourceRoot

  return null
}

const PASSTHROUGH_ENV = [
  'SystemRoot', 'SystemDrive', 'WINDIR', 'COMSPEC', 'PATH', 'PATHEXT',
  'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA',
  'ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432',
  'QQM_PLAYER_EXE', 'QQM_SMTC_SOURCE_ID',
]

const DECODER = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })
const ERROR_CODE = /^[A-Z][A-Z0-9_]{0,63}$/

function childEnv(root, envSource = process.env) {
  const env = { PYTHONUTF8: '1', QQM_CACHE_DIR: path.join(root, '.cache') }
  for (const key of PASSTHROUGH_ENV) {
    const value = envSource[key]
    if (value !== undefined) env[key] = value
  }
  return env
}

function record(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function failure(code, message, hint = DEFAULT_HINT) {
  return { ok: false, error: { code, message, hint } }
}

function parseEnvelope(stdout, exitedWithError) {
  try {
    const line = DECODER.decode(stdout).replace(/\r?\n$/, '')
    if (!line || /[\r\n\u2028\u2029]/u.test(line)) return null
    const result = JSON.parse(line)
    if (!record(result)) return null
    if (!exitedWithError && result.ok === true && record(result.data) && record(result.meta)
      && typeof result.meta.source === 'string' && typeof result.meta.cached === 'boolean') return result
    if (exitedWithError && result.ok === false && record(result.error)
      && typeof result.error.code === 'string' && ERROR_CODE.test(result.error.code)
      && typeof result.error.message === 'string' && typeof result.error.hint === 'string'
      && (result.error.details === undefined || record(result.error.details))) return result
  } catch {
    // Invalid UTF-8 or JSON. Keep raw process output out of chat and logs.
  }
  return null
}

export function createQqmRunner(spawn = execFile, { env = process.env, exists = existsSync, moduleDir = MODULE_DIR } = {}) {
  return (args, { timeoutMs = CLI_TIMEOUT_MS, signal } = {}) => new Promise((resolve) => {
    const root = resolveQqmRoot({ env, exists, moduleDir })
    if (!root) {
      resolve(failure('CLI_UNAVAILABLE', '未配置 QQ 音乐 CLI 路径。', MISSING_ROOT_HINT))
      return
    }
    const exe = path.join(root, QQM_EXE_REL)
    const options = {
      cwd: root,
      env: childEnv(root, env),
      encoding: 'buffer',
      shell: false,
      windowsHide: true,
      timeout: timeoutMs,
      maxBuffer: 512 * 1024,
      signal,
    }
    try {
      spawn(exe, args, options, (error, stdout) => {
        if (signal?.aborted || error?.code === 'ABORT_ERR') {
          resolve(failure('CLI_CANCELLED', 'QQ 音乐查询已取消。'))
        } else if (error?.killed) {
          resolve(failure('CLI_TIMEOUT', 'QQ 音乐 CLI 查询超时。'))
        } else if (error?.code === 'ENOENT' || error?.code === 'EACCES') {
          resolve(failure('CLI_UNAVAILABLE', 'QQ 音乐 CLI 不可用。', MISSING_ROOT_HINT))
        } else if (error && typeof error.code !== 'number' && error.code !== 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER') {
          resolve(failure('CLI_EXEC_FAILED', 'QQ 音乐 CLI 执行失败。'))
        } else {
          const result = error?.code === 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER'
            ? null
            : parseEnvelope(stdout, Boolean(error))
          resolve(result ?? failure('INVALID_CLI_RESPONSE', 'QQ 音乐 CLI 没有返回有效的单行 JSON。'))
        }
      })
    } catch {
      resolve(failure('CLI_EXEC_FAILED', 'QQ 音乐 CLI 执行失败。'))
    }
  })
}
