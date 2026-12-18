"""Offline fixtures only. No network, key or real deed required."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI
from pydantic import ValidationError

from deed_processing.client import make_client
from deed_processing.pipeline import run
from deed_processing.schemas import Batch, Claim, Deed, empty_deed
from deed_processing.transactions import supported


def decision(n, relationship="SAME_DEED", claims=(), review=()):
    return dict(page=n, relationship=relationship, reason="synthetic",
                quote=f"Page {n}", review=list(review), claims=list(claims))


def claim(field, value, quote):
    return dict(field=field, value=value, quote=quote)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


class PipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)
        self.folder = self.source/"result"

    def pages(self, count):
        for n in range(1, count+1):
            (self.source/f"page_{n:03}.txt").write_text(
                f"Page {n} Seller Alpha Buyer Beta Land 100 Address West", encoding="utf8")

    def process(self, fn, resume=False):
        return run(self.source, self.folder, "synthetic", fn, resume)

    def test_batches_and_isolation(self):
        self.pages(24)
        calls = []

        def mock(payload):
            calls.append(payload)
            results = []
            for p in payload["targets"]:
                n = p["page"]
                claims = []
                if n in (1,11):
                    claims.append(claim("seller_name","Alpha","Seller Alpha"))
                if n == 13:
                    claims.append(claim("buyer_name","Beta","Buyer Beta"))
                results.append(decision(n, "NEW_DEED" if n in (1,13) else "SAME_DEED", claims))
            return {"decisions":results}

        self.process(mock)
        self.assertEqual([len(p["targets"]) for p in calls], [10,10,4])
        self.assertEqual([[x["page"] for x in p["previous_pages"]] for p in calls],
                         [[],[8,9,10],[18,19,20]])
        self.assertEqual(calls[1]["active_json"]["fields"]["seller_name"], ["Alpha"])
        self.assertEqual(calls[2]["active_json"]["fields"]["seller_name"], [])
        a,b = read(self.folder/"gis_ready.json")
        self.assertEqual(a, dict(empty_deed(), seller_name=["Alpha"]))
        self.assertEqual(b, dict(empty_deed(), buyer_name=["Beta"]))
        self.assertEqual(read(self.folder/"final/deed_02.json"), b)

    def test_resume_and_changed_input(self):
        self.pages(11)
        def mock(payload):
            if len(payload["targets"]) == 1:
                raise TimeoutError
            return {"decisions":[decision(i, "NEW_DEED" if i==1 else "SAME_DEED") for i in range(1,11)]}
        with self.assertRaises(TimeoutError):
            self.process(mock)
        self.process(lambda p: {"decisions":[decision(11)]}, True)
        self.process(lambda p:self.fail("No repeat request expected"), True)
        (self.source/"page_001.txt").write_text("changed")
        with self.assertRaises(ValueError):
            self.process(mock,True)

    def test_unsupported_fields_never_leak(self):
        self.pages(1)
        def mock(p):
            claims = [claim("seller_name","Invented","Seller Alpha"),claim("selling_price",999,"Land 100")]
            return {"decisions":[decision(1,"NEW_DEED",claims)]}
        self.process(mock)
        self.assertEqual(read(self.folder/"gis_ready.json"),[empty_deed()])
        self.assertTrue(read(self.folder/"deeds_split.json")["requires_review"])

    def test_uncertain_and_following_hold(self):
        self.pages(4)
        rows = [decision(1,"NEW_DEED"),decision(2,"UNCERTAIN"),decision(3),decision(4,"NEW_DEED")]
        self.process(lambda p: {"decisions":[rows[t["page"]-1] for t in p["targets"]]})
        self.assertEqual(read(self.folder/"deeds_split.json")["unassigned_pages"],[2,3])

    def test_selective_verification(self):
        self.pages(3)
        def mock(p):
            if p["mode"] == "verify":
                self.assertEqual([x["page"] for x in p["targets"]],[2])
                return {"decisions":[decision(2,"NEW_DEED")]}
            return {"decisions":[decision(1,"NEW_DEED"),decision(2,review=["check"]),decision(3)]}
        self.process(mock)
        self.assertEqual(read(self.folder/"deeds_split.json")["deeds"][1]["assigned_pages"],[2,3])

    def test_conflicting_scalar(self):
        self.pages(2)
        rows = [decision(i,"NEW_DEED" if i==1 else "SAME_DEED",
                         [claim("property_address",s,s)]) for i,s in [(1,"West"),(2,"Address West")]]
        self.process(lambda p: {"decisions":rows})
        self.assertIsNone(read(self.folder/"gis_ready.json")[0]["property_address"])
        self.assertTrue(read(self.folder/"deeds_split.json")["requires_review"])

    def test_invalid_coverage(self):
        self.pages(2)
        with self.assertRaises(ValueError):
            self.process(lambda p: {"decisions":[decision(1),decision(1)]})
        self.assertEqual(read(self.folder/"checkpoint.json")["decisions"],[])

    def test_sparse_verification_ignores_context_and_restores_order(self):
        self.pages(4)
        rows = [decision(1,"NEW_DEED",review=["check"]),decision(2),
                decision(3,review=["check"]),decision(4)]
        def mock(p):
            if p["mode"] == "joint":
                return {"decisions":rows[::-1]}
            self.assertEqual(p["required_decision_pages"],[1,3])
            self.assertEqual([x["page"] for x in p["prior_decisions"]],[1,3])
            return {"decisions":[decision(3),decision(2,"NEW_DEED"),decision(1,"NEW_DEED")]}
        self.process(mock)
        state = read(self.folder/"checkpoint.json")
        self.assertEqual(state["verified"],[1,3])
        self.assertEqual(state["coverage_diagnostics"][-1]["extra"],[2])
        self.assertEqual(read(self.folder/"deeds_split.json")["total_detected_deeds"],1)

    def test_partial_verification_only_resumes_missing_and_duplicate_targets(self):
        self.pages(3)
        def mock(p):
            if p["mode"] == "joint":
                return {"decisions":[decision(n,"NEW_DEED",review=["check"]) for n in [1,2,3]]}
            return {"decisions":[decision(2),decision(2,"NEW_DEED"),decision(1,"NEW_DEED")]}
        self.process(mock)
        state = read(self.folder/"checkpoint.json")
        self.assertEqual(state["verified"],[1])
        self.assertEqual(state["coverage_diagnostics"][0]["duplicates"],[2])
        self.assertEqual(state["coverage_diagnostics"][0]["missing"],[3])
        self.assertFalse((self.folder/"gis_ready.json").exists())
        def finish(p):
            self.assertEqual(p["mode"],"verify")
            self.assertEqual(p["required_decision_pages"],[2,3])
            return {"decisions":[decision(2),decision(3)]}
        self.process(finish,True)
        self.assertEqual(read(self.folder/"deeds_split.json")["total_detected_deeds"],1)

    def test_gap_breaks_active_deed(self):
        self.pages(3)
        (self.source/"page_002.txt").unlink()
        rows = {1:decision(1,"NEW_DEED"),3:decision(3)}
        self.process(lambda p: {"decisions":[rows[t["page"]] for t in p["targets"]]})
        summary = read(self.folder/"deeds_split.json")
        self.assertEqual(summary["missing_pages"],[2])
        self.assertEqual(summary["unassigned_pages"],[3])

    def test_bad_ocr_cannot_start(self):
        self.pages(1)
        (self.source/"page_001.txt").write_text("[UNRELIABLE OCR] Page 1")
        self.process(lambda p: {"decisions":[decision(1,"NEW_DEED")]})
        self.assertEqual(read(self.folder/"gis_ready.json"),[])

    def test_dropped_evidence_flagged(self):
        self.pages(1)
        def mock(p):
            if p["mode"] == "verify":
                return {"decisions":[decision(1,"NEW_DEED")]}
            return {"decisions":[decision(1,"NEW_DEED",[claim("seller_name","Alpha","Seller Alpha")],["verify"])]}
        self.process(mock)
        self.assertIn("removed",read(self.folder/"split_review.json")["issues"]["1"][0])

    def test_strict_output_template(self):
        template = Path(__file__).resolve().parents[1]/"deed_processing"/"deed_template.json"
        self.assertEqual(empty_deed(),read(template))

    def test_partial_start_keeps_context_but_is_not_final(self):
        from deed_processing.transactions import context
        from deed_processing.pipeline import export
        text = "These are eight consecutive words from the original document here"
        pages = {1:text, 2:"Page 2"}
        start = decision(1,"NEW_DEED")
        start["quote"] = text + " ... omitted material"
        rows = Batch.model_validate({"decisions":[start,decision(2)]}).decisions
        self.assertTrue(context(rows,pages)["provisional"])
        self.folder.mkdir()
        export(self.folder,pages,rows,"test")
        self.assertEqual(read(self.folder/"gis_ready.json"),[])
        self.assertEqual(len(read(self.folder/"provisional.json")),1)

    def test_dates_and_inr(self):
        for field,value,quote in [("sale_deed_date","2025-02-01","01/02/2025"),
                                  ("circle_rate_per_area.amount",350000,"INR 3,50,000")]:
            self.assertTrue(supported(Claim(**claim(field,value,quote)),quote))

    def test_extra_keys_rejected(self):
        with self.assertRaises(ValidationError):
            Deed.model_validate(dict(empty_deed(),id=1))

    def test_only_model_can_start_deeds(self):
        self.pages(4)
        self.folder.mkdir()
        (self.folder/"range_review.json").write_text('{"ranges":[{"start":1,"end":4}]}')
        from deed_processing.pipeline import read_pages, export
        rows = [decision(1,"NEW_DEED"), decision(2), decision(3,"NEW_DEED"), decision(4)]
        export(self.folder,read_pages(self.source),Batch.model_validate({"decisions":rows}).decisions,"test")
        report = read(self.folder/"deeds_split.json")
        self.assertEqual([d["assigned_pages"] for d in report["deeds"]], [[1,2],[3,4]])
        self.assertTrue(all(d["boundary_source"] == "model" for d in report["deeds"]))

    def test_sdk_offline(self):
        def handle(request):
            body = json.loads(request.content)
            self.assertEqual(request.url.path,"/v1/responses")
            self.assertFalse(body["store"])
            self.assertTrue(body["text"]["format"]["strict"])
            text = json.dumps({"decisions":[decision(1,"NEW_DEED")]})
            return httpx.Response(200,json=dict(id="resp_mock",object="response",created_at=1,
                status="completed",model="mock",output=[dict(id="msg_mock",type="message",
                status="completed",role="assistant",content=[dict(type="output_text",text=text,annotations=[])])]))
        with OpenAI(api_key="synthetic",http_client=httpx.Client(transport=httpx.MockTransport(handle))) as fake:
            with patch.dict(os.environ,OPENAI_API_KEY="synthetic"), patch("deed_processing.client.OpenAI",return_value=fake):
                _,request = make_client()
                self.assertIsInstance(request({"targets":[{"page":1,"ocr":"Page 1"}]}),Batch)


if __name__ == "__main__":
    unittest.main()
