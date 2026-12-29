"""Offline checks for the OpenAI-only run. Fictional data only, no API calls."""
import os

# Never trace test runs to LangSmith, even when .env turns tracing on. Set
# before the project is imported: .env does not override existing values.
os.environ["LANGSMITH_TRACING"] = "false"
# The tests below were written for 10-page batches with 2 overlap pages.
os.environ["OPENAI_BATCH_SIZE"] = "10"
os.environ["OPENAI_OVERLAP"] = "2"

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from deed_processing.prompts import NEW_DEED_RULES, ROLLING_PROMPT
from deed_processing.schemas import Rolling
from deed_processing.validation import (certificate_conflicts, check_amounts, clean_registrations,
                                     drop_conflict_khasras, printed_amounts,
                                     khasra_conflicts, other_amounts,
                                     real_conflicts)
from deed_processing.pages import windows
from deed_processing.config import batch_settings
from deed_processing.context import carried, empty_fields
from deed_processing.merger import merge_deeds
from deed_processing.pipeline import run_fresh


def deed(number, start, end, certificate):
    fields = empty_fields()
    fields["seller_name"] = [dict(name="FICTIONAL SELLER PVT LTD", represented_by="FICTIONAL DIRECTOR")]
    fields["buyer_name"] = [dict(name="FICTIONAL BUYER", represented_by=None)]
    checklist = dict(stamp_certificate_numbers=[certificate], stamp_front_pages=[start],
                     registration_numbers=[str(500 + number)], deed_title="SALE DEED",
                     execution_clause="This sale deed is made", execution_page=start + 2,
                     execution_date=None)
    return dict(deed_number=number, start_page=start, end_page=end,
                why_new_deed=f"New certificate on page {start}", signals=["STAMP_FRONT"],
                checklist=checklist, fields=fields, conflicts=[], doubts=[])


class Workflow(unittest.TestCase):
    def test_batches_carry_overlap_and_previous_answer_and_last_answer_is_final(self):
        calls = []

        def respond(client, model, instructions, payload, schema):
            calls.append((instructions, payload, schema))
            targets = payload["required_decision_pages"]
            decisions = [dict(page=n, page_type="STAMP_FRONT" if n in (1, 11) else "DEED_BODY",
                              certificate_numbers_on_page=[], registration_numbers_on_page=[],
                              execution_clause_on_page=False, identity_test="sample",
                              relationship="NEW_DEED" if n in (1, 11) else "SAME_DEED",
                              deed_number=1 if n < 11 else 2) for n in targets]
            deeds = [deed(1, 1, 8, "IN-XX0001A")]  # end_page short on purpose
            if targets[0] == 11:
                second = deed(2, 11, 11, "IN-XX0002B")
                second["conflicts"] = [dict(item="khasra_number", values=[dict(value="1/1", page=11),
                                       dict(value="1/2", page=12)], used_value="1/1",
                                       reason="Execution clause value used")]
                second["checklist"]["registration_numbers"] = ["502", "503"]
                deeds.append(second)
            return schema(page_decisions=decisions, deeds=deeds)

        with tempfile.TemporaryDirectory() as temp, patch("deed_processing.pipeline.open_client") as connect, \
                patch("deed_processing.pipeline.request_structured", side_effect=respond):
            source = Path(temp)
            for n in range(1, 13):
                (source/f"page_{n}.txt").write_text(f"fictional page {n} khasra 1/{n - 10}")
            connect.return_value = "offline", MagicMock()
            folder = run_fresh(source, source/"results")
            final = json.loads((folder/"final_output.json").read_text(encoding="utf-8"))
            saved = sorted(p.name for p in folder.iterdir())
            conflicts = json.loads((folder/"conflicts.json").read_text(encoding="utf-8"))

        # Only batch requests: no per-deed or review calls, no check files.
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(c[0] == ROLLING_PROMPT and c[2] is Rolling for c in calls))
        self.assertEqual(saved, ["batch_01.json", "batch_02.json", "conflicts.json", "final_output.json"])
        first, second = calls[0][1], calls[1][1]
        self.assertEqual((first["required_decision_pages"], first["overlap_pages"],
                          first["previous_result"]), (list(range(1, 11)), [], {}))
        self.assertEqual(second["required_decision_pages"], [11, 12])
        self.assertEqual([p["page"] for p in second["overlap_pages"]], [9, 10])
        # The next batch gets the open deed in full and the next number.
        self.assertEqual(second["previous_result"]["open_deed"]["start_page"], 1)
        self.assertEqual((second["previous_result"]["earlier_deeds"],
                          second["previous_result"]["next_deed_number"]), ([], 2))
        self.assertIn("seller_name", second["empty_field_template"])

        self.assertEqual(final["total_deeds"], 2)
        # A deed always runs to the page before the next deed, the last to the end.
        self.assertEqual(final["NEW SALE DEED 1"]["pages"], dict(start=1, end=10, count=10))
        new = final["NEW SALE DEED 2"]
        self.assertEqual(new["pages"], dict(start=11, end=12, count=2))
        self.assertEqual(new["why_new_deed"], "New certificate on page 11")
        self.assertEqual(new["checklist"]["stamp_certificate_numbers"], ["IN-XX0002B"])
        self.assertEqual(new["fields"]["seller_name"],
                         [dict(name="FICTIONAL SELLER PVT LTD", represented_by="FICTIONAL DIRECTOR")])
        # Conflicts go to their own file: the model's list plus a Python flag
        # for two registration numbers. Deed 1 has none, so it is not listed.
        # The count in final_output.json includes both.
        self.assertEqual(new["conflicts"], 2)
        self.assertEqual(list(conflicts["deeds"]), ["NEW SALE DEED 2"])
        self.assertEqual([(c["item"], c["found_by"]) for c in conflicts["deeds"]["NEW SALE DEED 2"]["conflicts"]],
                         [("khasra_number", "model"), ("registration_numbers", "python")])
        self.assertEqual(conflicts["total_conflicts"], 2)


class Resume(unittest.TestCase):
    def answer(self, targets):
        decisions = [dict(page=n, page_type="DEED_BODY", certificate_numbers_on_page=[],
                          registration_numbers_on_page=[], execution_clause_on_page=False,
                          identity_test="sample", relationship="SAME_DEED", deed_number=1)
                     for n in targets]
        return Rolling(page_decisions=decisions, deeds=[deed(1, 1, targets[-1], "IN-XX0001A")])

    def test_resume_sends_only_missing_batches_with_rebuilt_previous_answer(self):
        sent = []

        def respond(client, model, instructions, payload, schema):
            sent.append(payload)
            return self.answer(payload["required_decision_pages"])

        with tempfile.TemporaryDirectory() as temp, patch("deed_processing.pipeline.open_client") as connect, \
                patch("deed_processing.pipeline.request_structured", side_effect=respond):
            source = Path(temp)
            for n in range(1, 26):
                (source/f"page_{n}.txt").write_text(f"fictional page {n}")
            connect.return_value = "offline", MagicMock()
            folder = source/"results"
            folder.mkdir()
            # An interrupted run: only batch_01 was saved.
            (folder/"batch_01.json").write_text(json.dumps(self.answer(list(range(1, 11))).model_dump()))
            run_fresh(source, source/"unused", resume=folder)
            saved = sorted(p.name for p in folder.iterdir())

        self.assertEqual([p["required_decision_pages"][0] for p in sent], [11, 21])
        self.assertEqual(sent[0]["previous_result"]["open_deed"]["end_page"], 10)
        self.assertEqual(saved, ["batch_01.json", "batch_02.json", "batch_03.json",
                                 "conflicts.json", "final_output.json"])

    def test_resume_refuses_batches_from_another_input(self):
        with tempfile.TemporaryDirectory() as temp, patch("deed_processing.pipeline.open_client") as connect:
            source = Path(temp)
            for n in range(1, 26):
                (source/f"page_{n}.txt").write_text(f"fictional page {n}")
            folder = source/"results"
            folder.mkdir()
            # batch_01 decided pages 3-12, which are not the first pages of this input.
            (folder/"batch_01.json").write_text(json.dumps(self.answer(list(range(3, 13))).model_dump()))
            with self.assertRaises(SystemExit):
                run_fresh(source, source/"unused", resume=folder)
            connect.assert_not_called()


class Batches(unittest.TestCase):
    def test_twenty_page_batches_with_three_overlap_cover_every_page_once(self):
        plan = list(windows(list(range(1, 79)), 20, 3))
        self.assertEqual([t[0] for _, t in plan], [1, 21, 41, 61])
        self.assertEqual([o for o, _ in plan][1:], [[18, 19, 20], [38, 39, 40], [58, 59, 60]])
        self.assertEqual(sum(len(t) for _, t in plan), 78)

    def test_settings_come_from_env_and_bad_values_stop(self):
        with patch.dict(os.environ, {"OPENAI_BATCH_SIZE": "20", "OPENAI_OVERLAP": "3"}):
            self.assertEqual(batch_settings(), (20, 3))
        for size, overlap in (("20", "20"), ("3", "1"), ("x", "2")):
            with patch.dict(os.environ, {"OPENAI_BATCH_SIZE": size, "OPENAI_OVERLAP": overlap}):
                with self.assertRaises(SystemExit):
                    batch_settings()


class Merge(unittest.TestCase):
    earlier = [deed(1, 1, 10, "IN-XX0001A"), deed(2, 11, 20, "IN-XX0002B")]

    def test_batch_returns_open_and_new_deed_earlier_deed_kept(self):
        merged = merge_deeds(self.earlier, [deed(2, 11, 25, "IN-XX0002B"), deed(3, 26, 30, "IN-XX0003C")])
        self.assertEqual([(d["deed_number"], d["start_page"], d["end_page"]) for d in merged],
                         [(1, 1, 10), (2, 11, 25), (3, 26, 30)])

    def test_closed_deed_repeated_by_the_model_is_not_rewritten(self):
        changed = deed(1, 1, 10, "IN-XX9999Z")
        merged = merge_deeds(self.earlier, [changed, deed(2, 11, 22, "IN-XX0002B")])
        self.assertEqual(merged[0]["checklist"]["stamp_certificate_numbers"], ["IN-XX0001A"])
        self.assertEqual(merged[1]["end_page"], 22)

    def test_forgotten_open_deed_is_kept_and_numbers_follow_page_order(self):
        merged = merge_deeds(self.earlier, [deed(2, 26, 30, "IN-XX0003C")])  # new deed reusing number 2
        self.assertEqual([(d["deed_number"], d["start_page"]) for d in merged], [(1, 1), (2, 11), (3, 26)])

    def test_next_batch_gets_open_deed_in_full_and_earlier_deeds_short(self):
        sent = carried(self.earlier)
        self.assertEqual(sent["open_deed"], self.earlier[1])
        self.assertEqual(sent["next_deed_number"], 3)
        self.assertEqual(sent["earlier_deeds"], [dict(deed_number=1, start_page=1, end_page=10,
                         stamp_certificate_numbers=["IN-XX0001A"], registration_numbers=["501"])])
        self.assertEqual(carried([]), {})


class Conflicts(unittest.TestCase):
    pages = {3: "land of 2 Bighas 8 Biswas, khasra no. 9//1/min, price Rs. 12,50,000/-",
             4: "Area 2.00 Bigha 8.00 Bishwa; price 1,250,000.00 Rupees; Rs. 1.250.000.00",
             9: "Declaration: khasra no. 9/2 min"}

    def conflict(self, item, values, used):
        return dict(item=item, values=[dict(value=v, page=p) for v, p in values], used_value=used,
                    reason="sample")

    def test_only_real_differences_are_kept(self):
        kept, ignored = real_conflicts([
            self.conflict("bigha", [("2 Bighas", 3), ("2.00 Bigha", 4)], "2"),                   # format only
            self.conflict("consideration_amount", [("Rs. 12,50,000/-", 3), ("1,250,000.00 Rupees", 4),
                                                   ("Rs. 1.250.000.00", 4)], "1250000"),        # format only
            self.conflict("khasra_number", [("9//1/min", 3)], "9//1/min"),                       # one value
            self.conflict("khasra_number", [("9//1/9 min", 3), ("9/2 min", 9)], "9//1/min"),     # p3 invented
            self.conflict("bigha", [("8.00 Bigha", 4)], "2"),                                    # misread row
        ], self.pages)
        self.assertEqual([(k["item"], [v["page"] for v in k["values"]]) for k in kept], [("khasra_number", [9])])
        self.assertEqual([i["reason"] for i in ignored],
                         ["the same value written differently", "the same value written differently",
                          "only one value", "'8.00 Bigha' is not on page 4"])


class AmountWords(unittest.TestCase):
    def conflict(self, *values):
        return dict(item="consideration_amount", used_value="Rs. 12,34,567/-", reason="sample",
                    values=[dict(value=v, page=n) for n, v in enumerate(values, 1)])

    def test_words_that_give_another_number_stay_a_conflict(self):
        kept, ignored = real_conflicts([self.conflict(
            "Rs. 12,34,567/-", "Twelve Lakh Thirty Four Thousand Sixty Seven Only")], None)
        self.assertEqual((len(kept), len(ignored)), (1, 0))

    def test_words_that_give_the_same_number_are_only_format(self):
        for words in ("Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven Only",
                      "12 lakh 34 thousand 567", "बारह लाख चौंतीस हजार पांच सौ सड़सठ रुपये मात्र",
                      "₹ १२,३४,५६७", "Rs. 12,34,567/- (Twelve Lakh only)"):
            kept, ignored = real_conflicts([self.conflict("Rs. 12,34,567/-", words)], None)
            self.assertEqual((len(kept), len(ignored)), (0, 1), words)


class KhasraCheck(unittest.TestCase):
    pages = {
        1: "land measuring 2 Bighas of khasra no. 12//4/1 min (2-0), situated in village X",
        2: "Form-A: khasra no. 12/4/1, situated in village X",            # same, other format
        3: "Form-A: khasra no. 12/5 min, situated in village X",           # different
        4: "R/o House No. 9, Khasra No. 77/1, Some Town",                  # buyer's address
        5: "North: Plot No. 30-B (belongs to a neighbour)",                # boundary
        6: "vide sale deed registered as no. 5, khasra no. 99 was purchased",  # history
        7: "Total area of the plot: 83.61 sqm",                            # an area
        8: "khasra no. 12/5 min, situated in village X",                   # another deed's page
    }

    def test_flags_only_a_different_khasra_on_this_deeds_pages(self):
        found = khasra_conflicts(["12//4/1 min (2-0)"], 1, 7, self.pages, reported=set())
        self.assertEqual([(c["values"][0]["page"], c["values"][0]["value"]) for c in found],
                         [(3, "12/5 min")])
        self.assertEqual(found[0]["found_by"], "python")

    def test_pages_already_reported_by_the_model_are_not_repeated(self):
        self.assertEqual(khasra_conflicts(["12//4/1 min"], 1, 7, self.pages, reported={3}), [])

    def test_the_same_khasra_in_another_deed_is_not_a_conflict(self):
        self.assertEqual(khasra_conflicts(["12/5 min"], 8, 8, self.pages, reported=set()), [])


class KhasraCleanup(unittest.TestCase):
    """Fictional values: a conflicting reading leaves the field, a real second khasra stays."""
    def test_conflicting_reading_is_removed(self):
        deed = dict(fields=dict(khasra_number=["11/2 min", "11/9 min", "40/3 (2-1)"]), doubts=[])
        kept = [dict(item="khasra_number", values=[dict(value="11/2 min", page=3), dict(value="KH NO-11/9 MIN", page=8)],
                     used_value="11/2 min", reason="typo")]
        drop_conflict_khasras(deed, kept)
        self.assertEqual(deed["fields"]["khasra_number"], ["11/2 min", "40/3 (2-1)"])
        self.assertEqual(len(deed["doubts"]), 1)

    def test_no_used_value_changes_nothing(self):
        deed = dict(fields=dict(khasra_number=["11/2", "11/9"]), doubts=[])
        drop_conflict_khasras(deed, [dict(item="khasra_number", values=[dict(value="11/9", page=2)],
                                          used_value=None, reason="")])
        self.assertEqual(deed["fields"]["khasra_number"], ["11/2", "11/9"])


    def test_other_amount_field_is_not_a_conflict(self):
        fields = dict(consideration_amount=500000, selling_price=500000, circle_rate_amount=320000,
                      circle_rate_per_area=dict(amount=1000, unit="sq m"))
        fake = [dict(item="consideration_amount", values=[dict(value="5,00,000", page=2),
                     dict(value="3,20,000", page=4)], used_value="500000", reason="")]
        real = [dict(item="consideration_amount", values=[dict(value="5,00,000", page=2),
                     dict(value="50,000", page=6)], used_value="500000", reason="")]
        ignored = []
        self.assertEqual(other_amounts(fake, ignored, fields), [])
        self.assertEqual(len(ignored), 1)
        self.assertEqual(len(other_amounts(real, [], fields)), 1)


class AmountCheck(unittest.TestCase):
    """Fictional pages: an amount field must be printed on the deed's own pages."""
    pages = {1: "Consideration Price (Rs.) : 45,00,000\n(Forty Five Lakh only)",
             2: "Consideration Amount: 4,500,000.00 Rupees. Circle value Rs. 12,34,567/- Approx.",
             3: "Rs. 9,99,999 belongs to another deed"}

    def test_printed_amounts_in_every_format(self):
        self.assertEqual(printed_amounts(self.pages[1]), {"4500000"})
        self.assertIn("4500000", printed_amounts(self.pages[2]))
        self.assertIn("1234567", printed_amounts(self.pages[2]))
        self.assertIn("3050000", printed_amounts("a sum of Thirty Lakh Fifty Thousand only"))

    def test_printed_amount_is_kept(self):
        fields = dict(selling_price=4500000, consideration_amount=4500000, circle_rate_amount=1234567)
        self.assertEqual(check_amounts(fields, 1, 2, self.pages), ([], []))
        self.assertEqual(fields["selling_price"], 4500000)

    def test_extra_zero_is_corrected_and_noted(self):
        fields = dict(selling_price=45000000, consideration_amount=450000, circle_rate_amount=None)
        doubts, conflicts = check_amounts(fields, 1, 2, self.pages)
        self.assertEqual((fields["selling_price"], fields["consideration_amount"]), (4500000, 4500000))
        self.assertEqual((len(doubts), conflicts), (2, []))

    def test_amount_not_on_this_deeds_pages_is_a_conflict(self):
        fields = dict(selling_price=999999, consideration_amount=None, circle_rate_amount=None)
        doubts, conflicts = check_amounts(fields, 1, 2, self.pages)  # printed only on page 3
        self.assertEqual((doubts, fields["selling_price"]), ([], 999999))
        self.assertEqual([c["item"] for c in conflicts], ["selling_price"])


class CertificateCheck(unittest.TestCase):
    pages = {
        1: "Certificate No. : XY-AB12345678901234Z  Unique Doc. Reference : SUBIN-0001",
        2: "e-stamp XY-AB 1234 5678 9012 34Z was paid",            # same, spaced
        3: "Certificate No. XY-AB12345678991234Z",                  # one character differs
        4: "PAN ABCDE1234F, phone 9876543210",                     # unrelated numbers
        5: "earlier deed stamp XY-AB12345678901235Z",               # another deed's number
    }

    def test_flags_a_one_or_two_character_variant_on_this_deeds_pages(self):
        found = certificate_conflicts(["XY-AB12345678901234Z"], {"XYAB12345678901235Z"}, 1, 5,
                                      self.pages, reported=set())
        self.assertEqual([(c["values"][0]["page"], c["used_value"]) for c in found],
                         [(3, "XY-AB12345678901234Z")])

    def test_pages_already_reported_are_skipped(self):
        self.assertEqual(certificate_conflicts(["XY-AB12345678901234Z"], set(), 1, 4, self.pages,
                                               reported={3}), [])

    def test_registration_numbers_lose_only_thousands_commas(self):
        self.assertEqual(clean_registrations(["7,825", "7825", "1,234/2023", "Book 1 No. 345"]),
                         ["7825", "1234/2023", "Book 1 No. 345"])


class Schema(unittest.TestCase):
    def test_party_needs_name_and_representative(self):
        good = dict(page_decisions=[], deeds=[deed(1, 1, 3, "IN-XX0001A")])
        Rolling.model_validate(good)
        bad = json.loads(json.dumps(good))
        bad["deeds"][0]["fields"]["buyer_name"] = ["FICTIONAL BUYER"]
        with self.assertRaises(ValueError):
            Rolling.model_validate(bad)


class Prompt(unittest.TestCase):
    def test_prompt_keeps_every_block_and_rule(self):
        for text in ("# ROLE", "# BATCH INPUT", "# PAGE EVIDENCE", "# NEW SALE DEED RULES",
                     "# OPENING A NEW DEED", "# CHECKLIST", "# FIELDS", "# SELF-CHECK", "# OUTPUT",
                     "STAMP_FRONT", "DEED_TITLE", "EXECUTION_CLAUSE", "NEW_IDENTIFIER",
                     "NEW_PARTIES", "COVER_SHEET", "SHARED_PAGE", "stamp_certificate_numbers",
                     "registration_numbers", "represented_by", "ONLY the deeds that have a page in this batch",
                     "NEVER return a deed from earlier_deeds", "at least TWO DIFFERENT values",
                     "never drop, convert or total these areas", "Check EVERY page of the deed that restates", "SHORT (2-4 words", "ALWAYS for NEW_DEED or UNCERTAIN",
                     "Do not assume any layout, language, page count", "start EMPTY",
                     "consideration price", "विक्रय पत्र", "CONFLICTS:", "used_value",
                     "these labels are only examples"):
            self.assertIn(text, ROLLING_PROMPT)
        for rule in ("R1", "R2", "R3", "R4", "R5", "R6", "NEVER decide by: parties, land, area, price",
                     "A new certificate alone is not enough"):
            self.assertIn(rule, NEW_DEED_RULES)


class GlmSecondReading(unittest.TestCase):
    """Fictional text: a corrected land number appears once, and only where its place is sure."""

    def use(self, first, second):
        from glm_ocr import config
        from glm_ocr.text_processing import use_second_numbers
        return use_second_numbers(first, second, config.SECOND_READ_WORDS)

    def test_number_is_replaced_and_the_old_one_goes_to_the_note(self):
        first = "Owner of land of khasra no. 11/2/4min, in village A.\nArea of Property: 3,001 Bigha 5.00 Biswa"
        second = "Owner of land of khasra no. 11/2/1min, in village A.\nArea of Property 3.00 Bigha 5.00 Biswa"
        text, notes = self.use(first, second)
        self.assertEqual(text, "Owner of land of khasra no. 11/2/1min, in village A.\n"
                               "Area of Property: 3.00 Bigha 5.00 Biswa")
        self.assertEqual(len(notes), 2)
        self.assertIn("11/2/4 changed to 11/2/1", notes[0])

    def test_line_breaks_may_differ(self):
        text, _ = self.use("the land of khasra\nno. 11/2/4 situated in\nvillage A",
                           "the land of khasra no. 11/2/1 situated in village A")
        self.assertEqual(text, "the land of khasra\nno. 11/2/1 situated in\nvillage A")

    def test_same_reading_changes_nothing(self):
        first = "land of khasra no. 11/2/4min"
        self.assertEqual(self.use(first, first), (first, []))

    def test_uncertain_place_leaves_the_text_and_writes_a_note(self):
        rows = "Plot No. 14/5 Area 10 sq. m\nPlot No. 14/6 Area 10 sq. m"
        missed = "land of khasra no. 10/2, 10/3, 10/4 in village A"  # the first reading lost one number
        for first, second in ((rows, "Plot No. 14/9 Area 10 sq. m"),
                              (missed, "land of khasra no. 10/1, 10/2, 10/3, 10/4 in village A"),
                              ("Area is written elsewhere", "land of khasra no. 11/2/1min"),
                              # the zoomed reading lost a part of the number
                              ("land of khasra no. 11/2/4min in village A", "land of khasra no. 11/2min in village A")):
            text, notes = self.use(first, second)
            self.assertEqual(text, first)
            self.assertEqual(len(notes), 1)
            self.assertIn("not changed", notes[0])

    def test_amounts_and_dates_are_never_replaced(self):
        for first, second in (("plot sold for Rs. 38,50,000 only today", "plot sold for Rs. 58,50,000 only today"),
                              ("plot sold on 12/05/2011 by the vendor", "plot sold on 12/06/2011 by the vendor"),
                              ("the total of Rs. 38,50,000 only", "the total of Rs. 58,50,000 only")):
            self.assertEqual(self.use(first, second)[0], first)

    def test_tidy(self):
        from glm_ocr.text_processing import tidy
        self.assertEqual(tidy("a  \n\n\n\nb "), "a\n\nb")

    def test_page_is_read_twice_but_written_once(self):
        from glm_ocr import pipeline
        first = "land of khasra no. 11/2/4min in village A"
        with patch.object(pipeline, "halves", return_value=["top", "bottom"]), \
             patch.object(pipeline, "recognize", side_effect=[
                 (first, "stop"), ("land of khasra no. 11/2/1min in village A", "stop"), ("", "stop")]):
            text, result, note = pipeline.read_page("page")
        self.assertEqual((text, result), ("land of khasra no. 11/2/1min in village A", "stop"))
        self.assertIn("11/2/4 changed to 11/2/1", note)

    def test_viewer_reads_the_notes_file(self):
        from web_app import page_notes
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(page_notes(Path(folder)), {})
            (Path(folder) / "review.txt").write_text("Page 3: a: b\nPage 12: c\n", encoding="utf-8")
            self.assertEqual(page_notes(Path(folder)), {3: "a: b", 12: "c"})



class GisExport(unittest.TestCase):
    """Fictional deed: GIS records keep printed values and guess nothing."""

    final = {"source": "fictional", "model": "offline", "total_deeds": 1, "NEW SALE DEED 1": {
        "pages": {"start": 1, "end": 9, "count": 9},
        "checklist": {"stamp_certificate_numbers": ["IN-XX0001A"], "registration_numbers": ["501"]},
        "fields": {"seller_name": [{"name": "FICTIONAL SELLER", "represented_by": "A DIRECTOR"}],
                   "buyer_name": [{"name": "FICTIONAL BUYER", "represented_by": None}],
                   "khasra_number": ["11/2 Min (1-4)", "12 & 13 (2-00)", "Khasra No. 14 (100 SQ. YDS.)"],
                   "bigha": 3, "biswa": 4, "sale_deed_date": "2020-01-02",
                   "circle_rate_per_area": {"amount": 100, "unit": "PER ACRE"}, "circle_rate_amount": 50,
                   "selling_price": 70, "consideration_amount": 70, "village": "VILLAGE RAM NAGAR",
                   "property_address": "Land in Village Ram Nagar, Tehsil Narela, New Delhi",
                   "buyer_address": "fictional", "intended_land_use": "Agricultural"},
        "conflicts": 0, "doubts": []}}

    def test_record(self):
        from gis_export.normalize import build, geojson
        d = build(self.final)["deeds"][0]
        self.assertEqual(d["deed_id"], "IN-XX0001A")
        self.assertEqual(d["location"] | {"property_address": None},
                         dict(state="Delhi", district=None, tehsil="Narela", village="Ram Nagar",
                              village_key="ramnagar", property_address=None))
        self.assertEqual([(p["khasra"], p["partial"], p["bigha"], p["biswa"]) for p in d["parcels"]],
                         [("11/2", True, 1, 4), ("12", False, None, None), ("13", False, None, None),
                          ("14", False, None, None)])
        self.assertEqual(d["parcels"][1]["shared_with"], ["13"])
        from gis_export.normalize import parse_khasra
        self.assertEqual(parse_khasra("26//7/1 min", None)[0]["khasra_key"], "26/7/1")
        self.assertEqual(d["parcels"][3]["area_sqm"], 83.61)
        self.assertAlmostEqual(d["area_sold"]["area_sqm"], 3 * 4046.8564224 / 4.8 + 4 * 4046.8564224 / 96, 1)
        self.assertEqual((d["money"]["circle_rate_unit"], d["land_use"], d["review"]["status"]),
                         ("acre", "agricultural", "ok"))
        from gis_export.normalize import rate_unit
        self.assertEqual((rate_unit("Sq. Mtrs."), rate_unit("per 96 Biswas")), ("sq_m", None))
        feature = geojson(build(self.final))["features"][0]
        self.assertIsNone(feature["geometry"])
        self.assertNotIn("FICTIONAL BUYER", json.dumps(feature))  # no names on the map layer

    def test_unknown_state_gives_no_area(self):
        from gis_export.normalize import build
        final = json.loads(json.dumps(self.final))
        final["NEW SALE DEED 1"]["fields"]["property_address"] = "Land in Village Ram Nagar"
        final["NEW SALE DEED 1"]["fields"]["village"] = "Ram Nagar"
        d = build(final)["deeds"][0]
        self.assertEqual((d["location"]["state"], d["area_sold"]["area_sqm"], d["parcels"][0]["area_sqm"]),
                         (None, None, None))

    def test_database_rows(self):
        """Two tables: one sale_deeds row per deed, one conflicts row per value (no database needed)."""
        from gis_export.database import COLUMNS, conflict_rows, deed_row
        from gis_export.normalize import build
        d = build(self.final)["deeds"][0]
        row = dict(zip(COLUMNS, deed_row(d)))
        self.assertEqual(len(deed_row(d)), len(COLUMNS))
        self.assertEqual((row["seller_name"], row["seller_represented_by"], row["buyer_name"]),
                         (["FICTIONAL SELLER"], ["A DIRECTOR"], ["FICTIONAL BUYER"]))
        self.assertEqual(row["khasra_number"], ["11/2 Min (1-4)", "12 & 13 (2-00)", "Khasra No. 14 (100 SQ. YDS.)"])
        self.assertEqual((row["circle_rate_amount_per_area"], row["circle_rate_unit"], row["sale_deed_date"]),
                         (100, "PER ACRE", "2020-01-02"))
        report = {"deeds": {"NEW SALE DEED 1": {"conflicts": [{
            "item": "consideration_amount", "values": [{"value": "70", "page": 2}, {"value": "700", "page": 5}],
            "used_value": 70, "reason": "fictional", "found_by": "model"}]}}}
        rows = conflict_rows(d, report)
        self.assertEqual([(r[3], r[4], r[5], r[6]) for r in rows],
                         [("consideration_amount", "70", 2, "70"), ("consideration_amount", "700", 5, "70")])
        self.assertEqual(conflict_rows(d, None), [])


if __name__ == "__main__":
    unittest.main()
