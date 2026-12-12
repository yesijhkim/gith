/* 인터넷 없이 그리는 작은 SVG 차트 (막대·묶음 막대·선). 색은 CSS 변수(--s1…)를 씀 */
const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const won = (n) => (n < 0 ? "-" : "") + Math.abs(Math.round(n)).toLocaleString("ko-KR") + "원";
  const short = (n) => {
    const a = Math.abs(n), s = n < 0 ? "-" : "";
    if (a >= 1e8) return s + (a / 1e8).toFixed(a >= 1e9 ? 0 : 1) + "억";
    if (a >= 1e4) return s + Math.round(a / 1e4).toLocaleString("ko-KR") + "만";
    return s + Math.round(a).toLocaleString("ko-KR");
  };
  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function nice(max) {
    if (max <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(max)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= max) return m * p;
    return 10 * p;
  }
  function tipper(host) {
    let t = host.querySelector(".tip");
    if (!t) { t = document.createElement("div"); t.className = "tip hidden"; host.appendChild(t); }
    return {
      show(x, y, html) { t.innerHTML = html; t.style.left = x + "px"; t.style.top = y + "px"; t.classList.remove("hidden"); },
      hide() { t.classList.add("hidden"); },
    };
  }
  // 위쪽만 둥근 막대 경로 (아래는 기준선에 붙음)
  function barPath(x, y, w, h, r) {
    r = Math.min(r, w / 2, Math.abs(h));
    if (h <= 0) return "";
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }
  function barPathH(x, y, w, h, r) {
    r = Math.min(r, h / 2, w);
    if (w <= 0) return "";
    return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
  }

  /* 가로 막대: items [{label, value, note, onClick}] */
  function hbars(host, items, opt = {}) {
    host.innerHTML = "";
    if (!items.length) { host.innerHTML = "<p class='muted small'>표시할 지출이 없습니다</p>"; return; }
    const W = host.clientWidth || 520, rowH = 30, labW = Math.min(150, W * 0.34), valW = 96;
    const H = items.length * rowH + 6;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opt.aria || "막대 그래프" }, host);
    const max = Math.max(...items.map((d) => Math.abs(d.value)), 1);
    const tip = tipper(host);
    items.forEach((d, i) => {
      const y = i * rowH + 4, bw = Math.max(2, (Math.max(d.value, 0) / max) * (W - labW - valW - 8));
      const g = el("g", { class: "bar-row", style: d.onClick ? "cursor:pointer" : "" }, svg);
      const lab = el("text", { x: labW - 8, y: y + 15, "text-anchor": "end", class: "lbl" }, g);
      const mx = Math.max(4, Math.floor((labW - 10) / 12)); lab.textContent = d.label.length > mx ? d.label.slice(0, mx - 1) + "…" : d.label;
      el("path", { d: barPathH(labW, y + 5, bw, 14, 4), fill: d.color || "var(--s1)" }, g);
      const v = el("text", { x: labW + bw + 6, y: y + 15 }, g);
      v.textContent = short(d.value);
      el("rect", { x: 0, y, width: W, height: rowH, fill: "transparent" }, g);
      g.addEventListener("mousemove", (e) => {
        const r = host.getBoundingClientRect();
        tip.show(e.clientX - r.left, e.clientY - r.top, `<b>${d.label}</b><br>${won(d.value)}${d.note ? "<br>" + d.note : ""}`);
      });
      g.addEventListener("mouseleave", tip.hide);
      if (d.onClick) g.addEventListener("click", d.onClick);
    });
  }

  /* 묶음 세로 막대: cats [라벨], series [{name, color, values}] — 같은 단위(원), 한 축 */
  function groupBars(host, cats, series, opt = {}) {
    host.innerHTML = "";
    const W = host.clientWidth || 800, H = opt.height || 240, L = 46, B = 24, T = 10;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opt.aria || "묶음 막대 그래프" }, host);
    const vals = series.flatMap((s) => s.values);
    const max = nice(Math.max(...vals, 1)), min = Math.min(0, ...vals);
    const lo = min < 0 ? -nice(-min) : 0;
    const y = (v) => T + (H - T - B) * (1 - (v - lo) / (max - lo));
    const grid = el("g", { class: "grid" }, svg);
    for (let i = 0; i <= 4; i++) {
      const v = lo + ((max - lo) * i) / 4, yy = y(v);
      el("line", { x1: L, x2: W, y1: yy, y2: yy }, grid);
      const tx = el("text", { x: L - 6, y: yy + 4, "text-anchor": "end" }, svg);
      tx.textContent = short(v);
    }
    el("line", { x1: L, x2: W, y1: y(0), y2: y(0), class: "axis" }, svg);
    const n = cats.length, slot = (W - L) / n, gap = 2;
    const bw = Math.max(3, Math.min(22, (slot * 0.7 - gap * (series.length - 1)) / series.length));
    const tip = tipper(host);
    cats.forEach((c, i) => {
      const x0 = L + slot * i + (slot - (bw * series.length + gap * (series.length - 1))) / 2;
      const g = el("g", { style: opt.onClick ? "cursor:pointer" : "" }, svg);
      series.forEach((s, k) => {
        const v = s.values[i] || 0, x = x0 + k * (bw + gap);
        if (v >= 0) el("path", { d: barPath(x, y(v), bw, y(0) - y(v), 4), fill: s.color }, g);
        else el("rect", { x, y: y(0), width: bw, height: y(v) - y(0), fill: s.color, rx: 2 }, g);
      });
      const tx = el("text", { x: L + slot * i + slot / 2, y: H - 6, "text-anchor": "middle", class: opt.active === i ? "lbl" : "" }, svg);
      tx.textContent = slot < 34 ? c.replace(/월$/, "") : c;
      if (opt.active === i) tx.setAttribute("font-weight", "700");
      el("rect", { x: L + slot * i, y: T, width: slot, height: H - T - B, fill: "transparent" }, g);
      g.addEventListener("mousemove", (e) => {
        const r = host.getBoundingClientRect();
        tip.show(e.clientX - r.left, e.clientY - r.top, `<b>${c}</b><br>` + series.map((s) => `${s.name} ${won(s.values[i] || 0)}`).join("<br>") + (opt.extra ? opt.extra(i) : ""));
      });
      g.addEventListener("mouseleave", tip.hide);
      if (opt.onClick) g.addEventListener("click", () => opt.onClick(i));
    });
  }

  /* 선 + 표시점: pts [{label, value}], marks [{i, color, text}] */
  function line(host, pts, marks, opt = {}) {
    host.innerHTML = "";
    if (pts.length < 2) { host.innerHTML = "<p class='muted small'>잔액 정보가 있는 통장 내역이 부족합니다 (우리은행·카카오뱅크 내역을 넣으면 보입니다)</p>"; return; }
    const W = host.clientWidth || 520, H = opt.height || 220, L = 46, B = 24, T = 10, R = 8;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opt.aria || "선 그래프" }, host);
    const vs = pts.map((p) => p.value);
    const max = nice(Math.max(...vs, 1)), lo = Math.min(0, ...vs) < 0 ? -nice(-Math.min(...vs)) : 0;
    const x = (i) => L + ((W - L - R) * i) / (pts.length - 1);
    const y = (v) => T + (H - T - B) * (1 - (v - lo) / (max - lo));
    const grid = el("g", { class: "grid" }, svg);
    for (let i = 0; i <= 4; i++) {
      const v = lo + ((max - lo) * i) / 4;
      el("line", { x1: L, x2: W - R, y1: y(v), y2: y(v) }, grid);
      el("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = short(v);
    }
    el("line", { x1: L, x2: W - R, y1: y(0), y2: y(0), class: "axis" }, svg);
    const step = Math.ceil(pts.length / 6);
    pts.forEach((p, i) => { if (i % step === 0) el("text", { x: x(i), y: H - 6, "text-anchor": "middle" }, svg).textContent = p.label; });
    el("path", { d: pts.map((p, i) => (i ? "L" : "M") + x(i) + "," + y(p.value)).join(""), fill: "none", stroke: "var(--s1)", "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    (marks || []).forEach((m) => el("circle", { cx: x(m.i), cy: y(pts[m.i].value), r: 5, fill: m.color, stroke: "var(--surface)", "stroke-width": 2 }, svg));
    const tip = tipper(host), cross = el("line", { y1: T, y2: H - B, stroke: "var(--axis)", "stroke-dasharray": "3 3", class: "hidden" }, svg);
    const hit = el("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (e) => {
      const r = svg.getBoundingClientRect(), sx = ((e.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(pts.length - 1, Math.round(((sx - L) / (W - L - R)) * (pts.length - 1))));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.classList.remove("hidden");
      const hr = host.getBoundingClientRect();
      tip.show(e.clientX - hr.left, (y(pts[i].value) / H) * r.height, `<b>${pts[i].full || pts[i].label}</b><br>잔액 ${won(pts[i].value)}` + (pts[i].note || ""));
    });
    hit.addEventListener("mouseleave", () => { tip.hide(); cross.classList.add("hidden"); });
  }
  return { hbars, groupBars, line, won, short };
})();
