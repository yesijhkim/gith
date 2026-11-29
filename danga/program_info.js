/* 프로그램 정보(제작 정보) 공통 부품 — 모든 웹 화면 오른쪽 상단에 "ⓘ 제작 정보" 링크를 넣고,
   /program-info 페이지에서 PROGRAM_INFO.md 를 화면으로 보여 준다(외부 라이브러리 없음, 인터넷 없이 동작).
   사용법:  <script src="/program-info.js" defer></script>   (화면 HTML 맨 아래 한 줄)
   선택 설정: <script>window.PROGRAM_INFO={label:'ⓘ 제작 정보', page:'/program-info', md:'/program-info.md', status:'/program-info/status'}</script>
   링크 위치: id="pi-slot" 요소가 있으면 그 안에, 없으면 화면 오른쪽 위에 고정.
   규정: 회사_업무_통합_인수인계\00_공통환경_및_사용설명서\05_프로그램정보_표시_규정.md */
(function () {
  var C = Object.assign({ label: 'ⓘ 제작 정보', page: '/program-info', md: '/program-info.md', status: '/program-info/status' }, window.PROGRAM_INFO || {});
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function inline(s) {
    s = esc(s);
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+|\/[^)\s]*)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return s;
  }
  function md(text) {
    var L = String(text).replace(/\r/g, '').split('\n'), out = [], i = 0;
    while (i < L.length) {
      var l = L[i];
      if (/^```/.test(l)) { var b = []; i++; while (i < L.length && !/^```/.test(L[i])) b.push(esc(L[i++])); i++; out.push('<pre><code>' + b.join('\n') + '</code></pre>'); continue; }
      var h = l.match(/^(#{1,4})\s+(.*)/); if (h) { var n = h[1].length, id = 'h' + out.length; out.push('<h' + n + ' id="' + id + '">' + inline(h[2]) + '</h' + n + '>'); i++; continue; }
      if (/^\s*\|/.test(l)) { var rows = []; while (i < L.length && /^\s*\|/.test(L[i])) rows.push(L[i++]);
        var cells = function (r) { return r.trim().replace(/^\||\|$/g, '').split('|').map(function (c) { return c.trim(); }); };
        var t = '<div class="pi-scroll"><table><thead><tr>' + cells(rows[0]).map(function (c) { return '<th>' + inline(c) + '</th>'; }).join('') + '</tr></thead><tbody>';
        rows.slice(/^[\s|:-]+$/.test(rows[1] || '') ? 2 : 1).forEach(function (r) { t += '<tr>' + cells(r).map(function (c) { return '<td>' + inline(c) + '</td>'; }).join('') + '</tr>'; });
        out.push(t + '</tbody></table></div>'); continue; }
      if (/^\s*([-*]|\d+\.)\s+/.test(l)) { var ol = /^\s*\d+\./.test(l), it = [];
        while (i < L.length && /^\s*([-*]|\d+\.)\s+/.test(L[i])) it.push('<li>' + inline(L[i++].replace(/^\s*([-*]|\d+\.)\s+/, '')) + '</li>');
        out.push((ol ? '<ol>' : '<ul>') + it.join('') + (ol ? '</ol>' : '</ul>')); continue; }
      if (/^>\s?/.test(l)) { var q = []; while (i < L.length && /^>\s?/.test(L[i])) q.push(inline(L[i++].replace(/^>\s?/, ''))); out.push('<blockquote>' + q.join('<br>') + '</blockquote>'); continue; }
      if (/^\s*$/.test(l)) { i++; continue; }
      var p = []; while (i < L.length && !/^\s*$/.test(L[i]) && !/^(#{1,4}\s|```|\s*\||\s*([-*]|\d+\.)\s|>)/.test(L[i])) p.push(inline(L[i++]));
      out.push('<p>' + p.join('<br>') + '</p>');
    }
    return out.join('\n');
  }
  function statusHtml(s) {
    if (!s || typeof s !== 'object') return '';
    var rows = Object.keys(s).map(function (k) { var v = s[k]; if (v && typeof v === 'object') v = JSON.stringify(v); return '<tr><th>' + esc(k) + '</th><td>' + esc(v) + '</td></tr>'; }).join('');
    return '<section class="pi-live"><h2>지금 상태 (자동 확인, ' + esc(new Date().toLocaleString('ko-KR')) + ')</h2><table>' + rows + '</table></section>';
  }
  var css = '.pi-link{position:fixed;top:8px;right:10px;z-index:99999;font:600 12px/1 system-ui,"Malgun Gothic",sans-serif;padding:6px 9px;border-radius:999px;background:#2f5bd6;color:#fff!important;text-decoration:none;box-shadow:0 1px 4px rgba(0,0,0,.25)}' +
    '#pi-slot .pi-link{position:static;box-shadow:none}' +
    '.pi-page,.pi-page *{box-sizing:border-box}.pi-page th,.pi-page td{overflow-wrap:anywhere}.pi-page pre{white-space:pre-wrap}.pi-live h2{margin-top:6px}' +
    '.pi-page{max-width:980px;margin:0 auto;padding:16px;font:15px/1.6 system-ui,"Malgun Gothic",sans-serif;color:#1c2230;background:#fff}' +
    '.pi-page h1{font-size:22px}.pi-page h2{font-size:17px;border-bottom:1px solid #dde1e8;padding-bottom:4px;margin-top:26px}.pi-page h3{font-size:15px}' +
    '.pi-page table{border-collapse:collapse;width:100%;font-size:13px}.pi-page th,.pi-page td{border:1px solid #dde1e8;padding:5px 7px;text-align:left;vertical-align:top}' +
    '.pi-page th{background:#f5f6f8}.pi-page code{background:#f1f3f6;padding:1px 4px;border-radius:4px}.pi-page pre{background:#f1f3f6;padding:10px;overflow:auto}' +
    '.pi-page blockquote{margin:8px 0;padding:6px 12px;border-left:4px solid #2f5bd6;background:#f5f7ff}.pi-scroll{overflow-x:auto}.pi-live{border:1px solid #9fb4f0;border-radius:8px;padding:8px 12px;background:#f5f7ff}' +
    '.pi-toc{font-size:13px;background:#f5f6f8;padding:8px 12px;border-radius:8px}.pi-toc a{margin-right:10px}' +
    '@media(prefers-color-scheme:dark){.pi-page{background:#14171d;color:#e6e9ef}.pi-page th{background:#1d222b}.pi-page th,.pi-page td,.pi-page h2{border-color:#2e3542}.pi-page code,.pi-page pre,.pi-toc{background:#1d222b}.pi-page blockquote,.pi-live{background:#1a2033;border-color:#3b4f8f}body{background:#14171d}}';
  function addCss() { if (document.getElementById('pi-css')) return; var st = document.createElement('style'); st.id = 'pi-css'; st.textContent = css; document.head.appendChild(st); }
  function addLink() {
    var a = document.createElement('a'); a.className = 'pi-link'; a.href = C.page; a.target = '_blank'; a.rel = 'noopener'; a.textContent = C.label;
    a.title = '이 프로그램을 만든 규정, 전체 구조, 절차, 데이터 출처, 현재 상태, 변경 결과 기록';
    (document.getElementById('pi-slot') || document.body).appendChild(a);
  }
  function renderPage(root) {
    root.className = 'pi-page'; root.innerHTML = '<p>불러오는 중…</p>';
    Promise.all([
      fetch(C.md, { cache: 'no-store' }).then(function (r) { return r.ok ? r.text() : '# 제작 정보 파일이 없습니다\n\nPROGRAM_INFO.md 를 만들어 주세요.'; }),
      fetch(C.status, { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })
    ]).then(function (res) {
      var body = md(res[0]);
      var tmp = document.createElement('div'); tmp.innerHTML = body;
      var toc = Array.prototype.map.call(tmp.querySelectorAll('h2'), function (h) { return '<a href="#' + h.id + '">' + h.textContent + '</a>'; }).join('');
      var h1 = tmp.querySelector('h1'), title = '';
      if (h1) { title = h1.outerHTML; h1.parentNode.removeChild(h1); body = tmp.innerHTML; }
      root.innerHTML = title + (toc ? '<nav class="pi-toc">' + toc + '</nav>' : '') + statusHtml(res[1]) + body +
        '<p style="font-size:12px;opacity:.7;margin-top:30px">이 화면은 PROGRAM_INFO.md 파일을 그때그때 읽어 보여 줍니다. 파일을 고치면 새로고침만 하면 바로 바뀝니다.</p>';
      if (location.hash) { var t = document.getElementById(location.hash.slice(1)); if (t) t.scrollIntoView(); }
    });
  }
  function start() { addCss(); var root = document.getElementById('pi-root'); if (root) renderPage(root); else addLink(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  window.ProgramInfoMarkdown = md;
})();
