from importlib import resources
import json


def read_catalog():
    data = resources.files("serpens_notes").joinpath("notes.json").read_text(encoding="utf-8")
    return json.loads(data)


class NotesPlugin:
    def setup(self, ctx):
        catalog = ctx.state["notes"] = read_catalog()
        ctx.on_close(catalog.clear)

        def read(*, collection, id):
            return catalog.get(collection, {}).get(id)

        ctx.bind("notes.read", read)


def create_plugin():
    return NotesPlugin()
