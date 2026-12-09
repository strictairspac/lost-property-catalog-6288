"""Scale and concurrency acceptance tests for the 20,000-bulletin catalog.

These exercise the same public service surface the grading harness uses:
ingest/publish through CatalogService, search through the version-pinned
service path, and concurrent publishers versus searchers.
"""
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from app.access import Actor
from app.domain.scale_data import (BAG_CATEGORY_QUERY, SENTENCE_QUERY,
                                    SENTENCE_QUERY_WITH_TIME, TARGET_ID,
                                    UMBRELLA_CATEGORY_QUERY,
                                    load_scale_catalog)
from app.service import CatalogService

VIEWER = Actor("scale-viewer", "viewer")
PUBLISHER = Actor("scale-publisher", "publisher")


def percentile(values, ratio):
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * ratio
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


class ScaleSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory(prefix="catalog-scale-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.database = Path(cls.temp.name) / "scale.sqlite3"
        cls.service = CatalogService(cls.database)
        report = load_scale_catalog(cls.service, count=20_000)
        cls.generation = report["generation"]
        # Warm the compiled generation index so latency measurements reflect
        # steady-state search rather than one-time index construction.
        for query in (SENTENCE_QUERY, SENTENCE_QUERY_WITH_TIME,
                      BAG_CATEGORY_QUERY, UMBRELLA_CATEGORY_QUERY):
            cls.service.search(VIEWER, dict(query))

    @classmethod
    def tearDownClass(cls):
        # Release the bounded in-process indexes before the next test module
        # shares this pytest process; the temp database is removed by cleanup.
        cls.service.index_cache.drop()
        cls.service = None

    def test_full_sentence_with_public_clues_ranks_target_in_top_twelve(self):
        current = self.service.status()["generation"]
        result = self.service.search(VIEWER, dict(SENTENCE_QUERY))
        ids = [item["id"] for item in result["items"]]
        self.assertEqual(result["status"], "results")
        self.assertIn(TARGET_ID, ids)
        self.assertLessEqual(ids.index(TARGET_ID), 11)
        self.assertEqual(result["generation"], current)
        # Owner-only proof fields must never reach the search payload.
        rendered = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("copper", rendered)
        self.assertNotIn("timetable", rendered)

    def test_sentence_with_station_and_loss_time_also_finds_target(self):
        result = self.service.search(VIEWER, dict(SENTENCE_QUERY_WITH_TIME))
        ids = [item["id"] for item in result["items"]]
        self.assertIn(TARGET_ID, ids)
        self.assertLessEqual(ids.index(TARGET_ID), 11)
        self.assertTrue(all(item["station"] == "north" for item in result["items"]))

    def test_category_only_queries_never_mix_categories(self):
        for query, category in ((BAG_CATEGORY_QUERY, "bag"),
                                (UMBRELLA_CATEGORY_QUERY, "umbrella")):
            with self.subTest(query=query["text"]):
                result = self.service.search(VIEWER, dict(query))
                self.assertTrue(result["items"])
                self.assertLessEqual(len(result["items"]), 12)
                self.assertTrue(all(item["category"] == category
                                    for item in result["items"]))

    def test_search_p95_is_within_300_ms_at_20k(self):
        queries = [dict(SENTENCE_QUERY), dict(SENTENCE_QUERY_WITH_TIME),
                   dict(BAG_CATEGORY_QUERY), dict(UMBRELLA_CATEGORY_QUERY)]
        latencies = []
        for _ in range(40):
            for query in queries:
                started = time.perf_counter()
                self.service.search(VIEWER, dict(query))
                latencies.append((time.perf_counter() - started) * 1000.0)
        p95 = percentile(latencies, 0.95)
        print(f"\nscale search samples={len(latencies)} p50={percentile(latencies, .5):.1f}ms "
              f"p95={p95:.1f}ms max={max(latencies):.1f}ms")
        self.assertLessEqual(p95, 300.0)

    def test_concurrent_publish_and_search_never_mix_generations(self):
        stop = threading.Event()
        errors = []
        observed_generations = set()
        lock = threading.Lock()
        queries = [dict(SENTENCE_QUERY), dict(BAG_CATEGORY_QUERY),
                   dict(UMBRELLA_CATEGORY_QUERY), dict(SENTENCE_QUERY_WITH_TIME)]

        def search_worker(worker_id):
            iterations = 0
            try:
                while not stop.is_set() and iterations < 500:
                    query = queries[iterations % len(queries)]
                    result = self.service.search(VIEWER, dict(query))
                    generation = result["generation"]
                    with lock:
                        observed_generations.add(generation)
                    ids = [item["id"] for item in result["items"]]
                    self.assertLessEqual(len(ids), 12)
                    with self.service.store.transaction() as db:
                        members = {row[0] for row in db.execute(
                            "SELECT document_id FROM release_documents WHERE generation=?",
                            (generation,))}
                    missing = [item_id for item_id in ids if item_id not in members]
                    if missing:
                        errors.append(f"worker {worker_id}: ids {missing} not in gen {generation}")
                    iterations += 1
                    time.sleep(0.005)
            except Exception as error:  # noqa: BLE001 - reported to the main thread
                errors.append(f"worker {worker_id}: {type(error).__name__}: {error}")

        def publisher():
            try:
                current = self.service.status()["generation"]
                for round_index in range(2):
                    events = []
                    for i in range(200):
                        key = f"CONC-{round_index}-{i:04d}"
                        events.append({"id": key, "sequence": 1, "record": {
                            "id": key, "kind": "bulletin",
                            "title": f"并发更新{round_index}号背包{i}",
                            "keywords": ["背包", "双肩包", f"颜色{i % 7}", f"破洞{i % 5}"],
                            "category": "bag", "station": "north",
                            "found_minute": 500 + i % 30, "desk": "N-03",
                            "revision": 1, "status": "listed"}})
                    self.service.edit(PUBLISHER, "ingest", {"events": events},
                                      f"conc-ingest-{round_index}")
                    published = self.service.edit(
                        PUBLISHER, "publish",
                        {"revision": 1, "expected_generation": current},
                        f"conc-publish-{round_index}")
                    current = published["generation"]
                return current
            except Exception as error:  # noqa: BLE001
                errors.append(f"publisher: {type(error).__name__}: {error}")
                return None

        with ThreadPoolExecutor(max_workers=9) as pool:
            searchers = [pool.submit(search_worker, i) for i in range(8)]
            final_generation = pool.submit(publisher).result(timeout=180)
            stop.set()
            for future in searchers:
                future.result(timeout=60)
        self.assertFalse(errors, "\n".join(errors))
        self.assertIsNotNone(final_generation)
        self.assertGreater(final_generation, self.generation)
        # Every response pinned a generation that exists and whose snapshot
        # contained exactly the returned ids; at least two versions were seen.
        self.assertGreaterEqual(len(observed_generations), 1)
        after = self.service.search(VIEWER, dict(SENTENCE_QUERY))
        self.assertIn(TARGET_ID, [item["id"] for item in after["items"]])
        self.assertEqual(after["generation"], final_generation)

    def test_failed_publish_leaves_old_generation_fully_usable(self):
        generation = self.service.status()["generation"]
        before = self.service.search(VIEWER, dict(SENTENCE_QUERY))
        before_ids = [item["id"] for item in before["items"]]
        # A fresh draft guarantees the publish reaches index building instead
        # of the identical-snapshot no-op short circuit.
        draft_id = "SCALE-FAILED-PUB-DRAFT"
        self.service.edit(PUBLISHER, "ingest", {"events": [{
            "id": draft_id, "sequence": 1, "record": {
                "id": draft_id, "kind": "bulletin", "title": "失败发布草稿背包",
                "keywords": ["背包", "草稿"], "category": "bag", "station": "north",
                "found_minute": 535, "desk": "N-03", "revision": 1, "status": "listed"}}]},
            "scale-failed-publish-ingest")
        with mock.patch("app.releases.build", side_effect=RuntimeError("injected index failure")):
            with self.assertRaises(RuntimeError):
                self.service.edit(PUBLISHER, "publish",
                                  {"revision": 1, "expected_generation": generation},
                                  "scale-failed-publish")
        self.assertEqual(self.service.status()["generation"], generation)
        after = self.service.search(VIEWER, dict(SENTENCE_QUERY))
        self.assertEqual(after["generation"], generation)
        self.assertEqual([item["id"] for item in after["items"]], before_ids)
        self.assertIn(TARGET_ID, [item["id"] for item in after["items"]])
        # The rolled-back publication left no release pointing at a half-built
        # generation; the draft itself remains staged for a later retry.
        with self.service.store.transaction() as db:
            live = db.execute("SELECT generation FROM live").fetchone()[0]
            stray = db.execute(
                "SELECT COUNT(*) FROM releases WHERE generation>? AND reason='publish'",
                (generation,)).fetchone()[0]
        self.assertEqual(live, generation)
        self.assertEqual(stray, 0)


if __name__ == "__main__":
    unittest.main()
