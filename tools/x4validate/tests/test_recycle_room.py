"""A recycle never makes Windows push the user's older items out of the Recycle Bin.

When a drive's Bin would pass its maximum size, Windows permanently deletes the oldest items in it, without asking. So the
room is checked first: a batch that would pass the maximum stays where it is, and the user gets the numbers. Anything that
cannot be read also leaves the batch in place. No test reads or fills the real Bin.
"""
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
import housekeep_backups as hb  # noqa: E402
import recycle_room as room  # noqa: E402
import x4housekeep as hk  # noqa: E402
from x4validate import _inputs  # noqa: E402

_REAL_RECYCLE = hk.recycle      # captured at import, before the suite's fixture replaces it


@pytest.fixture(autouse=True)
def nothing_sent_yet(monkeypatch):
    monkeypatch.setattr(room, "_SENT", {})
    monkeypatch.setattr(room, "_MEASURED", {})


GIB = 1024 ** 3
C = ("{c-guid}", "C:\\")
D = ("{d-guid}", "D:\\")


def check(paths, *, volumes, caps, used, sizes, policy=None):
    return room.refusals(
        paths,
        volume_of=lambda p: volumes[p],
        policy_of=lambda root: policy,
        cap_of=lambda guid: caps[guid] if not isinstance(caps[guid], Exception) else (_ for _ in ()).throw(caps[guid]),
        used_of=lambda root: used[root] if not isinstance(used[root], Exception) else (_ for _ in ()).throw(used[root]),
        size_of=lambda p: sizes[p] if not isinstance(sizes[p], Exception) else (_ for _ in ()).throw(sizes[p]))


def test_a_batch_that_fits_under_the_cap_is_recycled():
    refused = check(["a", "b"], volumes={"a": C, "b": C}, caps={"{c-guid}": 100 * GIB},
                    used={"C:\\": 60 * GIB}, sizes={"a": 20 * GIB, "b": 10 * GIB})
    assert refused == {}


def test_a_batch_that_reaches_the_cap_exactly_still_fits():
    refused = check(["a"], volumes={"a": C}, caps={"{c-guid}": 100 * GIB}, used={"C:\\": 60 * GIB},
                    sizes={"a": 40 * GIB})
    assert refused == {}


def test_a_batch_that_would_pass_the_cap_stays_in_place_with_the_numbers():
    refused = check(["a", "b"], volumes={"a": C, "b": C}, caps={"{c-guid}": 100 * GIB},
                    used={"C:\\": 60 * GIB}, sizes={"a": 30 * GIB, "b": 11 * GIB})
    assert set(refused) == {"a", "b"}            # the whole batch on that drive, not the part that fits
    why = refused["a"]
    assert why.startswith("left in place")
    assert "oldest" in why and "60.0 GiB" in why and "100.0 GiB" in why and "41.0 GiB" in why


def test_only_the_drive_whose_bin_would_overflow_is_held():
    refused = check(["c1", "d1"], volumes={"c1": C, "d1": D}, caps={"{c-guid}": 100 * GIB, "{d-guid}": 50 * GIB},
                    used={"C:\\": 99 * GIB, "D:\\": 0}, sizes={"c1": 2 * GIB, "d1": 2 * GIB})
    assert set(refused) == {"c1"}


@pytest.mark.parametrize("broken", ["cap", "used", "size", "volume"])
def test_anything_unreadable_leaves_the_batch_in_place(broken):
    error = OSError("access denied")
    caps = {"{c-guid}": error if broken == "cap" else 100 * GIB}
    used = {"C:\\": error if broken == "used" else 0}
    sizes = {"a": error if broken == "size" else GIB}

    def volume_of(p):
        if broken == "volume":
            raise error
        return C

    refused = room.refusals(
        ["a"], volume_of=volume_of, policy_of=lambda root: None,
        cap_of=lambda g: (_ for _ in ()).throw(caps[g]) if isinstance(caps[g], Exception) else caps[g],
        used_of=lambda r: (_ for _ in ()).throw(used[r]) if isinstance(used[r], Exception) else used[r],
        size_of=lambda p: (_ for _ in ()).throw(sizes[p]) if isinstance(sizes[p], Exception) else sizes[p])
    assert set(refused) == {"a"}
    assert refused["a"].startswith("left in place") and "access denied" in refused["a"]


def test_the_cap_is_read_in_megabytes_from_the_volumes_bin_settings():
    reads = []

    def read(key, name):
        reads.append((key, name))
        return 97434

    assert room.bin_cap_bytes("{c0817606-0000}", read=read) == 97434 * 1024 * 1024
    assert reads[-1:] == [(r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume\{c0817606-0000}",
                      "MaxCapacity")]


@pytest.mark.parametrize("written", ["97434", -1, True])
def test_a_maximum_that_is_no_size_is_an_error_never_an_unlimited_bin(written):
    with pytest.raises(OSError, match="maximum size"):
        room.bin_cap_bytes("{x}", read=lambda key, name: written if name == "MaxCapacity" else None)


def test_a_drive_whose_bin_was_never_configured_gets_five_percent_of_the_drive(monkeypatch):
    """Updating a toolkit on such a drive has to work: there is no recorded maximum to read."""
    assert room.bin_cap_bytes("{x}", read=lambda key, name: None) is None
    monkeypatch.setattr(room, "default_cap_bytes", lambda root: 50 * GIB)
    here = dict(volumes={"a": D}, caps={"{d-guid}": None}, sizes={"a": GIB})
    assert check(["a"], used={"D:\\": 0}, **here) == {}
    assert "50.0 GiB maximum" in check(["a"], used={"D:\\": 50 * GIB}, **here)["a"]


def test_the_assumed_maximum_is_a_twentieth_of_the_drive():
    assert room.default_cap_bytes("D:\\", total_of=lambda root: 1000 * GIB) == 50 * GIB


def test_the_bin_in_use_is_the_users_own_bin_folder_on_that_drive(tmp_path):
    bin_dir = tmp_path / "$Recycle.Bin" / "S-1-5-21-test"
    (bin_dir / "$Rabc" / "sub").mkdir(parents=True)
    (bin_dir / "$Rabc" / "sub" / "f.bin").write_bytes(b"x" * 300)
    (bin_dir / "$Iabc").write_bytes(b"y" * 20)
    (tmp_path / "$Recycle.Bin" / "S-1-5-21-other").mkdir()
    (tmp_path / "$Recycle.Bin" / "S-1-5-21-other" / "big").write_bytes(b"z" * 5000)
    assert room.bin_used_bytes(str(tmp_path), sid="S-1-5-21-test") == 2 * room.CLUSTER     # each file in whole clusters


def test_a_drive_with_no_bin_folder_yet_has_an_empty_bin(tmp_path):
    assert room.bin_used_bytes(str(tmp_path), sid="S-1-5-21-test") == 0


def test_the_batch_size_counts_a_folder_tree_and_a_single_file(tmp_path):
    (tmp_path / "d" / "e").mkdir(parents=True)
    (tmp_path / "d" / "e" / "f").write_bytes(b"x" * 100)
    (tmp_path / "d" / "g").write_bytes(b"x" * 50)
    (tmp_path / "one").write_bytes(b"x" * 7)
    (tmp_path / "empty").write_bytes(b"")
    assert room.tree_bytes(str(tmp_path / "d")) == 2 * room.CLUSTER
    assert room.tree_bytes(str(tmp_path / "one")) == room.CLUSTER
    assert room.tree_bytes(str(tmp_path / "empty")) == 0


def _policy(values):
    return lambda hive, key, name: values.get((hive, name))


def test_storage_sense_emptying_the_bin_is_named_in_the_session_note():
    note = hb.storage_sense_note(read=_policy({("user", "01"): 1, ("user", "08"): 1, ("user", "256"): 30}))
    assert "Storage Sense" in note and "30 days" in note


@pytest.mark.parametrize("values", [
    {("user", "01"): 0, ("user", "08"): 1, ("user", "256"): 30},     # Storage Sense off
    {("user", "01"): 1, ("user", "08"): 0, ("user", "256"): 30},     # Bin cleanup off
    {("user", "01"): 1, ("user", "08"): 1, ("user", "256"): 0},      # "never"
    {},                                                                # never configured
])
def test_storage_sense_that_never_empties_the_bin_says_nothing(values):
    assert hb.storage_sense_note(read=_policy(values)) == ""


def test_storage_sense_on_without_a_recorded_bin_setting_still_says_it_may_empty_the_bin():
    note = hb.storage_sense_note(read=_policy({("user", "01"): 1}))
    assert "Storage Sense is on" in note and "Recycle Bin" in note


def test_a_storage_sense_policy_threshold_wins_over_the_users_setting():
    note = hb.storage_sense_note(read=_policy({("user", "01"): 0, ("policy", "AllowStorageSenseGlobal"): 1,
                                               ("policy", "ConfigStorageSenseRecycleBinCleanupThreshold"): 14}))
    assert "14 days" in note


@pytest.mark.skipif(os.name != "nt", reason="the user's SID is read from the Windows process token")
def test_the_users_sid_is_read_from_the_process_token():
    assert room._user_sid().startswith("S-1-5-")


def test_one_unreadable_item_holds_only_itself():
    refused = check(["gone", "ok"], volumes={"gone": C, "ok": C}, caps={"{c-guid}": 100 * GIB},
                    used={"C:\\": 0}, sizes={"gone": FileNotFoundError("no such file"), "ok": GIB})
    assert set(refused) == {"gone"}
    assert "could not read its size" in refused["gone"] and "no such file" in refused["gone"]


def test_a_batch_bigger_than_the_bins_maximum_says_so_instead_of_empty_the_bin():
    refused = check(["a"], volumes={"a": C}, caps={"{c-guid}": 97 * GIB}, used={"C:\\": 0},
                    sizes={"a": 120 * GIB})
    assert "more than the Recycle Bin" in refused["a"] and "Raise its maximum" in refused["a"]
    assert "Empty the Recycle Bin" not in refused["a"]


def test_an_administrators_smaller_bin_limit_wins():
    refused = check(["a"], volumes={"a": C}, caps={"{c-guid}": 100 * GIB}, used={"C:\\": 5 * GIB},
                    sizes={"a": 6 * GIB}, policy=10 * GIB)
    assert set(refused) == {"a"} and "10.0 GiB maximum" in refused["a"]


def test_the_policy_limit_is_a_percentage_of_the_drive():
    assert room.policy_cap_bytes("C:\\", percent_of=lambda: 5, total_of=lambda r: 2000 * GIB) == 100 * GIB
    assert room.policy_cap_bytes("C:\\", percent_of=lambda: None, total_of=lambda r: 1 / 0) is None
    with pytest.raises(OSError, match="percentage"):
        room.policy_cap_bytes("C:\\", percent_of=lambda: 250, total_of=lambda r: GIB)


def test_a_group_policy_limit_stands_in_for_an_unwritten_per_drive_maximum():
    refused = check(["a"], volumes={"a": C}, caps={"{c-guid}": None}, used={"C:\\": 0},
                    sizes={"a": GIB}, policy=10 * GIB)
    assert refused == {}
    refused = check(["a"], volumes={"a": C}, caps={"{c-guid}": None}, used={"C:\\": 0},
                    sizes={"a": 11 * GIB}, policy=10 * GIB)
    assert set(refused) == {"a"} and "10.0 GiB" in refused["a"]


def test_a_second_batch_counts_what_the_first_one_sent():
    here = dict(volumes={"a": C, "b": C}, caps={"{c-guid}": 100 * GIB}, used={"C:\\": 60 * GIB}, sizes={"a": 30 * GIB, "b": 20 * GIB})
    assert check(["a"], **here) == {}
    assert "holds 90.0 GiB" in check(["b"], **here)["b"]


def test_a_batch_left_in_place_is_not_counted_as_sent():
    here = dict(volumes={"a": C, "b": C}, caps={"{c-guid}": 100 * GIB}, used={"C:\\": 60 * GIB}, sizes={"a": 50 * GIB, "b": 20 * GIB})
    assert set(check(["a"], **here)) == {"a"}
    assert check(["b"], **here) == {}


def test_the_bin_is_measured_once_however_many_batches_are_sent(tmp_path, monkeypatch):
    (tmp_path / "$Recycle.Bin" / "S-1-5-21-once").mkdir(parents=True)
    walks = []
    monkeypatch.setattr(room, "tree_bytes", lambda p, **kw: walks.append(p) or 0)
    for _ in range(3):
        room.bin_used_bytes(str(tmp_path), sid="S-1-5-21-once")
    assert len(walks) == 1


def test_a_bin_that_cannot_be_measured_is_tried_once_and_the_message_says_what_helps(tmp_path, monkeypatch):
    (tmp_path / "$Recycle.Bin" / "S-1-5-21-denied").mkdir(parents=True)
    walks = []

    def denied(p, **kw):
        walks.append(p)
        raise PermissionError("access denied")
    monkeypatch.setattr(room, "tree_bytes", denied)
    for _ in range(3):
        why = room.refusals(["a"], volume_of=lambda p: C, cap_of=lambda g: GIB, policy_of=lambda r: None, size_of=lambda p: 1,
                            used_of=lambda r: room.bin_used_bytes(str(tmp_path), sid="S-1-5-21-denied"))["a"]
    assert len(walks) == 1 and "access denied" in why and "Emptying the Recycle Bin" in why


def test_an_item_that_leaves_the_bin_while_it_is_measured_counts_as_nothing(tmp_path, monkeypatch):
    (tmp_path / "gone").mkdir()
    (tmp_path / "f").write_bytes(b"x")
    real = os.scandir

    def scandir(p):
        if str(p).endswith("gone"):
            raise FileNotFoundError(p)
        return real(p)
    monkeypatch.setattr(room.os, "scandir", scandir)
    assert room.tree_bytes(str(tmp_path), vanished_ok=True) == room.CLUSTER
    with pytest.raises(FileNotFoundError):
        room.tree_bytes(str(tmp_path))


def test_one_drive_spelled_two_ways_is_one_bin():
    refused = check(["a", "b"], volumes={"a": C, "b": ("{c-guid}", "c:\\")}, caps={"{c-guid}": 100 * GIB},
                    used={"C:\\": 50 * GIB, "c:\\": 50 * GIB}, sizes={"a": 30 * GIB, "b": 30 * GIB})
    assert set(refused) == {"a", "b"}


def test_asking_without_sending_reserves_nothing():
    ask = dict(volume_of=lambda p: C, cap_of=lambda g: 10 * GIB, policy_of=lambda r: None, used_of=lambda r: 0, size_of=lambda p: 6 * GIB)
    assert room.refusals(["a"], sending=False, **ask) == {}
    assert room.refusals(["a"], **ask) == {}
    assert set(room.refusals(["b"], **ask)) == {"b"}


@pytest.mark.parametrize("switch", ["NukeOnDelete", "NoRecycleFiles"])
def test_a_bin_that_is_turned_off_takes_nothing_and_is_not_to_be_emptied(switch):
    why = room.refusals(["a"], volume_of=lambda p: C, policy_of=lambda r: None, used_of=lambda r: 0, size_of=lambda p: 1,
                        cap_of=lambda g: room.bin_cap_bytes(g, read=lambda key, name: 1 if name == switch else 97434))["a"]
    assert "off" in why and "permanently" in why and "Empty" not in why


def test_on_windows_the_bin_is_measured_by_its_verbatim_path(tmp_path, monkeypatch):
    """A path that fitted where the file was can pass 260 characters inside the Bin."""
    (tmp_path / "$Recycle.Bin" / "S-1-5-21-long").mkdir(parents=True)
    asked = []
    monkeypatch.setattr(room, "tree_bytes", lambda p, **kw: asked.append(p) or 0)
    room.bin_used_bytes(str(tmp_path), sid="S-1-5-21-long")
    assert asked[0].startswith("\\\\?\\") == (os.name == "nt")


def test_the_session_note_names_storage_sense_only_beside_a_bin_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(hk.certainty, "storage_sense_note", lambda: "Storage Sense empties it after 30 days")
    note = tmp_path / "note.txt"
    for warning, said in ("", False), ("Recycle Bin is 49.7 GiB", True):
        monkeypatch.setattr(hk.certainty, "recycle_bin_note", lambda cfg, warning=warning: warning)
        hk.add_bin_note({}, note)
        assert (note.is_file() and "Storage Sense" in note.read_text(encoding="utf-8")) == said


def test_the_cleanup_version_covers_the_room_check(monkeypatch):
    read = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: read.append(self.name) or real(self))
    hk.cleanup_code_sha256()
    assert "recycle_room.py" in read


@pytest.mark.skipif(os.name != "nt", reason="Windows recycler")
def test_housekeep_hands_windows_only_what_fits(monkeypatch):
    from modding_harness import windows_recycle
    handed = []
    monkeypatch.setattr(hk, "bin_refusal", lambda p: "")
    monkeypatch.setattr(hk.recycle_room, "refusals", lambda paths: {p: "left in place: the Recycle Bin is full" for p in paths if p == "held"})
    monkeypatch.setattr(windows_recycle, "recycle", lambda paths, **kw: handed.extend(paths) or dict.fromkeys(paths))
    assert _REAL_RECYCLE(["held", "fine"]) == {"held": "left in place: the Recycle Bin is full", "fine": None}
    assert handed == ["fine"]


@pytest.mark.parametrize("machine, user, off", [(None, None, False), (1, None, True), (None, 1, True), (0, 1, False)])
def test_a_policy_of_this_pc_or_this_user_that_turns_the_bin_off_is_seen(monkeypatch, machine, user, off):
    """The machine's policy wins over the user's, as Windows reads it."""
    monkeypatch.setattr(room, "_setting", lambda hive, key, name: {"HKLM": machine, "HKCU": user}[hive]
                        if (key, name) == (room.BIN_POLICY, "NoRecycleFiles") else None)
    if off:
        with pytest.raises(room.BinTurnedOff):
            room.bin_cap_bytes("{guid}")
    else:
        assert room.bin_cap_bytes("{guid}") is None


def test_the_bin_is_measured_as_a_folder_in_use(tmp_path, monkeypatch):
    seen = []
    (tmp_path / "$Recycle.Bin" / "S-1").mkdir(parents=True)
    monkeypatch.setattr(room, "tree_bytes", lambda path, *, vanished_ok=False: seen.append(vanished_ok) or 0)
    room.bin_used_bytes(str(tmp_path), sid="S-1")
    assert seen == [True]


def test_snapshots_and_screenshots_ask_the_same_check(monkeypatch):
    monkeypatch.setattr(room, "refusals", lambda paths: {p: "asked" for p in paths})
    assert _inputs._bin_room(["x"]) == {"x": "asked"}


@pytest.mark.skipif(os.name != "nt", reason="Windows recycler")
def test_a_replaced_snapshot_or_screenshot_folder_that_does_not_fit_stays(tmp_path, monkeypatch):
    import ctypes

    class Shell:
        def SHFileOperationW(self, _op):
            raise AssertionError("handed to Windows")
    monkeypatch.setattr(ctypes.windll, "shell32", Shell(), raising=False)      # a regression must not recycle this folder
    kept = tmp_path / "kept"
    kept.mkdir()
    monkeypatch.setattr(_inputs, "_bin_room", lambda paths: {p: "left in place: the Recycle Bin is full" for p in paths})
    assert _inputs._recycle(kept) == "left in place: the Recycle Bin is full"
    assert kept.is_dir()
