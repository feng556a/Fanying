// The WebView is local only. Only an explicit button click can request a side effect.
(() => {
  const post = message => window.chrome.webview.postMessage(message);
  const dock = document.querySelector('xiya-dock');
  const root = dock.shadowRoot;
  const card = root.querySelector('#card');
  const button = action => root.querySelector('[data-action=' + action + ']');
  let current, agent = '', suggestion = '', alert = '', until = 0, busy = false;
  let lastLayout = '', lastState = '', hostScale = 0;
  const prefKey = id => 'fanying.go.v1/' + id;
  const draft = document.createElement('aside');
  draft.className = 'prompt';
  draft.hidden = true;
  draft.innerHTML = '<div><b role="status"></b><button type="button">复制草稿</button></div><div class="words"></div>';
  root.querySelector('.body .actions').before(draft);
  const status = draft.querySelector('b');
  const copy = draft.querySelector('button');
  const words = draft.querySelector('.words');
  const messages = {
    writing: '正在填入对话框…',
    filled: '已填入对话框，等你发送',
    occupied: '已保留原草稿，可复制这段话',
    unsupported: '无法直接填入，请复制草稿',
    manual: '对话忙碌或名称未知，请复制草稿',
    changed: '对话或曲目已变，请重新选择',
    unconfirmed: '未确认写入，请检查输入框',
    busy: '上一条草稿仍在处理中',
    invalid: '草稿格式不支持，请手动复制',
    copied: '已复制，粘贴到对话框后发送',
    copyFailed: '复制失败，请选中下方文字复制',
    timeout: '没有收到回执，请检查输入框'
  };
  let request = 0, deadline;
  function feedback(code) {
    const pending = code === 'writing';
    if (!pending) clearTimeout(deadline);
    status.textContent = messages[code] || messages.unconfirmed;
    draft.classList.toggle('success', code === 'filled' || code === 'copied');
    button('pick').disabled = button('discuss').disabled = pending;
    copy.disabled = pending;
    if (card.hidden && !draft.hidden && !pending) dock.setOpen(true);
    layout();
  }
  function clearDraft() {
    clearTimeout(deadline);
    request++;
    draft.hidden = true;
    words.textContent = status.textContent = '';
    button('pick').disabled = button('discuss').disabled = false;
  }
  function prepare(action) {
    const song = current.key ? '《' + current.title + '》' : '';
    const text = ((dock.displayName ? dock.displayName + '，' : '') + (action === 'discuss'
      ? '听到' + song + '，你最想和我一起听哪一段？'
      : '帮我挑一首' + (song ? '适合接在' + song + '后面的歌' : '现在适合听的歌') + '，说说为什么，先不用播放。'))
      .replace(/[\r\n\0]/g, ' ');
    const id = ++request;
    words.textContent = text;
    draft.hidden = false;
    feedback('writing');
    clearTimeout(deadline);
    deadline = setTimeout(() => feedback('timeout'), 3500);
    post({type:'draft', id, action, agent, key:current.key || '', text});
  }
  copy.addEventListener('click', event => {
    event.stopPropagation();
    post({type:'copyDraft',id:request});
  });

  function layout() {
    const scale = devicePixelRatio;
    // WebView2 includes the Windows accessibility text scale in addition to monitor DPI.
    // Keep the hit-test region and the pill the same physical size.
    const factor = hostScale ? hostScale / scale : 1;
    dock.style.zoom = String(factor);
    dock.style.setProperty('--dock-space-above', (innerHeight / factor - 54) + 'px');
    const pixels = hostScale || scale;
    const message = {type: 'layout', card: card.hidden ? 0 : Math.ceil(card.offsetHeight * pixels),
      width: Math.round(card.offsetWidth * pixels), scale, bar: Math.round(dock.getBoundingClientRect().height * scale)};
    if (JSON.stringify(message) === lastLayout) return;
    lastLayout = JSON.stringify(message);
    post(message);
  }
  new ResizeObserver(layout).observe(card);
  new ResizeObserver(layout).observe(dock);
  window.addEventListener('resize', layout);
  window.addEventListener('blur', () => dock.setOpen(false));
  function report() {
    const state = [agent, current?.key ? 'media' : 'idle', current?.playing ? 'playing' : 'paused', dock.mode, dock.getAttribute('theme')].join('|');
    if (state !== lastState) {
      lastState = state;
      post({type:'render', media:!!current?.key, playing:!!current?.playing, mode:dock.mode,
        hasAgent:!!agent, style:!!root.querySelector('link').sheet});
    }
  }
  function display() {
    if (!current) return;
    const available = !!current.key;
    const info = available ? 'QQ 音乐' + (current.album ? ' · ' + current.album : '') : '在 QQ 音乐桌面端加载一首歌，陪听栏会自动跟上。';
    const evidence = suggestion || info;
    const state = {...current, evidence};
    const signature = JSON.stringify({...state,elapsed:0});
    if (signature !== display.signature) {
      display.signature = signature;
      dock.track = state;
      for (const key of ['play','prev','next','heart']) {
        const control = key === 'play' && state.playing ? 'pause' : key;
        button(key).disabled = !available || (key !== 'heart' && !state.controls?.[control]);
      }
      button('heart').title = current.liked ? '取消本机喜欢' : '喜欢这首歌 · 仅记在本机';
      button('discuss').hidden = !available || !agent || dock.mode !== 'chat';
      const local = dock.mode === 'brief';
      if (local) button('pick').querySelector('span').textContent = '从唱片架推荐';
      if (!local && (busy || !agent)) button('pick').querySelector('span').textContent = '起草选歌请求';
      button('pick').title = local ? '只推荐，不切歌' : busy || !agent ? '生成可复制的草稿' : '在当前对话中起草选歌请求，不发送';
    } else dock.updateTime(current.elapsed, current.duration);
    if (alert && Date.now() < until) {
      const line = root.querySelector('p');
      line.hidden = false;
      line.textContent = alert;
    }
    report();
  }
  function notice(text) {
    alert = text;
    until = Date.now() + 4500;
    display();
    if (card.hidden) dock.setOpen(true);
    setTimeout(() => {
      if (Date.now() >= until) { alert = ''; display.signature = ''; display(); }
    },4600);
  }
  function refresh() { post({type:'music',action:'now'}); }
  dock.addEventListener('xiya-preferences', ({detail}) => {
    clearDraft();
    try { localStorage.setItem(prefKey(agent), JSON.stringify({alias:detail.alias, mode:detail.mode})); } catch {}
    display.signature = '';
    display();
  });
  dock.addEventListener('xiya-action', ({detail}) => {
    const {action,mode} = detail;
    if (action === 'discuss' || (action === 'pick' && mode === 'chat')) {
      // Request a draft for this particular known agent, never a send.
      prepare(action);
    } else {
      post({type:'music', action, key:current.key || '', liked:!current.liked});
    }
  });
  window.chrome.webview.addEventListener('message', ({data}) => {
    if (data.type === 'draftResult') {
      if (data.id === request && !draft.hidden) feedback(data.code);
      return;
    }
    if (data.type === 'host') {
      hostScale = data.scale;
      busy = !!data.busy;
      dock.toggleAttribute('compact', !!data.compact);
      display.signature = '';
      dock.setAttribute('theme',data.dark ? 'dark' : 'light');
      if (agent !== data.name || !dock.agentId) {
        // Flutter can remove its placeholder as soon as the field gets text.
        // Keep the receipt in the open card, but no longer target the old AI.
        const lostHint = agent && !data.name && !busy && !card.hidden && !draft.hidden;
        if (!lostHint) {
          clearDraft();
          dock.setOpen(false);
        }
        agent = data.name;
        let saved;
        try { saved = JSON.parse(localStorage.getItem(prefKey(agent))); } catch {}
        dock.companion = {id:agent || 'local',name:agent,mode:saved?.mode,alias:saved?.alias,canDiscuss:!!agent};
        suggestion = alert = '';
        display.signature = '';
      }
      display();
      layout();
      return;
    }
    if (data.type === 'collapse') { dock.setOpen(false); return; }
    if (data.type === 'verifyCard') { dock.setOpen(true); return; }
    if (data.notice) { notice(data.notice); return; }
    if (data.refresh) { setTimeout(refresh,350); return; }
    if (data.suggestion) { suggestion = data.suggestion; display(); return; }
    if (data.error && !data.snapshot) { notice(data.error); return; }
    if (current?.key !== data.track?.key) { suggestion = alert = ''; clearDraft(); }
    current = data.track || { title: '等待音乐', artist: 'QQ 音乐', duration:0, elapsed:0 };
    display();
  });
  window.addEventListener('load', () => {
    const style = document.createElement('style');
    style.textContent = `
      button:disabled {opacity:.45;cursor:default;pointer-events:none}
      .bar,#card {box-shadow:none}
      .prompt {margin:12px 0 0;border:1px solid var(--rule);border-radius:12px;background:var(--pane);padding:9px 11px;font-size:12px}
      .prompt > div:first-child {display:flex;align-items:center;justify-content:space-between;gap:5px}
      .prompt button {color:var(--accent);background:var(--hover);padding:4px 8px;white-space:nowrap}
      .prompt b {font-weight:600}
      .prompt.success b {color:var(--accent)}
      .words {user-select:text;cursor:text;line-height:1.6;margin-top:6px;overflow-wrap:anywhere}
      #card:has(.prompt:not([hidden])) .scene {height:72px}
      :host([compact]) .bar {width:42px;margin-left:auto;padding:0 2px}
      :host([compact]) .bar::before, :host([compact]) .bar > :not([data-action=details]), :host([compact]) .info {display:none}
    `;
    root.append(style);
    layout();
    post({type:'ready'});
    refresh();
    setInterval(refresh, 3000);
  });
})();
