"""prompting.py 與 engine_sdxl.build 的單元測試：假 LLM，不碰 GPU、不連網。python -m unittest test_prompting"""
import unittest

import engine_sdxl
import prompting


class TranslateTests(unittest.TestCase):
    def fake(self, reply=None, exc=None):
        calls = []

        def post(url, body, timeout):
            calls.append((url, body))
            if exc:
                raise exc
            return {"message": {"content": reply}}
        return post, calls

    def test_english_passthrough_no_llm_call(self):
        post, calls = self.fake("x")
        self.assertEqual(prompting.translate("a cat on a sofa", post=post, pick=lambda: "qwen3:14b"), ("a cat on a sofa", ""))
        self.assertEqual(calls, [])

    def test_chinese_translated_via_gate(self):
        post, calls = self.fake('Prompt: "an old fisherman, weathered face, window light"')
        out, note = prompting.translate("窗邊的老漁夫", post=post, pick=lambda: "gpt-oss:20b")
        self.assertEqual(out, "an old fisherman, weathered face, window light")
        self.assertEqual(note, "")
        url, body = calls[0]
        self.assertTrue(url.startswith("http://127.0.0.1:11436/"))        # 走 GPU 仲裁器，不直接打 Ollama
        self.assertEqual(body["think"], "low")
        self.assertEqual(body["messages"][1]["content"], "窗邊的老漁夫")

    def test_qwen_think_off_and_think_tags_removed(self):
        post, calls = self.fake("<think>hmm</think> a red apple")
        self.assertEqual(prompting.translate("紅蘋果", post=post, pick=lambda: "qwen3:14b")[0], "a red apple")
        self.assertIs(calls[0][1]["think"], False)

    def test_fallbacks(self):
        post, _ = self.fake(exc=OSError("down"))
        out, note = prompting.translate("紅蘋果", post=post, pick=lambda: "qwen3:14b")
        self.assertEqual(out, "紅蘋果")
        self.assertIn("沒有回應", note)
        for bad in ("", "紅色的蘋果"):
            post, _ = self.fake(bad)
            out, note = prompting.translate("紅蘋果", post=post, pick=lambda: "qwen3:14b")
            self.assertEqual(out, "紅蘋果")
            self.assertIn("翻譯失敗", note)

    def test_length_capped(self):
        post, _ = self.fake("word " * 500)
        self.assertLessEqual(len(prompting.translate("很長", post=post, pick=lambda: "qwen3:14b")[0]), prompting.MAX_CHARS)


class BuildTests(unittest.TestCase):
    def test_photo_portrait_gets_prefix_and_lora(self):
        b = engine_sdxl.build("portrait of an old man, window light")
        self.assertTrue(b["prompt"].startswith("RAW photo, "))
        self.assertIn(engine_sdxl.LORA_TRIGGER, b["prompt"])
        self.assertEqual(b["lora"], engine_sdxl.LORA_SCALE)
        self.assertIn("painting", b["negative"])

    def test_non_person_no_prefix_no_lora(self):
        b = engine_sdxl.build("a mountain lake at sunrise")
        self.assertEqual(b["prompt"], "a mountain lake at sunrise")
        self.assertEqual(b["lora"], 0.0)

    def test_styled_person_not_forced_to_photo(self):
        b = engine_sdxl.build("oil painting of an old fisherman, impressionist")
        self.assertFalse(b["prompt"].startswith("RAW photo"))
        self.assertEqual(b["lora"], 0.0)
        self.assertNotIn("painting", b["negative"])
        self.assertNotIn("cartoon", engine_sdxl.build("anime girl, cel shading")["negative"])


class FitTests(unittest.TestCase):
    def test_drops_trailing_phrases_to_fit_77_tokens(self):
        long = "old fisherman, " + ", ".join(f"detail number {i}" for i in range(40))
        fitted, dropped = engine_sdxl.fit(long)
        self.assertTrue(fitted.startswith("old fisherman"))
        self.assertLessEqual(engine_sdxl.count_tokens(engine_sdxl.build(fitted)["prompt"]), engine_sdxl.CLIP_TOKENS)
        self.assertTrue(dropped.endswith("detail number 39"))

    def test_short_untouched(self):
        self.assertEqual(engine_sdxl.fit("a cat, on a sofa"), ("a cat, on a sofa", ""))


if __name__ == "__main__":
    unittest.main()


class TargetTranslateTests(unittest.TestCase):
    def post(self, *outs):
        it = iter(outs)
        return lambda url, body, t: {"message": {"content": next(it)}}

    def test_cleans_and_retries(self):
        import prompting
        self.assertEqual(prompting.translate_target("牛仔褲", post=self.post("牛仔褲", "Jeans."), pick=lambda: "m"), "jeans")
        self.assertEqual(prompting.translate_target("背景", post=self.post("背景 -> background"), pick=lambda: "m"), "background")

    def test_english_passthrough_and_failure(self):
        import prompting
        self.assertEqual(prompting.translate_target(" the cup "), "the cup")
        self.assertEqual(prompting.translate_target("杯子", post=self.post("杯子", "杯子"), pick=lambda: "m"), "")
