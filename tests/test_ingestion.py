import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from qdrant_client import QdrantClient, models

from app.ingestion import CHUNK_OVERLAP, CHUNK_SIZE, extract_chunks
from app.main import app
from app.vector_store import QDRANT_COLLECTION_NAME


def make_pdf(text: str) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 40 700 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class IngestionTests(unittest.TestCase):
    def setUp(self):
        cache_patch = patch("app.main.invalidate_tenant_cache")
        cache_patch.start()
        self.addCleanup(cache_patch.stop)

    def test_chunks_are_500_characters_with_50_character_overlap(self):
        text = "".join(chr(65 + i // 26) + chr(65 + i % 26) for i in range(500))
        chunks = extract_chunks(io.BytesIO(make_pdf(text)))
        self.assertEqual([len(chunk) for chunk in chunks], [500, 500, 100])
        self.assertEqual(chunks, [text[:500], text[450:950], text[900:]])
        self.assertEqual(chunks[0][-CHUNK_OVERLAP:], chunks[1][:CHUNK_OVERLAP])
        self.assertEqual(len(chunks[0]), CHUNK_SIZE)

    def test_two_pdfs_are_saved_with_their_own_tenant_and_filename(self):
        database = QdrantClient(":memory:")
        proxy = Mock(wraps=database)
        proxy.close = Mock()
        try:
            with (
                patch("app.vector_store.VECTOR_DB_PROVIDER", "qdrant"),
                patch("app.vector_store.QdrantClient", return_value=proxy),
                patch("app.ingestion.GEMINI_API_KEY", "test-key"),
                patch("app.ingestion.genai.Client") as gemini,
                TestClient(app) as client,
            ):
                gemini.return_value.__enter__.return_value.models.embed_content.return_value = (
                    SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0] * 768)])
                )
                for tenant, filename, content in (
                    ("empresa_a", "a.pdf", "Contenido de la empresa A"),
                    ("empresa_b", "b.pdf", "Contenido de la empresa B"),
                ):
                    response = client.post(
                        "/ingest",
                        headers={"X-Tenant-ID": tenant},
                        files={"file": (filename, make_pdf(content), "application/pdf")},
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["chunks"], 1)

                self.assertEqual(
                    gemini.return_value.__enter__.return_value.models.embed_content.call_count, 2
                )
                for tenant, filename, content in (
                    ("empresa_a", "a.pdf", "Contenido de la empresa A"),
                    ("empresa_b", "b.pdf", "Contenido de la empresa B"),
                ):
                    points, _ = database.scroll(
                        QDRANT_COLLECTION_NAME,
                        scroll_filter=models.Filter(must=[
                            models.FieldCondition(key="tenant_id", match=models.MatchValue(value=tenant))
                        ]),
                        with_payload=True,
                    )
                    self.assertEqual(len(points), 1)
                    self.assertEqual(
                        points[0].payload,
                        {"tenant_id": tenant, "filename": filename, "text": content},
                    )
        finally:
            database.close()

    def test_missing_or_blank_tenant_and_invalid_pdf_are_rejected(self):
        with TestClient(app) as client:
            file = {"file": ("sample.pdf", b"not a pdf", "application/pdf")}
            self.assertEqual(client.post("/ingest", files=file).status_code, 422)
            self.assertEqual(
                client.post("/ingest", files=file, headers={"X-Tenant-ID": "  "}).status_code,
                422,
            )
            self.assertEqual(
                client.post("/ingest", files=file, headers={"X-Tenant-ID": "empresa_a"}).status_code,
                422,
            )

    @patch("app.ingestion.genai.Client")
    @patch("app.ingestion.GEMINI_API_KEY", "test-key")
    def test_invalid_embedding_is_reported_without_storing(self, gemini):
        gemini.return_value.__enter__.return_value.models.embed_content.return_value = (
            SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0])])
        )
        with patch("app.ingestion.store_chunks") as store, TestClient(app) as client:
            response = client.post(
                "/ingest",
                headers={"X-Tenant-ID": "empresa_a"},
                files={"file": ("a.pdf", make_pdf("texto"), "application/pdf")},
            )
            self.assertEqual(response.status_code, 503)
            store.assert_not_called()


if __name__ == "__main__":
    unittest.main()
