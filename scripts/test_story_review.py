"""Review packets stay local, incomplete by default, and tied to a specific cut."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compile_storyboard as cs  # noqa: E402


class StoryReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "storyboard.json"
        example = Path(__file__).resolve().parents[1] / "examples" / "storyboard.choice.example.json"
        self.data = json.loads(example.read_text(encoding="utf-8"))
        self.save()

    def save(self):
        self.source.write_text(json.dumps(self.data), encoding="utf-8")

    def compile(self, *, check=False, expected=0):
        args = ["--input", str(self.source), "--outdir", str(self.root / "preview")]
        if check:
            args.append("--check-review")
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(cs.main(args), expected, errors.getvalue())
        result = json.loads(output.getvalue())
        return Path(result["ai_review"]), result["review_issues"]

    def filled_record(self):
        path, _ = self.compile()
        record = json.loads(path.read_text(encoding="utf-8"))
        for i, (name, question) in enumerate(cs.story_review.ROUNDS.items()):
            shot = self.data["shots"][i]
            record["自审"][name].update({
                "镜号": shot["id"], "原文证据": shot["on_screen"],
                question: f"核对{shot['purpose']}", "修改或保留理由": "保留动作，后镜接反应。",
                "评分": 8, "有阻断": False,
            })
        path.write_text(json.dumps(record), encoding="utf-8")
        return path, record

    def test_three_reading_copies_hold_back_homepage_prompts_and_verdict(self):
        self.data["shots"][3]["cuts"][1]["choice_overlay"]["badge"] = "误选"
        self.save()
        path, issues = self.compile()
        self.assertEqual(len(issues), 6)
        self.assertEqual(path.parent.parent, self.root / "preview" / "ai_review")
        opening, story, silent = [(path.parent / f"{name}.md").read_text(encoding="utf-8")
                                  for name in ("opening", "story", "silent")]
        for text in (opening, story, silent):
            self.assertIn("绸突然绷直", text)
            for secret in ("双人赛最后一步", "她亲手丢掉资格", "一个人的终点", "误选", "if_line", "图片1", "assets/"):
                self.assertNotIn(secret, text)
        self.assertIn("跨过三秒", opening)
        self.assertNotIn("男生一膝跪地", opening)
        self.assertNotIn("蓝队两人", opening)
        self.assertIn("男生一膝跪地", silent)
        for line in ("再等你，第一就没了！", "松手抢第一", "双人赛 · 决赛"):
            self.assertIn(line, story)
            self.assertNotIn(line, silent)

    def test_opening_hides_later_cut_within_one_shot_and_preserves_whole_voice(self):
        shot = self.data["shots"][1]
        shot["cuts"] = [{"at": 0, "video": shot["video"], "caption": "none"},
                        {"at": 0.5, "video": "assets/reaction.mp4", "context_hook": "后半才提示"}]
        self.save()
        path, _ = self.compile()
        for line in (shot["subtitle"], "后半才提示"):
            self.assertNotIn(line, (path.parent / "opening.md").read_text(encoding="utf-8"))
            self.assertIn(line, (path.parent / "story.md").read_text(encoding="utf-8"))

    def test_linear_story_uses_same_rounds_without_fictitious_choice(self):
        self.data["sop_mode"] = "story_cta"
        for index in (3, 7):
            shot = self.data["shots"][index]
            shot["stage"] = "story"
            shot.pop("cuts")
            shot.pop("music_drop")
        self.data["shots"][3]["on_screen"] = "她看了一眼身后的影子，手指松开。"
        self.save()
        path, _ = self.filled_record()
        self.assertEqual(self.compile(check=True), (path, []))
        story = (path.parent / "story.md").read_text(encoding="utf-8")
        self.assertIn("把红绸收进自己怀里", story)
        self.assertNotIn("选项", story)
        self.assertNotIn("印章", story)

    def test_ambiguous_shot_ids_or_missing_silent_actions_need_revision(self):
        self.data["shots"][2]["id"] = "V2"
        self.data["shots"][4].pop("on_screen")
        self.save()
        self.compile()
        _, issues = self.compile(check=True, expected=2)
        self.assertTrue(any("镜号重复" in issue for issue in issues))
        self.assertTrue(any("V5 缺少 on_screen" in issue for issue in issues))

    def test_read_only_check_rejects_missing_partial_and_malformed_records(self):
        path, _ = self.compile(check=True, expected=2)
        self.assertFalse(path.parent.exists())
        self.compile()
        self.assertEqual(len(self.compile(check=True, expected=2)[1]), 6)
        path.write_text("{broken", encoding="utf-8")
        self.assertIn("无法读取", self.compile()[1][0])
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    def test_low_score_blocker_wrong_shot_dialogue_only_or_duplicate_verdict_fails(self):
        path, record = self.filled_record()
        rounds = record["自审"]
        first, second, _, visual, _, _ = rounds.values()
        first_question, second_question, *_ = cs.story_review.ROUNDS.values()
        cases = [
            (first, "评分", 7.9, "需返工"),
            (first, "有阻断", True, "需返工"),
            (first, "评分", True, "有效评分"),
            (first, "镜号", "V99", "证据与镜号"),
            (first, "原文证据", "字幕", "证据与镜号"),
            (visual, "原文证据", "松手抢第一", "证据与镜号"),
            (second, second_question, first[first_question], "重复"),
        ]
        for row, key, value, message in cases:
            with self.subTest(key=key, value=value):
                previous, row[key] = row[key], value
                path.write_text(json.dumps(record), encoding="utf-8")
                self.assertIn(message, self.compile(check=True, expected=2)[1][0])
                row[key] = previous

    def test_recompile_preserves_notes_and_new_revision_cannot_reuse_them(self):
        path, _ = self.filled_record()
        original = path.read_bytes()
        self.assertEqual(self.compile(), (path, []))
        self.assertEqual(self.compile(check=True), (path, []))
        self.data["shots"][1]["on_screen"] += "他看向队友。"
        self.save()
        self.compile(check=True, expected=2)
        updated, issues = self.compile()
        self.assertNotEqual(updated, path)
        self.assertEqual(len(issues), 6)
        updated.write_bytes(original)
        self.assertIn("版本不符", self.compile(check=True, expected=2)[1][0])
        self.assertEqual(path.read_bytes(), original)

    def test_timing_alone_invalidates_previous_review(self):
        path, _ = self.filled_record()
        edit, jobs = cs.compile_storyboard(self.data, source=self.source)
        edit["segments"][1]["seconds"] += 0.2
        updated, issues = cs.story_review.review_packet(self.root / "preview", self.data, edit, jobs,
                                                       cs._viewer_lines, check_only=True)
        self.assertNotEqual(updated, path)
        self.assertTrue(issues)
