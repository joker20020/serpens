import json
from pathlib import Path

from serpens import App


def create_app() -> App:
    app = App()
    app.state["notes"] = json.loads(Path(__file__).with_name("notes.json").read_text(encoding="utf-8"))

    @app.command("notes.read", permission="notes:read", scope="collection",
                 params={"collection": str, "id": str})
    def read_note(collection: str, id: str) -> dict | None:
        return app.state["notes"].get(collection, {}).get(id)

    app.event("notes.changed", permission="notes:observe", scope="collection")
    return app
