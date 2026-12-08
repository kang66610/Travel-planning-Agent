/* auth: login / profile / avatar */
async function refreshAuthUI() {
    try {
        const res = await apiFetch('/api/auth/me');
        const data = await res.json();
        _authUser = data;
        const wrap = document.getElementById('authUserWrap');
        const btn = document.getElementById('btnAuth');
        const nameEl = document.getElementById('authName');
        if (data.is_anonymous || !data.username) {
            if (wrap) wrap.style.display = 'none';
            btn.style.display = '';
            btn.textContent = '登录';
            btn.dataset.mode = 'login';
            setHeaderAvatar('', data.username || '访');
        } else {
            if (wrap) wrap.style.display = 'flex';
            btn.style.display = 'none';
            nameEl.textContent = data.username;
            setHeaderAvatar(data.avatar_url, data.name || data.username);
        }
    } catch (e) { /* ignore */ }
}

function setHeaderAvatar(url, label) {
    const box = document.getElementById('authAvatar');
    if (!box) return;
    const letter = _escHtml((label || '?').trim().charAt(0).toUpperCase() || '?');
    if (url && (/^https?:\/\//i.test(url) || url.startsWith('/'))) {
        box.innerHTML = `<img src="${_escHtml(url)}" alt="">`;
    } else {
        box.innerHTML = `<span id="authAvatarLetter">${letter}</span>`;
    }
}

function setProfileAvatar(url, label) {
    const box = document.getElementById('profileAvatarLg');
    if (!box) return;
    const letter = _escHtml((label || '?').trim().charAt(0).toUpperCase() || '?');
    if (url && (/^https?:\/\//i.test(url) || url.startsWith('/'))) {
        box.innerHTML = `<img src="${_escHtml(url)}" alt="">`;
    } else {
        box.innerHTML = `<span id="profileAvatarLetter">${letter}</span>`;
    }
}

function openAuthModal(tab) {
    _authTab = tab || 'login';
    const modal = document.getElementById('authModal');
    modal.classList.add('open');
    document.getElementById('authErr').textContent = '';
    document.getElementById('authUser').value = '';
    document.getElementById('authPass').value = '';
    const passNew = document.getElementById('authPassNew');
    if (passNew) passNew.value = '';

    modal.querySelectorAll('.auth-tabs button').forEach(b => {
        b.style.display = '';
        b.classList.toggle('active', b.dataset.tab === _authTab);
    });
    document.getElementById('authUserLabel').style.display = '';
    document.getElementById('authUser').style.display = '';
    document.getElementById('authPassLabel').textContent = '密码';
    document.getElementById('authPassExtra').style.display = 'none';
    document.getElementById('authTitle').textContent = _authTab === 'login' ? '登录账号' : '注册账号';
    document.getElementById('authHint').textContent = _authTab === 'login'
        ? '登录后换设备也能找回会话与记忆'
        : '在当前访客数据上绑定用户名密码';
    document.getElementById('authSubmit').textContent = _authTab === 'login' ? '登录' : '注册';
    document.getElementById('authPass').autocomplete =
        _authTab === 'login' ? 'current-password' : 'new-password';
}

function closeAuthModal() {
    document.getElementById('authModal').classList.remove('open');
}

async function openProfileModal() {
    const modal = document.getElementById('profileModal');
    const err = document.getElementById('profileErr');
    err.style.color = '';
    err.textContent = '';
    document.getElementById('pfOldPass').value = '';
    document.getElementById('pfNewPass').value = '';
    modal.classList.add('open');
    try {
        const res = await apiFetch('/api/auth/profile');
        const raw = await res.text();
        let p = {};
        try { p = raw ? JSON.parse(raw) : {}; } catch (_) {
            err.textContent = res.status === 404
                ? '后端未加载资料接口，请重启 main.py'
                : `加载失败(${res.status})`;
            return;
        }
        if (!res.ok) {
            err.textContent = p.error || `加载失败(${res.status})`;
            return;
        }
        document.getElementById('pfUsername').textContent = p.username || '—';
        document.getElementById('pfName').textContent = p.name || '—';
        document.getElementById('pfHome').textContent = p.home_city || '—';
        document.getElementById('pfClothing').textContent = p.clothing_label || '—';
        document.getElementById('pfFavs').textContent =
            (p.favorite_cities && p.favorite_cities.length) ? p.favorite_cities.slice(0, 8).join('、') : '—';
        document.getElementById('pfNotes').textContent = p.personality_notes || '—';
        setProfileAvatar(p.avatar_url, p.name || p.username);
    } catch (e) {
        console.warn('profile load', e);
        err.textContent = '无法连接服务器';
    }
}

function closeProfileModal() {
    document.getElementById('profileModal').classList.remove('open');
}

async function doLogout() {
    await apiFetch('/api/auth/logout', { method: 'POST' });
    await refreshAuthUI();
    currentSessionId = null;
    chatMessages.querySelectorAll('.message').forEach(el => el.remove());
    await loadSessionList();
    await createNewSession();
}

async function submitAuth() {
    const errEl = document.getElementById('authErr');
    errEl.textContent = '';

    const username = document.getElementById('authUser').value.trim();
    const password = document.getElementById('authPass').value;
    if (!username || !password) {
        errEl.textContent = '请输入用户名和密码';
        return;
    }
    const url = _authTab === 'login' ? '/api/auth/login' : '/api/auth/register';
    const payload = { username, password };
    if (_authTab === 'login' && _authUser && _authUser.is_anonymous && _authUser.guest_has_data) {
        payload.merge = confirm(
            '当前访客有会话或记忆。\n\n确定 = 合并到该账号\n取消 = 丢弃访客数据'
        );
    }
    try {
        const res = await apiFetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        let data = {};
        const raw = await res.text();
        try { data = raw ? JSON.parse(raw) : {}; } catch (_) {
            errEl.textContent = res.status === 404
                ? '后端未加载登录接口，请重启 main.py'
                : `服务异常(${res.status})，请重启后端后重试`;
            return;
        }
        if (!res.ok) {
            errEl.textContent = data.error || '失败';
            return;
        }
        closeAuthModal();
        try {
            await refreshAuthUI();
            currentSessionId = null;
            chatMessages.querySelectorAll('.message').forEach(el => el.remove());
            await loadSessionList();
            const sessions = _allSessionsCache || [];
            if (sessions.length) {
                await switchSession(sessions[0].id);
            } else {
                await createNewSession();
            }
        } catch (e) {
            console.warn('登录后刷新会话失败:', e);
            await createNewSession();
        }
    } catch (e) {
        console.warn('auth error', e);
        errEl.textContent = '无法连接服务器，请确认后端已启动';
    }
}

document.getElementById('btnAuth')?.addEventListener('click', () => openAuthModal('login'));
document.getElementById('authCancel')?.addEventListener('click', closeAuthModal);
document.getElementById('authSubmit')?.addEventListener('click', submitAuth);
document.getElementById('authModal')?.addEventListener('click', (e) => {
    if (e.target.id === 'authModal') closeAuthModal();
});
document.querySelectorAll('#authModal .auth-tabs button').forEach(b => {
    b.addEventListener('click', () => openAuthModal(b.dataset.tab));
});

document.getElementById('menuProfile')?.addEventListener('click', (e) => {
    e.stopPropagation();
    openProfileModal();
});
document.getElementById('menuLogout')?.addEventListener('click', (e) => {
    e.stopPropagation();
    doLogout();
});
document.getElementById('profileClose')?.addEventListener('click', closeProfileModal);
document.getElementById('profileModal')?.addEventListener('click', (e) => {
    if (e.target.id === 'profileModal') closeProfileModal();
});
document.getElementById('profileSavePass')?.addEventListener('click', async () => {
    const err = document.getElementById('profileErr');
    err.textContent = '';
    const old_password = document.getElementById('pfOldPass').value;
    const new_password = document.getElementById('pfNewPass').value;
    if (!old_password || !new_password) {
        err.textContent = '请填写原密码和新密码';
        return;
    }
    const res = await apiFetch('/api/auth/password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ old_password, new_password }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        err.textContent = data.error || '修改失败';
        return;
    }
    document.getElementById('pfOldPass').value = '';
    document.getElementById('pfNewPass').value = '';
    err.style.color = '#34d399';
    err.textContent = '密码已修改';
    setTimeout(() => { err.style.color = ''; err.textContent = ''; }, 2000);
});
document.getElementById('avatarFileInput')?.addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const err = document.getElementById('profileErr');
    err.style.color = '';
    err.textContent = '';
    if (!_authUser || _authUser.is_anonymous) {
        err.textContent = '请先登录后再上传头像';
        return;
    }
    const fd = new FormData();
    fd.append('file', file);
    try {
        const res = await apiFetch('/api/auth/avatar', { method: 'POST', body: fd });
        const raw = await res.text();
        let data = {};
        try { data = raw ? JSON.parse(raw) : {}; } catch (_) {
            err.textContent = res.status === 404
                ? '后端未加载头像接口，请重启 main.py'
                : `上传失败(${res.status})`;
            return;
        }
        if (!res.ok) {
            err.textContent = data.error || '上传失败';
            return;
        }
        setProfileAvatar(data.avatar_url, _authUser?.username);
        setHeaderAvatar(data.avatar_url, _authUser?.name || _authUser?.username);
        _authUser.avatar_url = data.avatar_url;
        err.style.color = '#34d399';
        err.textContent = '头像已更新';
        setTimeout(() => { err.style.color = ''; err.textContent = ''; }, 2000);
    } catch (ex) {
        console.warn('avatar upload', ex);
        err.textContent = '上传失败：网络异常';
    }
});
document.getElementById('btnRemoveAvatar')?.addEventListener('click', async () => {
    const err = document.getElementById('profileErr');
    const res = await apiFetch('/api/auth/avatar', { method: 'DELETE' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        err.textContent = data.error || '移除失败';
        return;
    }
    setProfileAvatar('', _authUser?.username);
    setHeaderAvatar('', _authUser?.username);
    _authUser.avatar_url = '';
});

// 悬停/触屏：延迟收起，方便点到菜单
(() => {
    const wrap = document.getElementById('authUserWrap');
    if (!wrap) return;
    let hideTimer = null;
    const show = () => {
        clearTimeout(hideTimer);
        wrap.classList.add('open');
    };
    const hideSoon = () => {
        clearTimeout(hideTimer);
        hideTimer = setTimeout(() => wrap.classList.remove('open'), 450);
    };
    wrap.addEventListener('mouseenter', show);
    wrap.addEventListener('mouseleave', hideSoon);
    wrap.addEventListener('click', (e) => {
        if (e.target.closest('.auth-hover-menu')) return;
        clearTimeout(hideTimer);
        wrap.classList.toggle('open');
    });
    document.addEventListener('click', (e) => {
        if (!wrap.contains(e.target)) {
            clearTimeout(hideTimer);
            wrap.classList.remove('open');
        }
    });
})();

