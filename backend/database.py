from pathlib import Path 
import psycopg
import os 
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]

env_path = ROOT / ".env"

config = {}

if env_path.is_file():
    config = dict(
        line.split("=", 1)
        for line in env_path.read_text(
            encoding="utf-8-sig"
        ).splitlines()
        if "=" in line
        and not line.lstrip().startswith("#")
    )

config.update(os.environ)

def connect_db():
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=5432,
        dbname="fraudshield",
        user="fraudshield",
        password=config["POSTGRES_PASSWORD"].strip().strip('"'),
        row_factory=dict_row,
        connect_timeout=5
    )

def get_db():
    with connect_db() as conn:
        yield conn

if __name__ == "__main__":
    with connect_db() as conn:
        result = conn.execute(
            "SELECT COUNT(*) AS total FROM transactions"
        ).fetchone()

        print("Database connected successfully!")
        print(result)