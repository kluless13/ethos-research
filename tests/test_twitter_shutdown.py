import json
import os
import runpy
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]


class TwitterShutdownTests(unittest.TestCase):
    def run_script(self, script, args, output, responses, *, shutdown=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "data" / "raw"
            raw.mkdir(parents=True)
            (root / "scripts").mkdir()
            (root / "data" / "analysis").mkdir()
            path = root / "scripts" / script
            shutil.copy(ROOT / "scripts" / script, path)
            pairs = [{"author_twitter": "a", "subject_twitter": "b"}]
            (raw / "vouches.json").write_text(json.dumps({"twitter_pairs": pairs}))
            (raw / "markets.json").write_text(json.dumps({"markets": [{"user": {"username": "b"}}]}))
            report = root / "data" / output
            report.write_text("{}")

            def get(url, **kwargs):
                status, data = next(replies)
                return httpx.Response(status, json=data, request=httpx.Request("GET", url))

            replies = iter(responses)
            with patch.object(sys, "path", [str(ROOT / "src")] + sys.path), \
                 patch.object(sys, "argv", [script, *args]), patch("time.sleep"), patch("dotenv.load_dotenv"), \
                 patch.dict(os.environ, TWITTERAPI_KEY="offline"), redirect_stdout(StringIO()), \
                 patch.object(httpx.Client, "get", side_effect=get) as requests:
                if shutdown:
                    with self.assertRaisesRegex(SystemExit, "service_discontinued"):
                        runpy.run_path(str(path), run_name="__main__")
                    self.assertEqual(report.read_text(), "{}")
                else:
                    runpy.run_path(str(path), run_name="__main__")
                self.assertEqual(requests.call_count, len(responses))
            return json.loads(report.read_text())

    def test_shutdown_does_not_publish_a_score_or_replace_a_report(self):
        for script, args, output, calls in [
            ("03_fetch_twitter.py", ["--test", "1"], "raw/twitter_relationships.json", 4),
            ("03_fetch_twitter_by_market.py", ["--yes"], "raw/market_authenticity.json", 4),
            ("04_deep_dive_market.py", ["b", "--yes"], "analysis/b_deep_dive.json", 6),
        ]:
            for index in range(calls):
                with self.subTest(script=script, index=index):
                    responses = [(200, {})] * index + [(410, {"code": "service_discontinued"})]
                    self.run_script(script, args, output, responses, shutdown=True)

    def test_other_gone_responses_keep_partial_results(self):
        report = self.run_script(
            "03_fetch_twitter.py", ["--test", "1"], "raw/twitter_relationships.json",
            [(410, {"code": "unrelated"}), (200, {"tweets": [{}]}), (200, {}), (200, {})],
        )
        self.assertEqual(report["results"][0]["authenticity_score"], 0.5)
