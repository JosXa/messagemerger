import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from telegram import Update
from telegram.ext import Application, ExtBot

from handlers import Handlers
from storage import Store


def user(uid):
    return {"id": uid, "first_name": f"User {uid}", "is_bot": False}


class BotTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "db.json")
        self.app = Application.builder().token("123:test").build()
        Handlers(self.store).register(self.app, [1])
        requests = patch.object(
            ExtBot,
            "_do_post",
            return_value={**user(123), "is_bot": True, "username": "merger_bot"},
        )
        self.api = self.enterContext(requests)
        await self.enterAsyncContext(self.app)
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)
        self.api.reset_mock()
        self.api.return_value = self.message("response")

    def message(self, text, uid=1, chat=-10):
        msg = {
            "message_id": 42,
            "date": 1234,
            "chat": {"id": chat, "type": "group" if chat < 0 else "private"},
            "from": user(uid),
            "text": text,
        }
        if text.startswith("/"):
            msg["entities"] = [
                {"type": "bot_command", "offset": 0, "length": len(text.split()[0])}
            ]
        else:
            msg["forward_origin"] = {
                "type": "user",
                "date": 123,
                "sender_user": user(9),
            }
        return msg

    async def send(self, text, uid=1, chat=-10):
        await self.app.process_update(
            Update.de_json(
                {"update_id": 1, "message": self.message(text, uid, chat)}, self.app.bot
            )
        )

    async def click(self, data, text="hello"):
        query = {
            "id": "id",
            "chat_instance": "chat",
            "from": user(1),
            "data": data,
            "message": self.message(text),
        }
        await self.app.process_update(
            Update.de_json({"update_id": 2, "callback_query": query}, self.app.bot)
        )

    def responses(self, endpoint):
        return [
            call.kwargs["data"]
            for call in self.api.await_args_list
            if call.kwargs["endpoint"] == endpoint
        ]

    async def test_merge_and_toggle_are_scoped_to_chat_and_sender(self):
        await self.send("hello")
        await self.send("other sender", uid=2)
        await self.send("other chat", chat=1)
        await self.send("there")
        await self.send("/done")
        await self.send("/done", uid=2)
        await self.send("/split", chat=1)
        await asyncio.sleep(0)
        replies = self.responses("sendMessage")
        self.assertEqual(
            [r["text"] for r in replies], ["hello\nthere", "other sender", "other chat"]
        )
        buttons = replies[0]["reply_markup"].inline_keyboard[1]
        await self.click(buttons[1].callback_data)
        named = self.responses("editMessageText")[0]
        self.assertEqual(named["text"], "User 9: hello\nUser 9: there")
        await self.click(named["reply_markup"].inline_keyboard[1][1].callback_data)
        self.assertEqual(self.responses("editMessageText")[1]["text"], "hello\nthere")
        await self.click(buttons[0].callback_data)
        self.assertIn("/add", self.responses("answerCallbackQuery")[-1]["text"])
        await self.click("missing;show_dialogs")
        self.assertIn("unavailable", self.responses("answerCallbackQuery")[-1]["text"])

    async def test_publish_checks_rights_and_uses_the_preview(self):
        await self.send("hello")
        await self.send("/done")
        key = (
            self.responses("sendMessage")[0]["reply_markup"]
            .inline_keyboard[1][0]
            .callback_data
        )
        with patch.object(ExtBot, "get_chat_member") as member:
            member.return_value = SimpleNamespace(
                status="administrator", can_post_messages=True
            )
            await self.send("/add @news")
            await self.click(key, "User 9: hello")
            published = self.responses("sendMessage")[-1]
            self.assertEqual(
                (published["chat_id"], published["text"]), ("@news", "User 9: hello")
            )
            member.return_value = SimpleNamespace(status="member")
            await self.click(key)
            self.assertIn(
                "permissions", self.responses("answerCallbackQuery")[-1]["text"]
            )
            self.assertEqual(len(self.responses("sendMessage")), 3)

    async def test_backup_only_in_private_chat_with_admin(self):
        self.store.set_channel(1, "@news")
        await self.send("/backup", uid=2, chat=2)
        await self.send("/backup")
        self.assertFalse(self.responses("sendDocument"))
        await self.send("/backup", chat=1)
        backup = self.responses("sendDocument")[0]
        self.assertEqual(
            backup["document"].input_file_content, self.store.path.read_bytes()
        )

    async def test_burst_replies_once_and_done_removes_prompt(self):
        await self.send("first")
        await self.send("second")
        await self.app.stop()
        await self.app.start()
        self.assertEqual(
            [r["text"] for r in self.responses("sendMessage")], ["/done · /split"]
        )
        await self.send("/done")
        self.assertEqual(self.responses("deleteMessage")[0]["message_id"], 42)
