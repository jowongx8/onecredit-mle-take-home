import unittest
from unittest.mock import call, patch

from pgvector import Vector

from consumer.embeddings import DescriptionEmbedder


class EmbeddingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.model = self.enterContext(
            patch("consumer.embeddings.TextEmbedding")
        ).return_value
        self.embedder = DescriptionEmbedder()

    async def test_reuses_prepared_input_and_returns_independent_vectors(self):
        coffee, bakery = Vector([1.0] * 384), Vector([2.0] * 384)
        self.model.embed.side_effect = [[coffee.to_numpy()], [bakery.to_numpy()]]
        first = await self.embedder.embed_nonblank("Coffee shop!")
        self.assertEqual(first, coffee)
        first.to_numpy()[0] = 9.0
        self.assertEqual(await self.embedder.embed_nonblank("Bakery"), bakery)
        self.assertEqual(await self.embedder.embed_nonblank("Coffee shop!"), coffee)
        self.assertEqual(
            self.model.embed.call_args_list, [call(["Coffee shop!"]), call(["Bakery"])]
        )

    async def test_invalid_vectors_are_rejected_and_can_be_retried(self):
        good = Vector([1.0] * 384)
        self.model.embed.side_effect = [
            [Vector([1.0]).to_numpy()],
            [Vector([0.0] * 384).to_numpy()],
            [Vector([float("nan")] * 384).to_numpy()],
            [good.to_numpy()],
        ]
        for fault in ("wrong dimension", "zero norm", "nonfinite value"):
            with self.subTest(fault=fault), self.assertRaises(RuntimeError):
                await self.embedder.embed_nonblank("Cafe")
        self.assertEqual(await self.embedder.embed_nonblank("Cafe"), good)
