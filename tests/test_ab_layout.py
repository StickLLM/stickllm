"""Phase A: A/B layout plan, grubenv format and slot selection (boot trial, fallback, commit)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))

import stickllm_layout as L  # noqa: E402

GIB = 1 << 30


def test_plan_matches_the_agreed_layout():
    p = L.plan()
    assert [x["name"] for x in p] == ["boot", "os-a", "os-b", "settings", "data"]
    assert [x["size_mib"] for x in p] == [512, 6144, 6144, 256, 14336]  # Data 14 GiB (v0.8.29)
    assert L.OS_MIB == 6 * 1024
    assert L.DATA_FLASH_MIB == 14 * 1024
    assert p[0]["start_mib"] == 1
    for a, b in zip(p, p[1:]):
        assert a["end_mib"] == b["start_mib"], "no gaps or overlaps"
    # ~26.75 GiB (14 GiB Data) including FIRST_START + TAIL
    assert L.image_bytes() == (p[-1]["end_mib"] + L.TAIL_MIB) * L.MIB
    assert abs(L.image_bytes() / GIB - 26.75) < 0.02


def test_expanded_data_for_common_stick_sizes():
    data_start_gib = L.data_start_bytes() / GIB
    assert round(data_start_gib, 2) == 12.75
    lab = 61_865_984_000
    assert 44.5 < L.expanded_data_bytes(lab) / GIB < 45.0
    for dev_gb, want in ((64, 46.9), (128, 106.5), (256, 225.7), (512, 464.1)):
        # the review figures are quoted on the nominal decimal size
        got = L.expanded_data_bytes(int(dev_gb * 1e9)) / GIB
        assert abs(got - want) < 1.5, (dev_gb, got)


def test_sfdisk_script_is_aligned_gpt():
    s = L.sfdisk_script()
    assert s.startswith("label: gpt")
    assert s.count("start=") == 5
    assert "start=2048," in s
    assert L.ESP_GUID in s and "STICKLLM-DATA" in s and "STICKLLM-OSB" in s


def _table(overrides=None, data_size_mib=None):
    parts = []
    for p in L.plan():
        size = p["size_mib"] * L.MIB // L.SECTOR
        if p["name"] == "data" and data_size_mib:
            size = data_size_mib * L.MIB // L.SECTOR
        parts.append(
            {
                "node": f"/dev/sdx{p['number']}",
                "start": p["start_mib"] * L.MIB // L.SECTOR,
                "size": size,
                "type": p["guid"],
            }
        )
    return {"partitiontable": {"label": "gpt", "partitions": parts}}


def test_validate_table_accepts_the_plan_and_flags_drift():
    assert L.validate_table(_table()) == []
    bad = _table()
    bad["partitiontable"]["partitions"][2]["size"] -= 2048
    assert any("partition 3" in x for x in L.validate_table(bad))
    short = _table()
    short["partitiontable"]["partitions"].pop()
    assert L.validate_table(short)


def test_validate_table_grown_data():
    dev = 61_865_984_000
    grown_mib = L.expanded_data_bytes(dev) // L.MIB
    assert L.validate_table(_table(data_size_mib=grown_mib), dev, grown=True) == []
    assert L.validate_table(_table(), dev, grown=True)


def test_grubenv_round_trip_and_size():
    env = {"slot": "a", "trial_slot": "b", "tries_left": "3", "failed_slot": ""}
    raw = L.render_grubenv(env)
    assert len(raw) == 1024 and raw.startswith(b"# GRUB Environment Block\n")
    assert raw.endswith(b"#")
    assert L.parse_grubenv(raw) == env
    with pytest.raises(ValueError):
        L.parse_grubenv(b"garbage")
    with pytest.raises(ValueError):
        L.render_grubenv({"k": "x" * 2000})


def test_normal_boot_uses_committed_slot():
    slot, env = L.boot_choice(L.initial_env())
    assert slot == "a" and env["trial_slot"] == ""


def test_trial_boot_burns_a_try_and_commit_makes_it_permanent():
    env = L.begin_trial(L.initial_env(), "b")
    assert env["slot"] == "a" and env["trial_slot"] == "b" and env["tries_left"] == "3"
    slot, env = L.boot_choice(env)
    assert slot == "b" and env["tries_left"] == "2"
    env = L.commit(env, "b")
    assert env["slot"] == "b" and env["trial_slot"] == "" and env["tries_left"] == "0"
    assert L.boot_choice(env)[0] == "b"


def test_boot_loop_falls_back_after_three_tries_and_never_touches_old_slot():
    env = L.begin_trial(L.initial_env(), "b")
    seen = []
    for _ in range(5):
        slot, env = L.boot_choice(env)
        seen.append(slot)
    assert seen == ["b", "b", "b", "a", "a"]
    assert env["slot"] == "a" and env["trial_slot"] == "" and env["failed_slot"] == "b"


def test_cannot_trial_the_committed_slot_or_commit_the_wrong_one():
    with pytest.raises(ValueError):
        L.begin_trial(L.initial_env(), "a")
    env = L.begin_trial(L.initial_env(), "b")
    with pytest.raises(ValueError):
        L.commit(env, "a")


def test_cmdline_helpers():
    cl = "boot=live components stickllm.layout=ab stickllm.slot=b quiet"
    assert L.booted_slot(cl) == "b" and L.layout_mode(cl) == "ab"
    assert L.layout_mode("boot=live components") == "iso"
    assert L.booted_slot("boot=live") == ""


def test_grub_cfg_follows_the_same_state_machine():
    cfg = (ROOT / "boot" / "grub-ab.cfg").read_text(encoding="utf-8")
    for needle in ("load_env", "save_env", "tries_left", "trial_slot", "failed_slot", "stickllm.slot=", "stickllm.layout=ab", "live-media="):
        assert needle in cfg, needle
    assert "STICKLLM-OSA" in cfg and "STICKLLM-OSB" in cfg
    for a, b in (("3", "2"), ("2", "1"), ("1", "0")):
        assert f'"$tries_left" = "{a}"' in cfg and f"set tries_left={b}" in cfg
