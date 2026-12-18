"""Offline checks for the OpenAI-only run. Fictional data only, no API calls."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from deed_processing.prompts import DEED_IDENTITY, EXTRACT_PROMPT, REVIEW_PROMPT
from deed_processing.schemas import DeedResult, empty_deed
from deed_processing.validation import check_fields, check_review, deed_ranges, verify_identifiers
from run_openai import finish, run_fresh


class Workflow(unittest.TestCase):
    def test_two_passes_review_then_one_request_per_deed(self):
        calls = []

        def respond(client, model, instructions, payload, schema):
            calls.append((instructions, payload))
            if "pages" in payload:
                deeds = [dict(start_page=a, end_page=b, opening_page=a, identifiers=[str(a)],
                              evidence_pages=[a], reason="sample", fields=empty_deed(), doubts=[])
                         for a,b in [(1, 7), (8, 12)]]
                return schema(deeds=deeds, unresolved_pages=[], limitations=[])
            return schema(identifiers=[], fields=empty_deed(), doubts=[])

        with tempfile.TemporaryDirectory() as temp, patch("run_openai.open_client") as connect, \
                patch("run_openai.request_structured", side_effect=respond):
            source = Path(temp)
            for n in range(1, 13):
                (source/f"page_{n}.txt").write_text(f"fictional page {n}")
            connect.return_value = "offline", unittest.mock.MagicMock()
            folder = run_fresh(source, source/"results")
            self.assertTrue((folder/"final_output.json").exists())
            self.assertFalse(list(folder.glob("batch_*.json")))
        # One review of all pages, then one request per deed. No batch pass.
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][0], REVIEW_PROMPT)
        self.assertEqual(set(calls[0][1]), {"pages", "empty_field_template"})
        self.assertEqual(len(calls[0][1]["pages"]), 12)
        for (prompt, data), nums in zip(calls[1:], (range(1, 8), range(8, 13))):
            self.assertEqual(prompt, EXTRACT_PROMPT)
            self.assertEqual([p["page"] for p in data["deed_pages"]], list(nums))


def deed(start, end, ids):
    return dict(start_page=start, end_page=end, identifiers=ids)


def ident(kind, value, page, quote):
    return dict(kind=kind, value=value, page=page, quote=quote)


PAGES = {
    1: "e-Stamp Certificate No. : IN-XX0001A\nArea of land : 1 Bigha 2 Biswas",
    2: "This sale deed is made on 05/03/2020 for khasra no. 9//1/min, price Rs. 1,00,000/-",
    3: "Registration No.501 Book No.1",
    4: "e-Stamp Certificate No. : IN-XX0002B",
    5: "This sale deed is made on 05/03/2020",
    6: "Registration No.502 Book No.1",
}


class CheckReview(unittest.TestCase):
    def test_clean_split_passes(self):
        review = dict(deeds=[deed(1, 4, ["IN-XX001"]), deed(5, 8, ["IN-XX002"])], unresolved_pages=[])
        self.assertTrue(check_review(review, list(range(1, 9)))["passed"])

    def test_missing_and_overlapping_pages(self):
        review = dict(deeds=[deed(1, 3, ["IN-XX001"]), deed(7, 8, ["IN-XX002"])], unresolved_pages=[2, 6])
        report = check_review(review, list(range(1, 9)))
        self.assertEqual(report["pages_missing"], [4, 5])
        self.assertEqual(report["pages_overlapping"], [2])

    def test_shared_identifier_flags_possible_copy(self):
        review = dict(deeds=[deed(1, 4, ["IN-XX 001"]), deed(5, 8, ["IN-XX001"])], unresolved_pages=[])
        self.assertEqual(check_review(review, list(range(1, 9)))["identifiers_shared_by_deeds"],
                         {"IN-XX001": [1, 2]})

    def test_prompts_share_identity_rules(self):
        self.assertIn(DEED_IDENTITY, REVIEW_PROMPT)
        self.assertIn("Every page must appear exactly once", REVIEW_PROMPT)
        self.assertIn("ONE sale deed", EXTRACT_PROMPT)


class Ranges(unittest.TestCase):
    def test_ends_follow_next_start_and_keep_trailing_pages(self):
        review = dict(deeds=[deed(1, 2, []), deed(4, 5, [])], unresolved_pages=[3, 6])
        self.assertEqual(deed_ranges(review, list(range(1, 7))), ([[1, 2, 3], [4, 5, 6]], []))

    def test_pages_before_first_start_are_unassigned(self):
        ranges, unassigned = deed_ranges(dict(deeds=[deed(3, 6, [])], unresolved_pages=[]), list(range(1, 7)))
        self.assertEqual((ranges, unassigned), ([[3, 4, 5, 6]], [1, 2]))


class Identifiers(unittest.TestCase):
    ranges = [[1, 2, 3], [4, 5, 6]]

    def check(self, first, second=()):
        results = [dict(identifiers=list(first)), dict(identifiers=list(second))]
        return verify_identifiers(results, self.ranges, PAGES)

    def test_correct_number_is_verified(self):
        item = self.check([ident("registration", "501", 3, "Registration No.501")])[0][0]
        self.assertTrue(item["verified"])

    def test_swapped_number_is_rejected(self):
        # Deed 1 claims deed 2's number with a quote that is not on its page.
        item = self.check([ident("registration", "502", 3, "Registration No.502")])[0][0]
        self.assertEqual(item["problem"], "quote not found on page 3")

    def test_number_from_another_deeds_page_is_rejected(self):
        item = self.check([ident("registration", "502", 6, "Registration No.502")])[0][0]
        self.assertEqual(item["problem"], "page 6 is outside this deed")

    def test_value_must_be_inside_quote(self):
        item = self.check([ident("registration", "509", 3, "Registration No.501")])[0][0]
        self.assertEqual(item["problem"], "value is not inside its quote")

    def test_same_number_in_two_deeds_is_rejected(self):
        pages = {**PAGES, 6: "Registration No.501 Book No.1"}
        results = [dict(identifiers=[ident("registration", "501", 3, "Registration No.501")]),
                   dict(identifiers=[ident("registration", "501", 6, "Registration No.501")])]
        checked = verify_identifiers(results, self.ranges, pages)
        self.assertFalse(checked[0][0]["verified"] or checked[1][0]["verified"])


class Fields(unittest.TestCase):
    def test_values_present_in_pages_pass(self):
        fields = dict(empty_deed(), bigha=1, biswa=2, khasra_number=["9//1/min"],
                      selling_price=100000, sale_deed_date="2020-03-05")
        self.assertEqual(check_fields(fields, PAGES[1] + PAGES[2]), [])

    def test_values_absent_from_pages_are_listed(self):
        fields = dict(empty_deed(), selling_price=999, khasra_number=["9/1/min"],
                      sale_deed_date="2021-03-05")
        self.assertEqual(check_fields(fields, PAGES[1] + PAGES[2]),
                         ["selling_price", "khasra_number 9/1/min", "sale_deed_date"])


class Finish(unittest.TestCase):
    def test_final_output_labels_each_new_deed(self):
        review = dict(deeds=[deed(1, 3, ["IN-XX0001A"]), deed(4, 6, ["IN-XX0002B"])],
                      unresolved_pages=[], limitations=[])
        answers = {
            "deed_01": [ident("stamp_certificate", "IN-XX0001A", 1, "Certificate No. : IN-XX0001A"),
                        ident("registration", "501", 3, "Registration No.501")],
            # A swapped number: never published, listed for review instead.
            "deed_02": [ident("stamp_certificate", "IN-XX0002B", 4, "Certificate No. : IN-XX0002B"),
                        ident("registration", "501", 6, "Registration No.501")],
        }

        def extract(name, numbers):
            return DeedResult.model_validate(dict(identifiers=answers[name], fields=empty_deed(), doubts=[]))

        with tempfile.TemporaryDirectory() as tmp:
            final = finish(Path(tmp), "sample", "fake", PAGES, review, extract)
            saved = json.loads((Path(tmp) / "final_output.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, final)
        self.assertEqual(final["total_deeds"], 2)
        first, second = final["NEW DEED 1"], final["NEW DEED 2"]
        self.assertEqual((first["pages"], first["registration_number"]),
                         (dict(start=1, end=3, count=3), ["501"]))
        self.assertFalse(first["requires_review"])
        self.assertEqual(second["registration_number"], [])
        self.assertIn("registration 501: quote not found on page 6", second["review"])
        self.assertTrue(final["requires_review"])


if __name__ == "__main__":
    unittest.main()
