"""The regions of the core's region table (src/core/internal/compose/regions.go), named in the
UI's language. The core only hands the UI region codes (docs/routing.md §8.7); it names the
region groups it generates itself, with a flag, in the plan's locale.

The order is the table's: region groups and the target dropdown list regions in it.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QCoreApplication

from openweir.i18n import QT_TRANSLATE_NOOP

OTHER = "ZZ"  # nodes no row of the table matches (CLDR's "unknown region")
REGION_PREFIX = "region:"

REGIONS = {
    "HK": QT_TRANSLATE_NOOP("Regions", "香港"),
    "TW": QT_TRANSLATE_NOOP("Regions", "台湾"),
    "MO": QT_TRANSLATE_NOOP("Regions", "澳门"),
    "JP": QT_TRANSLATE_NOOP("Regions", "日本"),
    "KR": QT_TRANSLATE_NOOP("Regions", "韩国"),
    "SG": QT_TRANSLATE_NOOP("Regions", "新加坡"),
    "US": QT_TRANSLATE_NOOP("Regions", "美国"),
    "CA": QT_TRANSLATE_NOOP("Regions", "加拿大"),
    "GB": QT_TRANSLATE_NOOP("Regions", "英国"),
    "FR": QT_TRANSLATE_NOOP("Regions", "法国"),
    "DE": QT_TRANSLATE_NOOP("Regions", "德国"),
    "NL": QT_TRANSLATE_NOOP("Regions", "荷兰"),
    "RU": QT_TRANSLATE_NOOP("Regions", "俄罗斯"),
    "TR": QT_TRANSLATE_NOOP("Regions", "土耳其"),
    "ID": QT_TRANSLATE_NOOP("Regions", "印度尼西亚"),
    "IN": QT_TRANSLATE_NOOP("Regions", "印度"),
    "TH": QT_TRANSLATE_NOOP("Regions", "泰国"),
    "VN": QT_TRANSLATE_NOOP("Regions", "越南"),
    "MY": QT_TRANSLATE_NOOP("Regions", "马来西亚"),
    "PH": QT_TRANSLATE_NOOP("Regions", "菲律宾"),
    "AU": QT_TRANSLATE_NOOP("Regions", "澳大利亚"),
    "AR": QT_TRANSLATE_NOOP("Regions", "阿根廷"),
    "BR": QT_TRANSLATE_NOOP("Regions", "巴西"),
    "AE": QT_TRANSLATE_NOOP("Regions", "阿联酋"),
    "CN": QT_TRANSLATE_NOOP("Regions", "中国"),
    OTHER: QT_TRANSLATE_NOOP("Regions", "其他地区"),
}
CODES = tuple(REGIONS)


def region_name(code: str) -> str:
    """The region's name in the UI language; the code itself for one the table lacks."""
    text = REGIONS.get(code)
    return QCoreApplication.translate("Regions", text) if text else code


def region_id(code: str) -> str:
    """The id of the region's group, as plans and rule targets write it."""
    return REGION_PREFIX + code


def region_code(group_id: str) -> str | None:
    """The region code of a region group id; None for other ids."""
    return group_id.removeprefix(REGION_PREFIX) if group_id.startswith(REGION_PREFIX) else None


# How the core finds a region in a node name: regions.go's patterns, in its order, the first that
# matches wins (tests/test_services.py keeps the two the same). Codes match in upper case only and
# not inside a word, so "US" finds "US 01" and "US01" but not "RUSSIA" or "plus".
def _code(alternatives: str) -> str:
    return rf"(?<![A-Za-z])(?:{alternatives})(?![A-Za-z])"


PATTERNS = {
    "HK": r"🇭🇰|香港|港|(?i:hong ?kong)|" + _code("HK|HKG"),
    "TW": r"🇹🇼|台湾|臺灣|台灣|台北|新北|彰化|(?i:taiwan|taipei)|" + _code("TW|TWN"),
    "MO": r"🇲🇴|澳门|澳門|(?i:maca[ou])|" + _code("MO|MAC"),
    "JP": r"🇯🇵|日本|东京|東京|大阪|埼玉|(?i:japan|tokyo|osaka)|" + _code("JP|JPN"),
    "KR": r"🇰🇷|韩国|韓國|首尔|首爾|春川|(?i:korea|seoul)|" + _code("KR|KOR"),
    "SG": r"🇸🇬|新加坡|狮城|獅城|(?i:singapore)|" + _code("SG|SGP"),
    "US": r"🇺🇸|美国|美國|洛杉矶|洛杉磯|圣何塞|聖何塞|硅谷|西雅图|西雅圖|"
    r"纽约|紐約|芝加哥|达拉斯|達拉斯|"
    r"(?i:united ?states|los ?angeles|san ?jose|silicon ?valley|seattle|new ?york|chicago|dallas)|"
    + _code("US|USA"),
    "CA": r"🇨🇦|加拿大|多伦多|多倫多|温哥华|溫哥華|蒙特利尔|(?i:canada|toronto|vancouver|montreal)|"
    + _code("CA|CAN"),
    "GB": r"🇬🇧|英国|英國|伦敦|倫敦|(?i:united ?kingdom|britain|london)|" + _code("UK|GBR"),
    "FR": r"🇫🇷|法国|法國|巴黎|(?i:france|paris)|" + _code("FR|FRA"),
    "DE": r"🇩🇪|德国|德國|法兰克福|法蘭克福|(?i:germany|frankfurt)|" + _code("DE|DEU"),
    "NL": r"🇳🇱|荷兰|荷蘭|阿姆斯特丹|(?i:netherlands|holland|amsterdam)|" + _code("NL|NLD"),
    "RU": r"🇷🇺|俄罗斯|俄羅斯|莫斯科|(?i:russia|moscow)|" + _code("RU|RUS"),
    "TR": r"🇹🇷|土耳其|伊斯坦布尔|(?i:turkey|türkiye|istanbul)|" + _code("TR|TUR"),
    "ID": r"🇮🇩|印尼|印度尼西亚|印度尼西亞|雅加达|雅加達|(?i:indonesia|jakarta)|" + _code("ID|IDN"),
    "IN": r"🇮🇳|印度(?!尼)|孟买|孟買|(?i:india|mumbai)|" + _code("IN|IND"),
    "TH": r"🇹🇭|泰国|泰國|曼谷|(?i:thailand|bangkok)|" + _code("TH|THA"),
    "VN": r"🇻🇳|越南|胡志明|河内|河內|(?i:viet ?nam|hanoi)|" + _code("VN|VNM"),
    "MY": r"🇲🇾|马来西亚|馬來西亞|吉隆坡|(?i:malaysia|kuala ?lumpur)|" + _code("MY|MYS"),
    "PH": r"🇵🇭|菲律宾|菲律賓|马尼拉|馬尼拉|(?i:philippines|manila)|" + _code("PH|PHL"),
    "AU": r"🇦🇺|澳大利亚|澳大利亞|澳洲|悉尼|墨尔本|墨爾本|(?i:australia|sydney|melbourne)|"
    + _code("AU|AUS"),
    "AR": r"🇦🇷|阿根廷|(?i:argentina)|" + _code("AR|ARG"),
    "BR": r"🇧🇷|巴西|圣保罗|聖保羅|(?i:brazil|s[aã]o ?paulo)|" + _code("BR|BRA"),
    "AE": r"🇦🇪|阿联酋|阿聯酋|迪拜|杜拜|(?i:emirates|dubai)|" + _code("AE|UAE"),
    "CN": r"🇨🇳|中国|中國|大陆|大陸|回国|回國|(?i:mainland ?china)|(?<![A-Za-z])CN(?![A-Za-z0-9])",
}
_COMPILED = [(code, re.compile(pattern)) for code, pattern in PATTERNS.items()]


def region_of(name: str) -> str:
    """The region the core gives a node of this name: the first table row that finds it, or
    OTHER."""
    for code, pattern in _COMPILED:
        if pattern.search(name):
            return code
    return OTHER


# Where each region's nodes usually exit, as (longitude, latitude), for the home map: the same
# cities as the router plugin's map.
PLACES = {
    "HK": (114.17, 22.32),
    "TW": (121.56, 25.03),
    "MO": (113.54, 22.19),
    "JP": (139.69, 35.69),
    "KR": (126.98, 37.57),
    "SG": (103.82, 1.35),
    "US": (-118.24, 34.05),
    "CA": (-79.38, 43.65),
    "GB": (-0.13, 51.51),
    "FR": (2.35, 48.86),
    "DE": (8.68, 50.11),
    "NL": (4.9, 52.37),
    "RU": (37.62, 55.76),
    "TR": (28.98, 41.01),
    "ID": (106.85, -6.21),
    "IN": (72.88, 19.08),
    "TH": (100.5, 13.76),
    "VN": (106.63, 10.82),
    "MY": (101.69, 3.14),
    "PH": (120.98, 14.6),
    "AU": (151.21, -33.87),
    "AR": (-58.38, -34.6),
    "BR": (-46.63, -23.55),
    "AE": (55.27, 25.2),
    "CN": (116.4, 39.9),
}
