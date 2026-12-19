"""Apply the repository's migrations to isolated local D1 databases."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


BACKEND = Path(__file__).resolve().parents[1]
MIGRATIONS = BACKEND / "migrations"
DATABASE = "DB"

SEED = """
INSERT INTO activities (id, kind, title, status)
VALUES ('ci-event', 'event', 'CI event', 'confirmed');
INSERT INTO activity_occurrences (id, activity_id, local_date)
VALUES ('ci-occurrence', 'ci-event', '2027-01-08');
INSERT INTO calendar_event_syncs (occurrence_id, status, google_event_id, attempt_count)
VALUES ('ci-occurrence', 'pending', 'abcd1234', 0);
"""
READ_SEED = """
SELECT a.id, a.title, o.local_date, s.status, s.google_event_id, s.next_attempt_at, s.last_error
FROM activities AS a
JOIN activity_occurrences AS o ON o.activity_id = a.id
JOIN calendar_event_syncs AS s ON s.occurrence_id = o.id
WHERE a.id = 'ci-event';
"""
EXPECTED_SEED = [{
    "id": "ci-event", "title": "CI event", "local_date": "2027-01-08",
    "status": "pending", "google_event_id": "abcd1234", "next_attempt_at": None, "last_error": None,
}]


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=BACKEND.parent)


def d1(*args: str, state: Path, config: Path = BACKEND / "wrangler.jsonc") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["npx", "--yes", "wrangler", "d1", *args, "--local", "--persist-to", str(state), "--config", str(config)],
        cwd=BACKEND,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
    )


def require_success(result: subprocess.CompletedProcess[str]) -> str:
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(result.args)} exited with {result.returncode}\n{result.stdout}{result.stderr}")
    return result.stdout


def apply_migrations(state: Path, config: Path = BACKEND / "wrangler.jsonc") -> None:
    print(require_success(d1("migrations", "apply", DATABASE, state=state, config=config)).strip(), flush=True)


def execute(state: Path, sql: str) -> list[dict]:
    result = d1("execute", DATABASE, "--json", "--command", sql, state=state)
    return json.loads(require_success(result))


def verify_seed(state: Path) -> None:
    rows = execute(state, READ_SEED)[0]["results"]
    if rows != EXPECTED_SEED:
        raise RuntimeError(f"D1 did not return the expected saved data: {rows!r}")


def verify_constraints(state: Path) -> None:
    invalid_inserts = (
        (
            "INSERT INTO activities (id, kind, title, status) VALUES ('ci-event', 'event', 'Duplicate', 'confirmed')",
            "UNIQUE constraint failed",
        ),
        (
            "INSERT INTO activities (id, kind, title, status) VALUES ('ci-invalid', 'event', 'Invalid', 'unknown')",
            "CHECK constraint failed",
        ),
        (
            "INSERT INTO activity_occurrences (id, activity_id, local_date) "
            "VALUES ('ci-orphan', 'missing', '2027-01-08')",
            "FOREIGN KEY constraint failed",
        ),
    )
    for sql, error in invalid_inserts:
        result = d1("execute", DATABASE, "--json", "--command", sql, state=state)
        if result.returncode == 0 or error not in result.stdout + result.stderr:
            raise RuntimeError(f"Expected {error} for {sql}\n{result.stdout}{result.stderr}")


def prepare_base_config(base_ref: str, base_directory: Path) -> Path | None:
    paths = git("ls-tree", "-r", "--name-only", base_ref, "--", "backend/migrations/").decode().splitlines()
    base_migrations = base_directory / "migrations"
    base_migrations.mkdir(parents=True)
    for path in paths:
        source = Path(path)
        if source.parent != Path("backend/migrations") or source.suffix != ".sql":
            continue
        original = git("show", f"{base_ref}:{path}")
        current = MIGRATIONS / source.name
        if not current.exists() or current.read_bytes() != original:
            raise RuntimeError(f"Applied migration {path} changed. Add a new migration for schema updates.")
        (base_migrations / source.name).write_bytes(original)

    if not any(base_migrations.iterdir()):
        return None

    config = base_directory / "wrangler.jsonc"
    config.write_bytes((BACKEND / "wrangler.jsonc").read_bytes())
    return config


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_ref", nargs="?", default="origin/main")
    args = parser.parse_args()
    base_ref = git("rev-parse", "--verify", "--end-of-options", f"{args.base_ref}^{{commit}}").decode().strip()

    with TemporaryDirectory(prefix="circle-battle-d1-") as directory:
        tmp = Path(directory)
        base_config = prepare_base_config(base_ref, tmp / "base")

        print("Applying migrations to an empty local D1 database", flush=True)
        fresh = tmp / "fresh"
        apply_migrations(fresh)
        execute(fresh, SEED)
        verify_seed(fresh)
        verify_constraints(fresh)

        if base_config is None:
            print("The base branch has no migrations. The first migration was checked on a fresh database.")
            return

        print("Checking migration of a local D1 database with existing data", flush=True)
        upgrade = tmp / "upgrade"
        apply_migrations(upgrade, base_config)
        execute(upgrade, SEED)
        apply_migrations(upgrade)
        verify_seed(upgrade)
        verify_constraints(upgrade)


if __name__ == "__main__":
    main()
