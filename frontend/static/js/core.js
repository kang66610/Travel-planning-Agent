/* core: config / particles / md / shared state / apiFetch */
/* ═══════════════════════════════════════
   天机 · Celestial Observatory JS
   ═══════════════════════════════════════ */

// ═══ Config ═══
const WEATHER_ICONS = {
    '晴': '☀️', '多云': '⛅', '阴': '☁️', '小雨': '🌦️', '中雨': '🌧️',
    '大雨': '🌧️', '暴雨': '⛈️', '雷阵雨': '⛈️', '小雪': '🌨️', '中雪': '❄️',
    '大雪': '❄️', '雾': '🌫️', '霾': '😷', '沙尘暴': '🌪️', '阵雨': '🌦️',
    '雨夹雪': '🌨️', '冻雨': '🧊', '浮尘': '🌫️', '扬沙': '🌪️'
};
// 高德 Web Key 不下发前端；逆地理走后端代理 /api/amap/regeo
const gaodeJSKey = (window.APP_CONFIG && window.APP_CONFIG.gaodeJsKey) || '';
function amapRegeo(lng, lat) {
    return apiFetch(`/api/amap/regeo?location=${encodeURIComponent(lng + ',' + lat)}`)
        .then(r => r.json());
}

const AQI_COLORS = [
    [0, '#34d399'], [50, '#34d399'], [100, '#fbbf24'],
    [150, '#f97316'], [200, '#ef4444'], [300, '#9333ea']
];

// ═══ Clock ═══
function updateClock() {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, '0');
    const mm = String(now.getMinutes()).padStart(2, '0');
    const ss = String(now.getSeconds()).padStart(2, '0');
    document.getElementById('clockDisplay').textContent = `${hh}:${mm}:${ss}`;
    const y = now.getFullYear(), mo = now.getMonth()+1, d = now.getDate();
    const weekdays = ['日','一','二','三','四','五','六'];
    document.getElementById('dateDisplay').textContent =
        `${y}年${mo}月${d}日 · 周${weekdays[now.getDay()]}`;
}
setInterval(updateClock, 1000);
updateClock();

// ═══ Canvas: Ambient Particles ═══
const canvas = document.getElementById('weatherCanvas');
const ctx = canvas.getContext('2d');
let particles = [];
let currentWeatherType = 'clear';

function resizeCanvas() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
}
resizeCanvas();
window.addEventListener('resize', resizeCanvas);

class Particle {
    constructor(type) {
        this.type = type;
        this.reset();
    }
    reset() {
        this.x = Math.random() * canvas.width;
        this.y = Math.random() * canvas.height;
        this.size = Math.random() * 2 + 0.5;
        this.speedY = Math.random() * 0.5 + 0.1;
        this.speedX = (Math.random() - 0.5) * 0.3;
        this.opacity = Math.random() * 0.4 + 0.1;
        this.life = 1;
        if (this.type === 'rain') {
            this.speedY = Math.random() * 4 + 3;
            this.speedX = Math.random() - 0.5;
            this.size = Math.random() * 1.5 + 0.5;
            this.length = Math.random() * 12 + 6;
        } else if (this.type === 'snow') {
            this.speedY = Math.random() * 1 + 0.3;
            this.speedX = Math.sin(this.x * 0.01) * 0.5;
            this.size = Math.random() * 3 + 1;
            this.wobble = Math.random() * Math.PI * 2;
        } else if (this.type === 'firefly') {
            this.speedY = (Math.random() - 0.5) * 0.3;
            this.speedX = (Math.random() - 0.5) * 0.3;
            this.size = Math.random() * 2.5 + 1;
            this.pulse = Math.random() * Math.PI * 2;
            // 琥珀为主，点缀靛蓝/紫/天蓝
            const palette = ['251, 191, 36', '251, 191, 36', '129, 140, 248', '167, 139, 250', '56, 189, 248'];
            this.rgb = palette[Math.floor(Math.random() * palette.length)];
        }
    }
    update() {
        this.x += this.speedX;
        this.y += this.speedY;
        if (this.type === 'snow') {
            this.wobble += 0.02;
            this.x += Math.sin(this.wobble) * 0.3;
        }
        if (this.type === 'firefly') {
            this.pulse += 0.03;
            this.opacity = 0.15 + Math.sin(this.pulse) * 0.15;
        }
        if (this.y > canvas.height + 20 || this.x < -20 || this.x > canvas.width + 20) {
            this.reset();
            this.y = -10;
        }
    }
    draw() {
        ctx.save();
        if (this.type === 'rain') {
            ctx.strokeStyle = `rgba(120, 180, 255, ${this.opacity})`;
            ctx.lineWidth = this.size;
            ctx.beginPath();
            ctx.moveTo(this.x, this.y);
            ctx.lineTo(this.x + this.speedX * 2, this.y + this.length);
            ctx.stroke();
        } else if (this.type === 'snow') {
            ctx.fillStyle = `rgba(220, 230, 255, ${this.opacity})`;
            ctx.beginPath();
            ctx.arc(this.x, this.y, this.size, 0, Math.PI * 2);
            ctx.fill();
        } else if (this.type === 'firefly') {
            const rgb = this.rgb || '251, 191, 36';
            ctx.fillStyle = `rgba(${rgb}, ${this.opacity})`;
            ctx.shadowBlur = 15;
            ctx.shadowColor = `rgba(${rgb}, 0.4)`;
            ctx.beginPath();
            ctx.arc(this.x, this.y, this.size, 0, Math.PI * 2);
            ctx.fill();
        } else {
            ctx.fillStyle = `rgba(129, 140, 248, ${this.opacity})`;
            ctx.beginPath();
            ctx.arc(this.x, this.y, this.size, 0, Math.PI * 2);
            ctx.fill();
        }
        ctx.restore();
    }
}

function initParticles(type) {
    currentWeatherType = type;
    particles = [];
    const count = type === 'rain' ? 120 : type === 'snow' ? 80 : type === 'firefly' ? 40 : 50;
    for (let i = 0; i < count; i++) {
        particles.push(new Particle(type));
    }
}

// ═══ 流星 ═══
const meteors = [];
let nextMeteorAt = performance.now() + 2500;

function spawnMeteor() {
    const fromLeft = Math.random() < 0.5;
    meteors.push({
        x: fromLeft
            ? Math.random() * canvas.width * 0.35
            : canvas.width * 0.65 + Math.random() * canvas.width * 0.35,
        y: -20 + Math.random() * canvas.height * 0.3,
        vx: (fromLeft ? 1 : -1) * (5.5 + Math.random() * 4),
        vy: 3 + Math.random() * 2.5,
        life: 1,
        decay: 0.011 + Math.random() * 0.008,
    });
}

function updateMeteors(now) {
    // 雨雪天气不出现流星
    if (currentWeatherType === 'rain' || currentWeatherType === 'snow') {
        meteors.length = 0;
        return;
    }
    if (now >= nextMeteorAt) {
        spawnMeteor();
        nextMeteorAt = now + 4000 + Math.random() * 5000;
    }
    const dim = document.documentElement.getAttribute('data-theme') === 'light' ? 0.4 : 1;
    ctx.save();
    for (let i = meteors.length - 1; i >= 0; i--) {
        const m = meteors[i];
        m.x += m.vx; m.y += m.vy; m.life -= m.decay;
        if (m.life <= 0 || m.y > canvas.height + 80 || m.x < -140 || m.x > canvas.width + 140) {
            meteors.splice(i, 1);
            continue;
        }
        const speed = Math.hypot(m.vx, m.vy);
        const tail = 95 * m.life;
        const tx = m.x - (m.vx / speed) * tail;
        const ty = m.y - (m.vy / speed) * tail;
        const grad = ctx.createLinearGradient(m.x, m.y, tx, ty);
        grad.addColorStop(0, `rgba(255, 255, 255, ${0.75 * m.life * dim})`);
        grad.addColorStop(0.25, `rgba(196, 208, 255, ${0.32 * m.life * dim})`);
        grad.addColorStop(1, 'rgba(196, 208, 255, 0)');
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1.6;
        ctx.lineCap = 'round';
        ctx.beginPath();
        ctx.moveTo(m.x, m.y);
        ctx.lineTo(tx, ty);
        ctx.stroke();
        // 头部亮点
        ctx.fillStyle = `rgba(255, 255, 255, ${0.85 * m.life * dim})`;
        ctx.shadowBlur = 8;
        ctx.shadowColor = 'rgba(255, 255, 255, 0.55)';
        ctx.beginPath();
        ctx.arc(m.x, m.y, 1.6, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;
    }
    ctx.restore();
}

function animateParticles() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    // 萤火虫之间绘制极淡的星座连线
    if (currentWeatherType === 'firefly' && particles.length > 1) {
        const LINK_DIST = 130;
        ctx.save();
        for (let i = 0; i < particles.length; i++) {
            for (let j = i + 1; j < particles.length; j++) {
                const a = particles[i], b = particles[j];
                const dx = a.x - b.x, dy = a.y - b.y;
                const d2 = dx * dx + dy * dy;
                if (d2 < LINK_DIST * LINK_DIST) {
                    const alpha = (1 - Math.sqrt(d2) / LINK_DIST) * 0.055;
                    ctx.strokeStyle = `rgba(129, 140, 248, ${alpha})`;
                    ctx.lineWidth = 0.6;
                    ctx.beginPath();
                    ctx.moveTo(a.x, a.y);
                    ctx.lineTo(b.x, b.y);
                    ctx.stroke();
                }
            }
        }
        ctx.restore();
    }
    particles.forEach(p => { p.update(); p.draw(); });
    updateMeteors(performance.now());
    requestAnimationFrame(animateParticles);
}

initParticles('firefly');
animateParticles();

// ═══ 环境光斑鼠标视差 ═══
(function orbParallax() {
    const orbs = document.querySelectorAll('.ambient-orb');
    if (!orbs.length) return;
    let tx = 0, ty = 0, px = 0, py = 0;
    window.addEventListener('mousemove', (e) => {
        tx = e.clientX / window.innerWidth - 0.5;
        ty = e.clientY / window.innerHeight - 0.5;
    });
    (function loop() {
        px += (tx - px) * 0.03;
        py += (ty - py) * 0.03;
        orbs.forEach((o, i) => {
            const depth = (i + 1) * 12;
            o.style.translate = `${(-px * depth).toFixed(1)}px ${(-py * depth).toFixed(1)}px`;
        });
        requestAnimationFrame(loop);
    })();
})();

function updateParticlesForWeather(weather) {
    if (!weather) return;
    let type = 'firefly';
    if (weather.includes('雨') || weather.includes('阵雨')) type = 'rain';
    else if (weather.includes('雪')) type = 'snow';
    else if (weather.includes('晴')) type = 'firefly';
    else type = 'clear';
    if (type !== currentWeatherType) initParticles(type);
}

// ═══ Hero 天气卡片：半透明动态天气特效 ═══
let _heroWxRaf = 0;
let _heroWxStop = null;

function classifyHeroWeather(weather) {
    const w = weather || '';
    if (/雷|暴雨|雷阵雨/.test(w)) return 'wx-thunder';
    if (/雪|雨夹雪/.test(w)) return 'wx-snow';
    if (/雨|阵雨|冻雨/.test(w)) return 'wx-rain';
    if (/沙|扬沙|沙尘|浮尘/.test(w)) return 'wx-dust';
    if (/雾|霾/.test(w)) return 'wx-fog';
    if (/阴|多云|云/.test(w) && !/^晴$/.test(w)) return 'wx-cloudy';
    if (/晴/.test(w)) return 'wx-sunny';
    return 'wx-clear';
}

function stopHeroWeatherFx() {
    if (_heroWxRaf) {
        cancelAnimationFrame(_heroWxRaf);
        _heroWxRaf = 0;
    }
    if (typeof _heroWxStop === 'function') {
        _heroWxStop();
        _heroWxStop = null;
    }
}

function mountHeroWeatherFx() {
    stopHeroWeatherFx();
    const card = dashboardContent && dashboardContent.querySelector('.hero-weather');
    if (!card) return;
    const canvas = card.querySelector('.hero-wx-canvas');
    if (!canvas) return;
    // 系统开启「减少动态效果」时仅保留主题底色，不跑粒子动画
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        canvas.style.display = 'none';
        return;
    }
    canvas.style.display = '';
    const ctx2 = canvas.getContext('2d');
    const weather = card.dataset.weather || '';
    const kind = classifyHeroWeather(weather).replace('wx-', '');

    const resize = () => {
        const rect = card.getBoundingClientRect();
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.max(1, Math.floor(rect.width * dpr));
        canvas.height = Math.max(1, Math.floor(rect.height * dpr));
        ctx2.setTransform(dpr, 0, 0, dpr, 0, 0);
        canvas._cssW = rect.width;
        canvas._cssH = rect.height;
    };
    resize();

    const W = () => canvas._cssW || card.clientWidth;
    const H = () => canvas._cssH || card.clientHeight;

    let parts = [];
    let t = 0;
    let flashTimer = 0;

    const spawn = (n, factory) => {
        parts = [];
        for (let i = 0; i < n; i++) parts.push(factory(i));
    };

    if (kind === 'rain' || kind === 'thunder') {
        const heavy = /暴|大|雷/.test(weather);
        spawn(heavy ? 70 : 45, () => ({
            x: Math.random() * W(),
            y: Math.random() * H(),
            len: 8 + Math.random() * (heavy ? 16 : 10),
            speed: (heavy ? 7 : 4.5) + Math.random() * 4,
            drift: -0.6 + Math.random() * 0.4,
            w: 0.8 + Math.random() * 1.2,
            a: 0.25 + Math.random() * 0.35,
        }));
    } else if (kind === 'snow') {
        spawn(40, () => ({
            x: Math.random() * W(),
            y: Math.random() * H(),
            r: 1.2 + Math.random() * 2.8,
            speed: 0.4 + Math.random() * 1.1,
            wobble: Math.random() * Math.PI * 2,
            wobbleSp: 0.015 + Math.random() * 0.02,
            a: 0.35 + Math.random() * 0.4,
        }));
    } else if (kind === 'sunny') {
        spawn(18, () => ({
            x: Math.random() * W(),
            y: Math.random() * H() * 0.7,
            r: 1 + Math.random() * 2,
            pulse: Math.random() * Math.PI * 2,
            sp: 0.02 + Math.random() * 0.03,
            a: 0.15 + Math.random() * 0.25,
            vx: (Math.random() - 0.5) * 0.25,
            vy: (Math.random() - 0.5) * 0.2,
        }));
    } else if (kind === 'cloudy') {
        spawn(5, (i) => ({
            x: (i / 5) * W() + Math.random() * 40,
            y: 10 + Math.random() * H() * 0.45,
            rx: 50 + Math.random() * 70,
            ry: 18 + Math.random() * 22,
            vx: 0.15 + Math.random() * 0.25,
            a: 0.08 + Math.random() * 0.1,
        }));
    } else if (kind === 'fog') {
        spawn(4, (i) => ({
            x: Math.random() * W(),
            y: (i / 4) * H(),
            rx: W() * 0.45,
            ry: 30 + Math.random() * 40,
            vx: 0.08 + Math.random() * 0.12,
            a: 0.1 + Math.random() * 0.08,
            phase: Math.random() * Math.PI * 2,
        }));
    } else if (kind === 'dust') {
        spawn(35, () => ({
            x: Math.random() * W(),
            y: Math.random() * H(),
            r: 0.8 + Math.random() * 2,
            vx: 0.4 + Math.random() * 0.8,
            vy: -0.15 + Math.random() * 0.3,
            a: 0.15 + Math.random() * 0.25,
        }));
    } else {
        spawn(12, () => ({
            x: Math.random() * W(),
            y: Math.random() * H(),
            r: 0.8 + Math.random() * 1.5,
            vx: (Math.random() - 0.5) * 0.2,
            vy: (Math.random() - 0.5) * 0.2,
            a: 0.12 + Math.random() * 0.15,
            pulse: Math.random() * Math.PI * 2,
        }));
    }

    const onResize = () => resize();
    window.addEventListener('resize', onResize);
    _heroWxStop = () => window.removeEventListener('resize', onResize);

    const draw = () => {
        const w = W(), h = H();
        ctx2.clearRect(0, 0, w, h);
        t += 1;

        if (kind === 'rain' || kind === 'thunder') {
            for (const p of parts) {
                p.y += p.speed;
                p.x += p.drift;
                if (p.y > h + 20) {
                    p.y = -p.len;
                    p.x = Math.random() * w;
                }
                if (p.x < -10) p.x = w + 10;
                ctx2.strokeStyle = `rgba(160, 210, 255, ${p.a})`;
                ctx2.lineWidth = p.w;
                ctx2.lineCap = 'round';
                ctx2.beginPath();
                ctx2.moveTo(p.x, p.y);
                ctx2.lineTo(p.x + p.drift * 3, p.y + p.len);
                ctx2.stroke();
            }
            if (kind === 'thunder') {
                flashTimer--;
                if (flashTimer <= 0 && Math.random() < 0.008) {
                    flashTimer = 4 + Math.floor(Math.random() * 4);
                    card.classList.add('wx-flash');
                }
                if (flashTimer === 1) card.classList.remove('wx-flash');
                if (flashTimer > 0) {
                    ctx2.fillStyle = `rgba(255,255,255,${0.06 + flashTimer * 0.03})`;
                    ctx2.fillRect(0, 0, w, h);
                }
            }
        } else if (kind === 'snow') {
            for (const p of parts) {
                p.wobble += p.wobbleSp;
                p.y += p.speed;
                p.x += Math.sin(p.wobble) * 0.6;
                if (p.y > h + 10) {
                    p.y = -5;
                    p.x = Math.random() * w;
                }
                ctx2.fillStyle = `rgba(240, 248, 255, ${p.a})`;
                ctx2.beginPath();
                ctx2.arc(p.x, p.y, p.r, 0, Math.PI * 2);
                ctx2.fill();
            }
        } else if (kind === 'sunny') {
            // 右上角柔和光晕
            const gx = w * 0.82, gy = h * 0.18;
            const grd = ctx2.createRadialGradient(gx, gy, 4, gx, gy, Math.max(w, h) * 0.35);
            grd.addColorStop(0, 'rgba(251, 191, 36, 0.28)');
            grd.addColorStop(0.45, 'rgba(251, 191, 36, 0.08)');
            grd.addColorStop(1, 'rgba(251, 191, 36, 0)');
            ctx2.fillStyle = grd;
            ctx2.fillRect(0, 0, w, h);
            for (const p of parts) {
                p.pulse += p.sp;
                p.x += p.vx;
                p.y += p.vy;
                if (p.x < 0 || p.x > w) p.vx *= -1;
                if (p.y < 0 || p.y > h) p.vy *= -1;
                const a = p.a * (0.6 + 0.4 * Math.sin(p.pulse));
                ctx2.fillStyle = `rgba(253, 224, 71, ${a})`;
                ctx2.beginPath();
                ctx2.arc(p.x, p.y, p.r, 0, Math.PI * 2);
                ctx2.fill();
            }
        } else if (kind === 'cloudy') {
            for (const p of parts) {
                p.x += p.vx;
                if (p.x - p.rx > w) p.x = -p.rx;
                ctx2.fillStyle = `rgba(203, 213, 225, ${p.a})`;
                ctx2.beginPath();
                ctx2.ellipse(p.x, p.y, p.rx, p.ry, 0, 0, Math.PI * 2);
                ctx2.fill();
                ctx2.beginPath();
                ctx2.ellipse(p.x + p.rx * 0.35, p.y + 6, p.rx * 0.7, p.ry * 0.85, 0, 0, Math.PI * 2);
                ctx2.fill();
            }
        } else if (kind === 'fog') {
            for (const p of parts) {
                p.phase += 0.008;
                p.x += p.vx;
                if (p.x - p.rx > w) p.x = -p.rx;
                const a = p.a * (0.75 + 0.25 * Math.sin(p.phase));
                ctx2.fillStyle = `rgba(226, 232, 240, ${a})`;
                ctx2.beginPath();
                ctx2.ellipse(p.x, p.y + Math.sin(p.phase) * 6, p.rx, p.ry, 0, 0, Math.PI * 2);
                ctx2.fill();
            }
        } else if (kind === 'dust') {
            for (const p of parts) {
                p.x += p.vx;
                p.y += p.vy;
                if (p.x > w + 10) {
                    p.x = -5;
                    p.y = Math.random() * h;
                }
                ctx2.fillStyle = `rgba(217, 119, 6, ${p.a})`;
                ctx2.beginPath();
                ctx2.arc(p.x, p.y, p.r, 0, Math.PI * 2);
                ctx2.fill();
            }
        } else {
            for (const p of parts) {
                p.pulse += 0.025;
                p.x += p.vx;
                p.y += p.vy;
                if (p.x < 0 || p.x > w) p.vx *= -1;
                if (p.y < 0 || p.y > h) p.vy *= -1;
                ctx2.fillStyle = `rgba(129, 140, 248, ${p.a * (0.5 + 0.5 * Math.sin(p.pulse))})`;
                ctx2.beginPath();
                ctx2.arc(p.x, p.y, p.r, 0, Math.PI * 2);
                ctx2.fill();
            }
        }

        _heroWxRaf = requestAnimationFrame(draw);
    };
    _heroWxRaf = requestAnimationFrame(draw);
}

// ═══ Markdown parser ═══
function md(text) {
    if (!text) return '';
    // 过滤 MiMo 模型可能输出的 XML 工具调用文本
    text = text.replace(/<tool_call>[\s\S]*?<\/tool_call>/g, '')
               .replace(/<tool_call>[\s\S]*?<\/tool_call>/g, '')
               .replace(/<function=[\s\S]*?<\/function>/g, '')
               .trim();
    if (!text) return '';
    // Escape HTML
    let s = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

    // Code blocks first
    s = s.replace(/```(\w*)\n?([\s\S]*?)```/g, (_, lang, code) => `<pre><code>${code.trim()}</code></pre>`);

    const lines = s.split('\n');
    let html = '';
    let inTable = false;
    let inList = false;
    let listType = '';

    for (let i = 0; i < lines.length; i++) {
        let line = lines[i];

        // Horizontal rule
        if (/^---+$/.test(line.trim()) || /^\*\*\*+$/.test(line.trim())) {
            if (inList) { html += `</${listType}>`; inList = false; }
            if (inTable) { html += '</table>'; inTable = false; }
            html += '<hr>';
            continue;
        }

        // Headers
        const hMatch = line.match(/^(#{1,6})\s+(.+)/);
        if (hMatch) {
            if (inList) { html += `</${listType}>`; inList = false; }
            if (inTable) { html += '</table>'; inTable = false; }
            const level = hMatch[1].length;
            html += `<h${level}>${inline(hMatch[2])}</h${level}>`;
            continue;
        }

        // Table
        if (line.trim().startsWith('|') && line.trim().endsWith('|')) {
            if (inList) { html += `</${listType}>`; inList = false; }
            // Skip separator row
            if (/^\|[\s\-:|]+\|$/.test(line.trim())) continue;
            const cells = line.trim().slice(1, -1).split('|').map(c => c.trim());
            if (!inTable) { html += '<table>'; inTable = true; }
            const tag = i === 0 || (i > 0 && !lines[i-1].trim().startsWith('|')) ? 'th' : 'td';
            html += '<tr>' + cells.map(c => `<${tag}>${inline(c)}</${tag}>`).join('') + '</tr>';
            continue;
        } else if (inTable) {
            html += '</table>';
            inTable = false;
        }

        // List items
        const liMatch = line.match(/^(\s*)([-*+]|\d+\.)\s+(.*)/);
        if (liMatch) {
            if (inTable) { html += '</table>'; inTable = false; }
            const newType = /^\d+\./.test(liMatch[2]) ? 'ol' : 'ul';
            if (!inList || listType !== newType) {
                if (inList) html += `</${listType}>`;
                html += `<${newType}>`;
                inList = true;
                listType = newType;
            }
            html += `<li>${inline(liMatch[3])}</li>`;
            continue;
        } else if (inList) {
            html += `</${listType}>`;
            inList = false;
        }

        // Empty line
        if (line.trim() === '') {
            html += '<br>';
            continue;
        }

        // Normal text
        html += inline(line) + '<br>';
    }

    if (inList) html += `</${listType}>`;
    if (inTable) html += '</table>';
    return html;
}

function inline(text) {
    return text
        .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.+?)\*/g, '<em>$1</em>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
}

// ═══ DOM refs ═══
const chatMessages = document.getElementById('chatMessages');
const chatInput = document.getElementById('chatInput');
const btnSend = document.getElementById('btnSend');
const btnStop = document.getElementById('btnStop');
const btnClear = document.getElementById('btnClear');
const btnNewChat = document.getElementById('btnNewChat');
const sessionList = document.getElementById('sessionList');
const thinkingIndicator = document.getElementById('thinkingIndicator');
const emptyState = document.getElementById('emptyState');

// 流式自动贴底：用户上翻阅读历史时不强制拉回
let _chatPinnedToBottom = true;
chatMessages.addEventListener('scroll', () => {
    const gap = chatMessages.scrollHeight - chatMessages.scrollTop - chatMessages.clientHeight;
    _chatPinnedToBottom = gap < 80;
}, { passive: true });
function scrollChatToBottom(force = false) {
    if (force || _chatPinnedToBottom) {
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }
}
const dashboardContent = document.getElementById('dashboardContent');

let isProcessing = false;
let currentSessionId = null;
let currentAbortController = null;
let lastUserQuery = '';
let _allSessionsCache = [];
let _sessionSearchQuery = '';
let _authTab = 'login';
let _authUser = { username: null, is_anonymous: true };

/** 统一带 Cookie，保证多用户隔离 */
function apiFetch(url, options = {}) {
    const opts = { credentials: 'same-origin', ...options };
    if (opts.headers) {
        opts.headers = { ...opts.headers };
    }
    return fetch(url, opts);
}

function _escHtml(s) {
    return String(s ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

