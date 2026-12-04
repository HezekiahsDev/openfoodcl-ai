import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfoodcl_ai.ingestion import culinarydb, flavordb, foodb, foodb_csv
from openfoodcl_ai.normalization import matching
from openfoodcl_ai.normalization.decisions import merge_decisions
from openfoodcl_ai.normalization.matching import (
    MIN_ENTITY_OVERLAP,
    summarize_entity_check,
)
from openfoodcl_ai.normalization.names import (
    leading_match_key,
    match_key,
    normalize_name,
    split_synonyms,
)
from openfoodcl_ai.storage.warehouse import (
    build_warehouse,
    export_review_queue,
    open_warehouse,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
REGISTRY = Path(__file__).parents[2] / "config" / "data_sources.toml"


class NameTests(unittest.TestCase):
    def test_normalizes_case_accents_separators_and_spaces(self) -> None:
        self.assertEqual(normalize_name("Pepper=Bell "), "pepper bell")
        self.assertEqual(normalize_name("pepper-bell"), "pepper bell")
        self.assertEqual(normalize_name("  Crème  Fraîche! "), "creme fraiche")
        self.assertEqual(normalize_name("5'-Ribonucleotides"), "5 ribonucleotides")
        self.assertIsNone(normalize_name("  ;  "))
        self.assertIsNone(normalize_name(None))

    def test_splits_synonyms_without_repeats(self) -> None:
        self.assertEqual(
            split_synonyms("corn; corn=flour, Corn ;"), ["corn", "corn flour"]
        )
        self.assertEqual(split_synonyms(None), [])

    def test_match_key_drops_brackets_and_plurals(self) -> None:
        self.assertEqual(match_key("Chickpeas (garbanzo beans)"), "chickpea")
        self.assertEqual(match_key("Tomatoes, raw"), "tomato raw")
        self.assertEqual(match_key("Berries"), "berry")
        self.assertEqual(match_key("Asparagus"), "asparagus")
        self.assertEqual(match_key("Peas"), "pea")
        self.assertIsNone(match_key("(only brackets)"))

    def test_leading_match_key_ignores_commas_in_brackets(self) -> None:
        self.assertEqual(
            leading_match_key("Chickpeas (garbanzo beans, bengal gram), mature seeds, raw"),
            "chickpea",
        )
        self.assertEqual(leading_match_key("Peppers, sweet, green, raw"), "pepper")
        self.assertIsNone(leading_match_key("Chickpea flour (besan, fine)"))


class EntityCheckVerdictTests(unittest.TestCase):
    def test_verdicts(self) -> None:
        enough = MIN_ENTITY_OVERLAP + 5
        self.assertEqual(
            summarize_entity_check([], 0)["verdict"], "unconfirmed_no_flavordb_entities"
        )
        self.assertEqual(
            summarize_entity_check([True] * (MIN_ENTITY_OVERLAP - 1), 50)["verdict"],
            "unconfirmed_insufficient_overlap",
        )
        self.assertEqual(summarize_entity_check([True] * enough, 50)["verdict"], "consistent")
        mostly = [True] * (enough - 5) + [False] * 5
        summary = summarize_entity_check(mostly, 50)
        self.assertEqual(summary["verdict"], "inconsistent")
        self.assertEqual(summary["agreement_rate"], 0.8)


class WarehouseTestCase(unittest.TestCase):
    """Shared setup for tests that stage sources and build a warehouse."""

    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.roots = {"raw_root": self.root / "raw", "staged_root": self.root / "staged"}

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _build(self) -> dict:
        return build_warehouse(
            self.root / "staged", self.root / "curated", REGISTRY, self.decisions
        )

    @property
    def decisions(self) -> Path:
        return self.root / "match_decisions.csv"

    def _stage_pubchem(self, compounds: list[dict]) -> None:
        run = self.root / "staged" / "pubchem" / "20260101T000000000000Z"
        run.mkdir(parents=True)
        (run / "compounds.json").write_text(json.dumps({"compounds": compounds}))
        (run / "manifest.json").write_text(
            json.dumps({"validation_status": "passed", "source_registry_id": "pubchem"})
        )

    def _stage_flavordb_entities(self, entities: dict[int, str]) -> None:
        paths = []
        for entity_id, name in entities.items():
            path = self.root / f"entity_{entity_id}.json"
            path.write_text(
                json.dumps(
                    {
                        "entity_id": entity_id,
                        "entity_alias_readable": name,
                        "category_readable": "Test",
                        "molecules": [],
                    }
                )
            )
            paths.append(path)
        flavordb.run_ingestion(paths, **self.roots)

    def _stage_culinarydb_with_second_corn(self) -> None:
        # Two ingredients share the synonym "corn", so a food named "Corn" is ambiguous.
        folder = self.root / "culinarydb"
        shutil.copytree(FIXTURES / "culinarydb", folder)
        with (folder / "02_Ingredients.csv").open("a", encoding="utf-8") as handle:
            handle.write("Sweet Corn,sweet corn; corn,57,Maize\n")
        culinarydb.run_ingestion(folder, **self.roots)

    def _stage_fdc(self, descriptions: dict[int, str]) -> None:
        run = self.root / "staged" / "food_data_central" / "20260101T000000000000Z"
        run.mkdir(parents=True)
        foods = [
            {"fdcId": fdc_id, "dataType": "Foundation", "description": description}
            for fdc_id, description in descriptions.items()
        ]
        (run / "query_01.json").write_text(
            json.dumps({"foodSearchCriteria": {"query": "test"}, "foods": foods})
        )
        (run / "manifest.json").write_text(
            json.dumps({"validation_status": "passed", "source_registry_id": "food_data_central"})
        )


class LinkingInWarehouseTests(WarehouseTestCase):
    def test_links_flavordb_molecules_to_pubchem_and_foodb_by_shared_id(self) -> None:
        flavordb.run_ingestion(
            (FIXTURES / "flavordb_entity.json", FIXTURES / "flavordb_molecule.json"), **self.roots
        )
        foodb_csv.run_csv_ingestion(FIXTURES / "foodb_csv", ["FDB900001"], **self.roots)
        self._stage_pubchem(
            [
                {
                    "cid": 900000001,
                    "found": True,
                    "properties": {
                        "Title": "Synthetic flavor molecule",
                        "MolecularWeight": "46.07",
                        "MolecularFormula": "C2H6O",
                    },
                },
                {"cid": 900000002, "found": False, "properties": {}},
            ]
        )

        manifest = self._build()

        with open_warehouse(self.root / "curated") as connection:
            links = connection.execute(
                "SELECT cid, target_source, target_record_id, status, names_agree "
                "FROM molecule_links ORDER BY ALL"
            ).fetchall()
            molecules = connection.execute(
                "SELECT cid, name, pubchem_found, molecular_weight, flavordb_entity_ids "
                "FROM molecules ORDER BY cid"
            ).fetchall()

        self.assertEqual(
            links,
            [
                # Same ID, but FooDB names the compound differently: held for review.
                (900000001, "foodb", "FDB900001", "needs_review", False),
                # Same ID, and the names agree once case is ignored.
                (900000001, "pubchem", "900000001", "confirmed", True),
                # FDB900002 exists in FooDB but wasn't selected when staging.
                (900000002, "foodb", "FDB900002", "not_staged", None),
                (900000002, "pubchem", "900000002", "not_found_in_target", None),
            ],
        )
        self.assertEqual(
            molecules,
            [
                (900000001, "Synthetic flavor molecule", True, 46.07, [900001]),
                (900000002, "Synthetic Aroma Molecule", False, None, []),
            ],
        )
        self.assertEqual(
            manifest["linking"]["molecule_link_status_counts"],
            {
                "foodb": {"needs_review": 1, "not_staged": 1},
                "pubchem": {"confirmed": 1, "not_found_in_target": 1},
            },
        )

    def test_flavordb_molecules_not_looked_up_in_pubchem(self) -> None:
        flavordb.run_ingestion((FIXTURES / "flavordb_molecule.json",), **self.roots)

        manifest = self._build()

        self.assertEqual(
            manifest["linking"]["molecule_link_status_counts"]["pubchem"],
            {"not_looked_up": 1},
        )

    def test_checks_culinarydb_and_flavordb_entity_ids(self) -> None:
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **self.roots)
        entities = {
            # Same ID and name as CulinaryDB's "Egg".
            0: {"entity_alias_readable": "Egg"},
            # Matches CulinaryDB's synonym "capsicum".
            362: {"entity_alias_readable": "Capsicum", "entity_alias_synonyms": "sweet pepper"},
            # Same ID, different ingredient.
            56: {"entity_alias_readable": "Walnut"},
        }
        paths = []
        for entity_id, fields in entities.items():
            path = self.root / f"entity_{entity_id}.json"
            path.write_text(
                json.dumps(
                    {"entity_id": entity_id, "category_readable": "Test", "molecules": [], **fields}
                )
            )
            paths.append(path)
        # FlavorDB IDs start at 1 in the importer's validation, so stage ID 0 by hand.
        flavordb.run_ingestion(paths[1:], **self.roots)
        run = next((self.root / "staged" / "flavordb").iterdir())
        (run / "entity_0.json").write_text(
            json.dumps({"source": "FlavorDB", "entity": {"entity_id": 0, **entities[0]}})
        )

        manifest = self._build()

        with open_warehouse(self.root / "curated") as connection:
            checks = connection.execute(
                "SELECT entity_id, names_agree, matched_on FROM entity_id_checks ORDER BY entity_id"
            ).fetchall()
        self.assertEqual(checks, [(0, True, "name"), (56, False, None), (362, True, "synonym")])
        check = manifest["linking"]["entity_id_check"]
        self.assertEqual(check["verdict"], "unconfirmed_insufficient_overlap")
        self.assertEqual((check["shared_ids"], check["names_agree"]), (3, 2))

    def test_reports_unconfirmed_without_flavordb_entities(self) -> None:
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **self.roots)

        check = self._build()["linking"]["entity_id_check"]

        self.assertEqual(check["verdict"], "unconfirmed_no_flavordb_entities")
        self.assertIsNone(check["agreement_rate"])


class IngredientTablesTests(WarehouseTestCase):
    def test_builds_ingredients_names_and_recipes(self) -> None:
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **self.roots)

        manifest = self._build()

        with open_warehouse(self.root / "curated") as connection:
            ingredients = connection.execute(
                "SELECT ingredient_id, normalized_name, kind FROM ingredients"
            ).fetchall()
            names = connection.execute(
                "SELECT name, name_type FROM ingredient_names "
                "WHERE ingredient_id = 'culinarydb:362' ORDER BY name"
            ).fetchall()
            recipes = connection.execute(
                "SELECT recipe_id, ingredient_count FROM recipes"
            ).fetchall()
            uses = connection.execute(
                "SELECT original_names FROM recipe_ingredients "
                "WHERE recipe_id = 'culinarydb:1' AND ingredient_id = 'culinarydb:362'"
            ).fetchall()

        self.assertEqual(
            ingredients,
            [
                ("culinarydb:0", "egg", "ingredient"),
                ("culinarydb:56", "corn", "ingredient"),
                ("culinarydb:362", "bell pepper", "ingredient"),
                ("culinarydb:2000", "garam masala", "compound_ingredient"),
            ],
        )
        self.assertEqual(
            names,
            [("bell pepper", "name"), ("capsicum", "synonym"), ("pepper bell", "synonym")],
        )
        # Recipe 1 uses the pepper under two original names: one ingredient row.
        # Recipe 2's "mystery spice" (999) is counted but isn't in the ingredient list.
        self.assertEqual(
            recipes, [("culinarydb:1", 2), ("culinarydb:2", 2), ("culinarydb:3", 0)]
        )
        self.assertEqual(uses, [(["capsicum", "green bell pepper"],)])
        summary = manifest["linking"]["ingredients"]
        self.assertEqual((summary["ingredient_count"], summary["recipe_count"]), (4, 3))
        self.assertEqual(summary["recipe_ingredients_without_ingredient"], 1)

    def test_links_foods_by_exact_name(self) -> None:
        self._stage_culinarydb_with_second_corn()
        # IDs outside CulinaryDB's range, so only names can link them.
        self._stage_flavordb_entities({900: "Capsicum", 901: "Garam-Masala", 902: "Walnut"})
        self._stage_fdc({1: "Corn", 2: "Peppers, sweet, green, raw"})
        food = self.root / "foodb_food.json"
        food.write_text(
            json.dumps(
                {
                    "status": 200,
                    "value": [
                        {
                            "food_id": 900001,
                            "public_id": "FOOD900001",
                            "food_name": "Hen's egg",
                            "food_name_scientific": "Egg",
                        }
                    ],
                }
            )
        )
        foodb.run_json_file_ingestion((food,), **self.roots)

        manifest = self._build()

        with open_warehouse(self.root / "curated") as connection:
            links = connection.execute(
                "SELECT target_source, target_record_id, ingredient_id, method, "
                "candidate_count, status FROM ingredient_links ORDER BY ALL"
            ).fetchall()
            evidence = connection.execute(
                "SELECT evidence FROM ingredient_links WHERE target_record_id = '900'"
            ).fetchall()

        self.assertEqual(
            links,
            [
                ("flavordb", "900", "culinarydb:362", "exact_name", 1, "confirmed"),
                ("flavordb", "901", "culinarydb:2000", "exact_name", 1, "confirmed"),
                ("food_data_central", "1", "culinarydb:56", "exact_name", 2, "needs_review"),
                ("food_data_central", "1", "culinarydb:57", "exact_name", 2, "needs_review"),
                # No exact match: "Peppers" is similar to "pepper bell", so only suggested.
                ("food_data_central", "2", "culinarydb:362", "similar_name", 1, "suggested"),
                # Matched on FooDB's scientific name.
                ("foodb", "FOOD900001", "culinarydb:0", "exact_name", 1, "confirmed"),
            ],
        )
        self.assertEqual(evidence, [('name = ingredient synonym "capsicum"',)])
        summary = manifest["linking"]["ingredients"]
        self.assertEqual(
            summary["target_records_by_outcome"],
            {
                "flavordb": {"confirmed": 2, "needs_review": 0, "suggested": 0, "unmatched": 1},
                "food_data_central": {
                    "confirmed": 0,
                    "needs_review": 1,
                    "suggested": 1,
                    "unmatched": 0,
                },
                "foodb": {"confirmed": 1, "needs_review": 0, "suggested": 0, "unmatched": 0},
            },
        )
        self.assertEqual(
            summary["ingredients_with_confirmed_link"], {"flavordb": 2, "foodb": 1}
        )

    def test_links_flavordb_by_entity_id_only_when_ids_are_consistent(self) -> None:
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **self.roots)
        self._stage_flavordb_entities({56: "Corn", 362: "Sweet pepper"})
        query = (
            "SELECT target_record_id, ingredient_id, method, status FROM ingredient_links "
            "WHERE method = 'shared_id' ORDER BY ALL"
        )

        self._build()
        with open_warehouse(self.root / "curated") as connection:
            self.assertEqual(connection.execute(query).fetchall(), [])

        # Two shared IDs, one agreeing: lower the bar so the verdict is "consistent".
        with mock.patch.multiple(matching, MIN_ENTITY_OVERLAP=2, MIN_ENTITY_AGREEMENT=0.5):
            manifest = self._build()
        self.assertEqual(manifest["linking"]["entity_id_check"]["verdict"], "consistent")
        with open_warehouse(self.root / "curated") as connection:
            self.assertEqual(
                connection.execute(query).fetchall(),
                [
                    ("362", "culinarydb:362", "shared_id", "needs_review"),
                    ("56", "culinarydb:56", "shared_id", "confirmed"),
                ],
            )


class ReviewTests(WarehouseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self._stage_culinarydb_with_second_corn()
        self._stage_fdc(
            {
                1: "Corn",  # two exact candidates: needs review
                2: "Peppers, sweet, green, raw",  # suggested: Bell Pepper
                3: "Hen eggs, whole",  # suggested: Egg
                4: "Synthetic gadget",  # nothing similar
            }
        )

    def _links(self) -> list[tuple]:
        with open_warehouse(self.root / "curated") as connection:
            return connection.execute(
                "SELECT target_record_id, ingredient_id, method, decision, status "
                "FROM ingredient_links ORDER BY ALL"
            ).fetchall()

    def _write_decisions(self, rows: list[tuple[str, str, str]]) -> None:
        lines = ["target_source,target_record_id,ingredient_id,decision"]
        lines += [f"food_data_central,{record},{ingredient},{decision}" for record, ingredient, decision in rows]
        self.decisions.write_text("\n".join(lines) + "\n")

    def test_suggests_but_never_confirms_similar_names(self) -> None:
        self._build()

        suggested = [link for link in self._links() if link[2] == "similar_name"]
        self.assertEqual(
            suggested,
            [
                ("2", "culinarydb:362", "similar_name", None, "suggested"),
                ("3", "culinarydb:0", "similar_name", None, "suggested"),
            ],
        )

    def test_applies_accepted_rejected_added_and_stale_decisions(self) -> None:
        self._write_decisions(
            [
                ("1", "culinarydb:56", "accept"),  # picks one of two exact candidates
                ("2", "culinarydb:362", "reject"),  # turns down a suggestion
                ("4", "culinarydb:2000", "accept"),  # a link no rule proposed
                ("99", "culinarydb:0", "accept"),  # record not in this build
            ]
        )

        manifest = self._build()

        self.assertEqual(
            self._links(),
            [
                ("1", "culinarydb:56", "exact_name", "accept", "confirmed"),
                ("1", "culinarydb:57", "exact_name", None, "needs_review"),
                ("2", "culinarydb:362", "similar_name", "reject", "rejected"),
                ("3", "culinarydb:0", "similar_name", None, "suggested"),
                ("4", "culinarydb:2000", "reviewed", "accept", "confirmed"),
            ],
        )
        summary = manifest["linking"]["ingredients"]
        self.assertEqual(summary["match_decisions"], {"applied": 3, "stale": 1})
        self.assertEqual(
            summary["target_records_by_outcome"]["food_data_central"],
            {"confirmed": 2, "needs_review": 0, "suggested": 1, "unmatched": 1},
        )
        self.assertEqual(manifest["match_decisions"]["rows"], 4)
        self.assertIsNotNone(manifest["match_decisions"]["sha256"])

    def test_review_queue_round_trip(self) -> None:
        self._build()
        queue = self.root / "review_queue.csv"

        count = export_review_queue(self.root / "curated", queue)

        with queue.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(count, 4)
        self.assertEqual(
            [(row["target_record_id"], row["ingredient_id"], row["status"]) for row in rows],
            [
                ("1", "culinarydb:56", "needs_review"),
                ("1", "culinarydb:57", "needs_review"),
                ("2", "culinarydb:362", "suggested"),
                ("3", "culinarydb:0", "suggested"),
            ],
        )
        self.assertEqual(rows[0]["ingredient_name"], "Corn")

        rows[0]["decision"] = "Accept"
        rows[2]["decision"] = "reject"
        with queue.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        counts = merge_decisions(queue, self.decisions)
        self._build()
        export_review_queue(self.root / "curated", queue)

        self.assertEqual(counts, {"added": 2, "replaced": 0, "skipped": 2, "total": 2})
        with queue.open(encoding="utf-8") as handle:
            remaining = [row["target_record_id"] for row in csv.DictReader(handle)]
        # Record 1 is confirmed and record 2's only suggestion is rejected.
        self.assertEqual(remaining, ["3"])


if __name__ == "__main__":
    unittest.main()
