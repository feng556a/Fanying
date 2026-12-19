import assert from 'node:assert/strict'
import path from 'node:path'
import test from 'node:test'
import { createQqmRunner, QQM_EXE, resolveQqmRoot } from '../lib/qqm-runner.mjs'

const good = { ok: true, data: { title: '晴天 🎵' }, meta: { source: 'catalog', cached: false } }
const executable = process.platform === 'win32'
  ? path.join('.venv', 'Scripts', 'qqm.exe') : path.join('.venv', 'bin', 'qqm')

function reply(value, error = null) {
  return createQqmRunner((_file, _args, _options, done) => done(error, value), {
    env: {}, exists: () => true,
  })
}

test('execFile receives an absolute exe path, literal argv, and the bounded UTF-8 environment', async () => {
  const params = ['search', '--', '晴天 & echo "x"']
  const signal = new AbortController().signal
  let invocation
  const runner = createQqmRunner(
    (file, args, options, done) => {
      invocation = { file, args, options }
      done(null, Buffer.from(JSON.stringify(good) + '\r\n', 'utf8'))
    },
    { env: { ...process.env, QQM_AGENT_ROOT: '' }, exists: () => true },
  )
  const result = await runner(params, { timeoutMs: 2_000, signal })
  assert.deepEqual(result, good)
  assert.equal(invocation.file, QQM_EXE)
  assert.ok(path.isAbsolute(invocation.file))
  assert.ok(invocation.file.endsWith(executable))
  assert.deepEqual(invocation.args, params)
  assert.equal(invocation.options.shell, false)
  assert.equal(invocation.options.windowsHide, true)
  assert.equal(invocation.options.timeout, 2_000)
  assert.equal(invocation.options.maxBuffer, 512 * 1024)
  assert.equal(invocation.options.signal, signal)
  assert.equal(invocation.options.env.PYTHONUTF8, '1')
  assert.equal(invocation.options.env.QQM_CACHE_DIR, path.join(invocation.options.cwd, '.cache'))
  assert.ok(Object.keys(invocation.options.env).every((key) => !/token|cookie|secret|password|credential/i.test(key)))
})

for (const [code, exit, details] of [
  ['AUTH_REQUIRED', 4, { upstream_code: 2001 }],
  ['RATE_LIMITED', 5, { retry_after_seconds: 30 }],
  ['PLAYER_NOT_RUNNING', 8, {}],
]) {
  test('keeps nonzero CLI error envelope ' + code, async () => {
    const error = { ok: false, error: { code, message: '操作未完成', hint: '查看当前状态', details } }
    const result = await reply(Buffer.from(JSON.stringify(error)), { code: exit })(['example'])
    assert.deepEqual(result, error)
  })
}

for (const [label, stdout] of [
  ['empty output', Buffer.alloc(0)],
  ['malformed JSON', Buffer.from('{"ok": true')],
  ['extra stdout diagnostics', Buffer.from('diagnostic\n' + JSON.stringify(good))],
  ['multiple envelopes', Buffer.from(JSON.stringify(good) + '\n' + JSON.stringify(good))],
  ['extra blank line', Buffer.from(JSON.stringify(good) + '\n\n')],
  ['invalid UTF-8', Buffer.from([0xc0, 0xaf])],
  ['UTF-8 BOM', Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(JSON.stringify(good))])],
  ['missing envelope fields', Buffer.from('{"ok":true,"data":{},"meta":{}}')],
]) {
  test('rejects ' + label, async () => {
    const result = await reply(stdout)(['--version'])
    assert.equal(result.error.code, 'INVALID_CLI_RESPONSE')
  })
}

test('requires the process exit status and JSON outcome to agree', async () => {
  assert.equal((await reply(Buffer.from(JSON.stringify(good)), { code: 4 })([])).error.code, 'INVALID_CLI_RESPONSE')
  const error = { ok: false, error: { code: 'AUTH_REQUIRED', message: '挑战', hint: '验证' } }
  assert.equal((await reply(Buffer.from(JSON.stringify(error)))([])).error.code, 'INVALID_CLI_RESPONSE')
})

test('timeout, missing executable, cancellation and overflow stay structured and omit process diagnostics', async () => {
  for (const [error, code] of [
    [{ killed: true, signal: 'SIGTERM' }, 'CLI_TIMEOUT'],
    [{ code: 'ENOENT' }, 'CLI_UNAVAILABLE'],
    [{ code: 'ABORT_ERR' }, 'CLI_CANCELLED'],
    [{ code: 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER' }, 'INVALID_CLI_RESPONSE'],
    [{ code: 'EIO' }, 'CLI_EXEC_FAILED'],
  ]) {
    const result = await reply(Buffer.alloc(0), { ...error, message: 'raw process diagnostics' })([])
    assert.equal(result.error.code, code)
    assert.doesNotMatch(JSON.stringify(result), /raw process diagnostics/)
  }
})

test('resolves source-relative root when QQM_AGENT_ROOT is unset and returns actionable hint when missing', async () => {
  const expectedRoot = path.resolve('workspace', 'qqmusic-agent')
  const fakeModuleDir = path.join(expectedRoot, 'aurabot-module', 'qq-music', 'lib')
  const expectedExe = path.join(expectedRoot, executable)

  assert.equal(
    resolveQqmRoot({ env: {}, exists: (target) => target === expectedExe, moduleDir: fakeModuleDir }),
    expectedRoot,
  )
  assert.equal(
    resolveQqmRoot({ env: {}, exists: () => false, moduleDir: fakeModuleDir }),
    null,
  )
  assert.equal(resolveQqmRoot({ env: { QQM_AGENT_ROOT: '.' }, exists: () => true }), null)
  assert.equal(resolveQqmRoot({
    env: {}, exists: () => true, moduleDir: path.join(expectedRoot, 'modules', 'qq-music', 'lib'),
  }), null)

  let spawned = false
  const runner = createQqmRunner(
    () => { spawned = true },
    { env: {}, exists: () => false, moduleDir: fakeModuleDir },
  )
  const result = await runner(['--version'])
  assert.equal(spawned, false)
  assert.equal(result.ok, false)
  assert.equal(result.error.code, 'CLI_UNAVAILABLE')
  assert.match(result.error.hint, /QQM_AGENT_ROOT/)
  assert.doesNotMatch(JSON.stringify(result), /workspace/)
})

test('QQM_AGENT_ROOT overrides executable, cwd and default cache directory', async () => {
  const root = path.resolve('portable test', '音乐')
  let invocation
  const runner = createQqmRunner((file, _args, options, done) => {
    invocation = { file, options }
    done(null, Buffer.from(JSON.stringify(good), 'utf8'))
  }, { env: { QQM_AGENT_ROOT: root + path.sep } })
  const result = await runner(['--version'])
  assert.deepEqual(result, good)
  assert.equal(invocation.file, path.join(root, executable))
  assert.equal(invocation.options.cwd, root)
  assert.equal(invocation.options.env.QQM_CACHE_DIR, path.join(root, '.cache'))
})
