import asyncio
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import unittest
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

import main


class BotCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_db_path = main.DB_PATH
        cls.temp_dir = tempfile.mkdtemp(prefix="joinflow-tests-")
        main.DB_PATH = os.path.join(cls.temp_dir, "test.db")
        main.init_db()

    @classmethod
    def tearDownClass(cls):
        main.DB_PATH = cls.original_db_path
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_parse_targets_deduplicates_links(self):
        targets = main.parse_targets(
            "https://t.me/example,@example;https://t.me/+AbC-123\n"
            "https://t.me/joinchat/AbC-123,tg://resolve?domain=second_chat"
        )
        self.assertEqual(
            targets,
            [("username", "example"), ("invite", "AbC-123"), ("username", "second_chat")],
        )

    def test_phone_normalization_accepts_common_formats_and_rejects_garbage(self):
        self.assertEqual(main.normalize_phone("8 (999) 123-45-67"), "+79991234567")
        self.assertEqual(main.normalize_phone("+44 7700 900123"), "+447700900123")
        self.assertEqual(main.normalize_phone("0044 7700 900123"), "+447700900123")
        self.assertIsNone(main.normalize_phone("+79991234567 +79876543210"))
        self.assertIsNone(main.normalize_phone("+1234567890123456"))
        self.assertIsNone(main.normalize_phone("номер +79991234567"))

    def test_phone_login_keyboard_has_safe_digit_entry(self):
        keyboard = main.auth_code_kb(2, 5)
        buttons = [button for row in keyboard.inline_keyboard for button in row]
        callbacks = {button.callback_data for button in buttons}
        self.assertIn("auth:digit:0", callbacks)
        self.assertIn("auth:digit:9", callbacks)
        self.assertIn("auth:backspace", callbacks)
        self.assertIn("auth:submit", callbacks)
        self.assertEqual(buttons[0].text, "Код: ●●○○○")

    def test_single_instance_lock_rejects_duplicate_process(self):
        lock_path = os.path.join(self.temp_dir, "instance.lock")
        with main.single_instance_lock(lock_path):
            with self.assertRaises(RuntimeError):
                with main.single_instance_lock(lock_path):
                    pass

    def test_login_code_request_pause_survives_restarted_flow(self):
        phone = "+447700900321"
        current_ts = 2_000_000
        original_now_ts = main.now_ts
        try:
            main.now_ts = lambda: current_ts - 20 * 60
            main.log_event(1, phone, "AUTH_CODE_SENT", "resend=0 type=sentcodetypeapp")
            main.now_ts = lambda: current_ts - 10 * 60
            main.log_event(1, phone, "AUTH_CODE_SENT", "resend=0 type=sentcodetypeapp")
            main.now_ts = lambda: current_ts - 2 * 60
            main.log_event(1, phone, "AUTH_CODE_SENT", "resend=0 type=sentcodetypeapp")

            pause = main.login_code_request_pause(phone, current_ts=current_ts)

            self.assertEqual(pause, 40 * 60)
        finally:
            main.now_ts = original_now_ts

    def test_trial_never_shortens_existing_subscription(self):
        uid = 101
        paid_until = main.grant_subscription_days(uid, 30)
        trial_until = main.grant_trial(uid)
        self.assertGreater(trial_until, paid_until)
        self.assertTrue(main.trial_used(uid))

    def test_subscription_state_survives_memory_reset(self):
        uid = 202
        phone = "+70000000000"
        state = {
            "links": [("username", "one"), ("invite", "two")],
            "index": 1,
            "done": 1,
            "failed": 0,
            "status": "stopped",
            "retry_after_ts": 0,
        }
        main.save_subscription_state(uid, phone, state)
        main.subscription_states.clear()
        self.assertEqual(main.get_subscription_state(uid, phone), state)

    def test_exported_log_contains_complete_latest_run(self):
        uid = 303
        phone = "+71111111111"
        main.log_event(uid, phone, "QUEUE", "Новая задача")
        main.log_event(uid, phone, "JOIN_OK", "username:one")
        main.log_event(uid, phone, "DONE", "Готово")
        path = main.build_account_log_file(uid, phone)
        self.assertIsNotNone(path)
        with open(path, "r", encoding="utf-8") as f:
            contents = f.read()
        self.assertIn("[QUEUE] Новая задача", contents)
        self.assertIn("[JOIN_OK] username:one", contents)
        self.assertIn("[DONE] Готово", contents)
        os.remove(path)

    def test_api_button_is_admin_only(self):
        regular_uid = 404
        admin_uid = next(iter(main.ADMIN_IDS))
        regular_callbacks = [
            button.callback_data
            for row in main.section_accounts_kb(regular_uid).inline_keyboard
            for button in row
        ]
        admin_callbacks = [
            button.callback_data
            for row in main.section_accounts_kb(admin_uid).inline_keyboard
            for button in row
        ]
        self.assertNotIn("ui:api", regular_callbacks)
        self.assertIn("ui:api", admin_callbacks)

    def test_proxy_parser_supports_common_formats(self):
        canonical, proxy = main.parse_proxy_url("proxy.example:1080:user:secret")
        self.assertEqual(canonical, "socks5://user:secret@proxy.example:1080")
        self.assertEqual(proxy["proxy_type"], "socks5")
        self.assertEqual(proxy["addr"], "proxy.example")
        self.assertEqual(proxy["port"], 1080)
        self.assertEqual(proxy["username"], "user")
        self.assertEqual(proxy["password"], "secret")

    def test_account_proxies_are_isolated_by_customer(self):
        phone = "+74444444444"
        main.save_account(801, phone, "session-one")
        main.save_account(802, phone, "session-two")
        self.assertTrue(main.set_account_proxy(801, phone, "socks5://one:pass@127.0.0.1:1080"))
        self.assertTrue(main.set_account_proxy(802, phone, "http://two:pass@127.0.0.2:8080"))
        self.assertNotEqual(main.get_account_proxy(801, phone), main.get_account_proxy(802, phone))
        self.assertIn("127.0.0.1", main.get_account_proxy(801, phone))
        self.assertIn("127.0.0.2", main.get_account_proxy(802, phone))

    def test_referral_minimum_is_ten_dollars(self):
        self.assertEqual(main.MIN_REF_WITHDRAW_USD, 10.0)

    def test_broadcast_history_is_persisted(self):
        uid = 606
        phone = "+73333333333"
        run_id = main.create_broadcast_run(uid, phone)
        main.update_broadcast_run(
            run_id,
            "finished",
            {
                "target_groups": 8,
                "sent": 7,
                "failed": 1,
                "skipped_private": 2,
                "skipped_other": 3,
            },
        )
        history = main.broadcast_history_text(uid)
        self.assertIn(phone, history)
        self.assertIn("7/8", history)
        self.assertIn("завершена", history)

    def test_broadcast_menu_has_audience_and_history(self):
        callbacks = [
            button.callback_data
            for row in main.broadcast_menu_kb(707).inline_keyboard
            for button in row
        ]
        self.assertIn("br:audience", callbacks)
        self.assertIn("br:history", callbacks)
        self.assertIn("br:schedule", callbacks)

    def test_scheduled_broadcast_window_and_persistence(self):
        self.assertEqual(main.parse_schedule_delay_window("60"), (60, 60))
        self.assertEqual(main.parse_schedule_delay_window("90-30"), (30, 90))
        with self.assertRaises(ValueError):
            main.parse_schedule_delay_window("0")

        schedule_id = main.create_scheduled_broadcast(808, 1000, "+70000000001", 123456)
        scheduled = main.list_pending_scheduled_broadcasts()
        self.assertTrue(any(item["id"] == schedule_id for item in scheduled))
        main.update_scheduled_broadcast(schedule_id, "cancelled")
        self.assertFalse(any(item["id"] == schedule_id for item in main.list_pending_scheduled_broadcasts()))

    def test_broadcast_button_offers_chats_and_direct_messages(self):
        callbacks = [
            button.callback_data
            for row in main.broadcast_mode_kb(708).inline_keyboard
            for button in row
        ]
        self.assertIn("ui:broadcast_chats", callbacks)
        self.assertIn("ui:broadcast_dm", callbacks)

    def test_parse_dm_usernames_from_text_and_links(self):
        usernames = main.parse_dm_usernames(
            "username\n@AliceUser, bob_user; https://t.me/CarolTest\n"
            "https://t.me/+InviteHash @AliceUser invalid!"
        )
        self.assertEqual(usernames, ["AliceUser", "bob_user", "CarolTest"])

    def test_dm_broadcast_settings_are_customer_isolated_and_have_own_delay(self):
        first_uid = 709
        second_uid = 710
        main.set_dm_broadcast_targets(first_uid, ["AliceUser", "bob_user"], "first.txt")
        main.set_dm_broadcast_targets(second_uid, ["CarolTest"], "second.csv")
        main.set_dm_broadcast_delay(first_uid, 17)
        main.set_broadcast_delay(first_uid, 180)

        first = main.get_dm_broadcast_settings(first_uid)
        second = main.get_dm_broadcast_settings(second_uid)
        self.assertEqual(first[2], 17)
        self.assertEqual(first[3], ["AliceUser", "bob_user"])
        self.assertEqual(second[3], ["CarolTest"])
        self.assertEqual(main.get_broadcast_settings(first_uid)[2], 180)

    def test_dm_broadcast_menu_has_start_and_stop(self):
        callbacks = [
            button.callback_data
            for row in main.dm_broadcast_menu_kb(711).inline_keyboard
            for button in row
        ]
        self.assertIn("dm:upload", callbacks)
        self.assertIn("dm:start", callbacks)
        self.assertIn("dm:stop", callbacks)

    def test_buy_panel_fits_telegram_caption_and_shows_bundle_savings(self):
        text = main.buy_panel_text(1001)
        self.assertLess(len(text), 1024)
        self.assertIn("$10", text)
        self.assertIn("выгода −17%", text)
        self.assertGreater(main.plan_saving_percent(main.PLANS[3]), 0)
        self.assertEqual(main.plan_saving_usd(main.PLANS[2]), 1)

    def test_quick_menu_exposes_daily_bonus_and_profile(self):
        callbacks = [
            button.callback_data
            for row in main.quick_menu_kb(1003).inline_keyboard
            for button in row
        ]
        self.assertIn("ui:bonus", callbacks)
        self.assertIn("ui:profile", callbacks)

    def test_paywall_offers_trial_to_new_user_and_hides_it_after_trial(self):
        fresh_uid = 1002
        callbacks = [
            button.callback_data
            for row in main.trial_or_buy_kb(fresh_uid).inline_keyboard
            for button in row
        ]
        self.assertIn("ui:trial", callbacks)
        self.assertIn("ui:buy", callbacks)
        main.grant_trial(fresh_uid)
        callbacks_after = [
            button.callback_data
            for row in main.trial_or_buy_kb(fresh_uid).inline_keyboard
            for button in row
        ]
        self.assertNotIn("ui:trial", callbacks_after)
        self.assertIn("ui:buy", callbacks_after)

    def test_welcome_cta_offers_trial_and_tariffs(self):
        callbacks = [
            button.callback_data
            for row in main.welcome_cta_kb(1012).inline_keyboard
            for button in row
        ]
        self.assertIn("ui:trial", callbacks)
        self.assertIn("ui:buy", callbacks)
        self.assertIn("ui:add_acc", callbacks)

    def test_daily_bonus_requires_active_subscription(self):
        with self.assertRaises(RuntimeError) as ctx:
            main.claim_daily_bonus(1004)
        self.assertEqual(str(ctx.exception), "no_sub")

    def test_daily_bonus_extends_subscription_and_grows_streak(self):
        uid = 1005
        start_exp = main.grant_subscription_days(uid, 10)
        day1 = main.now_ts() + 5
        hours1, streak1, exp1 = main.claim_daily_bonus(uid, current_ts=day1)
        self.assertEqual((hours1, streak1), (main.DAILY_BONUS_HOURS[0], 1))
        self.assertEqual(exp1, max(day1, start_exp) + hours1 * 3600)
        with self.assertRaises(RuntimeError) as ctx:
            main.claim_daily_bonus(uid, current_ts=day1 + 60)
        self.assertEqual(str(ctx.exception), "already")
        hours2, streak2, exp2 = main.claim_daily_bonus(uid, current_ts=day1 + 86400)
        self.assertEqual((hours2, streak2), (main.DAILY_BONUS_HOURS[1], 2))
        self.assertEqual(exp2, exp1 + hours2 * 3600)
        hours3, streak3, _ = main.claim_daily_bonus(uid, current_ts=day1 + 3 * 86400)
        self.assertEqual((hours3, streak3), (main.DAILY_BONUS_HOURS[0], 1))

    def test_referral_milestone_grants_days_when_friend_activates_trial(self):
        referrer = 1006
        friend = 1007
        now = main.now_ts()
        with main.db() as c:
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (referrer, now))
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (friend, now))
        self.assertTrue(main.attach_referrer_if_possible(friend, referrer))
        self.assertEqual(main.check_referral_milestones(referrer), [])
        main.grant_trial(friend)
        self.assertEqual(main.count_activated_referrals(referrer), 1)
        before_exp = main.sub_expire(referrer)
        self.assertEqual(main.check_referral_milestones(referrer), [(1, 2)])
        self.assertGreaterEqual(main.sub_expire(referrer), before_exp + 2 * 86400)
        self.assertEqual(main.check_referral_milestones(referrer), [])

    def test_due_notifications_include_trial_ending_and_are_deduplicated(self):
        uid = 1008
        now = main.now_ts()
        exp = now + 2 * 3600
        with main.db() as c:
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (uid, now))
            c.execute(
                """
                INSERT INTO subs (user_id, expire_ts, trial_used) VALUES (?,?,1)
                ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts, trial_used=excluded.trial_used
                """,
                (uid, exp),
            )
        due = main.collect_due_notifications(now)
        mine = [item for item in due if item["user_id"] == uid]
        self.assertEqual([item["kind"] for item in mine], ["trial_ending"])
        self.assertIn("Пробный доступ заканчивается", mine[0]["text"])
        main.mark_notification_sent(uid, "trial_ending", str(exp), now)
        due_again = main.collect_due_notifications(now)
        self.assertEqual([item for item in due_again if item["user_id"] == uid], [])

    def test_due_notifications_remind_paid_subscription_before_expiry(self):
        uid = 1009
        now = main.now_ts()
        exp = now + 3 * 86400 - 100
        with main.db() as c:
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (uid, now - 30 * 86400))
            c.execute(
                """
                INSERT OR REPLACE INTO invoices (invoice_id, user_id, days, usd, asset, status, created_ts)
                VALUES (?,?,?,?,?,?,?)
                """,
                (909001, uid, 30, 4, "USDT", "paid", now - 86400),
            )
            c.execute(
                """
                INSERT INTO subs (user_id, expire_ts, trial_used) VALUES (?,?,1)
                ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts, trial_used=excluded.trial_used
                """,
                (uid, exp),
            )
        due = main.collect_due_notifications(now)
        mine = [item for item in due if item["user_id"] == uid]
        self.assertEqual([item["kind"] for item in mine], ["paid_ending_3d"])

    def test_paid_reminder_dedup_survives_expiry_change_from_bonus(self):
        uid = 1013
        now = main.now_ts()
        exp = now + 3 * 86400 - 100
        with main.db() as c:
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (uid, now - 30 * 86400))
            c.execute(
                """
                INSERT OR REPLACE INTO invoices (invoice_id, user_id, days, usd, asset, status, created_ts)
                VALUES (?,?,?,?,?,?,?)
                """,
                (909003, uid, 30, 4, "USDT", "paid", now - 86400),
            )
            c.execute(
                """
                INSERT INTO subs (user_id, expire_ts, trial_used) VALUES (?,?,1)
                ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts, trial_used=excluded.trial_used
                """,
                (uid, exp),
            )
        due = [item for item in main.collect_due_notifications(now) if item["user_id"] == uid]
        self.assertEqual([item["kind"] for item in due], ["paid_ending_3d"])
        main.mark_notification_sent(uid, "paid_ending_3d", str(exp), now)
        main.extend_subscription_seconds(uid, 3600)
        due_after_bonus = [
            item for item in main.collect_due_notifications(now + 300) if item["user_id"] == uid
        ]
        self.assertEqual(due_after_bonus, [])

    def test_unpaid_invoice_gets_one_reminder_while_alive(self):
        uid = 1010
        now = main.now_ts()
        created = now - main.INVOICE_REMIND_AFTER - 60
        with main.db() as c:
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (uid, now))
            c.execute(
                """
                INSERT OR REPLACE INTO invoices
                    (invoice_id, user_id, days, usd, asset, status, created_ts, pay_url)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (909002, uid, 30, 4, "USDT", "pending", created, "https://t.me/CryptoBot?start=pay_test"),
            )
        due = main.collect_due_notifications(now)
        mine = [item for item in due if item["user_id"] == uid]
        self.assertEqual([item["kind"] for item in mine], ["invoice_remind"])
        main.mark_notification_sent(uid, "invoice_remind", "909002", now)
        due_again = main.collect_due_notifications(now)
        self.assertEqual([item for item in due_again if item["user_id"] == uid], [])

    def test_profile_shows_level_and_achievements(self):
        uid = 1011
        now = main.now_ts()
        with main.db() as c:
            c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (uid, now - 3 * 86400))
        main.grant_subscription_days(uid, 5)
        stats = main.user_growth_stats(uid)
        self.assertGreaterEqual(stats["days_with_bot"], 4)
        text = main.build_profile_text(uid)
        self.assertLess(len(text), 1024)
        self.assertIn("Твой профиль", text)
        self.assertIn("Достижения", text)

    def test_admin_overview_reports_conversion(self):
        text = main.admin_overview_text()
        self.assertIn("Сводка по боту", text)
        self.assertIn("конверсия", text)

    def test_admin_price_change_updates_all_user_pricing(self):
        uid = 1101
        try:
            updated = main.set_plan_price(1, usd=5.5)
            self.assertEqual(updated["usd"], 5.5)
            main.set_plan_price(3, usd=9)
            plans = main.get_plans()
            self.assertEqual(plans[1]["usd"], 5.5)
            self.assertEqual(plans[3]["usd"], 9)
            self.assertEqual(plans[3]["old_usd"], 12)
            self.assertEqual(main.min_plan_usd(), 5.5)

            panel = main.buy_panel_text(uid)
            self.assertIn("$5.50", panel)
            self.assertIn("$9", panel)
            self.assertIn("выгода −25%", panel)
            self.assertLess(len(panel), 1024)
            self.assertIn("$5.50", main.paywall_text(uid, "📣 Рассылка"))
            self.assertIn("$5.50", main.subscription_status_text(uid))

            details = main.plan_details_text(3)
            self.assertIn("$9", details)
            self.assertIn("$12", details)
            self.assertIn("−25%", details)

            button_texts = [b.text for row in main.buy_plan_kb(uid).inline_keyboard for b in row]
            self.assertIn("⭐ 1 месяц — $5.50", button_texts)
            self.assertIn("⭐ 3 месяца — $9 · −25%", button_texts)

            admin_text = main.admin_prices_text()
            self.assertIn("$5.50", admin_text)
            self.assertIn("$9", admin_text)
            self.assertIn("зачёркнуто $12", admin_text)
            self.assertIn("$12", main.admin_plan_text(3))
        finally:
            main.reset_plan_prices()
        self.assertEqual(main.get_plans()[1]["usd"], 4)

    def test_admin_price_validation_and_reset(self):
        try:
            with self.assertRaises(ValueError) as ctx:
                main.set_plan_price(1, usd=0)
            self.assertEqual(str(ctx.exception), "price_too_low")
            with self.assertRaises(ValueError) as ctx:
                main.set_plan_price(1, old_usd=4)
            self.assertEqual(str(ctx.exception), "old_must_exceed_price")
            with self.assertRaises(ValueError) as ctx:
                main.set_plan_price(99, usd=5)
            self.assertEqual(str(ctx.exception), "unknown_plan")
            self.assertEqual(main.get_plans()[1]["usd"], 4)

            main.set_plan_price(3, usd=13)
            self.assertNotIn("old_usd", main.get_plans()[3])
            self.assertEqual(main.plan_saving_percent(main.get_plans()[3]), 0)

            main.set_plan_price(3, old_usd=15)
            self.assertEqual(main.get_plans()[3]["old_usd"], 15)
            main.set_plan_price(3, clear_discount=True)
            self.assertNotIn("old_usd", main.get_plans()[3])

            main.set_plan_price(2, usd=9.99, old_usd=12)
            self.assertEqual(main.get_plans()[2]["usd"], 9.99)
            self.assertIn("$9.99", main.plan_details_text(2))
            main.reset_plan_prices(2)
            self.assertEqual(main.get_plans()[2], main.PLANS[2])
        finally:
            main.reset_plan_prices()
        for months, plan in main.PLANS.items():
            self.assertEqual(main.get_plans()[months], plan)

    def test_parse_price_input_accepts_formats(self):
        self.assertEqual(main.parse_price_input("9"), 9.0)
        self.assertEqual(main.parse_price_input("9,5"), 9.5)
        self.assertEqual(main.parse_price_input(" $9.99 "), 9.99)
        self.assertIsNone(main.parse_price_input("abc"))
        self.assertIsNone(main.parse_price_input(""))
        self.assertIsNone(main.parse_price_input("nan"))
        self.assertIsNone(main.parse_price_input("inf"))

    def test_admin_price_controls_are_reachable_from_admin_section(self):
        callbacks = [b.callback_data for row in main.section_admin_kb(1).inline_keyboard for b in row]
        self.assertIn("ui:admin_prices", callbacks)
        price_cbs = [b.callback_data for row in main.admin_prices_kb().inline_keyboard for b in row]
        self.assertIn("admin:price:1", price_cbs)
        self.assertIn("admin:prices:reset", price_cbs)
        plan_cbs = [b.callback_data for row in main.admin_plan_kb(3).inline_keyboard for b in row]
        self.assertIn("admin:pricedit:3:usd", plan_cbs)
        self.assertIn("admin:pricedit:3:old", plan_cbs)
        self.assertIn("admin:pricedel:3", plan_cbs)
        self.assertIn("admin:pricereset:3", plan_cbs)


class AsyncBotCoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_proxy_is_checked_against_telegram(self):
        original_builder = main.build_login_client
        original_cleanup = main.cleanup_session_files
        events = []

        class FakeClient:
            async def connect(self):
                events.append("connect")

            async def __call__(self, request):
                events.append(request.__class__.__name__)
                return object()

            async def disconnect(self):
                events.append("disconnect")

        def fake_builder(session_path, proxy_url=""):
            events.append((session_path, proxy_url))
            return FakeClient()

        try:
            main.build_login_client = fake_builder
            main.cleanup_session_files = lambda path: None
            await main.verify_login_proxy(123, "socks5://127.0.0.1:1080")
            self.assertEqual(events[1:4], ["connect", "GetConfigRequest", "disconnect"])
            self.assertEqual(events[0][1], "socks5://127.0.0.1:1080")
        finally:
            main.build_login_client = original_builder
            main.cleanup_session_files = original_cleanup

    async def test_login_client_rebuild_keeps_selected_proxy(self):
        uid = 8999
        proxy_url = "socks5://user:pass@127.0.0.1:1080"
        original_builder = main.build_login_client
        original_cleanup = main.cleanup_session_files
        built_with = []

        class OldClient:
            async def disconnect(self):
                return None

        class NewClient:
            async def connect(self):
                return None

        def fake_builder(session_path, selected_proxy=""):
            built_with.append((session_path, selected_proxy))
            return NewClient()

        state = {
            "phone": "+447700900123",
            "session_path": "temporary-login-session",
            "client": OldClient(),
            "proxy_url": proxy_url,
            "resend_count": 0,
        }
        try:
            main.build_login_client = fake_builder
            main.cleanup_session_files = lambda path: None
            await main.rebuild_pending_login_client(uid, state)
            self.assertEqual(built_with, [("temporary-login-session", proxy_url)])
            self.assertEqual(state["step"], "code")
            self.assertEqual(state["proxy_url"], proxy_url)
        finally:
            main.build_login_client = original_builder
            main.cleanup_session_files = original_cleanup

    async def test_phone_code_request_uses_telegram_delivery_and_server_timeout(self):
        uid = 9000
        original_log_event = main.log_event

        class FakeSent:
            phone_code_hash = "phone-hash"
            type = main.types.auth.SentCodeTypeApp(length=5)
            next_type = main.types.auth.CodeTypeSms()
            timeout = 90

        class FakeClient:
            def __init__(self):
                self.phones = []

            def is_connected(self):
                return True

            async def send_code_request(self, phone):
                self.phones.append(phone)
                return FakeSent()

        class FakeMessage:
            def __init__(self):
                self.answers = []

            async def answer(self, text, **kwargs):
                self.answers.append((text, kwargs))

        client = FakeClient()
        message = FakeMessage()
        started_at = main.now_ts()
        try:
            main.log_event = lambda *args, **kwargs: None
            main.pending_add[uid] = {
                "step": "code",
                "client": client,
                "phone": "+447700900123",
                "resend_count": 0,
                "code_flood_wait_until": 0,
            }

            result = await main.request_login_code(uid, message)

            state = main.pending_add[uid]
            self.assertTrue(result)
            self.assertEqual(client.phones, ["+447700900123"])
            self.assertEqual(state["phone_code_hash"], "phone-hash")
            self.assertEqual(state["code_next_type"], "codetypesms")
            self.assertGreaterEqual(state["code_resend_available_ts"], started_at + 90)
            self.assertIn("служебный чат Telegram", message.answers[-1][0])
            self.assertIn("по SMS", message.answers[-1][0])
        finally:
            main.log_event = original_log_event
            main.pending_add.pop(uid, None)

    async def test_phone_login_code_is_submitted_from_keypad_buffer(self):
        uid = 9001
        original_log_event = main.log_event
        original_finalize = main.finalize_login_success
        finalized = []

        class FakeClient:
            def __init__(self):
                self.calls = []

            def is_connected(self):
                return True

            async def sign_in(self, **kwargs):
                self.calls.append(kwargs)

        class FakeMessage:
            async def answer(self, text, **kwargs):
                return None

        async def fake_finalize(target_uid, state, message, phone=None):
            finalized.append((target_uid, phone))
            main.pending_add.pop(target_uid, None)

        client = FakeClient()
        try:
            main.log_event = lambda *args, **kwargs: None
            main.finalize_login_success = fake_finalize
            main.pending_add[uid] = {
                "step": "code",
                "client": client,
                "phone": "+79991234567",
                "phone_code_hash": "hash",
                "code_length": 5,
                "code_buffer": "12345",
                "resend_count": 1,
            }

            result = await main.submit_login_code(uid, FakeMessage(), "12345")

            self.assertTrue(result)
            self.assertEqual(
                client.calls,
                [{"phone": "+79991234567", "code": "12345", "phone_code_hash": "hash"}],
            )
            self.assertEqual(finalized, [(uid, "+79991234567")])
        finally:
            main.log_event = original_log_event
            main.finalize_login_success = original_finalize
            main.pending_add.pop(uid, None)

    async def test_subscription_sleep_stops_quickly(self):
        uid = 505
        phone = "+72222222222"
        main.stop_flags.setdefault(uid, {})[phone] = True
        result = await asyncio.wait_for(main.sleep_with_subscription_stop(uid, phone, 3600), timeout=1)
        self.assertFalse(result)

    async def test_dm_broadcast_sleep_stops_quickly(self):
        key = "712:+76666666666"
        main.dm_broadcast_stop_flags[key] = True
        try:
            result = await asyncio.wait_for(main.sleep_with_dm_broadcast_stop(key, 3600), timeout=1)
            self.assertFalse(result)
        finally:
            main.dm_broadcast_stop_flags.pop(key, None)

    async def test_dm_broadcast_sends_only_configured_customer_targets(self):
        uid = 713
        phone = "+77777777777"
        original_db_path = main.DB_PATH
        original_bot = main.bot
        original_get_client = main.get_client
        original_refresh = main.refresh_stats_box
        original_user_type = main.types.User
        temp_dir = tempfile.mkdtemp(prefix="joinflow-dm-run-tests-")

        class FakeUser:
            bot = False

        class FakeClient:
            def __init__(self):
                self.sent = []

            async def get_entity(self, username):
                self.sent.append(("resolved", username))
                return FakeUser()

            async def send_message(self, entity, text, **kwargs):
                self.sent.append(("message", text))

        class FakeBot:
            def __init__(self):
                self.messages = []

            async def send_message(self, chat_id, text, **kwargs):
                self.messages.append((chat_id, text))

        fake_client = FakeClient()

        async def fake_get_client(target_uid, target_phone):
            self.assertEqual((target_uid, target_phone), (uid, phone))
            return fake_client

        async def fake_refresh(_uid):
            return None

        try:
            main.DB_PATH = os.path.join(temp_dir, "test.db")
            main.init_db()
            main.set_dm_broadcast_text(uid, "Hello")
            main.set_dm_broadcast_targets(uid, ["AliceUser"], "targets.txt")
            main.bot = FakeBot()
            main.get_client = fake_get_client
            main.refresh_stats_box = fake_refresh
            main.types.User = FakeUser

            await main.run_dm_broadcast(uid, 1000, phone)

            self.assertEqual(fake_client.sent, [("resolved", "AliceUser"), ("message", "Hello")])
            self.assertEqual(main.dm_broadcast_progress[uid][phone]["status"], "finished")
            self.assertEqual(main.dm_broadcast_progress[uid][phone]["sent"], 1)
        finally:
            main.DB_PATH = original_db_path
            main.bot = original_bot
            main.get_client = original_get_client
            main.refresh_stats_box = original_refresh
            main.types.User = original_user_type
            main.dm_broadcast_progress.pop(uid, None)
            shutil.rmtree(temp_dir, ignore_errors=True)

    async def test_daily_bonus_panel_claims_and_reports_already_claimed(self):
        uid = 9105
        original_db_path = main.DB_PATH
        original_bot = main.bot
        original_assets = main.ASSETS_DIR
        temp_dir = tempfile.mkdtemp(prefix="joinflow-bonus-tests-")
        sent = []

        class FakeBot:
            async def send_photo(self, chat_id, photo, caption=None, reply_markup=None, **kwargs):
                sent.append((chat_id, caption, reply_markup))

        try:
            main.DB_PATH = os.path.join(temp_dir, "test.db")
            main.ASSETS_DIR = os.path.join(temp_dir, "assets")
            os.makedirs(main.ASSETS_DIR, exist_ok=True)
            main.init_db()
            main.bot = FakeBot()

            main.grant_subscription_days(uid, 2)
            before = main.sub_expire(uid)
            await main.handle_daily_bonus_claim(500, uid)

            self.assertEqual(len(sent), 1)
            chat_id, caption, markup = sent[0]
            self.assertEqual(chat_id, 500)
            self.assertIn("Бонус дня получен", caption)
            self.assertLess(len(caption), 1024)
            self.assertGreater(main.sub_expire(uid), before)
            callbacks = [b.callback_data for row in markup.inline_keyboard for b in row]
            self.assertIn("ui:buy", callbacks)

            await main.handle_daily_bonus_claim(500, uid)
            self.assertEqual(len(sent), 2)
            self.assertIn("уже получен", sent[1][1])
        finally:
            main.DB_PATH = original_db_path
            main.bot = original_bot
            main.ASSETS_DIR = original_assets
            shutil.rmtree(temp_dir, ignore_errors=True)

    async def test_admin_price_input_flow_via_chat_message(self):
        admin_uid = 9201
        original_bot = main.bot
        original_db_path = main.DB_PATH
        original_admin_ids = set(main.ADMIN_IDS)
        original_assets = main.ASSETS_DIR
        temp_dir = tempfile.mkdtemp(prefix="joinflow-price-tests-")
        sent = []

        class FakeBot:
            async def send_photo(self, chat_id, photo, caption=None, reply_markup=None, **kwargs):
                sent.append((chat_id, caption, reply_markup))

        class FakeUser:
            def __init__(self, user_id):
                self.id = user_id
                self.username = f"user{user_id}"
                self.first_name = "Admin"
                self.last_name = None

        class FakeChat:
            id = 777

        class FakeMessage:
            def __init__(self, text, user_id=admin_uid):
                self.text = text
                self.from_user = FakeUser(user_id)
                self.chat = FakeChat()
                self.answers = []

            async def answer(self, text, **kwargs):
                self.answers.append((text, kwargs))

        try:
            main.DB_PATH = os.path.join(temp_dir, "test.db")
            main.ASSETS_DIR = os.path.join(temp_dir, "assets")
            os.makedirs(main.ASSETS_DIR, exist_ok=True)
            main.init_db()
            main.bot = FakeBot()
            main.add_admin(admin_uid)

            main.pending_admin_price[admin_uid] = {"months": 1, "field": "usd"}
            msg = FakeMessage("9,5")
            await main.fallback(msg)
            self.assertEqual(main.get_plans()[1]["usd"], 9.5)
            self.assertEqual(len(sent), 1)
            self.assertIn("Новая цена", sent[0][1])
            self.assertLess(len(sent[0][1]), 1024)
            self.assertNotIn(admin_uid, main.pending_admin_price)

            main.pending_admin_price[admin_uid] = {"months": 1, "field": "old"}
            bad = FakeMessage("5")
            await main.fallback(bad)
            self.assertEqual(len(sent), 1)
            self.assertIn("должна быть больше", bad.answers[0][0])
            self.assertIn(admin_uid, main.pending_admin_price)

            good = FakeMessage("15")
            await main.fallback(good)
            self.assertEqual(main.get_plans()[1]["old_usd"], 15)
            self.assertEqual(len(sent), 2)
            self.assertIn("Старая цена", sent[1][1])

            non_admin = 9202
            main.pending_admin_price[non_admin] = {"months": 1, "field": "usd"}
            denied = FakeMessage("1", user_id=non_admin)
            await main.fallback(denied)
            self.assertIn("Только для админов", denied.answers[0][0])
            self.assertEqual(main.get_plans()[1]["usd"], 9.5)
        finally:
            main.pending_admin_price.pop(admin_uid, None)
            main.pending_admin_price.pop(9202, None)
            main.DB_PATH = original_db_path
            main.bot = original_bot
            main.ADMIN_IDS.clear()
            main.ADMIN_IDS.update(original_admin_ids)
            main.ASSETS_DIR = original_assets
            shutil.rmtree(temp_dir, ignore_errors=True)

    async def test_prune_missing_sessions_is_isolated_by_customer(self):
        missing_uid = 901
        other_uid = 902
        phone = "+75555555555"
        original_db_path = main.DB_PATH
        temp_dir = tempfile.mkdtemp(prefix="joinflow-prune-tests-")
        try:
            main.DB_PATH = os.path.join(temp_dir, "test.db")
            main.init_db()
            missing_session = os.path.join(temp_dir, "missing-session")
            existing_session = os.path.join(temp_dir, "existing-session")
            with open(f"{existing_session}.session", "wb") as f:
                f.write(b"session")

            main.save_account(missing_uid, phone, missing_session)
            main.save_account(other_uid, phone, existing_session)
            deleted, checked = await main.prune_missing_session_accounts(missing_uid)

            self.assertEqual((deleted, checked), (1, 1))
            self.assertEqual(main.list_accounts(missing_uid), [])
            self.assertEqual(len(main.list_accounts(other_uid)), 1)
        finally:
            main.DB_PATH = original_db_path
            shutil.rmtree(temp_dir, ignore_errors=True)


class WheelPromoAuthUiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_db_path = main.DB_PATH
        self.original_assets = main.ASSETS_DIR
        self.original_bot = main.bot
        self.original_admin_ids = set(main.ADMIN_IDS)
        self.temp_dir = tempfile.mkdtemp(prefix="joinflow-feature-tests-")
        main.DB_PATH = os.path.join(self.temp_dir, "test.db")
        main.ASSETS_DIR = os.path.join(self.temp_dir, "assets")
        os.makedirs(main.ASSETS_DIR, exist_ok=True)
        main.init_db()

    def tearDown(self):
        main.DB_PATH = self.original_db_path
        main.ASSETS_DIR = self.original_assets
        main.bot = self.original_bot
        main.ADMIN_IDS.clear()
        main.ADMIN_IDS.update(self.original_admin_ids)
        main.pending_promo_code.clear()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_wheel_requires_subscription_and_enforces_daily_cooldown(self):
        uid = 7101
        with self.assertRaises(RuntimeError):
            main.spin_wheel(uid, forced_prize_id="hours4")

        main.grant_subscription_days(uid, 30)
        now = main.now_ts()
        before_expire = main.sub_expire(uid)

        first = main.spin_wheel(uid, forced_prize_id="hours4", ts=now)
        self.assertEqual(first["prize"]["id"], "hours4")
        self.assertEqual(first["new_expire"], before_expire + 4 * 3600)
        self.assertEqual(main.sub_expire(uid), before_expire + 4 * 3600)

        with self.assertRaises(RuntimeError):
            main.spin_wheel(uid, forced_prize_id="hours1", ts=now + 3600)

        before_second = main.get_wheel_state(uid, ts=now + main.WHEEL_COOLDOWN_SECONDS + 1)
        self.assertTrue(before_second["can_spin"])
        second = main.spin_wheel(
            uid, forced_prize_id="day1", ts=now + main.WHEEL_COOLDOWN_SECONDS + 1
        )
        self.assertEqual(second["new_expire"], before_expire + 4 * 3600 + 86400)
        state = main.get_wheel_state(uid, ts=now + 2 * main.WHEEL_COOLDOWN_SECONDS + 2)
        self.assertEqual(state["spins_count"], 2)
        self.assertEqual(state["last_prize_id"], "day1")
        self.assertTrue(state["can_spin"])

        with self.assertRaises(ValueError):
            main.spin_wheel(
                uid, forced_prize_id="unknown", ts=now + 2 * main.WHEEL_COOLDOWN_SECONDS + 2
            )

    def test_wheel_promo_and_balance_prizes_are_applied_instantly(self):
        now = main.now_ts()

        promo_uid = 7102
        main.grant_subscription_days(promo_uid, 30)
        promo_result = main.spin_wheel(promo_uid, forced_prize_id="promo15", ts=now)
        promo = promo_result["promo"]
        self.assertIsNotNone(promo)
        self.assertEqual(promo["percent"], 15)
        self.assertTrue(promo_result["promo_selected"])
        selected = main.get_selected_promo(promo_uid, ts=now)
        self.assertEqual(selected["code"], promo["code"])
        self.assertEqual(main.apply_promo_to_price(10, selected), 8.5)
        result_text = main.wheel_result_text(promo_result, promo_uid)
        self.assertIn(promo["code"], result_text)
        self.assertIn("применён", result_text)

        balance_uid = 7103
        main.grant_subscription_days(balance_uid, 30)
        balance_result = main.spin_wheel(balance_uid, forced_prize_id="balance025", ts=now)
        self.assertEqual(balance_result["balance_added"], 0.25)
        with main.db() as c:
            row = c.execute(
                "SELECT ref_balance_usd, ref_total_earned_usd FROM users WHERE user_id=?",
                (balance_uid,),
            ).fetchone()
        self.assertAlmostEqual(float(row["ref_balance_usd"]), 0.25)
        self.assertAlmostEqual(float(row["ref_total_earned_usd"]), 0.25)
        self.assertIn("$0.25", main.wheel_result_text(balance_result, balance_uid))

    def test_promo_validation_lifecycle_and_price_floor(self):
        uid = 7110
        now = main.now_ts()
        self.assertEqual(main.normalize_promo_code("jf ab12cd"), "JF-AB12CD")
        self.assertEqual(main.normalize_promo_code("ab12cd"), "JF-AB12CD")

        promo = main.create_promo_code(uid, 10, ts=now)
        code = promo["code"]
        self.assertTrue(code.startswith("JF-"))
        self.assertEqual(main.get_promo(code)["user_id"], uid)

        selected, error = main.select_promo(uid, code.lower().replace("-", " "), ts=now + 5)
        self.assertEqual(error, "")
        self.assertEqual(selected["code"], code)
        self.assertEqual(main.get_selected_promo(uid, ts=now + 5)["code"], code)

        self.assertEqual(main.validate_promo_for_user(code, uid + 1, ts=now)[1], "not_yours")
        self.assertEqual(
            main.validate_promo_for_user(code, uid, ts=now + main.PROMO_CODE_TTL_SECONDS + 1)[1],
            "expired",
        )
        self.assertEqual(main.validate_promo_for_user("JF-NOPE00", uid, ts=now)[1], "not_found")

        self.assertEqual(main.apply_promo_to_price(0.5, {"percent": 50}), main.PROMO_CODE_MIN_PRICE_USD)
        self.assertEqual(main.apply_promo_to_price(10, None), 10.0)

        main.mark_promo_used(code)
        self.assertEqual(main.validate_promo_for_user(code, uid, ts=now + 10)[1], "used")
        self.assertIsNone(main.get_selected_promo(uid, ts=now + 10))
        main.clear_selected_promo(uid)

    async def test_buy_callback_uses_promo_and_paid_invoice_consumes_it(self):
        uid = 7120
        now = main.now_ts()
        promo = main.create_promo_code(uid, 15, ts=now)
        code = promo["code"]
        main.select_promo(uid, code, ts=now)

        buy_kb_buttons = [
            button
            for row in main.buy_plan_kb(uid).inline_keyboard
            for button in row
        ]
        promo_clear_buttons = [
            button for button in buy_kb_buttons if button.callback_data == "buy:promo_clear"
        ]
        self.assertEqual(len(promo_clear_buttons), 1)
        self.assertIn("−15%", promo_clear_buttons[0].text)
        plan_buttons = [
            button for button in buy_kb_buttons if str(button.callback_data).startswith("buy:plan:")
        ]
        self.assertTrue(plan_buttons)
        self.assertTrue(all("вместо" in button.text for button in plan_buttons))
        self.assertIn("−15%", main.buy_panel_text(uid))

        original_create = main.crypto_create_invoice_usd
        original_send_panel = main.send_panel_photo
        captured = {}
        sent_panels = []
        bot_messages = []

        async def fake_create_invoice_usd(usd_amount, asset, payload, desc):
            captured.update(
                {"usd_amount": usd_amount, "asset": asset, "payload": payload, "desc": desc}
            )
            return {"invoice_id": 8001, "bot_invoice_url": "https://pay.example/8001"}

        async def fake_send_panel_photo(chat_id, image_kind, caption, reply_markup=None, image_path=None):
            sent_panels.append((chat_id, image_kind, caption, reply_markup, image_path))

        class FakeBot:
            async def send_message(self, *args, **kwargs):
                bot_messages.append((args, kwargs))

            async def send_photo(self, *args, **kwargs):
                return None

        class FakeUser:
            id = uid
            username = "promo_tester"
            first_name = "Promo"
            last_name = "Tester"

        class FakeChat:
            id = uid

        class FakeMessage:
            chat = FakeChat()

            async def answer(self, *args, **kwargs):
                return None

            async def edit_reply_markup(self, *args, **kwargs):
                return None

        class FakeCallback:
            from_user = FakeUser()
            data = "buy:asset:1:USDT"
            message = FakeMessage()

            async def answer(self, *args, **kwargs):
                return None

        try:
            main.crypto_create_invoice_usd = fake_create_invoice_usd
            main.send_panel_photo = fake_send_panel_photo
            main.bot = FakeBot()

            await main.callbacks(FakeCallback())

            expected_usd = main.apply_promo_to_price(main.get_plans()[1]["usd"], promo)
            self.assertAlmostEqual(float(captured["usd_amount"]), expected_usd)
            self.assertIn("промо −15%", captured["desc"])
            self.assertEqual(captured["asset"], "USDT")
            self.assertEqual(sent_panels[-1][1], "invoice")
            self.assertIn(code, sent_panels[-1][2])
            self.assertIn("К оплате", sent_panels[-1][2])

            with main.db() as c:
                row = c.execute(
                    "SELECT usd, promo_code, status FROM invoices WHERE invoice_id=8001"
                ).fetchone()
            self.assertAlmostEqual(float(row["usd"]), expected_usd)
            self.assertEqual(row["promo_code"], code)
            self.assertEqual(row["status"], "pending")

            await main.process_paid_invoice(8001)

            with main.db() as c:
                inv = c.execute(
                    "SELECT status FROM invoices WHERE invoice_id=8001"
                ).fetchone()
                promo_row = c.execute(
                    "SELECT used_ts FROM promo_codes WHERE code=?", (code,)
                ).fetchone()
            self.assertEqual(inv["status"], "paid")
            self.assertGreater(int(promo_row["used_ts"]), 0)
            self.assertGreater(main.sub_expire(uid), now)
            self.assertEqual(main.validate_promo_for_user(code, uid)[1], "used")
            self.assertIsNone(main.get_selected_promo(uid))
        finally:
            main.crypto_create_invoice_usd = original_create
            main.send_panel_photo = original_send_panel

    def test_extract_login_code_accepts_plain_and_forwarded_formats(self):
        self.assertEqual(main.extract_login_code_from_text("12345"), "12345")
        self.assertEqual(main.extract_login_code_from_text("123 456"), "123456")
        self.assertEqual(main.extract_login_code_from_text("123-456"), "123456")
        self.assertEqual(main.extract_login_code_from_text("Login code: 54321"), "54321")
        self.assertEqual(main.extract_login_code_from_text("Код входа: 123456"), "123456")
        self.assertEqual(main.extract_login_code_from_text("  77777  "), "77777")
        self.assertEqual(main.extract_login_code_from_text("hello"), "")
        self.assertEqual(main.extract_login_code_from_text("12 34"), "")
        self.assertEqual(main.extract_login_code_from_text("order 12345 and 67890"), "")
        self.assertEqual(main.extract_login_code_from_text("1234567"), "")

    def test_auth_keyboard_and_guidance_explain_telegram_chat_delivery(self):
        class SentAppWithSms:
            type = main.types.auth.SentCodeTypeApp(length=5)
            next_type = main.types.auth.CodeTypeSms()
            timeout = 60

        class SentAppOnly:
            type = main.types.auth.SentCodeTypeApp(length=5)
            next_type = None
            timeout = 0

        text = main.describe_code_delivery(SentAppWithSms())
        self.assertIn("777000", text)
        self.assertIn("служебный чат Telegram", text)
        self.assertIn("по SMS", text)
        self.assertIn("сообщением", text)

        text_only = main.describe_code_delivery(SentAppOnly())
        self.assertIn("Новый код", text_only)
        self.assertIn("QR", text_only)

        help_text = main.auth_code_help_text()
        self.assertIn("777000", help_text)
        self.assertIn("не SMS", help_text)

        kb_sms = main.auth_code_kb(0, 5, via_app=True, next_type="codetypesms")
        labels = {
            button.callback_data: button.text
            for row in kb_sms.inline_keyboard
            for button in row
        }
        self.assertEqual(labels["auth:resend"], "📲 Получить код по SMS")
        self.assertEqual(labels["auth:help"], "❓ Где искать код")
        self.assertIn("auth:qr", labels)
        self.assertIn("auth:cancel", labels)

        kb_new = main.auth_code_kb(0, 5, via_app=True, next_type="")
        labels_new = {
            button.callback_data: button.text
            for row in kb_new.inline_keyboard
            for button in row
        }
        self.assertEqual(labels_new["auth:resend"], "🔄 Новый код")

        state_kb = main.auth_code_kb_for_state(
            {"code_length": 6, "code_via_app": False, "code_next_type": "codetypesms"}, 2
        )
        first_button = state_kb.inline_keyboard[0][0]
        self.assertEqual(first_button.text, "Код: ●●○○○○")

    def test_wheel_feature_present_in_menus_and_images_are_generated(self):
        uid = 7200
        for keyboard in (main.quick_menu_kb(uid), main.section_billing_kb(uid), main.profile_kb(uid)):
            callbacks = [
                button.callback_data for row in keyboard.inline_keyboard for button in row
            ]
            self.assertIn("ui:wheel", callbacks)

        for kind in ("wheel", "wheel_result", "promo", "pricing", "auth_code", "auth_2fa", "auth_help", "broadcast_dm", "invoice"):
            self.assertIn(kind, main.UI_BANNERS)
            path = main.get_ui_banner_path(kind)
            self.assertTrue(os.path.exists(path), path)
            self.assertGreater(os.path.getsize(path), 2000)

        static_path = main.build_wheel_image()
        win_path = main.build_wheel_image(3)
        self.assertTrue(os.path.exists(static_path))
        self.assertTrue(os.path.exists(win_path))
        self.assertNotEqual(static_path, win_path)
        self.assertGreater(os.path.getsize(static_path), 5000)
        self.assertGreater(os.path.getsize(win_path), 5000)


class WebWheelStatsBroadcastTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_db_path = main.DB_PATH
        self.original_assets = main.ASSETS_DIR
        self.original_bot = main.bot
        self.original_admin_ids = set(main.ADMIN_IDS)
        self.original_public_url = main.WEB_PUBLIC_URL
        self.original_web_enabled = main.WEB_ENABLED
        self.temp_dir = tempfile.mkdtemp(prefix="joinflow-web-tests-")
        main.DB_PATH = os.path.join(self.temp_dir, "test.db")
        main.ASSETS_DIR = os.path.join(self.temp_dir, "assets")
        os.makedirs(main.ASSETS_DIR, exist_ok=True)
        main.init_db()
        main.WEB_PUBLIC_URL = ""
        main.WEB_ENABLED = True

    async def test_prepare_panel_photo_compresses_large_poster(self):
        src = os.path.join(self.temp_dir, "big_poster.png")
        img = Image.frombytes("RGB", (1500, 1100), os.urandom(1500 * 1100 * 3))
        img.save(src, "PNG")
        self.assertGreater(os.path.getsize(src), 600 * 1024)
        out = main.prepare_panel_photo(src)
        self.assertTrue(out.endswith(".send.jpg"))
        self.assertTrue(os.path.exists(out))
        self.assertLess(os.path.getsize(out), os.path.getsize(src))
        self.assertEqual(main.prepare_panel_photo(src), out)
        small = os.path.join(self.temp_dir, "small.png")
        Image.new("RGB", (32, 32), (1, 2, 3)).save(small, "PNG")
        self.assertEqual(main.prepare_panel_photo(small), small)

    def tearDown(self):
        main.DB_PATH = self.original_db_path
        main.ASSETS_DIR = self.original_assets
        main.bot = self.original_bot
        main.WEB_PUBLIC_URL = self.original_public_url
        main.WEB_ENABLED = self.original_web_enabled
        main.ADMIN_IDS.clear()
        main.ADMIN_IDS.update(self.original_admin_ids)
        main.pending_broadcast_text.clear()
        main.pending_broadcast_delay.clear()
        main.pending_dm_username_file.clear()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_web_tokens_links_and_buttons_are_personal_and_stable(self):
        uid = 8101
        token = main.get_or_create_web_token(uid)
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(token, main.get_or_create_web_token(uid))
        self.assertEqual(main.get_uid_by_web_token(token), uid)
        self.assertIsNone(main.get_uid_by_web_token("invalid-token-value-1234567890"))
        self.assertIsNone(main.get_uid_by_web_token(""))
        other_token = main.get_or_create_web_token(uid + 1)
        self.assertNotEqual(token, other_token)
        self.assertEqual(main.get_uid_by_web_token(other_token), uid + 1)

        url = main.web_app_url(uid, "stats")
        self.assertIn("/app?t=" + token, url)
        self.assertTrue(url.endswith("tab=stats"))
        main.WEB_PUBLIC_URL = "https://joinflow.example.com"
        try:
            self.assertEqual(
                main.web_app_url(uid, "wheel"),
                f"https://joinflow.example.com/app?t={token}&tab=wheel",
            )
        finally:
            main.WEB_PUBLIC_URL = ""

        wheel_urls = [
            button.url
            for row in main.wheel_kb(uid).inline_keyboard
            for button in row
            if button.url
        ]
        self.assertTrue(any("/app?t=" in item and "tab=wheel" in item for item in wheel_urls))
        result_urls = [
            button.url
            for row in main.wheel_result_kb(
                uid,
                {
                    "index": 0,
                    "prize": main.WHEEL_PRIZES[0],
                    "new_expire": main.now_ts() + 3600,
                    "balance_added": 0.0,
                    "promo": None,
                    "promo_selected": False,
                },
            ).inline_keyboard
            for button in row
            if button.url
        ]
        self.assertTrue(any("tab=wheel" in item for item in result_urls))

        tools_callbacks = {
            button.callback_data
            for row in main.section_tools_kb(uid).inline_keyboard
            for button in row
            if button.callback_data
        }
        self.assertIn("ui:stats_full", tools_callbacks)
        self.assertIn("ui:web_panel", tools_callbacks)
        overview = main.admin_overview_text()
        self.assertIn("Вступлений в чаты", overview)
        self.assertIn("Вращений колеса", overview)
        for kind in ("stats_full", "web"):
            self.assertIn(kind, main.UI_BANNERS)
            path = main.get_ui_banner_path(kind)
            self.assertTrue(os.path.exists(path), path)

    async def test_wheel_animation_frames_and_gif_stop_on_winner(self):
        for index in (0, 2, 5, 7):
            angle = main.wheel_rotation_for_index(index)
            frame = main.render_wheel_frame(angle, highlight_index=index, size=512)
            radius = int(512 * 0.37)
            pixel = frame.getpixel((256, 256 - int(radius * 0.93)))
            r, g, b = main.WHEEL_PRIZES[index]["color"]
            expected = (min(255, int(r * 1.08) + 28), min(255, int(g * 1.08) + 28), min(255, int(b * 1.08) + 28))
            self.assertLessEqual(sum(abs(pixel[i] - expected[i]) for i in range(3)), 45, (index, pixel, expected))

        path = main.build_wheel_animation(5)
        self.assertTrue(os.path.exists(path), path)
        self.assertGreater(os.path.getsize(path), 20000)
        with Image.open(path) as image:
            self.assertTrue(getattr(image, "is_animated", False))
            self.assertEqual(image.n_frames, main.WHEEL_ANIM_FRAMES)
            image.seek(image.n_frames - 1)
            width, height = image.size
            radius = int(height * 0.37)
            pixel = image.convert("RGB").getpixel((width // 2, height // 2 - int(radius * 0.93)))
        r, g, b = main.WHEEL_PRIZES[5]["color"]
        expected = (min(255, int(r * 1.08) + 28), min(255, int(g * 1.08) + 28), min(255, int(b * 1.08) + 28))
        self.assertLessEqual(sum(abs(pixel[i] - expected[i]) for i in range(3)), 45, (pixel, expected))

    async def test_detailed_stats_summary_counts_activity_and_text(self):
        uid = 8103
        now = main.now_ts()
        day_start = main._stats_day_start(now)
        main.grant_subscription_days(uid, 10)
        ready_session = os.path.join(self.temp_dir, "ready-session")
        with open(f"{ready_session}.session", "wb") as f:
            f.write(b"session")
        main.save_account(uid, "+79990000011", ready_session)
        main.save_account(uid, "+79990000022", os.path.join(self.temp_dir, "missing-session"))
        with main.db() as c:
            for offset, level in ((1, "JOIN_OK"), (2, "JOIN_OK"), (3, "JOIN_FAIL")):
                c.execute(
                    "INSERT INTO logs (user_id, phone, level, message, ts) VALUES (?,?,?,?,?)",
                    (uid, "+79990000011", level, f"event-{offset}", day_start + offset),
                )
            c.execute(
                "INSERT INTO logs (user_id, phone, level, message, ts) VALUES (?,?,?,?,?)",
                (uid, "+79990000011", "JOIN_OK", "old-event", now - 20 * 86400),
            )
        run_id = main.create_broadcast_run(uid, "+79990000011")
        main.update_broadcast_run(
            run_id,
            "finished",
            {"target_groups": 10, "sent": 8, "failed": 2, "skipped_private": 1, "skipped_other": 3},
        )
        dm_run_id = main.create_dm_broadcast_run(uid, "+79990000011", 5)
        main.update_dm_broadcast_run(dm_run_id, "finished", {"target_users": 5, "sent": 4, "failed": 1})
        main.spin_wheel(uid, forced_prize_id="hours4", ts=now)

        summary = main.user_stats_summary(uid, ts=now)
        self.assertEqual(summary["accounts"], {"total": 2, "ready": 1})
        self.assertEqual(summary["joins"]["today"], 2)
        self.assertEqual(summary["joins"]["week"], 2)
        self.assertEqual(summary["joins"]["month"], 3)
        self.assertEqual(summary["joins"]["total"], 3)
        self.assertEqual(summary["joins"]["fails_total"], 1)
        self.assertAlmostEqual(summary["joins"]["success_rate"], 75.0)
        self.assertEqual(summary["broadcasts"]["chats"]["runs"], 1)
        self.assertEqual(summary["broadcasts"]["chats"]["sent"], 8)
        self.assertEqual(summary["broadcasts"]["chats"]["failed"], 2)
        self.assertEqual(summary["broadcasts"]["dm"]["runs"], 1)
        self.assertEqual(summary["broadcasts"]["dm"]["sent"], 4)
        self.assertEqual(summary["wheel"]["spins_count"], 1)
        self.assertEqual(summary["wheel"]["last_prize_label"], "+4 часа")
        self.assertFalse(summary["wheel"]["can_spin"])
        self.assertEqual(len(summary["series"]), 14)
        self.assertEqual(summary["series"][-1]["joins"], 2)
        self.assertEqual(summary["series"][-1]["fails"], 1)

        text = main.build_detailed_stats_text(uid)
        self.assertIn("Подробная статистика", text)
        self.assertIn("Вступления в чаты", text)
        self.assertIn("75.0%", text)
        self.assertIn("+4 часа", text)
        self.assertIn("Рассылки", text)
        self.assertIn("Рефералы", text)

        promo_uid = 8105
        main.grant_subscription_days(promo_uid, 30)
        promo_result = main.spin_wheel(promo_uid, forced_prize_id="promo15", ts=main.now_ts())
        promo_payload = main.wheel_spin_public_payload(promo_uid, promo_result)
        self.assertEqual(promo_payload["promo"]["percent"], 15)
        self.assertTrue(promo_payload["promo"]["code"].startswith("JF-"))
        self.assertIn("promo_selected", promo_payload)
        self.assertEqual(promo_payload["wheel"]["state"]["spins_count"], 1)

    async def test_broadcast_html_detection_parse_fallback_and_long_caption_split(self):
        self.assertIsNone(main.broadcast_text_parse_mode("Привет, это обычный текст"))
        self.assertIsNone(main.broadcast_text_parse_mode("2 < 3 и 5 > 4"))
        self.assertEqual(main.broadcast_text_parse_mode("<b>Жирный</b>"), "html")
        self.assertEqual(main.broadcast_text_parse_mode('<a href="https://t.me/x">ссылка</a>'), "html")
        self.assertEqual(main.broadcast_text_parse_mode('<tg-emoji emoji-id="1">🔥</tg-emoji>'), "html")
        self.assertTrue(main.is_telegram_parse_error(RuntimeError("Can't parse entities: unsupported start tag")))
        self.assertFalse(main.is_telegram_parse_error(RuntimeError("Could not find the input entity for PeerUser")))

        calls = []

        class ParseError(Exception):
            pass

        class FakeClient:
            async def send_file(self, entity, path, **kwargs):
                calls.append(("file", dict(kwargs)))
                if kwargs.get("parse_mode") == "html":
                    raise ParseError('Can\'t parse entities: unsupported start tag "x" at byte offset 1')
                return "file-ok"

            async def send_message(self, entity, text, **kwargs):
                calls.append(("msg", dict(kwargs, text_len=len(text))))
                if kwargs.get("parse_mode") == "html":
                    raise ParseError("Can't parse entities: unsupported start tag")
                return "msg-ok"

        image_path = os.path.join(self.temp_dir, "broadcast.jpg")
        with open(image_path, "wb") as f:
            f.write(b"fake-image")

        long_text = "<b>" + ("Привет " * 220) + "</b>"
        await main.send_configured_broadcast_message(FakeClient(), object(), long_text, image_path, "html")
        self.assertEqual([call[0] for call in calls], ["file", "msg", "msg"])
        self.assertEqual(calls[0][1].get("caption"), "")
        self.assertNotIn("parse_mode", calls[0][1])
        self.assertEqual(calls[1][1].get("parse_mode"), "html")
        self.assertIsNone(calls[2][1].get("parse_mode"))
        self.assertEqual(calls[2][1].get("text_len"), len(long_text))

        calls.clear()
        await main.send_configured_broadcast_message(FakeClient(), object(), "<b>Коротко</b>", image_path, "html")
        self.assertEqual([call[0] for call in calls], ["file", "file"])
        self.assertEqual(calls[0][1].get("parse_mode"), "html")
        self.assertNotIn("parse_mode", calls[1][1])

        calls.clear()
        await main.send_configured_broadcast_message(FakeClient(), object(), "Обычный текст", "", None)
        self.assertEqual([call[0] for call in calls], ["msg"])
        self.assertNotIn("parse_mode", calls[0][1])

    async def test_web_app_http_flow_wheel_spin_cooldown_and_stats(self):
        uid = 8104
        main.grant_subscription_days(uid, 30)
        token = main.get_or_create_web_token(uid)
        client = TestClient(TestServer(main.create_web_app()))
        await client.start_server()
        try:
            response = await client.get("/health")
            self.assertEqual(response.status, 200)
            self.assertTrue((await response.json())["ok"])

            response = await client.get("/")
            body = await response.text()
            self.assertEqual(response.status, 200)
            self.assertIn("JoinFlow", body)

            response = await client.get("/app", params={"t": "bad-token-value-1234567890"})
            body = await response.text()
            self.assertEqual(response.status, 200)
            self.assertIn("недействительна", body)

            response = await client.get("/", params={"t": token}, allow_redirects=False)
            self.assertEqual(response.status, 302)
            self.assertIn("/app?t=" + token, response.headers["Location"])

            response = await client.get("/app", params={"t": token, "tab": "wheel"})
            body = await response.text()
            self.assertEqual(response.status, 200)
            self.assertIn("Колесо фортуны", body)
            self.assertIn("Крутить колесо", body)
            self.assertIn(token, body)
            self.assertNotIn("__TOKEN__", body)
            self.assertNotIn("__TAB__", body)
            self.assertIn("requestAnimationFrame", body)
            self.assertIn("confetti", body)

            response = await client.get("/api/state")
            self.assertEqual(response.status, 401)

            response = await client.get("/api/state", headers={"X-Web-Token": token})
            data = await response.json()
            self.assertEqual(response.status, 200)
            self.assertTrue(data["ok"])
            self.assertTrue(data["state"]["can_spin"])
            self.assertEqual(len(data["prizes"]), len(main.WHEEL_PRIZES))
            self.assertTrue(all(str(item["color"]).startswith("#") for item in data["prizes"]))
            self.assertAlmostEqual(sum(item["chance"] for item in data["prizes"]), 100.0, delta=0.5)

            response = await client.post("/api/spin", headers={"X-Web-Token": token}, json={})
            data = await response.json()
            self.assertEqual(response.status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("index", data)
            self.assertEqual(data["prize"]["label"], main.WHEEL_PRIZES[data["index"]]["label"])
            self.assertFalse(data["wheel"]["state"]["can_spin"])
            self.assertGreater(data["wheel"]["state"]["remaining"], 0)
            self.assertTrue(data["message"])

            response = await client.post("/api/spin", headers={"X-Web-Token": token}, json={})
            data = await response.json()
            self.assertEqual(response.status, 429)
            self.assertEqual(data["error"], "cooldown")
            self.assertGreater(data["retry_after"], 0)
            self.assertFalse(data["wheel"]["state"]["can_spin"])

            no_sub_token = main.get_or_create_web_token(uid + 10)
            response = await client.post("/api/spin", headers={"X-Web-Token": no_sub_token}, json={})
            data = await response.json()
            self.assertEqual(response.status, 403)
            self.assertEqual(data["error"], "no_sub")

            response = await client.get("/api/stats", headers={"X-Web-Token": token})
            data = await response.json()
            self.assertEqual(response.status, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(len(data["stats"]["series"]), 14)
            self.assertEqual(data["stats"]["wheel"]["spins_count"], 1)
            self.assertTrue(data["stats"]["subscription"]["active"])

            response = await client.get("/api/stats")
            self.assertEqual(response.status, 401)
        finally:
            await client.close()

    @staticmethod
    def _build_init_data(user_id, auth_date=None, bot_token=None, extra=None):
        token = bot_token or main.BOT_TOKEN
        fields = {
            "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
            "user": json.dumps(
                {
                    "id": int(user_id),
                    "first_name": "Mini",
                    "username": "mini_user",
                    "language_code": "ru",
                },
                separators=(",", ":"),
            ),
            "auth_date": str(int(main.now_ts() if auth_date is None else auth_date)),
        }
        if extra:
            fields.update(extra)
        check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        secret = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
        fields["hash"] = hmac.new(secret, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        return urlencode(fields)

    def test_mini_app_init_data_validation(self):
        original_token = main.BOT_TOKEN
        main.BOT_TOKEN = "123456:TEST-init-data-token"
        try:
            uid = 8201
            init_data = self._build_init_data(uid)
            user = main.validate_telegram_init_data(init_data)
            self.assertIsNotNone(user)
            self.assertEqual(user["id"], uid)
            self.assertEqual(user["username"], "mini_user")

            # The optional `signature` field is part of the signed payload (only `hash` is excluded).
            with_signature = self._build_init_data(uid, extra={"signature": "Zm9vYmFy"})
            self.assertEqual(main.validate_telegram_init_data(with_signature)["id"], uid)

            tampered = init_data.replace("mini_user", "other_user")
            self.assertIsNone(main.validate_telegram_init_data(tampered))
            self.assertIsNone(
                main.validate_telegram_init_data(init_data, max_age=1, now=main.now_ts() + 100)
            )
            old = self._build_init_data(uid, auth_date=main.now_ts() - 2 * 24 * 3600)
            self.assertIsNone(main.validate_telegram_init_data(old))
            self.assertIsNone(main.validate_telegram_init_data(""))
            self.assertIsNone(main.validate_telegram_init_data("user=%7B%7D&hash=" + "0" * 64))

            main.BOT_TOKEN = "999:other-token"
            self.assertIsNone(main.validate_telegram_init_data(init_data))
        finally:
            main.BOT_TOKEN = original_token

    def test_mini_app_buttons_use_web_app_when_https_public_url(self):
        uid = 8202
        self.assertEqual(main.web_mini_app_url("wheel"), "")
        self.assertFalse(main.web_is_public_https())
        local_urls = [
            b.url
            for row in main.wheel_kb(uid).inline_keyboard
            for b in row
            if getattr(b, "url", None)
        ]
        self.assertTrue(any("/app?t=" in item and "tab=wheel" in item for item in local_urls))
        self.assertFalse(
            any(getattr(b, "web_app", None) for row in main.wheel_kb(uid).inline_keyboard for b in row)
        )

        main.WEB_PUBLIC_URL = "https://joinflow.example.com"
        try:
            self.assertTrue(main.web_is_public_https())
            self.assertEqual(main.web_mini_app_url("wheel"), "https://joinflow.example.com/app?tab=wheel")
            self.assertEqual(main.web_mini_app_url("stats"), "https://joinflow.example.com/app?tab=stats")
            for kb in (
                main.quick_menu_kb(uid),
                main.wheel_kb(uid),
                main.profile_kb(uid),
                main.detailed_stats_kb(uid),
                main.wheel_result_kb(
                    uid,
                    {
                        "index": 0,
                        "prize": main.WHEEL_PRIZES[0],
                        "new_expire": main.now_ts() + 3600,
                        "balance_added": 0.0,
                        "promo": None,
                        "promo_selected": False,
                    },
                ),
            ):
                web_apps = [
                    b.web_app
                    for row in kb.inline_keyboard
                    for b in row
                    if getattr(b, "web_app", None)
                ]
                self.assertTrue(web_apps, "web_app button expected")
                for item in web_apps:
                    self.assertTrue(item.url.startswith("https://joinflow.example.com/app?tab="))
                    self.assertNotIn("/app?t=", item.url)
            stats_apps = [
                b.web_app
                for row in main.detailed_stats_kb(uid).inline_keyboard
                for b in row
                if getattr(b, "web_app", None)
            ]
            self.assertEqual(stats_apps[0].url, "https://joinflow.example.com/app?tab=stats")
        finally:
            main.WEB_PUBLIC_URL = ""

    async def test_setup_menu_commands_sets_web_app_menu_button(self):
        class FakeBot:
            def __init__(self):
                self.commands = None
                self.menu_button = None

            async def set_my_commands(self, commands):
                self.commands = commands

            async def set_chat_menu_button(self, menu_button):
                self.menu_button = menu_button

        fake = FakeBot()
        main.bot = fake
        main.WEB_PUBLIC_URL = "https://joinflow.example.com"
        await main.setup_menu_commands()
        self.assertEqual(len(fake.commands), 1)
        self.assertEqual(fake.commands[0].command, "start")
        self.assertIsInstance(fake.menu_button, main.MenuButtonWebApp)
        self.assertEqual(fake.menu_button.text, "🎡 Колесо")
        self.assertEqual(fake.menu_button.web_app.url, "https://joinflow.example.com/app?tab=wheel")

        main.WEB_PUBLIC_URL = ""
        await main.setup_menu_commands()
        self.assertIsInstance(fake.menu_button, main.MenuButtonCommands)

    def test_parse_cloudflare_tunnel_url(self):
        line = "2026-12-22T20:00:00Z INF |  https://blue-cat-123.trycloudflare.com  |"
        self.assertEqual(
            main.parse_cloudflare_tunnel_url(line),
            "https://blue-cat-123.trycloudflare.com",
        )
        self.assertEqual(main.parse_cloudflare_tunnel_url("no url here"), "")
        self.assertEqual(main.parse_cloudflare_tunnel_url("https://example.com"), "")

    async def test_mini_app_http_entry_and_init_data_auth(self):
        original_token = main.BOT_TOKEN
        main.BOT_TOKEN = "123456:TEST-init-data-token"
        uid = 8203
        main.grant_subscription_days(uid, 30)
        init_data = self._build_init_data(uid)
        client = TestClient(TestServer(main.create_web_app()))
        await client.start_server()
        try:
            response = await client.get("/app", params={"tab": "wheel"})
            body = await response.text()
            self.assertEqual(response.status, 200)
            self.assertIn("telegram-web-app.js", body)
            self.assertIn("X-Telegram-Init-Data", body)
            self.assertIn("tgWebAppData", body)
            self.assertIn("noAuth", body)
            self.assertIn('var TOKEN = "";', body)
            self.assertNotIn("__TOKEN__", body)
            self.assertNotIn("__TAB__", body)

            response = await client.get("/app", params={"t": "bad-token-value-1234567890"})
            body = await response.text()
            self.assertIn("недействительна", body)

            response = await client.get("/api/state")
            self.assertEqual(response.status, 401)

            response = await client.get("/api/state", headers={"X-Telegram-Init-Data": init_data})
            data = await response.json()
            self.assertEqual(response.status, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(data["user"]["id"], uid)
            self.assertTrue(data["state"]["can_spin"])

            tampered = init_data.replace("mini_user", "other_user")
            response = await client.get("/api/state", headers={"X-Telegram-Init-Data": tampered})
            self.assertEqual(response.status, 401)

            response = await client.post("/api/spin", headers={"X-Telegram-Init-Data": init_data}, json={})
            data = await response.json()
            self.assertEqual(response.status, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(data["wheel"]["state"]["spins_count"], 1)

            response = await client.get("/api/stats", headers={"X-Telegram-Init-Data": init_data})
            data = await response.json()
            self.assertEqual(response.status, 200)
            self.assertEqual(data["stats"]["wheel"]["spins_count"], 1)
        finally:
            await client.close()
            main.BOT_TOKEN = original_token

    def test_parse_localhostrun_tunnel_url(self):
        raw = "\x1b[7m  \x1b[0mabc123.app.lhr.life tunneled with tls termination, https://abc123.app.lhr.life\r\n"
        self.assertEqual(main.parse_localhostrun_tunnel_url(raw), "https://abc123.app.lhr.life")
        self.assertEqual(main.parse_localhostrun_tunnel_url("https://abc123.lhr.life"), "https://abc123.lhr.life")
        self.assertEqual(main.parse_localhostrun_tunnel_url("no url here"), "")
        self.assertEqual(main.parse_localhostrun_tunnel_url("https://example.com"), "")
        self.assertIn("abc123.app.lhr.life", main.strip_ansi(raw))
        self.assertNotIn("\x1b", main.strip_ansi(raw))

    def test_parse_tunnelmole_tunnel_url(self):
        raw = "\x1b[32mhttps://abc123-ip-1-2-3-4.tunnelmole.net\x1b[0m   \u2139   http://localhost:8090\r\n"
        self.assertEqual(
            main.parse_tunnelmole_tunnel_url(raw),
            "https://abc123-ip-1-2-3-4.tunnelmole.net",
        )
        self.assertEqual(
            main.parse_tunnelmole_tunnel_url("https://dashboard.tunnelmole.com/share/x"),
            "",
        )
        self.assertEqual(main.parse_tunnelmole_tunnel_url("https://example.com"), "")
        self.assertEqual(
            main.parse_tunnelmole_tunnel_url("https://abc.tunnelmole.com"),
            "https://abc.tunnelmole.com",
        )

    def test_tunnelmole_paths_default_to_tools_dir(self):
        original_js = os.environ.pop("TUNNELMOLE_JS", None)
        original_node = os.environ.pop("NODE_BIN", None)
        try:
            js_path = main.tunnelmole_js_path()
            expected_tail = os.path.join(
                "tools", "tunnelmole", "node_modules", "tunnelmole",
                "dist", "bin", "tunnelmole.js",
            )
            self.assertTrue(js_path.endswith(expected_tail), js_path)
            os.environ["TUNNELMOLE_JS"] = "custom/tunnelmole.js"
            self.assertEqual(main.tunnelmole_js_path(), "custom/tunnelmole.js")
            os.environ["NODE_BIN"] = "custom/node"
            self.assertEqual(main.node_binary_path(), "custom/node")
        finally:
            if original_js is None:
                os.environ.pop("TUNNELMOLE_JS", None)
            else:
                os.environ["TUNNELMOLE_JS"] = original_js
            if original_node is None:
                os.environ.pop("NODE_BIN", None)
            else:
                os.environ["NODE_BIN"] = original_node

    def test_public_ready_flag_controls_mini_app_mode(self):
        original_url = main.WEB_PUBLIC_URL
        original_ready = main.WEB_PUBLIC_READY
        try:
            main.WEB_PUBLIC_URL = "https://joinflow.example.com"
            main.WEB_PUBLIC_READY = False
            self.assertFalse(main.web_is_public_https())
            self.assertEqual(main.web_mini_app_url("wheel"), "")
            main.WEB_PUBLIC_READY = True
            self.assertTrue(main.web_is_public_https())
            self.assertEqual(main.web_mini_app_url("wheel"), "https://joinflow.example.com/app?tab=wheel")
        finally:
            main.WEB_PUBLIC_URL = original_url
            main.WEB_PUBLIC_READY = original_ready


class MenuLayoutTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = main.DB_PATH
        self.original_admin_ids = set(main.ADMIN_IDS)
        self.original_web_enabled = main.WEB_ENABLED
        self.original_public_url = main.WEB_PUBLIC_URL
        self.original_public_ready = main.WEB_PUBLIC_READY
        self.temp_dir = tempfile.mkdtemp(prefix="joinflow-menu-tests-")
        main.DB_PATH = os.path.join(self.temp_dir, "test.db")
        main.init_db()
        main.WEB_ENABLED = True
        main.WEB_PUBLIC_URL = "https://joinflow.example.com"
        main.WEB_PUBLIC_READY = True

    def tearDown(self):
        main.DB_PATH = self.original_db_path
        main.WEB_ENABLED = self.original_web_enabled
        main.WEB_PUBLIC_URL = self.original_public_url
        main.WEB_PUBLIC_READY = self.original_public_ready
        main.ADMIN_IDS.clear()
        main.ADMIN_IDS.update(self.original_admin_ids)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_reply_keyboard_is_persistent_2x3_grid_with_wheel(self):
        kb = main.main_kb(99001)
        rows = [[button.text for button in row] for row in kb.keyboard]
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(row) == 2 for row in rows))
        self.assertTrue(kb.is_persistent)
        self.assertEqual(rows[0], ["📂 Меню", "🎡 Колесо"])
        self.assertIn("🎡 Колесо", [text for row in rows for text in row])

    def test_quick_menu_uses_compact_two_column_grid(self):
        uid = 99002
        rows = main.quick_menu_kb(uid).inline_keyboard
        self.assertEqual(len(rows[0]), 1)
        self.assertIsNotNone(rows[0][0].web_app)
        # regular user: pairs + single service row
        self.assertTrue(all(len(row) == 2 for row in rows[1:-1]))
        self.assertEqual([b.callback_data for b in rows[-1]], ["ui:section_tools"])
        callbacks = [b.callback_data for row in rows for b in row if b.callback_data]
        self.assertEqual(len(callbacks), len(set(callbacks)))
        for cb in (
            "ui:wheel",
            "ui:bonus",
            "ui:profile",
            "ui:section_billing",
            "ui:section_accounts",
            "ui:section_actions",
            "ui:section_tools",
        ):
            self.assertIn(cb, callbacks)

        main.ADMIN_IDS.add(uid)
        admin_rows = main.quick_menu_kb(uid).inline_keyboard
        self.assertEqual(
            [b.callback_data for b in admin_rows[-1]],
            ["ui:section_tools", "ui:section_admin"],
        )

        main.WEB_ENABLED = False
        rows_off = main.quick_menu_kb(uid).inline_keyboard
        self.assertEqual(len(rows_off), 4)
        self.assertTrue(all(len(row) == 2 for row in rows_off))
        self.assertFalse(any(getattr(b, "web_app", None) for row in rows_off for b in row))

    def test_section_keyboards_pair_actions_and_end_with_back(self):
        builders = (
            main.section_billing_kb,
            main.section_accounts_kb,
            main.section_actions_kb,
            main.section_tools_kb,
            main.section_admin_kb,
            main.profile_kb,
        )
        for builder in builders:
            rows = builder(99003).inline_keyboard
            self.assertLessEqual(max(len(row) for row in rows), 2, builder.__name__)
            self.assertEqual(rows[-1][-1].callback_data, "ui:home", builder.__name__)
            self.assertLessEqual(len(rows), 5, builder.__name__)


if __name__ == "__main__":
    unittest.main()
