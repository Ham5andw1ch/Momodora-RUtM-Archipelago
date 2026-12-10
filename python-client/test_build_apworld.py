import unittest

from build_apworld import (
    REPEATED_ITEM_POOL_ENTRY,
    UNIQUE_ITEM_POOL_ENTRY,
    ensure_unique_item_pool_entries,
    move_cinder_side_whiteleaf_vitality_fragment,
    remove_karst_city_bellflower_dash_requirement,
)


class ItemPoolPackagingTests(unittest.TestCase):
    def test_repeated_quantities_create_distinct_item_objects(self):
        source = (
            "def create_items():\n"
            "    item_pool = []\n"
            "    player = 1\n"
            "    for item, amount in [(\"Ivory Bug\", 3)]:\n"
            f"        {REPEATED_ITEM_POOL_ENTRY}\n"
            "    return item_pool\n"
        )
        packaged = ensure_unique_item_pool_entries(source)
        namespace = {"create_item": lambda name, player: object()}
        exec(compile(packaged, "<packaged-items>", "exec"), namespace)

        items = namespace["create_items"]()

        self.assertEqual(len(items), 3)
        self.assertEqual(len({id(item) for item in items}), 3)
        self.assertIn(UNIQUE_ITEM_POOL_ENTRY, packaged)

    def test_already_fixed_upstream_source_is_preserved(self):
        source = f"    {UNIQUE_ITEM_POOL_ENTRY}\n"

        self.assertEqual(ensure_unique_item_pool_entries(source), source)

    def test_unrecognized_or_ambiguous_upstream_source_fails(self):
        for source in (
            "item_pool += [create_item(item, player)] * (amount - 1)",
            f"{REPEATED_ITEM_POOL_ENTRY}\n{REPEATED_ITEM_POOL_ENTRY}",
            f"{REPEATED_ITEM_POOL_ENTRY}\n{UNIQUE_ITEM_POOL_ENTRY}",
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, "item pool construction changed"):
                    ensure_unique_item_pool_entries(source)


class DashFragmentRulePackagingTests(unittest.TestCase):
    def test_karst_city_bellflower_does_not_require_dash_fragment(self):
        source = (
            "    reqs_dash_fragment = [\n"
            "        'Bellflower - Karst City', # Castle + one other, but idk which\n"
            "        'Vitality Fragment 1 - Sacred Ordalia Grove',\n"
            "    ]\n"
            "    for location in reqs_dash_fragment:\n"
            "        add_rule(world.get_location(location, player), "
            "lambda state: state.has(\"Crest Fragment - Dash\", player))\n"
        )

        packaged = remove_karst_city_bellflower_dash_requirement(source)

        self.assertNotIn("'Bellflower - Karst City'", packaged)
        self.assertIn("'Vitality Fragment 1 - Sacred Ordalia Grove'", packaged)
        self.assertIn('state.has("Crest Fragment - Dash", player)', packaged)

    def test_already_removed_karst_city_requirement_is_preserved(self):
        source = (
            "    reqs_dash_fragment = [\n"
            "        'Vitality Fragment 1 - Sacred Ordalia Grove',\n"
            "    ]\n"
        )

        self.assertEqual(remove_karst_city_bellflower_dash_requirement(source), source)

    def test_unrecognized_or_ambiguous_dash_fragment_rules_fail(self):
        for source in (
            "    reqs_dash_fragment = [\n",
            "    reqs_dash_fragment = [\n"
            "        'Bellflower - Karst City',\n"
            "        'Bellflower - Karst City',\n"
            "    ]\n",
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, "upstream"):
                    remove_karst_city_bellflower_dash_requirement(source)


class WhiteleafVitalityRegionPackagingTests(unittest.TestCase):
    def test_cinder_side_fragment_is_assigned_to_cinder_region(self):
        source = (
            "    'Cinder Chambers': {\n"
            "        'Cinder Key': LocationData(5),\n"
            "    },\n\n"
            "    'Frore Ciele': {\n"
            "    },\n\n"
            "    'Whiteleaf Memorial Park': {\n"
            "        'Bellflower - Whiteleaf Memorial Park': LocationData(26),\n"
            "        'Vitality Fragment - Whiteleaf Memorial Park': LocationData(44, vitality_fragment=True),\n"
            "        'Ivory Bug 1 - Whiteleaf Memorial Park': LocationData(66, ivory_bug=True),\n"
            "    },\n\n"
            "    'Royal Pinacotheca': {\n"
            "    },\n"
        )

        packaged = move_cinder_side_whiteleaf_vitality_fragment(source)
        cinder = packaged.split("    'Cinder Chambers': {\n", 1)[1].split("\n    },", 1)[0]
        whiteleaf = packaged.split("    'Whiteleaf Memorial Park': {\n", 1)[1].split("\n    },", 1)[0]

        self.assertIn("'Vitality Fragment - Whiteleaf Memorial Park': LocationData(44, vitality_fragment=True),", cinder)
        self.assertNotIn("'Vitality Fragment - Whiteleaf Memorial Park'", whiteleaf)
        self.assertIn("'Bellflower - Whiteleaf Memorial Park': LocationData(26)", whiteleaf)
        self.assertIn("'Ivory Bug 1 - Whiteleaf Memorial Park': LocationData(66, ivory_bug=True)", whiteleaf)

    def test_upstream_already_assigning_fragment_to_cinder_is_preserved(self):
        source = (
            "    'Cinder Chambers': {\n"
            "        'Vitality Fragment - Whiteleaf Memorial Park': LocationData(44, vitality_fragment=True),\n"
            "    },\n\n"
            "    'Frore Ciele': {\n"
            "    },\n\n"
            "    'Whiteleaf Memorial Park': {\n"
            "    },\n\n"
            "    'Royal Pinacotheca': {\n"
            "    },\n"
        )

        self.assertEqual(move_cinder_side_whiteleaf_vitality_fragment(source), source)

    def test_unrecognized_or_ambiguous_whiteleaf_location_mapping_fails(self):
        source = (
            "    'Cinder Chambers': {\n"
            "    },\n\n"
            "    'Frore Ciele': {\n"
            "    },\n\n"
            "    'Whiteleaf Memorial Park': {\n"
            "    },\n"
            "    'Royal Pinacotheca': {\n"
            "    },\n"
        )
        duplicate = source.replace(
            "    'Whiteleaf Memorial Park': {\n",
            "    'Whiteleaf Memorial Park': {\n"
            "        'Vitality Fragment - Whiteleaf Memorial Park': LocationData(44, vitality_fragment=True),\n"
            "        'Vitality Fragment - Whiteleaf Memorial Park': LocationData(44, vitality_fragment=True),\n",
        )

        for invalid in (source, duplicate, source.replace("    'Cinder Chambers': {", "    'Other Region': {")):
            with self.subTest(source=invalid):
                with self.assertRaisesRegex(ValueError, "upstream"):
                    move_cinder_side_whiteleaf_vitality_fragment(invalid)


if __name__ == "__main__":
    unittest.main()
