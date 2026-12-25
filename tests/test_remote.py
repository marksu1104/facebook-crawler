"""Phone commands: who may send them, when they expire, and how polling recovers."""
import threading

import pytest

from app.remote import BUTTONS, TelegramRemote
from app.telegram import TelegramError, TelegramRateLimited

ME = "42"
NOW = 1_800_000_000


def update(number, text="/status", *, chat=42, sender=42, kind="private", age=0):
    return {"update_id": number, "message": {"date": NOW - age, "text": text,
            "chat": {"id": chat, "type": kind}, "from": {"id": sender}}}


class Phone:
    """Stands in for the tracker and for Telegram."""
    def __init__(self, *batches):
        self.batches, self.offsets = list(batches), []
        self.commands, self.replies, self.keyboards = [], [], []
        self.target = ("123:TOKEN", ME)
        self.shutdown = threading.Event()
        self.reply_error = self.during_poll = self.saved = None

    def remote_target(self):
        return self.target

    def telegram_target(self):
        return self.saved or self.target

    def telegram_factory(self, token, chat):
        return self

    def get_messages(self, offset, wait):
        self.offsets.append(offset)
        if self.during_poll:
            self.during_poll()
        batch = self.batches.pop(0) if self.batches else []
        if isinstance(batch, Exception):
            raise batch
        return batch

    def remote_command(self, command):
        self.commands.append(command)
        return f"done {command}"

    def remote_reply(self, client, text, keyboard=BUTTONS):
        if self.reply_error:
            raise self.reply_error
        self.replies.append(text)
        self.keyboards.append(keyboard)


def remote(phone):
    return TelegramRemote(phone, now=lambda: NOW)


def test_each_command_runs_once_and_is_confirmed_to_telegram():
    phone = Phone([update(7, "/pause"), update(8, " /RESUME@my_bot now "), update(9, "/check")])
    control = remote(phone)
    control.step()
    control.step()
    assert phone.commands == ["pause", "resume", "check"]
    assert phone.replies == ["done pause", "done resume", "done check"]
    assert phone.offsets == [None, 10]


@pytest.mark.parametrize("name,label", zip(("status", "check", "pause", "resume"), sum(BUTTONS, [])))
def test_each_button_and_its_plain_word_run_the_command(name, label):
    phone = Phone([update(1, label), update(2, label.split()[1]), update(3, "請" + label)])
    remote(phone).step()
    assert phone.commands == [name, name] and "/status" in phone.replies[2]


def test_switching_on_and_off_announces_it_once_but_starting_the_app_does_not():
    phone = Phone()
    control, target = remote(phone), phone.target
    control.step()
    assert phone.replies == []
    phone.saved, phone.target = target, None
    control.step()
    control.step()
    assert len(phone.replies) == 1 and "已關閉" in phone.replies[0] and phone.keyboards == [[]]
    phone.target = target
    control.step()
    control.step()
    assert len(phone.replies) == 2 and "已開啟" in phone.replies[1] and phone.keyboards[1] == BUTTONS


def test_a_cleared_token_is_not_used_to_remove_the_buttons():
    phone = Phone()
    control = remote(phone)
    control.step()
    phone.target = None
    assert control.step() == 1 and phone.replies == []


def test_failing_to_remove_the_buttons_is_harmless():
    phone = Phone()
    control = remote(phone)
    control.step()
    phone.saved, phone.target, phone.reply_error = phone.target, None, RuntimeError("secret")
    assert control.step() == 1 and control.error == ""


@pytest.mark.parametrize("message", [
    update(1, "/pause", chat=99, sender=99),
    update(1, "/pause", chat=42, sender=99),
    update(1, "/pause", chat=-42, kind="group"),
    update(1, "/pause", kind="group"),
    {"update_id": 1, "edited_message": update(1, "/pause")["message"]},
    {"update_id": 1, "message": {"text": "/pause"}},
    {"update_id": 1, "message": None},
])
def test_only_the_configured_private_chat_is_answered(message):
    phone = Phone([message])
    control = remote(phone)
    control.step()
    control.step()
    assert phone.commands == phone.replies == []
    assert phone.offsets == [None, 2]


@pytest.mark.parametrize("text", ["你好", "/start", "/unknown", "/pausex", "please /pause", None])
def test_other_text_only_lists_the_commands(text):
    phone = Phone([update(1, text)])
    remote(phone).step()
    assert phone.commands == [] and len(phone.replies) == 1
    assert all(name in phone.replies[0] for name in ("/status", "/pause", "/resume", "/check"))


def test_late_commands_are_skipped_with_one_explanation():
    phone = Phone([update(1, "/resume", age=3600), update(2, "/check", age=121), update(3, "/status", age=119)])
    remote(phone).step()
    assert phone.commands == ["status"]
    assert len(phone.replies) == 2 and "超過 2 分鐘" in phone.replies[1]


def test_a_failed_reply_never_runs_the_command_again():
    phone = Phone([update(5, "/check")])
    phone.reply_error = TelegramError("無法連上 Telegram")
    control = remote(phone)
    assert control.step() == 5 and control.error == "無法連上 Telegram"
    phone.reply_error = None
    control.step()
    assert phone.commands == ["check"] and phone.offsets == [None, 6] and control.error == ""


def test_connection_problems_back_off_and_recover():
    phone = Phone(*[TelegramError("無法連上 Telegram")] * 6, TelegramRateLimited(300), RuntimeError("secret"), [update(1)])
    control = remote(phone)
    assert [control.step() for _ in range(6)] == [5, 10, 20, 40, 60, 60]
    assert control.step() == 300
    control.step()
    assert control.error and "secret" not in control.error
    assert control.step() == 1 and phone.commands == ["status"] and control.error == ""


def test_nothing_is_polled_while_switched_off_and_a_late_answer_is_dropped():
    phone = Phone([update(1, "/resume")])
    control = remote(phone)
    phone.during_poll = lambda: setattr(phone, "target", None)
    control.step()
    assert phone.commands == phone.replies == []
    control.step()
    assert phone.offsets == [None]


def test_changing_the_recipient_starts_from_a_clean_state():
    phone = Phone([update(5)], [update(1, "/pause", chat=77, sender=77)])
    control = remote(phone)
    control.step()
    phone.target = ("456:OTHER", "77")
    control.step()
    assert phone.offsets == [None, None] and phone.commands == ["status", "pause"]
    assert "已開啟" in phone.replies[1]
