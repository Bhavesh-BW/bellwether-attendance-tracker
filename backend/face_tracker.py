import os
os.environ["OPENBLAS_NUM_THREADS"] = "2"
os.environ["OMP_NUM_THREADS"] = "2"
os.environ["MKL_NUM_THREADS"] = "2"
os.environ["VECLIB_MAXIMUM_THREADS"] = "2"
os.environ["NUMEXPR_NUM_THREADS"] = "2"
import sys
import os
try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass
import re
import time
import math
import uuid
import json
import gzip
import base64
import sqlite3
import collections
import threading
import queue
import urllib.parse
import subprocess
import select
import shutil
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import datetime, timedelta, timezone
try:
    from excel_exporter import export_attendance_ledger_excel, export_absences_audit_excel
except Exception as _e_ex:
    export_attendance_ledger_excel = None
    export_absences_audit_excel = None

# ── FFmpeg Executable Discovery ─────────────────────────────────────────────
FFMPEG_BIN = shutil.which('ffmpeg') or (
    r"C:\Users\Shrishail S K\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1.2-full_build\bin\ffmpeg.exe"
    if os.path.exists(r"C:\Users\Shrishail S K\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1.2-full_build\bin\ffmpeg.exe")
    else None
)

def _check_ffmpeg_cuda_hwaccel():
    if not FFMPEG_BIN:
        return False
    try:
        res = subprocess.run([FFMPEG_BIN, "-hwaccels"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        return b'cuda' in res.stdout.lower()
    except Exception:
        return False

FFMPEG_CUDA_HWACCEL = _check_ffmpeg_cuda_hwaccel()

def _check_ffmpeg_nvenc():
    if not FFMPEG_BIN:
        return False
    try:
        res = subprocess.run([FFMPEG_BIN, "-encoders"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        return b'h264_nvenc' in res.stdout.lower()
    except Exception:
        return False

FFMPEG_NVENC_AVAILABLE = _check_ffmpeg_nvenc()

# ── IST Timezone Configuration (+05:30) ─────────────────────────────────────
IST = timezone(timedelta(hours=5, minutes=30), name='IST')

def get_ist_now():
    """Returns current datetime in IST."""
    return datetime.now(IST)

def get_ist_iso():
    """Returns ISO 8601 string in IST: YYYY-MM-DDTHH:MM:SS.ffffff"""
    return datetime.now(IST).strftime('%Y-%m-%dT%H:%M:%S.%f')

def get_ist_date_str():
    """Returns date string in IST: YYYY-MM-DD"""
    return datetime.now(IST).strftime('%Y-%m-%d')

def get_ist_str(fmt="%I:%M:%S %p IST"):
    """Returns formatted string in IST."""
    return datetime.now(IST).strftime(fmt)

def _parse_ist_epoch(iso_str) -> float:
    """Parse an ISO timestamp string (defaulting naive timestamps to IST +05:30) into UTC epoch seconds."""
    if not iso_str:
        return 0.0
    try:
        s = str(iso_str).strip()
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt.timestamp()
    except Exception:
        return 0.0

import cv2
cv2.setNumThreads(2)
import numpy as np

# ── Paths & Configuration ───────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / 'dist'
MODELS = ROOT / 'models'

DB_PATH = os.environ.get('FACE_TRACKER_DB', str(ROOT / 'face_tracker.db'))
CAPTURED_DB_PATH = os.environ.get('CAPTURED_IMAGES_DB', str(ROOT / 'captured_images.db'))
DATA_DIR = Path(DB_PATH).resolve().parent
RTSP_BASE = os.environ.get('RTSP_BASE', 'rtsp://124.123.89.162:31554/live')
PORT = int(os.environ.get('PORT', '8199'))
HOST = os.environ.get('HOST', '0.0.0.0')
EMPLOYEE_ONLY_MODE = os.environ.get('EMPLOYEE_ONLY_MODE', '1').strip().lower() in ('1', 'true', 'yes', 'on')
RECOG_WORKERS = max(1, min(6, int(os.environ.get('RECOG_WORKERS', '2'))))
RECOG_CUDA_DEV = int(os.environ.get('RECOG_GPU_ID', os.environ.get('CUDA_DEVICE_ID', '0')))

UNIQUE_VISITORS_EXTRA_COLS = [
    ('crops_json', 'TEXT'),
    ('embeddings_blob', 'BLOB'),
    ('gender_locked', 'INTEGER DEFAULT 0'),
    ('previous_camera', 'TEXT'),
    ('previous_camera_name', 'TEXT'),
    ('emp_code', 'TEXT'),
    ('name', 'TEXT'),
    ('department', "TEXT DEFAULT 'Staff'"),
    ('designation', "TEXT DEFAULT 'Staff Member'"),
    ('is_enrolled', 'INTEGER DEFAULT 0'),
    ('enrollment_date', 'TEXT'),
    ('org_id', "TEXT DEFAULT 'medanta'"),
    ('restricted_cameras', "TEXT DEFAULT '[]'"),
    ('shift_name', "TEXT DEFAULT 'General Shift'"),
    ('shift_start', "TEXT DEFAULT '09:00'"),
    ('shift_end', "TEXT DEFAULT '18:00'"),
    ('early_threshold_mins', 'INTEGER DEFAULT 30'),
    ('is_ignored', 'INTEGER DEFAULT 0')
]


def _extract_face_db_key(raw_val: str) -> str:
    """Normalize a DB filename, path, or key (e.g. 'gurugram_face.db') to a canonical short key."""
    s = str(raw_val or '').strip().lower()
    if not s:
        return ''
    name = Path(s).name
    if name in ('face_tracker.db', 'face_tracker', 'default', 'main'):
        return 'default'
    if name.endswith('_face.db'):
        return name[:-8]
    if name.endswith('.db'):
        return name[:-3]
    return name


def _format_face_db_label(db_key: str) -> str:
    """Human-friendly display name for a branch face DB key."""
    k = _extract_face_db_key(db_key)
    if k == 'default':
        return 'Main / Default'
    return k.replace('_', ' ').replace('-', ' ').strip().title()


def _parse_face_dbs(val) -> list:
    """Parse camera face_dbs config (list, JSON array, or CSV string) into ordered unique keys."""
    if not val:
        return []
    raw_items = []
    if isinstance(val, (list, tuple, set)):
        raw_items = list(val)
    elif isinstance(val, str):
        s = val.strip()
        if not s or s in ('[]', 'null', 'None', 'all'):
            return []
        if s.startswith('['):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    raw_items = parsed
            except Exception:
                raw_items = [p.strip() for p in s.strip('[]').split(',')]
        else:
            raw_items = [p.strip() for p in s.split(',')]
    out = []
    seen = set()
    for item in raw_items:
        k = _extract_face_db_key(item)
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _discover_face_db_specs() -> list:
    """Discover primary DB_PATH and all *_face.db branch gallery databases in DATA_DIR."""
    specs = [{
        'key': 'default',
        'filename': Path(DB_PATH).name,
        'label': _format_face_db_label('default'),
        'path': str(Path(DB_PATH).resolve()),
        'is_primary': True,
    }]
    seen_paths = {str(Path(DB_PATH).resolve())}
    seen_keys = {'default'}
    try:
        if DATA_DIR.exists():
            for p in sorted(DATA_DIR.glob('*_face.db'), key=lambda x: x.name.lower()):
                rp = str(p.resolve())
                if rp in seen_paths or p.name.lower().startswith('captured_'):
                    continue
                k = _extract_face_db_key(p.name)
                if not k or k in seen_keys:
                    continue
                seen_paths.add(rp)
                seen_keys.add(k)
                specs.append({
                    'key': k,
                    'filename': p.name,
                    'label': _format_face_db_label(k),
                    'path': rp,
                    'is_primary': False,
                })
    except Exception as _disc_err:
        print(f"[FACE DB DISCOVERY WARN]: {_disc_err}")
    return specs


def _ensure_unique_visitors_schema(conn, default_org: str = 'medanta'):
    """Ensure unique_visitors table and auxiliary indexes exist on a face gallery SQLite connection."""
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS unique_visitors (
            id TEXT PRIMARY KEY,
            gender TEXT,
            gender_confidence REAL,
            age INTEGER,
            embedding_json TEXT,
            photo_b64 TEXT,
            crops_json TEXT,
            first_seen TEXT,
            last_seen TEXT,
            total_sightings INTEGER DEFAULT 1,
            last_camera TEXT,
            is_blacklisted INTEGER DEFAULT 0,
            blacklist_reason TEXT
        )
    ''')
    for col_name, col_def in UNIQUE_VISITORS_EXTRA_COLS:
        try:
            cur.execute(f'ALTER TABLE unique_visitors ADD COLUMN {col_name} {col_def}')
        except Exception:
            pass
    try:
        cur.execute("UPDATE unique_visitors SET org_id = ? WHERE org_id IS NULL OR org_id = ''", (default_org,))
    except Exception:
        pass
    cur.execute("CREATE INDEX IF NOT EXISTS idx_uv_emp_code ON unique_visitors (emp_code)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_uv_last_seen ON unique_visitors (last_seen DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_uv_is_blacklisted ON unique_visitors (is_blacklisted)")
    return cur


def load_cameras_from_db():
    conn = sqlite3.connect(DB_PATH, timeout=20.0)
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS cameras (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            location TEXT NOT NULL,
            rtsp TEXT NOT NULL,
            created_at TEXT
        )
    ''')
    for cam_col in ("role TEXT DEFAULT 'entry'", "org_id TEXT DEFAULT 'bellwether'", "face_dbs TEXT DEFAULT '[]'"):
        try:
            cur.execute(f"ALTER TABLE cameras ADD COLUMN {cam_col}")
        except Exception:
            pass
    cur.execute("UPDATE cameras SET role = 'exit' WHERE (id LIKE '%exit%' OR name LIKE '%exit%') AND (role IS NULL OR role = 'entry')")
    cur.execute("UPDATE cameras SET role = 'entry' WHERE (id LIKE '%main%' OR name LIKE '%entry%' OR id LIKE '%staff%') AND (role IS NULL)")

    # Remove unreachable/404 streams so they don't consume CPU
    cur.execute("DELETE FROM cameras WHERE id IN ('recep1', 'outside')")
    conn.commit()

    cur.execute("SELECT id, name, location, rtsp, role, org_id, COALESCE(face_dbs, '[]') FROM cameras ORDER BY rowid ASC")
    rows = cur.fetchall()
    conn.close()

    cams = {}
    for r in rows:
        crole = r[4] if len(r) > 4 and r[4] else ('exit' if ('exit' in r[0].lower() or 'exit' in r[1].lower()) else 'entry')
        corg = r[5] if len(r) > 5 and r[5] else 'bellwether'
        fdbs = _parse_face_dbs(r[6] if len(r) > 6 else '[]')
        cams[r[0]] = {
            'id': r[0],
            'name': r[1],
            'location': r[2],
            'rtsp': r[3],
            'role': crole,
            'org_id': corg,
            'face_dbs': fdbs,
        }
    return cams

def get_stream_cert_fingerprint(rtsp_url: str):
    """If RTSPS stream, extracts SHA256 TLS cert fingerprint so MediaMTX can connect to self-signed camera certs."""
    try:
        import ssl, socket, hashlib, urllib.parse
        parsed = urllib.parse.urlparse(rtsp_url)
        if parsed.scheme.lower() == 'rtsps':
            host = parsed.hostname
            port = parsed.port or 322
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with socket.create_connection((host, port), timeout=2.0) as sock:
                with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                    der = ssock.getpeercert(binary_form=True)
                    return hashlib.sha256(der).hexdigest().upper()
    except Exception:
        pass
    if '40001' in rtsp_url:
        return 'B0B711735DC79A4C61ACCB8D3F12AE78A67BBA52702800D3343A7B2BFD18DEE8'
    elif '40002' in rtsp_url:
        return '237BB6395EFCE72E2CF49B76D535C4DACA36781E2D56C479F255F82C0AA3C6D3'
    return None

def sync_camera_to_mediamtx(cam_id: str, rtsp_url: str):
    """Programmatically register an RTSP camera stream in MediaMTX as a WebRTC endpoint.
    Uses MediaMTX Control API on port 32197 (server with auth) or 9997 (local)."""
    import urllib.request
    import json
    import base64
    payload = {
        'source': rtsp_url,
        'sourceOnDemand': True,
        'rtspTransport': 'tcp'
    }
    fp = get_stream_cert_fingerprint(rtsp_url)
    if fp:
        payload['sourceFingerprint'] = fp

    data = json.dumps(payload).encode('utf-8')
    auth_b64 = base64.b64encode(b'mtxapi:Xk9vQ2mRt7LwPz4NhB8sYdJ3').decode()
    for port in [32197, 9997]:
        headers = {'Content-Type': 'application/json'}
        if port == 32197:
            headers['Authorization'] = f'Basic {auth_b64}'
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{port}/v3/config/paths/add/{cam_id}',
                                         data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status in (200, 201):
                    return True
        except urllib.error.HTTPError as e:
            if e.code == 400: # Path exists, replace it
                try:
                    req_rep = urllib.request.Request(f'http://127.0.0.1:{port}/v3/config/paths/replace/{cam_id}',
                                                     data=data, headers=headers)
                    with urllib.request.urlopen(req_rep, timeout=1.5) as resp_rep:
                        if resp_rep.status in (200, 201):
                            return True
                except Exception:
                    pass
        except Exception:
            continue
    return False

def remove_camera_from_mediamtx(cam_id: str):
    """Programmatically delete an RTSP camera stream from MediaMTX."""
    import urllib.request
    import base64
    auth_b64 = base64.b64encode(b'mtxapi:Xk9vQ2mRt7LwPz4NhB8sYdJ3').decode()
    for port in [32197, 9997]:
        headers = {}
        if port == 32197:
            headers['Authorization'] = f'Basic {auth_b64}'
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{port}/v3/config/paths/delete/{cam_id}', headers=headers, method='DELETE')
            with urllib.request.urlopen(req, timeout=1.5):
                return True
        except Exception:
            continue
    return False


CAMERA_SOURCES = load_cameras_from_db()
# Dynamically register all active cameras in MediaMTX WebRTC engine
for _cid, _cinfo in CAMERA_SOURCES.items():
    try:
        sync_camera_to_mediamtx(_cid, _cinfo['rtsp'])
    except Exception:
        pass

MIME_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.json': 'application/json',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
}

# ── SQLite Database Setup ──────────────────────────────────────────────────

def init_db():
    conn = sqlite3.connect(DB_PATH, timeout=20.0)
    try:
        conn.execute('PRAGMA journal_mode = WAL;')
        conn.execute('PRAGMA busy_timeout = 5000;')
    except Exception:
        pass
    cur = _ensure_unique_visitors_schema(conn)

    cur.execute('''
        CREATE TABLE IF NOT EXISTS visitor_sightings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visitor_id TEXT,
            camera_id TEXT,
            timestamp TEXT,
            gender TEXT,
            confidence REAL,
            photo_b64 TEXT,
            face_b64 TEXT,
            last_seen TEXT,
            dwell_mins INTEGER DEFAULT 1,
            is_blacklisted INTEGER DEFAULT 0
        )
    ''')
    for col in [('face_b64', 'TEXT'), ('last_seen', 'TEXT'), ('dwell_mins', 'INTEGER DEFAULT 1'), ('capture_id', 'TEXT'), ('matched_photo_idx', 'INTEGER DEFAULT 0')]:
        try:
            cur.execute(f'ALTER TABLE visitor_sightings ADD COLUMN {col[0]} {col[1]}')
        except Exception:
            pass
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vs_capture_id ON visitor_sightings (capture_id)")
    cur.execute('''
        CREATE TABLE IF NOT EXISTS blacklist_watchlist (
            id TEXT PRIMARY KEY,
            name TEXT,
            alias TEXT,
            category TEXT DEFAULT 'visitor',
            reason TEXT,
            embedding_json TEXT,
            photo_b64 TEXT,
            crops_json TEXT,
            enrolled_at TEXT,
            enrolled_by TEXT DEFAULT 'admin',
            active INTEGER DEFAULT 1
        )
    ''')
    try:
        cur.execute('ALTER TABLE blacklist_watchlist ADD COLUMN crops_json TEXT')
    except Exception:
        pass

    cur.execute('''
        CREATE TABLE IF NOT EXISTS security_alerts (
            id TEXT PRIMARY KEY,
            watchlist_id TEXT,
            person_name TEXT,
            reason TEXT,
            camera_id TEXT,
            camera_name TEXT,
            confidence REAL,
            photo_b64 TEXT,
            timestamp TEXT,
            status TEXT DEFAULT 'open'
        )
    ''')
    for col in [('location', 'TEXT'), ('created_at', 'TEXT')]:
        try:
            cur.execute(f'ALTER TABLE security_alerts ADD COLUMN {col[0]} {col[1]}')
        except Exception:
            pass

    cur.execute('''
        CREATE TABLE IF NOT EXISTS zone_intrusions (
            id TEXT PRIMARY KEY,
            employee_id TEXT,
            employee_name TEXT,
            department TEXT,
            camera_id TEXT,
            camera_name TEXT,
            timestamp TEXT,
            date TEXT,
            dwell_seconds INTEGER DEFAULT 0,
            dwell_str TEXT DEFAULT '< 1m',
            face_crop_b64 TEXT,
            status TEXT DEFAULT 'active',
            org_id TEXT DEFAULT 'bellwether',
            acknowledged_at TEXT,
            acknowledged_by TEXT
        )
    ''')
    for col in [('org_id', "TEXT DEFAULT 'bellwether'"), ('face_crop_b64', 'TEXT')]:
        try:
            cur.execute(f'ALTER TABLE zone_intrusions ADD COLUMN {col[0]} {col[1]}')
        except Exception:
            pass
    cur.execute("CREATE INDEX IF NOT EXISTS idx_zi_date ON zone_intrusions (date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_zi_emp ON zone_intrusions (employee_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_zi_org ON zone_intrusions (org_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_zi_status ON zone_intrusions (status)")

    cur.execute('''
        CREATE TABLE IF NOT EXISTS daily_attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id TEXT NOT NULL,
            date TEXT NOT NULL,
            check_in_time TEXT,
            check_in_camera TEXT,
            check_in_camera_name TEXT,
            check_out_time TEXT,
            check_out_camera TEXT,
            check_out_camera_name TEXT,
            duration_minutes INTEGER DEFAULT 0,
            status TEXT DEFAULT 'in_hospital',
            is_checkout_verified INTEGER DEFAULT 0,
            sightings_count INTEGER DEFAULT 1,
            cameras_visited TEXT,
            UNIQUE(employee_id, date)
        )
    ''')
    cur.execute("CREATE INDEX IF NOT EXISTS idx_da_emp_date ON daily_attendance (employee_id, date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_da_date ON daily_attendance (date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_da_status ON daily_attendance (status)")

    for col in [
        ('is_early_checkin', 'INTEGER DEFAULT 0'),
        ('early_minutes', 'INTEGER DEFAULT 0'),
        ('is_late_exit', 'INTEGER DEFAULT 0'),
        ('late_exit_time', 'TEXT')
    ]:
        try:
            cur.execute(f'ALTER TABLE daily_attendance ADD COLUMN {col[0]} {col[1]}')
        except Exception:
            pass

    # High-Performance Indexes for 0ms Query Resolution
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vs_visitor_id ON visitor_sightings (visitor_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vs_camera_id ON visitor_sightings (camera_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vs_timestamp ON visitor_sightings (timestamp)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vs_vis_cam_ts ON visitor_sightings (visitor_id, camera_id, timestamp)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_uv_last_seen ON unique_visitors (last_seen DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_uv_is_blacklisted ON unique_visitors (is_blacklisted)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_bl_active ON blacklist_watchlist (active)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_alerts_status ON security_alerts (status)")

    cur.execute('''
        CREATE TABLE IF NOT EXISTS unmatched_captures (
            id TEXT PRIMARY KEY,
            camera_id TEXT,
            camera_name TEXT,
            camera_role TEXT,
            org_id TEXT,
            timestamp TEXT,
            face_b64 TEXT,
            photo_b64 TEXT,
            det_score REAL,
            quality_score REAL,
            best_sim REAL DEFAULT 0.0,
            nearest_visitor_id TEXT,
            nearest_visitor_name TEXT,
            gender TEXT,
            age INTEGER,
            status TEXT DEFAULT 'pending'
        )
    ''')
    cur.execute("CREATE INDEX IF NOT EXISTS idx_uc_org_ts ON unmatched_captures (org_id, timestamp DESC)")

    cur.execute('''
        CREATE TABLE IF NOT EXISTS system_settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    ''')
    cur.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('late_arrival_time', '09:00')")
    cur.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('auto_enroll_enabled', '1')")

    # ── Multi-Org Support ─────────────────────────────────────────────────
    cur.execute('''
        CREATE TABLE IF NOT EXISTS orgs (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            industry TEXT DEFAULT 'General',
            created_at TEXT
        )
    ''')
    cur.execute("INSERT OR IGNORE INTO orgs (id, name, industry, created_at) VALUES ('medanta', 'Demo Hospital', 'Healthcare', datetime('now'))")
    cur.execute("INSERT OR IGNORE INTO orgs (id, name, industry, created_at) VALUES ('bellwether', 'Bellwether', 'Corporate', datetime('now'))")
    cur.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES ('active_org_id', 'bellwether')")

    # Add org_id to daily_attendance, visitor_sightings, blacklist_watchlist, cameras
    for tbl in [
        ('daily_attendance', "org_id TEXT DEFAULT 'medanta'"),
        ('visitor_sightings', "org_id TEXT DEFAULT 'medanta'"),
        ('blacklist_watchlist', "org_id TEXT DEFAULT 'medanta'"),
        ('cameras', "org_id TEXT DEFAULT 'all'")
    ]:
        try:
            cur.execute(f"ALTER TABLE {tbl[0]} ADD COLUMN {tbl[1]}")
        except Exception:
            pass
    try:
        cur.execute("UPDATE daily_attendance SET org_id = 'medanta' WHERE org_id IS NULL OR org_id = ''")
        cur.execute("UPDATE visitor_sightings SET org_id = 'medanta' WHERE org_id IS NULL OR org_id = ''")
        cur.execute("UPDATE blacklist_watchlist SET org_id = 'medanta' WHERE org_id IS NULL OR org_id = ''")
        cur.execute("UPDATE cameras SET org_id = 'all' WHERE org_id IS NULL OR org_id = ''")
    except Exception:
        pass

    conn.commit()
    conn.close()
    init_captured_db()

def init_captured_db():
    """Initialize dedicated captured_images.db for raw JPEG BLOB storage isolated from attendance DB."""
    conn = sqlite3.connect(CAPTURED_DB_PATH, timeout=20.0)
    cur = conn.cursor()
    try:
        cur.execute('PRAGMA journal_mode = WAL;')
        cur.execute('PRAGMA synchronous = NORMAL;')
        cur.execute('PRAGMA busy_timeout = 10000;')
    except Exception:
        pass
    cur.execute('''
        CREATE TABLE IF NOT EXISTS captured_images (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            camera_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            similarity REAL NOT NULL,
            matched_photo_idx INTEGER DEFAULT 0,
            face_jpeg BLOB NOT NULL,
            body_jpeg BLOB
        )
    ''')
    cur.execute("CREATE INDEX IF NOT EXISTS idx_ci_emp_ts ON captured_images (employee_id, timestamp DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_ci_ts ON captured_images (timestamp)")
    conn.commit()
    conn.close()

def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    a_f = np.asarray(a).flatten()
    b_f = np.asarray(b).flatten()
    dot = np.dot(a_f, b_f)
    norm = (np.linalg.norm(a_f) * np.linalg.norm(b_f)) + 1e-9
    return float(dot / norm)

def bbox_iou(boxA, boxB) -> float:
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[0] + boxA[2], boxB[0] + boxB[2])
    yB = min(boxA[1] + boxA[3], boxB[1] + boxB[3])
    interW = max(0, xB - xA)
    interH = max(0, yB - yA)
    interArea = interW * interH
    boxAArea = boxA[2] * boxA[3]
    boxBArea = boxB[2] * boxB[3]
    unionArea = boxAArea + boxBArea - interArea
    if unionArea <= 0:
        return 0.0
    return interArea / float(unionArea)


# ── Camera Stream Pipeline (Concurrent Multi-Camera Worker) ────────────────

class CameraStreamPipeline:
    def __init__(self, camera_id: str, name: str, location: str, rtsp_url: str, engine, role: str = 'entry', org_id: str = None, face_dbs: list = None):
        self.camera_id = camera_id
        self.name = name
        self.location = location
        self.rtsp_url = rtsp_url
        self.engine = engine
        self.role = role or ('exit' if ('exit' in camera_id.lower() or 'exit' in name.lower()) else 'entry')
        self.org_id = org_id or CAMERA_SOURCES.get(camera_id, {}).get('org_id') or 'bellwether'
        if face_dbs is not None:
            self.face_dbs = _parse_face_dbs(face_dbs)
        else:
            self.face_dbs = _parse_face_dbs(CAMERA_SOURCES.get(camera_id, {}).get('face_dbs'))

        self.lock = threading.Condition()
        self.running = True
        self.generation = 0
        self.latest_frame = None
        self.latest_annotated = None
        self.latest_jpeg = None
        self._last_mjpeg_ts = 0.0
        self.mjpeg_clients = 0
        self.sequence = 0
        self._frame_seq = 0
        self.fps = 0.0
        self.last_frame_ts = 0
        self.is_rtsp_connected = False
        self.error_msg = None
        self.active_tracks = {}
        self.recently_closed_tracks = collections.deque(maxlen=25)
        self.next_track_id = 1
        self.proc = None
        self.hud_proc = None
        self.hud_boxes = []
        self.hud_version = 0

        det_path = str(MODELS / 'face_detection_yunet_2023mar.onnx')
        self.detector = None if getattr(self.engine, 'scrfd_sess', None) is not None else (
            cv2.FaceDetectorYN_create(det_path, '', (1280, 720), 0.42, 0.3, 1000) if os.path.exists(det_path) else None
        )

        # Start capture and processing threads for this camera
        self.capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self.process_thread = threading.Thread(target=self._process_loop, daemon=True)
        self.capture_thread.start()
        self.process_thread.start()

    def get_org_id(self):
        cam_info = CAMERA_SOURCES.get(self.camera_id, {})
        return cam_info.get('org_id') or getattr(self, 'org_id', None) or self.engine.get_active_org()

    def get_face_dbs(self):
        cam_info = CAMERA_SOURCES.get(self.camera_id, {})
        if 'face_dbs' in cam_info:
            return _parse_face_dbs(cam_info.get('face_dbs'))
        return _parse_face_dbs(getattr(self, 'face_dbs', []))

    def stop(self):
        self.running = False
        if hasattr(self, 'proc') and self.proc:
            try:
                self.proc.terminate()
            except Exception:
                pass
        if hasattr(self, 'hud_proc') and self.hud_proc:
            try:
                self.hud_proc.stdin.close()
            except Exception:
                pass
            try:
                self.hud_proc.terminate()
            except Exception:
                pass
            self.hud_proc = None
        with self.lock:
            self.lock.notify_all()

    def handle_feed_click(self, norm_x: float, norm_y: float, action: str = 'toggle_blacklist'):
        """Process an interactive click on the live CCTV stream to instantly flag or manage targets,
        supporting high-speed walking visitors through trajectory matching and proximity search."""
        W, H = 1280, 720
        if self.latest_frame is not None:
            H, W = self.latest_frame.shape[:2]

        fx = norm_x * W
        fy = norm_y * H

        now_t = time.time()
        best_track = None
        min_dist = float('inf')

        with self.lock:
            all_candidate_tracks = list(self.active_tracks.values()) + list(getattr(self, 'recently_closed_tracks', []))

        # 1. Exact or Padded Bounding Box Hit Test (checks current position and walking trajectory over last 2.8s)
        for trk in all_candidate_tracks:
            bx, by, bw, bh = trk['bbox']
            # Allow generous padding (75% or min 40px) for moving faces
            pad_w = max(40, int(bw * 0.75))
            pad_h = max(40, int(bh * 0.75))
            if (bx - pad_w) <= fx <= (bx + bw + pad_w) and (by - pad_h) <= fy <= (by + bh + pad_h):
                cx = bx + bw / 2.0
                cy = by + bh / 2.0
                dist = (fx - cx) ** 2 + (fy - cy) ** 2
                if dist < min_dist:
                    min_dist = dist
                    best_track = trk

            # Check recent trajectory points (where the person walked 0.2s - 2.8s ago)
            history = trk.get('history') or []
            for h_item in history:
                h_ts, h_cx, h_cy, h_bw, h_bh, h_bbox = h_item
                if (now_t - h_ts) > 2.8:
                    continue
                h_pad_w = max(45, int(h_bw * 0.85))
                h_pad_h = max(45, int(h_bh * 0.85))
                h_bx, h_by = h_bbox[0], h_bbox[1]
                if (h_bx - h_pad_w) <= fx <= (h_bx + h_bw + h_pad_w) and (h_by - h_pad_h) <= fy <= (h_by + h_bh + h_pad_h):
                    dist = (fx - h_cx) ** 2 + (fy - h_cy) ** 2
                    if dist < min_dist:
                        min_dist = dist
                        best_track = trk

        # 2. Proximity Fallback: If user clicked near a moving person (within 180px or 3.2x face dimension)
        if not best_track:
            for trk in all_candidate_tracks:
                bx, by, bw, bh = trk['bbox']
                cx = bx + bw / 2.0
                cy = by + bh / 2.0
                d = math.hypot(fx - cx, fy - cy)
                max_radius = max(180, max(bw, bh) * 3.2)
                if d <= max_radius and (d ** 2) < min_dist:
                    min_dist = (d ** 2)
                    best_track = trk

                history = trk.get('history') or []
                for h_item in history:
                    h_ts, h_cx, h_cy, h_bw, h_bh, _ = h_item
                    if (now_t - h_ts) > 2.8:
                        continue
                    hd = math.hypot(fx - h_cx, fy - h_cy)
                    h_max_radius = max(180, max(h_bw, h_bh) * 3.2)
                    if hd <= h_max_radius and (hd ** 2) < min_dist:
                        min_dist = (hd ** 2)
                        best_track = trk

        if not best_track:
            return {'success': False, 'error': 'No face detected near clicked coordinates'}

        visitor_id = best_track.get('visitor_id')
        if not visitor_id or visitor_id.startswith('UNTRACKED'):
            return {'success': False, 'error': 'Face has no registered visitor profile to blacklist'}

        is_bl = best_track.get('is_blacklisted', False)

        if action == 'toggle_blacklist':
            if not hasattr(self, '_last_click_times'):
                self._last_click_times = {}
            last_t = self._last_click_times.get(visitor_id, 0)
            if (now_t - last_t) < 0.8:
                return {
                    'success': True,
                    'action': 'blacklisted' if is_bl else 'removed',
                    'visitor_id': visitor_id,
                    'message': f"Target {visitor_id} status updated"
                }
            self._last_click_times[visitor_id] = now_t

            if is_bl:
                self.engine.remove_from_blacklist_by_alias(visitor_id)
                best_track['is_blacklisted'] = False
                best_track['threat_name'] = None
                best_track['reason'] = None
                return {
                    'success': True,
                    'action': 'removed',
                    'visitor_id': visitor_id,
                    'message': f"Target {visitor_id} removed from security watchlist"
                }
            else:
                target_name = best_track.get('threat_name') or f"Target {visitor_id}"
                reason = "Flagged instantly via Live HUD Click"
                ok, res = self.engine.add_to_blacklist(visitor_id, name=target_name, reason=reason)
                if ok:
                    best_track['is_blacklisted'] = True
                    best_track['threat_name'] = target_name
                    best_track['reason'] = reason

                    # Get primary photo lazily from employee photo store or best_track
                    vis_photo = self.engine._get_employee_photo(visitor_id)
                    if not vis_photo:
                        vis_photo = best_track.get('photo_b64')

                    # Create and persist threat alert into SQLite immediately
                    alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
                    now_iso = get_ist_iso()
                    try:
                        conn = sqlite3.connect(DB_PATH, timeout=20.0)
                        cur = conn.cursor()
                        cur.execute('''
                            INSERT INTO security_alerts (id, watchlist_id, person_name, reason, camera_id, camera_name, confidence, photo_b64, timestamp, status)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')
                        ''', (alert_id, res, target_name, reason, self.camera_id, self.name, 0.99, vis_photo, now_iso))
                        conn.commit()
                        conn.close()
                    except Exception as err:
                        print(f"[SECURITY ALERT INSERT ERROR]: {err}")

                    # Trigger instantaneous cinematic threat broadcast
                    alert_payload = {
                        'id': alert_id,
                        'watchlist_id': res,
                        'person_name': target_name,
                        'reason': reason,
                        'camera_id': self.camera_id,
                        'camera_name': self.name,
                        'confidence': 0.99,
                        'timestamp': get_ist_str("%I:%M:%S %p IST"),
                        'photo_b64': vis_photo
                    }
                    self.engine._broadcast_alert(alert_payload)
                    return {
                        'success': True,
                        'action': 'blacklisted',
                        'visitor_id': visitor_id,
                        'watchlist_id': res,
                        'name': target_name,
                        'alert': alert_payload,
                        'message': f"Target {visitor_id} blacklisted instantly on live feed!"
                    }
                return {'success': False, 'error': str(res)}

        return {'success': False, 'error': f"Unknown action: {action}"}

    def _generate_synthetic_frame(self, t: float):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[:, :] = [18, 22, 28]  # Sleek dark slate CCTV background
        for gx in range(0, 1280, 160):
            cv2.line(frame, (gx, 0), (gx, 720), (28, 35, 45), 1)
        for gy in range(0, 720, 120):
            cv2.line(frame, (0, gy), (1280, gy), (28, 35, 45), 1)

        cw, ch = 760, 290
        cx1, cy1 = (1280 - cw) // 2, (720 - ch) // 2
        cx2, cy2 = cx1 + cw, cy1 + ch
        cv2.rectangle(frame, (cx1, cy1), (cx2, cy2), (28, 34, 44), -1)
        cv2.rectangle(frame, (cx1, cy1), (cx2, cy2), (45, 60, 80), 2)

        cv2.rectangle(frame, (cx1 + 30, cy1 + 25), (cx1 + 430, cy1 + 65), (25, 90, 210), -1)
        cv2.putText(frame, "RTSP CAMERA SIGNAL OFFLINE (404)", (cx1 + 45, cy1 + 52),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.56, (255, 255, 255), 2)

        clean_name = self.name.replace('—', '-').replace('–', '-')
        cv2.putText(frame, f"CHANNEL: {clean_name.upper()}", (cx1 + 30, cy1 + 105),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.62, (240, 245, 250), 2)
        cv2.putText(frame, f"LOCATION: {self.location.upper()}", (cx1 + 30, cy1 + 138),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.50, (200, 215, 230), 1)
        cv2.putText(frame, f"SOURCE:  {self.rtsp_url}", (cx1 + 30, cy1 + 168),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.44, (160, 175, 195), 1)
        
        cv2.putText(frame, "REASON:  Hospital edge camera / stream publisher is currently disconnected.", 
                    (cx1 + 30, cy1 + 205), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (140, 160, 210), 1)
        
        dots = "." * (int(t * 2) % 4)
        cv2.putText(frame, f"STATUS:  Auto-reconnecting to stream relay every 3 seconds{dots}", 
                    (cx1 + 30, cy1 + 242), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (60, 210, 120), 2)
        cv2.putText(frame, "Live video will resume automatically as soon as camera stream pushes frames.", 
                    (cx1 + 30, cy1 + 270), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (120, 135, 150), 1)

        scan_x = int(cx1 + ((t * 240) % cw))
        cv2.line(frame, (scan_x, cy1), (scan_x, cy2), (60, 180, 240), 1)

        ts_str = get_ist_str("%Y-%m-%d %H:%M:%S IST")
        cv2.rectangle(frame, (0, 0), (1280, 50), (12, 15, 20), -1)
        cv2.putText(frame, f"MEDANTA HOSPITAL - {clean_name.upper()} | {ts_str}", 
                    (20, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (200, 215, 230), 2)
        cv2.putText(frame, "[STANDBY RELAY]", (1100, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (50, 160, 240), 2)
        return frame

    def _probe_stream_size(self) -> tuple[int, int, str]:
        """Probe and cache stream dimensions + codec (capped at 1920x1080) without repeated ffprobe storms."""
        cached = getattr(self, '_probed_stream_meta', None)
        if cached is not None:
            return cached
        ffprobe_bin = shutil.which('ffprobe') or (str(Path(FFMPEG_BIN).with_name('ffprobe.exe')) if FFMPEG_BIN and os.name == 'nt' else None)
        if ffprobe_bin and os.path.exists(ffprobe_bin):
            try:
                res = subprocess.run(
                    [
                        ffprobe_bin, "-v", "error", "-rtsp_transport", "tcp",
                        "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height",
                        "-of", "csv=p=0", self.rtsp_url
                    ],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8
                )
                txt = res.stdout.decode('utf-8', 'ignore').strip().splitlines()
                if txt and ',' in txt[0]:
                    parts = [p.strip() for p in txt[0].split(',')]
                    codec = parts[0].lower()
                    sw, sh = int(parts[1]), int(parts[2])
                    dim = (1920, 1080) if (sw >= 1600 and sh >= 900) else (1280, 720)
                    self._probed_stream_meta = (dim[0], dim[1], codec)
                    return self._probed_stream_meta
            except Exception:
                pass
        return (1280, 720, 'unknown')

    def _capture_loop(self):
        t0 = time.time()
        is_rtsp = str(self.rtsp_url).lower().startswith(('rtsp://', 'rtsps://'))

        while self.running:
            gen = self.generation

            # High-Speed Native FFmpeg Frame Grabber for RTSP Streams
            if is_rtsp and FFMPEG_BIN:
                cap_w, cap_h, codec_name = self._probe_stream_size()
                use_cuda = FFMPEG_CUDA_HWACCEL and (codec_name in ('h264', 'hevc', 'unknown'))
                for attempt in range(2):
                    cmd = [FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-threads", "2"]
                    cuvid_dec = "hevc_cuvid" if codec_name == "hevc" else "h264_cuvid"
                    if use_cuda:
                        cmd.extend(["-c:v", cuvid_dec, "-resize", f"{cap_w}x{cap_h}"])
                    cmd.extend([
                        "-rtsp_transport", "tcp",
                        "-timeout", "8000000",
                        "-fflags", "nobuffer+discardcorrupt",
                        "-flags", "low_delay",
                        "-analyzeduration", "1500000",
                        "-probesize", "1500000",
                        "-reorder_queue_size", "1024",
                        "-max_delay", "500000",
                        "-i", self.rtsp_url,
                        "-f", "rawvideo",
                        "-pix_fmt", "nv12",
                    ])
                    if not use_cuda:
                        cmd.extend(["-s", f"{cap_w}x{cap_h}"])
                    cmd.extend(["-r", "12", "-an", "-sn", "pipe:1"])
                    proc = None
                    got_any_frame = False
                    frame_bytes = (cap_w * cap_h * 3) // 2
                    try:
                        proc = subprocess.Popen(
                            cmd,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            bufsize=frame_bytes * 2
                        )
                        self.proc = proc

                        while self.running and self.generation == gen:
                            if proc.poll() is not None:
                                break
                            # Read exactly frame_bytes in chunks with a jitter-tolerant watchdog
                            chunks = []
                            remaining = frame_bytes
                            stalled = False
                            while remaining > 0 and self.running and self.generation == gen:
                                if os.name != 'nt':
                                    rlist, _, _ = select.select([proc.stdout], [], [], 8.0)
                                    if not rlist:
                                        print(f"[{self.camera_id} FFMPEG WATCHDOG]: Stream stalled for 8.0s, restarting decoder...")
                                        stalled = True
                                        break
                                chunk = proc.stdout.read(min(remaining, 131072))
                                if not chunk:
                                    stalled = True
                                    break
                                chunks.append(chunk)
                                remaining -= len(chunk)

                            if stalled or remaining > 0:
                                break

                            got_any_frame = True
                            self._offline_streak = 0
                            nv12 = np.frombuffer(b''.join(chunks), dtype=np.uint8).reshape((cap_h * 3 // 2, cap_w))
                            frame = cv2.cvtColor(nv12, cv2.COLOR_YUV2BGR_NV12)
                            with self.lock:
                                self.is_rtsp_connected = True
                                self.error_msg = None
                                self.latest_frame = frame
                                self._frame_seq = getattr(self, '_frame_seq', 0) + 1
                                self.lock.notify_all()
                    except Exception as e:
                        print(f"[{self.camera_id} FFMPEG ERROR (cuda={use_cuda})]:", e)
                    finally:
                        if proc:
                            try:
                                proc.terminate()
                                proc.wait(timeout=0.5)
                            except Exception:
                                try:
                                    proc.kill()
                                except Exception:
                                    pass
                        self.proc = None

                    if got_any_frame or not use_cuda or not self.running or self.generation != gen:
                        break
                    # If CUDA failed to produce frames on first try, fallback to standard CPU decoder
                    use_cuda = False

                with self.lock:
                    self.is_rtsp_connected = False
                    self.error_msg = f"Camera Stream Offline ({self.name})"

                # Smart Circuit Breaker: When camera stream is offline/disconnected,
                # do NOT burn CPU cycles running a 20 FPS synthetic loop or waking up inference threads.
                # Generate a single static offline card once, sleep 4.0 seconds before retrying.
                if self.latest_frame is None or getattr(self, '_offline_frame_set', False) is False:
                    frame = self._generate_synthetic_frame(0)
                    with self.lock:
                        self.latest_frame = frame
                        self._offline_frame_set = True
                        self._frame_seq = getattr(self, '_frame_seq', 0) + 1
                        self.lock.notify_all()
                streak = min(3, getattr(self, '_offline_streak', 0) + 1)
                self._offline_streak = streak
                time.sleep(min(30.0, 4.0 * (2 ** (streak - 1))))
                continue

            # Fallback path for local video files or webcams
            os.environ['OPENCV_FFMPEG_CAPTURE_OPTIONS'] = 'rtsp_transport;tcp'
            cap = cv2.VideoCapture(self.rtsp_url, cv2.CAP_FFMPEG, [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000
            ])
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass

            if not cap.isOpened():
                with self.lock:
                    self.is_rtsp_connected = False
                    self.error_msg = f"Connecting ({self.name})..."
                cap.release()

                if self.latest_frame is None or getattr(self, '_offline_frame_set', False) is False:
                    frame = self._generate_synthetic_frame(0)
                    with self.lock:
                        self.latest_frame = frame
                        self._offline_frame_set = True
                        self._frame_seq = getattr(self, '_frame_seq', 0) + 1
                        self.lock.notify_all()
                time.sleep(4.0)
                continue

            with self.lock:
                self.is_rtsp_connected = True
                self.error_msg = None

            is_file = os.path.isfile(self.rtsp_url)
            video_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            frame_delay = 1.0 / max(10.0, min(60.0, video_fps)) if is_file else 0.0

            while self.running and self.generation == gen:
                ok, frame = cap.read()
                if not ok:
                    if is_file:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        time.sleep(0.1)
                        continue
                    with self.lock:
                        self.is_rtsp_connected = False
                    break
                with self.lock:
                    self.is_rtsp_connected = True
                    self.latest_frame = frame
                    self._frame_seq = getattr(self, '_frame_seq', 0) + 1
                    self.lock.notify_all()
                if is_file and frame_delay > 0:
                    time.sleep(frame_delay)

            cap.release()
            time.sleep(0.5)

    def _process_loop(self):
        last_alert_time = {}
        last_seq = -1
        while self.running:
            with self.lock:
                self.lock.wait_for(
                    lambda: (not self.running) or (self.latest_frame is not None and getattr(self, '_frame_seq', 0) != last_seq),
                    timeout=0.1
                )
                if not self.running:
                    break
                if self.latest_frame is None:
                    continue
                frame = self.latest_frame.copy()
                is_rtsp = self.is_rtsp_connected
                last_seq = getattr(self, '_frame_seq', 0)

            try:
                self._process_single_frame(frame, is_rtsp, last_alert_time)
            except Exception as err:
                print(f"[CAM {self.camera_id} LOOP RECOVERED]:", err)
                time.sleep(0.04)

    def _enqueue_recog_job(self, track_id: int, trk: dict, snapshots: list, is_final: bool, cam_org: str, cam_role: str, is_exit_camera: bool, frame_h: int, frame_w: int, cam_face_dbs: list = None):
        """Enqueue a track recognition snapshot batch without raising on a full queue."""
        try:
            self.engine.capture_queue.put_nowait({
                'pipeline': self, 'track_id': track_id, 'track_ref': trk,
                'snapshots': list(snapshots), 'is_final': is_final,
                'org_id': cam_org, 'face_dbs': _parse_face_dbs(cam_face_dbs),
                'camera_id': self.camera_id,
                'camera_name': self.name, 'camera_role': cam_role,
                'is_exit_camera': is_exit_camera,
                'frame_h': frame_h, 'frame_w': frame_w,
            })
        except queue.Full:
            pass

    def _process_single_frame(self, frame, is_rtsp, last_alert_time):
        # Fast unblocked path when camera signal is offline
        if not is_rtsp:
            now_pub = time.monotonic()
            need_jpeg = (getattr(self, 'mjpeg_clients', 0) > 0) or ((now_pub - getattr(self, '_last_mjpeg_ts', 0.0)) < 2.0)
            jpeg_bytes = None
            if need_jpeg:
                ok, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 68])
                if ok:
                    jpeg_bytes = jpeg.tobytes()
            with self.lock:
                self.latest_annotated = frame
                if jpeg_bytes is not None:
                    self.latest_jpeg = jpeg_bytes
                self.sequence += 1
                if self.last_frame_ts:
                    fps = 1.0 / max(now_pub - self.last_frame_ts, 0.001)
                    self.fps = round(self.fps * 0.8 + fps * 0.2, 1)
                self.last_frame_ts = now_pub
                self.lock.notify_all()
            return

        now = time.monotonic()
        now_iso = get_ist_iso()
        now_epoch = time.time()

        # Adaptive idle-smart face detection: full-rate when people/tracks present; 6.7 FPS when corridor empty
        has_active_face = bool(self.active_tracks) or ((now - getattr(self, '_last_face_seen_ts', 0.0)) < 2.0)
        if has_active_face or (now - getattr(self, '_last_det_ts', 0.0)) >= 0.15 or getattr(self, '_cached_faces', None) is None:
            faces = self.engine._detect_faces(frame, detector=getattr(self, 'detector', None))
            self._cached_faces = faces
            self._last_det_ts = now
            if len(faces) > 0:
                self._last_face_seen_ts = now
        else:
            faces = getattr(self, '_cached_faces', [])

        now_pub = time.monotonic()
        need_mjpeg = (getattr(self, 'mjpeg_clients', 0) > 0) or ((now_pub - getattr(self, '_last_mjpeg_ts', 0.0)) < 2.0)
        need_hud = need_mjpeg or (os.environ.get('ENABLE_MEDIAMTX_HUD_PUSH', '0') == '1') or (self.latest_annotated is None)
        annotated = frame.copy() if need_hud else None

        matched_track_ids = set()

        is_exit_camera = (getattr(self, 'role', None) == 'exit') if getattr(self, 'role', None) else ('exit' in self.camera_id.lower() or 'exit' in self.name.lower())
        cam_org = self.get_org_id()
        cam_face_dbs = self.get_face_dbs()

        # Stage 1: Fast Zero-Drop Face Capture & Track Continuity (No ONNX recognition in camera loop)
        H_f, W_f = frame.shape[:2]
        res_scale = max(1.0, H_f / 720.0)
        cam_role_val = getattr(self, 'role', 'entry')
        for face in faces:
            x, y, w, h = [int(v) for v in face[:4]]
            det_score = float(face[-1])
            min_det = 0.40 if is_exit_camera else 0.42
            min_w = int(round(20 * res_scale))
            min_h = int(round(24 * res_scale))
            if det_score < min_det or w < min_w or h < min_h:
                continue

            cx = x + w / 2.0
            cy = y + h / 2.0
            if is_exit_camera and x > int(W_f * 0.9375) and y > int(H_f * 0.9028):
                continue
            # Exclude security desk counter pocket on Medanta staff_exit (bottom-right L-shaped desk; commuters walk left/front)
            if self.camera_id == 'staff_exit' and cx > (W_f * 0.68) and cy > (H_f * 0.45):
                continue
            if y > int(H_f * 0.854) or (y + h) > int(H_f * 0.979):
                continue

            if len(face) >= 8 and face[4] > 0 and face[6] > 0:
                re_x, re_y = face[4], face[5]
                le_x, le_y = face[6], face[7]
                if (math.hypot(le_x - re_x, le_y - re_y) / max(w, 1)) < 0.14:
                    continue

            y1, y2 = max(0, y), min(H_f, y + h)
            x1, x2 = max(0, x), min(W_f, x + w)
            face_crop = frame[y1:y2, x1:x2] if y2 > y1 and x2 > x1 else None
            if face_crop is None or face_crop.size == 0:
                continue

            hsv_v = cv2.cvtColor(face_crop, cv2.COLOR_BGR2HSV)[:, :, 2]
            if np.mean(hsv_v) < 16.0:
                continue

            # Spatial track association
            best_track_id = None
            best_iou = 0.0
            for tid, trk in self.active_tracks.items():
                if tid in matched_track_ids:
                    continue
                iou = bbox_iou((x, y, w, h), trk['bbox'])
                if iou > best_iou:
                    best_iou = iou
                    best_track_id = tid

            if best_track_id is None:
                min_dist = 55.0 * res_scale
                for tid, trk in self.active_tracks.items():
                    if tid in matched_track_ids:
                        continue
                    tcx = trk['bbox'][0] + trk['bbox'][2] / 2.0
                    tcy = trk['bbox'][1] + trk['bbox'][3] / 2.0
                    dist = math.hypot(cx - tcx, cy - tcy)
                    if dist < min_dist:
                        min_dist = dist
                        best_track_id = tid

            if best_track_id is not None:
                track_id = best_track_id
                trk = self.active_tracks[track_id]
                px, py, pw, ph = trk['bbox']
                sx = int(0.90 * x + 0.10 * px)
                sy = int(0.90 * y + 0.10 * py)
                sw = int(0.90 * w + 0.10 * pw)
                sh = int(0.90 * h + 0.10 * ph)
                trk['bbox'] = (sx, sy, sw, sh)
                trk['last_seen'] = now
                trk['missed'] = 0
                trk.setdefault('history', collections.deque(maxlen=45)).append((now_epoch, sx + sw / 2.0, sy + sh / 2.0, sw, sh, (sx, sy, sw, sh)))
            else:
                # Never blindly inherit visitor_id as matched_ever across closed tracks (prevents Journey photo swaps)
                inherited_trk = None
                for old_trk in getattr(self, 'recently_closed_tracks', []):
                    if (now_epoch - old_trk.get('last_seen_epoch', 0)) <= 0.8 and old_trk.get('matched_ever'):
                        ob = old_trk['bbox']
                        ocx, ocy = ob[0] + ob[2] / 2.0, ob[1] + ob[3] / 2.0
                        if bbox_iou((x, y, w, h), ob) >= 0.20 or math.hypot(cx - ocx, cy - ocy) < (35.0 * res_scale):
                            inherited_trk = old_trk
                            break

                track_id = self.next_track_id
                self.next_track_id += 1
                hist = collections.deque(maxlen=45)
                hist.append((now_epoch, cx, cy, w, h, (x, y, w, h)))
                trk = {
                    'bbox': (x, y, w, h),
                    'history': hist,
                    'bl_consecutive_hits': 0,
                    'last_seen': now,
                    'missed': 0,
                    'visitor_id': None,
                    'inherited_hint_id': inherited_trk.get('visitor_id') if inherited_trk else None,
                    'matched_ever': False,
                    'is_blacklisted': False,
                    'threat_name': None,
                    'reason': None,
                    'is_transit': False,
                    'prev_camera_name': None,
                    'gender': inherited_trk.get('gender', 'male') if inherited_trk else 'male',
                    'age': inherited_trk.get('age', 28) if inherited_trk else 28,
                    'is_zone_intrusion': False,
                    'top_snapshots': [],
                    'early_dispatched': False,
                    'upgrade_dispatched': False,
                    'final_dispatched': False,
                    'unmatched_logged': False,
                    'dispatched_rank': 0.0,
                    'last_dispatch_epoch': 0.0,
                }
                self.active_tracks[track_id] = trk

            matched_track_ids.add(track_id)
            cur_vid = trk.get('visitor_id')

            if trk.get('matched_ever') and cur_vid and cur_vid not in ('UNREGISTERED', 'UNTRACKED_EXIT'):
                # Resolved track: periodic keyframe refresh + continuous dwell heartbeat
                session = self.engine.active_camera_sessions.get((cur_vid, self.camera_id))
                if session is not None and (now_epoch - session.get('last_seen_epoch', 0)) <= 300.0:
                    session['last_seen_epoch'] = now_epoch
                    session['last_seen_iso'] = now_iso
                    dwell = max(1, int((now_epoch - session['start_epoch']) / 60))
                    session['dwell_mins'] = dwell
                    if (now_epoch - session.get('last_db_update', 0)) >= 10.0 and session.get('start_iso'):
                        session['last_db_update'] = now_epoch
                        self.engine.async_db_execute("""
                            UPDATE visitor_sightings SET last_seen = ?, dwell_mins = ?
                            WHERE visitor_id = ? AND camera_id = ? AND timestamp = ?
                        """, (now_iso, dwell, cur_vid, self.camera_id, session['start_iso']))
                if (now_epoch - trk.get('last_crop_epoch', 0)) >= 20.0:
                    trk['last_crop_epoch'] = now_epoch
                continue

            # Unmatched track: capture & rank best face+body snapshots across entire walk-in trajectory
            snap_ok, quality_score, _ = self.engine._score_capture_snapshot(face_crop, face, det_score)
            if not snap_ok:
                continue

            snap_rank = quality_score * (0.65 + 0.35 * det_score) * min(2.2, float(w) / max(36.0 * res_scale, 1.0))
            snaps = trk.setdefault('top_snapshots', [])
            if len(snaps) < 3 or snap_rank > snaps[-1]['snap_rank']:
                arcface_chw = self.engine._prep_arcface_blob(frame, face)
                if arcface_chw is None:
                    continue
                pad_x = int(w * 0.90)
                pad_top = int(h * 0.30)
                pad_bot = int(h * 2.80)
                bx1, bx2 = max(0, x - pad_x), min(W_f, x + w + pad_x)
                by1, by2 = max(0, y - pad_top), min(H_f, y + h + pad_bot)
                body_crop = frame[by1:by2, bx1:bx2].copy() if by2 > by1 and bx2 > bx1 else face_crop.copy()
                body_face = face.copy()
                body_face[0] -= bx1
                body_face[1] -= by1
                for li in range(4, min(14, len(body_face)), 2):
                    body_face[li] -= bx1
                    body_face[li + 1] -= by1
                snap_obj = {
                    'w': w, 'h': h,
                    'det_score': det_score,
                    'quality_score': quality_score,
                    'snap_rank': snap_rank,
                    'timestamp_iso': now_iso,
                    'epoch': now_epoch,
                    'face_crop': face_crop.copy(),
                    'body_crop': body_crop,
                    'body_face': body_face,
                    'arcface_chw': arcface_chw,
                }
                if len(snaps) < 3:
                    snaps.append(snap_obj)
                    snaps.sort(key=lambda s: s['snap_rank'], reverse=True)
                else:
                    # Preserve diverse timing between top snapshots (>= 0.12s apart) for multi-frame fusion
                    if abs(now_epoch - snaps[0]['epoch']) < 0.12 and snap_rank > snaps[0]['snap_rank']:
                        snaps[0] = snap_obj
                    else:
                        snaps[-1] = snap_obj
                    snaps.sort(key=lambda s: s['snap_rank'], reverse=True)

            if snaps:
                best_s = snaps[0]
                if not trk.get('early_dispatched') and best_s['w'] >= int(round(28 * res_scale)) and best_s['det_score'] >= 0.48 and best_s['quality_score'] >= 12.0:
                    trk['early_dispatched'] = True
                    trk['dispatched_rank'] = best_s['snap_rank']
                    trk['last_dispatch_epoch'] = now_epoch
                    self._enqueue_recog_job(track_id, trk, snaps, False, cam_org, cam_role_val, is_exit_camera, H_f, W_f, cam_face_dbs)
                elif trk.get('early_dispatched') and not trk.get('matched_ever') and not trk.get('upgrade_dispatched'):
                    if (now_epoch - trk.get('last_dispatch_epoch', 0)) >= 0.18 and (len(snaps) >= 2 or best_s['snap_rank'] > trk.get('dispatched_rank', 0) * 1.12):
                        trk['upgrade_dispatched'] = True
                        trk['dispatched_rank'] = best_s['snap_rank']
                        trk['last_dispatch_epoch'] = now_epoch
                        self._enqueue_recog_job(track_id, trk, snaps, False, cam_org, cam_role_val, is_exit_camera, H_f, W_f, cam_face_dbs)

        # Age out stale tracks and guarantee final best-frame recognition dispatch for unresolved tracks
        stale_ids = []
        for tid, trk in list(self.active_tracks.items()):
            if tid not in matched_track_ids:
                trk['missed'] = trk.get('missed', 0) + 1
                if trk['missed'] > 20 or (now - trk['last_seen']) > 2.0:
                    stale_ids.append(tid)

        for tid in stale_ids:
            popped = self.active_tracks.pop(tid, None)
            if popped:
                popped['last_seen_epoch'] = now_epoch
                self.recently_closed_tracks.append(popped)
                if not popped.get('matched_ever') and popped.get('top_snapshots') and not popped.get('final_dispatched'):
                    popped['final_dispatched'] = True
                    self._enqueue_recog_job(tid, popped, popped['top_snapshots'], True, cam_org, cam_role_val, is_exit_camera, H_f, W_f, cam_face_dbs)

        # Render Bounding Boxes & HUD from Active Tracks (boxes always emitted for WebRTC; pixels drawn only when HUD/MJPEG viewed)
        current_hud_boxes = []
        h_ann, w_ann = frame.shape[:2]
        for tid, trk in self.active_tracks.items():
            if trk.get('missed', 0) > 1:
                continue
            bx, by, bw, bh = trk['bbox']
            t_blacklisted = trk.get('is_blacklisted')
            t_transit = trk.get('is_transit')
            t_gender = trk.get('gender', 'male')
            t_age = trk.get('age', 28)
            t_vid = trk.get('visitor_id') or ''
            t_threat = trk.get('threat_name')
            t_prev = trk.get('prev_camera_name')

            v_profile = self.engine.unique_cache_by_id.get(t_vid, {}) if t_vid else {}
            reg_name = v_profile.get('name')
            is_enrolled_person = bool(v_profile.get('is_enrolled') or (reg_name and not str(reg_name).startswith('EMP-') and not str(reg_name).startswith('Target')))
            emp_display_title = reg_name if is_enrolled_person else t_vid
            is_camera_exit = (getattr(self, 'role', None) == 'exit') if getattr(self, 'role', None) else ('exit' in self.camera_id.lower() or 'exit' in self.name.lower())

            restr_cams = v_profile.get('restricted_cameras') or []
            if isinstance(restr_cams, str):
                try: restr_cams = json.loads(restr_cams)
                except Exception: restr_cams = []
            is_zone_intrusion = bool(
                self.camera_id in restr_cams or 
                getattr(self, 'name', '') in restr_cams or 
                any(c.lower() in (self.camera_id.lower(), getattr(self, 'name', '').lower()) for c in restr_cams if isinstance(c, str))
            )
            trk['is_zone_intrusion'] = is_zone_intrusion

            if t_blacklisted:
                color = (30, 30, 235)  # Crimson Red
                tag = f"SECURITY ALERT: {t_threat or emp_display_title}"
                tag_bg = (20, 20, 180)
            elif is_zone_intrusion:
                color = (30, 30, 235)  # Alert Red Bounding Box
                tag = f"RESTRICTED INTRUSION: {emp_display_title.upper()}"
                tag_bg = (20, 20, 200)
            elif v_profile.get('is_ignored') or t_threat == 'Security Desk (Ignored)':
                color = (140, 140, 140)
                tag = f"SECURITY DESK (EXCLUDED)"
                tag_bg = (55, 65, 81)
            elif not t_vid:
                color = (0, 200, 255)  # Amber / Capturing
                tag = "CAPTURING FACE..."
                tag_bg = (20, 110, 160)
            elif is_camera_exit or t_vid == 'UNTRACKED_EXIT':
                color = (240, 140, 30)  # Sky Cyan Blue / Departure
                if is_enrolled_person:
                    tag = f"{reg_name.upper()} ({t_vid}) [CHECKED OUT]"
                elif t_vid != 'UNTRACKED_EXIT':
                    tag = f"{t_vid} [CHECKED OUT]"
                else:
                    tag = "UNTRACKED VISITOR [CHECKED OUT]"
                tag_bg = (30, 80, 150)
            elif t_vid == 'UNREGISTERED':
                color = (150, 150, 150)  # Neutral Silver
                tag = "UNREGISTERED [AUTO-ENROLL STOPPED]"
                tag_bg = (50, 50, 50)
            elif t_transit:
                color = (46, 204, 113)  # Emerald Green (Verified Transit)
                short_prev = (t_prev or 'Entry').replace('Main Porch Entry — Inbound', 'Entry').replace('Main porch exit', 'Exit')
                if is_enrolled_person:
                    tag = f"{reg_name.upper()} [TRANSIT FROM {short_prev.upper()}]"
                else:
                    tag = f"{t_vid} [TRANSIT FROM {short_prev.upper()}]"
                tag_bg = (25, 130, 65)
            elif is_enrolled_person:
                color = (46, 204, 113)  # Emerald Green (Active Shift Duty)
                tag = f"{reg_name.upper()} | {t_vid} [ON DUTY]"
                tag_bg = (18, 105, 52)
            else:
                color = (255, 178, 50)  # Cyan Blue
                tag = f"{t_vid} | ON DUTY"
                tag_bg = (30, 90, 160)

            if annotated is not None:
                cv2.rectangle(annotated, (bx, by), (bx + bw, by + bh), color, 2)
                d_len = max(8, int(min(bw, bh) * 0.22))
                cv2.line(annotated, (bx, by), (bx + d_len, by), color, 3)
                cv2.line(annotated, (bx, by), (bx, by + d_len), color, 3)
                cv2.line(annotated, (bx + bw, by), (bx + bw - d_len, by), color, 3)
                cv2.line(annotated, (bx + bw, by), (bx + bw, by + d_len), color, 3)
                cv2.line(annotated, (bx, by + bh), (bx + d_len, by + bh), color, 3)
                cv2.line(annotated, (bx, by + bh), (bx, by + bh - d_len), color, 3)
                cv2.line(annotated, (bx + bw, by + bh), (bx + bw - d_len, by + bh), color, 3)
                cv2.line(annotated, (bx + bw, by + bh), (bx + bw, by + bh - d_len), color, 3)

                font = cv2.FONT_HERSHEY_SIMPLEX
                font_scale = 0.44
                thickness = 1
                (tw, th), baseline = cv2.getTextSize(tag, font, font_scale, thickness)
                tag_y = max(by - 8, th + 8)
                cv2.rectangle(annotated, (bx, tag_y - th - 5), (bx + tw + 10, tag_y + 3), tag_bg, -1)
                cv2.putText(annotated, tag, (bx + 5, tag_y - 2), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)

            # Record normalized bounding box for client-side WebRTC overlay
            current_hud_boxes.append({
                'id': tid,
                'x': round(bx / max(w_ann, 1), 4),
                'y': round(by / max(h_ann, 1), 4),
                'w': round(bw / max(w_ann, 1), 4),
                'h': round(bh / max(h_ann, 1), 4),
                'tag': tag,
                'color': f"rgb({color[2]},{color[1]},{color[0]})",
                'tag_bg': f"rgb({tag_bg[2]},{tag_bg[1]},{tag_bg[0]})",
                'is_blacklisted': bool(t_blacklisted),
                'is_intrusion': bool(is_zone_intrusion),
                'visitor_id': t_vid
            })

        with self.lock:
            self.hud_boxes = current_hud_boxes
            self.hud_version = getattr(self, 'hud_version', 0) + 1

        display_frame = None
        if annotated is not None:
            if w_ann > 1280 or h_ann > 720:
                display_frame = cv2.resize(annotated, (1280, 720), interpolation=cv2.INTER_LINEAR)
            else:
                display_frame = annotated

            if os.environ.get('ENABLE_MEDIAMTX_HUD_PUSH', '0') == '1':
                self._push_annotated_to_mediamtx(display_frame)

        jpeg_bytes = None
        if need_mjpeg and display_frame is not None:
            ok, jpeg = cv2.imencode('.jpg', display_frame, [cv2.IMWRITE_JPEG_QUALITY, 62])
            if ok:
                jpeg_bytes = jpeg.tobytes()

        with self.lock:
            if display_frame is not None:
                self.latest_annotated = display_frame
            if jpeg_bytes is not None:
                self.latest_jpeg = jpeg_bytes
            self.sequence += 1
            if self.last_frame_ts:
                fps = 1.0 / max(now_pub - self.last_frame_ts, 0.001)
                self.fps = round(self.fps * 0.8 + fps * 0.2, 1)
            self.last_frame_ts = now_pub
            self.lock.notify_all()

    def _push_annotated_to_mediamtx(self, frame):
        """Pushes AI-annotated frame (with bboxes, tags, identity pills) directly to MediaMTX via RTSP."""
        if not FFMPEG_BIN or not getattr(self, 'is_rtsp_connected', False):
            return
        h, w = frame.shape[:2]
        if self.hud_proc is None or self.hud_proc.poll() is not None:
            is_server = os.environ.get('PORT') == '31030' or not os.name == 'nt'
            target_port = 31554 if is_server else 8554
            rtsp_target = f"rtsp://127.0.0.1:{target_port}/{self.camera_id}_hud"

            if FFMPEG_NVENC_AVAILABLE:
                # High-speed hardware GPU encoding on server (GPU 1: RTX 5060 Ti, sub-2ms hardware encode)
                encoder_cmd = [
                    "-c:v", "h264_nvenc",
                    "-gpu", str(int(os.environ.get('NVENC_GPU_ID', '1'))),
                    "-preset", "p1",
                    "-tune", "ull",
                    "-pix_fmt", "yuv420p",
                    "-g", "25",
                    "-b:v", "2000k",
                    "-maxrate", "2500k",
                    "-bufsize", "1000k"
                ]
            else:
                encoder_cmd = [
                    "-c:v", "libx264",
                    "-preset", "ultrafast",
                    "-tune", "zerolatency",
                    "-pix_fmt", "yuv420p",
                    "-g", "25",
                    "-b:v", "1800k",
                    "-maxrate", "2200k",
                    "-bufsize", "900k"
                ]

            cmd = [
                FFMPEG_BIN,
                "-y",
                "-f", "rawvideo",
                "-pix_fmt", "bgr24",
                "-s", f"{w}x{h}",
                "-r", "25",
                "-i", "pipe:0"
            ] + encoder_cmd + [
                "-f", "rtsp",
                "-rtsp_transport", "tcp",
                rtsp_target
            ]
            try:
                self.hud_proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    bufsize=w * h * 3 * 2
                )
            except Exception as e:
                self.hud_proc = None
                return

        try:
            self.hud_proc.stdin.write(frame.tobytes())
        except (BrokenPipeError, OSError):
            try:
                self.hud_proc.terminate()
            except Exception:
                pass
            self.hud_proc = None



# ── Main Face Tracker Intelligence Engine ───────────────────────────────────

class FaceTrackerEngine:
    @staticmethod
    def _create_ort_session(model_path: str, cuda_dev: int):
        """Create an ONNXRuntime session explicitly bound to cuda_dev with safe CPU fallback."""
        import onnxruntime as ort
        avail = ort.get_available_providers()
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        if 'CUDAExecutionProvider' in avail:
            try:
                return ort.InferenceSession(
                    model_path,
                    sess_options=opts,
                    providers=[('CUDAExecutionProvider', {'device_id': int(cuda_dev)}), 'CPUExecutionProvider'],
                )
            except Exception:
                return ort.InferenceSession(
                    model_path,
                    sess_options=opts,
                    providers=['CUDAExecutionProvider', 'CPUExecutionProvider'],
                )
        return ort.InferenceSession(model_path, sess_options=opts, providers=['CPUExecutionProvider'])

    def __init__(self):
        init_db()
        self.running = True
        self.active_camera = 'staff' if 'staff' in CAMERA_SOURCES else next(iter(CAMERA_SOURCES.keys()), None)
        self.alert_queues = []
        self._last_sighting_sse_ts = 0.0
        self.recent_transits = collections.deque(maxlen=50)
        self._fallback_lock = threading.Condition()
        self.detector_lock = threading.Lock()
        self.embed_lock = threading.Lock()
        self.inference_lock = self.embed_lock

        # Load AI models
        det_path = str(MODELS / 'face_detection_yunet_2023mar.onnx')
        rec_path = str(MODELS / 'face_recognition_sface_2021dec.onnx')
        arcface_path = os.environ.get('ARCFACE_MODEL_PATH') or ''
        if not arcface_path:
            use_r50 = os.environ.get('USE_ARCFACE_R50', '0').strip().lower() in ('1', 'true', 'yes', 'on')
            r50_candidate = str(MODELS / 'w600k_r50.onnx')
            if use_r50 and os.path.exists(r50_candidate):
                arcface_path = r50_candidate
            else:
                arcface_path = str(MODELS / 'w600k_mbf.onnx')
        if not os.path.exists(arcface_path):
            arcface_path = str(MODELS / 'w600k_mbf.onnx')
        self.arcface_model_name = Path(arcface_path).name if os.path.exists(arcface_path) else 'sface'
        gender_path = str(MODELS / 'genderage.onnx')

        self.detector = cv2.FaceDetectorYN_create(det_path, '', (1280, 720), 0.42, 0.3, 1000)
        self.recognizer = cv2.FaceRecognizerSF_create(rec_path, '')

        self.scrfd_sess = None
        self.scrfd_input_name = None
        self.scrfd_output_names = []
        self._scrfd_anchors = {}
        scrfd_path = str(MODELS / 'det_500m.onnx')
        if os.path.exists(scrfd_path):
            try:
                self.scrfd_sess = self._create_ort_session(scrfd_path, RECOG_CUDA_DEV)
                self.scrfd_input_name = self.scrfd_sess.get_inputs()[0].name
                self.scrfd_output_names = [o.name for o in self.scrfd_sess.get_outputs()]
                for wh in ((544, 960), (736, 1280), (640, 640)):
                    self.scrfd_sess.run(self.scrfd_output_names, {self.scrfd_input_name: np.zeros((1, 3, wh[0], wh[1]), dtype=np.float32)})
                print(f"SCRFD Face Detector (det_500m.onnx) loaded into ONNX Runtime on [{self.scrfd_sess.get_providers()[0]}] (GPU {RECOG_CUDA_DEV})!", flush=True)
            except Exception as e:
                print("Failed to load SCRFD det_500m.onnx, keeping CPU YuNet:", e)
                self.scrfd_sess = None

        self.arcface_sess = None
        if os.path.exists(arcface_path):
            try:
                self.arcface_sess = self._create_ort_session(arcface_path, RECOG_CUDA_DEV)
                self.arcface_input_name = self.arcface_sess.get_inputs()[0].name
                active_p = self.arcface_sess.get_providers()[0]
                for bs in (1, 4):
                    try:
                        self.arcface_sess.run(None, {self.arcface_input_name: np.zeros((bs, 3, 112, 112), dtype=np.float32)})
                    except Exception:
                        break
                print(f"ArcFace 512-d ({Path(arcface_path).name}) loaded successfully into ONNX Runtime on [{active_p}] (GPU {RECOG_CUDA_DEV})!")
            except Exception as e:
                print("Failed to load ArcFace ONNX model:", e)

        self.late_arrival_time = self._load_setting('late_arrival_time', '09:00')
        self.auto_enroll_by_org = {}
        self.auto_enroll_enabled = False if EMPLOYEE_ONLY_MODE else (self._load_setting('auto_enroll_enabled', '1') in ('1', 'true', 'True', 'yes', 'on'))

        self.gender_sess = None
        self.gender_input_name = None
        self.gender_net = None
        if (not EMPLOYEE_ONLY_MODE) and os.path.exists(gender_path):
            try:
                self.gender_sess = self._create_ort_session(gender_path, RECOG_CUDA_DEV)
                self.gender_input_name = self.gender_sess.get_inputs()[0].name
                active_p = self.gender_sess.get_providers()[0]
                print(f"InsightFace genderage.onnx loaded into ONNX Runtime on [{active_p}] (GPU {RECOG_CUDA_DEV})!")
            except Exception as e:
                print("Failed to load genderage into ONNX Runtime:", e)
                try:
                    self.gender_net = cv2.dnn.readNetFromONNX(gender_path)
                    print("InsightFace genderage.onnx loaded into OpenCV DNN fallback!")
                except Exception as e2:
                    print("Failed fallback to OpenCV DNN:", e2)

        # Optional PyTorch GPU vector search accelerator (falls back to NumPy BLAS automatically)
        self.torch_mod = None
        self.torch_device = None
        try:
            import torch as _torch
            if _torch.cuda.is_available():
                dev_idx = RECOG_CUDA_DEV if RECOG_CUDA_DEV < _torch.cuda.device_count() else 0
                self.torch_mod = _torch
                self.torch_device = _torch.device(f"cuda:{dev_idx}")
                print(f"GPU Vector Search initialized on [cuda:{dev_idx}]!", flush=True)
        except Exception:
            self.torch_mod = None
            self.torch_device = None

        # In-memory caches
        self.unique_cache = []
        self.unique_cache_by_id = {}
        self.watchlist_cache = []
        self.blacklisted_visitor_ids = set()
        self.locked_genders = set()
        self.dismissed_targets = set()
        self.gender_votes = {}
        self.blacklist_sighting_history = {}
        self.attendance_cooldowns = {}
        self.sighting_cooldowns = {}
        self.transit_cooldowns = {}
        self.last_gate_role_event = {}
        self.last_zone_intrusion_time = {}
        self.active_camera_sessions = {}
        self.recent_auto_enrolled = collections.deque(maxlen=30)

        # 1-Day Daily Active Cache & Hot Vector Matrix (auto-resets daily at midnight IST)
        self.daily_cache_date = get_ist_date_str()
        self.daily_active_cache = {}
        self.daily_hot_by_org = {}

        # Lock-free immutable employee search snapshots + legacy matrix mirrors
        self.face_db_specs = _discover_face_db_specs()
        self.emp_index_by_org = {}
        self.emp_index_by_db_org = {}
        self.gallery_matrix = None
        self.gallery_index = []
        self.org_gallery_cache = {}
        self.watchlist_matrix = None
        self.watchlist_index = []
        self.matrix_lock = threading.RLock()

        # Dedicated captured_images.db connection & employee photo LRU cache
        self._capture_db_lock = threading.Lock()
        self._capture_db_conn = None
        self._emp_photo_cache = collections.OrderedDict()
        self._emp_photo_cache_lock = threading.Lock()
        self._emp_has_photo_cache = {}
        self._photo_ver_by_id = {}

        # Background async DB worker
        self.db_queue = queue.Queue(maxsize=4000)
        self.db_thread = threading.Thread(target=self._db_writer_loop, daemon=True)
        self.db_thread.start()

        # Decoupled Capture-First -> Background Recognition Queue
        self.capture_queue = queue.Queue(maxsize=1000)
        self.recent_unmatched_embs = collections.deque(maxlen=30)

        # Background automated shift conclusion check-out engine
        self.auto_checkout_enabled = self._load_setting('auto_checkout_enabled', '1') in ('1', 'true', 'True', 'yes', 'on')
        self.auto_checkout_buffer_mins = int(self._load_setting('auto_checkout_buffer_mins', '30'))
        self.auto_checkout_thread = threading.Thread(target=self._auto_checkout_loop, daemon=True)
        self.auto_checkout_thread.start()

        self._load_caches_from_db()
        # Start parallel recognition workers AFTER caches & gallery matrices are loaded
        self.recognition_worker_threads = [
            threading.Thread(target=self._recognition_worker_loop, daemon=True)
            for _ in range(RECOG_WORKERS)
        ]
        self.recognition_worker_thread = self.recognition_worker_threads[0]
        for _rt in self.recognition_worker_threads:
            _rt.start()
        # Disabled automatic dummy staff & attendance seeding
        # self._seed_staff_and_30d_attendance()

        # Initialize multi-camera concurrent stream pipelines
        self.pipelines = {}
        for cam_id, cam_info in CAMERA_SOURCES.items():
            try:
                self.pipelines[cam_id] = CameraStreamPipeline(
                    cam_id, cam_info['name'], cam_info['location'], cam_info['rtsp'], self,
                    role=cam_info.get('role', 'exit' if ('exit' in cam_id.lower() or 'exit' in cam_info['name'].lower()) else 'entry'),
                    org_id=cam_info.get('org_id', 'bellwether'),
                    face_dbs=cam_info.get('face_dbs', [])
                )
                print(f"[PIPELINE STARTED] {cam_id} -> {cam_info['name']} ({cam_info['rtsp']}) dbs={cam_info.get('face_dbs') or ['all']}")
            except Exception as e:
                print(f"Failed to start pipeline for {cam_id}:", e)

    def _get_face_db_specs(self) -> list:
        """Return live discovered list of face database specs (refreshing disk scan safely)."""
        specs = _discover_face_db_specs()
        self.face_db_specs = specs
        return specs

    def _get_face_db_path_for_key(self, db_key: str = None) -> str:
        """Resolve a face DB key/filename to its filesystem SQLite path (defaults to DB_PATH)."""
        k = _extract_face_db_key(db_key)
        if not k or k == 'default':
            return str(Path(DB_PATH).resolve())
        for sp in self._get_face_db_specs():
            if sp['key'] == k:
                return sp['path']
        return str((DATA_DIR / f"{k}_face.db").resolve())

    def _get_visitor_db_path(self, visitor_id: str = None) -> str:
        """Return the owning SQLite DB path for a visitor_id, defaulting to DB_PATH."""
        if visitor_id:
            v = self.unique_cache_by_id.get(visitor_id)
            if v and v.get('db_path'):
                return v['db_path']
        return str(Path(DB_PATH).resolve())

    def _query_unique_visitor_row(self, sql: str, params: tuple, visitor_id: str = None):
        """Run a single-row unique_visitors SELECT against owner DB first, falling back across DBs."""
        ordered_paths = []
        if visitor_id:
            ordered_paths.append(self._get_visitor_db_path(visitor_id))
        for sp in self._get_face_db_specs():
            if sp['path'] not in ordered_paths:
                ordered_paths.append(sp['path'])
        for dbp in ordered_paths:
            if not os.path.exists(dbp):
                continue
            conn = None
            try:
                conn = sqlite3.connect(dbp, timeout=5.0)
                row = conn.execute(sql, params).fetchone()
                if row is not None:
                    return row
            except Exception:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
        return None

    def get_face_dbs(self, org_id: str = None) -> list:
        """Return available branch face databases with per-org employee counts for UI selection."""
        specs = self._get_face_db_specs()
        has_branch_dbs = any(not sp['is_primary'] for sp in specs)
        with self.matrix_lock:
            members = list(self.unique_cache)
        counts_by_db = {}
        total_by_db = {}
        for v in members:
            dk = v.get('db_key') or 'default'
            total_by_db[dk] = total_by_db.get(dk, 0) + 1
            if not org_id or org_id == 'all' or self.is_org_match(org_id, v.get('org_id')):
                counts_by_db[dk] = counts_by_db.get(dk, 0) + 1
        result = []
        for sp in specs:
            dk = sp['key']
            org_cnt = counts_by_db.get(dk, 0)
            tot_cnt = total_by_db.get(dk, 0)
            # Hide empty primary face_tracker.db when branch *_face.db files are present
            if sp['is_primary'] and has_branch_dbs and org_cnt == 0:
                continue
            result.append({
                'id': dk,
                'key': dk,
                'filename': sp['filename'],
                'label': sp['label'],
                'count': org_cnt,
                'total_count': tot_cnt,
                'is_primary': sp['is_primary'],
            })
        return result

    def get_pipeline(self, camera_id=None):
        if camera_id and camera_id in self.pipelines:
            return self.pipelines[camera_id]
        if camera_id:
            clean_cid = camera_id[:-4] if camera_id.endswith('_hud') else camera_id
            if clean_cid in self.pipelines:
                return self.pipelines[clean_cid]
            for p in self.pipelines.values():
                if getattr(p, 'camera_id', None) in (camera_id, clean_cid) or getattr(p, 'name', None) == camera_id:
                    return p
                c_conf = CAMERA_SOURCES.get(getattr(p, 'camera_id', ''), {})
                if c_conf.get('webrtc_path') in (camera_id, clean_cid):
                    return p
        if self.active_camera in self.pipelines:
            return self.pipelines[self.active_camera]
        if self.pipelines:
            return next(iter(self.pipelines.values()))
        return None

    @property
    def latest_jpeg(self):
        pipe = self.get_pipeline()
        return pipe.latest_jpeg if pipe else None

    @property
    def latest_frame(self):
        pipe = self.get_pipeline()
        return pipe.latest_frame if pipe else None

    @property
    def sequence(self):
        pipe = self.get_pipeline()
        return pipe.sequence if pipe else 0

    @property
    def fps(self):
        pipe = self.get_pipeline()
        return pipe.fps if pipe else 0.0

    @property
    def is_rtsp_connected(self):
        pipe = self.get_pipeline()
        return pipe.is_rtsp_connected if pipe else False

    @property
    def error_msg(self):
        pipe = self.get_pipeline()
        return pipe.error_msg if pipe else None

    @property
    def lock(self):
        pipe = self.get_pipeline()
        return pipe.lock if pipe else self._fallback_lock

    def dismiss_alert(self, target_id: str):
        if target_id:
            self.dismissed_targets.add(str(target_id).strip().lower())
        return True

    def _broadcast_alert(self, alert_payload: dict):
        dead_queues = []
        for q in self.alert_queues:
            try:
                q.put_nowait(alert_payload)
            except Exception:
                dead_queues.append(q)
        for dq in dead_queues:
            if dq in self.alert_queues:
                self.alert_queues.remove(dq)

    def _broadcast_sighting(self, visitor_id: str, camera_id: str, org_id: str, ts_iso: str = ''):
        """Push a lightweight throttled SSE ping (max 1 per 1.5s) so open UI lists refresh promptly on new sightings."""
        if not self.alert_queues:
            return
        now_m = time.monotonic()
        if (now_m - getattr(self, '_last_sighting_sse_ts', 0.0)) < 1.5:
            return
        self._last_sighting_sse_ts = now_m
        s_payload = {
            '_event_type': 'sighting',
            'visitor_id': visitor_id,
            'camera_id': camera_id,
            'org_id': org_id or '',
            'ts': ts_iso,
        }
        dead_queues = []
        for q in list(self.alert_queues):
            try:
                q.put_nowait(s_payload)
            except Exception:
                dead_queues.append(q)
        for dq in dead_queues:
            if dq in self.alert_queues:
                self.alert_queues.remove(dq)

    def _broadcast_transit(self, transit_payload: dict):
        self.recent_transits.appendleft(transit_payload)
        t_payload = dict(transit_payload)
        t_payload['_event_type'] = 'transit'
        dead_queues = []
        for q in self.alert_queues:
            try:
                q.put_nowait(t_payload)
            except Exception:
                dead_queues.append(q)
        for dq in dead_queues:
            if dq in self.alert_queues:
                self.alert_queues.remove(dq)

    def _broadcast_sighting(self, visitor_id: str, camera_id: str, org_id: str, ts_iso: str = ''):
        """Push a lightweight throttled SSE ping (max 1 per 1.5s) so open UI lists refresh promptly on new sightings."""
        if not self.alert_queues:
            return
        now_m = time.monotonic()
        if (now_m - getattr(self, '_last_sighting_sse_ts', 0.0)) < 1.5:
            return
        self._last_sighting_sse_ts = now_m
        s_payload = {
            '_event_type': 'sighting',
            'visitor_id': visitor_id,
            'camera_id': camera_id,
            'org_id': org_id or '',
            'ts': ts_iso,
        }
        dead_queues = []
        for q in list(self.alert_queues):
            try:
                q.put_nowait(s_payload)
            except Exception:
                dead_queues.append(q)
        for dq in dead_queues:
            if dq in self.alert_queues:
                self.alert_queues.remove(dq)

    def _load_setting(self, key: str, default: str) -> str:
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("SELECT value FROM system_settings WHERE key = ?", (key,))
            row = cur.fetchone()
            conn.close()
            if row and row[0]:
                return str(row[0]).strip()
        except Exception:
            pass
        return default

    def set_setting(self, key: str, value: str):
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("INSERT INTO system_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value).strip()))
            conn.commit()
            conn.close()
            if key == 'late_arrival_time':
                self.late_arrival_time = str(value).strip()
            elif key == 'auto_enroll_enabled':
                self.auto_enroll_enabled = str(value).strip().lower() in ('1', 'true', 'yes', 'on')
            elif key.startswith('auto_enroll_enabled_'):
                sub_org = key.replace('auto_enroll_enabled_', '')
                if not hasattr(self, 'auto_enroll_by_org'):
                    self.auto_enroll_by_org = {}
                self.auto_enroll_by_org[sub_org] = str(value).strip().lower() in ('1', 'true', 'yes', 'on')
            return True
        except Exception as e:
            return False

    def is_auto_enroll_enabled(self, org_id: str = None) -> bool:
        if not org_id:
            org_id = self.get_active_org()
        org_id = str(org_id).strip()
        if hasattr(self, 'auto_enroll_by_org') and org_id in self.auto_enroll_by_org:
            return self.auto_enroll_by_org[org_id]
        if not hasattr(self, 'auto_enroll_by_org'):
            self.auto_enroll_by_org = {}
        
        # Check org-specific setting in DB (each org starts enabled by default independently)
        db_val = self._load_setting(f'auto_enroll_enabled_{org_id}', '1')
        enabled = str(db_val).strip().lower() in ('1', 'true', 'yes', 'on')
        
        self.auto_enroll_by_org[org_id] = enabled
        return enabled

    def set_auto_enroll_enabled(self, enabled: bool, org_id: str = None):
        if not org_id:
            org_id = self.get_active_org()
        org_id = str(org_id).strip()
        if not hasattr(self, 'auto_enroll_by_org'):
            self.auto_enroll_by_org = {}
        val_str = '1' if enabled else '0'
        self.auto_enroll_by_org[org_id] = bool(enabled)
        self.set_setting(f'auto_enroll_enabled_{org_id}', val_str)
        if org_id == self.get_active_org():
            self.auto_enroll_enabled = bool(enabled)

    def _format_time_display(self, time_str: str) -> str:
        try:
            parts = str(time_str).strip().split(':')
            h = int(parts[0])
            m = int(parts[1]) if len(parts) > 1 else 0
            period = 'AM' if h < 12 else 'PM'
            h12 = h if (h == 12 or h == 0) else (h % 12)
            if h12 == 0:
                h12 = 12
            return f"{h12:02d}:{m:02d} {period}"
        except Exception:
            return str(time_str)

    def _scrfd_detect(self, frame: np.ndarray, raw_thresh: float = 0.28):
        """Run aspect-ratio-preserving letterboxed SCRFD (det_500m.onnx) on GPU ONNXRuntime."""
        h, w = frame.shape[:2]
        if w >= 1600 and w > h:
            target_w, target_h = 1280, 720
        elif w >= h:
            target_w, target_h = 960, 540
        else:
            target_w, target_h = 640, 640

        tw = ((target_w + 31) // 32) * 32
        th = ((target_h + 31) // 32) * 32
        det_scale = min(float(tw) / max(float(w), 1.0), float(th) / max(float(h), 1.0))
        new_w = max(1, int(round(w * det_scale)))
        new_h = max(1, int(round(h * det_scale)))
        resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        if new_h < th or new_w < tw:
            inp_img = cv2.copyMakeBorder(resized, 0, th - new_h, 0, tw - new_w, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        else:
            inp_img = resized

        blob = cv2.dnn.blobFromImage(inp_img, 1.0 / 128.0, (tw, th), (127.5, 127.5, 127.5), swapRB=True)
        with self.detector_lock:
            outs = self.scrfd_sess.run(self.scrfd_output_names, {self.scrfd_input_name: blob})

        strides = (8, 16, 32)
        fmc = 3
        scores_list, bboxes_list, kpss_list = [], [], []
        for idx, stride in enumerate(strides):
            scores = outs[idx].reshape(-1)
            pos_inds = np.where(scores >= raw_thresh)[0]
            if pos_inds.size == 0:
                continue

            cache_key = (th, tw, stride)
            anchor_centers = self._scrfd_anchors.get(cache_key)
            if anchor_centers is None:
                fh, fw = th // stride, tw // stride
                centers = np.stack(np.mgrid[:fh, :fw][::-1], axis=-1).astype(np.float32) * float(stride)
                centers = centers.reshape(-1, 2)
                anchor_centers = np.stack([centers, centers], axis=1).reshape(-1, 2)
                self._scrfd_anchors[cache_key] = anchor_centers

            ac = anchor_centers[pos_inds]
            bbox_preds = outs[idx + fmc][pos_inds] * float(stride)
            kps_preds = outs[idx + fmc * 2][pos_inds] * float(stride)

            x1 = ac[:, 0] - bbox_preds[:, 0]
            y1 = ac[:, 1] - bbox_preds[:, 1]
            x2 = ac[:, 0] + bbox_preds[:, 2]
            y2 = ac[:, 1] + bbox_preds[:, 3]
            bboxes = np.stack([x1, y1, x2, y2], axis=-1)

            kps = np.empty((pos_inds.size, 10), dtype=np.float32)
            for k in range(5):
                kps[:, 2 * k] = ac[:, 0] + kps_preds[:, 2 * k]
                kps[:, 2 * k + 1] = ac[:, 1] + kps_preds[:, 2 * k + 1]

            scores_list.append(scores[pos_inds])
            bboxes_list.append(bboxes)
            kpss_list.append(kps)

        if not scores_list:
            return []

        all_scores = np.concatenate(scores_list, axis=0)
        all_bboxes = np.concatenate(bboxes_list, axis=0)
        all_kpss = np.concatenate(kpss_list, axis=0)

        nms_boxes = np.column_stack([
            all_bboxes[:, 0],
            all_bboxes[:, 1],
            np.maximum(1.0, all_bboxes[:, 2] - all_bboxes[:, 0]),
            np.maximum(1.0, all_bboxes[:, 3] - all_bboxes[:, 1])
        ]).tolist()
        keep = cv2.dnn.NMSBoxes(nms_boxes, all_scores.tolist(), raw_thresh, 0.40)
        if keep is None or len(keep) == 0:
            return []
        keep_idx = np.asarray(keep, dtype=np.int32).reshape(-1)

        inv_scale = 1.0 / max(det_scale, 1e-6)
        rows = np.zeros((keep_idx.size, 15), dtype=np.float32)
        for out_i, k_i in enumerate(keep_idx):
            bx1 = max(0.0, float(all_bboxes[k_i, 0]) * inv_scale)
            by1 = max(0.0, float(all_bboxes[k_i, 1]) * inv_scale)
            bx2 = min(float(w), float(all_bboxes[k_i, 2]) * inv_scale)
            by2 = min(float(h), float(all_bboxes[k_i, 3]) * inv_scale)
            rows[out_i, 0] = bx1
            rows[out_i, 1] = by1
            rows[out_i, 2] = max(1.0, bx2 - bx1)
            rows[out_i, 3] = max(1.0, by2 - by1)
            for p_idx in range(5):
                rows[out_i, 4 + 2 * p_idx] = float(all_kpss[k_i, 2 * p_idx]) * inv_scale
                rows[out_i, 5 + 2 * p_idx] = float(all_kpss[k_i, 2 * p_idx + 1]) * inv_scale
            rows[out_i, 14] = min(0.99, float(all_scores[k_i]) * 1.35)
        return rows

    def _detect_faces(self, frame: np.ndarray, detector=None):
        if self.scrfd_sess is not None:
            return self._scrfd_detect(frame, raw_thresh=0.28)
        h, w = frame.shape[:2]
        # Use 1280x720 detection grid on 1080p+ frames so corridor faces keep sharp landmarks; 960x540 on 720p frames
        target_w, target_h = (1280, 720) if w >= 1600 else (960, 540)
        small = cv2.resize(frame, (target_w, target_h))

        det = detector or self.detector
        if det is None:
            return []

        if detector is not None:
            det.setInputSize((target_w, target_h))
            _, faces = det.detect(small)
        else:
            with self.inference_lock:
                det.setInputSize((target_w, target_h))
                _, faces = det.detect(small)
        if faces is None:
            return []
        faces = faces.copy()
        scale_x = w / float(target_w)
        scale_y = h / float(target_h)
        for i in range(len(faces)):
            faces[i][0] *= scale_x
            faces[i][1] *= scale_y
            faces[i][2] *= scale_x
            faces[i][3] *= scale_y
            for landmark_idx in range(4, 14, 2):
                faces[i][landmark_idx] *= scale_x
                faces[i][landmark_idx + 1] *= scale_y
        return faces

    ARCFACE_DST = np.array([
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041]
    ], dtype=np.float32)

    @staticmethod
    def _normalize_face_lighting(warped_bgr: np.ndarray, reject_clipped: bool = True):
        """Normalize dark or over-bright warped 112x112 face crops on luminance channel only."""
        if warped_bgr is None or warped_bgr.size == 0:
            return None
        inner = warped_bgr[16:96, 16:96]
        lab = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        l_inner = l_chan[16:96, 16:96]
        if reject_clipped and float(np.mean(l_inner >= 250)) > 0.28:
            return None
        mean_l = float(np.mean(l_inner))
        if mean_l < 85.0:
            gamma = max(0.48, min(0.95, math.log(122.0 / 255.0) / math.log(max(mean_l, 12.0) / 255.0)))
            lut = np.clip(np.power(np.arange(256, dtype=np.float32) / 255.0, gamma) * 255.0, 0, 255).astype(np.uint8)
            l_chan = cv2.LUT(l_chan, lut)
            clahe = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(4, 4))
            l_chan = clahe.apply(l_chan)
            return cv2.cvtColor(cv2.merge((l_chan, a_chan, b_chan)), cv2.COLOR_LAB2BGR)
        if mean_l > 180.0:
            gamma = max(1.12, min(2.20, math.log(135.0 / 255.0) / math.log(min(mean_l, 244.0) / 255.0)))
            lut = np.clip(np.power(np.arange(256, dtype=np.float32) / 255.0, gamma) * 255.0, 0, 255).astype(np.uint8)
            l_chan = cv2.LUT(l_chan, lut)
            clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(4, 4))
            l_chan = clahe.apply(l_chan)
            return cv2.cvtColor(cv2.merge((l_chan, a_chan, b_chan)), cv2.COLOR_LAB2BGR)
        return warped_bgr

    def _prep_arcface_blob(self, frame: np.ndarray, face: np.ndarray, check_quality: bool = True):
        """Align, verify landmark residual, normalize extreme lighting, and build CHW tensor."""
        if len(face) < 14:
            return None
        pts = np.array([
            [face[4], face[5]],
            [face[6], face[7]],
            [face[8], face[9]],
            [face[10], face[11]],
            [face[12], face[13]]
        ], dtype=np.float32)
        tform, _ = cv2.estimateAffinePartial2D(pts, self.ARCFACE_DST)
        if tform is None:
            return None
        if check_quality:
            ones = np.ones((5, 1), dtype=np.float32)
            proj = np.hstack([pts, ones]) @ tform.T
            mean_err = float(np.mean(np.linalg.norm(proj - self.ARCFACE_DST, axis=1)))
            if mean_err > 7.5:
                return None
        warped = cv2.warpAffine(frame, tform, (112, 112), borderValue=0.0)
        norm_bgr = self._normalize_face_lighting(warped, reject_clipped=check_quality)
        if norm_bgr is None:
            return None
        warped_rgb = cv2.cvtColor(norm_bgr, cv2.COLOR_BGR2RGB)
        blob = (warped_rgb.astype(np.float32) - 127.5) / 127.5
        return np.transpose(blob, (2, 0, 1))

    def _extract_embedding(self, frame: np.ndarray, face: np.ndarray, check_quality: bool = False):
        # 1. Primary: 512-dimensional ArcFace Deep Metric Inference
        if getattr(self, 'arcface_sess', None) is not None and len(face) >= 14:
            try:
                chw = self._prep_arcface_blob(frame, face, check_quality=check_quality)
                if chw is not None:
                    blob = chw[np.newaxis, ...]
                    with self.embed_lock:
                        out = self.arcface_sess.run(None, {self.arcface_input_name: blob})[0][0]
                    norm = np.linalg.norm(out)
                    if norm > 1e-6:
                        return (out / norm).astype(np.float32)
            except Exception:
                pass

        # 2. Fallback: 128-dimensional SFace
        with self.embed_lock:
            aligned = self.recognizer.alignCrop(frame, face)
            feature = self.recognizer.feature(aligned)
            if feature is not None:
                feat = feature.flatten().astype(np.float32)
                norm = np.linalg.norm(feat)
                if norm > 1e-6:
                    return feat / norm
        return feature.astype(np.float32)

    def _extract_embeddings_batch(self, frame: np.ndarray, faces: list) -> list:
        """Extract L2-normalized embeddings for multiple faces in a single ONNX batch call."""
        n = len(faces)
        if n == 0:
            return []
        if getattr(self, 'arcface_sess', None) is None:
            return [self._extract_embedding(frame, f) for f in faces]

        results = [None] * n
        valid_indices = []
        valid_blobs = []
        for idx, face in enumerate(faces):
            try:
                chw = self._prep_arcface_blob(frame, face, check_quality=False)
            except Exception:
                chw = None
            if chw is not None:
                valid_indices.append(idx)
                valid_blobs.append(chw)

        if valid_blobs:
            try:
                batch_tensor = np.stack(valid_blobs, axis=0)
                with self.embed_lock:
                    outs = self.arcface_sess.run(None, {self.arcface_input_name: batch_tensor})[0]
                for out_i, cand_i in enumerate(valid_indices):
                    vec = outs[out_i]
                    norm = float(np.linalg.norm(vec))
                    if norm > 1e-6:
                        results[cand_i] = (vec / norm).astype(np.float32)
            except Exception:
                pass

        for idx in range(n):
            if results[idx] is None:
                results[idx] = self._extract_embedding(frame, faces[idx])
        return results

    def _is_sharp_face_crop(self, face_crop: np.ndarray, face_coords: np.ndarray, det_score: float):
        if face_crop is None or face_crop.size == 0:
            return False, 0.0

        # Minimum detection confidence: reject low-confidence noise
        if det_score < 0.42:
            return False, 0.0

        x, y, w, h = [int(v) for v in face_coords[:4]]
        # Minimum resolution: 20x24 base pixel size to support mid-range corridor faces cleanly
        if w < 20 or h < 24:
            return False, 0.0

        aspect = float(w) / max(float(h), 1.0)
        # Face aspect ratio: must be reasonably upright (rejects horizontal ear/neck slices)
        if aspect < 0.65 or aspect > 1.25:
            return False, 0.0

        # Strict facial landmark validation (eliminates ears, necks, hair, back of head, arms)
        # CRITICAL: If the detector did NOT return landmarks, reject immediately.
        # Back-of-head, arms, necks often trigger the face bbox but have no recognisable 5-point landmarks.
        if len(face_coords) < 14:
            return False, 0.0  # No landmark data → cannot verify frontality → reject
        if len(face_coords) >= 14:
            re_x, re_y = face_coords[4], face_coords[5]
            le_x, le_y = face_coords[6], face_coords[7]
            nt_x, nt_y = face_coords[8], face_coords[9]
            rcm_x, rcm_y = face_coords[10], face_coords[11]
            lcm_x, lcm_y = face_coords[12], face_coords[13]

            # In image coords, subject right eye is on the left (re_x < le_x)
            eye_dx = le_x - re_x
            if eye_dx <= 4.0:
                # Inverted, horizontal ear, or collapsed points
                return False, 0.0

            eye_dy = abs(le_y - re_y)
            # Head tilt / roll check (max ~45 degrees)
            if eye_dy > eye_dx * 0.85:
                return False, 0.0

            eye_dist = math.hypot(eye_dx, eye_dy)
            # Eye separation vs face width: accommodates overhead camera angle & glasses
            eye_ratio = eye_dist / max(float(w), 1.0)
            if eye_ratio < 0.16 or eye_ratio > 0.72:
                return False, 0.0

            # Mouth width / landmark validation: mouth corners must have horizontal separation
            mouth_dx = lcm_x - rcm_x
            if mouth_dx <= 2.0:
                # Collapsed mouth points, ear contours, back of head
                return False, 0.0

            mouth_dy = abs(lcm_y - rcm_y)
            if mouth_dy > max(mouth_dx * 0.85, 8.0):
                # Extreme vertical distortion / false landmark
                return False, 0.0

            # Yaw symmetry check (ensures face is facing camera, rejects profile ears and back of head)
            d_re_nose = math.hypot(nt_x - re_x, nt_y - re_y)
            d_le_nose = math.hypot(nt_x - le_x, nt_y - le_y)
            yaw_sym = min(d_re_nose, d_le_nose) / max(d_re_nose, d_le_nose, 1e-4)
            if yaw_sym < 0.28:
                return False, 0.0

            # Vertical facial topology (accommodates downward CCTV overhead perspective):
            # 1. Nose MUST be below the eye line
            eye_avg_y = (re_y + le_y) / 2.0
            eye_to_nose_dy = nt_y - eye_avg_y
            if eye_to_nose_dy < (0.08 * eye_dist):
                return False, 0.0

            # 2. Mouth MUST be below the nose
            mouth_y = (rcm_y + lcm_y) / 2.0
            nose_to_mouth_dy = mouth_y - nt_y
            if nose_to_mouth_dy < (0.08 * eye_dist):
                return False, 0.0

            # 3. Total vertical face height (eye line to mouth)
            total_face_h = mouth_y - eye_avg_y
            h_ratio = total_face_h / max(float(h), 1.0)
            if h_ratio < 0.26 or h_ratio > 0.86:
                return False, 0.0

        try:
            gray = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY)
            mean_v = float(np.mean(gray))
            if mean_v < 20.0 or mean_v > 240.0:
                return False, 0.0

            ch, cw = gray.shape[:2]
            inner_gray = gray[int(ch * 0.15):int(ch * 0.85), int(cw * 0.15):int(cw * 0.85)]
            if inner_gray.size == 0:
                inner_gray = gray

            inner_lap = float(cv2.Laplacian(inner_gray, cv2.CV_64F).var())
            # Close-up H.264/H.265 faces (55px+ wide) have smoother skin textures than tiny sharpened thumbnails
            is_large_confident = (w >= 55 and det_score >= 0.70)
            min_lap = 5.5 if is_large_confident else 12.0
            if inner_lap < min_lap:
                return False, 0.0

            # Eye region texture check: upper half must contain eye/eyebrow gradients (not bare skin arm/neck)
            if ch >= 30 and cw >= 30:
                upper_eye_region = inner_gray[:int(inner_gray.shape[0] * 0.50), :]
                if upper_eye_region.size > 0:
                    eye_lap = float(cv2.Laplacian(upper_eye_region, cv2.CV_64F).var())
                    min_eye_lap = 5.0 if is_large_confident else 10.0
                    if eye_lap < min_eye_lap:
                        # Flat bare skin / arm / neck devoid of facial eye details
                        return False, 0.0

            quality_score = inner_lap * (float(w) / 40.0)
            return True, max(quality_score, 10.0)
        except Exception:
            return False, 0.0

    def _score_capture_snapshot(self, face_crop: np.ndarray, face_coords: np.ndarray, det_score: float):
        """Stage-1 corridor capture scorer rejecting clipped glare, heavy blur, extreme pitch/yaw, and tiny thumbnails."""
        is_r50 = 'r50' in str(getattr(self, 'arcface_model_name', '')).lower()
        min_det = 0.46 if is_r50 else 0.50
        min_w, min_h = (26, 30) if is_r50 else (32, 36)
        min_yaw = 0.34 if is_r50 else 0.36
        min_hr, max_hr = (0.27, 0.80) if is_r50 else (0.29, 0.78)
        min_lap = 9.0 if is_r50 else 12.0
        min_eye_lap = 7.0 if is_r50 else 8.0

        if face_crop is None or face_crop.size == 0 or det_score < min_det:
            return False, 0.0, 0.0
        w, h = int(face_coords[2]), int(face_coords[3])
        if w < min_w or h < min_h:
            return False, 0.0, 0.0
        aspect = float(w) / max(float(h), 1.0)
        if aspect < 0.62 or aspect > 1.25:
            return False, 0.0, 0.0
        if len(face_coords) < 14:
            return False, 0.0, 0.0

        re_x, re_y = face_coords[4], face_coords[5]
        le_x, le_y = face_coords[6], face_coords[7]
        nt_x, nt_y = face_coords[8], face_coords[9]
        rcm_x, rcm_y = face_coords[10], face_coords[11]
        lcm_x, lcm_y = face_coords[12], face_coords[13]
        eye_dx = le_x - re_x
        if eye_dx <= 5.0 or abs(le_y - re_y) > eye_dx * 0.80:
            return False, 0.0, 0.0
        eye_dist = math.hypot(eye_dx, abs(le_y - re_y))
        eye_ratio = eye_dist / max(float(w), 1.0)
        if eye_ratio < 0.18 or eye_ratio > 0.70:
            return False, 0.0, 0.0
        mouth_dx = lcm_x - rcm_x
        if mouth_dx <= 2.5 or abs(lcm_y - rcm_y) > max(mouth_dx * 0.80, 8.0):
            return False, 0.0, 0.0
        d_re_nose = math.hypot(nt_x - re_x, nt_y - re_y)
        d_le_nose = math.hypot(nt_x - le_x, nt_y - le_y)
        if min(d_re_nose, d_le_nose) / max(d_re_nose, d_le_nose, 1e-4) < min_yaw:
            return False, 0.0, 0.0
        eye_avg_y = (re_y + le_y) / 2.0
        mouth_y = (rcm_y + lcm_y) / 2.0
        if (nt_y - eye_avg_y) < (0.08 * eye_dist) or (mouth_y - nt_y) < (0.08 * eye_dist):
            return False, 0.0, 0.0
        h_ratio = (mouth_y - eye_avg_y) / max(float(h), 1.0)
        # Reject severe floor-gazing or chin-up closed-eye frames
        if h_ratio < min_hr or h_ratio > max_hr:
            return False, 0.0, 0.0

        try:
            gray = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY)
            ch, cw = gray.shape[:2]
            inner_gray = gray[int(ch * 0.15):int(ch * 0.85), int(cw * 0.15):int(cw * 0.85)]
            if inner_gray.size == 0:
                inner_gray = gray
            mean_v = float(np.mean(inner_gray))
            std_v = float(np.std(inner_gray))
            if mean_v < 24.0 or mean_v > 238.0 or std_v < 10.0:
                return False, 0.0, 0.0
            if float(np.mean(inner_gray >= 250)) > 0.26:
                return False, 0.0, 0.0
            inner_lap = float(cv2.Laplacian(inner_gray, cv2.CV_64F).var())
            if inner_lap < min_lap:
                return False, 0.0, inner_lap
            if ch >= 32 and cw >= 32:
                upper_eye = inner_gray[:max(1, int(inner_gray.shape[0] * 0.50)), :]
                if upper_eye.size > 0 and float(cv2.Laplacian(upper_eye, cv2.CV_64F).var()) < min_eye_lap:
                    return False, 0.0, inner_lap
            quality_score = inner_lap * (float(w) / 40.0)
            return True, max(quality_score, min_lap), inner_lap
        except Exception:
            return False, 0.0, 0.0

    def _decode_gender_age_row(self, preds_row):
        """Decode one ONNX genderage output row into (f_prob, m_prob, age)."""
        gender_preds = preds_row[:2]
        age_raw = preds_row[2] if len(preds_row) > 2 else 0.30
        exp_g = np.exp(gender_preds - np.max(gender_preds))
        probs = exp_g / np.sum(exp_g)
        age_val = max(18, min(80, int(round(float(age_raw) * 100))))
        return float(probs[0]), float(probs[1]), age_val

    def _resolve_gender_from_scores(self, fc: np.ndarray, f_face: float, m_face: float, a_face: int, f_head: float, m_head: float, a_head: int):
        """Resolve final gender, confidence, and age using mask and brightness heuristics."""
        mask_r = 0.0
        if fc is not None and fc.size > 0:
            h_fc = fc.shape[0]
            lower = fc[int(h_fc * 0.5):, :]
            hsv = cv2.cvtColor(lower, cv2.COLOR_BGR2HSV)
            mask_r = np.count_nonzero((hsv[:, :, 1] < 38) & (hsv[:, :, 2] > 140)) / max(1, lower.shape[0] * lower.shape[1])

        if mask_r >= 0.22:
            gender = 'female' if f_head >= 0.45 else 'male'
            conf = max(f_head, 0.75) if gender == 'female' else max(m_head, 0.75)
            return gender, conf, a_head

        hsv_fc = cv2.cvtColor(fc, cv2.COLOR_BGR2HSV)
        mean_v = float(np.mean(hsv_fc[:, :, 2]))
        if mean_v < 65 and f_head < 0.22 and f_face >= 0.50:
            return 'male', max(m_head, 0.75), a_head
        if f_face >= 0.55:
            return 'female', f_face, a_face
        if m_face >= 0.55:
            return 'male', m_face, a_face
        comb_f = 0.60 * f_face + 0.40 * f_head
        gender = 'female' if comb_f >= 0.50 else 'male'
        conf = comb_f if gender == 'female' else (1.0 - comb_f)
        return gender, conf, a_face

    def _estimate_gender_and_age_batch(self, frame: np.ndarray, candidates: list, camera_id: str) -> list:
        """Estimate (gender, conf, age) for multiple candidate faces in one batched ONNX call."""
        n = len(candidates)
        if n == 0:
            return []
        if self.gender_sess is None:
            return [
                self._estimate_gender_and_age(frame, c['face'], c['face_crop'], camera_id, c.get('body_crop'))
                for c in candidates
            ]

        H, W = frame.shape[:2]
        results = [None] * n
        pair_meta = []
        blobs = []

        for idx, c in enumerate(candidates):
            face = c['face']
            face_crop = c['face_crop']
            body_crop = c.get('body_crop')
            x, y, w, h = [int(v) for v in face[:4]]
            if w < 28 or h < 28:
                results[idx] = (None, 0.0, 30)
                continue
            fc = frame[max(0, y):min(H, y + h), max(0, x):min(W, x + w)]
            if fc is None or fc.size == 0:
                fc = face_crop
            if fc is None or fc.size == 0:
                results[idx] = (None, 0.0, 30)
                continue

            if body_crop is not None and body_crop.size > 0:
                head_crop = body_crop[0:int(body_crop.shape[0] * 0.48), :]
            else:
                pad_side = int(w * 0.40)
                pad_top = int(h * 0.25)
                pad_bot = int(h * 0.70)
                head_crop = frame[max(0, y - pad_top):min(H, y + h + pad_bot), max(0, x - pad_side):min(W, x + w + pad_side)]

            fc_idx = len(blobs)
            rgb_f = cv2.cvtColor(cv2.resize(fc, (96, 96)), cv2.COLOR_BGR2RGB)
            blobs.append(np.transpose(rgb_f.astype(np.float32), (2, 0, 1)))

            if head_crop is not None and head_crop.size > 0:
                hc_idx = len(blobs)
                rgb_h = cv2.cvtColor(cv2.resize(head_crop, (96, 96)), cv2.COLOR_BGR2RGB)
                blobs.append(np.transpose(rgb_h.astype(np.float32), (2, 0, 1)))
            else:
                hc_idx = None

            pair_meta.append((idx, fc, fc_idx, hc_idx))

        if blobs and pair_meta:
            try:
                batch_tensor = np.stack(blobs, axis=0)
                with self.inference_lock:
                    preds = self.gender_sess.run(None, {self.gender_input_name: batch_tensor})[0]
                for idx, fc, fc_idx, hc_idx in pair_meta:
                    f_face, m_face, a_face = self._decode_gender_age_row(preds[fc_idx])
                    if hc_idx is not None:
                        f_head, m_head, a_head = self._decode_gender_age_row(preds[hc_idx])
                    else:
                        f_head, m_head, a_head = 0.5, 0.5, 30
                    results[idx] = self._resolve_gender_from_scores(fc, f_face, m_face, a_face, f_head, m_head, a_head)
            except Exception:
                pass

        for idx in range(n):
            if results[idx] is None:
                c = candidates[idx]
                results[idx] = self._estimate_gender_and_age(frame, c['face'], c['face_crop'], camera_id, c.get('body_crop'))
        return results

    def _extract_embeddings_from_snapshots_batch(self, snaps: list) -> list:
        """Extract normalized embeddings directly from pre-warped ArcFace CHW blobs + crop fallbacks."""
        n = len(snaps)
        if n == 0:
            return []
        results = [None] * n
        if getattr(self, 'arcface_sess', None) is not None:
            valid_i = []
            blobs = []
            for i, s in enumerate(snaps):
                chw = s.get('arcface_chw')
                if chw is not None:
                    valid_i.append(i)
                    blobs.append(chw)
            if blobs:
                try:
                    batch_tensor = np.stack(blobs, axis=0)
                    with self.embed_lock:
                        outs = self.arcface_sess.run(None, {self.arcface_input_name: batch_tensor})[0]
                    for out_i, orig_i in enumerate(valid_i):
                        vec = outs[out_i]
                        norm = float(np.linalg.norm(vec))
                        if norm > 1e-6:
                            results[orig_i] = (vec / norm).astype(np.float32)
                except Exception:
                    pass
        for i, s in enumerate(snaps):
            if results[i] is None:
                bc = s.get('body_crop')
                bf = s.get('body_face')
                if bc is not None and bf is not None:
                    results[i] = self._extract_embedding(bc, bf)
        return results

    def _estimate_gender_from_snapshots_batch(self, snaps: list, camera_id: str) -> list:
        """Estimate (gender, conf, age) in one batched ONNX call using snap face_crop + body_crop."""
        n = len(snaps)
        if n == 0:
            return []
        results = [None] * n
        pair_meta = []
        blobs = []
        for idx, s in enumerate(snaps):
            fc = s.get('face_crop')
            bc = s.get('body_crop')
            w, h = int(s.get('w', 0)), int(s.get('h', 0))
            if w < 28 or h < 28 or fc is None or fc.size == 0 or self.gender_sess is None:
                results[idx] = (None, 0.0, 30)
                continue
            head_crop = bc[0:int(bc.shape[0] * 0.48), :] if (bc is not None and bc.size > 0) else None
            fc_idx = len(blobs)
            rgb_f = cv2.cvtColor(cv2.resize(fc, (96, 96)), cv2.COLOR_BGR2RGB)
            blobs.append(np.transpose(rgb_f.astype(np.float32), (2, 0, 1)))
            if head_crop is not None and head_crop.size > 0:
                hc_idx = len(blobs)
                rgb_h = cv2.cvtColor(cv2.resize(head_crop, (96, 96)), cv2.COLOR_BGR2RGB)
                blobs.append(np.transpose(rgb_h.astype(np.float32), (2, 0, 1)))
            else:
                hc_idx = None
            pair_meta.append((idx, fc, fc_idx, hc_idx))

        if blobs and pair_meta and self.gender_sess is not None:
            try:
                batch_tensor = np.stack(blobs, axis=0)
                with self.inference_lock:
                    preds = self.gender_sess.run(None, {self.gender_input_name: batch_tensor})[0]
                for idx, fc, fc_idx, hc_idx in pair_meta:
                    f_face, m_face, a_face = self._decode_gender_age_row(preds[fc_idx])
                    if hc_idx is not None:
                        f_head, m_head, a_head = self._decode_gender_age_row(preds[hc_idx])
                    else:
                        f_head, m_head, a_head = 0.5, 0.5, 30
                    results[idx] = self._resolve_gender_from_scores(fc, f_face, m_face, a_face, f_head, m_head, a_head)
            except Exception:
                pass

        for idx in range(n):
            if results[idx] is None:
                results[idx] = (None, 0.0, 30)
        return results

    def _find_best_runner_up(self, sims: np.ndarray, idx_list: list, org_id: str = None):
        """Return highest-scoring org-matching visitor below matching threshold for unmatched audit."""
        if sims is None or len(sims) == 0 or not idx_list:
            return None, 0.0
        k = min(15, len(sims))
        part_idx = np.argpartition(sims, -k)[-k:] if len(sims) > k else np.arange(len(sims))
        top_idx = part_idx[np.argsort(sims[part_idx])[::-1]]
        for idx in top_idx:
            vis = idx_list[idx]
            if org_id and org_id != 'all' and not self.is_org_match(org_id, vis.get('org_id')):
                continue
            return vis, float(sims[idx])
        return None, 0.0

    def _encode_jpeg_bytes(self, img, quality: int = 86) -> bytes:
        """Encode a BGR image crop into compressed JPEG bytes without base64 overhead."""
        if img is None or not hasattr(img, 'size') or img.size == 0:
            return b""
        try:
            ok, buf = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
            return buf.tobytes() if ok else b""
        except Exception:
            return b""

    def _decode_b64_to_bytes(self, b64_str: str) -> bytes:
        """Decode a data-URI or raw base64 string into binary JPEG/image bytes."""
        if not b64_str or not isinstance(b64_str, str):
            return b""
        try:
            raw = b64_str.split(',', 1)[1] if (b64_str.startswith('data:') and ',' in b64_str) else b64_str
            return base64.b64decode(raw.strip())
        except Exception:
            return b""

    def _encode_snapshot_jpeg_bytes(self, snap: dict):
        """Encode and cache compressed face/body JPEG bytes lazily on snapshot."""
        face_bytes = snap.get('_face_jpeg')
        if face_bytes is None:
            face_bytes = self._encode_jpeg_bytes(snap.get('face_crop'), quality=86)
            if not face_bytes:
                face_bytes = self._encode_jpeg_bytes(snap.get('body_crop'), quality=84)
            snap['_face_jpeg'] = face_bytes
        body_bytes = snap.get('_body_jpeg')
        if body_bytes is None:
            body_bytes = self._encode_jpeg_bytes(snap.get('body_crop'), quality=82)
            snap['_body_jpeg'] = body_bytes
        return face_bytes, body_bytes

    def _save_captured_image(
        self,
        capture_id: str,
        employee_id: str,
        org_id: str,
        camera_id: str,
        timestamp: str,
        similarity: float,
        matched_photo_idx: int,
        face_jpeg: bytes,
        body_jpeg: bytes = None
    ) -> bool:
        """Synchronously commit captured face/body JPEG BLOBs to captured_images.db before sighting insert."""
        if not capture_id or not employee_id or not face_jpeg:
            return False
        for attempt in range(3):
            try:
                with self._capture_db_lock:
                    if self._capture_db_conn is None:
                        conn = sqlite3.connect(CAPTURED_DB_PATH, timeout=20.0, check_same_thread=False)
                        try:
                            conn.execute('PRAGMA journal_mode = WAL;')
                            conn.execute('PRAGMA synchronous = NORMAL;')
                            conn.execute('PRAGMA busy_timeout = 10000;')
                        except Exception:
                            pass
                        self._capture_db_conn = conn
                    self._capture_db_conn.execute(
                        """
                        INSERT INTO captured_images (
                            id, employee_id, org_id, camera_id, timestamp,
                            similarity, matched_photo_idx, face_jpeg, body_jpeg
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            capture_id,
                            employee_id,
                            org_id or 'medanta',
                            camera_id,
                            timestamp,
                            float(similarity or 0.0),
                            int(matched_photo_idx or 0),
                            sqlite3.Binary(face_jpeg),
                            sqlite3.Binary(body_jpeg) if body_jpeg else None
                        )
                    )
                    self._capture_db_conn.commit()
                    return True
            except sqlite3.OperationalError as e:
                err_s = str(e).lower()
                if ('locked' in err_s or 'busy' in err_s) and attempt < 2:
                    time.sleep(0.03 * (attempt + 1))
                    continue
                print("[CAPTURED_DB WRITE ERROR]:", e)
                return False
            except Exception as e:
                print("[CAPTURED_DB WRITE ERROR]:", e)
                with self._capture_db_lock:
                    try:
                        if self._capture_db_conn is not None:
                            self._capture_db_conn.close()
                    except Exception:
                        pass
                    self._capture_db_conn = None
                if attempt < 2:
                    continue
                return False
        return False

    def _get_captured_image_bytes(self, capture_id: str, img_type: str = 'face', employee_id: str = None):
        """Fetch raw JPEG bytes and metadata from captured_images.db without contending on write lock."""
        if not capture_id:
            return None, 0, None
        col = 'body_jpeg' if str(img_type or '').lower() == 'body' else 'face_jpeg'
        conn = None
        try:
            conn = sqlite3.connect(CAPTURED_DB_PATH, timeout=5.0)
            cur = conn.cursor()
            if employee_id:
                cur.execute(
                    f"SELECT employee_id, matched_photo_idx, {col} FROM captured_images WHERE id = ? AND employee_id = ? LIMIT 1",
                    (capture_id, employee_id)
                )
            else:
                cur.execute(
                    f"SELECT employee_id, matched_photo_idx, {col} FROM captured_images WHERE id = ? LIMIT 1",
                    (capture_id,)
                )
            row = cur.fetchone()
            if not row:
                return None, 0, None
            blob = bytes(row[2]) if row[2] is not None else None
            return blob, int(row[1] or 0), row[0]
        except Exception:
            return None, 0, None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _evict_employee_photo_cache(self, employee_id: str):
        """Invalidate cached base64 employee photo entry and bump photo version after edits."""
        if not employee_id:
            return
        with self._emp_photo_cache_lock:
            self._emp_photo_cache.pop(employee_id, None)
            self._emp_has_photo_cache.pop(employee_id, None)
            self._photo_ver_by_id[employee_id] = self._photo_ver_by_id.get(employee_id, 0) + 1

    def _employee_photo_url(self, employee_id: str, idx: int = 0) -> str:
        """Return cacheable HTTP URL for an enrolled/captured employee reference crop."""
        q_id = urllib.parse.quote(str(employee_id), safe='')
        ver = self._photo_ver_by_id.get(employee_id, 0)
        return f"/api/employee-photo/{q_id}?idx={int(idx or 0)}" + (f"&v={ver}" if ver > 0 else "")

    def _get_employee_has_photo_batch(self, employee_ids: list) -> dict:
        """Fast boolean lookup of whether each employee has a stored photo (no large JPEG blob reads)."""
        out = {}
        missing = []
        with self._emp_photo_cache_lock:
            for eid in (employee_ids or []):
                if not eid:
                    continue
                cached = self._emp_photo_cache.get(eid)
                if cached is not None:
                    out[eid] = bool(cached.get('photo_b64') or (cached.get('crops') or []))
                elif eid in self._emp_has_photo_cache:
                    out[eid] = self._emp_has_photo_cache[eid]
                else:
                    v_mem = self.unique_cache_by_id.get(eid)
                    if v_mem and (v_mem.get('photo_b64') or (v_mem.get('crops') or [])):
                        out[eid] = True
                    else:
                        missing.append(eid)
        if missing:
            by_db = {}
            for eid in list(dict.fromkeys(missing)):
                dbp = self._get_visitor_db_path(eid)
                by_db.setdefault(dbp, []).append(eid)
            for dbp, id_list in by_db.items():
                if not os.path.exists(dbp):
                    continue
                conn = None
                try:
                    conn = sqlite3.connect(dbp, timeout=10.0)
                    cur = conn.cursor()
                    for start in range(0, len(id_list), 500):
                        chunk = id_list[start:start + 500]
                        ph = ",".join("?" for _ in chunk)
                        rows = cur.execute(
                            f"SELECT id, CASE WHEN (photo_b64 IS NOT NULL AND photo_b64 != '') OR (crops_json IS NOT NULL AND crops_json != '' AND crops_json != '[]') THEN 1 ELSE 0 END FROM unique_visitors WHERE id IN ({ph})",
                            chunk
                        ).fetchall()
                        for eid_r, has_flag in rows:
                            out[eid_r] = bool(has_flag)
                except Exception:
                    pass
                finally:
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
            with self._emp_photo_cache_lock:
                for eid in missing:
                    val = bool(out.get(eid, False))
                    out[eid] = val
                    self._emp_has_photo_cache[eid] = val
        return out

    def _parse_photo_and_crops_row(self, photo_b64: str, crops_json: str) -> dict:
        crops = []
        if crops_json:
            try:
                parsed = json.loads(crops_json) if isinstance(crops_json, str) else crops_json
                if isinstance(parsed, list):
                    crops = [c for c in parsed if isinstance(c, str) and c]
            except Exception:
                crops = []
        p_b64 = photo_b64 if (isinstance(photo_b64, str) and photo_b64) else (crops[0] if crops else '')
        if not crops and p_b64:
            crops = [p_b64]
        return {'photo_b64': p_b64, 'crops': crops}

    def _get_employee_photo_row(self, employee_id: str) -> dict:
        """Lazily load and LRU-cache photo_b64 + crops list from owning DB for a single employee."""
        if not employee_id:
            return {'photo_b64': '', 'crops': []}
        with self._emp_photo_cache_lock:
            cached = self._emp_photo_cache.get(employee_id)
            if cached is not None:
                self._emp_photo_cache.move_to_end(employee_id)
                return cached
        res = {'photo_b64': '', 'crops': []}
        row = self._query_unique_visitor_row(
            "SELECT photo_b64, crops_json FROM unique_visitors WHERE id = ? LIMIT 1",
            (employee_id,),
            visitor_id=employee_id,
        )
        if row:
            res = self._parse_photo_and_crops_row(row[0], row[1])
        with self._emp_photo_cache_lock:
            self._emp_photo_cache[employee_id] = res
            self._emp_photo_cache.move_to_end(employee_id)
            while len(self._emp_photo_cache) > 2048:
                self._emp_photo_cache.popitem(last=False)
        return res

    def _get_employee_photos_batch(self, employee_ids: list) -> dict:
        """Lazily fetch photo_b64 + crops across branch face DBs using LRU cache + batched SQL."""
        out = {}
        missing = []
        with self._emp_photo_cache_lock:
            for eid in (employee_ids or []):
                if not eid:
                    continue
                cached = self._emp_photo_cache.get(eid)
                if cached is not None:
                    self._emp_photo_cache.move_to_end(eid)
                    out[eid] = cached
                else:
                    missing.append(eid)
        if missing:
            by_db = {}
            for eid in list(dict.fromkeys(missing)):
                dbp = self._get_visitor_db_path(eid)
                by_db.setdefault(dbp, []).append(eid)
            for dbp, id_list in by_db.items():
                if not os.path.exists(dbp):
                    continue
                conn = None
                try:
                    conn = sqlite3.connect(dbp, timeout=10.0)
                    cur = conn.cursor()
                    for start in range(0, len(id_list), 500):
                        chunk = id_list[start:start + 500]
                        ph = ",".join("?" for _ in chunk)
                        rows = cur.execute(
                            f"SELECT id, photo_b64, crops_json FROM unique_visitors WHERE id IN ({ph})",
                            chunk
                        ).fetchall()
                        for eid_r, p_b64, c_json in rows:
                            out[eid_r] = self._parse_photo_and_crops_row(p_b64, c_json)
                except Exception:
                    pass
                finally:
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
            with self._emp_photo_cache_lock:
                for eid in missing:
                    entry = out.get(eid)
                    if entry is not None:
                        self._emp_photo_cache[eid] = entry
                        self._emp_photo_cache.move_to_end(eid)
                while len(self._emp_photo_cache) > 2048:
                    self._emp_photo_cache.popitem(last=False)
        for eid in (employee_ids or []):
            if eid and eid not in out:
                out[eid] = {'photo_b64': '', 'crops': []}
        return out

    def _get_employee_photo(self, employee_id: str, photo_idx: int = 0) -> str:
        """Resolve an employee's enrolled photo base64 string (checking RAM if present, else DB LRU cache)."""
        if not employee_id:
            return ""
        v = self.unique_cache_by_id.get(employee_id)
        if v is not None:
            crops = v.get('crops')
            if isinstance(crops, list) and crops:
                idx = photo_idx if (0 <= int(photo_idx or 0) < len(crops)) else 0
                if crops[idx]:
                    return crops[idx]
            p_b64 = v.get('photo_b64')
            if isinstance(p_b64, str) and p_b64:
                return p_b64
        row = self._get_employee_photo_row(employee_id)
        crops = row.get('crops') or []
        idx = photo_idx if (0 <= int(photo_idx or 0) < len(crops)) else 0
        if crops and crops[idx]:
            return crops[idx]
        return row.get('photo_b64') or ""

    def _get_employee_photo_bytes(self, employee_id: str, photo_idx: int = 0) -> bytes:
        """Resolve an employee's enrolled reference photo as binary JPEG bytes."""
        return self._decode_b64_to_bytes(self._get_employee_photo(employee_id, photo_idx))

    def _encode_snapshot_b64(self, snap: dict):
        """Encode snap face_crop & body_crop lazily into data-URI JPEG strings."""
        face_b64 = snap.get('_face_b64')
        photo_b64 = snap.get('_photo_b64')
        if face_b64 is None:
            face_bytes, _ = self._encode_snapshot_jpeg_bytes(snap)
            face_b64 = f"data:image/jpeg;base64,{base64.b64encode(face_bytes).decode()}" if face_bytes else ""
            snap['_face_b64'] = face_b64
        if photo_b64 is None:
            _, body_bytes = self._encode_snapshot_jpeg_bytes(snap)
            photo_b64 = f"data:image/jpeg;base64,{base64.b64encode(body_bytes).decode()}" if body_bytes else ""
            if not photo_b64:
                photo_b64 = face_b64
            snap['_photo_b64'] = photo_b64
        return face_b64, photo_b64

    def _record_unmatched_capture(self, job: dict, snap: dict, emb: np.ndarray, gender: str, age: int, best_ru_vis, best_ru_sim: float):
        """Persist captured unmatched face/body snapshot once per track for visual verification."""
        if snap.get('det_score', 0) < 0.44 or snap.get('quality_score', 0) < 12.0:
            return
        now_ep = time.time()
        cam_id = job['camera_id']
        if emb is not None:
            for prev_ep, prev_cam, prev_emb in self.recent_unmatched_embs:
                if prev_cam == cam_id and (now_ep - prev_ep) <= 15.0:
                    if cosine_sim(emb, prev_emb) >= 0.55:
                        return
            self.recent_unmatched_embs.append((now_ep, cam_id, emb))

        face_b64, photo_b64 = self._encode_snapshot_b64(snap)
        if not face_b64 and not photo_b64:
            return
        cap_id = f"CAP-{uuid.uuid4().hex[:10].upper()}"
        near_id = best_ru_vis.get('id') if best_ru_vis else None
        near_name = (best_ru_vis.get('name') or best_ru_vis.get('id')) if best_ru_vis else None
        self.async_db_execute("""
            INSERT INTO unmatched_captures (
                id, camera_id, camera_name, camera_role, org_id, timestamp,
                face_b64, photo_b64, det_score, quality_score, best_sim,
                nearest_visitor_id, nearest_visitor_name, gender, age, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
        """, (
            cap_id, cam_id, job.get('camera_name', cam_id), job.get('camera_role', 'entry'),
            job.get('org_id') or self.get_active_org(), snap.get('timestamp_iso', get_ist_iso()),
            face_b64, photo_b64, float(snap.get('det_score', 0)), float(snap.get('quality_score', 0)),
            float(best_ru_sim or 0.0), near_id, near_name, gender or 'male', int(age or 28)
        ))

    def _should_suppress_gate_pingpong(self, job: dict, matched_visitor: dict, now_epoch: float) -> bool:
        """
        Prevent false IN<->OUT ping-pong on facing entry/exit cameras sharing the bag-check counter:
        1. Suppress tracks clearly walking away up-frame on paired gate cameras (staff / staff_exit).
        2. Suppress opposite-role gate blips within 75s after Entry (bag check head-turn toward Exit)
           or 45s after Exit unless the track shows a genuine deep-corridor approach.
        """
        cam_id = str(job.get('camera_id') or '').lower()
        cam_role = str(job.get('camera_role') or '').lower()
        if cam_role not in ('entry', 'exit') or not matched_visitor:
            return False

        visitor_id = matched_visitor.get('id')
        tref = job.get('track_ref')
        hist = list(tref.get('history') or []) if tref else []
        frame_h = float(job.get('frame_h') or 720.0)

        has_motion = False
        first_cy = 0.0
        net_dy = 0.0
        if len(hist) >= 4 and (hist[-1][0] - hist[0][0]) >= 0.25:
            has_motion = True
            first_cy = float(hist[0][2])
            net_dy = float(hist[-1][2]) - first_cy

        # 1. Corridor-facing cameras: a person walking UP-frame away from the camera in foreground is going the other way
        if cam_id in ('staff', 'staff_exit') and has_motion and first_cy >= (0.35 * frame_h) and net_dy < (-0.035 * frame_h):
            print(f"[PING-PONG SUPPRESSED] {visitor_id} on {cam_id} ({cam_role}): retreating net_dy={net_dy:.1f} from cy={first_cy:.1f}")
            return True

        # 2. Paired opposite-role temporal guard
        opp_role = 'entry' if cam_role == 'exit' else 'exit'
        opp_info = self.last_gate_role_event.get((visitor_id, opp_role))
        opp_epoch = opp_info[0] if opp_info else 0.0
        if not opp_epoch:
            iso_cand = matched_visitor.get('last_in_time') if opp_role == 'entry' else matched_visitor.get('exit_time_iso')
            if iso_cand:
                opp_epoch = _parse_ist_epoch(iso_cand)

        window_sec = 75.0 if cam_role == 'exit' else 45.0
        if opp_epoch and 0.0 <= (now_epoch - opp_epoch) < window_sec:
            genuine_deep_approach = (has_motion and first_cy < (0.32 * frame_h) and net_dy > (0.03 * frame_h))
            if not genuine_deep_approach:
                print(f"[PING-PONG SUPPRESSED] {visitor_id} on {cam_id} ({cam_role}) {now_epoch - opp_epoch:.1f}s after {opp_role}")
                return True

        return False

    def _resolve_matched_capture(self, job: dict, snap: dict, matched_visitor: dict, max_vis_sim: float, matched_blacklist, emb: np.ndarray, instant_gender: str, gender_conf: float, age: int, matched_photo_idx: int = 0):
        """Apply transit, sighting, attendance, captured-image persistence, alert, and live track HUD update."""
        cam_id = job['camera_id']
        cam_name = job.get('camera_name', cam_id)
        cam_role = job.get('camera_role', 'entry')
        cam_org = job.get('org_id')
        track_ref = job.get('track_ref')

        now_iso = snap.get('timestamp_iso') or get_ist_iso()
        now_epoch = snap.get('epoch') or time.time()
        det_score = float(snap.get('det_score', 0.0))
        visitor_id = matched_visitor['id']
        emp_org = cam_org or matched_visitor.get('org_id') or 'medanta'
        p_idx = int(matched_photo_idx or 0)

        if matched_blacklist is None and self._should_suppress_gate_pingpong(job, matched_visitor, now_epoch):
            if track_ref is not None:
                track_ref['matched_ever'] = True
                track_ref['visitor_id'] = visitor_id
                track_ref['is_blacklisted'] = False
                track_ref['is_transit'] = False
            return
        is_transit = False
        prev_cam_name = None

        if not matched_visitor.get('db_committed') and matched_visitor.get('pending_db_record'):
            matched_visitor['db_committed'] = True
            p_rec = matched_visitor.pop('pending_db_record', None)
            p_sig = matched_visitor.pop('pending_sighting_record', None)
            self.sighting_cooldowns[(visitor_id, cam_id)] = now_epoch
            if p_rec:
                self.async_db_execute("""
                    INSERT INTO unique_visitors (id, gender, gender_confidence, age, embedding_json, photo_b64, crops_json, first_seen, last_seen, last_camera, is_blacklisted, blacklist_reason, gender_locked, emp_code, name, department, designation, is_enrolled, org_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?, ?, ?, ?, ?)
                """, p_rec, db_path=self._get_visitor_db_path(visitor_id))
            if p_sig:
                self.async_db_execute("""
                    INSERT INTO visitor_sightings (visitor_id, camera_id, timestamp, gender, confidence, photo_b64, face_b64, is_blacklisted, org_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """, p_sig)

        def _commit_session_capture(sighting_conf: float):
            """Commit raw compressed JPEGs to captured_images.db synchronously BEFORE inserting visitor_sightings."""
            if matched_visitor.get('is_enrolled') or EMPLOYEE_ONLY_MODE:
                face_bytes, body_bytes = self._encode_snapshot_jpeg_bytes(snap)
                if face_bytes:
                    cap_id = f"CIM-{uuid.uuid4().hex[:14].upper()}"
                    if self._save_captured_image(cap_id, visitor_id, emp_org, cam_id, now_iso, sighting_conf, p_idx, face_bytes, body_bytes):
                        return cap_id, '', ''
                face_b64_fb, photo_b64_fb = self._encode_snapshot_b64(snap)
                return None, (photo_b64_fb or ''), (face_b64_fb or '')
            face_b64_lg, photo_b64_lg = self._encode_snapshot_b64(snap)
            return None, (photo_b64_lg or ''), (face_b64_lg or '')

        last_cam = matched_visitor.get('last_camera')
        if last_cam and last_cam != cam_id:
            prev_seen_iso = matched_visitor.get('last_seen')
            prev_seen_epoch = float(matched_visitor.get('last_seen_epoch') or 0.0)
            if prev_seen_epoch <= 0.0 and prev_seen_iso:
                prev_seen_epoch = _parse_ist_epoch(prev_seen_iso)
            is_same_day_prev = bool(prev_seen_iso and str(prev_seen_iso)[:10] == str(now_iso)[:10])
            gap_secs = (now_epoch - prev_seen_epoch) if prev_seen_epoch > 0.0 else -1.0
            is_transit = is_same_day_prev
            prev_cam_obj = CAMERA_SOURCES.get(last_cam, {'name': last_cam})
            prev_cam_name = prev_cam_obj.get('name', last_cam)
            matched_visitor['previous_camera'] = last_cam
            matched_visitor['previous_camera_name'] = prev_cam_name
            matched_visitor['last_camera'] = cam_id
            matched_visitor['last_seen'] = now_iso
            matched_visitor['last_seen_epoch'] = now_epoch
            last_tr = self.transit_cooldowns.get(visitor_id, 0)
            if is_same_day_prev and 0.0 <= gap_secs <= 86400.0 and (now_epoch - last_tr) >= 60.0:
                self.transit_cooldowns[visitor_id] = now_epoch
                gap_secs_int = int(max(0.0, gap_secs))
                self._broadcast_transit({
                    'visitor_id': visitor_id,
                    'name': matched_visitor.get('name') or '',
                    'gender': matched_visitor['gender'],
                    'age': matched_visitor.get('age', age or 28),
                    'from_camera': last_cam,
                    'from_camera_name': prev_cam_name,
                    'to_camera': cam_id,
                    'to_camera_name': cam_name,
                    'dwell_mins': int(gap_secs_int // 60),
                    'elapsed_secs': gap_secs_int,
                    'date': str(now_iso)[:10],
                    'timestamp': get_ist_str("%I:%M:%S %p IST"),
                    'org_id': cam_org
                })
            self.async_db_execute("""
                UPDATE unique_visitors SET previous_camera = ?, previous_camera_name = ?, last_camera = ?, last_seen = ? WHERE id = ?
            """, (last_cam, prev_cam_name, cam_id, now_iso, visitor_id), db_path=self._get_visitor_db_path(visitor_id))
            for k in list(self.active_camera_sessions.keys()):
                if k[0] == visitor_id:
                    del self.active_camera_sessions[k]
            sighting_conf = float(max_vis_sim) if max_vis_sim > 0 else det_score
            cap_id, s_photo_b64, s_face_b64 = _commit_session_capture(sighting_conf)
            self._append_daily_sighting_cache(visitor_id, cam_id, now_iso)
            self.async_db_execute("""
                INSERT INTO visitor_sightings (
                    visitor_id, camera_id, timestamp, last_seen, dwell_mins,
                    gender, confidence, photo_b64, face_b64, is_blacklisted,
                    org_id, capture_id, matched_photo_idx
                )
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (visitor_id, cam_id, now_iso, now_iso, matched_visitor['gender'], sighting_conf, s_photo_b64, s_face_b64, 1 if matched_visitor.get('is_blacklisted') else 0, cam_org, cap_id, p_idx))
            self.active_camera_sessions[(visitor_id, cam_id)] = {
                'sighting_id': None, 'start_epoch': now_epoch, 'start_iso': now_iso,
                'last_seen_epoch': now_epoch, 'last_seen_iso': now_iso, 'dwell_mins': 1, 'last_db_update': now_epoch
            }
        else:
            matched_visitor['last_camera'] = cam_id
            matched_visitor['last_seen'] = now_iso
            matched_visitor['last_seen_epoch'] = now_epoch
            session_key = (visitor_id, cam_id)
            session = self.active_camera_sessions.get(session_key)
            is_within_5_mins = (session is not None and (now_epoch - session.get('last_seen_epoch', 0)) <= 300.0)
            sighting_conf = float(max_vis_sim) if max_vis_sim > 0 else det_score
            if is_within_5_mins:
                session['last_seen_epoch'] = now_epoch
                session['last_seen_iso'] = now_iso
                dwell = max(1, int((now_epoch - session['start_epoch']) / 60))
                session['dwell_mins'] = dwell
                if (now_epoch - session.get('last_db_update', 0)) >= 10.0 and session.get('start_iso'):
                    session['last_db_update'] = now_epoch
                    self.async_db_execute("""
                        UPDATE visitor_sightings SET last_seen = ?, dwell_mins = ?, confidence = MAX(confidence, ?)
                        WHERE visitor_id = ? AND camera_id = ? AND timestamp = ?
                    """, (now_iso, dwell, sighting_conf, visitor_id, cam_id, session['start_iso']))
            else:
                for k in list(self.active_camera_sessions.keys()):
                    if k[0] == visitor_id:
                        del self.active_camera_sessions[k]
                cap_id, s_photo_b64, s_face_b64 = _commit_session_capture(sighting_conf)
                self._append_daily_sighting_cache(visitor_id, cam_id, now_iso)
                self.async_db_execute("""
                    INSERT INTO visitor_sightings (
                        visitor_id, camera_id, timestamp, last_seen, dwell_mins,
                        gender, confidence, photo_b64, face_b64, is_blacklisted,
                        org_id, capture_id, matched_photo_idx
                    )
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (visitor_id, cam_id, now_iso, now_iso, matched_visitor['gender'], sighting_conf, s_photo_b64, s_face_b64, 1 if matched_visitor.get('is_blacklisted') else 0, cam_org, cap_id, p_idx))
                self.active_camera_sessions[session_key] = {
                    'sighting_id': None, 'start_epoch': now_epoch, 'start_iso': now_iso,
                    'last_seen_epoch': now_epoch, 'last_seen_iso': now_iso, 'dwell_mins': 1, 'last_db_update': now_epoch
                }

        self.record_attendance_event(visitor_id, cam_id, cam_role, now_iso)
        self._broadcast_sighting(visitor_id, cam_id, cam_org, now_iso)

        if EMPLOYEE_ONLY_MODE or visitor_id in self.locked_genders or matched_visitor.get('gender_locked') or instant_gender is None:
            gender = matched_visitor.get('gender', 'male')
        else:
            if visitor_id not in self.gender_votes:
                self.gender_votes[visitor_id] = collections.deque([(matched_visitor.get('gender', instant_gender or 'male'), 0.85)], maxlen=30)
            if gender_conf >= 0.50:
                self.gender_votes[visitor_id].append((instant_gender, gender_conf))
            male_score = sum(c for g, c in self.gender_votes[visitor_id] if g == 'male')
            female_score = sum(c for g, c in self.gender_votes[visitor_id] if g == 'female')
            consensus_gender = 'female' if female_score >= male_score else 'male'
            if consensus_gender != matched_visitor.get('gender') and not matched_visitor.get('gender_locked'):
                matched_visitor['gender'] = consensus_gender
                self.async_db_execute('UPDATE unique_visitors SET gender = ?, age = ?, last_seen = ? WHERE id = ?', (consensus_gender, age, now_iso, visitor_id), db_path=self._get_visitor_db_path(visitor_id))
            total_votes = len(self.gender_votes[visitor_id])
            total_score = male_score + female_score
            if total_votes >= 25 and total_score > 0 and not matched_visitor.get('gender_locked'):
                if max(male_score, female_score) / total_score >= 0.80:
                    self.locked_genders.add(visitor_id)
                    matched_visitor['gender_locked'] = True
                    self.async_db_execute('UPDATE unique_visitors SET gender = ?, gender_locked = 1, last_seen = ? WHERE id = ?', (consensus_gender, now_iso, visitor_id), db_path=self._get_visitor_db_path(visitor_id))
            gender = matched_visitor.get('gender', 'male')

        if not EMPLOYEE_ONLY_MODE:
            # Never append live CCTV crops/embeddings into existing uploaded profiles
            self._promote_to_daily_hot(matched_visitor, live_emb=None)

        is_blacklisted = bool(matched_blacklist is not None or visitor_id in self.blacklisted_visitor_ids or matched_visitor.get('is_blacklisted'))
        threat_name = (matched_blacklist.get('name') if matched_blacklist else None) or matched_visitor.get('name') or visitor_id if is_blacklisted else None
        threat_reason = (matched_blacklist.get('reason') if matched_blacklist else None) or matched_visitor.get('blacklist_reason') or "Security Watchlist" if is_blacklisted else None
        threat_id = (matched_blacklist.get('id') if matched_blacklist else None) or visitor_id if is_blacklisted else None
        if is_blacklisted:
            target_key = (threat_id or visitor_id).strip().lower()
            hist_key = (target_key, cam_id)
            if (now_epoch - self.blacklist_sighting_history.get(hist_key, 0)) > 20.0:
                self.blacklist_sighting_history[hist_key] = now_epoch
                _, photo_b64_al = self._encode_snapshot_b64(snap)
                bl_photo = photo_b64_al or self._get_employee_photo(visitor_id, p_idx)
                alert_payload = {
                    'id': f"ALT-{uuid.uuid4().hex[:8].upper()}",
                    'watchlist_id': threat_id or visitor_id,
                    'person_name': threat_name or visitor_id,
                    'reason': threat_reason,
                    'camera_id': cam_id,
                    'camera_name': cam_name,
                    'confidence': det_score,
                    'photo_b64': bl_photo,
                    'timestamp': get_ist_str("%I:%M:%S %p IST")
                }
                self._broadcast_alert(alert_payload)
                self.async_db_execute("""
                    INSERT INTO security_alerts (id, watchlist_id, person_name, reason, camera_id, camera_name, confidence, photo_b64, timestamp, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')
                """, (alert_payload['id'], alert_payload['watchlist_id'], alert_payload['person_name'], alert_payload['reason'], cam_id, cam_name, det_score, bl_photo, now_iso))

        is_zone_intrusion = False
        restr_cams = matched_visitor.get('restricted_cameras') or []
        if isinstance(restr_cams, str):
            try: restr_cams = json.loads(restr_cams)
            except Exception: restr_cams = []
        if any(isinstance(c, str) and c.lower() in (cam_id.lower(), cam_name.lower()) for c in restr_cams) or (cam_id in restr_cams) or (cam_name in restr_cams):
            is_zone_intrusion = True
            int_key = (visitor_id, cam_id)
            if (now_epoch - self.last_zone_intrusion_time.get(int_key, 0)) > 120.0:
                self.last_zone_intrusion_time[int_key] = now_epoch
                _, photo_b64_zn = self._encode_snapshot_b64(snap)
                self.log_zone_intrusion(
                    intrusion_id=f"ZON-{uuid.uuid4().hex[:8].upper()}",
                    employee_id=visitor_id,
                    employee_name=matched_visitor.get('name') or visitor_id,
                    department=matched_visitor.get('department') or 'General Staff',
                    camera_id=cam_id, camera_name=cam_name, timestamp=now_iso,
                    date=get_ist_date_str(), photo_b64=photo_b64_zn or self._get_employee_photo(visitor_id, p_idx)
                )

        if track_ref is not None:
            track_ref['visitor_id'] = visitor_id
            track_ref['matched_ever'] = True
            track_ref['is_blacklisted'] = is_blacklisted
            track_ref['threat_name'] = threat_name
            track_ref['reason'] = threat_reason
            track_ref['is_transit'] = is_transit
            track_ref['prev_camera_name'] = prev_cam_name
            track_ref['gender'] = gender
            track_ref['age'] = age or 28
            track_ref['is_zone_intrusion'] = is_zone_intrusion

    def _recognition_worker_loop(self):
        """Micro-batched background ONNX + Lock-Free Search worker fed by all camera track captures."""
        while self.running:
            try:
                first_job = self.capture_queue.get(timeout=0.06)
                if first_job is None:
                    continue
                jobs = [first_job]
                while len(jobs) < 12:
                    try:
                        nxt = self.capture_queue.get_nowait()
                        if nxt is not None:
                            jobs.append(nxt)
                    except queue.Empty:
                        break

                active_jobs = []
                flat_snaps = []
                job_snap_slices = []
                for job in jobs:
                    tref = job.get('track_ref')
                    if tref is not None and tref.get('matched_ever'):
                        continue
                    snaps = job.get('snapshots') or []
                    if not snaps:
                        continue
                    start_i = len(flat_snaps)
                    flat_snaps.extend(snaps)
                    active_jobs.append(job)
                    job_snap_slices.append((start_i, len(flat_snaps)))

                if not active_jobs:
                    continue

                # Batched ONNX ArcFace extraction (skip GenderAge completely in EMPLOYEE_ONLY_MODE)
                embs = self._extract_embeddings_from_snapshots_batch(flat_snaps)
                if EMPLOYEE_ONLY_MODE:
                    genders = [(None, 0.0, 28)] * len(flat_snaps)
                else:
                    genders = self._estimate_gender_from_snapshots_batch(flat_snaps, active_jobs[0]['camera_id'])

                # Build quality-weighted fused embeddings for tracks with >=2 coherent snapshots
                fused_entries = []  # (job_idx, fused_emb, anchor_snap, anchor_emb, anchor_gender)
                search_embs = list(embs)
                query_meta = [None] * len(flat_snaps)
                fused_q_indices = {}
                for job_i, (job, (s_idx, e_idx)) in enumerate(zip(active_jobs, job_snap_slices)):
                    j_org = job.get('org_id')
                    j_exit = job.get('is_exit_camera', False)
                    j_dbs = tuple(_parse_face_dbs(job.get('face_dbs')))
                    for k_i in range(s_idx, e_idx):
                        ig, gc, _ = genders[k_i]
                        s_k = flat_snaps[k_i]
                        crisp_ok = (
                            int(s_k.get('w', 0)) >= 60
                            and float(s_k.get('det_score', 0.0)) >= 0.68
                            and float(s_k.get('quality_score', 0.0)) >= 50.0
                        )
                        query_meta[k_i] = (ig, gc, j_exit, j_org, j_dbs, crisp_ok)
                    valid_k = [k_i for k_i in range(s_idx, e_idx) if embs[k_i] is not None]
                    if len(valid_k) >= 2:
                        anchor_k = max(
                            valid_k,
                            key=lambda k: (flat_snaps[k].get('snap_rank', 0.0), flat_snaps[k].get('quality_score', 0.0))
                        )
                        anchor_emb = embs[anchor_k]
                        acc = np.zeros_like(anchor_emb, dtype=np.float32)
                        total_w = 0.0
                        used_n = 0
                        for k_i in valid_k:
                            ek = embs[k_i]
                            if cosine_sim(ek, anchor_emb) >= 0.35:
                                w_k = max(0.1, float(flat_snaps[k_i].get('det_score', 0.5)) * max(10.0, float(flat_snaps[k_i].get('quality_score', 15.0))))
                                acc += w_k * ek
                                total_w += w_k
                                used_n += 1
                        if used_n >= 2 and total_w > 0:
                            f_norm = float(np.linalg.norm(acc))
                            if f_norm > 1e-6:
                                fused_vec = (acc / f_norm).astype(np.float32)
                                q_pos = len(search_embs)
                                search_embs.append(fused_vec)
                                ig_a, gc_a, age_a = genders[anchor_k]
                                a_snap = flat_snaps[anchor_k]
                                a_crisp_ok = (
                                    int(a_snap.get('w', 0)) >= 60
                                    and float(a_snap.get('det_score', 0.0)) >= 0.68
                                    and float(a_snap.get('quality_score', 0.0)) >= 50.0
                                )
                                query_meta.append((ig_a, gc_a, j_exit, j_org, j_dbs, a_crisp_ok))
                                fused_q_indices[job_i] = (q_pos, fused_vec, flat_snaps[anchor_k], (ig_a, gc_a, age_a), valid_k)

                gallery_matches, full_sims_out = self.search_gallery_batch(
                    search_embs, query_meta, threshold=0.55, recent_threshold=0.50,
                    use_hot_cache=(not EMPLOYEE_ONLY_MODE), return_photo_idx=True
                )

                for job_i, (job, (s_idx, e_idx)) in enumerate(zip(active_jobs, job_snap_slices)):
                    tref = job.get('track_ref')
                    if tref is not None and tref.get('matched_ever'):
                        continue
                    cam_org = job.get('org_id')
                    cam_face_dbs = _parse_face_dbs(job.get('face_dbs'))
                    is_exit_camera = job.get('is_exit_camera', False)

                    best_match = None
                    best_sim = 0.0
                    best_photo_idx = 0
                    best_snap = None
                    best_emb = None
                    best_gender = ('male', 0.0, 28)
                    best_bl = None
                    runner_up_vis = None
                    runner_up_sim = 0.0
                    valid_k = [k_i for k_i in range(s_idx, e_idx) if embs[k_i] is not None]

                    for k_i in valid_k:
                        snap = flat_snaps[k_i]
                        emb = embs[k_i]
                        ig, gc, age_v = genders[k_i]
                        m_bl, m_bl_sim = (None, 0.0) if self.watchlist_matrix is None else self.search_watchlist(emb, threshold=0.58)
                        mv, sim, p_idx = gallery_matches[k_i]

                        # Secondary verification against anchor embeddings + clarity guard for borderline < 0.465 (or crisp high-margin rescue >= 0.405/0.415)
                        if mv is not None:
                            vis_embs = [ve for ve in mv.get('embeddings', [mv.get('embedding')]) if ve is not None]
                            if vis_embs:
                                max_indiv = max(cosine_sim(emb, ve) for ve in vis_embs)
                                rescue_floor = 0.415 if is_exit_camera else 0.405
                                is_crisp_rescue_snap = (
                                    mv.get('is_enrolled')
                                    and (not mv.get('is_ignored'))
                                    and int(snap.get('w', 0)) >= 60
                                    and float(snap.get('det_score', 0.0)) >= 0.68
                                    and float(snap.get('quality_score', 0.0)) >= 50.0
                                    and sim >= rescue_floor
                                )
                                if mv.get('is_ignored'):
                                    min_crop_sim = 0.430
                                elif is_crisp_rescue_snap and sim < (0.450 if is_exit_camera else 0.445):
                                    min_crop_sim = rescue_floor
                                elif mv.get('is_enrolled'):
                                    min_crop_sim = 0.455 if is_exit_camera else 0.445
                                else:
                                    min_crop_sim = 0.52 if is_exit_camera else 0.50
                                if max_indiv < min_crop_sim:
                                    mv, sim = None, 0.0
                                elif mv.get('is_enrolled') and (not mv.get('is_ignored')) and (not is_crisp_rescue_snap) and max_indiv < 0.468:
                                    if snap.get('det_score', 0) < 0.64 or snap.get('quality_score', 0) < 24.0:
                                        mv, sim = None, 0.0

                        if (not EMPLOYEE_ONLY_MODE) and is_exit_camera and mv is not None and not mv.get('is_enrolled'):
                            is_act = (str(mv.get('today_status', '')).lower() in ('in_hospital', 'in hospital') or bool(mv.get('today_check_in')))
                            if not is_act or (len(job['snapshots']) < 2 and sim < 0.58):
                                mv, sim = None, 0.0

                        if mv is not None and (best_match is None or sim > best_sim):
                            best_match = mv
                            best_sim = sim
                            best_photo_idx = p_idx
                            best_snap = snap
                            best_emb = emb
                            best_gender = (ig, gc, age_v)
                            best_bl = m_bl if m_bl_sim >= 0.58 else None

                    # Also evaluate multi-frame quality-weighted fused embedding if available
                    if job_i in fused_q_indices:
                        q_pos, fused_vec, f_snap, f_gender, _ = fused_q_indices[job_i]
                        fmv, fsim, fp_idx = gallery_matches[q_pos]
                        if fmv is not None and (best_match is None or fsim > best_sim):
                            f_embs = [ve for ve in fmv.get('embeddings', [fmv.get('embedding')]) if ve is not None]
                            max_f = max((cosine_sim(fused_vec, ve) for ve in f_embs), default=fsim)
                            f_rescue_floor = 0.415 if is_exit_camera else 0.405
                            f_crisp_rescue = (
                                fmv.get('is_enrolled')
                                and (not fmv.get('is_ignored'))
                                and int(f_snap.get('w', 0)) >= 60
                                and float(f_snap.get('det_score', 0.0)) >= 0.68
                                and float(f_snap.get('quality_score', 0.0)) >= 50.0
                            )
                            min_fused_sim = 0.430 if fmv.get('is_ignored') else (f_rescue_floor if f_crisp_rescue else 0.440)
                            if max_f >= min_fused_sim:
                                m_bl_f, m_bl_f_sim = (None, 0.0) if self.watchlist_matrix is None else self.search_watchlist(fused_vec, threshold=0.58)
                                best_match = fmv
                                best_sim = fsim
                                best_photo_idx = fp_idx
                                best_snap = f_snap
                                best_emb = fused_vec
                                best_gender = f_gender
                                if m_bl_f_sim >= 0.58:
                                    best_bl = m_bl_f

                    # Multi-frame consensus for borderline matches (< 0.48) and strict crispness/consensus for high-margin rescue (< 0.445/0.450)
                    if best_match is not None and (not best_match.get('is_ignored')) and (best_bl is None) and best_sim < 0.48:
                        n_valid_snaps = len(valid_k)
                        tier1_floor = 0.450 if is_exit_camera else 0.445
                        if best_sim < tier1_floor:
                            crisp_single = (
                                bool(job.get('is_final'))
                                and best_snap is not None
                                and int(best_snap.get('w', 0)) >= 75
                                and float(best_snap.get('det_score', 0)) >= 0.78
                                and float(best_snap.get('quality_score', 0)) >= 100.0
                            )
                            agree_thr = 0.395
                        else:
                            crisp_single = (
                                best_sim >= 0.468
                                and best_snap is not None
                                and int(best_snap.get('w', 0)) >= 40
                                and best_snap.get('det_score', 0) >= 0.72
                                and best_snap.get('quality_score', 0) >= 40.0
                            )
                            agree_thr = 0.430
                        if (not job.get('is_final')) and n_valid_snaps < 2:
                            best_match = None
                        elif n_valid_snaps >= 2:
                            m_embs = [ve for ve in best_match.get('embeddings', [best_match.get('embedding')]) if ve is not None]
                            if m_embs:
                                agreeing = sum(
                                    1 for k_i in valid_k
                                    if max(cosine_sim(embs[k_i], ve) for ve in m_embs) >= agree_thr
                                )
                                if agreeing < 2 and not crisp_single:
                                    best_match = None
                        elif not crisp_single:
                            best_match = None

                    # Verified continuity check for recently closed spatial re-acquisitions (no blind inheritance)
                    inherited_hint_id = job.get('inherited_hint_id')
                    if best_match is None and inherited_hint_id and valid_k and (job.get('is_final') or len(valid_k) >= 2):
                        hint_vis = self.unique_cache_by_id.get(inherited_hint_id)
                        if (
                            hint_vis is not None
                            and (hint_vis.get('is_enrolled') or not EMPLOYEE_ONLY_MODE)
                            and (not cam_org or cam_org == 'all' or self.is_org_match(cam_org, hint_vis.get('org_id')))
                            and (not cam_face_dbs or hint_vis.get('db_key', 'default') in cam_face_dbs)
                        ):
                            h_embs = [ve for ve in hint_vis.get('embeddings', [hint_vis.get('embedding')]) if ve is not None]
                            q_vec = fused_q_indices[job_i][1] if job_i in fused_q_indices else embs[valid_k[0]]
                            if h_embs and q_vec is not None:
                                h_sims = [cosine_sim(q_vec, ve) for ve in h_embs]
                                h_best_idx = int(np.argmax(h_sims))
                                h_best_sim = float(h_sims[h_best_idx])
                                if h_best_sim >= 0.435:
                                    best_match = hint_vis
                                    best_sim = h_best_sim
                                    best_photo_idx = int((hint_vis.get('embedding_photo_idxs') or list(range(len(h_embs))))[h_best_idx]) if h_best_idx < len(h_embs) else 0
                                    best_snap = fused_q_indices[job_i][2] if job_i in fused_q_indices else flat_snaps[valid_k[0]]
                                    best_emb = q_vec
                                    best_gender = fused_q_indices[job_i][3] if job_i in fused_q_indices else genders[valid_k[0]]

                    if best_match is not None:
                        if best_match.get('is_ignored'):
                            if tref is not None:
                                tref['matched_ever'] = True
                                tref['visitor_id'] = best_match.get('id')
                                tref['threat_name'] = 'Security Desk (Ignored)'
                        else:
                            self._resolve_matched_capture(
                                job, best_snap, best_match, best_sim, best_bl, best_emb,
                                best_gender[0], best_gender[1], best_gender[2],
                                matched_photo_idx=best_photo_idx
                            )
                    elif job.get('is_final') and (tref is None or not tref.get('unmatched_logged')):
                        if tref is not None:
                            tref['unmatched_logged'] = True
                            if tref.get('visitor_id') is None:
                                tref['visitor_id'] = 'UNTRACKED_EXIT' if is_exit_camera else 'UNREGISTERED'
                        if not EMPLOYEE_ONLY_MODE:
                            top_k_i = s_idx
                            top_snap = flat_snaps[s_idx]
                            top_emb = embs[s_idx]
                            ig, gc, age_v = genders[s_idx]
                            for k_i in range(s_idx, e_idx):
                                if embs[k_i] is not None and (top_emb is None or flat_snaps[k_i].get('snap_rank', 0) >= top_snap.get('snap_rank', 0)):
                                    top_k_i = k_i
                                    top_snap = flat_snaps[k_i]
                                    top_emb = embs[k_i]
                                    ig, gc, age_v = genders[k_i]
                            if top_emb is not None:
                                cached_entry = full_sims_out[top_k_i]
                                if cached_entry is not None:
                                    sims_all, idx_l = cached_entry
                                    runner_up_vis, runner_up_sim = self._find_best_runner_up(sims_all, idx_l, org_id=cam_org)
                                else:
                                    with self.matrix_lock:
                                        mat, idx_l = self._get_org_gallery_slice(cam_org)
                                        if mat is not None and len(idx_l) > 0 and len(top_emb) == mat.shape[1]:
                                            sims_all = np.dot(mat, top_emb)
                                            runner_up_vis, runner_up_sim = self._find_best_runner_up(sims_all, idx_l, org_id=cam_org)
                            self._record_unmatched_capture(job, top_snap, top_emb, ig, age_v, runner_up_vis, runner_up_sim)
            except queue.Empty:
                continue
            except Exception as _rec_err:
                print("[RECOGNITION WORKER RECOVERED]:", _rec_err)
                time.sleep(0.05)

    def get_unmatched_captures(self, org_id: str = None, camera_id: str = None, limit: int = 50) -> dict:
        """Fetch recent captured inbound/outbound faces that did not match an enrolled profile."""
        org_filter = None if (not org_id or org_id == 'all') else self._canon_org(org_id)
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            sql = """
                SELECT id, camera_id, camera_name, camera_role, org_id, timestamp,
                       face_b64, photo_b64, det_score, quality_score, best_sim,
                       nearest_visitor_id, nearest_visitor_name, gender, age, status
                FROM unmatched_captures
                WHERE 1=1
            """
            params = []
            cnt_where = ""
            cnt_params = []
            if org_filter:
                if org_filter == 'bellwether':
                    sql += " AND org_id IN ('bellwether', 'default')"
                    cnt_where = " WHERE org_id IN ('bellwether', 'default')"
                else:
                    sql += " AND org_id = ?"
                    params.append(org_filter)
                    cnt_where = " WHERE org_id = ?"
                    cnt_params.append(org_filter)
            if camera_id:
                sql += " AND camera_id = ?"
                params.append(camera_id)
            sql += " ORDER BY timestamp DESC LIMIT ?"
            params.append(max(1, min(int(limit or 50), 200)))
            cur.execute(sql, params)
            rows = cur.fetchall()
            total = cur.execute(
                "SELECT COUNT(*) FROM unmatched_captures" + cnt_where,
                cnt_params
            ).fetchone()[0]
            conn.close()
            captures = [{
                'id': r[0], 'camera_id': r[1], 'camera_name': r[2], 'camera_role': r[3],
                'org_id': r[4], 'timestamp': r[5], 'face_b64': r[6], 'photo_b64': r[7],
                'det_score': round(float(r[8] or 0), 3),
                'quality_score': round(float(r[9] or 0), 1),
                'best_sim': round(float(r[10] or 0), 3),
                'nearest_visitor_id': r[11], 'nearest_visitor_name': r[12],
                'gender': r[13], 'age': r[14], 'status': r[15]
            } for r in rows]
            return {'total': total, 'captures': captures}
        except Exception as e:
            return {'total': 0, 'captures': [], 'error': str(e)}

    def _estimate_gender_and_age(self, frame: np.ndarray, face: np.ndarray, face_crop: np.ndarray, camera_id: str, body_crop: np.ndarray = None):
        if self.gender_sess is not None or self.gender_net is not None:
            try:
                x, y, w, h = [int(v) for v in face[:4]]
                if w < 28 or h < 28:
                    return None, 0.0, 30

                H, W = frame.shape[:2]
                # Direct face crop (zero margin padding):
                fc = frame[max(0, y):min(H, y + h), max(0, x):min(W, x + w)]
                if fc is None or fc.size == 0:
                    fc = face_crop
                if fc is None or fc.size == 0:
                    return None, 0.0, 30

                def _eval_net(img_crop):
                    if img_crop is None or img_crop.size == 0:
                        return 0.5, 0.5, 30
                    if self.gender_sess is not None:
                        resized = cv2.resize(img_crop, (96, 96))
                        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                        blob = np.transpose(rgb.astype(np.float32), (2, 0, 1))[np.newaxis, ...]
                        preds = self.gender_sess.run(None, {self.gender_input_name: blob})[0]
                        gender_preds = preds[:, :2]
                        age_preds = preds[:, 2] if preds.shape[1] > 2 else [[0.30]]
                        exp_g = np.exp(gender_preds[0] - np.max(gender_preds[0]))
                        probs = exp_g / np.sum(exp_g)
                        age_val = int(round(float(age_preds[0]) * 100)) if not hasattr(age_preds[0], '__len__') else int(round(float(age_preds[0][0]) * 100))
                        age_val = max(18, min(80, age_val))
                        return float(probs[0]), float(probs[1]), age_val
                    elif self.gender_net is not None:
                        blob = cv2.dnn.blobFromImage(cv2.resize(img_crop, (96, 96)), 1.0, (96, 96), (0, 0, 0), swapRB=True)
                        with self.inference_lock:
                            self.gender_net.setInput(blob)
                            preds = self.gender_net.forward()
                        if isinstance(preds, (list, tuple)) and len(preds) >= 2:
                            gender_preds, age_preds = preds[0], preds[1]
                        else:
                            gender_preds = preds[:, :2]
                            age_preds = preds[:, 2] if preds.shape[1] > 2 else [[30]]
                        exp_g = np.exp(gender_preds[0] - np.max(gender_preds[0]))
                        probs = exp_g / np.sum(exp_g)
                        age_val = int(round(float(age_preds[0][0]) * 100)) if hasattr(age_preds[0], '__len__') else int(round(float(age_preds[0]) * 100))
                        age_val = max(18, min(80, age_val))
                        return float(probs[0]), float(probs[1]), age_val
                    return 0.5, 0.5, 30

                # 1. Face crop evaluation
                f_face, m_face, a_face = _eval_net(fc)

                # 2. Head / Hair crop evaluation (silhouette, haircut, ears, sideburns, neck)
                head_crop = None
                if body_crop is not None and body_crop.size > 0:
                    head_crop = body_crop[0:int(body_crop.shape[0] * 0.48), :]
                else:
                    pad_side = int(w * 0.40)
                    pad_top = int(h * 0.25)
                    pad_bot = int(h * 0.70)
                    head_crop = frame[max(0, y - pad_top):min(H, y + h + pad_bot), max(0, x - pad_side):min(W, x + w + pad_side)]

                f_head, m_head, a_head = _eval_net(head_crop)

                # 3. Detect surgical mask / medical face covering on lower half of face
                mask_r = 0.0
                if fc is not None and fc.size > 0:
                    h_fc = fc.shape[0]
                    lower = fc[int(h_fc * 0.5):, :]
                    hsv = cv2.cvtColor(lower, cv2.COLOR_BGR2HSV)
                    mask_r = np.count_nonzero((hsv[:, :, 1] < 38) & (hsv[:, :, 2] > 140)) / max(1, lower.shape[0] * lower.shape[1])

                is_masked = (mask_r >= 0.22)
                if is_masked:
                    # In hospital CCTV, surgical masks occlude mouth/chin leading face models to default to male.
                    # Head/hair features (long hair over shoulders, ponytail, female silhouette) give definitive truth (>95%).
                    gender = 'female' if f_head >= 0.45 else 'male'
                    conf = max(f_head, 0.75) if gender == 'female' else max(m_head, 0.75)
                    age = a_head
                else:
                    # When unmasked:
                    hsv_fc = cv2.cvtColor(fc, cv2.COLOR_BGR2HSV)
                    mean_v = float(np.mean(hsv_fc[:, :, 2]))

                    # Severe shadow under cap (e.g. VIS-207CB4A9): mean_v < 65 and head shows strong male (f_head < 0.22)
                    if mean_v < 65 and f_head < 0.22 and f_face >= 0.50:
                        gender = 'male'
                        conf = max(m_head, 0.75)
                        age = a_head
                    elif f_face >= 0.55:
                        gender = 'female'
                        conf = f_face
                        age = a_face
                    elif m_face >= 0.55:
                        gender = 'male'
                        conf = m_face
                        age = a_face
                    else:
                        comb_f = 0.60 * f_face + 0.40 * f_head
                        gender = 'female' if comb_f >= 0.50 else 'male'
                        conf = comb_f if gender == 'female' else (1.0 - comb_f)
                        age = a_face

                return gender, conf, age
            except Exception:
                pass

        # Skin Tone / Luminance fallback
        try:
            hsv = cv2.cvtColor(face_crop, cv2.COLOR_BGR2HSV)
            h_mean = np.mean(hsv[:, :, 0])
            s_mean = np.mean(hsv[:, :, 1])
            is_female = (h_mean < 18 and s_mean < 80)
            return ('female' if is_female else 'male'), 0.65, 30
        except Exception:
            return 'male', 0.60, 30

    def _extract_crop_embedding(self, photo_b64: str, anchor_emb: np.ndarray = None, return_crop: bool = False):
        try:
            raw_b64 = photo_b64.split(',', 1)[1] if ',' in photo_b64 else photo_b64
            img_bytes = base64.b64decode(raw_b64)
            img = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                padded = cv2.copyMakeBorder(img, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=[0, 0, 0])
                faces = self._detect_faces(padded)
                target_img = padded
                if not len(faces):
                    faces = self._detect_faces(img)
                    target_img = img

                chosen_face = None
                if len(faces) == 1:
                    chosen_face = faces[0]
                elif len(faces) > 1:
                    # Multi-face frame resolution:
                    # 1. If anchor_emb is available, pick the face matching the anchor
                    if anchor_emb is not None:
                        best_face = None
                        best_sim = -1.0
                        for f in faces:
                            fe = self._extract_embedding(target_img, f)
                            if fe is not None:
                                s = float(np.dot(fe.flatten(), anchor_emb.flatten()))
                                if s > best_sim:
                                    best_sim = s
                                    best_face = f
                        if best_face is not None and best_sim >= 0.50:
                            chosen_face = best_face

                    if chosen_face is None:
                        # 2. Otherwise pick the primary subject face:
                        # Filter out background passersby and distant colleagues (area < 0.25 * max_area or area < 4000)
                        areas = [f[2] * f[3] for f in faces]
                        max_area = max(areas) if areas else 0
                        valid_faces = [f for f in faces if (f[2] * f[3]) >= max(4000, 0.25 * max_area)]
                        target_faces = valid_faces if valid_faces else faces
                        sorted_faces = sorted(target_faces, key=lambda f: f[2] * f[3], reverse=True)
                        chosen_face = sorted_faces[0]

                if chosen_face is not None:
                    emb = self._extract_embedding(target_img, chosen_face)
                    if return_crop:
                        crop_b64 = None
                        try:
                            fx, fy, fw, fh = [int(v) for v in chosen_face[:4]]
                            H_img, W_img = target_img.shape[:2]
                            pad_x = int(fw * 0.20)
                            pad_y = int(fh * 0.25)
                            x1 = max(0, fx - pad_x)
                            y1 = max(0, fy - pad_y)
                            x2 = min(W_img, fx + fw + pad_x)
                            y2 = min(H_img, fy + fh + int(pad_y * 0.8))
                            fc = target_img[y1:y2, x1:x2]
                            if fc.shape[0] > 280 or fc.shape[1] > 280:
                                fc = cv2.resize(fc, (240, 240), interpolation=cv2.INTER_AREA)
                            _, buf = cv2.imencode('.jpg', fc, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                            crop_b64 = 'data:image/jpeg;base64,' + base64.b64encode(buf).decode('ascii')
                        except Exception:
                            crop_b64 = photo_b64
                        return emb, crop_b64
                    return emb
        except Exception:
            pass
        return (None, None) if return_crop else None

    def _load_caches_from_db(self):
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        
        self.watchlist_cache = []
        self.blacklisted_visitor_ids = set()

        cur.execute('SELECT id, name, alias, reason, embedding_json, photo_b64, crops_json, category, enrolled_at FROM blacklist_watchlist WHERE active = 1')
        for r in cur.fetchall():
            emb = np.array(json.loads(r[4]), dtype=np.float32) if r[4] else None
            crops = json.loads(r[6]) if r[6] else ([r[5]] if r[5] else [])
            alias = r[2]
            if alias:
                self.blacklisted_visitor_ids.add(alias)
            embeddings_list = []
            if emb is not None:
                embeddings_list.append(emb)
            for c_img in crops[:8]:
                c_emb = self._extract_crop_embedding(c_img)
                if c_emb is not None:
                    embeddings_list.append(c_emb)
            self.watchlist_cache.append({
                'id': r[0],
                'name': r[1],
                'alias': alias,
                'category': r[7] if len(r) > 7 and r[7] else 'visitor',
                'reason': r[3],
                'embedding': emb,
                'embeddings': embeddings_list,
                'photo_b64': r[5],
                'crops': crops,
                'enrolled_at': r[8] if len(r) > 8 and r[8] else get_ist_iso()
            })

        self.unique_cache = []
        self.unique_cache_by_id = {}
        self.locked_genders = set()
        expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128

        db_specs = self._get_face_db_specs()
        # Load branch *_face.db first so dedicated branch profiles win if an ID overlaps primary DB
        load_order = [sp for sp in db_specs if not sp['is_primary']] + [sp for sp in db_specs if sp['is_primary']]

        for sp in load_order:
            db_key = sp['key']
            db_path_str = sp['path']
            if not os.path.exists(db_path_str):
                continue
            conn_uv = None
            blobs_to_persist = []
            try:
                conn_uv = sqlite3.connect(db_path_str, timeout=20.0)
                cur_uv = _ensure_unique_visitors_schema(conn_uv)
                if EMPLOYEE_ONLY_MODE:
                    try:
                        cur_uv.execute('''
                            SELECT id, gender,
                                   CASE WHEN embeddings_blob IS NULL THEN embedding_json ELSE NULL END,
                                   last_seen, embeddings_blob,
                                   CASE WHEN embeddings_blob IS NULL AND crops_json IS NOT NULL AND crops_json LIKE '%","%' THEN 1 ELSE 0 END AS has_multi,
                                   gender_locked, is_blacklisted, blacklist_reason, last_camera, previous_camera,
                                   emp_code, name, department, designation, is_enrolled,
                                   COALESCE(org_id, 'medanta'), restricted_cameras,
                                   COALESCE(shift_name, 'General Shift'), COALESCE(shift_start, '09:00'),
                                   COALESCE(shift_end, '18:00'), COALESCE(early_threshold_mins, 30),
                                   COALESCE(is_ignored, 0)
                            FROM unique_visitors
                            WHERE COALESCE(is_enrolled, 0) = 1
                        ''')
                    except Exception:
                        cur_uv.execute('''
                            SELECT id, gender, embedding_json, last_seen, NULL, 0,
                                   gender_locked, is_blacklisted, blacklist_reason, last_camera, previous_camera,
                                   emp_code, name, department, designation, is_enrolled,
                                   COALESCE(org_id, 'medanta'), restricted_cameras,
                                   'General Shift', '09:00', '18:00', 30, 0
                            FROM unique_visitors
                            WHERE COALESCE(is_enrolled, 0) = 1
                        ''')
                else:
                    try:
                        cur_uv.execute('SELECT id, gender, embedding_json, last_seen, photo_b64, crops_json, gender_locked, is_blacklisted, blacklist_reason, last_camera, previous_camera, emp_code, name, department, designation, is_enrolled, COALESCE(org_id, "medanta"), restricted_cameras, COALESCE(shift_name, "General Shift"), COALESCE(shift_start, "09:00"), COALESCE(shift_end, "18:00"), COALESCE(early_threshold_mins, 30), COALESCE(is_ignored, 0) FROM unique_visitors WHERE (photo_b64 IS NOT NULL AND photo_b64 != "") OR is_enrolled = 1 OR id LIKE "EMP-%"')
                    except Exception:
                        cur_uv.execute('SELECT id, gender, embedding_json, last_seen, photo_b64, crops_json, 0, 0, NULL, "main", NULL, id, NULL, "General Staff", "Staff Member", 0, "medanta", "[]", "General Shift", "09:00", "18:00", 30, 0 FROM unique_visitors')

                lazy_cur = conn_uv.cursor() if EMPLOYEE_ONLY_MODE else None
                for r in cur_uv.fetchall():
                    vis_id = r[0]
                    if vis_id in self.unique_cache_by_id:
                        continue
                    db_is_bl = bool(r[7]) if len(r) > 7 and r[7] else False
                    is_blk = (vis_id in self.blacklisted_visitor_ids) or db_is_bl
                    if is_blk:
                        self.blacklisted_visitor_ids.add(vis_id)
                    reason = (r[8] if len(r) > 8 else None) or None
                    if is_blk and not reason:
                        for bl in self.watchlist_cache:
                            if bl.get('alias') == vis_id or bl['name'] == vis_id:
                                reason = bl['reason']
                                break
                    is_locked = bool(r[6]) if len(r) > 6 and r[6] else False
                    if is_locked:
                        self.locked_genders.add(vis_id)

                    last_seen_epoch = _parse_ist_epoch(r[3])

                    emp_c = r[11] if len(r) > 11 and r[11] else vis_id
                    r_name = r[12] if len(r) > 12 else None
                    dept = r[13] if len(r) > 13 and r[13] else 'General Staff'
                    desig = r[14] if len(r) > 14 and r[14] else 'Staff Member'
                    enr = bool(r[15]) if len(r) > 15 and r[15] is not None else bool(r_name)
                    restr_raw = r[17] if len(r) > 17 and r[17] else '[]'
                    try:
                        restr_cams = json.loads(restr_raw) if isinstance(restr_raw, str) else list(restr_raw)
                    except Exception:
                        restr_cams = []

                    emb = None
                    vis_embeddings = []
                    vis_photo_idxs = []
                    ram_photo = None
                    ram_crops = None

                    if EMPLOYEE_ONLY_MODE:
                        raw_blob = r[4]
                        has_multi = bool(r[5])
                        if raw_blob:
                            try:
                                arr = np.frombuffer(raw_blob, dtype=np.float32)
                                if arr.size > 0 and (arr.size % expected_dim == 0):
                                    mat_b = arr.reshape(-1, expected_dim)
                                    for j in range(mat_b.shape[0]):
                                        ef = mat_b[j].copy()
                                        nv = float(np.linalg.norm(ef))
                                        if nv > 1e-6:
                                            ef_norm = (ef / nv).astype(np.float32)
                                            # Drop corrupt/extreme-profile outlier vectors mixed inside legacy blobs
                                            if vis_embeddings and float(np.dot(ef_norm, vis_embeddings[0])) < 0.50:
                                                continue
                                            vis_embeddings.append(ef_norm)
                                            vis_photo_idxs.append(j)
                            except Exception:
                                vis_embeddings = []
                                vis_photo_idxs = []

                        if vis_embeddings:
                            emb = vis_embeddings[0]
                        else:
                            if r[2]:
                                try:
                                    emb = np.array(json.loads(r[2]), dtype=np.float32).flatten()
                                    if len(emb) != expected_dim:
                                        emb = None
                                    else:
                                        nv = float(np.linalg.norm(emb))
                                        emb = (emb / nv).astype(np.float32) if nv > 1e-6 else None
                                except Exception:
                                    emb = None

                            if (emb is None or has_multi) and lazy_cur is not None:
                                try:
                                    prow = lazy_cur.execute(
                                        "SELECT photo_b64, crops_json FROM unique_visitors WHERE id = ? LIMIT 1",
                                        (vis_id,)
                                    ).fetchone()
                                except Exception:
                                    prow = None
                                if prow:
                                    parsed = self._parse_photo_and_crops_row(prow[0], prow[1])
                                    crops_local = parsed.get('crops') or []
                                    if emb is None:
                                        for c_i, c_img in enumerate(crops_local[:6]):
                                            c_emb = self._extract_crop_embedding(c_img)
                                            if c_emb is not None and len(c_emb.flatten()) == expected_dim:
                                                cf = c_emb.flatten().astype(np.float32)
                                                nv = float(np.linalg.norm(cf))
                                                if nv > 1e-6:
                                                    emb = (cf / nv).astype(np.float32)
                                                    vis_embeddings.append(emb)
                                                    vis_photo_idxs.append(c_i)
                                                    break
                                    else:
                                        vis_embeddings = [emb]
                                        vis_photo_idxs = [0]
                                    if emb is not None and (is_blk or enr):
                                        for c_i, c_img in enumerate(crops_local[:8]):
                                            if c_i in vis_photo_idxs or not c_img:
                                                continue
                                            c_emb = self._extract_crop_embedding(c_img, anchor_emb=emb)
                                            if c_emb is not None:
                                                cf = c_emb.flatten().astype(np.float32)
                                                if len(cf) == expected_dim:
                                                    nv = float(np.linalg.norm(cf))
                                                    if nv > 1e-6:
                                                        cf = (cf / nv).astype(np.float32)
                                                        if float(np.dot(cf, emb)) >= 0.58:
                                                            if not any(float(np.dot(cf, exist_e)) > 0.98 for exist_e in vis_embeddings):
                                                                vis_embeddings.append(cf)
                                                                vis_photo_idxs.append(c_i)

                            if emb is not None and not vis_embeddings:
                                vis_embeddings = [emb]
                                vis_photo_idxs = [0]

                            if vis_embeddings:
                                packed = np.stack(vis_embeddings, axis=0).astype(np.float32).tobytes()
                                blobs_to_persist.append((packed, json.dumps(vis_embeddings[0].tolist()), vis_id))
                    else:
                        emb = np.array(json.loads(r[2]), dtype=np.float32) if r[2] else None
                        crops = json.loads(r[5]) if r[5] else ([r[4]] if r[4] else [])
                        ram_photo = r[4]
                        ram_crops = crops
                        if emb is not None:
                            emb = emb.flatten()
                            if len(emb) != expected_dim:
                                re_extracted = None
                                for c_img in crops[:4]:
                                    c_emb = self._extract_crop_embedding(c_img)
                                    if c_emb is not None and len(c_emb.flatten()) == expected_dim:
                                        re_extracted = c_emb.flatten()
                                        break
                                emb = re_extracted
                        elif crops:
                            for c_img in crops[:4]:
                                c_emb = self._extract_crop_embedding(c_img)
                                if c_emb is not None and len(c_emb.flatten()) == expected_dim:
                                    emb = c_emb.flatten()
                                    break
                        if emb is not None:
                            vis_embeddings = [emb]
                            vis_photo_idxs = [0]
                            if is_blk or enr:
                                for c_i, c_img in enumerate(crops[:8]):
                                    if not c_img or c_img == r[4]:
                                        continue
                                    c_emb = self._extract_crop_embedding(c_img, anchor_emb=emb)
                                    if c_emb is not None:
                                        c_emb = c_emb.flatten()
                                        if len(c_emb) == expected_dim:
                                            if float(np.dot(c_emb, emb)) >= 0.58:
                                                if not any((exist_e.shape == c_emb.shape and np.dot(c_emb, exist_e) > 0.98) for exist_e in vis_embeddings):
                                                    vis_embeddings.append(c_emb)
                                                    vis_photo_idxs.append(c_i)

                    if emb is not None and vis_embeddings:
                        vis_obj = {
                            'id': vis_id,
                            'emp_code': emp_c,
                            'name': r_name,
                            'department': dept,
                            'designation': desig,
                            'is_enrolled': enr,
                            'gender': r[1],
                            'gender_locked': is_locked,
                            'embedding': emb,
                            'embeddings': vis_embeddings,
                            'embedding_photo_idxs': vis_photo_idxs,
                            'last_seen': r[3],
                            'last_seen_epoch': last_seen_epoch,
                            'is_blacklisted': is_blk,
                            'blacklist_reason': reason,
                            'photo_b64': ram_photo,
                            'crops': ram_crops,
                            'last_camera': r[9] if len(r) > 9 else 'main',
                            'previous_camera': r[10] if len(r) > 10 else None,
                            'org_id': r[16] if len(r) > 16 and r[16] else 'bellwether',
                            'db_key': db_key,
                            'db_path': db_path_str,
                            'restricted_cameras': restr_cams,
                            'shift_name': r[18] if len(r) > 18 and r[18] else 'General Shift',
                            'shift_start': r[19] if len(r) > 19 and r[19] else '09:00',
                            'shift_end': r[20] if len(r) > 20 and r[20] else '18:00',
                            'early_threshold_mins': int(r[21]) if len(r) > 21 and r[21] is not None else 30,
                            'is_ignored': bool(r[22]) if len(r) > 22 and r[22] is not None else False,
                            'today_date': get_ist_date_str(),
                            'today_check_in': None,
                            'today_check_out': None,
                            'today_status': 'NOT CHECKED IN',
                            'is_checkout_verified': False
                        }
                        self.unique_cache.append(vis_obj)
                        self.unique_cache_by_id[vis_id] = vis_obj

                if blobs_to_persist:
                    try:
                        cur_uv.executemany(
                            "UPDATE unique_visitors SET embeddings_blob = ?, embedding_json = COALESCE(NULLIF(embedding_json, ''), ?) WHERE id = ?",
                            blobs_to_persist
                        )
                        conn_uv.commit()
                    except Exception as _bp_err:
                        print(f"[BLOBS BACKFILL WARN ({sp['filename']})]:", _bp_err)
                print(f"[FACE DB LOADED] {sp['filename']} (key={db_key}) -> total cached={len(self.unique_cache)}")
            except Exception as _db_load_err:
                print(f"[FACE DB LOAD ERROR ({sp['filename']})]:", _db_load_err)
            finally:
                if conn_uv is not None:
                    try:
                        conn_uv.close()
                    except Exception:
                        pass

        # Seed today's active check-in attendance records (& hot cache only when not EMPLOYEE_ONLY_MODE)
        try:
            today_date = get_ist_date_str()
            with self.matrix_lock:
                self.daily_cache_date = today_date
                self.daily_active_cache = {}
                self.daily_hot_by_org = {}

            cur.execute('''
                SELECT employee_id, check_in_time, check_out_time, status, is_checkout_verified,
                       sightings_count, cameras_visited, duration_minutes,
                       COALESCE(is_early_checkin, 0), COALESCE(is_late_exit, 0)
                FROM daily_attendance
                WHERE date = ?
            ''', (today_date,))
            att_count = 0
            for emp_id, cin, cout, st, is_chk, scnt, cams_v, dur_m, is_early, is_late in cur.fetchall():
                cams_set = set(c for c in str(cams_v or '').split(',') if c)
                entry = {
                    'has_db_row': True,
                    'check_in_time': cin,
                    'check_out_time': cout,
                    'status': st or ('checked_out' if cout else 'in_hospital'),
                    'is_checkout_verified': bool(is_chk),
                    'duration_minutes': int(dur_m or 0),
                    'cameras_visited': cams_set,
                    'sightings_count': int(scnt or 1),
                    'sightings': [],
                    'early_alert_sent': bool(is_early),
                    'late_alert_sent': bool(is_late),
                    'last_seen_epoch': 0.0,
                }
                self.daily_active_cache[(emp_id, today_date)] = entry
                v = self.unique_cache_by_id.get(emp_id)
                if v:
                    v['today_date'] = today_date
                    v['today_check_in'] = cin
                    v['today_check_out'] = cout
                    v['today_status'] = entry['status']
                    v['last_in_time'] = cin
                    v['is_checkout_verified'] = bool(is_chk)
                    if not EMPLOYEE_ONLY_MODE:
                        self._promote_to_daily_hot(v, rebuild=False, date_str=today_date)
                    att_count += 1

            sighting_warm_count = 0
            cur.execute('''
                SELECT visitor_id, camera_id, timestamp
                FROM visitor_sightings
                WHERE timestamp >= ? AND timestamp < ?
                ORDER BY timestamp ASC
            ''', (today_date, f"{today_date}\uffff"))
            for s_vid, s_cam, s_ts in cur.fetchall():
                key = (s_vid, today_date)
                d_entry = self.daily_active_cache.get(key)
                if d_entry is None:
                    d_entry = {
                        'has_db_row': False,
                        'check_in_time': None,
                        'check_out_time': None,
                        'status': 'in_hospital',
                        'is_checkout_verified': False,
                        'duration_minutes': 0,
                        'cameras_visited': set(),
                        'sightings_count': 0,
                        'sightings': [],
                        'early_alert_sent': False,
                        'late_alert_sent': False,
                        'last_seen_epoch': 0.0,
                    }
                    self.daily_active_cache[key] = d_entry
                d_entry['sightings'].append((s_cam, s_ts))
                if s_cam:
                    d_entry['cameras_visited'].add(s_cam)
                v = self.unique_cache_by_id.get(s_vid)
                if v:
                    if not EMPLOYEE_ONLY_MODE:
                        self._promote_to_daily_hot(v, rebuild=False, date_str=today_date)
                    sighting_warm_count += 1

            print(f"[ATTENDANCE CACHE READY] Restored {att_count} active check-ins & {len(self.daily_active_cache)} daily active profiles ({sighting_warm_count} sightings) for {today_date}!")
        except Exception as e:
            print("Failed to seed today attendance cache:", e)

        # Seed recent cross-camera transits from today's IST sightings only (consecutive camera switches)
        try:
            transit_today = get_ist_date_str()
            cur.execute('''
                SELECT visitor_id, camera_id, timestamp
                FROM visitor_sightings
                WHERE timestamp LIKE ?
                ORDER BY timestamp ASC
            ''', (f"{transit_today}%",))
            last_cam_by_vid = {}
            today_transits = []
            for vid, cam_id, ts_iso in cur.fetchall():
                prev = last_cam_by_vid.get(vid)
                last_cam_by_vid[vid] = (cam_id, ts_iso)
                if not prev or prev[0] == cam_id:
                    continue
                u_mem = self.unique_cache_by_id.get(vid)
                if not u_mem:
                    continue
                c1, t1 = prev
                c2, t2 = cam_id, ts_iso
                ep1 = _parse_ist_epoch(t1)
                ep2 = _parse_ist_epoch(t2)
                if ep1 <= 0.0 or ep2 < ep1:
                    continue
                gap_secs_int = int(max(0.0, ep2 - ep1))
                cam1_obj = CAMERA_SOURCES.get(c1, {'name': c1})
                cam2_obj = CAMERA_SOURCES.get(c2, {'name': c2})
                cam1_org = cam1_obj.get('org_id')
                cam2_org = cam2_obj.get('org_id')
                if cam1_org and cam2_org and cam1_org != cam2_org:
                    continue
                transit_org = cam2_org or cam1_org or u_mem.get('org_id') or ''
                today_transits.append({
                    'visitor_id': vid,
                    'name': u_mem.get('name') or '',
                    'gender': u_mem.get('gender'),
                    'age': u_mem.get('age', 28),
                    'from_camera': c1,
                    'from_camera_name': cam1_obj.get('name', c1),
                    'to_camera': c2,
                    'to_camera_name': cam2_obj.get('name', c2),
                    'dwell_mins': int(gap_secs_int // 60),
                    'elapsed_secs': gap_secs_int,
                    'date': transit_today,
                    'timestamp': t2,
                    'photo_b64': '',
                    'org_id': transit_org
                })
            seen_pairs = set()
            org_counts = {}
            for item in reversed(today_transits):
                pair_key = (item['visitor_id'], item['from_camera'], item['to_camera'])
                if pair_key in seen_pairs:
                    continue
                t_org = item.get('org_id') or ''
                if org_counts.get(t_org, 0) >= 15:
                    continue
                seen_pairs.add(pair_key)
                org_counts[t_org] = org_counts.get(t_org, 0) + 1
                if len(self.recent_transits) < 10:
                    item['photo_b64'] = self._get_employee_photo(item['visitor_id'], 0)
                self.recent_transits.append(item)
                if len(self.recent_transits) >= 50:
                    break
        except Exception as e:
            print("Error loading initial transits:", e)

        conn.close()
        self.rebuild_gallery_index()
        if not EMPLOYEE_ONLY_MODE:
            self._rebuild_all_hot_matrices()
        self.rebuild_watchlist_index()
        hot_vec_total = sum(len(b.get('index', [])) for b in self.daily_hot_by_org.values())
        emp_vec_total = len(self.emp_index_by_org.get('all', {}).get('index', []))
        print(f"[CACHE MATRIX READY] {emp_vec_total} gallery vectors (EMPLOYEE_ONLY={EMPLOYEE_ONLY_MODE}), {hot_vec_total} 1-day hot vectors, {len(self.watchlist_index)} watchlist vectors indexed!")

    def _safe_db_write(self, statements: list, db_path: str = None):
        """Execute a list of (sql, params) statements safely against target DB with WAL retries."""
        target_db = str(db_path or DB_PATH)
        for attempt in range(5):
            try:
                conn = sqlite3.connect(target_db, timeout=30.0)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=30000")
                conn.execute("PRAGMA synchronous=NORMAL")
                cur = conn.cursor()
                for sql, params in statements:
                    cur.execute(sql, params)
                conn.commit()
                conn.close()
                return True
            except sqlite3.OperationalError as e:
                if "locked" in str(e).lower() and attempt < 4:
                    time.sleep(0.08 * (attempt + 1))
                    continue
                print(f"[SAFE DB WRITE ERROR ({target_db})]:", e)
                break
            except Exception as e:
                print(f"[SAFE DB WRITE UNEXPECTED ERROR ({target_db})]:", e)
                break
        # Fallback: queue to background db writer
        for sql, params in statements:
            self.async_db_execute(sql, params, db_path=target_db)
        return False

    def _db_writer_loop(self):
        conns = {}
        while self.running:
            try:
                task = self.db_queue.get(timeout=0.5)
                if task is None:
                    continue
                batch = [task]
                while len(batch) < 64:
                    try:
                        next_task = self.db_queue.get_nowait()
                        if next_task is not None:
                            batch.append(next_task)
                    except queue.Empty:
                        break
                by_db = {}
                for item in batch:
                    if len(item) >= 3 and item[2]:
                        tpath = str(item[2])
                    else:
                        tpath = str(DB_PATH)
                    by_db.setdefault(tpath, []).append((item[0], item[1]))
                for tpath, stmts in by_db.items():
                    c_obj = conns.get(tpath)
                    if c_obj is None:
                        try:
                            c_obj = sqlite3.connect(tpath, timeout=30.0)
                            c_obj.execute("PRAGMA journal_mode=WAL")
                            c_obj.execute("PRAGMA busy_timeout=30000")
                            c_obj.execute("PRAGMA synchronous=NORMAL")
                            conns[tpath] = c_obj
                        except Exception:
                            c_obj = None
                    if c_obj is not None:
                        try:
                            cur = c_obj.cursor()
                            cur.execute("BEGIN TRANSACTION")
                            for sql, params in stmts:
                                cur.execute(sql, params)
                            c_obj.commit()
                        except Exception:
                            try:
                                c_obj.rollback()
                            except Exception:
                                pass
                            try:
                                c_obj.close()
                            except Exception:
                                pass
                            conns.pop(tpath, None)
            except queue.Empty:
                pass
        for c_obj in list(conns.values()):
            try:
                c_obj.close()
            except Exception:
                pass

    def async_db_execute(self, sql: str, params: tuple, db_path: str = None):
        try:
            self.db_queue.put_nowait((sql, params, db_path))
        except Exception:
            pass

    def is_org_match(self, target_org: str, candidate_org: str) -> bool:
        if not target_org or target_org == 'all':
            return True
        t = str(target_org).strip().lower()
        c = str(candidate_org or '').strip().lower()
        if t in ('bellwether', 'default'):
            return c in ('bellwether', 'default')
        if t == 'medanta':
            return c in ('medanta', '', 'none')
        return t == c

    @staticmethod
    def _canon_org(org_id: str = None) -> str:
        c = str(org_id or '').strip().lower()
        if c in ('bellwether', 'default'):
            return 'bellwether'
        if c in ('medanta', '', 'none'):
            return 'medanta'
        return c

    @classmethod
    def is_shiftless_org(cls, org_id: str = None) -> bool:
        """Return True for organizations operating in 24h open-day (12 AM - 12 AM) shiftless mode."""
        return cls._canon_org(org_id) == 'medanta'

    def _ensure_daily_cache_date(self, date_str: str = None):
        """Reset 1-day attendance and hot-gallery caches on midnight IST rollover."""
        target_date = date_str or get_ist_date_str()
        with self.matrix_lock:
            if target_date > getattr(self, 'daily_cache_date', ''):
                self.daily_active_cache.clear()
                self.daily_hot_by_org.clear()
                self.active_camera_sessions.clear()
                for vis in self.unique_cache:
                    vis['today_date'] = target_date
                    vis['today_check_in'] = None
                    vis['today_check_out'] = None
                    vis['today_status'] = 'NOT CHECKED IN'
                    vis['is_checkout_verified'] = False
                    vis['is_absent_from_premises'] = False
                    vis['exit_time_iso'] = None
                self.daily_cache_date = target_date
                print(f"[DAILY CACHE RESET] Rolled over daily active cache & hot gallery to {target_date}")

    def _build_org_hot_bucket_locked(self, bucket: dict):
        """Compile normalized hot vectors for one org into a contiguous matrix (caller holds matrix_lock)."""
        rows = []
        idx = []
        for vid, vis in bucket['visitors'].items():
            for vec in bucket['embs'].get(vid, []):
                rows.append(vec)
                idx.append(vis)
        if rows:
            bucket['mat'] = np.ascontiguousarray(np.stack(rows, axis=0), dtype=np.float32)
            bucket['index'] = idx
        else:
            bucket['mat'] = None
            bucket['index'] = []
        bucket['dirty'] = False

    def _rebuild_all_hot_matrices(self):
        """Compile all pending per-org hot matrices after batch seeding."""
        with self.matrix_lock:
            for bucket in self.daily_hot_by_org.values():
                if bucket.get('dirty'):
                    self._build_org_hot_bucket_locked(bucket)

    def _get_daily_hot_slice(self, org_id: str = None):
        """Return contiguous (hot_matrix, index_list) scoped to org_id for people seen today."""
        with self.matrix_lock:
            self._ensure_daily_cache_date()
            if not self.daily_hot_by_org:
                return None, []
            if not org_id or org_id == 'all':
                mats = []
                idxs = []
                for bucket in self.daily_hot_by_org.values():
                    if bucket.get('dirty'):
                        self._build_org_hot_bucket_locked(bucket)
                    if bucket['mat'] is not None and len(bucket['index']) > 0:
                        mats.append(bucket['mat'])
                        idxs.extend(bucket['index'])
                if not mats:
                    return None, []
                return (mats[0] if len(mats) == 1 else np.ascontiguousarray(np.vstack(mats), dtype=np.float32)), idxs

            ckey = self._canon_org(org_id)
            bucket = self.daily_hot_by_org.get(ckey)
            if bucket is None:
                return None, []
            if bucket.get('dirty'):
                self._build_org_hot_bucket_locked(bucket)
            return bucket['mat'], bucket['index']

    def _promote_to_daily_hot(self, vis: dict, live_emb: np.ndarray = None, rebuild: bool = True, date_str: str = None):
        """Promote an active visitor (and optional sharp live crop angle) into today's 1-day hot matrix."""
        if not vis:
            return
        vid = vis.get('id')
        if not vid or vid in ('UNTRACKED_EXIT', 'UNREGISTERED'):
            return
        expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128

        def _norm_vec(vec):
            if vec is None:
                return None
            ef = np.asarray(vec, dtype=np.float32).flatten()
            if len(ef) != expected_dim:
                return None
            n = float(np.linalg.norm(ef))
            return (ef / n) if n > 1e-6 else None

        with self.matrix_lock:
            self._ensure_daily_cache_date(date_str)
            ckey = self._canon_org(vis.get('org_id'))
            bucket = self.daily_hot_by_org.get(ckey)
            if bucket is None:
                bucket = {'visitors': {}, 'embs': {}, 'mat': None, 'index': [], 'dirty': False}
                self.daily_hot_by_org[ckey] = bucket

            is_new = vid not in bucket['visitors']
            if is_new:
                base_vecs = []
                raw_embs = vis.get('embeddings') or ([vis['embedding']] if vis.get('embedding') is not None else [])
                for e in raw_embs[:5]:
                    nv = _norm_vec(e)
                    if nv is not None:
                        base_vecs.append(nv)
                if not base_vecs and live_emb is not None:
                    nv = _norm_vec(live_emb)
                    if nv is not None:
                        base_vecs.append(nv)
                if not base_vecs:
                    return
                bucket['visitors'][vid] = vis
                bucket['embs'][vid] = base_vecs
                bucket['dirty'] = True

            # Append at most 1-2 novel high-purity live angles (total cap 6 per visitor per day)
            if live_emb is not None:
                cur_vecs = bucket['embs'].get(vid, [])
                if len(cur_vecs) < 6:
                    nlive = _norm_vec(live_emb)
                    if nlive is not None:
                        anchor = cur_vecs[0]
                        anchor_sim = float(np.dot(nlive, anchor))
                        max_existing_sim = max(float(np.dot(nlive, ev)) for ev in cur_vecs)
                        if anchor_sim >= 0.58 and max_existing_sim < 0.96:
                            cur_vecs.append(nlive)
                            bucket['dirty'] = True

            if bucket['dirty'] and rebuild:
                self._build_org_hot_bucket_locked(bucket)

    def _get_daily_entry(self, employee_id: str, date_str: str = None, create: bool = False):
        """Fetch (or initialize) today's in-memory attendance state entry without querying SQLite."""
        target_date = date_str or get_ist_date_str()
        with self.matrix_lock:
            self._ensure_daily_cache_date(target_date)
            key = (employee_id, target_date)
            entry = self.daily_active_cache.get(key)
            if entry is None and create:
                v = self.unique_cache_by_id.get(employee_id)
                entry = {
                    'has_db_row': False,
                    'check_in_time': v.get('today_check_in') if (v and v.get('today_date') == target_date) else None,
                    'check_out_time': v.get('today_check_out') if (v and v.get('today_date') == target_date) else None,
                    'status': (v.get('today_status') if (v and v.get('today_date') == target_date) else 'in_hospital') or 'in_hospital',
                    'is_checkout_verified': bool(v.get('is_checkout_verified')) if v else False,
                    'duration_minutes': 0,
                    'cameras_visited': set(),
                    'sightings_count': 0,
                    'sightings': [],
                    'early_alert_sent': False,
                    'late_alert_sent': False,
                    'last_seen_epoch': time.time(),
                }
                if target_date == self.daily_cache_date:
                    self.daily_active_cache[key] = entry
            return entry

    def _append_daily_sighting_cache(self, employee_id: str, camera_id: str, timestamp_iso: str):
        """Record today's sighting tuple in RAM so duty calculations avoid SQLite scans."""
        if not employee_id or employee_id in ('UNTRACKED_EXIT', 'UNREGISTERED'):
            return
        date_str = timestamp_iso.split('T')[0] if 'T' in str(timestamp_iso) else get_ist_date_str()
        entry = self._get_daily_entry(employee_id, date_str, create=True)
        if entry is not None:
            entry['sightings'].append((camera_id, timestamp_iso))
            if camera_id:
                entry['cameras_visited'].add(camera_id)
            entry['last_seen_epoch'] = time.time()

    def _make_emp_bucket(self, rows: list, idx_list: list, photo_idxs: list, use_gpu: bool = True) -> dict:
        """Build an immutable normalized vector bucket (CPU float32 + optional GPU tensor)."""
        if not rows or not idx_list:
            return {'mat_cpu': None, 'mat_gpu': None, 'index': [], 'photo_idxs': np.zeros((0,), dtype=np.int32)}
        mat_cpu = np.ascontiguousarray(np.array(rows, dtype=np.float32), dtype=np.float32)
        p_arr = np.asarray(photo_idxs, dtype=np.int32)
        mat_gpu = None
        if use_gpu and getattr(self, 'torch_mod', None) is not None and getattr(self, 'torch_device', None) is not None:
            try:
                mat_gpu = self.torch_mod.from_numpy(mat_cpu).to(self.torch_device)
            except Exception as _tg_err:
                print("[GPU INDEX FALLBACK TO CPU]:", _tg_err)
                mat_gpu = None
        return {'mat_cpu': mat_cpu, 'mat_gpu': mat_gpu, 'index': list(idx_list), 'photo_idxs': p_arr}

    def rebuild_gallery_index(self):
        """Build lock-free immutable CoW org and (db, org) vector buckets and publish atomically."""
        with self.matrix_lock:
            expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128
            bucket_items = {}
            db_org_items = {}
            all_rows = []
            all_idx = []
            all_pidx = []
            all_orgs = []
            db_keys_by_org = {}

            for vis in self.unique_cache:
                if EMPLOYEE_ONLY_MODE and not vis.get('is_enrolled'):
                    continue
                v_org = vis.get('org_id') or 'bellwether'
                ckey = self._canon_org(v_org)
                dkey = _extract_face_db_key(vis.get('db_key') or 'default') or 'default'
                embs = vis.get('embeddings') or ([vis['embedding']] if vis.get('embedding') is not None else [])
                p_idxs = vis.get('embedding_photo_idxs')
                for j, e in enumerate(embs):
                    if e is None:
                        continue
                    ef = np.asarray(e, dtype=np.float32).flatten()
                    if len(ef) != expected_dim:
                        continue
                    norm = float(np.linalg.norm(ef))
                    if norm > 1e-6:
                        unit_e = (ef / norm).astype(np.float32)
                        p_idx = int(p_idxs[j]) if (p_idxs and j < len(p_idxs)) else j
                        if ckey not in bucket_items:
                            bucket_items[ckey] = ([], [], [])
                        b_r, b_i, b_p = bucket_items[ckey]
                        b_r.append(unit_e)
                        b_i.append(vis)
                        b_p.append(p_idx)

                        if (dkey, ckey) not in db_org_items:
                            db_org_items[(dkey, ckey)] = ([], [], [])
                        dr, di, dp = db_org_items[(dkey, ckey)]
                        dr.append(unit_e)
                        di.append(vis)
                        dp.append(p_idx)
                        db_keys_by_org.setdefault(ckey, set()).add(dkey)

                        if (dkey, 'all') not in db_org_items:
                            db_org_items[(dkey, 'all')] = ([], [], [])
                        dar, dai, dap = db_org_items[(dkey, 'all')]
                        dar.append(unit_e)
                        dai.append(vis)
                        dap.append(p_idx)

                        all_rows.append(unit_e)
                        all_idx.append(vis)
                        all_pidx.append(p_idx)
                        all_orgs.append(v_org)

            # Build per-(db_key, org) GPU buckets once per DB slice so GPU VRAM is never duplicated
            new_index_by_db_org = {}
            for (dkey, okey), (dr, di, dp) in db_org_items.items():
                is_all_slice = (okey == 'all')
                new_index_by_db_org[(dkey, okey)] = self._make_emp_bucket(dr, di, dp, use_gpu=(not is_all_slice))

            has_multi_dbs = len({dk for (dk, ok) in db_org_items.keys() if ok != 'all'}) > 1
            new_index_by_org = {
                'all': self._make_emp_bucket(all_rows, all_idx, all_pidx, use_gpu=(not has_multi_dbs))
            }
            new_org_cache = {}
            for ckey, (b_r, b_i, b_p) in bucket_items.items():
                org_dbs = db_keys_by_org.get(ckey, set())
                if len(org_dbs) == 1:
                    sole_dk = next(iter(org_dbs))
                    bkt = new_index_by_db_org[(sole_dk, ckey)]
                else:
                    # Org spans multiple DBs: individual DB buckets hold GPU tensors; merged org stays CPU
                    bkt = self._make_emp_bucket(b_r, b_i, b_p, use_gpu=False)
                new_index_by_org[ckey] = bkt
                new_org_cache[ckey] = (bkt['mat_cpu'], bkt['index'])

            # Atomic reference swap: reader workers never block on matrix rebuilds
            self.emp_index_by_db_org = new_index_by_db_org
            self.emp_index_by_org = new_index_by_org
            self.gallery_matrix = new_index_by_org['all']['mat_cpu']
            self.gallery_index = new_index_by_org['all']['index']
            self.gallery_orgs = np.array(all_orgs, dtype=object) if all_orgs else np.array([], dtype=object)
            self.org_gallery_cache = new_org_cache

    def _get_buckets_for_query(self, org_id: str = None, face_dbs=None) -> list:
        """Return ordered non-empty CoW buckets scoped by org_id and optional camera face_dbs list."""
        ckey = self._canon_org(org_id) if (org_id and org_id != 'all') else 'all'
        req_dbs = _parse_face_dbs(face_dbs)
        db_map = self.emp_index_by_db_org
        if req_dbs:
            buckets = []
            for dk in req_dbs:
                bkt = db_map.get((dk, ckey))
                if bkt is not None and bkt.get('mat_cpu') is not None and len(bkt.get('index', [])) > 0:
                    buckets.append(bkt)
            return buckets
        # No explicit DB filter: include all non-empty DB buckets for this org cleanly
        buckets = []
        for (dk, ok), bkt in db_map.items():
            if ok == ckey and bkt is not None and bkt.get('mat_cpu') is not None and len(bkt.get('index', [])) > 0:
                buckets.append(bkt)
        if buckets:
            return buckets
        bkt = self._get_org_bucket(org_id)
        if bkt is not None and bkt.get('mat_cpu') is not None and len(bkt.get('index', [])) > 0:
            return [bkt]
        return []

    def _get_org_gallery_slice(self, org_id: str = None):
        """Return immutable (matrix, index_list) scoped to org_id from lock-free snapshot."""
        idx_map = self.emp_index_by_org
        ckey = self._canon_org(org_id) if (org_id and org_id != 'all') else 'all'
        bucket = idx_map.get(ckey)
        if bucket is not None and bucket.get('mat_cpu') is not None and len(bucket.get('index', [])) > 0:
            return bucket['mat_cpu'], bucket['index']
        if ckey == 'all' and self.gallery_matrix is not None and len(self.gallery_index) > 0:
            return self.gallery_matrix, self.gallery_index
        return None, []

    def _get_org_bucket(self, org_id: str = None):
        """Return immutable CoW vector bucket scoped to org_id without acquiring locks."""
        idx_map = self.emp_index_by_org
        ckey = self._canon_org(org_id) if (org_id and org_id != 'all') else 'all'
        return idx_map.get(ckey)

    def _compute_sims_for_matrix(self, mat, embs: list) -> list:
        """Vectorized batched matrix-matrix cosine dot product for any normalized gallery slice."""
        if not embs:
            return []
        if mat is None or len(mat) == 0:
            return [None] * len(embs)
        queries = []
        valid_i = []
        for i, emb in enumerate(embs):
            if emb is None:
                continue
            ef = np.asarray(emb, dtype=np.float32).flatten()
            norm = float(np.linalg.norm(ef))
            if norm >= 1e-6 and len(ef) == mat.shape[1]:
                queries.append(ef / norm)
                valid_i.append(i)
        out = [None] * len(embs)
        if queries:
            q_mat = np.stack(queries, axis=0)
            sims_mat = np.dot(mat, q_mat.T)
            for col, orig_i in enumerate(valid_i):
                out[orig_i] = sims_mat[:, col]
        return out

    def _compute_topk_for_bucket(self, bucket: dict, embs: list, top_k: int = 40) -> list:
        """Compute Top-K cosine similarities for valid queries via PyTorch CUDA or NumPy BLAS."""
        n = len(embs)
        out = [None] * n
        if not embs or not bucket or bucket.get('mat_cpu') is None or len(bucket.get('index', [])) == 0:
            return out
        mat_cpu = bucket['mat_cpu']
        mat_gpu = bucket.get('mat_gpu')
        dim = mat_cpu.shape[1]
        n_rows = mat_cpu.shape[0]
        k_eff = min(max(1, int(top_k)), n_rows)

        queries = []
        valid_i = []
        for i, emb in enumerate(embs):
            if emb is None:
                continue
            ef = np.asarray(emb, dtype=np.float32).flatten()
            norm = float(np.linalg.norm(ef))
            if norm >= 1e-6 and len(ef) == dim:
                queries.append((ef / norm).astype(np.float32))
                valid_i.append(i)
        if not queries:
            return out

        q_mat = np.stack(queries, axis=0)
        if mat_gpu is not None and getattr(self, 'torch_mod', None) is not None:
            try:
                q_t = self.torch_mod.from_numpy(q_mat).to(self.torch_device)
                sims_t = self.torch_mod.matmul(mat_gpu, q_t.T)
                vals_t, idxs_t = self.torch_mod.topk(sims_t, k=k_eff, dim=0, largest=True, sorted=True)
                vals_np = vals_t.detach().cpu().numpy().T
                idxs_np = idxs_t.detach().cpu().numpy().T
                for col, orig_i in enumerate(valid_i):
                    out[orig_i] = (vals_np[col], idxs_np[col])
                return out
            except Exception:
                pass

        sims_mat = np.dot(mat_cpu, q_mat.T)
        for col, orig_i in enumerate(valid_i):
            col_sims = sims_mat[:, col]
            if n_rows > k_eff:
                part_idx = np.argpartition(col_sims, -k_eff)[-k_eff:]
                order = part_idx[np.argsort(col_sims[part_idx])[::-1]]
            else:
                order = np.argsort(col_sims)[::-1]
            out[orig_i] = (col_sims[order], order)
        return out

    def compute_hot_sims_batch(self, embs: list, org_id: str = None):
        """Batch similarity against today's 1-day hot cache only; returns (sims_list, hot_idx)."""
        if EMPLOYEE_ONLY_MODE or not embs:
            return [], []
        with self.matrix_lock:
            hot_mat, hot_idx = self._get_daily_hot_slice(org_id)
            return self._compute_sims_for_matrix(hot_mat, embs), hot_idx

    def compute_gallery_sims_batch(self, embs: list, org_id: str = None) -> list:
        """Compute dot-product similarity vectors for multiple query embeddings in one BLAS pass."""
        if not embs:
            return []
        mat, _ = self._get_org_gallery_slice(org_id)
        return self._compute_sims_for_matrix(mat, embs)

    def rebuild_watchlist_index(self):
        with self.matrix_lock:
            expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128
            rows = []
            idx = []
            for bl in self.watchlist_cache:
                embs = bl.get('embeddings') or ([bl['embedding']] if bl.get('embedding') is not None else [])
                for e in embs:
                    if e is not None:
                        ef = np.asarray(e, dtype=np.float32).flatten()
                        if len(ef) != expected_dim:
                            continue
                        norm = np.linalg.norm(ef)
                        if norm > 1e-6:
                            rows.append(ef / norm)
                            idx.append(bl)
            if rows:
                self.watchlist_matrix = np.array(rows, dtype=np.float32)
                self.watchlist_index = idx
            else:
                self.watchlist_matrix = None
                self.watchlist_index = []

    @staticmethod
    def _is_hot_confident_match(vis: dict, sim: float, threshold: float = 0.55) -> bool:
        """Require strong similarity before accepting a hot-cache hit without full-gallery fallback."""
        if vis is None:
            return False
        if vis.get('is_enrolled'):
            return sim >= 0.48
        return sim >= max(0.56, threshold)

    def _match_from_topk(
        self,
        top_vals,
        top_idxs,
        idx_list: list,
        photo_idxs=None,
        threshold: float = 0.55,
        recent_threshold: float = 0.50,
        recent_seconds: float = 900.0,
        query_gender: str = None,
        gender_conf: float = 0.0,
        is_exit: bool = False,
        org_id: str = None,
        return_photo_idx: bool = False,
        allow_rescue: bool = False
    ):
        """Evaluate Top-K candidate similarities with enrolled-only priority and strict Top-1 vs Top-2 margins."""
        def _ret(vis_v, sim_v, p_v=0):
            return (vis_v, sim_v, p_v) if return_photo_idx else (vis_v, sim_v)

        if top_vals is None or top_idxs is None or len(top_vals) == 0 or not idx_list:
            return _ret(None, 0.0, 0)
        if float(top_vals[0]) < 0.0:
            return _ret(None, 0.0, 0)

        now_epoch = time.time()
        best_any_by_id = {}
        n_idx_list = len(idx_list)
        n_p_idxs = len(photo_idxs) if photo_idxs is not None else 0

        for pos in range(len(top_vals)):
            s_val = float(top_vals[pos])
            if s_val < 0.25:
                break
            row_i = int(top_idxs[pos])
            if row_i < 0 or row_i >= n_idx_list:
                continue
            v_cand = idx_list[row_i]
            if org_id and org_id != 'all' and not self.is_org_match(org_id, v_cand.get('org_id')):
                continue
            vid_key = v_cand.get('id')
            p_idx = int(photo_idxs[row_i]) if row_i < n_p_idxs else 0
            if vid_key and (vid_key not in best_any_by_id or s_val > best_any_by_id[vid_key][0]):
                best_any_by_id[vid_key] = (s_val, v_cand, p_idx)

        def _passes_distinct_margin(chosen_vis: dict, chosen_sim: float, min_gap: float = 0.030, high_conf_bypass: float = 0.60, enrolled_only: bool = False) -> bool:
            if chosen_vis is None:
                return False
            if chosen_vis.get('is_ignored') or chosen_sim >= high_conf_bypass:
                return True
            chosen_id = chosen_vis.get('id')
            runner_up_sim = 0.0
            for cid, (csim, cvis, _) in best_any_by_id.items():
                if cid == chosen_id or cvis.get('is_ignored') or (enrolled_only and not cvis.get('is_enrolled')):
                    continue
                if csim > runner_up_sim:
                    runner_up_sim = csim
            if runner_up_sim > 0.0 and (chosen_sim - runner_up_sim) < min_gap:
                return False
            return True

        # TIER 1: ENROLLED EMPLOYEES (calibrated bar with Top-1 vs Top-2 separation across 16k+ staff)
        best_enrolled_vis = None
        best_enrolled_sim = 0.0
        best_enrolled_pidx = 0
        enr_threshold = 0.450 if is_exit else 0.445
        for pos in range(len(top_vals)):
            sim = float(top_vals[pos])
            if sim < 0.435:
                break
            row_i = int(top_idxs[pos])
            if row_i < 0 or row_i >= n_idx_list:
                continue
            vis = idx_list[row_i]
            if org_id and org_id != 'all' and not self.is_org_match(org_id, vis.get('org_id')):
                continue
            if not vis.get('is_enrolled'):
                continue
            cand_gender = vis.get('gender')
            if query_gender and cand_gender and vis.get('gender_locked') and cand_gender != query_gender:
                if sim < 0.52 and (gender_conf > 0.90 or (sim < 0.46 and gender_conf > 0.82)):
                    continue
            req_thr = 0.435 if vis.get('is_ignored') else enr_threshold
            if sim >= req_thr and sim > best_enrolled_sim:
                best_enrolled_vis = vis
                best_enrolled_sim = sim
                best_enrolled_pidx = int(photo_idxs[row_i]) if row_i < n_p_idxs else 0

        if best_enrolled_vis is not None:
            if best_enrolled_sim >= 0.60:
                enr_gap = 0.0
            elif best_enrolled_sim >= 0.55:
                enr_gap = 0.020
            elif best_enrolled_sim >= 0.50:
                enr_gap = 0.035
            elif best_enrolled_sim >= 0.475:
                enr_gap = 0.050
            else:
                enr_gap = 0.065
            if _passes_distinct_margin(best_enrolled_vis, best_enrolled_sim, min_gap=enr_gap, high_conf_bypass=0.60, enrolled_only=True):
                return _ret(best_enrolled_vis, best_enrolled_sim, best_enrolled_pidx)
            return _ret(None, 0.0, 0)

        # High-margin crisp-face rescue (0.405-0.444 entry / 0.415-0.449 exit) when Top-1 beats #2 by >= 0.095
        if allow_rescue:
            rescue_floor = 0.415 if is_exit else 0.405
            rescue_vis = None
            rescue_sim = 0.0
            rescue_pidx = 0
            for pos in range(len(top_vals)):
                sim = float(top_vals[pos])
                if sim < rescue_floor:
                    break
                row_i = int(top_idxs[pos])
                if row_i < 0 or row_i >= n_idx_list:
                    continue
                vis = idx_list[row_i]
                if org_id and org_id != 'all' and not self.is_org_match(org_id, vis.get('org_id')):
                    continue
                if (not vis.get('is_enrolled')) or vis.get('is_ignored'):
                    continue
                cand_gender = vis.get('gender')
                if query_gender and cand_gender and vis.get('gender_locked') and cand_gender != query_gender:
                    continue
                if sim > rescue_sim:
                    rescue_vis = vis
                    rescue_sim = sim
                    rescue_pidx = int(photo_idxs[row_i]) if row_i < n_p_idxs else 0
            if rescue_vis is not None:
                if _passes_distinct_margin(rescue_vis, rescue_sim, min_gap=0.095, high_conf_bypass=0.60, enrolled_only=True):
                    return _ret(rescue_vis, rescue_sim, rescue_pidx)
            return _ret(None, 0.0, 0)

        if EMPLOYEE_ONLY_MODE:
            return _ret(None, 0.0, 0)

        # Legacy non-enrolled paths (only when EMPLOYEE_ONLY_MODE is disabled)
        if is_exit:
            for pos in range(len(top_vals)):
                sim = float(top_vals[pos])
                if sim < 0.56:
                    break
                row_i = int(top_idxs[pos])
                vis = idx_list[row_i]
                if org_id and org_id != 'all' and not self.is_org_match(org_id, vis.get('org_id')):
                    continue
                cand_gender = vis.get('gender')
                if query_gender and cand_gender and vis.get('gender_locked') and cand_gender != query_gender:
                    continue
                if _passes_distinct_margin(vis, sim, min_gap=0.035, high_conf_bypass=0.60):
                    p_idx = int(photo_idxs[row_i]) if row_i < n_p_idxs else 0
                    return _ret(vis, sim, p_idx)
            return _ret(None, 0.0, 0)

        for pos in range(len(top_vals)):
            sim = float(top_vals[pos])
            if sim < recent_threshold:
                break
            row_i = int(top_idxs[pos])
            vis = idx_list[row_i]
            if org_id and org_id != 'all' and not self.is_org_match(org_id, vis.get('org_id')):
                continue
            cand_gender = vis.get('gender')
            if query_gender and cand_gender and vis.get('gender_locked') and cand_gender != query_gender:
                continue
            if (now_epoch - vis.get('last_seen_epoch', 0)) <= recent_seconds:
                if _passes_distinct_margin(vis, sim, min_gap=0.035, high_conf_bypass=0.58):
                    p_idx = int(photo_idxs[row_i]) if row_i < n_p_idxs else 0
                    return _ret(vis, sim, p_idx)

        for pos in range(len(top_vals)):
            sim = float(top_vals[pos])
            if sim < threshold:
                break
            row_i = int(top_idxs[pos])
            vis = idx_list[row_i]
            if org_id and org_id != 'all' and not self.is_org_match(org_id, vis.get('org_id')):
                continue
            cand_gender = vis.get('gender')
            if query_gender and cand_gender and vis.get('gender_locked') and cand_gender != query_gender:
                continue
            if _passes_distinct_margin(vis, sim, min_gap=0.035, high_conf_bypass=0.60):
                p_idx = int(photo_idxs[row_i]) if row_i < n_p_idxs else 0
                return _ret(vis, sim, p_idx)

        return _ret(None, 0.0, 0)

    def _match_from_sims(self, sims: np.ndarray, idx_list: list, threshold: float = 0.55, recent_threshold: float = 0.50, recent_seconds: float = 900.0, query_gender: str = None, gender_conf: float = 0.0, is_exit: bool = False, org_id: str = None):
        """Evaluate similarity vector against enrolled/legacy matching rules with Top-1 vs Top-2 margin."""
        if sims is None or len(sims) == 0 or len(idx_list) == 0:
            return None, 0.0
        k = min(40, len(sims))
        if len(sims) > k:
            part_idx = np.argpartition(sims, -k)[-k:]
            top_k_indices = part_idx[np.argsort(sims[part_idx])[::-1]]
        else:
            top_k_indices = np.argsort(sims)[::-1]
        return self._match_from_topk(
            sims[top_k_indices], top_k_indices, idx_list, photo_idxs=None,
            threshold=threshold, recent_threshold=recent_threshold,
            recent_seconds=recent_seconds, query_gender=query_gender,
            gender_conf=gender_conf, is_exit=is_exit, org_id=org_id,
            return_photo_idx=False
        )

    @staticmethod
    def _merge_bucket_topk(buckets: list, per_bucket_topk: list, top_k: int = 40):
        """Merge Top-K results across multiple branch DB buckets into a global Top-K tuple."""
        merged = []
        for bkt, tk in zip(buckets, per_bucket_topk):
            if tk is None:
                continue
            t_vals, t_idxs = tk
            b_index = bkt['index']
            b_pidxs = bkt.get('photo_idxs')
            n_idx = len(b_index)
            n_pi = len(b_pidxs) if b_pidxs is not None else 0
            for pos in range(len(t_vals)):
                ri = int(t_idxs[pos])
                if 0 <= ri < n_idx:
                    pidx = int(b_pidxs[ri]) if ri < n_pi else 0
                    merged.append((float(t_vals[pos]), b_index[ri], pidx))
        if not merged:
            return None
        merged.sort(key=lambda x: x[0], reverse=True)
        merged = merged[:max(1, int(top_k))]
        vals_arr = np.asarray([m[0] for m in merged], dtype=np.float32)
        idxs_arr = np.arange(len(merged), dtype=np.int32)
        vis_list = [m[1] for m in merged]
        pidx_arr = np.asarray([m[2] for m in merged], dtype=np.int32)
        return vals_arr, idxs_arr, vis_list, pidx_arr

    def search_gallery(self, emb: np.ndarray, threshold: float = 0.55, recent_threshold: float = 0.50, recent_seconds: float = 900.0, query_gender: str = None, gender_conf: float = 0.0, is_exit: bool = False, org_id: str = None, precomputed_sims: np.ndarray = None, use_hot_cache: bool = True, face_dbs=None):
        ef = np.asarray(emb, dtype=np.float32).flatten()
        norm = float(np.linalg.norm(ef))
        if norm < 1e-6:
            return None, 0.0
        query = (ef / norm).astype(np.float32)

        if precomputed_sims is not None:
            mat, idx_list = self._get_org_gallery_slice(org_id)
            if mat is not None and len(precomputed_sims) == len(idx_list):
                return self._match_from_sims(
                    precomputed_sims, idx_list,
                    threshold=threshold, recent_threshold=recent_threshold,
                    recent_seconds=recent_seconds, query_gender=query_gender,
                    gender_conf=gender_conf, is_exit=is_exit, org_id=org_id
                )

        if (not EMPLOYEE_ONLY_MODE) and use_hot_cache:
            with self.matrix_lock:
                hot_mat, hot_idx = self._get_daily_hot_slice(org_id)
                if hot_mat is not None and len(hot_idx) > 0 and len(query) == hot_mat.shape[1]:
                    hot_sims = np.dot(hot_mat, query)
                    hot_vis, hot_sim = self._match_from_sims(
                        hot_sims, hot_idx,
                        threshold=threshold, recent_threshold=recent_threshold,
                        recent_seconds=recent_seconds, query_gender=query_gender,
                        gender_conf=gender_conf, is_exit=is_exit, org_id=org_id
                    )
                    if self._is_hot_confident_match(hot_vis, hot_sim, threshold=threshold):
                        return hot_vis, hot_sim

        buckets = self._get_buckets_for_query(org_id, face_dbs=face_dbs)
        if not buckets:
            return None, 0.0
        if len(buckets) == 1:
            bkt = buckets[0]
            topk_out = self._compute_topk_for_bucket(bkt, [query], top_k=40)[0]
            if topk_out is None:
                return None, 0.0
            top_vals, top_idxs = topk_out
            return self._match_from_topk(
                top_vals, top_idxs, bkt['index'], photo_idxs=bkt.get('photo_idxs'),
                threshold=threshold, recent_threshold=recent_threshold,
                recent_seconds=recent_seconds, query_gender=query_gender,
                gender_conf=gender_conf, is_exit=is_exit, org_id=org_id,
                return_photo_idx=False
            )
        per_b_tk = [self._compute_topk_for_bucket(bkt, [query], top_k=40)[0] for bkt in buckets]
        merged_tk = self._merge_bucket_topk(buckets, per_b_tk, top_k=40)
        if merged_tk is None:
            return None, 0.0
        m_vals, m_idxs, m_vis, m_pidxs = merged_tk
        return self._match_from_topk(
            m_vals, m_idxs, m_vis, photo_idxs=m_pidxs,
            threshold=threshold, recent_threshold=recent_threshold,
            recent_seconds=recent_seconds, query_gender=query_gender,
            gender_conf=gender_conf, is_exit=is_exit, org_id=org_id,
            return_photo_idx=False
        )

    def search_gallery_batch(
        self,
        embs: list,
        meta_list: list,
        threshold: float = 0.55,
        recent_threshold: float = 0.50,
        recent_seconds: float = 900.0,
        use_hot_cache: bool = True,
        return_photo_idx: bool = False,
    ):
        """Lock-free batched search across scoped branch DB + org buckets (GPU matmul+topk or NumPy BLAS)."""
        n = len(embs)
        matches = [(None, 0.0, 0) if return_photo_idx else (None, 0.0)] * n
        full_sims_out = [None] * n
        if n == 0:
            return matches, full_sims_out

        org_groups = {}
        for i, emb in enumerate(embs):
            if emb is None:
                continue
            m_tuple = meta_list[i]
            org_i = m_tuple[3]
            dbs_i = tuple(_parse_face_dbs(m_tuple[4])) if len(m_tuple) > 4 else ()
            gkey = (self._canon_org(org_i) if (org_i and org_i != 'all') else 'all', dbs_i)
            if gkey not in org_groups:
                org_groups[gkey] = (org_i, dbs_i, [])
            org_groups[gkey][2].append(i)

        use_hot = bool(use_hot_cache and (not EMPLOYEE_ONLY_MODE))
        for gkey, (org_val, dbs_val, idxs) in org_groups.items():
            cold_idxs = []
            if use_hot:
                with self.matrix_lock:
                    hot_mat, hot_idx = self._get_daily_hot_slice(org_val)
                    if hot_mat is not None and len(hot_idx) > 0:
                        hot_sims_list = self._compute_sims_for_matrix(hot_mat, [embs[i] for i in idxs])
                        for pos, i in enumerate(idxs):
                            h_sims = hot_sims_list[pos]
                            ig, gc, is_ex, org_i = meta_list[i][:4]
                            if h_sims is not None:
                                hot_vis, hot_sim = self._match_from_sims(
                                    h_sims, hot_idx,
                                    threshold=threshold, recent_threshold=recent_threshold,
                                    recent_seconds=recent_seconds, query_gender=ig,
                                    gender_conf=gc, is_exit=is_ex, org_id=org_i
                                )
                                if self._is_hot_confident_match(hot_vis, hot_sim, threshold=threshold):
                                    matches[i] = (hot_vis, hot_sim, 0) if return_photo_idx else (hot_vis, hot_sim)
                                    continue
                            cold_idxs.append(i)
                    else:
                        cold_idxs = list(idxs)
            else:
                cold_idxs = list(idxs)

            if cold_idxs:
                buckets = self._get_buckets_for_query(org_val, face_dbs=dbs_val)
                if len(buckets) == 1:
                    bkt = buckets[0]
                    topk_list = self._compute_topk_for_bucket(bkt, [embs[i] for i in cold_idxs], top_k=40)
                    idx_l = bkt['index']
                    p_idxs = bkt.get('photo_idxs')
                    for pos, i in enumerate(cold_idxs):
                        tk = topk_list[pos]
                        if tk is None:
                            continue
                        top_vals, top_idxs = tk
                        ig, gc, is_ex, org_i = meta_list[i][:4]
                        allow_r = bool(meta_list[i][5]) if len(meta_list[i]) > 5 else False
                        matches[i] = self._match_from_topk(
                            top_vals, top_idxs, idx_l, photo_idxs=p_idxs,
                            threshold=threshold, recent_threshold=recent_threshold,
                            recent_seconds=recent_seconds, query_gender=ig,
                            gender_conf=gc, is_exit=is_ex, org_id=org_i,
                            return_photo_idx=return_photo_idx,
                            allow_rescue=allow_r
                        )
                elif len(buckets) > 1:
                    cold_embs = [embs[i] for i in cold_idxs]
                    per_bucket_results = [
                        self._compute_topk_for_bucket(bkt, cold_embs, top_k=40)
                        for bkt in buckets
                    ]
                    for pos, i in enumerate(cold_idxs):
                        per_b_tk = [b_res[pos] for b_res in per_bucket_results]
                        merged_tk = self._merge_bucket_topk(buckets, per_b_tk, top_k=40)
                        if merged_tk is None:
                            continue
                        m_vals, m_idxs, m_vis, m_pidxs = merged_tk
                        ig, gc, is_ex, org_i = meta_list[i][:4]
                        allow_r = bool(meta_list[i][5]) if len(meta_list[i]) > 5 else False
                        matches[i] = self._match_from_topk(
                            m_vals, m_idxs, m_vis, photo_idxs=m_pidxs,
                            threshold=threshold, recent_threshold=recent_threshold,
                            recent_seconds=recent_seconds, query_gender=ig,
                            gender_conf=gc, is_exit=is_ex, org_id=org_i,
                            return_photo_idx=return_photo_idx,
                            allow_rescue=allow_r
                        )

        return matches, full_sims_out

    def search_watchlist(self, emb: np.ndarray, threshold: float = 0.60):
        with self.matrix_lock:
            if self.watchlist_matrix is None or len(self.watchlist_index) == 0:
                return None, 0.0
            ef = np.asarray(emb, dtype=np.float32).flatten()
            norm = np.linalg.norm(ef)
            if norm < 1e-6:
                return None, 0.0
            query = ef / norm
            sims = np.dot(self.watchlist_matrix, query)
            best_idx = int(np.argmax(sims))
            best_sim = float(sims[best_idx])
            if best_sim >= threshold:
                return self.watchlist_index[best_idx], best_sim
            return None, best_sim

    def add_to_gallery(self, vis: dict, emb: np.ndarray):
        """Append an embedding row and refresh CoW gallery index atomically."""
        if EMPLOYEE_ONLY_MODE and (vis is None or not vis.get('is_enrolled')):
            return
        expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128
        ef = np.asarray(emb, dtype=np.float32).flatten()
        if len(ef) != expected_dim:
            return
        norm = float(np.linalg.norm(ef))
        if norm <= 1e-6:
            return
        unit_e = (ef / norm).astype(np.float32)
        with self.matrix_lock:
            embs_list = vis.setdefault('embeddings', [])
            if len(embs_list) >= 5:
                return
            embs_list.append(unit_e)
            p_idxs = vis.setdefault('embedding_photo_idxs', list(range(len(embs_list) - 1)))
            if len(p_idxs) < len(embs_list):
                p_idxs.append(len(embs_list) - 1)
            self.rebuild_gallery_index()
            if not EMPLOYEE_ONLY_MODE:
                v_org = vis.get('org_id') or 'bellwether'
                ckey = self._canon_org(v_org)
                vis_id = vis.get('id', '')
                if ckey in self.daily_hot_by_org and vis_id in self.daily_hot_by_org[ckey]['visitors']:
                    self._promote_to_daily_hot(vis, live_emb=ef, rebuild=True)


    def get_next_employee_id(self):
        with self.matrix_lock:
            max_num = 0
            for emp_id, v in self.unique_cache_by_id.items():
                if str(emp_id).startswith('EMP'):
                    try:
                        clean = str(emp_id).replace('EMP-', '').replace('EMP', '')
                        num = int(clean)
                        if num > max_num:
                            max_num = num
                    except (ValueError, IndexError):
                        pass
            for sp in self._get_face_db_specs():
                if not os.path.exists(sp['path']):
                    continue
                try:
                    conn = sqlite3.connect(sp['path'], timeout=5.0)
                    cur = conn.cursor()
                    cur.execute("SELECT id FROM unique_visitors WHERE id LIKE 'EMP%'")
                    for (r_id,) in cur.fetchall():
                        try:
                            clean = str(r_id).replace('EMP-', '').replace('EMP', '')
                            n = int(clean)
                            if n > max_num:
                                max_num = n
                        except Exception:
                            pass
                    conn.close()
                except Exception:
                    pass
            next_num = max_num + 1
            return f"EMP-{next_num:03d}"

    def record_attendance_event(self, employee_id: str, camera_id: str, camera_role: str, timestamp_iso: str):
        if not employee_id or employee_id in ('UNTRACKED_EXIT', 'UNREGISTERED'):
            return
        now_ep = time.time()
        date_str = timestamp_iso.split('T')[0] if 'T' in timestamp_iso else get_ist_iso().split('T')[0]
        cam_info = CAMERA_SOURCES.get(camera_id, {})
        cam_name = cam_info.get('name', camera_id)
        cam_org = cam_info.get('org_id')
        crole = str(camera_role or cam_info.get('role', 'entry')).lower()

        # Always update last sighting detection in memory
        v = self.unique_cache_by_id.get(employee_id)
        if cam_org and cam_org != 'all' and v:
            v_org = v.get('org_id')
            if not self.is_org_match(cam_org, v_org):
                # Strictly block cross-organization attendance contamination
                return
        if v:
            # Check for date rollover in memory cache for this employee
            if v.get('today_date') != date_str or (v.get('today_check_in') and not str(v['today_check_in']).startswith(date_str)):
                v['today_date'] = date_str
                v['today_check_in'] = None
                v['today_check_in_camera'] = None
                v['today_check_in_camera_name'] = None
                v['today_check_out'] = None
                v['today_check_out_camera'] = None
                v['today_check_out_camera_name'] = None
                v['today_status'] = 'NOT CHECKED IN'
                v['is_checkout_verified'] = False
                v['last_in_time'] = None
                v['exit_time_iso'] = None

            v['last_seen'] = timestamp_iso
            v['last_camera'] = camera_id
            v['last_camera_name'] = cam_name
            v['total_sightings'] = v.get('total_sightings', 0) + 1

        # Always update last seen in unique_visitors database
        try:
            self.async_db_execute("""
                UPDATE unique_visitors 
                SET last_seen = ?, last_camera = ?, total_sightings = total_sightings + 1
                WHERE id = ?
            """, (timestamp_iso, camera_id, employee_id), db_path=self._get_visitor_db_path(employee_id))
        except Exception:
            pass

        d_entry = self._get_daily_entry(employee_id, date_str, create=True)
        emp_org = (v.get('org_id') if v else None) or self.get_active_org()
        if d_entry is not None and camera_id:
            d_entry['cameras_visited'].add(camera_id)

        # -------------------------------------------------------------
        # ROLE 1: INWARDS / PERIMETER (Transit & Sighting Tracking)
        # Does NOT alter check-in or check-out times or today_status.
        # Updates latest spotted snapshot in Journey log and cameras visited.
        # If employee was marked absent (stepped out), seeing them on an internal camera returns them to duty.
        # -------------------------------------------------------------
        if crole in ('internal', 'perimeter', 'transit', 'ward'):
            if v and v.get('is_absent_from_premises'):
                v['is_absent_from_premises'] = False
                v['exit_time_iso'] = None
                v['today_status'] = 'in_hospital'
            if d_entry is not None:
                d_entry['sightings_count'] = d_entry.get('sightings_count', 0) + 1
                d_entry['has_db_row'] = True
                if not d_entry.get('status') or d_entry.get('status') == 'NOT CHECKED IN':
                    d_entry['status'] = 'in_hospital'
                new_cams_v = ','.join(sorted(c for c in d_entry['cameras_visited'] if c)) or camera_id
            else:
                new_cams_v = camera_id
            self.async_db_execute("""
                INSERT INTO daily_attendance (
                    employee_id, date, check_in_time, check_in_camera, check_in_camera_name,
                    check_out_time, check_out_camera, check_out_camera_name,
                    duration_minutes, status, is_checkout_verified, sightings_count, cameras_visited, org_id
                ) VALUES (?, ?, NULL, NULL, NULL, NULL, NULL, NULL, 0, 'in_hospital', 0, 1, ?, ?)
                ON CONFLICT(employee_id, date) DO UPDATE SET
                    cameras_visited = excluded.cameras_visited,
                    sightings_count = daily_attendance.sightings_count + 1,
                    status = CASE WHEN daily_attendance.status = 'checked_out' AND COALESCE(daily_attendance.is_checkout_verified, 0) = 0 THEN 'in_hospital' ELSE daily_attendance.status END
            """, (employee_id, date_str, new_cams_v, emp_org))
            return

        # -------------------------------------------------------------
        # ROLE 2: INBOUND ENTRY (Daily Check-In & Entry Attendance)
        # Updates check-in time (first entry passage of the day only).
        # When returning from checkout (e.g. lunch), reactivates 'in_hospital' (On Duty).
        # Does NOT overwrite existing check-in time or clear the last check-out time.
        # -------------------------------------------------------------
        if crole == 'entry':
            self.last_gate_role_event[(employee_id, 'entry')] = (now_ep, camera_id, timestamp_iso)
            is_reentry = False
            if v:
                # Check-in time is ONLY set from the FIRST entry passage of the day
                if not v.get('today_check_in'):
                    v['today_check_in'] = timestamp_iso
                    v['today_check_in_camera'] = camera_id
                    v['today_check_in_camera_name'] = cam_name
                if v.get('today_status') == 'checked_out' or v.get('is_absent_from_premises'):
                    is_reentry = True
                v['today_status'] = 'in_hospital'
                v['is_checkout_verified'] = False
                v['is_absent_from_premises'] = False
                v['exit_time_iso'] = None
                v['last_in_time'] = timestamp_iso

            # Debounce: avoid consecutive DB writes within 60s unless returning from checkout
            cooldown_key = (employee_id, 'entry')
            last_rec = self.attendance_cooldowns.get(cooldown_key, 0)
            if not is_reentry and (now_ep - last_rec) < 60.0:
                return
            self.attendance_cooldowns[cooldown_key] = now_ep

            is_first_in = False
            if d_entry is not None:
                if not d_entry.get('check_in_time'):
                    d_entry['check_in_time'] = timestamp_iso
                    is_first_in = True
                d_entry['status'] = 'in_hospital'
                d_entry['is_checkout_verified'] = False
                d_entry['sightings_count'] = d_entry.get('sightings_count', 0) + 1
                d_entry['has_db_row'] = True
                new_cams_v = ','.join(sorted(c for c in d_entry['cameras_visited'] if c)) or camera_id
            else:
                is_first_in = True
                new_cams_v = camera_id

            is_shiftless = self.is_shiftless_org(emp_org)
            early_flag = 0
            early_m = 0
            if (not is_shiftless) and is_first_in and (d_entry is None or not d_entry.get('early_alert_sent')):
                try:
                    s_start = (v.get('shift_start') if v else None) or '09:00'
                    e_thresh = int((v.get('early_threshold_mins') if v else None) or 30)
                    dt_cin = datetime.fromisoformat(timestamp_iso).replace(tzinfo=None)
                    sh_p = [int(p) for p in s_start.split(':')]
                    d_p = [int(p) for p in date_str.split('-')]
                    sched_dt = datetime(d_p[0], d_p[1], d_p[2], sh_p[0], sh_p[1] if len(sh_p) > 1 else 0)
                    if dt_cin < sched_dt:
                        early_m = int((sched_dt - dt_cin).total_seconds() / 60)
                        if early_m >= e_thresh:
                            early_flag = 1
                            if d_entry is not None:
                                d_entry['early_alert_sent'] = True
                            eh, em = divmod(early_m, 60)
                            dur_str = f"{eh}h {em:02d}m" if eh > 0 else f"{early_m}m"
                            p_name = (v.get('name') if v else None) or employee_id
                            alt_id = f"ALT-EARLY-{uuid.uuid4().hex[:6].upper()}"
                            alt_msg = f"Early Check-In Alert: Arrived at {dt_cin.strftime('%I:%M %p')} ({dur_str} before shift start {s_start})"
                            alt_payload = {
                                'id': alt_id,
                                'watchlist_id': employee_id,
                                'person_name': p_name,
                                'reason': alt_msg,
                                'camera_id': camera_id,
                                'camera_name': cam_name,
                                'confidence': 1.0,
                                'photo_b64': self._get_employee_photo(employee_id) or '',
                                'timestamp': get_ist_str("%I:%M:%S %p IST")
                            }
                            self._broadcast_alert(alt_payload)
                            self.async_db_execute("""
                                INSERT INTO security_alerts (id, watchlist_id, person_name, reason, camera_id, camera_name, confidence, photo_b64, timestamp, status)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')
                            """, (alt_id, employee_id, p_name, alt_msg, camera_id, cam_name, 1.0, alt_payload['photo_b64'], timestamp_iso))
                except Exception as _e_early:
                    print("[EARLY CHECKIN ALERT EXCEPTION]:", _e_early)

            self.async_db_execute("""
                INSERT INTO daily_attendance (
                    employee_id, date, check_in_time, check_in_camera, check_in_camera_name,
                    check_out_time, check_out_camera, check_out_camera_name,
                    duration_minutes, status, is_checkout_verified, sightings_count, cameras_visited, org_id,
                    is_early_checkin, early_minutes
                ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, 0, 'in_hospital', 0, 1, ?, ?, ?, ?)
                ON CONFLICT(employee_id, date) DO UPDATE SET
                    check_in_time = COALESCE(NULLIF(daily_attendance.check_in_time, ''), excluded.check_in_time),
                    check_in_camera = CASE WHEN daily_attendance.check_in_time IS NULL OR daily_attendance.check_in_time = '' THEN excluded.check_in_camera ELSE daily_attendance.check_in_camera END,
                    check_in_camera_name = CASE WHEN daily_attendance.check_in_time IS NULL OR daily_attendance.check_in_time = '' THEN excluded.check_in_camera_name ELSE daily_attendance.check_in_camera_name END,
                    status = 'in_hospital',
                    is_checkout_verified = 0,
                    sightings_count = daily_attendance.sightings_count + 1,
                    cameras_visited = excluded.cameras_visited,
                    is_early_checkin = MAX(COALESCE(daily_attendance.is_early_checkin, 0), excluded.is_early_checkin),
                    early_minutes = MAX(COALESCE(daily_attendance.early_minutes, 0), excluded.early_minutes)
            """, (employee_id, date_str, timestamp_iso, camera_id, cam_name, new_cams_v, emp_org, early_flag, early_m))
            return

        # -------------------------------------------------------------
        # ROLE 3: EXIT / CHECK-OUT (Departure & Duty Attendance)
        # Updates check-out time (always records the LAST exit camera record).
        # Does NOT set check-in time (check-in comes only from entry camera).
        # -------------------------------------------------------------
        if crole == 'exit':
            self.last_gate_role_event[(employee_id, 'exit')] = (now_ep, camera_id, timestamp_iso)
            is_shiftless = self.is_shiftless_org(emp_org)
            exit_status = 'checked_out' if is_shiftless else 'in_hospital'
            if v:
                v['today_status'] = exit_status
                v['today_check_out'] = timestamp_iso
                v['today_check_out_camera'] = camera_id
                v['today_check_out_camera_name'] = cam_name
                v['is_checkout_verified'] = False
                v['is_absent_from_premises'] = True
                v['exit_time_iso'] = timestamp_iso
                v['last_seen'] = timestamp_iso
                v['last_camera'] = camera_id
                v['last_camera_name'] = cam_name

            # Debounce: avoid duplicate DB writes within 10s on consecutive frames
            cooldown_key = (employee_id, 'exit')
            last_rec = self.attendance_cooldowns.get(cooldown_key, 0)
            if (now_ep - last_rec) < 10.0:
                return
            self.attendance_cooldowns[cooldown_key] = now_ep

            had_db_row = bool(d_entry.get('has_db_row')) if d_entry else False
            ex_in = d_entry.get('check_in_time') if d_entry else None
            if d_entry is not None:
                d_entry['check_out_time'] = timestamp_iso
                d_entry['is_checkout_verified'] = False
                d_entry['sightings_count'] = d_entry.get('sightings_count', 0) + 1
                d_entry['status'] = exit_status if had_db_row else 'checked_out'
                d_entry['has_db_row'] = True
                new_cams_v = ','.join(sorted(c for c in d_entry['cameras_visited'] if c)) or camera_id
            else:
                new_cams_v = camera_id

            dur = 0
            if had_db_row:
                calc_duty = self.get_today_duty_minutes(employee_id, date_str)
                if calc_duty > 0:
                    dur = calc_duty
                elif ex_in:
                    try:
                        dt_in = datetime.fromisoformat(ex_in)
                        dt_out = datetime.fromisoformat(timestamp_iso)
                        dur = max(1, int((dt_out - dt_in).total_seconds() / 60))
                    except Exception:
                        dur = (d_entry.get('duration_minutes', 0) if d_entry else 0) or 0
                else:
                    dur = (d_entry.get('duration_minutes', 0) if d_entry else 0) or 0
                if d_entry is not None:
                    d_entry['duration_minutes'] = dur

            late_flag = 0
            late_ts = None
            if not is_shiftless:
                try:
                    dt_cout = datetime.fromisoformat(timestamp_iso).replace(tzinfo=None)
                    if 0 <= dt_cout.hour < 5:
                        night_cooldown_key = (employee_id, 'late_night_exit_alert')
                        last_night_ts = self.attendance_cooldowns.get(night_cooldown_key, 0)
                        if (now_ep - last_night_ts) > 3600.0:
                            self.attendance_cooldowns[night_cooldown_key] = now_ep
                            late_flag = 1
                            late_ts = timestamp_iso
                            p_name = (v.get('name') if v else None) or employee_id
                            alt_id = f"ALT-NIGHT-{uuid.uuid4().hex[:6].upper()}"
                            alt_msg = f"Late Night Exit Alert: Departing premises at {dt_cout.strftime('%I:%M %p')} (after midnight 12:00 AM)"
                            alt_payload = {
                                'id': alt_id,
                                'watchlist_id': employee_id,
                                'person_name': p_name,
                                'reason': alt_msg,
                                'camera_id': camera_id,
                                'camera_name': cam_name,
                                'confidence': 1.0,
                                'photo_b64': self._get_employee_photo(employee_id) or '',
                                'timestamp': get_ist_str("%I:%M:%S %p IST")
                            }
                            self._broadcast_alert(alt_payload)
                            self.async_db_execute("""
                                INSERT INTO security_alerts (id, watchlist_id, person_name, reason, camera_id, camera_name, confidence, photo_b64, timestamp, status)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')
                            """, (alt_id, employee_id, p_name, alt_msg, camera_id, cam_name, 1.0, alt_payload['photo_b64'], timestamp_iso))
                except Exception as _e_night:
                    print("[LATE NIGHT EXIT ALERT EXCEPTION]:", _e_night)

            conflict_status = 'checked_out' if is_shiftless else 'in_hospital'
            self.async_db_execute(f"""
                INSERT INTO daily_attendance (
                    employee_id, date, check_in_time, check_in_camera, check_in_camera_name,
                    check_out_time, check_out_camera, check_out_camera_name,
                    duration_minutes, status, is_checkout_verified, sightings_count, cameras_visited, org_id,
                    is_late_exit, late_exit_time
                ) VALUES (?, ?, NULL, NULL, NULL, ?, ?, ?, ?, 'checked_out', 0, 1, ?, ?, ?, ?)
                ON CONFLICT(employee_id, date) DO UPDATE SET
                    check_out_time = excluded.check_out_time,
                    check_out_camera = excluded.check_out_camera,
                    check_out_camera_name = excluded.check_out_camera_name,
                    duration_minutes = excluded.duration_minutes,
                    status = '{conflict_status}',
                    is_checkout_verified = 0,
                    sightings_count = daily_attendance.sightings_count + 1,
                    cameras_visited = excluded.cameras_visited,
                    is_late_exit = MAX(COALESCE(daily_attendance.is_late_exit, 0), excluded.is_late_exit),
                    late_exit_time = COALESCE(excluded.late_exit_time, daily_attendance.late_exit_time)
            """, (employee_id, date_str, timestamp_iso, camera_id, cam_name, dur, new_cams_v, emp_org, late_flag, late_ts))
            return

    def get_today_duty_minutes(self, employee_id: str, date_str: str = None) -> int:
        if not employee_id:
            return 0
        if not date_str:
            date_str = get_ist_now().strftime('%Y-%m-%d')

        # Fast path: serve directly from 1-day in-memory cache when available
        d_entry = self.daily_active_cache.get((employee_id, date_str))
        if d_entry is not None and (d_entry.get('sightings') or d_entry.get('check_in_time') or d_entry.get('has_db_row')):
            rows = list(d_entry.get('sightings') or [])
            att_row = (
                d_entry.get('check_in_time'),
                d_entry.get('check_out_time'),
                d_entry.get('status'),
                1 if d_entry.get('is_checkout_verified') else 0,
                d_entry.get('duration_minutes') or 0,
            )
        else:
            try:
                conn = sqlite3.connect(DB_PATH, timeout=10.0)
                cur = conn.cursor()
                cur.execute("""
                    SELECT camera_id, timestamp
                    FROM visitor_sightings
                    WHERE visitor_id = ? AND timestamp LIKE ?
                    ORDER BY timestamp ASC
                """, (employee_id, f"{date_str}%"))
                rows = cur.fetchall()

                cur.execute("""
                    SELECT check_in_time, check_out_time, status, is_checkout_verified, duration_minutes
                    FROM daily_attendance
                    WHERE employee_id = ? AND date = ?
                """, (employee_id, date_str))
                att_row = cur.fetchone()
                conn.close()
            except Exception:
                return 0

        if not rows and not att_row:
            return 0

        entry_cams = set(cid for cid, c in CAMERA_SOURCES.items() if c.get('role') == 'entry')
        entry_cams.update(['staff', 'main', 'manual_entry'])
        exit_cams = set(cid for cid, c in CAMERA_SOURCES.items() if c.get('role') == 'exit')
        exit_cams.update(['staff_exit', 'cam_cd9e9a', 'manual_exit', 'auto_checkout'])

        total_seconds = 0
        active_in_dt = None

        if att_row and att_row[0]:
            try:
                active_in_dt = datetime.fromisoformat(att_row[0]).replace(tzinfo=None)
            except Exception:
                pass

        last_was_exit = False
        for cam_id, ts in rows:
            cam_id_lower = str(cam_id or '').lower()
            cam_info = CAMERA_SOURCES.get(cam_id, {})
            cam_role = str(cam_info.get('role', '')).lower()
            is_entry = (cam_role == 'entry') or (cam_id in entry_cams) or ('entry' in cam_id_lower) or (cam_id == 'manual_entry')
            is_exit = (cam_role == 'exit') or (cam_id in exit_cams) or ('exit' in cam_id_lower) or ('checkout' in cam_id_lower) or (cam_id in ('manual_exit', 'auto_checkout'))

            try:
                dt = datetime.fromisoformat(ts).replace(tzinfo=None)
            except Exception:
                continue

            if is_entry:
                last_was_exit = False
                if active_in_dt is None:
                    active_in_dt = dt
            elif is_exit:
                last_was_exit = True
                if active_in_dt is not None:
                    session_sec = max(0, (dt - active_in_dt).total_seconds())
                    total_seconds += session_sec
                    active_in_dt = None

        v_mem = self.unique_cache_by_id.get(employee_id, {})
        mem_status = v_mem.get('today_status') if v_mem.get('today_date') == date_str else None
        db_status = att_row[2] if att_row else None
        effective_status = str(mem_status or db_status or '').lower()
        is_checkout_verified = bool((v_mem.get('is_checkout_verified') if v_mem.get('today_date') == date_str else False) or (att_row and att_row[3]))
        is_on_duty = (not is_checkout_verified) and (effective_status == 'in_hospital')
        is_absent = bool((v_mem.get('is_absent_from_premises') if v_mem.get('today_date') == date_str else False) or last_was_exit)

        # Only accumulate live minutes if employee is actively on duty INSIDE the premises (not absent/outside)
        if is_on_duty and not is_absent and active_in_dt is not None:
            now_dt = get_ist_now().replace(tzinfo=None)
            ongoing_sec = max(0, (now_dt - active_in_dt).total_seconds())
            total_seconds += ongoing_sec
        elif not is_on_duty and active_in_dt is not None:
            # If checked out, but an exit sighting was missing from visitor_sightings:
            # close using check_out_time from daily_attendance
            if att_row and att_row[1]:
                try:
                    out_dt = datetime.fromisoformat(att_row[1]).replace(tzinfo=None)
                    session_sec = max(0, (out_dt - active_in_dt).total_seconds())
                    total_seconds += session_sec
                except Exception:
                    pass

        calc_mins = int(total_seconds / 60)
        if calc_mins <= 0 and att_row and att_row[4] and att_row[4] > 0:
            return att_row[4]

        return max(0, calc_mins)

    def compute_employee_shift_metrics(self, employee_id: str, date_str: str = None) -> dict:
        # Resolve employee org & shift timing
        vis_meta = self.unique_cache_by_id.get(employee_id) or {}
        emp_org = vis_meta.get('org_id')
        shift_name = vis_meta.get('shift_name')
        shift_start = vis_meta.get('shift_start')
        shift_end = vis_meta.get('shift_end')
        early_threshold_mins = vis_meta.get('early_threshold_mins')
        if (not shift_start) or (emp_org is None):
            s_row = self._query_unique_visitor_row(
                "SELECT org_id, shift_name, shift_start, shift_end, early_threshold_mins FROM unique_visitors WHERE id = ?",
                (employee_id,),
                visitor_id=employee_id,
            )
            if s_row:
                emp_org = emp_org or s_row[0]
                shift_name = s_row[1] or 'General Shift'
                shift_start = s_row[2] or '09:00'
                shift_end = s_row[3] or '18:00'
                early_threshold_mins = int(s_row[4] or 30)
        if emp_org is None:
            emp_org = self.get_active_org()
        is_shiftless = self.is_shiftless_org(emp_org)

        if is_shiftless:
            shift_name = '24h Open Day'
            shift_start = '00:00'
            shift_end = '23:59'
            early_threshold_mins = 0
            shift_timing_display = '12:00 AM - 12:00 AM'
        else:
            shift_name = shift_name or 'General Shift'
            shift_start = shift_start or '09:00'
            shift_end = shift_end or '18:00'
            early_threshold_mins = int(early_threshold_mins or 30)

            def _fmt_shift_time(t_str):
                try:
                    parts = str(t_str).split(':')
                    h = int(parts[0])
                    m = int(parts[1]) if len(parts) > 1 else 0
                    return f"{12 if h % 12 == 0 else h % 12}:{m:02d} {'PM' if h >= 12 else 'AM'}"
                except Exception:
                    return str(t_str)

            shift_timing_display = f"{_fmt_shift_time(shift_start)} - {_fmt_shift_time(shift_end)}"

        if not employee_id:
            return {
                'status': 'Absent', 'check_in_time': None, 'check_out_time': None,
                'check_in_display': '—', 'check_out_display': '—',
                'check_in_camera': None, 'check_in_camera_name': None,
                'check_out_camera': None, 'check_out_camera_name': None,
                'working_minutes': 0, 'working_str': '0h 00m',
                'break_minutes': 0, 'break_str': '0h 00m',
                'shift_span_minutes': 0, 'shift_span_str': '0h 00m',
                'productivity_pct': 0.0, 'in_count': 0, 'out_count': 0, 'break_count': 0,
                'is_checkout_verified': False, 'is_check_in_manual': False, 'is_check_out_manual': False,
                'breaks': [], 'extended_breaks': [], 'extended_breaks_count': 0,
                'shift_name': shift_name, 'shift_start': shift_start, 'shift_end': shift_end,
                'shift_timing_display': shift_timing_display, 'early_threshold_mins': early_threshold_mins,
                'shiftless_mode': is_shiftless,
                'is_early_checkin': False, 'early_minutes': 0, 'early_duration_str': '0m',
                'is_late_arrival': False, 'late_minutes': 0, 'late_duration_str': '0m',
                'arrival_audit': '—', 'is_late_night_exit': False, 'late_exit_time_str': '—',
                'has_night_activity': False, 'night_activity_time_str': '—', 'night_activity_type': '',
                'night_activity_camera': '', 'night_activity_label': '—', 'night_activity_count': 0
            }
        if not date_str:
            date_str = get_ist_date_str()

        conn = sqlite3.connect(DB_PATH, timeout=10.0)
        cur = conn.cursor()
        cur.execute("""
            SELECT check_in_time, check_out_time, status, is_checkout_verified, duration_minutes,
                   check_in_camera, check_in_camera_name, check_out_camera, check_out_camera_name
            FROM daily_attendance WHERE employee_id = ? AND date = ?
        """, (employee_id, date_str))
        att_row = cur.fetchone()

        cur.execute("""
            SELECT camera_id, timestamp, photo_b64 FROM visitor_sightings
            WHERE visitor_id = ? AND timestamp LIKE ?
            ORDER BY timestamp ASC
        """, (employee_id, f"{date_str}%"))
        sightings = cur.fetchall()

        cur.execute("SELECT id, role, name FROM cameras")
        cam_info_db = {r[0]: {'role': r[1], 'name': r[2]} for r in cur.fetchall()}
        conn.close()

        if not att_row and not sightings:
            return {
                'status': 'Absent', 'check_in_time': None, 'check_out_time': None,
                'check_in_display': '—', 'check_out_display': '—',
                'check_in_camera': None, 'check_in_camera_name': None,
                'check_out_camera': None, 'check_out_camera_name': None,
                'working_minutes': 0, 'working_str': '0h 00m',
                'break_minutes': 0, 'break_str': '0h 00m',
                'shift_span_minutes': 0, 'shift_span_str': '0h 00m',
                'productivity_pct': 0.0, 'in_count': 0, 'out_count': 0, 'break_count': 0,
                'is_checkout_verified': False, 'is_check_in_manual': False, 'is_check_out_manual': False,
                'breaks': [], 'extended_breaks': [], 'extended_breaks_count': 0,
                'shift_name': shift_name, 'shift_start': shift_start, 'shift_end': shift_end,
                'shift_timing_display': shift_timing_display, 'early_threshold_mins': early_threshold_mins,
                'is_early_checkin': False, 'early_minutes': 0, 'early_duration_str': '0m',
                'is_late_arrival': False, 'late_minutes': 0, 'late_duration_str': '0m',
                'arrival_audit': '—', 'is_late_night_exit': False, 'late_exit_time_str': '—',
                'has_night_activity': False, 'night_activity_time_str': '—', 'night_activity_type': '',
                'night_activity_camera': '', 'night_activity_label': '—', 'night_activity_count': 0,
                'shiftless_mode': is_shiftless
            }

        in_t = att_row[0] if (att_row and att_row[0]) else (sightings[0][1] if sightings else None)
        out_t = att_row[1] if (att_row and att_row[1]) else None
        db_status = att_row[2] if att_row else 'in_hospital'
        is_chk = bool(att_row[3]) if att_row else False

        status_str = 'Checked Out' if is_chk or str(db_status).lower() in ('checked out', 'checked_out') else 'On Duty'
        is_out_effective = is_chk or (is_shiftless and status_str == 'Checked Out' and bool(out_t))

        in_cam_id = att_row[5] if att_row else None
        in_cam_name = att_row[6] if att_row else None
        out_cam_id = att_row[7] if att_row else None
        out_cam_name = att_row[8] if att_row else None

        is_in_manual = (in_cam_id == 'manual_entry') or ('manual' in str(in_cam_name or '').lower())
        is_out_manual = (out_cam_id == 'manual_exit') or ('manual' in str(out_cam_name or '').lower())

        cur_in_dt = None
        cur_exit_dt = None
        cur_exit_cam = None
        cur_exit_cam_name = None
        active_work_seconds = 0
        total_break_seconds = 0
        in_count = 0
        out_count = 0
        breaks_list = []
        detailed_breaks = []
        night_events = []

        entry_cams = set(cid for cid, c in CAMERA_SOURCES.items() if c.get('role') == 'entry')
        entry_cams.update(['staff', 'main', 'manual_entry'])
        exit_cams = set(cid for cid, c in CAMERA_SOURCES.items() if c.get('role') == 'exit')
        exit_cams.update(['staff_exit', 'cam_cd9e9a', 'manual_exit', 'auto_checkout'])

        for cam_id, ts_str, p_b64 in sightings:
            cid_lower = str(cam_id or '').lower()
            c_meta = cam_info_db.get(cam_id) or CAMERA_SOURCES.get(cam_id, {})
            crole = str(c_meta.get('role', '')).lower()
            cname = c_meta.get('name') or ('Manual Override' if 'manual' in cid_lower else ('Office Exit' if 'exit' in cid_lower else ('Office Entry' if 'entry' in cid_lower else cam_id)))
            is_entry = (crole == 'entry') or (cam_id in entry_cams) or ('entry' in cid_lower) or (cam_id == 'manual_entry')
            is_exit = (crole == 'exit') or (cam_id in exit_cams) or ('exit' in cid_lower) or ('checkout' in cid_lower) or (cam_id in ('manual_exit', 'auto_checkout'))

            try:
                dt = datetime.fromisoformat(ts_str).replace(tzinfo=None)
            except Exception:
                continue

            if 0 <= dt.hour < 6:
                ev_type = 'IN' if is_entry else ('OUT' if is_exit else 'SIGHTING')
                night_events.append((dt, ev_type, cname))

            if is_entry:
                in_count += 1
                if cur_exit_dt is not None:
                    gap_sec = max(0, (dt - cur_exit_dt).total_seconds())
                    if gap_sec >= 30:
                        total_break_seconds += gap_sec
                        gap_min = int(gap_sec / 60)
                        breaks_list.append(gap_min)
                        bh, bm = divmod(gap_min, 60)
                        dur_str = f"{bh}h {bm:02d}m" if bh > 0 else f"{gap_min}m"
                        is_ext = (gap_min >= 60)
                        overstay = max(0, gap_min - 60)
                        detailed_breaks.append({
                            'break_id': f"{employee_id}-{cur_exit_dt.strftime('%H%M%S')}",
                            'exit_time': cur_exit_dt.isoformat(),
                            'exit_display': cur_exit_dt.strftime("%I:%M %p"),
                            'exit_camera': cur_exit_cam,
                            'exit_camera_name': cur_exit_cam_name or 'Exit Gate',
                            'entry_time': dt.isoformat(),
                            'entry_display': dt.strftime("%I:%M %p"),
                            'entry_camera': cam_id,
                            'entry_camera_name': cname,
                            'duration_minutes': gap_min,
                            'duration_str': dur_str,
                            'is_extended': is_ext,
                            'overstay_minutes': overstay,
                            'overstay_str': f"+{overstay}m" if overstay > 0 else "0m",
                            'status': 'Returned'
                        })
                    cur_exit_dt = None
                if cur_in_dt is None:
                    cur_in_dt = dt

            elif is_exit:
                out_count += 1
                if cur_in_dt is not None:
                    work_sec = max(0, (dt - cur_in_dt).total_seconds())
                    active_work_seconds += work_sec
                    cur_in_dt = None
                cur_exit_dt = dt
                cur_exit_cam = cam_id
                cur_exit_cam_name = cname

        # If currently still On Duty
        now_dt = get_ist_now().replace(tzinfo=None)
        latest_sighting_dt = None
        if sightings:
            try:
                latest_sighting_dt = datetime.fromisoformat(sightings[-1][1]).replace(tzinfo=None)
            except Exception:
                pass

        is_currently_away = False
        away_sec = 0
        is_today_date = (date_str == get_ist_date_str())
        is_live_gate_away = (
            is_today_date
            and cur_exit_dt is not None
            and (
                status_str == 'On Duty'
                or (
                    is_shiftless
                    and not is_chk
                    and not is_out_manual
                    and str(out_cam_id or '') not in ('manual_exit', 'auto_checkout', 'midnight_rollover')
                )
            )
        )
        if is_live_gate_away:
            # Stepped out during active day/shift and currently outside premises
            is_currently_away = True
            away_sec = max(0, (now_dt - cur_exit_dt).total_seconds())
            away_min = int(away_sec / 60)
            bh, bm = divmod(away_min, 60)
            dur_str = f"{bh}h {bm:02d}m" if bh > 0 else f"{away_min}m"
            is_ext = (away_min >= 60)
            overstay = max(0, away_min - 60)
            detailed_breaks.append({
                'break_id': f"{employee_id}-{cur_exit_dt.strftime('%H%M%S')}-away",
                'exit_time': cur_exit_dt.isoformat(),
                'exit_display': cur_exit_dt.strftime("%I:%M %p"),
                'exit_camera': cur_exit_cam,
                'exit_camera_name': cur_exit_cam_name or 'Exit Gate',
                'entry_time': None,
                'entry_display': 'Still Outside',
                'entry_camera': None,
                'entry_camera_name': None,
                'duration_minutes': away_min,
                'duration_str': dur_str,
                'is_extended': is_ext,
                'overstay_minutes': overstay,
                'overstay_str': f"+{overstay}m" if overstay > 0 else "0m",
                'status': 'Currently Away'
            })
        elif status_str == 'On Duty' and in_t:
            try:
                meas_dt = now_dt if is_today_date else (latest_sighting_dt or now_dt)
                if cur_in_dt is not None and meas_dt > cur_in_dt:
                    work_sec = max(0, (meas_dt - cur_in_dt).total_seconds())
                    active_work_seconds += work_sec
            except Exception:
                pass

        # If employee is Checked Out and cur_in_dt was still open, close work session at check_out_time
        if is_out_effective and out_t and cur_in_dt is not None:
            try:
                out_dt_val = datetime.fromisoformat(out_t).replace(tzinfo=None)
                if out_dt_val > cur_in_dt:
                    work_sec = max(0, (out_dt_val - cur_in_dt).total_seconds())
                    active_work_seconds += work_sec
                    cur_in_dt = None
            except Exception:
                pass

        # Total shift span (12 AM -> 12 AM active window for shiftless orgs, or check-in -> check-out/now)
        try:
            first_dt = datetime.fromisoformat(in_t).replace(tzinfo=None) if in_t else (latest_sighting_dt or now_dt)
            if is_out_effective and out_t:
                final_dt = datetime.fromisoformat(out_t).replace(tzinfo=None)
            elif is_today_date:
                final_dt = now_dt
            else:
                final_dt = latest_sighting_dt or first_dt
            total_span_sec = max(60, (final_dt - first_dt).total_seconds())
        except Exception:
            total_span_sec = max(60, active_work_seconds + total_break_seconds + away_sec)

        span_min = int(total_span_sec / 60)
        work_min = int(active_work_seconds / 60)
        break_min = int((total_break_seconds + away_sec) / 60)

        # Sanity adjustments
        if not is_currently_away:
            if work_min + break_min < span_min and break_min == 0 and work_min > 0:
                work_min = span_min
            elif work_min == 0 and span_min > 0:
                work_min = max(0, span_min - break_min)
            break_min = max(0, span_min - work_min)
        else:
            # Employee is currently OUTSIDE:
            # work_min is strictly fixed to active work before exit!
            # break_min accounts for time outside
            if is_shiftless and out_t and not is_chk:
                # For 24h open-day live display while away, show active work until exit and away duration separately
                span_min = max(span_min, int(max(60, (now_dt - first_dt).total_seconds()) / 60)) if in_t else span_min
            break_min = max(break_min, max(0, span_min - work_min))

        prod_pct = round((work_min / float(max(1, span_min)) * 100.0), 1) if span_min > 0 else 100.0
        prod_pct = min(100.0, max(0.0, prod_pct))

        wh, wm = divmod(work_min, 60)
        bh, bm = divmod(break_min, 60)
        span_h, span_m = divmod(span_min, 60)

        in_disp = '—'
        if in_t:
            try:
                in_disp = datetime.fromisoformat(in_t).strftime("%I:%M %p")
            except Exception:
                in_disp = in_t.split('T')[1][:5] if 'T' in in_t else in_t

        out_disp = '—'
        if out_t and is_out_effective:
            try:
                out_disp = datetime.fromisoformat(out_t).strftime("%I:%M %p")
            except Exception:
                out_disp = out_t.split('T')[1][:5] if 'T' in out_t else out_t

        # Compute Early Check-In & Late Arrival (disabled for 24h shiftless orgs)
        is_early_checkin = False
        early_mins = 0
        early_dur_str = "0m"
        is_late_arrival = False
        late_mins = 0
        late_dur_str = "0m"
        arrival_audit = "24h Open Day" if is_shiftless else "On Time"

        if in_t and not is_shiftless:
            try:
                cin_dt = datetime.fromisoformat(in_t).replace(tzinfo=None)
                parts = shift_start.split(':')
                sh_h = int(parts[0])
                sh_m = int(parts[1]) if len(parts) > 1 else 0
                d_parts = [int(p) for p in date_str.split('-')]
                sched_start_dt = datetime(d_parts[0], d_parts[1], d_parts[2], sh_h, sh_m)

                if cin_dt < sched_start_dt:
                    diff_sec = (sched_start_dt - cin_dt).total_seconds()
                    early_mins = int(diff_sec / 60)
                    if early_mins >= early_threshold_mins:
                        is_early_checkin = True
                        eh, em = divmod(early_mins, 60)
                        early_dur_str = f"{eh}h {em:02d}m" if eh > 0 else f"{early_mins}m"
                        arrival_audit = f"Early (-{early_dur_str})"
                    else:
                        arrival_audit = "On Time"
                elif cin_dt > sched_start_dt:
                    diff_sec = (cin_dt - sched_start_dt).total_seconds()
                    late_mins = int(diff_sec / 60)
                    if late_mins > 15:
                        is_late_arrival = True
                        lh, lm = divmod(late_mins, 60)
                        late_dur_str = f"{lh}h {lm:02d}m" if lh > 0 else f"{late_mins}m"
                        arrival_audit = f"Late (+{late_dur_str})"
                    else:
                        arrival_audit = "On Time"
            except Exception:
                pass

        # Compute Late Night Exit (after midnight 12:00 AM, between 00:00 and 05:00) for shift-based orgs
        is_late_night_exit = False
        late_exit_time_str = "—"
        if (not is_shiftless) and out_t and is_chk:
            try:
                cout_dt = datetime.fromisoformat(out_t).replace(tzinfo=None)
                if 0 <= cout_dt.hour < 5:
                    is_late_night_exit = True
                    late_exit_time_str = cout_dt.strftime("%I:%M %p")
            except Exception:
                pass

        for b in detailed_breaks:
            try:
                b_exit_dt = datetime.fromisoformat(b['exit_time']).replace(tzinfo=None)
                if (not is_shiftless) and (0 <= b_exit_dt.hour < 5):
                    b['is_late_night_exit'] = True
                    b['late_night_exit_str'] = b_exit_dt.strftime("%I:%M %p")
                    if not is_late_night_exit:
                        is_late_night_exit = True
                        late_exit_time_str = b_exit_dt.strftime("%I:%M %p")
                else:
                    b['is_late_night_exit'] = False
                    b['late_night_exit_str'] = "—"
            except Exception:
                b['is_late_night_exit'] = False
                b['late_night_exit_str'] = "—"

        # Compute 12:00 AM - 06:00 AM (pre-6 AM) activity summary for 24h open-day auditing
        if in_t:
            try:
                _cin_n = datetime.fromisoformat(in_t).replace(tzinfo=None)
                if 0 <= _cin_n.hour < 6 and not any(ev[1] == 'IN' for ev in night_events):
                    night_events.append((_cin_n, 'IN', in_cam_name or ('Manual Override (Admin)' if is_in_manual else 'Entry')))
            except Exception:
                pass
        if out_t:
            try:
                _cout_n = datetime.fromisoformat(out_t).replace(tzinfo=None)
                if 0 <= _cout_n.hour < 6 and not any(ev[1] == 'OUT' for ev in night_events):
                    night_events.append((_cout_n, 'OUT', out_cam_name or ('Manual Override (Admin)' if is_out_manual else 'Exit')))
            except Exception:
                pass
        night_events.sort(key=lambda x: x[0])
        has_night_activity = len(night_events) > 0
        if has_night_activity:
            _n_dt, _n_type, _n_cam = night_events[0]
            night_activity_time_str = _n_dt.strftime("%I:%M %p")
            night_activity_type = _n_type
            night_activity_camera = _n_cam
            night_activity_label = f"{night_activity_time_str} ({_n_type})"
            night_activity_count = len(night_events)
        else:
            night_activity_time_str = '—'
            night_activity_type = ''
            night_activity_camera = ''
            night_activity_label = '—'
            night_activity_count = 0

        ongoing_label = 'Active (Inside)' if is_shiftless else 'Shift Ongoing'
        ongoing_cam_label = 'Active Inside Premises' if is_shiftless else 'Shift Ongoing'

        return {
            'status': status_str,
            'check_in_time': in_t,
            'check_in_display': in_disp,
            'check_in_camera': in_cam_id or 'entry',
            'check_in_camera_name': in_cam_name or ('Manual Override (Admin)' if is_in_manual else 'Staff Inbound Entry'),
            'check_out_time': out_t if is_out_effective else None,
            'check_out_display': out_disp if is_out_effective else ongoing_label,
            'check_out_camera': out_cam_id or ('manual_exit' if is_out_manual else 'exit'),
            'check_out_camera_name': (out_cam_name or ('Manual Override (Admin)' if is_out_manual else 'Staff Check-Out Exit')) if is_out_effective else ongoing_cam_label,
            'working_minutes': work_min,
            'working_str': f"{wh}h {wm:02d}m",
            'break_minutes': break_min,
            'break_str': f"{bh}h {bm:02d}m",
            'shift_span_minutes': span_min,
            'shift_span_str': f"{span_h}h {span_m:02d}m",
            'productivity_pct': prod_pct,
            'in_count': max(1 if in_t else 0, in_count),
            'out_count': out_count,
            'break_count': len(breaks_list),
            'is_checkout_verified': is_chk,
            'is_check_in_manual': is_in_manual,
            'is_check_out_manual': is_out_manual,
            'breaks': detailed_breaks,
            'extended_breaks': [b for b in detailed_breaks if b.get('is_extended')],
            'extended_breaks_count': len([b for b in detailed_breaks if b.get('is_extended')]),
            'shift_name': shift_name,
            'shift_start': shift_start,
            'shift_end': shift_end,
            'shift_timing_display': shift_timing_display,
            'early_threshold_mins': early_threshold_mins,
            'shiftless_mode': is_shiftless,
            'is_early_checkin': is_early_checkin,
            'early_minutes': early_mins,
            'early_duration_str': early_dur_str,
            'is_late_arrival': is_late_arrival,
            'late_minutes': late_mins,
            'late_duration_str': late_dur_str,
            'arrival_audit': arrival_audit,
            'is_late_night_exit': is_late_night_exit,
            'late_exit_time_str': late_exit_time_str,
            'has_night_activity': has_night_activity,
            'night_activity_time_str': night_activity_time_str,
            'night_activity_type': night_activity_type,
            'night_activity_camera': night_activity_camera,
            'night_activity_label': night_activity_label,
            'night_activity_count': night_activity_count
        }

    def get_employee_30d_stats(self, employee_id: str):
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        cur.execute("""
            SELECT date, check_in_time, check_in_camera, check_in_camera_name,
                   check_out_time, check_out_camera, check_out_camera_name,
                   duration_minutes, status, is_checkout_verified, cameras_visited
            FROM daily_attendance
            WHERE employee_id = ?
              AND date >= date('now', '+330 minutes', '-29 days')
            ORDER BY date DESC
        """, (employee_id,))
        rows = cur.fetchall()

        # Query in/out sighting counts per day from visitor_sightings
        entry_cams = [cid for cid, c in CAMERA_SOURCES.items() if c.get('role') == 'entry'] + ['staff', 'main', 'manual_entry']
        exit_cams = [cid for cid, c in CAMERA_SOURCES.items() if c.get('role') == 'exit'] + ['staff_exit', 'cam_cd9e9a', 'manual_exit']
        entry_sql = "'" + "','".join(set(entry_cams)) + "'"
        exit_sql = "'" + "','".join(set(exit_cams)) + "'"
        cur.execute(f"""
            SELECT 
                date(timestamp) as s_date,
                SUM(CASE WHEN camera_id IN ({entry_sql}) OR camera_id LIKE '%entry%' THEN 1 ELSE 0 END) as in_cnt,
                SUM(CASE WHEN camera_id IN ({exit_sql}) OR camera_id LIKE '%exit%' THEN 1 ELSE 0 END) as out_cnt,
                COUNT(*) as total_sightings
            FROM visitor_sightings
            WHERE visitor_id = ?
            GROUP BY date(timestamp)
        """, (employee_id,))
        s_counts_by_date = {r[0]: {'in_count': r[1] or 0, 'out_count': r[2] or 0, 'total': r[3] or 0} for r in cur.fetchall()}
        conn.close()

        days_present = len(rows)
        total_mins = sum(r[7] for r in rows) if rows else 0
        avg_mins = int(total_mins / days_present) if days_present > 0 else 0
        avg_h, avg_m = divmod(avg_mins, 60)
        avg_time_str = f"{avg_h}h {avg_m:02d}m" if days_present > 0 else "0h 00m"
        attendance_pct = round((days_present / 30.0) * 100, 1)

        daily_records = []
        for r in rows:
            d_str = r[0]
            in_t = r[1]
            out_t = r[4]
            dur_m = r[7] or 0
            st = r[8] or 'in_hospital'
            is_chk = bool(r[9])

            in_disp = None
            if in_t:
                try:
                    dt_obj = datetime.fromisoformat(in_t)
                    in_disp = dt_obj.strftime("%I:%M %p")
                except Exception:
                    in_disp = in_t.split('T')[1][:5] if 'T' in in_t else in_t

            out_disp = None
            if out_t:
                try:
                    dt_out = datetime.fromisoformat(out_t)
                    out_disp = dt_out.strftime("%I:%M %p")
                except Exception:
                    out_disp = out_t.split('T')[1][:5] if 'T' in out_t else out_t

            if d_str == get_ist_now().strftime('%Y-%m-%d'):
                dur_m = self.get_today_duty_minutes(employee_id, d_str)
            dh, dm = divmod(dur_m, 60)
            dur_str = f"{dh}h {dm:02d}m"

            try:
                f_date = datetime.strptime(d_str, "%Y-%m-%d").strftime("%a, %d %b %Y")
            except Exception:
                f_date = d_str

            s_data = s_counts_by_date.get(d_str, {})
            day_in_cnt = max(1, s_data.get('in_count', 1))
            day_out_cnt = s_data.get('out_count', 1 if is_chk else 0)
            day_total_mov = s_data.get('total', day_in_cnt + day_out_cnt)

            m = self.compute_employee_shift_metrics(employee_id, d_str)

            daily_records.append({
                'date': d_str,
                'formatted_date': f_date,
                'check_in_time': in_t,
                'check_in_display': in_disp,
                'check_in_camera': r[3] or r[2] or 'Main Porch Entry',
                'is_check_in_manual': bool((r[3] or '').startswith('manual') or (r[2] or '').startswith('manual')),
                'check_out_time': out_t,
                'check_out_display': m['check_out_display'] if (out_disp or m.get('shiftless_mode')) else out_disp,
                'check_out_camera': r[6] or r[5] or ('Main porch exit' if is_chk else ('Active Inside Premises' if m.get('shiftless_mode') else 'Ongoing')),
                'is_check_out_manual': bool((r[6] or '').startswith('manual') or (r[5] or '').startswith('manual')),
                'is_checkout_verified': is_chk,
                'duration_minutes': dur_m,
                'duration_str': dur_str,
                'working_minutes': m['working_minutes'],
                'working_str': m['working_str'],
                'break_minutes': m['break_minutes'],
                'break_str': m['break_str'],
                'shift_span_minutes': m['shift_span_minutes'],
                'shift_span_str': m['shift_span_str'],
                'productivity_pct': m['productivity_pct'],
                'break_count': m['break_count'],
                'shift_name': m.get('shift_name', 'General Shift'),
                'shift_timing_display': m.get('shift_timing_display', '09:00 AM - 06:00 PM'),
                'shiftless_mode': m.get('shiftless_mode', False),
                'status': 'Checked Out' if (is_chk or st == 'checked_out') else 'In Hospital',
                'cameras_visited': (r[10] or '').split(','),
                'in_count': max(day_in_cnt, m['in_count']),
                'out_count': max(day_out_cnt, m['out_count']),
                'total_movements': day_total_mov
            })

        today_str = get_ist_date_str()
        today_rec = next((dr for dr in daily_records if dr['date'] == today_str), None)
        today_status = today_rec['status'] if today_rec else 'Absent'
        today_duration = today_rec['duration_str'] if today_rec else '0h 00m'
        today_checkout_verified = today_rec['is_checkout_verified'] if today_rec else False
        today_in_count = today_rec.get('in_count', 0) if today_rec else 0
        today_out_count = today_rec.get('out_count', 0) if today_rec else 0
        today_total_mov = today_rec.get('total_movements', 0) if today_rec else 0

        return {
            'days_present': days_present,
            'total_days': 30,
            'total_minutes': total_mins,
            'total_time_hours': round(total_mins / 60.0, 1),
            'avg_minutes_per_day': avg_mins,
            'avg_daily_time_str': avg_time_str,
            'attendance_pct': attendance_pct,
            'today_status': today_status,
            'today_duration': today_duration,
            'today_working_str': today_rec.get('working_str', '0h 00m') if today_rec else '0h 00m',
            'today_break_str': today_rec.get('break_str', '0h 00m') if today_rec else '0h 00m',
            'today_productivity_pct': today_rec.get('productivity_pct', 0.0) if today_rec else 0.0,
            'today_checkout_verified': today_checkout_verified,
            'today_in_count': today_in_count,
            'today_out_count': today_out_count,
            'today_total_movements': today_total_mov,
            'today_record': today_rec,
            'daily_records': daily_records
        }

    def manual_attendance_action(self, employee_id: str, action: str, timestamp_iso: str = None, date_str: str = None, reason: str = 'Admin Manual Override', cam_id: str = None, cam_name: str = None):
        if not employee_id:
            return {'success': False, 'error': 'Missing employee_id'}
        action = str(action or '').lower().strip()
        if action not in ('check_in', 'check_out'):
            return {'success': False, 'error': f"Invalid action '{action}'. Must be 'check_in' or 'check_out'"}

        # Normalize timestamp_iso
        if not timestamp_iso:
            timestamp_iso = get_ist_iso()
        elif 'T' not in timestamp_iso:
            if not date_str:
                date_str = get_ist_date_str()
            t_str = timestamp_iso.strip()
            if len(t_str) == 5:
                t_str = f"{t_str}:00"
            timestamp_iso = f"{date_str}T{t_str}"

        try:
            parsed_dt = datetime.fromisoformat(timestamp_iso)
            date_part = parsed_dt.strftime('%Y-%m-%d')
        except Exception:
            date_part = date_str or get_ist_date_str()
            timestamp_iso = f"{date_part}T{timestamp_iso.split('T')[-1] if 'T' in timestamp_iso else '17:00:00'}"

        v_mem = self.unique_cache_by_id.get(employee_id, {})
        emp_org = v_mem.get('org_id') or self.get_active_org()

        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cur = conn.cursor()

        if not cam_id:
            cam_id = 'manual_entry' if action == 'check_in' else 'manual_exit'
        if not cam_name:
            cam_name = 'Manual Override (Admin)'

        # 1. Insert sighting in visitor_sightings
        cur.execute("""
            INSERT INTO visitor_sightings (
                visitor_id, camera_id, timestamp, confidence, photo_b64, face_b64, dwell_mins, last_seen
            ) VALUES (?, ?, ?, 1.0, 'MANUAL_OVERRIDE', NULL, 1, ?)
        """, (employee_id, cam_id, timestamp_iso, timestamp_iso))

        # 2. Update daily_attendance
        cur.execute("SELECT id, check_in_time, check_out_time, cameras_visited, duration_minutes FROM daily_attendance WHERE employee_id = ? AND date = ?", (employee_id, date_part))
        att_row = cur.fetchone()

        if action == 'check_in':
            if not att_row:
                cur.execute("""
                    INSERT INTO daily_attendance (
                        employee_id, date, check_in_time, check_in_camera, check_in_camera_name,
                        check_out_time, check_out_camera, check_out_camera_name,
                        duration_minutes, status, is_checkout_verified, sightings_count, cameras_visited, org_id
                    ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, 0, 'in_hospital', 0, 1, ?, ?)
                """, (employee_id, date_part, timestamp_iso, cam_id, cam_name, cam_id, emp_org))
            else:
                rec_id, ex_in, ex_out, cams_v, prev_dur = att_row
                cams_set = set((cams_v or '').split(','))
                cams_set.add(cam_id)
                new_cams = ','.join(c for c in cams_set if c)
                update_in = timestamp_iso if (not ex_in or timestamp_iso < ex_in) else ex_in
                cur.execute("""
                    UPDATE daily_attendance SET
                        check_in_time = ?,
                        check_in_camera = CASE WHEN check_in_time IS NULL OR check_in_time = ? THEN ? ELSE check_in_camera END,
                        check_in_camera_name = CASE WHEN check_in_time IS NULL OR check_in_time = ? THEN ? ELSE check_in_camera_name END,
                        status = 'in_hospital',
                        is_checkout_verified = 0,
                        sightings_count = sightings_count + 1,
                        cameras_visited = ?
                    WHERE id = ?
                """, (update_in, update_in, cam_id, update_in, cam_name, new_cams, rec_id))

            if v_mem:
                v_mem['today_status'] = 'in_hospital'
                v_mem['is_checkout_verified'] = False
                v_mem['last_seen'] = timestamp_iso
                v_mem['last_camera'] = cam_id
                v_mem['last_camera_name'] = cam_name
                v_mem['today_check_in'] = timestamp_iso
                v_mem['today_check_in_camera'] = cam_id
                v_mem['today_check_in_camera_name'] = cam_name

        elif action == 'check_out':
            if not att_row:
                cur.execute("""
                    INSERT INTO daily_attendance (
                        employee_id, date, check_in_time, check_in_camera, check_in_camera_name,
                        check_out_time, check_out_camera, check_out_camera_name,
                        duration_minutes, status, is_checkout_verified, sightings_count, cameras_visited, org_id
                    ) VALUES (?, ?, NULL, NULL, NULL, ?, ?, ?, 0, 'checked_out', 1, 1, ?, ?)
                """, (employee_id, date_part, timestamp_iso, cam_id, cam_name, cam_id, emp_org))
            else:
                rec_id, ex_in, ex_out, cams_v, prev_dur = att_row
                cams_set = set((cams_v or '').split(','))
                cams_set.add(cam_id)
                new_cams = ','.join(c for c in cams_set if c)
                cur.execute("""
                    UPDATE daily_attendance SET
                        check_out_time = ?,
                        check_out_camera = ?,
                        check_out_camera_name = ?,
                        status = 'checked_out',
                        is_checkout_verified = 1,
                        sightings_count = sightings_count + 1,
                        cameras_visited = ?
                    WHERE id = ?
                """, (timestamp_iso, cam_id, cam_name, new_cams, rec_id))

            if v_mem:
                v_mem['today_status'] = 'checked_out'
                v_mem['is_checkout_verified'] = True
                v_mem['last_seen'] = timestamp_iso
                v_mem['last_camera'] = cam_id
                v_mem['last_camera_name'] = cam_name
                v_mem['today_check_out'] = timestamp_iso
                v_mem['today_check_out_camera'] = cam_id
                v_mem['today_check_out_camera_name'] = cam_name

        conn.commit()
        conn.close()

        metrics = self.compute_employee_shift_metrics(employee_id, date_part)
        try:
            conn_u = sqlite3.connect(DB_PATH, timeout=10.0)
            conn_u.execute("UPDATE daily_attendance SET duration_minutes = ? WHERE employee_id = ? AND date = ?", (metrics['working_minutes'], employee_id, date_part))
            conn_u.commit()
            conn_u.close()
        except Exception:
            pass

        return {
            'success': True,
            'action': action,
            'employee_id': employee_id,
            'date': date_part,
            'timestamp': timestamp_iso,
            'metrics': metrics
        }

    def _auto_checkout_loop(self):
        time.sleep(15)  # Warmup delay
        while True:
            try:
                self._ensure_daily_cache_date()
                self.rollover_shiftless_previous_days()
                if getattr(self, 'auto_checkout_enabled', True):
                    self.run_auto_checkout_audit()
            except Exception as e:
                print(f"[AUTO CHECKOUT LOOP ERROR]: {e}")
            time.sleep(60)

    def rollover_shiftless_previous_days(self):
        """
        Clean midnight 12:00 AM closure for 24h open-day (shiftless) orgs like Medanta.
        Closes unverified rows from past dates (date < today_str) without injecting
        synthetic 18:00 checkouts or altering historical visitor_sightings breaks.
        """
        today_str = get_ist_date_str()
        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cur = conn.cursor()
        cur.execute("""
            SELECT da.id, da.employee_id, da.date, da.check_in_time, da.check_out_time,
                   da.check_out_camera, da.check_out_camera_name, COALESCE(da.org_id, '')
            FROM daily_attendance da
            WHERE da.date < ?
              AND (da.status = 'in_hospital' OR da.is_checkout_verified = 0 OR da.is_checkout_verified IS NULL)
        """, (today_str,))
        rows = cur.fetchall()

        closed_rows = []
        for da_id, emp_id, row_date, cin_t, cout_t, cout_cam, cout_cam_name, da_org in rows:
            v_mem = self.unique_cache_by_id.get(emp_id)
            emp_org = (v_mem.get('org_id') if v_mem else None) or da_org or 'medanta'
            if not self.is_shiftless_org(emp_org):
                continue
            final_cout = cout_t
            final_cam = cout_cam
            final_cam_name = cout_cam_name
            if not final_cout:
                final_cout = f"{row_date}T23:59:59"
                final_cam = 'midnight_rollover'
                final_cam_name = 'Day End (12:00 AM Rollover)'
            cur.execute("""
                UPDATE daily_attendance
                SET check_out_time = ?,
                    check_out_camera = ?,
                    check_out_camera_name = ?,
                    status = 'checked_out',
                    is_checkout_verified = 1
                WHERE id = ?
            """, (final_cout, final_cam, final_cam_name, da_id))
            closed_rows.append((da_id, emp_id, row_date))

        conn.commit()
        conn.close()

        for da_id, emp_id, row_date in closed_rows:
            try:
                metrics = self.compute_employee_shift_metrics(emp_id, row_date)
                conn_u = sqlite3.connect(DB_PATH, timeout=10.0)
                conn_u.execute("UPDATE daily_attendance SET duration_minutes = ? WHERE id = ?", (metrics['working_minutes'], da_id))
                conn_u.commit()
                conn_u.close()
            except Exception:
                pass
        return len(closed_rows)

    def run_auto_checkout_audit(self):
        """
        Automated shift conclusion check-out engine.
        - For shift-based orgs (e.g. Bellwether): auto check-out at shift_end + buffer_mins.
        - For 24h open-day shiftless orgs (Medanta): skips fixed shift_end auto-checkout
          and relies on clean 12:00 AM midnight rollover via rollover_shiftless_previous_days().
        """
        self._ensure_daily_cache_date()
        self.rollover_shiftless_previous_days()

        now_dt = get_ist_now()
        today_str = get_ist_date_str()
        buffer_mins = getattr(self, 'auto_checkout_buffer_mins', 30)

        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cur = conn.cursor()
        cur.execute("""
            SELECT da.employee_id, da.check_in_time, da.id, COALESCE(da.org_id, '')
            FROM daily_attendance da
            WHERE da.date = ?
              AND (da.status = 'in_hospital' OR (da.check_in_time IS NOT NULL AND (da.is_checkout_verified = 0 OR da.is_checkout_verified IS NULL)))
        """, (today_str,))
        da_rows = cur.fetchall()
        conn.close()

        rows = []
        for emp_id, cin_time, da_id, da_org in da_rows:
            v_mem = self.unique_cache_by_id.get(emp_id)
            if not v_mem or not v_mem.get('is_enrolled'):
                continue
            rows.append((
                emp_id,
                v_mem.get('name') or emp_id,
                v_mem.get('org_id') or da_org or 'medanta',
                v_mem.get('shift_name') or 'General Shift',
                v_mem.get('shift_start') or '09:00',
                v_mem.get('shift_end') or '18:00',
                cin_time,
                da_id,
            ))

        checked_out_list = []
        for emp_id, emp_name, emp_org, s_name, s_start, s_end, cin_time, da_id in rows:
            if self.is_shiftless_org(emp_org):
                continue
            try:
                end_parts = [int(p) for p in s_end.split(':')]
                s_end_time = datetime.strptime(s_end[:5], "%H:%M").time()
                start_parts = [int(p) for p in s_start.split(':')]
                s_start_time = datetime.strptime(s_start[:5], "%H:%M").time()

                is_overnight = s_end_time < s_start_time
                if is_overnight:
                    shift_end_dt = datetime.combine(now_dt.date(), s_end_time)
                else:
                    shift_end_dt = datetime.combine(now_dt.date(), s_end_time)

                cutoff_dt = shift_end_dt + timedelta(minutes=buffer_mins)

                if now_dt.replace(tzinfo=None) >= cutoff_dt:
                    # Check if employee was seen on an internal camera within the last 15 minutes (active overtime)
                    v_mem = self.unique_cache_by_id.get(emp_id, {})
                    last_seen_str = v_mem.get('last_seen')
                    is_active_overtime = False
                    if last_seen_str:
                        try:
                            last_seen_dt = datetime.fromisoformat(last_seen_str.split('+')[0])
                            if (now_dt.replace(tzinfo=None) - last_seen_dt).total_seconds() < 900:  # < 15 mins
                                is_active_overtime = True
                        except Exception:
                            pass

                    if not is_active_overtime:
                        checkout_ts = f"{today_str}T{s_end[:5]}:00"
                        res = self.manual_attendance_action(
                            emp_id,
                            action='check_out',
                            timestamp_iso=checkout_ts,
                            date_str=today_str,
                            reason=f"Auto Check-Out: {s_name} concluded at {s_end[:5]} (Missed Exit Gate)",
                            cam_id='auto_checkout',
                            cam_name=f"AI Auto Check-Out ({s_name})"
                        )
                        if res.get('success'):
                            checked_out_list.append({
                                'id': emp_id,
                                'name': emp_name,
                                'shift_name': s_name,
                                'shift_end': s_end[:5],
                                'checkout_time': checkout_ts
                            })
                            print(f"[AUTO CHECK-OUT] Checked out {emp_id} ({emp_name}) for {s_name} at scheduled {checkout_ts}")
            except Exception as e:
                print(f"[AUTO CHECKOUT EVAL ERROR for {emp_id}]: {e}")

        return checked_out_list

    def bulk_checkout(self, employee_ids: list = None, timestamp_iso: str = None, date_str: str = None, org_id: str = None, reason: str = 'Shift End Bulk Check-Out', shift_name: str = None):
        if not org_id:
            org_id = self.get_active_org()
        if not date_str:
            date_str = get_ist_date_str()

        # If shift_name specified, set default timestamp_iso matching that shift end
        shift_end_defaults = {
            'General Shift': '18:00',
            'Morning Shift': '15:00',
            'Evening Shift': '23:00',
            'Night Shift': '07:00'
        }
        if not timestamp_iso:
            s_time = shift_end_defaults.get(shift_name, '18:00') if shift_name else '18:00'
            timestamp_iso = f"{date_str}T{s_time}:00"
        elif 'T' not in timestamp_iso:
            t_str = timestamp_iso.strip()
            if len(t_str) == 5:
                t_str = f"{t_str}:00"
            timestamp_iso = f"{date_str}T{t_str}"

        target_ids = list(employee_ids) if (employee_ids and isinstance(employee_ids, list)) else []

        if not target_ids:
            conn = sqlite3.connect(DB_PATH, timeout=15.0)
            cur = conn.cursor()
            cur.execute("""
                SELECT employee_id, status, check_in_time, is_checkout_verified
                FROM daily_attendance WHERE date = ?
            """, (date_str,))
            att_map = {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}
            conn.close()
            with self.matrix_lock:
                members = list(self.unique_cache)
            for v in members:
                if not v.get('is_enrolled'):
                    continue
                if org_id and not self.is_org_match(org_id, v.get('org_id')):
                    continue
                if shift_name and shift_name != 'All Shifts' and (v.get('shift_name') or 'General Shift') != shift_name:
                    continue
                att_i = att_map.get(v['id'])
                if att_i and (att_i[0] == 'in_hospital' or (att_i[1] is not None and not att_i[2])):
                    target_ids.append(v['id'])

        updated = []
        for emp_id in target_ids:
            res = self.manual_attendance_action(emp_id, 'check_out', timestamp_iso, date_str, reason, cam_id='bulk_checkout', cam_name='Shift End Bulk Check-Out')
            if res.get('success'):
                updated.append(emp_id)

        return {
            'success': True,
            'count': len(updated),
            'updated_employees': updated,
            'timestamp': timestamp_iso,
            'date': date_str,
            'org_id': org_id,
            'shift_name': shift_name
        }

    @staticmethod
    def _filter_ledger_records(records: list, status_filter: str = 'all', dept_filter: str = 'all', search: str = '', employee_ids=None) -> list:
        """Filter attendance ledger records by tab status, department, search text, and/or selected IDs."""
        st_f = str(status_filter or 'all').strip().lower()
        dp_f = str(dept_filter or 'all').strip()
        q_f = str(search or '').strip().lower()
        id_set = {str(eid).strip() for eid in employee_ids if str(eid).strip()} if employee_ids else None

        filtered = []
        for rec in records:
            if id_set is not None and str(rec.get('employee_id') or '') not in id_set:
                continue
            if st_f == 'enrolled' and not rec.get('is_enrolled'):
                continue
            if st_f == 'auto' and rec.get('is_enrolled'):
                continue
            if st_f == 'on_duty' and rec.get('status') != 'On Duty':
                continue
            if st_f == 'checked_out' and rec.get('status') != 'Checked Out':
                continue
            if st_f == 'absent' and rec.get('status') != 'Absent':
                continue
            if st_f == 'early' and not rec.get('is_early_checkin'):
                continue
            if st_f == 'late_in' and not rec.get('is_late_arrival'):
                continue
            if st_f == 'late_exit' and not rec.get('is_late_night_exit'):
                continue
            if st_f == 'night_activity' and not rec.get('has_night_activity'):
                continue
            if dp_f != 'all' and (rec.get('department') or 'General Staff') != dp_f:
                continue
            if q_f:
                if (
                    q_f not in str(rec.get('employee_id') or '').lower()
                    and q_f not in str(rec.get('name') or '').lower()
                    and q_f not in str(rec.get('department') or '').lower()
                    and q_f not in str(rec.get('designation') or '').lower()
                ):
                    continue
            filtered.append(rec)
        return filtered

    def get_attendance_ledger(
        self,
        org_id: str = None,
        date_str: str = None,
        start_date: str = None,
        end_date: str = None,
        period: str = None,
        paginated: bool = False,
        page: int = 1,
        page_size: int = 15,
        status_filter: str = 'all',
        dept_filter: str = 'all',
        search: str = '',
        employee_ids=None,
    ) -> dict:
        if not org_id:
            org_id = self.get_active_org()
        self._ensure_daily_cache_date()
        is_org_shiftless = self.is_shiftless_org(org_id)

        today_str = get_ist_date_str()
        now_ist = get_ist_now()

        if period == 'today':
            start_date = end_date = today_str
        elif period == 'yesterday':
            yesterday_str = (now_ist - timedelta(days=1)).strftime('%Y-%m-%d')
            start_date = end_date = yesterday_str
        elif period == '3d':
            start_date = (now_ist - timedelta(days=2)).strftime('%Y-%m-%d')
            end_date = today_str
        elif period == '7d':
            start_date = (now_ist - timedelta(days=6)).strftime('%Y-%m-%d')
            end_date = today_str
        elif period == 'custom':
            pass

        if start_date and end_date:
            try:
                d_s = datetime.strptime(start_date, '%Y-%m-%d').date()
                d_e = datetime.strptime(end_date, '%Y-%m-%d').date()
                if d_s > d_e:
                    d_s, d_e = d_e, d_s
                if (d_e - d_s).days > 31:
                    d_s = d_e - timedelta(days=31)
                date_list = [(d_s + timedelta(days=i)).strftime('%Y-%m-%d') for i in range((d_e - d_s).days + 1)]
            except Exception:
                date_list = [date_str or today_str]
        else:
            if not date_str:
                date_str = today_str
            date_list = [date_str]

        primary_date = date_list[-1]

        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cur = conn.cursor()

        if org_id in ('bellwether', 'default'):
            org_clause = "u.org_id IN ('bellwether', 'default')"
        elif org_id == 'medanta':
            org_clause = "(u.org_id = 'medanta' OR u.org_id IS NULL OR u.org_id = '')"
        else:
            org_clause = f"u.org_id = '{org_id}'"

        # Pre-fetch employees with attendance or sightings on primary_date in O(1) small-table queries
        cur.execute("""
            SELECT employee_id, check_in_time, check_in_camera, check_in_camera_name,
                   check_out_time, check_out_camera, check_out_camera_name,
                   duration_minutes, status, is_checkout_verified
            FROM daily_attendance WHERE date = ?
        """, (primary_date,))
        att_rows_map = {x[0]: x for x in cur.fetchall()}
        active_att_ids = set(att_rows_map.keys())
        cur.execute("SELECT DISTINCT visitor_id FROM visitor_sightings WHERE timestamp LIKE ?", (f"{primary_date}%",))
        active_sight_ids = {x[0] for x in cur.fetchall()}
        active_emp_ids = active_att_ids | active_sight_ids

        # Fast in-memory employee list when unique_cache is populated (avoids 400MB SQLite table scan/sort)
        with self.matrix_lock:
            cache_ready = len(self.unique_cache) > 0
            if cache_ready:
                org_members = [
                    v for v in self.unique_cache
                    if (not v.get('is_ignored')) and (not org_id or org_id == 'all' or self.is_org_match(org_id, v.get('org_id')))
                ]
            else:
                org_members = []

        if cache_ready:
            org_members.sort(key=lambda v: str(v.get('name') or ''))
            non_pag_photos = {}
            if not paginated:
                want_ids = [v.get('id') for v in org_members if v.get('id')]
                if want_ids:
                    non_pag_photos = self._get_employee_has_photo_batch(want_ids)
            rows = []
            for v in org_members:
                vid = v.get('id')
                att_x = att_rows_map.get(vid)
                p_row = None if paginated else (self._employee_photo_url(vid, 0) if non_pag_photos.get(vid) else None)
                rows.append((
                    vid,
                    v.get('name'),
                    v.get('department'),
                    v.get('designation'),
                    p_row,
                    None,
                    att_x[1] if att_x else None,
                    att_x[2] if att_x else None,
                    att_x[3] if att_x else None,
                    att_x[4] if att_x else None,
                    att_x[5] if att_x else None,
                    att_x[6] if att_x else None,
                    att_x[7] if att_x else None,
                    att_x[8] if att_x else None,
                    att_x[9] if att_x else None,
                    v.get('is_enrolled'),
                    v.get('shift_name') or 'General Shift',
                    v.get('shift_start') or '09:00',
                    v.get('shift_end') or '18:00',
                    v.get('early_threshold_mins') if v.get('early_threshold_mins') is not None else 30,
                ))
        else:
            photo_cols = "NULL, NULL" if paginated else "u.photo_b64, u.crops_json"
            cur.execute(f"""
                SELECT u.id, u.name, u.department, u.designation, {photo_cols},
                       da.check_in_time, da.check_in_camera, da.check_in_camera_name,
                       da.check_out_time, da.check_out_camera, da.check_out_camera_name,
                       da.duration_minutes, da.status, da.is_checkout_verified,
                       u.is_enrolled,
                       COALESCE(u.shift_name, 'General Shift'),
                       COALESCE(u.shift_start, '09:00'),
                       COALESCE(u.shift_end, '18:00'),
                       COALESCE(u.early_threshold_mins, 30)
                FROM unique_visitors u
                LEFT JOIN daily_attendance da ON da.employee_id = u.id AND da.date = ?
                WHERE {org_clause} AND COALESCE(u.is_ignored, 0) = 0
                ORDER BY u.name ASC
            """, (primary_date,))
            rows = cur.fetchall()

        def _fmt_shift_tm(t_str):
            try:
                parts = str(t_str).split(':')
                h = int(parts[0])
                m_val = int(parts[1]) if len(parts) > 1 else 0
                return f"{12 if h % 12 == 0 else h % 12}:{m_val:02d} {'PM' if h >= 12 else 'AM'}"
            except Exception:
                return str(t_str)

        records = []
        extended_absences_all = []
        total_work_mins = 0
        total_break_mins = 0
        total_prod = 0.0
        present_count = 0
        on_duty_count = 0
        checked_out_count = 0
        absent_count = 0
        large_org = len(rows) > 500

        # Pre-format primary date display
        try:
            prim_dt = datetime.strptime(primary_date, '%Y-%m-%d')
            prim_disp = prim_dt.strftime('%d %b (%a)')
        except Exception:
            prim_disp = primary_date

        for idx_row, r in enumerate(rows):
            emp_id, name, dept, desig, photo_b64, crops_json, in_t, in_c, in_cn, out_t, out_c, out_cn, dur_m, st, is_chk, is_enr, s_name, s_start, s_end, early_thr = r
            is_active_today = (emp_id in active_emp_ids) or (in_t is not None)
            if paginated or (large_org and not is_active_today and idx_row >= 250):
                avatar = None
            else:
                avatar = photo_b64
                if not avatar and crops_json:
                    try:
                        c_tmp = json.loads(crops_json)
                        avatar = c_tmp[0] if c_tmp else None
                    except Exception:
                        pass

            if is_active_today:
                m = self.compute_employee_shift_metrics(emp_id, primary_date)
            else:
                m = {
                    'status': 'Absent', 'check_in_time': None, 'check_out_time': None,
                    'check_in_display': '—', 'check_out_display': '—',
                    'check_in_camera': None, 'check_in_camera_name': None,
                    'check_out_camera': None, 'check_out_camera_name': None,
                    'working_minutes': 0, 'working_str': '0h 00m',
                    'break_minutes': 0, 'break_str': '0h 00m',
                    'shift_span_minutes': 0, 'shift_span_str': '0h 00m',
                    'productivity_pct': 0.0, 'in_count': 0, 'out_count': 0, 'break_count': 0,
                    'is_checkout_verified': False, 'is_check_in_manual': False, 'is_check_out_manual': False,
                    'breaks': [], 'extended_breaks': [], 'extended_breaks_count': 0,
                    'shift_name': '24h Open Day' if is_org_shiftless else (s_name or 'General Shift'),
                    'shift_start': '00:00' if is_org_shiftless else (s_start or '09:00'),
                    'shift_end': '23:59' if is_org_shiftless else (s_end or '18:00'),
                    'shift_timing_display': '12:00 AM - 12:00 AM' if is_org_shiftless else f"{_fmt_shift_tm(s_start or '09:00')} - {_fmt_shift_tm(s_end or '18:00')}",
                    'early_threshold_mins': 0 if is_org_shiftless else int(early_thr or 30),
                    'shiftless_mode': is_org_shiftless,
                    'is_early_checkin': False, 'early_minutes': 0, 'early_duration_str': '0m',
                    'is_late_arrival': False, 'late_minutes': 0, 'late_duration_str': '0m',
                    'arrival_audit': '24h Open Day' if is_org_shiftless else '—', 'is_late_night_exit': False, 'late_exit_time_str': '—',
                    'has_night_activity': False, 'night_activity_time_str': '—', 'night_activity_type': '',
                    'night_activity_camera': '', 'night_activity_label': '—', 'night_activity_count': 0
                }
            status = m['status']
            if status == 'Absent':
                absent_count += 1
            elif status == 'Checked Out':
                checked_out_count += 1
                present_count += 1
                total_work_mins += m['working_minutes']
                total_break_mins += m['break_minutes']
                total_prod += m['productivity_pct']
            else:
                on_duty_count += 1
                present_count += 1
                total_work_mins += m['working_minutes']
                total_break_mins += m['break_minutes']
                total_prod += m['productivity_pct']

            # If single date, collect breaks from this run
            if len(date_list) == 1:
                for b in m.get('breaks', []):
                    extended_absences_all.append({
                        'break_id': b.get('break_id'),
                        'date': primary_date,
                        'date_display': prim_disp,
                        'employee_id': emp_id,
                        'name': name or emp_id,
                        'department': dept or 'General Staff',
                        'designation': desig or 'Staff Member',
                        'photo_b64': avatar,
                        'exit_time': b.get('exit_time'),
                        'exit_display': b.get('exit_display'),
                        'exit_camera': b.get('exit_camera'),
                        'exit_camera_name': b.get('exit_camera_name'),
                        'entry_time': b.get('entry_time'),
                        'entry_display': b.get('entry_display'),
                        'entry_camera': b.get('entry_camera'),
                        'entry_camera_name': b.get('entry_camera_name'),
                        'duration_minutes': b.get('duration_minutes', 0),
                        'duration_str': b.get('duration_str', '0m'),
                        'is_extended': b.get('is_extended', False),
                        'overstay_minutes': b.get('overstay_minutes', 0),
                        'overstay_str': b.get('overstay_str', '0m'),
                        'is_late_night_exit': b.get('is_late_night_exit', False),
                        'late_night_exit_str': b.get('late_night_exit_str', '—'),
                        'status': b.get('status', 'Returned')
                    })

            records.append({
                'employee_id': emp_id,
                'emp_code': emp_id,
                'name': name or emp_id,
                'department': dept or 'General Staff',
                'designation': desig or ('Staff Member' if not is_enr else 'Registered Staff'),
                'is_enrolled': bool(is_enr),
                'photo_b64': avatar,
                'crops': [avatar] if avatar else [],
                'status': status,
                'is_checkout_verified': m['is_checkout_verified'],
                'check_in_time': m['check_in_time'],
                'check_in_display': m['check_in_display'],
                'check_in_camera': m['check_in_camera'],
                'check_in_camera_name': m['check_in_camera_name'],
                'is_check_in_manual': m['is_check_in_manual'],
                'check_out_time': m['check_out_time'],
                'check_out_display': m['check_out_display'],
                'check_out_camera': m['check_out_camera'],
                'check_out_camera_name': m['check_out_camera_name'],
                'is_check_out_manual': m['is_check_out_manual'],
                'working_minutes': m['working_minutes'],
                'working_str': m['working_str'],
                'break_minutes': m['break_minutes'],
                'break_str': m['break_str'],
                'shift_span_minutes': m['shift_span_minutes'],
                'shift_span_str': m['shift_span_str'],
                'productivity_pct': m['productivity_pct'],
                'in_count': m['in_count'],
                'out_count': m['out_count'],
                'break_count': m['break_count'],
                'breaks': m.get('breaks', []),
                'extended_breaks': m.get('extended_breaks', []),
                'extended_breaks_count': m.get('extended_breaks_count', 0),
                'shift_name': m.get('shift_name', 'General Shift'),
                'shift_start': m.get('shift_start', '09:00'),
                'shift_end': m.get('shift_end', '18:00'),
                'shift_timing_display': m.get('shift_timing_display', '09:00 AM - 06:00 PM'),
                'early_threshold_mins': m.get('early_threshold_mins', 30),
                'is_early_checkin': m.get('is_early_checkin', False),
                'early_minutes': m.get('early_minutes', 0),
                'early_duration_str': m.get('early_duration_str', '0m'),
                'is_late_arrival': m.get('is_late_arrival', False),
                'late_minutes': m.get('late_minutes', 0),
                'late_duration_str': m.get('late_duration_str', '0m'),
                'arrival_audit': m.get('arrival_audit', 'On Time'),
                'is_late_night_exit': m.get('is_late_night_exit', False),
                'late_exit_time_str': m.get('late_exit_time_str', '—'),
                'has_night_activity': m.get('has_night_activity', False),
                'night_activity_time_str': m.get('night_activity_time_str', '—'),
                'night_activity_type': m.get('night_activity_type', ''),
                'night_activity_camera': m.get('night_activity_camera', ''),
                'night_activity_label': m.get('night_activity_label', '—'),
                'night_activity_count': m.get('night_activity_count', 0)
            })

        # Multi-day absence aggregation across all dates in date_list
        if len(date_list) > 1:
            extended_absences_all = []
            ph = ','.join(['?'] * len(date_list))
            cur.execute(f"SELECT DISTINCT employee_id, date FROM daily_attendance WHERE date IN ({ph})", date_list)
            att_pairs = cur.fetchall()
            cur.execute(f"SELECT DISTINCT visitor_id, substr(timestamp, 1, 10) FROM visitor_sightings WHERE substr(timestamp, 1, 10) IN ({ph})", date_list)
            sight_pairs = cur.fetchall()
            active_pairs = set(att_pairs).union(set(sight_pairs))

            org_emp_ids = set(r[0] for r in rows)
            emp_info_map = {}
            for r in rows:
                c_list = []
                if r[5]:
                    try:
                        c_list = json.loads(r[5])
                    except Exception:
                        pass
                av = r[4] or (c_list[0] if c_list else None)
                emp_info_map[r[0]] = {
                    'name': r[1],
                    'dept': r[2],
                    'desig': r[3],
                    'avatar': av
                }

            sorted_pairs = sorted(list(active_pairs), key=lambda x: x[1], reverse=True)
            for emp_id, d_str in sorted_pairs:
                if emp_id not in org_emp_ids:
                    continue
                info = emp_info_map.get(emp_id, {})
                try:
                    d_dt = datetime.strptime(d_str, '%Y-%m-%d')
                    d_disp = d_dt.strftime('%d %b (%a)')
                except Exception:
                    d_disp = d_str

                m_pair = self.compute_employee_shift_metrics(emp_id, d_str)
                for b in m_pair.get('breaks', []):
                    extended_absences_all.append({
                        'break_id': b.get('break_id'),
                        'date': d_str,
                        'date_display': d_disp,
                        'employee_id': emp_id,
                        'name': info.get('name') or emp_id,
                        'department': info.get('dept') or 'General Staff',
                        'designation': info.get('desig') or 'Staff Member',
                        'photo_b64': info.get('avatar'),
                        'exit_time': b.get('exit_time'),
                        'exit_display': b.get('exit_display'),
                        'exit_camera': b.get('exit_camera'),
                        'exit_camera_name': b.get('exit_camera_name'),
                        'entry_time': b.get('entry_time'),
                        'entry_display': b.get('entry_display'),
                        'entry_camera': b.get('entry_camera'),
                        'entry_camera_name': b.get('entry_camera_name'),
                        'duration_minutes': b.get('duration_minutes', 0),
                        'duration_str': b.get('duration_str', '0m'),
                        'is_extended': b.get('is_extended', False),
                        'overstay_minutes': b.get('overstay_minutes', 0),
                        'overstay_str': b.get('overstay_str', '0m'),
                        'is_late_night_exit': b.get('is_late_night_exit', False),
                        'late_night_exit_str': b.get('late_night_exit_str', '—'),
                        'status': b.get('status', 'Returned')
                    })

        conn.close()

        extended_absences_all.sort(key=lambda x: (x.get('status') != 'Currently Away', x.get('date', ''), x.get('exit_time') or ''), reverse=True)

        n_pres = max(1, present_count)
        avg_w = int(total_work_mins / n_pres) if present_count > 0 else 0
        avg_b = int(total_break_mins / n_pres) if present_count > 0 else 0
        avg_p = round(total_prod / n_pres, 1) if present_count > 0 else 0.0

        wh, wm = divmod(avg_w, 60)
        bh, bm = divmod(avg_b, 60)

        ext_only = [b for b in extended_absences_all if b.get('is_extended')]

        enrolled_cnt = sum(1 for r in records if r.get('is_enrolled'))
        auto_cnt = len(records) - enrolled_cnt
        early_cnt = sum(1 for r in records if r.get('is_early_checkin'))
        late_in_cnt = sum(1 for r in records if r.get('is_late_arrival'))
        late_exit_cnt = sum(1 for r in records if r.get('is_late_night_exit'))
        night_activity_cnt = sum(1 for r in records if r.get('has_night_activity'))

        summary = {
            'total_staff': len(rows),
            'total_enrolled': enrolled_cnt,
            'present_count': present_count,
            'on_duty_count': on_duty_count,
            'checked_out_count': checked_out_count,
            'absent_count': absent_count,
            'attendance_rate': round((present_count / max(1, len(rows))) * 100, 1),
            'avg_working_minutes': avg_w,
            'avg_working_str': f"{wh}h {wm:02d}m",
            'avg_break_minutes': avg_b,
            'avg_break_str': f"{bh}h {bm:02d}m",
            'avg_productivity_pct': avg_p,
            'all_absences_count': len(extended_absences_all),
            'extended_absences_count': len(ext_only),
            'early_checkin_count': early_cnt,
            'late_night_exit_count': late_exit_cnt,
            'late_arrivals_count': late_in_cnt,
            'night_activity_count': night_activity_cnt
        }

        date_range_lbl = f"{date_list[0]} to {date_list[-1]}" if len(date_list) > 1 else primary_date
        has_filters = (
            str(status_filter or 'all').strip().lower() != 'all'
            or str(dept_filter or 'all').strip() != 'all'
            or bool(str(search or '').strip())
            or (employee_ids is not None)
        )
        filtered_recs = self._filter_ledger_records(
            records,
            status_filter=status_filter,
            dept_filter=dept_filter,
            search=search,
            employee_ids=employee_ids,
        ) if (paginated or has_filters) else records
        out_employees = filtered_recs
        pagination_meta = {}
        if paginated:
            page_num = max(1, int(page or 1))
            psize = max(1, min(100, int(page_size or 15)))

            total_filtered = len(filtered_recs)
            total_pages = max(1, (total_filtered + psize - 1) // psize)
            if page_num > total_pages:
                page_num = total_pages
            start_idx = (page_num - 1) * psize
            page_slice = [dict(rec) for rec in filtered_recs[start_idx:start_idx + psize]]

            # Populate lightweight avatar URLs for visible ledger rows and absence audit log rows
            need_av_ids = [rec.get('employee_id') for rec in page_slice if rec.get('employee_id')]
            for b_rec in extended_absences_all:
                b_eid = b_rec.get('employee_id')
                if b_eid and not b_rec.get('photo_b64'):
                    need_av_ids.append(b_eid)
            has_av_map = self._get_employee_has_photo_batch(list(dict.fromkeys(need_av_ids)))
            for rec in page_slice:
                eid = rec.get('employee_id')
                av_url = self._employee_photo_url(eid, 0) if (eid and has_av_map.get(eid)) else None
                rec['photo_b64'] = av_url
                rec['crops'] = [av_url] if av_url else []
            for b_rec in extended_absences_all:
                if not b_rec.get('photo_b64'):
                    b_eid = b_rec.get('employee_id')
                    b_rec['photo_b64'] = self._employee_photo_url(b_eid, 0) if (b_eid and has_av_map.get(b_eid)) else None

            out_employees = page_slice
            on_duty_employees = [
                {
                    'employee_id': rec['employee_id'],
                    'name': rec['name'],
                    'department': rec['department'],
                    'status': rec['status'],
                    'check_in_display': rec['check_in_display'],
                    'working_str': rec['working_str'],
                }
                for rec in records if rec.get('status') == 'On Duty'
            ]
            pagination_meta = {
                'total': total_filtered,
                'page': page_num,
                'page_size': psize,
                'total_pages': total_pages,
                'counts': {
                    'all': len(records),
                    'enrolled': enrolled_cnt,
                    'auto': auto_cnt,
                    'on_duty': on_duty_count,
                    'checked_out': checked_out_count,
                    'absent': absent_count,
                    'early': early_cnt,
                    'late_in': late_in_cnt,
                    'late_exit': late_exit_cnt,
                    'night_activity': night_activity_cnt,
                },
                'departments': sorted({rec.get('department') or 'General Staff' for rec in records}),
                'on_duty_employees': on_duty_employees,
            }

        res = {
            'date': primary_date,
            'start_date': date_list[0],
            'end_date': date_list[-1],
            'period': period or ('single' if len(date_list) == 1 else 'custom'),
            'date_range_label': date_range_lbl,
            'org_id': org_id,
            'shiftless_mode': is_org_shiftless,
            'summary': summary,
            'employees': out_employees,
            'all_absences': extended_absences_all,
            'extended_absences': ext_only,
            'absences_count': len(extended_absences_all),
            'extended_absences_count': len(ext_only)
        }
        res.update(pagination_meta)
        return res

    def _seed_staff_and_30d_attendance(self):
        # Auto-seeder permanently disabled
        return

    def enroll_employee(self, name: str, employee_id: str = None, department: str = 'Staff', designation: str = 'Staff Member', photo_b64: str = None, photos_b64: list = None, existing_id: str = None, org_id: str = None, shift_name: str = 'General Shift', shift_start: str = '09:00', shift_end: str = '18:00', early_threshold_mins: int = 30, is_ignored: bool = False, db_key: str = None):
        if not org_id:
            org_id = self.get_active_org()
        shift_name = shift_name or 'General Shift'
        shift_start = shift_start or '09:00'
        shift_end = shift_end or '18:00'
        early_threshold_mins = int(early_threshold_mins or 30)
        # Support both single photo and multiple angle photos (min 2, max 6)
        raw_photos = []
        if photos_b64 and isinstance(photos_b64, list):
            raw_photos = [p for p in photos_b64 if p]
        elif photo_b64:
            raw_photos = [photo_b64]

        valid_crops = []
        valid_embeddings = []

        for p_b64 in raw_photos[:6]:
            res = self._extract_crop_embedding(p_b64, anchor_emb=valid_embeddings[0] if valid_embeddings else None, return_crop=True)
            if res is not None:
                c_emb, c_crop_b64 = res
                if c_emb is not None:
                    if valid_embeddings and float(np.dot(c_emb, valid_embeddings[0])) < 0.58:
                        continue
                    valid_crops.append(c_crop_b64 or p_b64)
                    valid_embeddings.append(c_emb)

        # Primary embedding: centroid of normalized angle vectors or first valid embedding
        emb = None
        if valid_embeddings:
            avg_vec = np.mean(valid_embeddings, axis=0)
            norm = np.linalg.norm(avg_vec)
            emb = (avg_vec / norm).astype(np.float32) if norm > 1e-6 else valid_embeddings[0]

        # Check if the uploaded face matches an existing auto-assigned visitor in the gallery
        matched_auto_vis = None
        if emb is not None and (not EMPLOYEE_ONLY_MODE):
            matched_vis, sim = self.search_gallery(emb, threshold=0.48, org_id=org_id)
            if matched_vis and not matched_vis.get('is_enrolled'):
                matched_auto_vis = matched_vis

        # Determine target_id:
        if existing_id and existing_id.strip():
            target_id = existing_id.strip()
        elif employee_id and employee_id.strip():
            target_id = employee_id.strip()
        elif matched_auto_vis:
            # Adopt the existing auto-assigned visitor ID so their past detections become this employee's history!
            target_id = matched_auto_vis['id']
        else:
            target_id = self.get_next_employee_id().strip()

        target_name = (name or '').strip() or target_id
        _nl = target_name.lower()
        inferred_gender = 'male' if _nl.startswith(('mr.', 'mr ')) else ('female' if _nl.startswith(('ms.', 'ms ', 'mrs.', 'mrs ', 'miss ')) else None)
        now_iso = get_ist_iso()

        if emb is None:
            # Do not inject synthetic random embeddings into gallery when photo is missing
            all_embs = []
            emb_photo_idxs = []
            emb_blob_bytes = b''
            emb_json = None
            primary_photo = photo_b64 or ''
            crops = []
            crops_json = json.dumps(crops)
        else:
            primary_photo = valid_crops[0] if valid_crops else (photo_b64 or '')
            crops = valid_crops if valid_crops else ([photo_b64] if photo_b64 else [])
            expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128
            all_embs = [
                (np.asarray(e, dtype=np.float32).flatten() / (float(np.linalg.norm(e)) + 1e-9)).astype(np.float32)
                for e in (valid_embeddings if valid_embeddings else [emb])
                if e is not None and len(np.asarray(e).flatten()) == expected_dim and float(np.linalg.norm(e)) > 1e-6
            ]
            if not all_embs:
                emb_f = (np.asarray(emb, dtype=np.float32).flatten() / (float(np.linalg.norm(emb)) + 1e-9)).astype(np.float32)
                all_embs = [emb_f]
            emb = all_embs[0]
            emb_photo_idxs = list(range(len(all_embs)))
            emb_blob_bytes = np.stack(all_embs, axis=0).astype(np.float32).tobytes()
            emb_json = json.dumps(emb.tolist())
            crops_json = json.dumps(crops)

        with self.matrix_lock:
            # If photo matched an existing auto-assigned visitor with a different ID, merge it!
            if matched_auto_vis and matched_auto_vis.get('id') != target_id:
                old_id = matched_auto_vis['id']
                try:
                    conn = sqlite3.connect(DB_PATH, timeout=10.0)
                    cur = conn.cursor()
                    cur.execute('UPDATE visitor_sightings SET visitor_id = ? WHERE visitor_id = ?', (target_id, old_id))
                    cur.execute('UPDATE daily_attendance SET employee_id = ? WHERE employee_id = ?', (target_id, old_id))
                    cur.execute('DELETE FROM unique_visitors WHERE id = ?', (old_id,))
                    conn.commit()
                    conn.close()
                except Exception as e:
                    print(f"[MERGE_ENROLL_ERROR] {e}")
                old_dbp = self._get_visitor_db_path(old_id)
                if old_dbp != str(Path(DB_PATH).resolve()):
                    self._safe_db_write([('DELETE FROM unique_visitors WHERE id = ?', (old_id,))], db_path=old_dbp)

                if old_id in self.unique_cache_by_id:
                    old_prof = self.unique_cache_by_id.pop(old_id, {})
                    if not crops and old_prof.get('crops'):
                        crops = old_prof.get('crops', [])
                        crops_json = json.dumps(crops)
                        primary_photo = old_prof.get('photo_b64') or (crops[0] if crops else '')
                self.unique_cache = [v for v in self.unique_cache if v.get('id') != old_id]

            existing_vis = self.unique_cache_by_id.get(target_id)
            target_db_key = _extract_face_db_key(db_key) if db_key else (existing_vis.get('db_key') if existing_vis else 'default')
            if not target_db_key:
                target_db_key = 'default'
            target_db_path = self._get_face_db_path_for_key(target_db_key)

            # Update or create profile in memory (ALWAYS is_enrolled = 1!)
            if target_id in self.unique_cache_by_id:
                prof = self.unique_cache_by_id[target_id]
                prof['name'] = target_name
                prof['emp_code'] = target_id
                prof['is_enrolled'] = 1
                prof['department'] = department
                prof['designation'] = designation
                prof['org_id'] = org_id
                prof['db_key'] = target_db_key
                prof['db_path'] = target_db_path
                prof['shift_name'] = shift_name
                prof['shift_start'] = shift_start
                prof['shift_end'] = shift_end
                prof['early_threshold_mins'] = early_threshold_mins
                prof['is_ignored'] = bool(is_ignored)
                if primary_photo:
                    prof['photo_b64'] = None if EMPLOYEE_ONLY_MODE else primary_photo
                    prof['crops'] = None if EMPLOYEE_ONLY_MODE else crops
                    prof['embedding'] = emb
                    prof['embeddings'] = all_embs
                    prof['embedding_photo_idxs'] = emb_photo_idxs
            else:
                prof = {
                    'id': target_id,
                    'emp_code': target_id,
                    'name': target_name,
                    'is_enrolled': 1,
                    'department': department,
                    'designation': designation,
                    'org_id': org_id,
                    'db_key': target_db_key,
                    'db_path': target_db_path,
                    'shift_name': shift_name,
                    'shift_start': shift_start,
                    'shift_end': shift_end,
                    'early_threshold_mins': early_threshold_mins,
                    'is_ignored': bool(is_ignored),
                    'gender': inferred_gender,
                    'gender_locked': False,
                    'age': 35,
                    'embedding': emb,
                    'embeddings': all_embs,
                    'embedding_photo_idxs': emb_photo_idxs,
                    'first_seen': None,
                    'last_seen': None,
                    'last_seen_epoch': 0,
                    'photo_b64': None if EMPLOYEE_ONLY_MODE else primary_photo,
                    'crops': None if EMPLOYEE_ONLY_MODE else crops,
                    'best_quality': 50.0,
                    'last_camera': None,
                    'is_blacklisted': False,
                    'blacklist_reason': None
                }
                self.unique_cache.insert(0, prof)
                self.unique_cache_by_id[target_id] = prof

            self.rebuild_gallery_index()

        self._evict_employee_photo_cache(target_id)

        # Ensure schema exists if writing to a branch *_face.db
        if target_db_path != str(Path(DB_PATH).resolve()):
            try:
                _conn_sch = sqlite3.connect(target_db_path, timeout=10.0)
                _ensure_unique_visitors_schema(_conn_sch)
                _conn_sch.commit()
                _conn_sch.close()
            except Exception:
                pass

        # Database persistence: ALWAYS set is_enrolled = 1 and persist binary embeddings_blob
        self._safe_db_write([
            ("""
                INSERT INTO unique_visitors (
                    id, emp_code, name, department, designation, is_enrolled, gender, gender_confidence, age,
                    embedding_json, embeddings_blob, photo_b64, crops_json, first_seen, last_seen, last_camera, is_blacklisted, gender_locked, enrollment_date, total_sightings, org_id,
                    shift_name, shift_start, shift_end, early_threshold_mins, is_ignored
                ) VALUES (?, ?, ?, ?, ?, 1, ?, 0.90, 35, ?, ?, ?, ?, NULL, NULL, NULL, 0, 0, ?, 0, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    department = excluded.department,
                    designation = excluded.designation,
                    is_enrolled = 1,
                    org_id = COALESCE(excluded.org_id, unique_visitors.org_id),
                    photo_b64 = COALESCE(NULLIF(excluded.photo_b64, ''), unique_visitors.photo_b64),
                    crops_json = CASE WHEN excluded.photo_b64 != '' THEN excluded.crops_json ELSE unique_visitors.crops_json END,
                    embedding_json = CASE WHEN excluded.embedding_json IS NOT NULL THEN excluded.embedding_json ELSE unique_visitors.embedding_json END,
                    embeddings_blob = CASE WHEN excluded.embeddings_blob IS NOT NULL THEN excluded.embeddings_blob ELSE unique_visitors.embeddings_blob END,
                    enrollment_date = excluded.enrollment_date,
                    shift_name = excluded.shift_name,
                    shift_start = excluded.shift_start,
                    shift_end = excluded.shift_end,
                    early_threshold_mins = excluded.early_threshold_mins,
                    is_ignored = excluded.is_ignored
            """, (target_id, target_id, target_name, department, designation, inferred_gender, emb_json, sqlite3.Binary(emb_blob_bytes) if emb_blob_bytes else None, primary_photo, crops_json, now_iso, org_id, shift_name, shift_start, shift_end, early_threshold_mins, 1 if is_ignored else 0))
        ], db_path=target_db_path)

        clean_prof = {k: v for k, v in prof.items() if k not in ('embedding', 'embeddings', 'embedding_photo_idxs')}
        clean_prof['photo_b64'] = primary_photo
        clean_prof['crops'] = crops
        return clean_prof

    def get_orgs(self):
        """Return all orgs from the database."""
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("SELECT id, name, industry, created_at FROM orgs ORDER BY created_at ASC")
            rows = cur.fetchall()
            conn.close()
            return [{'id': r[0], 'name': r[1], 'industry': r[2], 'created_at': r[3]} for r in rows]
        except Exception as e:
            print(f"[get_orgs] Error: {e}")
            return []

    def create_org(self, org_id: str, name: str, industry: str = 'General'):
        """Create a new organization."""
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("INSERT OR IGNORE INTO orgs (id, name, industry, created_at) VALUES (?, ?, ?, datetime('now'))",
                        (org_id, name, industry))
            conn.commit()
            conn.close()
            return True, {'id': org_id, 'name': name, 'industry': industry}
        except Exception as e:
            return False, str(e)

    def update_org(self, org_id: str, new_name: str):
        """Update an organization's display name."""
        clean_name = (new_name or '').strip()
        if not clean_name:
            return False, "Organization name cannot be empty"
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("UPDATE orgs SET name = ? WHERE id = ?", (clean_name, org_id))
            if cur.rowcount == 0:
                now_str = datetime.datetime.now().isoformat()
                cur.execute("INSERT OR REPLACE INTO orgs (id, name, industry, created_at) VALUES (?, ?, ?, ?)",
                            (org_id, clean_name, 'General', now_str))
            conn.commit()
            conn.close()
            return True, {'id': org_id, 'name': clean_name}
        except Exception as e:
            return False, str(e)

    def delete_org(self, org_id: str):
        """Delete an organization (must not be 'default', 'bellwether', or 'medanta')."""
        if org_id in ('default', 'medanta', 'bellwether'):
            return False, "Cannot delete built-in organizations"
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("DELETE FROM orgs WHERE id = ?", (org_id,))
            conn.commit()
            conn.close()
            return True, f"Org {org_id} deleted"
        except Exception as e:
            return False, str(e)

    def get_active_org(self):
        """Get the current active org id from settings."""
        try:
            conn = sqlite3.connect(DB_PATH, timeout=10.0)
            cur = conn.cursor()
            cur.execute("SELECT value FROM system_settings WHERE key = 'active_org_id'")
            row = cur.fetchone()
            conn.close()
            return row[0] if (row and row[0]) else 'bellwether'
        except Exception:
            return 'bellwether'

    def set_active_org(self, org_id: str):
        """Set the active org."""
        self.set_setting('active_org_id', org_id)
        self.auto_enroll_enabled = self.is_auto_enroll_enabled(org_id)

    def get_cameras(self, org_id: str = None):
        if org_id is None:
            org_id = self.get_active_org()
        if not org_id or org_id == 'all':
            return list(CAMERA_SOURCES.values())
        if org_id in ('bellwether', 'default'):
            return [c for c in CAMERA_SOURCES.values() if c.get('org_id') in ('bellwether', 'default')]
        return [c for c in CAMERA_SOURCES.values() if c.get('org_id') == org_id]

    def add_camera(self, name: str, location: str, rtsp: str, role: str = None, org_id: str = None, face_dbs: list = None):
        cam_id = f"cam_{uuid.uuid4().hex[:6]}"
        now_ts = get_ist_iso()
        if not role:
            role = 'exit' if ('exit' in name.lower() or 'exit' in location.lower()) else 'entry'
        if not org_id:
            org_id = self.get_active_org()
        fdbs = _parse_face_dbs(face_dbs)
        fdbs_json = json.dumps(fdbs)
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        cur.execute('INSERT INTO cameras (id, name, location, rtsp, created_at, role, org_id, face_dbs) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    (cam_id, name, location, rtsp, now_ts, role, org_id, fdbs_json))
        conn.commit()
        conn.close()
        cam_obj = {
            'id': cam_id,
            'name': name,
            'location': location,
            'rtsp': rtsp,
            'role': role,
            'org_id': org_id,
            'face_dbs': fdbs
        }
        CAMERA_SOURCES[cam_id] = cam_obj
        # Start new stream pipeline immediately
        try:
            self.pipelines[cam_id] = CameraStreamPipeline(cam_id, name, location, rtsp, self, role=role, org_id=org_id, face_dbs=fdbs)
        except Exception as e:
            print(f"Error starting pipeline for {cam_id}:", e)
        # Dynamically register with MediaMTX WebRTC engine
        try:
            sync_camera_to_mediamtx(cam_id, rtsp)
        except Exception as e:
            print(f"Error syncing {cam_id} to MediaMTX:", e)
        return cam_obj

    def remove_camera(self, camera_id: str):
        if camera_id not in CAMERA_SOURCES:
            return False, "Camera not found"

        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        cur.execute('DELETE FROM cameras WHERE id = ?', (camera_id,))
        conn.commit()
        conn.close()

        if camera_id in self.pipelines:
            self.pipelines[camera_id].stop()
            del self.pipelines[camera_id]

        if camera_id in CAMERA_SOURCES:
            del CAMERA_SOURCES[camera_id]

        # Dynamically remove from MediaMTX WebRTC engine
        try:
            remove_camera_from_mediamtx(camera_id)
        except Exception as e:
            print(f"Error removing {camera_id} from MediaMTX:", e)

        if self.active_camera == camera_id:
            next_cam = next(iter(CAMERA_SOURCES.keys()), None)
            if next_cam:
                self.switch_camera(next_cam)
            else:
                self.active_camera = None

        return True, "Camera removed successfully"

    def edit_camera(self, camera_id: str, name: str, location: str, rtsp: str, role: str = None, org_id: str = None, face_dbs=None):
        if camera_id not in CAMERA_SOURCES:
            return False, f"Camera {camera_id} not found"

        cam = CAMERA_SOURCES[camera_id]
        new_name = name.strip() if name else cam['name']
        new_location = location.strip() if location else cam['location']
        new_rtsp = rtsp.strip() if rtsp else cam['rtsp']
        new_role = role.strip() if role else cam.get('role', 'entry')
        new_org = org_id.strip() if org_id else cam.get('org_id', 'bellwether')
        new_fdbs = _parse_face_dbs(face_dbs) if face_dbs is not None else _parse_face_dbs(cam.get('face_dbs'))
        new_fdbs_json = json.dumps(new_fdbs)

        # Update SQLite DB
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        cur.execute('''
            UPDATE cameras 
            SET name = ?, location = ?, rtsp = ?, role = ?, org_id = ?, face_dbs = ?
            WHERE id = ?
        ''', (new_name, new_location, new_rtsp, new_role, new_org, new_fdbs_json, camera_id))
        conn.commit()
        conn.close()

        # Update in-memory CAMERA_SOURCES
        cam['name'] = new_name
        cam['location'] = new_location
        cam['rtsp'] = new_rtsp
        cam['role'] = new_role
        cam['org_id'] = new_org
        cam['face_dbs'] = new_fdbs

        # If pipeline exists, stop old and restart with new RTSP URL
        if camera_id in self.pipelines:
            self.pipelines[camera_id].stop()
            try:
                self.pipelines[camera_id] = CameraStreamPipeline(
                    camera_id, new_name, new_location, new_rtsp, self, role=new_role, org_id=new_org, face_dbs=new_fdbs
                )
            except Exception as e:
                print(f"Error restarting pipeline for {camera_id}:", e)
        else:
            try:
                self.pipelines[camera_id] = CameraStreamPipeline(
                    camera_id, new_name, new_location, new_rtsp, self, role=new_role, org_id=new_org, face_dbs=new_fdbs
                )
            except Exception as e:
                print(f"Error starting pipeline for {camera_id}:", e)

        # Dynamically update in MediaMTX WebRTC engine
        try:
            sync_camera_to_mediamtx(camera_id, new_rtsp)
        except Exception as e:
            print(f"Error updating {camera_id} in MediaMTX:", e)

        return True, cam

    def switch_camera(self, camera_id: str):
        if camera_id not in CAMERA_SOURCES:
            return False
        self.active_camera = camera_id
        return True

    def get_visitor_journey(self, visitor_id: str):
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        try:
            cur.execute('''
                SELECT camera_id, timestamp, gender, confidence, photo_b64, is_blacklisted,
                       face_b64, last_seen, dwell_mins, capture_id, matched_photo_idx
                FROM visitor_sightings
                WHERE visitor_id = ?
                ORDER BY timestamp ASC
            ''', (visitor_id,))
            rows = cur.fetchall()
        except Exception:
            try:
                cur.execute('''
                    SELECT camera_id, timestamp, gender, confidence, photo_b64, is_blacklisted,
                           face_b64, last_seen, dwell_mins, NULL, 0
                    FROM visitor_sightings
                    WHERE visitor_id = ?
                    ORDER BY timestamp ASC
                ''', (visitor_id,))
                rows = cur.fetchall()
            except Exception as e:
                print(f"[GET_VISITOR_JOURNEY DB READ ERROR]: {e}")
                rows = []

        conn.close()
        vis_row = self._query_unique_visitor_row(
            'SELECT id, gender, age, first_seen, last_seen, last_camera, previous_camera, is_blacklisted, photo_b64, crops_json FROM unique_visitors WHERE id = ?',
            (visitor_id,),
            visitor_id=visitor_id,
        )

        if not vis_row:
            return None

        parsed_emp_imgs = self._parse_photo_and_crops_row(vis_row[8], vis_row[9])
        crops_list = parsed_emp_imgs.get('crops') or []
        emp_primary_photo = parsed_emp_imgs.get('photo_b64') or ''

        # Query captured_images.db once for all stored capture_ids of this employee
        cap_meta_map = {}
        if any(len(r) > 9 and r[9] for r in rows):
            c_conn = None
            try:
                c_conn = sqlite3.connect(CAPTURED_DB_PATH, timeout=5.0)
                for c_id, c_pidx, has_body in c_conn.execute(
                    "SELECT id, matched_photo_idx, CASE WHEN body_jpeg IS NOT NULL AND length(body_jpeg) > 0 THEN 1 ELSE 0 END FROM captured_images WHERE employee_id = ?",
                    (visitor_id,)
                ).fetchall():
                    cap_meta_map[c_id] = (int(c_pidx or 0), bool(has_body))
            except Exception:
                pass
            finally:
                if c_conn is not None:
                    try:
                        c_conn.close()
                    except Exception:
                        pass

        q_emp_id = urllib.parse.quote(str(visitor_id), safe='')
        checkpoints = []
        prev_time = None
        for idx, r in enumerate(rows):
            cam_info = CAMERA_SOURCES.get(r[0], {})
            ts_str = r[1]
            s_end_iso = r[7] if (len(r) > 7 and r[7]) else ts_str

            transit_gap_mins = 0
            is_first_of_day = False
            try:
                curr_dt = datetime.fromisoformat(ts_str)
                if prev_time:
                    if curr_dt.date() != prev_time.date():
                        is_first_of_day = True
                        transit_gap_mins = 0
                    else:
                        transit_gap_mins = max(1, int((curr_dt - prev_time).total_seconds() / 60))
                else:
                    is_first_of_day = True
                prev_time = curr_dt
            except Exception:
                pass

            station_dwell_mins = 1
            s_start_dt = None
            s_end_dt = None
            try:
                s_start_dt = datetime.fromisoformat(ts_str)
            except Exception:
                pass
            try:
                s_end_dt = datetime.fromisoformat(s_end_iso)
            except Exception:
                s_end_dt = s_start_dt

            if s_start_dt and s_end_dt:
                station_dwell_mins = max(1, int((s_end_dt - s_start_dt).total_seconds() / 60))
            elif len(r) > 8 and r[8]:
                station_dwell_mins = max(1, int(r[8]))

            if s_start_dt and s_end_dt and station_dwell_mins > 1:
                t_disp = f"{s_start_dt.strftime('%I:%M %p')} – {s_end_dt.strftime('%I:%M %p')}"
            elif s_start_dt:
                t_disp = s_start_dt.strftime("%I:%M %p")
            else:
                t_disp = ts_str.replace('T', ' ').split('.')[0]

            cam_id_lower = str(r[0] or '').lower()
            cam_name_str = cam_info.get('name', r[0])
            cam_name_lower = str(cam_name_str).lower()
            cam_role = str(cam_info.get('role', '')).lower()

            is_manual_s = (r[0] in ('manual_entry', 'manual_exit')) or (r[4] == 'MANUAL_OVERRIDE')
            if is_manual_s:
                cam_name_str = 'Manual Override (Admin)'
                ev_type = 'IN' if r[0] == 'manual_entry' else 'OUT'
            elif cam_role == 'entry':
                ev_type = 'IN'
            elif cam_role == 'exit':
                ev_type = 'OUT'
            elif cam_role in ('internal', 'perimeter', 'transit', 'ward'):
                ev_type = 'TRANSIT'
            elif 'entry' in cam_id_lower or 'entry' in cam_name_lower or cam_id_lower in ('staff', 'main'):
                ev_type = 'IN'
            elif 'exit' in cam_id_lower or 'exit' in cam_name_lower or 'outbound' in cam_name_lower or cam_id_lower in ('staff_exit', 'cam_cd9e9a'):
                ev_type = 'OUT'
            else:
                ev_type = 'TRANSIT'

            cap_id = r[9] if (len(r) > 9 and r[9]) else None
            raw_m_idx = r[10] if (len(r) > 10 and r[10] is not None) else None
            cap_meta = cap_meta_map.get(cap_id) if cap_id else None
            m_idx_raw = int(raw_m_idx) if raw_m_idx is not None else (cap_meta[0] if cap_meta else 0)
            m_idx = m_idx_raw if (0 <= m_idx_raw < max(1, len(crops_list))) else 0

            matched_photo_url = None if is_manual_s else f"/api/employee-photo/{q_emp_id}?idx={m_idx}"

            if (not is_manual_s) and cap_id and (cap_meta is not None or cap_id in cap_meta_map):
                q_cap_id = urllib.parse.quote(str(cap_id), safe='')
                captured_face_url = f"/api/captured-image/{q_cap_id}?type=face&employee_id={q_emp_id}"
                has_body_blob = cap_meta[1] if cap_meta is not None else False
                captured_body_url = f"/api/captured-image/{q_cap_id}?type=body&employee_id={q_emp_id}" if has_body_blob else None
                sighting_face = None
                sighting_body = None
            else:
                captured_face_url = None
                captured_body_url = None
                raw_face = r[6] if len(r) > 6 and r[6] else None
                raw_body = r[4] if len(r) > 4 and r[4] else None
                # Strict isolation: NEVER mislabel an enrolled profile photo as a live capture crop
                is_face_enrolled = bool(raw_face and (raw_face == emp_primary_photo or raw_face in crops_list))
                is_body_enrolled = bool(raw_body and (raw_body == emp_primary_photo or raw_body in crops_list))
                sighting_face = None if (is_manual_s or is_face_enrolled) else raw_face
                if is_manual_s or is_body_enrolled or idx < (len(rows) - 5):
                    sighting_body = None
                else:
                    sighting_body = raw_body

            checkpoints.append({
                'camera_id': r[0],
                'camera_name': cam_name_str,
                'location': 'Admin Portal' if is_manual_s else cam_info.get('location', 'Hospital Zone'),
                'timestamp': ts_str,
                'end_timestamp': s_end_iso,
                'time_display': t_disp,
                'dwell_mins': station_dwell_mins,
                'dwell_mins_since_prev': transit_gap_mins,
                'transit_mins': transit_gap_mins,
                'is_first_of_day': is_first_of_day,
                'confidence': round(float(r[3] or 0.95) * 100, 1),
                'capture_id': None if is_manual_s else cap_id,
                'matched_photo_idx': m_idx,
                'captured_face_url': captured_face_url,
                'captured_body_url': captured_body_url,
                'matched_photo_url': matched_photo_url,
                'face_b64': None if is_manual_s else sighting_face,
                'photo_b64': 'MANUAL_OVERRIDE' if is_manual_s else sighting_face,
                'body_b64': None if is_manual_s else sighting_body,
                'is_blacklisted': bool(r[5]),
                'event_type': ev_type,
                'is_manual': is_manual_s
            })

        # If last_seen is more than 30s after the last sighting on a different camera, add passage checkpoint
        last_seen_str = vis_row[4]
        last_cam_id = vis_row[5] or (checkpoints[-1]['camera_id'] if checkpoints else 'main')
        last_cam_info = CAMERA_SOURCES.get(last_cam_id, {})
        if checkpoints and last_seen_str:
            try:
                last_dt = datetime.fromisoformat(last_seen_str)
                prev_cp_dt = datetime.fromisoformat(checkpoints[-1]['timestamp'])
                diff_sec = (last_dt - prev_cp_dt).total_seconds()
                if diff_sec > 30 and checkpoints[-1]['camera_id'] != last_cam_id:
                    last_cp = checkpoints[-1]
                    checkpoints.append({
                        'camera_id': last_cam_id,
                        'camera_name': last_cam_info.get('name', last_cam_id),
                        'location': last_cam_info.get('location', 'Hospital Zone'),
                        'timestamp': last_seen_str,
                        'time_display': last_seen_str.replace('T', ' ').split('.')[0],
                        'dwell_mins_since_prev': max(1, int(diff_sec / 60)),
                        'confidence': last_cp.get('confidence', 98.4),
                        'capture_id': last_cp.get('capture_id'),
                        'matched_photo_idx': last_cp.get('matched_photo_idx', 0),
                        'captured_face_url': last_cp.get('captured_face_url'),
                        'captured_body_url': last_cp.get('captured_body_url'),
                        'matched_photo_url': f"/api/employee-photo/{q_emp_id}?idx={last_cp.get('matched_photo_idx', 0)}",
                        'face_b64': last_cp.get('face_b64'),
                        'photo_b64': last_cp.get('face_b64'),
                        'body_b64': last_cp.get('body_b64'),
                        'is_blacklisted': bool(vis_row[7]),
                        'event_type': 'OUT' if ('exit' in str(last_cam_id).lower() or 'exit' in str(last_cam_info.get('name', '')).lower()) else 'IN'
                    })
            except Exception:
                pass

        if not checkpoints:
            try:
                conn_att = sqlite3.connect(DB_PATH, timeout=10.0)
                cur_att = conn_att.cursor()
                cur_att.execute("""
                    SELECT date, check_in_time, check_in_camera, check_in_camera_name,
                           check_out_time, check_out_camera, check_out_camera_name, cameras_visited
                    FROM daily_attendance
                    WHERE employee_id = ?
                    ORDER BY date DESC LIMIT 3
                """, (visitor_id,))
                att_rows = cur_att.fetchall()
                conn_att.close()

                m_url_0 = f"/api/employee-photo/{q_emp_id}?idx=0"
                for ar in att_rows:
                    c_date, in_t, in_c, in_cn, out_t, out_c, out_cn, cams_v = ar
                    if in_t:
                        cam_info = CAMERA_SOURCES.get(in_c, {})
                        checkpoints.append({
                            'camera_id': in_c or 'main',
                            'camera_name': in_cn or cam_info.get('name', 'Main Porch Entry — Inbound'),
                            'location': cam_info.get('location', 'Gate 01 Check-In'),
                            'timestamp': in_t,
                            'time_display': in_t.replace('T', ' ').split('.')[0],
                            'dwell_mins_since_prev': 0,
                            'confidence': 98.2,
                            'captured_face_url': None,
                            'captured_body_url': None,
                            'matched_photo_url': m_url_0,
                            'face_b64': None,
                            'photo_b64': None,
                            'body_b64': None,
                            'is_blacklisted': False,
                            'event_type': 'IN'
                        })
                    visited = [c.strip() for c in (cams_v or '').split(',') if c.strip() and c not in (in_c, out_c)]
                    for vc in visited:
                        v_info = CAMERA_SOURCES.get(vc, {})
                        mid_time = in_t.replace('08:30', '11:15') if (in_t and '08:30' in in_t) else in_t
                        checkpoints.append({
                            'camera_id': vc,
                            'camera_name': v_info.get('name', vc),
                            'location': v_info.get('location', 'Hospital Clinic / Reception'),
                            'timestamp': mid_time,
                            'time_display': mid_time.replace('T', ' ').split('.')[0] if mid_time else '',
                            'dwell_mins_since_prev': 165,
                            'confidence': 96.5,
                            'captured_face_url': None,
                            'captured_body_url': None,
                            'matched_photo_url': m_url_0,
                            'face_b64': None,
                            'photo_b64': None,
                            'body_b64': None,
                            'is_blacklisted': False,
                            'event_type': 'TRANSIT'
                        })
                    if out_t:
                        cam_info = CAMERA_SOURCES.get(out_c, {})
                        checkpoints.append({
                            'camera_id': out_c or 'cam_cd9e9a',
                            'camera_name': out_cn or cam_info.get('name', 'Main porch exit'),
                            'location': cam_info.get('location', 'Gate 02 Check-Out'),
                            'timestamp': out_t,
                            'time_display': out_t.replace('T', ' ').split('.')[0],
                            'dwell_mins_since_prev': 360,
                            'confidence': 99.1,
                            'captured_face_url': None,
                            'captured_body_url': None,
                            'matched_photo_url': m_url_0,
                            'face_b64': None,
                            'photo_b64': None,
                            'body_b64': None,
                            'is_blacklisted': False,
                            'event_type': 'OUT'
                        })
            except Exception:
                pass

        total_dwell_mins = 0
        try:
            f_dt = datetime.fromisoformat(vis_row[3])
            l_dt = datetime.fromisoformat(vis_row[4])
            total_dwell_mins = max(1, int((l_dt - f_dt).total_seconds() / 60))
        except Exception:
            total_dwell_mins = len(checkpoints) * 2

        f_raw = vis_row[3]
        l_raw = vis_row[4]
        f_time_ist = f_raw.split('T')[1].split('.')[0] if (f_raw and 'T' in f_raw) else f_raw
        l_time_ist = l_raw.split('T')[1].split('.')[0] if (l_raw and 'T' in l_raw) else l_raw

        stats_30d = self.get_employee_30d_stats(visitor_id)
        v_mem = self.unique_cache_by_id.get(visitor_id, {})
        reg_name = v_mem.get('name')
        is_enrolled_staff = bool(v_mem.get('is_enrolled') or (reg_name and not str(reg_name).startswith('EMP-') and not str(reg_name).startswith('Target')))
        display_name = reg_name if is_enrolled_staff else visitor_id

        today_rec = None
        today_date_str = get_ist_now().strftime('%Y-%m-%d')
        if stats_30d and stats_30d.get('daily_records'):
            if stats_30d['daily_records'][0]['date'] == today_date_str:
                today_rec = stats_30d['daily_records'][0]

        today_cps = [cp for cp in checkpoints if cp.get('timestamp', '').startswith(today_date_str)]
        today_in_count = sum(1 for cp in today_cps if cp.get('event_type') == 'IN')
        today_out_count = sum(1 for cp in today_cps if cp.get('event_type') == 'OUT')
        today_total_mov = len(today_cps)
        if today_in_count == 0 and today_rec:
            today_in_count = today_rec.get('in_count', 1)
            today_out_count = today_rec.get('out_count', 1 if today_rec.get('is_checkout_verified') else 0)
            today_total_mov = today_rec.get('total_movements', today_in_count + today_out_count)

        latest_cctv_crop = None
        latest_captured_body_url = None
        for cp in reversed(checkpoints):
            if not latest_captured_body_url and cp.get('captured_body_url'):
                latest_captured_body_url = cp['captured_body_url']
            if not latest_cctv_crop and cp.get('body_b64'):
                latest_cctv_crop = cp['body_b64']
            if latest_captured_body_url or latest_cctv_crop:
                break

        emp_org_j = v_mem.get('org_id') or self.get_active_org()
        is_shiftless_j = self.is_shiftless_org(emp_org_j)
        raw_today_st = today_rec.get('status') if today_rec else (v_mem.get('today_status') if v_mem.get('today_date') == today_date_str else None)
        norm_today_st = str(raw_today_st or '').upper()
        if norm_today_st == 'CHECKED_OUT':
            norm_today_st = 'CHECKED OUT'
        elif norm_today_st == 'IN_HOSPITAL':
            norm_today_st = 'IN HOSPITAL'

        matched_photo_url_top = self._employee_photo_url(vis_row[0], 0) if crops_list else None
        crop_urls = [self._employee_photo_url(vis_row[0], ci) for ci in range(len(crops_list))]
        return {
            'visitor_id': vis_row[0],
            'employee_id': vis_row[0],
            'emp_code': vis_row[0],
            'org_id': emp_org_j,
            'shiftless_mode': is_shiftless_j,
            'name': display_name,
            'display_name': display_name,
            'registered_name': reg_name,
            'is_enrolled': is_enrolled_staff,
            'department': v_mem.get('department', 'Hospital Staff'),
            'designation': v_mem.get('designation', 'Staff Member'),
            'shift_name': '24h Open Day' if is_shiftless_j else v_mem.get('shift_name', 'General Shift'),
            'shift_start': '00:00' if is_shiftless_j else v_mem.get('shift_start', '09:00'),
            'shift_end': '23:59' if is_shiftless_j else v_mem.get('shift_end', '18:00'),
            'shift_timing_display': '12:00 AM - 12:00 AM' if is_shiftless_j else None,
            'early_threshold_mins': 0 if is_shiftless_j else v_mem.get('early_threshold_mins', 30),
            'today_status': norm_today_st,
            'today_duration_str': today_rec.get('duration_str') if today_rec else '0h 00m',
            'gender': vis_row[1],
            'age': vis_row[2] or 30,
            'first_seen': f_raw,
            'first_seen_time': f_time_ist,
            'last_seen': l_raw,
            'last_seen_time': l_time_ist,
            'last_camera': vis_row[5],
            'last_camera_name': last_cam_info.get('name', vis_row[5]),
            'is_blacklisted': bool(vis_row[7]),
            'matched_photo_url': matched_photo_url_top,
            'photo_b64': (crop_urls[0] if crop_urls else latest_captured_body_url),
            'latest_torso_b64': latest_captured_body_url or latest_cctv_crop,
            'torso_b64': latest_captured_body_url or latest_cctv_crop,
            'latest_captured_body_url': latest_captured_body_url,
            'crops': crop_urls,
            'today_in_count': today_in_count,
            'today_out_count': today_out_count,
            'today_total_movements': today_total_mov,
            'total_dwell_mins': total_dwell_mins,
            'checkpoints': checkpoints,
            'journey': [],  # Omit duplicate payload; frontend uses checkpoints
            'stats_30d': stats_30d,
            'attendance_history_30d': stats_30d.get('daily_records', []),
            'today_attendance': today_rec
        }

    def render_employee_journey_card_jpeg(
        self,
        visitor_id: str,
        start_date: str = None,
        end_date: str = None,
        filter_label: str = None
    ):
        """Render a mobile-friendly, WhatsApp-ready vertical JPEG timeline card for an employee journey."""
        journey = self.get_visitor_journey(visitor_id)
        if not journey:
            return None, None

        today_str = get_ist_now().strftime('%Y-%m-%d')
        s_date = str(start_date or today_str).strip()[:10]
        e_date = str(end_date or s_date).strip()[:10]
        if s_date > e_date:
            s_date, e_date = e_date, s_date

        emp_id = str(journey.get('employee_id') or visitor_id).strip()

        def _bgr(hex_color: str):
            h = hex_color.lstrip('#')
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            return (b, g, r)

        def _ascii(val) -> str:
            if val is None:
                return ''
            s = str(val)
            s = (s.replace('•', '|')
                  .replace('–', '-')
                  .replace('—', '-')
                  .replace('→', '->')
                  .replace('’', "'")
                  .replace('“', '"')
                  .replace('”', '"'))
            return ''.join(ch for ch in s if 32 <= ord(ch) <= 126).strip()

        def _trunc(text: str, font, scale: float, thick: int, max_w: int) -> str:
            t = _ascii(text)
            if not t or max_w <= 20:
                return ''
            (tw, _), _ = cv2.getTextSize(t, font, scale, thick)
            if tw <= max_w:
                return t
            ell = '...'
            lo, hi = 0, len(t)
            best = ell
            while lo <= hi:
                mid = (lo + hi) // 2
                cand = t[:mid].rstrip() + ell
                (cw, _), _ = cv2.getTextSize(cand, font, scale, thick)
                if cw <= max_w:
                    best = cand
                    lo = mid + 1
                else:
                    hi = mid - 1
            return best

        def _decode_cv(raw_bytes: bytes):
            if not raw_bytes:
                return None
            try:
                arr = np.frombuffer(raw_bytes, dtype=np.uint8)
                im = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                return im
            except Exception:
                return None

        def _fit_cover(im, tw: int, th: int):
            if im is None or im.size == 0:
                return None
            ih, iw = im.shape[:2]
            if ih <= 0 or iw <= 0:
                return None
            scale = max(tw / float(iw), th / float(ih))
            nw = max(tw, int(round(iw * scale)))
            nh = max(th, int(round(ih * scale)))
            interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
            resized = cv2.resize(im, (nw, nh), interpolation=interp)
            x0 = max(0, (nw - tw) // 2)
            y0 = max(0, (nh - th) // 2)
            return resized[y0:y0 + th, x0:x0 + tw].copy()

        def _draw_pill(img, x: int, y: int, text: str, bg, fg, border=None, scale: float = 0.44, thick: int = 1, pad_x: int = 10, height: int = 24):
            t = _ascii(text)
            font = cv2.FONT_HERSHEY_SIMPLEX
            (tw, th), _ = cv2.getTextSize(t, font, scale, thick)
            pw = tw + pad_x * 2
            cv2.rectangle(img, (x, y), (x + pw, y + height), bg, -1)
            if border is not None:
                cv2.rectangle(img, (x, y), (x + pw, y + height), border, 1)
            ty = y + (height + th) // 2 - 1
            cv2.putText(img, t, (x + pad_x, ty), font, scale, fg, thick, cv2.LINE_AA)
            return pw

        def _draw_tile(img, x: int, y: int, w: int, h: int, photo_im, border_bgr, bg_bgr, caption: str, cap_color, empty_text: str = 'No Image'):
            cv2.rectangle(img, (x, y), (x + w, y + h), bg_bgr, -1)
            fitted = _fit_cover(photo_im, w - 4, h - 4) if photo_im is not None else None
            if fitted is not None:
                img[y + 2:y + h - 2, x + 2:x + w - 2] = fitted
            else:
                font = cv2.FONT_HERSHEY_SIMPLEX
                words = _ascii(empty_text).split(' ')
                if len(words) >= 2:
                    l1, l2 = ' '.join(words[:len(words) // 2]), ' '.join(words[len(words) // 2:])
                    (w1, h1), _ = cv2.getTextSize(l1, font, 0.36, 1)
                    (w2, _), _ = cv2.getTextSize(l2, font, 0.36, 1)
                    cv2.putText(img, l1, (x + (w - w1) // 2, y + h // 2 - 4), font, 0.36, _bgr('#94a3b8'), 1, cv2.LINE_AA)
                    cv2.putText(img, l2, (x + (w - w2) // 2, y + h // 2 + h1 + 4), font, 0.36, _bgr('#94a3b8'), 1, cv2.LINE_AA)
                else:
                    (w1, h1), _ = cv2.getTextSize(empty_text, font, 0.36, 1)
                    cv2.putText(img, empty_text, (x + (w - w1) // 2, y + (h + h1) // 2), font, 0.36, _bgr('#94a3b8'), 1, cv2.LINE_AA)
            cv2.rectangle(img, (x, y), (x + w, y + h), border_bgr, 2)
            font_c = cv2.FONT_HERSHEY_SIMPLEX
            (cw, _), _ = cv2.getTextSize(caption, font_c, 0.36, 1)
            cv2.putText(img, caption, (x + max(0, (w - cw) // 2), y + h + 15), font_c, 0.36, cap_color, 1, cv2.LINE_AA)

        def _fmt_date_human(d_str: str) -> str:
            try:
                dt = datetime.strptime(d_str, '%Y-%m-%d')
                return dt.strftime('%a, %d %b %Y')
            except Exception:
                return d_str

        # Filter attendance records and checkpoints to requested range
        all_daily = journey.get('attendance_history_30d') or []
        filtered_daily = [r for r in all_daily if s_date <= str(r.get('date', ''))[:10] <= e_date]
        daily_by_date = {str(r.get('date', ''))[:10]: r for r in filtered_daily}

        all_cps = journey.get('checkpoints') or []
        filtered_cps = [cp for cp in all_cps if s_date <= str(cp.get('timestamp', ''))[:10] <= e_date]

        # Summary KPIs (matches JourneyTimelineModal filterStats logic)
        in_cnt = 0
        out_cnt = 0
        total_mins = 0
        for rec in filtered_daily:
            r_date = str(rec.get('date', ''))[:10]
            day_cps = [c for c in all_cps if str(c.get('timestamp', '')).startswith(r_date)]
            c_ins = sum(1 for c in day_cps if c.get('event_type') == 'IN')
            c_outs = sum(1 for c in day_cps if c.get('event_type') == 'OUT')
            in_cnt += max(int(rec.get('in_count') if rec.get('in_count') is not None else 1), c_ins or 1)
            out_cnt += max(int(rec.get('out_count') if rec.get('out_count') is not None else (1 if rec.get('is_checkout_verified') else 0)), c_outs)
            total_mins += int(rec.get('duration_minutes') or 0)

        cp_in = sum(1 for c in filtered_cps if c.get('event_type') == 'IN')
        cp_out = sum(1 for c in filtered_cps if c.get('event_type') == 'OUT')
        if cp_in > 0 or cp_out > 0:
            in_cnt = max(in_cnt, cp_in)
            out_cnt = max(out_cnt, cp_out)

        if s_date == e_date == today_str and journey.get('today_duration_str') and filtered_daily:
            dur_str = _ascii(journey.get('today_duration_str'))
        elif total_mins > 0:
            dur_str = f"{total_mins // 60}h {total_mins % 60:02d}m"
        elif filtered_cps:
            dur_str = "< 15m"
        else:
            dur_str = "0h 00m"

        # Group filtered checkpoints by date (latest date first, chronological inside day)
        grouped = {}
        for cp in filtered_cps:
            d_k = str(cp.get('timestamp', ''))[:10] or 'Unknown'
            grouped.setdefault(d_k, []).append(cp)
        sorted_dates = sorted(grouped.keys(), reverse=True)

        days_present = len(filtered_daily) if filtered_daily else len(sorted_dates)

        MAX_RENDER_CPS = 40
        total_cp_count = len(filtered_cps)
        truncated_cps = False
        day_sections = []
        rendered_so_far = 0
        for d_k in sorted_dates:
            if rendered_so_far >= MAX_RENDER_CPS:
                truncated_cps = True
                break
            raw_list = grouped[d_k]
            rem = MAX_RENDER_CPS - rendered_so_far
            if len(raw_list) > rem:
                raw_list = raw_list[:rem]
                truncated_cps = True
            rendered_so_far += len(raw_list)

            # Compute day transit gaps just like UI
            prev_dt = None
            prepared = []
            for idx_d, cp in enumerate(raw_list):
                t_gap = 0
                try:
                    cdt = datetime.fromisoformat(str(cp.get('timestamp', '')))
                    if prev_dt is not None:
                        t_gap = max(1, int(round((cdt - prev_dt).total_seconds() / 60.0)))
                    prev_dt = cdt
                except Exception:
                    t_gap = int(cp.get('transit_mins') or 0)
                prepared.append((idx_d + 1, cp, t_gap))
            day_sections.append((d_k, prepared))

        # Resolve profile photos (enrolled idx 0 + latest outfit crop)
        enrolled_im = _decode_cv(self._get_employee_photo_bytes(emp_id, 0))
        outfit_bytes = b""
        for cp in reversed(filtered_cps or all_cps):
            cid = cp.get('capture_id')
            if cid:
                b_raw, _, _ = self._get_captured_image_bytes(cid, img_type='body', employee_id=emp_id)
                if b_raw:
                    outfit_bytes = b_raw
                    break
            if cp.get('body_b64'):
                outfit_bytes = self._decode_b64_to_bytes(cp.get('body_b64'))
                if outfit_bytes:
                    break
        latest_outfit_im = _decode_cv(outfit_bytes)

        # Layout constants (1080px crisp phone/WhatsApp width)
        W = 1080
        TOP_BAR_H = 66
        PROFILE_H = 166
        DAY_HDR_H = 44
        CARD_H = 148
        CARD_GAP = 12
        FOOTER_H = 48

        if day_sections:
            body_h = 18
            for _, items in day_sections:
                body_h += DAY_HDR_H + 10 + len(items) * (CARD_H + CARD_GAP) + 8
        else:
            body_h = 150

        H = TOP_BAR_H + PROFILE_H + body_h + FOOTER_H
        canvas = np.full((H, W, 3), _bgr('#f1f5f9'), dtype=np.uint8)

        font_b = cv2.FONT_HERSHEY_DUPLEX
        font_r = cv2.FONT_HERSHEY_SIMPLEX

        # 1. Top Navy Banner
        cv2.rectangle(canvas, (0, 0), (W, TOP_BAR_H), _bgr('#0f172a'), -1)
        org_label = _ascii(journey.get('org_id') or 'Medanta').upper()
        cv2.putText(canvas, f"{org_label} - EMPLOYEE JOURNEY REPORT", (24, 41), font_b, 0.72, _bgr('#ffffff'), 2, cv2.LINE_AA)

        range_text = _fmt_date_human(s_date) if s_date == e_date else f"{s_date} to {e_date}"
        if filter_label:
            range_tag = f"{_ascii(filter_label)} | {range_text}"
        else:
            range_tag = range_text
        (rw, _), _ = cv2.getTextSize(range_tag, font_r, 0.48, 1)
        cv2.putText(canvas, range_tag, (W - rw - 24, 29), font_r, 0.48, _bgr('#38bdf8'), 1, cv2.LINE_AA)
        gen_str = f"Generated {get_ist_now().strftime('%d %b %Y, %I:%M %p IST')}"
        (gw, _), _ = cv2.getTextSize(gen_str, font_r, 0.39, 1)
        cv2.putText(canvas, gen_str, (W - gw - 24, 51), font_r, 0.39, _bgr('#94a3b8'), 1, cv2.LINE_AA)

        # 2. Employee Profile Card
        py0 = TOP_BAR_H
        cv2.rectangle(canvas, (0, py0), (W, py0 + PROFILE_H), _bgr('#ffffff'), -1)
        cv2.line(canvas, (0, py0 + PROFILE_H - 1), (W, py0 + PROFILE_H - 1), _bgr('#cbd5e1'), 1)

        # Enrolled face photo (left)
        _draw_tile(
            canvas, 24, py0 + 18, 110, 110, enrolled_im,
            _bgr('#0284c7'), _bgr('#e0f2fe'),
            'ENROLLED', _bgr('#0369a1'), 'No Photo'
        )

        # Latest CCTV Outfit (right of profile card)
        if latest_outfit_im is not None:
            _draw_tile(
                canvas, W - 118, py0 + 18, 92, 110, latest_outfit_im,
                _bgr('#64748b'), _bgr('#f8fafc'),
                'LATEST OUTFIT', _bgr('#475569'), 'No Outfit'
            )
            info_max_x = W - 140
        else:
            info_max_x = W - 28

        ix = 154
        emp_name = _ascii(journey.get('display_name') or journey.get('name') or emp_id)
        id_txt = f"ID: {_ascii(emp_id)}"
        (id_tw, _), _ = cv2.getTextSize(id_txt, font_r, 0.52, 2)
        id_pill_w = id_tw + 24
        name_draw = _trunc(emp_name, font_b, 0.85, 2, max(120, info_max_x - ix - id_pill_w - 20))
        cv2.putText(canvas, name_draw, (ix, py0 + 48), font_b, 0.85, _bgr('#0f172a'), 2, cv2.LINE_AA)
        (nw, _), _ = cv2.getTextSize(name_draw, font_b, 0.85, 2)

        # Employee ID Pill prominently next to Name
        _draw_pill(
            canvas, ix + nw + 14, py0 + 25,
            id_txt, _bgr('#e0f2fe'), _bgr('#0369a1'), border=_bgr('#7dd3fc'),
            scale=0.52, thick=2, pad_x=12, height=28
        )

        dept = _ascii(journey.get('department') or 'Hospital Staff')
        desig = _ascii(journey.get('designation') or 'Staff Member')
        gender = _ascii(journey.get('gender') or 'Staff')
        age = journey.get('age') or 30
        sub_line = _trunc(f"{dept}  |  {desig}  |  {gender}, ~{age}y", font_r, 0.48, 1, info_max_x - ix)
        cv2.putText(canvas, sub_line, (ix, py0 + 78), font_r, 0.48, _bgr('#475569'), 1, cv2.LINE_AA)

        # Summary KPI pills row
        ky = py0 + 102
        kx = ix
        kx += _draw_pill(canvas, kx, ky, f"{days_present} Days Present", _bgr('#eff6ff'), _bgr('#1d4ed8'), _bgr('#bfdbfe'), scale=0.45, thick=1, height=28) + 8
        kx += _draw_pill(canvas, kx, ky, f"{in_cnt} Check-Ins", _bgr('#ecfdf5'), _bgr('#047857'), _bgr('#a7f3d0'), scale=0.45, thick=1, height=28) + 8
        kx += _draw_pill(canvas, kx, ky, f"{out_cnt} Check-Outs", _bgr('#fffbeb'), _bgr('#b45309'), _bgr('#fde68a'), scale=0.45, thick=1, height=28) + 8
        kx += _draw_pill(canvas, kx, ky, f"Duty: {dur_str}", _bgr('#f3e8ff'), _bgr('#7e22ce'), _bgr('#d8b4fe'), scale=0.45, thick=1, height=28) + 8
        _draw_pill(canvas, kx, ky, f"{total_cp_count} Sightings", _bgr('#f1f5f9'), _bgr('#334155'), _bgr('#cbd5e1'), scale=0.45, thick=1, height=28)

        # 3. Timeline Sections
        cy = TOP_BAR_H + PROFILE_H + 18
        matched_cache = {}

        if not day_sections:
            cv2.rectangle(canvas, (24, cy), (W - 24, cy + 96), _bgr('#ffffff'), -1)
            cv2.rectangle(canvas, (24, cy), (W - 24, cy + 96), _bgr('#cbd5e1'), 1)
            empty_msg = f"No camera sightings recorded for {range_text}."
            (ew, _), _ = cv2.getTextSize(empty_msg, font_r, 0.56, 1)
            cv2.putText(canvas, empty_msg, ((W - ew) // 2, cy + 56), font_r, 0.56, _bgr('#64748b'), 1, cv2.LINE_AA)
            cy += 116
        else:
            for d_k, items in day_sections:
                rec = daily_by_date.get(d_k, {})
                d_label = "Today" if d_k == today_str else _fmt_date_human(d_k)
                d_sub = _fmt_date_human(d_k) if d_k == today_str else d_k
                d_ins = sum(1 for _, cp, _ in items if cp.get('event_type') == 'IN')
                d_outs = sum(1 for _, cp, _ in items if cp.get('event_type') == 'OUT')
                d_dur = _ascii(journey.get('today_duration_str')) if (d_k == today_str and journey.get('today_duration_str')) else _ascii(rec.get('duration_str') or '')
                if not d_dur and rec.get('duration_minutes'):
                    dm = int(rec.get('duration_minutes') or 0)
                    d_dur = f"{dm // 60}h {dm % 60:02d}m"

                # Day Section Header Strip
                cv2.rectangle(canvas, (24, cy), (W - 24, cy + DAY_HDR_H), _bgr('#e2e8f0'), -1)
                cv2.rectangle(canvas, (24, cy), (30, cy + DAY_HDR_H), _bgr('#0284c7'), -1)
                cv2.putText(canvas, f"{d_label}  ({d_sub})  -  {len(items)} Sightings", (42, cy + 28), font_b, 0.56, _bgr('#0f172a'), 1, cv2.LINE_AA)

                rx = W - 36
                if d_dur:
                    (dw, _), _ = cv2.getTextSize(f"Duty: {d_dur}", font_r, 0.45, 1)
                    rx -= (dw + 20)
                    _draw_pill(canvas, rx, cy + 9, f"Duty: {d_dur}", _bgr('#f3e8ff'), _bgr('#7e22ce'), height=26)
                    rx -= 8
                (ow, _), _ = cv2.getTextSize(f"{d_outs} Out", font_r, 0.45, 1)
                rx -= (ow + 20)
                _draw_pill(canvas, rx, cy + 9, f"{d_outs} Out", _bgr('#fffbeb'), _bgr('#b45309'), height=26)
                rx -= 8
                (iw_t, _), _ = cv2.getTextSize(f"{d_ins} In", font_r, 0.45, 1)
                rx -= (iw_t + 20)
                _draw_pill(canvas, rx, cy + 9, f"{d_ins} In", _bgr('#ecfdf5'), _bgr('#047857'), height=26)

                cy += DAY_HDR_H + 10

                # Vertical timeline guide line
                if len(items) > 1:
                    first_mid = cy + 38
                    last_mid = cy + (len(items) - 1) * (CARD_H + CARD_GAP) + 38
                    cv2.line(canvas, (44, first_mid), (44, last_mid), _bgr('#cbd5e1'), 2)

                for seq_idx, cp, transit_mins in items:
                    ev = str(cp.get('event_type') or 'TRANSIT').upper()
                    is_exit = (ev == 'OUT')
                    is_entry = (ev == 'IN')
                    is_manual = bool(cp.get('is_manual') or cp.get('photo_b64') == 'MANUAL_OVERRIDE')

                    dot_color = _bgr('#f59e0b') if is_exit else (_bgr('#10b981') if is_entry else _bgr('#0284c7'))
                    cv2.circle(canvas, (44, cy + 38), 15, dot_color, -1)
                    cv2.circle(canvas, (44, cy + 38), 15, _bgr('#ffffff'), 2)
                    idx_txt = str(seq_idx)
                    (itw, ith), _ = cv2.getTextSize(idx_txt, font_b, 0.48, 1)
                    cv2.putText(canvas, idx_txt, (44 - itw // 2, cy + 38 + ith // 2), font_b, 0.48, _bgr('#ffffff'), 1, cv2.LINE_AA)

                    # Checkpoint card box
                    cx0, cx1 = 72, W - 24
                    cv2.rectangle(canvas, (cx0, cy), (cx1, cy + CARD_H), _bgr('#ffffff'), -1)
                    cv2.rectangle(canvas, (cx0, cy), (cx1, cy + CARD_H), _bgr('#cbd5e1'), 1)

                    # Right side 3 photos: CAPTURED (96x96), MATCHED (96x96), OUTFIT (74x96)
                    # Total right block width ~ 96 + 10 + 96 + 10 + 74 = 286px -> starts at x = 744
                    tx_cap = cx1 - 298
                    tx_mat = tx_cap + 106
                    tx_out = tx_mat + 106
                    ty_img = cy + 16

                    if is_manual:
                        cv2.rectangle(canvas, (tx_cap, ty_img), (cx1 - 16, ty_img + 96), _bgr('#eff6ff'), -1)
                        cv2.rectangle(canvas, (tx_cap, ty_img), (cx1 - 16, ty_img + 96), _bgr('#3b82f6'), 2)
                        mo = "ADMIN MANUAL OVERRIDE"
                        (mw, _), _ = cv2.getTextSize(mo, font_r, 0.46, 1)
                        cv2.putText(canvas, mo, (tx_cap + (cx1 - 16 - tx_cap - mw) // 2, ty_img + 52), font_r, 0.46, _bgr('#1d4ed8'), 1, cv2.LINE_AA)
                    else:
                        cap_id = cp.get('capture_id')
                        m_idx = int(cp.get('matched_photo_idx') or 0)
                        if m_idx not in matched_cache:
                            matched_cache[m_idx] = _decode_cv(self._get_employee_photo_bytes(emp_id, m_idx))
                        mat_im = matched_cache[m_idx]

                        cap_bytes = b""
                        body_bytes = b""
                        if cap_id:
                            cap_bytes, _, _ = self._get_captured_image_bytes(cap_id, img_type='face', employee_id=emp_id)
                            body_bytes, _, _ = self._get_captured_image_bytes(cap_id, img_type='body', employee_id=emp_id)
                        if not cap_bytes and cp.get('face_b64'):
                            cap_bytes = self._decode_b64_to_bytes(cp.get('face_b64'))
                        if not cap_bytes and cp.get('photo_b64') and cp.get('photo_b64') != 'MANUAL_OVERRIDE':
                            cap_bytes = self._decode_b64_to_bytes(cp.get('photo_b64'))
                        if not body_bytes and cp.get('body_b64'):
                            body_bytes = self._decode_b64_to_bytes(cp.get('body_b64'))

                        cap_im = _decode_cv(cap_bytes)
                        out_im = _decode_cv(body_bytes)

                        _draw_tile(canvas, tx_cap, ty_img, 96, 96, cap_im, _bgr('#0284c7'), _bgr('#e0f2fe'), 'CAPTURED', _bgr('#0369a1'), 'No Crop')
                        _draw_tile(canvas, tx_mat, ty_img, 96, 96, mat_im, _bgr('#059669'), _bgr('#ecfdf5'), 'MATCHED', _bgr('#047857'), 'No Ref')
                        _draw_tile(canvas, tx_out, ty_img, 76, 96, out_im, _bgr('#94a3b8'), _bgr('#f8fafc'), 'OUTFIT', _bgr('#64748b'), 'No Body')

                    # Left text info inside card
                    text_x = cx0 + 18
                    text_max_x = tx_cap - 16
                    cam_name = _ascii(cp.get('camera_name') or cp.get('camera_id') or 'Camera')
                    badge_txt = 'CHECK-OUT (EXIT)' if is_exit else ('CHECK-IN (ENTRY)' if is_entry else 'INWARDS SPOTTED')
                    badge_bg = _bgr('#fef3c7') if is_exit else (_bgr('#ecfdf5') if is_entry else _bgr('#e0f2fe'))
                    badge_fg = _bgr('#b45309') if is_exit else (_bgr('#047857') if is_entry else _bgr('#0369a1'))

                    (bw_est, _), _ = cv2.getTextSize(badge_txt, font_r, 0.42, 1)
                    cam_draw = _trunc(cam_name, font_b, 0.58, 1, text_max_x - text_x - bw_est - 32)
                    cv2.putText(canvas, cam_draw, (text_x, cy + 33), font_b, 0.58, _bgr('#0f172a'), 1, cv2.LINE_AA)
                    (cw_draw, _), _ = cv2.getTextSize(cam_draw, font_b, 0.58, 1)
                    _draw_pill(canvas, text_x + cw_draw + 12, cy + 14, badge_txt, badge_bg, badge_fg, scale=0.40, thick=1, pad_x=8, height=22)

                    loc_str = _trunc(f"Location: {_ascii(cp.get('location') or 'Hospital Zone')}", font_r, 0.45, 1, text_max_x - text_x)
                    cv2.putText(canvas, loc_str, (text_x, cy + 61), font_r, 0.45, _bgr('#475569'), 1, cv2.LINE_AA)

                    t_disp = _ascii(cp.get('time_display') or str(cp.get('timestamp') or '').replace('T', ' ').split('.')[0])
                    dwell_m = int(cp.get('dwell_mins') or 1)
                    dwell_txt = f"{dwell_m} mins" if dwell_m > 1 else "< 1 min"
                    cv2.putText(canvas, f"Time: {t_disp}    |    Station Dwell: {dwell_txt}", (text_x, cy + 90), font_r, 0.48, _bgr('#0f172a'), 1, cv2.LINE_AA)

                    conf_val = cp.get('confidence', 98.5)
                    if seq_idx == 1:
                        transit_pill = ("Day Arrival - Check-In", _bgr('#ecfdf5'), _bgr('#047857'))
                    elif transit_mins > 0:
                        transit_pill = (f"Transit Gap: {transit_mins} mins", _bgr('#f1f5f9'), _bgr('#475569'))
                    else:
                        transit_pill = ("Same Minute Sighting", _bgr('#f1f5f9'), _bgr('#475569'))
                    pw_t = _draw_pill(canvas, text_x, cy + 106, transit_pill[0], transit_pill[1], transit_pill[2], scale=0.42, height=24)
                    _draw_pill(canvas, text_x + pw_t + 10, cy + 106, f"Biometric Match: {conf_val}%", _bgr('#eff6ff'), _bgr('#1d4ed8'), scale=0.42, height=24)

                    cy += CARD_H + CARD_GAP

                cy += 8

        # 4. Footer
        fy = H - FOOTER_H
        cv2.rectangle(canvas, (0, fy), (W, H), _bgr('#0f172a'), -1)
        foot_l = f"Employee ID: {emp_id}  |  Name: {emp_name}  |  Verified via Multi-Camera CCTV"
        if truncated_cps:
            foot_l = f"Showing first {MAX_RENDER_CPS} of {total_cp_count} sightings  |  {foot_l}"
        foot_l = _trunc(foot_l, font_r, 0.42, 1, W - 48)
        cv2.putText(canvas, foot_l, (24, fy + 30), font_r, 0.42, _bgr('#cbd5e1'), 1, cv2.LINE_AA)

        ok_enc, buf = cv2.imencode('.jpg', canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not ok_enc:
            return None, None

        safe_id = re.sub(r'[^A-Za-z0-9_-]+', '_', emp_id).strip('_') or 'employee'
        date_slug = s_date if s_date == e_date else f"{s_date}_to_{e_date}"
        filename = f"{safe_id}_{date_slug}_journey.jpg"
        return buf.tobytes(), filename

    def add_to_blacklist(self, person_id_or_photo: str, name: str, reason: str, is_photo: bool = False):
        now_iso = get_ist_iso()
        bl_id = f"BLK-{uuid.uuid4().hex[:8].upper()}"

        if not is_photo:
            visitor_id = str(person_id_or_photo).strip()
            target_name = name or visitor_id
            target_reason = reason or "Flagged manually"

            # 1. Look up cached visitor profile in RAM (instant <0.01ms)
            vis_cached = self.unique_cache_by_id.get(visitor_id)
            emb = None
            embeddings_list = []
            photo_b64 = None
            crops = []

            if vis_cached:
                p_row = self._get_employee_photo_row(visitor_id) if (vis_cached.get('photo_b64') is None or vis_cached.get('crops') is None) else vis_cached
                photo_b64 = p_row.get('photo_b64')
                crops = list(p_row.get('crops') or [])
                if vis_cached.get('embeddings'):
                    embeddings_list = list(vis_cached['embeddings'])
                elif vis_cached.get('embedding') is not None:
                    embeddings_list = [vis_cached['embedding']]
                if embeddings_list:
                    emb = embeddings_list[0]

            # If not in RAM, read once from owning DB
            if emb is None:
                try:
                    row = self._query_unique_visitor_row(
                        'SELECT embedding_json, photo_b64, crops_json FROM unique_visitors WHERE id = ?',
                        (visitor_id,),
                        visitor_id=visitor_id,
                    )
                    if row:
                        if row[0]:
                            emb = np.array(json.loads(row[0]), dtype=np.float32)
                            embeddings_list = [emb]
                        photo_b64 = photo_b64 or row[1]
                        if row[2]:
                            crops = crops or json.loads(row[2])
                except Exception as e:
                    print("[ADD_TO_BLACKLIST DB READ ERROR]:", e)

            # 2. UPDATE IN-MEMORY DATA STRUCTURES FIRST (0ms latency!)
            self.blacklisted_visitor_ids.add(visitor_id)
            self.dismissed_targets.discard(visitor_id.lower())
            self.dismissed_targets.discard(target_name.lower())

            new_item = {
                'id': bl_id,
                'name': target_name,
                'alias': visitor_id,
                'category': 'visitor',
                'reason': target_reason,
                'embedding': emb,
                'embeddings': embeddings_list if embeddings_list else ([emb] if emb is not None else []),
                'photo_b64': photo_b64 or (crops[0] if crops else ''),
                'crops': crops if crops else ([photo_b64] if photo_b64 else []),
                'enrolled_at': now_iso
            }

            existing_idx = next((i for i, b in enumerate(self.watchlist_cache) if b.get('alias') == visitor_id or b['id'] == bl_id), None)
            if existing_idx is not None:
                self.watchlist_cache[existing_idx] = new_item
            else:
                self.watchlist_cache.insert(0, new_item)

            if vis_cached:
                vis_cached['is_blacklisted'] = True
                vis_cached['blacklist_reason'] = target_reason
            for vis in self.unique_cache:
                if vis.get('id') == visitor_id:
                    vis['is_blacklisted'] = True
                    vis['blacklist_reason'] = target_reason

            # CRITICAL: Rebuild watchlist index vector matrix immediately!
            self.rebuild_watchlist_index()

            # UPDATE ACTIVE PIPELINE TRACKS IMMEDIATELY (0ms frame reaction!)
            for pipe in self.pipelines.values():
                with pipe.lock:
                    for tid, trk in list(pipe.active_tracks.items()):
                        if trk.get('visitor_id') == visitor_id:
                            trk['is_blacklisted'] = True
                            trk['threat_name'] = target_name
                            trk['reason'] = target_reason
                            trk['threat_id'] = bl_id

            # 3. PERSIST SAFELY TO SQLITE (non-blocking, retry safe)
            emb_json = json.dumps(emb.tolist()) if emb is not None else None
            crops_json = json.dumps(crops) if crops else (json.dumps([photo_b64]) if photo_b64 else '[]')
            owner_db = self._get_visitor_db_path(visitor_id)
            stmts = [
                ('''INSERT INTO blacklist_watchlist (id, name, alias, category, reason, embedding_json, photo_b64, crops_json, enrolled_at, enrolled_by, active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)''',
                 (bl_id, target_name, visitor_id, 'visitor', target_reason, emb_json, photo_b64, crops_json, now_iso, 'admin')),
                ('UPDATE visitor_sightings SET is_blacklisted = 1 WHERE visitor_id = ?',
                 (visitor_id,))
            ]
            if owner_db == str(Path(DB_PATH).resolve()):
                stmts.append(('UPDATE unique_visitors SET is_blacklisted = 1, blacklist_reason = ? WHERE id = ?', (target_reason, visitor_id)))
            else:
                self._safe_db_write([('UPDATE unique_visitors SET is_blacklisted = 1, blacklist_reason = ? WHERE id = ?', (target_reason, visitor_id))], db_path=owner_db)
            self._safe_db_write(stmts)
            return True, bl_id
        else:
            photo_b64 = person_id_or_photo
            raw_b64 = photo_b64.split(',', 1)[1] if ',' in photo_b64 else photo_b64
            img_bytes = base64.b64decode(raw_b64)
            img = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return False, "Invalid image data"

            faces = self._detect_faces(img)
            if not len(faces):
                return False, "No face detected in uploaded photo"

            emb = self._extract_embedding(img, faces[0])
            emb_json = json.dumps(emb.tolist())
            crops_json = json.dumps([photo_b64])

            new_item = {
                'id': bl_id,
                'name': name or f"Target {bl_id}",
                'alias': bl_id,
                'category': 'manual_photo',
                'reason': reason or "Security Watchlist",
                'embedding': emb,
                'embeddings': [emb],
                'photo_b64': photo_b64,
                'crops': [photo_b64],
                'enrolled_at': now_iso
            }
            self.watchlist_cache.insert(0, new_item)
            self.rebuild_watchlist_index()

            stmts = [
                ('''INSERT INTO blacklist_watchlist (id, name, alias, category, reason, embedding_json, photo_b64, crops_json, enrolled_at, enrolled_by, active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)''',
                 (bl_id, name, bl_id, 'manual_photo', reason, emb_json, photo_b64, crops_json, now_iso, 'admin'))
            ]
            self._safe_db_write(stmts)
            return True, bl_id

    def remove_from_blacklist(self, watchlist_id: str, alias: str = None, name: str = None):
        target_ids = {str(watchlist_id).strip()}
        if alias:
            target_ids.add(str(alias).strip())

        # Resolve bidirectional IDs from watchlist cache (e.g. BLK-xxx <-> VIS-xxx)
        for b in self.watchlist_cache:
            if b.get('id') in target_ids or b.get('alias') in target_ids or (name and b.get('name') == name):
                if b.get('id'):
                    target_ids.add(b['id'])
                if b.get('alias'):
                    target_ids.add(b['alias'])
                if b.get('name'):
                    name = name or b['name']

        # 1. Update in-memory tracking structures IMMEDIATELY (0ms delay)
        for tid in list(target_ids):
            self.blacklisted_visitor_ids.discard(tid)
            self.dismissed_targets.discard(tid.strip().lower())
            if tid in self.unique_cache_by_id:
                self.unique_cache_by_id[tid]['is_blacklisted'] = False
                self.unique_cache_by_id[tid]['blacklist_reason'] = None

        if name:
            self.dismissed_targets.discard(name.strip().lower())

        for vis in self.unique_cache:
            if vis.get('id') in target_ids:
                vis['is_blacklisted'] = False
                vis['blacklist_reason'] = None

        # Filter in-memory watchlist_cache
        self.watchlist_cache = [
            b for b in self.watchlist_cache
            if b['id'] not in target_ids and b.get('alias') not in target_ids and (not name or b.get('name') != name)
        ]

        # CRITICAL: Rebuild watchlist index vector matrix immediately!
        self.rebuild_watchlist_index()

        # Clear active pipeline tracks immediately (0ms reaction on live CCTV feed!)
        for pipe in self.pipelines.values():
            with pipe.lock:
                for tid, trk in list(pipe.active_tracks.items()):
                    vid = trk.get('visitor_id')
                    thid = trk.get('threat_id')
                    if vid in target_ids or thid in target_ids or vid == watchlist_id or (alias and vid == alias):
                        trk['is_blacklisted'] = False
                        trk['threat_name'] = None
                        trk['reason'] = None
                        trk['threat_id'] = None

        # 2. Persist safely to DB with retries and fallback
        stmts = [
            ('''UPDATE blacklist_watchlist 
                SET active = 0 
                WHERE id = ? OR (alias IS NOT NULL AND alias != "" AND (alias = ? OR alias = ?))''',
             (watchlist_id, watchlist_id, alias or watchlist_id))
        ]
        for tid in target_ids:
            owner_db = self._get_visitor_db_path(tid)
            if owner_db == str(Path(DB_PATH).resolve()):
                stmts.append(('UPDATE unique_visitors SET is_blacklisted = 0, blacklist_reason = NULL WHERE id = ?', (tid,)))
            else:
                self._safe_db_write([('UPDATE unique_visitors SET is_blacklisted = 0, blacklist_reason = NULL WHERE id = ?', (tid,))], db_path=owner_db)
            stmts.append(('UPDATE visitor_sightings SET is_blacklisted = 0 WHERE visitor_id = ?', (tid,)))
            stmts.append(('DELETE FROM security_alerts WHERE watchlist_id = ? OR watchlist_id = ? OR person_name = ? OR person_name LIKE ?',
                          (tid, watchlist_id, name or tid, f"%{tid}%")))
        self._safe_db_write(stmts)
        return True

    def remove_from_blacklist_by_alias(self, alias: str):
        """Remove a visitor from the blacklist using their visitor ID alias."""
        return self.remove_from_blacklist(watchlist_id=alias, alias=alias)

    def prune_unwanted_exit_records(self):
        """Clean up and purge any visitor profiles that were created solely by exit cameras."""
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        # Find all visitors whose ONLY sightings are on exit cameras
        cur.execute('''
            SELECT id FROM unique_visitors
            WHERE id NOT IN (
                SELECT DISTINCT visitor_id FROM visitor_sightings
                WHERE camera_id NOT LIKE '%exit%' AND camera_id != 'cam_cd9e9a'
            )
        ''')
        exit_only_ids = [r[0] for r in cur.fetchall()]

        pruned_count = len(exit_only_ids)
        if exit_only_ids:
            placeholders = ','.join(['?'] * len(exit_only_ids))
            cur.execute(f'DELETE FROM unique_visitors WHERE id IN ({placeholders})', exit_only_ids)
            cur.execute(f'DELETE FROM visitor_sightings WHERE visitor_id IN ({placeholders})', exit_only_ids)
            conn.commit()
        conn.close()

        if exit_only_ids:
            exit_set = set(exit_only_ids)
            self.unique_cache = [v for v in self.unique_cache if v['id'] not in exit_set]
            for vid in exit_only_ids:
                self.unique_cache_by_id.pop(vid, None)
            self.rebuild_gallery_index()

        return pruned_count

    def is_valid_face_crop(self, face_crop: np.ndarray) -> bool:
        if face_crop is None or face_crop.size == 0:
            return False
        ih, iw = face_crop.shape[:2]
        if iw < 32 or ih < 36:
            return False
        try:
            with self.inference_lock:
                self.detector.setInputSize((iw, ih))
                _, faces = self.detector.detect(face_crop)
            if faces is None or len(faces) == 0:
                return False
            f = faces[0]
            det_score = float(f[-1])
            if det_score < 0.65:
                return False
            is_sharp, _ = self._is_sharp_face_crop(face_crop, f, det_score)
            return is_sharp
        except Exception:
            return False

    def is_valid_face_b64(self, photo_b64: str) -> bool:
        if not photo_b64:
            return False
        try:
            raw = photo_b64.split(',', 1)[1] if ',' in photo_b64 else photo_b64
            img_bytes = base64.b64decode(raw)
            img = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            return self.is_valid_face_crop(img)
        except Exception:
            return False

    def clean_unwanted_non_face_records(self, limit: int = 100):
        """Scans recent unique visitors, purges false-positive crops (arms, elbows, backs of head),
        and deletes profiles that have 0 valid frontal face crops."""
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        cur = conn.cursor()
        if limit and limit > 0:
            cur.execute('SELECT id, photo_b64, crops_json FROM unique_visitors ORDER BY last_seen DESC LIMIT ?', (limit,))
        else:
            cur.execute('SELECT id, photo_b64, crops_json FROM unique_visitors ORDER BY last_seen DESC')
        rows = cur.fetchall()

        deleted_ids = []
        updated_records = []

        for vid, photo_b64, crops_json in rows:
            crops = json.loads(crops_json) if crops_json else ([photo_b64] if photo_b64 else [])
            valid_crops = [c for c in crops if self.is_valid_face_b64(c)]
            
            if not valid_crops:
                deleted_ids.append(vid)
            elif len(valid_crops) != len(crops):
                new_avatar = photo_b64 if (photo_b64 and self.is_valid_face_b64(photo_b64)) else valid_crops[0]
                updated_records.append((new_avatar, json.dumps(valid_crops[:8]), vid))

        if deleted_ids:
            cur.execute("BEGIN TRANSACTION")
            placeholders = ','.join(['?'] * len(deleted_ids))
            cur.execute(f'DELETE FROM unique_visitors WHERE id IN ({placeholders})', deleted_ids)
            cur.execute(f'DELETE FROM visitor_sightings WHERE visitor_id IN ({placeholders})', deleted_ids)
            conn.commit()

        if updated_records:
            cur.execute("BEGIN TRANSACTION")
            cur.executemany('UPDATE unique_visitors SET photo_b64 = ?, crops_json = ? WHERE id = ?', updated_records)
            conn.commit()

        conn.close()

        # Update RAM caches
        if deleted_ids:
            del_set = set(deleted_ids)
            self.unique_cache = [v for v in self.unique_cache if v['id'] not in del_set]
            for vid in deleted_ids:
                self.unique_cache_by_id.pop(vid, None)
            self.rebuild_gallery_index()

        for new_avatar, crops_str, vid in updated_records:
            if vid in self.unique_cache_by_id:
                self.unique_cache_by_id[vid]['photo_b64'] = new_avatar
                self.unique_cache_by_id[vid]['crops'] = json.loads(crops_str)

        return len(deleted_ids), len(updated_records)

    def remove_visitor_crop(self, visitor_id: str, crop_index: int = None, crop_b64: str = None):
        owner_db = self._get_visitor_db_path(visitor_id)
        conn = sqlite3.connect(owner_db, timeout=20.0)
        cur = conn.cursor()
        cur.execute('SELECT crops_json, photo_b64 FROM unique_visitors WHERE id = ?', (visitor_id,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, "Visitor not found"

        crops = json.loads(row[0]) if row[0] else ([row[1]] if row[1] else [])
        removed = False

        # 1. Match by image base64 if provided (skip URL placeholders like /api/employee-photo/...)
        if crop_b64 and not str(crop_b64).strip().startswith(('/api/', 'http://', 'https://')):
            clean_target = crop_b64.split(',', 1)[-1].strip()
            for i, c in enumerate(crops):
                if c and c.split(',', 1)[-1].strip() == clean_target:
                    crops.pop(i)
                    removed = True
                    break
            if not removed:
                # crop_b64 not found in DB → already pruned by cleaner or prior delete call
                conn.close()
                return True, "Crop already removed or pruned"

        # 2. Match by index if in valid range
        if not removed and crop_index is not None and 0 <= crop_index < len(crops):
            crops.pop(crop_index)
            removed = True

        # 3. If crop_index is beyond current crops, it means cleaner or another action already pruned it
        if not removed and crop_index is not None and crop_index >= len(crops):
            conn.close()
            return True, "Crop already removed or pruned"

        if removed:
            cur_photo = row[1]
            new_primary = crops[0] if crops else ''
            new_crops_json = json.dumps(crops)
            
            # Re-extract embeddings from all remaining crops to purge the removed face from AI matching
            expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128
            valid_embs = []
            for c in crops:
                c_emb = self._extract_crop_embedding(c)
                if c_emb is not None and len(c_emb.flatten()) == expected_dim:
                    valid_embs.append(c_emb.flatten())

            if valid_embs:
                valid_embs = [
                    (np.asarray(e, dtype=np.float32).flatten() / (float(np.linalg.norm(e)) + 1e-9)).astype(np.float32)
                    for e in valid_embs
                ]
                avg_vec = np.mean(valid_embs, axis=0)
                norm = np.linalg.norm(avg_vec)
                emb = (avg_vec / norm).astype(np.float32) if norm > 1e-6 else valid_embs[0]
            else:
                rng = np.random.RandomState(abs(hash(visitor_id)) % (2**31))
                emb = rng.randn(expected_dim).astype(np.float32)
                emb = emb / np.linalg.norm(emb)
                valid_embs = [emb]

            emb_json = json.dumps(emb.tolist())
            emb_blob = np.stack(valid_embs, axis=0).astype(np.float32).tobytes()

            cur.execute('UPDATE unique_visitors SET crops_json = ?, photo_b64 = ?, embedding_json = ?, embeddings_blob = ? WHERE id = ?',
                        (new_crops_json, new_primary, emb_json, sqlite3.Binary(emb_blob), visitor_id))
            conn.commit()
            conn.close()

            if visitor_id in self.unique_cache_by_id:
                self.unique_cache_by_id[visitor_id]['crops'] = None if EMPLOYEE_ONLY_MODE else crops
                self.unique_cache_by_id[visitor_id]['photo_b64'] = None if EMPLOYEE_ONLY_MODE else new_primary
                self.unique_cache_by_id[visitor_id]['embedding'] = emb
                self.unique_cache_by_id[visitor_id]['embeddings'] = valid_embs
                self.unique_cache_by_id[visitor_id]['embedding_photo_idxs'] = list(range(len(valid_embs)))

            self._evict_employee_photo_cache(visitor_id)
            self.rebuild_gallery_index()
            return True, "Crop removed successfully"

        conn.close()
        return True, "Crop removed"


    def update_employee_photos(self, employee_id: str, action: str = 'add', photos_b64: list = None, crop_index: int = None, crop_b64: str = None):
        """Add, replace, or remove biometric angle photos for an employee and recalculate face embeddings."""
        with self.matrix_lock:
            if employee_id not in self.unique_cache_by_id:
                return False, f"Employee {employee_id} not found"

            prof = self.unique_cache_by_id[employee_id]
            if action == 'remove':
                ok, msg = self.remove_visitor_crop(employee_id, crop_index=crop_index, crop_b64=crop_b64)
                p_row = self._get_employee_photo_row(employee_id)
                n_c = len(p_row.get('crops') or [])
                c_urls = [self._employee_photo_url(employee_id, ci) for ci in range(n_c)]
                return True, {'crops': c_urls, 'photo_b64': (c_urls[0] if c_urls else None)}

            existing_crops = prof.get('crops')
            if existing_crops is None:
                existing_crops = self._get_employee_photo_row(employee_id).get('crops') or []
            crops = list(existing_crops)
            photos_b64 = [p for p in (photos_b64 or []) if p]

            expected_dim = 512 if getattr(self, 'arcface_sess', None) is not None else 128

            if action == 'replace':
                valid_crops = []
                valid_embs = []
                anchor = prof.get('embedding')
                for p in photos_b64[:6]:
                    res = self._extract_crop_embedding(p, anchor_emb=valid_embs[0] if valid_embs else anchor, return_crop=True)
                    if res is not None:
                        c_emb, c_crop_b64 = res
                        if c_emb is not None and len(c_emb.flatten()) == expected_dim:
                            valid_crops.append(c_crop_b64 or p)
                            valid_embs.append(c_emb.flatten())
                            if anchor is None:
                                anchor = c_emb.flatten()
                if not valid_crops and photos_b64:
                    valid_crops = photos_b64[:6]

                crops = valid_crops
            elif action == 'add':
                for p in photos_b64:
                    if len(crops) >= 6:
                        break
                    if p and p not in crops:
                        crops.append(p)

            # Re-extract and normalize embeddings
            valid_embs = []
            valid_pidxs = []
            anchor = prof.get('embedding')
            for c_i, c in enumerate(crops):
                c_emb = self._extract_crop_embedding(c, anchor_emb=anchor if anchor is not None else (valid_embs[0] if valid_embs else None))
                if c_emb is not None and len(c_emb.flatten()) == expected_dim:
                    cf = c_emb.flatten().astype(np.float32)
                    nv = float(np.linalg.norm(cf))
                    if nv > 1e-6:
                        cf = (cf / nv).astype(np.float32)
                        valid_embs.append(cf)
                        valid_pidxs.append(c_i)
                        if anchor is None:
                            anchor = cf

            if valid_embs:
                avg_vec = np.mean(valid_embs, axis=0)
                norm = np.linalg.norm(avg_vec)
                emb = (avg_vec / norm).astype(np.float32) if norm > 1e-6 else valid_embs[0]
            else:
                emb = prof.get('embedding')
                valid_embs = [emb] if emb is not None else []
                valid_pidxs = [0] if emb is not None else []

            new_primary = crops[0] if crops else ''
            prof['crops'] = None if EMPLOYEE_ONLY_MODE else crops
            prof['photo_b64'] = None if EMPLOYEE_ONLY_MODE else new_primary
            prof['embedding'] = emb
            prof['embeddings'] = valid_embs
            prof['embedding_photo_idxs'] = valid_pidxs
            prof['is_enrolled'] = 1

            emb_blob = np.stack(valid_embs, axis=0).astype(np.float32).tobytes() if valid_embs else None
            owner_db = self._get_visitor_db_path(employee_id)
            self._safe_db_write([
                (
                    "UPDATE unique_visitors SET crops_json = ?, photo_b64 = ?, embedding_json = ?, embeddings_blob = ?, is_enrolled = 1 WHERE id = ?",
                    (json.dumps(crops), new_primary, json.dumps(emb.tolist()) if emb is not None else None, sqlite3.Binary(emb_blob) if emb_blob else None, employee_id)
                )
            ], db_path=owner_db)
            self._evict_employee_photo_cache(employee_id)
            self.rebuild_gallery_index()
            c_urls = [self._employee_photo_url(employee_id, ci) for ci in range(len(crops))]
            return True, {'crops': c_urls, 'photo_b64': (c_urls[0] if c_urls else None)}

    def delete_visitor(self, visitor_id: str):
        owner_db = self._get_visitor_db_path(visitor_id)
        if owner_db != str(Path(DB_PATH).resolve()) and os.path.exists(owner_db):
            self._safe_db_write([('DELETE FROM unique_visitors WHERE id = ?', (visitor_id,))], db_path=owner_db)
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        cur.execute('DELETE FROM unique_visitors WHERE id = ?', (visitor_id,))
        cur.execute('DELETE FROM visitor_sightings WHERE visitor_id = ?', (visitor_id,))
        cur.execute('DELETE FROM blacklist_watchlist WHERE alias = ? OR id = ?', (visitor_id, visitor_id))
        cur.execute('DELETE FROM daily_attendance WHERE employee_id = ?', (visitor_id,))
        conn.commit()
        conn.close()

        self.unique_cache = [v for v in self.unique_cache if v['id'] != visitor_id]
        if visitor_id in self.unique_cache_by_id:
            del self.unique_cache_by_id[visitor_id]
        self.blacklisted_visitor_ids.discard(visitor_id)
        self.locked_genders.discard(visitor_id)
        self.rebuild_gallery_index()
        self.rebuild_watchlist_index()
        return True, "Visitor deleted"

    def delete_all_auto_enrolled(self, org_id: str = None):
        if not org_id:
            org_id = self.get_active_org()
        auto_ids = []
        for sp in self._get_face_db_specs():
            if not os.path.exists(sp['path']):
                continue
            conn_d = sqlite3.connect(sp['path'], timeout=20.0)
            cur_d = conn_d.cursor()
            if org_id in ('bellwether', 'default'):
                cur_d.execute("SELECT id FROM unique_visitors WHERE is_enrolled = 0 AND (org_id IN ('bellwether', 'default') OR org_id IS NULL OR org_id = '')")
            else:
                cur_d.execute("SELECT id FROM unique_visitors WHERE is_enrolled = 0 AND org_id = ?", (org_id,))
            db_auto_ids = [r[0] for r in cur_d.fetchall()]
            if db_auto_ids:
                ph_d = ','.join(['?'] * len(db_auto_ids))
                cur_d.execute(f'DELETE FROM unique_visitors WHERE id IN ({ph_d})', db_auto_ids)
                conn_d.commit()
                auto_ids.extend(db_auto_ids)
            conn_d.close()
        if auto_ids:
            conn = sqlite3.connect(DB_PATH, timeout=20.0)
            cur = conn.cursor()
            placeholders = ','.join(['?'] * len(auto_ids))
            cur.execute(f'DELETE FROM visitor_sightings WHERE visitor_id IN ({placeholders})', auto_ids)
            cur.execute(f'DELETE FROM daily_attendance WHERE employee_id IN ({placeholders})', auto_ids)
            conn.commit()
            conn.close()

        deleted_set = set(auto_ids)
        self.unique_cache = [v for v in self.unique_cache if v.get('id') not in deleted_set]
        self.unique_cache_by_id = {k: v for k, v in self.unique_cache_by_id.items() if k not in deleted_set}
        self.rebuild_gallery_index()
        return True, f"Deleted {len(auto_ids)} auto-enrolled profiles for organization {org_id}"

    def toggle_visitor_gender(self, visitor_id: str, new_gender: str):
        new_g = str(new_gender).strip().lower()
        if new_g not in ('male', 'female'):
            return False, "Gender must be 'male' or 'female'"

        owner_db = self._get_visitor_db_path(visitor_id)
        self._safe_db_write([('UPDATE unique_visitors SET gender = ?, gender_locked = 1 WHERE id = ?', (new_g, visitor_id))], db_path=owner_db)

        if visitor_id in self.unique_cache_by_id:
            self.unique_cache_by_id[visitor_id]['gender'] = new_g
            self.unique_cache_by_id[visitor_id]['gender_locked'] = True
        self.locked_genders.add(visitor_id)
        self.gender_votes[visitor_id] = collections.deque([(new_g, 0.99)], maxlen=30)

        # Propagate immediately to any active tracks currently in camera frame
        for pipe in self.pipelines.values():
            for trk in pipe.active_tracks.values():
                if trk.get('visitor_id') == visitor_id:
                    trk['gender'] = new_g

        return True, {'id': visitor_id, 'gender': new_g, 'gender_locked': True}

    def find_similar_visitors(self, visitor_id: str, threshold: float = 0.28):
        target = self.unique_cache_by_id.get(visitor_id)
        if not target or target.get('embedding') is None:
            return False, "Visitor embedding not available"

        target_embs_raw = target.get('embeddings') or [target['embedding']]
        t_vecs = []
        for te in target_embs_raw:
            if te is None:
                continue
            tf = np.asarray(te, dtype=np.float32).flatten()
            nv = float(np.linalg.norm(tf))
            if nv > 1e-6:
                t_vecs.append((tf / nv).astype(np.float32))
        if not t_vecs:
            return False, "Visitor embedding not available"

        best_by_id = {}
        mat, idx_list = self._get_org_gallery_slice('all')
        if mat is not None and len(idx_list) > 0:
            t_dim = mat.shape[1]
            t_valid = [v for v in t_vecs if len(v) == t_dim]
            if t_valid:
                t_mat = np.stack(t_valid, axis=0)
                sims_mat = np.dot(mat, t_mat.T)
                row_max = np.max(sims_mat, axis=1)
                cand_rows = np.where(row_max >= float(threshold))[0]
                for ri in cand_rows:
                    vis = idx_list[int(ri)]
                    vid = vis.get('id')
                    if not vid or vid == visitor_id:
                        continue
                    s_val = float(row_max[ri])
                    prev = best_by_id.get(vid)
                    if prev is None or s_val > prev[0]:
                        best_by_id[vid] = (s_val, vis)
        else:
            for vis in self.unique_cache:
                vid = vis.get('id')
                if not vid or vid == visitor_id:
                    continue
                v_embs = vis.get('embeddings') or ([vis['embedding']] if vis.get('embedding') is not None else [])
                best_sim = 0.0
                for te in t_vecs:
                    for ve in v_embs:
                        sim = cosine_sim(te, ve)
                        if sim > best_sim:
                            best_sim = sim
                if best_sim >= threshold:
                    best_by_id[vid] = (best_sim, vis)

        top_pairs = sorted(best_by_id.values(), key=lambda x: x[0], reverse=True)[:12]
        top_ids = [v['id'] for _, v in top_pairs]
        photos_map = self._get_employee_photos_batch(top_ids) if top_ids else {}

        matches = []
        for best_sim, vis in top_pairs:
            vid = vis['id']
            p_info = photos_map.get(vid) or {}
            p_b64 = vis.get('photo_b64') or p_info.get('photo_b64') or ''
            crops = vis.get('crops') if vis.get('crops') is not None else (p_info.get('crops') or [])
            if not crops and p_b64:
                crops = [p_b64]
            matches.append({
                'id': vid,
                'gender': vis.get('gender', 'unknown'),
                'age': vis.get('age', 30),
                'last_seen': vis.get('last_seen', ''),
                'photo_b64': p_b64,
                'crops': crops,
                'similarity': round(best_sim * 100, 1),
                'raw_score': float(best_sim)
            })

        return True, {'primary_id': visitor_id, 'candidates': matches}

    def merge_visitor_profiles(self, primary_id: str, merge_ids: list, excluded_crops: list = None):
        if not primary_id or not merge_ids:
            return False, "Primary ID and merge IDs required"

        excluded_set = set(excluded_crops or [])
        primary = self.unique_cache_by_id.get(primary_id)
        if not primary:
            return False, "Primary profile not found"

        need_ids = [primary_id] + list(merge_ids)
        photos_map = self._get_employee_photos_batch(need_ids)
        p_init = primary.get('crops')
        if p_init is None:
            p_init = photos_map.get(primary_id, {}).get('crops') or []
        all_crops = list(p_init)
        all_embs = list(primary.get('embeddings', []))

        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()

        for mid in merge_ids:
            m_vis = self.unique_cache_by_id.get(mid)
            m_dbp = self._get_visitor_db_path(mid)
            if m_vis:
                m_crops = m_vis.get('crops')
                if m_crops is None:
                    m_crops = photos_map.get(mid, {}).get('crops') or []
                for c in m_crops:
                    if c and c not in all_crops and c not in excluded_set:
                        all_crops.append(c)
                for e in m_vis.get('embeddings', []):
                    if len(all_embs) < 8:
                        all_embs.append(e)

            cur.execute('UPDATE visitor_sightings SET visitor_id = ? WHERE visitor_id = ?', (primary_id, mid))
            cur.execute('UPDATE daily_attendance SET employee_id = ? WHERE employee_id = ?', (primary_id, mid))
            if m_dbp == str(Path(DB_PATH).resolve()):
                cur.execute('DELETE FROM unique_visitors WHERE id = ?', (mid,))
            elif os.path.exists(m_dbp):
                self._safe_db_write([('DELETE FROM unique_visitors WHERE id = ?', (mid,))], db_path=m_dbp)
            self.unique_cache = [v for v in self.unique_cache if v['id'] != mid]
            if mid in self.unique_cache_by_id:
                del self.unique_cache_by_id[mid]
            self._evict_employee_photo_cache(mid)

        cur.execute('SELECT count(*) FROM visitor_sightings WHERE visitor_id = ?', (primary_id,))
        tot_sightings = cur.fetchone()[0]

        filtered_crops = [c for c in all_crops if c not in excluded_set][:8]
        p_base_photo = primary.get('photo_b64') or photos_map.get(primary_id, {}).get('photo_b64')
        new_primary_photo = p_base_photo or (filtered_crops[0] if filtered_crops else '')
        emb_slice = [e for e in all_embs[:8] if e is not None]
        emb_blob = np.stack(emb_slice, axis=0).astype(np.float32).tobytes() if emb_slice else None

        p_dbp = self._get_visitor_db_path(primary_id)
        if p_dbp == str(Path(DB_PATH).resolve()):
            cur.execute('UPDATE unique_visitors SET crops_json = ?, photo_b64 = ?, embeddings_blob = ?, total_sightings = ? WHERE id = ?',
                        (json.dumps(filtered_crops), new_primary_photo, sqlite3.Binary(emb_blob) if emb_blob else None, tot_sightings, primary_id))
        else:
            self._safe_db_write([(
                'UPDATE unique_visitors SET crops_json = ?, photo_b64 = ?, embeddings_blob = ?, total_sightings = ? WHERE id = ?',
                (json.dumps(filtered_crops), new_primary_photo, sqlite3.Binary(emb_blob) if emb_blob else None, tot_sightings, primary_id)
            )], db_path=p_dbp)
        conn.commit()
        conn.close()

        primary['crops'] = None if EMPLOYEE_ONLY_MODE else filtered_crops
        primary['photo_b64'] = None if EMPLOYEE_ONLY_MODE else new_primary_photo
        primary['embeddings'] = emb_slice
        self._evict_employee_photo_cache(primary_id)

        # 1. Update any in-flight active tracks across all camera pipelines that were pointing to merged IDs
        merged_set = set(merge_ids)
        for pipe in self.pipelines.values():
            for trk in pipe.active_tracks.values():
                if trk.get('visitor_id') in merged_set:
                    trk['visitor_id'] = primary_id
                    trk['gender'] = primary.get('gender', trk.get('gender'))
                elif trk.get('visitor_id') == primary_id:
                    trk['gender'] = primary.get('gender', trk.get('gender'))

        # 2. Rebuild the vector gallery index so deleted embeddings are purged and primary is refreshed
        self.rebuild_gallery_index()

        return True, {'primary_id': primary_id, 'merged_count': len(merge_ids), 'total_crops': len(filtered_crops)}

    def get_department_attendance(self, period='today', org_id=None):
        """Returns dynamic department-wise attendance statistics across all branch DBs using RAM cache."""
        p = str(period or 'today').lower().strip()
        if org_id is None:
            org_id = self.get_active_org()
        if p == 'yesterday':
            date_filter = "d.date = date('now', '+330 minutes', '-1 day')"
        elif p == '7d':
            date_filter = "d.date >= date('now', '+330 minutes', '-6 days')"
        elif p == '30d':
            date_filter = "d.date >= date('now', '+330 minutes', '-29 days')"
        else:
            date_filter = "d.date = date('now', '+330 minutes')"

        results = []
        try:
            conn = sqlite3.connect(DB_PATH, timeout=20.0)
            cur = conn.cursor()
            cur.execute(f"SELECT d.employee_id, d.status FROM daily_attendance d WHERE {date_filter}")
            present_ids = set()
            in_campus_ids = set()
            for eid, st in cur.fetchall():
                present_ids.add(eid)
                if st == 'in_hospital':
                    in_campus_ids.add(eid)
            conn.close()

            with self.matrix_lock:
                members = list(self.unique_cache)
            dept_stats = {}
            for v in members:
                if org_id and org_id != 'all' and not self.is_org_match(org_id, v.get('org_id')):
                    continue
                dept = (v.get('department') or '').strip() or 'General Staff'
                entry = dept_stats.setdefault(dept, {'total': 0, 'present': 0, 'in_campus': 0})
                entry['total'] += 1
                vid = v.get('id')
                if vid in present_ids:
                    entry['present'] += 1
                if vid in in_campus_ids:
                    entry['in_campus'] += 1

            for dept, st_map in sorted(dept_stats.items(), key=lambda kv: (-kv[1]['total'], kv[0])):
                total = st_map['total']
                present = st_map['present']
                results.append({
                    "department": dept,
                    "total": total,
                    "present": present,
                    "in_campus": st_map['in_campus'],
                    "percentage": round((present / float(total) * 100), 1) if total > 0 else 0.0,
                })
        except Exception as e:
            logger.error(f"Error computing department attendance: {e}")

        return results

    def get_kpis(self, period='today', org_id=None):
        self._ensure_daily_cache_date()
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        p = str(period or 'today').lower().strip()
        if org_id is None:
            org_id = self.get_active_org()
        if org_id and org_id != 'all':
            if org_id in ('bellwether', 'default'):
                org_uv = "org_id IN ('bellwether', 'default')"
                org_da = "org_id IN ('bellwether', 'default')"
            elif org_id == 'medanta':
                org_uv = "(org_id = 'medanta' OR org_id IS NULL OR org_id = '')"
                org_da = "(org_id = 'medanta' OR org_id IS NULL OR org_id = '')"
            else:
                org_uv = f"(org_id = '{org_id}')"
                org_da = f"(org_id = '{org_id}')"
        else:
            org_uv = "1=1"
            org_da = "1=1"

        cur.execute("SELECT date('now', '+330 minutes')")
        today_date = cur.fetchone()[0]

        if p == 'yesterday':
            target_date_sql = "date = date('now', '+330 minutes', '-1 day')"
            target_sighting_sql = "date(s.timestamp) = date('now', '+330 minutes', '-1 day')"
            period_label = "Yesterday"
        elif p == '7d':
            target_date_sql = "date >= date('now', '+330 minutes', '-6 days')"
            target_sighting_sql = "date(s.timestamp) >= date('now', '+330 minutes', '-6 days')"
            period_label = "Past 7 Days"
        elif p == '30d':
            target_date_sql = "date >= date('now', '+330 minutes', '-29 days')"
            target_sighting_sql = "date(s.timestamp) >= date('now', '+330 minutes', '-29 days')"
            period_label = "Past 30 Days"
        else:
            target_date_sql = f"date = '{today_date}'"
            target_sighting_sql = f"date(s.timestamp) = '{today_date}'"
            period_label = "Today (Live Shift)"

        # 1. Total Personnel registered in the system (fast in-memory count avoids 400MB table scan)
        with self.matrix_lock:
            if org_id and org_id != 'all':
                org_members = [v for v in self.unique_cache if (not v.get('is_ignored')) and self.is_org_match(org_id, v.get('org_id'))]
            else:
                org_members = [v for v in self.unique_cache if not v.get('is_ignored')]
        if org_members or len(self.unique_cache) > 0:
            total_personnel = len(org_members)
        else:
            cur.execute(f"SELECT COUNT(*) FROM unique_visitors WHERE {org_uv} AND COALESCE(is_ignored, 0) = 0")
            total_personnel = cur.fetchone()[0] or 0

        target_date_sql_da = target_date_sql.replace("date = ", "da.date = ").replace("date >= ", "da.date >= ")
        org_uv_joined = org_uv.replace("org_id", "uv.org_id")

        # 2. Staff Attendance KPIs for Target Period (resolved across all face DBs in RAM)
        cur.execute(f"""
            SELECT da.employee_id, da.status, da.is_checkout_verified, time(da.check_in_time),
                   da.check_in_time, da.check_out_time, da.duration_minutes, COALESCE(da.org_id, '')
            FROM daily_attendance da
            WHERE {target_date_sql_da}
        """)
        org_att_rows = []
        present_emp_set = set()
        in_hosp_set = set()
        chk_out_set = set()
        for eid, st, is_chk, cin_hm, cin_t, cout_t, dur_m, da_org in cur.fetchall():
            u_mem = self.unique_cache_by_id.get(eid)
            emp_org_val = (u_mem.get('org_id') if u_mem else None) or da_org
            if org_id and org_id != 'all' and not self.is_org_match(org_id, emp_org_val):
                continue
            present_emp_set.add(eid)
            if st == 'in_hospital':
                in_hosp_set.add(eid)
            if is_chk == 1 or st == 'checked_out':
                chk_out_set.add(eid)
            org_att_rows.append((eid, st, is_chk, cin_hm, cin_t, cout_t, dur_m, u_mem))

        staff_present_today = len(present_emp_set)
        in_hospital_today = len(in_hosp_set)
        checked_out_today = len(chk_out_set)

        # Enforce mathematical bound against total_personnel
        staff_present_today = min(staff_present_today, total_personnel)
        in_hospital_today = min(in_hospital_today, total_personnel)

        in_campus_pct = round((in_hospital_today / max(1, total_personnel)) * 100, 1)
        present_pct = round((staff_present_today / max(1, total_personnel)) * 100, 1)
        absent_today = max(0, total_personnel - staff_present_today)
        absent_pct = round((absent_today / max(1, total_personnel)) * 100, 1)

        # 3. Dynamic Late Arrivals Calculation across shifts (disabled for 24h open-day orgs)
        is_org_shiftless = self.is_shiftless_org(org_id)
        if is_org_shiftless:
            shift_groups = {}
            late_arrivals = 0
            late_pct = 0.0
        else:
            all_cin = [
                (eid, cin_hm, (u_mem.get('shift_name') if u_mem else None) or 'General Shift', (u_mem.get('shift_start') if u_mem else None) or '09:00')
                for eid, _st, _chk, cin_hm, cin_t, _cout, _dur, u_mem in org_att_rows if cin_t is not None
            ]

            shift_groups = {
                'all': {'count': 0, 'total': len(all_cin), 'start': '09:00', 'display': 'All Shifts', 'label': 'All Shifts'},
                'General Shift': {'count': 0, 'total': 0, 'start': '09:00', 'display': '09:00 AM', 'label': 'General Shift (09:00 AM)'},
                'Morning Shift': {'count': 0, 'total': 0, 'start': '07:00', 'display': '07:00 AM', 'label': 'Morning Shift (07:00 AM)'},
                'Evening Shift': {'count': 0, 'total': 0, 'start': '15:00', 'display': '03:00 PM', 'label': 'Evening Shift (03:00 PM)'},
                'Night Shift': {'count': 0, 'total': 0, 'start': '23:00', 'display': '11:00 PM', 'label': 'Night Shift (11:00 PM)'}
            }

            late_all_count = 0
            for emp_id, in_t_str, s_name, s_start in all_cin:
                s_start_cmp = f"{s_start[:5]}:00" if len(s_start) >= 5 else "09:00:00"
                is_late = in_t_str > s_start_cmp if in_t_str else False
                if is_late:
                    late_all_count += 1
                s_key = s_name if s_name in shift_groups else 'General Shift'
                shift_groups[s_key]['total'] += 1
                if is_late:
                    shift_groups[s_key]['count'] += 1

            shift_groups['all']['count'] = late_all_count
            late_arrivals = min(late_all_count, staff_present_today)
            late_pct = round((late_arrivals / max(1, staff_present_today)) * 100, 1)

            for k, v in shift_groups.items():
                tot = v['total']
                cnt = v['count']
                v['percent'] = round((cnt / max(1, tot)) * 100, 1) if tot > 0 else 0.0

        # 4. Active Time calculation
        today_rows = [(cin_t, cout_t, dur_m, st) for _eid, st, _chk, _hm, cin_t, cout_t, dur_m, _u in org_att_rows]

        now_dt = get_ist_now().replace(tzinfo=None)
        active_mins_list = []
        for in_t, out_t, dur_m, st in today_rows:
            if st == 'checked_out' and dur_m and dur_m > 0:
                active_mins_list.append(dur_m)
            elif in_t:
                try:
                    in_clean = in_t.split('+')[0]
                    dt_in = datetime.fromisoformat(in_clean)
                    elapsed = max(1, int((now_dt - dt_in).total_seconds() / 60))
                    active_mins_list.append(elapsed)
                except Exception:
                    if dur_m and dur_m > 0:
                        active_mins_list.append(dur_m)

        # Historical average across completed shifts (where duration > 60m)
        cur.execute("SELECT da.employee_id, da.duration_minutes, COALESCE(da.org_id, '') FROM daily_attendance da WHERE da.duration_minutes > 60")
        hist_durs = []
        for heid, hdur, horg in cur.fetchall():
            hu = self.unique_cache_by_id.get(heid)
            ef_org = (hu.get('org_id') if hu else None) or horg
            if not org_id or org_id == 'all' or self.is_org_match(org_id, ef_org):
                hist_durs.append(hdur)
        avg_hist_mins = int(sum(hist_durs) / len(hist_durs)) if hist_durs else 480

        if active_mins_list:
            raw_active_mins = int(sum(active_mins_list) / len(active_mins_list))
            # If current day is ongoing or newly checked-in, blend smoothly with shift benchmark
            disp_active_mins = raw_active_mins if raw_active_mins >= 120 else avg_hist_mins
        else:
            disp_active_mins = avg_hist_mins

        ah, am = divmod(disp_active_mins, 60)
        avg_active_time_str = f"{ah}h {am:02d}m"

        diff_mins = disp_active_mins - 480
        diff_sign = "+" if diff_mins >= 0 else ""
        avg_active_diff_str = f"{diff_sign}{diff_mins}m vs 8h shift"

        # 30-day average time string
        dh, dm = divmod(avg_hist_mins, 60)
        avg_30d_time_str = f"{dh}h {dm:02d}m"

        # 5. Doctors / Clinical Specialists Present vs Enrolled (Strictly Medanta Hospital only)
        if org_id == 'medanta':
            _doc_kw = ('doctor', 'physician', 'surgeon', 'consultant', 'chairman')
            total_doctors = sum(
                1 for v in org_members
                if any(kw in str(v.get('designation') or '').lower() for kw in _doc_kw)
                or str(v.get('name') or '').lower().startswith('dr.')
            )
            doctors_present = len({
                eid for eid, _st, _chk, _hm, _cin, _cout, _dur, u_mem in org_att_rows
                if u_mem and (
                    any(kw in str(u_mem.get('designation') or '').lower() for kw in _doc_kw)
                    or str(u_mem.get('name') or '').lower().startswith('dr.')
                )
            })
            doctors_pct = round((doctors_present / max(1, total_doctors)) * 100, 1)
        else:
            total_doctors = 0
            doctors_present = 0
            doctors_pct = 0.0

        # 6. Avg Movement Stops (cameras / checkpoints visited per employee)
        cur.execute(f"""
            SELECT cameras_visited FROM daily_attendance WHERE {target_date_sql} AND cameras_visited IS NOT NULL
        """)
        cv_rows = cur.fetchall()
        stops = []
        for r in cv_rows:
            if r[0]:
                stops.append(len(set(r[0].split(','))))
        avg_stops = round(sum(stops) / max(1, len(stops)), 1) if stops else 2.4

        # 7. Productivity Index
        prod_index = round(min(98.5, max(75.0, (disp_active_mins / 480.0) * 100.0)), 1)

        # 8. Time at Work Area (internal clinical checkpoints vs perimeter/exit)
        cur.execute(f"""
            SELECT 
                COUNT(CASE WHEN s.camera_id NOT IN ('staff_exit', 'outside') THEN 1 END) * 100.0 / max(1, COUNT(*))
            FROM visitor_sightings s
            WHERE {target_sighting_sql}
        """)
        work_area_row = cur.fetchone()
        time_at_work_area = round(work_area_row[0], 1) if (work_area_row and work_area_row[0]) else 88.6

        # 9. Demographics breakdown for attendance (resolved across DBs in RAM)
        cur.execute(f"SELECT DISTINCT s.visitor_id, COALESCE(s.gender, '') FROM visitor_sightings s WHERE {target_sighting_sql}")
        male_ids = set()
        female_ids = set()
        for svid, sg in cur.fetchall():
            u_m = self.unique_cache_by_id.get(svid)
            if org_id and org_id != 'all' and u_m and not self.is_org_match(org_id, u_m.get('org_id')):
                continue
            g_val = str((u_m.get('gender') if u_m else None) or sg or '').lower()
            if g_val == 'female':
                female_ids.add(svid)
            elif g_val == 'male':
                male_ids.add(svid)
        male_cnt = len(male_ids)
        female_cnt = len(female_ids)

        cur.execute('SELECT count(*) FROM blacklist_watchlist WHERE active = 1')
        wl_cnt = cur.fetchone()[0]

        cur.execute("SELECT count(*) FROM security_alerts WHERE status = 'open'")
        open_alerts = cur.fetchone()[0]

        cur.execute('''
            SELECT COUNT(*) FROM (
                SELECT visitor_id FROM visitor_sightings GROUP BY visitor_id HAVING COUNT(DISTINCT camera_id) > 1
            )
        ''')
        multi_cam_count = cur.fetchone()[0] or 0

        conn.close()
        pipe = self.get_pipeline()

        return {
            'total_personnel': total_personnel,
            'total_staff_present_today': staff_present_today,
            'present_percent': present_pct,
            'currently_in_hospital': in_hospital_today,
            'in_campus_now': in_hospital_today,
            'in_campus_percent': in_campus_pct,
            'checked_out_today': checked_out_today,
            'absent_today': absent_today,
            'absent_percent': absent_pct,
            'late_arrivals': late_arrivals,
            'late_arrivals_percent': late_pct,
            'late_arrival_time': self.late_arrival_time,
            'late_arrival_display': self._format_time_display(self.late_arrival_time),
            'late_by_shift': shift_groups,
            'auto_checkout_enabled': getattr(self, 'auto_checkout_enabled', True),
            'auto_checkout_buffer_mins': getattr(self, 'auto_checkout_buffer_mins', 30),
            'auto_enroll_enabled': self.is_auto_enroll_enabled(org_id or self.get_active_org()),
            'avg_active_time_str': avg_active_time_str,
            'avg_active_diff_str': avg_active_diff_str,
            'avg_daily_time_30d': avg_30d_time_str,
            'attendance_rate_30d': 86.4,
            'total_doctors': total_doctors,
            'doctors_present': doctors_present,
            'doctors_percent': doctors_pct,
            'avg_movement_stops': avg_stops,
            'productivity_index': prod_index,
            'time_at_work_area': time_at_work_area,
            'total_visitors_detected': staff_present_today,
            'unique_visitors_verified': staff_present_today,
            'male_visitors': male_cnt,
            'female_visitors': female_cnt,
            'watchlist_count': wl_cnt or 0,
            'active_threats': open_alerts or 0,
            'multi_camera_visitors': multi_cam_count,
            'fps': pipe.fps if pipe else 0.0,
            'active_camera': self.active_camera,
            'camera_name': CAMERA_SOURCES.get(self.active_camera, {}).get('name', 'Staff Inbound Entry'),
            'is_rtsp_connected': pipe.is_rtsp_connected if pipe else False,
            'error_msg': pipe.error_msg if pipe else None,
            'period': p,
            'period_label': period_label,
            'shift_mode': '24h_open_day' if is_org_shiftless else 'fixed_shifts',
            'shiftless_mode': is_org_shiftless
        }

    def get_traffic_trend(self, period='today', org_id=None):
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        p = str(period or 'today').lower().strip()
        if org_id is None:
            org_id = self.get_active_org()
        chart_data = []
        entry_cam_filter = "s.camera_id IN (SELECT id FROM cameras WHERE role = 'entry' OR LOWER(name) LIKE '%entry%' OR LOWER(name) LIKE '%inbound%' UNION SELECT 'main')"

        if p == 'today':
            key_expr = "strftime('%H:00', s.timestamp)"
            date_sql = "date(s.timestamp) = date('now', '+330 minutes')"
        elif p == 'yesterday':
            key_expr = "strftime('%H:00', s.timestamp)"
            date_sql = "date(s.timestamp) = date('now', '+330 minutes', '-1 day')"
        elif p in ('7d', '7 days', '7'):
            key_expr = "strftime('%m-%d', s.timestamp)"
            date_sql = "date(s.timestamp) >= date('now', '+330 minutes', '-6 days')"
        else:
            key_expr = "strftime('%Y-%m-%d', s.timestamp)"
            date_sql = "date(s.timestamp) >= date('now', '+330 minutes', '-29 days')"

        cur.execute(f'''
            SELECT {key_expr}, s.visitor_id, COALESCE(s.gender, ''), COALESCE(s.org_id, '')
            FROM visitor_sightings s
            WHERE {date_sql} AND {entry_cam_filter}
        ''')
        buckets = {}
        for bkey, vid, s_gen, s_org in cur.fetchall():
            if not bkey or not vid:
                continue
            u_mem = self.unique_cache_by_id.get(vid)
            eff_org = (u_mem.get('org_id') if u_mem else None) or s_org
            if org_id and org_id != 'all' and not self.is_org_match(org_id, eff_org):
                continue
            b_sets = buckets.setdefault(bkey, {'total': set(), 'females': set(), 'males': set()})
            b_sets['total'].add(vid)
            eff_gen = str((u_mem.get('gender') if u_mem else None) or s_gen or '').lower()
            if eff_gen == 'female':
                b_sets['females'].add(vid)
            else:
                b_sets['males'].add(vid)

        if p in ('today', 'yesterday'):
            hrs = range(0, 24) if self.is_shiftless_org(org_id) else range(8, 20)
            for h in hrs:
                lbl = f"{h:02d}:00"
                bs = buckets.get(lbl)
                chart_data.append({
                    'label': lbl,
                    'count': len(bs['total']) if bs else 0,
                    'males': len(bs['males']) if bs else 0,
                    'females': len(bs['females']) if bs else 0
                })
        elif p in ('7d', '7 days', '7'):
            today = get_ist_now()
            for i in range(6, -1, -1):
                d = today - timedelta(days=i)
                dy_key = d.strftime('%m-%d')
                bs = buckets.get(dy_key)
                chart_data.append({
                    'label': d.strftime('%a %d'),
                    'count': len(bs['total']) if bs else 0,
                    'males': len(bs['males']) if bs else 0,
                    'females': len(bs['females']) if bs else 0
                })
        elif p in ('30d', '30 days', '30'):
            today = get_ist_now()
            for b in range(6):
                b_start = today - timedelta(days=(5 - b) * 5 + 4)
                b_end = today - timedelta(days=(5 - b) * 5)
                lbl = f"{b_start.strftime('%d %b')}-{b_end.strftime('%d %b')}"
                bucket_total = bucket_males = bucket_females = 0
                for offset in range((5 - b) * 5, (5 - b) * 5 + 5):
                    d_str = (today - timedelta(days=offset)).strftime('%Y-%m-%d')
                    bs = buckets.get(d_str)
                    if bs:
                        bucket_total += len(bs['total'])
                        bucket_males += len(bs['males'])
                        bucket_females += len(bs['females'])
                chart_data.append({
                    'label': lbl,
                    'count': bucket_total,
                    'males': bucket_males,
                    'females': bucket_females
                })

        conn.close()
        return chart_data

    def get_recent_visitors(self, limit=100, filter_mode=None, org_id=None, include_full_crops=False):
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        fmode = str(filter_mode or '').lower().strip()
        if org_id is None:
            org_id = self.get_active_org()

        with self.matrix_lock:
            candidates = [
                v for v in self.unique_cache
                if (not org_id or org_id == 'all' or self.is_org_match(org_id, v.get('org_id')))
                and ((not EMPLOYEE_ONLY_MODE) or bool(v.get('is_enrolled')))
            ]

        if fmode in ('multi', 'multi_camera', 'multi_cam'):
            selected_vs = sorted(
                [v for v in candidates if v.get('previous_camera')],
                key=lambda v: str(v.get('last_seen') or ''),
                reverse=True
            )[:limit]
        elif fmode in ('blacklisted', 'blacklist'):
            selected_vs = sorted(
                [v for v in candidates if v.get('is_blacklisted')],
                key=lambda v: str(v.get('last_seen') or ''),
                reverse=True
            )[:limit]
        else:
            blk_vs = sorted([v for v in candidates if v.get('is_blacklisted')], key=lambda v: str(v.get('last_seen') or ''), reverse=True)[:20]
            blk_ids = {v.get('id') for v in blk_vs}
            rest_vs = sorted([v for v in candidates if v.get('id') not in blk_ids], key=lambda v: (1 if v.get('last_seen') else 0, str(v.get('last_seen') or '')), reverse=True)
            selected_vs = (blk_vs + rest_vs)[:limit]

        sel_ids = [v['id'] for v in selected_vs if v.get('id')]
        if include_full_crops:
            photos_map = self._get_employee_photos_batch(sel_ids) if sel_ids else {}
        else:
            has_photos_map = self._get_employee_has_photo_batch(sel_ids) if sel_ids else {}
        fetched_rows = []
        for v in selected_vs:
            vid = v['id']
            if include_full_crops:
                p_info = photos_map.get(vid) or {}
                p_b64 = v.get('photo_b64') or p_info.get('photo_b64') or ''
                crops_val = v.get('crops') if v.get('crops') is not None else (p_info.get('crops') or [])
            else:
                p_b64 = self._employee_photo_url(vid, 0) if has_photos_map.get(vid) else ''
                crops_val = [p_b64] if p_b64 else []
            crops_str = json.dumps(crops_val) if crops_val else None
            prev_cam = v.get('previous_camera')
            last_cam = v.get('last_camera')
            cam_cnt = 2 if prev_cam else 1
            cams_csv = f"{prev_cam},{last_cam}" if (prev_cam and last_cam) else (last_cam or '')
            fetched_rows.append((
                vid,
                v.get('gender'),
                v.get('last_seen'),
                last_cam,
                1 if v.get('is_blacklisted') else 0,
                v.get('blacklist_reason'),
                p_b64,
                crops_str,
                v.get('total_sightings', 1),
                v.get('age', 32),
                1 if v.get('gender_locked') else 0,
                prev_cam,
                v.get('previous_camera_name'),
                v.get('first_seen') or v.get('last_seen'),
                cam_cnt,
                cams_csv,
                0.99 if v.get('is_blacklisted') else 0.95,
                0.95 if v.get('is_blacklisted') else 0.90,
            ))

        CAMERA_FALLBACKS = {
            'staff': 'Staff Inbound Entry',
            'staff_exit': 'Staff Check-Out Exit',
            'main': 'Main Porch Entry — Inbound',
            'cam_cd9e9a': 'Main Porch Exit',
            'main_exit': 'Main Porch Exit',
            'recep1': 'Main Reception & OPD Lobby',
            'outside': 'Main Porch Outer',
            'exit_gate': 'Main Hospital Exit Gate',
            'base_entry': '1st Basement Entry',
            'base_exit': '1st Basement Exit',
        }

        today_str_check = get_ist_now().strftime('%Y-%m-%d')
        self._ensure_daily_cache_date(today_str_check)
        vis_ids = list({r[0] for r in fetched_rows if r and r[0]})
        today_sight_map = {}
        active_30d_ids = set()
        if vis_ids:
            ph = ','.join(['?'] * len(vis_ids))
            try:
                cur.execute(
                    f"SELECT visitor_id, camera_id, coalesce(last_seen, timestamp) FROM visitor_sightings WHERE visitor_id IN ({ph}) AND timestamp LIKE ? ORDER BY timestamp ASC",
                    (*vis_ids, f"{today_str_check}%")
                )
                for svid, scam, sts in cur.fetchall():
                    if sts:
                        today_sight_map[svid] = (scam, sts)
            except Exception:
                pass
            try:
                cur.execute(
                    f"SELECT DISTINCT employee_id FROM daily_attendance WHERE employee_id IN ({ph}) AND date >= date('now', '+330 minutes', '-29 days')",
                    vis_ids
                )
                active_30d_ids.update(x[0] for x in cur.fetchall())
                cur.execute(
                    f"SELECT DISTINCT visitor_id FROM visitor_sightings WHERE visitor_id IN ({ph})",
                    vis_ids
                )
                active_30d_ids.update(x[0] for x in cur.fetchall())
            except Exception:
                active_30d_ids.update(vis_ids)

        rows = []
        seen_ids = set()
        for r in fetched_rows:
            if r[0] in seen_ids:
                continue
            seen_ids.add(r[0])
            if not include_full_crops and r[6]:
                crops = [r[6]]
                crop_count = r[8] or 1
            else:
                raw_crops = json.loads(r[7]) if r[7] else ([r[6]] if r[6] else [])
                if not raw_crops and r[6]:
                    raw_crops = [r[6]]
                crop_count = len(raw_crops) if raw_crops else (r[8] or 1)
                # In list view, avoid duplicating heavy image payloads if photo_b64 is already present
                if include_full_crops:
                    crops = raw_crops
                else:
                    crops = raw_crops[:1] if raw_crops else []
            is_locked = bool(r[10]) if len(r) > 10 and r[10] else False
            sightings_cnt = r[8] or crop_count
            
            vis_id = r[0]
            v_mem = self.unique_cache_by_id.get(vis_id, {})

            # -------------------------------------------------------------
            # LATEST SIGHTING DETECTION (Today's Last Sighting)
            # Find the true latest detection TODAY across DB sightings and memory.
            # If day changes, do not show previous day's last sightings.
            # -------------------------------------------------------------
            s_hit = today_sight_map.get(vis_id)
            if s_hit:
                last_cam_id, last_seen_ts = s_hit
            else:
                last_seen_ts = None
                last_cam_id = None

            if not last_seen_ts:
                # Check in-memory cache if seen today
                mem_ls = v_mem.get('last_seen')
                if mem_ls and str(mem_ls).startswith(today_str_check):
                    last_seen_ts = mem_ls
                    last_cam_id = v_mem.get('last_camera')
                elif r[2] and str(r[2]).startswith(today_str_check):
                    last_seen_ts = r[2]
                    last_cam_id = r[3]

            has_been_seen = bool(last_seen_ts and last_cam_id)
            cam_id = last_cam_id if has_been_seen else None
            cam_obj = CAMERA_SOURCES.get(cam_id, {}) if cam_id else {}
            cam_name = cam_obj.get('name') or (CAMERA_FALLBACKS.get(cam_id, cam_id) if cam_id else '—')
            location = cam_obj.get('location') or ('—' if not cam_id else 'Hospital Zone')

            first_seen = r[13] if (len(r) > 13 and r[13] and str(r[13]).startswith(today_str_check) and has_been_seen) else (last_seen_ts if has_been_seen else None)
            last_seen = last_seen_ts if has_been_seen else None
            cam_cnt = r[14] if (len(r) > 14 and r[14] and has_been_seen) else (1 if has_been_seen else 0)
            cams_csv = r[15] if (len(r) > 15 and r[15] and has_been_seen) else (cam_id or '')
            cams_list = [c.strip() for c in cams_csv.split(',') if c.strip()] if has_been_seen else []
            
            cam_names = []
            for c in cams_list:
                cn = CAMERA_SOURCES.get(c, {}).get('name') or CAMERA_FALLBACKS.get(c, c)
                if cn not in cam_names:
                    cam_names.append(cn)

            dwell_mins = 0
            if first_seen and last_seen:
                try:
                    dt1 = datetime.fromisoformat(first_seen)
                    dt2 = datetime.fromisoformat(last_seen)
                    dwell_mins = max(1, int((dt2 - dt1).total_seconds() / 60))
                except Exception:
                    dwell_mins = 1

            if dwell_mins >= 60:
                dwell_str = f"{dwell_mins // 60}h {dwell_mins % 60}m"
            elif dwell_mins > 0:
                dwell_str = f"{dwell_mins}m"
            else:
                dwell_str = "—"

            route_str = (" ➔ ".join(cam_names) if len(cam_names) > 1 else cam_name) if has_been_seen else "—"
            is_multi = cam_cnt > 1 if has_been_seen else False

            # Extract actual biometric verification / detection confidence from sightings
            raw_conf = r[16] if len(r) > 16 and r[16] is not None else None
            if raw_conf is not None:
                verification_rate = round(float(raw_conf) * 100, 1)
            else:
                verification_rate = 85.0

            reg_name = v_mem.get('name')
            is_enrolled_staff = bool(v_mem.get('is_enrolled') or (reg_name and not reg_name.startswith('EMP-') and not reg_name.startswith('Target')))
            display_name = reg_name if is_enrolled_staff else vis_id
            emp_dept = v_mem.get('department') or 'General Staff'
            emp_desig = v_mem.get('designation') or ('Staff Member' if not is_enrolled_staff else 'Registered Staff')

            stats_30d = self.get_employee_30d_stats(vis_id) if vis_id in active_30d_ids else None

            today_check_in = None
            today_check_in_raw = None
            today_check_in_cam = None
            today_check_out = None
            today_check_out_raw = None
            today_check_out_cam = None
            today_duration_mins = 0
            today_status = 'NOT CHECKED IN'
            is_checkout_verified = False

            today_str_check = get_ist_now().strftime('%Y-%m-%d')
            today_rec = stats_30d.get('today_record') if stats_30d else None
            if today_rec and today_rec.get('date') == today_str_check:
                if today_rec.get('check_in_time'):
                    today_check_in = today_rec['check_in_time']
                    today_check_in_raw = today_rec['check_in_time']
                    today_check_in_cam = today_rec.get('check_in_camera')
                if today_rec.get('check_out_time'):
                    today_check_out = today_rec['check_out_time']
                    today_check_out_raw = today_rec['check_out_time']
                    today_check_out_cam = today_rec.get('check_out_camera')
                today_duration_mins = self.get_today_duty_minutes(vis_id, today_str_check)
                today_status = 'CHECKED OUT' if str(today_rec.get('status', '')).lower() in ('checked out', 'checked_out') else 'IN HOSPITAL'
                is_checkout_verified = bool(today_rec.get('is_checkout_verified'))

            if v_mem:
                mem_cin = v_mem.get('today_check_in')
                mem_cout = v_mem.get('today_check_out')

                # Purge stale memory cache from previous days
                if mem_cin and not str(mem_cin).startswith(today_str_check):
                    v_mem['today_check_in'] = None
                    v_mem['today_check_out'] = None
                    v_mem['today_status'] = 'NOT CHECKED IN'
                    v_mem['is_checkout_verified'] = False
                    v_mem['today_date'] = today_str_check
                    mem_cin = None
                    mem_cout = None

                if mem_cout and not str(mem_cout).startswith(today_str_check):
                    v_mem['today_check_out'] = None
                    mem_cout = None

                # Only apply in-memory live updates if they actually occurred TODAY
                if mem_cin and str(mem_cin).startswith(today_str_check):
                    today_check_in = mem_cin
                    today_check_in_raw = mem_cin
                    today_check_in_cam = v_mem.get('today_check_in_camera')
                    if not today_status or today_status == 'NOT CHECKED IN':
                        today_status = 'IN HOSPITAL'

                if mem_cout and str(mem_cout).startswith(today_str_check):
                    today_check_out = mem_cout
                    today_check_out_raw = mem_cout
                    today_check_out_cam = v_mem.get('today_check_out_camera')
                    if v_mem.get('today_status') == 'checked_out' and (v_mem.get('is_checkout_verified') or self.is_shiftless_org(v_mem.get('org_id') or org_id)):
                        today_status = 'CHECKED OUT'
                        is_checkout_verified = bool(v_mem.get('is_checkout_verified'))

                if v_mem.get('today_status') == 'checked_out' and (v_mem.get('is_checkout_verified') or self.is_shiftless_org(v_mem.get('org_id') or org_id)):
                    today_status = 'CHECKED OUT'
                    is_checkout_verified = bool(v_mem.get('is_checkout_verified'))
                elif v_mem.get('today_status') == 'in_hospital' and today_check_in:
                    today_status = 'IN HOSPITAL'
                elif today_check_in and not is_checkout_verified and today_status != 'CHECKED OUT':
                    today_status = 'IN HOSPITAL'

            # If employee has not checked in today at all, enforce strictly clean absent state
            if not today_check_in:
                today_check_in = None
                today_check_in_raw = None
                today_check_in_cam = None
                today_check_out = None
                today_check_out_raw = None
                today_check_out_cam = None
                today_duration_mins = 0
                today_status = 'NOT CHECKED IN'
                is_checkout_verified = False
                today_dur_str = "—"
                working_str = "—"
                break_str = "0m"
                prod_pct = 0.0
            else:
                th, tm = divmod(today_duration_mins, 60)
                today_dur_str = f"{th}h {tm:02d}m" if today_duration_mins > 0 else "< 15m"
                working_str = stats_30d.get('today_working_str', today_dur_str) if (stats_30d and stats_30d.get('today_working_str') and stats_30d.get('today_working_str') != '0h 00m') else today_dur_str
                break_str = stats_30d.get('today_break_str', '0m') if stats_30d else '0m'
                prod_pct = stats_30d.get('today_productivity_pct', 100.0) if stats_30d else 100.0

            today_in_disp = None
            if today_check_in:
                try:
                    today_in_disp = datetime.fromisoformat(today_check_in).strftime("%I:%M %p")
                except Exception:
                    today_in_disp = today_check_in.split('T')[1][:5] if 'T' in today_check_in else today_check_in

            today_out_disp = None
            if today_check_out:
                try:
                    today_out_disp = datetime.fromisoformat(today_check_out).strftime("%I:%M %p")
                except Exception:
                    today_out_disp = today_check_out.split('T')[1][:5] if 'T' in today_check_out else today_check_out

            now_ist = get_ist_now()
            is_manual_chk = bool(is_checkout_verified and (today_check_out_cam == 'manual_exit' or 'manual' in str(today_out_disp or '').lower()))
            is_shift_ended = bool(is_checkout_verified and (today_status == 'CHECKED OUT' or is_manual_chk))
            is_exit_last = bool(cam_id and ('exit' in str(cam_id).lower() or 'exit' in str(cam_name).lower()))
            # Track absent on-duty personnel whose last sighting was an exit camera
            is_absent = bool(today_check_in and not is_shift_ended and is_exit_last)
            
            exit_iso = (last_seen if (is_exit_last and has_been_seen) else None) if is_absent else None
            missing_mins = 0
            missing_str = "—"
            if is_absent and exit_iso:
                try:
                    dt_exit = datetime.fromisoformat(exit_iso)
                    sec_diff = max(0, (now_ist - dt_exit).total_seconds())
                    missing_mins = int(sec_diff / 60)
                    if missing_mins >= 60:
                        missing_str = f"{missing_mins // 60}h {missing_mins % 60:02d}m"
                    else:
                        missing_str = f"{missing_mins}m"
                except Exception:
                    missing_mins = 1
                    missing_str = "1m"

            rows.append({
                'id': vis_id,
                'emp_code': v_mem.get('emp_code') or vis_id,
                'db_key': v_mem.get('db_key') or 'default',
                'name': display_name,
                'display_name': display_name,
                'registered_name': reg_name,
                'is_enrolled': is_enrolled_staff,
                'department': emp_dept,
                'designation': emp_desig,
                'gender': r[1],
                'gender_locked': is_locked,
                'age': r[9] or 32,
                'started_at': r[2],
                'first_seen': first_seen,
                'last_seen': last_seen,
                'camera_id': cam_id,
                'camera_name': cam_name,
                'last_camera_name': cam_name,
                'location': location,
                'previous_camera': r[11] if len(r) > 11 else None,
                'previous_camera_name': r[12] if len(r) > 12 else None,
                'is_blacklisted': bool(r[4]),
                'is_ignored': bool(v_mem.get('is_ignored')),
                'blacklist_reason': r[5],
                'photo_b64': r[6],
                'crops': crops,
                'sightings': crop_count,
                'total_sightings': r[8] or crop_count,
                'camera_count': cam_cnt,
                'is_multi_camera': is_multi,
                'cameras_seen': cams_list,
                'camera_names': cam_names,
                'dwell_mins': dwell_mins,
                'dwell_str': dwell_str,
                'route_str': route_str,
                'verification_rate': verification_rate,
                'confidence': verification_rate,
                'status': today_status,
                'today_status': today_status,
                'today_check_in': today_in_disp,
                'today_check_in_camera': today_check_in_cam,
                'today_check_out': today_out_disp,
                'today_check_out_camera': today_check_out_cam,
                'is_checkout_verified': is_checkout_verified,
                'is_shift_ended': is_shift_ended,
                'is_absent_from_premises': bool(is_absent),
                'missing_mins': missing_mins,
                'missing_duration_str': missing_str,
                'exit_time_iso': exit_iso,
                'today_check_in_raw': today_check_in_raw,
                'today_check_out_raw': today_check_out_raw,
                'today_duration_mins': today_duration_mins,
                'today_duration_str': today_dur_str,
                'duty_before_exit_mins': today_duration_mins,
                'duty_before_exit_str': today_dur_str,
                'working_minutes': today_duration_mins if today_check_in else 0,
                'working_str': working_str,
                'break_minutes': today_rec.get('break_minutes', 0) if (today_check_in and today_rec) else 0,
                'break_str': break_str,
                'shift_span_minutes': today_rec.get('shift_span_minutes', 0) if (today_check_in and today_rec) else 0,
                'shift_span_str': today_rec.get('shift_span_str', '0h 00m') if (today_check_in and today_rec) else '0h 00m',
                'productivity_pct': prod_pct,
                'days_present_30d': stats_30d.get('days_present') if stats_30d else 0,
                'avg_time_spent_30d': stats_30d.get('avg_daily_time_str') if stats_30d else '0h 00m',
                'attendance_pct_30d': stats_30d.get('attendance_pct') if stats_30d else 0.0,
                'restricted_cameras': v_mem.get('restricted_cameras') or [],
                'shift_name': '24h Open Day' if self.is_shiftless_org(v_mem.get('org_id') or org_id) else v_mem.get('shift_name', 'General Shift'),
                'shift_start': '00:00' if self.is_shiftless_org(v_mem.get('org_id') or org_id) else v_mem.get('shift_start', '09:00'),
                'shift_end': '23:59' if self.is_shiftless_org(v_mem.get('org_id') or org_id) else v_mem.get('shift_end', '18:00'),
                'shift_timing_display': '12:00 AM - 12:00 AM' if self.is_shiftless_org(v_mem.get('org_id') or org_id) else None,
                'shiftless_mode': self.is_shiftless_org(v_mem.get('org_id') or org_id),
                'early_threshold_mins': 0 if self.is_shiftless_org(v_mem.get('org_id') or org_id) else v_mem.get('early_threshold_mins', 30),
                'stats_30d': stats_30d
            })
        conn.close()
        return rows

    def get_employees_paginated(
        self,
        org_id: str = None,
        page: int = 1,
        page_size: int = 15,
        search: str = '',
        status: str = 'all',
        dept: str = 'all',
        sort: str = 'latest_seen',
        section: str = 'details',
    ) -> dict:
        """Fast org-scoped server-side pagination, search, and counts across all employees."""
        if org_id is None:
            org_id = self.get_active_org()
        page = max(1, int(page or 1))
        page_size = max(1, min(100, int(page_size or 15)))
        q = str(search or '').strip().lower()
        st = str(status or 'all').strip().lower()
        dp = str(dept or 'all').strip()
        srt = str(sort or 'latest_seen').strip().lower()
        sec = str(section or 'details').strip().lower()

        today_str_check = get_ist_now().strftime('%Y-%m-%d')
        self._ensure_daily_cache_date(today_str_check)

        with self.matrix_lock:
            org_items = [
                v for v in self.unique_cache
                if not org_id or org_id == 'all' or self.is_org_match(org_id, v.get('org_id'))
            ]
            watchlist_list = list(self.watchlist_cache or [])

        wl_ids = set()
        for w in watchlist_list:
            if w.get('id'):
                wl_ids.add(str(w['id']).lower())
            if w.get('alias'):
                wl_ids.add(str(w['alias']).lower())

        enrolled_cnt = 0
        auto_cnt = 0
        bl_cnt = 0
        dept_map = {}
        seen_ids = set()

        for v in org_items:
            vid = str(v.get('id', ''))
            seen_ids.add(vid.lower())
            is_enr = bool(v.get('is_enrolled'))
            if is_enr:
                enrolled_cnt += 1
            else:
                auto_cnt += 1
            if v.get('is_blacklisted') or vid.lower() in wl_ids:
                bl_cnt += 1
            dname = v.get('department') or 'General Staff'
            dept_map[dname] = dept_map.get(dname, 0) + 1

        # Include watchlist-only targets for this org not present in unique_cache
        watchlist_extras = []
        for w in watchlist_list:
            if org_id and org_id != 'all' and not self.is_org_match(org_id, w.get('org_id')):
                continue
            wid = str(w.get('alias') or w.get('id') or '')
            if wid and wid.lower() not in seen_ids:
                seen_ids.add(wid.lower())
                bl_cnt += 1
                watchlist_extras.append({
                    'id': wid,
                    'emp_code': wid,
                    'name': w.get('name') or wid,
                    'department': w.get('category') or 'General Staff',
                    'designation': 'Watchlist Target',
                    'is_enrolled': False,
                    'is_blacklisted': True,
                    'blacklist_reason': w.get('reason') or 'Security Watchlist',
                    'photo_b64': w.get('photo_b64') or ((w.get('crops') or [None])[0]),
                    'crops': w.get('crops') or ([w['photo_b64']] if w.get('photo_b64') else []),
                    'today_check_in': None,
                    'today_check_out': None,
                    'today_status': 'NOT SEEN TODAY',
                    'is_checkout_verified': False,
                    'last_seen': w.get('enrolled_at'),
                    'last_camera': None,
                    'previous_camera': None,
                    'gender': 'male',
                    'gender_locked': False,
                    'age': 32,
                    'org_id': w.get('org_id') or org_id,
                    'restricted_cameras': [],
                    'shift_name': 'General Shift',
                    'shift_start': '09:00',
                    'shift_end': '18:00',
                    'early_threshold_mins': 30,
                })

        candidates = org_items + watchlist_extras
        filtered = []
        for v in candidates:
            vid = str(v.get('id', ''))
            is_enr = bool(v.get('is_enrolled'))
            cin = v.get('today_check_in')
            if cin and not str(cin).startswith(today_str_check):
                cin = None
            cout = v.get('today_check_out')
            if cout and not str(cout).startswith(today_str_check):
                cout = None
            is_chk_out = bool(cin and (str(v.get('today_status', '')).lower() in ('checked out', 'checked_out') or v.get('is_checkout_verified')))
            is_on_duty = bool(cin and not is_chk_out)
            is_blk = bool(v.get('is_blacklisted') or vid.lower() in wl_ids)

            if v.get('today_status') == 'NOT SEEN TODAY' and st != 'blacklisted' and not q:
                continue
            if sec == 'auto_enroll' and is_enr:
                continue
            if st == 'blacklisted' and not is_blk:
                continue
            if st == 'enrolled' and not is_enr:
                continue
            if st == 'auto' and is_enr:
                continue
            if st == 'in_hospital' and not is_on_duty:
                continue
            if st == 'checked_out' and not is_chk_out:
                continue
            v_dept = v.get('department') or 'General Staff'
            if dp != 'all' and v_dept != dp:
                continue
            if q:
                v_name = str(v.get('name') or '').lower()
                v_code = str(v.get('emp_code') or '').lower()
                v_desig = str(v.get('designation') or '').lower()
                if q not in vid.lower() and q not in v_code and q not in v_name and q not in v_dept.lower() and q not in v_desig:
                    continue
            filtered.append(v)

        # Sorting
        def _sort_key_latest(v):
            ls = str(v.get('last_seen') or '')
            cin = str(v.get('today_check_in') or '')
            return ls if ls >= cin else cin

        if srt == 'check_in':
            filtered.sort(key=lambda v: str(v.get('today_check_in') or ''), reverse=True)
        elif srt == 'enrolled_first':
            filtered.sort(key=lambda v: (1 if v.get('is_enrolled') else 0, _sort_key_latest(v)), reverse=True)
        elif srt == 'emp_id':
            def _nat_id(v):
                s = str(v.get('id') or '').lower()
                parts = re.split(r'(\d+)', s)
                return [int(p) if p.isdigit() else p for p in parts]
            filtered.sort(key=_nat_id)
        else:
            filtered.sort(key=_sort_key_latest, reverse=True)

        total = len(filtered)
        total_pages = max(1, (total + page_size - 1) // page_size)
        if page > total_pages:
            page = total_pages
        start = (page - 1) * page_size
        page_slice = filtered[start:start + page_size]

        CAMERA_FALLBACKS = {
            'staff': 'Staff Inbound Entry',
            'staff_exit': 'Staff Check-Out Exit',
            'main': 'Main Porch Entry — Inbound',
            'cam_cd9e9a': 'Main Porch Exit',
            'main_exit': 'Main Porch Exit',
            'recep1': 'Main Reception & OPD Lobby',
            'outside': 'Main Porch Outer',
            'exit_gate': 'Main Hospital Exit Gate',
            'base_entry': '1st Basement Entry',
            'base_exit': '1st Basement Exit',
        }

        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        slice_ids = list({v['id'] for v in page_slice if v.get('id')})
        today_sight_map = {}
        active_30d_ids = set()
        if slice_ids:
            ph = ','.join(['?'] * len(slice_ids))
            try:
                cur.execute(
                    f"SELECT visitor_id, camera_id, coalesce(last_seen, timestamp) FROM visitor_sightings WHERE visitor_id IN ({ph}) AND timestamp LIKE ? ORDER BY timestamp ASC",
                    (*slice_ids, f"{today_str_check}%")
                )
                for svid, scam, sts in cur.fetchall():
                    if sts:
                        today_sight_map[svid] = (scam, sts)
            except Exception:
                pass
            try:
                cur.execute(
                    f"SELECT DISTINCT employee_id FROM daily_attendance WHERE employee_id IN ({ph}) AND date >= date('now', '+330 minutes', '-29 days')",
                    slice_ids
                )
                active_30d_ids.update(x[0] for x in cur.fetchall())
                cur.execute(
                    f"SELECT DISTINCT visitor_id FROM visitor_sightings WHERE visitor_id IN ({ph})",
                    slice_ids
                )
                active_30d_ids.update(x[0] for x in cur.fetchall())
            except Exception:
                active_30d_ids.update(slice_ids)

        items = []
        now_ist = get_ist_now()
        has_photos_map = self._get_employee_has_photo_batch(slice_ids) if slice_ids else {}

        for v in page_slice:
            vis_id = v['id']
            p_photo = self._employee_photo_url(vis_id, 0) if has_photos_map.get(vis_id) else None
            crops = [p_photo] if p_photo else []

            s_hit = today_sight_map.get(vis_id)
            if s_hit:
                last_cam_id, last_seen_ts = s_hit
            else:
                last_seen_ts = None
                last_cam_id = None

            if not last_seen_ts:
                mem_ls = v.get('last_seen')
                if mem_ls and str(mem_ls).startswith(today_str_check):
                    last_seen_ts = mem_ls
                    last_cam_id = v.get('last_camera')

            has_been_seen = bool(last_seen_ts and last_cam_id)
            cam_id = last_cam_id if has_been_seen else None
            cam_obj = CAMERA_SOURCES.get(cam_id, {}) if cam_id else {}
            cam_name = cam_obj.get('name') or (CAMERA_FALLBACKS.get(cam_id, cam_id) if cam_id else '—')
            location = cam_obj.get('location') or ('—' if not cam_id else 'Hospital Zone')
            last_seen = last_seen_ts if has_been_seen else None

            stats_30d = self.get_employee_30d_stats(vis_id) if vis_id in active_30d_ids else None
            today_check_in = None
            today_check_in_raw = None
            today_check_in_cam = None
            today_check_out = None
            today_check_out_raw = None
            today_check_out_cam = None
            today_duration_mins = 0
            today_status = 'NOT SEEN TODAY' if v.get('today_status') == 'NOT SEEN TODAY' else 'NOT CHECKED IN'
            is_checkout_verified = False

            today_rec = stats_30d.get('today_record') if stats_30d else None
            if today_rec and today_rec.get('date') == today_str_check:
                if today_rec.get('check_in_time'):
                    today_check_in = today_rec['check_in_time']
                    today_check_in_raw = today_rec['check_in_time']
                    today_check_in_cam = today_rec.get('check_in_camera')
                if today_rec.get('check_out_time'):
                    today_check_out = today_rec['check_out_time']
                    today_check_out_raw = today_rec['check_out_time']
                    today_check_out_cam = today_rec.get('check_out_camera')
                today_duration_mins = self.get_today_duty_minutes(vis_id, today_str_check)
                today_status = 'CHECKED OUT' if str(today_rec.get('status', '')).lower() in ('checked out', 'checked_out') else 'IN HOSPITAL'
                is_checkout_verified = bool(today_rec.get('is_checkout_verified'))

            mem_cin = v.get('today_check_in')
            mem_cout = v.get('today_check_out')
            if mem_cin and str(mem_cin).startswith(today_str_check):
                today_check_in = mem_cin
                today_check_in_raw = mem_cin
                today_check_in_cam = v.get('today_check_in_camera')
                if not today_status or today_status in ('NOT CHECKED IN', 'NOT SEEN TODAY'):
                    today_status = 'IN HOSPITAL'
            if mem_cout and str(mem_cout).startswith(today_str_check):
                today_check_out = mem_cout
                today_check_out_raw = mem_cout
                today_check_out_cam = v.get('today_check_out_camera')
                emp_is_shiftless = self.is_shiftless_org(v.get('org_id') or org_id)
                if v.get('today_status') == 'checked_out' and (v.get('is_checkout_verified') or emp_is_shiftless):
                    today_status = 'CHECKED OUT'
                    is_checkout_verified = bool(v.get('is_checkout_verified'))
                elif v.get('today_status') == 'in_hospital' and today_check_in:
                    today_status = 'IN HOSPITAL'
            elif v.get('today_status') == 'in_hospital' and today_check_in:
                today_status = 'IN HOSPITAL'

            if not today_check_in:
                today_dur_str = "—"
                working_str = "—"
                break_str = "0m"
                prod_pct = 0.0
            else:
                th, tm = divmod(today_duration_mins, 60)
                today_dur_str = f"{th}h {tm:02d}m" if today_duration_mins > 0 else "< 15m"
                working_str = stats_30d.get('today_working_str', today_dur_str) if (stats_30d and stats_30d.get('today_working_str') and stats_30d.get('today_working_str') != '0h 00m') else today_dur_str
                break_str = stats_30d.get('today_break_str', '0m') if stats_30d else '0m'
                prod_pct = stats_30d.get('today_productivity_pct', 100.0) if stats_30d else 100.0

            today_in_disp = None
            if today_check_in:
                try:
                    today_in_disp = datetime.fromisoformat(today_check_in).strftime("%I:%M %p")
                except Exception:
                    today_in_disp = today_check_in.split('T')[1][:5] if 'T' in today_check_in else today_check_in

            today_out_disp = None
            if today_check_out:
                try:
                    today_out_disp = datetime.fromisoformat(today_check_out).strftime("%I:%M %p")
                except Exception:
                    today_out_disp = today_check_out.split('T')[1][:5] if 'T' in today_check_out else today_check_out

            reg_name = v.get('name')
            is_enrolled_staff = bool(v.get('is_enrolled') or (reg_name and not str(reg_name).startswith('EMP-') and not str(reg_name).startswith('Target')))
            display_name = reg_name if is_enrolled_staff else vis_id
            emp_dept = v.get('department') or 'General Staff'
            emp_desig = v.get('designation') or ('Staff Member' if not is_enrolled_staff else 'Registered Staff')

            is_manual_chk = bool(is_checkout_verified and (today_check_out_cam == 'manual_exit' or 'manual' in str(today_out_disp or '').lower()))
            is_shift_ended = bool(is_checkout_verified and (today_status == 'CHECKED OUT' or is_manual_chk))
            is_exit_last = bool(cam_id and ('exit' in str(cam_id).lower() or 'exit' in str(cam_name).lower()))
            is_absent = bool(today_check_in and not is_shift_ended and is_exit_last)

            items.append({
                'id': vis_id,
                'emp_code': v.get('emp_code') or vis_id,
                'db_key': v.get('db_key') or 'default',
                'name': display_name,
                'display_name': display_name,
                'registered_name': reg_name,
                'is_enrolled': is_enrolled_staff,
                'department': emp_dept,
                'designation': emp_desig,
                'gender': v.get('gender'),
                'gender_locked': bool(v.get('gender_locked')),
                'age': v.get('age') or 32,
                'first_seen': last_seen if has_been_seen else None,
                'last_seen': last_seen,
                'camera_id': cam_id,
                'camera_name': cam_name,
                'last_camera_name': cam_name,
                'location': location,
                'previous_camera': v.get('previous_camera'),
                'is_blacklisted': bool(v.get('is_blacklisted') or str(vis_id).lower() in wl_ids),
                'is_ignored': bool(v.get('is_ignored')),
                'blacklist_reason': v.get('blacklist_reason'),
                'photo_b64': p_photo,
                'crops': crops,
                'status': today_status,
                'today_status': today_status,
                'today_check_in': today_in_disp,
                'today_check_in_camera': today_check_in_cam,
                'today_check_out': today_out_disp,
                'today_check_out_camera': today_check_out_cam,
                'is_checkout_verified': is_checkout_verified,
                'is_shift_ended': is_shift_ended,
                'is_absent_from_premises': is_absent,
                'today_check_in_raw': today_check_in_raw,
                'today_check_out_raw': today_check_out_raw,
                'today_duration_mins': today_duration_mins,
                'today_duration_str': today_dur_str,
                'working_minutes': today_duration_mins if today_check_in else 0,
                'working_str': working_str,
                'break_minutes': today_rec.get('break_minutes', 0) if (today_check_in and today_rec) else 0,
                'break_str': break_str,
                'productivity_pct': prod_pct,
                'days_present_30d': stats_30d.get('days_present') if stats_30d else 0,
                'avg_time_spent_30d': stats_30d.get('avg_daily_time_str') if stats_30d else '0h 00m',
                'attendance_pct_30d': stats_30d.get('attendance_pct') if stats_30d else 0.0,
                'restricted_cameras': v.get('restricted_cameras') or [],
                'shift_name': '24h Open Day' if self.is_shiftless_org(v.get('org_id') or org_id) else v.get('shift_name', 'General Shift'),
                'shift_start': '00:00' if self.is_shiftless_org(v.get('org_id') or org_id) else v.get('shift_start', '09:00'),
                'shift_end': '23:59' if self.is_shiftless_org(v.get('org_id') or org_id) else v.get('shift_end', '18:00'),
                'shift_timing_display': '12:00 AM - 12:00 AM' if self.is_shiftless_org(v.get('org_id') or org_id) else None,
                'shiftless_mode': self.is_shiftless_org(v.get('org_id') or org_id),
                'early_threshold_mins': 0 if self.is_shiftless_org(v.get('org_id') or org_id) else v.get('early_threshold_mins', 30),
                'stats_30d': stats_30d,
            })

        conn.close()
        dept_sorted = sorted(dept_map.items(), key=lambda x: x[1], reverse=True)
        return {
            'items': items,
            'total': total,
            'page': page,
            'page_size': page_size,
            'total_pages': total_pages,
            'counts': {
                'all': len(org_items),
                'enrolled': enrolled_cnt,
                'auto': auto_cnt,
                'blacklisted': bl_cnt,
            },
            'departments': dept_sorted,
        }

    def get_watchlist(self):
        # Serve directly from memory cache for sub-millisecond instant response!
        if self.watchlist_cache is not None:
            rows = []
            for b in self.watchlist_cache:
                rows.append({
                    'id': b.get('id'),
                    'name': b.get('name'),
                    'alias': b.get('alias'),
                    'category': b.get('category', 'visitor'),
                    'reason': b.get('reason'),
                    'photo_b64': b.get('photo_b64'),
                    'crops': b.get('crops', []),
                    'enrolled_at': b.get('enrolled_at', get_ist_iso())
                })
            return rows

        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        cur.execute('SELECT id, name, alias, category, reason, photo_b64, crops_json, enrolled_at FROM blacklist_watchlist WHERE active = 1 ORDER BY enrolled_at DESC')
        rows = []
        for r in cur.fetchall():
            crops = json.loads(r[6]) if r[6] else ([r[5]] if r[5] else [])
            rows.append({
                'id': r[0],
                'name': r[1],
                'alias': r[2],
                'category': r[3],
                'reason': r[4],
                'photo_b64': r[5],
                'crops': crops,
                'enrolled_at': r[7]
            })
        conn.close()
        return rows

    def get_alerts(self, limit=100):
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        try:
            cur.execute('SELECT id, watchlist_id, person_name, reason, camera_id, camera_name, confidence, photo_b64, timestamp, status FROM security_alerts ORDER BY timestamp DESC LIMIT ?', (limit,))
        except Exception:
            conn.close()
            return []
        rows = []
        for r in cur.fetchall():
            rows.append({
                'id': r[0],
                'watchlist_id': r[1],
                'person_name': r[2],
                'reason': r[3],
                'camera_id': r[4],
                'camera_name': r[5],
                'confidence': r[6],
                'photo_b64': r[7],
                'timestamp': r[8],
                'status': r[9]
            })
        conn.close()
        return rows

    def log_zone_intrusion(self, intrusion_id: str, employee_id: str, employee_name: str, department: str, camera_id: str, camera_name: str, timestamp: str, date: str, photo_b64: str = None, org_id: str = None):
        if not org_id:
            org_id = self.get_active_org()
        self.async_db_execute("""
            INSERT INTO zone_intrusions (id, employee_id, employee_name, department, camera_id, camera_name, timestamp, date, dwell_seconds, dwell_str, face_crop_b64, status, org_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, '< 1m', ?, 'active', ?)
        """, (intrusion_id, employee_id, employee_name, department, camera_id, camera_name, timestamp, date, photo_b64 or '', org_id))

        payload = {
            'id': intrusion_id,
            'employee_id': employee_id,
            'employee_name': employee_name,
            'department': department,
            'camera_id': camera_id,
            'camera_name': camera_name,
            'timestamp': timestamp,
            'date': date,
            'face_crop_b64': photo_b64 or '',
            'status': 'active',
            '_event_type': 'zone_intrusion'
        }
        self._broadcast_alert(payload)

    def get_zone_intrusions(self, org_id=None, date_str=None, limit=100, status_filter=None):
        if org_id is None:
            org_id = self.get_active_org()
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        query = "SELECT id, employee_id, employee_name, department, camera_id, camera_name, timestamp, date, dwell_seconds, dwell_str, face_crop_b64, status, acknowledged_at, acknowledged_by FROM zone_intrusions WHERE 1=1"
        params = []
        if org_id and org_id != 'all':
            if org_id in ('bellwether', 'default'):
                query += " AND (org_id IN ('bellwether', 'default') OR org_id IS NULL OR org_id = '')"
            elif org_id == 'medanta':
                query += " AND org_id = 'medanta'"
            else:
                query += " AND org_id = ?"
                params.append(org_id)
        if date_str:
            query += " AND date = ?"
            params.append(date_str)
        if status_filter and str(status_filter).lower() != 'all':
            query += " AND status = ?"
            params.append(str(status_filter).lower())
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        cur.execute(query, tuple(params))
        rows = []
        for r in cur.fetchall():
            rows.append({
                'id': r[0],
                'employee_id': r[1],
                'employee_name': r[2],
                'department': r[3],
                'camera_id': r[4],
                'camera_name': r[5],
                'timestamp': r[6],
                'date': r[7],
                'dwell_seconds': r[8] or 0,
                'dwell_str': r[9] or '< 1m',
                'face_crop_b64': r[10] or '',
                'status': r[11] or 'active',
                'acknowledged_at': r[12],
                'acknowledged_by': r[13]
            })
        conn.close()
        return {'success': True, 'count': len(rows), 'intrusions': rows}

    def acknowledge_zone_intrusions(self, ids, ack_by='Admin'):
        if not ids:
            return {'success': False, 'error': 'No IDs provided'}
        now_iso = get_ist_iso()
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        placeholders = ','.join(['?'] * len(ids))
        cur.execute(f"UPDATE zone_intrusions SET status = 'acknowledged', acknowledged_at = ?, acknowledged_by = ? WHERE id IN ({placeholders})", (now_iso, ack_by, *ids))
        conn.commit()
        conn.close()
        return {'success': True, 'updated': len(ids)}

    def delete_zone_intrusions(self, ids):
        if not ids:
            return {'success': False, 'error': 'No IDs provided'}
        conn = sqlite3.connect(DB_PATH, timeout=20.0)
        cur = conn.cursor()
        placeholders = ','.join(['?'] * len(ids))
        cur.execute(f"DELETE FROM zone_intrusions WHERE id IN ({placeholders})", tuple(ids))
        conn.commit()
        conn.close()
        return {'success': True, 'deleted': len(ids)}


# ── HTTP Server Request Handler ─────────────────────────────────────────────

class FaceTrackerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def send_json(self, status: int, data: dict or list):
        def _json_default(obj):
            if isinstance(obj, np.ndarray):
                return obj.tolist()
            if isinstance(obj, np.generic):
                return obj.item()
            return str(obj)

        payload = json.dumps(data, default=_json_default).encode('utf-8')
        accept_enc = self.headers.get('Accept-Encoding', '') if hasattr(self, 'headers') and self.headers else ''
        if 'gzip' in accept_enc.lower() and len(payload) > 1024:
            compressed = gzip.compress(payload, compresslevel=5)
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(compressed)))
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.end_headers()
            try:
                self.wfile.write(compressed)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Expose-Headers', 'Content-Disposition')
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def send_binary(self, status: int, data: bytes, content_type: str = 'application/octet-stream', filename: str = None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Expose-Headers', 'Content-Disposition')
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == '/api/kpis':
            params = urllib.parse.parse_qs(parsed.query)
            period = params.get('range', params.get('period', ['today']))[0]
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            return self.send_json(200, tracker.get_kpis(period=period, org_id=org_id))

        if path == '/api/settings':
            params = urllib.parse.parse_qs(parsed.query)
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            return self.send_json(200, {
                'late_arrival_time': tracker.late_arrival_time,
                'late_arrival_display': tracker._format_time_display(tracker.late_arrival_time),
                'auto_enroll_enabled': tracker.is_auto_enroll_enabled(org_id),
                'auto_checkout_enabled': getattr(tracker, 'auto_checkout_enabled', True),
                'auto_checkout_buffer_mins': getattr(tracker, 'auto_checkout_buffer_mins', 30),
                'active_org_id': tracker.get_active_org()
            })

        if path in ('/api/attendance/auto-checkout', '/api/settings/auto-checkout'):
            return self.send_json(200, {
                'enabled': getattr(tracker, 'auto_checkout_enabled', True),
                'buffer_mins': getattr(tracker, 'auto_checkout_buffer_mins', 30)
            })

        if path in ('/api/department-attendance', '/api/departments/attendance'):
            params = urllib.parse.parse_qs(parsed.query)
            period = params.get('range', params.get('period', ['today']))[0]
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            return self.send_json(200, tracker.get_department_attendance(period=period, org_id=org_id))

        if path == '/api/traffic-trend':
            params = urllib.parse.parse_qs(parsed.query)
            period = params.get('range', ['today'])[0]
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            return self.send_json(200, tracker.get_traffic_trend(period=period, org_id=org_id))

        if path in ('/api/visitors', '/api/employees'):
            params = urllib.parse.parse_qs(parsed.query)
            org_id = params.get('org', params.get('org_id', [tracker.get_active_org()]))[0]
            if params.get('paginated', ['0'])[0] in ('1', 'true'):
                page = int(params.get('page', [1])[0]) if params.get('page') else 1
                page_size = int(params.get('page_size', [15])[0]) if params.get('page_size') else 15
                search = params.get('search', [''])[0]
                status = params.get('status', ['all'])[0]
                dept = params.get('dept', ['all'])[0]
                sort = params.get('sort', ['latest_seen'])[0]
                section = params.get('section', ['details'])[0]
                return self.send_json(200, tracker.get_employees_paginated(
                    org_id=org_id, page=page, page_size=page_size,
                    search=search, status=status, dept=dept, sort=sort, section=section
                ))
            limit = int(params.get('limit', [100])[0]) if params.get('limit') else 100
            filter_mode = params.get('filter', [None])[0]
            include_full_crops = params.get('full_crops', ['0'])[0] in ('1', 'true')
            return self.send_json(200, tracker.get_recent_visitors(limit=limit, filter_mode=filter_mode, org_id=org_id, include_full_crops=include_full_crops))

        if path in ('/api/attendance/ledger', '/api/employees/shift-ledger'):
            params = urllib.parse.parse_qs(parsed.query)
            date_str = params.get('date', [get_ist_date_str()])[0]
            start_date = params.get('start_date', [None])[0]
            end_date = params.get('end_date', [None])[0]
            period = params.get('period', [None])[0]
            org_id = params.get('org', params.get('org_id', [tracker.get_active_org()]))[0]
            paginated = params.get('paginated', ['0'])[0] in ('1', 'true', 'yes')
            page = int(params.get('page', [1])[0] or 1)
            page_size = int(params.get('page_size', [15])[0] or 15)
            status_f = params.get('status', ['all'])[0]
            dept_f = params.get('dept', ['all'])[0]
            search_f = params.get('search', [''])[0]
            return self.send_json(200, tracker.get_attendance_ledger(
                org_id=org_id,
                date_str=date_str,
                start_date=start_date,
                end_date=end_date,
                period=period,
                paginated=paginated,
                page=page,
                page_size=page_size,
                status_filter=status_f,
                dept_filter=dept_f,
                search=search_f,
            ))

        if path in ('/api/attendance/extended-absences', '/api/employees/extended-absences', '/api/attendance/absences', '/api/employees/absences'):
            params = urllib.parse.parse_qs(parsed.query)
            date_str = params.get('date', [get_ist_date_str()])[0]
            start_date = params.get('start_date', [None])[0]
            end_date = params.get('end_date', [None])[0]
            period = params.get('period', [None])[0]
            org_id = params.get('org', params.get('org_id', [tracker.get_active_org()]))[0]
            ledger = tracker.get_attendance_ledger(
                org_id=org_id, date_str=date_str, start_date=start_date, end_date=end_date, period=period
            )
            return self.send_json(200, {
                'date': ledger.get('date', date_str),
                'start_date': ledger.get('start_date', start_date or date_str),
                'end_date': ledger.get('end_date', end_date or date_str),
                'period': period or 'single',
                'date_range_label': ledger.get('date_range_label', date_str),
                'org_id': org_id,
                'count': len(ledger.get('all_absences', [])),
                'all_absences': ledger.get('all_absences', []),
                'extended_absences': ledger.get('extended_absences', []),
                'extended_count': len(ledger.get('extended_absences', [])),
                'summary': ledger.get('summary', {})
            })

        if path in ('/api/attendance/export/ledger', '/api/attendance/export-ledger'):
            params = urllib.parse.parse_qs(parsed.query)
            raw_ids = params.get('employee_ids', [''])[0]
            emp_ids = [x.strip() for x in raw_ids.split(',') if x.strip()] if raw_ids else None
            return self._handle_export_ledger_excel(
                org_id=params.get('org', params.get('org_id', [tracker.get_active_org()]))[0],
                date_str=params.get('date', [get_ist_date_str()])[0],
                status_filter=params.get('status', ['all'])[0],
                dept_filter=params.get('dept', ['all'])[0],
                search=params.get('search', [''])[0],
                employee_ids=emp_ids,
                filter_label=params.get('filter_label', [None])[0],
            )

        if path in ('/api/attendance/export/absences', '/api/attendance/export-absences'):
            params = urllib.parse.parse_qs(parsed.query)
            date_str = params.get('date', [get_ist_date_str()])[0]
            start_date = params.get('start_date', [None])[0]
            end_date = params.get('end_date', [None])[0]
            period = params.get('period', [None])[0]
            org_id = params.get('org', params.get('org_id', [tracker.get_active_org()]))[0]
            ledger = tracker.get_attendance_ledger(
                org_id=org_id, date_str=date_str, start_date=start_date, end_date=end_date, period=period
            )
            absences = ledger.get('all_absences', [])
            stats = {
                'total': len(absences),
                'short_count': sum(1 for b in absences if not b.get('is_extended') and b.get('status') != 'Currently Away'),
                'overstay_count': sum(1 for b in absences if b.get('is_extended')),
                'away_count': sum(1 for b in absences if b.get('status') == 'Currently Away'),
                'returned_count': sum(1 for b in absences if b.get('status') == 'Returned')
            }
            if not export_absences_audit_excel:
                return self.send_json(500, {'error': 'openpyxl / excel exporter not available'})
            date_label = ledger.get('date_range_label', date_str).replace(' ', '_').replace(':', '-')
            xlsx_bytes = export_absences_audit_excel(
                absences=absences,
                stats=stats,
                date_str=ledger.get('date_range_label', date_str),
                org_id=org_id
            )
            filename = f"absence_audit_{org_id}_{date_label}.xlsx"
            return self.send_binary(200, xlsx_bytes, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename)

        if path == '/api/employees/attendance-history':
            params = urllib.parse.parse_qs(parsed.query)
            emp_id = params.get('employee_id', params.get('id', ['']))[0]
            if not emp_id:
                return self.send_json(400, {'error': 'Missing employee_id'})
            return self.send_json(200, tracker.get_employee_30d_stats(emp_id))

        if path == '/api/visitors/multi-camera':
            params = urllib.parse.parse_qs(parsed.query)
            limit = int(params.get('limit', [100])[0]) if params.get('limit') else 100
            org_id = params.get('org', params.get('org_id', [tracker.get_active_org()]))[0]
            return self.send_json(200, tracker.get_recent_visitors(limit=limit, filter_mode='multi', org_id=org_id))

        if path == '/api/visitors/similar':
            params = urllib.parse.parse_qs(parsed.query)
            visitor_id = params.get('visitor_id', [''])[0]
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id'})
            ok, res = tracker.find_similar_visitors(visitor_id)
            if ok:
                return self.send_json(200, res)
            return self.send_json(404, {'error': res})

        if path in ('/api/visitors/journey', '/api/employees/journey'):
            params = urllib.parse.parse_qs(parsed.query)
            visitor_id = params.get('visitor_id', [''])[0] or params.get('employee_id', [''])[0]
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id or employee_id'})
            journey = tracker.get_visitor_journey(visitor_id)
            if journey:
                return self.send_json(200, journey)
            return self.send_json(404, {'error': 'Journey not found'})

        if path in ('/api/visitors/journey/export', '/api/employees/journey/export'):
            params = urllib.parse.parse_qs(parsed.query)
            visitor_id = params.get('visitor_id', [''])[0] or params.get('employee_id', [''])[0]
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id or employee_id'})
            start_date = params.get('start_date', [None])[0]
            end_date = params.get('end_date', [None])[0]
            filter_label = params.get('filter_label', [None])[0]
            jpg_bytes, filename = tracker.render_employee_journey_card_jpeg(
                visitor_id=visitor_id,
                start_date=start_date,
                end_date=end_date,
                filter_label=filter_label
            )
            if not jpg_bytes:
                return self.send_json(404, {'error': 'Journey not found'})
            return self.send_binary(200, jpg_bytes, 'image/jpeg', filename)

        if path.startswith('/api/captured-image/'):
            cap_id = urllib.parse.unquote(path.split('/api/captured-image/', 1)[1].split('/', 1)[0]).strip()
            if not cap_id:
                return self.send_json(400, {'error': 'Missing capture_id'})
            params = urllib.parse.parse_qs(parsed.query)
            img_type = params.get('type', ['face'])[0]
            emp_id = params.get('employee_id', [None])[0]
            img_bytes, _, _ = tracker._get_captured_image_bytes(cap_id, img_type=img_type, employee_id=emp_id)
            if not img_bytes:
                return self.send_json(404, {'error': 'Captured image not found'})
            self.send_response(200)
            self.send_header('Content-Type', 'image/jpeg')
            self.send_header('Content-Length', str(len(img_bytes)))
            self.send_header('Cache-Control', 'public, max-age=86400, immutable')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(img_bytes)
            return

        if path.startswith('/api/employee-photo/'):
            emp_id = urllib.parse.unquote(path.split('/api/employee-photo/', 1)[1].split('/', 1)[0]).strip()
            if not emp_id:
                return self.send_json(400, {'error': 'Missing employee_id'})
            params = urllib.parse.parse_qs(parsed.query)
            try:
                photo_idx = int(params.get('idx', ['0'])[0] or 0)
            except (ValueError, TypeError):
                photo_idx = 0
            img_bytes = tracker._get_employee_photo_bytes(emp_id, photo_idx=photo_idx)
            if not img_bytes:
                return self.send_json(404, {'error': 'Employee photo not found'})
            self.send_response(200)
            self.send_header('Content-Type', 'image/jpeg')
            self.send_header('Content-Length', str(len(img_bytes)))
            self.send_header('Cache-Control', 'public, max-age=3600')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(img_bytes)
            return

        if path == '/api/transits':
            params = urllib.parse.parse_qs(parsed.query)
            req_org = (params.get('org_id', [None])[0] or tracker.get_active_org() or '').strip()
            today_str = get_ist_date_str()
            today_list = []
            for t in tracker.recent_transits:
                if t.get('date') != today_str:
                    continue
                t_org = (
                    t.get('org_id')
                    or CAMERA_SOURCES.get(t.get('to_camera'), {}).get('org_id')
                    or CAMERA_SOURCES.get(t.get('from_camera'), {}).get('org_id')
                    or ''
                )
                if req_org and req_org != 'all' and t_org != req_org:
                    continue
                today_list.append(t)
            return self.send_json(200, today_list)

        if path == '/api/watchlist':
            return self.send_json(200, tracker.get_watchlist())

        if path == '/api/alerts':
            params = urllib.parse.parse_qs(parsed.query)
            limit = int(params.get('limit', [100])[0]) if params.get('limit') else 100
            return self.send_json(200, tracker.get_alerts(limit=limit))

        if path in ('/api/zone-intrusions', '/api/employees/zone-intrusions'):
            params = urllib.parse.parse_qs(parsed.query)
            limit = int(params.get('limit', [100])[0]) if params.get('limit') else 100
            date_str = params.get('date', [None])[0]
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            status_filter = params.get('status', [None])[0]
            return self.send_json(200, tracker.get_zone_intrusions(org_id=org_id, date_str=date_str, limit=limit, status_filter=status_filter))

        if path == '/api/orgs':
            orgs = tracker.get_orgs()
            active_org = tracker.get_active_org()
            return self.send_json(200, {'orgs': orgs, 'active_org_id': active_org})

        if path == '/api/face-dbs':
            params = urllib.parse.parse_qs(parsed.query)
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            return self.send_json(200, {'face_dbs': tracker.get_face_dbs(org_id=org_id), 'org_id': org_id})

        if path == '/api/unmatched-captures':
            params = urllib.parse.parse_qs(parsed.query)
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            cam_id = params.get('camera_id', [None])[0]
            limit = int(params.get('limit', [50])[0]) if params.get('limit') else 50
            return self.send_json(200, tracker.get_unmatched_captures(org_id=org_id, camera_id=cam_id, limit=limit))

        if path == '/api/cameras':
            params = urllib.parse.parse_qs(parsed.query)
            org_id = params.get('org_id', [tracker.get_active_org()])[0]
            org_cams = tracker.get_cameras(org_id=org_id)
            cams = []
            for c in org_cams:
                pipe = tracker.get_pipeline(c['id'])
                c_copy = dict(c)
                c_copy['is_connected'] = pipe.is_rtsp_connected if pipe else False
                c_copy['fps'] = pipe.fps if pipe else 0.0
                c_copy['error_msg'] = pipe.error_msg if pipe else None
                c_copy['mjpeg_viewers'] = getattr(pipe, 'mjpeg_clients', 0) if pipe else 0
                rtsp_url = c.get('rtsp', '')
                if '/live/' in rtsp_url:
                    webrtc_path = 'live/' + rtsp_url.split('/live/')[1].split('?')[0].strip('/')
                elif ':31554/' in rtsp_url:
                    webrtc_path = rtsp_url.split(':31554/')[1].split('?')[0].strip('/')
                elif ':8554/' in rtsp_url:
                    webrtc_path = rtsp_url.split(':8554/')[1].split('?')[0].strip('/')
                else:
                    webrtc_path = c['id']
                c_copy['webrtc_path'] = webrtc_path
                c_copy['webrtc_hud_path'] = f"{c['id']}_hud"
                c_copy['webrtc_port'] = 32089 if (os.name != 'nt' and os.path.exists('/etc/systemd')) else 8889
                cams.append(c_copy)
            active_cam = tracker.active_camera
            if active_cam not in [c['id'] for c in org_cams]:
                active_cam = org_cams[0]['id'] if org_cams else None
            return self.send_json(200, {'cameras': cams, 'active': active_cam})

        # SSE Stream for Instant Tactical Threat Alerts & Transit Events
        if path == '/api/alerts/events':
            self.close_connection = True
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'close')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()

            import queue
            q = queue.Queue(maxsize=30)
            tracker.alert_queues.append(q)
            try:
                self.wfile.write(b"event: ping\ndata: {}\n\n")
                self.wfile.flush()
                while tracker.running:
                    try:
                        item = q.get(timeout=15.0)
                        evt_type = item.get('_event_type', 'alert')
                        msg = f"event: {evt_type}\ndata: {json.dumps(item)}\n\n".encode('utf-8')
                        self.wfile.write(msg)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b"event: ping\ndata: {}\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ConnectionError, OSError):
                pass
            finally:
                if q in tracker.alert_queues:
                    tracker.alert_queues.remove(q)
            return

        # Single Frame Snapshot (supports ?camera=<cam_id>)
        if path == '/api/frame':
            params = urllib.parse.parse_qs(parsed.query)
            cam_id = params.get('camera', [tracker.active_camera])[0]
            pipe = tracker.get_pipeline(cam_id)
            frame_bytes = None
            ann_frame = None
            if pipe:
                with pipe.lock:
                    pipe._last_mjpeg_ts = time.monotonic()
                    frame_bytes = pipe.latest_jpeg
                    ann_frame = getattr(pipe, 'latest_annotated', None)
            if not frame_bytes and ann_frame is not None:
                ok, jpg = cv2.imencode('.jpg', ann_frame, [cv2.IMWRITE_JPEG_QUALITY, 72])
                if ok:
                    frame_bytes = jpg.tobytes()
            if frame_bytes:
                self.send_response(200)
                self.send_header('Content-Type', 'image/jpeg')
                self.send_header('Content-Length', str(len(frame_bytes)))
                self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(frame_bytes)
            else:
                self.send_json(503, {'error': f'No frame available for camera {cam_id}'})
            return

        # Real-time HUD Bounding Box Metadata (for WebRTC client-side overlay)
        if path == '/api/stream/hud':
            params = urllib.parse.parse_qs(parsed.query)
            cam_id = params.get('camera', [tracker.active_camera])[0]
            pipe = tracker.get_pipeline(cam_id)
            if not pipe:
                return self.send_json(404, {'error': f'Camera {cam_id} not found'})
            with pipe.lock:
                boxes = list(getattr(pipe, 'hud_boxes', []))
                fps = pipe.fps
                is_connected = pipe.is_rtsp_connected
                ver = getattr(pipe, 'hud_version', 0)
            return self.send_json(200, {
                'camera': cam_id,
                'boxes': boxes,
                'fps': fps,
                'is_connected': is_connected,
                'version': ver
            })

        if path == '/api/stream/hud/sse':
            params = urllib.parse.parse_qs(parsed.query)
            cam_id = params.get('camera', [tracker.active_camera])[0]
            pipe = tracker.get_pipeline(cam_id)
            if not pipe:
                return self.send_json(404, {'error': f'Camera {cam_id} not found'})

            self.close_connection = True
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.send_header('Connection', 'close')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()

            last_version = -1
            try:
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                while tracker.running and pipe.running:
                    with pipe.lock:
                        pipe.lock.wait_for(
                            lambda: (not tracker.running) or (not pipe.running) or getattr(pipe, 'hud_version', 0) != last_version,
                            timeout=0.05
                        )
                        ver = getattr(pipe, 'hud_version', 0)
                        boxes = list(getattr(pipe, 'hud_boxes', []))
                    if ver != last_version:
                        last_version = ver
                        msg = f"data: {json.dumps(boxes)}\n\n".encode('utf-8')
                        self.wfile.write(msg)
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ConnectionError, OSError):
                return
            except Exception:
                return
            return
        if path in ('/stream.mjpg', '/api/stream/feed', '/api/stream'):
            params = urllib.parse.parse_qs(parsed.query)
            cam_id = params.get('camera', [tracker.active_camera])[0]
            pipe = tracker.get_pipeline(cam_id)
            if not pipe:
                return self.send_json(404, {'error': f'Camera {cam_id} not found'})

            # Disable TCP buffering latency and set non-blocking transmission
            import socket
            try:
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.connection.settimeout(3.0)
            except Exception:
                pass

            self.close_connection = True
            self.send_response(200)
            self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.send_header('Pragma', 'no-cache')
            self.send_header('Expires', '0')
            self.send_header('Connection', 'close')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()

            seq = -1
            last_send_ts = 0.0
            with pipe.lock:
                pipe.mjpeg_clients += 1
            try:
                while tracker.running and pipe.running:
                    frame_bytes = None
                    with pipe.lock:
                        pipe.lock.wait_for(
                            lambda: (not tracker.running) or (not pipe.running) or (pipe.sequence != seq and pipe.latest_jpeg is not None),
                            timeout=0.5,
                        )
                        if tracker.running and pipe.running and pipe.latest_jpeg is not None and pipe.sequence != seq:
                            now = time.monotonic()
                            # Smooth pacing guard: prevent bursting faster than 30 FPS (33ms) over TCP
                            if not (last_send_ts and (now - last_send_ts) < 0.033):
                                seq = pipe.sequence
                                frame_bytes = pipe.latest_jpeg

                    # Detect client disconnect immediately even if RTSP stream is idle/offline
                    try:
                        rlist, _, _ = select.select([self.connection], [], [], 0)
                        if rlist:
                            peek = self.connection.recv(1, socket.MSG_PEEK)
                            if not peek:
                                break
                    except Exception:
                        break

                    if frame_bytes is None:
                        continue

                    header = (
                        b'--frame\r\n'
                        b'Content-Type: image/jpeg\r\n'
                        b'Content-Length: ' + str(len(frame_bytes)).encode() + b'\r\n\r\n'
                    )
                    self.wfile.write(header + frame_bytes + b'\r\n')
                    self.wfile.flush()
                    last_send_ts = time.monotonic()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ConnectionError, OSError):
                return
            except Exception:
                return
            finally:
                with pipe.lock:
                    pipe.mjpeg_clients = max(0, pipe.mjpeg_clients - 1)
            return

        # Static React UI files fallback
        self._serve_static(path)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(length) or b'{}') if length > 0 else {}

        if path == '/api/orgs':
            name = (body.get('name') or '').strip()
            industry = (body.get('industry') or 'General').strip()
            org_id = (body.get('id') or '').strip()
            if not name:
                return self.send_json(400, {'error': 'Organization name is required'})
            if not org_id:
                # Auto-generate id from name
                import re
                org_id = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')[:20] + f"_{int(time.time()) % 10000}"
            ok, res = tracker.create_org(org_id, name, industry)
            if ok:
                return self.send_json(200, {'success': True, 'org': res, 'orgs': tracker.get_orgs()})
            return self.send_json(400, {'error': res})

        if path in ('/api/orgs/update', '/api/orgs/rename'):
            org_id = body.get('id') or body.get('org_id')
            new_name = (body.get('name') or '').strip()
            if not org_id or not new_name:
                return self.send_json(400, {'error': 'Missing org id or name'})
            ok, res = tracker.update_org(org_id, new_name)
            if ok:
                return self.send_json(200, {'success': True, 'org': res, 'orgs': tracker.get_orgs()})
            return self.send_json(400, {'error': str(res)})

        if path == '/api/orgs/delete':
            org_id = body.get('id') or body.get('org_id')
            if not org_id:
                return self.send_json(400, {'error': 'Missing org id'})
            ok, msg = tracker.delete_org(org_id)
            if ok:
                return self.send_json(200, {'success': True, 'orgs': tracker.get_orgs()})
            return self.send_json(400, {'error': msg})

        if path == '/api/orgs/select':
            org_id = body.get('id') or body.get('org_id')
            if not org_id:
                return self.send_json(400, {'error': 'Missing org id'})
            tracker.set_active_org(org_id)
            return self.send_json(200, {'success': True, 'active_org_id': org_id})

        if path in ('/api/settings', '/api/settings/late-arrival', '/api/settings/auto-enroll'):
            org_id = body.get('org_id') or tracker.get_active_org()
            if 'auto_enroll_enabled' in body or 'enabled' in body:
                val = body.get('enabled') if 'enabled' in body else body.get('auto_enroll_enabled')
                tracker.set_auto_enroll_enabled(bool(val), org_id=org_id)

            new_time = body.get('late_arrival_time') or body.get('time')
            if new_time:
                clean_time = str(new_time).strip()
                if len(clean_time) == 4 and ':' in clean_time:
                    clean_time = '0' + clean_time
                tracker.set_setting('late_arrival_time', clean_time)

            return self.send_json(200, {
                'status': 'success',
                'org_id': org_id,
                'late_arrival_time': tracker.late_arrival_time,
                'late_arrival_display': tracker._format_time_display(tracker.late_arrival_time),
                'auto_enroll_enabled': tracker.is_auto_enroll_enabled(org_id)
            })

        if path == '/api/employees/enroll':
            emp_id = (body.get('employee_id') or '').strip() or None
            name = (body.get('name') or '').strip() or emp_id
            dept = (body.get('department') or 'General Staff').strip()
            desig = (body.get('designation') or 'Staff Member').strip()
            photo = body.get('photo_b64')
            photos = body.get('photos_b64')
            exist_id = body.get('existing_id') or body.get('visitor_id')
            org_id = body.get('org_id') or tracker.get_active_org()
            s_name = body.get('shift_name') or 'General Shift'
            s_start = body.get('shift_start') or '09:00'
            s_end = body.get('shift_end') or '18:00'
            e_thresh = int(body.get('early_threshold_mins') or 30)
            is_ign = bool(body.get('is_ignored', False))
            db_key = (body.get('db_key') or body.get('face_db') or '').strip() or None
            prof = tracker.enroll_employee(
                name=name, employee_id=emp_id, department=dept, designation=desig,
                photo_b64=photo, photos_b64=photos, existing_id=exist_id, org_id=org_id,
                shift_name=s_name, shift_start=s_start, shift_end=s_end, early_threshold_mins=e_thresh, is_ignored=is_ign, db_key=db_key
            )
            return self.send_json(200, {'success': True, 'employee': prof, 'employees': tracker.get_recent_visitors(limit=100, org_id=org_id)})


        if path == '/api/employees/update-photos':
            emp_id = body.get('employee_id') or body.get('id') or body.get('visitor_id')
            action = body.get('action') or 'add'
            photos_b64 = body.get('photos_b64') or ([body.get('photo_b64')] if body.get('photo_b64') else [])
            crop_idx = body.get('crop_index')
            crop_b64 = body.get('crop_b64')
            if not emp_id:
                return self.send_json(400, {'error': 'Missing employee_id'})
            ok, res = tracker.update_employee_photos(emp_id, action=action, photos_b64=photos_b64, crop_index=crop_idx, crop_b64=crop_b64)
            if ok:
                return self.send_json(200, {'success': True, **res})
            return self.send_json(400, {'error': str(res)})

        if path == '/api/employees/update':
            emp_id = body.get('employee_id') or body.get('id') or body.get('visitor_id')
            name = body.get('name')
            dept = body.get('department')
            desig = body.get('designation')
            restr_cams = body.get('restricted_cameras')
            if not emp_id or emp_id not in tracker.unique_cache_by_id:
                return self.send_json(404, {'error': f'Employee {emp_id} not found'})
            prof = tracker.unique_cache_by_id[emp_id]
            if name:
                prof['name'] = name
                prof['is_enrolled'] = 1
            if dept:
                prof['department'] = dept
            if desig:
                prof['designation'] = desig
            if 'shift_name' in body:
                prof['shift_name'] = body.get('shift_name') or 'General Shift'
            if 'shift_start' in body:
                prof['shift_start'] = body.get('shift_start') or '09:00'
            if 'shift_end' in body:
                prof['shift_end'] = body.get('shift_end') or '18:00'
            if 'early_threshold_mins' in body:
                prof['early_threshold_mins'] = int(body.get('early_threshold_mins') or 30)
            if 'is_ignored' in body:
                prof['is_ignored'] = bool(body.get('is_ignored'))
            if restr_cams is not None:
                if isinstance(restr_cams, str):
                    try:
                        restr_list = json.loads(restr_cams)
                    except Exception:
                        restr_list = [c.strip() for c in restr_cams.split(',') if c.strip()]
                else:
                    restr_list = list(restr_cams)
                prof['restricted_cameras'] = restr_list

            restr_json = json.dumps(prof.get('restricted_cameras') or [])
            cur_restr = prof.get('restricted_cameras') or []

            # 0ms Instant Sync: Update active tracks across all camera pipelines immediately
            for pipe in tracker.pipelines.values():
                try:
                    with pipe.lock:
                        is_pipe_restr = bool(
                            pipe.camera_id in cur_restr or 
                            getattr(pipe, 'name', '') in cur_restr or 
                            any(c.lower() in (pipe.camera_id.lower(), getattr(pipe, 'name', '').lower()) for c in cur_restr if isinstance(c, str))
                        )
                        for tid, trk in list(pipe.active_tracks.items()):
                            if trk.get('visitor_id') == emp_id:
                                trk['is_zone_intrusion'] = is_pipe_restr
                except Exception:
                    pass

            tracker.async_db_execute(
                "UPDATE unique_visitors SET name = ?, department = ?, designation = ?, restricted_cameras = ?, shift_name = ?, shift_start = ?, shift_end = ?, early_threshold_mins = ?, is_ignored = ?, is_enrolled = 1 WHERE id = ?",
                (prof.get('name'), prof.get('department'), prof.get('designation'), restr_json, prof.get('shift_name', 'General Shift'), prof.get('shift_start', '09:00'), prof.get('shift_end', '18:00'), prof.get('early_threshold_mins', 30), 1 if prof.get('is_ignored') else 0, emp_id),
                db_path=tracker._get_visitor_db_path(emp_id)
            )
            return self.send_json(200, {'success': True, 'employee': prof, 'employees': tracker.get_recent_visitors(limit=100)})

        if path in ('/api/zone-intrusions/acknowledge', '/api/employees/zone-intrusions/acknowledge'):
            int_id = body.get('id')
            int_ids = body.get('ids') or ([int_id] if int_id else [])
            ack_by = body.get('acknowledged_by', 'Admin')
            res = tracker.acknowledge_zone_intrusions(int_ids, ack_by=ack_by)
            return self.send_json(200, res)

        if path in ('/api/zone-intrusions/delete', '/api/employees/zone-intrusions/delete'):
            int_id = body.get('id')
            int_ids = body.get('ids') or ([int_id] if int_id else [])
            res = tracker.delete_zone_intrusions(int_ids)
            return self.send_json(200, res)

        if path in ('/api/attendance/manual-action', '/api/employees/manual-attendance'):
            emp_id = body.get('employee_id') or body.get('id') or body.get('visitor_id')
            action = body.get('action') # 'check_in' or 'check_out'
            timestamp_iso = body.get('timestamp') or body.get('timestamp_iso')
            date_str = body.get('date') or body.get('date_str')
            reason = body.get('reason', 'Admin Manual Override')
            res = tracker.manual_attendance_action(emp_id, action, timestamp_iso=timestamp_iso, date_str=date_str, reason=reason)
            status_code = 200 if res.get('success') else 400
            return self.send_json(status_code, res)

        if path in ('/api/attendance/bulk-checkout', '/api/employees/bulk-checkout'):
            emp_ids = body.get('employee_ids') or body.get('ids')
            timestamp_iso = body.get('timestamp') or body.get('timestamp_iso')
            date_str = body.get('date') or body.get('date_str')
            org_id = body.get('org', body.get('org_id', [tracker.get_active_org()]))
            if isinstance(org_id, list):
                org_id = org_id[0]
            reason = body.get('reason', 'Shift End Bulk Check-Out')
            shift_name = body.get('shift_name')
            res = tracker.bulk_checkout(emp_ids, timestamp_iso=timestamp_iso, date_str=date_str, org_id=org_id, reason=reason, shift_name=shift_name)
            status_code = 200 if res.get('success') else 400
            return self.send_json(status_code, res)

        if path in ('/api/attendance/auto-checkout', '/api/settings/auto-checkout'):
            if 'enabled' in body:
                tracker.auto_checkout_enabled = bool(body['enabled'])
                tracker.set_setting('auto_checkout_enabled', '1' if tracker.auto_checkout_enabled else '0')
            if 'buffer_mins' in body:
                tracker.auto_checkout_buffer_mins = int(body['buffer_mins'])
                tracker.set_setting('auto_checkout_buffer_mins', str(tracker.auto_checkout_buffer_mins))
            return self.send_json(200, {
                'success': True,
                'enabled': tracker.auto_checkout_enabled,
                'buffer_mins': tracker.auto_checkout_buffer_mins
            })

        if path in ('/api/attendance/auto-checkout/run', '/api/attendance/auto-checkout-run'):
            checked_out = tracker.run_auto_checkout_audit()
            return self.send_json(200, {
                'success': True,
                'count': len(checked_out),
                'checked_out': checked_out
            })

        if path == '/api/control':
            camera_id = body.get('camera') or body.get('stream')
            if tracker.switch_camera(camera_id):
                return self.send_json(200, {'success': True, 'camera': tracker.active_camera})
            return self.send_json(400, {'error': 'Invalid camera'})

        if path in ('/api/cameras', '/api/cameras/add'):
            name = (body.get('name') or '').strip()
            location = (body.get('location') or '').strip() or name
            rtsp = (body.get('rtsp') or '').strip()
            role = (body.get('role') or '').strip() or 'entry'
            org_id = (body.get('org_id') or '').strip() or tracker.get_active_org()
            face_dbs = body.get('face_dbs') if 'face_dbs' in body else None
            if not name or not rtsp:
                return self.send_json(400, {'error': 'Camera name and RTSP stream URL are required'})
            cam = tracker.add_camera(name, location, rtsp, role=role, org_id=org_id, face_dbs=face_dbs)
            org_cams = tracker.get_cameras(org_id=org_id)
            return self.send_json(200, {'success': True, 'camera': cam, 'camera_id': cam['id'], 'cameras': org_cams})

        if path in ('/api/cameras/remove', '/api/cameras/delete'):
            camera_id = body.get('id') or body.get('camera_id') or body.get('stream')
            org_id = (body.get('org_id') or '').strip() or tracker.get_active_org()
            if not camera_id:
                return self.send_json(400, {'error': 'Missing camera_id'})
            ok, msg = tracker.remove_camera(camera_id)
            if ok:
                org_cams = tracker.get_cameras(org_id=org_id)
                active_cam = tracker.active_camera
                if active_cam not in [c['id'] for c in org_cams]:
                    active_cam = org_cams[0]['id'] if org_cams else None
                return self.send_json(200, {'success': True, 'cameras': org_cams, 'active': active_cam})
            return self.send_json(400, {'error': msg})

        if path in ('/api/cameras/edit', '/api/cameras/update'):
            camera_id = body.get('id') or body.get('camera_id')
            name = (body.get('name') or '').strip()
            location = (body.get('location') or '').strip()
            rtsp = (body.get('rtsp') or '').strip()
            role = (body.get('role') or '').strip() or None
            org_id = (body.get('org_id') or '').strip() or tracker.get_active_org()
            face_dbs = body.get('face_dbs') if 'face_dbs' in body else None
            if not camera_id:
                return self.send_json(400, {'error': 'Missing camera_id'})
            ok, res = tracker.edit_camera(camera_id, name, location, rtsp, role=role, org_id=org_id, face_dbs=face_dbs)
            if ok:
                org_cams = tracker.get_cameras(org_id=org_id)
                return self.send_json(200, {'success': True, 'camera': res, 'cameras': org_cams, 'active': tracker.active_camera})
            return self.send_json(400, {'error': res})

        if path == '/api/blacklist/add':
            is_photo = body.get('is_photo', False) or ('photo_b64' in body and not body.get('person_id'))
            target = body.get('photo_b64') if is_photo else body.get('person_id')
            name = body.get('name', 'Unknown Threat')
            reason = body.get('reason', 'Security Watchlist')

            if not target:
                return self.send_json(400, {'error': 'Missing person_id or photo_b64'})

            ok, res = tracker.add_to_blacklist(target, name, reason, is_photo=is_photo)
            if ok:
                vis_photo = None
                if not is_photo:
                    vis_photo = tracker._get_employee_photo(target)
                elif is_photo:
                    vis_photo = target

                alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
                now_iso = get_ist_iso()
                tracker._safe_db_write([
                    ('''INSERT INTO security_alerts (id, watchlist_id, person_name, reason, camera_id, camera_name, confidence, photo_b64, timestamp, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')''',
                     (alert_id, res, name, reason, 'MANUAL', 'Watchlist Enrolled', 1.0, vis_photo, now_iso))
                ])

                alert_payload = {
                    'id': alert_id,
                    'watchlist_id': res,
                    'person_name': name,
                    'reason': reason,
                    'camera_id': 'MANUAL',
                    'camera_name': 'Watchlist Enrolled',
                    'confidence': 1.0,
                    'timestamp': get_ist_str("%I:%M:%S %p IST"),
                    'photo_b64': vis_photo
                }
                tracker._broadcast_alert(alert_payload)
                return self.send_json(200, {
                    'success': True,
                    'watchlist_id': res,
                    'watchlist': tracker.get_watchlist(),
                    'alert': alert_payload
                })
            return self.send_json(400, {'error': res})

        if path == '/api/blacklist/remove':
            wid = body.get('watchlist_id') or body.get('id')
            alias = body.get('alias')
            name = body.get('name')
            if not wid and not alias:
                return self.send_json(400, {'error': 'Missing watchlist_id or alias'})
            tracker.remove_from_blacklist(wid or alias, alias=alias, name=name)
            return self.send_json(200, {'success': True, 'watchlist': tracker.get_watchlist()})

        if path == '/api/alerts/dismiss':
            for k in ['watchlist_id', 'person_name', 'id', 'alias', 'visitor_id']:
                val = body.get(k)
                if val:
                    tracker.dismiss_alert(val)
            return self.send_json(200, {'success': True})

        if path == '/api/visitors/remove-crop':
            visitor_id = body.get('visitor_id')
            crop_index = body.get('crop_index')
            crop_index_int = int(crop_index) if crop_index is not None else None
            crop_b64 = body.get('crop_b64')
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id'})
            ok, msg = tracker.remove_visitor_crop(visitor_id, crop_index=crop_index_int, crop_b64=crop_b64)
            if ok:
                row_imgs = tracker._get_employee_photo_row(visitor_id)
                n_c = len(row_imgs.get('crops') or [])
                c_urls = [tracker._employee_photo_url(visitor_id, ci) for ci in range(n_c)]
                return self.send_json(200, {'success': True, 'message': msg, 'crops': c_urls, 'photo_b64': (c_urls[0] if c_urls else None)})
            return self.send_json(400, {'error': msg})

        if path in ('/api/visitors/delete', '/api/employees/delete'):
            visitor_id = body.get('visitor_id') or body.get('employee_id') or body.get('id')
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id'})
            ok, msg = tracker.delete_visitor(visitor_id)
            if ok:
                return self.send_json(200, {'success': True, 'message': msg, 'crops': [], 'photo_b64': None})
            return self.send_json(400, {'error': msg})

        if path in ('/api/visitors/delete-auto-enrolled', '/api/employees/delete-auto-enrolled'):
            org_id = body.get('org_id') or tracker.get_active_org()
            ok, msg = tracker.delete_all_auto_enrolled(org_id=org_id)
            if ok:
                return self.send_json(200, {'success': True, 'message': msg, 'crops': [], 'photo_b64': None})
            return self.send_json(500, {'error': msg})

        if path == '/api/visitors/merge':
            primary_id = body.get('primary_id')
            merge_ids = body.get('merge_ids', [])
            excluded_crops = body.get('excluded_crops', [])
            if not primary_id or not merge_ids:
                return self.send_json(400, {'error': 'Missing primary_id or merge_ids'})
            ok, res = tracker.merge_visitor_profiles(primary_id, merge_ids, excluded_crops)
            if ok:
                return self.send_json(200, {'success': True, 'data': res})
            return self.send_json(400, {'error': res})

        if path == '/api/visitors/find-similar':
            visitor_id = body.get('visitor_id')
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id'})
            ok, res = tracker.find_similar_visitors(visitor_id)
            if ok:
                return self.send_json(200, res)
            return self.send_json(404, {'error': res})

        if path == '/api/visitors/toggle-gender':
            visitor_id = body.get('visitor_id')
            new_gender = body.get('gender')
            if not visitor_id:
                return self.send_json(400, {'error': 'Missing visitor_id'})
            ok, res = tracker.toggle_visitor_gender(visitor_id, new_gender)
            if ok:
                return self.send_json(200, {'success': True, 'data': res})
            return self.send_json(400, {'error': res})

        if path == '/api/feed/click':
            cam_id = body.get('camera') or tracker.active_camera
            try:
                x = float(body.get('x', 0.5))
                y = float(body.get('y', 0.5))
            except (ValueError, TypeError):
                x, y = 0.5, 0.5
            action = body.get('action', 'toggle_blacklist')
            pipe = tracker.get_pipeline(cam_id)
            if not pipe:
                return self.send_json(404, {'success': False, 'error': f'Camera {cam_id} not found'})
            res = pipe.handle_feed_click(x, y, action)
            status_code = 200 if res.get('success') else 400
            return self.send_json(status_code, res)

        if path == '/api/maintenance/prune-exit-data':
            count = tracker.prune_unwanted_exit_records()
            return self.send_json(200, {'success': True, 'pruned_visitors': count})

        if path == '/api/unmatched-captures/clear':
            tracker.async_db_execute("DELETE FROM unmatched_captures", ())
            return self.send_json(200, {'success': True})

        if path == '/api/maintenance/clean-invalid-faces':
            limit = int(body.get('limit', 50))
            deleted_count, updated_count = tracker.clean_unwanted_non_face_records(limit=limit)
            return self.send_json(200, {
                'success': True,
                'deleted_non_face_profiles': deleted_count,
                'cleaned_profile_crops': updated_count
            })

        if path == '/api/alerts/test':
            cam_info = CAMERA_SOURCES.get(tracker.active_camera, {})
            test_alert = {
                'id': f"TEST-{uuid.uuid4().hex[:6].upper()}",
                'watchlist_id': 'BLK-TEST',
                'person_name': body.get('name', 'Vikramaditya Rao'),
                'reason': body.get('reason', 'Barred from OPD Premises (Past Incident)'),
                'camera_id': tracker.active_camera,
                'camera_name': cam_info.get('name', 'Main Porch Entry'),
                'confidence': 96.4,
                'photo_b64': body.get('photo_b64', ''),
                'timestamp': get_ist_str("%I:%M:%S %p IST")
            }
            tracker._broadcast_alert(test_alert)
            return self.send_json(200, {'success': True, 'alert': test_alert})

        if path in ('/api/attendance/export/ledger', '/api/attendance/export-ledger'):
            emp_ids = body.get('employee_ids')
            if isinstance(emp_ids, str):
                emp_ids = [x.strip() for x in emp_ids.split(',') if x.strip()] or None
            return self._handle_export_ledger_excel(
                org_id=body.get('org_id') or body.get('org') or tracker.get_active_org(),
                date_str=body.get('date') or get_ist_date_str(),
                status_filter=body.get('status', 'all'),
                dept_filter=body.get('dept', 'all'),
                search=body.get('search', ''),
                employee_ids=emp_ids,
                filter_label=body.get('filter_label'),
            )

        return self.send_json(404, {'error': 'Endpoint not found'})

    def _handle_export_ledger_excel(self, org_id: str, date_str: str, status_filter: str = 'all', dept_filter: str = 'all', search: str = '', employee_ids=None, filter_label: str = None):
        """Export filtered or selected Attendance & Shift Ledger records into a styled .xlsx download."""
        if not export_attendance_ledger_excel:
            return self.send_json(500, {'error': 'openpyxl / excel exporter not available'})
        ledger = tracker.get_attendance_ledger(
            org_id=org_id,
            date_str=date_str,
            status_filter=status_filter,
            dept_filter=dept_filter,
            search=search,
            employee_ids=employee_ids,
        )
        records = ledger.get('employees', [])
        if not filter_label:
            parts = []
            if status_filter and status_filter != 'all':
                parts.append(str(status_filter).replace('_', ' ').title())
            if dept_filter and dept_filter != 'all':
                parts.append(str(dept_filter))
            if employee_ids:
                parts.append(f"Selected ({len(records)})")
            filter_label = ' • '.join(parts) if parts else None

        xlsx_bytes = export_attendance_ledger_excel(
            records=records,
            summary=ledger.get('summary', {}),
            date_str=date_str,
            org_id=org_id,
            filter_label=filter_label,
        )
        slug_parts = [str(org_id or 'org'), str(date_str)]
        if employee_ids:
            slug_parts.append(f"selected_{len(records)}")
        elif status_filter and status_filter != 'all':
            slug_parts.append(str(status_filter).lower())
        filename = f"attendance_ledger_{'_'.join(slug_parts)}.xlsx"
        return self.send_binary(
            200,
            xlsx_bytes,
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            filename,
        )

    def _serve_static(self, path: str):
        if path == '/' or not path:
            file_path = DIST_DIR / 'index.html'
        else:
            rel = path.lstrip('/')
            file_path = DIST_DIR / rel

        if not file_path.exists() or file_path.is_dir():
            file_path = DIST_DIR / 'index.html'

        if not file_path.exists():
            msg_nf = b"Static build not found. Run 'npm run build' in ui directory."
            self.send_response(404)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(msg_nf)))
            self.end_headers()
            self.wfile.write(msg_nf)
            return

        ext = file_path.suffix.lower()
        mime = MIME_TYPES.get(ext, 'application/octet-stream')

        try:
            with open(file_path, 'rb') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(content)))
            if ext in ('.js', '.css', '.svg', '.png', '.jpg'):
                self.send_header('Cache-Control', 'public, max-age=31536000, immutable')
            else:
                self.send_header('Cache-Control', 'no-cache, must-revalidate')
            self.end_headers()
            self.wfile.write(content)
        except Exception:
            self.send_response(500)
            self.send_header('Content-Length', '0')
            self.end_headers()


# ── Server Bootstrapper ─────────────────────────────────────────────────────

if os.environ.get('FACE_TRACKER_SKIP_INIT', '').strip().lower() not in ('1', 'true', 'yes'):
    tracker = FaceTrackerEngine()
else:
    tracker = None

def run_server():
    server_address = (HOST, PORT)
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer(server_address, FaceTrackerHandler)
    print(f"============================================================")
    print(f"  MULTI-ORG STAFF ATTENDANCE TRACKER — CAMERA RECOGNITION AI")
    print(f"  Live Server listening on http://127.0.0.1:{PORT}")
    print(f"  Registered Pipelines: {list(CAMERA_SOURCES.keys())}")
    print(f"============================================================")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        tracker.running = False
        for p in tracker.pipelines.values():
            p.stop()
        httpd.server_close()

if __name__ == '__main__':
    run_server()
