import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from backend.schemas.commerce import Cart, Order
from backend.schemas.nutrition import NutritionReport
from backend.schemas.user import Profile
from backend.validation.order_validator import fingerprint


class Memory:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS profiles (user TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS history (
                    user TEXT, event TEXT, kind TEXT, day TEXT, payload TEXT NOT NULL,
                    PRIMARY KEY(user, event, kind)
                );
                CREATE TABLE IF NOT EXISTS simulated_orders (
                    user TEXT, idempotency_key TEXT, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(user, idempotency_key)
                );
            """)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save_profile(self, user: str, profile: Profile) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO profiles VALUES (?, ?) ON CONFLICT(user) DO UPDATE SET payload = excluded.payload",
                       (user, profile.model_dump_json()))

    def profile(self, user: str) -> Profile | None:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM profiles WHERE user = ?", (user,)).fetchone()
        return Profile.model_validate_json(row[0]) if row else None

    def log(self, user: str, event: str, day: str, report: NutritionReport) -> None:
        self._record(user, event, "nutrition", day, report.model_dump_json())

    def remember_meal(self, user: str, event: str, day: str, name: str) -> None:
        self._record(user, event, "meal", day, name)

    def _record(self, user: str, event: str, kind: str, day: str, payload: str) -> None:
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO history VALUES (?, ?, ?, ?, ?)",
                       (user, event, kind, day, payload))

    def nutrition_history(self, user: str, day: str) -> list[NutritionReport]:
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM history WHERE user = ? AND kind = 'nutrition' AND day = ? "
                              "ORDER BY rowid DESC", (user, day)).fetchall()
        return [NutritionReport.model_validate_json(row[0]) for row in rows]

    def meal_history(self, user: str) -> list[str]:
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM history WHERE user = ? AND kind = 'meal' "
                              "ORDER BY rowid DESC LIMIT 30", (user,)).fetchall()
        return [row[0] for row in rows]

    def prior_order(self, user: str, key: str) -> Order | None:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM simulated_orders WHERE user = ? AND idempotency_key = ?",
                             (user, key)).fetchone()
        return Order.model_validate_json(row[0]) if row else None

    def confirm_simulated_order(self, user: str, key: str, cart: Cart) -> Order:
        # The mock provider confirmation and idempotency record are the same transaction.
        digest = fingerprint(cart)
        proposed = Order(id=str(uuid4()), status="confirmed", cart=cart)
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO simulated_orders VALUES (?, ?, ?, ?)",
                       (user, key, digest, proposed.model_dump_json()))
            saved_digest, payload = db.execute(
                "SELECT fingerprint, payload FROM simulated_orders WHERE user = ? AND idempotency_key = ?",
                (user, key),
            ).fetchone()
            if saved_digest != digest:
                raise ValueError("Idempotency key already belongs to another cart")
        return Order.model_validate_json(payload)
