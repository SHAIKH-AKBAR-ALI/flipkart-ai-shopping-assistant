from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.ingestion import local_products, publish
from backend.retrieval import fuse, search
from backend.tools.product_tools import ProductSearchInput, search_products


class RetrievalTests(unittest.TestCase):
    def test_fusion_rewards_agreement_without_counting_duplicates(self):
        order, scores = fuse(["a", "b", "b"], ["c", "b"])
        self.assertEqual(order[0], "b")
        self.assertAlmostEqual(scores["b"], 2 / 62)

    def test_revision_switch_and_filter(self):
        class Encoder:
            def encode(self, text, **kwargs):
                vectors = [[1.0, 0.0]] * len(text) if isinstance(text, list) else [1.0, 0.0]
                return SimpleNamespace(tolist=lambda: vectors)

        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "catalog.json"
            with (
                patch("backend.ingestion.embedder", return_value=Encoder()),
                patch("backend.retrieval.embedder", return_value=Encoder()),
                patch("backend.retrieval.reranker", return_value=SimpleNamespace(predict=lambda pairs: [0.5] * len(pairs))),
            ):
                products = local_products()
                first = products[0]
                revision = publish(products, destination=catalog)
                result = search(first.title, catalog=catalog, brand=first.brand, storage_gb=first.storage_gb)
                self.assertEqual(result["revision"], revision)
                self.assertTrue(result["results"])
                self.assertTrue(all(row["brand"] == first.brand and row["storage_gb"] == first.storage_gb
                                    for row in result["results"]))
                self.assertEqual(search(first.title, catalog=catalog, min_rating=5)["results"], [])
                products[0] = first.model_copy(update={"id": "new-variant", "brand": "Test"})
                new_revision = publish(products, destination=catalog)
                self.assertNotEqual(new_revision, revision)
                for mode in ("dense", "hybrid", "rerank"):
                    result = search(first.title, catalog=catalog, brand="test", mode=mode)
                    self.assertEqual([row["id"] for row in result["results"]], ["new-variant"])
                incomplete = SimpleNamespace(replace_one=lambda *args, **kwargs: None, find=lambda *args, **kwargs: [])
                with patch("backend.ingestion.astra_collection", return_value=incomplete):
                    with self.assertRaisesRegex(RuntimeError, "revision is incomplete"):
                        publish(products, destination=catalog, use_astra=True)
                self.assertEqual(search(first.title, catalog=catalog)["revision"], new_revision)

    def test_budget_requires_verified_current_price(self):
        products = [{"id": "MOBVALID"}, {"id": "MOBOVER"}, {"id": "MOBCHECK"}, {"id": "legacy"}]
        args = ProductSearchInput(
            query="Samsung phone", brand="Samsung", storage_gb=128, max_price_inr=20000, limit=10,
        )
        with (
            patch("backend.tools.product_tools.search", return_value={"results": products}) as retrieve,
            patch.dict("os.environ", {"SERPAPI_API_KEY": "test"}),
            patch("backend.ingestion.fetch_listing", side_effect=[
                {"extracted_price": 20000, "link": "https://www.flipkart.com/"},
                {"extracted_price": 20001},
                ValueError("mismatch"),
            ]),
        ):
            result = search_products(args)
        retrieve.assert_called_once_with(
            "Samsung phone", brand="Samsung", storage_gb=128, min_rating=None, limit=30, tracer=None,
        )
        self.assertEqual([item["id"] for item in result["results"]], ["MOBVALID"])
        self.assertEqual(result["results"][0]["quote"]["amount_inr"], "20000")
        self.assertEqual(result["quote_status"], "partial")

    def test_market_details_keep_conditions_and_use_exact_quote(self):
        listing = {
            "extracted_price": 22000, "link": "https://www.flipkart.com/example",
            "offers": [{"title": "Exchange", "details": "Device eligibility applies"}],
            "emi_offers": [{"bank": "SBI", "months": 3, "monthly_payment": "₹7,400/m"}],
            "stock": "Out of stock",
        }
        with (
            patch("backend.tools.product_tools.search", return_value={"results": [{"id": "MOBVALID"}]}),
            patch.dict("os.environ", {"SERPAPI_API_KEY": "test"}),
            patch("backend.ingestion.fetch_listing", return_value=listing),
        ):
            quote = search_products(ProductSearchInput(query="Samsung", market_details=True))["results"][0]["quote"]
        self.assertEqual(quote["amount_inr"], "22000")
        self.assertEqual(quote["market"]["offers"][0]["details"], "Device eligibility applies")
        self.assertEqual(quote["market"]["emi_offers"][0]["months"], 3)
        self.assertEqual(quote["market"]["stock"], "Out of stock")
