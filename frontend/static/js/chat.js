/* chat: sessions / streaming / stop & reconnect */
// ═══ 置顶会话（localStorage） ═══
function getPinnedIds() {
    try { return JSON.parse(localStorage.getItem('pinnedSessions') || '[]'); } catch(e) { return []; }
}
function setPinnedIds(ids) {
    localStorage.setItem('pinnedSessions', JSON.stringify(ids.slice(0, 30)));
}
function togglePinSession(sid) {
    const ids = getPinnedIds();
    const i = ids.indexOf(sid);
    if (i >= 0) ids.splice(i, 1); else ids.unshift(sid);
    setPinnedIds(ids);
    loadSessionListDOM(_allSessionsCache);
}

// ═══ 收藏清单（localStorage） ═══
function getFavorites() {
    try { return JSON.parse(localStorage.getItem('travelFavorites') || '[]'); } catch(e) { return []; }
}
function setFavorites(list) {
    localStorage.setItem('travelFavorites', JSON.stringify(list.slice(0, 50)));
}
function favKey(item) {
    return `${item.city || ''}|${item.name || ''}`;
}
function isFavorited(item) {
    const k = favKey(item);
    return getFavorites().some(f => favKey(f) === k);
}
function toggleFavorite(item) {
    const list = getFavorites();
    const k = favKey(item);
    const idx = list.findIndex(f => favKey(f) === k);
    if (idx >= 0) list.splice(idx, 1);
    else list.unshift({
        name: item.name, city: item.city || '', category: item.category || '',
        address: item.address || '', rating: item.rating || '',
        location: item.location || '', savedAt: new Date().toISOString()
    });
    setFavorites(list);
    renderFavoritesSection();
    return idx < 0;
}
function removeFavorite(name, city) {
    setFavorites(getFavorites().filter(f => !(f.name === name && (f.city || '') === (city || ''))));
    renderFavoritesSection();
}
function renderFavoritesSection() {
    const list = getFavorites();
    let box = document.getElementById('favListBox');
    if (!box) {
        // 插在 map 之后、empty/content 之前
        const dash = document.getElementById('dashboard');
        const map = document.getElementById('mapContainer');
        box = document.createElement('div');
        box.id = 'favListBox';
        if (map && map.nextSibling) dash.insertBefore(box, map.nextSibling);
        else dash.appendChild(box);
    }
    if (!list.length) {
        box.innerHTML = '';
        box.style.display = 'none';
        return;
    }
    box.style.display = 'block';
    let html = `<div class="section-title">⭐ 我的清单 <span style="font-weight:400;font-size:0.72rem;color:var(--text-muted);">(${list.length})</span></div>`;
    for (const f of list.slice(0, 12)) {
        const meta = [f.city, f.category, f.rating ? `⭐${f.rating}` : ''].filter(Boolean).join(' · ');
        html += `<div class="fav-list-card">
            <div class="fav-info">
                <div class="fav-name">${f.name}</div>
                <div class="fav-meta">${meta}${f.address ? ' · ' + String(f.address).slice(0, 24) : ''}</div>
            </div>
            <button class="fav-remove" title="取消收藏" data-name="${String(f.name).replace(/"/g,'&quot;')}" data-city="${String(f.city||'').replace(/"/g,'&quot;')}">✕</button>
        </div>`;
    }
    box.innerHTML = html;
    box.querySelectorAll('.fav-remove').forEach(btn => {
        btn.addEventListener('click', () => removeFavorite(btn.dataset.name, btn.dataset.city));
    });
}

// ═══ Session Management ═══
function _buildSessionItem(s) {
    const sid = s.id;
    const pinned = getPinnedIds().includes(sid);
    const item = document.createElement('div');
    item.className = 'session-item' + (sid === currentSessionId ? ' active' : '') + (pinned ? ' pinned' : '');
    item.dataset.id = sid;
    item.innerHTML = `
        <button class="pin-btn" title="${pinned ? '取消置顶' : '置顶'}">${pinned ? '📌' : '📍'}</button>
        <span class="session-title">${_escHtml(s.title || '新对话')}</span>
        <span class="session-meta"><span class="session-count">${s.msg_count || 0}</span><button class="session-delete" title="删除">✕</button></span>`;
    item.addEventListener('click', (e) => {
        if (e.target.closest('.session-delete') || e.target.closest('.pin-btn')) return;
        switchSession(sid);
    });
    item.querySelector('.pin-btn').addEventListener('click', (e) => {
        e.stopPropagation();
        togglePinSession(sid);
    });
    item.querySelector('.session-delete').addEventListener('click', (e) => {
        e.stopPropagation();
        deleteSession(sid);
    });
    item.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        renameSessionPrompt(sid, s.title);
    });
    return item;
}

function loadSessionListDOM(sessions) {
    _allSessionsCache = sessions || [];
    sessionList.innerHTML = '';
    const q = (_sessionSearchQuery || '').trim().toLowerCase();
    let filtered = _allSessionsCache;
    if (q) {
        filtered = filtered.filter(s => (s.title || '').toLowerCase().includes(q));
    }
    const pinnedSet = new Set(getPinnedIds());
    const pinned = filtered.filter(s => pinnedSet.has(s.id));
    const rest = filtered.filter(s => !pinnedSet.has(s.id));

    if (pinned.length) {
        const lab = document.createElement('div');
        lab.className = 'session-date pinned-label';
        lab.textContent = '置顶';
        sessionList.appendChild(lab);
        pinned.forEach(s => sessionList.appendChild(_buildSessionItem(s)));
    }

    const groups = new Map();
    for (const s of rest) {
        const dateStr = s.updated ? s.updated.slice(0, 10) : '未知日期';
        if (!groups.has(dateStr)) groups.set(dateStr, []);
        groups.get(dateStr).push(s);
    }
    for (const [dateStr, items] of groups) {
        if (items.length === 0) continue;
        const dateDiv = document.createElement('div');
        dateDiv.className = 'session-date';
        dateDiv.textContent = dateStr;
        sessionList.appendChild(dateDiv);
        items.forEach(s => sessionList.appendChild(_buildSessionItem(s)));
    }
    if (!filtered.length) {
        const empty = document.createElement('div');
        empty.className = 'session-date';
        empty.textContent = q ? '无匹配会话' : '暂无会话';
        sessionList.appendChild(empty);
    }
}

async function loadSessionList() {
    try {
        const res = await apiFetch('/api/sessions');
        const data = await res.json();
        loadSessionListDOM(data.sessions || []);
    } catch(e) { console.warn('加载会话列表失败:', e); }
}

async function createNewSession() {
    try {
        // 定位是全局记忆，新会话不应清除
        resetDashboard();
        const res = await apiFetch('/api/sessions/new', { method: 'POST' });
        const data = await res.json();
        currentSessionId = data.session_id;
        chatMessages.innerHTML = '';
        chatMessages.appendChild(thinkingIndicator);
        addWelcomeMessage();
        sessionList.querySelectorAll('.active').forEach(el => el.classList.remove('active'));
        const item = _buildSessionItem({ id: data.session_id, title: '新对话', msg_count: 0 });
        item.classList.add('active');
        sessionList.prepend(item);
    } catch(e) { console.warn('创建会话失败:', e); }
}

function resetDashboard() {
    // 只清空 POI / 路线覆盖物，不清除定位标记和坐标
    if (amap) {
        clearMapOverlays();
        markers.forEach(m => amap.remove(m));
        markers = [];
        if (savedLocationPos) {
            addCurrentLocationMarker(savedLocationPos);
        }
    }
    document.getElementById('mapContainer').style.display = 'none';
    emptyState.style.display = 'flex';
    dashboardContent.style.display = 'none';
    stopHeroWeatherFx();
    dashboardContent.innerHTML = '';
}

let _switchingSession = false;  // 防止并发切换

// 带超时的 fetch
function fetchWithTimeout(url, options = {}, timeout = 8000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    return apiFetch(url, { ...options, signal: controller.signal }).finally(() => clearTimeout(timer));
}

async function switchSession(sessionId) {
    if (sessionId === currentSessionId) return;
    if (_switchingSession) return;
    // 如果正在发送消息，先中止
    if (isProcessing && currentAbortController) {
        currentAbortController.abort();
        await new Promise(r => setTimeout(r, 200));
    }
    _switchingSession = true;
    try {
        resetDashboard();
        currentSessionId = sessionId;
        document.querySelectorAll('.session-item').forEach(el => {
            el.classList.toggle('active', el.dataset.id === sessionId);
        });
        const res = await fetchWithTimeout(`/api/sessions/${sessionId}`);
        const data = await res.json();
        if (data.error) return;
        const session = data.session;
        chatMessages.innerHTML = '';
        chatMessages.appendChild(thinkingIndicator);
        const msgs = session.messages || [];
        if (msgs.length === 0) {
            addWelcomeMessage();
            emptyState.style.display = 'flex';
            dashboardContent.style.display = 'none';
            stopHeroWeatherFx();
            dashboardContent.innerHTML = '';
        } else {
            const frag = document.createDocumentFragment();
            for (const m of msgs) {
                if (m.role === 'user') {
                    frag.appendChild(createMessageEl('user', m.content));
                    continue;
                }
                if (m.role === 'assistant') {
                    // 工具组放在回复前，与流式顺序一致
                    if (m.tool_calls && m.tool_calls.length) {
                        const group = createToolsGroupEl(_toolsDefaultOpen());
                        for (const tc of m.tool_calls) {
                            appendToolToGroup(group, tc.name, tc.emoji);
                        }
                        frag.appendChild(group);
                    }
                    if ((m.content || '').trim()) {
                        const el = createMessageEl('assistant', m.content);
                        attachFollowUps(el, { tools: m.tool_calls || [], reply: m.content });
                        frag.appendChild(el);
                    }
                }
            }
            chatMessages.insertBefore(frag, thinkingIndicator);
            // 从所有消息中收集所有 tool_calls，用于仪表盘渲染
            const allToolCalls = [];
            for (const m of msgs) {
                if (m.tool_calls && m.tool_calls.length > 0) {
                    allToolCalls.push(...m.tool_calls);
                }
            }
            if (allToolCalls.length > 0) {
                try {
                    emptyState.style.display = 'none';
                    dashboardContent.style.display = 'block';
                    updateDashboard(allToolCalls);
                } catch(e) {
                    console.warn('仪表盘渲染失败:', e);
                    emptyState.style.display = 'flex';
                    dashboardContent.style.display = 'none';
                }
            } else {
                emptyState.style.display = 'flex';
                dashboardContent.style.display = 'none';
                stopHeroWeatherFx();
                dashboardContent.innerHTML = '';
            }
        }
        _chatPinnedToBottom = true;
        scrollChatToBottom(true);
    } catch(e) { console.warn('切换会话失败:', e); }
    finally { _switchingSession = false; }
}

async function deleteSession(sessionId) {
    if (!confirm('确定删除这个会话？')) return;
    // 立即从 DOM 移除
    const el = sessionList.querySelector(`[data-id="${sessionId}"]`);
    if (el) el.remove();
    if (sessionId === currentSessionId) {
        currentSessionId = null;
        await createNewSession();
    }
    apiFetch(`/api/sessions/${sessionId}`, { method: 'DELETE' }).catch(()=>{});
}

async function renameSessionPrompt(sessionId, currentTitle) {
    const newTitle = prompt('重命名会话：', currentTitle);
    if (!newTitle || newTitle === currentTitle) return;
    // 直接更新 DOM
    const el = sessionList.querySelector(`[data-id="${sessionId}"] .session-title`);
    if (el) el.textContent = newTitle;
    apiFetch(`/api/sessions/${sessionId}/rename`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: newTitle })
    }).catch(()=>{});
}

function addWelcomeMessage() {
    const div = document.createElement('div');
    div.className = 'welcome-screen';
    div.innerHTML = `
        <div class="welcome-icon">🗺️</div>
        <div class="welcome-title">你好，我是 <strong>小九</strong></div>
        <div class="welcome-sub">你的智能出行规划助手</div>
        <div class="welcome-hints">
            <span>🌤️ 实时天气</span>
            <span>🏔️ 景点搜索</span>
            <span>🍜 美食推荐</span>
            <span>🚗 路线规划</span>
            <span>👔 穿衣建议</span>
            <span>📅 多日行程</span>
        </div>`;
    chatMessages.appendChild(div);
}

// ═══ Add message to chat ═══
function sanitizeAssistantContent(text) {
    // 兼容旧会话：去掉误写入气泡的工具缓存注记 / 原始 JSON
    let t = String(text || '');
    const markers = ['【本轮已查工具数据', '【内部】上轮已查工具', '勿重复调用相同工具'];
    let cut = t.length;
    for (const m of markers) {
        const i = t.indexOf(m);
        if (i >= 0) cut = Math.min(cut, i);
    }
    for (const m of ['\n- search_places:', '\n- get_travel_route:', '\n- get_weather:', '\n- get_forecast:']) {
        const i = t.indexOf(m);
        if (i >= 0) cut = Math.min(cut, i);
    }
    return t.slice(0, cut).trim();
}

function createMessageEl(role, content, extra) {
    const div = document.createElement('div');
    div.className = `message ${role}`;
    let label = role === 'user' ? '你' : role === 'assistant' ? '小九' : '工具调用';
    const safeContent = role === 'assistant' ? sanitizeAssistantContent(content) : content;
    let bubbleContent = role === 'tool' && extra
        ? `<div class="tool-card"><span class="tool-dot"></span>${extra.emoji || ''} ${extra.name}</div>`
        : md(safeContent);
    const copyBtn = (role === 'user' || role === 'assistant')
        ? `<button class="msg-copy" onclick="copyMsg(this)" title="复制">📋</button>` : '';
    div.innerHTML = `<div class="msg-label">${label}</div><div class="msg-bubble">${copyBtn}${bubbleContent}</div>`;
    return div;
}

function _toolsDefaultOpen() {
    return localStorage.getItem('toolsExpanded') === '1';
}

function createToolsGroupEl(open) {
    const div = document.createElement('div');
    div.className = 'message tools-group' + (open ? ' open' : '');
    div.innerHTML = `
        <button type="button" class="tools-toggle" title="展开/折叠工具调用">
            <span class="tools-chevron">▸</span>
            <span class="tools-summary">调用了 0 个工具</span>
        </button>
        <div class="tools-body"></div>`;
    div.querySelector('.tools-toggle').addEventListener('click', () => {
        const next = !div.classList.contains('open');
        div.classList.toggle('open', next);
        localStorage.setItem('toolsExpanded', next ? '1' : '0');
    });
    return div;
}

function _updateToolsSummary(group) {
    const n = group.querySelectorAll('.tool-card').length;
    const el = group.querySelector('.tools-summary');
    if (el) el.textContent = n === 1 ? '调用了 1 个工具' : `调用了 ${n} 个工具`;
}

function appendToolToGroup(group, name, emoji) {
    const card = document.createElement('span');
    card.className = 'tool-card';
    card.innerHTML = `<span class="tool-dot"></span>${_escHtml(emoji || '')} ${_escHtml(name || '')}`;
    group.querySelector('.tools-body').appendChild(card);
    _updateToolsSummary(group);
}

/** 流式过程中追加工具：连续工具合并到同一折叠组，流式时临时展开 */
function addToolCall(name, emoji) {
    const prev = thinkingIndicator.previousElementSibling;
    let group;
    if (prev && prev.classList.contains('tools-group')) {
        group = prev;
    } else {
        group = createToolsGroupEl(true); // 流式中展开以便看到进度
        chatMessages.insertBefore(group, thinkingIndicator);
    }
    appendToolToGroup(group, name, emoji);
    scrollChatToBottom();
}

/** 一轮结束后按用户偏好折叠工具组 */
function collapseToolsGroups() {
    if (_toolsDefaultOpen()) return;
    chatMessages.querySelectorAll('.tools-group.open').forEach(g => g.classList.remove('open'));
}

function addMessage(role, content, extra) {
    if (role === 'tool' && extra) {
        addToolCall(extra.name, extra.emoji);
        return;
    }
    const div = createMessageEl(role, content, extra);
    chatMessages.insertBefore(div, thinkingIndicator);
    scrollChatToBottom();
    return div;
}

/** 助手回复下方的一键追问 */
function attachFollowUps(msgEl, ctx = {}) {
    if (!msgEl || msgEl.querySelector('.msg-actions')) return;
    const tools = (ctx.tools || []).map(t => t.name || t);
    const reply = ctx.reply || '';
    const actions = [];
    const hasPlaces = tools.includes('search_places') || /景点|美食|酒店|民宿/.test(reply);
    const hasWeather = tools.some(n => ['get_weather','get_forecast','get_air_quality'].includes(n)) || /天气|气温/.test(reply);
    const hasRoute = tools.includes('get_travel_route');

    if (hasPlaces) {
        actions.push({ label: '🏨 查周边酒店', text: '附近有什么不错的酒店或民宿？' });
        actions.push({ label: '🍜 推荐美食', text: '顺便推荐几家当地特色美食' });
    }
    if (hasWeather) {
        actions.push({ label: '👔 穿什么', text: '根据这个天气，出门穿什么比较合适？' });
        actions.push({ label: '📅 未来三天', text: '再看看未来三天的天气预报' });
    }
    if (hasRoute) {
        actions.push({ label: '🚌 换公交', text: '改成公共交通怎么走？' });
    }
    if (!actions.length) {
        actions.push({ label: '🗺️ 做个两日游', text: '帮我规划一个两日游行程' });
        actions.push({ label: '🌤️ 查当地天气', text: '当地现在天气怎么样？' });
    }
    actions.push({ label: '💾 记一下', text: '帮我把刚才说的偏好记到记忆里' });
    actions.push({ label: '📥 导出这份', action: 'export' });

    const bar = document.createElement('div');
    bar.className = 'msg-actions';
    for (const a of actions.slice(0, 5)) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'msg-action-chip';
        btn.textContent = a.label;
        btn.addEventListener('click', () => {
            if (a.action === 'export') {
                exportGuide('md');
            } else {
                sendMessage(a.text);
            }
        });
        bar.appendChild(btn);
    }
    msgEl.appendChild(bar);
}

/** 失败消息 + 重试 */
function addErrorWithRetry(message, retryText) {
    const div = document.createElement('div');
    div.className = 'message assistant';
    div.innerHTML = `<div class="msg-label">小九</div><div class="msg-bubble">${md('⚠️ ' + message)}</div>`;
    const bar = document.createElement('div');
    bar.className = 'msg-actions';
    if (retryText) {
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'msg-action-chip retry';
        retry.textContent = '🔄 重试上一问';
        retry.addEventListener('click', () => sendMessage(retryText));
        bar.appendChild(retry);
    }
    const refresh = document.createElement('button');
    refresh.type = 'button';
    refresh.className = 'msg-action-chip';
    refresh.textContent = '🔃 刷新会话';
    refresh.addEventListener('click', async () => {
        if (currentSessionId) {
            const sid = currentSessionId;
            currentSessionId = null; // 允许强制重载
            await switchSession(sid);
        } else {
            location.reload();
        }
    });
    bar.appendChild(refresh);
    div.appendChild(bar);
    chatMessages.insertBefore(div, thinkingIndicator);
    scrollChatToBottom();
}

// ═══ Copy message ═══
function copyMsg(btn) {
    const bubble = btn.closest('.msg-bubble');
    const text = bubble.innerText.replace(/^📋\s*/, '').trim();
    // 兼容 HTTP 环境（clipboard API 需要 HTTPS）
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(() => {
            btn.textContent = '✅';
            btn.classList.add('copied');
            setTimeout(() => { btn.textContent = '📋'; btn.classList.remove('copied'); }, 1500);
        }).catch(() => fallbackCopy(text, btn));
    } else {
        fallbackCopy(text, btn);
    }
}
function fallbackCopy(text, btn) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;left:-9999px';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); btn.textContent = '✅'; }
    catch(e) { btn.textContent = '❌'; }
    document.body.removeChild(ta);
    btn.classList.add('copied');
    setTimeout(() => { btn.textContent = '📋'; btn.classList.remove('copied'); }, 1500);
}

// ═══ Send message (SSE 流式) ═══

function isTripPlanQuery(text) {
    const t = String(text || '');
    return /规划|攻略|行程|路线|安排|旅游|旅行|自由行|度假|怎么去|怎么走|日游|周末游/.test(t)
        || /[一二三四五六七八九十两\d]+\s*[日天]/.test(t);
}

/** 行程规划前尽量拿到实时定位，超时则用缓存/预取 */
function resolveUserLocationForChat(text, timeoutMs = 4500) {
    if (!isTripPlanQuery(text)) return Promise.resolve(null);
    if (_lastRealtimeAddr || _lastRealtimePos) {
        const loc = {
            address: _lastRealtimeAddr || '',
            location: _lastRealtimePos ? `${_lastRealtimePos[0]},${_lastRealtimePos[1]}` : ''
        };
        if (loc.address || loc.location) return Promise.resolve(loc);
    }
    if (!navigator.geolocation) return Promise.resolve(null);

    prefetchRealtimeLocation();
    return new Promise(resolve => {
        let done = false;
        const finish = (val) => { if (!done) { done = true; resolve(val); } };
        const timer = setTimeout(() => {
            if (_lastRealtimeAddr || _lastRealtimePos) {
                finish({
                    address: _lastRealtimeAddr || '',
                    location: _lastRealtimePos ? `${_lastRealtimePos[0]},${_lastRealtimePos[1]}` : ''
                });
            } else {
                finish(null);
            }
        }, timeoutMs);

        navigator.geolocation.getCurrentPosition(
            pos => {
                const posArr = [pos.coords.longitude, pos.coords.latitude];
                _lastRealtimePos = posArr;
                amapRegeo(posArr[0], posArr[1])
                    .then(data => {
                        const addr = (data.status === '1' && data.regeocode)
                            ? (data.regeocode.formatted_address || '') : '';
                        if (addr) {
                            _lastRealtimeAddr = addr;
                            apiFetch('/api/save-location', {
                                method: 'POST',
                                headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({ address: addr })
                            }).catch(()=>{});
                        }
                        clearTimeout(timer);
                        finish({ address: addr || _lastRealtimeAddr || '', location: `${posArr[0]},${posArr[1]}` });
                    })
                    .catch(() => {
                        clearTimeout(timer);
                        finish({ address: _lastRealtimeAddr || '', location: `${posArr[0]},${posArr[1]}` });
                    });
            },
            () => { clearTimeout(timer); finish(null); },
            { timeout: timeoutMs, enableHighAccuracy: true, maximumAge: 60000 }
        );
    });
}

/** 断线/停止后轮询会话，直到后台写完助手回复再补全渲染 */
async function recoverSessionReply(sessionId, userText, startedIso, ui) {
    if (!sessionId) return false;
    const hint = (msg) => {
        if (!ui.assistantBubble) return;
        let el = ui.assistantDiv && ui.assistantDiv.querySelector('.stream-recover-hint');
        if (!el) {
            el = document.createElement('em');
            el.className = 'stream-recover-hint';
            el.style.cssText = 'display:block;margin-top:8px;color:var(--text-muted);font-size:0.8rem;';
            ui.assistantBubble.parentElement.appendChild(el);
        }
        el.textContent = msg;
    };
    hint('连接已中断，正在等待后台完成并自动补全…');
    const maxAttempts = 90; // ~3 分钟
    for (let i = 0; i < maxAttempts; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        try {
            const res = await apiFetch(`/api/sessions/${sessionId}`);
            if (!res.ok) continue;
            const data = await res.json();
            const msgs = (data.session && data.session.messages) || [];
            // 找到本轮用户消息之后的助手回复
            let userIdx = -1;
            for (let j = msgs.length - 1; j >= 0; j--) {
                const m = msgs[j];
                if (m.role === 'user' && (m.content || '') === userText) {
                    if (!startedIso || !m.time || m.time >= startedIso.slice(0, 19)) {
                        userIdx = j;
                        break;
                    }
                }
            }
            if (userIdx < 0) continue;
            const assistant = msgs.slice(userIdx + 1).find((m) => m.role === 'assistant');
            if (!assistant || !(assistant.content || '').trim()) continue;
            // 用户已切走会话则不再改当前气泡
            if (currentSessionId && currentSessionId !== sessionId) return false;

            const content = sanitizeAssistantContent(assistant.content || '');
            if (!ui.assistantDiv) {
                ui.assistantDiv = document.createElement('div');
                ui.assistantDiv.className = 'message assistant';
                ui.assistantDiv.innerHTML = `
                    <div class="msg-label">小九</div>
                    <div class="msg-bubble">
                        <button class="msg-copy" onclick="copyMsg(this)" title="复制">📋</button>
                        <span class="stream-text"></span>
                    </div>`;
                chatMessages.insertBefore(ui.assistantDiv, thinkingIndicator);
                ui.assistantBubble = ui.assistantDiv.querySelector('.stream-text');
            }
            ui.assistantBubble.innerHTML = md(content);
            const hintEl = ui.assistantDiv.querySelector('.stream-recover-hint');
            if (hintEl) hintEl.remove();
            const tools = assistant.tool_calls || [];
            if (tools.length) {
                updateDashboard(tools);
                checkAndTriggerLocation(tools);
            }
            collapseToolsGroups();
            attachFollowUps(ui.assistantDiv, {
                tools,
                reply: content,
                userQuery: userText,
            });
            if (data.session.title) {
                const el = sessionList.querySelector(`[data-id="${sessionId}"] .session-title`);
                if (el) el.textContent = data.session.title;
            }
            loadSessionList();
            return true;
        } catch (_) { /* 继续轮询 */ }
    }
    hint('后台回复仍未完成，请稍后在会话列表中打开本对话查看。');
    return false;
}

async function sendMessage(text) {
    if (isProcessing) return;
    text = text || chatInput.value.trim();
    if (!text) return;

    lastUserQuery = text;
    chatInput.value = '';
    btnSend.classList.remove('ready');
    isProcessing = true;
    btnSend.style.display = 'none';
    if (btnStop) btnStop.style.display = 'grid';
    currentAbortController = new AbortController();
    let userStopped = false;
    let streamDone = false;
    let gotFatalError = false;
    const startedIso = new Date().toISOString();

    // 问当前位置/附近/行程规划：申请实时定位
    if (/我在哪|我的位置|现在在哪|定位|附近有什么|附近的/.test(text) || isTripPlanQuery(text)) {
        prefetchRealtimeLocation();
    }

    // 移除欢迎页
    const welcome = chatMessages.querySelector('.welcome-screen');
    if (welcome) welcome.remove();

    addMessage('user', text);
    thinkingIndicator.classList.add('active');
    if (isTripPlanQuery(text)) {
        const label = thinkingIndicator.querySelector('.thinking-label');
        if (label) label.textContent = '正在获取定位并规划路线......请稍候';
    }
    _chatPinnedToBottom = true;
    scrollChatToBottom(true);

    // 创建助手消息气泡，逐字填充
    let assistantDiv = null;
    let assistantBubble = null;
    let fullReply = '';

    // token 渲染节流：高频 token 合并到每 50ms 一次 DOM 写入
    let tokenRenderTimer = null;
    function scheduleTokenRender() {
        if (tokenRenderTimer) return;
        tokenRenderTimer = setTimeout(() => {
            tokenRenderTimer = null;
            if (assistantBubble) {
                assistantBubble.textContent = fullReply;
                scrollChatToBottom();
            }
        }, 50);
    }
    function flushTokenRender() {
        if (tokenRenderTimer) { clearTimeout(tokenRenderTimer); tokenRenderTimer = null; }
        if (assistantBubble) assistantBubble.textContent = fullReply;
    }

    const stopHandler = () => { userStopped = true; };
    if (btnStop) btnStop.addEventListener('click', stopHandler, { once: true });

    try {
        const user_location = await resolveUserLocationForChat(text);
        const payload = { message: text, session_id: currentSessionId };
        if (user_location && (user_location.address || user_location.location)) {
            payload.user_location = user_location;
        }
        const res = await apiFetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
            signal: currentAbortController.signal
        });

        if (!res.ok) {
            let errMsg = `请求失败 (${res.status})`;
            try { const d = await res.json(); if (d && d.error) errMsg = d.error; } catch(e) {}
            thinkingIndicator.classList.remove('active');
            addErrorWithRetry(errMsg, lastUserQuery);
            gotFatalError = true;
            return;
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
            const readPromise = reader.read();
            let readTimer;
            const timeoutPromise = new Promise((_, reject) =>
                readTimer = setTimeout(() => reject(new Error('等待响应超时')), 300000));
            const { done, value } = await Promise.race([readPromise, timeoutPromise]);
            clearTimeout(readTimer);
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();

            for (const line of lines) {
                if (!line.startsWith('data: ')) continue;
                let event;
                try { event = JSON.parse(line.slice(6)); } catch(e) { continue; }

                if (event.type === 'tool') {
                    thinkingIndicator.classList.remove('active');
                    addToolCall(event.name, event.emoji);

                } else if (event.type === 'token') {
                    thinkingIndicator.classList.remove('active');
                    if (!assistantDiv) {
                        assistantDiv = document.createElement('div');
                        assistantDiv.className = 'message assistant';
                        assistantDiv.innerHTML = `
                            <div class="msg-label">小九</div>
                            <div class="msg-bubble">
                                <button class="msg-copy" onclick="copyMsg(this)" title="复制">📋</button>
                                <span class="stream-text"></span>
                            </div>`;
                        chatMessages.insertBefore(assistantDiv, thinkingIndicator);
                        assistantBubble = assistantDiv.querySelector('.stream-text');
                    }
                    fullReply += event.content;
                    if (fullReply.includes('【本轮已查工具数据') || fullReply.includes('【内部】上轮已查工具')) {
                        fullReply = sanitizeAssistantContent(fullReply);
                    }
                    scheduleTokenRender();

                } else if (event.type === 'done') {
                    streamDone = true;
                    thinkingIndicator.classList.remove('active');
                    flushTokenRender();
                    fullReply = sanitizeAssistantContent(fullReply);
                    if (assistantBubble) {
                        assistantBubble.innerHTML = md(fullReply);
                    }
                    if (event.session_id) currentSessionId = event.session_id;
                    if (event.tool_calls && event.tool_calls.length > 0) {
                        updateDashboard(event.tool_calls);
                        checkAndTriggerLocation(event.tool_calls);
                    }
                    collapseToolsGroups();
                    if (assistantDiv) {
                        attachFollowUps(assistantDiv, {
                            tools: event.tool_calls || [],
                            reply: fullReply,
                            userQuery: text
                        });
                    }
                    if (event.title) {
                        const el = sessionList.querySelector(`[data-id="${event.session_id}"] .session-title`);
                        if (el && el.textContent === '新对话') el.textContent = event.title;
                    }
                    loadSessionList();

                } else if (event.type === 'error') {
                    gotFatalError = true;
                    thinkingIndicator.classList.remove('active');
                    flushTokenRender();
                    addErrorWithRetry(event.message || '未知错误', lastUserQuery);
                }
            }
        }
        // 流正常结束但没收到 done：当作断线，走恢复
        if (!streamDone && !gotFatalError && !userStopped) {
            throw new Error('连接中断');
        }
    } catch (err) {
        thinkingIndicator.classList.remove('active');
        flushTokenRender();
        const aborted = err.name === 'AbortError' || userStopped;
        if (aborted) {
            if (assistantBubble) {
                assistantBubble.innerHTML = (fullReply ? md(fullReply) : '') +
                    '<br><em style="color:var(--text-muted);font-size:0.8rem;">（已停止生成）</em>';
            }
        } else if (!streamDone) {
            if (currentAbortController) {
                try { currentAbortController.abort(); } catch (_) {}
            }
            if (assistantBubble) {
                assistantBubble.innerHTML = md(fullReply) +
                    `<br><em style="color:var(--text-muted);font-size:0.8rem;">⚠️ ${_escHtml(err.message || '连接中断')}</em>`;
            } else if (!fullReply) {
                // 尚无内容也尝试恢复
            }
        }
    } finally {
        isProcessing = false;
        btnSend.style.display = 'grid';
        if (btnStop) btnStop.style.display = 'none';
        currentAbortController = null;
        chatInput.focus();
    }

    // 停止或断线：保留已流式内容，自动轮询会话补全
    if (!streamDone && !gotFatalError) {
        const ui = { assistantDiv, assistantBubble };
        await recoverSessionReply(currentSessionId, text, startedIso, ui);
    }
}

function summarizeToolResult(tc) {
    const r = tc.result;
    if (r.error) return `错误: ${r.error}`;
    if (tc.name === 'get_weather') {
        return `${r.city} · ${r.weather} · ${r.temperature} · 体感${r.feels_like}`;
    }
    if (tc.name === 'get_forecast') {
        return `${r.city} 未来${r.forecast?.length || 0}天预报已获取`;
    }
    if (tc.name === 'get_air_quality') {
        return `${r.city} · AQI ${r.aqi} · ${r.category} · PM2.5: ${r.pm2_5}`;
    }
    if (tc.name === 'suggest_clothing') {
        if (r.plan) return `👗 ${r.city} ${r.days || 0}天穿衣规划已生成`;
        return `穿衣建议: ${r.recommended_clothes?.join('、')}`;
    }
    if (tc.name === 'get_life_index') {
        return `${r.city} 生活指数已获取`;
    }
    if (tc.name === 'get_weather_warning') {
        if (r.results) {
            return r.has_any_warning ? `🚨 ${r.checked_cities?.length || 0}城市中有预警` : `✅ ${r.checked_cities?.length || 0}城市均无预警`;
        }
        return r.has_warning ? `⚠️ ${r.city} 有${(r.warnings||[]).length}条预警` : `${r.city} 暂无预警`;
    }
    if (tc.name === 'save_memory_fact') {
        return `💾 已记忆: ${r.content || ''}`;
    }
    if (tc.name === 'search_memory_facts') {
        return `🔍 检索到 ${r.count || 0} 条相关记忆`;
    }
    if (tc.name === 'search_places') {
        const emoji = { '景点': '🏔️', '美食': '🍜', '住宿': '🏨' }[r.category] || '📍';
        return `${emoji} ${r.city} 搜索到 ${r.count || 0} 个${r.category || '地点'}`;
    }
    if (tc.name === 'get_travel_route') {
        return `🚗 ${r.origin} → ${r.destination} ${r.distance || ''} ${r.duration || ''}`;
    }
    return JSON.stringify(r).substring(0, 100);
}

