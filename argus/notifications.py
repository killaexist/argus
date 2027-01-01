"""Уведомления (Telegram Bot API) без новых зависимостей и без утечки токена."""

import os
import time

from urllib import parse, request


def _telegram_settings(config: dict) -> dict:
    notifications = config.get("notifications", {})
    if not isinstance(notifications, dict):
        return {}
    telegram = notifications.get("telegram", {})
    return telegram if isinstance(telegram, dict) else {}


def send_telegram(
    bot_token: str,
    chat_id: str,
    text: str,
    opener=request.urlopen,
    timeout: int = 5,
) -> bool:
    if not bot_token or not chat_id:
        return False

    payload = parse.urlencode({
        "chat_id": str(chat_id),
        "text": text,
    }).encode("utf-8")
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    req = request.Request(
        url, data=payload, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with opener(req, timeout=timeout) as response:
        response.read()
    return True


def notify(
    storage,
    config: dict,
    event: str,
    message: str,
    now_ms: int | None = None,
    opener=request.urlopen,
) -> dict:
    moment = now_ms if now_ms is not None else int(time.time() * 1000)
    telegram = _telegram_settings(config)
    enabled = bool(telegram.get("enabled", False))

    if not enabled:
        result = {"sent": False, "reason": "disabled"}
    else:
        token_env = str(
            telegram.get("token_env", "TELEGRAM_BOT_TOKEN")
        )
        bot_token = os.environ.get(token_env, "")
        chat_id = str(telegram.get("chat_id", ""))
        if not bot_token or not chat_id:
            result = {"sent": False, "reason": "not_configured"}
        else:
            text = f"ARGUS CORE: {event}: {message}"
            try:
                sent = send_telegram(
                    bot_token, chat_id, text,
                    opener=opener,
                    timeout=int(telegram.get("timeout_seconds", 5)),
                )
                result = {
                    "sent": sent,
                    "reason": "ok" if sent else "not_sent",
                }
            except Exception:
                result = {"sent": False, "reason": "send_failed"}

    storage.save_audit_log(
        "notification",
        "system",
        {"event": event, **result},
        moment,
    )
    return result
