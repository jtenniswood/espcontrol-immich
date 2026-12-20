from types import SimpleNamespace

from custom_components.immich_frames.core.history import SlideHistory


def test_history_is_bounded_and_previous_removes_current_slide():
    history = SlideHistory()
    for index in range(25):
        history.append(SimpleNamespace(photos=({"id": str(index)},), image=b"jpeg"))
    assert len(history) == 20
    assert history[0].photos[0]["id"] == "5"
    assert history.recent_ids == {str(i) for i in range(15, 25)}
    assert history.previous().photos[0]["id"] == "23"
    assert history.previous().photos[0]["id"] == "22"
    assert "24" not in history.recent_ids


def test_image_budget_evicts_oldest_jpegs_but_keeps_recent_ids(monkeypatch):
    monkeypatch.setattr(SlideHistory, "image_budget", 10)

    def slide(key, size):
        return SimpleNamespace(
            photos=({"id": key}, {"id": key + "-pair"}), image=bytes(size)
        )

    a, b, c, d = slide("a", 3), slide("b", 3), slide("c", 4), slide("d", 6)
    history = SlideHistory([a, b, c])
    assert history == [a, b, c]
    history.append(d)
    assert history == [c, d]
    assert history.recent_ids == {
        "a",
        "b",
        "c",
        "d",
        "a-pair",
        "b-pair",
        "c-pair",
        "d-pair",
    }
    assert history.previous() is c
    assert history.recent_ids == {"a", "b", "c", "a-pair", "b-pair", "c-pair"}
    assert history.previous() is c
    large = slide("large", 11)
    history.append(large)
    assert history == [large]
    history.append(a)
    assert history == [a]
