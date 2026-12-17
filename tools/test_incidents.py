import unittest
from incidents import BOT, reconcile


class Alerts(unittest.TestCase):
    def test_incident_lifecycle(self):
        issues, calls = [], []
        def write(path, data):
            calls.append((path, data))
            if path == "issues":
                issues.append(dict(number=len(issues)+1, user={"login": BOT}, **data))

        def check(number, status, step="Download data"):
            jobs = [dict(name="update", conclusion="success" if status=="skipped" else status,
                         steps=[dict(name=step, conclusion=status)])]
            return reconcile("Source", jobs, issues, number, "owner/repo", write)

        self.assertEqual(check(5, "failure"), ["opened"])
        self.assertEqual(calls[0][1]["assignees"], ["owner"])
        self.assertEqual(check(6, "failure"), [])
        self.assertEqual(check(6, "success", "Different stage"), [])
        self.assertEqual(check(7, "skipped"), [])
        self.assertEqual(check(3, "success"), [])
        self.assertEqual(check(7, "failure", "Check release"), ["opened"])
        self.assertEqual(check(8, "success"), ["resolved"])
        self.assertEqual(calls[-1][0], "issues/1")
        self.assertEqual(len(calls), 3)
        issues[1]["user"]["login"] = "other"
        self.assertEqual(check(9, "success", "Check release"), [])

    def test_jobs_without_steps(self):
        result = reconcile("Source", [dict(name="update", conclusion="timed_out")],
                           [], 1, "owner/repo", lambda *args: None)
        self.assertEqual(result, ["opened"])


if __name__ == "__main__":
    unittest.main()
