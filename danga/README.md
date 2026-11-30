# 단가 프로그램

## 실행
`python3 server.py` → 브라우저에서 `http://localhost:8765` (Python 3 표준 라이브러리만 사용)

## 시놀로지 도커에서 항상 켜 두기 (권장)
`deploy/` 폴더: Container Manager > 프로젝트 > 생성 → 이 폴더 선택. `.env.example` 을 `.env` 로 복사해 경로·브랜치를 적는다.
시놀로지 쪽 포트는 **8795**(8765는 매입내역 프로그램이 사용 중). 컨테이너가 10분마다 GitHub 최신 코드를 받아 **테스트가 통과할 때만** 교체·재시작한다. 첫 접속 때 관리자 계정을 만든다.
따라 하기 쉬운 단계별 설치 순서: [`deploy/INSTALL_SYNOLOGY.md`](deploy/INSTALL_SYNOLOGY.md)

## 데이터 저장 규정
모든 데이터(DB, 마진·환율·부가세 설정, 상품 담당자표)는 **회사 공유폴더(AI업무)** 에 저장한다.
회사/집 어디서든 같은 데이터로 이어서 쓰기 위한 규정이다.
- 경로는 저장소에 적지 않는다. `server.py` 옆에 `danga_local.json` 을 만들어 `{"data_dir": "<공유폴더 경로>"}` 로 지정한다(저장소에서 제외됨).
- 공유폴더에 연결되지 않으면 오류를 내고 멈춘다(내 컴퓨터에 따로 저장하지 않음).
- 공유폴더에 `margin_rules.json`(거래처별 마진 설정)이 있어야 한다. 형식은 `margin_rules.template.json` 참고. 없으면 계산하지 않고 오류를 낸다.
- 선택: 공유폴더의 `te_products.csv`(product,manager) 가 있으면 상품-담당자 표로 읽는다.
- 같은 DB를 **두 곳에서 동시에 열지 않는다**(공유폴더의 SQLite는 동시 쓰기에 약함).

## 읽는 자료 (읽기 전용, 설정값으로 지정)
- `KAKAO_DB` (또는 danga_local.json 의 `kakao_db`): 카톡 수집 DB — `our_replies`(우리가 알려준 단가), `item_map`(사종↔품명)
- `BOT_DB` (또는 `bot_db`): 텔레그램 저장 DB — `chats.role='price'` 인 단가방의 `messages`
- 둘 중 하나가 연결되지 않아도 화면에 경고만 띄우고 나머지로 계속 동작한다.
- 이 프로그램은 카톡/텔레그램을 **수집하거나 보내지 않는다** (기존 프로그램이 수집, getUpdates 사용 안 함).
- 위챗: `wechat_collect.py` 를 위챗이 켜진 윈도우 컴퓨터에서 작업 스케줄러로 1시간마다 실행 → 공유폴더 `wechat.db`.
  1단계 wxauto 로 글자 직접 읽기, 안 되면 2단계 화면 캡처 + 기존 OCR 프로그램(`ocr_cmd`). 읽기만 하고 보내지 않는다.
  `danga_local.json` 에 `wechat_rooms`(방 전체 이름), `ocr_cmd` 지정. 패키지: `pip install wxauto pillow pyautogui pyperclip`
- 시험 자료(가짜): `python tools/make_test_data.py <폴더>` → `test_kakao.db`, `test_bot.db`

## 저장소에 두지 않는 것
거래처 이름, 거래처별 마진율, 상품 목록, 내부 서버 경로는 이 저장소에 올리지 않는다.

## 제작 정보 (오른쪽 위 링크)
화면 오른쪽 위 **ⓘ 제작 정보** → 이 프로그램을 만든 규정, 전체 구조, 절차, 데이터 출처, 지금 상태(자동), 변경 결과 기록.
내용은 `PROGRAM_INFO.md` 를 그때그때 읽어 보여 주므로, 프로그램을 고칠 때 이 파일의 7절(변경 결과 기록)도 반드시 함께 고친다.

## 테스트
`python3 test_core.py && python3 test_kakao.py && python3 test_sources.py && python3 test_wechat.py && python3 test_program_info.py && python3 test_auth.py && python3 test_deploy.py` (임시 폴더와 예시 설정을 사용하므로 공유폴더를 건드리지 않는다)
