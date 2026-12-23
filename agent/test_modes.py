"""Check what each set of keys gives, without contacting any provider."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import brains
from keycheck import KeyStatus, provider_of
from modes import choose


def statuses(**tiers):
    return [KeyStatus(provider, tier) for provider, tier in tiers.items()]


class Modes(unittest.TestCase):
    def test_any_single_key_works(self):
        for state, mode in (("paid", "paid"), ("free", "free")):
            for provider in ("openai", "anthropic", "gemini", "openrouter", "groq"):
                with self.subTest(provider=provider, state=state):
                    if state == "free" and provider in ("openai", "anthropic"):
                        continue  # they have no free tier
                    plan = choose(statuses(**{provider: state}))
                    self.assertEqual(plan.mode, mode)
                    self.assertTrue(plan.planner.startswith(provider + ":"))
                    self.assertTrue(plan.smart.startswith(provider + ":"))

    def test_paid_wins_over_free(self):
        plan = choose(statuses(gemini="free", groq="free", anthropic="paid"))
        self.assertEqual((plan.mode, plan.frames), ("paid", "every_step"))
        self.assertTrue(plan.planner.startswith("anthropic:"))

    def test_free_openrouter_uses_only_free_models(self):
        plan = choose(statuses(openrouter="free"))
        self.assertTrue(plan.planner.endswith(":free") and plan.smart.endswith(":free"))

    def test_nothing_that_works(self):
        plan = choose(statuses(gemini="invalid", openai="no_credit", groq="rate_limited"))
        self.assertEqual((plan.mode, plan.planner), ("none", None))
        self.assertIn("Add a working key", " ".join(plan.advice))
        self.assertEqual(choose(statuses(ollama="local", openai="invalid")).mode, "offline")

    def test_order_of_the_checks_does_not_matter(self):
        keys = statuses(anthropic="paid", openai="paid", gemini="free", ollama="local")
        self.assertEqual(choose(keys), choose(list(reversed(keys))))

    def test_no_retired_model(self):
        names = " ".join(m for t in brains.MODELS.values() for tier in t.values() for m in tier)
        self.assertNotIn("gpt-5-mini", names)

    def test_own_choice_wins(self):
        self.assertEqual(choose(statuses(openai="paid"), {"planner": "openai:custom"}).planner, "openai:custom")

    def test_a_pasted_key_tells_its_provider(self):
        for key, name in (("sk-ant-x", "anthropic"), ("sk-or-v1-x", "openrouter"), ("gsk_x", "groq"), ("AIzaX", "gemini"),
                          ("sk-proj-x", "openai"), (" sk-x ", "openai"), ("hello", ""), ("", "")):
            self.assertEqual(provider_of(key), name)


if __name__ == "__main__":
    unittest.main()
