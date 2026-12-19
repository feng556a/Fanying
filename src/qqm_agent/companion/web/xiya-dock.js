// A controlled element. The host owns playback, feedback and track selection.
(() => {
  if (customElements.get('xiya-dock')) return;
  const css = new URL('xiya-dock.css', document.currentScript.src).href;
  const paths = {
    heart: '<path d="M20.6 5.8c-2.2-2.4-6-2.2-8.6.8-2.6-3-6.4-3.2-8.6-.8-3.7 4.2-.4 9.3 8.6 14.4 9-5.1 12.3-10.2 8.6-14.4Z"/>',
    prev: '<path fill="currentColor" d="M5 4.7v14.6M19.4 6.1v11.8q0 2-1.8.9l-9-5.9q-1.3-.9 0-1.8l9-5.9q1.8-1.1 1.8.9Z"/>',
    next: '<path fill="currentColor" d="M19 4.7v14.6M4.6 6.1v11.8q0 2 1.8.9l9-5.9q1.3-.9 0-1.8l-9-5.9q-1.8-1.1-1.8.9Z"/>',
    pause: '<g fill="currentColor" stroke="none"><rect x="4.8" y="3" width="5.1" height="18" rx="2"/><rect x="14.1" y="3" width="5.1" height="18" rx="2"/></g>',
    play: '<path fill="currentColor" d="M6.5 4.9c0-1.3 1-2.1 2.4-1.3l11.3 7.1c1 .7 1 1.9 0 2.6L8.9 20.4c-1.4.8-2.4 0-2.4-1.3Z"/>',
    listen: '<path d="M2.6 15v-3a9.3 9.3 0 0 1 11-9.2M21.4 15v-3.3"/><rect x="2.6" y="12" width="4.8" height="8.6" rx="2.2"/><rect x="16.6" y="12" width="4.8" height="8.6" rx="2.2"/><path fill="currentColor" stroke-width="1.2" d="M19 1q.4 4.1 4.5 4.5Q19.4 6 19 10q-.5-4-4.5-4.5Q18.5 5.1 19 1Z"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    settings: '<path d="M3 7h5m5 0h8M3 17h9m5 0h4"/><circle cx="10.5" cy="7" r="2.5"/><circle cx="14.5" cy="17" r="2.5"/>',
    discuss: '<path d="M21 11.5c0 4.6-4 8-9 8-1.3 0-2.6-.2-3.7-.7L3 21l1.5-5C3.6 14.8 3 13.2 3 11.5c0-4.6 4-8 9-8s9 3.4 9 8Z"/><path d="M8 11.5h.1m3.9 0h.1m3.9 0h.1"/>',
    pick: '<path d="M3 6h3c5 0 7 12 12 12h3m-3-3 3 3-3 3M3 18h3c1.6 0 2.5-.8 3.7-2.4m4.6-7.2C15.5 6.8 16.4 6 18 6h3m-3-3 3 3-3 3"/>'
  };
  const icon = key => '<svg viewBox="0 0 24 24" aria-hidden="true">' + paths[key] + '</svg>';
  const control = (action, label) => '<button type="button" data-action="' + action +
    '" title="' + label + '" aria-label="' + label + '">' + icon(action) + '</button>';
  const time = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  const cleanName = value => typeof value === 'string'
    ? Array.from(value.replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, '').trim()).slice(0, 32).join('')
    : '';

  class XiyaDock extends HTMLElement {
    constructor() {
      super();
      const root = this.attachShadow({mode: 'open'});
      root.innerHTML = `
        <link rel="stylesheet">
        <div class="dock" role="group" aria-label="音乐陪听">
          <div class="bar glass">
            <button type="button" data-action="details" aria-controls="card">
              <span class="disc" aria-hidden="true">
                <svg viewBox="0 0 38 38"><circle cx="19" cy="19" r="18" pathLength="100"/></svg>
                <span class="vinyl"></span>
              </span>
              <span class="info">
                <span class="top"><b class="title"></b><span class="eq" aria-hidden="true"><i></i><i></i><i></i><i></i></span></span>
                <span class="artist"></span>
              </span>
            </button>
            ${control('heart','喜欢这首歌')}
            ${control('prev','上一首')}
            ${control('play','播放')}
            ${control('next','下一首')}
            <span class="line"></span>
            ${control('listen','一起听')}
          </div>
          <section class="glass" id="card" aria-label="陪听详情" hidden>
            <div class="scene">
              <span>${icon('listen')}<bdi></bdi></span>
              ${control('settings','陪听设置')}
              ${control('close','收起')}
            </div>
            <div class="body">
              <div class="row"><strong></strong><small></small></div>
              <div class="timeline"><span></span></div>
              <p></p>
              <div class="actions">
                <button type="button" data-action="pick">${icon('pick')}<span></span></button>
                <button type="button" data-action="discuss" title="在输入框里起草一句话，不发送">${icon('discuss')}聊聊这首</button>
              </div>
            </div>
            <div class="prefs" hidden>
              <label>陪听者昵称<input maxlength="32" autocomplete="off" placeholder="留空跟随当前 AI"></label>
              <fieldset>
                <legend>互动方式</legend>
                <label><input type="radio" name="mode" value="chat">陪聊</label>
                <label><input type="radio" name="mode" value="brief">简洁</label>
                <label><input type="radio" name="mode" value="quiet">安静</label>
              </fieldset>
              <small></small>
              <div class="actions">
                <button type="button" data-action="reset">跟随当前 AI</button>
                <button type="button" data-action="save">完成</button>
              </div>
            </div>
          </section>
        </div>`;
      this.el = selector => root.querySelector(selector);
      this.el('link').href = css;
      this.el('[data-action=listen]').setAttribute('aria-controls', 'card');
      this.el('fieldset').addEventListener('change', () => this.describeMode());
      this.el('.prefs').addEventListener('keydown', event => {
        if (event.key === 'Enter' && event.target.matches('input') && !event.isComposing) {
          event.preventDefault();
          this.savePreferences(false);
        }
      });
      root.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        const action = button.dataset.action;
        if (action === 'listen' || action === 'details') {
          this.trigger = button;
          this.setOpen(this.el('#card').hidden);
        } else if (action === 'close') {
          this.setOpen(false, true);
        } else if (action === 'settings') {
          this.editPreferences(this.el('.prefs').hidden);
        } else if (action === 'save' || action === 'reset') {
          this.savePreferences(action === 'reset');
        } else {
          this.dispatchEvent(new CustomEvent('xiya-action', {
            detail: {action: action === 'play' && this.playing ? 'pause' : action,
                     agentId: this.agentId, trackKey: this.trackKey, mode: this.mode},
            bubbles: true, composed: true
          }));
        }
      });
      this.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !this.el('#card').hidden) {
          event.stopPropagation();
          if (!this.el('.prefs').hidden) {
            this.editPreferences(false);
            this.el('[data-action=settings]').focus();
            return;
          }
          this.setOpen(false, true);
        }
      });
      this.dismiss = event => {
        if (!event.composedPath().includes(this)) this.setOpen(false);
      };
      this.companion = {};
      this.setOpen(false);
    }

    disconnectedCallback() {
      this.setOpen(false);
    }

    setOpen(open, restoreFocus = false) {
      this.el('#card').hidden = !open;
      this.shadowRoot.querySelectorAll('[aria-controls]').forEach(button => {
        button.setAttribute('aria-expanded', String(open));
      });
      if (open) {
        this.ownerDocument.addEventListener('pointerdown', this.dismiss);
        this.ownerDocument.addEventListener('focusin', this.dismiss);
      } else {
        this.editPreferences(false);
        this.ownerDocument.removeEventListener('pointerdown', this.dismiss);
        this.ownerDocument.removeEventListener('focusin', this.dismiss);
        if (restoreFocus) this.trigger?.focus({preventScroll:true});
      }
    }

    // The ID belongs to the host, never derive it from an editable nickname.
    set companion({id = '', name, alias, mode, canDiscuss = false} = {}) {
      this.agentId = id;
      this.agentName = cleanName(name);
      this.alias = cleanName(alias);
      this.mode = ['chat', 'brief', 'quiet'].includes(mode) ? mode : 'chat';
      this.canDiscuss = Boolean(id && canDiscuss);
      this.comment = '';
      this.evidence = '';
      this.editPreferences(false);
      this.renderCompanion();
    }

    get displayName() {
      return this.alias || this.agentName;
    }

    editPreferences(editing) {
      const find = this.el;
      find('.prefs').hidden = !editing;
      find('.body').hidden = editing;
      find('[data-action=settings]').setAttribute('aria-expanded', String(editing));
      if (!editing) return;
      const input = find('.prefs input');
      input.placeholder = this.agentName ? '跟随当前 AI · ' + this.agentName : '留空显示「一起听」';
      input.value = this.alias;
      find('[value=' + this.mode + ']').checked = true;
      this.describeMode();
      input.focus({preventScroll:true});
    }

    describeMode() {
      const hints = {chat: '显示陪听短评，可邀请选歌。', brief: '只看推荐依据，不加聊天。', quiet: '只看歌曲与进度，隐藏互动。'};
      this.el('.prefs small').textContent = hints[this.el(':checked').value];
    }

    savePreferences(reset) {
      this.alias = reset ? '' : cleanName(this.el('.prefs input').value);
      this.mode = reset ? 'chat' : this.el(':checked').value;
      this.editPreferences(false);
      this.renderCompanion();
      this.el('[data-action=settings]').focus({preventScroll:true});
      this.dispatchEvent(new CustomEvent('xiya-preferences', {
        detail: {agentId: this.agentId, alias: this.alias, mode: this.mode},
        bubbles: true, composed: true
      }));
    }

    // Late comments from a previous conversation or song must never replace the current one.
    setComment({agentId, trackKey, text}) {
      if (!agentId || agentId !== this.agentId || !trackKey || trackKey !== this.trackKey) return false;
      this.comment = typeof text === 'string' ? text.trim() : '';
      this.renderCompanion();
      return true;
    }

    renderCompanion() {
      const find = this.el;
      const name = this.displayName;
      const heading = name ? name + ' · 陪听' : '一起听';
      const listen = find('[data-action=listen]');
      listen.title = heading;
      listen.setAttribute('aria-label', heading);
      find('.dock').setAttribute('aria-label', heading);
      find('.scene bdi').textContent = heading;
      find('.scene bdi').title = heading;
      find('[data-action=details]').title = [find('strong').textContent, heading].filter(Boolean).join('  /  ');
      const chat = this.mode === 'chat';
      const quiet = this.mode === 'quiet';
      const line = chat && this.comment ? this.comment : this.evidence;
      find('p').textContent = quiet ? '' : line || '';
      find('p').hidden = quiet || !line;
      find('.body .actions').hidden = quiet;
      find('[data-action=discuss]').hidden = !chat || !this.canDiscuss;
      const pick = find('[data-action=pick]');
      pick.title = chat && name ? '让 ' + name + ' 选一首' : '换首推荐';
      pick.querySelector('span').textContent = pick.title;
    }

    set track({ key, title = '', artist = '', evidence, liked, playing, elapsed = 0, duration = 0 }) {
      const find = this.el;
      if (!key || key !== this.trackKey) this.comment = '';
      this.trackKey = key;
      this.evidence = evidence;
      this.playing = !!playing;
      find('.dock').classList.toggle('playing', this.playing);
      find('.dock').classList.toggle('long', Array.from(title).length > 3 || Array.from(artist).length > 4);
      find('.title').textContent = title;
      find('.artist').textContent = artist;
      find('strong').textContent = title + ' · ' + artist;
      this.renderCompanion();
      const play = find('[data-action=play]');
      play.innerHTML = icon(playing ? 'pause' : 'play');
      play.title = playing ? '暂停' : '播放';
      play.setAttribute('aria-label', play.title);
      const heart = find('[data-action=heart]');
      heart.setAttribute('aria-pressed', String(!!liked));
      heart.title = liked ? '取消喜欢' : '喜欢这首歌';
      this.updateTime(elapsed, duration);
    }

    updateTime(elapsed, duration) {
      const known = duration > 0;
      const ratio = known ? Math.min(1, Math.max(0, elapsed / duration)) : 0;
      this.el('.disc circle').style.strokeDasharray = (100 * ratio) + ' 100';
      this.el('.timeline').hidden = !known;
      this.el('.timeline span').style.width = (100 * ratio) + '%';
      this.el('.row small').textContent = known ? time(elapsed) + ' / ' + time(duration) : '';
    }
  }
  customElements.define('xiya-dock', XiyaDock);
})();
