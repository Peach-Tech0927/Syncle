"""Workers SDK のラッパーと生の D1 バインディングに共通の呼び出し。"""

import sys


async def run_batch(db, statements: list):
    """文を1つのトランザクションで順に実行する。いずれかが失敗すると全体を取り消す。"""
    if sys.platform == "emscripten":
        from pyodide.ffi import JsProxy, to_js

        # Workers SDK のラッパーはリストを変換する。生の D1 バインディングだけ明示変換する。
        if isinstance(db, JsProxy):
            statements = to_js(statements)
    return await db.batch(statements)
