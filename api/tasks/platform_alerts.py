"""Warn the platform's superusers before a provider balance stops every call."""

from loguru import logger

from api.db import db_client
from api.services.configuration.llm_fallback import deepseek_balance
from api.services.email import platform_balance_email, send_email
from api.services.security import rate_limit

LOW_DEEPSEEK_USD = 1.0
# One mail a day is enough to act on; the page /superadmin/costs shows it all the time.
_ALERT_ONCE_A_DAY = rate_limit.Limit("deepseek_low_alert", 1, 24 * 60 * 60)


async def check_deepseek_balance(_ctx) -> None:
    balance = await deepseek_balance()
    if balance is None or (balance.available and balance.usd >= LOW_DEEPSEEK_USD):
        return
    allowed, _ = await rate_limit.hit(_ALERT_ONCE_A_DAY, "platform")
    if not allowed:
        return
    logger.error(f"DeepSeek balance is low: ${balance.usd:.2f}")
    for to in await db_client.get_superuser_emails():
        try:
            await send_email(platform_balance_email(to, balance.usd, balance.available))
        except Exception as e:
            logger.error(f"Could not send the DeepSeek balance mail: {e}")
