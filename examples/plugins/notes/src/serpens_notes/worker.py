from .plugin import read_catalog


def read(*, collection, id):
    return read_catalog().get(collection, {}).get(id)
