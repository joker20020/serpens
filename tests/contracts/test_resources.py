import pytest

from serpens.resources import Resources


def test_resource_paging_and_cross_session_rejection():
    owner = Resources()
    foreign = Resources()
    released = []
    handle = owner.add(["a", "b", "c"], on_close=lambda: released.append("closed"))
    assert owner.page(handle, 0, 2) == {"items": ["a", "b"], "next": 2}
    assert owner.page(handle, 2, 2) == {"items": ["c"], "next": None}
    with pytest.raises(KeyError):
        foreign.page(handle, 0, 2)
    owner.release(handle)
    owner.close()
    assert released == ["closed"]
    with pytest.raises(KeyError):
        owner.page(handle, 0, 2)


def test_close_discards_owned_resources_and_rejects_new_ones():
    owner = Resources()
    released = []
    owner.add(["old"], on_close=lambda: released.append("old"))
    owner.close()
    owner.close()
    assert released == ["old"]
    with pytest.raises(RuntimeError, match="closed"):
        owner.add(["new"])
