"""
test_protocol.py - headless unit tests for the shared serial-line parser
(protocol.py). No hardware, no Tk. Line examples follow firmware/PROTOCOL.md.

Run from host/:
    python -m unittest test_protocol
"""

from __future__ import annotations

import unittest

import dataclasses

from tmaze.core import protocol
from tmaze.core.protocol import (animal_id, classify, cue_info, cue_seed_from,
                      leading_ms, lick_edge,
                      mode_name, parse, reward_info, sanitize_animal_id,
                      sensor_edge, sol_pulse, ttl_edge, tx_dropped, version_info)


class TestParse(unittest.TestCase):
    def test_basic_line(self):
        p = parse("123,TRIAL,4,LEFT")
        self.assertIsNotNone(p)
        self.assertEqual(p.ms, 123)
        self.assertEqual(p.type, "TRIAL")
        self.assertEqual(p.fields, ("4", "LEFT"))

    def test_no_payload(self):
        p = parse("0,SEQ_END")
        self.assertEqual((p.ms, p.type, p.fields), (0, "SEQ_END", ()))

    def test_malformed(self):
        for bad in ("", "hello", "TRIAL,1", "x,TRIAL,1", "12", "12,",
                    "-5,MODE,FREEROAM"):
            self.assertIsNone(parse(bad), bad)

    def test_never_raises(self):
        for helper in (parse, leading_ms, lick_edge, sensor_edge, sol_pulse,
                       mode_name, animal_id, reward_info, cue_info,
                       ttl_edge, version_info, tx_dropped):
            for bad in ("", ",,,,", "garbage", "1,2,3", "\x00,\x00"):
                helper(bad)  # must not raise


class TestLeadingMs(unittest.TestCase):
    """The broker reads this off every line to timestamp a lockout (ADR-0064)."""

    def test_reads_the_prefix(self):
        self.assertEqual(leading_ms("123,TRIAL,4,LEFT"), 123)
        self.assertEqual(leading_ms("1030418,STATUS,0,0,0"), 1030418)
        self.assertEqual(leading_ms("0,SEQ_END"), 0)

    def test_full_unsigned_long_range(self):
        # The firmware clock is a 32-bit unsigned long, so it reaches 4.29e9
        # (~49 days) before wrapping - well past anything int32 would hold.
        self.assertEqual(leading_ms("4294967295,S,1,1"), 4294967295)

    def test_rejects_lines_without_a_numeric_prefix(self):
        for bad in ("", "hello,S,1,1", "-5,MODE,FREEROAM", "1.5,S,1,1",
                    " 12,S,1,1", ",S,1,1"):
            self.assertIsNone(leading_ms(bad), bad)

    def test_rejects_a_bare_number(self):
        # No comma is not a firmware line, however numeric it looks.
        self.assertIsNone(leading_ms("12"))

    def test_rejects_unicode_digits_int_would_not_take(self):
        # isdigit() alone says yes to these; int() then raises. Line noise on a
        # half-open port must not take the broker down.
        self.assertIsNone(leading_ms("\u00b2,S,1,1"))  # superscript two


class TestEdges(unittest.TestCase):
    def test_lick_rising_and_falling(self):
        self.assertEqual(lick_edge("100,L,2,1"), (2, True))
        self.assertEqual(lick_edge("100,L,0,0"), (0, False))

    def test_sensor_edge(self):
        self.assertEqual(sensor_edge("55,S,3,1"), (3, True))

    def test_wrong_type_or_shape(self):
        self.assertIsNone(lick_edge("55,S,3,1"))          # sensor, not lick
        self.assertIsNone(sensor_edge("100,L,2,1"))       # lick, not sensor
        self.assertIsNone(lick_edge("100,L,2"))           # missing state
        self.assertIsNone(lick_edge("100,L,2,1,extra"))   # too many fields
        self.assertIsNone(lick_edge("100,L,x,1"))         # bad index
        self.assertIsNone(lick_edge("100,L,2,2"))         # state not 0/1


class TestSol(unittest.TestCase):
    def test_v2_ack(self):
        self.assertEqual(sol_pulse("10,SOL,1,3"), (1, 3))

    def test_v4_trailing_duration_ignored(self):
        self.assertEqual(sol_pulse("10,SOL,2,4,500"), (2, 4))

    def test_malformed(self):
        self.assertIsNone(sol_pulse("10,SOL,2"))
        self.assertIsNone(sol_pulse("10,SOL,a,b"))
        self.assertIsNone(sol_pulse("10,REWARD,CENTER"))


class TestHandshake(unittest.TestCase):
    def test_mode(self):
        self.assertEqual(mode_name("0,MODE,FREEROAM"), "FREEROAM")
        self.assertEqual(mode_name("0,MODE, FULLTASK "), "FULLTASK")
        self.assertIsNone(mode_name("0,MODE"))
        self.assertIsNone(mode_name("0,MODE,"))
        self.assertIsNone(mode_name("0,ANIMAL,RAT001"))

    def test_animal(self):
        self.assertEqual(animal_id("0,ANIMAL,RAT001"), "RAT001")
        self.assertEqual(animal_id("0,ANIMAL, rat602 "), "rat602")
        self.assertIsNone(animal_id("0,ANIMAL,"))
        self.assertIsNone(animal_id("0,MODE,FREEROAM"))

    def test_proto_version(self):
        self.assertEqual(protocol.proto_version("0,PROTO,8"), 8)
        self.assertEqual(protocol.proto_version("0,PROTO, 7 "), 7)
        self.assertIsNone(protocol.proto_version("0,PROTO,"))
        self.assertIsNone(protocol.proto_version("0,PROTO,x"))
        self.assertIsNone(protocol.proto_version("0,ANIMAL,RAT001"))

    def test_is_boot_handshake(self):
        # A PROTO line is the boot marker (ADR-0184); nothing else is, and a
        # malformed line never raises.
        self.assertTrue(protocol.is_boot_handshake("0,PROTO,8"))
        self.assertTrue(protocol.is_boot_handshake("0,PROTO, 12 "))
        self.assertFalse(protocol.is_boot_handshake("0,MODE,PHASE3"))
        self.assertFalse(protocol.is_boot_handshake("183456,S,0,1"))
        self.assertFalse(protocol.is_boot_handshake("garbage"))
        self.assertFalse(protocol.is_boot_handshake(""))


class TestSanitizeAnimalId(unittest.TestCase):
    def test_keeps_slug_chars(self):
        self.assertEqual(sanitize_animal_id("RAT001"), "RAT001")
        self.assertEqual(sanitize_animal_id("rat-602_a"), "rat-602_a")

    def test_strips_and_drops_disallowed(self):
        self.assertEqual(sanitize_animal_id("  rat 602!  "), "rat602")
        self.assertEqual(sanitize_animal_id("a/b\\c:d"), "abcd")

    def test_empty_falls_back_to_unknown(self):
        self.assertEqual(sanitize_animal_id(""), "unknown")
        self.assertEqual(sanitize_animal_id("   "), "unknown")
        self.assertEqual(sanitize_animal_id("!@#"), "unknown")


class TestReward(unittest.TestCase):
    def test_automatic_v4(self):
        self.assertEqual(reward_info("500,REWARD,CENTER,150"), (False, 150))

    def test_manual_v4(self):
        self.assertEqual(reward_info("500,REWARD,2,MANUAL,80"), (True, 80))

    def test_pre_v4_missing_duration(self):
        # Old firmware / logs have no trailing <dur_ms>; caller supplies the
        # fallback pulse width. see docs/decisions/0019
        self.assertEqual(reward_info("500,REWARD,CENTER"), (False, None))
        self.assertEqual(reward_info("500,REWARD,2,MANUAL"), (True, None))

    def test_not_a_reward(self):
        self.assertIsNone(reward_info("500,SOL,2,1,150"))
        self.assertIsNone(reward_info("500,REWARD"))

    def test_reward_port(self):
        # The raw port field, so the tally can pick the right volume curve
        # (docs/decisions/0238).
        port = protocol.reward_port_from
        self.assertEqual(port(parse("500,REWARD,CENTER,150")), "CENTER")
        self.assertEqual(port(parse("500,REWARD,0,MANUAL,80")), "0")
        self.assertIsNone(port(parse("500,REWARD")))
        self.assertIsNone(port(parse("500,SOL,2,1,150")))
        self.assertIsNone(port(None))


class TestCue(unittest.TestCase):
    def test_on_choice_and_return(self):
        self.assertEqual(cue_info("120,CUE,ON,CHOICE,8000"), ("ON", "CHOICE", 8000))
        self.assertEqual(cue_info("120,CUE,ON,RETURN,4000"), ("ON", "RETURN", 4000))

    def test_on_tolerates_whitespace_and_case(self):
        self.assertEqual(cue_info("1,CUE, on , choice , 8000 "), ("ON", "CHOICE", 8000))

    def test_on_ignores_appended_fields(self):
        # v7 appends <gain>; v10 appends AM,<seed> for the modulated-noise cue,
        # whose <hz> is the modulation rate (docs/decisions/0221).
        self.assertEqual(cue_info("120,CUE,ON,CHOICE,8000,85"), ("ON", "CHOICE", 8000))
        self.assertEqual(cue_info("120,CUE,ON,CHOICE,32,100,AM,2654435769"),
                         ("ON", "CHOICE", 32))
        self.assertEqual(cue_info("120,CUE,ON,RETURN,2,100,AM,1"), ("ON", "RETURN", 2))

    def test_on_fractional_am_rate(self):
        # v11: the AM rate may carry up to 3 decimals (docs/decisions/0222).
        self.assertEqual(cue_info("1,CUE,ON,CHOICE,2.5,100,AM,7"), ("ON", "CHOICE", 2.5))
        self.assertEqual(cue_info("1,CUE,ON,CHOICE,2.125,100,AM,7"),
                         ("ON", "CHOICE", 2.125))
        self.assertIsNone(cue_info("1,CUE,ON,CHOICE,2.1255,100,AM,7"))
        self.assertIsNone(cue_info("1,CUE,ON,CHOICE,2.,100,AM,7"))

    def test_seed(self):
        self.assertEqual(cue_seed_from(parse("1,CUE,ON,CHOICE,32,100,AM,2654435769")),
                         2654435769)
        self.assertIsNone(cue_seed_from(parse("1,CUE,ON,CHOICE,8000,85")))
        self.assertIsNone(cue_seed_from(parse("1,CUE,OFF")))
        self.assertIsNone(cue_seed_from(parse("1,CUE,ON,CHOICE,32,100,AM,x")))
        self.assertIsNone(cue_seed_from(None))

    def test_off(self):
        self.assertEqual(cue_info("999,CUE,OFF"), ("OFF", None, None))

    def test_malformed(self):
        self.assertIsNone(cue_info("1,CUE"))                 # no state
        self.assertIsNone(cue_info("1,CUE,ON,CHOICE"))       # missing freq
        self.assertIsNone(cue_info("1,CUE,ON,BOGUS,8000"))   # bad kind
        self.assertIsNone(cue_info("1,CUE,ON,CHOICE,hz"))    # non-numeric freq
        self.assertIsNone(cue_info("1,CUE,SIDEWAYS"))        # unknown state
        self.assertIsNone(cue_info("120,MODE,FULLTASK"))     # not a CUE line

    def test_never_raises(self):
        for bad in ("", ",,,,", "garbage", "1,CUE,,,", "\x00,CUE,\x00"):
            cue_info(bad)  # must not raise


class TestTtl(unittest.TestCase):
    """Protocol v9 TTL serial twins (docs/decisions/0193)."""

    def test_all_four_names_rising(self):
        for name in ("CHOICE", "RETURN", "TONE_ON", "TONE_OFF"):
            self.assertEqual(ttl_edge(f"250,TTL,{name},1"), (name, True))

    def test_tolerates_whitespace_and_case(self):
        self.assertEqual(ttl_edge("1,TTL, choice , 1 "), ("CHOICE", True))

    def test_falling_edge_shape_accepted(self):
        # state 0 is decoded even though today's firmware only emits rising (1).
        self.assertEqual(ttl_edge("9,TTL,CHOICE,0"), ("CHOICE", False))

    def test_malformed(self):
        self.assertIsNone(ttl_edge("1,TTL,CHOICE"))        # missing state
        self.assertIsNone(ttl_edge("1,TTL,BOGUS,1"))       # unknown name
        self.assertIsNone(ttl_edge("1,TTL,CHOICE,2"))      # state not 0/1
        self.assertIsNone(ttl_edge("1,TTL,CHOICE,1,x"))    # too many fields
        self.assertIsNone(ttl_edge("120,CUE,OFF"))         # not a TTL line


class TestVersion(unittest.TestCase):
    """Protocol v9 VERSION reply (docs/decisions/0193)."""

    def test_full_reply(self):
        self.assertEqual(version_info("42,VERSION,9,abc1234,Sep 21 2026 16:40:00"),
                         (9, "abc1234", "Sep 21 2026 16:40:00"))

    def test_unknown_sha(self):
        self.assertEqual(version_info("0,VERSION,9,unknown,Jan 1 2026 00:00:00"),
                         (9, "unknown", "Jan 1 2026 00:00:00"))

    def test_missing_optional_fields(self):
        self.assertEqual(version_info("0,VERSION,9,abc1234"), (9, "abc1234", None))
        self.assertEqual(version_info("0,VERSION,9"), (9, None, None))

    def test_malformed(self):
        self.assertIsNone(version_info("0,VERSION"))          # no proto
        self.assertIsNone(version_info("0,VERSION,x,sha"))    # non-numeric proto
        self.assertIsNone(version_info("0,PROTO,9"))          # not a VERSION line


class TestTxDropped(unittest.TestCase):
    """Protocol v9 TXDROP line (docs/decisions/0193)."""

    def test_count(self):
        self.assertEqual(tx_dropped("777,TXDROP,0"), 0)
        self.assertEqual(tx_dropped("777,TXDROP,12345"), 12345)

    def test_malformed(self):
        self.assertIsNone(tx_dropped("777,TXDROP"))       # no count
        self.assertIsNone(tx_dropped("777,TXDROP,x"))     # non-numeric
        self.assertIsNone(tx_dropped("777,STATUS,0,0,0")) # not a TXDROP line


class TestClassify(unittest.TestCase):
    """classify() parses ONCE and pre-computes every typed field, matching the
    individual helpers on the same line (see docs/decisions/0056)."""

    # One representative line per type, exercising every LineInfo field.
    LINES = (
        "0,MODE,FREEROAM",
        "100,L,2,1",
        "55,S,3,1",
        "10,SOL,2,4,500",
        "500,REWARD,CENTER,150",
        "0,ANIMAL,RAT001",
        "120,CUE,ON,CHOICE,8000",
        "250,TTL,CHOICE,1",
        "42,VERSION,9,abc1234,Sep 21 2026 16:40:00",
        "777,TXDROP,3",
        "123,TRIAL,4,LEFT",   # a line no per-type helper claims
    )

    def test_fields_match_helpers(self):
        for line in self.LINES:
            info = classify(line)
            self.assertEqual(info.raw, line)
            self.assertEqual(info.parsed, parse(line))
            self.assertEqual(info.mode, mode_name(line), line)
            self.assertEqual(info.lick, lick_edge(line), line)
            self.assertEqual(info.sensor, sensor_edge(line), line)
            self.assertEqual(info.sol, sol_pulse(line), line)
            self.assertEqual(info.reward, reward_info(line), line)
            self.assertEqual(info.animal, animal_id(line), line)
            self.assertEqual(info.cue, cue_info(line), line)
            self.assertEqual(info.ttl, ttl_edge(line), line)
            self.assertEqual(info.version, version_info(line), line)
            self.assertEqual(info.tx_dropped, tx_dropped(line), line)

    def test_malformed_all_none_but_raw_preserved(self):
        for bad in ("", "garbage", "hello,world", "\x00,\x00"):
            info = classify(bad)
            self.assertEqual(info.raw, bad, bad)
            self.assertIsNone(info.parsed, bad)
            for field in ("mode", "lick", "sensor", "sol", "reward",
                          "animal", "cue", "ttl", "version", "tx_dropped"):
                self.assertIsNone(getattr(info, field), f"{bad}:{field}")

    def test_frozen(self):
        info = classify("0,MODE,FREEROAM")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            info.mode = "FULLTASK"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
