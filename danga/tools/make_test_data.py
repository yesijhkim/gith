"""지어낸 시험 자료 만들기 (실제 자료 아님).  사용: python tools/make_test_data.py <출력폴더>
kakao.db / bot.db 의 구조는 실제와 같게 만들고 내용만 가짜로 채운다."""
import os, sqlite3, sys


def make(out):
    os.makedirs(out, exist_ok=True)
    kp, bp = os.path.join(out, "test_kakao.db"), os.path.join(out, "test_bot.db")
    for p in (kp, bp):
        if os.path.exists(p): os.remove(p)
    k = sqlite3.connect(kp)
    k.executescript("""
CREATE TABLE rooms(room_id TEXT PRIMARY KEY, title TEXT, vendor TEXT, kind TEXT, collect INT, src_dir TEXT, msgs INT, first_date TEXT, last_date TEXT);
CREATE TABLE msgs(id TEXT PRIMARY KEY, room_id TEXT, ts TEXT, sender TEXT, side TEXT, text TEXT, is_img INT, img_file TEXT, img_exists INT);
CREATE TABLE our_replies(id INTEGER PRIMARY KEY, msg_id TEXT, room_id TEXT, vendor TEXT, ts TEXT, item_name TEXT, comp TEXT, price INTEGER, raw TEXT);
CREATE TABLE item_map(vendor TEXT, saj_key TEXT, yarn_name TEXT, comp TEXT, updated TEXT, source TEXT);
INSERT INTO rooms VALUES('r1','고정업체A & 다온','고정업체A','order',1,'',2,'2026-11-01','2026-11-20');
INSERT INTO rooms VALUES('r2','구간업체B & 다온','구간업체B','order',1,'',1,'2026-11-01','2026-11-25');
INSERT INTO msgs VALUES('m1','r1','2026-11-01 10:00','시험과장','theirs','ABC123 검정(001) 10KG 발주 부탁드립니다',0,'',0);
-- 우리가 알려준 단가(원/KG, 운임 4,200 포함·부가세 별도)
INSERT INTO our_replies VALUES(1,'m1','r1','고정업체A','2026-11-01 10:05','ABC123','W/N(70/30)',20000,'ABC123\nKG/ 20,000원 부가세 별도 입니다.');
INSERT INTO our_replies VALUES(2,'m2','r1','고정업체A','2026-11-20 14:00','ABC123','W/N(70/30)',36900,'ABC123\nKG/ 36,900원 부가세 별도 입니다.');
INSERT INTO our_replies VALUES(3,'m3','r2','구간업체B','2026-11-25 09:30','고객품명X','W/N(70/30)',47800,'고객품명X\nKG/ 47,800원 부가세 별도\n52,580원 부가세 포함 입니다.');
INSERT INTO our_replies VALUES(4,'m4','r2','구간업체B','2026-11-26 09:30','ZZZ999','C/N',30000,'');
-- 사종(거래처가 부르는 이름) <-> 현재 품명
INSERT INTO item_map VALUES('구간업체B','고객품명X','ABC123','W/N(70/30)','2026-11-02','확인');
-- 사진 발주서 글자인식(OCR)으로 잘못 읽힌 값(지어낸 예)
INSERT INTO item_map VALUES('고정업체A','COITON100꽈2','ABC123','CO표oN( 100)꽈2','2026-11-28','');
INSERT INTO item_map VALUES('구간업체B','ZZZ999','ZZZ999','C/N( 60/40)','2026-11-20','');
INSERT INTO item_map VALUES('구간업체B','ZZZ-999','ZZZ999','C/N(60/40)','2026-11-21','');
INSERT INTO item_map VALUES('고정업체A','ZZZ999','ZZZ999','C꽈N(60/40)','2026-11-29','');
""")
    k.commit(); k.close()
    b = sqlite3.connect(bp)
    b.executescript("""
CREATE TABLE chats(chat_id TEXT PRIMARY KEY, title TEXT, role TEXT, code TEXT);
CREATE TABLE messages(chat_id TEXT, msg_id INTEGER, sender TEXT, sent_at TEXT, text TEXT, file_name TEXT, raw TEXT);
INSERT INTO chats VALUES('-1','다온 단가 관련','price','');
INSERT INTO chats VALUES('-2','매입자료','purchase','');
INSERT INTO messages VALUES('-1',1,'시험','2026-11-10 09:00:00','ABC123
WOOL/NYLON(70/30) 1/15
RMB : 100원
KRW : 20,000원','','');
INSERT INTO messages VALUES('-1',2,'시험','2026-11-27 18:53:00','NEW ABC123 <새로운 업체>
TEN/N/Lin(83/12/5) 1/28
RMB : 94원
KRW : 18,800원','','');
INSERT INTO messages VALUES('-1',3,'시험','2026-11-27 16:04:00','M261127-1
MOH/W/N(20/47/33) 1/15
RMB : 255 / 273
KRW : 51,000 / 54,600','','');
INSERT INTO messages VALUES('-1',4,'시험','2026-11-27 16:10:00','','photo.jpg','');
INSERT INTO messages VALUES('-2',5,'시험','2026-11-28 10:00:00','ABC123
KRW : 1,000원','','');
""")
    b.commit(); b.close()
    return kp, bp


if __name__ == "__main__":
    print(*make(sys.argv[1] if len(sys.argv) > 1 else "test_data"), sep="\n")
