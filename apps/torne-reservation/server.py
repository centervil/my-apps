#!/usr/bin/env python3
"""Torne reservation app: public layer (Python standard library only).

Security model (docs/issues/333/security.md):
- The public layer is assumed to be compromisable. It holds no home-LAN
  credentials; it only talks to the TH80 relay over an HMAC-signed channel.
- Phone auth is a Google Identity Services ID token verified
  server-side (no client secret), matched by `sub`.
  Client-supplied identity headers are never trusted.
- Fire TV devices authenticate with per-device tokens; only SHA-256 hashes
  are configured here, compared in constant time, revocable by config change.
- Clients send only a program identifier and a recording mode. All other
  reservation values are resolved by the relay from its own EPG snapshot.
- No standalone power API is exposed. PS3 wake happens as part of an
  authenticated session open; power-off is the relay's idle handling.
- Default deny: with no auth configuration, every API request is rejected.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import parse_qs, urlparse
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

APP_DIR = Path(__file__).resolve().parent
DEFAULT_PUBLIC_DIR = APP_DIR / "public"
DEFAULT_DATA_DIR = APP_DIR / "data"
DEFAULT_PORT = 8318
JST = timezone(timedelta(hours=9))

SLOT_SIZE = 56
MAX_SLOTS = 50
STORAGE_ID_EXTERNAL = 254403752  # 外付けHDD
STORAGE_ID_INTERNAL = 0          # 本体HDD
RECORDING_OPTION_3X = 0x00110000       # 3倍 (実証済み)
RECORDING_OPTION_DR = 0x00100000       # DR (見込み・実機未検証)

MAX_BODY_BYTES = 64 * 1024
SESSION_TTL_SECONDS = 7 * 24 * 3600
EPG_STALE_SECONDS = 24 * 3600
AUDIT_RETENTION_DAYS = 30
VALID_MODES = ("3倍", "DR")

# User-facing status wording is plain family language: what it means for
# the viewer, never internal machinery (no PS3 / relay / timer terms).
STATUS_TEXT = {
    "accepted": "予約を受け付けました",
    "arming": "録画の準備をしています",
    "armed": "予約できました",
    "failed": "予約できませんでした",
    "accepted_unarmed": "受け付けました（準備はまだです）",
}

# Channel order: remote-control number order, sub-channels next to their
# main channel. The relay computes channel_sort from the torne Service
# table (RemoteControlId / ChannelNumber, verified on device); this
# name table is the fallback for cache entries written before that.
CHANNEL_SORT_BY_NAME = [
    ("NHK総合1", 111), ("NHK総合2", 112), ("NHK総合", 111),
    ("NHKEテレ1", 221), ("NHKEテレ2", 222), ("NHKEテレ3", 223),
    ("NHK Eテレ", 221), ("Eテレ", 221),
    ("tvk", 331),
    ("日テレ1", 441), ("日テレ2", 442), ("日本テレビ", 441),
    ("テレビ朝日", 551),
    ("TBS1", 661), ("TBS2", 662), ("TBS", 661),
    ("テレビ東京1", 771), ("テレビ東京2", 772), ("テレビ東京3", 773),
    ("テレビ東京", 771),
    ("フジテレビ", 881),
    ("TOKYO MX2", 993), ("TOKYO MX1", 991), ("TOKYO MX", 991),
    ("MX2", 993), ("MX1", 991),
    ("放送大学", 1221),
]


def channel_sort_key(channel: Any, channel_sort: Any = None) -> int:
    """Sort key placing channels in remote-control order (NHK first)."""
    if isinstance(channel_sort, (int, float)) and channel_sort:
        return int(channel_sort)
    name = convert_arib_gaiji(channel).replace("　", " ").strip()
    for prefix, key in CHANNEL_SORT_BY_NAME:
        if name.startswith(prefix):
            return key
    return 9000


def plain_error(message: Any) -> str | None:
    """Translate internal failure text into family language.

    The one actionable instruction (press the power button on the unit
    itself) is kept; machinery terms are not shown to the family.
    """
    if not message:
        return None
    text = str(message)
    if "電源ボタン" in text:
        return ("自宅のトルネが応答しません。\n"
                "本体の電源ボタンで再起動が必要な場合があります。")
    if "競合" in text or "同時刻" in text:
        return "同じ時間に別の予約が入っています。"
    if "上限" in text:
        return "予約がいっぱいです。"
    if "終了済み" in text:
        return "終わった番組は予約できません。"
    if "長すぎ" in text:
        return "この番組は長すぎて予約できません。"
    if "実在しません" in text or "見つかりません" in text:
        return "この番組は見つかりませんでした。番組表を開き直してください。"
    if "停止中" in text or "届いてい" in text or "未設定" in text \
            or "未セット" in text:
        return "自宅のトルネに届いていないため、録画の準備はまだできていません。"
    if "確認できません" in text or "失敗" in text or "拒否" in text \
            or "変わっています" in text:
        return "録画の準備ができませんでした。もう一度お試しください。"
    # Unknown internal text is not shown verbatim to the family.
    if any(term in text for term in ("PS3", "中継", "タイマー", "EPG", "DB")):
        return "録画の準備ができませんでした。もう一度お試しください。"
    return text

# ARIB STD-B24 additional symbols arrive from the torne EPG as Unicode
# private-use characters (for example U+E0FE for 【字】). Convert them to
# readable text for display; unknown private-use characters and U+FFFD
# are dropped so they never render as tofu. The conversion is idempotent
# (converted text holds no private-use characters), so applying it at the
# relay, on ingest, and again on delivery cannot corrupt titles.
ARIB_GAIJI = {
    "\ue085": "崎",
    "\ue0f8": "【HV】", "\ue0f9": "【SD】", "\ue0fa": "【P】",
    "\ue0fb": "【W】", "\ue0fc": "【MV】", "\ue0fd": "【手】",
    "\ue0fe": "【字】", "\ue0ff": "【双】",
    "\ue180": "【デ】", "\ue181": "【S】", "\ue182": "【二】",
    "\ue183": "【多】", "\ue184": "【解】", "\ue185": "【SS】",
    "\ue186": "【B】", "\ue187": "【N】",
    "\ue18a": "【天】", "\ue18b": "【交】", "\ue18c": "【映】",
    "\ue18d": "【無】", "\ue18e": "【有】",
    "\ue190": "【前】", "\ue191": "【後】", "\ue192": "【再】",
    "\ue193": "【新】", "\ue194": "【初】", "\ue195": "【終】",
    "\ue196": "【生】", "\ue197": "【販】", "\ue198": "【声】",
    "\ue199": "【吹】", "\ue19a": "【PPV】", "\ue19b": "【秘】",
    "\ue19c": "【他】",
    "\ue2f0": "！",
}


def convert_arib_gaiji(text: Any) -> str:
    """Convert ARIB private-use characters in display text (idempotent)."""
    if not isinstance(text, str):
        return ""
    out = []
    for ch in text:
        replacement = ARIB_GAIJI.get(ch)
        if replacement is not None:
            out.append(replacement)
        elif "\ue000" <= ch <= "\uf8ff" or ch == "\ufffd":
            continue  # unknown private-use / replacement char: drop
        else:
            out.append(ch)
    return "".join(out)


def normalize_display_titles(items: Any) -> bool:
    """Convert title/channel of each dict in items in place.

    Returns True when anything changed. Non-list input and non-dict
    entries are ignored so malformed cache data cannot break delivery.
    """
    changed = False
    if not isinstance(items, list):
        return False
    for item in items:
        if not isinstance(item, dict):
            continue
        for field in ("title", "channel"):
            value = item.get(field)
            if isinstance(value, str):
                converted = convert_arib_gaiji(value)
                if converted != value:
                    item[field] = converted
                    changed = True
    return changed


def now_jst() -> datetime:
    return datetime.now(JST)


def now_iso() -> str:
    return now_jst().isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=JST)
    return dt


def atomic_write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


# --------------------------------------------------------------------------
# Reservation binary (proven format; shared with the relay)
# --------------------------------------------------------------------------

def generate_reservation_binary(reservations: list[dict[str, Any]], out_path: Path) -> bytes:
    """Generate pvr_reserve_list.reg (proven format).

    Header 8 bytes: version bytes 00 00 00 01 + count as little-endian u32
    (count is the only little-endian field; getting it wrong makes torne
    ignore the reservations). Then 50 slots x 56 bytes, zero-filled.
    Slot fields are big-endian: SerialNumber x2, EventId u16, ServiceId u16,
    AbsoluteChannel u32, StorageId u32, RecordingOption u32
    (0x00110000 = 3倍 proven, 0x00100000 = DR 見込み・実機未検証),
    start/end/actual-start/actual-end as u64 epoch of the JST wall clock
    treated as UTC.
    """
    count = min(len(reservations), MAX_SLOTS)
    slots_data = bytearray(b"\x00\x00\x00\x01" + struct.pack("<I", count))
    for r in reservations[:MAX_SLOTS]:
        serial = int(r["serialNumber"])
        rec_opt = RECORDING_OPTION_DR if r.get("mode") == "DR" else RECORDING_OPTION_3X
        start = int(r["startTime"])
        end = int(r["endTime"])
        slot = struct.pack(
            ">IIHHIIIQQQQ",
            serial, serial,
            int(r["eventId"]), int(r["serviceId"]), int(r["absoluteChannel"]),
            int(r.get("storageId", STORAGE_ID_EXTERNAL)), rec_opt,
            start, end, int(r.get("actualStartTime", start)),
            int(r.get("actualEndTime", end)),
        )
        assert len(slot) == SLOT_SIZE
        slots_data.extend(slot)
    for _ in range(count, MAX_SLOTS):
        slots_data.extend(b"\x00" * SLOT_SIZE)
    out_path.write_bytes(bytes(slots_data))
    return bytes(slots_data)


def parse_reservation_binary(data: bytes) -> list[dict[str, Any]]:
    if len(data) < 8:
        return []
    count = struct.unpack("<I", data[4:8])[0]
    reservations = []
    for i in range(min(count, MAX_SLOTS)):
        chunk = data[8 + i * SLOT_SIZE: 8 + (i + 1) * SLOT_SIZE]
        if len(chunk) < SLOT_SIZE:
            break
        (serial, _serial2, event_id, service_id, abs_ch, storage_id,
         rec_opt, start_t, end_t, actual_start, actual_end) = struct.unpack(
            ">IIHHIIIQQQQ", chunk)
        reservations.append({
            "serialNumber": serial, "eventId": event_id, "serviceId": service_id,
            "absoluteChannel": abs_ch, "storageId": storage_id,
            "recordingOption": rec_opt,
            "mode": "DR" if rec_opt == RECORDING_OPTION_DR else "3倍",
            "startTime": start_t, "endTime": end_t,
            "actualStartTime": actual_start, "actualEndTime": actual_end,
        })
    return reservations


# --------------------------------------------------------------------------
# Rate limiting / audit
# --------------------------------------------------------------------------

class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def write(self, event: str, actor: str, detail: dict[str, Any] | None = None) -> None:
        record = {"at": now_iso(), "event": event, "actor": actor,
                  "detail": detail or {}}
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def prune(self, retention_days: int = AUDIT_RETENTION_DAYS) -> None:
        cutoff = now_jst() - timedelta(days=retention_days)
        with self._lock:
            if not self.path.exists():
                return
            kept = []
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    at = parse_iso(json.loads(line).get("at", ""))
                except Exception:
                    continue
                if at is not None and at >= cutoff:
                    kept.append(line)
            tmp = self.path.with_suffix(".log.tmp")
            tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
            os.replace(tmp, self.path)


# --------------------------------------------------------------------------
# Google Identity Services ID tokens (server-side verification, no secret)
# --------------------------------------------------------------------------

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


def _b64url_decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def verify_rs256_id_token(id_token: str, jwks: dict[str, Any], *,
                          audience: str, nonce: str,
                          now: float | None = None) -> dict[str, Any]:
    """Verify a Google id_token (RS256) with the standard library only."""
    parts = id_token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed id_token")
    header = json.loads(_b64url_decode(parts[0]))
    claims = json.loads(_b64url_decode(parts[1]))
    if header.get("alg") != "RS256":
        raise ValueError("unexpected alg")
    key = next((k for k in jwks.get("keys", []) if k.get("kid") == header.get("kid")), None)
    if key is None:
        raise ValueError("unknown kid")
    n = int.from_bytes(_b64url_decode(key["n"]), "big")
    e = int.from_bytes(_b64url_decode(key["e"]), "big")
    signature = int.from_bytes(_b64url_decode(parts[2]), "big")
    if signature >= n:
        raise ValueError("bad signature")
    # RSASSA-PKCS1-v1_5 verification: m = s^e mod n, compare DigestInfo.
    k = (n.bit_length() + 7) // 8
    encoded = pow(signature, e, n).to_bytes(k, "big")
    digest = hashlib.sha256(f"{parts[0]}.{parts[1]}".encode("ascii")).digest()
    digest_info = bytes.fromhex("3031300d060960864801650304020105000420") + digest
    expected = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + b"\x00" + digest_info
    if not hmac.compare_digest(encoded, expected):
        raise ValueError("signature mismatch")
    now = time.time() if now is None else now
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("bad issuer")
    if claims.get("aud") != audience:
        raise ValueError("bad audience")
    if float(claims.get("exp", 0)) <= now:
        raise ValueError("token expired")
    if nonce and claims.get("nonce") != nonce:
        raise ValueError("nonce mismatch")
    if not claims.get("sub"):
        raise ValueError("missing sub")
    return claims


class GoogleIdTokenVerifier:
    """Verify GIS ID tokens server-side; no client secret involved.

    The browser obtains the ID token via Google Identity Services and
    posts it here. Only the (non-secret) client ID is configured.
    Network access is injectable for tests.
    """

    def __init__(self, *, client_id: str,
                 fetch_json: Callable[..., dict[str, Any]] | None = None) -> None:
        self.client_id = client_id
        self._fetch_json = fetch_json or self._default_fetch_json
        self._jwks: dict[str, Any] | None = None
        self._jwks_fetched_at = 0.0

    @staticmethod
    def _default_fetch_json(url: str) -> dict[str, Any]:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def verify(self, id_token: str) -> dict[str, Any]:
        if self._jwks is None or time.time() - self._jwks_fetched_at > 3600:
            self._jwks = self._fetch_json(GOOGLE_JWKS_URL)
            self._jwks_fetched_at = time.time()
        try:
            return verify_rs256_id_token(id_token, self._jwks,
                                         audience=self.client_id, nonce="")
        except ValueError:
            # Key rotation: refresh once and retry before rejecting.
            self._jwks = self._fetch_json(GOOGLE_JWKS_URL)
            self._jwks_fetched_at = time.time()
            return verify_rs256_id_token(id_token, self._jwks,
                                         audience=self.client_id, nonce="")


# --------------------------------------------------------------------------
# Relay client (HMAC-signed; the relay does not trust this layer)
# --------------------------------------------------------------------------

def relay_signature(secret: str, timestamp: str, nonce: str, method: str,
                    path: str, body: bytes) -> str:
    body_hash = hashlib.sha256(body).hexdigest()
    message = f"{timestamp}.{nonce}.{method}.{path}.{body_hash}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


class RelayClient:
    def __init__(self, base_url: str, secret: str, timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.secret = secret
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.secret)

    def call(self, method: str, path: str,
             payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        nonce = secrets.token_hex(16)
        req = urllib.request.Request(self.base_url + path, data=body, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("X-Relay-Timestamp", timestamp)
        req.add_header("X-Relay-Nonce", nonce)
        req.add_header("X-Relay-Signature",
                       relay_signature(self.secret, timestamp, nonce, method, path, body))
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode("utf-8") or "{}")
            except Exception:
                return exc.code, {}


# --------------------------------------------------------------------------
# Public-layer state: cache, reservation queue, sessions
# --------------------------------------------------------------------------

class Config:
    def __init__(self, env: dict[str, str] | None = None) -> None:
        env = os.environ if env is None else env
        self.google_client_id = env.get("GOOGLE_CLIENT_ID", "")
        self.public_base_url = env.get("PUBLIC_BASE_URL", "").rstrip("/")
        self.allowed_subs = {s.strip() for s in env.get("GOOGLE_ALLOWED_SUBS", "").split(",") if s.strip()}
        # FIRETV_TOKEN_HASHES="livingroom:<sha256hex>,kids:<sha256hex>"
        self.firetv_token_hashes: dict[str, str] = {}
        for entry in env.get("FIRETV_TOKEN_HASHES", "").split(","):
            if ":" in entry:
                name, digest = entry.split(":", 1)
                if name.strip() and digest.strip():
                    self.firetv_token_hashes[name.strip()] = digest.strip().lower()
        self.session_secret = env.get("SESSION_SECRET", "")
        self.relay_url = env.get("RELAY_URL", "")
        self.relay_secret = env.get("RELAY_SHARED_SECRET", "")
        # Explicit opt-in for local development only; never set in production.
        self.mock_auth_bypass = env.get("MOCK_AUTH_BYPASS") == "1"
        self.bind_host = env.get("BIND_HOST", "127.0.0.1")
        self.port = int(env.get("PORT", str(DEFAULT_PORT)))

    @property
    def google_login_configured(self) -> bool:
        # Client ID only; it is not a secret. An empty allowlist still
        # accepts the login attempt so the sub lands in the audit log
        # (auth_denied) for allowlist registration, but grants nothing.
        return bool(self.google_client_id)


def synthetic_epg_cache() -> dict[str, Any]:
    """Filled EPG for MOCK_AUTH_BYPASS runs (local dev / QA capture).

    Without this the QA Tier2 capture only ever sees the empty state,
    so grid layout regressions cannot be judged from screenshots.
    Never used unless the explicit mock bypass is enabled; production
    configuration does not set it.
    """
    channels = ["NHK総合", "NHK Eテレ", "日本テレビ", "テレビ朝日",
                "TBSテレビ", "テレビ東京", "フジテレビ", "TOKYO MX",
                "BS11", "放送大学"]
    titles = ["ニュース7 天気予報と各地の話題", "連続テレビ小説 あさの光",
              "バラエティ特番 笑って学ぶ日本の地理クイズ大会",
              "ドラマ 港町の探偵 第3話", "映画 劇場版 星空鉄道の旅",
              "アニメ 魔法少女ミルキィ 第12話", "スポーツ中継 プロ野球",
              "料理番組 きょうの健康レシピ",
              "ドキュメンタリー 深海の生き物たち",
              "情報番組 朝のワイドショー"]
    day0 = now_jst().replace(hour=0, minute=0, second=0, microsecond=0)
    epg = []
    program_id = 1
    for day in range(8):
        for index, channel in enumerate(channels):
            for hour in range(0, 24, 2):
                start = day0 + timedelta(
                    days=day, hours=hour, minutes=(index % 3) * 10)
                end = start + timedelta(hours=2)
                epg.append({
                    "program_id": program_id, "channel": channel,
                    "channel_sort": channel_sort_key(channel),
                    "genre": (index + hour // 2 + day) % 9,
                    "title": titles[(index + hour // 2 + day) % len(titles)],
                    "start_at": start.isoformat(timespec="seconds"),
                    "end_at": end.isoformat(timespec="seconds"),
                })
                program_id += 1
    return {
        "updated_at": now_iso(), "epg": epg,
        "recordings": [{
            "title": "ドキュメンタリー 深海の生き物たち",
            "channel": "NHK総合", "channel_sort": channel_sort_key("NHK総合"),
            "genre": 8,
            "recorded_at": (day0 - timedelta(days=1, hours=-21))
                .isoformat(timespec="seconds"),
            "mode": "3倍",
        }],
        "relay_connected": True, "ps3_power": "off",
    }


class PublicState:
    def __init__(self, data_dir: Path, config: Config,
                 relay: RelayClient | None = None) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.relay = relay or RelayClient(config.relay_url, config.relay_secret)
        self.lock = threading.Lock()
        self.audit = AuditLog(data_dir / "audit.log")
        self.cache_path = data_dir / "cache.json"
        self.queue_path = data_dir / "reservation_queue.json"
        self.sessions_path = data_dir / "sessions.json"
        self._last_sync_attempt = 0.0
        self._last_dispatch_attempt: dict[str, float] = {}
        if not self.cache_path.exists():
            atomic_write_json(self.cache_path, {
                "updated_at": None, "epg": [], "recordings": [],
                "relay_connected": False, "ps3_power": "unknown",
            })
        if not self.queue_path.exists():
            atomic_write_json(self.queue_path, [])
        if config.mock_auth_bypass and not self.cache().get("epg"):
            atomic_write_json(self.cache_path, synthetic_epg_cache())
        self._normalize_stored_titles()

    def _normalize_stored_titles(self) -> None:
        """Fix ARIB gaiji already stored in the cache / reservation queue.

        Titles are display-only (reservations are keyed by program_id),
        so rewriting them in place is safe and idempotent.
        """
        cache = self.cache()
        if isinstance(cache, dict):
            changed = normalize_display_titles(cache.get("epg"))
            changed = normalize_display_titles(
                cache.get("recordings")) or changed
            if changed:
                atomic_write_json(self.cache_path, cache)
        queue = self.queue()
        if normalize_display_titles(queue):
            atomic_write_json(self.queue_path, queue)

    # -- sessions ----------------------------------------------------------
    def create_session(self, actor: str) -> tuple[str, str]:
        session_id = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        with self.lock:
            sessions = read_json(self.sessions_path, {})
            sessions[hashlib.sha256(session_id.encode()).hexdigest()] = {
                "actor": actor, "csrf": csrf,
                "expires_at": time.time() + SESSION_TTL_SECONDS,
            }
            atomic_write_json(self.sessions_path, sessions)
        return session_id, csrf

    def lookup_session(self, session_id: str) -> dict[str, Any] | None:
        if not session_id:
            return None
        with self.lock:
            sessions = read_json(self.sessions_path, {})
            record = sessions.get(hashlib.sha256(session_id.encode()).hexdigest())
            if record is None or record.get("expires_at", 0) <= time.time():
                return None
            return record

    def revoke_all_sessions(self) -> None:
        with self.lock:
            atomic_write_json(self.sessions_path, {})

    # -- cache / relay sync --------------------------------------------------
    def cache(self) -> dict[str, Any]:
        return read_json(self.cache_path, {"updated_at": None, "epg": [],
                                           "recordings": [], "relay_connected": False,
                                           "ps3_power": "unknown"})

    def sync_from_relay(self, force: bool = False) -> None:
        """Pull EPG/recordings/reservation states from the relay if reachable.

        Failure keeps the previous cache and marks the relay disconnected;
        reservations stay visibly unarmed instead of pretending success.
        """
        if not self.relay.configured:
            return
        now = time.monotonic()
        pending = any(q["status"] in ("accepted", "arming")
                      for q in self.queue())
        if not force and now - self._last_sync_attempt < (1 if pending else 15):
            return
        self._last_sync_attempt = now
        try:
            status, payload = self.relay.call("GET", "/relay/state")
        except Exception:
            status, payload = 0, {}
        with self.lock:
            cache = self.cache()
            if status == 200:
                epg = payload.get("epg", [])
                recordings = payload.get("recordings", [])
                normalize_display_titles(epg)
                normalize_display_titles(recordings)
                cache = {
                    "updated_at": payload.get("epg_updated_at") or now_iso(),
                    "epg": epg,
                    "recordings": recordings,
                    "relay_connected": True,
                    "ps3_power": payload.get("ps3_power", "unknown"),
                }
                self._apply_relay_reservation_states(payload.get("reservations", []))
            else:
                cache["relay_connected"] = False
            atomic_write_json(self.cache_path, cache)

    def _apply_relay_reservation_states(self, relay_items: list[dict[str, Any]]) -> None:
        by_id = {item.get("request_id"): item for item in relay_items}
        queue = read_json(self.queue_path, [])
        changed = False
        for item in queue:
            remote = by_id.get(item["id"])
            if remote and remote.get("status") in STATUS_TEXT \
                    and item["status"] not in ("armed", "failed"):
                item["status"] = remote["status"]
                item["error"] = plain_error(remote.get("error"))
                changed = True
        if changed:
            atomic_write_json(self.queue_path, queue)

    # -- reservations --------------------------------------------------------
    def queue(self) -> list[dict[str, Any]]:
        return read_json(self.queue_path, [])

    def find_program(self, program_id: str) -> dict[str, Any] | None:
        for program in self.cache().get("epg", []):
            if program.get("program_id") == program_id:
                return program
        return None

    def create_reservation(self, actor: str, program_id: str, mode: str) -> dict[str, Any]:
        if mode not in VALID_MODES:
            raise ValueError("画質の選び方が正しくありません。")
        program = self.find_program(program_id)
        if program is None:
            raise ValueError("この番組は見つかりませんでした。番組表を開き直してください。")
        end_at = parse_iso(program.get("end_at", ""))
        if end_at is not None and end_at <= now_jst():
            raise ValueError("終わった番組は予約できません。")
        item = {
            "id": uuid.uuid4().hex,
            "program_id": program_id,
            "title": convert_arib_gaiji(program.get("title", "")),
            "channel": convert_arib_gaiji(program.get("channel", "")),
            "start_at": program.get("start_at"),
            "end_at": program.get("end_at"),
            "mode": mode,
            "channel_sort": channel_sort_key(
                program.get("channel", ""), program.get("channel_sort")),
            "genre": program.get("genre"),
            "status": "accepted",
            "error": None,
            "actor": actor,
            "created_at": now_iso(),
        }
        with self.lock:
            queue = self.queue()
            if any(q["program_id"] == program_id and q["status"] in
                   ("accepted", "arming", "armed", "accepted_unarmed") for q in queue):
                raise ValueError("この番組はすでに予約されています")
            queue.append(item)
            atomic_write_json(self.queue_path, queue)
        self.audit.write("reservation_accepted", actor,
                         {"program_id": program_id, "mode": mode, "id": item["id"]})
        self.dispatch(item)
        return self._get(item["id"]) or item

    def _get(self, reservation_id: str) -> dict[str, Any] | None:
        return next((q for q in self.queue() if q["id"] == reservation_id), None)

    def _set_status(self, reservation_id: str, status: str,
                    error: str | None = None) -> None:
        with self.lock:
            queue = self.queue()
            for item in queue:
                if item["id"] == reservation_id:
                    item["status"] = status
                    item["error"] = error
            atomic_write_json(self.queue_path, queue)

    def dispatch(self, item: dict[str, Any]) -> None:
        """Hand an accepted reservation to the relay; never fake success."""
        if not self.relay.configured:
            self._set_status(item["id"], "accepted_unarmed",
                             "自宅のトルネに届いていないため、録画の準備はまだできていません。")
            return
        self._last_dispatch_attempt[item["id"]] = time.monotonic()
        try:
            status, payload = self.relay.call("POST", "/relay/reservations", {
                "request_id": item["id"],
                "program_id": item["program_id"],
                "mode": item["mode"],
                "actor": item["actor"],
            })
        except Exception:
            status, payload = 0, {}
        if status in (200, 202):
            self._set_status(item["id"], payload.get("status", "arming"))
            self.audit.write("reservation_dispatched", item["actor"], {"id": item["id"]})
        elif status in (400, 409, 422):
            self._set_status(item["id"], "failed",
                             plain_error(payload.get("error")) or "予約できませんでした。")
            self.audit.write("reservation_rejected", item["actor"],
                             {"id": item["id"], "error": payload.get("error")})
        else:
            self._set_status(item["id"], "accepted_unarmed",
                             "自宅のトルネに届いていないため、録画の準備はまだできていません。")
            self.audit.write("reservation_unarmed", item["actor"], {"id": item["id"]})

    def retry_unarmed(self) -> None:
        now = time.monotonic()
        for item in self.queue():
            if item["status"] != "accepted_unarmed":
                continue
            if now - self._last_dispatch_attempt.get(item["id"], 0) < 60:
                continue
            self.dispatch(item)

    def wake_ps3(self, actor: str) -> bool:
        if not self.relay.configured:
            return False
        try:
            status, _ = self.relay.call("POST", "/relay/wake", {"actor": actor})
        except Exception:
            return False
        if status in (200, 202):
            self.audit.write("session_open_wake", actor)
            return True
        return False

    # -- presentation ----------------------------------------------------------
    def public_state(self) -> dict[str, Any]:
        self.sync_from_relay()
        self.retry_unarmed()
        cache = self.cache()
        updated_at = parse_iso(cache.get("updated_at") or "")
        stale = updated_at is None or \
            (now_jst() - updated_at).total_seconds() > EPG_STALE_SECONDS
        epg = []
        for program in cache.get("epg", []):
            end_at = parse_iso(program.get("end_at", ""))
            epg.append({
                "program_id": program.get("program_id"),
                "channel": convert_arib_gaiji(program.get("channel", "")),
                "channel_sort": channel_sort_key(
                    program.get("channel", ""), program.get("channel_sort")),
                "genre": program.get("genre"),
                "title": convert_arib_gaiji(program.get("title", "")),
                "start_at": program.get("start_at"),
                "end_at": program.get("end_at"),
                "ended": bool(end_at and end_at <= now_jst()),
            })
        # Remote-control order (NHK総合 first, sub-channels adjacent),
        # then start time. The client groups channels in this order.
        epg.sort(key=lambda p: (p["channel_sort"], p["start_at"] or ""))
        reservations = [{
            "id": q["id"], "title": convert_arib_gaiji(q.get("title", "")),
            "channel": convert_arib_gaiji(q.get("channel", "")),
            "channel_sort": channel_sort_key(
                q.get("channel", ""), q.get("channel_sort")),
            "genre": q.get("genre"),
            "start_at": q["start_at"], "end_at": q["end_at"], "mode": q["mode"],
            "status": q["status"], "status_text": STATUS_TEXT[q["status"]],
            "error": plain_error(q.get("error")),
        } for q in self.queue()]
        recordings = [{
            "title": convert_arib_gaiji(r.get("title", "")),
            "channel": convert_arib_gaiji(r.get("channel", "")),
            "channel_sort": channel_sort_key(
                r.get("channel", ""), r.get("channel_sort")),
            "genre": r.get("genre"),
            "recorded_at": r.get("recorded_at"), "mode": r.get("mode", ""),
        } for r in cache.get("recordings", [])]
        return {
            "ps3_power": cache.get("ps3_power", "unknown"),
            "relay_connected": bool(cache.get("relay_connected")),
            "epg_updated_at": cache.get("updated_at"),
            "epg_stale": stale,
            "epg": epg, "reservations": reservations, "recordings": recordings,
        }


# --------------------------------------------------------------------------
# HTTP handler
# --------------------------------------------------------------------------

def content_security_policy(nonce: str | None = None) -> str:
    # The GIS client injects the sign-in button's stylesheet as an inline
    # <style> element, copying the nonce from its own <script> tag. Without
    # a matching style-src nonce the browser blocks that stylesheet and the
    # unstyled Google "G" logo expands to fill the login card (measured
    # 2027-01-03). The nonce is per-response. GIS also sets inline style
    # attributes (button width, the logo's clip-path), which nonces cannot
    # cover, so style attributes alone are allowed; style elements stay
    # nonce-only and script-src stays strict.
    style_nonce = f" 'nonce-{nonce}'" if nonce else ""
    return ("default-src 'self'; "
            "script-src 'self' https://accounts.google.com; "
            f"style-src 'self' https://accounts.google.com{style_nonce}; "
            f"style-src-elem 'self' https://accounts.google.com{style_nonce}; "
            "style-src-attr 'unsafe-inline'; "
            "img-src 'self' data:; "
            "connect-src 'self' https://accounts.google.com; "
            "frame-src https://accounts.google.com; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'")


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class TorneHandler(BaseHTTPRequestHandler):
    state: PublicState = None  # type: ignore[assignment]
    config: Config = None  # type: ignore[assignment]
    public_dir: Path = DEFAULT_PUBLIC_DIR
    google_verifier: GoogleIdTokenVerifier | None = None
    rate_limiter = RateLimiter()
    server_version = "torne-reservation"
    sys_version = ""
    timeout = 15  # socket timeout for slow clients

    # -- helpers -------------------------------------------------------------
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # audit log carries what matters; avoid leaking query strings

    def _client_ip(self) -> str:
        return self.client_address[0] if self.client_address else "unknown"

    def _send(self, status: int, body: bytes, content_type: str,
              extra_headers: dict[str, str] | None = None,
              csp_nonce: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy",
                         content_security_policy(csp_nonce))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        for key, value in (extra_headers or {}).items():
            if isinstance(value, list):
                for item in value:
                    self.send_header(key, item)
            else:
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, data: Any, status: int = 200,
                   extra_headers: dict[str, str] | None = None) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", extra_headers)

    def _redirect(self, location: str, extra_headers: dict[str, str] | None = None) -> None:
        self._send(302, b"", "text/plain", {"Location": location, **(extra_headers or {})})

    def _read_body(self) -> bytes | None:
        length = self.headers.get("Content-Length")
        try:
            size = int(length) if length else 0
        except ValueError:
            return None
        if size < 0 or size > MAX_BODY_BYTES:
            return None
        return self.rfile.read(size) if size else b""

    def _cookies(self) -> dict[str, str]:
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            return {}
        return {key: morsel.value for key, morsel in jar.items()}

    # -- auth ------------------------------------------------------------------
    def _authenticate(self) -> tuple[str, str] | None:
        """Return (actor, kind) or None. Kind: session / firetv / mock."""
        if self.config.mock_auth_bypass:
            return ("mock", "mock")
        token = self.headers.get("X-FireTV-Token", "")
        if token:
            digest = hashlib.sha256(token.encode()).hexdigest()
            for name, expected in self.config.firetv_token_hashes.items():
                if hmac.compare_digest(digest, expected):
                    return (f"firetv:{name}", "firetv")
            self.state.audit.write("auth_failure", "firetv",
                                   {"ip": self._client_ip()})
            return None
        session = self.state.lookup_session(self._cookies().get("session", ""))
        if session:
            return (session["actor"], "session")
        return None

    def _require_auth(self) -> tuple[str, str] | None:
        if not self.rate_limiter.allow(f"general:{self._client_ip()}", 240):
            self._send_json({"error": "少し待ってから、もう一度お試しください。"}, status=429)
            return None
        auth = self._authenticate()
        if auth is None:
            if not self.rate_limiter.allow(f"authfail:{self._client_ip()}", 30):
                self._send_json({"error": "少し待ってから、もう一度お試しください。"}, status=429)
                return None
            self._send_json({"error": "ログインが必要です"},
                            status=401)
            return None
        return auth

    def _check_csrf(self, auth: tuple[str, str]) -> bool:
        actor, kind = auth
        if kind != "session":
            return True  # token auth is not cookie-based; custom header required
        session = self.state.lookup_session(self._cookies().get("session", ""))
        supplied = self.headers.get("X-CSRF-Token", "")
        return bool(session and supplied
                    and hmac.compare_digest(supplied, session["csrf"]))

    # -- routes ------------------------------------------------------------------
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            self._send_json({"status": "ok"})
            return
        if path == "/auth/config":
            self._send_json({"google_client_id": self.config.google_client_id})
            return
        if path == "/api/state":
            auth = self._require_auth()
            if auth is None:
                return
            payload = self.state.public_state()
            payload["actor"] = auth[0]
            self._send_json(payload)
            return
        if path.startswith("/api/"):
            self._send_json({"error": "Not Found"}, status=404)
            return
        self._serve_static(path)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/auth/google":
            self._auth_google()
            return
        if path == "/auth/logout":
            auth = self._require_auth()
            if auth is None:
                return
            if not self._check_csrf(auth):
                self._send_json({"error": "画面を開き直して、もう一度お試しください。"}, status=403)
                return
            self.state.audit.write("logout", auth[0])
            self._send_json({"status": "logged_out"}, extra_headers={
                "Set-Cookie": "session=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0"})
            return
        if path not in ("/api/reservations", "/api/session/open"):
            self._send_json({"error": "Not Found"}, status=404)
            return
        auth = self._require_auth()
        if auth is None:
            return
        if not self._check_csrf(auth):
            self._send_json({"error": "画面を開き直して、もう一度お試しください。"}, status=403)
            return
        body = self._read_body()
        if body is None:
            self._send_json({"error": "送れませんでした。画面を開き直してください。"}, status=413)
            return
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError
        except Exception:
            self._send_json({"error": "JSONが不正です"}, status=400)
            return
        if path == "/api/session/open":
            woke = self.state.wake_ps3(auth[0])
            self._send_json({"status": "ok", "wake_requested": woke})
            return
        # /api/reservations: identifier + mode only; everything else is
        # resolved by the relay from its own EPG snapshot.
        if not self.rate_limiter.allow(f"reserve:{auth[0]}", 10):
            self._send_json({"error": "予約が多すぎます。少し待ってからお試しください。"}, status=429)
            return
        program_id = payload.get("program_id")
        mode = payload.get("mode", "3倍")
        if not isinstance(program_id, str) or not program_id or len(program_id) > 200:
            self._send_json({"error": "この番組は選べませんでした。番組表を開き直してください。"}, status=400)
            return
        try:
            item = self.state.create_reservation(auth[0], program_id, str(mode))
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=422)
            return
        self._send_json({"status": "accepted", "reservation": {
            "id": item["id"], "title": convert_arib_gaiji(item.get("title", "")),
            "mode": item["mode"],
            "status": item["status"], "status_text": STATUS_TEXT[item["status"]],
            "error": plain_error(item.get("error")),
        }}, status=201)

    # -- Google login (GIS ID token) -------------------------------------------
    def _auth_google(self) -> None:
        if self.google_verifier is None or not self.config.google_login_configured:
            self._send_json({"error": "ログインの準備ができていません。"}, status=503)
            return
        if not self.rate_limiter.allow(f"googlelogin:{self._client_ip()}", 30):
            self._send_json({"error": "少し待ってから、もう一度お試しください。"}, status=429)
            return
        origin = self.headers.get("Origin", "")
        if origin and urlparse(origin).netloc != self.headers.get("Host", ""):
            self.state.audit.write("auth_failure", "google",
                                   {"ip": self._client_ip(), "reason": "origin"})
            self._send_json({"error": "ログインに失敗しました"}, status=403)
            return
        body = self._read_body()
        if body is None:
            self._send_json({"error": "送れませんでした。画面を開き直してください。"}, status=413)
            return
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
            credential = payload.get("credential") if isinstance(payload, dict) else None
            if not isinstance(credential, str) or not credential or len(credential) > 8192:
                raise ValueError
        except Exception:
            self._send_json({"error": "JSONが不正です"}, status=400)
            return
        try:
            claims = self.google_verifier.verify(credential)
        except Exception:
            self.state.audit.write("auth_failure", "google",
                                   {"ip": self._client_ip(), "reason": "token"})
            self._send_json({"error": "ログインに失敗しました"}, status=401)
            return
        sub = str(claims.get("sub", ""))
        if sub not in self.config.allowed_subs:
            self.state.audit.write("auth_denied", f"google:{sub}",
                                   {"ip": self._client_ip()})
            self._send_json({"error": "このアカウントでは利用できません"}, status=403)
            return
        actor = f"google:{sub}"
        session_id, csrf = self.state.create_session(actor)
        self.state.audit.write("login", actor, {"ip": self._client_ip()})
        self._send_json({"status": "logged_in"}, extra_headers={
            "Set-Cookie": [
                f"session={session_id}; Path=/; HttpOnly; Secure; "
                f"SameSite=Lax; Max-Age={SESSION_TTL_SECONDS}",
                # Double-submit CSRF cookie (readable by our own JS only
                # under the CSP; the server compares it to the session record).
                f"csrf={csrf}; Path=/; Secure; SameSite=Lax; "
                f"Max-Age={SESSION_TTL_SECONDS}",
            ],
        })

    # -- static ----------------------------------------------------------------------
    def _serve_static(self, path: str) -> None:
        if path in ("", "/"):
            path = "/index.html"
        target = (self.public_dir / path.lstrip("/")).resolve()
        if self.public_dir.resolve() not in target.parents and \
                target != self.public_dir.resolve():
            self._send_json({"error": "Not Found"}, status=404)
            return
        if target.suffix not in STATIC_TYPES or not target.is_file():
            self._send_json({"error": "Not Found"}, status=404)
            return
        body = target.read_bytes()
        if target.name == "index.html":
            # Per-response nonce for the GIS button stylesheet (see
            # content_security_policy). The placeholder sits on the
            # gsi/client <script> tag in index.html.
            nonce = secrets.token_urlsafe(16)
            body = body.replace(b"__CSP_NONCE__", nonce.encode("ascii"))
            self._send(200, body, STATIC_TYPES[target.suffix],
                       csp_nonce=nonce)
            return
        self._send(200, body, STATIC_TYPES[target.suffix])


def build_google_verifier(config: Config) -> GoogleIdTokenVerifier | None:
    if not config.google_login_configured:
        return None
    return GoogleIdTokenVerifier(client_id=config.google_client_id)


def run_server(config: Config | None = None,
               data_dir: Path = DEFAULT_DATA_DIR,
               public_dir: Path = DEFAULT_PUBLIC_DIR) -> ThreadingHTTPServer:
    config = config or Config()
    TorneHandler.config = config
    TorneHandler.state = PublicState(data_dir, config)
    TorneHandler.public_dir = public_dir
    TorneHandler.google_verifier = build_google_verifier(config)
    TorneHandler.rate_limiter = RateLimiter()
    server = ThreadingHTTPServer((config.bind_host, config.port), TorneHandler)
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    _server = run_server()
    print(f"torne-reservation public layer on {_server.server_address}", flush=True)
    try:
        _server.serve_forever()
    except KeyboardInterrupt:
        pass
