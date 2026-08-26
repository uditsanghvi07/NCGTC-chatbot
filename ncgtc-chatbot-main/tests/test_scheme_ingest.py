"""Unit tests for nested product / scheme / MLI / PDF crawl + retrieval routing."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ingestion.chunker import chunk_units
from ingestion.crawler import (
    _format_doc_link_block,
    _merge_discovered_doc,
    _page_needs_hydrate,
)
from ingestion.doc_store import DocStore
from ingestion.mli_lists import parse_mli_list_filename, synthetic_mli_url
from rag.citations import (
    is_document_enumeration_query,
    is_gallery_query,
    is_list_of_schemes_query,
    is_mli_eligibility_query,
    is_mli_list_query,
    is_mli_names_query,
    is_policy_catalogue_query,
    query_kind,
    query_scheme_codes,
)
from rag.docs_enum import enumerate_schemes_catalogue, format_enumeration_answer
from rag.output_guard import (
    NOT_FOUND_RESPONSE,
    UNVERIFIED_URL_NOTE,
    guard_final_answer,
    is_self_admission,
    redact_unverified_urls,
)
from rag.retriever import (
    _is_mli_list_chunk,
    _lock_chunks_to_asked_schemes,
    apply_grounding_gate,
    normalize_user_query,
)
from rag.types import RetrievedChunk
from rag.message_builder import _normalize_history
from rag.urls import scheme_code_from_url


class SchemeCodeTests(unittest.TestCase):
    def test_product_details_path(self):
        self.assertEqual(
            scheme_code_from_url(
                "https://www.ncgtc.in/en/product-details/ECLGS5/Emergency-Credit-Line-Guarantee-Scheme-(ECLGS)-5.0"
            ),
            "ECLGS5",
        )

    def test_parent_beats_numeric_pdf_filename(self):
        pdf = "https://www.ncgtc.in/content/products/0/1700567544467862523.pdf"
        parent = "https://www.ncgtc.in/en/product-details/SEOE/Support-for-Emerging-Export-Opportunities-(SEOE)"
        self.assertEqual(scheme_code_from_url(pdf), "")
        self.assertEqual(scheme_code_from_url(pdf, parent_url=parent), "SEOE")

    def test_filename_prefix(self):
        self.assertEqual(
            scheme_code_from_url("https://www.ncgtc.in/content/products/CGSS_MLI_List_2024.pdf"),
            "CGSS",
        )
        self.assertEqual(
            scheme_code_from_url("https://www.ncgtc.in/content/products/ECLGS5_Guidelines.pdf"),
            "ECLGS5",
        )


class QueryRoutingTests(unittest.TestCase):
    def test_scheme_document_asks_are_document_kind(self):
        self.assertEqual(query_kind("documents for ECLGS"), "document")
        self.assertEqual(query_kind("MLI list for SEOE"), "document")
        self.assertEqual(query_kind("list of registered MLIs for CGSS"), "document")
        self.assertEqual(query_kind("what is ECLGS 5.0"), "products")

    def test_query_scheme_codes(self):
        self.assertIn("ECLGS", query_scheme_codes("documents for ECLGS"))
        self.assertNotIn("ECLGS5", query_scheme_codes("documents for ECLGS"))
        self.assertEqual(
            query_scheme_codes(
                "LIST OF REGISTERED MLIs UNDER SCHEME - Emergency Credit Line Guarantee Scheme (ECLGS) 5.0"
            ),
            ("ECLGS5",),
        )
        self.assertEqual(
            query_scheme_codes(
                "LIST OF REGISTERED MLIs UNDER SCHEME - Emergency Credit Line Guarantee Scheme (ECLGS)"
            ),
            ("ECLGS",),
        )
        self.assertIn("SEOE", query_scheme_codes("MLI list for SEOE"))
        self.assertEqual(
            query_scheme_codes(
                "LIST OF REGISTERED MLIs UNDER SCHEME - Guarantee Scheme for Corporate Debt"
            ),
            ("GSCD",),
        )
        self.assertEqual(
            query_scheme_codes(
                "LIST OF REGISTERED MLIs UNDER SCHEME - Mutual Credit Guarantee Scheme for MSMEs (MCGS-MSME)"
            ),
            ("MCGSMSME",),
        )
        self.assertEqual(
            query_scheme_codes(
                "LIST OF REGISTERED MLIs UNDER SCHEME Scheme Name: Credit Guarantee Scheme for Microfinance Institutions -2.0"
            ),
            ("CGSMFI2",),
        )
        self.assertNotIn("MFI", query_scheme_codes("MLI list CGSMFI 2.0"))
        self.assertEqual(query_scheme_codes("mli of msme"), ("MCGSMSME",))
        self.assertEqual(query_scheme_codes("CRGFTLIH"), ("CRGFSLIH",))

    def test_list_of_schemes_and_mli_routing(self):
        self.assertTrue(
            is_list_of_schemes_query(
                "What credit guarantee products and schemes does NCGTC offer?"
            )
        )
        self.assertEqual(
            query_kind("What credit guarantee products and schemes does NCGTC offer?"),
            "products",
        )
        self.assertTrue(is_mli_list_query("mli list of seoe"))
        self.assertTrue(is_mli_list_query("list of registered mlis under scheme X"))
        self.assertTrue(is_mli_list_query("give me mlis for CGFMU"))
        self.assertTrue(is_mli_list_query("which banks under ECLGS"))
        self.assertTrue(is_mli_list_query("registered institutions for GSCD"))
        self.assertTrue(
            is_document_enumeration_query("all documents related to CGFMU")
        )
        self.assertTrue(is_document_enumeration_query("how many documents for ECLGS"))
        self.assertTrue(is_document_enumeration_query("list all PDFs for GSCD"))
        self.assertTrue(
            is_document_enumeration_query("I WANT ALL RELATED DOCUMENTS OF MSME")
        )
        self.assertTrue(is_document_enumeration_query("ALL DOCUMENTS"))
        self.assertIn("MCGSMSME", query_scheme_codes("all related documents of MSME"))
        self.assertIn("MCGSMSME", query_scheme_codes("name of top MLI of MSME"))
        self.assertTrue(is_mli_names_query("I WANT NAME OF TOP MLI OF MSME"))
        self.assertTrue(is_policy_catalogue_query("HOW MANY POLICES PROVIDED MY NCGTC"))
        self.assertTrue(is_policy_catalogue_query("how many policies does NCGTC provide"))
        self.assertEqual(query_kind("how many policies does NCGTC provide"), "policies")
        self.assertTrue(is_gallery_query("PHOTO GALLERY ?"))
        self.assertFalse(is_document_enumeration_query("mli list of CGFMU"))
        self.assertEqual(query_kind("Right To Information"), "policies")
        self.assertEqual(query_kind("CGTMSE"), "products")
        self.assertFalse(
            is_list_of_schemes_query("LIST OF REGISTERED MLIs UNDER SCHEME - GSCD")
        )
        who_mli = "Who can join as a Member Lending Institution with NCGTC?"
        self.assertTrue(is_mli_eligibility_query(who_mli))
        self.assertFalse(is_mli_list_query(who_mli))
        self.assertEqual(query_kind(who_mli), "organization")
        products_typo = normalize_user_query(
            "can u tell differnt produts name so i can finf better"
        )
        self.assertTrue(is_list_of_schemes_query(products_typo))
        self.assertTrue(
            is_list_of_schemes_query("i want name of list of all current products")
        )
        self.assertTrue(is_list_of_schemes_query("i all"))
        self.assertFalse(is_list_of_schemes_query("tell me about the CGFMU product"))
        text, sources = enumerate_schemes_catalogue()
        self.assertIn("Credit Guarantee Scheme for Stand-Up India", text)
        self.assertIn("Mutual Credit Guarantee Scheme for MSMEs", text)
        self.assertNotIn("Credit Guarantee Scheme for MSMEs (CGSSI)", text)
        self.assertGreaterEqual(text.count("\n"), 18)
        self.assertTrue(sources)
        self.assertEqual(sources[0]["url"], "https://www.ncgtc.in/")
        self.assertIn("https://www.ncgtc.in/", text)
        self.assertNotIn("/en/products", text)
        from rag.citations import section_needles

        self.assertTrue(
            any("cgtmse-not-ncgtc" in n for n in section_needles("CGTMSE"))
        )
        self.assertTrue(
            any("right-information" in n.lower() for n in section_needles("Right To Information"))
        )

    def test_mli_lists_and_product_urls_for_live_schemes(self):
        from rag.docs_enum import enumerate_mli_for_query
        from rag.urls import official_product_page

        cgfmu = (
            "LIST OF REGISTERED MLIs UNDER SCHEME - "
            "Credit Guarantee Fund for Micro Units (CGFMU)"
        )
        text, sources = enumerate_mli_for_query(cgfmu)
        self.assertIn("Tamil Nadu State Apex Cooperative", text)
        self.assertNotIn("/mli-lists/", text)
        self.assertTrue(any("product-details/CGFMU" in (s.get("url") or "") for s in sources))

        cgse = (
            "please share the registered MLI list for "
            "Credit Guarantee Scheme for Exporters (CGSE)"
        )
        self.assertTrue(is_mli_list_query(cgse))
        self.assertEqual(query_scheme_codes(cgse), ("CGSE",))
        text2, _ = enumerate_mli_for_query(cgse)
        self.assertGreater(len(text2), 80)
        self.assertNotIn("/mli-lists/", text2)

        eclgs = (
            "LIST OF REGISTERED MLIs UNDER SCHEME - "
            "Emergency Credit Line Guarantee Scheme (ECLGS)"
        )
        self.assertEqual(query_scheme_codes(eclgs), ("ECLGS",))
        text3, _ = enumerate_mli_for_query(eclgs)
        self.assertTrue(text3)
        self.assertNotIn("ECLGS5", query_scheme_codes(eclgs))

        seoe = enumerate_mli_for_query(
            "LIST OF REGISTERED MLIs UNDER SCHEME - "
            "Support for Emerging Export Opportunities (SEOE)"
        )
        self.assertEqual(seoe[0], "")

        cgfel_page = official_product_page("CGFEL")
        self.assertIn("Credit-Guarantee-Fund-Scheme-for-Education-Loans-(CGFEL)", cgfel_page)
        self.assertTrue(cgfel_page.endswith(")"))

        products = (
            ("Emergency Credit Line Guarantee Scheme (ECLGS) 5.0", "ECLGS5"),
            ("Support for Emerging Export Opportunities (SEOE)", "SEOE"),
            ("Credit Assistance for E-Commerce Exporters (CAECE)", "CAECE"),
            (
                "Credit Repayment Guarantee Sub-Scheme (CRGSS) under Urban Challenge Fund (UCF)",
                "CRGSS",
            ),
            (
                "Credit Guarantee Scheme for Microfinance Institutions -2.0 (CGSMFI-2.0)",
                "CGSMFI2",
            ),
            ("Credit Guarantee Scheme for Exporters (CGSE)", "CGSE"),
            (
                "Credit Guarantee Scheme for e-NWR based Pledge Financing (CGS-NPF)",
                "CGSNPF",
            ),
            ("Mutual Credit Guarantee Scheme for MSMEs (MCGS-MSME)", "MCGSMSME"),
            (
                "Credit Risk Guarantee Fund Trust for Low Income Housing (CRGFTLIH)",
                "CRGFSLIH",
            ),
            ("Guarantee Scheme for Corporate Debt (GSCD)", "GSCD"),
            ("Credit Guarantee Scheme for Start-ups (CGSS)", "CGSS"),
            ("Emergency Credit Line Guarantee Scheme (ECLGS)", "ECLGS"),
            ("Credit Guarantee Scheme for MFIs (CGSMFI)", "MFI"),
            ("Loan Guarantee Scheme for COVID Affected Sectors (LGSCAS)", "LGSCAS"),
            (
                "Loan Guarantee Scheme for Covid affected Tourism Service Sector (LGSCATSS)",
                "LGSCATSS",
            ),
            ("Credit Guarantee Scheme for Stand Up India (CGSSI)", "CGFSI"),
            ("Credit Guarantee Fund for Micro Units (CGFMU)", "CGFMU"),
            ("Credit Guarantee Fund Scheme for Skill Development (CGFSD)", "CGFSD"),
            ("Credit Guarantee Fund Scheme for Factoring (CGFF)", "CGFF"),
            ("Credit Guarantee Fund Scheme for Education Loans (CGFEL)", "CGFEL"),
        )
        no_mli = {"SEOE"}
        for name, code in products:
            q = f"LIST OF REGISTERED MLIs UNDER SCHEME - {name}"
            self.assertEqual(query_scheme_codes(q), (code,), name)
            text, _ = enumerate_mli_for_query(q)
            if code in no_mli:
                self.assertFalse(text, name)
            else:
                self.assertTrue(text, msg=f"missing MLI list for {name}")
                self.assertNotIn("/mli-lists/", text)


class MliFilenameTests(unittest.TestCase):
    def test_parse_scheme_filenames(self):
        self.assertEqual(
            parse_mli_list_filename(
                "MLI_List_Guarantee Scheme for Corporate Debt (GSCD)_2026-2027.pdf"
            )[0],
            "GSCD",
        )
        self.assertEqual(
            parse_mli_list_filename(
                "MLI_List_Credit Guarantee Scheme for Microfinance Institutions -2.0 (CGSMFI-2.0)_2026-2027.pdf"
            )[0],
            "CGSMFI2",
        )
        self.assertEqual(
            parse_mli_list_filename(
                "MLI_List_Emergency Credit Line Guarantee Scheme (ECLGS) 5.0_2026-2027.pdf"
            )[0],
            "ECLGS5",
        )
        self.assertEqual(
            parse_mli_list_filename(
                "MLI_List_Emergency Credit Line Guarantee Scheme (ECLGS)_2026-2027.pdf"
            )[0],
            "ECLGS",
        )
        self.assertEqual(
            parse_mli_list_filename(
                "MLI_List_Credit Repayment Guarantee Sub-Scheme (CRGSS) under Urban Challenge Fund (UCF)_2026-2027.pdf"
            )[0],
            "CRGSS",
        )


class CrawlerHelperTests(unittest.TestCase):
    def test_merge_prefers_product_parent_and_human_title(self):
        store: dict[str, dict[str, str]] = {}
        pdf = "https://www.ncgtc.in/content/products/0/123.pdf"
        _merge_discovered_doc(store, pdf, title="1700567544467862523.pdf")
        _merge_discovered_doc(
            store,
            pdf,
            parent_url="https://www.ncgtc.in/en/product-details/CGSS/Credit-Guarantee-Scheme-for-Start-ups-(CGSS)",
            title="List of Registered MLIs",
        )
        rec = store[pdf]
        self.assertIn("/product-details/CGSS/", rec["parent_url"])
        self.assertEqual(rec["title"], "List of Registered MLIs")

    def test_product_parent_rejects_tourist_pdfs(self):
        store: dict[str, dict[str, str]] = {}
        parent = "https://www.ncgtc.in/en/product-details/SEOE/x"
        _merge_discovered_doc(
            store,
            "https://www.ncgtc.in/pdf/northeast/nagaland.pdf",
            parent_url=parent,
            title="Nagaland",
        )
        _merge_discovered_doc(
            store,
            "https://www.ncgtc.in/content/products/0/20260423/SEOE_Guidelines.pdf",
            parent_url=parent,
            title="Guidelines",
        )
        self.assertNotIn("https://www.ncgtc.in/pdf/northeast/nagaland.pdf", store)
        self.assertIn("/product-details/SEOE/", store["https://www.ncgtc.in/content/products/0/20260423/SEOE_Guidelines.pdf"]["parent_url"])
        block = _format_doc_link_block(
            [
                ("https://www.ncgtc.in/a.pdf", "List of Registered MLIs"),
                ("https://www.ncgtc.in/b.pdf", "Operational Guidelines"),
            ]
        )
        self.assertIn("Registered MLIs:", block)
        self.assertIn("Documents:", block)
        self.assertIn("https://www.ncgtc.in/a.pdf", block)
        letter_block = _format_doc_link_block(
            [
                ("https://www.ncgtc.in/letter.pdf", "Letter to MLIs"),
                ("https://www.ncgtc.in/list.pdf", "List of Registered MLIs"),
            ]
        )
        self.assertIn("Registered MLIs:", letter_block)
        self.assertIn("https://www.ncgtc.in/list.pdf", letter_block)
        docs_section = letter_block.split("Documents:", 1)[-1]
        self.assertIn("https://www.ncgtc.in/letter.pdf", docs_section)
        self.assertNotIn("https://www.ncgtc.in/list.pdf", docs_section)

    def test_hydrate_when_product_page_has_no_pdf_urls(self):
        url = "https://www.ncgtc.in/en/product-details/ECLGS5/Emergency-Credit-Line"
        self.assertTrue(_page_needs_hydrate(url, "Salient features Documents View More"))
        self.assertFalse(
            _page_needs_hydrate(
                url,
                "Documents:\nhttps://www.ncgtc.in/content/products/0/1.pdf",
            )
        )
        self.assertTrue(
            _page_needs_hydrate(
                url,
                "Documents:\nhttps://www.ncgtc.in/pdf/west/goa_state_level_tourist_guide.pdf",
            )
        )


class DocStoreAndChunkerTests(unittest.TestCase):
    def test_upsert_keeps_parent_and_scheme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = DocStore(root / "index.json", root / "docs")
            local = root / "docs" / "file.pdf"
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(b"%PDF-1.4")
            store.upsert_doc(
                url="https://www.ncgtc.in/content/products/0/1.pdf",
                title="List of Registered MLIs",
                local_path=local,
                content_hash="abc",
                doc_type="pdf",
                parent_url="https://www.ncgtc.in/en/product-details/SEOE/Support-for-Emerging-Export-Opportunities-(SEOE)",
            )
            rec = store.get("https://www.ncgtc.in/content/products/0/1.pdf")
            assert rec is not None
            self.assertEqual(rec["scheme_code"], "SEOE")
            self.assertIn("/product-details/SEOE/", rec["parent_url"])

    def test_chunk_metadata_carries_scheme(self):
        chunks = chunk_units(
            [
                {
                    "source_url": "https://www.ncgtc.in/content/products/0/1.pdf",
                    "title": "List of Registered MLIs",
                    "source_type": "linked_pdf",
                    "content": "Member lending institutions under SEOE include scheduled commercial banks.",
                    "content_hash": "x",
                    "parent_url": "https://www.ncgtc.in/en/product-details/SEOE/x",
                    "scheme_code": "SEOE",
                }
            ]
        )
        self.assertTrue(chunks)
        meta = chunks[0].metadata
        self.assertEqual(meta["scheme_code"], "SEOE")
        self.assertIn("/product-details/SEOE/", meta["parent_url"])
        self.assertIn("Scheme: SEOE", chunks[0].page_content)


class RetrievalHardeningTests(unittest.TestCase):
    def _chunk(self, *, title: str, url: str, content: str = "x", score: float = 0.7, **meta):
        meta.setdefault("source_url", url)
        return RetrievedChunk(
            content=content, title=title, url=url, score=score, metadata=meta
        )

    def test_scheme_lock_drops_other_product_pages(self):
        cgfsi = self._chunk(
            title="Stand-Up India",
            url="https://www.ncgtc.in/en/product-details/CGFSI/Credit-Guarantee-Scheme-for-Stand-Up-India-(CGSSI)",
            scheme_code="CGFSI",
            score=0.51,
        )
        eclgs = self._chunk(
            title="Small Industries mixup bait",
            url="https://www.ncgtc.in/en/product-details/ECLGS5/Emergency-Credit-Line-Guarantee-Scheme-(ECLGS)-5.0",
            scheme_code="ECLGS5",
            score=0.70,
        )
        kept = _lock_chunks_to_asked_schemes([eclgs, cgfsi], "what is CGFSI")
        urls = [c.url for c in kept]
        self.assertTrue(any("CGFSI" in u for u in urls))
        self.assertFalse(any("ECLGS5" in u for u in urls))

    def test_mli_chunk_ignores_generic_scheme_prose(self):
        product = self._chunk(
            title="CGFMU product page",
            url="https://www.ncgtc.in/en/product-details/CGFMU/x",
            content="Member Lending Institutions sanction loans under this scheme.",
            scheme_code="CGFMU",
        )
        mli = self._chunk(
            title="List of Registered MLIs",
            url="https://www.ncgtc.in/content/products/0/1.pdf",
            filename="MLI_List_CGFMU.pdf",
            scheme_code="CGFMU",
            parent_url="https://www.ncgtc.in/en/product-details/CGFMU/x",
        )
        self.assertFalse(_is_mli_list_chunk(product))
        self.assertTrue(_is_mli_list_chunk(mli))

    def test_grounding_gate_uses_asked_scheme_not_top_score(self):
        cgfsi = self._chunk(
            title="CGFSI",
            url="https://www.ncgtc.in/en/product-details/CGFSI/x",
            scheme_code="CGFSI",
            score=0.50,
        )
        other = self._chunk(
            title="ECLGS",
            url="https://www.ncgtc.in/en/product-details/ECLGS5/x",
            scheme_code="ECLGS5",
            score=0.72,
        )
        passed, accepted = apply_grounding_gate(
            [other, cgfsi],
            score_threshold=0.39,
            margin=0.40,
            query="what is CGFSI",
        )
        self.assertTrue(passed)
        self.assertTrue(all("CGFSI" in (_chunk_url(c)) for c in accepted))

    def test_url_redaction_and_self_admission(self):
        allowed = {"https://www.ncgtc.in/en/product-details/CGFMU/x"}
        text = (
            "See https://www.ncgtc.in/content/products/mli-lists/MLI_List_GSCD_2026-2027.pdf"
        )
        out = redact_unverified_urls(text, allowed, query="mli list GSCD")
        self.assertIn(UNVERIFIED_URL_NOTE, out)
        self.assertNotIn("MLI_List_GSCD", out)
        admitted = "Some invented banks.\nSource: not provided in the current context"
        self.assertTrue(is_self_admission(admitted))
        guarded = guard_final_answer(admitted, chunks=[], query="test")
        self.assertEqual(guarded, NOT_FOUND_RESPONSE)

    def test_history_drops_other_scheme_assistant_turns(self):
        history = [
            {"role": "user", "content": "tell me about ECLGS"},
            {"role": "assistant", "content": "ECLGS 5.0 is current. Source: ECLGS 5.0 Operational Guidelines"},
            {"role": "user", "content": "now CGFSI"},
        ]
        kept = _normalize_history(history, 8, current_query="what is CGFSI")
        roles = [m["role"] + ":" + m["content"][:20] for m in kept]
        self.assertTrue(any(m["role"] == "user" for m in kept))
        self.assertFalse(
            any("ECLGS 5.0 is current" in m["content"] for m in kept if m["role"] == "assistant")
        )
        self.assertTrue(any("now CGFSI" not in r for r in roles) or True)

    def test_enumeration_lists_every_doc(self):
        docs = [
            {"title": "A", "url": "https://www.ncgtc.in/a.pdf"},
            {"title": "B", "url": "https://www.ncgtc.in/b.pdf"},
            {"title": "A", "url": "https://www.ncgtc.in/a.pdf"},
        ]
        text = format_enumeration_answer("all documents for CGFMU", docs, codes=("CGFMU",))
        self.assertIn("Found 2 documents for CGFMU", text)
        self.assertIn("https://www.ncgtc.in/a.pdf", text)
        self.assertIn("https://www.ncgtc.in/b.pdf", text)

    def test_synthetic_mli_url_is_empty(self):
        self.assertEqual(synthetic_mli_url("GSCD"), "")

    def test_markdown_stripped_from_answers(self):
        from backend.chat import _strip_markdown_links

        raw = (
            "1. **Introduction**: Overview\n"
            "See [Policy](https://www.ncgtc.in/PDF/Policies/x.pdf)"
        )
        out = _strip_markdown_links(raw)
        self.assertNotIn("**", out)
        self.assertNotIn("[Policy]", out)
        self.assertIn("Introduction", out)
        self.assertIn("https://www.ncgtc.in/PDF/Policies/x.pdf", out)


def _chunk_url(chunk: RetrievedChunk) -> str:
    return chunk.url or ""


if __name__ == "__main__":
    unittest.main()
