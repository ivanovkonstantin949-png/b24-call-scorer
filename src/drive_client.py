import io
import logging
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaInMemoryUpload
from config import GOOGLE_SA_JSON, GDRIVE_MYMEET_ROOT

log = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
]
TRANSCRIPT_KEYWORDS = ("транскрипт", "transcript", "mymeet", "запись", "встреч", "презентация-кп", "запись-кп")
AUDIO_MIMETYPES = {"audio/mpeg", "video/mp4", "audio/mp4", "audio/x-m4a", "audio/ogg"}
AUDIO_EXTENSIONS = (".mp3", ".mp4", ".mpeg", ".m4a", ".ogg", ".wav")
MAX_AUDIO_BYTES = 100 * 1024 * 1024  # 100 MB


def _svc():
    creds = service_account.Credentials.from_service_account_file(GOOGLE_SA_JSON, scopes=SCOPES)
    return build("drive", "v3", credentials=creds)


def find_client_folder(client_name: str) -> str | None:
    """Ищет папку клиента по имени во всём Drive."""
    if not client_name:
        return None
    svc = _svc()
    keyword = client_name.strip().split()[0]  # первое слово для поиска
    query = (
        f"mimeType='application/vnd.google-apps.folder' "
        f"and name contains '{keyword}' and trashed=false"
    )
    try:
        res = svc.files().list(q=query, fields="files(id,name)", pageSize=10).execute()
    except Exception as e:
        raise RuntimeError(f"Drive folder search failed: {e}") from e

    files = res.get("files", [])
    if not files:
        return None
    for f in files:
        if f["name"].lower() == client_name.lower():
            return f["id"]
    return files[0]["id"]


def find_kp_transcript(folder_id: str) -> str | None:
    """Ищет Google Doc транскрипта КП/встречи в папке клиента."""
    svc = _svc()
    items = _list_folder(svc, folder_id)
    for f in items:
        name_lower = f["name"].lower()
        mime = f["mimeType"]
        is_transcript = any(kw in name_lower for kw in TRANSCRIPT_KEYWORDS)
        is_doc = mime in (
            "application/vnd.google-apps.document",
            "text/plain",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        # Пропускаем аудио/видео — они обрабатываются отдельно
        is_media = mime in AUDIO_MIMETYPES or mime == "video/mp4"
        if is_transcript and is_doc and not is_media:
            log.info("Found KP transcript doc: %s", f["name"])
            return _download_doc_text(svc, f["id"], mime)
    return None


def find_brief_audio(folder_id: str) -> tuple[bytes, str] | None:
    """Возвращает (байты, имя) аудио-записи брифа из Drive (fallback когда нет Телефонии)."""
    svc = _svc()
    items = _list_folder(svc, folder_id)
    for f in items:
        name_lower = f["name"].lower()
        mime = f["mimeType"]
        is_audio = mime in AUDIO_MIMETYPES or any(name_lower.endswith(ext) for ext in AUDIO_EXTENSIONS)
        is_brief = "бриф" in name_lower or "brief" in name_lower
        if is_audio and is_brief:
            size = int(f.get("size", 0))
            if size > MAX_AUDIO_BYTES:
                log.warning("Brief audio %s too large (%d bytes)", f["name"], size)
                return None
            log.info("Found brief audio in Drive: %s (%d bytes)", f["name"], size)
            return _download_bytes(svc, f["id"]), f["name"]
    return None


def find_kp_audio(folder_id: str) -> tuple[bytes, str] | None:
    """Возвращает (байты, имя файла) аудио КП или None если нет/слишком большое."""
    svc = _svc()
    items = _list_folder(svc, folder_id)
    for f in items:
        name_lower = f["name"].lower()
        mime = f["mimeType"]
        is_audio = (
            mime in AUDIO_MIMETYPES
            or any(name_lower.endswith(ext) for ext in AUDIO_EXTENSIONS)
        )
        is_brief = "бриф" in name_lower or "brief" in name_lower
        if is_audio and not is_brief:
            size = int(f.get("size", 0))
            if size > MAX_AUDIO_BYTES:
                log.warning("Audio %s too large (%d bytes), skipping", f["name"], size)
                return None
            log.info("Found KP audio: %s (%d bytes)", f["name"], size)
            return _download_bytes(svc, f["id"]), f["name"]
    return None


def save_transcript_to_folder(folder_id: str, text: str, filename: str) -> str:
    """Сохраняет транскрипт Whisper в Drive, возвращает file_id."""
    svc = _svc()
    media = MediaInMemoryUpload(text.encode("utf-8"), mimetype="text/plain")
    try:
        f = svc.files().create(
            body={"name": filename, "parents": [folder_id]},
            media_body=media,
            fields="id",
        ).execute()
    except Exception as e:
        raise RuntimeError(f"Drive upload failed: {e}") from e
    return f["id"]


def _list_folder(svc, folder_id: str) -> list[dict]:
    try:
        res = svc.files().list(
            q=f"'{folder_id}' in parents and trashed=false",
            fields="files(id,name,mimeType,size)",
            pageSize=50,
        ).execute()
        return res.get("files", [])
    except Exception as e:
        raise RuntimeError(f"Drive list folder {folder_id} failed: {e}") from e


def _download_doc_text(svc, file_id: str, mime: str) -> str:
    try:
        if mime == "application/vnd.google-apps.document":
            req = svc.files().export_media(fileId=file_id, mimeType="text/plain")
        else:
            req = svc.files().get_media(fileId=file_id)
        buf = io.BytesIO()
        dl = MediaIoBaseDownload(buf, req)
        done = False
        while not done:
            _, done = dl.next_chunk()
        data = buf.getvalue()
        if mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
            return _extract_docx_text(data)
        return data.decode("utf-8", errors="replace")
    except Exception as e:
        raise RuntimeError(f"Drive download text {file_id} failed: {e}") from e


def _extract_docx_text(data: bytes) -> str:
    """Извлекает текст из DOCX через ZIP+XML (без внешних зависимостей)."""
    import zipfile, re
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
        # Убираем XML теги, сохраняем переносы строк между параграфами
        xml = re.sub(r"<w:p[ />]", "\n<w:p", xml)
        text = re.sub(r"<[^>]+>", "", xml)
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        return "\n".join(lines)
    except Exception as e:
        raise RuntimeError(f"DOCX parse failed: {e}") from e


def _download_bytes(svc, file_id: str) -> bytes:
    try:
        req = svc.files().get_media(fileId=file_id)
        buf = io.BytesIO()
        dl = MediaIoBaseDownload(buf, req)
        done = False
        while not done:
            _, done = dl.next_chunk()
        return buf.getvalue()
    except Exception as e:
        raise RuntimeError(f"Drive download bytes {file_id} failed: {e}") from e
