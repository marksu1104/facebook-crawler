"""Phone control through the user's own Telegram chat.

The app asks Telegram for new messages, so nothing on this computer is opened to
the internet. Commands use the same start, stop and check rules as the page.
"""
import re
import time

from .telegram import TelegramError, TelegramRateLimited

COMMANDS = {"status": "狀態", "check": "立即檢查", "pause": "暫停", "resume": "繼續"}
# Pressing one sends its label as an ordinary message, which carries the time it was pressed.
BUTTONS = [["📊 狀態", "🔍 立即檢查"], ["⏸ 暫停", "▶️ 繼續"]]
HELP = "點下方按鈕就能控制追蹤，也可以傳送指令：\n" + "\n".join(f"/{name} {label}" for name, label in COMMANDS.items())
ENABLED = "手機控制已開啟。\n" + HELP
DISABLED = "手機控制已關閉。要再使用，請到電腦的設定頁開啟。"
POLL_SECONDS = 20
MAX_AGE_SECONDS = 120
EXPIRED = ("有指令超過 2 分鐘才收到，為避免誤動作已略過，需要的話請再傳一次。"
           "如果是剛剛才傳的，請檢查電腦的時間。")


class TelegramRemote:
    def __init__(self, pilot, now=time.time):
        self.pilot = pilot
        self.now = now
        self.target = False  # not asked yet, so starting the app announces nothing
        self.offset = None
        self.failures = 0
        self.error = ""

    def run(self):
        while not self.pilot.shutdown.wait(self.step()):
            pass

    def step(self):
        """Ask Telegram once and return the seconds to wait before asking again."""
        target = self.pilot.remote_target()
        previous, switched = self.target, self.target is not False and target != self.target
        if target != previous:
            self.target, self.offset, self.failures, self.error = target, None, 0, ""
        if target is None:
            if switched:
                self._remove_buttons(previous)
            return 1
        try:
            client = self.pilot.telegram_factory(*target)
            if switched:
                self.pilot.remote_reply(client, ENABLED)
            expired = False
            for update in client.get_messages(self.offset, POLL_SECONDS):
                # The settings may have changed while Telegram was holding the request.
                if self.pilot.remote_target() != target:
                    return 0
                # Move on before acting, so a failed reply never repeats a command.
                self.offset = update["update_id"] + 1
                message = update.get("message")
                if not self._from_owner(message, target[1]):
                    continue
                if self.now() - message.get("date", 0) > MAX_AGE_SECONDS:
                    expired = True
                    continue
                self.pilot.remote_reply(client, self._answer(message))
            if expired:
                self.pilot.remote_reply(client, EXPIRED)
        except TelegramRateLimited as exc:
            self.error = str(exc)
            return exc.retry_after
        except TelegramError as exc:
            self.error = str(exc)
        except Exception:
            # Never expose exception text, which might contain transport secrets.
            self.error = "手機遠端控制發生錯誤，稍後會自動重試。"
        else:
            self.failures, self.error = 0, ""
            return 1
        self.failures += 1
        return min(60, 5 * 2 ** min(self.failures - 1, 4))

    def _remove_buttons(self, previous):
        # A cleared token or another chat is no longer ours to use.
        if self.pilot.telegram_target() != previous:
            return
        try:
            self.pilot.remote_reply(self.pilot.telegram_factory(*previous), DISABLED, keyboard=[])
        except Exception:
            pass  # Only the unused buttons stay behind, and the exception might contain secrets.

    @staticmethod
    def _from_owner(message, chat_id):
        if not isinstance(message, dict):
            return False
        chat, sender = message.get("chat"), message.get("from")
        return (isinstance(chat, dict) and isinstance(sender, dict) and chat.get("type") == "private"
                and str(chat.get("id")) == str(sender.get("id")) == chat_id)

    def _answer(self, message):
        text = str(message.get("text") or "").strip().lower()
        slash = re.match(r"/([a-z]+)(?:@\w+)?(?!\S)", text)
        label = re.sub(r"\W", "", text)  # a button's label without its icon
        for name in COMMANDS:
            if label == COMMANDS[name] or slash and slash[1] == name:
                return self.pilot.remote_command(name)
        return HELP
