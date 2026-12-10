"""Account ViewModel: the 账号 page (docs/accounts.md §6, §7.4; DESIGN.md "账号页"). It shows a
section for each provider account: the subscription in use or the best one, and what can be
done with the account; the account's subscriptions are ProfilesViewModel's rows of it. Nothing
here changes the account but auto-renew. There is no buying in the app, as in the OpenWrt
plugin: buying, renewing, topping up, orders, passwords and two-factor open the provider's user
center in the browser (D58), and the account syncs once the window is back. Signing in is
ProviderSignInViewModel's, whose steps the page shows under the sections.

What it reads, and when:

    the accounts      AccountsService.summaries() and the profiles' names, from memory: at
                      start, whenever the subscriptions change (the minute's check syncs the
                      accounts first), after signing in, and after what this page does
    billing           sync_all(max_age=60) as the page shows; sync_all() as the window comes
                      back, which syncs the accounts whose user center was opened in the last
                      10 minutes (Accounts.watch); sync(id) on 刷新
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, fields
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtQml import QmlElement, QmlUncreatable

from openweir.models import format as fmt
from openweir.models.library import ProfileLibrary, Updated
from openweir.models.profiles import ProfileError, ProfileList
from openweir.models.provider import web
from openweir.models.provider.sync import most_left, names, next_reset
from openweir.models.provider.types import (
    PROVIDER_ACCOUNT_DISABLED,
    PROVIDER_LINK_UNAVAILABLE,
    PROVIDER_SIGN_IN_REQUIRED,
    RESET_NONE,
    AccountSummary,
    ProviderError,
    ProviderRemoval,
    ProviderState,
    RemoteSubscription,
)
from openweir.viewmodels.common.async_runner import AsyncRunner
from openweir.viewmodels.common.keyed_list import KeyedListModel
from openweir.viewmodels.feedback import failure_text
from openweir.viewmodels.profiles import sign_out_text
from openweir.viewmodels.provider_text import (
    TONE_DANGER,
    TONE_WARNING,
    account_status,
    condition_status,
    listed,
    notice_status,
)

QML_IMPORT_NAME = "OpenWeir"
QML_IMPORT_MAJOR_VERSION = 1

# The account states in which nothing can be read for it until it signs in again.
_SIGNED_OUT = (ProviderState.SIGN_IN_REQUIRED, ProviderState.ACCOUNT_DISABLED)
# Failures that leave the account in one of them: its section says so by the state.
_SIGNS_OUT = frozenset({PROVIDER_SIGN_IN_REQUIRED, PROVIDER_ACCOUNT_DISABLED})


@dataclass(frozen=True)
class AccountRow:
    """One provider's section of the 账号 page."""

    providerId: str
    siteName: str
    # Under the site's name: the account, and what is wrong with it, in ``statusTone``.
    status: str
    statusTone: str
    needsSignIn: bool  # 当前订阅 starts with 重新登录…
    signInText: str  # 需要重新登录 or 账户已停用
    signInDanger: bool
    hasSubscriptions: bool
    currentName: str
    currentStatus: str
    currentTone: str
    currentUsage: str  # 本期流量: 12.3 / 100 GB, or what was used of an unlimited one
    currentHasQuota: bool
    currentUsedFraction: float
    currentReset: str  # 下次重置: a date, 不重置, or — when billing does not say
    currentExpiry: str
    currentDevices: str  # 2 / 3 台在线
    autoRenew: bool
    canSetAutoRenew: bool  # signed in, and no change of it on its way
    autoRenewError: str  # why the last change failed, under the switch in danger
    busy: bool  # 刷新 or 退出登录 runs

    @property
    def id(self) -> str:  # KeyedListModel's; QML reserves ``id``
        return self.providerId


@QmlElement
@QmlUncreatable("AccountViewModel is created in Python and injected into the view.")  # pyright: ignore[reportCallIssue]
class AccountViewModel(QObject):
    changed = Signal()
    signInRequested = Signal(str)  # 重新登录…: the sign-in steps, on the provider's origin
    signOutRequested = Signal()  # 退出登录 awaits confirmation; the view asks
    profilesChanged = Signal()  # 退出登录 or a sync changed the profiles
    applied = Signal()  # the tunnel may run another config now

    def __init__(
        self,
        library: ProfileLibrary,
        runner: AsyncRunner,
        clock: Callable[[], float] = time.time,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._accounts = library.accounts
        self._runner = runner
        self._clock = clock
        self._summaries: tuple[AccountSummary, ...] = ()
        self._names: dict[tuple[str, int], str] = {}  # profile names by provider and remote id
        self._loaded = False  # the accounts were read once
        self._shown = False  # the page shows
        self._sync_when_read = False  # shown before the accounts were read
        self._reading = False
        self._read_again = False  # asked for while a read was on its way
        self._syncing = False  # sync_all
        self._error = ""  # reading the accounts failed: the page's header says why
        # By provider id: what the last action of its section ran into, 刷新 on its way,
        # auto-renew as asked until billing answers, and why that change failed.
        self._errors: dict[str, str] = {}
        self._refreshing: set[str] = set()
        self._renewing: dict[str, bool] = {}
        self._renew_errors: dict[str, BaseException] = {}
        self._sign_out: ProviderRemoval | None = None  # the last one asked about
        self._sign_out_pending = False  # while the dialog closes
        self._signing_out = ""  # the provider signing out
        self._read_timer = QTimer(self)
        self._read_timer.setSingleShot(True)
        self._read_timer.setInterval(0)  # every change in one turn of the event loop reads once
        self._read_timer.timeout.connect(self._read)
        # Rows update in place, so the sections keep their delegates and the keyboard focus.
        self._rows = KeyedListModel([f.name for f in fields(AccountRow)], self)

    def start(self) -> None:
        self.reload()

    def stop(self) -> None:
        self._read_timer.stop()

    def retranslate(self) -> None:
        """Re-read the texts in the language just installed."""
        self._changed()

    # -- reading the accounts ----------------------------------------------------------------
    @Slot()
    def reload(self) -> None:
        """Read the accounts again, once for all that asks in one turn of the event loop."""
        self._read_timer.start()

    def _read(self) -> None:
        if self._reading:
            self._read_again = True
            return
        self._reading = True
        self._read_again = False

        async def read() -> tuple[tuple[AccountSummary, ...], ProfileList]:
            return await self._accounts.summaries(), await self._library.current()

        def done(result: tuple[tuple[AccountSummary, ...], ProfileList]) -> None:
            self._reading = False
            self._take(*result)
            if self._read_again:
                self._read()

        def failed(error: BaseException) -> None:
            self._reading = False
            self._error = failure_text(error)
            self._changed()
            if self._read_again:
                self._read()

        self._runner.submit(read(), done, failed)

    def _take(self, summaries: tuple[AccountSummary, ...], profiles: ProfileList) -> None:
        self._summaries = summaries
        self._names = {
            (p.provider_id, p.remote_id): p.name
            for p in profiles.profiles
            if p.is_provider and p.provider_id is not None and p.remote_id is not None
        }
        self._loaded = True
        self._error = ""
        if self._sync_when_read:
            self._sync_when_read = False
            if self._shown:
                self._sync_all(max_age=60)
        # What was kept of the accounts that went goes with them.
        present = {s.provider.id for s in summaries}
        for kept in (self._errors, self._renewing, self._renew_errors):
            for provider_id in [k for k in kept if k not in present]:
                del kept[provider_id]
        self._changed()

    def _summary(self, provider_id: str) -> AccountSummary | None:
        return next((s for s in self._summaries if s.provider.id == provider_id), None)

    @staticmethod
    def _signed_out(summary: AccountSummary) -> bool:
        return summary.state in _SIGNED_OUT

    def signed_in(self, _provider_id: str) -> None:
        """A sign-in completed: the page shows that account too."""
        self.reload()

    # -- the page ----------------------------------------------------------------------------
    def set_shown(self, shown: bool) -> None:
        """The page shows, or another does. Shown, it syncs the accounts not synced in the
        last minute (docs/accounts.md §5.3)."""
        self._shown = shown
        if shown and not self._loaded:
            self._sync_when_read = True
        elif shown:
            self._sync_all(max_age=60)

    @Slot()
    def windowActivated(self) -> None:
        """The window became active again, maybe back from the user center (D58): sync the
        accounts watched since a page of it was opened (Accounts.watch)."""
        if self._shown and self._summaries:
            self._sync_all()

    def _sync_all(self, *, max_age: float | None = None) -> None:
        if self._syncing or not self._summaries:
            return
        self._syncing = True
        accounts = self._accounts
        sync = accounts.sync_all() if max_age is None else accounts.sync_all(max_age=max_age)

        def synced(update: Updated) -> None:
            self._syncing = False
            self._synced(update)

        def failed(error: BaseException) -> None:
            self._syncing = False
            self._error = failure_text(error)
            self.reload()

        self._runner.submit(sync, synced, failed)

    def _synced(self, update: Updated) -> None:
        """A sync may have added, renamed or updated profiles: the pages read them again."""
        self.profilesChanged.emit()
        if update.applied:
            self.applied.emit()
        self.reload()

    @Property(bool, notify=changed)
    def hasAccounts(self) -> bool:
        return bool(self._summaries)

    @Property(bool, notify=changed)
    def loaded(self) -> bool:
        return self._loaded

    @Property(str, notify=changed)
    def error(self) -> str:
        """Why the accounts could not be read, in the page's header."""
        return self._error

    @Property(QObject, constant=True)
    def accounts(self) -> KeyedListModel:
        """The provider accounts as AccountRow items, in the order they were signed in to."""
        return self._rows

    # -- a section ---------------------------------------------------------------------------
    def _status(self, summary: AccountSummary) -> tuple[str, str]:
        """Under the site's name (DESIGN.md "账号页"): the account, then what the last action
        ran into, that 刷新 runs, why it needs signing in again, or when it last synced while
        the provider cannot be reached."""
        provider_id, account = summary.provider.id, summary.provider.account
        if error := self._errors.get(provider_id):
            return error, TONE_DANGER
        if provider_id in self._refreshing:
            return self.tr("{account} · 正在同步…").format(account=account), ""
        if summary.state in _SIGNED_OUT:
            status = account_status(summary.state)
            text = self.tr("{account} · {state}").format(account=account, state=status.text)
            return text, TONE_DANGER if status.danger else TONE_WARNING
        if summary.state == ProviderState.CREDENTIALS_UNAVAILABLE:
            error = ProfileError("credentials_unavailable", "")
            return failure_text(error), TONE_WARNING
        if summary.error and summary.synced_at is not None:
            # Offline, or the provider failed since: what shows is what it said then.
            ago = fmt.ago(summary.synced_at, self._clock())
            return self.tr("{account} · 上次同步 {ago}").format(account=account, ago=ago), ""
        if summary.error:
            return self.tr("{account} · 未能同步").format(account=account), TONE_WARNING
        return account, ""

    def _current(self, summary: AccountSummary, now: float) -> RemoteSubscription | None:
        """The subscription 当前订阅 shows: the one in use, else the one with the most left
        (docs/accounts.md §7.4), else, when none can be used, the one that runs out last,
        which is the one to renew."""
        subscriptions = summary.subscriptions
        if not subscriptions:
            return None
        found = next((s for s in subscriptions if s.id == summary.active), None)
        if found is not None:
            return found
        best = most_left(subscriptions, now)
        if best is not None:
            return best
        return max(
            subscriptions,
            key=lambda s: (math.inf if s.expire_at is None else s.expire_at, -s.id),
        )

    def _name(self, summary: AccountSummary, subscription: RemoteSubscription) -> str:
        name = self._names.get((summary.provider.id, subscription.id))
        return name or names(summary.subscriptions)[subscription.id]

    def _condition(
        self, summary: AccountSummary, subscription: RemoteSubscription, now: float
    ) -> tuple[str, str]:
        """A subscription's status and its tone: 有效, or what billing says of it
        (docs/accounts.md §5.5), or why its config is kept; 试用 before it."""
        notice = summary.notices.get(subscription.id)
        if notice == PROVIDER_LINK_UNAVAILABLE:
            status = notice_status(notice)
        else:
            status = condition_status(subscription, now)
        return listed(status, subscription.trial), status.tone

    def _expiry(self, subscription: RemoteSubscription) -> str:
        if subscription.expire_at is None:
            return self.tr("长期有效")
        return fmt.date(subscription.expire_at)

    def _reset(self, subscription: RemoteSubscription) -> str:
        if subscription.reset_mode == RESET_NONE:
            return self.tr("不重置")
        when = next_reset(subscription)
        return fmt.date(when) if when is not None else "—"

    def _devices(self, subscription: RemoteSubscription) -> str:
        online = subscription.online_devices
        if not subscription.device_limit:
            return self.tr("%n 台在线 · 不限台数", "", online)
        return self.tr("{online} / {limit} 台在线").format(
            online=online, limit=subscription.device_limit
        )

    def _can_set_auto_renew(self, summary: AccountSummary, now: float) -> bool:
        provider_id = summary.provider.id
        return (
            self._current(summary, now) is not None
            and summary.state == ProviderState.SIGNED_IN
            and provider_id not in self._renewing
            and self._signing_out != provider_id
        )

    def _row(self, summary: AccountSummary, now: float) -> AccountRow:
        provider_id = summary.provider.id
        status, tone = self._status(summary)
        signed_out = account_status(summary.state) if self._signed_out(summary) else None
        current = self._current(summary, now)
        name = current_status = current_tone = usage = reset = expiry = devices = ""
        has_quota, fraction, auto_renew = False, 0.0, False
        if current is not None:
            name = self._name(summary, current)
            current_status, current_tone = self._condition(summary, current, now)
            if current.total:
                usage = fmt.usage(current.used, current.total)
                has_quota = True
                fraction = min(current.used / current.total, 1.0)
            else:
                usage = self.tr("{used} · 不限流量").format(used=fmt.size(current.used))
            reset = self._reset(current)
            expiry = self._expiry(current)
            devices = self._devices(current)
            auto_renew = self._renewing.get(provider_id, current.auto_renew)
        renew_error = self._renew_errors.get(provider_id)
        return AccountRow(
            providerId=provider_id,
            siteName=summary.provider.name,
            status=status,
            statusTone=tone,
            needsSignIn=signed_out is not None,
            signInText=signed_out.text if signed_out is not None else "",
            signInDanger=signed_out.danger if signed_out is not None else False,
            hasSubscriptions=bool(summary.subscriptions),
            currentName=name,
            currentStatus=current_status,
            currentTone=current_tone,
            currentUsage=usage,
            currentHasQuota=has_quota,
            currentUsedFraction=fraction,
            currentReset=reset,
            currentExpiry=expiry,
            currentDevices=devices,
            autoRenew=auto_renew,
            canSetAutoRenew=self._can_set_auto_renew(summary, now),
            autoRenewError=failure_text(renew_error) if renew_error is not None else "",
            busy=provider_id in self._refreshing or self._signing_out == provider_id,
        )

    def _changed(self) -> None:
        """Make the sections again, then say so. Not a slot of ``changed``: QML's bindings
        hear a signal before its connections do, and would read the former rows."""
        now = self._clock()
        self._rows.sync([self._row(summary, now) for summary in self._summaries])
        self.changed.emit()

    @Slot(str)
    def signInAgain(self, provider_id: str) -> None:
        """重新登录…: the sign-in steps, on the provider's address."""
        summary = self._summary(provider_id)
        if summary is not None:
            self.signInRequested.emit(summary.provider.origin)

    # -- auto-renew --------------------------------------------------------------------------
    @Slot(str, bool)
    def setAutoRenew(self, provider_id: str, enabled: bool) -> None:
        """自动续费 of the account's 当前订阅, the one thing the app changes in billing (D58).
        The switch shows the change at once and goes back if the provider refuses it."""
        summary = self._summary(provider_id)
        now = self._clock()
        if summary is None or not self._can_set_auto_renew(summary, now):
            return
        current = self._current(summary, now)
        assert current is not None
        self._renewing[provider_id] = enabled
        self._renew_errors.pop(provider_id, None)
        self._changed()

        def done(_: RemoteSubscription) -> None:
            self._renewing.pop(provider_id, None)
            self.reload()  # the stored billing has it now

        def failed(error: BaseException) -> None:
            self._renewing.pop(provider_id, None)
            self._renew_errors[provider_id] = error
            self._changed()
            self.reload()  # a refused session leaves the account signed out

        change = self._accounts.set_auto_renew(provider_id, current.id, enabled)
        self._runner.submit(change, done, failed)

    # -- the browser -------------------------------------------------------------------------
    def _open(self, provider_id: str, page: Callable[[str], str]) -> None:
        """Open a page of the user center (docs/accounts.md §6.2) in the browser; the account
        is watched, so that what was done there shows as the window comes back."""
        summary = self._summary(provider_id)
        if summary is None:
            return
        try:
            address = page(summary.provider.origin)
        except (ProviderError, ValueError) as error:
            self._errors[provider_id] = failure_text(error)
            self._changed()
            return
        QDesktopServices.openUrl(QUrl(address))
        # Signed out meanwhile, there is nothing left to watch.
        self._runner.submit(self._accounts.watch(provider_id), None, lambda _error: None)

    @Slot(str)
    def openUserCenter(self, provider_id: str) -> None:
        """在用户中心打开: buying, topping up and the orders are there."""
        self._open(provider_id, web.home)

    @Slot(str)
    def renew(self, provider_id: str) -> None:
        """续费 of the account's 当前订阅."""
        summary = self._summary(provider_id)
        current = self._current(summary, self._clock()) if summary is not None else None
        if current is not None:
            remote_id = current.id
            self._open(provider_id, lambda origin: web.renew(origin, remote_id))

    @Slot(str)
    def openPlans(self, provider_id: str) -> None:
        """更换套餐, 选购套餐."""
        self._open(provider_id, web.plans)

    @Slot(str)
    def openSecurity(self, provider_id: str) -> None:
        """密码与两步验证."""
        self._open(provider_id, web.security)

    @Slot(str)
    def openDevices(self, provider_id: str) -> None:
        """登录设备."""
        self._open(provider_id, web.devices)

    # -- actions -----------------------------------------------------------------------------
    def _act(
        self,
        provider_id: str,
        action: Coroutine[Any, Any, Any],
        done: Callable[[Any], None],
        settle: Callable[[], None] = lambda: None,
    ) -> None:
        """Run an action of a section; its failure takes the section's status."""
        self._errors.pop(provider_id, None)
        self._changed()

        def succeeded(result: Any) -> None:
            settle()
            done(result)

        def failed(error: BaseException) -> None:
            settle()
            if getattr(error, "code", "") not in _SIGNS_OUT:
                self._errors[provider_id] = failure_text(error)
            self._changed()
            self.reload()

        self._runner.submit(action, succeeded, failed)

    @Slot(str)
    def refresh(self, provider_id: str) -> None:
        """刷新: sync the account now."""
        if self._summary(provider_id) is None or provider_id in self._refreshing:
            return
        self._refreshing.add(provider_id)

        def settle() -> None:
            self._refreshing.discard(provider_id)

        self._act(provider_id, self._accounts.sync(provider_id), self._synced, settle)

    # -- 退出登录 ------------------------------------------------------------------------------
    @Slot(str)
    def requestSignOut(self, provider_id: str) -> None:
        """退出登录: work out what it removes, then ask the view to confirm it
        (docs/accounts.md §4.4)."""
        if self._summary(provider_id) is None or self._signing_out:
            return

        def ready(removal: ProviderRemoval) -> None:
            self._sign_out = removal
            self._sign_out_pending = True
            self._changed()
            self.signOutRequested.emit()

        self._act(provider_id, self._accounts.sign_out_removal(provider_id), ready)

    @Property(str, notify=changed)
    def signOutTitle(self) -> str:
        if self._sign_out is None:
            return ""
        return self.tr("退出「{name}」？").format(name=self._sign_out.provider.name)

    @Property(str, notify=changed)
    def signOutText(self) -> str:
        return sign_out_text(self._sign_out) if self._sign_out is not None else ""

    @Slot()
    def confirmSignOut(self) -> None:
        """Sign out: the provider's subscriptions go, whose rules come next takes over, and
        its section goes; with none left, the page shows the sign-in steps."""
        if self._sign_out is None or not self._sign_out_pending:
            return
        self._sign_out_pending = False
        provider_id = self._sign_out.provider.id
        self._signing_out = provider_id

        def settle() -> None:
            self._signing_out = ""

        def done(_: ProfileList) -> None:
            self.profilesChanged.emit()
            self.applied.emit()
            self.reload()

        self._act(provider_id, self._accounts.sign_out(provider_id), done, settle)

    @Slot()
    def cancelSignOut(self) -> None:
        self._sign_out_pending = False
