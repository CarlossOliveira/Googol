"""Tests of Seen: URLs already accepted by a Gateway (each URL is crawled once)."""

import threading
import unittest

from services.gateway.components.seen import Seen


class SeenTest(unittest.TestCase):
    """Seen.add says True only the first time."""

    def test_first_time_only(self) -> None:
        """A URL is new once; a repeat is not."""
        seen = Seen()
        self.assertTrue(seen.add("http://site.test/a"))
        self.assertFalse(seen.add("http://site.test/a"))
        self.assertTrue(seen.add("http://site.test/b"))

    def test_removed_url_can_be_added_again(self) -> None:
        """A URL that was forgotten is new again; forgetting an unknown one does nothing."""
        seen = Seen()
        seen.add("http://site.test/a")
        seen.remove("http://site.test/a")
        seen.remove("http://site.test/never")
        self.assertTrue(seen.add("http://site.test/a"))

    def test_exactly_one_thread_wins(self) -> None:
        """Many threads adding the same URL at once: exactly one gets True."""
        seen = Seen()
        answers = []
        lock = threading.Lock()

        def add_it() -> None:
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

    def test_add_many_keeps_only_the_new_ones_once_in_order(self) -> None:
        """add_many answers the URLs that were new, in order and without repeats, and remembers them."""
        seen = Seen()
        seen.add("http://site.test/known")
        fresh = seen.add_many(
            ["http://site.test/b", "http://site.test/known", "http://site.test/a", "http://site.test/b"]
        )
        self.assertEqual(fresh, ["http://site.test/b", "http://site.test/a"])
        self.assertFalse(seen.add("http://site.test/a"))
        self.assertEqual(seen.add_many(["http://site.test/a"]), [])


class CeilingTest(unittest.TestCase):
    """With a ceiling Seen is a FIFO: the oldest URL is forgotten to make room."""

    def test_oldest_is_forgotten_first(self) -> None:
        """With max_size=2, adding a third URL forgets the first, and only the first."""
        seen = Seen(2)
        seen.add("http://site.test/a")
        seen.add("http://site.test/b")
        seen.add("http://site.test/c")
        self.assertEqual(len(seen.urls), 2)
        self.assertFalse(seen.add("http://site.test/b"))
        self.assertFalse(seen.add("http://site.test/c"))
        self.assertTrue(seen.add("http://site.test/a"))

    def test_seeing_a_url_again_does_not_renew_it(self) -> None:
        """First in, first out: a repeat of the oldest URL does not save it from being forgotten."""
        seen = Seen(2)
        seen.add("http://site.test/a")
        seen.add("http://site.test/b")
        seen.add("http://site.test/a")
        seen.add("http://site.test/c")
        self.assertTrue(seen.add("http://site.test/a"))

    def test_add_many_respects_the_ceiling(self) -> None:
        """A list longer than the ceiling leaves only the newest URLs remembered."""
        seen = Seen(3)
        urls = ["http://site.test/%d" % i for i in range(5)]
        self.assertEqual(seen.add_many(urls), urls)
        self.assertEqual(list(seen.urls), urls[2:])

    def test_zero_means_no_limit(self) -> None:
        """max_size=0 (the default) never forgets."""
        seen = Seen()
        for i in range(1000):
            seen.add("http://site.test/%d" % i)
        self.assertEqual(len(seen.urls), 1000)


if __name__ == "__main__":
    unittest.main()
