"""Check the deployed SPA or the Worker's D1 health response without credentials."""

import argparse
from pathlib import Path
import re
import time

import httpx


INDEX = Path(__file__).resolve().parents[2] / "frontend/build/client/index.html"


def check_response(path: str, response: httpx.Response) -> None:
    if response.status_code != 200:
        raise ValueError(f"HTTP {response.status_code}")

    content_type = response.headers.get("content-type", "").partition(";")[0]
    if path == "/health/db":
        if content_type != "application/json" or response.json() != {"status": "ok"}:
            raise ValueError("expected a healthy D1 response")
        return

    # 古い SPA やログイン画面が 200 を返しても成功にしない。
    scripts = re.findall(r'"/assets/[^"]+\.js"', INDEX.read_text(encoding="utf-8"))
    if content_type != "text/html" or not scripts or not all(src in response.text for src in scripts):
        raise ValueError("expected HTML referencing the tested frontend assets")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("path", choices=("/check", "/health/db"))
    args = parser.parse_args()
    headers = {"Accept": "text/html", "Sec-Fetch-Mode": "navigate"} if args.path == "/check" else {}
    for attempt in range(1, 6):
        try:
            response = httpx.get(args.origin + args.path, headers=headers, timeout=10, follow_redirects=False)
            check_response(args.path, response)
        except (httpx.RequestError, ValueError) as error:
            print(f"{args.path} attempt {attempt}/5 failed: {error}", flush=True)
            if attempt == 5:
                raise SystemExit(1)
            time.sleep(5)
        else:
            print(f"{args.path} OK")
            return


if __name__ == "__main__":
    main()
