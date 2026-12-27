"""Shared title filters for the briefing collectors."""
import re

INCLUDE = (
    "연수", "교육", "워크숍", "워크샵", "행사", "국제회의", "컨벤션",
    "MICE", "마이스", "해외탐방", "국외탐방", "현장체험", "수학여행",
    "캠프", "해커톤", "리빙랩", "성과공유", "런케이션", "인센티브",
    "국외출장", "해외출장", "제주 교육", "제주 연수", "교류", "마케팅",
)
# Whitespace-insensitive title matching also covers spellings such as 차량임차.
EXCLUDE = re.compile(
    r"포럼|세미나|박람회|전시회|성과공유회|주차안내|주차유도|"
    r"차량임차|차량임대|버스임차|버스임대|장비구매|장비구입|시설공사|"
    r"취소공고|공고취소|입찰취소|^\[?취소\]?|"
    r"사용권|라이선스|서버구매|기자재구매|시스템유지보수|소프트웨어구매|환경개선공사"
)
def compact(value):
    return re.sub(r"\s+", "", str(value or "")).casefold()

def is_excluded(title, kind=""):
    return bool(EXCLUDE.search(compact(title)) or "취소" in compact(kind))

def is_relevant(title, kind=""):
    t = compact(title)
    return bool(t and not is_excluded(title, kind) and any(compact(k) in t for k in INCLUDE))
