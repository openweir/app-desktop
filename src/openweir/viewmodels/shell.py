"""Shell ViewModel: the rail's pages, and the service's status that the settings page shows."""

from __future__ import annotations

from dataclasses import dataclass, fields

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot
from PySide6.QtQml import QmlElement, QmlUncreatable

from openweir.host.base import HostInfo, TunnelHost
from openweir.i18n import QT_TRANSLATE_NOOP
from openweir.models import format as fmt
from openweir.viewmodels.common.async_runner import AsyncRunner
from openweir.viewmodels.common.keyed_list import KeyedListModel

QML_IMPORT_NAME = "OpenWeir"
QML_IMPORT_MAJOR_VERSION = 1

PAGES = (
    {"id": "home", "label": QT_TRANSLATE_NOOP("ShellViewModel", "首页"), "icon": "home"},
    {"id": "routing", "label": QT_TRANSLATE_NOOP("ShellViewModel", "规则"), "icon": "routing"},
    {"id": "activity", "label": QT_TRANSLATE_NOOP("ShellViewModel", "活动"), "icon": "activity"},
    {"id": "accounts", "label": QT_TRANSLATE_NOOP("ShellViewModel", "账号"), "icon": "account"},
    {"id": "profiles", "label": QT_TRANSLATE_NOOP("ShellViewModel", "订阅"), "icon": "profiles"},
    {"id": "settings", "label": QT_TRANSLATE_NOOP("ShellViewModel", "设置"), "icon": "settings"},
)
# The rail's labels, where its 62px leave room for a short word only (DESIGN.md "术语"); the
# full names above are the tabs' accessible names and the pages' titles.
SHORT_LABELS = {
    "home": QT_TRANSLATE_NOOP("Rail", "首页"),
    "routing": QT_TRANSLATE_NOOP("Rail", "规则"),
    "activity": QT_TRANSLATE_NOOP("Rail", "活动"),
    "accounts": QT_TRANSLATE_NOOP("Rail", "账号"),
    "profiles": QT_TRANSLATE_NOOP("Rail", "订阅"),
    "settings": QT_TRANSLATE_NOOP("Rail", "设置"),
}
SERVICE_POLL_MS = 10_000


@dataclass(frozen=True)
class PageRow:
    """One page in the rail."""

    page: str
    label: str  # the rail's, short
    name: str  # the page's full name
    iconName: str

    @property
    def id(self) -> str:
        return self.page


# PySide6's stub declares QmlUncreatable without __call__, though instances are
# decorators at runtime; pyright needs this hint on every use.
@QmlElement
@QmlUncreatable("ShellViewModel is created in Python and injected into the view.")  # pyright: ignore[reportCallIssue]
class ShellViewModel(QObject):
    currentPageChanged = Signal()
    serviceChanged = Signal()
    tunnelChanged = Signal()

    def __init__(
        self,
        host: TunnelHost,
        runner: AsyncRunner,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._host = host
        self._runner = runner
        self._current_page = "home"
        self._tunnel_running = False
        # Rows update in place, so the other tabs keep their delegates and the keyboard focus.
        self._pages = KeyedListModel([f.name for f in fields(PageRow)], self)
        self._sync_pages()
        self._info: HostInfo | None = None
        self._service_failed = False
        self._refreshing = False
        self._refresh_again = False  # asked for while a read was on its way
        self._timer = QTimer(self)
        self._timer.setInterval(SERVICE_POLL_MS)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        self.refreshService()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def retranslate(self) -> None:
        """Re-read the text properties in the language just installed."""
        self._sync_pages()
        self.serviceChanged.emit()

    @Property(QObject, constant=True)
    def pages(self) -> KeyedListModel:
        """The rail's pages as PageRow items, in order."""
        return self._pages

    def _sync_pages(self) -> None:
        self._pages.sync(
            [
                PageRow(
                    page["id"],
                    QCoreApplication.translate("Rail", SHORT_LABELS[page["id"]]),
                    self.tr(page["label"]),
                    page["icon"],
                )
                for page in PAGES
            ]
        )

    def tunnel_running(self, running: bool) -> None:
        """Whether a running core answers: the tunnel is up and the connection switch is
        not on its way (OverviewViewModel); the home's server panel lists its groups only
        then."""
        if running == self._tunnel_running:
            return
        self._tunnel_running = running
        self.tunnelChanged.emit()

    @Property(bool, notify=tunnelChanged)
    def tunnelRunning(self) -> bool:
        return self._tunnel_running

    @Property(str, notify=currentPageChanged)
    def currentPage(self) -> str:
        return self._current_page

    @Property(int, notify=currentPageChanged)
    def pageIndex(self) -> int:
        return next(i for i, page in enumerate(PAGES) if page["id"] == self._current_page)

    @Slot(str)
    def setPage(self, page: str) -> None:
        """Show ``page``; one the rail does not list stays closed."""
        known = any(p["id"] == page for p in PAGES)
        if page != self._current_page and known:
            self._current_page = page
            self.currentPageChanged.emit()

    @Property(bool, notify=serviceChanged)
    def serviceAvailable(self) -> bool:
        return self._info is not None

    @Property(str, notify=serviceChanged)
    def serviceText(self) -> str:
        return self.tr("服务运行中") if self._info is not None else self.tr("服务不可用")

    @Property(str, notify=serviceChanged)
    def serviceDetail(self) -> str:
        if self._info is None:
            return self.tr("未能连接到服务") if self._service_failed else ""
        return self.tr("{core} · 协议 v{protocol}").format(
            core=fmt.version_number(self._info.core_version), protocol=self._info.protocol_version
        )

    def _poll(self) -> None:
        # A service that answers slowly, up to the 15 s a read may take, is not asked again
        # every poll meanwhile: the reads would pile up, and answer out of order.
        if not self._refreshing:
            self.refreshService()

    @Slot()
    def refreshService(self) -> None:
        """Read the service's info. Asked while a read is on its way, which may have started
        before what prompted this, read once more after it."""
        if self._refreshing:
            self._refresh_again = True
            return
        self._refreshing = True
        self._refresh_again = False
        self._runner.submit(self._host.get_info(), self._apply_info, self._info_failed)

    def _apply_info(self, info: HostInfo) -> None:
        self._info = info
        self._service_failed = False
        self._refreshed()

    def _info_failed(self, error: BaseException) -> None:
        self._info = None
        self._service_failed = True
        self._refreshed()

    def _refreshed(self) -> None:
        self._refreshing = False
        self.serviceChanged.emit()
        if self._refresh_again:
            self.refreshService()
