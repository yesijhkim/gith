/* 개인 가계부 화면 */
const $ = (i) => document.getElementById(i);
const won = Charts.won, short = Charts.short;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ST = { month: null, ov: null, meta: null, leakFilter: "open", dict: null, dictDirty: false, views: { acct: "chart", year: "chart" }, monthRows: null };

async function api(url, body, headers) {
  const opt = body === undefined ? {} : { method: "POST", headers: Object.assign({ "X-App": "1" }, headers || { "Content-Type": "application/json" }),
    body: body instanceof Blob || body instanceof ArrayBuffer ? body : JSON.stringify(body) };
  let r;
  try { r = await fetch(url, opt); } catch (e) { toast("가계부 프로그램에 연결할 수 없습니다 (PC에서 꺼졌는지 확인)"); throw e; }
  const j = await r.json().catch(() => ({ error: "응답을 읽을 수 없습니다" }));
  if (r.status === 401 && j.login) { location.href = "/login"; throw new Error("login"); }
  if (j.kind) showStoreError(j);
  return j;
}
function toast(msg, ms = 3500) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}
function saveMsg(r) {
  if (!r) return;
  if (r.error) { toast(r.error, 6000); return; }
  if (r.saved === false) {
    // 같은 이유가 이미 위 알림줄에 떠 있으면 누를 때마다 또 띄우지 않음 (저장한 내용은 그대로 보관됨)
    if (ST.lastSaveReason === r.reason) toast("저장했습니다 (엑셀은 위 알림처럼 대기 중 — 데이터는 보관됨)", 2500);
    else toast("엑셀에 아직 저장하지 못했습니다: " + r.reason, 7000);
    ST.lastSaveReason = r.reason;
  } else if (r.saved) ST.lastSaveReason = "";
}
// 저장 결과 알림: 화면(가계부)에는 바로 적용됨 + 엑셀 파일 상태를 따로 말함
function applied(what, r) {
  if (r && r.saved === false) {
    const same = ST.lastSaveReason === r.reason; ST.lastSaveReason = r.reason;
    toast(`✓ ${what} (화면에 바로 적용·이 PC에 보관됨)\n엑셀 파일은 아직: ${same ? "위 알림줄과 같은 이유로 대기 중" : r.reason}`, same ? 4000 : 8000);
  } else { if (r && r.saved) ST.lastSaveReason = ""; toast(`✓ ${what} — 엑셀에도 저장했습니다`, 3500); }
}
function showStoreError(j) {
  const b = $("globalBanner");
  let h = `<div class="banner"><span class="icon-warn"></span><span>${esc(j.error)}</span>`;
  if (j.kind === "no_folder") h += ` <button class="btn sm" data-go="settings">설정으로</button>`;
  if (j.kind === "corrupt" && j.backups && j.backups.length) {
    h += `<span class="small">백업에서 복구: </span><select id="rbSel">${j.backups.slice(0, 20).map((b) => `<option>${esc(b.이름)}</option>`).join("")}</select><button class="btn sm" id="rbGo">복구</button>`;
  }
  b.innerHTML = h + "</div>";
  const g = $("rbGo");
  if (g) g.onclick = async () => { const r = await api("/api/restore", { name: $("rbSel").value }); if (r.ok) { toast("복구했습니다"); location.reload(); } else toast(r.error); };
}
function statusLine(s) {
  if (!s) return;
  $("status").textContent = (s.login === false ? "🔓 로그인 꺼짐(시험) · " : "") +
    (s.pending ? "⚠ 저장 대기" : (s.last_saved ? "저장됨 " + s.last_saved.slice(11, 16) : ""));
  const b = $("globalBanner");
  if (s.pending) {
    const c = s.cause;
    const cz = c ? `<div class="cause"><b>찾은 원인:</b> ${esc(c.제목)} <span class="muted">(확실함: ${esc(c.확실함)})</span><br>${esc(c.설명)}
      <ol>${(c.해결 || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ol>${c.파일 ? `<span class="muted small">자세한 보고서: ${esc(c.파일)} — 이 파일을 보내 주세요</span>` : ""}</div>`
      : (s.cause_running ? `<div class="cause muted">원인을 찾는 중입니다… (1분쯤)</div>` : "");
    b.innerHTML = `<div class="banner"><span class="icon-warn"></span><div><span>${esc(s.pending)}</span>${cz}</div> <button class="btn sm" id="flushBtn">지금 다시 저장</button></div>`;
    $("flushBtn").onclick = async () => { const r = await api("/api/flush", {}); saveMsg(r); refreshAll(); };
  } else if (!s.folder_set) {
    b.innerHTML = `<div class="banner"><span class="icon-warn"></span><span>엑셀을 저장할 일계표 폴더가 정해지지 않았습니다.</span> <button class="btn sm" data-go="settings">설정에서 정하기</button></div>`;
  } else if (!b.querySelector("#rbGo")) b.innerHTML = "";
}

/* ───────── 탭 ───────── */
function go(tab) {
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  document.querySelectorAll("main > section").forEach((s) => s.classList.toggle("hidden", s.id !== "tab-" + tab));
  history.replaceState(null, "", "#" + tab);
  ({ home: loadHome, month: loadMonth, leaks: loadLeaks, subs: loadSubs, match: loadMatch, add: loadFiles, dict: loadDict, settings: loadSettings }[tab] || (() => {}))();
}
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-tab]"); if (t && t.closest("#tabs")) { if (ST.dictDirty && !confirm("계정사전에 저장하지 않은 변경이 있습니다. 나갈까요?")) return; ST.dictDirty = false; go(t.dataset.tab); }
  const g = e.target.closest("[data-go]"); if (g) go(g.dataset.go);
  const v = e.target.closest(".viewtoggle button");
  if (v) { const grp = v.parentElement; grp.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === v)); ST.views[grp.dataset.for] = v.dataset.v; drawHome(); }
});

/* ───────── 한눈에 ───────── */
async function loadHome() {
  const ov = await api("/api/overview" + (ST.month ? "?month=" + ST.month : ""));
  ST.ov = ov; statusLine(ov.status);
  $("emptyMsg").classList.toggle("hidden", !ov.empty); $("homeBody").classList.toggle("hidden", !!ov.empty);
  if (ov.empty || ov.error) return;
  ST.month = ov.month;
  const sel = $("mSel");
  sel.innerHTML = ov.months.map((m) => `<option value="${m.key}" ${m.key === ov.month ? "selected" : ""}>${m.key.slice(0, 4)}년 ${+m.key.slice(5)}월</option>`).join("");
  $("mTitle").textContent = `${ov.month.slice(0, 4)}년 ${+ov.month.slice(5)}월`;
  $("mPeriod").textContent = `${ov.period[0]} ~ ${ov.period[1]} (${ov.basis === "급여" ? "급여일 기준" : "달력 기준"})`;
  const lb = $("leakBadge"); lb.textContent = ov.leaks_open; lb.classList.toggle("hidden", !ov.leaks_open);
  drawHome();
}
function delta(cur, prev, upBad = true) {
  if (prev == null) return "";
  const d = cur - prev; if (!d) return "전월과 같음";
  const bad = upBad ? d > 0 : d < 0;
  return `전월보다 <span class="${bad ? "neg" : "pos"}">${d > 0 ? "▲" : "▼"} ${short(Math.abs(d))}</span>`;
}
function drawHome() {
  const ov = ST.ov; if (!ov || ov.empty) return;
  const s = ov.summary, p = ov.prev || null;
  const k = (name, v, d, cls = "", id = "") => `<div class="kpi ${cls}" ${id ? `id="${id}"` : ""}><div class="k">${name}</div><div class="v">${v}</div><div class="d">${d || "&nbsp;"}</div></div>`;
  $("kpis").innerHTML =
    k("수입", won(s.수입 || 0), p ? delta(s.수입 || 0, p.수입 || 0, false) : "급여·이자 등") +
    k("지출", won(s.지출 || 0), p ? delta(s.지출 || 0, p.지출 || 0) : "") +
    k("수입 − 지출", `<span class="${(s["수입-지출"] || 0) < 0 ? "neg" : ""}">${won(s["수입-지출"] || 0)}</span>`, s.저축률 != null ? `저축률 ${s.저축률}%` : "") +
    k("고정비 / 변동비", short(s.고정비 || 0) + " / " + short(s.변동비 || 0), "고정비 = 관리비·통신·보험·구독") +
    k("주식 순투자 (제외)", won(s.순투자 || 0), `보냄 ${short(s.투자투입 || 0)} · 가져옴 ${short(s.투자회수 || 0)}`, "excl") +
    k("확인 필요", (s.확인필요건수 || 0) + "건", s.확인필요출금 ? `모르는 출금 ${short(s.확인필요출금)}` : "모르는 돈 없음", s.확인필요건수 ? "warn" : "", "kpiChk");
  const kc = $("kpiChk"); if (kc && s.확인필요건수) kc.onclick = () => go("leaks");
  // 예산
  const pc = ov.pace;
  $("paceBox").innerHTML = pc ? `<div class="banner info"><b>지출 목표 ${won(pc.예산)}</b> · 지금까지 ${won(pc.사용)} (${Math.round((pc.사용 / pc.예산) * 100)}%) · 남은 돈 <span class="${pc.남음 < 0 ? "neg" : ""}">${won(pc.남음)}</span>
    · ${pc.지난일}/${pc.일수}일 지남 → 이 속도의 적정 사용액 ${won(pc.적정사용)} ${pc.사용 > pc.적정사용 ? '<span class="neg">(빠름)</span>' : '<span class="pos">(괜찮음)</span>'}</div>` : "";
  $("leakBanner").innerHTML = ov.leaks_high ? `<div class="banner"><span class="icon-warn"></span><b>확인이 꼭 필요한 거래 ${ov.leaks_high}건</b> <span class="small">(전체 기간)</span> — 어디로 나갔는지 모르는 돈·새 정기결제·중복 결제 <button class="btn sm" data-go="leaks">확인하러 가기</button></div>` : "";
  // 계정별
  const accts = ov.accounts.filter((a) => a[1] > 0);
  const prevA = Object.fromEntries((ov.prev_accounts || []).map((a) => [a[0], a[1]]));
  if (ST.views.acct === "chart") {
    Charts.hbars($("acctChart"), accts.slice(0, 14).map((a) => ({ label: a[0], value: a[1], color: a[0].startsWith("확인필요") ? "var(--s2)" : "var(--s1)",
      note: `${a[2]}건 · 전체의 ${Math.round((a[1] / (s.지출 || 1)) * 100)}%` + (ov.prev_accounts ? ` · 전월 ${won(prevA[a[0]] || 0)}` : ""),
      onClick: () => { ST.acctFilter = a[0]; go("month"); } })), { aria: "계정별 지출" });
  } else {
    $("acctChart").innerHTML = `<div class="tbl-wrap"><table class="t"><tr><th>계정</th><th class="num">건수</th><th class="num">금액</th><th class="num">비중</th><th class="num">전월</th></tr>` +
      accts.map((a) => `<tr><td>${esc(a[0])}</td><td class="num">${a[2]}</td><td class="num">${won(a[1])}</td><td class="num">${Math.round((a[1] / (s.지출 || 1)) * 100)}%</td><td class="num">${ov.prev_accounts ? won(prevA[a[0]] || 0) : "-"}</td></tr>`).join("") + "</table></div>";
  }
  // 잔액 흐름
  const fl = ov.flow || [];
  const marks = [];
  fl.forEach((d, i) => { if (d.투자) marks.push({ i, color: "var(--s2)" }); if (d.회수) marks.push({ i, color: "var(--s3)" }); if (d.수입) marks.push({ i, color: "var(--s4)" }); });
  $("flowLegend").innerHTML = `<span><i style="background:var(--s1)"></i>통장 잔액</span><span><i class="dot" style="background:var(--s4)"></i>수입(급여)</span><span><i class="dot" style="background:var(--s2)"></i>주식으로 보냄</span><span><i class="dot" style="background:var(--s3)"></i>주식에서 가져옴</span>`;
  Charts.line($("flowChart"), fl.map((d) => ({ label: d.날짜.slice(5).replace("-", "/"), full: d.날짜, value: d.잔액,
    note: (d.수입 ? `<br>수입 ${won(d.수입)}` : "") + (d.투자 ? `<br>주식으로 ${won(d.투자)}` : "") + (d.회수 ? `<br>주식에서 가져옴 ${won(d.회수)}` : "") })), marks, { aria: "통장 잔액 흐름" });
  // 연간
  const yr = ov.year_rows.filter((r) => ov.months.some((m) => m.key === r.월) || r.수입 || r.지출);
  $("yearTitle").firstChild.textContent = `${ov.year}년 달마다 수입·지출 `;
  if (ST.views.year === "chart") {
    const all = ov.year_rows;
    Charts.groupBars($("yearChart"), all.map((r) => +r.월.slice(5) + "월"), [
      { name: "수입", color: "var(--s1)", values: all.map((r) => r.수입) },
      { name: "지출", color: "var(--s2)", values: all.map((r) => r.지출) }],
      { active: all.findIndex((r) => r.월 === ov.month), aria: "달마다 수입과 지출",
        extra: (i) => `<br>수입−지출 ${won(all[i].수입_지출)}<br>누적 지출 ${won(all[i].누적지출)}`,
        onClick: (i) => { if (ov.months.some((m) => m.key === all[i].월)) { ST.month = all[i].월; loadHome(); } } });
  } else {
    $("yearChart").innerHTML = `<div class="tbl-wrap"><table class="t"><tr><th>월</th><th class="num">수입</th><th class="num">지출</th><th class="num">수입−지출</th><th class="num">고정비</th><th class="num">변동비</th><th class="num">순투자(제외)</th><th class="num">누적 지출</th><th class="num">확인필요</th></tr>` +
      yr.map((r) => `<tr><td>${+r.월.slice(5)}월</td><td class="num">${won(r.수입)}</td><td class="num">${won(r.지출)}</td><td class="num ${r.수입_지출 < 0 ? "neg" : ""}">${won(r.수입_지출)}</td><td class="num">${won(r.고정비)}</td><td class="num">${won(r.변동비)}</td><td class="num">${won(r.순투자)}</td><td class="num">${won(r.누적지출)}</td><td class="num">${r.확인필요}</td></tr>`).join("") + "</table></div>";
  }
  // 확인할 것 / 정기결제
  $("leakTop").innerHTML = ov.leaks_top.length ? ov.leaks_top.map((x) => `<div class="row" style="padding:6px 0;border-bottom:1px solid var(--line)"><span class="tag ${x.중요도 === "높음" ? "hi" : x.중요도 === "보통" ? "mid" : "lo"}">${x.중요도}</span><span>${esc(x.제목)}</span><span class="muted small">${esc(x.추정)}</span><span class="spacer"></span><b class="num">${won(x.금액)}</b></div>`).join("") + `<div style="margin-top:8px"><button class="btn sm" data-go="leaks">모두 보기</button></div>` : "<p class='muted'>확인할 거래가 없습니다 👍</p>";
  $("subTop").innerHTML = ov.subs.length ? `<table class="t"><tr><th>어디</th><th class="num">매달</th><th class="num">1년이면</th></tr>` + ov.subs.filter((x) => x.진행중).slice(0, 8).map((x) => `<tr><td>${esc(x.가맹점)} ${x.새로시작 ? '<span class="tag hi">새로</span>' : ""}${x.인상 ? '<span class="tag mid">오름</span>' : ""}</td><td class="num">${won(x.월평균)}</td><td class="num">${won(x.연간)}</td></tr>`).join("") + "</table>" : "<p class='muted small'>3개월 이상 데이터가 쌓이면 보입니다</p>";
}
function stepMonth(n) {
  const ms = (ST.ov && ST.ov.months) || []; const i = ms.findIndex((m) => m.key === ST.month);
  const j = Math.max(0, Math.min(ms.length - 1, i + n)); if (ms[j]) ST.month = ms[j].key;
}
$("prevM").onclick = () => { stepMonth(-1); loadHome(); };
$("nextM").onclick = () => { stepMonth(1); loadHome(); };
$("mSel").onchange = (e) => { ST.month = e.target.value; loadHome(); };

/* ───────── 월계표 ───────── */
async function loadMonth() {
  if (!ST.ov) await loadHomeData();
  if (!ST.ov || ST.ov.empty) { $("monthBody").innerHTML = "<div class='card'>데이터가 없습니다.</div>"; return; }
  const key = ST.month;
  const r = await api("/api/month?key=" + key);
  ST.monthRows = r.rows;
  $("mTitle2").textContent = `${key.slice(0, 4)}년 ${+key.slice(5)}월 월계표`;
  $("mPeriod2").textContent = r.period ? `${r.period[0]} ~ ${r.period[1]}` : "";
  drawMonth();
}
async function loadHomeData() { const ov = await api("/api/overview" + (ST.month ? "?month=" + ST.month : "")); ST.ov = ov; if (!ov.empty) ST.month = ov.month; }
function rowTr(t, cols, cls) {
  const fl = ST.flash && ST.flash.has(t.id) ? " flash" : "";
  return `<tr class="click ${cls || ""}${fl}" data-id="${t.id}" title="눌러서(더블클릭도 됨) 계정 바꾸기">` + cols.map((c) => c).join("") + "</tr>";
}
function drawMonth() {
  const rows = ST.monthRows || [];
  const q = ($("mSearch").value || "").trim().toUpperCase();
  const f = ST.acctFilter;
  const match = (t) => (!q || (t.내용 + " " + t.계정 + " " + t.출처 + " " + (t.내메모 || "")).toUpperCase().includes(q)) && (!f || acctOf(t) === f);
  const inc = rows.filter((t) => t.구분 === "수입");
  const unkIn = rows.filter((t) => t.구분 === "확인필요" && t.입금 > 0);
  const sp = rows.filter((t) => t.지출 !== 0 || t.구분 === "지출");
  const keep = rows.filter((t) => ["저축", "대출상환", "자산거래"].includes(t.구분));
  const exc = rows.filter((t) => ["투자", "투자회수", "본인이체", "카드대금"].includes(t.구분));
  const sum = (a, f2) => a.reduce((x, t) => x + f2(t), 0);
  const by = {};
  sp.forEach((t) => { const a = acctOf(t); by[a] = by[a] || [0, 0, t.대분류 || "확인필요", t.고정변동]; by[a][0] += t.지출; by[a][1]++; });
  const accts = Object.entries(by).sort((a, b) => b[1][0] - a[1][0]);
  const totalSp = sum(sp, (t) => t.지출);
  let h = `<div class="card"><div class="sec-title" style="margin-top:0">① 입금 (수입) — 들어온 돈</div><div class="tbl-wrap"><table class="t"><tr><th>날짜</th><th>출처</th><th>계정</th><th>내용</th><th class="num">금액</th><th>근거</th></tr>` +
    inc.map((t) => rowTr(t, [`<td>${t.일시.slice(5, 10)}</td>`, `<td>${esc(t.출처)}</td>`, `<td>${esc(t.계정)}</td>`, `<td>${esc(t.내용)}</td>`, `<td class="num">${won(t.입금 - t.출금)}</td>`, `<td class="small muted">${esc(t.내메모 || t.근거)}</td>`])).join("") +
    `<tr class="sum"><td colspan="4">수입 합계</td><td class="num">${won(sum(inc, (t) => t.입금 - t.출금))}</td><td></td></tr></table></div>` +
    (unkIn.length ? `<p class="small neg">수입에 넣지 않은 모르는 입금 ${unkIn.length}건 ${won(sum(unkIn, (t) => t.입금))} — 눌러서 무슨 돈인지 정해 주세요</p><table class="t">` + unkIn.map((t) => rowTr(t, [`<td>${t.일시.slice(5, 10)}</td>`, `<td>${esc(t.출처)}</td>`, `<td>${esc(t.내용)}</td>`, `<td class="num">${won(t.입금)}</td>`], "chk")).join("") + "</table>" : "") + "</div>";
  h += `<div class="card"><div class="sec-title" style="margin-top:0">② 계정별 지출 요약 ${f ? `<span class="tag">${esc(f)}만 보는 중</span> <button class="btn sm" id="clrF">전체 보기</button>` : ""}</div><div class="tbl-wrap"><table class="t"><tr><th>대분류</th><th>계정</th><th>고정/변동</th><th class="num">건수</th><th class="num">금액</th><th style="width:30%">비중</th></tr>` +
    accts.map(([a, v]) => `<tr class="click ${a.startsWith("확인필요") ? "chk" : ""}" data-acct="${esc(a)}"><td>${esc(v[2])}</td><td>${esc(a)}</td><td>${esc(v[3] || "")}</td><td class="num">${v[1]}</td><td class="num">${won(v[0])}</td><td><div class="row" style="flex-wrap:nowrap"><div class="acct-bar" style="width:${Math.max(1, (v[0] / (totalSp || 1)) * 100)}%"></div><span class="small muted">${Math.round((v[0] / (totalSp || 1)) * 100)}%</span></div></td></tr>`).join("") +
    `<tr class="sum"><td colspan="4">지출 합계</td><td class="num">${won(totalSp)}</td><td></td></tr></table></div></div>`;
  const spF = sp.filter(match);
  h += `<div class="card"><div class="sec-title" style="margin-top:0">③ 지출 상세 <span class="small muted">(주황 = 모르는 돈 · 노랑 = 이름으로 추정 · 줄을 누르면 계정 정하기)</span></div><div class="tbl-wrap"><table class="t"><tr><th>날짜</th><th>출처</th><th>계정</th><th>내용</th><th class="num">금액</th><th>근거</th></tr>` +
    spF.map((t) => rowTr(t, [`<td>${t.일시.slice(5, 16)}</td>`, `<td>${esc(t.출처)}</td>`, `<td>${esc(acctOf(t))}</td>`, `<td>${esc(t.내용)}${t.내메모 ? `<div class="small muted">${esc(t.내메모)}</div>` : ""}</td>`, `<td class="num ${t.지출 < 0 ? "pos" : ""}">${won(t.지출)}</td>`, `<td class="small muted">${esc(fundNote(t) || t.근거 || (t.구분 === "확인필요" ? "맞는 규칙 없음 · 눌러서 정하기" : ""))}${t.확인상태 === "확인완료" ? ' <span class="tag ok">확인</span>' : ""}</td>`],
      t.구분 === "확인필요" || (t.구분 === "카드대금" && t.내역없음) ? "chk" : t.추정 && t.추정 !== "환불" ? "guess" : "")).join("") +
    `<tr class="sum"><td colspan="4">${q || f ? "찾은 것 합계" : "지출 합계"}</td><td class="num">${won(sum(spF, (t) => t.지출))}</td><td></td></tr></table></div></div>`;
  if (keep.length) h += `<div class="card"><div class="sec-title" style="margin-top:0">④ 저축·대출상환·자산거래</div><table class="t">` + keep.map((t) => rowTr(t, [`<td>${t.일시.slice(5, 10)}</td>`, `<td>${esc(t.구분)}</td>`, `<td>${esc(t.계정)}</td>`, `<td>${esc(t.내용)}</td>`, `<td class="num">${won(t.출금 - t.입금)}</td>`])).join("") + "</table></div>";
  h += `<div class="card"><details><summary class="sec-title" style="margin-top:0;cursor:pointer">⑤ 합계에서 뺀 거래 ${exc.length}건 — 주식 투입·회수, 내 계좌끼리 이체, 카드대금 (수입도 지출도 아님)</summary><table class="t"><tr><th>날짜</th><th>구분</th><th>계정</th><th>내용</th><th class="num">출금</th><th class="num">입금</th><th>이유</th></tr>` +
    exc.map((t) => rowTr(t, [`<td>${t.일시.slice(5, 10)}</td>`, `<td>${esc(t.구분)}</td>`, `<td>${esc(t.계정)}</td>`, `<td>${esc(t.내용)}</td>`, `<td class="num">${t.출금 ? won(t.출금) : ""}</td>`, `<td class="num">${t.입금 ? won(t.입금) : ""}</td>`, `<td class="small">${esc(fundNote(t) || t.근거)}</td>`], "excl")).join("") + "</table></details></div>";
  $("monthBody").innerHTML = h;
  if (ST.flash) { const f0 = $("monthBody").querySelector("tr.flash"); if (f0) f0.scrollIntoView({ block: "center" }); setTimeout(() => { ST.flash = null; }, 100); }
  const c = $("clrF"); if (c) c.onclick = () => { ST.acctFilter = null; drawMonth(); };
  $("monthBody").querySelectorAll("tr[data-acct]").forEach((tr) => tr.onclick = () => { ST.acctFilter = tr.dataset.acct; drawMonth(); });
  $("monthBody").querySelectorAll("tr[data-id]").forEach((tr) => tr.onclick = () => {
    const t = rows.find((x) => x.id === tr.dataset.id);
    if (t && t.내역없음 != null) { go("match"); return; }  // 카드대금·페이 충전 → 맞추기 화면
    classifyDialog([t]);
  });
}
function acctOf(t) { return t.구분 === "확인필요" ? "확인필요(모르는 출금)" : t.구분 === "카드대금" ? "카드대금(이용내역 없음)" : t.계정; }
function fundNote(t) {
  if (t.내역없음 == null) return "";
  const what = t.구분 === "카드대금" ? "카드 이용내역" : "페이 사용내역";
  return t.맞춤 ? `${won(t.출금)} 중 ${what}과 맞춘 ${won(t.맞춤)}` + (t.내역없음 ? ` · 내역 없음 ${won(t.내역없음)}` : " · 모두 맞춤") : `${won(t.출금)} — ${what} 없음`;
}
$("mSearch").oninput = () => drawMonth();
$("prevM2").onclick = () => { stepMonth(-1); loadMonth(); };
$("nextM2").onclick = () => { stepMonth(1); loadMonth(); };

/* ───────── 계정 정하기 ───────── */
async function meta() { if (!ST.meta) { ST.meta = await api("/api/meta"); $("acctList").innerHTML = ST.meta.accounts.map((a) => `<option value="${esc(a)}">`).join(""); } return ST.meta; }
// 창은 한 번에 하나만. 더블클릭 = 클릭 두 번이라, 막지 않으면 같은 창이 두 개 겹쳐 열리고
// 위 창을 저장해도 밑에 옛 값 창이 남아 다시 저장하면 되돌아가 버림 (v1.1.10에서 고침)
let DLG_BUSY = false;
function modalOpen() { return DLG_BUSY || !!document.querySelector(".modal-bg"); }
function openModal(tplId, okSel) {
  document.querySelectorAll(".modal-bg").forEach((n) => n.remove());
  const node = document.importNode($(tplId).content, true).firstElementChild; document.body.appendChild(node);
  node.querySelectorAll("[data-close]").forEach((b) => b.onclick = () => node.remove());
  node.addEventListener("click", (e) => { if (e.target === node) node.remove(); });
  node.addEventListener("keydown", (e) => {
    if (e.key === "Escape") node.remove();
    if (e.key === "Enter" && okSel && e.target.tagName === "INPUT" && !e.isComposing) { e.preventDefault(); node.querySelector(okSel).click(); }
  });
  return node;
}
// 저장 단추: 누르는 동안 막아서 두 번 저장되지 않게
async function busy(btn, fn) {
  if (btn.disabled) return;
  const old = btn.textContent; btn.disabled = true; btn.textContent = "저장 중…";
  try { return await fn(); } finally { btn.disabled = false; btn.textContent = old; }
}
async function classifyDialog(ts, after, sugg) {
  if (!ts.length || !ts[0] || modalOpen()) return;
  DLG_BUSY = true;
  let m; try { m = await meta(); } finally { DLG_BUSY = false; }
  const t = ts[0];
  const node = openModal("tplClassify", "#cOk");
  if (sugg && sugg.length) {
    node.querySelector("#cSug").innerHTML = `<label class="f">이것 아닌가요? (누르면 아래 칸에 채워짐)</label><div class="sug">` +
      sugg.map((g, k) => `<button class="chip" data-k="${k}">${esc(g.계정)}<small>${esc(g.이유)}</small></button>`).join("") + "</div>";
    node.querySelectorAll("#cSug .chip").forEach((c) => c.onclick = () => {
      const g = sugg[+c.dataset.k]; node.querySelector("#cGu").value = g.구분; node.querySelector("#cAcct").value = g.계정;
      node.querySelectorAll("#cSug .chip").forEach((o) => o.classList.toggle("on", o === c));
    });
  }
  node.querySelector("#cInfo").innerHTML = ts.map((x) => `<div><b>${esc(x.내용)}</b> · ${x.일시} · ${esc(x.출처)} · ${x.출금 ? "나간 돈 " + won(x.출금) : "들어온 돈 " + won(x.입금)}<br><span class="muted">지금: ${esc(x.구분)} / ${esc(x.계정)} — ${esc(x.근거)}</span></div>`).join("");
  const gu = node.querySelector("#cGu");
  gu.innerHTML = m.gus.filter((g) => g !== "확인필요").map((g) => `<option>${g}</option>`).join("");
  gu.value = t.구분 === "확인필요" ? (t.입금 > 0 ? "수입" : "지출") : t.구분;
  node.querySelector("#cAcct").value = t.계정 === "미분류" ? "" : t.계정;
  node.querySelector("#cMemo").value = t.내메모 || "";
  node.querySelector("#cAcct").focus();
  const del = node.querySelector("#cDel");
  if (ts.length === 1 && t.직접) {
    del.classList.remove("hidden");
    del.onclick = async () => {
      if (!confirm("직접 넣은 이 내역을 지울까요?")) return;
      const r = await api("/api/delete", { ids: [t.id] });
      if (r.ok) { node.remove(); toast("지웠습니다"); saveMsg(r); await refreshAll(); if (after) after(); } else toast(r.error);
    };
  }
  const okBtn = node.querySelector("#cOk");
  okBtn.onclick = () => busy(okBtn, async () => {
    const acct = node.querySelector("#cAcct").value.trim();
    if (!acct && !["본인이체", "카드대금", "투자", "투자회수"].includes(gu.value)) { toast("계정을 넣어 주세요"); return; }
    const sc = node.querySelector("input[name=cScope]:checked");
    const scope = sc ? sc.value : "all";
    const r = await api("/api/classify", { ids: ts.map((x) => x.id), 구분: gu.value, 계정: acct || gu.value, scope, memo: node.querySelector("#cMemo").value });
    if (r.ok) {
      node.remove(); ST.flash = new Set(ts.map((x) => x.id)); ST.meta = null;
      await refreshAll(); if (after) after();
      applied(scope === "all" ? `'${acct || gu.value}'(으)로 바꿨습니다 — 같은 이름의 거래도 모두, 다음부터 자동` : `이 거래만 '${acct || gu.value}'(으)로 바꿨습니다`, r);
    } else toast(r.error || "저장하지 못했습니다");
  });
}
async function refreshAll() {
  const active = (document.querySelector("#tabs button.on") || {}).dataset?.tab || "home";
  ST.ov = null; await loadHomeData(); statusLine(ST.ov.status);
  const lb = $("leakBadge"); lb.textContent = ST.ov.leaks_open || ""; lb.classList.toggle("hidden", !ST.ov.leaks_open);
  go(active);
}

/* ───────── 직접 입력 ───────── */
async function manualDialog(src) {
  if (modalOpen()) return;
  DLG_BUSY = true;
  let m; try { m = await meta(); } finally { DLG_BUSY = false; }
  const node = openModal("tplManual", "#mOk");
  const ms = node.querySelector("#mSrc");
  ms.innerHTML += (m.wallets || []).map((w) => `<option value="${esc(w)}">${esc(w)} 충전금으로 낸 것 (페이 사용내역)</option>`).join("");
  if (typeof src === "string") ms.value = src;
  node.querySelector("#mDate").value = new Date().toISOString().slice(0, 10);
  node.querySelector("#mGu").innerHTML = m.gus.filter((g) => g !== "확인필요").map((g) => `<option>${g}</option>`).join("");
  node.querySelector("#mGu").value = "지출";
  node.querySelector("#mDir").onchange = (e) => node.querySelector("#mGu").value = e.target.value === "입금" ? "수입" : "지출";
  const mOk = node.querySelector("#mOk");
  mOk.onclick = () => busy(mOk, async () => {
    const r = await api("/api/manual", { date: node.querySelector("#mDate").value, direction: node.querySelector("#mDir").value, desc: node.querySelector("#mDesc").value,
      amount: node.querySelector("#mAmt").value, 구분: node.querySelector("#mGu").value, 계정: node.querySelector("#mAcct").value, memo: node.querySelector("#mMemo").value,
      source: ms.value });
    if (r.ok) { node.remove(); await refreshAll(); applied("넣었습니다", r); } else toast(r.error);
  });
}
$("manualBtn").onclick = () => manualDialog(); $("manualBtn2").onclick = () => manualDialog();

/* ───────── 새는 돈 ───────── */
async function loadLeaks() {
  const r = await api("/api/leaks"); ST.leaks = r.items || [];
  const kinds = [...new Set(ST.leaks.map((x) => x.종류))];
  const ks = $("leakKind"), cur = ks.value;
  ks.innerHTML = `<option value="">모든 종류</option>` + kinds.map((k) => `<option ${k === cur ? "selected" : ""}>${esc(k)}</option>`).join("");
  drawLeaks();
}
function sugHtml(x) {
  const sg = x.추천 || [];
  const w = x.웹 ? `<div class="small muted">🌐 웹: <b>${esc(x.웹.장소)}</b> · ${esc(x.웹.분류)}${x.웹.주소 ? " · " + esc(x.웹.주소) : ""}</div>` : "";
  const lk = x.링크 ? ` <a class="btn sm" href="${esc(x.링크.네이버)}" target="_blank" rel="noopener">네이버에서 찾기</a><a class="btn sm" href="${esc(x.링크.카카오맵)}" target="_blank" rel="noopener">카카오맵</a>` : "";
  if (!sg.length && !lk) return w;
  return `<div class="sug">${sg.length ? `<span class="sug-q">이것 아닌가요?</span>` : ""}${sg.map((g, k) =>
    `<button class="chip" data-act="sug" data-k="${k}" title="${esc(g.이유)}">${esc(g.계정)}${g.구분 !== "지출" ? ` <span class="muted">(${esc(g.구분)})</span>` : ""}<small>${esc(g.이유)}</small></button>`).join("")}${lk}</div>${w}`;
}
function drawLeaks() {
  const kind = $("leakKind").value;
  const list = ST.leaks.filter((x) => (ST.leakFilter === "all" || !x.확인완료) && (!kind || x.종류 === kind));
  $("leakCount").textContent = `${list.length}건`;
  $("leakList").innerHTML = list.length ? list.map((x, i) => `<div class="leak ${x.확인완료 ? "done" : ""}" data-i="${ST.leaks.indexOf(x)}">
    <div class="head"><span class="tag ${x.중요도 === "높음" ? "hi" : x.중요도 === "보통" ? "mid" : "lo"}">${x.중요도}</span><span class="tag">${esc(x.종류)}</span>
    <span class="title">${esc(x.제목)}</span><span class="muted small">${x.날짜}${x.rows.length > 1 ? ` 외 ${x.rows.length - 1}건` : ""} · ${esc(x.rows[0]?.출처 || "")}</span>
    ${x.확인완료 ? '<span class="tag ok">확인완료</span>' : ""}<span class="amt">${won(x.금액)}</span></div>
    <div class="guess">추정: <b>${esc(x.추정)}</b></div>${sugHtml(x)}<div class="how"><b>확인 방법</b> · ${esc(x.확인방법)}</div>
    <div class="row"><button class="btn sm ${x.추천 && x.추천.length ? "" : "primary"}" data-act="cls">${x.추천 && x.추천.length ? "모르겠음 — 직접 입력" : "계정 정하기"}</button>
    ${x.종류 === "추정 분류" ? '<button class="btn sm" data-act="okguess">추정이 맞음</button>' : ""}
    ${x.확인완료 ? '<button class="btn sm" data-act="undo">다시 확인 필요로</button>' : '<button class="btn sm" data-act="ok">정상 — 확인했음</button>'}</div></div>`).join("")
    : "<div class='card'><p>확인할 거래가 없습니다. 👍</p></div>";
  $("leakList").querySelectorAll(".leak").forEach((d) => {
    const x = ST.leaks[+d.dataset.i];
    d.querySelectorAll("[data-act]").forEach((b) => b.onclick = async () => {
      if (b.disabled) return;
      const a = b.dataset.act;
      if (a !== "cls") { d.querySelectorAll("[data-act]").forEach((o) => o.disabled = true); }
      if (a === "cls") return classifyDialog(x.rows, loadLeaks, x.추천);
      if (a === "sug") {
        const g = x.추천[+b.dataset.k];
        const r = await api("/api/classify", { ids: x.ids, 구분: g.구분, 계정: g.계정, scope: "all" });
        if (r.error) { d.querySelectorAll("[data-act]").forEach((o) => o.disabled = false); return toast(r.error); }
        toast(`'${x.제목}' → ${g.계정} (같은 곳 모두, 다음부터 자동)`); saveMsg(r); ST.meta = null;
      }
      if (a === "okguess") { const t = x.rows[0]; const r = await api("/api/classify", { ids: [t.id], 구분: t.구분, 계정: t.계정, scope: "all" }); saveMsg(r); }
      else { const r = await api("/api/status", { ids: x.ids, status: a === "ok" ? "확인완료" : "다시확인" }); saveMsg(r); }
      await refreshAll();
    });
  });
}
$("leakFilter").onclick = (e) => { const b = e.target.closest("button"); if (!b) return; ST.leakFilter = b.dataset.v; $("leakFilter").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); drawLeaks(); };
$("leakKind").onchange = drawLeaks;
$("leakAckAll").onclick = () => busy($("leakAckAll"), async () => {
  const pre = await api("/api/leaks_ack_decided", { dry: true });
  if (pre.error) return toast(pre.error);
  if (!pre.count) return toast("계정이 정해졌는데 아직 확인 안 된 항목이 없습니다");
  const list = Object.entries(pre.kinds).map(([k, v]) => `· ${k} ${v}개`).join("\n");
  if (!confirm(`계정이 이미 정해진 ${pre.count}개 항목을 모두 '확인완료'로 바꿀까요?\n${list}\n\n계정을 모르는 거래와 중복 결제 의심은 그대로 둡니다.\n[전체] 보기에서 [다시 확인 필요로]로 언제든 되돌릴 수 있습니다.`)) return;
  const r = await api("/api/leaks_ack_decided", {});
  if (r.error) return toast(r.error);
  await refreshAll();
  applied(`${r.count}개 항목을 확인완료로 바꿨습니다`, r);
});
$("leakLookup").onclick = async () => {
  const b = $("leakLookup"); b.disabled = true; $("leakLookupMsg").textContent = "웹에서 찾는 중… (가맹점이 많으면 1분쯤 걸립니다)";
  const r = await api("/api/lookup", {});
  b.disabled = false;
  if (r.error) { $("leakLookupMsg").innerHTML = `<span class="neg">${esc(r.error)}</span>`; return; }
  $("leakLookupMsg").innerHTML = `찾음 ${r.찾음}곳 · 못 찾음 ${r.못찾음}곳 · 전에 찾아 둔 곳 ${r.이미}곳${r.오류 ? ` · <span class="neg">${esc(r.오류)}</span>` : ""} — 찾은 업종은 아래 '이것 아닌가요?'에 '웹 검색'으로 나옵니다`;
  await loadLeaks();
};

/* ───────── 정기결제 ───────── */
async function loadSubs() {
  const r = await api("/api/subs"); const it = r.items || [];
  $("subTable").innerHTML = `<tr><th>가맹점/내용</th><th>출처</th><th>계정</th><th class="num">개월</th><th>기간</th><th class="num">월평균</th><th class="num">1년이면</th><th class="num">최근</th><th>상태</th></tr>` +
    (it.length ? it.map((s) => `<tr class="${s.새로시작 || s.인상 ? "chk" : ""} ${s.진행중 ? "" : "excl"}"><td>${esc(s.가맹점)}</td><td>${esc(s.출처)}</td><td>${esc(s.계정)}</td><td class="num">${s.개월수}</td><td>${s.처음} ~ ${s.최근}</td><td class="num">${won(s.월평균)}</td><td class="num">${won(s.연간)}</td><td class="num">${won(s.최근금액)}</td><td>${s.새로시작 ? '<span class="tag hi">새로 시작</span>' : s.인상 ? '<span class="tag mid">금액 오름</span>' : s.진행중 ? "진행 중" : "끝난 것 같음"}</td></tr>`).join("") +
      `<tr class="sum"><td colspan="5">진행 중인 것 합계</td><td class="num">${won(it.filter((s) => s.진행중).reduce((a, s) => a + s.월평균, 0))}</td><td class="num">${won(it.filter((s) => s.진행중).reduce((a, s) => a + s.연간, 0))}</td><td colspan="2"></td></tr>`
      : `<tr><td colspan="9" class="muted">아직 없습니다 (3개월 이상 쌓이면 보입니다)</td></tr>`);
}

/* ───────── 카드·페이 맞추기 ───────── */
async function loadMatch() {
  const r = await api("/api/matches"); ST.match = r;
  const ps = $("paySel"), cur = ps.value;
  ps.innerHTML = (r.wallets || []).map((w) => `<option ${w === cur ? "selected" : ""}>${esc(w)}</option>`).join("");
  showPayHow();
  const gs = r.groups || [];
  $("matchSum").innerHTML = gs.length ? `<div class="tbl-wrap"><table class="t"><tr><th>카드·페이</th><th class="num">통장에서 나간 돈</th><th class="num">사용내역과 맞춤</th><th class="num">내역 없음</th><th class="num">아직 안 낸 사용액 / 충전 없이 쓴 돈</th><th>사용내역 기간</th></tr>` +
    gs.map((g) => `<tr class="${g.내역없음 ? "chk" : ""}"><td><b>${esc(g.이름)}</b> <span class="tag">${g.종류}</span></td><td class="num">${won(g.결제합계)} <span class="muted small">${g.결제건수}건</span></td><td class="num">${won(g.맞춤)}</td><td class="num ${g.내역없음 ? "neg" : ""}">${won(g.내역없음)}</td><td class="num">${won(g.미결제)}</td><td class="small">${g.사용기간 ? g.사용기간.join(" ~ ") + ` · ${g.사용건수}건` : '<span class="neg">사용내역 없음</span>'}</td></tr>`).join("") + "</table></div>"
    : "<p class='muted'>통장에서 나간 카드대금·페이 충전이 아직 없습니다.</p>";
  const dc = r.double || { cards: [], suspects: [] };
  $("doubleOut").innerHTML = (dc.cards.length ? `<div class="tbl-wrap"><table class="t"><tr><th>카드</th><th class="num">카드 사용(지출에 듦)</th><th class="num">통장 카드대금</th><th class="num">그중 사용 건과 맞춤(지출에서 뺌)</th><th class="num">내역 없음(지출에 듦)</th><th>점검</th></tr>` +
    dc.cards.map((c) => `<tr><td><b>${esc(c.이름)}</b></td><td class="num">${won(c.사용합계)} <span class="muted small">${c.사용건수}건</span></td><td class="num">${won(c.대금합계)} <span class="muted small">${c.대금건수}건</span></td><td class="num">${won(c.맞춤)}</td><td class="num ${c.내역없음 ? "neg" : ""}">${won(c.내역없음)}</td><td>${c.정상 ? '<span class="pos">✓ 이중 계산 없음</span>' : '<span class="neg">✗ 확인 필요</span>'}</td></tr>`).join("") + "</table></div>"
    : "<p class='muted small'>카드 이용내역·카드대금이 아직 없습니다.</p>") +
    (dc.suspects.length ? `<div class="banner" style="margin-top:10px"><span class="icon-warn"></span><span><b>카드대금으로 보이는데 다른 계정으로 잡힌 출금 ${dc.suspects.length}건</b> — 그대로 두면 카드 사용 건과 두 번 계산될 수 있습니다. 눌러서 '카드대금'으로 정하세요.</span></div><table class="t">` +
      dc.suspects.map((t) => `<tr data-id="${esc(t.id)}" class="click chk"><td class="nw">${t.일시.slice(0, 10)}</td><td class="nw">${esc(t.출처)}</td><td>${esc(t.내용)}</td><td>${esc(t.구분)} · ${esc(t.계정)}</td><td class="num">${won(t.출금)}</td></tr>`).join("") + "</table>"
      : (dc.cards.length ? '<p class="small pos" style="margin-top:6px">✓ 카드대금으로 보이는데 다른 계정으로 잡힌 출금 없음</p>' : ""));
  $("doubleOut").querySelectorAll("tr[data-id]").forEach((tr) => tr.onclick = () => {
    const t = dc.suspects.find((x) => x.id === tr.dataset.id); if (t) classifyDialog([t], loadMatch);
  });
  $("matchGroups").innerHTML = gs.map((g, gi) => `<div class="card"><h2>${esc(g.이름)} <span class="tag">${g.종류}</span>
      ${g.내역없음 ? `<span class="tag hi">내역 없음 ${won(g.내역없음)}</span>` : '<span class="tag ok">모두 맞춤</span>'}</h2>
    <p class="sub">${g.종류 === "카드" ? "정기 결제일 대금은 결제일 약 2주 전까지 쓴 것을, 선결제(일부 입금)는 그날까지 쓴 것을 오래된 것부터 갚은 것으로 맞춥니다." : "충전한 돈이 그 뒤 사용내역에 쓰인 것으로 맞춥니다. 남은 '내역 없음'은 페이에 남아 있는 돈이거나 아직 안 넣은 사용내역입니다."}</p>
    <div class="tbl-wrap"><table class="t"><tr><th>날짜</th><th>통장</th><th>내용</th><th class="num">나간 돈</th><th class="num">맞춤</th><th class="num">내역 없음</th></tr>` +
    g.funds.map((t) => `<tr class="${t.내역없음 ? "chk" : ""}"><td class="nw">${t.일시.slice(0, 10)}</td><td class="nw">${esc(t.출처)}</td><td class="nw">${esc(t.내용)}</td><td class="num">${won(t.출금)}</td><td class="num">${won(t.맞춤)}</td><td class="num ${t.내역없음 ? "neg" : ""}">${won(t.내역없음)}</td></tr>
      <tr class="${t.내역없음 ? "chk" : ""}"><td colspan="6" class="small muted" style="padding-top:0">${t.맞춘내역 ? "↳ " + esc(t.맞춘내역) : "↳ 이 돈으로 무엇을 갚았는지(샀는지) 사용내역이 없습니다"}</td></tr>`).join("") + "</table></div>" +
    (g.open_use.length ? `<details style="margin-top:8px"><summary class="small">${g.종류 === "카드" ? "아직 결제 안 된 카드 사용" : "충전 없이 쓴 것(포인트·연결카드 등)"} ${g.open_use.length}건 ${won(g.미결제)}</summary><table class="t">` +
      g.open_use.map((t) => `<tr><td>${t.일시.slice(0, 10)}</td><td>${esc(t.내용)}</td><td>${esc(t.계정)}</td><td class="num">${won(t.미결제)}</td></tr>`).join("") + "</table></details>" : "") +
    (g.내역없음 ? `<div class="how" style="margin-top:10px"><b>내역 확인 방법</b> · ${esc(g.how)}</div>` : "") +
    (g.종류 === "페이" ? `<div style="margin-top:8px"><button class="btn sm primary" data-pay="${esc(g.이름)}">${esc(g.이름)} 사용내역 넣기</button></div>` : "") + "</div>").join("");
  $("matchGroups").querySelectorAll("[data-pay]").forEach((b) => b.onclick = () => { $("paySel").value = b.dataset.pay; showPayHow(); $("payText").focus(); $("payBox").scrollIntoView({ behavior: "smooth" }); });
}
function showPayHow() { const w = $("paySel").value; $("payHow").textContent = (ST.match && ST.match.pay_how[w]) || ""; }
$("paySel").onchange = showPayHow;
$("payOne").onclick = () => manualDialog($("paySel").value);
$("payParse").onclick = async () => {
  const r = await api("/api/paste_parse", { text: $("payText").value });
  ST.payRows = r.rows || [];
  $("payMsg").textContent = `${ST.payRows.length}건 읽음` + (r.skipped && r.skipped.length ? ` · ${r.skipped.length}줄 건너뜀` : "");
  if (!ST.payRows.length) { $("payPreview").innerHTML = "<p class='neg small'>날짜와 금액이 있는 줄을 찾지 못했습니다. 한 줄에 '날짜 내용 금액' 형태로 고쳐 붙여 보세요.</p>"; return; }
  $("payPreview").innerHTML = `<div class="tbl-wrap"><table class="t"><tr><th>날짜</th><th>내용</th><th class="num">금액</th><th>계정(비우면 자동)</th><th></th></tr>` +
    ST.payRows.map((x, i) => `<tr data-i="${i}"><td><input type="date" data-k="date" value="${x.date}"></td><td><input data-k="desc" value="${esc(x.desc)}" style="width:100%"></td>
      <td class="num"><input data-k="amount" value="${x.amount}" style="width:100px;text-align:right"></td><td><input data-k="계정" list="acctList" style="width:120px"></td>
      <td><button class="btn sm danger" data-rm>✕</button></td></tr>`).join("") + "</table></div>" +
    (r.skipped && r.skipped.length ? `<details class="small"><summary>건너뛴 줄</summary>${r.skipped.map((x) => `<div>${esc(x.줄)} — ${esc(x.이유)}</div>`).join("")}</details>` : "") +
    `<div class="row" style="margin-top:8px"><button class="btn primary" id="paySave">${esc($("paySel").value)} 사용내역으로 ${ST.payRows.length}건 저장</button><span class="small muted">취소·환불은 금액 앞에 - (빼기)</span></div>`;
  $("payPreview").querySelectorAll("tr[data-i]").forEach((tr) => {
    const i = +tr.dataset.i;
    tr.querySelectorAll("[data-k]").forEach((inp) => inp.oninput = () => { ST.payRows[i][inp.dataset.k] = inp.value; });
    tr.querySelector("[data-rm]").onclick = () => { ST.payRows[i] = null; tr.remove(); };
  });
  $("paySave").onclick = async () => {
    const rows = ST.payRows.filter(Boolean);
    const r2 = await api("/api/pay_add", { source: $("paySel").value, rows });
    if (r2.ok) { toast(`${r2.added}건 저장${r2.skipped ? ` (이미 있던 ${r2.skipped}건 제외)` : ""} — 충전금과 다시 맞췄습니다`); saveMsg(r2); $("payText").value = ""; $("payPreview").innerHTML = ""; $("payMsg").textContent = ""; ST.meta = null; refreshAll(); }
    else toast(r2.error);
  };
};

/* ───────── 내역 넣기 ───────── */
const drop = $("drop");
drop.onclick = () => $("fileIn").click();
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); uploadAll([...e.dataTransfer.files]); };
$("fileIn").onchange = (e) => { uploadAll([...e.target.files]); e.target.value = ""; };
$("srcSel").onchange = (e) => $("srcOther").classList.toggle("hidden", e.target.value !== "기타");
function logLine(html) { const d = document.createElement("div"); d.innerHTML = html; $("upLog").prepend(d); }
function askPassword(name, msg) {
  return new Promise((res) => {
    const node = openModal("tplPassword");
    node.querySelector("#pwInfo").innerHTML = `<b>${esc(name)}</b><br>${esc(msg)}`;
    const inp = node.querySelector("#pwIn"); inp.focus();
    const done = (v) => { node.remove(); res(v); };
    node.querySelector("[data-close]").onclick = () => done(null);
    node.querySelector("#pwOk").onclick = () => done(inp.value);
    inp.onkeydown = (e) => { if (e.key === "Enter") done(inp.value); };
  });
}
async function uploadAll(files) {
  let src = $("srcSel").value; if (src === "기타") src = $("srcOther").value.trim() || "기타";
  for (const f of files) {
    if (f.size > 40 * 1024 * 1024) { logLine(`<span class="neg">✗ ${esc(f.name)}: 파일이 너무 큽니다</span>`); continue; }
    const buf = await f.arrayBuffer();
    let pw = "";
    for (let tries = 0; tries < 4; tries++) {
      logLine(`… ${esc(f.name)} 읽는 중`);
      const r = await api("/api/upload", buf, { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(f.name), "X-Password": encodeURIComponent(pw), "X-Source": encodeURIComponent(src) });
      $("upLog").firstChild.remove();
      if (r.need_password) { pw = await askPassword(f.name, r.msg); if (pw === null) { logLine(`<span class="muted">– ${esc(f.name)}: 건너뜀</span>`); break; } continue; }
      if (r.error) { logLine(`<span class="neg">✗ ${esc(r.error)}</span>`); break; }
      if (r.dup) { logLine(`<span class="muted">= ${esc(f.name)}: 이미 넣은 파일입니다${r.filled ? ` — 업종 ${r.filled}건 채움` : ""}</span>`); break; }
      logLine(`<span class="pos">✓</span> <b>${esc(f.name)}</b> — ${esc(r.source)} ${r.period} · ${r.rows}건 중 새 거래 <b>${r.new}건</b>${r.saved === false ? ` <span class="neg">(엑셀 저장 대기: ${esc(r.reason)})</span>` : ""}`);
      break;
    }
  }
  ST.month = null; ST.meta = null; await loadHomeData(); statusLine(ST.ov.status); loadFiles();
  const lb = $("leakBadge"); lb.textContent = ST.ov.leaks_open || ""; lb.classList.toggle("hidden", !ST.ov.leaks_open);
}
async function loadFiles() {
  const r = await api("/api/files");
  $("fileTable").innerHTML = `<tr><th>가져온 시각</th><th>파일</th><th>출처</th><th>기간</th><th class="num">거래</th><th class="num">새 거래</th></tr>` +
    ((r.files || []).map((f) => `<tr><td>${esc(f.가져온시각)}</td><td>${esc(f.파일)}</td><td>${esc(f.출처)}</td><td>${esc(f.기간)}</td><td class="num">${f.거래}</td><td class="num">${f.신규}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">아직 없습니다</td></tr>`);
}
$("migGo").onclick = async () => {
  const sf = $("migStore").files[0], rf = $("migRules").files[0];
  if (!sf && !rf) { toast("파일을 골라 주세요"); return; }
  $("migMsg").textContent = "가져오는 중…";
  const r = await api("/api/migrate", { store: sf ? await sf.text() : "", rules: rf ? await rf.text() : "" });
  $("migMsg").textContent = r.ok ? `거래 ${r.added}건, 분류 규칙 ${r.rules}개를 가져왔습니다.` : (r.error || "실패");
  saveMsg(r); ST.month = null; ST.meta = null; await loadHomeData(); loadFiles();
};

/* ───────── 계정사전 ───────── */
async function loadDict() {
  const r = await api("/api/dict"); ST.dict = r.entries || []; ST.dictGus = r.gus; ST.dictDirty = false;
  $("acctList").innerHTML = (r.accounts || []).map((a) => `<option value="${esc(a)}">`).join("");
  drawDict();
}
function drawDict() {
  const q = ($("dictQ").value || "").trim();
  const sel = (v, opts) => `<select>${opts.map((o) => `<option ${o === v ? "selected" : ""}>${o}</option>`).join("")}</select>`;
  $("dictTable").innerHTML = `<tr><th>#</th><th style="min-width:200px">키워드</th><th>일치</th><th>출처</th><th>방향</th><th>구분</th><th style="min-width:130px">계정</th><th>등록</th><th class="num">사용</th><th></th></tr>` +
    ST.dict.map((e, i) => (q && !(e.키워드 + e.계정).includes(q)) ? "" : `<tr data-i="${i}"><td class="muted">${i + 1}</td>
      <td><input data-k="키워드" value="${esc(e.키워드)}"></td><td>${sel(e.일치, ["포함", "정확"]).replace("<select>", '<select data-k="일치">')}</td>
      <td><input data-k="출처" value="${esc(e.출처)}" list="srcList" style="width:90px"></td><td>${sel(e.방향, ["전체", "입금", "출금"]).replace("<select>", '<select data-k="방향">')}</td>
      <td>${sel(e.구분, ST.dictGus).replace("<select>", '<select data-k="구분">')}</td><td><input data-k="계정" value="${esc(e.계정)}" list="acctList"></td>
      <td class="small muted">${esc(e.등록방법)}</td><td class="num">${e.사용 || 0}</td>
      <td style="white-space:nowrap"><button class="btn sm" data-mv="-1" title="위로">↑</button><button class="btn sm" data-mv="1" title="아래로">↓</button><button class="btn sm danger" data-del title="지우기">✕</button></td></tr>`).join("") +
    `<datalist id="srcList"><option value="전체"><option value="계좌"><option value="카드"><option value="우리은행"><option value="카카오뱅크"><option value="현대카드"></datalist>`;
  $("dictTable").querySelectorAll("tr[data-i]").forEach((tr) => {
    const i = +tr.dataset.i;
    tr.querySelectorAll("[data-k]").forEach((inp) => {
      inp.oninput = () => { ST.dict[i][inp.dataset.k] = inp.value; dirty(); };
      inp.onchange = () => { ST.dict[i][inp.dataset.k] = inp.value; dirty(); dictAutoSave(); };
      inp.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); inp.blur(); } };
    });
    tr.querySelector("[data-del]").onclick = () => { ST.dict.splice(i, 1); dirty(); drawDict(); dictAutoSave(); };
    tr.querySelectorAll("[data-mv]").forEach((b) => b.onclick = () => { const j = i + +b.dataset.mv; if (j < 0 || j >= ST.dict.length) return; [ST.dict[i], ST.dict[j]] = [ST.dict[j], ST.dict[i]]; dirty(); drawDict(); dictAutoSave(); });
  });
}
function dirty() { ST.dictDirty = true; $("dictSave").disabled = false; $("dictMsg").textContent = "저장하지 않은 변경이 있습니다"; }
$("dictQ").oninput = drawDict;
$("dictAdd").onclick = () => { ST.dict.unshift({ 키워드: "", 일치: "포함", 출처: "전체", 방향: "전체", 구분: "지출", 계정: "", 등록방법: "직접입력" }); $("dictQ").value = ""; dirty(); drawDict(); };
let dictTimer = null, dictSaving = false;
function dictAutoSave() { clearTimeout(dictTimer); dictTimer = setTimeout(() => dictSaveNow(true), 600); }
async function dictSaveNow(auto) {
  if (dictSaving) { dictAutoSave(); return; }
  const bad = ST.dict.findIndex((e) => !(e.키워드 || "").trim() && e.출처 !== "카드");
  if (bad >= 0) { $("dictMsg").textContent = `${bad + 1}번 줄 키워드를 넣으면 바로 저장됩니다`; return; }
  dictSaving = true; $("dictMsg").textContent = "저장 중…";
  const r = await api("/api/dict", { entries: ST.dict }).finally(() => { dictSaving = false; });
  if (r.ok) {
    ST.dictDirty = false; $("dictSave").disabled = true; ST.ov = null; ST.meta = null;
    $("dictMsg").textContent = (auto ? "바로 저장했습니다" : "저장했습니다") + ` (${new Date().toLocaleTimeString("ko-KR")}) — 모든 거래를 다시 분류했습니다` + (r.saved === false ? " · 엑셀 파일은 대기 중(위 알림줄)" : "");
    if (r.saved === false && ST.lastSaveReason !== r.reason) saveMsg(r); else if (r.saved) ST.lastSaveReason = "";
    if (!auto) loadDict();
  } else { $("dictMsg").textContent = "저장하지 못했습니다: " + (r.error || ""); toast(r.error || "저장하지 못했습니다"); }
}
$("dictSave").onclick = () => dictSaveNow(false);

/* ───────── 설정 ───────── */
async function loadSettings() {
  const s = await api("/api/settings");
  $("sFolder").value = s.ledger_root || ""; $("sOut").textContent = s.output_dir ? "엑셀 저장 위치: " + s.output_dir : "아직 정하지 않음";
  $("sOwner").value = s.owner_name || ""; $("sSalary").value = (s.salary_keywords || []).join(", ");
  $("sBasis").value = s.month_basis || "급여"; $("sDay").value = s.salary_day || 10; $("sMin").value = s.salary_min ?? 1000000;
  $("sStock").value = (s.stock_keywords || []).join(", "); $("sOwn").value = (s.own_account_keywords || []).join(", "); $("sBudget").value = s.monthly_budget || 0;
  $("sIps").value = (s.allowed_ips || []).join("\n");
  const urls = (s.urls || []).map((u) => `<b>${esc(u)}</b>`).join(" 또는 ") || "(이 PC 주소를 찾지 못했습니다)";
  $("sIpInfo").innerHTML = s.login_enabled
    ? `휴대폰·다른 PC에서 접속할 주소: ${urls}<br>이 PC에서: ${esc(s.local_url || "")}<br>지금 허용: ${(s.ip_rules || []).map(esc).join(" · ") || "이 PC만"}<br>지금 이 기기 주소: <b>${esc(s.your_ip)}</b>`
    : `<b class="neg">시험 기간(로그인 꺼짐): 이 PC에서만 열립니다.</b> 다른 PC·휴대폰은 연결 자체가 안 됩니다.<br>주소: <b>${esc(s.local_url || "")}</b> (= http://localhost:${esc(location.port || "8785")}/)<br>로그인을 켜면 위 허용 주소의 기기(휴대폰 등)에서도 열립니다.`;
  const on = !!s.login_enabled;
  $("loginInfo").innerHTML = on
    ? "지금: <b>로그인 켜짐</b> — 비밀번호와 OTP를 넣어야 들어옵니다. 한 번 로그인하면 " + (s.session_hours || 12) + "시간 동안 유지됩니다(다시 설치·재부팅해도)."
    : "지금: <b class='neg'>로그인 꺼짐 (시험 기간)</b> — 허용된 주소(위 접속 허용 주소)의 기기는 비밀번호 없이 들어옵니다. 시험이 끝나면 켜 주세요.";
  $("loginToggle").textContent = on ? "로그인 끄기" : (s.login_setup ? "로그인 켜기" : "로그인 켜기 (비밀번호·OTP 처음 설정)");
  $("loginToggle").classList.toggle("hidden", !s.is_local);
  $("pwCard").classList.toggle("hidden", !on);
  $("logout").classList.toggle("hidden", !on);
  ST.loginInfo = { on, setup: !!s.login_setup };
  $("sKakaoMsg").textContent = s.has_kakao_key ? "키가 저장되어 있습니다 (바꾸려면 새 키를 넣고 저장, 지우려면 빈 칸으로 저장)" : "키 없음 — 검색 링크만 씁니다";
  $("verInfo").textContent = `버전 ${s.version} · 설정·로그는 프로그램 폴더의 data 폴더에 있습니다`;
  ["openExcel", "openFolder", "sPick"].forEach((id) => $(id).classList.toggle("hidden", !s.is_local));
  const b = await api("/api/backups");
  $("bkList").innerHTML = (b.backups || []).slice(0, 15).map((x) => `<div class="row" style="justify-content:space-between;border-bottom:1px solid var(--line);padding:3px 0"><span>${esc(x.이름)}</span><span class="muted">${x.시각}</span><button class="btn sm" data-rb="${esc(x.이름)}">이것으로 복구</button></div>`).join("") || "<span class='muted'>아직 없습니다</span>";
  $("bkList").querySelectorAll("[data-rb]").forEach((bt) => bt.onclick = async () => {
    if (!confirm(bt.dataset.rb + " 로 되돌릴까요? 지금 파일은 백업 폴더에 따로 보관됩니다.")) return;
    const r = await api("/api/restore", { name: bt.dataset.rb }); toast(r.ok ? "복구했습니다" : r.error); refreshAll();
  });
}
$("sSave").onclick = async () => {
  $("sMsg").textContent = "저장하고 엑셀을 다시 만드는 중…";
  const r = await api("/api/settings", { folder: $("sFolder").value, owner: $("sOwner").value, salary: $("sSalary").value, basis: $("sBasis").value,
    salary_day: $("sDay").value, salary_min: $("sMin").value, stock: $("sStock").value, own: $("sOwn").value, budget: $("sBudget").value });
  $("sMsg").textContent = r.ok ? (r.saved === false ? "설정은 저장, 엑셀은 대기: " + r.reason : "저장했습니다") : r.error;
  if (r.ok) { $("globalBanner").innerHTML = ""; ST.ov = null; ST.month = null; loadSettings(); loadHomeData().then(() => statusLine(ST.ov.status)); }
};
$("sIpSave").onclick = async () => { const r = await api("/api/settings", { ips: $("sIps").value }); toast(r.ok ? "접속 주소를 저장했습니다" : r.error); loadSettings(); };
$("sPick").onclick = async () => { const r = await api("/api/pick_folder", {}); if (r.folder) $("sFolder").value = r.folder; else if (r.error) toast(r.error); };
$("pGo").onclick = async () => { const r = await api("/api/password", { old: $("pOld").value, new: $("pNew").value, new2: $("pNew2").value, code: $("pCode").value }); $("pMsg").textContent = r.ok ? "바꿨습니다. 다시 로그인하세요." : r.error; if (r.ok) setTimeout(() => location.href = "/login", 1200); };
$("openExcel").onclick = async () => { const r = await api("/api/open", { what: "excel", year: (ST.month || "").slice(0, 4) }); if (r.error) toast(r.error); };
$("openFolder").onclick = async () => { const r = await api("/api/open", { what: "folder" }); if (r.error) toast(r.error); };
/* ───────── 업데이트 (zip 받아 다시 설치하지 않아도 됨) ───────── */
async function waitRestart(oldVer) {
  await new Promise((ok) => setTimeout(ok, 2500));
  for (let i = 0; i < 40; i++) {
    try {
      const r = await fetch("/api/meta", { cache: "no-store" });
      if (r.ok || r.status === 401) { const j = await r.json().catch(() => ({})); if (!oldVer || (j.status && j.status.version !== oldVer)) return true; }
    } catch (e) { /* 다시 켜지는 중 */ }
    await new Promise((ok) => setTimeout(ok, 1000));
  }
  return false;
}
async function checkUpdate(quiet) {
  const r = await api("/api/update/check");
  ST.update = r;
  const box = $("updOut");
  if (box) box.innerHTML = r.error ? `<span class="neg">${esc(r.error)}</span>`
    : r.available ? `새 버전 <b>${esc(r.latest)}</b> 이 있습니다 (지금 ${esc(r.current)}). <button class="btn sm primary" id="updGo">지금 업데이트</button>`
    : `최신 버전입니다 (${esc(r.current)}).`;
  if ($("updGo")) $("updGo").onclick = () => doUpdate("/api/update/apply");
  const nb = $("updBanner");
  if (nb) { nb.classList.toggle("hidden", !r.available); if (r.available) nb.innerHTML = `새 버전 <b>${esc(r.latest)}</b> 이 있습니다. <button class="btn sm primary" id="updGo2">지금 업데이트</button> <span class="muted small">(데이터·설정은 그대로, 다시 설치할 필요 없음)</span>`; }
  if ($("updGo2")) $("updGo2").onclick = () => doUpdate("/api/update/apply");
  return r;
}
async function doUpdate(url, body) {
  const old = (ST.update && ST.update.current) || "";
  if (!confirm("업데이트할까요? 프로그램 코드만 바뀌고 데이터·설정·엑셀은 그대로입니다. 잠깐 꺼졌다 다시 켜집니다.")) return;
  toast("업데이트하는 중… (받는 데 10~30초)", 30000);
  const r = await api(url, body || {}, body ? { "Content-Type": "application/octet-stream" } : undefined);
  if (r.error) { toast(r.error, 10000); return; }
  toast(`${r.old} → ${r.new} 로 바꿨습니다. 다시 켜는 중…`, 20000);
  if (r.restart === false) { toast(`${r.old} → ${r.new} 로 바꿨습니다. 가계부를 껐다 켜 주세요.`, 15000); return; }
  const ok = await waitRestart(old);
  if (ok) location.reload(); else toast("다시 켜지지 않았습니다. 바탕화면의 '개인 가계부'를 눌러 켜 주세요.", 15000);
}
$("updCheck").onclick = () => checkUpdate(false);
$("updFile").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return;
  await doUpdate("/api/update/upload", await f.arrayBuffer());
  e.target.value = "";
};
$("sKakaoSave").onclick = async () => {
  const r = await api("/api/settings", { kakao_rest_key: $("sKakao").value.trim() });
  if (r.error) return toast(r.error);
  $("sKakao").value = ""; $("sKakaoMsg").textContent = r.has_kakao_key ? "저장했습니다 — [새는 돈] 탭에서 '업종 웹에서 찾기'를 누르세요" : "키를 지웠습니다";
};
$("loginToggle").onclick = async () => {
  const on = ST.loginInfo && ST.loginInfo.on;
  const msg = on ? "로그인을 끌까요? 허용된 주소의 기기는 비밀번호 없이 들어오게 됩니다."
    : (ST.loginInfo.setup ? "로그인을 켤까요? 다음부터 비밀번호와 OTP로 들어옵니다."
      : "로그인을 켜면 비밀번호와 휴대폰 OTP를 정하는 처음 설정 화면으로 갑니다. 켤까요?");
  if (!confirm(msg)) return;
  const r = await api("/api/settings", { login_enabled: !on });
  if (r.error) return toast(r.error);
  if (r.restart) { toast(r.login ? "로그인을 켰습니다 — 다시 켜는 중…" : "로그인을 껐습니다 — 이 PC에서만 열리게 다시 켜는 중…", 8000); await waitRestart(); location.href = "/"; return; }
  if (r.login) { location.href = "/"; return; }
  toast("로그인을 껐습니다"); loadSettings();
};
$("saveTest").onclick = async () => {
  $("saveTest").disabled = true; $("saveTestOut").textContent = "시험하는 중… 막혀 있으면 원인까지 찾습니다 (최대 1~2분)";
  const r = await api("/api/save_test", {});
  $("saveTest").disabled = false;
  let txt = r.error || (r.lines || []).join("\n");
  const c = r.cause;
  if (c) txt += `\n\n【찾은 원인】 ${c.제목} (확실함: ${c.확실함})\n【근거】 ${c.설명}\n【해결 방법】\n` + (c.해결 || []).map((x, i) => `  ${i + 1}. ${x}`).join("\n") + (c.파일 ? `\n\n자세한 보고서: ${c.파일} — 이 파일을 보내 주세요` : "");
  $("saveTestOut").textContent = txt;
  refreshAll();
};
$("dlExcel").onclick = () => { location.href = "/api/download?year=" + ((ST.month || "").slice(0, 4) || new Date().getFullYear()); };
$("logout").onclick = async () => { await api("/api/logout", {}); location.href = "/login"; };

/* 시작 */
window.addEventListener("resize", () => { clearTimeout(ST.rt); ST.rt = setTimeout(drawHome, 150); });
go((location.hash || "#home").slice(1) || "home");
setTimeout(() => { const k = "updChecked", now = Date.now(); if (now - (+localStorage.getItem(k) || 0) > 6 * 3600e3) { localStorage.setItem(k, now); checkUpdate(true).catch(() => {}); } }, 3000);
