# 단가 프로그램 — 시놀로지 Container Manager 용 (DS218+ = x86_64)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
ENV TZ=Asia/Seoul PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /srv
COPY run_nas.py /srv/run_nas.py
# 기본 내장본: 빌드할 때 GitHub 최신 코드를 받아 넣어 둔다(실패해도 빌드는 계속, 실행 때 다시 받음)
ARG DANGA_REPO
ARG DANGA_BRANCH
RUN DANGA_REPO="$DANGA_REPO" DANGA_BRANCH="$DANGA_BRANCH" DANGA_DATA=/tmp RELEASES=/tmp/rel python /srv/run_nas.py --bundle || true
EXPOSE 8765
CMD ["python", "/srv/run_nas.py"]
