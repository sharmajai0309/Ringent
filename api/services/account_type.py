"""Account types: who the customer is.

An organization is a ``business`` (we run everything for them: managed models, our
billing, one-shot phone setup), a ``developer`` (API keys, SDK, workflow builder)
or an ``enterprise`` (team, security and audit features). The type only decides
the landing screen, the menu and the defaults; it never removes data or access.

Members with ``settings.manage`` may switch it from Settings. A superuser can
set it for any organization and lock it, so members can no longer switch it.
"""

from typing import Literal, get_args

AccountType = Literal["business", "developer", "enterprise"]
ACCOUNT_TYPES: tuple[str, ...] = get_args(AccountType)
DEFAULT: AccountType = "developer"
