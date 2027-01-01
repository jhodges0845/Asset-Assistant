# SPDX-License-Identifier: GPL-3.0-or-later

import unittest

from blender_adapter.animation_json_contract import enhance_context_payload


class AnimationJsonContractTests(unittest.TestCase):
    def test_context_teaches_llm_coordinate_and_return_contract(self):
        payload = {
            "schema": "asset_assistant.animation_context.v1",
            "instructions": {},
            "asset": {"type": "human", "source": "GENERATED"},
            "rig": {
                "signature": "rig-123",
                "bones": [
                    {"name": "hips", "parent": None},
                    {"name": "spine", "parent": "hips"},
                ],
            },
            "scene": {"fps": 30.0, "scale_length": 1.0},
            "reference_animation": None,
        }

        result = enhance_context_payload(payload, addon_version=(1, 2, 3))

        self.assertEqual("Asset Assistant", result["asset_assistant"]["product"])
        self.assertEqual("1.2.3", result["asset_assistant"]["addon_version"])
        self.assertEqual("+Y", result["coordinate_conventions"]["character_forward_axis"])
        self.assertEqual("-X", result["coordinate_conventions"]["character_right_axis"])
        self.assertEqual("https://github.com/jhodges0845/Asset-Assistant", result["asset_assistant"]["repository"])
        self.assertEqual("https://github.com/jhodges0845/Asset-Assistant/blob/main/docs/animation-llm-json.md",
                         result["asset_assistant"]["documentation"])
        self.assertEqual("+Z", result["coordinate_conventions"]["world_up_axis"])
        self.assertEqual(["hips", "spine"], result["authoring_contract"]["allowed_bones"])
        self.assertIn("+Y", result["authoring_contract"]["movement_semantics"]["forward_lean"])
        self.assertEqual("rig-123", result["return_schema_example"]["target"]["rig_signature"])
        self.assertEqual(30.0, result["return_schema_example"]["clip"]["fps"])
        self.assertIn("hips", result["return_schema_example"]["keyframes"][0]["bones"])
        self.assertEqual("IN_PLACE", result["instructions"]["root_motion_default"])

    def test_stock_forward_axis_matches_current_provider_rest_skeletons(self):
        from object_core.objects import get_provider

        for key, forward_bone, side_bone, expected_right in (
            ("human", "foot.left", "upper_leg.right", "-X"),
            ("quadruped", "head", "hind_upper.right", "+X"),
            ("avian", "head", "leg.upper.right", "+X"),
        ):
            with self.subTest(provider=key):
                provider = get_provider(key)
                values = {field.key: field.default for field in provider.parameters}
                skeleton = provider.skeleton(values)
                bones = {bone.name: bone for bone in skeleton.bones}
                forward = bones[forward_bone]
                self.assertGreater(forward.tail[1], forward.head[1])
                right = bones[side_bone]
                self.assertGreater((-1 if expected_right == "-X" else 1) * right.head[0], 0)
                context = enhance_context_payload({
                    "asset": {"type": key, "source": "GENERATED"},
                    "rig": {"signature": "rig", "bones": [{"name": forward_bone}]},
                })
                self.assertEqual("+Y", context["coordinate_conventions"]["character_forward_axis"])
                self.assertEqual(expected_right, context["coordinate_conventions"]["character_right_axis"])

    def test_imported_and_unknown_rig_heading_is_not_assumed(self):
        for asset in ({"type": "human", "source": "ADOPTED"}, {"type": "RIGGED"}, {}):
            with self.subTest(asset=asset):
                result = enhance_context_payload({"asset": asset, "rig": {"bones": [{"name": "root"}]}})
                axes = result["coordinate_conventions"]
                self.assertEqual("UNKNOWN", axes["character_forward_axis"])
                self.assertEqual("UNKNOWN", axes["character_right_axis"])
                self.assertIn("not inferred", axes["character_axis_scope"])
                self.assertIn("artist-specified", result["authoring_contract"]["movement_semantics"]["forward"])

    def test_contract_requires_json_only_and_no_invented_bones(self):
        result = enhance_context_payload({
            "instructions": {},
            "rig": {"signature": "x", "bones": [{"name": "root"}]},
            "scene": {"fps": 24.0},
        })

        self.assertIn("JSON only", result["instructions"]["read_first"])
        rules = " ".join(result["authoring_contract"]["rules"])
        self.assertIn("invent bones", rules)
        self.assertIn("in-place", rules)


if __name__ == "__main__":
    unittest.main()
