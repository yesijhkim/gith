"""[시놀로지 도커 안에서 실행] 단가 프로그램을 항상 켜 두고, GitHub 의 최신 코드를 스스로 받아 바꿔 끼운다.
- 10분마다 지정 브랜치의 최신 커밋을 확인 → 새 코드면 내려받아 테스트 실행 → 모두 통과할 때만 교체·재시작
  (테스트가 실패하면 기존 버전을 그대로 계속 돌린다)
- 서버가 죽으면 다시 켠다. 기록은 데이터 폴더의 deploy.log
- 저장소가 비공개가 되면 데이터 폴더의 github_token 파일(읽기 전용 토큰)을 읽어 쓴다. 토큰은 화면·기록에 찍지 않는다.
환경변수: DANGA_REPO(예: owner/repo), DANGA_BRANCH, DANGA_DATA, CHECK_MINUTES(기본 10), PORT(기본 8765)
표준 라이브러리만 사용.
"""
import io, json, os, shutil, subprocess, sys, tempfile, time, urllib.request, zipfile
from datetime import datetime

REPO = os.environ.get("DANGA_REPO", "")
BRANCH = os.environ.get("DANGA_BRANCH", "")
DATA = os.environ.get("DANGA_DATA", "/data/danga")
REL = os.environ.get("RELEASES", "/srv/releases")
PORT = os.environ.get("PORT", "8765")
EVERY = int(os.environ.get("CHECK_MINUTES", "10")) * 60


def log(m):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {m}"
    print(line, flush=True)
    try:
        with open(os.path.join(DATA, "deploy.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _get(url, accept=None):
    req = urllib.request.Request(url, headers={"User-Agent": "danga-deployer"})
    if accept:
        req.add_header("Accept", accept)
    tp = os.path.join(DATA, "github_token")
    if os.path.exists(tp):
        with open(tp, encoding="utf-8") as f:
            req.add_header("Authorization", "Bearer " + f.read().strip())
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def latest_sha():
    from urllib.parse import quote
    return _get(f"https://api.github.com/repos/{REPO}/commits/{quote(BRANCH, safe='')}", "application/vnd.github.sha").decode().strip()


def fetch(sha):
    """해당 커밋의 danga 폴더만 풀어서 releases/<sha7> 에 둔다."""
    dest = os.path.join(REL, sha[:7])
    if os.path.exists(os.path.join(dest, "server.py")):
        return dest
    z = zipfile.ZipFile(io.BytesIO(_get(f"https://api.github.com/repos/{REPO}/zipball/{sha}")))
    tmp = dest + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    for n in z.namelist():
        parts = n.split("/", 1)
        if len(parts) < 2 or not parts[1].startswith("danga/") or n.endswith("/"):
            continue
        out = os.path.join(tmp, parts[1][len("danga/"):])
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(z.read(n))
    os.replace(tmp, dest)
    return dest


def tests_pass(d):
    """새 코드의 테스트를 임시 폴더로 돌린다(실제 데이터는 건드리지 않음)."""
    env = {k: v for k, v in os.environ.items() if k not in ("KAKAO_DB", "BOT_DB")}
    env["DANGA_DATA"] = tempfile.mkdtemp()
    for t in sorted(f for f in os.listdir(d) if f.startswith("test_") and f.endswith(".py")):
        r = subprocess.run([sys.executable, t], cwd=d, env=env, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            log(f"테스트 실패 {t}: {(r.stderr or r.stdout)[-300:]}")
            return False
    return True


def start(d, sha):
    env = dict(os.environ, DANGA_HOST="0.0.0.0", DANGA_VERSION=f"{sha[:7]} ({BRANCH})")
    log(f"서버 시작 {sha[:7]}")
    return subprocess.Popen([sys.executable, "server.py", PORT], cwd=d, env=env)


def cleanup(keep):
    vs = sorted((os.path.join(REL, x) for x in os.listdir(REL) if not x.endswith(".tmp")), key=os.path.getmtime)
    for v in vs[:-3]:
        if os.path.basename(v) != keep[:7]:
            shutil.rmtree(v, ignore_errors=True)


def step(state):
    """한 번 확인: 새 커밋이면 받아서 테스트 → 통과 시 교체. state: {'sha','dir','failed','proc'}"""
    try:
        sha = latest_sha()
        if sha not in (state.get("sha"), state.get("failed")):
            log(f"새 코드 발견 {sha[:7]} → 내려받아 테스트")
            d = fetch(sha)
            if tests_pass(d):
                p = state.get("proc")
                if p:
                    p.terminate(); p.wait(timeout=30)
                state.update(sha=sha, dir=d, failed=None, proc=start(d, sha))
                with open(os.path.join(REL, "current.json"), "w") as f:
                    json.dump({"sha": sha, "dir": d, "at": datetime.now().isoformat(timespec="seconds")}, f)
                cleanup(sha)
            else:
                state["failed"] = sha                    # 같은 실패 커밋은 다시 받지 않음(다음 커밋을 기다림)
                log("테스트 실패 → 기존 버전 유지")
    except Exception as e:
        log(f"업데이트 확인 실패(기존 버전 계속): {e}")
    p = state.get("proc")
    if p and p.poll() is not None and state.get("dir"):
        log(f"서버가 멈춤(종료코드 {p.returncode}) → 다시 시작")
        state["proc"] = start(state["dir"], state["sha"])
    return state


def main():
    if not REPO or not BRANCH:
        sys.exit("DANGA_REPO, DANGA_BRANCH 환경변수가 필요합니다.")
    os.makedirs(REL, exist_ok=True)
    cf = os.path.join(REL, "current.json")
    state = json.load(open(cf)) if os.path.exists(cf) else {}
    if state.get("dir") and os.path.exists(state["dir"]):   # GitHub 가 안 돼도 마지막 정상 버전으로 바로 시작
        state["proc"] = start(state["dir"], state["sha"])
    while True:
        step(state)
        time.sleep(EVERY)


if __name__ == "__main__":
    main()
