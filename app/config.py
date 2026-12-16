import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("WX_VIDEO_PUB_DATA_DIR", str(BASE_DIR / "data"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
QR_DIR = DATA_DIR / "qr_codes"
DB_PATH = DATA_DIR / "wx_video_pub.db"
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"

HOST = os.environ.get("WX_VIDEO_PUB_HOST", "127.0.0.1")
PORT = int(os.environ.get("WX_VIDEO_PUB_PORT", "8765"))


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    QR_DIR.mkdir(parents=True, exist_ok=True)
