import asyncio
from dataclasses import dataclass, field
from urllib.parse import quote

from logzero import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.constants import ChatMemberStatus, MessageLimit
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler, filters

from messages import Forward, merge, split_messages
from storage import Store


async def send_help(update, context):
    await update.message.reply_text(
        "Forward text messages here, then send /done to merge them or /split "
        "to send each line separately. Use Show names to include the senders.\n"
        "To publish, add me as a channel admin and send /add @channel."
    )


async def delete_prompt(prompt):
    if prompt:
        try:
            await prompt.delete()
        except TelegramError as error:
            logger.info("Could not remove the /done prompt: %s", error)


@dataclass
class Draft:
    forwards: list[Forward] = field(default_factory=list)
    prompt: Message | None = None

    async def append(self, message, application):
        self.forwards.append(Forward.from_message(message))
        await delete_prompt(self.prompt)
        self.prompt = None
        application.create_task(self.remind(message, len(self.forwards)))

    async def remind(self, message, count):
        await asyncio.sleep(1)
        if len(self.forwards) != count:
            return
        prompt = await message.reply_text("/done · /split", do_quote=True)
        if len(self.forwards) == count:
            self.prompt = prompt
        else:
            await delete_prompt(prompt)

    async def finish(self):
        forwards, self.forwards = self.forwards, []
        await delete_prompt(self.prompt)
        return forwards


async def store_forwarded_message(update, context):
    draft = context.chat_data.setdefault(update.effective_user.id, Draft())
    await draft.append(update.message, context.application)


async def take_forwards(update, context):
    draft = context.chat_data.pop(update.effective_user.id, None)
    if not draft:
        await update.message.reply_text("Forward some text messages first.")
        return []
    return await draft.finish()


async def split(update, context):
    forwards = await take_forwards(update, context)
    parts = list(split_messages(forwards))
    if forwards and not parts:
        await update.message.reply_text("I found only blank lines and separators.")
    if parts:
        context.application.create_task(
            send_parts(update.message, parts), update=update
        )


async def send_parts(message, parts):
    for index, part in enumerate(parts):
        if index:
            await asyncio.sleep(1)
        await message.reply_text(part.text, entities=part.entities)


def keyboard(message_id, text, show_names=False):
    label, action = (
        ("🙈 Hide names", "hide_dialogs")
        if show_names
        else ("🗣 Show names", "show_dialogs")
    )
    share_url = "tg://msg_url?url=" + quote(text)
    rows = []
    if len(share_url) <= 2048:
        rows.append([InlineKeyboardButton("📬 Share", url=share_url)])
    rows.append(
        [
            InlineKeyboardButton("📢 Publish to channel", callback_data=message_id),
            InlineKeyboardButton(label, callback_data=f"{message_id};{action}"),
        ]
    )
    return InlineKeyboardMarkup(rows)


async def can_publish(bot, channel, user_id):
    try:
        member = await bot.get_chat_member(channel, user_id)
        bot_member = await bot.get_chat_member(channel, bot.id)
    except (BadRequest, Forbidden):
        return False
    return (
        (
            member.status == ChatMemberStatus.OWNER
            or (
                member.status == ChatMemberStatus.ADMINISTRATOR
                and member.can_post_messages
            )
        )
        and bot_member.status == ChatMemberStatus.ADMINISTRATOR
        and bot_member.can_post_messages
    )


class Handlers:
    def __init__(self, store: Store):
        self.store = store

    def register(self, app, admin_ids):
        private_admin = (
            filters.UpdateType.MESSAGE
            & filters.ChatType.PRIVATE
            & filters.User(admin_ids)
        )
        app.add_handlers(
            [
                MessageHandler(
                    filters.UpdateType.MESSAGE & filters.FORWARDED & filters.TEXT,
                    store_forwarded_message,
                ),
                CommandHandler(
                    ["start", "help"], send_help, filters.UpdateType.MESSAGE
                ),
                CommandHandler("done", self.done, filters.UpdateType.MESSAGE),
                CommandHandler("split", split, filters.UpdateType.MESSAGE),
                CommandHandler("add", self.add, filters.UpdateType.MESSAGE),
                CallbackQueryHandler(self.post),
                CommandHandler("backup", self.backup, private_admin),
                MessageHandler(
                    private_admin & filters.Document.FileExtension("json"),
                    self.restore,
                ),
            ]
        )

    async def done(self, update, context):
        forwards = await take_forwards(update, context)
        if not forwards:
            return
        result = merge(forwards)
        if len(result.text) > MessageLimit.MAX_TEXT_LENGTH:
            context.application.create_task(
                send_parts(update.message, result.chunks()), update=update
            )
            return
        message_id = self.store.save(update.effective_user.id, forwards)
        await update.message.reply_text(
            result.text,
            entities=result.entities,
            reply_markup=keyboard(message_id, result.text),
        )

    async def post(self, update, context):
        query = update.callback_query
        user_id = update.effective_user.id
        message_id, _, action = query.data.partition(";")
        forwards = self.store.load(user_id, message_id)
        if not forwards or action not in ("", "show_dialogs", "hide_dialogs"):
            await query.answer(
                "Message unavailable. Forward the messages again.", show_alert=True
            )
            return
        if not action:
            await self.publish(context.bot, query, user_id)
            return
        show_names = action == "show_dialogs"
        result = merge(forwards, show_names)
        if len(result.text) > MessageLimit.MAX_TEXT_LENGTH:
            await query.answer(
                "The names would make this message too long.", show_alert=True
            )
            return
        await query.edit_message_text(
            text=result.text,
            entities=result.entities,
            reply_markup=keyboard(message_id, result.text, show_names),
        )
        await query.answer()

    async def publish(self, bot, query, user_id):
        channel = self.store.channel(user_id)
        if not channel:
            await query.answer("Use /add @channel first.", show_alert=True)
        elif not await can_publish(bot, channel, user_id):
            await query.answer(
                "Check your channel permissions and mine.", show_alert=True
            )
        else:
            await bot.send_message(
                chat_id=channel,
                text=query.message.text,
                entities=query.message.entities,
            )
            await query.answer("Published to your channel.")

    async def add(self, update, context):
        if len(context.args) != 1:
            await update.message.reply_text("Use /add @channel or /add -1001234567890.")
            return
        channel = context.args[0]
        user_id = update.effective_user.id
        if not await can_publish(context.bot, channel, user_id):
            await update.message.reply_text(
                "Check the channel ID. We both need admin access and permission to post."
            )
            return
        self.store.set_channel(user_id, channel)
        await update.message.reply_text("Channel added.")

    async def backup(self, update, context):
        if not self.store.path.exists() or not self.store.path.stat().st_size:
            await update.message.reply_text("There is no data to back up yet.")
            return
        with self.store.path.open("rb") as document:
            await update.message.reply_document(document=document, filename="db.json")

    async def restore(self, update, context):
        if update.message.document.file_name != "db.json":
            await update.message.reply_text("Send the backup as db.json.")
            return
        document = await update.message.document.get_file()
        data = await document.download_as_bytearray()
        try:
            self.store.restore(data)
        except ValueError:
            await update.message.reply_text(
                "Invalid backup. Send a Message Merger db.json file."
            )
            return
        await update.message.reply_text("Backup restored.")


async def report_error(update, context):
    logger.error("Update failed", exc_info=context.error)
    if update:
        try:
            if update.callback_query:
                await update.callback_query.answer(
                    "Action failed. Please try again.", show_alert=True
                )
            elif update.message:
                await update.message.reply_text(
                    "I couldn't process this. Please try again."
                )
        except TelegramError as error:
            logger.warning("Could not report the error to the chat: %s", error)
