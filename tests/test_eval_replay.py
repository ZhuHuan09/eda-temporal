import unittest

from harness_self_evo.eval_replay import select_scored_turn


class EvalReplayTests(unittest.TestCase):
    def test_resume_uses_feedback_from_the_dispatched_prefix(self):
        original = {
            "raw_sha256": "original-raw",
            "messages": [{"role": "user", "content": "task"}],
            "content": '{"code":"candidate"}',
            "score": {"error": "original diagnostic"},
        }
        recomputed = dict(original, score={"error": "recomputed diagnostic"})
        request = [
            *original["messages"],
            {"role": "assistant", "content": original["content"]},
            {"role": "user", "content": original["score"]["error"]},
        ]

        def feedback(score):
            return score["error"]

        self.assertIs(select_scored_turn([recomputed, original], request, feedback), original)
        self.assertIs(select_scored_turn([original, recomputed], None, feedback), original)
        with self.assertRaisesRegex(ValueError, "No saved verifier feedback"):
            select_scored_turn([recomputed], request, feedback)
        with self.assertRaisesRegex(ValueError, "Multiple successful replies"):
            select_scored_turn([original, dict(original, raw_sha256="another")], request, feedback)


if __name__ == "__main__":
    unittest.main()
