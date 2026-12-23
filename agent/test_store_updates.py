"""Changing part of a record: nested fields, lists without doubles, removed fields, and records that aren't there."""
import unittest

import testkit
from store import firestore


class Updates(unittest.TestCase):
    def setUp(self):
        self.doc = testkit.account().collection("updates").document("a")
        self.doc.set({"name": "x", "in": {"a": 1, "b": 2}, "tags": ["one"]})

    def now(self):
        return self.doc.get().to_dict()

    def test_a_nested_field_alone(self):
        self.doc.update({"in.a": 5, "new.deep": 1})
        self.assertEqual(self.now(), {"name": "x", "in": {"a": 5, "b": 2}, "tags": ["one"], "new": {"deep": 1}})

    def test_union_keeps_order_and_tells_true_from_1(self):
        self.doc.update({"tags": firestore.ArrayUnion(["two", "one", 1, True, "two"])})
        self.assertEqual(self.now()["tags"], ["one", "two", 1, True])

    def test_removing_a_field(self):
        self.doc.update({"in.a": firestore.DELETE_FIELD, "not.there": firestore.DELETE_FIELD})
        self.assertEqual(self.now()["in"], {"b": 2})
        self.assertNotIn("not", self.now())

    def test_merge_adds_and_set_replaces(self):
        self.doc.set({"in": {"c": 3}}, merge=True)
        self.assertEqual(self.now()["in"], {"a": 1, "b": 2, "c": 3})
        self.doc.set({"in": {"c": 3}})
        self.assertEqual(self.now(), {"in": {"c": 3}})

    def test_counting_a_field_that_is_no_number(self):
        self.doc.update({"name": firestore.Increment(4)})
        self.assertEqual(self.now()["name"], 4)

    def test_only_an_existing_record_is_updated_and_only_a_new_one_created(self):
        with self.assertRaises(KeyError):
            testkit.account().collection("updates").document("nobody").update({"a": 1})
        with self.assertRaises(FileExistsError):
            self.doc.create({})


if __name__ == "__main__":
    unittest.main()
