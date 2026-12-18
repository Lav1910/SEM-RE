"""Blog Studio phases 2-5 (change 112): topic evidence, finalising, images and WordPress publishing."""
import unittest

from webapp.content import topics as T


class Planned(unittest.TestCase):
    def test_a_topic_already_planned_in_clickup_is_flagged(self):
        tasks = [{"name": "Blog: Deck permits in Denver explained", "url": "u"}, {"name": "Blog: kitchen remodel costs", "url": "v"}]
        self.assertEqual(len(T.planned_clash("deck permits denver", tasks)), 1)
        self.assertEqual(T.planned_clash("basement waterproofing", tasks), [])


if __name__ == "__main__":
    unittest.main()
