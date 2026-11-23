"""Isolated fixtures for R1 normalization and engine eligibility."""

from pathlib import Path
import tempfile
import unittest

from homenest.listings.address_normalization import load_crosswalk_csv, normalize_address
from homenest.listings.listing_address import address_catalog_metadata, resolve_province, resolve_ward
from homenest.valuation.model_eligibility import assess_listing_eligibility


def reviewed_row(**changes):
    return {
        "ma_xa_cu": "00001",
        "ten_xa_cu": "Phường Cũ",
        "quan_huyen_cu": "Quận Cũ",
        "tinh_cu": "Tỉnh Cũ",
        "ma_xa_moi": "00004",
        "ten_xa_moi": "Phường Ba Đình",
        "ma_tinh": "01",
        "ten_tinh": "Thành phố Hà Nội",
        "pham_vi": "toàn bộ",
        "mapping_status": "verified",
        "verified_by": "reviewer:test",
        "verified_at": "2026-10-01T00:00:00+00:00",
        "mapping_evidence": {"reference": "isolated-test-fixture"},
        **changes,
    }


def legacy_record(**changes):
    return {
        "address": "12 Đường Thử, Phường Cũ, Quận Cũ, Tỉnh Cũ",
        "province": "Tỉnh Cũ",
        "district": "Quận Cũ",
        "ward": "Phường Cũ",
        "province_code": "99",
        "ward_code": "00001",
        "street": "Đường Thử",
        "house_number": "12",
        "price": 9_000_000_000,
        "latitude": None,
        "longitude": None,
        "source_dataset_id": "isolated-test-fixture",
        "source_record_id": "fixture-001",
        "source_date": "2025-07-01",
        "source_admin_version": "legacy-fixture-v1",
        **changes,
    }


def normalize(record, rows, **kwargs):
    return normalize_address(
        record,
        rows,
        mapping_source=kwargs.pop("mapping_source", "reviewed-test-crosswalk"),
        mapping_version=kwargs.pop("mapping_version", "fixture-v1"),
        legal_reference=kwargs.pop("legal_reference", "fixture-law-reference"),
        processed_at="2026-11-20T00:00:00+00:00",
        **kwargs,
    )


class R1AddressNormalizationTests(unittest.TestCase):
    def test_exact_mapping_requires_reviewed_full_territory_and_preserves_originals(self):
        source = legacy_record()
        result = normalize(source, [reviewed_row()])

        self.assertEqual(result["mapping_status"], "MAPPED_EXACT")
        self.assertEqual(result["canonical_province_code"], "01")
        self.assertEqual(result["canonical_ward_code"], "00004")
        self.assertEqual(result["canonical_address"], "12 Đường Thử, Phường Ba Đình, Thành phố Hà Nội")
        self.assertEqual(result["original_address"], source["address"])
        self.assertEqual(result["source_date"], source["source_date"])
        self.assertEqual(result["source_admin_version"], "legacy-fixture-v1")
        self.assertEqual(result["source_record_id"], source["source_record_id"])
        self.assertEqual(source["price"], 9_000_000_000)
        self.assertIsNone(source["latitude"])

    def test_unreviewed_or_partial_row_never_becomes_canonical(self):
        for row in (
            {key: value for key, value in reviewed_row().items()
             if key not in {"mapping_status", "verified_by", "verified_at", "mapping_evidence"}},
            reviewed_row(pham_vi="một phần"),
        ):
            with self.subTest(scope=row.get("pham_vi")):
                result = normalize(legacy_record(), [row])
                self.assertEqual(result["mapping_status"], "REVIEW_REQUIRED")
                self.assertIsNone(result["canonical_ward_code"])
                self.assertEqual(len(result["candidate_locations"]), 1)

    def test_many_to_one_merger_rows_can_be_reviewed_independently(self):
        second = reviewed_row(
            ma_xa_cu="00002",
            ten_xa_cu="Xã Khác",
            quan_huyen_cu="Huyện Khác",
        )
        for code, ward_name, district in (
            ("00001", "Phường Cũ", "Quận Cũ"),
            ("00002", "Xã Khác", "Huyện Khác"),
        ):
            with self.subTest(code=code):
                result = normalize(
                    legacy_record(ward_code=code, ward=ward_name, district=district),
                    [reviewed_row(), second],
                )
                self.assertEqual(result["mapping_status"], "MAPPED_EXACT")
                self.assertEqual(result["canonical_ward_code"], "00004")

    def test_split_and_partial_rows_remain_ambiguous_without_verified_spatial_evidence(self):
        split = [
            reviewed_row(ma_xa_moi="00004", ten_xa_moi="Phường Ba Đình", pham_vi="một phần"),
            reviewed_row(ma_xa_moi="00008", ten_xa_moi="Phường Ngọc Hà", pham_vi="phần còn lại"),
        ]
        result = normalize(legacy_record(), split)
        self.assertEqual(result["mapping_status"], "AMBIGUOUS")
        self.assertIsNone(result["canonical_ward_code"])
        self.assertEqual(len(result["candidate_locations"]), 2)

    def test_verified_spatial_resolver_must_supply_auditable_geometry_evidence(self):
        split = [
            reviewed_row(ma_xa_moi="00004", ten_xa_moi="Phường Ba Đình", pham_vi="một phần"),
            reviewed_row(ma_xa_moi="00008", ten_xa_moi="Phường Ngọc Hà", pham_vi="phần còn lại"),
        ]
        source = legacy_record(
            latitude=21.03,
            longitude=105.83,
            coordinate_verification_status="verified",
            coordinate_source="field-survey",
            coordinate_accuracy_m=2.0,
            coordinate_verified_by="reviewer:test",
            coordinate_verified_at="2026-10-01T00:00:00+00:00",
        )

        def resolver(record, candidates):
            self.assertIsNotNone(record.get("latitude"))
            self.assertEqual(len(candidates), 2)
            return {
                "verified": True,
                "province_code": "01",
                "ward_code": "00008",
                "geometry_source": "test-boundary",
                "geometry_version": "fixture-v1",
                "geometry_srid": 4326,
                "geometry_accuracy_m": 2.0,
                "verified_by": "reviewer:test",
                "verified_at": "2026-10-01T00:00:00+00:00",
                "mapping_evidence": {"intersection": "synthetic fixture only"},
            }

        mapped = normalize(source, split, spatial_resolver=resolver)
        self.assertEqual(mapped["mapping_status"], "MAPPED_SPATIAL_VERIFIED")
        self.assertEqual(mapped["canonical_ward_code"], "00008")

        def partial_resolver(record, candidates):
            self.assertEqual(len(candidates), 1)
            self.assertEqual(record["latitude"], 21.03)
            return {
                "verified": True,
                "province_code": "01",
                "ward_code": "00008",
                "geometry_source": "test-boundary",
                "geometry_version": "fixture-v1",
                "geometry_srid": 4326,
                "geometry_accuracy_m": 2.0,
                "verified_by": "reviewer:test",
                "verified_at": "2026-10-01T00:00:00+00:00",
                "mapping_evidence": {"intersection": "synthetic fixture only"},
            }

        partial = normalize(
            source,
            [reviewed_row(ma_xa_moi="00008", ten_xa_moi="Phường Ngọc Hà", pham_vi="một phần")],
            spatial_resolver=partial_resolver,
        )
        self.assertEqual(partial["mapping_status"], "MAPPED_SPATIAL_VERIFIED")
        self.assertEqual(partial["canonical_ward_code"], "00008")

        unverified = normalize(
            {**source, "coordinate_verification_status": "unverified"},
            split,
            spatial_resolver=resolver,
        )
        self.assertEqual(unverified["mapping_status"], "AMBIGUOUS")
        self.assertIsNone(unverified["canonical_ward_code"])

        bad_geometry = normalize(
            source,
            split,
            spatial_resolver=lambda record, candidates: {
                "verified": bool(record.get("latitude") and candidates),
                "province_code": "01",
                "ward_code": "00008",
                "geometry_source": "test-boundary",
                "geometry_version": "fixture-v1",
                "geometry_srid": 3857,
                "geometry_accuracy_m": 2.0,
                "verified_by": "reviewer:test",
                "verified_at": "2026-10-01T00:00:00+00:00",
                "mapping_evidence": {"intersection": "wrong SRID"},
            },
        )
        self.assertEqual(bad_geometry["mapping_status"], "AMBIGUOUS")

    def test_name_only_duplicate_spelling_is_a_candidate_not_an_automatic_mapping(self):
        rows = [
            reviewed_row(ma_xa_cu="00001", ten_xa_cu="Phường An Bình", tinh_cu="Tỉnh Một"),
            reviewed_row(
                ma_xa_cu="00002",
                ten_xa_cu="Phường An Bình",
                tinh_cu="Tỉnh Hai",
                ma_xa_moi="00008",
                ten_xa_moi="Phường Ngọc Hà",
            ),
        ]
        result = normalize(
            legacy_record(
                province_code=None,
                ward_code=None,
                province="",
                district="",
                ward="Phuong An Binh",
            ),
            rows,
        )
        self.assertEqual(result["mapping_status"], "AMBIGUOUS")
        self.assertIsNone(result["canonical_ward_code"])
        self.assertEqual(len(result["candidate_locations"]), 2)

    def test_missing_context_and_mixed_current_legacy_codes_require_review(self):
        missing_parent = normalize(
            legacy_record(province="", district="", province_code=None, ward_code="00001"),
            [reviewed_row()],
        )
        self.assertEqual(missing_parent["mapping_status"], "REVIEW_REQUIRED")
        self.assertIsNone(missing_parent["canonical_ward_code"])

        missing_district = normalize(
            legacy_record(district=""),
            [reviewed_row()],
        )
        self.assertEqual(missing_district["mapping_status"], "MAPPED_EXACT")

        missing_ward = normalize(
            legacy_record(province_code=None, ward_code=None, ward=""),
            [reviewed_row()],
        )
        self.assertEqual(missing_ward["mapping_status"], "UNRESOLVED")

        mixed = normalize(
            legacy_record(province_code="01", ward_code="00001"),
            [reviewed_row()],
        )
        self.assertEqual(mixed["mapping_status"], "REVIEW_REQUIRED")
        self.assertIsNone(mixed["canonical_ward_code"])

    def test_invalid_codes_and_invalid_coordinates_do_not_create_a_mapping(self):
        invalid_codes = normalize(
            legacy_record(province_code=1, ward_code=1),
            [reviewed_row()],
        )
        self.assertEqual(invalid_codes["mapping_status"], "INVALID")
        self.assertIsNone(invalid_codes["canonical_ward_code"])

        malformed_code = normalize(
            legacy_record(province_code="99X"),
            [reviewed_row()],
        )
        self.assertEqual(malformed_code["mapping_status"], "INVALID")
        self.assertIsNone(malformed_code["canonical_ward_code"])

        invalid_coordinates = normalize(
            legacy_record(
                latitude=91,
                longitude=105.8,
                coordinate_verification_status="verified",
                coordinate_source="test",
                coordinate_accuracy_m=1,
                coordinate_verified_by="reviewer:test",
                coordinate_verified_at="2026-10-01T00:00:00+00:00",
            ),
            [
                reviewed_row(pham_vi="một phần"),
                reviewed_row(ma_xa_moi="00008", ten_xa_moi="Phường Ngọc Hà", pham_vi="phần còn lại"),
            ],
        )
        self.assertEqual(invalid_coordinates["coordinate_status"], "INVALID")
        self.assertEqual(invalid_coordinates["mapping_status"], "AMBIGUOUS")
        self.assertIsNone(invalid_coordinates["canonical_ward_code"])

    def test_current_catalog_codes_keep_leading_zeroes_and_conflicting_names_are_not_accepted(self):
        province = resolve_province("01")
        ward = resolve_ward("01", "00004")
        assert province is not None
        assert ward is not None
        current = normalize(
            {
                "province_code": "01",
                "ward_code": "00004",
                "province": province.name,
                "ward": ward.name,
                "address": "Đường hiện tại",
            },
            [],
        )
        self.assertEqual(current["mapping_status"], "ALREADY_CURRENT")
        self.assertEqual(current["canonical_ward_code"], "00004")
        self.assertEqual(current["catalog_version"], address_catalog_metadata()["dataset_version"])

        conflict = normalize(
            {
                "province_code": "01",
                "ward_code": "00004",
                "province": "Tỉnh Cũ",
                "ward": "Phường Cũ",
            },
            [],
        )
        self.assertEqual(conflict["mapping_status"], "REVIEW_REQUIRED")
        self.assertIsNone(conflict["canonical_ward_code"])

    def test_reprocessing_changes_mapping_version_not_source_facts(self):
        source = legacy_record()
        first = normalize(source, [reviewed_row()], mapping_version="v1")
        second = normalize(source, [reviewed_row()], mapping_version="v2")
        self.assertEqual(first["mapping_status"], "MAPPED_EXACT")
        self.assertEqual(second["mapping_status"], "MAPPED_EXACT")
        self.assertEqual(first["mapping_version"], "v1")
        self.assertEqual(second["mapping_version"], "v2")
        self.assertEqual(first["original_address"], second["original_address"])
        self.assertEqual(first["source_date"], second["source_date"])
        self.assertEqual(source["address"], "12 Đường Thử, Phường Cũ, Quận Cũ, Tỉnh Cũ")

    def test_source_admin_version_selects_only_matching_mapping_and_future_evidence_is_rejected(self):
        rows = [
            reviewed_row(legacy_admin_version="legacy-v1"),
            reviewed_row(
                legacy_admin_version="legacy-v2",
                ma_xa_moi="00008",
                ten_xa_moi="Phường Ngọc Hà",
            ),
        ]
        result = normalize(legacy_record(source_admin_version="legacy-v2"), rows)
        self.assertEqual(result["mapping_status"], "MAPPED_EXACT")
        self.assertEqual(result["canonical_ward_code"], "00008")

        unknown_version = normalize(legacy_record(source_admin_version=""), rows)
        self.assertEqual(unknown_version["mapping_status"], "REVIEW_REQUIRED")
        self.assertIsNone(unknown_version["canonical_ward_code"])

        future_evidence = normalize(
            legacy_record(),
            [reviewed_row(verified_at="2026-12-01T00:00:00+00:00")],
        )
        self.assertEqual(future_evidence["mapping_status"], "REVIEW_REQUIRED")
        self.assertIsNone(future_evidence["canonical_ward_code"])

    def test_crosswalk_csv_codes_are_read_as_strings_and_schema_is_checked(self):
        header = (
            "ma_xa_cu,ten_xa_cu,quan_huyen_cu,tinh_cu,ma_xa_moi,ten_xa_moi,"
            "ma_tinh,ten_tinh,pham_vi,ten_danh_muc_cu\n"
            "00001,Phường Cũ,Quận Cũ,Tỉnh Cũ,00004,Phường Ba Đình,01,"
            "Thành phố Hà Nội,toàn bộ,\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "crosswalk.csv"
            path.write_text(header, encoding="utf-8")
            rows = load_crosswalk_csv(path)
        self.assertEqual(rows[0]["ma_xa_cu"], "00001")
        self.assertEqual(rows[0]["ma_xa_moi"], "00004")
        self.assertEqual(rows[0]["ma_tinh"], "01")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.csv"
            path.write_text("ma_xa_cu,ten_xa_cu\n00001,Old\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_crosswalk_csv(path)


class ModelEligibilityTests(unittest.TestCase):
    def base_candidate(self):
        return {
            "mapping_status": "ALREADY_CURRENT",
            "canonical_address": "Phường Ba Đình, Thành phố Hà Nội",
            "canonical_province": "Thành phố Hà Nội",
            "canonical_ward": "Phường Ba Đình",
            "canonical_province_code": "01",
            "canonical_ward_code": "00004",
            "catalog_version": address_catalog_metadata()["dataset_version"],
            "property_type": "house",
            "transaction": "sale",
            "area_m2": 80,
            "price_vnd": 9_000_000_000,
            "source_dataset_id": "licensed-source",
            "source_record_id": "source-record-001",
            "source_verification_status": "verified",
            "source_permission_status": "approved",
            "duplicate_status": "unique",
        }

    def test_eligibility_is_engine_specific_and_uses_explicit_transaction(self):
        candidate = self.base_candidate()
        result = assess_listing_eligibility(candidate, independent_micro_sample_count=3)
        self.assertTrue(result["engines"]["basic_median"]["eligible"])
        self.assertTrue(result["engines"]["micro_location_comparable"]["eligible"])
        self.assertFalse(result["engines"]["micro_location_ml"]["eligible"])
        self.assertFalse(result["engines"]["price_prediction_ml"]["eligible"])
        self.assertFalse(result["engines"]["gis_distance_features"]["eligible"])

        missing_transaction = {key: value for key, value in candidate.items() if key != "transaction"}
        missing_transaction.pop("status", None)
        no_transaction = assess_listing_eligibility(missing_transaction)
        self.assertIn(
            "explicit_transaction_type",
            no_transaction["engines"]["basic_median"]["missing_requirements"],
        )

        mismatched_address = {**candidate, "canonical_ward": "Phường Ngọc Hà"}
        invalid_address = assess_listing_eligibility(mismatched_address)
        self.assertIn(
            "current_verified_address",
            invalid_address["engines"]["basic_median"]["missing_requirements"],
        )

    def test_demo_and_synthetic_records_are_quarantined(self):
        for marker in (
            {"is_synthetic": True},
            {"demo_dataset_id": "homenest-full-demo-v1"},
            {"source_type": "stress_test"},
        ):
            with self.subTest(marker=marker):
                result = assess_listing_eligibility({**self.base_candidate(), **marker})
                self.assertEqual(result["status"], "QUARANTINE")
                self.assertFalse(result["engines"]["basic_median"]["eligible"])

    def test_unverified_source_rights_or_duplicate_status_blocks_real_candidates(self):
        for changes, expected in (
            ({"source_verification_status": "unknown"}, "verified_source_provenance"),
            ({"source_permission_status": "pending"}, "approved_source_permission"),
            ({"duplicate_status": "duplicate"}, "non_duplicate_record"),
        ):
            with self.subTest(changes=changes):
                result = assess_listing_eligibility({**self.base_candidate(), **changes})
                self.assertIn(expected, result["engines"]["basic_median"]["missing_requirements"])

    def test_invalid_or_unverified_coordinates_block_micro_ml_and_gis_features(self):
        candidate = self.base_candidate()
        candidate.update(
            latitude=21.03,
            longitude=105.83,
            coordinate_verification_status="unverified",
            coordinate_source="geocoder-suggestion",
            coordinate_accuracy_m=100,
        )
        manifest = {
            "validated": True,
            "model_version": "fixture-model",
            "required_micro_features": [],
            "price_model_schema_compatible": True,
        }
        result = assess_listing_eligibility(
            candidate,
            independent_micro_sample_count=3,
            training_record_count=200,
            model_manifest=manifest,
        )
        self.assertFalse(result["engines"]["micro_location_ml"]["eligible"])
        self.assertFalse(result["engines"]["gis_distance_features"]["eligible"])
        self.assertTrue(result["engines"]["price_prediction_ml"]["eligible"])

    def test_verified_coordinates_and_validated_model_contracts_unlock_only_supported_engines(self):
        candidate = self.base_candidate()
        candidate.update(
            latitude=21.03,
            longitude=105.83,
            coordinate_verification_status="verified",
            coordinate_source="field-survey",
            coordinate_accuracy_m=2,
            coordinate_verified_by="reviewer:test",
            coordinate_verified_at="2026-10-01T00:00:00+00:00",
            micro_features={"access_type": "alley"},
            gis_geometry_provenance={
                "status": "verified",
                "source": "surveyed-boundary",
                "version": "fixture-v1",
                "srid": 4326,
                "accuracy_m": 2,
                "verified_by": "reviewer:test",
                "verified_at": "2026-10-01T00:00:00+00:00",
            },
        )
        result = assess_listing_eligibility(
            candidate,
            independent_micro_sample_count=3,
            training_record_count=200,
            model_manifest={
                "validated": True,
                "model_version": "fixture-model",
                "required_micro_features": ["access_type"],
                "price_model_schema_compatible": True,
            },
        )
        self.assertTrue(result["engines"]["micro_location_ml"]["eligible"])
        self.assertTrue(result["engines"]["price_prediction_ml"]["eligible"])
        self.assertTrue(result["engines"]["gis_distance_features"]["eligible"])


if __name__ == "__main__":
    unittest.main()
