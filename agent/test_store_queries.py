"""Finding records: every comparison, several at once, sorted by more than one field, and cut to a number."""
import unittest

import testkit
from store import firestore

ROWS = {"a": {"n": 1, "kind": "x", "tags": ["red", "big"]}, "b": {"n": 2, "kind": "y", "tags": ["blue"]}, "c": {"n": 2, "kind": "x", "tags": []},
        "d": {"n": None, "kind": "x"}, "e": {"kind": "y", "n": "2"}, "f": {"kind": "x", "n": True}}


class Queries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.col = testkit.account().collection("rows")
        for k, v in ROWS.items():
            cls.col.document(k).set(v)

    def ids(self, query):
        return [d.id for d in query.get()]

    def test_comparisons(self):
        for op, value, found in (("==", 2, "bc"), (">", 1, "bc"), (">=", 1, "abcf"), ("<", 2, "af"), ("in", [1, "2"], "ae"), ("==", None, "d"), ("==", True, "f")):
            self.assertEqual("".join(self.ids(self.col.where("n", op, value))), found, (op, value))

    def test_lists_and_two_conditions(self):
        both = self.col.where(filter=firestore.FieldFilter("tags", "array_contains_any", ["red", "blue"]))
        self.assertEqual(self.ids(both), ["a", "b"])
        self.assertEqual(self.ids(both.where("kind", "==", "y")), ["b"])

    def test_sorted_by_two_fields_and_cut(self):
        numbers = self.col.where("n", "in", [1, 2])
        self.assertEqual(self.ids(numbers.order_by("n", direction="DESCENDING").order_by("kind")), ["c", "b", "a"])
        self.assertEqual(self.ids(numbers.order_by("n").limit(1)), ["a"])
        self.assertEqual(numbers.count().get()[0][0].value, 3)

    def test_chosen_fields(self):
        self.assertEqual(self.col.where("n", "==", 1).select(["kind", "nope"]).get()[0].to_dict(), {"kind": "x"})

    def test_what_it_does_not_know_it_refuses(self):
        for bad in (lambda: self.col.where("n", "!=", 1), lambda: self.col.order_by("n", direction="SIDEWAYS"), lambda: self.col.document("a/b")):
            with self.assertRaises(ValueError):
                bad()


if __name__ == "__main__":
    unittest.main()
