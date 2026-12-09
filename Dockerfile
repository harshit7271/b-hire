FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOSTED_MODE=true \
    USE_FAKE_CAMERA=true \
    ENABLE_TRACE=false \
    RESET_AFTER_LOGIN=true \
    STEP_WAIT_SECONDS=0 \
    STAGE_WAIT_SECONDS=0 \
    PORT=8765

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium

COPY . .

EXPOSE 8765

CMD ["python", "demo_runner.py", "--host", "0.0.0.0", "--no-browser"]
