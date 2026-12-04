import json
import unittest

from adapters.reading import collect
from adapters.ifline import Client


class ReadingCoverage(unittest.TestCase):
    def reader(self, routes):
        def get(path):
            return (200, json.dumps(routes[path]).encode()) if path in routes else (404, b"")
        return get

    def test_frozen_release_traverses_both_routes_and_records_gap(self):
        prefix = "/api/public/releases/rev"
        routes = [{"id": r, "chapters": [{"path_chapter_id": r+"1"}]} for r in "ab"]
        get = self.reader({prefix+"/manifest": {"version": 2, "manifest": {"story_paths": routes}},
                           prefix+"/path-chapters/b1/vn-graph": {"choices": ["留下"]}})
        corpus = collect(get, release="rev")
        self.assertEqual(corpus["routes"][1]["chapters"][0]["graph"]["choices"], ["留下"])
        self.assertEqual(corpus["missing"], [prefix+"/path-chapters/a1/vn-graph"])

    def test_draft_keeps_unvoiced_prose_and_branch_edges(self):
        nodes = [{"id": "s"}, {"id": "t"}]
        paths = {"/api/projects/2": {"title": "两条路"}, "/api/projects/2/story-paths": [{"id": "a"}],
                 "/api/story-paths/a/chapters": [{"id": "ch"}],
                 "/api/story-paths/a/scene-outline": {"nodes": nodes, "edges": [{"from": "s", "to": "t"}]},
                 "/api/story-paths/a/scene-outline/nodes/s/content": {"text": "安静的铺垫"},
                 "/api/story-paths/a/scene-outline/nodes/t/content": {"text": "转折"}}
        corpus = collect(self.reader(paths), project=2)
        self.assertEqual(corpus["routes"][0]["scenes"]["s"]["text"], "安静的铺垫")
        self.assertIn("/api/path-chapters/ch/script", corpus["missing"])

    def test_replaced_release_does_not_mix_drafts(self):
        with self.assertRaisesRegex(ValueError, "409"):
            collect(lambda path: (409, b""), release="old")

    def test_media_extraction_requires_route_for_multi_path(self):
        cli = Client.__new__(Client)
        cli._get = self.reader({"/api/projects/2/story-paths": [{"id": "a"}, {"id": "b"}]})
        with self.assertRaisesRegex(SystemExit, "多条路线"):
            cli.chapter_script(2)


if __name__ == "__main__":
    unittest.main()

