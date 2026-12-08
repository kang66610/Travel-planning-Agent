/* app: event listeners / boot */
// ═══ Event Listeners ═══
document.body.classList.add('mobile-tab-chat');

btnSend.addEventListener('click', () => sendMessage());

chatInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
    }
});

chatInput.addEventListener('input', () => {
    btnSend.classList.toggle('ready', chatInput.value.trim().length > 0 && !btnSend.disabled);
});

btnClear.addEventListener('click', async () => {
    if (!confirm('确定清空当前对话？此操作会删除本会话的全部消息，且不可恢复。')) return;
    resetDashboard();
    if (currentSessionId) {
        await apiFetch(`/api/sessions/${currentSessionId}`, { method: 'DELETE' }).catch(()=>{});
    }
    const res = await apiFetch('/api/sessions/new', { method: 'POST' });
    const data = await res.json();
    currentSessionId = data.session_id;
    chatMessages.innerHTML = '';
    chatMessages.appendChild(thinkingIndicator);
    addWelcomeMessage();
    loadSessionList();
    const item = _buildSessionItem({ id: data.session_id, title: '新对话', msg_count: 0 });
    item.classList.add('active');
    sessionList.prepend(item);
});

// Quick chips
document.querySelectorAll('.quick-chip').forEach(chip => {
    chip.addEventListener('click', () => {
        const city = chip.dataset.city;
        if (city) sendMessage(`${city}今天天气怎么样？`);
    });
});

// New chat button
// Stop generation
document.getElementById('btnStop').addEventListener('click', () => {
    if (currentAbortController) {
        currentAbortController.abort();
    }
});

btnNewChat.addEventListener('click', () => createNewSession());

// Theme toggle
const themeToggle = document.getElementById('themeToggle');
const savedTheme = localStorage.getItem('theme') || 'dark';
document.documentElement.setAttribute('data-theme', savedTheme);
themeToggle.textContent = savedTheme === 'dark' ? '🌙' : '☀️';
themeToggle.addEventListener('click', () => {
    const current = document.documentElement.getAttribute('data-theme');
    const next = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('theme', next);
    themeToggle.textContent = next === 'dark' ? '🌙' : '☀️';
    if (amap) {
        try { amap.setMapStyle(_mapThemeStyle()); } catch (e) {}
        _forceMapResize();
    }
});

// 会话搜索
const sessionSearch = document.getElementById('sessionSearch');
if (sessionSearch) {
    sessionSearch.addEventListener('input', () => {
        _sessionSearchQuery = sessionSearch.value || '';
        loadSessionListDOM(_allSessionsCache);
    });
}

// 导出菜单
const exportMenu = document.getElementById('exportMenu');
const btnExportToggle = document.getElementById('btnExportToggle');
if (btnExportToggle && exportMenu) {
    btnExportToggle.addEventListener('click', (e) => {
        e.stopPropagation();
        exportMenu.classList.toggle('open');
    });
    exportMenu.querySelectorAll('[data-export]').forEach(btn => {
        btn.addEventListener('click', () => {
            exportMenu.classList.remove('open');
            exportGuide(btn.dataset.export);
        });
    });
    document.addEventListener('click', () => exportMenu.classList.remove('open'));
}

// 天机记忆弹层
const memoryModal = document.getElementById('memoryModal');
async function openMemoryModal() {
    if (!memoryModal) return;
    try {
        const [profRes, factsRes] = await Promise.all([
            apiFetch('/api/memory/profile'),
            apiFetch('/api/memory/facts')
        ]);
        const profile = await profRes.json();
        const factsData = await factsRes.json();
        document.getElementById('memName').value = profile.name || '';
        document.getElementById('memHome').value = profile.home_city || '';
        document.getElementById('memClothing').value = profile.clothing_preference || 'normal';
        document.getElementById('memNotes').value = profile.personality_notes || '';
        const list = document.getElementById('memFactsList');
        const facts = factsData.facts || [];
        if (!facts.length) {
            list.innerHTML = '<div style="color:var(--text-muted);font-size:0.75rem;">暂无记忆事实</div>';
        } else {
            const catNames = {personal:'个人信息', preference:'偏好', plan:'计划', travel:'旅行', health:'健康', work:'工作', general:'其他'};
            list.innerHTML = facts.slice().reverse().slice(0, 40).map(f => `
                <div class="mem-fact" data-id="${_escHtml(f.id)}">
                    <div class="fact-body">
                        <div class="fact-cat">${_escHtml(catNames[f.category] || f.category || '其他')} · ${_escHtml((f.created||'').slice(0,10))}</div>
                        <div>${_escHtml(f.content)}</div>
                    </div>
                    <button type="button" class="mem-fact-delete" title="删除" aria-label="删除这条记忆" data-del="${_escHtml(f.id)}">×</button>
                </div>`).join('');
            list.querySelectorAll('[data-del]').forEach(btn => {
                btn.addEventListener('click', async () => {
                    if (!confirm('删除这条记忆？')) return;
                    const res = await apiFetch(`/api/memory/facts/${btn.dataset.del}`, { method: 'DELETE' });
                    if (res.ok) btn.closest('.mem-fact').remove();
                    else alert('删除失败');
                });
            });
        }
        memoryModal.classList.add('open');
    } catch (e) {
        alert('加载记忆失败');
    }
}
document.getElementById('btnMemory')?.addEventListener('click', openMemoryModal);
document.getElementById('mobileMemoryBtn')?.addEventListener('click', openMemoryModal);
document.getElementById('memCancel')?.addEventListener('click', () => memoryModal.classList.remove('open'));
memoryModal?.addEventListener('click', (e) => {
    if (e.target === memoryModal) memoryModal.classList.remove('open');
});

const poiModal = document.getElementById('poiModal');
document.getElementById('poiModalClose')?.addEventListener('click', closePoiModal);
poiModal?.addEventListener('click', (e) => {
    if (e.target === poiModal) closePoiModal();
});
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && poiModal?.classList.contains('open')) closePoiModal();
});

document.getElementById('memSave')?.addEventListener('click', async () => {
    const body = {
        name: document.getElementById('memName').value.trim(),
        home_city: document.getElementById('memHome').value.trim(),
        clothing_preference: document.getElementById('memClothing').value,
        personality_notes: document.getElementById('memNotes').value.trim()
    };
    const res = await apiFetch('/api/memory/profile', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        alert(data.error || '保存失败');
        return;
    }
    alert('画像已保存');
    memoryModal.classList.remove('open');
});

// Mobile app shell navigation
function setMobileTab(tab) {
    const next = ['chat', 'plan', 'sessions', 'me'].includes(tab) ? tab : 'chat';
    document.body.classList.remove('mobile-tab-chat', 'mobile-tab-plan', 'mobile-tab-sessions', 'mobile-tab-me');
    document.body.classList.add(`mobile-tab-${next}`);
    document.querySelectorAll('.mobile-tab-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === next);
    });
    if (next === 'plan') {
        requestAnimationFrame(() => {
            if (typeof _forceMapResize === 'function') {
                _forceMapResize();
                setTimeout(_forceMapResize, 180);
            }
        });
    }
}

document.querySelectorAll('.mobile-tab-btn').forEach(btn => {
    btn.addEventListener('click', () => setMobileTab(btn.dataset.tab));
});
document.getElementById('mobileAuthBtn')?.addEventListener('click', () => {
    if (_authUser && !_authUser.is_anonymous) openProfileModal();
    else openAuthModal('login');
});
document.getElementById('mobileNewChatBtn')?.addEventListener('click', async () => {
    await createNewSession();
    setMobileTab('chat');
});
document.getElementById('mobileThemeBtn')?.addEventListener('click', () => {
    themeToggle.click();
});

if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(err => {
            console.warn('Service worker 注册失败:', err);
        });
    });
}



// Voice input
const btnMic = document.getElementById('btnMic');
let recognition = null;
let isRecording = false;

if ('webkitSpeechRecognition' in window || 'SpeechRecognition' in window) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    recognition = new SpeechRecognition();
    recognition.lang = 'zh-CN';
    recognition.continuous = false;
    recognition.interimResults = true;

    recognition.onresult = (event) => {
        let transcript = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
            transcript += event.results[i][0].transcript;
        }
        chatInput.value = transcript;
    };

    recognition.onend = () => {
        isRecording = false;
        btnMic.classList.remove('recording');
        // 自动发送
        const text = chatInput.value.trim();
        if (text) sendMessage(text);
    };

    recognition.onerror = (e) => {
        console.warn('语音识别错误:', e.error);
        isRecording = false;
        btnMic.classList.remove('recording');
    };
}

btnMic.addEventListener('click', () => {
    if (!recognition) {
        alert('您的浏览器不支持语音识别，请使用 Chrome');
        return;
    }
    if (isRecording) {
        recognition.stop();
    } else {
        isRecording = true;
        btnMic.classList.add('recording');
        recognition.start();
    }
});

// Sidebar toggle
document.getElementById('sidebarToggle').addEventListener('click', () => {
    document.getElementById('sidebar').classList.toggle('collapsed');
});

// ═══ 三栏可拖拽布局 ═══
(function initResizableLayout() {
    const LAYOUT_KEY = 'tj_layout_v1';
    const root = document.documentElement;
    const app = document.querySelector('.app-container');
    const sidebar = document.getElementById('sidebar');
    const resizeSidebar = document.getElementById('resizeSidebar');
    const resizeMain = document.getElementById('resizeMain');
    if (!app || !sidebar || !resizeSidebar || !resizeMain) return;

    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

    function loadLayout() {
        try {
            const raw = localStorage.getItem(LAYOUT_KEY);
            if (!raw) return { sidebarW: 240, leftPct: 50 };
            const data = JSON.parse(raw);
            return {
                sidebarW: clamp(Number(data.sidebarW) || 240, 160, 420),
                leftPct: clamp(Number(data.leftPct) || 50, 28, 72)
            };
        } catch (_) {
            return { sidebarW: 240, leftPct: 50 };
        }
    }

    function saveLayout(state) {
        try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(state)); } catch (_) {}
    }

    function applyLayout(state) {
        root.style.setProperty('--sidebar-w', state.sidebarW + 'px');
        root.style.setProperty('--left-pane', state.leftPct + '%');
        root.style.setProperty('--right-pane', (100 - state.leftPct) + '%');
    }

    const state = loadLayout();
    applyLayout(state);

    function bindResizer(el, onMove) {
        const start = (clientX) => {
            if (window.matchMedia('(max-width: 900px)').matches) return;
            el.classList.add('is-active');
            document.body.classList.add('layout-dragging');
            const move = (ev) => {
                const x = ev.touches ? ev.touches[0].clientX : ev.clientX;
                onMove(x);
            };
            const end = () => {
                el.classList.remove('is-active');
                document.body.classList.remove('layout-dragging');
                window.removeEventListener('mousemove', move);
                window.removeEventListener('mouseup', end);
                window.removeEventListener('touchmove', move);
                window.removeEventListener('touchend', end);
                saveLayout(state);
                if (typeof _forceMapResize === 'function') {
                    _forceMapResize();
                    setTimeout(_forceMapResize, 120);
                }
            };
            window.addEventListener('mousemove', move);
            window.addEventListener('mouseup', end);
            window.addEventListener('touchmove', move, { passive: true });
            window.addEventListener('touchend', end);
        };
        el.addEventListener('mousedown', (e) => {
            e.preventDefault();
            start(e.clientX);
        });
        el.addEventListener('touchstart', (e) => {
            if (e.touches[0]) start(e.touches[0].clientX);
        }, { passive: true });
        el.addEventListener('dblclick', () => {
            if (el === resizeSidebar) {
                state.sidebarW = 240;
            } else {
                state.leftPct = 50;
            }
            applyLayout(state);
            saveLayout(state);
            if (typeof _forceMapResize === 'function') _forceMapResize();
        });
    }

    bindResizer(resizeSidebar, (clientX) => {
        if (sidebar.classList.contains('collapsed')) return;
        const leftHalf = sidebar.parentElement.getBoundingClientRect();
        const maxSide = Math.min(420, leftHalf.width - 280);
        state.sidebarW = clamp(clientX - leftHalf.left, 160, Math.max(160, maxSide));
        applyLayout(state);
    });

    bindResizer(resizeMain, (clientX) => {
        const box = app.getBoundingClientRect();
        const pct = ((clientX - box.left) / box.width) * 100;
        state.leftPct = clamp(pct, 28, 72);
        applyLayout(state);
    });
})();

// Auto focus
chatInput.focus();

// 页面加载时自动静默定位（不打扰用户）
if (navigator.geolocation) {
    navigator.geolocation.getCurrentPosition(
        pos => {
            // 用后端代理逆地理编码（不下发 Web Key）
            amapRegeo(pos.coords.longitude, pos.coords.latitude)
                .then(data => {
                    if (data.status === '1' && data.regeocode) {
                        const addr = data.regeocode.formatted_address || '';
                        if (addr) {
                            _lastRealtimeAddr = addr;
                            _lastRealtimePos = [pos.coords.longitude, pos.coords.latitude];
                            apiFetch('/api/save-location', {
                                method: 'POST',
                                headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({ address: addr })
                            }).catch(()=>{});
                        }
                    }
                }).catch(()=>{});
        },
        () => {},  // 定位失败静默忽略
        { timeout: 10000, enableHighAccuracy: false }
    );
}

// ═══ 初始化 ═══
(function init() {
    addWelcomeMessage();
    refreshAuthUI();
    apiFetch('/api/sessions').then(r => r.json()).then(data => {
        const sessions = data.sessions || [];
        loadSessionListDOM(sessions);
        // 找已有的空白会话复用，没有则新建
        const emptySession = sessions.find(s => s.msg_count === 0);
        if (emptySession) {
            currentSessionId = emptySession.id;
            const el = sessionList.querySelector(`[data-id="${emptySession.id}"]`);
            if (el) el.classList.add('active');
        } else {
            return apiFetch('/api/sessions/new', { method: 'POST' }).then(r => r.json()).then(data => {
                currentSessionId = data.session_id;
                const item = _buildSessionItem({ id: data.session_id, title: '新对话', msg_count: 0 });
                item.classList.add('active');
                sessionList.prepend(item);
            });
        }
    }).catch(e => console.warn('初始化失败:', e));
    renderFavoritesSection();
})();
