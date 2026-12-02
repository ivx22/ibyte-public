import time
import unittest

from runner.preflight import (PreflightFailed, connect_with_permission, parse_lock_state,
                              permission_message, wait_for_phone)

LOCKED = """Current device lock state:
• deviceIdentifier: 140565B5-131E-508E-AD86-D9324AEE084A
• passcodeRequired: true
• unlockedSinceBoot: true"""


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class LockState(unittest.TestCase):
    def test_locked(self):
        self.assertIs(parse_lock_state(LOCKED), True)

    def test_unlocked(self):
        self.assertIs(parse_lock_state(LOCKED.replace("passcodeRequired: true", "passcodeRequired: false")), False)

    def test_no_answer(self):
        self.assertIsNone(parse_lock_state(""))

    def test_messages(self):
        self.assertIn("Unlock", permission_message(True))
        self.assertNotIn("Unlock", permission_message(False))


class WaitForPhone(unittest.TestCase):
    def test_appears_after_a_while(self):
        clock, said = FakeClock(), []
        phone = {"udid": "U1", "name": "A", "model": "iPhone12,1", "ios": "27.0"}
        survey = lambda: [phone] if clock.t >= 6 else []
        got = wait_for_phone("U1", say=said.append, survey=survey, clock=clock, sleep=clock.sleep)
        self.assertEqual(got, phone)
        self.assertEqual(len([s for s in said if "Connect the iPhone" in s]), 1)
        self.assertIn("phone connected", said[-1])

    def test_other_phone_does_not_count(self):
        clock = FakeClock()
        survey = lambda: [{"udid": "U2"}]
        with self.assertRaises(PreflightFailed):
            wait_for_phone("U1", say=lambda s: None, survey=survey, clock=clock, sleep=clock.sleep, timeout=10)


class Permission(unittest.TestCase):
    def test_returns_once_connected_and_reports_the_lock(self):
        said, states = [], iter([True, True, False])
        def connect():
            time.sleep(0.15)
            return "session"
        got = connect_with_permission(connect, "U1", say=said.append, poll=0.05,
                                      locked=lambda u: next(states, False))
        self.assertEqual(got, "session")
        self.assertTrue(any("locked" in s for s in said))
        self.assertIn("XCUITest connected", said[-1])

    def test_waits_for_unlock_before_connecting(self):
        said, states, calls = [], iter([True, True, False]), []
        def connect():
            calls.append(1)
            return "session"
        got = connect_with_permission(connect, "U1", say=said.append, poll=0.01,
                                      locked=lambda u: next(states, False))
        self.assertEqual((got, len(calls)), ("session", 1))
        self.assertIn("Unlock it to continue", said[0])
        self.assertIn("unlocked", said[1])

    def test_retries_when_refused_because_locked(self):
        attempts = []
        def connect():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError('reason: Locked ("Unable to launch x because the device was not, '
                                   'or could not be, unlocked")')
            return "session"
        got = connect_with_permission(connect, "U1", say=lambda s: None, poll=0.01,
                                      locked=lambda u: False, retry=0.01)
        self.assertEqual((got, len(attempts)), ("session", 2))

    def test_positive_case_says_so(self):
        said = []
        got = connect_with_permission(lambda: "session", "U1", say=said.append, poll=0.01,
                                      locked=lambda u: False)
        self.assertEqual(got, "session")
        self.assertIn("✓ iPhone is unlocked", said[0])
        self.assertIn("already allowed", said[-1])
        self.assertFalse(any("passcode" in s for s in said))

    def test_connect_error_is_raised(self):
        def connect():
            raise RuntimeError("xcodebuild failed with code 65")
        with self.assertRaises(RuntimeError):
            connect_with_permission(connect, "U1", say=lambda s: None, poll=0.05, locked=lambda u: False)

    def test_times_out(self):
        clock = FakeClock()
        def connect():
            time.sleep(1)
        def locked(u):
            clock.t += 5
            return False
        with self.assertRaises(PreflightFailed):
            connect_with_permission(connect, "U1", say=lambda s: None, poll=0.01, timeout=20,
                                    locked=locked, clock=clock)


if __name__ == "__main__":
    unittest.main()
