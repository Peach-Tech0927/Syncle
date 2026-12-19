"""学年暦 PDF からの祝日授業日の抽出と、D1 への登録内容のテスト。

PDF の読み込みは pypdf に任せ、ここでは抽出後のテキストを入力にする。
登録の SQL は、マイグレーションを適用した SQLite に流して確かめる。
"""

import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "scripts"))

import import_school_calendar as school  # noqa: E402

# 2026年度版の PDF から pypdf で取り出したテキストの該当行。全角の記号や、語の途中の空白も実物どおり。
CALENDAR_2026 = """この学年暦は、学部および研究科の暦です。
4/26 ③ 4/27 ③ 4/28 ③ 4/29 ③ 4/30 ④ 5/1 5/2 祝日授業日：4/29（水）昭和の日
7/19 ⑭ 7/20 ⑭ 7/23 試験 7/25 祝日授業日：7/20（月）海の日、前期授業終了：7/23（木）、学期末試験期間：7/24（金）～7/30（木）
10/11 ③ 10/12 ③ 10/17 祝日授業日：10/12（月）スポ ーツの日、四大学運動競技大会(学習院)：10/16（金）～10/18（日）
補講日：6/20（土）・6/27（土）・7/11（土）
春分 3/20 振替 5/6
 2026年度　学年暦
"""


def dates(events):
    return [(event.local_date, event.title, event.description, event.academic_year) for event in events]


def test_extracts_only_holiday_class_days_of_2026():
    assert dates(school.extract_holiday_class_days(CALENDAR_2026)) == [
        ("2026-04-29", "祝日授業日", "昭和の日", 2026),
        ("2026-07-20", "祝日授業日", "海の日", 2026),
        ("2026-10-12", "祝日授業日", "スポーツの日", 2026),
    ]


def test_space_between_label_and_colon_is_read():
    """見出しとコロンの間に空白があっても読み飛ばさず、3件すべて返す。"""
    text = CALENDAR_2026.replace("祝日授業日：7/20（月）海の日", "祝日授業日 ：7/20（月）海の日")
    assert "祝日授業日 ：7/20" in text
    assert [event.local_date for event in school.extract_holiday_class_days(text)] == [
        "2026-04-29", "2026-07-20", "2026-10-12",
    ]


def test_january_to_march_belong_to_the_next_year_and_multiple_entries_are_read():
    text = "2027年度 学年暦\n祝日授業日：1/10（月）成人の日、2/11（金）建国記念の日、後期授業終了：1/21（金）\n"
    assert dates(school.extract_holiday_class_days(text)) == [
        ("2028-01-10", "祝日授業日", "成人の日", 2027),
        ("2028-02-11", "祝日授業日", "建国記念の日", 2027),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("学年暦\n祝日授業日：4/29（水）昭和の日\n", "年度"),
        ("2026年度 学年暦\n2027年度 学年暦\n祝日授業日：4/29（水）昭和の日\n", "年度"),
        ("2026年度 学年暦\n補講日：6/20（土）\n", "1件も"),
        ("2026年度 学年暦\n祝日授業日：4/29（木）昭和の日\n", "曜日"),
        ("2026年度 学年暦\n祝日授業日：4/29（水）\n", "書式"),
        ("2026年度 学年暦\n祝日授業日：4/29（水）・7/20（月）昭和の日\n", "一致しません"),
        ("2026年度 学年暦\n祝日授業日：2/30（月）天皇誕生日\n", "存在しない日付"),
        ("2026年度 学年暦\n祝日授業日：4/29（水）昭和の日\n祝日授業日：4/29（水）昭和の日\n", "重複"),
    ],
)
def test_rejects_unexpected_calendar(text, message):
    with pytest.raises(school.ExtractionError, match=message):
        school.extract_holiday_class_days(text)


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    for migration in sorted((BACKEND / "migrations").glob("*.sql")):
        connection.executescript(migration.read_text(encoding="utf-8"))
    yield connection
    connection.close()


def saved(connection, year=2026):
    return [dict(row) for row in connection.execute(school.select_sql(year))]


def test_upsert_is_idempotent_and_keeps_other_rows(db):
    events = school.extract_holiday_class_days(CALENDAR_2026)
    db.executescript("""
        INSERT INTO school_events (local_date, event_type, title, description, academic_year, source)
        VALUES ('2025-07-21', 'holiday_class', '祝日授業日', '海の日', 2025, 'seikei_calendar'),
               ('2026-04-29', 'holiday_class', '祝日授業日', '手入力の補足', 2026, 'manual');
        INSERT INTO calendar_notes (local_date, label) VALUES ('2026-04-29', '活動準備日');
    """)

    first = school.plan(events, saved(db))
    assert len(first.inserts) == 3 and not first.updates
    db.executescript(school.upsert_sql(first.inserts))
    again = school.plan(events, saved(db))
    assert (again.inserts, again.updates, len(again.unchanged)) == ([], [], 3)

    db.executescript(school.upsert_sql(events))
    assert db.execute("SELECT COUNT(*) FROM school_events WHERE source = 'seikei_calendar'").fetchone()[0] == 4
    assert db.execute(
        "SELECT description FROM school_events WHERE source = 'manual'"
    ).fetchone()[0] == "手入力の補足"
    assert db.execute("SELECT COUNT(*) FROM calendar_notes").fetchone()[0] == 1


def test_changed_holiday_is_updated_and_missing_date_is_only_reported(db):
    db.executescript("""
        INSERT INTO school_events
            (local_date, event_type, title, description, academic_year, source, source_url)
        VALUES ('2026-04-29', 'holiday_class', '祝日授業日', '古い名前', 2026, 'seikei_calendar',
                'https://www.seikei.ac.jp/university/pdf/koyomi.pdf'),
               ('2026-11-03', 'holiday_class', '祝日授業日', '文化の日', 2026, 'seikei_calendar',
                'https://www.seikei.ac.jp/university/pdf/koyomi.pdf');
    """)
    changes = school.plan(school.extract_holiday_class_days(CALENDAR_2026), saved(db))
    assert [event.local_date for event in changes.updates] == ["2026-04-29"]
    assert [row["local_date"] for row in changes.removal_candidates] == ["2026-11-03"]

    db.executescript(school.upsert_sql(changes.inserts + changes.updates))
    rows = {row["local_date"]: row["description"] for row in saved(db)}
    assert rows == {
        "2026-04-29": "昭和の日", "2026-07-20": "海の日", "2026-10-12": "スポーツの日", "2026-11-03": "文化の日",
    }


def test_sql_escapes_quotes(db):
    event = school.SchoolEvent("2026-04-29", "祝日授業日", "it's 昭和の日", 2026)
    db.executescript(school.upsert_sql([event]))
    assert saved(db)[0]["description"] == "it's 昭和の日"
