from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from .models import FrameConfig
from .compatibility import saved_frame


class Storage:
    def __init__(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "frames.db")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS frames (id TEXT PRIMARY KEY, name TEXT NOT NULL, config TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS connections (id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, api_key TEXT NOT NULL)"
        )
        self.db.commit()

    def list_frames(self) -> list[FrameConfig]:
        rows = self.db.execute("SELECT config FROM frames ORDER BY name")
        return [saved_frame(json.loads(row[0])) for row in rows]

    def get_frame(self, frame_id: str) -> FrameConfig | None:
        row = self.db.execute(
            "SELECT config FROM frames WHERE id=?", (frame_id,)
        ).fetchone()
        return saved_frame(json.loads(row[0])) if row else None

    def frame_names(self) -> list[tuple[str, str]]:
        return self.db.execute("SELECT id, name FROM frames ORDER BY name").fetchall()

    def save_frame(self, frame: FrameConfig) -> None:
        data = asdict(frame)
        self.db.execute(
            "INSERT OR REPLACE INTO frames(id,name,config) VALUES(?,?,?)",
            (frame.frame_id, frame.name, json.dumps(data)),
        )
        self.db.commit()

    def delete_frame(self, frame_id: str) -> None:
        self.db.execute("DELETE FROM frames WHERE id=?", (frame_id,))
        self.db.commit()

    def save_connection(
        self, connection_id: str, name: str, url: str, api_key: str
    ) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO connections(id,name,url,api_key) VALUES(?,?,?,?)",
            (connection_id, name, url.rstrip("/"), api_key),
        )
        self.db.commit()

    def delete_connection(self, connection_id: str) -> None:
        self.db.execute("DELETE FROM connections WHERE id=?", (connection_id,))
        self.db.commit()

    def get_connection(self, connection_id: str) -> tuple[str, str, str] | None:
        return self.db.execute(
            "SELECT id,url,api_key FROM connections WHERE id=?", (connection_id,)
        ).fetchone()

    def list_connections(self) -> list[dict[str, str]]:
        return [
            {"id": row[0], "name": row[1], "url": row[2]}
            for row in self.db.execute(
                "SELECT id,name,url FROM connections ORDER BY name"
            )
        ]
