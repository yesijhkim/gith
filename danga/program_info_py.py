"""프로그램 정보(제작 정보) 공통 부품 — Python http.server 용.
같은 폴더의 PROGRAM_INFO.md 와 program_info.js 를 아래 주소로 내보낸다(요청마다 파일을 새로 읽으므로 md를 고치면 바로 반영).
  /program-info         정보 화면
  /program-info.md      원문
  /program-info.js      공통 스크립트(오른쪽 상단 링크 + 화면 그리기)
  /program-info/status  지금 상태(JSON) — status_fn 으로 프로그램마다 내용을 정함
사용법(do_GET 맨 앞):
    r = program_info_py.handle(u.path, HERE, status_fn)
    if r: return self._send(r[0], ctype=r[1])          # r = (본문 str, content-type)
규정: 회사_업무_통합_인수인계\\00_공통환경_및_사용설명서\\05_프로그램정보_표시_규정.md
"""
import json, os

PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>제작 정보</title></head><body style="margin:0"><div id="pi-root"></div><script src="/program-info.js"></script></body></html>"""


def handle(path, here, status_fn=None):
    if path == "/program-info":
        return PAGE, "text/html"
    if path == "/program-info.md":
        p = os.path.join(here, "PROGRAM_INFO.md")
        if not os.path.exists(p):
            return "# 제작 정보 파일이 없습니다\n\nPROGRAM_INFO.md 를 만들어 주세요.", "text/plain"
        with open(p, encoding="utf-8") as f:
            return f.read(), "text/plain"
    if path == "/program-info.js":
        with open(os.path.join(here, "program_info.js"), encoding="utf-8") as f:
            return f.read(), "application/javascript"
    if path == "/program-info/status":
        try:
            s = status_fn() if status_fn else {}
        except Exception as e:                      # 상태 확인이 실패해도 화면은 열리게
            s = {"상태 확인 오류": str(e)}
        return json.dumps(s, ensure_ascii=False), "application/json"
    return None
