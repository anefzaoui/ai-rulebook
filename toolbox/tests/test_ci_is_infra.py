"""Tests for ci-is-infra. Pure text in, text out; no network."""
import unittest

from helpers import lines_of, load_piece, records, run_main

piece = load_piece("ci-is-infra")


def job(*texts):
    return {"job": "build", "lines": [{"line": n, "text": t} for n, t in enumerate(texts, 1)]}


class CiIsInfra(unittest.TestCase):
    def test_known_shapes(self):
        self.assertEqual(piece.classify(job("curl: (18) Premature EOF"), piece.INFRA_SHAPES)["reason"], "download cut off")
        self.assertEqual(piece.classify(job("HTTP 503 Service Unavailable"), piece.INFRA_SHAPES)["reason"], "server error")
        self.assertFalse(piece.classify(job("assertion failed: left == right"), piece.INFRA_SHAPES)["infra"])

    def test_exit_codes(self):
        self.assertEqual(run_main(piece, [], stdin_text=lines_of([job("No space left on device")]))[0], 0)
        self.assertEqual(run_main(piece, [], stdin_text=lines_of([job("No space left on device"), job("FAIL x")]))[0], 1)
        self.assertEqual(run_main(piece, [], stdin_text="")[0], 1)

    def test_whole_run_failure_is_not_infra(self):
        result = piece.classify({"job_id": None, "lines": []}, piece.INFRA_SHAPES)
        self.assertFalse(result["infra"])
        self.assertIn("read the run page", result["reason"])

    def test_own_pattern(self):
        code, out, _ = run_main(piece, ["--pattern", "mirror.*timed out=our mirror"],
                                stdin_text=lines_of([job("mirror.example.org: timed out")]))
        self.assertEqual(records(out)[0]["reason"], "our mirror")


if __name__ == "__main__":
    unittest.main()
