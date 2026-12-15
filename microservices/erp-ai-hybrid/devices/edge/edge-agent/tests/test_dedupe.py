"""Unit tests for edge sequence tracking — QoS-1 duplicates, replay, and real loss."""
from dedupe import SeqTracker, Verdict


def test_first_message_from_a_device_is_new():
    t = SeqTracker()
    assert t.accept("shelf-a1", 1) is Verdict.NEW


def test_a_repeated_sequence_number_is_a_duplicate_not_a_second_reading():
    """QoS 1 is at-least-once, so this is the normal case, not an error case."""
    t = SeqTracker()
    t.accept("shelf-a1", 7)
    assert t.accept("shelf-a1", 7) is Verdict.DUPLICATE
    assert t.stats()["duplicates"] == 1
    assert t.stats()["accepted"] == 1


def test_sequences_are_tracked_per_device_not_globally():
    t = SeqTracker()
    t.accept("shelf-a1", 5)
    assert t.accept("shelf-a2", 5) is Verdict.NEW


def test_a_jump_in_sequence_records_the_skipped_messages_as_missing():
    t = SeqTracker()
    t.accept("shelf-a1", 1)
    t.accept("shelf-a1", 5)
    assert t.missing_count("shelf-a1") == 3  # 2, 3, 4


def test_replayed_buffer_messages_arrive_late_and_retire_the_gap():
    """This is store-and-forward working after a reconnect — not loss."""
    t = SeqTracker()
    t.accept("shelf-a1", 1)
    t.accept("shelf-a1", 4)
    assert t.missing_count() == 2
    assert t.accept("shelf-a1", 2) is Verdict.LATE
    assert t.accept("shelf-a1", 3) is Verdict.LATE
    assert t.missing_count() == 0
    assert t.gap_rate() == 0.0


def test_a_replayed_message_that_was_already_seen_is_still_a_duplicate():
    t = SeqTracker()
    t.accept("shelf-a1", 1)
    t.accept("shelf-a1", 2)
    assert t.accept("shelf-a1", 1) is Verdict.DUPLICATE


def test_gap_rate_reflects_genuinely_lost_messages():
    t = SeqTracker()
    t.accept("shelf-a1", 1)
    t.accept("shelf-a1", 3)  # 2 never arrives
    assert t.stats()["accepted"] == 2
    assert t.gap_rate() == 1 / 3


def test_gap_rate_of_a_silent_fleet_is_zero_not_undefined():
    assert SeqTracker().gap_rate() == 0.0


def test_the_window_bounds_memory_per_device():
    t = SeqTracker(window=4)
    for seq in range(1, 11):
        t.accept("shelf-a1", seq)
    # Older sequences have fallen out of the window, so a very old replay can no
    # longer be recognised as a duplicate. Honest behaviour: this is not exactly-once.
    assert t.accept("shelf-a1", 1) is Verdict.LATE
    assert t.accept("shelf-a1", 10) is Verdict.DUPLICATE
