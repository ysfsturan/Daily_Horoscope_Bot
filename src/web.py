"""Render Web Service için hafif HTTP sunucusu, zamanlayıcı tetikleyicisi ve Telegram Webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import signal
import threading
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from .bot_commands import BOT_COMMANDS_MENU, process_telegram_update
from .config import Config
from .telegram_client import TelegramClient

logger = logging.getLogger(__name__)

VALID_TRIGGER_MODES: frozenset[str] = frozenset(
    {"daily", "weekly", "monthly", "natal", "moon", "compatibility"}
)
MAX_BODY_BYTES = 1_048_576  # 1 MiB
_QUERY_STRIP_RE = re.compile(r"\?[^\s\"']*")


def get_effective_webhook_secret(config: Config) -> Optional[str]:
    """Telegram Webhook secret token'ını döndürür (tanımlı değilse BOT_TOKEN'dan türetilir)."""
    if config.telegram_webhook_secret:
        return config.telegram_webhook_secret
    if config.bot_token:
        return hmac.new(
            config.bot_token.encode("utf-8"),
            b"daily-horoscope-bot:telegram-webhook",
            hashlib.sha256,
        ).hexdigest()
    return None


def build_webhook_endpoint_url(base_url: str) -> str:
    """Temel HTTPS URL'den tam Telegram webhook endpoint adresini üretir."""
    cleaned = base_url.strip().rstrip("/")
    if cleaned.lower().endswith("/telegram/webhook"):
        return cleaned
    return f"{cleaned}/telegram/webhook"


def register_telegram_webhook(
    config: Config,
    *,
    client_factory: Optional[Callable[[], TelegramClient]] = None,
) -> bool:
    """Açılışta Telegram komut menüsünü ve HTTPS webhook adresini otomatik kaydeder."""
    if not config.enable_telegram_webhook or not config.bot_token or not config.webhook_url:
        return False
    if not config.webhook_url.lower().startswith("https://"):
        logger.info("Webhook kaydı atlandı: URL HTTPS ile başlamıyor.")
        return False

    secret = get_effective_webhook_secret(config)
    endpoint = build_webhook_endpoint_url(config.webhook_url)
    tg = (
        client_factory()
        if client_factory is not None
        else TelegramClient(config.bot_token, config.chat_ids)
    )
    tg.set_my_commands(BOT_COMMANDS_MENU)
    ok = tg.set_webhook(
        endpoint,
        secret_token=secret,
        allowed_updates=["message"],
    )
    if ok:
        logger.info("Telegram webhook kaydedildi (%s).", endpoint)
    else:
        logger.warning("Telegram webhook kaydedilemedi (%s).", endpoint)
    return ok


def _parse_bool_param(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, int):
        return raw != 0
    norm = str(raw).strip().lower()
    if norm == "":
        return default
    if norm in {"1", "true", "yes", "on", "evet"}:
        return True
    if norm in {"0", "false", "no", "off", "hayir", "hayır"}:
        return False
    return default


class TriggerCoordinator:
    """Eşzamanlı /trigger çakışmalarını ve aynı gün çift gönderimi önleyen koordinatör."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._in_flight: set[tuple[str, str]] = set()
        self._last_sent_dates: dict[tuple[str, str], str] = {}
        self._threads: set[threading.Thread] = set()

    @staticmethod
    def _make_key(mode: str, partner_sign: Optional[str]) -> tuple[str, str]:
        return (mode.strip().lower(), (partner_sign or "").strip().lower())

    def try_begin(
        self,
        mode: str,
        partner_sign: Optional[str],
        *,
        today_iso: str,
        dry_run: bool,
        force: bool,
    ) -> str:
        key = self._make_key(mode, partner_sign)
        with self._lock:
            if (
                key[0] == "daily"
                and not dry_run
                and not force
                and self._last_sent_dates.get(key) == today_iso
            ):
                return "already_sent_today"
            if key in self._in_flight:
                return "already_running"
            self._in_flight.add(key)
            return "ok"

    def finish(
        self,
        mode: str,
        partner_sign: Optional[str],
        *,
        today_iso: str,
        dry_run: bool,
        succeeded: bool,
    ) -> None:
        key = self._make_key(mode, partner_sign)
        with self._lock:
            self._in_flight.discard(key)
            if succeeded and not dry_run:
                self._last_sent_dates[key] = today_iso

    def spawn(self, target: Callable[[], Any], name: str) -> threading.Thread:
        thread_ref: list[threading.Thread] = []

        def _wrapped() -> None:
            try:
                target()
            finally:
                with self._lock:
                    if thread_ref:
                        self._threads.discard(thread_ref[0])

        t = threading.Thread(target=_wrapped, name=name, daemon=True)
        thread_ref.append(t)
        with self._lock:
            self._threads.add(t)
        t.start()
        return t

    def wait_all(self, timeout: float = 10.0) -> None:
        with self._lock:
            snapshot = list(self._threads)
        for t in snapshot:
            if t is not threading.current_thread():
                t.join(timeout=timeout)


class UpdateDeduplicator:
    """Telegram webhook yeniden denemelerinde aynı update_id'nin tekrar işlenmesini engeller."""

    def __init__(self, maxlen: int = 500) -> None:
        self._maxlen = maxlen
        self._lock = threading.Lock()
        self._order: deque[int] = deque()
        self._seen: set[int] = set()

    def mark_if_new(self, update_id: Any) -> bool:
        if not isinstance(update_id, int) or isinstance(update_id, bool):
            return True
        with self._lock:
            if update_id in self._seen:
                return False
            if len(self._order) >= self._maxlen:
                oldest = self._order.popleft()
                self._seen.discard(oldest)
            self._order.append(update_id)
            self._seen.add(update_id)
            return True


class _BotHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[BaseHTTPRequestHandler],
        *,
        coordinator: TriggerCoordinator,
        deduplicator: UpdateDeduplicator,
    ) -> None:
        super().__init__(server_address, handler_class)
        self.coordinator = coordinator
        self.deduplicator = deduplicator


def create_http_server(
    config: Config,
    *,
    host: str = "0.0.0.0",
    port: int = 10000,
    run_once_fn: Optional[Callable[..., int]] = None,
    update_handler_fn: Optional[Callable[[dict[str, Any], Config], bool]] = None,
    now_fn: Optional[Callable[[ZoneInfo], datetime]] = None,
) -> _BotHTTPServer:
    """Test edilebilir HTTP sunucu örneğini oluşturur."""
    if run_once_fn is None:
        from .main import run_once as default_run_once

        active_run_once: Callable[..., int] = default_run_once
    else:
        active_run_once = run_once_fn

    active_update_handler: Callable[[dict[str, Any], Config], bool] = (
        update_handler_fn if update_handler_fn is not None else process_telegram_update
    )
    active_now: Callable[[ZoneInfo], datetime] = (
        now_fn if now_fn is not None else (lambda tz: datetime.now(tz))
    )

    coordinator = TriggerCoordinator()
    deduplicator = UpdateDeduplicator()

    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            try:
                raw_msg = format % args
            except Exception:
                raw_msg = str(format)
            sanitized = _QUERY_STRIP_RE.sub("", raw_msg)
            logger.info("%s - %s", self.address_string(), sanitized)

        def _send_json(
            self, status: int, payload: dict[str, Any], *, head_only: bool = False
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
            self.close_connection = True

        def _read_json_body(
            self, *, allow_empty: bool
        ) -> tuple[Optional[dict[str, Any]], Optional[tuple[int, str]]]:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None or raw_len.strip() == "":
                return ({}, None) if allow_empty else (None, (400, "Empty request body"))
            try:
                content_length = int(raw_len.strip())
            except ValueError:
                return None, (400, "Invalid Content-Length header")
            if content_length < 0:
                return None, (400, "Invalid Content-Length header")
            if content_length > MAX_BODY_BYTES:
                return None, (413, "Payload too large")
            if content_length == 0:
                return ({}, None) if allow_empty else (None, (400, "Empty request body"))

            raw_bytes = self.rfile.read(content_length)
            if not raw_bytes.strip():
                return ({}, None) if allow_empty else (None, (400, "Empty request body"))
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None, (400, "Invalid JSON payload")
            if not isinstance(parsed, dict):
                return None, (400, "JSON body must be an object")
            return parsed, None

        def _handle_health(self, *, head_only: bool = False) -> None:
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "daily-horoscope-bot",
                    "timezone": config.timezone_name,
                    "webhook_enabled": bool(config.enable_telegram_webhook and config.bot_token),
                    "trigger_configured": bool(config.cron_secret),
                },
                head_only=head_only,
            )

        def _handle_trigger(self, *, method: str, query_str: str) -> None:
            if not config.cron_secret:
                self._send_json(
                    503, {"ok": False, "error": "CRON_SECRET is not configured"}
                )
                return

            body_data: dict[str, Any] = {}
            if method == "POST":
                parsed_body, err = self._read_json_body(allow_empty=True)
                if err is not None:
                    self._send_json(err[0], {"ok": False, "error": err[1]})
                    return
                body_data = parsed_body or {}

            qs = parse_qs(query_str, keep_blank_values=False)

            def _q(name: str) -> Optional[str]:
                vals = qs.get(name)
                return vals[0].strip() if vals and vals[0].strip() else None

            provided_secret = ""
            auth_header = (self.headers.get("Authorization") or "").strip()
            if auth_header.lower().startswith("bearer "):
                provided_secret = auth_header[7:].strip()
            if not provided_secret:
                provided_secret = (self.headers.get("X-Cron-Secret") or "").strip()
            if not provided_secret:
                provided_secret = _q("secret") or _q("token") or ""
            if not provided_secret and isinstance(body_data.get("secret"), str):
                provided_secret = body_data["secret"].strip()

            if not provided_secret or not hmac.compare_digest(
                provided_secret, config.cron_secret
            ):
                self._send_json(401, {"ok": False, "error": "Unauthorized"})
                return

            raw_mode = body_data.get("mode") if "mode" in body_data else _q("mode")
            mode = (str(raw_mode).strip().lower() if raw_mode is not None else "daily") or "daily"
            if mode not in VALID_TRIGGER_MODES:
                self._send_json(400, {"ok": False, "error": f"Invalid mode: {mode}"})
                return

            if "partner_sign" in body_data:
                raw_partner = body_data.get("partner_sign")
            elif "partner" in body_data:
                raw_partner = body_data.get("partner")
            else:
                raw_partner = _q("partner") or _q("partner_sign")
            partner = str(raw_partner).strip() or None if raw_partner is not None else None

            raw_dry = body_data.get("dry_run") if "dry_run" in body_data else _q("dry_run")
            raw_sync = body_data.get("sync") if "sync" in body_data else _q("sync")
            raw_force = body_data.get("force") if "force" in body_data else _q("force")
            dry_run = _parse_bool_param(raw_dry, False)
            sync = _parse_bool_param(raw_sync, False)
            force = _parse_bool_param(raw_force, False)

            today_iso = active_now(ZoneInfo(config.timezone_name)).date().isoformat()
            begin_status = coordinator.try_begin(
                mode, partner, today_iso=today_iso, dry_run=dry_run, force=force
            )
            if begin_status == "already_sent_today":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "status": "already_sent_today",
                        "mode": mode,
                        "date": today_iso,
                    },
                )
                return
            if begin_status == "already_running":
                self._send_json(
                    202,
                    {"ok": True, "status": "already_running", "mode": mode},
                )
                return

            def _worker() -> bool:
                succeeded = False
                try:
                    rc = active_run_once(
                        config,
                        mode=mode,
                        partner_sign=partner,
                        dry_run=dry_run,
                    )
                    succeeded = rc == 0
                    return succeeded
                except Exception:
                    logger.exception("HTTP tetikleme görevi başarısız (kip=%s).", mode)
                    return False
                finally:
                    coordinator.finish(
                        mode,
                        partner,
                        today_iso=today_iso,
                        dry_run=dry_run,
                        succeeded=succeeded,
                    )

            if sync:
                ok = _worker()
                if ok:
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "status": "completed",
                            "mode": mode,
                            "dry_run": dry_run,
                        },
                    )
                else:
                    self._send_json(500, {"ok": False, "error": "Execution failed"})
                return

            coordinator.spawn(_worker, name=f"trigger-{mode}")
            self._send_json(
                202,
                {
                    "ok": True,
                    "status": "accepted",
                    "mode": mode,
                    "dry_run": dry_run,
                },
            )

        def _handle_webhook(self) -> None:
            if not config.bot_token or not config.chat_ids:
                self._send_json(
                    503, {"ok": False, "error": "Telegram bot is not configured"}
                )
                return

            expected = get_effective_webhook_secret(config)
            provided = (self.headers.get("X-Telegram-Bot-Api-Secret-Token") or "").strip()
            if not expected or not provided or not hmac.compare_digest(provided, expected):
                self._send_json(403, {"ok": False, "error": "Forbidden"})
                return

            payload, err = self._read_json_body(allow_empty=False)
            if err is not None:
                self._send_json(err[0], {"ok": False, "error": err[1]})
                return
            assert payload is not None

            if not deduplicator.mark_if_new(payload.get("update_id")):
                self._send_json(200, {"ok": True, "duplicate": True})
                return

            def _process() -> None:
                try:
                    active_update_handler(payload, config)
                except Exception:
                    logger.exception("Telegram webhook güncellemesi işlenirken hata oluştu.")

            coordinator.spawn(_process, name=f"tg-update-{payload.get('update_id', 'x')}")
            self._send_json(200, {"ok": True})

        def do_HEAD(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path in {"/", "/health"}:
                self._handle_health(head_only=True)
            else:
                self._send_json(404, {"ok": False, "error": "Not found"}, head_only=True)

        def do_GET(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            if parts.path in {"/", "/health"}:
                self._handle_health()
            elif parts.path == "/trigger":
                self._handle_trigger(method="GET", query_str=parts.query)
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            if parts.path == "/trigger":
                self._handle_trigger(method="POST", query_str=parts.query)
            elif parts.path == "/telegram/webhook":
                self._handle_webhook()
            else:
                self._send_json(404, {"ok": False, "error": "Not found"})

    return _BotHTTPServer(
        (host, port),
        _Handler,
        coordinator=coordinator,
        deduplicator=deduplicator,
    )


def run_web_server(
    config: Config,
    *,
    host: str = "0.0.0.0",
    port: int = 10000,
    register_webhook: bool = True,
) -> int:
    """Render Web Service için HTTP sunucusunu başlatır ve düzgün kapanışı yönetir."""
    server = create_http_server(config, host=host, port=port)

    if threading.current_thread() is threading.main_thread():
        def _request_shutdown(signum: int, _frame: Any) -> None:
            logger.info("Kapanış sinyali alındı (%s); sunucu durduruluyor...", signum)
            threading.Thread(target=server.shutdown, daemon=True).start()

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, _request_shutdown)
            except (ValueError, OSError):
                pass

    if register_webhook:
        server.coordinator.spawn(
            lambda: register_telegram_webhook(config),
            name="webhook-register",
        )

    logger.info(
        "Daily Horoscope Bot HTTP sunucusu başlatıldı (%s:%d).",
        host,
        server.server_address[1],
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Sunucu kullanıcı tarafından durduruldu.")
    finally:
        server.server_close()
        server.coordinator.wait_all(timeout=15.0)
    return 0
