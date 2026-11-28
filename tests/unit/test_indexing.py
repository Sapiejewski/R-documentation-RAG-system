"""The sync protocol (plan -> begin -> add_pages -> commit) and forgetting a library, on in-memory stores."""

import unittest

from rag.ingestion.indexing import Indexer
from rag.ingestion.registry import MemoryRegistry
from rag.retrieval.search import format_hit, search
from rag.retrieval.vector_store import MemoryStore
from rag.schemas import Installation, Signature
from tests.fakes import FailingEmbedder, FakeEmbedder
from tests.fixtures import EXPORTS, OVERVIEW, PAGES, SIGNATURES, STRINGR, sync_package

REINSTALLED = STRINGR.model_copy(update={"built": "R 4.5.1; ; 2025-06-01 12:00:00 UTC; unix"})
UPGRADED = STRINGR.model_copy(update={"version": "1.6.0", "built": "R 4.5.1; ; 2025-07-01 12:00:00 UTC; unix"})


class SyncTestCase(unittest.TestCase):
    def setUp(self):
        self.store, self.registry, self.embedder = MemoryStore(), MemoryRegistry(), FakeEmbedder()
        self.indexer = self.make_indexer()

    def make_indexer(self, **kwargs) -> Indexer:
        self.signatures = MemoryStore()
        return Indexer(
            store=self.store, signatures=self.signatures, registry=self.registry, embedder=self.embedder, **kwargs
        )

    def versions_found(self, question: str) -> set[str]:
        hits = search(question, embedder=self.embedder, store=self.store, k=20, package="stringr")
        return {h.payload["version"] for h in hits}


class PlanTest(SyncTestCase):
    def test_new_package_is_requested_then_left_alone(self):
        self.assertEqual(self.indexer.plan("user", [STRINGR]).send, ["stringr"])
        sync_package(self.indexer)
        plan = self.indexer.plan("user", [STRINGR])
        self.assertEqual((plan.send, plan.unchanged), ([], 1))

    def test_reinstall_of_the_same_version_is_requested(self):
        sync_package(self.indexer)
        self.assertEqual(self.indexer.plan("user", [REINSTALLED]).send, ["stringr"])

    def test_uninstalled_package_is_removed_from_the_index(self):
        sync_package(self.indexer)
        plan = self.indexer.plan("user", [])
        self.assertEqual(plan.removed, ["stringr"])
        self.assertEqual(self.store.count(), 0)
        self.assertEqual(self.registry.indexed("user"), {})

    def test_changed_index_format_requests_everything_again(self):
        sync_package(self.indexer)
        self.assertEqual(self.make_indexer(max_chars=800).plan("user", [STRINGR]).send, ["stringr"])

    def test_libraries_are_independent(self):
        sync_package(self.indexer)
        in_docker = STRINGR.model_copy(update={"library": "docker"})
        self.assertEqual(self.indexer.plan("docker", [in_docker]).send, ["stringr"])
        self.indexer.plan("docker", [])  # nothing installed there: must not touch "user"
        self.assertEqual(list(self.registry.indexed("user")), ["stringr"])

    def test_plan_tells_the_client_the_batch_size(self):
        self.assertEqual(self.make_indexer(batch_size=7).plan("user", [STRINGR]).batch_size, 7)


class TransferTest(SyncTestCase):
    def test_committed_package_is_searchable(self):
        sync_package(self.indexer)
        cases = {
            "pad a string to a fixed width": "str_pad",
            "remove whitespace from the start and end": "str_trim",
            "does the string contain a pattern": "str_detect",
            "what does stringr do": "stringr-description",
        }
        for question, expected in cases.items():
            hits = search(question, embedder=self.embedder, store=self.store, k=3)
            self.assertEqual(hits[0].payload["topic"], expected, question)

    def test_nothing_is_searchable_before_commit(self):
        self.indexer.begin(STRINGR, OVERVIEW["title"], OVERVIEW["description"])
        self.indexer.add_pages(STRINGR, PAGES)
        self.assertEqual(self.versions_found("pad a string"), set())
        self.indexer.commit(STRINGR)
        self.assertEqual(self.versions_found("pad a string"), {"1.5.1"})

    def test_upgrade_replaces_the_old_version_at_commit(self):
        sync_package(self.indexer)
        self.indexer.begin(UPGRADED, OVERVIEW["title"], OVERVIEW["description"])
        self.indexer.add_pages(UPGRADED, [p | {"version": "1.6.0"} for p in PAGES])
        self.assertEqual(self.versions_found("pad a string"), {"1.5.1"})  # old one until commit
        chunks = self.indexer.commit(UPGRADED)
        self.assertEqual(self.versions_found("pad a string"), {"1.6.0"})
        self.assertEqual(self.store.count(), chunks)  # old generation deleted, nothing inactive left
        self.assertEqual(self.registry.indexed("user")["stringr"].installation, UPGRADED)

    def test_interrupted_transfer_keeps_the_old_version_and_is_retried(self):
        sync_package(self.indexer)
        self.indexer.begin(UPGRADED, OVERVIEW["title"], OVERVIEW["description"])
        self.indexer.add_pages(UPGRADED, PAGES[:1])  # ... and the client disappears
        self.assertEqual(self.versions_found("pad a string"), {"1.5.1"})
        self.assertEqual(self.indexer.plan("user", [UPGRADED]).send, ["stringr"])

        chunks = sync_package(self.indexer, UPGRADED, [p | {"version": "1.6.0"} for p in PAGES])
        self.assertEqual(self.store.count(), chunks)  # leftovers of the attempt are gone

    def test_unchanged_pages_reuse_their_vectors(self):
        sync_package(self.indexer)
        embedded_once = len(self.embedder.texts)
        changed = [PAGES[0] | {"text": PAGES[0]["text"].replace("minimum width", "minimal width")}] + PAGES[1:]

        self.indexer.begin(REINSTALLED, OVERVIEW["title"], OVERVIEW["description"])
        report = self.indexer.add_pages(REINSTALLED, changed)
        self.indexer.commit(REINSTALLED)

        newly_embedded = self.embedder.texts[embedded_once:]
        self.assertTrue(newly_embedded)
        self.assertTrue(all("minimal width" in text for text in newly_embedded))  # only str_pad changed
        self.assertEqual(report.embedded, len(newly_embedded))
        self.assertGreater(report.reused, 0)

    def test_resending_a_batch_is_harmless(self):
        self.indexer.begin(STRINGR, OVERVIEW["title"], OVERVIEW["description"])
        self.indexer.add_pages(STRINGR, PAGES)
        report = self.indexer.add_pages(STRINGR, PAGES)  # e.g. the client retried after a timeout
        self.assertEqual(report.embedded, 0)
        self.assertEqual(self.indexer.commit(STRINGR), sync_package(self.make_indexer()))

    def test_failed_embedding_keeps_the_previous_version(self):
        sync_package(self.indexer)
        before = dict(self.store.points)
        failing = Indexer(
            store=self.store, signatures=MemoryStore(), registry=self.registry, embedder=FailingEmbedder()
        )
        with self.assertRaises(RuntimeError):
            failing.add_pages(UPGRADED, PAGES)
        self.assertEqual(self.store.points, before)

    def test_other_packages_are_left_alone(self):
        other = Installation(
            library="user",
            package="other",
            version="1.0",
            built="R 4.5.1; ; 2025-01-01 00:00:00 UTC; unix",
            extractor=1,
        )
        sync_package(self.indexer, other, [p | {"package": "other"} for p in PAGES])
        before = self.store.count({"package": "other"})
        sync_package(self.indexer)
        sync_package(self.indexer, REINSTALLED)
        self.assertEqual(self.store.count({"package": "other"}), before)

    def test_repeated_topic_name_keeps_one_copy(self):
        report = self.indexer.add_pages(STRINGR, [PAGES[0], PAGES[0]])
        self.assertEqual(report.chunks, len({c for c in self.store.points}))

    def test_format_hit_is_readable(self):
        sync_package(self.indexer)
        text = format_hit(1, search("pad a string", embedder=self.embedder, store=self.store, k=1)[0])
        self.assertIn("stringr::str_pad", text)
        self.assertIn("chunk 1/", text)


class ExtractorVersionTest(SyncTestCase):
    def test_a_new_reading_code_requests_the_package_again(self):
        sync_package(self.indexer)
        self.assertEqual(self.indexer.plan("user", [STRINGR]).send, [])

        newer = STRINGR.model_copy(update={"extractor": 2})
        self.assertEqual(self.indexer.plan("user", [newer]).send, ["stringr"])

    def test_resending_keeps_the_old_text_searchable_until_commit(self):
        sync_package(self.indexer)
        newer = STRINGR.model_copy(update={"extractor": 2})
        self.indexer.begin(newer, OVERVIEW["title"], OVERVIEW["description"])
        self.indexer.add_pages(newer, PAGES)

        active_before = self.store.count({"package": "stringr", "active": True})
        self.indexer.commit(newer)

        self.assertGreater(active_before, 0)  # the old generation was not overwritten in place
        self.assertEqual(
            self.store.count({"package": "stringr"}), self.store.count({"package": "stringr", "active": True})
        )


class SignaturesTest(SyncTestCase):
    """The function signatures follow their package through the sync (docs/design/verification.md)."""

    def stored(self, **where) -> dict[str, dict]:
        return {f"{p.payload['name']}/{p.payload['method_for']}": p.payload for p in self.signatures._select(where)}

    def test_every_documented_function_and_every_export_is_recorded(self):
        sync_package(self.indexer)
        stored = self.stored(active=True)
        self.assertEqual(
            sorted(stored), ["print/stringr_view", "str_c/", "str_detect/", "str_pad/", "str_squish/", "str_trim/"]
        )
        self.assertEqual(stored["str_detect/"]["arguments"], ["string", "pattern", "negate"])
        self.assertEqual((stored["str_c/"]["documented"], stored["str_c/"]["exported"]), (False, True))
        self.assertFalse(stored["print/stringr_view"]["exported"])
        self.assertEqual({p["generation"] for p in stored.values()}, {self.indexer._generation(STRINGR)})

    def test_a_documented_function_that_is_not_exported_is_kept_as_internal(self):
        internal = Signature(name="str_internal", arguments=["x"], dots=False)
        self.indexer.begin(STRINGR, OVERVIEW["title"], OVERVIEW["description"], EXPORTS, [*SIGNATURES, internal])
        self.indexer.commit(STRINGR)
        self.assertFalse(self.stored()["str_internal/"]["exported"])  # callable only as stringr:::str_internal

    def test_a_function_documented_on_two_pages_is_kept_once(self):
        self.indexer.begin(STRINGR, OVERVIEW["title"], OVERVIEW["description"], EXPORTS, SIGNATURES + SIGNATURES[:1])
        self.assertEqual(self.signatures.count({"name": "str_pad"}), 1)

    def test_signatures_are_invisible_until_commit_and_replaced_by_the_next_version(self):
        sync_package(self.indexer)
        new_pad = SIGNATURES[0].model_copy(update={"arguments": ["string", "width"]})
        self.indexer.begin(UPGRADED, OVERVIEW["title"], OVERVIEW["description"], ["str_pad"], [new_pad])
        self.assertEqual(self.stored(active=True)["str_pad/"]["version"], STRINGR.version)  # old one until commit
        self.indexer.add_pages(UPGRADED, PAGES)
        self.indexer.commit(UPGRADED)

        self.assertEqual(list(self.stored()), ["str_pad/"])
        self.assertEqual(self.stored()["str_pad/"]["arguments"], ["string", "width"])

    def test_an_interrupted_transfer_leaves_no_stray_signatures(self):
        sync_package(self.indexer)
        self.indexer.begin(UPGRADED, OVERVIEW["title"], OVERVIEW["description"], ["str_pad"], SIGNATURES[:1])
        # ...the client stops here; the next sync starts the package again:
        self.indexer.begin(UPGRADED, OVERVIEW["title"], OVERVIEW["description"], ["str_pad"], SIGNATURES[:1])
        self.assertEqual(self.signatures.count({"active": False}), 1)

    def test_removed_package_and_forgotten_library_take_their_signatures(self):
        sync_package(self.indexer)
        self.indexer.plan("user", [])
        self.assertEqual(self.signatures.count(), 0)

        sync_package(self.indexer)
        self.indexer.forget("user")
        self.assertEqual(self.signatures.count(), 0)


class LibrariesTest(SyncTestCase):
    def test_a_synced_library_is_known_with_its_origin_and_package_count(self):
        self.indexer.plan("user", [STRINGR], origin="host:laptop")
        sync_package(self.indexer)
        self.indexer.plan("/libraries/docker", [], origin="docker")

        self.assertEqual(
            [(lib.library, lib.origin, lib.packages) for lib in self.indexer.libraries()],
            [("/libraries/docker", "docker", 0), ("user", "host:laptop", 1)],
        )

    def test_forgetting_a_library_drops_its_packages_and_nothing_else(self):
        sync_package(self.indexer)
        other = STRINGR.model_copy(update={"library": "system"})
        sync_package(self.indexer, other)
        self.indexer.plan("user", [STRINGR])
        self.indexer.plan("system", [other])

        removed = self.indexer.forget("user")

        self.assertEqual(removed, ["stringr"])
        self.assertEqual(self.store.count({"library": "user"}), 0)
        self.assertGreater(self.store.count({"library": "system"}), 0)
        self.assertEqual([lib.library for lib in self.indexer.libraries()], ["system"])
        self.assertEqual(self.indexer.plan("user", [STRINGR]).send, ["stringr"])  # back later: indexed again

    def test_forgetting_an_unknown_library_is_harmless(self):
        self.assertEqual(self.indexer.forget("never-seen"), [])


if __name__ == "__main__":
    unittest.main()
