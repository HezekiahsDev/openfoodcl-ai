"""Stage locally downloaded FlavorDB entity and molecule JSON files.

Each input file is either an entity (ingredient) export, a JSON object with
``entity_id``, or a molecule export, a JSON object with ``pubchem_id`` and no
``entity_id``. FlavorDB documents neither format; the fields checked here are
the ones entity exports carry for each molecule, and no real molecule download
has been checked yet.
"""

import argparse
import json
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from openfoodcl_ai.ingestion._io import (
    sha256_file,
    write_bytes_atomically,
    write_json_atomically,
)

SOURCE_NAME = "FlavorDB"
LICENSE = "CC BY-NC-SA 3.0 Unported"
LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/3.0/"
ATTRIBUTION = (
    "FlavorDB; Garg et al., FlavorDB: A database of flavor molecules, "
    "Nucleic Acids Research, gkx957 (2017)."
)
CITATION_URL = (
    "https://academic.oup.com/nar/article/doi/10.1093/nar/gkx957/4559748/"
    "FlavorDB-a-database-of-flavor-molecules"
)
# Unverified URL patterns: FlavorDB's How To Use page and FAQ describe JSON
# download buttons on entity pages but document no URL patterns (checked
# 2026-12-03). Staged records carry SOURCE_URL_STATUS so these links are not
# mistaken for confirmed source references.
SOURCE_URL_STATUS = "unverified_pattern"
ENTITY_DOWNLOAD_URL = (
    "https://cosylab.iiitd.edu.in/flavordb/entities_json?id={entity_id}"
)
ENTITY_PAGE_URL = (
    "https://cosylab.iiitd.edu.in/flavordb/entity_details?id={entity_id}"
)
USE_RESTRICTION = "Non-commercial use only; share adaptations alike."
# FlavorDB offers JSON downloads from molecule panels but documents no URL for
# them, so staged molecule records carry no source link.
MOLECULE_SOURCE_URL_STATUS = "not_documented"
MOLECULE_EXPORT_SCHEMA_STATUS = "unverified_no_downloaded_molecule_export_checked"


class FlavorDBError(RuntimeError):
    """Raised when a FlavorDB export cannot be read or validated."""


def run_ingestion(
    input_paths: Iterable[str | Path],
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Copy and stage explicitly selected FlavorDB entity and molecule exports."""
    selected_paths = _validate_input_paths(input_paths)
    entities: list[tuple[bytes, dict[str, Any]]] = []
    molecules: list[tuple[bytes, dict[str, Any]]] = []
    seen_entity_ids: set[int] = set()
    seen_pubchem_ids: set[int] = set()
    for path in selected_paths:
        raw_bytes = _read_bytes(path)
        payload = _load_json_object(raw_bytes, path)
        if "entity_id" in payload:
            _validate_entity(payload, path)
            entity_id = payload["entity_id"]
            if entity_id in seen_entity_ids:
                raise FlavorDBError(
                    f"FlavorDB entity {entity_id} appears in more than one input file."
                )
            seen_entity_ids.add(entity_id)
            entities.append((raw_bytes, payload))
        elif "pubchem_id" in payload:
            _validate_molecule(payload, path, "molecule export")
            pubchem_id = payload["pubchem_id"]
            if pubchem_id in seen_pubchem_ids:
                raise FlavorDBError(
                    f"FlavorDB molecule {pubchem_id} appears in more than one input file."
                )
            seen_pubchem_ids.add(pubchem_id)
            molecules.append((raw_bytes, payload))
        else:
            raise FlavorDBError(
                f"FlavorDB export {path.name} is neither an entity export "
                "(entity_id) nor a molecule export (pubchem_id)."
            )

    fetched_at = datetime.now(timezone.utc)
    run_id = fetched_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_run_root = raw_root / "flavordb" / run_id
    staged_run_root = staged_root / "flavordb" / run_id
    raw_run_root.mkdir(parents=True, exist_ok=False)
    staged_run_root.mkdir(parents=True, exist_ok=False)
    manifest_path = raw_root / f"flavordb_{run_id}.manifest.json"
    molecule_count = sum(len(entity["molecules"]) for _, entity in entities)
    manifest: dict[str, Any] = {
        "source": SOURCE_NAME,
        "source_registry_id": "flavordb",
        "schema_version": 1,
        "ingestion_method": "manual_json_download",
        "ingested_at": fetched_at.isoformat(),
        "run_id": run_id,
        "license": LICENSE,
        "license_url": LICENSE_URL,
        "citation": ATTRIBUTION,
        "citation_url": CITATION_URL,
        "use_restriction": USE_RESTRICTION,
        "source_url_status": SOURCE_URL_STATUS,
        "molecule_source_url_status": MOLECULE_SOURCE_URL_STATUS,
        "molecule_export_schema_status": MOLECULE_EXPORT_SCHEMA_STATUS,
        "input_file_count": len(entities) + len(molecules),
        "entity_count": len(entities),
        "molecule_count": molecule_count,
        "molecule_export_count": len(molecules),
        "ingestion_status": "passed",
        "validation_status": "passed",
        "raw_files": [],
        "staged_files": [],
    }

    for raw_bytes, entity in entities:
        entity_id = entity["entity_id"]
        raw_path = raw_run_root / f"entity_{entity_id}.json"
        staged_path = staged_run_root / f"entity_{entity_id}.json"
        write_bytes_atomically(raw_path, raw_bytes)
        upstream_source_references = _get_upstream_source_references(
            entity["molecules"]
        )
        write_json_atomically(
            staged_path,
            {
                "source": SOURCE_NAME,
                "source_record_url": ENTITY_PAGE_URL.format(entity_id=entity_id),
                "source_download_url": ENTITY_DOWNLOAD_URL.format(
                    entity_id=entity_id
                ),
                "source_url_status": SOURCE_URL_STATUS,
                "license": LICENSE,
                "license_url": LICENSE_URL,
                "attribution": ATTRIBUTION,
                "citation_url": CITATION_URL,
                "use_restriction": USE_RESTRICTION,
                "upstream_source_references": upstream_source_references,
                "entity": entity,
            },
        )
        manifest["raw_files"].append(
            {
                "path": str(raw_path.relative_to(raw_root)),
                "sha256": sha256_file(raw_path),
            }
        )
        manifest["staged_files"].append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "export_type": "entity",
                "entity_id": entity_id,
                "molecule_count": len(entity["molecules"]),
                "upstream_source_reference_count": len(upstream_source_references),
            }
        )

    for raw_bytes, molecule in molecules:
        pubchem_id = molecule["pubchem_id"]
        raw_path = raw_run_root / f"molecule_{pubchem_id}.json"
        staged_path = staged_run_root / f"molecule_{pubchem_id}.json"
        write_bytes_atomically(raw_path, raw_bytes)
        upstream_source_references = _get_upstream_source_references([molecule])
        write_json_atomically(
            staged_path,
            {
                "source": SOURCE_NAME,
                "source_record_url": None,
                "source_download_url": None,
                "source_url_status": MOLECULE_SOURCE_URL_STATUS,
                "export_schema_status": MOLECULE_EXPORT_SCHEMA_STATUS,
                "license": LICENSE,
                "license_url": LICENSE_URL,
                "attribution": ATTRIBUTION,
                "citation_url": CITATION_URL,
                "use_restriction": USE_RESTRICTION,
                "upstream_source_references": upstream_source_references,
                "molecule": molecule,
            },
        )
        manifest["raw_files"].append(
            {
                "path": str(raw_path.relative_to(raw_root)),
                "sha256": sha256_file(raw_path),
            }
        )
        manifest["staged_files"].append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "export_type": "molecule",
                "pubchem_id": pubchem_id,
                "upstream_source_reference_count": len(upstream_source_references),
            }
        )
    write_json_atomically(manifest_path, manifest)
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def _validate_input_paths(input_paths: Iterable[str | Path]) -> tuple[Path, ...]:
    if isinstance(input_paths, (str, bytes, Path)):
        raise TypeError("Input paths must be a sequence of JSON files.")

    selected: list[Path] = []
    for input_path in input_paths:
        path = Path(input_path).expanduser()
        if path.suffix.casefold() != ".json":
            raise ValueError(f"FlavorDB input must be a .json file: {path.name}")
        try:
            resolved_path = path.resolve(strict=True)
        except OSError as error:
            raise FlavorDBError(
                f"Could not resolve FlavorDB input file {path}: {error}"
            ) from error
        if not resolved_path.is_file():
            raise FlavorDBError(f"FlavorDB input is not a file: {path}")
        selected.append(resolved_path)

    if not selected:
        raise ValueError("Provide at least one downloaded FlavorDB JSON file.")
    if len(set(selected)) != len(selected):
        raise FlavorDBError("The same FlavorDB input file was provided more than once.")
    return tuple(selected)


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise FlavorDBError(
            f"Could not read FlavorDB input file {path}: {error}"
        ) from error


def _load_json_object(raw_bytes: bytes, path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(raw_bytes)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise FlavorDBError(
            f"Invalid JSON in FlavorDB input file {path.name}."
        ) from error
    if not isinstance(payload, dict):
        raise FlavorDBError(
            f"FlavorDB export {path.name} must contain a JSON object."
        )
    return payload


def _validate_entity(payload: dict[str, Any], path: Path) -> None:
    if (
        not isinstance(payload.get("entity_id"), int)
        or isinstance(payload.get("entity_id"), bool)
        or payload["entity_id"] < 1
        or not isinstance(payload.get("entity_alias_readable"), str)
        or not payload["entity_alias_readable"].strip()
        or not isinstance(payload.get("category_readable"), str)
        or not payload["category_readable"].strip()
        or not isinstance(payload.get("molecules"), list)
    ):
        raise FlavorDBError(
            f"FlavorDB entity export {path.name} has an invalid entity schema."
        )
    for molecule in payload["molecules"]:
        _validate_molecule(molecule, path, "entity export")


def _validate_molecule(molecule: Any, path: Path, export_kind: str) -> None:
    if (
        not isinstance(molecule, dict)
        or not isinstance(molecule.get("pubchem_id"), int)
        or isinstance(molecule.get("pubchem_id"), bool)
        or molecule["pubchem_id"] < 1
        or not isinstance(molecule.get("common_name"), str)
        or not molecule["common_name"].strip()
    ):
        raise FlavorDBError(
            f"FlavorDB {export_kind} {path.name} contains a molecule "
            "without a valid PubChem ID and name."
        )


def _get_upstream_source_references(
    molecules: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    seen_references: set[tuple[str, int]] = set()
    for molecule in molecules:
        fooddb_id = molecule.get("fooddb_id")
        if (
            isinstance(fooddb_id, str)
            and fooddb_id.strip()
        ):
            fooddb_id = fooddb_id.strip()
            reference_key = (fooddb_id, molecule["pubchem_id"])
            if reference_key in seen_references:
                continue
            references.append(
                {
                    "source": "FooDB",
                    "source_record_id": fooddb_id,
                    "source_record_url": (
                        f"http://foodb.ca/compounds/{quote(fooddb_id, safe='')}"
                    ),
                    "pubchem_id": molecule["pubchem_id"],
                }
            )
            seen_references.add(reference_key)
    return references


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input_paths",
        nargs="+",
        type=Path,
        help="JSON files downloaded from FlavorDB entity pages or molecule panels",
    )
    args = parser.parse_args()
    manifest = run_ingestion(args.input_paths)
    print(
        f"Staged {manifest['entity_count']} FlavorDB entities with "
        f"{manifest['molecule_count']} flavor molecules and "
        f"{manifest['molecule_export_count']} molecule exports "
        f"as run {manifest['run_id']}."
    )


if __name__ == "__main__":
    main()
