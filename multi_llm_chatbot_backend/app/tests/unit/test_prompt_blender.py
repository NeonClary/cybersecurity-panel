"""Blender treats house rules as material to rephrase, not a fixed contract."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml

from app.core.prompt_blender import blender_system_prompt, materials_for


class TestPromptBlender(unittest.TestCase):
    def test_rules_are_materials_and_not_a_strict_contract(self):
        persona = SimpleNamespace(
            id="smb_advisor",
            name="Small Business Security Advisor",
            role="Minimum Viable Security Stack",
            system_prompt="You count dollars.",
        )
        materials = materials_for(persona, "goal: IG1")
        instruction = blender_system_prompt(persona)
        self.assertIn("RULES AND ANSWER SHAPE", materials)
        self.assertIn("rephrase and loosen", materials)
        self.assertIn("### Thought", materials)
        self.assertNotIn("ROLE SLOT", materials)
        self.assertNotIn("PANEL LENS", materials)
        self.assertIn("smaller language model", instruction)
        self.assertIn("24 billion", instruction)
        self.assertIn("already state each", instruction)
        self.assertNotIn("never share the same", instruction)
        self.assertNotIn("Keep the three sections", instruction)
        self.assertIn("kitchen table", instruction)

    def test_real_briefs_state_shared_rules_once(self):
        root = Path(__file__).resolve().parents[4]
        with open(root / "cybersecurity_config.yaml", encoding="utf-8") as fh:
            base = yaml.safe_load(fh)["personas"]["base_prompt"].strip()
        once = (
            "You are one specialist on a panel",
            "GitHub-Flavored Markdown",
            "first-level answer",
            "YOUR role only",
            "give-and-take",
        )
        absent = (
            "ROLE SLOT",
            "PANEL LENS",
            "PANEL ROLE",
            "Example of your shape",
            "smart TV",
            "Phrase it freshly",
            "Fill slots as",
        )
        persona_dir = root / "personas" / "cyber_advisors"
        for path in sorted(persona_dir.glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            persona = SimpleNamespace(
                id=data["id"],
                name=data["name"],
                role=data["role"],
                system_prompt=f"{data['persona_prompt'].strip()}\n\n{base}",
            )
            materials = materials_for(persona, "goal: IG1")
            for phrase in once:
                self.assertEqual(
                    materials.count(phrase),
                    1,
                    f"{data['id']} repeats {phrase!r}",
                )
            for phrase in absent:
                self.assertNotIn(phrase, materials, data["id"])
            verb_count = materials.count("To [verb]")
            limit = 2 if data["id"] == "jerry_huaute" else 1
            self.assertEqual(verb_count, limit, data["id"])
