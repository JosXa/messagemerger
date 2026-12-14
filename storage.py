import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from telegram import MessageEntity
from tinydb import TinyDB, where

from messages import Forward


def read_forward(item):
    if isinstance(item, str):
        author, text = item.split(": ", 1)
        return Forward(author, text)
    if not isinstance(item["author"], str) or not isinstance(item["text"], str):
        raise TypeError("Invalid forwarded message")
    return Forward(
        item["author"], item["text"], MessageEntity.de_list(item["entities"])
    )


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def save(self, user_id: int, forwards: list[Forward]) -> str:
        message_id = str(uuid4())
        items = [
            {
                "author": item.author,
                "text": item.text,
                "entities": [entity.to_dict() for entity in item.entities],
            }
            for item in forwards
        ]
        with TinyDB(self.path) as db:
            db.insert({"message_id": message_id, "owner": user_id, "text": items})
        return message_id

    def load(self, user_id: int, message_id: str) -> list[Forward]:
        with TinyDB(self.path) as db:
            record = db.get(where("message_id") == message_id)
        if not record or record.get("owner", user_id) != user_id:
            return []
        return [read_forward(item) for item in record["text"]]

    def set_channel(self, user_id: int, channel_id: str):
        with TinyDB(self.path) as db:
            db.upsert(
                {"user_id": str(user_id), "channel_id": channel_id},
                where("user_id") == str(user_id),
            )

    def channel(self, user_id: int) -> str | None:
        with TinyDB(self.path) as db:
            record = db.get(where("user_id") == str(user_id))
        return record["channel_id"] if record else None

    def restore(self, data: bytes):
        try:
            records = json.loads(data.decode("utf-8"))["_default"]
            for key, record in records.items():
                int(key)
                if "message_id" in record:
                    if not isinstance(record["text"], list) or not record["text"]:
                        raise ValueError
                    for item in record["text"]:
                        read_forward(item)
                else:
                    int(record["user_id"])
                    if not isinstance(record["channel_id"], str):
                        raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ValueError("Invalid Message Merger backup") from error
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as backup:
            backup.write(data)
        Path(backup.name).replace(self.path)
