import re
from dataclasses import dataclass

from telegram import MessageEntity, MessageOriginUser
from telegram.constants import MessageLimit

SEPARATORS = frozenset("$&+,:;=?@#|<>.^*()%!-_\u2800")


@dataclass(frozen=True)
class Forward:
    author: str
    text: str
    entities: tuple[MessageEntity, ...] = ()

    @classmethod
    def from_message(cls, message):
        origin = message.forward_origin
        name = (
            origin.sender_user.first_name
            if isinstance(origin, MessageOriginUser)
            else "HiddenUser"
        )
        return cls(name, message.text, message.entities)


@dataclass(frozen=True)
class Text:
    text: str
    entities: tuple[MessageEntity, ...]

    def _slice(self, start, end):
        left = len(self.text[:start].encode("utf-16-le")) // 2
        right = left + len(self.text[start:end].encode("utf-16-le")) // 2
        entities = []
        for entity in self.entities:
            offset = max(entity.offset, left)
            stop = min(entity.offset + entity.length, right)
            if offset < stop:
                data = entity.to_dict()
                data.update(offset=offset - left, length=stop - offset)
                entities.append(MessageEntity.de_json(data))
        return Text(self.text[start:end], tuple(entities))

    def chunks(self):
        limit = MessageLimit.MAX_TEXT_LENGTH
        if len(self.text) <= limit:
            yield self
            return
        for start in range(0, len(self.text), limit):
            yield self._slice(start, start + limit)


def merge(forwards: list[Forward], show_names=False) -> Text:
    parts = []
    for forward in forwards:
        if parts:
            parts.append(("\n", ()))
        if show_names:
            parts.append((f"{forward.author}: ", ()))
        parts.append((forward.text, forward.entities))
    text, entities = MessageEntity.concatenate(*parts)
    return Text(text, tuple(entities))


def split_messages(forwards: list[Forward]):
    for forward in forwards:
        content = Text(forward.text, forward.entities)
        for match in re.finditer(r"[^\r\n]+", content.text):
            line = match.group().strip()
            if not line or line in SEPARATORS:
                continue
            yield content._slice(*match.span())
