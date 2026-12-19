import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const source = readFileSync(new URL('../panel.js', import.meta.url), 'utf8')
const ui = { Card: 'Card', Row: 'Row', Btn: 'Btn', Switch: 'Switch', Select: 'Select' }
const h = (type, props, ...children) => ({ type, props, children })

function elements(tree, predicate) {
  if (!tree || typeof tree !== 'object') return []
  return [...(predicate(tree) ? [tree] : []), ...tree.children.flatMap((child) => elements(child, predicate))]
}

test('the Aurabot function-body panel renders safe defaults and changes only the draft', () => {
  const patch = []
  const React = { useEffect() {}, useState: (initial) => [initial, () => {}] }
  const Panel = new Function('React', 'h', 'ui', 'call', source)(React, h, ui, () => {})
  const tree = Panel({ settings: {}, draftSettings: {}, setSettings: (value) => patch.push(value), toast() {} })
  const [select] = elements(tree, (el) => el.type === 'Select')
  const switches = elements(tree, (el) => el.type === 'Switch')
  assert.equal(select.props.value, 'link')
  assert.deepEqual(switches.map((el) => el.props.on), [true, false, false, false, false])
  select.props.onChange('native')
  switches.find((el) => el.props.title === '允许桌面控制').props.onChange(true)
  switches.find((el) => el.props.title === '私聊陪听提示').props.onChange(true)
  assert.deepEqual(patch, [{ cardMode: 'native' }, { allowDesktopControl: true }, { enableNowPlayingContext: true }])
})

test('panel buttons request GET status and doctor without a request body', async () => {
  const calls = []
  const updates = []
  const React = { useEffect() {}, useState: (initial) => [initial, (value) => updates.push(value)] }
  const call = async (...args) => { calls.push(args); return { ok: true } }
  const Panel = new Function('React', 'h', 'ui', 'call', source)(React, h, ui, call)
  const tree = Panel({ settings: { cardMode: 'native' }, draftSettings: {}, setSettings() {}, toast() {} })
  const refresh = elements(tree, (el) => el.type === 'Card' && el.props.title === 'QQ 音乐状态')[0].props.right
  const doctor = elements(tree, (el) => el.type === 'Btn' && el.children.includes('运行 CLI 自检'))[0]
  await refresh.props.onClick()
  await doctor.props.onClick()
  assert.deepEqual(calls, [['/status'], ['/doctor']])
  assert.deepEqual(updates, [{ ok: true }, { ok: true }])
})

test('panel shows the local login structure and anonymous mode', () => {
  for (const [structureComplete, label] of [
    [true, '已登录本地凭据 · 仅检查文件结构'], [false, '匿名模式'],
  ]) {
    let state = 0
    const response = {
      version: '0.1.1', cli: { available: true, version: '0.2.0' },
      auth: { structureComplete }, settings: {}, stats: {},
    }
    const React = { useEffect() {}, useState: () => [state++ === 0 ? response : null, () => {}] }
    const Panel = new Function('React', 'h', 'ui', 'call', source)(React, h, ui, () => {})
    const tree = Panel({ settings: {}, draftSettings: {}, setSettings() {}, toast() {} })
    assert.deepEqual(elements(tree, (el) => el.props?.label === '曲库登录')[0].children, [label])
  }
})
