FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 TZ=Asia/Seoul GCAL_ALLOW_DELETE=false
RUN python -m pip install --no-cache-dir firebase-admin google-api-python-client google-auth tzdata
COPY scripts/sync_gcal.py scripts/run_gcal_locked.py /app/
USER 65532:65532
CMD ["python", "/app/run_gcal_locked.py"]
