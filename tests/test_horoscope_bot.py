"""Daily Horoscope Bot birim ve entegrasyon testleri."""

from __future__ import annotations

import os
import threading
import unittest
from datetime import date, datetime, time, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import httpx

from src.astrology import (
    build_astro_report,
    build_chart_snapshot,
    format_date_localized,
    resolve_coordinates,
    to_astro_time,
)
from src.bot_commands import (
    handle_command,
    parse_bot_command,
    process_telegram_commands,
    process_telegram_update,
)
from src.config import Config, ConfigError, load_config, parse_birth_date, parse_schedule_time
from src.gemini_client import (
    build_horoscope_prompt,
    build_offline_fallback,
    generate_astrology_text,
    parse_and_rank_flash_models,
)
from src.main import main as cli_main
from src.telegram_client import (
    TelegramClient,
    format_chart_summary_card,
    format_moon_report,
    sanitize_telegram_html,
    split_telegram_message,
)
from src.web import (
    DailyScheduler,
    TriggerCoordinator,
    build_webhook_endpoint_url,
    compute_next_scheduled_run,
    create_http_server,
    get_effective_webhook_secret,
    register_telegram_webhook,
)


class CityAndConfigTests(unittest.TestCase):
    def test_turkish_city_resolution_all_diacritics(self) -> None:
        self.assertEqual(resolve_coordinates("İstanbul"), (41.0082, 28.9784))
        self.assertEqual(resolve_coordinates("İZMİR"), (38.4237, 27.1428))
        self.assertEqual(resolve_coordinates("Şanlıurfa"), (37.1591, 38.7969))
        self.assertEqual(resolve_coordinates("Afyonkarahisar"), (38.7507, 30.5567))
        self.assertEqual(resolve_coordinates("İçel"), (36.8000, 34.6333))
        self.assertEqual(resolve_coordinates("Kastamonu"), (41.3887, 33.7827))
        self.assertEqual(resolve_coordinates("BilinmeyenŞehir"), (41.0082, 28.9784))
        self.assertEqual(resolve_coordinates("Londra", 51.5072, -0.1276), (51.5072, -0.1276))

    def test_load_config_validation_and_multi_chat(self) -> None:
        env = {
            "BOT_TOKEN": "123:TOKEN",
            "CHAT_ID": "111222, 333444",
            "GEMINI_API_KEY": "AIzaSecret",
            "USER_NAME": "Yusuf",
            "BIRTH_DATE": "26.09.2000",
            "BIRTH_TIME": "04:00",
            "BIRTH_CITY": "Kastamonu",
            "USER_GOAL": "Yazılım",
            "TONE": "kısa",
            "LANGUAGE": "tr",
        }
        with patch("src.config.load_dotenv", None), patch.dict(os.environ, env, clear=True):
            cfg = load_config()
        self.assertEqual(cfg.chat_ids, ["111222", "333444"])
        self.assertEqual(cfg.birth_date, date(2000, 9, 26))
        self.assertEqual(cfg.birth_time, time(4, 0))
        self.assertEqual(cfg.tone, "kisa")
        self.assertTrue(cfg.show_chart_summary)

        # Eksik BOT_TOKEN require_telegram=True iken ConfigError vermeli
        bad_env = {"CHAT_ID": "111222", "GEMINI_API_KEY": "AIzaSecret"}
        with patch("src.config.load_dotenv", None), patch.dict(os.environ, bad_env, clear=True):
            with self.assertRaises(ConfigError):
                load_config(require_telegram=True)
            dry_cfg = load_config(require_telegram=False)
            self.assertIsNone(dry_cfg.bot_token)

        self.assertEqual(parse_birth_date("2000-09-26"), date(2000, 9, 26))


class AstrologyEngineTests(unittest.TestCase):
    def test_historical_turkey_dst_and_vernal_equinox(self) -> None:
        ist = ZoneInfo("Europe/Istanbul")
        winter_2000 = datetime(2000, 1, 15, 12, 0, tzinfo=ist)
        summer_2000 = datetime(2000, 7, 15, 12, 0, tzinfo=ist)
        winter_2020 = datetime(2020, 1, 15, 12, 0, tzinfo=ist)

        self.assertEqual(winter_2000.utcoffset().total_seconds(), 2 * 3600)
        self.assertEqual(summer_2000.utcoffset().total_seconds(), 3 * 3600)
        self.assertEqual(winter_2020.utcoffset().total_seconds(), 3 * 3600)

        # 20 Mart 2026 14:46 UTC (17:46 TR) İlkbahar Ekinoksu: Güneş 0° Koç yakınında olmalı
        eq_dt = datetime(2026, 3, 20, 17, 46, tzinfo=ist)
        snap_eq = build_chart_snapshot(eq_dt, 41.0082, 28.9784)
        sun_lon = snap_eq.planets["sun"].longitude
        self.assertTrue(sun_lon < 1.0 or sun_lon > 359.0, f"Beklenmeyen ekinoks Güneşi: {sun_lon}")
        self.assertEqual(sum(snap_eq.element_counts.values()), 10)
        self.assertIsNotNone(snap_eq.ascendant)
        self.assertIsNotNone(snap_eq.midheaven)
        quad_diff = (snap_eq.ascendant.longitude - snap_eq.midheaven.longitude) % 360.0
        self.assertTrue(0.0 < quad_diff < 180.0)

        # 15 Ağustos 2024 Merkür bilinen retro dönemindeydi
        merc_retro_dt = datetime(2024, 8, 15, 12, 0, tzinfo=timezone.utc)
        t_astro = to_astro_time(merc_retro_dt)
        self.assertGreater(t_astro.ut, 0)
        snap_retro = build_chart_snapshot(merc_retro_dt, 41.0082, 28.9784)
        self.assertTrue(snap_retro.planets["mercury"].retrograde)

    def test_full_astro_report_moon_and_aspects(self) -> None:
        cfg = Config(
            user_name="Yusuf",
            birth_date=date(2000, 9, 26),
            birth_time=time(4, 0),
            birth_city="Kastamonu",
            user_goal="Yazılım Mühendisliği",
        )
        # Doğum günü testi: 26 Eylül 2026
        bday = datetime(2026, 9, 26, 9, 0, tzinfo=ZoneInfo("Europe/Istanbul"))
        report = build_astro_report(cfg, now_local=bday)
        self.assertTrue(report.is_birthday)
        self.assertEqual(len(report.natal.planets), 10)
        self.assertEqual(len(report.transit.planets), 10)
        self.assertTrue(0.0 <= report.moon.illumination_pct <= 100.0)
        self.assertIsNotNone(report.moon.next_full_moon_local)
        self.assertIsNotNone(report.moon.next_new_moon_local)
        self.assertEqual(format_date_localized(bday, "tr"), "26 Eylül 2026, Cumartesi")

        card = format_chart_summary_card(report, "tr")
        self.assertIn("Kastamonu", card)
        self.assertIn("Yükselen", card)
        moon_card = format_moon_report(report, "tr")
        self.assertIn("Ay Evresi", moon_card)


class GeminiClientTests(unittest.TestCase):
    def test_model_discovery_ranking_and_api_fallback(self) -> None:
        models_json = {
            "models": [
                {"name": "models/gemini-2.5-flash-tts", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3-flash-preview", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.5-flash-image", "supportedGenerationMethods": ["generateContent"]},
            ]
        }
        ranked = parse_and_rank_flash_models(models_json)
        self.assertEqual(
            ranked,
            ["gemini-3-flash-preview", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
        )

        cfg = Config(
            gemini_api_key="AIzaTestKey",
            user_name="Yusuf",
            birth_date=date(2000, 9, 26),
            birth_time=time(4, 0),
            birth_city="Kastamonu",
        )
        report = build_astro_report(cfg, now_local=datetime(2026, 11, 20, 9, 0, tzinfo=ZoneInfo("Europe/Istanbul")))
        prompt = build_horoscope_prompt(report, mode="daily", lang="tr", tone="dengeli")
        self.assertIn("AKTİF RETROLAR", prompt)
        self.assertIn("NATAL ELEMENT", prompt)

        # İlk model 404 dönse bile sıradaki modelden başarılı yanıt almalı; API key header'da olmalı
        resp_404 = MagicMock(status_code=404, text="Not found")
        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "<b>Harika bir gün</b> seni bekliyor!"}]}}]
        }

        with (
            patch("src.gemini_client.discover_flash_models", return_value=["gemini-3-flash-preview", "gemini-2.5-flash"]),
            patch("src.gemini_client.httpx.Client") as mock_client_cls,
        ):
            client_inst = mock_client_cls.return_value.__enter__.return_value
            client_inst.post.side_effect = [resp_404, resp_200]
            text, model_used = generate_astrology_text(cfg, report)

        self.assertEqual(model_used, "gemini-2.5-flash")
        self.assertIn("Harika bir gün", text)
        posted_url = client_inst.post.call_args_list[0].args[0]
        posted_headers = client_inst.post.call_args_list[0].kwargs["headers"]
        self.assertNotIn("AIzaTestKey", posted_url)
        self.assertEqual(posted_headers["x-goog-api-key"], "AIzaTestKey")

        # Tüm modeller hata verirse offline fallback üretmeli
        with (
            patch("src.gemini_client.discover_flash_models", return_value=[]),
            patch("src.gemini_client.httpx.Client") as mock_client_cls,
        ):
            mock_client_cls.return_value.__enter__.return_value.post.return_value = MagicMock(status_code=503, text="down")
            with patch("src.gemini_client.time.sleep"):
                fb_text, fb_model = generate_astrology_text(cfg, report)
        self.assertEqual(fb_model, "offline_fallback")
        self.assertIn("Transit Güneş", fb_text)
        self.assertIn("Bugünün", build_offline_fallback(report))


class TelegramAndCommandTests(unittest.TestCase):
    def test_sanitize_tag_safe_chunking_and_commands(self) -> None:
        dirty = "```html\n<style>body{color:red}</style><div>**Merhaba**</div><i>Dünya\n<p>Test</p>```"
        cleaned = sanitize_telegram_html(dirty)
        self.assertNotIn("<style>", cleaned)
        self.assertNotIn("<div>", cleaned)
        self.assertIn("<b>Merhaba</b>", cleaned)

        long_html = "<b>Başlık\n" + "\n".join(f"Satır {i}: " + ("a" * 80) for i in range(60)) + "</b>"
        chunks = split_telegram_message(long_html, max_length=1200)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(chunks[0].endswith("</b>"))
        self.assertTrue(chunks[1].startswith("<b>"))

        self.assertEqual(parse_bot_command("/burç@TestBot"), ("burc", []))
        self.assertEqual(parse_bot_command("/UYUM İkizler"), ("uyum", ["İkizler"]))
        self.assertEqual(parse_bot_command("normal mesaj"), (None, []))

        cfg = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            gemini_api_key="AIzaTest",
            birth_date=date(2000, 9, 26),
            birth_time=time(4, 0),
            birth_city="Kastamonu",
        )
        ay_reply = handle_command("ay", [], cfg)
        self.assertIn("Ay Evresi", ay_reply)

        mock_tg = MagicMock(spec=TelegramClient)
        mock_tg.set_my_commands.return_value = True
        mock_tg.get_updates.return_value = [
            {"update_id": 50, "message": {"chat": {"id": 99999}, "text": "/yardim"}},
            {"update_id": 51, "message": {"chat": {"id": 12345}, "text": "/retro"}},
        ]
        handled, max_uid = process_telegram_commands(cfg, register_menu=True, client_factory=lambda: mock_tg)
        self.assertEqual(handled, 1)
        self.assertEqual(max_uid, 51)
        mock_tg.send_message.assert_called_once()
        self.assertEqual(mock_tg.send_message.call_args.kwargs["chat_ids_override"], ["12345"])

    def test_cli_chart_only_smoke(self) -> None:
        with patch.dict(os.environ, {"BIRTH_DATE": "2000-09-26", "BIRTH_CITY": "Kastamonu"}, clear=False):
            code = cli_main(["--chart-only"])
        self.assertEqual(code, 0)


class RenderWebServerTests(unittest.TestCase):
    def test_web_config_loading_and_validation(self) -> None:
        base_env = {
            "BOT_TOKEN": "123:TOKEN",
            "CHAT_ID": "111222",
            "GEMINI_API_KEY": "AIzaSecret",
            "CRON_SECRET": "super-secret",
            "RENDER_EXTERNAL_URL": "https://bot.onrender.com/",
            "ENABLE_TELEGRAM_WEBHOOK": "false",
        }
        with patch("src.config.load_dotenv", None), patch.dict(os.environ, base_env, clear=True):
            cfg = load_config()
        self.assertEqual(cfg.cron_secret, "super-secret")
        self.assertEqual(cfg.webhook_url, "https://bot.onrender.com")
        self.assertFalse(cfg.enable_telegram_webhook)

        override_env = {
            **base_env,
            "WEBHOOK_URL": "https://custom.example.com/",
            "TELEGRAM_WEBHOOK_SECRET": "valid_Secret-123",
        }
        with patch("src.config.load_dotenv", None), patch.dict(os.environ, override_env, clear=True):
            cfg_override = load_config()
        self.assertEqual(cfg_override.webhook_url, "https://custom.example.com")
        self.assertEqual(cfg_override.telegram_webhook_secret, "valid_Secret-123")

        bad_secret_env = {**base_env, "TELEGRAM_WEBHOOK_SECRET": "invalid secret!"}
        with patch("src.config.load_dotenv", None), patch.dict(os.environ, bad_secret_env, clear=True):
            with self.assertRaises(ConfigError):
                load_config()

    def test_telegram_webhook_client_methods_and_single_update(self) -> None:
        tg = TelegramClient("123:BOT", ["12345"])
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {"ok": True}
        with patch.object(tg, "_post_with_retry", return_value=ok_resp) as mock_post:
            self.assertTrue(
                tg.set_webhook(
                    "https://bot.onrender.com/telegram/webhook",
                    secret_token="sec_123",
                    allowed_updates=["message"],
                    drop_pending_updates=True,
                )
            )
            self.assertEqual(mock_post.call_args.args[0], "setWebhook")
            self.assertEqual(
                mock_post.call_args.args[1],
                {
                    "url": "https://bot.onrender.com/telegram/webhook",
                    "allowed_updates": ["message"],
                    "drop_pending_updates": True,
                    "secret_token": "sec_123",
                },
            )
            self.assertTrue(tg.delete_webhook(drop_pending_updates=True))
            self.assertEqual(mock_post.call_args.args[0], "deleteWebhook")
            self.assertEqual(mock_post.call_args.args[1], {"drop_pending_updates": True})

        cfg = Config(bot_token="123:BOT", chat_ids=["12345"], gemini_api_key="AIzaTest")
        mock_client = MagicMock(spec=TelegramClient)
        unauth_update = {"update_id": 1, "message": {"chat": {"id": 99999}, "text": "/yardim"}}
        auth_update = {"update_id": 2, "message": {"chat": {"id": 12345}, "text": "/yardim"}}
        self.assertFalse(process_telegram_update(unauth_update, cfg, client=mock_client))
        self.assertTrue(process_telegram_update(auth_update, cfg, client=mock_client))
        mock_client.send_message.assert_called_once()
        self.assertEqual(mock_client.send_message.call_args.kwargs["chat_ids_override"], ["12345"])

    def test_register_telegram_webhook_https_guard(self) -> None:
        self.assertEqual(
            build_webhook_endpoint_url("https://bot.onrender.com/"),
            "https://bot.onrender.com/telegram/webhook",
        )
        self.assertEqual(
            build_webhook_endpoint_url("https://bot.onrender.com/telegram/webhook"),
            "https://bot.onrender.com/telegram/webhook",
        )

        mock_tg = MagicMock(spec=TelegramClient)
        mock_tg.set_webhook.return_value = True
        http_cfg = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            webhook_url="http://localhost:10000",
            enable_telegram_webhook=True,
        )
        self.assertFalse(register_telegram_webhook(http_cfg, client_factory=lambda: mock_tg))
        mock_tg.set_webhook.assert_not_called()

        https_cfg = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            webhook_url="https://bot.onrender.com",
            enable_telegram_webhook=True,
        )
        self.assertTrue(register_telegram_webhook(https_cfg, client_factory=lambda: mock_tg))
        mock_tg.set_my_commands.assert_called_once()
        mock_tg.set_webhook.assert_called_once()
        expected_secret = get_effective_webhook_secret(https_cfg)
        self.assertTrue(bool(expected_secret))
        self.assertEqual(
            mock_tg.set_webhook.call_args.args[0],
            "https://bot.onrender.com/telegram/webhook",
        )
        self.assertEqual(
            mock_tg.set_webhook.call_args.kwargs["secret_token"],
            expected_secret,
        )

    def test_http_server_health_trigger_and_webhook_endpoints(self) -> None:
        # CRON_SECRET tanımlı değilken /trigger 503 dönmeli
        unconf_cfg = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            gemini_api_key="AIzaTest",
            cron_secret=None,
        )
        unconf_server = create_http_server(unconf_cfg, host="127.0.0.1", port=0)
        unconf_port = unconf_server.server_address[1]
        unconf_thread = threading.Thread(target=unconf_server.serve_forever, daemon=True)
        unconf_thread.start()
        try:
            with httpx.Client(timeout=5.0) as client:
                r503 = client.post(f"http://127.0.0.1:{unconf_port}/trigger")
                self.assertEqual(r503.status_code, 503)
        finally:
            unconf_server.shutdown()
            unconf_server.server_close()
            unconf_thread.join(timeout=5.0)

        # Ana sunucu testi: /health, /trigger (auth, async, dedup, force, in-flight), /telegram/webhook, 404
        cfg = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            gemini_api_key="AIzaTest",
            cron_secret="cron-secret-xyz",
            webhook_url="https://bot.onrender.com",
            enable_telegram_webhook=True,
        )
        run_calls: list[tuple[str, str | None, bool]] = []
        run_calls_lock = threading.Lock()
        block_event = threading.Event()
        started_event = threading.Event()
        block_flag = {"active": False}

        def fake_run_once(_cfg: Config, *, mode: str = "daily", partner_sign: str | None = None, dry_run: bool = False) -> int:
            with run_calls_lock:
                run_calls.append((mode, partner_sign, dry_run))
            if block_flag["active"]:
                started_event.set()
                block_event.wait(timeout=5.0)
            return 0

        webhook_calls: list[int] = []
        webhook_lock = threading.Lock()

        def fake_update_handler(payload: dict, _cfg: Config) -> bool:
            with webhook_lock:
                webhook_calls.append(payload["update_id"])
            return True

        fixed_now = lambda tz: datetime(2026, 12, 22, 10, 0, tzinfo=tz)
        server = create_http_server(
            cfg,
            host="127.0.0.1",
            port=0,
            run_once_fn=fake_run_once,
            update_handler_fn=fake_update_handler,
            now_fn=fixed_now,
        )
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()
        try:
            with httpx.Client(timeout=5.0) as client:
                # /health ve / (GET & HEAD)
                r_root = client.get(f"{base}/")
                r_health = client.get(f"{base}/health")
                r_head = client.head(f"{base}/health")
                self.assertEqual(r_root.status_code, 200)
                self.assertEqual(r_health.status_code, 200)
                self.assertEqual(r_head.status_code, 200)
                self.assertEqual(r_health.json()["status"], "ok")
                self.assertEqual(r_health.json()["daily_schedule_time"], "10:00")
                self.assertEqual(
                    r_health.json()["next_scheduled_run"],
                    "2026-12-23T10:00:00+03:00",
                )
                self.assertNotIn("cron-secret-xyz", r_health.text)
                self.assertNotIn("123:BOT", r_health.text)

                # Yetkisiz ve geçersiz /trigger çağrıları
                self.assertEqual(client.post(f"{base}/trigger").status_code, 401)
                self.assertEqual(
                    client.post(f"{base}/trigger", headers={"X-Cron-Secret": "wrong"}).status_code,
                    401,
                )
                self.assertEqual(
                    client.post(
                        f"{base}/trigger?mode=bogus",
                        headers={"X-Cron-Secret": "cron-secret-xyz"},
                    ).status_code,
                    400,
                )

                # Async 202 + aynı gün tekrar 200 already_sent_today + force=true&sync=true
                r_async = client.post(f"{base}/trigger", headers={"X-Cron-Secret": "cron-secret-xyz"})
                self.assertEqual(r_async.status_code, 202)
                self.assertEqual(r_async.json()["status"], "accepted")
                server.coordinator.wait_all(timeout=5.0)
                self.assertEqual(len(run_calls), 1)

                r_dup_day = client.post(f"{base}/trigger", headers={"X-Cron-Secret": "cron-secret-xyz"})
                self.assertEqual(r_dup_day.status_code, 200)
                self.assertEqual(r_dup_day.json()["status"], "already_sent_today")
                self.assertEqual(len(run_calls), 1)

                r_force = client.post(
                    f"{base}/trigger?force=true&sync=true",
                    headers={"X-Cron-Secret": "cron-secret-xyz"},
                )
                self.assertEqual(r_force.status_code, 200)
                self.assertEqual(r_force.json()["status"], "completed")
                self.assertEqual(len(run_calls), 2)

                # GET ?secret=... ve Authorization: Bearer ...
                r_get_dry = client.get(f"{base}/trigger?secret=cron-secret-xyz&mode=weekly&dry_run=true&sync=true")
                self.assertEqual(r_get_dry.status_code, 200)
                self.assertEqual(run_calls[-1], ("weekly", None, True))

                r_bearer = client.post(
                    f"{base}/trigger?mode=compatibility&partner=Boğa&dry_run=true&sync=true",
                    headers={"Authorization": "Bearer cron-secret-xyz"},
                )
                self.assertEqual(r_bearer.status_code, 200)
                self.assertEqual(run_calls[-1], ("compatibility", "Boğa", True))

                # Eşzamanlı in-flight kilidi testi
                block_flag["active"] = True
                block_event.clear()
                started_event.clear()
                r_first = client.post(
                    f"{base}/trigger?mode=monthly&dry_run=true",
                    headers={"X-Cron-Secret": "cron-secret-xyz"},
                )
                self.assertEqual(r_first.status_code, 202)
                self.assertEqual(r_first.json()["status"], "accepted")
                self.assertTrue(started_event.wait(timeout=3.0))

                r_second = client.post(
                    f"{base}/trigger?mode=monthly&dry_run=true",
                    headers={"X-Cron-Secret": "cron-secret-xyz"},
                )
                self.assertEqual(r_second.status_code, 202)
                self.assertEqual(r_second.json()["status"], "already_running")

                block_event.set()
                server.coordinator.wait_all(timeout=5.0)
                block_flag["active"] = False
                self.assertEqual(sum(1 for m, _, _ in run_calls if m == "monthly"), 1)

                # /telegram/webhook doğrulama, geçersiz JSON ve update_id dedup
                wh_secret = get_effective_webhook_secret(cfg)
                self.assertEqual(
                    client.post(f"{base}/telegram/webhook", json={"update_id": 10}).status_code,
                    403,
                )
                self.assertEqual(
                    client.post(
                        f"{base}/telegram/webhook",
                        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                        json={"update_id": 10},
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    client.post(
                        f"{base}/telegram/webhook",
                        headers={
                            "X-Telegram-Bot-Api-Secret-Token": wh_secret,
                            "Content-Type": "application/json",
                        },
                        content="{bad json",
                    ).status_code,
                    400,
                )

                wh_payload = {"update_id": 77, "message": {"chat": {"id": 12345}, "text": "/ay"}}
                r_wh1 = client.post(
                    f"{base}/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": wh_secret},
                    json=wh_payload,
                )
                self.assertEqual(r_wh1.status_code, 200)
                self.assertEqual(r_wh1.json(), {"ok": True})
                server.coordinator.wait_all(timeout=5.0)
                self.assertEqual(webhook_calls, [77])

                r_wh2 = client.post(
                    f"{base}/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": wh_secret},
                    json=wh_payload,
                )
                self.assertEqual(r_wh2.status_code, 200)
                self.assertEqual(r_wh2.json(), {"ok": True, "duplicate": True})
                server.coordinator.wait_all(timeout=5.0)
                self.assertEqual(webhook_calls, [77])

                # Bilinmeyen yol 404
                self.assertEqual(client.get(f"{base}/unknown").status_code, 404)
        finally:
            server.shutdown()
            server.server_close()
            srv_thread.join(timeout=5.0)

    def test_schedule_time_parser_and_next_run(self) -> None:
        self.assertEqual(parse_schedule_time(None), time(10, 0))
        self.assertEqual(parse_schedule_time(""), time(10, 0))
        self.assertEqual(parse_schedule_time("08:30"), time(8, 30))
        self.assertEqual(parse_schedule_time("9.15"), time(9, 15))
        for off_val in ("off", "none", "false", "disabled", "0", "hayır"):
            self.assertIsNone(parse_schedule_time(off_val))
        with self.assertRaises(ConfigError):
            parse_schedule_time("25:00")
        with self.assertRaises(ConfigError):
            parse_schedule_time("not-a-time")

        base_env = {
            "BOT_TOKEN": "123:TOKEN",
            "CHAT_ID": "111222",
            "GEMINI_API_KEY": "AIzaSecret",
            "DAILY_SCHEDULE_TIME": "09:45",
        }
        with patch("src.config.load_dotenv", None), patch.dict(os.environ, base_env, clear=True):
            cfg = load_config()
        self.assertEqual(cfg.daily_schedule_time, time(9, 45))

        ist = ZoneInfo("Europe/Istanbul")
        self.assertEqual(
            compute_next_scheduled_run(datetime(2026, 12, 24, 9, 59, tzinfo=ist), time(10, 0)),
            datetime(2026, 12, 24, 10, 0, tzinfo=ist),
        )
        self.assertEqual(
            compute_next_scheduled_run(datetime(2026, 12, 24, 10, 0, tzinfo=ist), time(10, 0)),
            datetime(2026, 12, 25, 10, 0, tzinfo=ist),
        )
        self.assertEqual(
            compute_next_scheduled_run(datetime(2026, 12, 24, 15, 30, tzinfo=ist), time(10, 0)),
            datetime(2026, 12, 25, 10, 0, tzinfo=ist),
        )

    def test_daily_scheduler_lifecycle_and_dedup_with_trigger(self) -> None:
        ist = ZoneInfo("Europe/Istanbul")
        clock = {"now": datetime(2026, 12, 24, 9, 55, tzinfo=ist)}
        calls: list[str] = []

        def fake_run(_cfg: Config, *, mode: str = "daily", partner_sign: str | None = None, dry_run: bool = False) -> int:
            calls.append(f"{mode}:{dry_run}")
            return 0

        # 1) Normal çalışma: vaktinden önce bekle, saat gelince 1 kez çalış, yarına ilerle
        cfg = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            gemini_api_key="AIzaTest",
            timezone_name="Europe/Istanbul",
            daily_schedule_time=time(10, 0),
        )
        coord = TriggerCoordinator()
        sched = DailyScheduler(
            cfg,
            coord,
            run_once_fn=fake_run,
            now_fn=lambda _tz: clock["now"],
        )
        self.assertEqual(sched.next_run_local, datetime(2026, 12, 24, 10, 0, tzinfo=ist))
        self.assertFalse(sched.run_pending_step())
        self.assertEqual(calls, [])

        clock["now"] = datetime(2026, 12, 24, 10, 0, 5, tzinfo=ist)
        self.assertTrue(sched.run_pending_step())
        coord.wait_all(timeout=5.0)
        self.assertEqual(calls, ["daily:False"])
        self.assertEqual(sched.next_run_local, datetime(2026, 12, 25, 10, 0, tzinfo=ist))
        self.assertFalse(sched.run_pending_step())

        # Scheduler gönderdikten sonra aynı gün /trigger çağrısı already_sent_today dönmeli
        self.assertEqual(
            coord.try_begin("daily", None, today_iso="2026-12-24", dry_run=False, force=False),
            "already_sent_today",
        )

        # 2) /trigger zaten göndermişse scheduler çift gönderim yapmamalı
        clock2 = {"now": datetime(2026, 12, 24, 9, 50, tzinfo=ist)}
        calls2: list[str] = []
        coord2 = TriggerCoordinator()
        sched2 = DailyScheduler(
            cfg,
            coord2,
            run_once_fn=lambda _c, mode="daily", **_kw: (calls2.append(mode), 0)[1],
            now_fn=lambda _tz: clock2["now"],
        )
        self.assertEqual(
            coord2.try_begin("daily", None, today_iso="2026-12-24", dry_run=False, force=False),
            "ok",
        )
        coord2.finish("daily", None, today_iso="2026-12-24", dry_run=False, succeeded=True)
        clock2["now"] = datetime(2026, 12, 24, 10, 1, tzinfo=ist)
        self.assertFalse(sched2.run_pending_step())
        self.assertEqual(calls2, [])

        # 3) Tolerans süresini (>15 dk) aşan gecikmede gönderimi atlayıp yarına ilerlemeli
        clock3 = {"now": datetime(2026, 12, 24, 9, 0, tzinfo=ist)}
        calls3: list[str] = []
        sched3 = DailyScheduler(
            cfg,
            TriggerCoordinator(),
            run_once_fn=lambda _c, mode="daily", **_kw: (calls3.append(mode), 0)[1],
            now_fn=lambda _tz: clock3["now"],
            missed_grace_seconds=900.0,
        )
        clock3["now"] = datetime(2026, 12, 24, 10, 20, tzinfo=ist)
        self.assertFalse(sched3.run_pending_step())
        self.assertEqual(calls3, [])
        self.assertEqual(sched3.next_run_local, datetime(2026, 12, 25, 10, 0, tzinfo=ist))

        # 4) Devre dışı (DAILY_SCHEDULE_TIME=off)
        cfg_off = Config(
            bot_token="123:BOT",
            chat_ids=["12345"],
            gemini_api_key="AIzaTest",
            timezone_name="Europe/Istanbul",
            daily_schedule_time=None,
        )
        sched_off = DailyScheduler(
            cfg_off,
            TriggerCoordinator(),
            run_once_fn=fake_run,
            now_fn=lambda _tz: clock["now"],
        )
        self.assertIsNone(sched_off.next_run_local)
        self.assertFalse(sched_off.start())
        self.assertFalse(sched_off.run_pending_step())


if __name__ == "__main__":
    unittest.main()
