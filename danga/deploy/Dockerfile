# 단가 프로그램 — 시놀로지 Container Manager 용 (DS218+ = x86_64)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
ENV TZ=Asia/Seoul PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /srv
COPY run_nas.py /srv/run_nas.py
EXPOSE 8765
CMD ["python", "/srv/run_nas.py"]
