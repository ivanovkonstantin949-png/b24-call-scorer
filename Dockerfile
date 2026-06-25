FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Предзагрузка faster-whisper модели в образ — чтобы первый звонок на VPS
# не качал ~500MB с HuggingFace (медленно + нужен интернет в рантайме).
ARG LOCAL_WHISPER_MODEL=small
ENV LOCAL_WHISPER_MODEL=${LOCAL_WHISPER_MODEL}
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('${LOCAL_WHISPER_MODEL}', device='cpu', compute_type='int8')"

COPY src/ ./src/

WORKDIR /app/src
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
