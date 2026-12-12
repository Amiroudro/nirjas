"""Regressions for sourced study context and final-edition release checks."""

import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from content_gate import check_edition
from common import in_edition_window
from edition_quality import apply_bangla_review, edition_problems
from publish_v2 import archive_validator_failures, package_files, package_fingerprint, run_publish
from run_v2 import run_from_articles, shortlist_clusters
from step3_decide import ADMISSION_PROMOTION, PRIVATE_PROMOTION_OR_ELECTION, ROUTINE_DETENTION, decide
from study_context import ADB_EDUCATION_ARTICLE, ADB_EDUCATION_SOURCE, attach_study_context
from concept_chains import POLICY_RATE_ARTICLE


class StudyReleaseTests(unittest.TestCase):
    def test_coverage_uses_dhaka_time_and_rejects_unknown_time(self):
        day = "2026-12-02"
        self.assertTrue(in_edition_window("2026-12-01T01:47:00Z", day))
        self.assertTrue(in_edition_window("2026-12-02T07:46:59+06:00", day))
        for stamp in (None, day, f"{day}T07:46:00", f"{day}T07:47:00+06:00",
                      f"{day}T16:15:45+06:00"):
            self.assertFalse(in_edition_window(stamp, day), stamp)

    def test_detention_count_does_not_enter_exam_review(self):
        article = {"id": "a12", "title": "Ansar detains 6 over alleged sabotage attempt",
                   "url": "https://tbsnews.net/news/incident"}
        self.assertEqual(decide(article)["reason"], ROUTINE_DETENTION)
        self.assertEqual(shortlist_clusters([{"main_id": "a12"}], {"a12": article}), [])

    def test_promotional_sports_rights_and_internal_votes_are_not_exam_news(self):
        for title in ("Netflix secures US rights for FIFA World Cups",
                      "University officers association elects new executive committee"):
            self.assertEqual(decide({"title": title})["reason"], PRIVATE_PROMOTION_OR_ELECTION)

    def test_english_questions_with_bangla_months_fail(self):
        en = {"stories": [], "mcqs": [{"no": 13, "section": "Current Affairs",
              "question": "When was it announced?", "options": {"A": "Monday"}, "correct": "A"}]}
        bn = {"stories": {}, "mcqs": {"13": {"question": "The report was published in নভেম্বর. When was it announced?",
              "explanation": "প্রতিবেদনে প্রকাশের তারিখ উল্লেখ করা হয়েছে।"}}}
        self.assertEqual(edition_problems(en, bn), ["MCQ 13: needs Bangla question"])

    def test_admission_fair_does_not_enter_the_review_budget(self):
        article = {"id": "ad", "title": "University opens Spring admission fair",
                   "url": "https://tbsnews.net/news/fair"}
        self.assertEqual(decide(article)["reason"], ADMISSION_PROMOTION)
        self.assertEqual(shortlist_clusters([{"main_id": "ad"}], {"ad": article}), [])

    def test_review_limit_stops_when_briefing_fills_or_reaches_eighty(self):
        def batch(*args):
            limit = args[-2]
            return {"page_items": 12 if limit == 70 else 8,
                    "clusters": limit, "clusters_discovered": 100}

        with patch("run_v2._run_article_batch", side_effect=batch) as run:
            self.assertEqual(run_from_articles("2026-12-02", [], [], ".")["page_items"], 12)
        self.assertEqual([call.args[-2] for call in run.call_args_list], [50, 60, 70])

        def short_batch(*args):
            return {"page_items": 8, "clusters": args[-2], "clusters_discovered": 100}

        with patch("run_v2._run_article_batch", side_effect=short_batch) as run:
            run_from_articles("2026-12-02", [], [], ".")
        self.assertEqual([call.args[-2] for call in run.call_args_list], [50, 60, 70, 80])

    def test_archive_waives_only_matching_historical_failures(self):
        def validator(*messages, stderr=""):
            stdout = "\n".join([*(f"  FAIL {message}" for message in messages),
                                f"FAILED: {len(messages)} check(s)"])
            return CompletedProcess([], 1, stdout, stderr)

        old = "2026-11-17 BN CA05: detail present"
        current = "2026-12-02 BN CA05: detail present"
        baseline = validator(old, current, "index.json canonical == asset")
        self.assertEqual(archive_validator_failures(baseline, validator(old), "2026-12-02"), (1, []))
        self.assertEqual(archive_validator_failures(
            baseline, validator(old, current, "index.json canonical == asset"), "2026-12-02"),
            (1, [current, "index.json canonical == asset"]))
        self.assertEqual(archive_validator_failures(
            baseline, validator(old, stderr="Traceback"), "2026-12-02"), (0, []))

    def test_review_budget_reserves_specialist_slots_and_reuses_spares(self):
        articles = {
            str(i): {"id": str(i), "title": "Bangladesh Bank sets policy rate",
                     "url": f"https://{'tbsnews.net' if i < 50 else 'sangbad.net.bd'}/{i}"}
            for i in range(70)
        }
        clusters = [{"main_id": key} for key in articles]
        shortlist = shortlist_clusters(clusters, articles)
        self.assertEqual(len(shortlist), 50)
        self.assertEqual(sum(int(row["main_id"]) >= 50 for row in shortlist), 15)
        reallocated = shortlist_clusters(clusters[:55], articles)
        self.assertEqual(len(reallocated), 50)
        self.assertEqual(sum(int(row["main_id"]) >= 50 for row in reallocated), 5)

    def test_absent_content_evidence_fails(self):
        with TemporaryDirectory() as directory:
            result = check_edition(directory, "2026-12-02")
        self.assertFalse(result["passed"])
        self.assertEqual(result["items_checked"], 0)
        self.assertEqual(result["mcqs_checked"], 0)

    def test_sourced_context_only_attaches_to_matching_stories(self):
        policy = {"id": "CA01", "sources": [{"url": POLICY_RATE_ARTICLE}]}
        climate = {"id": "CA02", "headline": "Climate funding at COP31"}
        unrelated = {"id": "CA03", "headline": "Sports results"}
        education = {"id": "CA04", "sources": [{"url": ADB_EDUCATION_ARTICLE}]}
        attach_study_context([policy, climate, unrelated, education], "2026-12-02")
        self.assertEqual(len(policy["knowledge_map"]["edges"]), 3)
        events = climate["timeline"]
        self.assertEqual([event["date"] for event in events], ["2015-12-12", "2016-11-04"])
        self.assertTrue(all(event["source_url"].startswith("https://unfccc.int/") for event in events))
        self.assertNotIn("timeline", unrelated)
        self.assertNotIn("knowledge_map", unrelated)
        self.assertEqual(len(education["concept_chain"]["nodes"]), 3)
        self.assertTrue(all(edge["source_url"] == ADB_EDUCATION_SOURCE
                            for edge in education["knowledge_map"]["edges"]))

    def test_language_gate_and_percentage_point_units(self):
        english = {
            "stories": [{"id": "CA01", "sources": [{"url": POLICY_RATE_ARTICLE}]}],
            "mcqs": [{"no": 1, "section": "Current Affairs",
                      "question": "Rises by ______ percentage points?",
                      "correct": "A", "options": {"A": "1.13 percent"}}],
        }
        bengali = {
            "stories": {"CA01": {"headline": "Policy", "one_liner": "খবর",
                                  "summary": "সারাংশ", "why_it_matters": "প্রাসঙ্গিকতা"}},
            "mcqs": {"1": {"question": "How much?", "explanation": "ব্যাখ্যা"}},
        }
        self.assertEqual(len(edition_problems(english, bengali)), 3)
        with self.assertRaisesRegex(ValueError, "different story"):
            apply_bangla_review(english, bengali, {"stories": {"CA01": {"headline": "নীতি"}}})
        apply_bangla_review(english, bengali, {
            "stories": {"CA01": {"source_url": POLICY_RATE_ARTICLE, "headline": "নীতিসুদহার"}},
            "mcqs": {"1": {"question_en": "Rises by ______ percentage points?",
                            "question": "কত শতাংশ পয়েন্ট বেড়েছে?"}},
        })
        english["mcqs"][0]["options"]["A"] = "1.13"
        self.assertEqual(edition_problems(english, bengali), [])

    def test_altered_bangla_invalidates_package_approval(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            day = "2026-12-02"
            for prefix in ("data", "bn", "index"):
                (path / f"{prefix}-{day}.json").write_text("{}")
            digest = package_fingerprint(package_files(day, path))
            (path / f"review-v2-{day}.json").write_text(json.dumps({
                "date": day, "package_sha256": digest,
                "checks": [{"n": n, "pass": True} for n in range(1, 17)],
            }))
            (path / f"approval-{day}.json").write_text(json.dumps({
                "approved": True, "reviewer": "Fixture", "package_sha256": digest,
            }))
            (path / f"bn-{day}.json").write_text('{"changed": true}')
            output = path / "published"
            self.assertEqual(run_publish(day, path, path, output, output, path / "tracker"), 1)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
