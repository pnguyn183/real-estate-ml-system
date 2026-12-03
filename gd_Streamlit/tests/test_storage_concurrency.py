"""Cross-process and threaded regressions for complete JSON transactions."""

from concurrent.futures import ThreadPoolExecutor
import multiprocessing
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from homenest.data import storage


def _configure_child_storage(directory):
    root = Path(directory)
    storage.DATA_DIR = root
    for attribute, filename in (
        ("DATA_FILE", "properties.json"), ("USERS_FILE", "users.json"),
        ("MESSAGES_FILE", "messages.json"), ("FORUM_FILE", "forum.json"),
    ):
        setattr(storage, attribute, root / filename)


def _insert_listings(directory, worker, count, ready, start):
    """Module-level target is importable by Windows multiprocessing spawn."""
    _configure_child_storage(directory)
    ready.put(worker)
    if not start.wait(15):
        raise RuntimeError("Listing workers did not receive their start signal")
    for index in range(count):
        with storage.transaction("properties", timeout=5):
            records = storage.load_properties()
            new_id = max((record["id"] for record in records), default=0) + 1
            # Widen the read/write window so a missing outer lock loses data.
            time.sleep(0.01)
            records.append({"id": new_id, "title": f"worker-{worker}-{index}"})
            storage.save_properties(records)


def _hold_properties_lock(directory, acquired, release):
    _configure_child_storage(directory)
    with storage.transaction("properties", timeout=5):
        acquired.set()
        if not release.wait(15):
            raise RuntimeError("Lock holder did not receive its release signal")


class StorageConcurrencyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="homenest-concurrency-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for attribute, filename in (
            ("DATA_FILE", "properties.json"), ("USERS_FILE", "users.json"),
            ("MESSAGES_FILE", "messages.json"), ("FORUM_FILE", "forum.json"),
        ):
            patcher = patch.object(storage, attribute, self.root / filename)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _stop_children(self, processes):
        for process in processes:
            if process.pid is None:
                continue
            if process.is_alive():
                process.terminate()
            process.join(timeout=5)

    def test_parallel_processes_preserve_insertions_and_allocate_unique_ids(self):
        storage.save_properties([])
        context = multiprocessing.get_context("spawn")
        ready = context.Queue()
        start = context.Event()
        worker_count, inserts_per_worker = 3, 5
        processes = [context.Process(
            target=_insert_listings,
            args=(str(self.root), worker, inserts_per_worker, ready, start),
        ) for worker in range(worker_count)]
        try:
            for process in processes:
                process.start()
            self.assertEqual({ready.get(timeout=15) for _ in processes}, set(range(worker_count)))
            start.set()
            deadline = time.monotonic() + 20
            for process in processes:
                process.join(timeout=max(0, deadline - time.monotonic()))
            self.assertEqual([process.exitcode for process in processes], [0] * worker_count)
        finally:
            start.set()
            self._stop_children(processes)
            ready.close()
            ready.join_thread()

        records = storage.load_properties()
        expected_count = worker_count * inserts_per_worker
        self.assertEqual(len(records), expected_count)
        self.assertEqual(sorted(record["id"] for record in records), list(range(1, expected_count + 1)))
        self.assertEqual({record["title"] for record in records}, {
            f"worker-{worker}-{index}"
            for worker in range(worker_count) for index in range(inserts_per_worker)
        })

    def _run_simultaneously(self, count, operation):
        barrier = threading.Barrier(count)

        def run(index):
            barrier.wait(timeout=5)
            operation(index)

        with ThreadPoolExecutor(max_workers=count) as executor:
            futures = [executor.submit(run, index) for index in range(count)]
            for future in futures:
                future.result(timeout=10)

    def test_threaded_profile_edits_preserve_independent_fields(self):
        storage.save_users({"owner": {"existing": "preserved"}})
        changes = [("full_name", "New name"), ("phone", "0123456789"),
                   ("bio", "New bio"), ("favorites", [1, 2])]

        def update(index):
            with storage.transaction("users", timeout=5):
                users = storage.load_users()
                time.sleep(0.01)
                key, value = changes[index]
                users["owner"][key] = value
                storage.save_users(users)

        self._run_simultaneously(len(changes), update)
        self.assertEqual(storage.load_users(), {
            "owner": {"existing": "preserved", **dict(changes)},
        })

    def test_threaded_comments_preserve_every_contribution(self):
        storage.save_forum_posts([{"id": "topic", "title": "Discussion", "comments": []}])

        def comment(index):
            with storage.transaction("forum", timeout=5):
                posts = storage.load_forum_posts()
                time.sleep(0.01)
                posts[0]["comments"].append({"id": index, "content": f"Comment {index}"})
                storage.save_forum_posts(posts)

        self._run_simultaneously(4, comment)
        posts = storage.load_forum_posts()
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["title"], "Discussion")
        self.assertEqual(sorted(posts[0]["comments"], key=lambda item: item["id"]), [
            {"id": index, "content": f"Comment {index}"} for index in range(4)
        ])

    def test_threaded_messages_preserve_every_submission(self):
        storage.save_messages([])

        def message(index):
            with storage.transaction("messages", timeout=5):
                messages = storage.load_messages()
                time.sleep(0.01)
                messages.append({"from": f"user-{index}", "to": "support", "content": "Help"})
                storage.save_messages(messages)

        self._run_simultaneously(4, message)
        messages = storage.load_messages()
        self.assertEqual(len(messages), 4)
        self.assertEqual({message["from"] for message in messages}, {f"user-{index}" for index in range(4)})

    def test_cross_process_lock_timeout_is_reported_as_data_store_error(self):
        storage.save_properties([])
        context = multiprocessing.get_context("spawn")
        acquired, release = context.Event(), context.Event()
        holder = context.Process(target=_hold_properties_lock,
                                 args=(str(self.root), acquired, release))
        holder.start()
        try:
            self.assertTrue(acquired.wait(15), "Child failed to acquire the properties lock")
            with self.assertRaises(storage.DataStoreError):
                with storage.transaction("properties", timeout=0.05):
                    self.fail("A second process acquired an already held lock")
        finally:
            release.set()
            holder.join(timeout=10)
            self._stop_children([holder])
        self.assertEqual(holder.exitcode, 0)
        with storage.transaction("properties", timeout=0.1):
            self.assertEqual(storage.load_properties(), [])

    def test_exception_releases_lock_for_another_thread(self):
        storage.save_messages([])
        with self.assertRaisesRegex(ValueError, "Aborted operation"):
            with storage.transaction("messages", timeout=0.1):
                storage.load_messages()
                raise ValueError("Aborted operation")

        def write_after_failure():
            with storage.transaction("messages", timeout=0.1):
                storage.save_messages([{"content": "Saved after failed operation"}])

        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(write_after_failure).result(timeout=2)
        self.assertEqual(storage.load_messages(), [{"content": "Saved after failed operation"}])


if __name__ == "__main__":
    unittest.main()
