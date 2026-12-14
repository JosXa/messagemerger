import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from telegram import MessageEntity

from messages import Forward, merge, split_messages
from storage import Store


class MessagesTest(unittest.TestCase):
    def test_split_preserves_literal_names_and_multiline_formatting(self):
        forwards = [
            Forward("Ali", "🙂\n\n-\nAli: hi", (MessageEntity("bold", 0, 13),)),
            Forward("Bea", "price: $3"),
        ]
        parts = list(split_messages(forwards))
        self.assertEqual([p.text for p in parts], ["🙂", "Ali: hi", "price: $3"])
        self.assertEqual(parts[0].entities, (MessageEntity("bold", 0, 2),))
        self.assertEqual(parts[1].entities, (MessageEntity("bold", 0, 7),))

    def test_long_merge_keeps_both_halves_of_formatted_text(self):
        result = merge(
            [
                Forward("A", "x" * 4093),
                Forward("B", "🙂abc", (MessageEntity("italic", 0, 5),)),
            ]
        )
        first, second = result.chunks()
        self.assertEqual(len(first.text), 4096)
        self.assertEqual(first.text + second.text, result.text)
        self.assertEqual(first.entities, (MessageEntity("italic", 4094, 3),))
        self.assertEqual(second.entities, (MessageEntity("italic", 0, 2),))


class StoreTest(unittest.TestCase):
    def test_restore_and_reopen(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "database.json"
            store = Store(path)
            forwards = [Forward("A: B", "🙂", (MessageEntity("bold", 0, 2),))]
            key = store.save(1, forwards)
            store.set_channel(1, "@old")
            backup = path.read_bytes()
            store.set_channel(1, "@new")
            with self.assertRaises(ValueError):
                store.restore(b'{"_default":{"1":{"message_id":"incomplete"}}}')
            with self.assertRaises(ValueError):
                store.restore(
                    b'{"_default":{"1":{"message_id":"bad","text":'
                    b'[{"author":"A","text":null,"entities":[]}]}}}'
                )
            self.assertEqual(store.channel(1), "@new")
            store.restore(backup)
            reopened = Store(path)
            self.assertEqual(reopened.channel(1), "@old")
            self.assertEqual(reopened.load(1, key), forwards)
            self.assertFalse(reopened.load(2, key))
            store.restore(b'{"_default":{"1":{"message_id":"old","text":["A: x: y"]}}}')
            self.assertEqual(store.load(1, "old"), [Forward("A", "x: y")])
