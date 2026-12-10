"""Tests for ci-is-infra. Pure text in, text out; no network."""
import unittest

from helpers import lines_of, load_piece, records, run_main
from lib import errorlines

piece = load_piece("ci-is-infra")


def judged(log_text):
    """A job's log through the same steps ci-triage runs: its error lines (ci-log-errors), then the
    verdict (ci-is-infra)."""
    found = errorlines.error_lines(log_text, errorlines.compile_patterns(), 20)
    return piece.classify({"job_id": 7, "job": "build", "lines": found}, piece.INFRA_SHAPES)


def step(command, *output, code=1):
    """A GitHub Actions "run:" step that printed `output` and failed with `code`, as its log shows it."""
    return (f"2026-12-10T17:40:01.0000000Z ##[group]Run {command}\n"
            f"2026-12-10T17:40:01.0000000Z {command}\n"
            "2026-12-10T17:40:01.0000000Z shell: /usr/bin/bash -e {0}\n"
            "2026-12-10T17:40:01.0000000Z ##[endgroup]\n"
            + "".join(f"2026-12-10T17:40:02.0000000Z {line}\n" for line in output)
            + f"2026-12-10T17:40:03.0000000Z ##[error]Process completed with exit code {code}.\n")


APT_OUTPUT = ("Reading package lists...", "Building dependency tree...", "Reading state information...",
              "E: Unable to locate package ffmpeg")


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



class ShapesSeenAsRealBefore(unittest.TestCase):
    """Infrastructure failures that were once called real, each from a log shaped like the real one."""

    def test_apt_package_missing_right_after_reading_its_lists(self):
        result = judged(step("sudo apt-get install -y ffmpeg", *APT_OUTPUT, code=100))
        self.assertTrue(result["infra"])
        self.assertEqual(result["reason"], "package mirror out of step")

    def test_apt_words_without_apt_reading_its_lists_stay_real(self):
        result = judged(step("./scripts/deps.sh", "checking tools", "E: Unable to locate package ffmpeg"))
        self.assertFalse(result["infra"])

    def test_curl_server_errors_while_fetching_dependencies(self):
        for status in (502, 503, 504):
            log = step("./scripts/fetch-deps.sh", "fetching https://mirror.example.org/deps/zlib-1.3.tar.gz",
                       f"curl: (22) The requested URL returned error: {status}", code=22)
            result = judged(log)
            self.assertTrue(result["infra"], status)
            self.assertEqual(result["reason"], "server error")

    def test_curl_not_found_for_a_file_the_project_names_stays_real(self):
        for status in (404, 403, 500):
            log = step("./scripts/fetch-deps.sh", "fetching https://example.org/deps/zlib-1.3.tar.gz",
                       f"curl: (22) The requested URL returned error: {status}", code=22)
            self.assertFalse(judged(log)["infra"], status)

    def test_sdkmanager_premature_eof_above_a_long_stack_trace(self):
        frames = [f"\tat java.base/sun.net.www.http.ChunkedInputStream.read{n}(ChunkedInputStream.java:{600 + n})"
                  for n in range(12)] + ["\t... 8 more"]
        log = step('sdkmanager --install "ndk;26.1.10909125"',
                   "[=                                      ] 3% Downloading android-ndk-r26b-linux.zip...",
                   "Warning: An error occurred while preparing SDK package NDK (Side by side) 26.1.10909125: "
                   "Premature EOF.:", "java.io.IOException: Premature EOF", *frames,
                   "[=======================================] 100% Computing updates...")
        result = judged(log)
        self.assertTrue(result["infra"])
        self.assertEqual(result["reason"], "download cut off")
        self.assertFalse([line for line in result["lines"][0]["before"] if line.lstrip().startswith("at ")])

    def test_dependabot_updater_crash(self):
        log = ("2026-12-10T17:40:02.0000000Z Updater run failed: the container exited with code 1\n"
               "2026-12-10T17:40:02.0000000Z ##[error]Dependabot encountered an error performing the update\n")
        result = judged(log)
        self.assertTrue(result["infra"])
        self.assertEqual(result["reason"], "dependabot updater crash")

    def test_dependabot_failing_on_the_projects_own_files_stays_real(self):
        log = ("2026-12-10T17:40:02.0000000Z Error: dependency_file_not_resolvable\n"
               "2026-12-10T17:40:02.0000000Z ##[error]Dependabot encountered an error performing the update\n")
        self.assertFalse(judged(log)["infra"])

    def test_a_real_test_failure_with_a_stack_trace_stays_real(self):
        log = step("./gradlew test", "MainTest > parsesUrl FAILED",
                   "    java.lang.AssertionError: expected:<1> but was:<2>",
                   "\tat org.junit.Assert.fail(Assert.java:89)")
        self.assertFalse(judged(log)["infra"])


if __name__ == "__main__":
    unittest.main()
