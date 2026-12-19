# /// script
# requires-python = ">=3.12"
# dependencies = ["pypdf>=6", "cryptography>=42"]
# ///
"""成蹊大学の学年暦 PDF から祝日授業日を抜き出し、D1 の school_events に登録する。

Worker の依存に PDF 用のライブラリを入れないよう、uv のスクリプトとして単独で動かす。
backend/ で次のように実行する（README の「学年暦の取り込み」を参照）。

    uv run --script scripts/import_school_calendar.py --target local --dry-run
    uv run --script scripts/import_school_calendar.py --target production

検証に失敗したとき、取得に失敗したときは DB を書き換えずに終了コード 1 で終わる。
PDF から消えた既存の日付は削除せず、削除候補として表示するだけにする。
"""

from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import dataclass
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.request

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = "seikei_calendar"
SOURCE_URL = "https://www.seikei.ac.jp/university/pdf/koyomi.pdf"
EVENT_TYPE = "holiday_class"
TITLE = "祝日授業日"
WEEKDAYS = "月火水木金土日"

YEAR_PATTERN = re.compile(r"([0-9]{4})年度\s*学年暦")
LABEL = "祝日授業日:"
# 「4/29(水)昭和の日」の形。祝日名は次の「、」か行末まで。
ENTRY_PATTERN = re.compile(r"^([0-9]{1,2})/([0-9]{1,2})\(([月火水木金土日])\)(.+)$")
DATE_TOKEN = re.compile(r"[0-9]{1,2}/[0-9]{1,2}\(")


class ExtractionError(Exception):
    """PDF の内容が想定と違い、登録してはいけない状態。"""


@dataclass(frozen=True)
class SchoolEvent:
    local_date: str
    title: str
    description: str
    academic_year: int


def normalize(text: str) -> str:
    # 全角の数字・括弧・コロンを半角にそろえ、連続する空白を1つにする。
    text = unicodedata.normalize("NFKC", text)
    return "\n".join(re.sub(r"[ \t\u3000]+", " ", line).strip() for line in text.splitlines())


def academic_year_of(text: str) -> int:
    years = {int(year) for year in YEAR_PATTERN.findall(text)}
    if len(years) != 1:
        raise ExtractionError(f"表題から年度を1つに決められません: {sorted(years) or 'なし'}")
    return years.pop()


def extract_holiday_class_days(raw_text: str) -> list[SchoolEvent]:
    """学年暦のテキストから祝日授業日を返す。件数や曜日が合わなければ ExtractionError。"""
    text = normalize(raw_text)
    year = academic_year_of(text)
    events: list[SchoolEvent] = []
    listed = 0
    for line in text.splitlines():
        # PDF の文字配置によって見出しとコロンの間にも空白が入る（例「祝日授業日 :」）。
        # 見出し・日付・祝日名に空白は含まれないので、行の空白をすべて除いてから探す。
        line = re.sub(r"\s+", "", line)
        start = line.find(LABEL)
        if start < 0:
            continue
        # 同じ行の後ろには「前期授業終了:7/23(木)」のような別の項目が「、」区切りで続く。
        parts = line[start + len(LABEL):].split("、")
        segment: list[str] = []
        for part in parts:
            if segment and ":" in part:
                break
            segment.append(part)
        listed += sum(len(DATE_TOKEN.findall(part)) for part in segment)
        for part in segment:
            # PDF の文字配置によって語の途中に空白が入る（例「スポ ーツの日」）。祝日名と日付に空白は含まれない。
            part = re.sub(r"\s+", "", part)
            match = ENTRY_PATTERN.match(part)
            if not match:
                raise ExtractionError(f"祝日授業日の書式を読めません: {part!r}")
            month, day, weekday, holiday = match.groups()
            try:
                date = dt.date(year if int(month) >= 4 else year + 1, int(month), int(day))
            except ValueError as error:
                raise ExtractionError(f"存在しない日付です: {part!r}") from error
            if WEEKDAYS[date.weekday()] != weekday:
                raise ExtractionError(f"{date} の曜日が PDF の記載（{weekday}）と一致しません")
            events.append(SchoolEvent(date.isoformat(), TITLE, holiday.strip(), year))
    if not events:
        raise ExtractionError("祝日授業日が1件も見つかりません")
    if listed != len(events):
        raise ExtractionError(f"PDF の記載 {listed} 件と抽出 {len(events)} 件が一致しません")
    if len({event.local_date for event in events}) != len(events):
        raise ExtractionError("同じ日付の祝日授業日が重複しています")
    return sorted(events, key=lambda event: event.local_date)


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader  # Worker やテストでは PDF ライブラリを読み込まない。

    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "circle-battle-team-a/school-calendar"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


@dataclass(frozen=True)
class Plan:
    inserts: list[SchoolEvent]
    updates: list[SchoolEvent]
    unchanged: list[SchoolEvent]
    removal_candidates: list[dict]


def plan(events: list[SchoolEvent], existing: list[dict]) -> Plan:
    """PDF の抽出結果と、同じ取り込み元・年度の登録済みの行を比べる。"""
    current = {row["local_date"]: row for row in existing}
    inserts, updates, unchanged = [], [], []
    for event in events:
        row = current.get(event.local_date)
        if row is None:
            inserts.append(event)
        elif (row["title"], row["description"], row["academic_year"], row["source_url"]) != (
            event.title, event.description, event.academic_year, SOURCE_URL,
        ):
            updates.append(event)
        else:
            unchanged.append(event)
    dates = {event.local_date for event in events}
    removal_candidates = [row for row in existing if row["local_date"] not in dates]
    return Plan(inserts, updates, unchanged, removal_candidates)


def sql_text(value: str | None) -> str:
    return "NULL" if value is None else "'" + value.replace("'", "''") + "'"


def upsert_sql(events: list[SchoolEvent]) -> str:
    statements = []
    for event in events:
        statements.append(
            "INSERT INTO school_events "
            "(local_date, event_type, title, description, academic_year, source, source_url) VALUES ("
            f"{sql_text(event.local_date)}, {sql_text(EVENT_TYPE)}, {sql_text(event.title)}, "
            f"{sql_text(event.description)}, {event.academic_year}, {sql_text(SOURCE)}, {sql_text(SOURCE_URL)}"
            ") ON CONFLICT (local_date, event_type, source) DO UPDATE SET "
            "title = excluded.title, description = excluded.description, "
            "academic_year = excluded.academic_year, source_url = excluded.source_url, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now');"
        )
    return "\n".join(statements) + "\n"


def select_sql(academic_year: int) -> str:
    return (
        "SELECT local_date, title, description, academic_year, source_url FROM school_events "
        f"WHERE source = {sql_text(SOURCE)} AND event_type = {sql_text(EVENT_TYPE)} "
        f"AND academic_year = {academic_year} ORDER BY local_date;"
    )


class D1:
    """wrangler の d1 execute で local または production の D1 を読み書きする。"""

    def __init__(self, target: str, persist_to: str | None):
        self.target, self.persist_to = target, persist_to

    def _run(self, *args: str) -> list[dict]:
        command = ["npx", "--yes", "wrangler", "d1", "execute", "DB", "--json", *args]
        if self.target == "production":
            command += ["--remote", "--env", "production"]
        else:
            command += ["--local"] + (["--persist-to", self.persist_to] if self.persist_to else [])
        result = subprocess.run(
            command, cwd=BACKEND, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180,
        )
        if result.returncode != 0:
            raise RuntimeError(f"wrangler d1 execute に失敗しました:\n{result.stderr or result.stdout}")
        return json.loads(result.stdout)

    def query(self, sql: str) -> list[dict]:
        return self._run("--command", sql)[0]["results"]

    def execute_file(self, sql: str) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".sql", encoding="utf-8") as file:
            file.write(sql)
            file.flush()
            self._run("--file", file.name)


def describe(event: SchoolEvent) -> str:
    return f"{event.local_date} {event.title}（{event.description}）"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", choices=["local", "production"], required=True, help="書き込む D1")
    parser.add_argument("--persist-to", help="local のとき Wrangler の状態ディレクトリ")
    parser.add_argument("--dry-run", action="store_true", help="差分を表示するだけで DB を書き換えない")
    parser.add_argument("--pdf", type=Path, help="ダウンロードせずに手元の PDF を読む")
    parser.add_argument("--url", default=SOURCE_URL, help="学年暦 PDF の URL")
    args = parser.parse_args(argv)

    try:
        data = args.pdf.read_bytes() if args.pdf else download(args.url)
        events = extract_holiday_class_days(pdf_text(data))
    except ExtractionError as error:
        print(f"エラー: 学年暦の検証に失敗したため登録しません。{error}", file=sys.stderr)
        return 1
    except Exception as error:  # 取得や PDF の読み込みの失敗
        print(f"エラー: 学年暦を読み込めませんでした。{error}", file=sys.stderr)
        return 1

    year = events[0].academic_year
    print(f"{year}年度の祝日授業日を {len(events)} 件抽出しました。")
    db = D1(args.target, args.persist_to)
    try:
        changes = plan(events, db.query(select_sql(year)))
    except Exception as error:
        print(f"エラー: D1 を読めませんでした。{error}", file=sys.stderr)
        return 1

    for label, items in (("追加", changes.inserts), ("更新", changes.updates), ("変更なし", changes.unchanged)):
        for event in items:
            print(f"  {label}: {describe(event)}")
    for row in changes.removal_candidates:
        print(f"  削除候補（自動では削除しません）: {row['local_date']} {row['title']}（{row['description']}）")

    pending = changes.inserts + changes.updates
    if args.dry_run or not pending:
        print("dry-run のため書き込みません。" if args.dry_run else "書き込む変更はありません。")
        return 0
    try:
        db.execute_file(upsert_sql(pending))
        saved = plan(events, db.query(select_sql(year)))
    except Exception as error:
        print(f"エラー: D1 への書き込みに失敗しました。{error}", file=sys.stderr)
        return 1
    if saved.inserts or saved.updates:
        print("エラー: 書き込み後の内容が抽出結果と一致しません。", file=sys.stderr)
        return 1
    print(f"{args.target} の D1 に {len(pending)} 件を書き込みました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
