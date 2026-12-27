"""The guard on its own, with plain sets in place of patients."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from clinguard import config, ingest
from clinguard.guard import History

SMALL = config.MIN_COUNT - 1
EVERYONE = 1000


def group(size, start=0):
    return {f"PAT-{n}" for n in range(start, start + size)}


@pytest.fixture
def history(tmp_path):
    return History(tmp_path / "history.sqlite", "store-one")


def test_9_refused_and_10_allowed(history):
    assert history.release(group(SMALL), EVERYONE) is None
    assert history.release(group(config.MIN_COUNT), EVERYONE) == config.MIN_COUNT


@pytest.mark.parametrize("size", [0, 1, SMALL])
def test_every_small_size_is_refused_and_not_remembered(history, size):
    assert history.release(group(size), EVERYONE) is None
    assert history.size() == 0


@pytest.mark.parametrize("left_out, allowed", [
    (0, True), (1, False), (SMALL, False), (config.MIN_COUNT, True)])
def test_group_left_out_of_the_whole_dataset(history, left_out, allowed):
    assert (history.release(group(EVERYONE - left_out), EVERYONE) is not None) == allowed


@pytest.mark.parametrize("other, allowed", [
    (group(100), True),                                 # exact repeat
    (group(99), False), (group(101), False),            # one person fewer or more
    (group(100, start=1), False),                       # same size, one person swapped
    (group(100 + SMALL), False),
    (group(100 + config.MIN_COUNT), True),
    (group(100, start=500), True),
])
def test_difference_from_a_released_group(history, other, allowed):
    assert history.release(group(100), EVERYONE) == 100
    assert (history.release(other, EVERYONE) is not None) == allowed


def test_a_group_is_compared_with_every_released_one_not_just_the_last(history):
    history.release(group(100), EVERYONE)
    history.release(group(300), EVERYONE)
    assert history.release(group(101), EVERYONE) is None


def test_repeats_are_saved_once(history):
    for _ in range(3):
        history.release(group(100), EVERYONE)
    assert history.size() == 1


def test_history_survives_a_restart_and_is_separate_for_each_store(tmp_path, history):
    history.release(group(100), EVERYONE)
    assert History(history.path, "store-one").release(group(101), EVERYONE) is None
    assert History(history.path, "store-two").release(group(101), EVERYONE) == 101
    assert History(history.path, "store-one").release(group(101), EVERYONE) is None


def test_two_requests_at_once_cannot_both_get_through(history, monkeypatch):
    """Hold each request open after it has read the history, so the two must overlap."""
    history.release(group(100, start=500), EVERYONE)
    read = History._sets
    monkeypatch.setattr(History, "_sets", lambda self, con: (read(self, con), time.sleep(0.3))[0])
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda n: history.release(group(n), EVERYONE), (100, 101)))
    assert answers.count(None) == 1


def test_a_damaged_history_releases_nothing(tmp_path):
    path = tmp_path / "history.sqlite"
    path.write_bytes(b"not a database" * 100)
    with pytest.raises(ingest.DataError, match="history"):
        History(path, "s").release(group(100), EVERYONE)
