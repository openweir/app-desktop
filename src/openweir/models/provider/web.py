"""The provider's user center pages the app opens in the browser (docs/accounts.md §6.2, D58):
buying, renewing, paying, topping up, orders, passwords and two-factor all happen there. Each
URL is the provider's origin plus a fixed path; the only value in it, a subscription id from
billing, is checked so it cannot change where it leads."""

from __future__ import annotations

from openweir.models.provider.api import origin as _origin
from openweir.models.provider.types import PROVIDER_INVALID_ADDRESS, ProviderError


def _base(origin: str) -> str:
    if _origin(origin) != origin:
        raise ProviderError(PROVIDER_INVALID_ADDRESS, "not an origin")
    return origin


def home(origin: str) -> str:
    """在用户中心打开: plans, top-ups and orders are reached from there."""
    return f"{_base(origin)}/"


def renew(origin: str, remote_id: int) -> str:
    """续费: the subscription's page (RemoteSubscription.id, a profile's remote_id)."""
    if isinstance(remote_id, bool) or not isinstance(remote_id, int) or remote_id <= 0:
        raise ValueError("a subscription id is a positive integer")
    return f"{_base(origin)}/subscription?id={remote_id}"


def plans(origin: str) -> str:
    """更换套餐, 选购套餐: the plans on sale."""
    return f"{_base(origin)}/plans"


def security(origin: str) -> str:
    """密码与两步验证."""
    return f"{_base(origin)}/settings/security"


def devices(origin: str) -> str:
    """登录设备."""
    return f"{_base(origin)}/settings/devices"
