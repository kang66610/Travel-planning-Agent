/* map: AMap / location / route overlays */
// ═══ Real-time Location ═══
// ═══ Map Visualization ═══
let amap = null;
let markers = [];
let locationMarker = null;
let mapOverlays = []; // 路线折线 / 景点游玩箭头

function clearMapOverlays() {
    mapOverlays.forEach(o => {
        try { amap && amap.remove(o); } catch (_) {}
    });
    mapOverlays = [];
}

function _parseCoordPair(loc) {
    if (!loc) return null;
    if (Array.isArray(loc) && loc.length >= 2) {
        const lng = Number(loc[0]), lat = Number(loc[1]);
        return (!isNaN(lng) && !isNaN(lat)) ? [lng, lat] : null;
    }
    const parts = String(loc).split(',').map(Number);
    if (parts.length >= 2 && !isNaN(parts[0]) && !isNaN(parts[1])) return [parts[0], parts[1]];
    return null;
}

function drawDrivingRoute(route, { showEnds = true } = {}) {
    if (!amap || !route) return;
    const path = Array.isArray(route.polyline) ? route.polyline
        .map(p => Array.isArray(p) ? p : _parseCoordPair(p))
        .filter(Boolean) : [];
    if (path.length >= 2) {
        const line = new AMap.Polyline({
            path: path.map(p => new AMap.LngLat(p[0], p[1])),
            strokeColor: '#818cf8',
            strokeWeight: 6,
            strokeOpacity: 0.9,
            lineJoin: 'round',
            lineCap: 'round',
            showDir: true,
            zIndex: 50,
        });
        amap.add(line);
        mapOverlays.push(line);
    }
    const o = _parseCoordPair(route.origin_coords);
    const d = _parseCoordPair(route.dest_coords);
    const ends = [];
    if (o) {
        if (showEnds) {
            const m = new AMap.Marker({
                position: new AMap.LngLat(o[0], o[1]),
                content: `<div style="background:#34d399;color:#052e1c;font-size:11px;font-weight:700;padding:3px 8px;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,.35);">起</div>`,
                offset: new AMap.Pixel(-14, -12),
                zIndex: 90,
            });
            amap.add(m);
            mapOverlays.push(m);
        }
        ends.push(new AMap.LngLat(o[0], o[1]));
    }
    if (d) {
        if (showEnds) {
            const m = new AMap.Marker({
                position: new AMap.LngLat(d[0], d[1]),
                content: `<div style="background:#fb7185;color:#fff;font-size:11px;font-weight:700;padding:3px 8px;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,.35);">终</div>`,
                offset: new AMap.Pixel(-14, -12),
                zIndex: 90,
            });
            amap.add(m);
            mapOverlays.push(m);
        }
        ends.push(new AMap.LngLat(d[0], d[1]));
    }
    return ends;
}

function _haversineKm(a, b) {
    const toRad = d => d * Math.PI / 180;
    const R = 6371;
    const dLat = toRad(b[1] - a[1]);
    const dLng = toRad(b[0] - a[0]);
    const lat1 = toRad(a[1]), lat2 = toRad(b[1]);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

function _tourPathLen(coords) {
    let s = 0;
    for (let i = 0; i < coords.length - 1; i++) s += _haversineKm(coords[i], coords[i + 1]);
    return s;
}

/** 最近邻 + 2-opt：最短游玩路径，减少绕路折返 */
function optimizePoiTourOrder(pois, startPair = null) {
    const indexed = [];
    (pois || []).forEach((p, i) => {
        const ll = _parseCoordPair(p && p.location);
        if (ll) indexed.push({ p, ll, i });
    });
    if (indexed.length <= 2) return [...(pois || [])];

    let startIdx = 0;
    if (startPair) {
        let best = Infinity;
        indexed.forEach((it, idx) => {
            const d = _haversineKm(startPair, it.ll);
            if (d < best) { best = d; startIdx = idx; }
        });
    } else {
        // 从最西点起步，利于单向扫描
        indexed.forEach((it, idx) => {
            if (it.ll[0] < indexed[startIdx].ll[0] ||
                (it.ll[0] === indexed[startIdx].ll[0] && it.ll[1] < indexed[startIdx].ll[1])) {
                startIdx = idx;
            }
        });
    }

    const remaining = new Set(indexed.map((_, i) => i));
    const order = [startIdx];
    remaining.delete(startIdx);
    while (remaining.size) {
        const last = indexed[order[order.length - 1]].ll;
        let best = null, bestD = Infinity;
        remaining.forEach(i => {
            const d = _haversineKm(last, indexed[i].ll);
            if (d < bestD) { bestD = d; best = i; }
        });
        order.push(best);
        remaining.delete(best);
    }

    let improved = true, guard = 0;
    while (improved && guard < 40) {
        improved = false;
        guard++;
        let bestLen = _tourPathLen(order.map(i => indexed[i].ll));
        for (let i = 0; i < order.length - 2; i++) {
            for (let k = i + 2; k < order.length; k++) {
                const cand = order.slice(0, i + 1)
                    .concat(order.slice(i + 1, k + 1).reverse())
                    .concat(order.slice(k + 1));
                const len = _tourPathLen(cand.map(ix => indexed[ix].ll));
                if (len + 1e-9 < bestLen) {
                    order.splice(0, order.length, ...cand);
                    bestLen = len;
                    improved = true;
                    break;
                }
            }
            if (improved) break;
        }
    }

    return order.map((ix, seq) => {
        const p = { ...indexed[ix].p, tour_order: seq + 1 };
        return p;
    });
}

function addPoiTourOnMap(pois, { numbered = true, connect = true, startPair = null, optimize = null } = {}) {
    if (!amap || !pois || !pois.length) return [];
    clearPoiMarkers();
    const doOptimize = optimize == null ? !!connect : !!optimize;
    const ordered = doOptimize ? optimizePoiTourOrder(pois, startPair) : [...pois];
    const lnglats = [];
    ordered.forEach((poi, i) => {
        const pair = _parseCoordPair(poi.location);
        if (!pair) return;
        const pos = new AMap.LngLat(pair[0], pair[1]);
        lnglats.push(pos);
        const idx = Number(poi.tour_order) > 0 ? Number(poi.tour_order) : (i + 1);
        // 用 SVG 画序号，避免页面 CSS 把 span 背景冲成白底白字导致「看不见数字」
        const label = numbered
            ? `<svg width="20" height="20" viewBox="0 0 20 20" style="flex-shrink:0;display:block;">
                <circle cx="10" cy="10" r="9" fill="#4f46e5"/>
                <text x="10" y="14" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="700" font-family="Arial,sans-serif">${idx}</text>
               </svg>`
            : `<span style="flex-shrink:0;width:10px;height:10px;border-radius:50%;background:#818cf8;box-shadow:0 0 0 2px rgba(129,140,248,0.35);display:block;"></span>`;
        const name = _escHtml(poi.name || ('点' + idx));
        const content = `<div style="display:inline-flex;align-items:center;gap:6px;background:rgba(15,23,42,0.95);border:1px solid rgba(99,102,241,0.55);
            border-radius:10px;padding:4px 10px 4px 5px;font-size:12px;white-space:nowrap;line-height:1.2;
            color:#f1f5f9;box-shadow:0 2px 10px rgba(0,0,0,0.45);cursor:pointer;">
            ${label}<span style="color:#f1f5f9;">${name}</span>
        </div>`;
        const marker = new AMap.Marker({
            position: pos,
            content,
            offset: new AMap.Pixel(-40, -28),
            // 1 号抬高层级，避免被路线「起」点或其他标注盖住
            zIndex: 200 + (ordered.length - i),
        });
        amap.add(marker);
        markers.push(marker);
    });

    if (connect && lnglats.length >= 2) {
        const tour = new AMap.Polyline({
            path: lnglats,
            strokeColor: '#fbbf24',
            strokeWeight: 5,
            strokeOpacity: 0.95,
            strokeStyle: 'solid',
            showDir: true,
            lineJoin: 'round',
            lineCap: 'round',
            zIndex: 40,
        });
        amap.add(tour);
        mapOverlays.push(tour);
    }
    return lnglats;
}

function fitMapToPoints(lnglats) {
    if (!amap || !lnglats || !lnglats.length) return;
    try {
        let bounds = new AMap.Bounds(lnglats[0], lnglats[0]);
        lnglats.forEach(p => bounds.extend(p));
        // 加大边距，避免最西/最南的 1 号被图例或裁切挡住
        amap.setBounds(bounds, false, [72, 72, 72, 72]);
    } catch (e) {
        amap.setCenter(lnglats[0]);
        amap.setZoom(13);
    }
}
let savedLocationPos = null;

function _mapThemeStyle() {
    return document.documentElement.getAttribute('data-theme') === 'light'
        ? 'amap://styles/normal'
        : 'amap://styles/dark';
}

function _forceMapResize() {
    if (!amap) return;
    try {
        amap.resize();
    } catch (e) { /* ignore */ }
}

function initMap(center) {
    const container = document.getElementById('mapContainer');
    if (!container || typeof AMap === 'undefined') return;
    container.style.display = 'block';
    // 强制浏览器完成布局，避免 display:none→block 瞬时 0 尺寸
    void container.offsetWidth;

    // 已有实例：复用并刷新尺寸；若中心无效则跳过
    if (amap) {
        try {
            if (Array.isArray(center) && center.length >= 2 && !isNaN(center[0]) && !isNaN(center[1])) {
                amap.setCenter(center);
                amap.setZoom(13);
            }
            amap.setMapStyle(_mapThemeStyle());
        } catch (e) { console.warn('地图更新失败:', e); }
        requestAnimationFrame(() => {
            _forceMapResize();
            setTimeout(_forceMapResize, 120);
            setTimeout(_forceMapResize, 400);
        });
        return;
    }

    try {
        amap = new AMap.Map(container, {
            zoom: 13,
            center: center,
            viewMode: '2D',
            mapStyle: _mapThemeStyle(),
            animateEnable: false,
        });
        amap.on('complete', () => {
            _forceMapResize();
            setTimeout(_forceMapResize, 100);
        });
        requestAnimationFrame(() => {
            _forceMapResize();
            setTimeout(_forceMapResize, 200);
        });
    } catch (e) {
        console.warn('地图初始化失败:', e);
        amap = null;
    }
}

function addCurrentLocationMarker(pos) {
    if (!amap || !pos || isNaN(pos[0]) || isNaN(pos[1])) return;
    savedLocationPos = pos;
    const content = `<div style="position:relative;width:24px;height:34px;">
        <svg viewBox="0 0 24 34" width="24" height="34"><path d="M12 0C5.4 0 0 5.4 0 12c0 9 12 22 12 22s12-13 12-22C24 5.4 18.6 0 12 0z" fill="#ef4444"/>
        <circle cx="12" cy="12" r="5" fill="white"/></svg>
        <div style="position:absolute;bottom:-2px;left:50%;transform:translateX(-50%);width:8px;height:8px;border-radius:50%;background:#ef4444;box-shadow:0 0 10px #ef4444;animation:statusPulse 1.5s infinite;"></div>
    </div>`;
    if (locationMarker) amap.remove(locationMarker);
    locationMarker = new AMap.Marker({
        position: new AMap.LngLat(pos[0], pos[1]),
        content: content,
        offset: new AMap.Pixel(-12, -34),
        zIndex: 200
    });
    amap.add(locationMarker);
}

function clearPoiMarkers() {
    markers.forEach(m => amap && amap.remove(m));
    markers = [];
}

function addPoiMarkers(pois, cityName) {
    if (!amap || !pois || pois.length === 0) return;
    clearMapOverlays();
    const lnglats = addPoiTourOnMap(pois, { numbered: true, connect: true });
    fitMapToPoints(lnglats);
    if (locationMarker) {
        amap.add(locationMarker);
        locationMarker.setzIndex(200);
    }
    requestAnimationFrame(() => {
        _forceMapResize();
        setTimeout(_forceMapResize, 150);
    });
}

function renderRouteDetail(r) {
    const mode = r.mode_label || ({ drive: '驾车', walk: '步行', bike: '骑行', transit: '公交' }[r.mode] || '出行');
    const metrics = [
        r.distance ? `📏 ${r.distance}` : '',
        r.duration ? `⏱️ ${r.duration}` : '',
        (r.tolls || r.cost) ? `💰 ${r.tolls || r.cost}（路径规划估算）` : '',
        r.strategy ? `🧭 ${r.strategy}` : '',
    ].filter(Boolean).join(' · ');
    const odMain = `${_escHtml(r.origin || '')} → ${_escHtml(r.destination || '')}`;
    const odResolved = (r.origin_resolved || r.dest_resolved)
        ? `<div class="route-resolved">定位：${_escHtml(r.origin_resolved || r.origin || '')} → ${_escHtml(r.dest_resolved || r.destination || '')}</div>`
        : '';
    const steps = Array.isArray(r.steps) ? r.steps : [];
    let stepsHtml = '';
    if (steps.length) {
        stepsHtml = `<ol class="route-steps">${steps.map((s, i) => `
            <li>
                <span class="route-step-idx">${s.index || (i + 1)}</span>
                <div class="route-step-main">${_escHtml(s.instruction || '')}</div>
                <div class="route-step-meta">${_escHtml([s.distance, s.duration].filter(Boolean).join(' · '))}</div>
            </li>`).join('')}</ol>`;
    } else {
        stepsHtml = `<div class="route-summary">暂无分步导航明细，请参考上方摘要。</div>`;
    }
    return `
    <div class="section-title fade-in stagger-2">🚗 出行路线</div>
    <div class="route-detail-card fade-in stagger-3">
        <div class="route-detail-head">
            <div class="route-od">${odMain}
                <span style="margin-left:8px;font-size:0.72rem;color:var(--accent-indigo);font-weight:500;">${_escHtml(mode)}</span>
            </div>
            <div class="route-metrics">${metrics}</div>
        </div>
        ${odResolved}
        ${r.summary ? `<div class="route-summary">${_escHtml(r.summary)}</div>` : ''}
        <div class="section-title" style="margin:4px 0 8px;font-size:0.8rem;">分步导航</div>
        ${stepsHtml}
    </div>`;
}

// 超时 Promise 包装
// ═══ Update Dashboard ═══
// 检查工具调用结果中是否有 need_location，优先申请浏览器实时定位
let _locPrefetching = false;
let _lastRealtimeAddr = '';
let _lastRealtimePos = null;

function prefetchRealtimeLocation() {
    if (!navigator.geolocation || _locPrefetching) return;
    _locPrefetching = true;
    navigator.geolocation.getCurrentPosition(
        pos => {
            _lastRealtimePos = [pos.coords.longitude, pos.coords.latitude];
            amapRegeo(pos.coords.longitude, pos.coords.latitude)
                .then(data => {
                    if (data.status === '1' && data.regeocode) {
                        const addr = data.regeocode.formatted_address || '';
                        if (addr) {
                            _lastRealtimeAddr = addr;
                            apiFetch('/api/save-location', {
                                method: 'POST',
                                headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({ address: addr })
                            }).catch(()=>{});
                        }
                    }
                })
                .finally(() => { _locPrefetching = false; });
        },
        () => { _locPrefetching = false; },
        { timeout: 12000, enableHighAccuracy: true, maximumAge: 0 }
    );
}

function checkAndTriggerLocation(toolCalls) {
    const needLoc = toolCalls.find(tc => {
        if (tc.name !== 'get_my_location' || !tc.result) return false;
        const r = typeof tc.result === 'string' ? (() => { try { return JSON.parse(tc.result); } catch(e) { return null; } })() : tc.result;
        return r && r.need_location;
    });
    if (!needLoc) return;
    const cached = (typeof needLoc.result === 'object' && needLoc.result)
        ? (needLoc.result.cached_address || '')
        : '';

    // 若发消息时已预取到实时位置：行程规划中不抢先出图（等路线/景点数据再画）
    if (_lastRealtimeAddr) {
        const addr = _lastRealtimeAddr;
        if (_lastRealtimePos && !isProcessing) {
            initMap(_lastRealtimePos);
            addCurrentLocationMarker(_lastRealtimePos);
        }
        // 行程规划场景下位置已注入后端，不必再插一句「告诉我去哪」
        if (!isProcessing) {
            addMessage('assistant', `📍 已获取你的**实时位置**：\n\n**${addr}**\n\n告诉我你想去哪里玩，我来帮你规划～`);
        }
        _lastRealtimeAddr = '';
        return;
    }

    if (!navigator.geolocation) {
        addMessage('assistant', cached
            ? `浏览器不支持定位。上次记录的位置是：**${cached}**`
            : '你的浏览器不支持定位，请直接告诉我你所在的城市～');
        return;
    }
    // 优先申请实时位置
    navigator.geolocation.getCurrentPosition(
        pos => {
            amapRegeo(pos.coords.longitude, pos.coords.latitude)
                .then(data => {
                    if (data.status === '1' && data.regeocode) {
                        const addr = data.regeocode.formatted_address || '';
                        if (addr) {
                            apiFetch('/api/save-location', {
                                method: 'POST',
                                headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({ address: addr })
                            }).catch(()=>{});
                            const posArr = [pos.coords.longitude, pos.coords.latitude];
                            // 规划进行中不抢先出图；仅「我在哪」等空闲场景展示定位
                            if (!isProcessing) {
                                initMap(posArr);
                                addCurrentLocationMarker(posArr);
                                addMessage('assistant', `📍 已获取你的**实时位置**：\n\n**${addr}**\n\n告诉我你想去哪里玩，我来帮你规划～`);
                            }
                            return;
                        }
                    }
                    addMessage('assistant', cached
                        ? `实时定位解析失败。上次记录的位置是：**${cached}**`
                        : '定位成功但地址解析失败，请告诉我你所在的城市～');
                }).catch(() => {
                    addMessage('assistant', cached
                        ? `地址解析失败。上次记录的位置是：**${cached}**`
                        : '地址解析失败，请告诉我你所在的城市～');
                });
        },
        () => {
            addMessage('assistant', cached
                ? `定位权限未开启或获取失败😢 上次记录的位置是：**${cached}**\n\n也可以直接说「我在佛山」`
                : '定位失败了😢 请允许浏览器定位权限，或直接告诉我你所在的城市，比如「我在佛山」');
        },
        { timeout: 12000, enableHighAccuracy: true, maximumAge: 0 }
    );
}
