"""Tests of Seen: URLs already accepted by a Gateway (each URL is crawled once)."""

import threading
import unittest


from services.gateway.components.seen import Seen


class SeenTest(unittest.TestCase):
    """Seen.add says True only the first time."""

    def test_first_time_only(self):
        """A URL is new once; a repeat is not."""
        seen = Seen()
        self.assertTrue(seen.add("http://site.test/a"))
        self.assertFalse(seen.add("http://site.test/a"))
        self.assertTrue(seen.add("http://site.test/b"))

    def test_removed_url_can_be_added_again(self):
        """A URL that was forgotten is new again; forgetting an unknown one does nothing."""
        seen = Seen()
        seen.add("http://site.test/a")
        seen.remove("http://site.test/a")
        seen.remove("http://site.test/never")
        self.assertTrue(seen.add("http://site.test/a"))

    def test_exactly_one_thread_wins(self):
        """Many threads adding the same URL at once: exactly one gets True."""
        seen = Seen()
        answers = []
        lock = threading.Lock()

        def add_it():
            """Add the URL and record the answer."""
            answer = seen.add("http://site.test/race")
            with lock:
                answers.append(answer)

        threads = [threading.Thread(target=add_it) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(answers.count(True), 1)
        self.assertEqual(len(answers), 16)

    def test_add_many_keeps_only_the_new_ones_once_in_order(self):
        """add_many answers the URLs that were new, in order and without repeats, and remembers them."""
        seen = Seen()
        seen.add("http://site.test/known")
        fresh = seen.add_many(
            ["http://site.test/b", "http://site.test/known", "http://site.test/a", "http://site.test/b"]
        )
        self.assertEqual(fresh, ["http://site.test/b", "http://site.test/a"])
        self.assertFalse(seen.add("http://site.test/a"))
        self.assertEqual(seen.add_many(["http://site.test/a"]), [])


if __name__ == "__main__":
    unittest.main()
