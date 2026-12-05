"""Server-only deployment configuration."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
from urllib.parse import urlsplit

PROJECT_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    project_dir: Path = PROJECT_DIR
    state_dir: Path = PROJECT_DIR / ".chives"
    campaign_root: Path = PROJECT_DIR
    admin_password: str = field(default="", repr=False)
    allowed_origins: tuple[str, ...] = ("http://localhost:3000", "http://localhost:5173")
    session_seconds: int = 8 * 60 * 60

    @classmethod
    def from_env(cls):
        from dotenv import load_dotenv
        load_dotenv(PROJECT_DIR / ".env")
        return cls(
            state_dir=Path(os.environ.get("CHIVES_STATE_DIR", PROJECT_DIR / ".chives")).resolve(),
            campaign_root=Path(os.environ.get("CHIVES_CAMPAIGN_ROOT", PROJECT_DIR)).resolve(),
            admin_password=os.environ.get("CHIVES_ADMIN_PASSWORD", ""),
            allowed_origins=tuple(origin.strip().rstrip("/") for origin in os.environ.get(
                "CHIVES_ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173"
            ).split(",") if origin.strip()),
        )

    def validate(self):
        if len(self.admin_password) < 16:
            raise RuntimeError("Set CHIVES_ADMIN_PASSWORD to a unique password of at least 16 characters.")
        for origin in self.allowed_origins:
            parsed = urlsplit(origin)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                raise RuntimeError("CHIVES_ALLOWED_ORIGINS must contain exact HTTP/HTTPS origins, without paths or wildcards.")

    def initialize(self):
        self.validate()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.campaign_root.mkdir(parents=True, exist_ok=True)
        # Containers seed their persistent campaign volume once. Existing data
        # always wins over a newly deployed image.
        if self.campaign_root.resolve() != self.project_dir.resolve():
            from campaigns import discover_campaigns
            for folder in discover_campaigns(self.project_dir):
                target = self.campaign_root / folder.name
                target.mkdir(exist_ok=True)
                for path in folder.iterdir():
                    if path.is_file() and (path.suffix == ".md" or path.name in {"filter_config.py", "leads.jsonl"}):
                        if not (target / path.name).exists():
                            shutil.copyfile(path, target / path.name)
        print('DEV: api says: "Server settings ready. Persistent campaign files are in place."')


def campaign_path(root, name):
    if not name or name in {".", ".."} or any(char in name for char in ("/", "\\", "\x00")):
        raise ValueError("Invalid campaign name.")
    root = Path(root).resolve()
    path = (root / name).resolve()
    if path.parent != root or not path.is_dir():
        raise FileNotFoundError("Campaign not found.")
    return path


def response_path(folder, filename):
    path = Path(filename)
    if path.is_absolute():
        raise ValueError("Response file must be relative to the campaign folder.")
    path = (Path(folder) / path).resolve()
    if not path.is_relative_to(Path(folder).resolve()) or not path.is_file():
        raise ValueError("Response file must exist inside the campaign folder.")
    if path.suffix.lower() not in {".json", ".txt"}:
        raise ValueError("Response file must be JSON or text.")
    return path
