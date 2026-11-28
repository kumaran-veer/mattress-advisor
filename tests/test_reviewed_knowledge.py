import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from manufacturer_rag.retrieval import search_reviewed_product_evidence
from manufacturer_rag.reviewed_knowledge import publication_rows


class ReviewedKnowledgeTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / 'manifests' / 'knowledge_corpus_exp_c2_stage_2b_v3.json'
        self.corpus = json.loads(path.read_text())

    def test_pilot_publication(self):
        rows = publication_rows(self.corpus)
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(locator and chunk['restricted'] is False
                            for chunk, _, locator, _ in rows))
        self.assertEqual(sum(not chunk['unit']['evidence_ids'] for chunk, *_ in rows), 12)
        counts = [(chunk['unit']['size'], chunk['unit']['statement'], models)
                  for chunk, _, _, models in rows if chunk['unit']['attribute'] == 'COIL_COUNT']
        self.assertEqual(len(counts), 8)
        for size, statement, models in counts:
            self.assertIn({'QUEEN': '1518', 'KING': '1928'}[size], statement)
            self.assertEqual(len(models), 1)

    def test_inconsistent_approval_rejected(self):
        chunk = next(row for row in self.corpus['chunks'] if row['restricted'])
        chunk.update(review_status='APPROVED', restricted=False)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            publication_rows(self.corpus)

    def test_search_filters_before_ranking(self):
        connection, cursor = MagicMock(), MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [('stored-embedding-model',), (1,)]
        cursor.fetchall.return_value = []
        client = MagicMock()
        client.embeddings.create.return_value.data = [SimpleNamespace(embedding=[0.0] * 1536)]
        modules = dict(psycopg=SimpleNamespace(connect=lambda _: connection),
                       openai=SimpleNamespace(OpenAI=lambda: client))
        with patch.dict(sys.modules, modules), patch.dict(os.environ, DATABASE_URL='test'):
            self.assertEqual(search_reviewed_product_evidence(123, 'coil count', size='QUEEN'), [])
        preflight, ranking = [call.args for call in cursor.execute.call_args_list[-2:]]
        self.assertEqual(preflight[1], (123, 'QUEEN'))
        self.assertEqual(ranking[1][1:3], (123, 'QUEEN'))
        self.assertIn('manufacturer_reviewed_applicability', ranking[0])
        self.assertIn("k.size_scope = 'MODEL_WIDE' OR k.size_scope = %s", ranking[0])
        self.assertEqual(ranking[0].count('%s'), len(ranking[1]))
        self.assertEqual(client.embeddings.create.call_args.kwargs['model'], 'stored-embedding-model')
