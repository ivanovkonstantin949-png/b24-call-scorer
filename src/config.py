import os

# Bitrix24
B24_WEBHOOK_SECRET = os.environ.get("B24_WEBHOOK_SECRET", "")
B24_DOMAIN = os.environ.get("B24_DOMAIN", "")
B24_OUTBOUND_HOOK = os.environ.get("B24_OUTBOUND_HOOK", "")

# Google
GOOGLE_SA_JSON = os.environ.get("GOOGLE_SA_JSON", "/app/sa.json")
GDRIVE_MYMEET_ROOT = os.environ.get("GDRIVE_MYMEET_ROOT", "")
GSHEET_ID_BRIEFING = os.environ.get("GSHEET_ID_BRIEFING", "")
GSHEET_ID_KP = os.environ.get("GSHEET_ID_KP", "")

# OpenRouter (OpenAI-compatible)
OPENAI_API_KEY = os.environ.get("OPENROUTER_API_KEY", os.environ.get("OPENAI_API_KEY", ""))
OPENAI_BASE_URL = os.environ.get("BASE_URL", "https://api.openai.com/v1")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "whisper-1")
GPT_MODEL = os.environ.get("GPT_MODEL", "openai/gpt-4o")

# Локальная транскрибация (faster-whisper, CPU, без API — как в Jarvis).
# OpenRouter не умеет /audio/transcriptions, поэтому аудио транскрибируем локально.
LOCAL_WHISPER_MODEL = os.environ.get("LOCAL_WHISPER_MODEL", "small")
LOCAL_WHISPER_DEVICE = os.environ.get("LOCAL_WHISPER_DEVICE", "cpu")
LOCAL_WHISPER_COMPUTE = os.environ.get("LOCAL_WHISPER_COMPUTE", "int8")
LOCAL_WHISPER_BEAM = int(os.environ.get("LOCAL_WHISPER_BEAM", "1"))
# VAD отсекает тишину/паузы — заметно ускоряет длинные звонки
LOCAL_WHISPER_VAD = os.environ.get("LOCAL_WHISPER_VAD", "1") == "1"

# App
PORT = int(os.environ.get("PORT", "8000"))
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
