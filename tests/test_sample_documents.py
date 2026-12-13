import unittest
from pathlib import Path

from pypdf import PdfReader

from app.ingestion import extract_chunks


class SampleDocumentTests(unittest.TestCase):
    def test_examples_are_extractable_and_create_three_chunks(self):
        root = Path(__file__).resolve().parent.parent / "documentos_ejemplo"
        examples = {
            ("empresa_a", "vacaciones_aurora.pdf"): ("24 días", "15 días", "5 días"),
            ("empresa_a", "teletrabajo_aurora.pdf"): ("lunes y miércoles", "10:00 a 15:00"),
            ("empresa_b", "vacaciones_boreal.pdf"): ("18 días", "7 días", "2 días"),
            ("empresa_b", "teletrabajo_boreal.pdf"): ("martes, jueves y viernes", "09:00 a 14:00"),
        }
        for filename, facts in examples.items():
            with self.subTest(filename=filename):
                path = root.joinpath(*filename)
                reader = PdfReader(path)
                self.assertEqual(len(reader.pages), 1)
                text = reader.pages[0].extract_text().strip()
                self.assertGreaterEqual(len(text), 1000)
                self.assertLessEqual(len(text), 1300)
                for fact in facts:
                    self.assertIn(fact, text)
                with path.open("rb") as file:
                    self.assertEqual(len(extract_chunks(file)), 3)


if __name__ == "__main__":
    unittest.main()
