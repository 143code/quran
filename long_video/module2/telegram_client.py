from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests


class TelegramError(RuntimeError):
    pass


@dataclass(frozen=True)
class TelegramUpdate:
    update_id: int
    raw: dict[str, Any]


def _as_int_chat_id(chat_id: str | int) -> int:
    if isinstance(chat_id, int):
        return chat_id
    s = str(chat_id).strip()
    if not s:
        raise ValueError("chat_id is empty.")
    return int(s)


class TelegramBotClient:
    def __init__(self, *, bot_token: str) -> None:
        token = bot_token.strip()
        if not token:
            raise ValueError("bot_token is empty.")
        self._base = f"https://api.telegram.org/bot{token}"

    def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout_s: int = 0,
        allowed_updates: list[str] | None = None,
    ) -> list[TelegramUpdate]:
        params: dict[str, Any] = {}
        if offset is not None:
            params["offset"] = int(offset)
        params["timeout"] = int(timeout_s)
        if allowed_updates is not None:
            params["allowed_updates"] = allowed_updates

        r = requests.get(f"{self._base}/getUpdates", params=params, timeout=30)
        try:
            payload = r.json()
        except Exception as e:
            raise TelegramError(f"Telegram getUpdates non-JSON response: {e!r}") from e

        if not payload.get("ok"):
            raise TelegramError(f"Telegram getUpdates failed: {payload!r}")

        result = payload.get("result") or []
        updates: list[TelegramUpdate] = []
        for u in result:
            if not isinstance(u, dict):
                continue
            update_id = u.get("update_id")
            if isinstance(update_id, int):
                updates.append(TelegramUpdate(update_id=update_id, raw=u))
        return updates

    def send_audio(
        self,
        *,
        chat_id: str | int,
        audio_path: Path,
        caption: str,
        title: str | None = None,
        performer: str | None = None,
    ) -> dict[str, Any]:
        chat = _as_int_chat_id(chat_id)
        if not audio_path.exists():
            raise FileNotFoundError(str(audio_path))

        data: dict[str, Any] = {"chat_id": chat, "caption": caption}
        if title:
            data["title"] = title
        if performer:
            data["performer"] = performer

        with audio_path.open("rb") as f:
            files = {"audio": (audio_path.name, f)}
            r = requests.post(f"{self._base}/sendAudio", data=data, files=files, timeout=120)

        try:
            payload = r.json()
        except Exception as e:
            raise TelegramError(f"Telegram sendAudio non-JSON response: {e!r}") from e

        if not payload.get("ok"):
            raise TelegramError(f"Telegram sendAudio failed: {payload!r}")
        return payload

    def send_video(
        self,
        *,
        chat_id: str | int,
        video_path: Path,
        caption: str = "",
    ) -> dict[str, Any]:
        chat = _as_int_chat_id(chat_id)
        if not video_path.exists():
            raise FileNotFoundError(str(video_path))

        data: dict[str, Any] = {"chat_id": chat, "caption": caption}
        with video_path.open("rb") as f:
            files = {"video": (video_path.name, f)}
            r = requests.post(f"{self._base}/sendVideo", data=data, files=files, timeout=120)

        try:
            payload = r.json()
        except Exception as e:
            raise TelegramError(f"Telegram sendVideo non-JSON response: {e!r}") from e

        if not payload.get("ok"):
            raise TelegramError(f"Telegram sendVideo failed: {payload!r}")
        return payload

    def send_photo(
        self,
        *,
        chat_id: str | int,
        photo_path: Path,
        caption: str = "",
    ) -> dict[str, Any]:
        """Send a photo. Caption max 1024 characters."""
        chat = _as_int_chat_id(chat_id)
        if not photo_path.exists():
            raise FileNotFoundError(str(photo_path))
        cap = (caption or "")[:1024]
        data: dict[str, Any] = {"chat_id": chat}
        if cap:
            data["caption"] = cap
        with photo_path.open("rb") as f:
            files = {"photo": (photo_path.name, f)}
            r = requests.post(f"{self._base}/sendPhoto", data=data, files=files, timeout=120)
        try:
            payload = r.json()
        except Exception as e:
            raise TelegramError(f"Telegram sendPhoto non-JSON response: {e!r}") from e
        if not payload.get("ok"):
            raise TelegramError(f"Telegram sendPhoto failed: {payload!r}")
        return payload

    def send_message(
        self,
        *,
        chat_id: str | int,
        text: str,
    ) -> dict[str, Any]:
        """Send a text message. Splits into multiple messages if over 4096 chars."""
        chat = _as_int_chat_id(chat_id)
        max_len = 4096
        offset = 0
        payload = None
        while offset < len(text):
            chunk = text[offset : offset + max_len]
            offset += len(chunk)
            r = requests.post(
                f"{self._base}/sendMessage",
                json={"chat_id": chat, "text": chunk},
                timeout=30,
            )
            try:
                payload = r.json()
            except Exception as e:
                raise TelegramError(f"Telegram sendMessage non-JSON response: {e!r}") from e
            if not payload.get("ok"):
                raise TelegramError(f"Telegram sendMessage failed: {payload!r}")
        return payload or {}

    def send_poll(
        self,
        *,
        chat_id: str | int,
        question: str,
        options: list[str],
    ) -> dict[str, Any]:
        """Send a poll. Returns API result; poll_id is result['result']['message']['poll']['id']."""
        chat = _as_int_chat_id(chat_id)
        r = requests.post(
            f"{self._base}/sendPoll",
            json={
                "chat_id": chat,
                "question": question,
                "options": options,
                "is_anonymous": False,
            },
            timeout=30,
        )
        try:
            payload = r.json()
        except Exception as e:
            raise TelegramError(f"Telegram sendPoll non-JSON response: {e!r}") from e
        if not payload.get("ok"):
            raise TelegramError(f"Telegram sendPoll failed: {payload!r}")
        return payload

    def wait_for_poll_answer(
        self,
        *,
        chat_id: str | int,
        poll_id: str,
        timeout_s: int,
        state_path: Path,
        poll_interval_s: float = 2.0,
    ) -> str:
        """Wait for a vote on the poll. Returns 'yes' (option 0), 'no' (option 1), or 'timeout'."""
        wanted_chat = _as_int_chat_id(chat_id)
        state = load_state(state_path)
        last_update_id = state.get("last_update_id")
        offset = int(last_update_id) + 1 if isinstance(last_update_id, int) else None
        deadline = time.time() + max(1, int(timeout_s))

        while time.time() < deadline:
            updates = self.get_updates(
                offset=offset,
                timeout_s=0,
                allowed_updates=["poll_answer"],
            )
            if updates:
                offset = updates[-1].update_id + 1
            for u in updates:
                raw = u.raw
                answer = raw.get("poll_answer")
                if not isinstance(answer, dict):
                    continue
                if str(answer.get("poll_id", "")) != str(poll_id):
                    continue
                option_ids = answer.get("option_ids")
                if isinstance(option_ids, list) and len(option_ids) > 0:
                    idx = option_ids[0]
                    state["last_update_id"] = u.update_id
                    save_state(state_path, state)
                    return "yes" if idx == 0 else "no"
            time.sleep(max(0.2, float(poll_interval_s)))

        if offset is not None:
            state["last_update_id"] = offset - 1
            save_state(state_path, state)
        return "timeout"


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def extract_text_messages(
    updates: list[TelegramUpdate], *, chat_id: str | int | None = None
) -> list[tuple[int, int, str]]:
    """Return (update_id, chat_id, text) for message-like updates with text."""
    wanted_chat = None if chat_id is None else _as_int_chat_id(chat_id)
    out: list[tuple[int, int, str]] = []
    for u in updates:
        raw = u.raw
        msg = raw.get("message") or raw.get("edited_message") or raw.get("channel_post") or raw.get("edited_channel_post")
        if not isinstance(msg, dict):
            continue
        chat = msg.get("chat")
        if not isinstance(chat, dict):
            continue
        cid = chat.get("id")
        if not isinstance(cid, int):
            continue
        if wanted_chat is not None and cid != wanted_chat:
            continue
        text = msg.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        out.append((u.update_id, cid, text.strip()))
    return out


def poll_for_feedback(
    *,
    client: TelegramBotClient,
    chat_id: str | int,
    state_path: Path,
    timeout_s: int,
    poll_interval_s: float = 2.0,
) -> str | None:
    """Poll Telegram updates for a new text message in the given chat."""
    state = load_state(state_path)
    last_update_id = state.get("last_update_id")
    offset = int(last_update_id) + 1 if isinstance(last_update_id, int) else None

    deadline = time.time() + max(1, int(timeout_s))
    latest_text: str | None = None
    latest_update_id: int | None = None

    while time.time() < deadline:
        updates = client.get_updates(offset=offset, timeout_s=0)
        if updates:
            offset = updates[-1].update_id + 1
        msgs = extract_text_messages(updates, chat_id=chat_id)
        if msgs:
            latest_update_id, _, latest_text = msgs[-1]
            break
        time.sleep(max(0.2, float(poll_interval_s)))

    # Persist state so future polls don’t re-read old messages.
    if offset is not None:
        state["last_update_id"] = offset - 1
        save_state(state_path, state)
    elif latest_update_id is not None:
        state["last_update_id"] = latest_update_id
        save_state(state_path, state)

    return latest_text

