"""Write the protocol JSON Schema to shared/schemas. Run: uv run python -m app.schemas.export"""

import json
from pathlib import Path

from app.schemas.messages import Protocol

SCHEMA_PATH = Path(__file__).resolve().parents[4] / "shared" / "schemas" / "messages.schema.json"


def render_schema() -> str:
    schema = Protocol.model_json_schema(mode="serialization")
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main() -> None:
    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8", newline="\n")
    print(f"wrote {SCHEMA_PATH}")


if __name__ == "__main__":
    main()
