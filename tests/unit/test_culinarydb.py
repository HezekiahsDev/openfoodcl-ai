import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from openfoodcl_ai.ingestion.culinarydb import (
    LICENSE,
    TABLES,
    CulinaryDBError,
    run_ingestion,
)

FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "culinarydb"


class CulinaryDBIngestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _zip(self, source_dir: Path = FIXTURE_DIR, prefix: str = "") -> Path:
        zip_path = self.root / "CulinaryDB.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            for path in sorted(source_dir.iterdir()):
                archive.write(path, f"{prefix}{path.name}")
        return zip_path

    def _run(self, input_path: Path) -> dict:
        return run_ingestion(
            input_path, raw_root=self.root / "raw", staged_root=self.root / "staged"
        )

    def _staged(self, manifest: dict, table: str) -> list[dict]:
        path = self.root / "staged" / "culinarydb" / manifest["run_id"] / f"{table}.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_stages_every_table_from_the_release_zip(self) -> None:
        manifest = self._run(self._zip())

        recipes = self._staged(manifest, "recipes")
        links = self._staged(manifest, "recipe_ingredients")
        self.assertEqual([record["Recipe ID"] for record in recipes], ["1", "2", "3"])
        self.assertEqual(recipes[1]["Title"], "synthetic curry, mild")
        self.assertEqual(links[0]["Aliased Ingredient Name"], "capsicum ")
        self.assertEqual(
            self._staged(manifest, "compound_ingredients")[0]["Contituent Ingredients"],
            "black pepper, mace, cinnamon",
        )
        self.assertEqual(manifest["input_type"], "zip")
        self.assertFalse(manifest["matches_checked_release"])
        self.assertEqual(manifest["license"], LICENSE)
        self.assertEqual(manifest["record_count"], 12)
        self.assertEqual(manifest["flavordb_entity_id_status"], "unconfirmed_equivalence")

        raw_run = self.root / "raw" / "culinarydb" / manifest["run_id"]
        for file_name, _, _ in TABLES.values():
            self.assertEqual(
                (raw_run / file_name).read_bytes(), (FIXTURE_DIR / file_name).read_bytes()
            )
        source = json.loads(
            (
                self.root / "staged" / "culinarydb" / manifest["run_id"] / "source.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(source["license"], LICENSE)

    def test_quality_report_counts_gaps_without_failing(self) -> None:
        quality = self._run(self._zip())["quality"]

        self.assertEqual(
            quality["table_record_counts"],
            {"recipes": 3, "ingredients": 3, "compound_ingredients": 1, "recipe_ingredients": 5},
        )
        self.assertEqual(quality["recipe_ingredient_rows_unknown_recipe"], 0)
        self.assertEqual(quality["recipe_ingredient_rows_unknown_entity"], 1)
        self.assertEqual(quality["recipe_ingredient_rows_compound_entity"], 1)
        self.assertEqual(quality["recipes_without_ingredients"], 1)
        self.assertEqual(quality["repeated_recipe_entity_pairs"], 1)
        self.assertEqual(quality["cuisine_counts"], {"Other Testland": 1, "Testland": 2})

    def test_reads_an_extracted_folder_or_a_zip_with_one_top_folder(self) -> None:
        manifest = self._run(FIXTURE_DIR)
        self.assertEqual(manifest["input_type"], "directory")
        self.assertIsNone(manifest["matches_checked_release"])

        wrapped = self._run(self._zip(prefix="CulinaryDB/"))
        self.assertEqual(wrapped["record_count"], 12)

    def test_fails_visibly_on_unexpected_files_columns_or_ids(self) -> None:
        release = self.root / "release"
        shutil.copytree(FIXTURE_DIR, release)
        (release / "02_Ingredients.csv").unlink()
        with self.assertRaisesRegex(CulinaryDBError, "no 02_Ingredients.csv"):
            self._run(release)
        with self.assertRaisesRegex(CulinaryDBError, "zip has no 02_Ingredients.csv"):
            self._run(self._zip(release))

        cases = {
            "01_Recipe_Details.csv": (
                "Recipe ID,Title,Source\n1,x,y\n",
                "missing expected column",
            ),
            "03_Compound_Ingredients.csv": (
                (
                    "Compound Ingredient Name,Compound Ingredient Synonyms,entity_id,"
                    "Contituent Ingredients,Category\nX,x,362,a,Spice\n"
                ),
                "share entity ID",
            ),
            "04_Recipe-Ingredients_Aliases.csv": (
                (
                    "Recipe ID,Original Ingredient Name,Aliased Ingredient Name,Entity ID\n"
                    "1,egg,egg ,zero\n"
                ),
                "non-numeric Entity ID",
            ),
        }
        for file_name, (content, message) in cases.items():
            shutil.rmtree(release)
            shutil.copytree(FIXTURE_DIR, release)
            (release / file_name).write_text(content, encoding="utf-8")
            with (
                self.subTest(file_name=file_name),
                self.assertRaisesRegex(CulinaryDBError, message),
            ):
                self._run(release)

        shutil.rmtree(release)
        shutil.copytree(FIXTURE_DIR, release)
        with (release / "01_Recipe_Details.csv").open("a", encoding="utf-8") as file:
            file.write("1,duplicate recipe,SYNTHETIC_SOURCE,Testland\n")
        with self.assertRaisesRegex(CulinaryDBError, "repeats Recipe ID 1"):
            self._run(release)

        not_zip = self.root / "release.csv"
        not_zip.write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(CulinaryDBError, "release zip or a folder"):
            self._run(not_zip)
        self.assertFalse((self.root / "staged").exists())


if __name__ == "__main__":
    unittest.main()
