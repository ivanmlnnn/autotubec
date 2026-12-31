import json
from pathlib import Path

from app.offline_story import load_bank, next_story


def test_hidden_gem_bank_has_editorial_sources():
    items = load_bank()
    assert len(items) >= 5
    for item in items:
        assert item["sources"]
        assert all(url.startswith("https://") for url in item["sources"])
        assert len(item["facts"]) >= 3


def test_offline_story_is_shorts_length_and_has_sources():
    story = next_story([], seed=3)
    assert 80 <= story["word_count"] <= 110
    assert story["title"]
    assert story["hook"] in story["script"]
    assert "Sumber:" in story["description"]
    assert story["sources"]


def test_offline_story_avoids_recent_title():
    first = next_story([], seed=0)
    second = next_story([first["title"]], seed=0)
    assert second["title"] != first["title"]
