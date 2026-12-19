const { useEffect, useState } = React

const STATUS = {
  playing: '正在播放',
  paused: '已暂停',
  stopped: '已停止',
  closed: '未播放',
  opened: '已加载',
  changing: '切歌中',
  stale: '快照已过期',
  unavailable: '未取得媒体会话',
  unknown: '状态未知',
}
const MODES = [
  { value: 'link', label: '官方歌曲链接' },
  { value: 'native', label: '原生 OneBot 音乐卡片' },
]

return function Panel({ settings, draftSettings, setSettings, toast }) {
  const draft = draftSettings || settings
  const [status, setStatus] = useState(null)
  const [doctor, setDoctor] = useState(null)

  async function refresh() {
    const result = await call('/status')
    if (result.ok) setStatus(result)
    else toast(result.message || '读不到 QQ 音乐模块状态。')
  }

  async function diagnose() {
    const result = await call('/doctor')
    setDoctor(result)
  }

  useEffect(() => { refresh() }, [
    settings.enabled, settings.cardMode, settings.nativeFallbackToLink,
    settings.enableNowPlayingContext, settings.allowDesktopControl, settings.includeCover, settings.enableCompanion,
    settings.allowCompanionFeedback,
  ])

  function toggle(key, label, hint, on) {
    return h(ui.Row, { label, hint },
      h(ui.Switch, { on, title: label, onChange: (value) => setSettings({ [key]: value }) }))
  }

  const cli = status?.cli
  const now = status?.nowPlaying
  const stats = status?.stats
  return h('div', { className: 'ab-grid' },
    h(ui.Card, { title: '点歌与播放设置' },
      toggle('enabled', '启用 QQ 音乐', '', draft.enabled === undefined || draft.enabled === true),
      h(ui.Row, { label: '歌曲分享格式' },
        h(ui.Select, {
          value: draft.cardMode === 'native' ? 'native' : 'link',
          options: MODES,
          ariaLabel: '歌曲分享格式',
          onChange: (value) => setSettings({ cardMode: value }),
        })),
      toggle('includeCover', '链接附封面', '使用 QQ 音乐官方图床。', draft.includeCover === true),
      draft.cardMode === 'native'
        ? toggle('nativeFallbackToLink', '原生卡片被明确拒绝时改发链接', '仅在网关明确拒绝消息类型时执行一次。', draft.nativeFallbackToLink === undefined || draft.nativeFallbackToLink === true)
        : null,
      toggle('enableNowPlayingContext', '私聊陪听提示', '每 30 秒只读采样。播放中的新鲜快照只给主人私聊。', draft.enableNowPlayingContext === true),
      toggle('enableCompanion', '陪听选歌与听歌画像', '仅主人私聊。允许模型按需读取本机听歌摘要及推荐，可能进入云端模型上下文。不会开启记录或控播。', draft.enableCompanion === true),
      draft.enableCompanion === true
        ? toggle('allowCompanionFeedback', '允许记下歌曲反馈', '允许主人私聊通过模型把当前歌曲或唱片架歌曲记为喜欢、略过、安利，或撤销评价。只写本机音乐记忆。', draft.allowCompanionFeedback === true)
        : null,
      toggle('allowDesktopControl', '允许桌面控制', '允许主人控制当前播放，并在私聊中指定歌曲或歌单在桌面端播放。', draft.allowDesktopControl === true),
      h('p', { className: 'ab-note' }, '更改后点击底部「保存设置」。')),
    h(ui.Card, { title: 'QQ 音乐状态', right: h(ui.Btn, { small: true, onClick: refresh }, '刷新') },
      status ? h('div', null,
        h(ui.Row, { label: '模块版本' }, status.version),
        h(ui.Row, { label: 'CLI' }, cli?.available ? '可用 · v' + cli.version : '不可用 · ' + (cli?.code || '未知')),
        h(ui.Row, { label: '曲库登录' }, cli?.available
          ? (status.auth?.structureComplete ? '已登录本地凭据 · 仅检查文件结构' : '匿名模式')
          : '状态不可用'),
        h(ui.Row, { label: '在播快照' },
          now ? (STATUS[now.status] || STATUS.unknown) + (now.title ? ' · 《' + now.title + '》' : '') + (now.artist ? ' · ' + now.artist : '')
            : (status.settings.enableNowPlayingContext ? '等待首次采样' : '陪听已关闭')),
        now?.checkedAt ? h(ui.Row, { label: '采样时间' }, new Date(now.checkedAt).toLocaleTimeString()) : null,
        h(ui.Row, { label: 'QQ 分享' }, '已确认 ' + stats.acknowledgedDeliveries + ' · 无回执 ' + stats.unconfirmedDeliveries + ' · 降级 ' + stats.cardFallbacks),
        h(ui.Row, { label: '陪听' }, '采样 ' + stats.polls + ' · 带入私聊 ' + stats.contextInjections))
        : h('p', { className: 'ab-muted' }, '尚未读取模块状态。'),
      h(ui.Btn, { onClick: diagnose }, '运行 CLI 自检'),
      doctor?.ok ? h('div', null,
        h(ui.Row, { label: 'Python' }, doctor.pythonVersion || '未知'),
        h(ui.Row, { label: '依赖' }, '曲库 ' + (doctor.dependencies.catalog || '缺失') + ' · WinRT ' + (doctor.dependencies.winrt || '缺失')),
        h(ui.Row, { label: 'Windows 媒体会话' }, doctor.smtcAvailable ? '可用' : '不可用'),
        h(ui.Row, { label: 'QQ 音乐' }, doctor.qqMusicInstalled ? '已安装 · ' + (doctor.qqMusicRunning === null ? '进程状态未知' : doctor.qqMusicRunning ? '运行中' : '未运行') : '未找到客户端'),
        h(ui.Row, { label: '曲库缓存' }, doctor.cacheState || '未知'))
        : doctor ? h('p', { className: 'ab-note', role: 'status' }, doctor.message || '自检未完成。') : null))
}
