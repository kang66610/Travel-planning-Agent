/* dashboard: cards / charts / export / POI */
// ═══ Temperature Chart ═══
function drawTempChart(forecast) {
    const canvas = document.getElementById('tempChart');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.parentElement.clientWidth - 32;
    const h = 200;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = w + 'px';
    canvas.style.height = h + 'px';
    ctx.scale(dpr, dpr);

    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    const textColor = isLight ? '#1e293b' : '#e2e8f0';
    const gridColor = isLight ? 'rgba(0,0,0,0.06)' : 'rgba(255,255,255,0.06)';

    const temps = forecast.map(d => [parseInt(d.temp_min), parseInt(d.temp_max)]).flat();
    const minT = Math.min(...temps) - 3;
    const maxT = Math.max(...temps) + 3;
    const padL = 40, padR = 20, padT = 20, padB = 30;
    const chartW = w - padL - padR;
    const chartH = h - padT - padB;

    // Grid lines
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 0.5;
    for (let i = 0; i <= 4; i++) {
        const y = padT + (chartH / 4) * i;
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
        const temp = Math.round(maxT - (maxT - minT) * (i / 4));
        ctx.fillStyle = textColor; ctx.font = '11px JetBrains Mono, monospace';
        ctx.textAlign = 'right'; ctx.fillText(temp + '°', padL - 8, y + 4);
    }

    // X labels
    ctx.textAlign = 'center';
    forecast.forEach((d, i) => {
        const x = padL + (chartW / (forecast.length - 1 || 1)) * i;
        const dateObj = new Date(d.date);
        ctx.fillStyle = textColor; ctx.font = '11px DM Sans, sans-serif';
        ctx.fillText(`${dateObj.getMonth()+1}/${dateObj.getDate()}`, x, h - 8);
    });

    function tempToY(t) { return padT + chartH * (1 - (t - minT) / (maxT - minT)); }
    function indexToX(i) { return padL + (chartW / (forecast.length - 1 || 1)) * i; }

    // Max temp area + line
    ctx.beginPath();
    forecast.forEach((d, i) => {
        const x = indexToX(i), y = tempToY(parseInt(d.temp_max));
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    for (let i = forecast.length - 1; i >= 0; i--) {
        ctx.lineTo(indexToX(i), tempToY(parseInt(forecast[i].temp_min)));
    }
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, padT, 0, h - padB);
    grad.addColorStop(0, isLight ? 'rgba(251,191,36,0.15)' : 'rgba(251,191,36,0.12)');
    grad.addColorStop(1, 'rgba(251,191,36,0)');
    ctx.fillStyle = grad; ctx.fill();

    // Max line
    ctx.beginPath(); ctx.strokeStyle = '#fbbf24'; ctx.lineWidth = 2.5;
    ctx.lineJoin = 'round';
    forecast.forEach((d, i) => {
        const x = indexToX(i), y = tempToY(parseInt(d.temp_max));
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();

    // Min line
    ctx.beginPath(); ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2.5;
    forecast.forEach((d, i) => {
        const x = indexToX(i), y = tempToY(parseInt(d.temp_min));
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();

    // Dots
    forecast.forEach((d, i) => {
        const x = indexToX(i);
        [['#fbbf24', d.temp_max], ['#38bdf8', d.temp_min]].forEach(([color, temp]) => {
            const y = tempToY(parseInt(temp));
            ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2);
            ctx.fillStyle = color; ctx.fill();
            ctx.strokeStyle = isLight ? '#fff' : '#0c1220'; ctx.lineWidth = 2; ctx.stroke();
        });
    });

    // Legend
    ctx.fillStyle = '#fbbf24'; ctx.fillRect(w - 130, 8, 12, 3);
    ctx.fillStyle = textColor; ctx.font = '11px DM Sans'; ctx.textAlign = 'left';
    ctx.fillText('最高温', w - 114, 13);
    ctx.fillStyle = '#38bdf8'; ctx.fillRect(w - 60, 8, 12, 3);
    ctx.fillStyle = textColor; ctx.fillText('最低温', w - 44, 13);
}

// ═══ Budget Calculator ═══
function renderBudgetFromTool(r) {
    const days = r['天数'] || r.days || '?';
    const people = r['人数'] || r.people || 1;
    const detail = r['费用明细_每人'] || {};
    let rows = '';
    for (const [label, info] of Object.entries(detail)) {
        const sub = info['小计'] || '';
        const src = info['数据来源'] || '';
        const ref = info['每晚参考'] || info['每天参考'] || '';
        rows += `<div class="budget-row">
            <span class="budget-label">${label}${ref ? `<br><span style="font-size:0.68rem;color:var(--text-muted);font-weight:400;">${ref}</span>` : ''}</span>
            <span class="budget-value" style="text-align:right;">${sub}<br><span style="font-size:0.65rem;color:var(--text-muted);font-weight:400;">${src}</span></span>
        </div>`;
    }
    const tip = r.disclaimer || r['提示'] || '估算参考，非实时订房/订票报价';
    return `<div class="budget-card fade-in">
        <div class="section-title" style="margin-bottom:12px;">💰 预算估算（${r.city || ''} · ${days}天 · ${people}人）</div>
        ${rows}
        <div class="budget-total"><span>每人约</span><span class="budget-value">${r['每人总费用'] || '-'}</span></div>
        <div class="budget-total"><span>总计约</span><span class="budget-value">${r['总费用'] || '-'}</span></div>
        <div style="font-size:0.7rem;color:var(--accent-amber);margin-top:10px;line-height:1.5;">⚠️ ${tip}</div>
    </div>`;
}

function calcBudget(days, persons) {
    const items = [
        { label: '交通（高铁/大巴）', perPerson: days <= 3 ? 300 : 600 },
        { label: '住宿（青旅/民宿）', perPerson: days * 100 },
        { label: '餐饮', perPerson: days * 80 },
        { label: '门票/景点', perPerson: days * 60 },
        { label: '市内交通（地铁/公交）', perPerson: days * 20 },
    ];
    let total = 0;
    let rows = '';
    items.forEach(item => {
        const cost = item.perPerson * persons;
        total += cost;
        rows += `<div class="budget-row"><span class="budget-label">${item.label}</span><span class="budget-value">¥${cost}</span></div>`;
    });
    return `<div class="budget-card fade-in">
        <div class="section-title" style="margin-bottom:12px;">💰 预算粗估（${days}天${persons}人）</div>
        ${rows}
        <div class="budget-total"><span>总计约</span><span class="budget-value">¥${total}</span></div>
        <div style="font-size:0.7rem;color:var(--accent-amber);margin-top:8px;">⚠️ 经验模板粗估，非实时订房/订票报价；需要更准请直接问「帮我估一下预算」</div>
    </div>`;
}

// ═══ Export Guide ═══
// ═══ 导出攻略：基于会话数据生成结构化 Markdown ═══
function _mdEsc(s) {
    return String(s ?? '').replace(/\|/g, '\\|').replace(/\n/g, ' ').trim();
}

function _mdTable(headers, rows) {
    if (!rows || rows.length === 0) return '';
    const lines = ['| ' + headers.join(' | ') + ' |',
                   '|' + headers.map(() => ' --- ').join('|') + '|'];
    for (const r of rows) lines.push('| ' + r.map(_mdEsc).join(' | ') + ' |');
    return lines.join('\n');
}

function _parseToolResult(tc) {
    if (!tc || tc.result == null) return null;
    let r = tc.result;
    if (typeof r === 'string') { try { r = JSON.parse(r); } catch(e) { return null; } }
    if (typeof r !== 'object' || r === null || r.error) return null;
    return r;
}

function _cleanReplyMd(text) {
    const lines = text.split('\n');
    const out = [];
    let inTable = false;
    let firstContentFixed = false;
    for (let raw of lines) {
        let line = raw.trimEnd();
        const isTableRow = /^\s*\|.*\|\s*$/.test(line);
        // 表格块前后强制空行，保证任何 Markdown 渲染器都能正确识别
        if (isTableRow && !inTable && out.length && out[out.length - 1].trim() !== '') out.push('');
        if (!isTableRow && inTable && line.trim() !== '') out.push('');
        inTable = isTableRow;
        // 标题降两级嵌入「行程攻略」小节之下（# → ###，最高 ######）
        const hm = line.match(/^(#{1,6})\s+(.*)$/);
        if (hm) {
            const level = Math.min(hm[1].length + 2, 6);
            line = '#'.repeat(level) + ' ' + hm[2];
        }
        // 独立成行的加粗标题（如 **小九定制版**）转为三级标题
        if (!firstContentFixed && line.trim()) {
            const m = line.trim().match(/^\*\*(.+?)\*\*$/);
            if (m) { out.push('', `### ${m[1]}`, ''); firstContentFixed = true; continue; }
            firstContentFixed = true;
        }
        out.push(line);
    }
    return out.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

async function _collectExportData() {
    let session = null;
    try {
        if (currentSessionId) {
            const res = await apiFetch(`/api/sessions/${currentSessionId}`);
            const data = await res.json();
            if (data && data.session) session = data.session;
        }
    } catch(e) {}
    const msgs = session ? (session.messages || []) : [];
    const toolCalls = [];
    for (const m of msgs) if (m.tool_calls) toolCalls.push(...m.tool_calls);
    const replies = msgs.filter(m => m.role === 'assistant' && m.content
        && m.content.trim().length > 30 && !m.content.trim().startsWith('⚠️'));
    const lastResult = (name) => {
        for (let i = toolCalls.length - 1; i >= 0; i--) {
            if (toolCalls[i].name !== name) continue;
            const r = _parseToolResult(toolCalls[i]);
            if (r) return r;
        }
        return null;
    };
    let title = session && session.title && session.title !== '新对话' ? session.title : '';
    if (!title) {
        const firstUser = msgs.find(m => m.role === 'user');
        title = firstUser ? firstUser.content.slice(0, 15) : '出行攻略';
    }
    return { session, msgs, toolCalls, replies, lastResult, title };
}

function _downloadText(content, filename, mime) {
    const blob = new Blob([content], { type: mime || 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
}

async function exportGuide(mode = 'md') {
    const { toolCalls, replies, lastResult, title } = await _collectExportData();
    if (!replies.length && !toolCalls.length && !getFavorites().length) {
        alert('暂无内容可导出，先和小九聊聊你的出行计划吧');
        return;
    }
    const now = new Date();
    const pad = n => String(n).padStart(2, '0');
    const timeStr = `${now.getFullYear()}年${now.getMonth()+1}月${now.getDate()}日 ${pad(now.getHours())}:${pad(now.getMinutes())}`;
    const safeTitle = title.replace(/[\\/:*?"<>|？：＂＊｜＜＞／＼\s]+/g, '_').replace(/^_|_$/g, '').slice(0, 20) || 'guide';

    // ── 微信可读纯文本 ──
    if (mode === 'wechat') {
        const lines = [`【${title}】`, `生成：${timeStr}`, ''];
        const weather = lastResult('get_weather');
        if (weather) {
            lines.push(`天气：${weather.city} ${weather.weather} ${weather.temperature}（体感${weather.feels_like}）`);
            lines.push('');
        }
        if (replies.length) {
            const plain = replies[replies.length - 1].content
                .replace(/\|/g, ' ')
                .replace(/#{1,6}\s*/g, '')
                .replace(/\*\*/g, '')
                .replace(/`/g, '')
                .replace(/\n{3,}/g, '\n\n')
                .trim();
            lines.push(plain);
            lines.push('');
        }
        const favs = getFavorites();
        if (favs.length) {
            lines.push('我的收藏：');
            favs.slice(0, 10).forEach((f, i) => lines.push(`${i+1}. ${f.name}${f.address ? '（'+f.address+'）' : ''}`));
            lines.push('');
        }
        lines.push('—— 小九出行助手');
        const text = lines.join('\n');
        if (navigator.clipboard && navigator.clipboard.writeText) {
            try {
                await navigator.clipboard.writeText(text);
                alert('已复制到剪贴板，可直接粘贴到微信');
                return;
            } catch(e) {}
        }
        _downloadText(text, `出行攻略_${safeTitle}_微信.txt`, 'text/plain;charset=utf-8');
        return;
    }

    // ── 简版攻略 ──
    if (mode === 'simple') {
        const lines = [`# ${title}（简版）`, '', `> ${timeStr}`, ''];
        const weather = lastResult('get_weather');
        if (weather) lines.push(`**天气** ${weather.city} · ${weather.weather} · ${weather.temperature}`, '');
        if (replies.length) {
            // 只保留标题行与列表，压缩篇幅
            const raw = _cleanReplyMd(replies[replies.length - 1].content).split('\n');
            const keep = [];
            for (const line of raw) {
                if (/^#{1,3}\s/.test(line) || /^[-*•]\s/.test(line) || /^\d+[\.、]/.test(line) || /^\|/.test(line)) {
                    keep.push(line);
                }
            }
            lines.push('## 行程要点', '');
            lines.push(...(keep.length ? keep.slice(0, 40) : raw.slice(0, 30)));
            lines.push('');
        }
        const favs = getFavorites();
        if (favs.length) {
            lines.push('## 我的清单', '');
            favs.forEach(f => lines.push(`- ${f.name}${f.city ? '（'+f.city+'）' : ''}`));
            lines.push('');
        }
        _downloadText(lines.join('\n'), `出行攻略_${safeTitle}_简版.md`, 'text/markdown;charset=utf-8');
        return;
    }

    // ── Markdown 完整版（原逻辑） ──
    const doc = [];
    doc.push(`# ${title}`, '', `> 📅 生成时间：${timeStr}　|　✨ 由「小九」智能出行规划 Agent 生成`, '', '---', '');

    const weather = lastResult('get_weather');
    if (weather) {
        doc.push('## 🌤️ 目的地天气', '');
        doc.push(_mdTable(['城市', '天气', '气温', '体感', '湿度', '风向风力'],
            [[weather.city, weather.weather, weather.temperature, weather.feels_like, weather.humidity,
              `${weather.wind_direction} ${weather.wind_scale}`]]));
        doc.push('');
    }
    const forecast = lastResult('get_forecast');
    if (forecast && forecast.forecast && forecast.forecast.length) {
        const weekMap = ['日','一','二','三','四','五','六'];
        const rows = forecast.forecast.map(d => {
            const dt = new Date(d.date);
            const label = isNaN(dt) ? d.date : `${dt.getMonth()+1}/${dt.getDate()} 周${weekMap[dt.getDay()]}`;
            return [label, d.weather_day || d.weather || '', d.temp_max || '', d.temp_min || ''];
        });
        doc.push('## 📅 未来天气预报', '', _mdTable(['日期', '天气', '最高温', '最低温'], rows), '');
    }
    if (replies.length) {
        doc.push('## 🗺️ 行程攻略', '', _cleanReplyMd(replies[replies.length - 1].content), '');
    }
    const poiSections = [['景点', '🏔️ 景点推荐'], ['美食', '🍜 美食推荐'], ['住宿', '🏨 住宿推荐']];
    for (const [cat, heading] of poiSections) {
        const groups = mergePoisByCity(toolCalls, 'search_places', cat);
        const seen = new Set();
        const rows = [];
        for (const g of groups) {
            for (const p of g.pois) {
                if (!p.name || seen.has(p.name)) continue;
                seen.add(p.name);
                rows.push([p.name, p.type || '', p.address || '', p.rating ? `⭐ ${p.rating}` : '']);
            }
        }
        if (rows.length) {
            doc.push(`## ${heading}`, '', _mdTable(['名称', '类型', '地址', '评分'], rows.slice(0, 12)), '');
        }
    }
    const favs = getFavorites();
    if (favs.length) {
        doc.push('## ⭐ 我的收藏', '');
        doc.push(_mdTable(['名称', '城市', '类别', '地址'], favs.map(f => [f.name, f.city || '', f.category || '', f.address || ''])), '');
    }
    const routeRows = [];
    for (const tc of toolCalls) {
        if (tc.name !== 'get_travel_route') continue;
        const r = _parseToolResult(tc);
        if (r && r.origin && r.destination) {
            routeRows.push([`${r.origin} → ${r.destination}`, r.distance || '', r.duration || '', r.tolls || r.cost || '']);
        }
    }
    if (routeRows.length) {
        doc.push('## 🚗 路线参考', '', _mdTable(['路线', '距离', '耗时', '费用'], routeRows), '');
    }
    doc.push('---', '', '*本攻略由「小九」智能出行规划 Agent 自动生成，天气、门票、营业状态等信息具有时效性，出行前请再次确认。*', '');
    _downloadText(doc.join('\n'), `出行攻略_${safeTitle}_${now.toISOString().slice(0,10)}.md`, 'text/markdown;charset=utf-8');
}


function updateDashboard(toolCalls) {
    try {
    emptyState.style.display = 'none';
    dashboardContent.style.display = 'block';

    // ═══ POI 预处理：search_places 按类别 + get_nearby，按城市去重合并 ═══
    const poiMerged = {
        '景点': mergePoisByCity(toolCalls, 'search_places', '景点'),
        '美食': mergePoisByCity(toolCalls, 'search_places', '美食'),
        '住宿': mergePoisByCity(toolCalls, 'search_places', '住宿'),
        '通用': mergePoisByCity(toolCalls, 'search_places', '通用'),
        'get_nearby': mergePoisByCity(toolCalls, 'get_nearby'),
    };

    // 非 POI 工具结果（保持原始顺序，同名工具只保留最后一个）
    const otherResults = [];
    const seenNames = new Set();
    for (const tc of toolCalls) {
        if (!tc || !tc.result || tc.name === 'search_places' || tc.name === 'get_nearby') continue;
        // result 可能是字符串（JSON），需要解析
        if (typeof tc.result === 'string') {
            try { tc.result = JSON.parse(tc.result); } catch(e) { continue; }
        }
        const r = tc.result;
        if (typeof r !== 'object' || r === null || r.error) continue;
        if (seenNames.has(tc.name)) {
            const idx = otherResults.findIndex(o => o.name === tc.name);
            if (idx >= 0) otherResults[idx] = tc;
        } else {
            seenNames.add(tc.name);
            otherResults.push(tc);
        }
    }

    let html = '';

    for (const tc of otherResults) {
        const r = tc.result;

        // Hero weather card
        if (tc.name === 'get_weather') {
            const weatherIcon = WEATHER_ICONS[r.weather] || '🌤️';
            updateParticlesForWeather(r.weather);
            const wxClass = classifyHeroWeather(r.weather);
            html += `
            <div class="hero-weather fade-in ${wxClass}" data-weather="${(r.weather || '').replace(/"/g, '')}">
                <canvas class="hero-wx-canvas" aria-hidden="true"></canvas>
                <div class="hero-wx-tint"></div>
                <div class="hero-top">
                    <div>
                        <div class="hero-city">${r.city} <span class="city-badge">${r.country || ''}</span></div>
                        <div class="hero-weather-text">${r.weather} · 风${r.wind_direction} ${r.wind_scale}</div>
                    </div>
                    <div class="hero-temp-icon">${weatherIcon}</div>
                </div>
                <div class="hero-temp-row">
                    <div class="hero-temp">${r.temperature.replace('°C','')}°</div>
                </div>
                <div class="hero-details">
                    <div class="hero-detail hd-feels fade-in stagger-1">
                        <span class="detail-icon">🌡️</span>
                        <div class="detail-label">FEELS LIKE</div>
                        <div class="detail-value">${r.feels_like}</div>
                    </div>
                    <div class="hero-detail hd-humidity fade-in stagger-2">
                        <span class="detail-icon">💧</span>
                        <div class="detail-label">HUMIDITY</div>
                        <div class="detail-value">${r.humidity}</div>
                    </div>
                    <div class="hero-detail hd-wind fade-in stagger-3">
                        <span class="detail-icon">💨</span>
                        <div class="detail-label">WIND</div>
                        <div class="detail-value">${r.wind_scale}</div>
                    </div>
                    <div class="hero-detail hd-dir fade-in stagger-4">
                        <span class="detail-icon">🧭</span>
                        <div class="detail-label">DIRECTION</div>
                        <div class="detail-value">${r.wind_direction}</div>
                    </div>
                </div>
            </div>`;
        }

        // Air quality
        if (tc.name === 'get_air_quality') {
            const aqi = parseInt(r.aqi) || 0;
            const aqiColor = getAqiColor(aqi);
            const aqiWidth = Math.min(aqi / 3, 100);
            html += `
            <div class="section-title fade-in stagger-2">🌬️ 空气质量</div>
            <div class="cards-grid">
                <div class="glass-card fade-in stagger-2">
                    <div class="card-icon">🌬️</div>
                    <div class="card-label">AQI INDEX</div>
                    <div class="card-value" style="color:${aqiColor}">${r.aqi}</div>
                    <div class="card-sub">${r.category}</div>
                    <div class="aqi-bar"><div class="aqi-bar-fill" style="width:${aqiWidth}%;background:${aqiColor}"></div></div>
                </div>
                <div class="glass-card fade-in stagger-3">
                    <div class="card-icon">🔬</div>
                    <div class="card-label">PM2.5</div>
                    <div class="card-value">${r.pm2_5}</div>
                    <div class="card-sub">μg/m³</div>
                </div>
                <div class="glass-card fade-in stagger-4">
                    <div class="card-icon">🫁</div>
                    <div class="card-label">PM10</div>
                    <div class="card-value">${r.pm10}</div>
                    <div class="card-sub">μg/m³</div>
                </div>
            </div>`;
        }

        // Life index
        if (tc.name === 'get_life_index' && r.indices) {
            const icons = {'运动':'🏃','洗车':'🚗','紫外线':'☀️','旅游':'✈️','过敏':'🤧','感冒':'🤒'};
            html += `<div class="section-title fade-in stagger-3">🏃 生活指数</div><div class="index-grid">`;
            for (const [name, data] of Object.entries(r.indices)) {
                const color = getIndexColor(data.level);
                html += `
                <div class="index-item fade-in stagger-${Math.min(Object.keys(r.indices).indexOf(name)+1, 6)}">
                    <div class="index-icon">${icons[name] || '📊'}</div>
                    <div class="index-name">${name}</div>
                    <div class="index-level" style="color:${color}">${data.category || data.level}</div>
                </div>`;
            }
            html += `</div>`;
        }

        // Forecast
        if (tc.name === 'get_forecast' && r.forecast) {
            const nDays = r.forecast.length;
            html += `<div class="section-title fade-in stagger-4">📅 未来预报（${nDays}天）</div>`;
            html += `<div class="forecast-row">`;
            for (let di = 0; di < r.forecast.length; di++) {
                const day = r.forecast[di];
                const icon = WEATHER_ICONS[day.weather_day] || '🌤️';
                const dateObj = new Date(day.date);
                const weekDay = ['日','一','二','三','四','五','六'][dateObj.getDay()];
                html += `
                <div class="forecast-card fade-in stagger-${Math.min(di + 5, 6)}">
                    <div class="forecast-date">${dateObj.getMonth()+1}/${dateObj.getDate()} 周${weekDay}</div>
                    <div class="forecast-icon">${icon}</div>
                    <div class="forecast-weather">${day.weather_day}</div>
                    <div class="forecast-temp">${day.temp_max}</div>
                    <div class="forecast-temp-range">${day.temp_min} ~ ${day.temp_max}</div>
                </div>`;
            }
            html += `</div>`;
            html += `<div class="section-title fade-in stagger-5">📈 温度趋势</div>`;
            html += `<div class="chart-container fade-in stagger-5"><canvas id="tempChart" width="500" height="200"></canvas></div>`;
            setTimeout(() => drawTempChart(r.forecast), 100);
            html += `<div class="fade-in stagger-6">${calcBudget(r.forecast.length, 1)}</div>`;
        }

        // Sunrise/sunset
        if (tc.name === 'get_sun_rise_set') {
            html += `
            <div class="section-title fade-in stagger-3">🌅 日出日落</div>
            <div class="cards-grid">
                <div class="glass-card fade-in stagger-3">
                    <div class="card-icon">🌅</div>
                    <div class="card-label">SUNRISE</div>
                    <div class="card-value">${r.sunrise}</div>
                </div>
                <div class="glass-card fade-in stagger-4">
                    <div class="card-icon">🌇</div>
                    <div class="card-label">SUNSET</div>
                    <div class="card-value">${r.sunset}</div>
                </div>
            </div>`;
        }

        // City comparison
        if (tc.name === 'compare_cities' && r.comparison) {
            html += `<div class="section-title fade-in stagger-2">📊 城市对比</div><div class="cards-grid">`;
            for (let ci = 0; ci < r.comparison.length; ci++) {
                const city = r.comparison[ci];
                if (city.error) continue;
                const icon = WEATHER_ICONS[city.weather] || '🌤️';
                html += `
                <div class="glass-card fade-in stagger-${ci + 1}">
                    <div class="card-icon">${icon}</div>
                    <div class="card-label">${city.city}</div>
                    <div class="card-value">${city.temperature}</div>
                    <div class="card-sub">${city.weather} · 体感${city.feels_like}</div>
                </div>`;
            }
            html += `</div>`;
        }

        // Warnings
        if (tc.name === 'get_weather_warning' && r.has_warning) {
            html += `<div class="section-title fade-in stagger-2">⚠️ 天气预警</div><div class="cards-grid">`;
            for (let wi = 0; wi < r.warnings.length; wi++) {
                const w = r.warnings[wi];
                html += `
                <div class="glass-card fade-in stagger-${wi + 1}" style="border-color: rgba(251,113,133,0.3);">
                    <div class="card-icon">⚠️</div>
                    <div class="card-label">${w.level || '预警'}</div>
                    <div class="card-value" style="font-size:1rem;">${w.title}</div>
                    <div class="card-sub">${w.text ? w.text.substring(0, 80) + '...' : ''}</div>
                </div>`;
            }
            html += `</div>`;
        }

        // Holiday weather
        if (tc.name === 'get_holiday_weather' && r.forecast) {
            html += `<div class="section-title fade-in stagger-2">🎉 7天趋势 · ${r.weather_trend}</div>`;
            html += `<div class="forecast-row" style="flex-wrap:wrap;">`;
            for (let hi = 0; hi < r.forecast.length; hi++) {
                const day = r.forecast[hi];
                const icon = WEATHER_ICONS[day.weather_day] || '🌤️';
                const dateObj = new Date(day.date);
                html += `
                <div class="forecast-card fade-in stagger-${Math.min(hi + 1, 6)}" style="min-width:100px;">
                    <div class="forecast-date">${dateObj.getMonth()+1}/${dateObj.getDate()}</div>
                    <div class="forecast-icon">${icon}</div>
                    <div class="forecast-temp-range">${day.temp_min} ~ ${day.temp_max}</div>
                </div>`;
            }
            html += `</div>`;
        }

        // Batch warnings
        if (tc.name === 'get_weather_warning' && r.results) {
            const warned = r.results.filter(w => w.has_warning && w.warnings);
            if (warned.length > 0) {
                html += `<div class="section-title fade-in stagger-2">⚠️ 天气预警</div><div class="cards-grid">`;
                let wi = 0;
                for (const wr of warned) {
                    for (const w of wr.warnings) {
                        html += `
                        <div class="glass-card fade-in stagger-${Math.min(wi + 1, 6)}" style="border-color: rgba(251,113,133,0.3);">
                            <div class="card-icon">⚠️</div>
                            <div class="card-label">${w.level || '预警'}</div>
                            <div class="card-value" style="font-size:1rem;">${w.title}</div>
                            <div class="card-sub">${w.text ? w.text.substring(0, 80) + '...' : ''}</div>
                        </div>`;
                        wi++;
                    }
                }
                html += `</div>`;
            }
        }

        // Route — 详细分步内容（地图上另绘轨迹）
        if (tc.name === 'get_travel_route') {
            html += renderRouteDetail(r);
        }

        // Budget
        if (tc.name === 'estimate_budget' && (r['费用明细_每人'] || r['总费用'])) {
            html += `<div class="fade-in stagger-3">${renderBudgetFromTool(r)}</div>`;
        }
    }

    // ═══ POI 卡片（已去重合并） ═══
    html += renderPoiSection('🏔️', '景点', poiMerged['景点'], 12, { optimizeTour: true });
    html += renderPoiSection('🍜', '美食', poiMerged['美食'], 12, { optimizeTour: true });
    html += renderPoiSection('🏨', '住宿', poiMerged['住宿'], 12);
    html += renderPoiSection('📍', '地点', poiMerged['通用'], 12);
    html += renderPoiSection('📍', '周边', poiMerged['get_nearby'], 12);

    // ═══ 地图：优先景点游玩顺序；酒店/住宿只标点不连线 ═══
    const poiGroupsWithLoc = ['景点', '美食', '住宿', '通用', 'get_nearby']
        .flatMap(n => (poiMerged[n] || []).map(g => ({ ...g, _mapCat: n })))
        .filter(g => g.pois.some(p => p.location));
    const routeFromCard = otherResults.find(t => t.name === 'get_travel_route');
    let routeData = (routeFromCard && routeFromCard.result && !routeFromCard.result.error)
        ? routeFromCard.result
        : null;
    if (!routeData) {
        const routeTc = (toolCalls || []).find(t => {
            if (!t || t.name !== 'get_travel_route' || !t.result) return false;
            let rr = t.result;
            if (typeof rr === 'string') {
                try { rr = JSON.parse(rr); } catch (_) { return false; }
            }
            return rr && !rr.error;
        });
        if (routeTc) {
            try {
                routeData = typeof routeTc.result === 'string' ? JSON.parse(routeTc.result) : routeTc.result;
            } catch (_) { routeData = null; }
        }
    }

    const routeCity = (routeData && (routeData.dest_city_resolved || routeData.origin_city_resolved || '')) || '';
    const routeOrigin = routeData ? _parseCoordPair(routeData.origin_coords) : null;
    const routeDest = routeData ? _parseCoordPair(routeData.dest_coords) : null;
    // 有景点时优先画游玩线；纯酒店查询则只用地图标点
    const mapGroup = (routeCity
        ? poiGroupsWithLoc.find(g => citiesAreSame(g.city, routeCity))
        : null)
        || poiGroupsWithLoc.find(g => g._mapCat === '景点')
        || poiGroupsWithLoc.find(g => g._mapCat === '美食')
        || poiGroupsWithLoc[0];
    const mapCat = (mapGroup && mapGroup._mapCat) || '';
    const pinOnly = mapCat === '住宿' || mapCat === 'get_nearby';

    function _nearRoute(loc) {
        const p = _parseCoordPair(loc);
        if (!p) return false;
        if (!routeOrigin && !routeDest) return true;
        const refs = [routeOrigin, routeDest].filter(Boolean);
        return refs.some(r => Math.abs(r[0] - p[0]) < 0.6 && Math.abs(r[1] - p[1]) < 0.6);
    }

    let withLoc = [];
    if (mapGroup) {
        let candidates = mapGroup.pois.filter(p => p.location);
        if (routeCity) {
            const sameCity = candidates.filter(p => poiBelongsToCity(p, routeCity));
            if (sameCity.length) candidates = sameCity;
        }
        if (!pinOnly && (routeOrigin || routeDest)) {
            const near = candidates.filter(p => _nearRoute(p.location));
            if (near.length) candidates = near;
        }
        withLoc = candidates.slice(0, 10);
    }

    if (withLoc.length || (routeData && (routeData.polyline?.length || routeData.origin_coords))) {
        let center = null;
        // 优先用地图中心落在路线上，避免被错误 POI 拉到别的城市
        if (routeDest) center = routeDest;
        else if (routeOrigin) center = routeOrigin;
        if (!center && withLoc.length) {
            const c = _parseCoordPair(withLoc[0].location);
            if (c) center = c;
        }
        if (center) {
            initMap(center);
            clearMapOverlays();
            clearPoiMarkers();
            const allPts = [];
            let tourPts = [];
            // 有景点序号时不画「起/终」，避免盖住 1 号；酒店标点场景可保留起终点
            if (routeData) {
                const ends = drawDrivingRoute(routeData, { showEnds: pinOnly || !withLoc.length }) || [];
                allPts.push(...ends);
                if (Array.isArray(routeData.polyline)) {
                    routeData.polyline.forEach(pt => {
                        const p = Array.isArray(pt) ? pt : _parseCoordPair(pt);
                        if (p) allPts.push(new AMap.LngLat(p[0], p[1]));
                    });
                }
            }
            if (withLoc.length) {
                const tourStart = pinOnly ? null : (routeOrigin || routeDest || null);
                tourPts = addPoiTourOnMap(withLoc, {
                    numbered: !pinOnly,
                    connect: !pinOnly,
                    optimize: !pinOnly,
                    startPair: tourStart,
                }) || [];
                allPts.push(...tourPts);
            }
            const legend = document.getElementById('mapLegend');
            if (legend) {
                if (pinOnly && !routeData) {
                    legend.textContent = '📍 地点标注';
                } else if (pinOnly && routeData) {
                    legend.textContent = '🟣 出行轨迹 · 📍 地点标注';
                } else if (routeData) {
                    legend.textContent = '🟣 出行轨迹 · 🟡 最短游玩顺序';
                } else {
                    legend.textContent = '🟡 最短游玩顺序';
                }
            }
            // 优先按游玩点适配视野，保证 1…N 都在画面内（不要被整条驾车折线拉飞）
            const fitPts = tourPts.length ? tourPts : allPts;
            if (fitPts.length) fitMapToPoints(fitPts);
            if (locationMarker) {
                amap.add(locationMarker);
                locationMarker.setzIndex(80);
            }
            requestAnimationFrame(() => {
                _forceMapResize();
                setTimeout(_forceMapResize, 150);
                // 尺寸变化后再 fit 一次，避免第一次布局未完成导致 1 号被裁切
                if (fitPts.length) setTimeout(() => fitMapToPoints(fitPts), 180);
            });
        }
    }

    if (html) {
        stopHeroWeatherFx();
        dashboardContent.innerHTML = html;
        bindFavoriteButtons(dashboardContent);
        bindPoiCardClicks(dashboardContent);
        renderFavoritesSection();
        requestAnimationFrame(() => {
            mountHeroWeatherFx();
            _forceMapResize();
            setTimeout(_forceMapResize, 200);
        });
    } else if (!dashboardContent.innerHTML.trim()) {
        // 本次没有可渲染的卡片且之前也是空的：回退到空状态，避免一整片空白
        stopHeroWeatherFx();
        dashboardContent.style.display = 'none';
        emptyState.style.display = 'flex';
        renderFavoritesSection();
    }
    } catch(e) {
        console.error('[Dashboard] 错误:', e);
        stopHeroWeatherFx();
        dashboardContent.innerHTML = '<div style="padding:20px;color:var(--text-muted);text-align:center;">仪表盘加载失败</div>';
        dashboardContent.style.display = 'block';
    }
}

function getAqiColor(aqi) {
    if (aqi <= 50) return '#34d399';
    if (aqi <= 100) return '#fbbf24';
    if (aqi <= 150) return '#f97316';
    if (aqi <= 200) return '#ef4444';
    return '#9333ea';
}

function getIndexColor(level) {
    const l = String(level);
    if (['1','适宜','强','低'].some(v => l.includes(v))) return '#34d399';
    if (['2','中等','弱','较适宜'].some(v => l.includes(v))) return '#fbbf24';
    if (['3','较不宜','中','较差'].some(v => l.includes(v))) return '#f97316';
    if (['4','不宜','强','差'].some(v => l.includes(v))) return '#ef4444';
    return '#94a3b8';
}

// ═══ POI 去重合并 ═══
function normalizeCityKey(city) {
    if (!city) return '';
    return city.replace(/(?:市|区|县|镇|街道)$/g, '').trim();
}

function citiesAreSame(a, b) {
    if (!a || !b) return false;
    const na = normalizeCityKey(a), nb = normalizeCityKey(b);
    if (na === nb) return true;
    if (na.length >= 2 && nb.length >= 2) {
        if (na.startsWith(nb) || nb.startsWith(na)) return true;
        if (na.includes(nb) || nb.includes(na)) return true;
    }
    return false;
}

function poiBelongsToCity(poi, city) {
    if (!city) return true;
    const pc = poi && (poi.cityname || poi.city || '');
    if (!pc) return false; // 无归属信息不展示，避免错挂
    return citiesAreSame(pc, city);
}

function mergePoisByCity(toolCalls, toolName, category = null) {
    const groups = [];
    for (const tc of toolCalls) {
        if (tc.name !== toolName || !tc.result) continue;
        // result 可能是字符串（JSON），需要解析
        if (typeof tc.result === 'string') {
            try { tc.result = JSON.parse(tc.result); } catch(e) { continue; }
        }
        if (typeof tc.result !== 'object' || tc.result === null || tc.result.error) continue;
        const r = tc.result;
        // search_places 需按类别分组
        if (category && r.category !== category) continue;
        const city = r.city || '';
        const pois = (r.pois || []).filter(p => poiBelongsToCity(p, city));
        if (!pois.length) continue;
        const existing = groups.find(g => citiesAreSame(g.city, city));
        if (existing) {
            const names = new Set(existing.pois.map(p => p.name));
            for (const p of pois) {
                if (!names.has(p.name)) { existing.pois.push(p); names.add(p.name); }
            }
        } else {
            groups.push({ city, keyword: r.keyword || '', pois: [...pois] });
        }
    }
    return groups;
}

function _poiCoverUrl(poi) {
    if (!poi) return '';
    if (typeof poi.photo === 'string' && poi.photo.startsWith('http')) return poi.photo;
    if (Array.isArray(poi.photos) && poi.photos.length) {
        const first = poi.photos[0];
        if (typeof first === 'string' && first.startsWith('http')) return first;
        if (first && typeof first.url === 'string' && first.url.startsWith('http')) return first.url;
    }
    return '';
}

function renderPoiSection(emoji, label, mergedGroups, limit, { optimizeTour = false } = {}) {
    let html = '';
    for (const g of mergedGroups) {
        const displayCity = g.city || '';
        let pois = g.pois || [];
        if (optimizeTour && pois.length >= 3) {
            pois = optimizePoiTourOrder(pois);
        }
        const keywordLabel = g.keyword ? ` · ${g.keyword}` : '';
        const tourHint = (optimizeTour && pois.length >= 3) ? ' · 已按最短路径排序' : '';
        html += `<div class="section-title fade-in stagger-2">${emoji} ${_escHtml(displayCity)}${_escHtml(keywordLabel)}${_escHtml(tourHint)}</div><div class="cards-grid">`;
        const sliced = pois.slice(0, limit);
        for (let i = 0; i < sliced.length; i++) {
            const poi = sliced[i];
            const cover = _poiCoverUrl(poi);
            const safeCover = cover.replace(/"/g, '&quot;');
            const city = displayCity || poi.cityname || '';
            const orderNo = optimizeTour ? (poi.tour_order || (i + 1)) : 0;
            const detail = {
                name: poi.name || '',
                city,
                cityname: poi.cityname || city,
                category: label,
                type: poi.type || label,
                address: poi.address || '',
                rating: poi.rating || '',
                cost: poi.cost || '',
                tel: poi.tel || '',
                open_time: poi.open_time || '',
                keytag: poi.keytag || '',
                location: poi.location || '',
                photo: cover,
                photos: Array.isArray(poi.photos) ? poi.photos : []
            };
            const favItem = {
                name: detail.name, city, category: label,
                address: detail.address, rating: detail.rating, location: detail.location,
                photo: cover
            };
            const active = isFavorited(favItem) ? ' active' : '';
            const favPayload = encodeURIComponent(JSON.stringify(favItem));
            const detailPayload = encodeURIComponent(JSON.stringify(detail));
            const photoHtml = cover
                ? `<img class="poi-photo" src="${safeCover}" alt="${_escHtml(poi.name)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display='none';this.closest('.glass-card')?.classList.remove('has-poi-photo');const ic=this.nextElementSibling;if(ic)ic.style.display='';">`
                : '';
            const costHtml = detail.cost
                ? `<div class="card-sub">💰 人均${_escHtml(detail.cost)}元</div>` : '';
            const orderHtml = orderNo
                ? `<div class="card-sub" style="color:var(--accent-indigo);font-weight:600;">游玩顺序 #${orderNo}</div>`
                : '';
            html += `
            <div class="glass-card poi-card fade-in stagger-${Math.min(i + 1, 6)}${cover ? ' has-poi-photo' : ''}"
                 role="button" tabindex="0" data-poi="${detailPayload}" title="点击查看介绍">
                <button type="button" class="fav-btn${active}" data-fav="${favPayload}" title="收藏/取消">★</button>
                ${photoHtml}
                <div class="card-icon"${cover ? ' style="display:none"' : ''}>${emoji}</div>
                <div class="card-label">${_escHtml(poi.type || label)}</div>
                <div class="card-value" style="font-size:1rem;">${_escHtml(poi.name)}</div>
                ${orderHtml}
                <div class="card-sub">${_escHtml(String(poi.address || '').substring(0, 30))}</div>
                ${detail.rating ? `<div class="card-sub" style="color:var(--accent-amber);">⭐ ${_escHtml(detail.rating)}</div>` : ''}
                ${costHtml}
                ${detail.tel ? `<div class="card-sub">📞 ${_escHtml(detail.tel)}</div>` : ''}
                ${poi.distance ? `<div class="card-sub">📏 ${_escHtml(poi.distance)}</div>` : ''}
            </div>`;
        }
        html += `</div>`;
    }
    return html;
}

function closePoiModal() {
    const modal = document.getElementById('poiModal');
    if (modal) modal.classList.remove('open');
}

async function openPoiIntro(poi) {
    const modal = document.getElementById('poiModal');
    const hero = document.getElementById('poiModalHero');
    const title = document.getElementById('poiModalTitle');
    const meta = document.getElementById('poiModalMeta');
    const content = document.getElementById('poiModalContent');
    if (!modal || !content) return;

    title.textContent = poi.name || '景点';
    const metaParts = [
        poi.city || poi.cityname,
        poi.keytag,
        poi.type,
        poi.address,
        poi.open_time ? `开放 ${poi.open_time}` : '',
        poi.rating ? `评分 ${poi.rating}` : '',
        poi.tel ? `电话 ${poi.tel}` : ''
    ].filter(Boolean);
    meta.textContent = metaParts.join(' · ');

    if (poi.photo) {
        hero.src = poi.photo;
        hero.alt = poi.name || '';
        hero.style.display = 'block';
        hero.onerror = () => { hero.style.display = 'none'; };
    } else {
        hero.removeAttribute('src');
        hero.style.display = 'none';
    }

    content.innerHTML = '<div class="poi-modal-loading"><span class="spin"></span>正在整理介绍与历史…</div>';
    modal.classList.add('open');

    try {
        const res = await apiFetch('/api/poi/intro', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: poi.name,
                city: poi.city || poi.cityname || '',
                type: poi.type || '',
                address: poi.address || '',
                keytag: poi.keytag || ''
            })
        });
        const data = await res.json();
        if (!res.ok || data.error) {
            content.innerHTML = `<div class="poi-modal-section"><p>${_escHtml(data.error || '暂时无法获取介绍')}</p></div>`;
            return;
        }
        let html = '';
        if (data.summary) {
            html += `<div class="poi-modal-section"><h4>简介</h4><p>${_escHtml(data.summary)}</p></div>`;
        }
        if (data.history) {
            html += `<div class="poi-modal-section"><h4>历史 / 由来</h4><p>${_escHtml(data.history)}</p></div>`;
        }
        if (Array.isArray(data.highlights) && data.highlights.length) {
            html += `<div class="poi-modal-section"><h4>看点</h4><ul class="poi-modal-highlights">${
                data.highlights.map(h => `<li>${_escHtml(h)}</li>`).join('')
            }</ul></div>`;
        }
        if (data.tips) {
            html += `<div class="poi-modal-section"><h4>小贴士</h4><p>${_escHtml(data.tips)}</p></div>`;
        }
        content.innerHTML = html || '<div class="poi-modal-section"><p>暂无更多介绍</p></div>';
    } catch (e) {
        content.innerHTML = '<div class="poi-modal-section"><p>网络异常，请稍后再试</p></div>';
    }
}

function bindFavoriteButtons(root) {
    (root || document).querySelectorAll('.fav-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            try {
                const item = JSON.parse(decodeURIComponent(btn.dataset.fav));
                const on = toggleFavorite(item);
                btn.classList.toggle('active', on);
            } catch (err) { console.warn('收藏失败', err); }
        });
    });
}

function bindPoiCardClicks(root) {
    (root || document).querySelectorAll('.poi-card[data-poi]').forEach(card => {
        const open = () => {
            try {
                const poi = JSON.parse(decodeURIComponent(card.dataset.poi));
                openPoiIntro(poi);
            } catch (err) { console.warn('打开景点介绍失败', err); }
        };
        card.addEventListener('click', open);
        card.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                open();
            }
        });
    });
}

