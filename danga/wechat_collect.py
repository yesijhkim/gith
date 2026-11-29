"""[HDAON 컴퓨터에서 실행] 위챗 3개 방의 대화를 가져와 공유폴더 wechat.db 에 저장한다. 사람 손 없이 1시간마다 실행.

1단계: wxauto 로 위챗 PC 화면의 대화를 '글자 그대로' 읽는다(OCR 불필요).
2단계: 1단계가 안 되면(위챗 버전 등) 그 방 화면을 자동 캡처해서 기존 OCR 프로그램으로 글자를 읽는다.
읽기만 한다. 위챗에 글을 보내지 않는다.

설정(danga_local.json): data_dir, wechat_rooms(방 전체 이름 목록, 필수), ocr_cmd(기존 OCR 프로그램 명령. 이미지 경로를
마지막 인자로 받아 글자를 표준출력으로 내는 형태. 예: ["python", "D:\\\\...\\\\ocr.py"])
필요 패키지(무료): pip install wxauto pillow pyautogui pyperclip
작업 스케줄러 등록 예: schtasks /Create /SC HOURLY /TN DAON_WECHAT /TR "python <경로>\\wechat_collect.py"
주의: 화면 잠금 상태에서는 캡처/화면 읽기가 안 된다. 위챗 PC가 로그인돼 있어야 한다.
"""
import json, os, sqlite3, subprocess, sys, time
from datetime import datetime
import core, wechat



def cfg():
    if os.path.exists(core.LOCAL_CFG):
        with open(core.LOCAL_CFG, encoding="utf-8") as f:
            return json.load(f)
    return {}


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    try:
        with open(core.data_path("wechat_collect.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- 1단계: wxauto (글자 직접)
def read_with_wxauto(room, now):
    from wxauto import WeChat          # 없거나 위챗 버전이 안 맞으면 예외 -> 2단계
    wx = WeChat()
    wx.ChatWith(room)
    time.sleep(1.5)
    try:
        wx.LoadMoreMessage()
    except Exception:
        pass
    lines = []
    for m in wx.GetAllMessage():
        typ = getattr(m, "type", None)
        content = getattr(m, "content", None)
        sender = getattr(m, "sender", None)
        if content is None and isinstance(m, (list, tuple)):     # 옛 버전: [보낸사람, 내용, id]
            sender, content = m[0], m[1]
        if content is None:
            continue
        lines.append(str(content))     # 시간 표시 줄도 그대로 넣으면 ocr_to_messages 가 시각으로 인식
    if not lines:
        raise RuntimeError("wxauto 로 읽은 메시지가 없음")
    return wechat.ocr_to_messages("\n".join(lines), now.isoformat(timespec="minutes"))


# ---------------------------------------------------------------- 2단계: 화면 캡처 + 기존 OCR
def capture_room(room, out_dir):
    import ctypes, pyautogui, pyperclip
    from PIL import ImageGrab
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW("WeChatMainWndForPC", None) or user32.FindWindowW(None, "微信") or user32.FindWindowW(None, "WeChat")
    if not hwnd:
        raise RuntimeError("위챗 창을 찾지 못함(로그인/실행 확인)")
    user32.ShowWindow(hwnd, 9); user32.SetForegroundWindow(hwnd); time.sleep(0.8)
    pyautogui.hotkey("ctrl", "f"); time.sleep(0.5)
    pyperclip.copy(room); pyautogui.hotkey("ctrl", "v"); time.sleep(1.2); pyautogui.press("enter"); time.sleep(1.5)
    import ctypes.wintypes as wt
    rect = wt.RECT(); user32.GetWindowRect(hwnd, ctypes.byref(rect))
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{datetime.now():%Y%m%d_%H%M%S}.png")
    ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom)).save(path)
    return path


def ocr(path, ocr_cmd):
    if not ocr_cmd:
        raise RuntimeError("ocr_cmd 설정 없음: 캡처만 저장함")
    cmd = (ocr_cmd if isinstance(ocr_cmd, list) else [ocr_cmd]) + [path]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
    if r.returncode != 0:
        raise RuntimeError(f"OCR 실패: {r.stderr[:200]}")
    return r.stdout


def main():
    c = cfg()
    rooms = c.get("wechat_rooms")
    if not rooms:
        sys.exit("danga_local.json 에 wechat_rooms(방 전체 이름 목록)를 적어 주세요.")
    db = sqlite3.connect(core.data_path("wechat.db"), timeout=30)
    now = datetime.now()
    for room in rooms:
        try:
            msgs = read_with_wxauto(room, now)
            log(f"[{room}] wxauto {len(msgs)}개 읽음, 새로 저장 {wechat.save_messages(db, room, msgs, 'wxauto')}")
            continue
        except Exception as e:
            log(f"[{room}] wxauto 안 됨 -> 화면 캡처로 전환 ({e})")
        try:
            path = capture_room(room, core.data_path(os.path.join("wechat_capture", wechat.manager_of_room(room) or "etc")))
            text = ocr(path, c.get("ocr_cmd"))
            msgs = wechat.ocr_to_messages(text, now.isoformat(timespec="minutes"))
            log(f"[{room}] OCR {len(msgs)}개 읽음, 새로 저장 {wechat.save_messages(db, room, msgs, 'ocr')} ({path})")
        except Exception as e:
            log(f"[{room}] 실패: {e}")
    db.close()


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("wechat_collect.py 는 위챗이 설치된 윈도우 컴퓨터(HDAON)에서 실행합니다.")
    main()
