import unittest
import urllib.error
from unittest import mock

from app import fetch as f


class Answer:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self, n):
        return '공고'.encode()


class Fetch(unittest.TestCase):
    def open_with(self, results):
        calls = []

        def urlopen(request, timeout, context):
            calls.append(timeout)
            r = results[len(calls) - 1]
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(f.urllib.request, 'urlopen', urlopen), mock.patch.object(f.time, 'sleep', lambda s: None):
            try:
                return f.fetch('https://a.example/x'), calls
            except Exception as e:
                return e, calls

    def test_tries_once_more_when_the_line_drops(self):
        self.assertEqual(self.open_with([TimeoutError(), Answer()]), ('공고', [15, 40]))
        self.assertEqual(self.open_with([urllib.error.URLError('x'), Answer()]), ('공고', [15, 40]))

    def test_gives_up_after_two_and_never_repeats_a_refusal(self):
        got, calls = self.open_with([ConnectionResetError(), TimeoutError()])
        self.assertIsInstance(got, TimeoutError)
        self.assertEqual(calls, [15, 40])
        got, calls = self.open_with([urllib.error.HTTPError('u', 403, 'no', {}, None)])
        self.assertIsInstance(got, urllib.error.HTTPError)
        self.assertEqual(calls, [15])


if __name__ == '__main__':
    unittest.main()
