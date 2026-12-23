from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch
import release_clock as clock


class ClockTest(unittest.TestCase):
    def test_real_delayed_trigger_leaves_enough_time(self):
        # Last regular price job before the Wednesday release actually began at 05:40 ET.
        seed = datetime.fromisoformat("2026-12-23T10:40:05+00:00")
        for repo in ["data-dashboard", *clock.COMPANIONS]:
            self.assertIn("2026-12-23 08:30", clock.targets(repo, seed))
            t = clock.parse_target(repo, "2026-12-23 08:30")
            self.assertEqual(t.hour, 13)
            self.assertEqual(clock.parse_target(repo, "2027-06-23 08:30").hour, 12)
            self.assertIn("2026-12-23 08:45", clock.targets(repo, t+timedelta(minutes=1)))
        self.assertIn("2026-12-23 10:00", clock.targets("data-dashboard", seed))

    def test_timers_never_cross_a_release(self):
        t = datetime(2027,1,28,13,30,tzinfo=timezone.utc)
        allowed = {5,10,15,30,45,60,120,180,240,480,720,960,1200}
        for minute in range(1441):
            plan = clock.delays(t, t-timedelta(minutes=minute))
            waits = [int(v.rsplit("-",1)[-1][:-1]) for v in plan.values() if v]
            self.assertTrue(set(waits) <= allowed)
            self.assertTrue(0 <= minute-sum(waits) < 7)
        with self.assertRaises(ValueError):
            clock.delays(t,t-timedelta(days=2))

    def test_pre_release_run_or_failure_is_not_coverage(self):
        t = datetime(2026,12,23,13,30,tzinfo=timezone.utc)
        row = dict(created_at=t.isoformat(),status="completed",conclusion="success")
        self.assertTrue(clock.covered([row],t))
        self.assertFalse(clock.covered([row],t+timedelta(seconds=1)))
        self.assertFalse(clock.covered([dict(row, conclusion="failure")],t))
        self.assertTrue(clock.covered([dict(row, status="queued", conclusion=None)],t))

    def test_weekends_off_calendar_and_privileged_modes(self):
        for label in ["2027-01-02 08:30","2026-12-23 08:29"]:
            with self.assertRaises(ValueError):
                clock.parse_target("data-dashboard",label)
        with patch.object(clock,"runs",return_value=[]), patch.object(clock,"dispatch") as start:
            for repo, workflow in clock.COMPANIONS.items():
                label = "2026-12-23 08:30"
                with patch.object(clock.time,"time",return_value=clock.parse_target(repo,label).timestamp()):
                    clock.fire(repo,label)
                start.assert_called_with(workflow, mode="update",follow_calendar="true")

    def test_failed_dispatch_does_not_block_others(self):
        t = datetime(2026,12,23,13,30,tzinfo=timezone.utc)
        with patch.object(clock,"runs",return_value=[]), patch.object(
                clock,"dispatch",side_effect=[OSError(),None,None,None]) as start:
            with self.assertRaisesRegex(RuntimeError,"08:30"):
                clock.arm("ismi-webapp",t)
            self.assertEqual(start.call_count,4)

    def test_duplicate_trigger_and_failed_clock(self):
        t = datetime(2026,12,23,13,30,tzinfo=timezone.utc)
        row = dict(display_title="Release 2026-12-23 08:30 ET",status="waiting",conclusion=None)
        with patch.object(clock,"runs",return_value=[row]), patch.object(clock,"dispatch") as start:
            clock.arm("data-dashboard",t)
            self.assertNotIn(row["display_title"][8:-3], [call.kwargs["slot"] for call in start.call_args_list])
            row.update(status="completed",conclusion="failure")
            clock.arm("data-dashboard",t)
            start.assert_any_call(clock.CLOCK,slot="2026-12-23 08:30")


if __name__ == "__main__":
    unittest.main()
