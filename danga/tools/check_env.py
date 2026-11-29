"""연결 직후 한 번 실행하는 자동 점검 (읽기만 함, 토큰·암호는 읽지 않음).  사용: python tools/check_env.py
공유폴더, 마진 설정, 카톡 DB, 텔레그램 DB, 위챗 수집 준비 상태를 한글로 알려준다."""
import os, sys, importlib
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import core, sources

OK, NG = "  [정상]", "  [문제]"
EXPECT = {
    "kakao_db": {"our_replies": {"vendor", "ts", "item_name", "comp", "price", "raw"},
                 "item_map": {"saj_key", "yarn_name"}},
    "bot_db": {"chats": {"chat_id", "role"}, "messages": {"chat_id", "sent_at", "text"}},
}


def cols(db, table):
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def main():
    bad = 0
    print("■ 1. 데이터 폴더(공유폴더)")
    try:
        d = core.data_dir(); print(OK, d)
    except Exception as e:
        print(NG, e); return 1
    print("■ 2. 거래처 마진 설정")
    r = None
    try:
        r = core.load_rules()
        print(OK, f"고정 {len(r['fixed_rate'])}곳, 구간 {len(r['tiered_customers'])}곳, 기본 {r['default_rate']}%")
    except Exception as e:
        print(NG, e); bad += 1
    for key, label in (("kakao_db", "■ 3. 카톡 DB"), ("bot_db", "■ 4. 텔레그램 DB")):
        print(label)
        try:
            db = sources.open_ro(sources.setting(key))
            for t, need in EXPECT[key].items():
                miss = need - cols(db, t)
                print(NG if miss else OK, f"{t}: " + (f"없는 칸 {sorted(miss)}" if miss else
                      f"{db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}건"))
                bad += bool(miss)
            if key == "kakao_db":
                last = db.execute("SELECT MAX(ts) FROM our_replies").fetchone()[0]
                vend = [x[0] for x in db.execute("SELECT DISTINCT vendor FROM our_replies")]
                known = (set(r["fixed_rate"]) | set(r["tiered_customers"])) if r else set()
                print(OK, f"가장 최근 알려준 단가: {last}, 거래처 {len(vend)}곳")
                odd = [v for v in vend if v not in known]
                if odd:
                    print("  [참고] 마진 설정에 없는 거래처(기본 마진 적용):", ", ".join(odd[:15]))
            else:
                n = db.execute("SELECT COUNT(*), MAX(m.sent_at) FROM messages m JOIN chats c ON c.chat_id=m.chat_id WHERE c.role='price'").fetchone()
                print(OK if n[0] else NG, f"단가방 글 {n[0]}건, 가장 최근 {n[1]}"); bad += not n[0]
            db.close()
        except Exception as e:
            print(NG, e); bad += 1
    print("■ 5. 위챗 수집 준비")
    c = {}
    try:
        import wechat_collect
        c = wechat_collect.cfg()
    except Exception:
        pass
    print(OK if c.get("wechat_rooms") else NG, f"방 설정 {len(c.get('wechat_rooms') or [])}개")
    bad += not c.get("wechat_rooms")
    print(OK if c.get("ocr_cmd") else "  [참고]", "OCR 프로그램 " + ("연결됨" if c.get("ocr_cmd") else "미설정(1단계 글자 읽기가 되면 없어도 됨)"))
    for m in ("wxauto", "PIL", "pyautogui", "pyperclip"):
        try:
            importlib.import_module(m); print(OK, f"{m} 설치됨")
        except Exception:
            print("  [설치 필요]", m)
    wp = os.path.join(d, "wechat.db")
    print(OK if os.path.exists(wp) else "  [참고]", "wechat.db " + ("있음" if os.path.exists(wp) else "아직 없음(수집 전)"))
    print("\n결과:", "모두 정상" if not bad else f"문제 {bad}건 — 위 [문제] 줄을 확인")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
