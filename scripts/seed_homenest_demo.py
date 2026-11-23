"""Seed an isolated HomeNest demo database with synthetic listings and accounts."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import secrets
import sqlite3
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from customer_portal.services.catalog import DEMO_DATASET_ID
from homenest.listings.listing_address import (
    address_catalog_metadata,
    compose_address,
    resolve_province,
    resolve_ward,
)


DATASET_ID = DEMO_DATASET_ID
DISCLAIMER = "Dữ liệu demo - Kết quả mô phỏng, không phải giá thị trường thực tế."
USERS = (
    ("demo_user01", "Nguyễn Minh An", "demo-user01@demo.homenest.invalid", "User"),
    ("demo_user02", "Trần Gia Bảo", "demo-user02@demo.homenest.invalid", "User"),
    ("demo_user03", "Lê Thu Hà", "demo-user03@demo.homenest.invalid", "User"),
    ("demo_user04", "Phạm Hoàng Khang", "demo-user04@demo.homenest.invalid", "User"),
    ("demo_user05", "Võ Ngọc Linh", "demo-user05@demo.homenest.invalid", "User"),
    ("demo_user06", "Đặng Thanh Mai", "demo-user06@demo.homenest.invalid", "User"),
    ("demo_user07", "Hoàng Đức Nam", "demo-user07@demo.homenest.invalid", "User"),
    ("demo_user08", "Bùi Khánh Vy", "demo-user08@demo.homenest.invalid", "User"),
    ("demo_user09", "Đỗ Quang Huy", "demo-user09@demo.homenest.invalid", "User"),
    ("demo_user10", "Vũ Thị Oanh", "demo-user10@demo.homenest.invalid", "User"),
    ("demo_admin01", "Quản trị Kiểm duyệt A", "demo-admin01@demo.homenest.invalid", "Admin"),
    ("demo_admin02", "Quản trị Kiểm duyệt B", "demo-admin02@demo.homenest.invalid", "Admin"),
)

LOCATIONS = (
    ("Căn hộ", "Phường Sài Gòn", "Thành phố Hồ Chí Minh", "Căn hộ mô phỏng Sài Gòn - Dự án A"),
    ("Căn hộ", "Phường Tân Hưng", "Thành phố Hồ Chí Minh", "Căn hộ Phường Tân Hưng mô phỏng"),
    ("Nhà phố", "Phường Tân Hưng", "Thành phố Hồ Chí Minh", "Nhà phố Phường Tân Hưng mô phỏng"),
    ("Đất nền", "Xã Cần Giờ", "Thành phố Hồ Chí Minh", "Đất nền Xã Cần Giờ mô phỏng"),
    ("Biệt thự", "Phường An Khánh", "Thành phố Hồ Chí Minh", "Biệt thự Phường An Khánh mô phỏng"),
    ("Căn hộ", "Phường Thanh Xuân", "Thành phố Hà Nội", "Căn hộ Phường Thanh Xuân mô phỏng"),
    ("Nhà phố", "Phường Cầu Giấy", "Thành phố Hà Nội", "Nhà phố Phường Cầu Giấy mô phỏng"),
    ("Đất nền", "Xã Hoài Đức", "Thành phố Hà Nội", "Đất nền Xã Hoài Đức mô phỏng"),
    ("Căn hộ", "Phường Hải Châu", "Thành phố Đà Nẵng", "Căn hộ Phường Hải Châu mô phỏng"),
    ("Nhà phố", "Phường Thanh Khê", "Thành phố Đà Nẵng", "Nhà phố Phường Thanh Khê mô phỏng"),
    ("Đất nền", "Phường Biên Hòa", "Thành phố Đồng Nai", "Đất nền Phường Biên Hòa mô phỏng"),
    ("Căn hộ", "Phường Ninh Kiều", "Thành phố Cần Thơ", "Căn hộ Phường Ninh Kiều mô phỏng"),
    ("Nhà phố", "Phường Hồng Bàng", "Thành phố Hải Phòng", "Nhà phố Phường Hồng Bàng mô phỏng"),
)


def build_listings():
    listings = []
    statuses = (
        "published", "published", "published", "published", "pending_price_review",
        "changes_requested", "price_rejected", "published",
    )
    for index in range(180):
        kind, ward_name, province_name, project = LOCATIONS[index % len(LOCATIONS)]
        if index < 24:
            kind = "Căn hộ"
            ward_name = "Phường Sài Gòn"
            province_name = "Thành phố Hồ Chí Minh"
            project = "Căn hộ The Sài Gòn mô phỏng"
        province_unit = resolve_province(province_name)
        ward_unit = resolve_ward(province_unit.code, ward_name) if province_unit else None
        if province_unit is None or ward_unit is None:
            raise ValueError(f"Địa chỉ demo không có trong danh mục hiện hành: {ward_name}, {province_name}")
        province = province_unit.name
        ward_name = ward_unit.name
        street = f"Đường mô phỏng {1 + index % 18}"
        house_number = str(10 + index)
        address_fields = {
            "province_code": province_unit.code,
            "province": province,
            "ward_code": ward_unit.code,
            "ward": ward_name,
            "street": street,
            "house_number": house_number,
        }
        canonical_address = compose_address(address_fields)
        owner = USERS[index % 10][0]
        status = "Cho thuê" if index % 7 == 0 else "Bán"
        if kind == "Căn hộ":
            area = 55 + (index % 12) * 5
            unit = 58_000_000 if province == "Thành phố Hồ Chí Minh" and ward_name in {
                "Phường Sài Gòn", "Phường Tân Hưng",
            } else 38_000_000
            price = int(area * unit * (0.94 + (index % 7) * 0.02))
            bedrooms, bathrooms = (1 + index % 3, 1 + index % 2)
        elif kind == "Đất nền":
            area = 100 + (index % 9) * 25
            unit = 25_000_000
            price = int(area * unit)
            bedrooms, bathrooms = (0, 0)
        else:
            area = 90 + (index % 10) * 15
            unit = 72_000_000 if province == "Thành phố Hồ Chí Minh" else 45_000_000
            price = int(area * unit)
            bedrooms, bathrooms = (3 + index % 3, 2 + index % 2)
        if status == "Cho thuê":
            price = 12_000_000 + (index % 18) * 1_500_000
        publication_status = ("published" if index < 24 else statuses[index % len(statuses)])
        project_id = building_id = None
        micro_features = {}
        if kind == "Căn hộ":
            alternate_project = (ward_name == "Phường Sài Gòn" and province == "Thành phố Hồ Chí Minh"
                                 and index in {2, 3, 9, 10})
            project_id = ('demo-project-saigon-b' if alternate_project else
                          'demo-project-saigon-a' if ward_name == "Phường Sài Gòn" and province == "Thành phố Hồ Chí Minh" else
                          f'demo-project-{province.lower().replace(" ", "-")}-{index % len(LOCATIONS):02d}')
            building_id = (f'{project_id}-building-b' if alternate_project or status == "Bán" and index % 3 == 1
                           else f'{project_id}-building-a')
            micro_features = {
                "project_id": project_id,
                "building_id": building_id,
                "floor": 2 + index % 25,
                "orientation": ("n", "e", "s", "w")[index % 4],
                "view": ("city", "park", "internal")[index % 3],
                "furnishing": ("basic", "full", "none")[index % 3],
            }
        listings.append({
            "id": 900001 + index,
            "property_uid": f"demo-property-{900001 + index}",
            "title": f"{project} - Mô phỏng {index + 1}",
            "type": kind,
            "location": canonical_address,
            "province": province,
            "province_code": province_unit.code,
            "ward": ward_name,
            "ward_code": ward_unit.code,
            "street": street,
            "house_number": house_number,
            "address": canonical_address,
            "canonical_address": canonical_address,
            "address_catalog_version": address_catalog_metadata()["dataset_version"],
            "address_resolution_status": "catalog_verified",
            "address_resolution_method": "catalog_code",
            "project_hint": project,
            "project_id": project_id,
            "building_id": building_id,
            "micro_features": micro_features,
            "price": price,
            "area": area,
            "bedrooms": bedrooms,
            "bathrooms": bathrooms,
            "floors": 1 if kind == "Đất nền" else 2 + index % 4,
            "frontage": 4.0 + index % 6,
            "road_width": 3.0 + index % 8,
            "status": status,
            "rental_period": "month" if status == "Cho thuê" else "",
            "description": f"{DISCLAIMER} Tin demo dùng để kiểm thử luồng HomeNest.",
            "contact": f"0000{index:06d}",
            "created_at": f"2026-10-{1 + index % 28:02d} 09:00:00",
            "updated_at": f"2026-11-{1 + index % 28:02d} 10:30:00",
            "published_at": f"2026-11-{1 + index % 28:02d} 11:00:00" if publication_status == "published" else None,
            "publication_status": publication_status,
            "visibility": "public" if publication_status == "published" else "private",
            "user_id": owner,
            "rating": 4.0 + (index % 6) * 0.1,
            "reviews": index % 12,
            "images": [],
            "is_synthetic": True,
            "synthetic": True,
            "is_demo": True,
            "source_type": "synthetic",
            "generated_by": "homenest_full_demo_seed",
            "demo_dataset_id": DATASET_ID,
        })
    return listings


def data_dir_safety(data_dir):
    marker = data_dir / "demo_manifest.json"
    if data_dir.exists() and any(data_dir.iterdir()) and not marker.exists():
        raise ValueError("Thư mục không phải môi trường demo đã đánh dấu; không ghi dữ liệu.")
    if "demo" not in data_dir.name.casefold():
        raise ValueError("Thư mục seed demo phải có tên chứa 'demo'.")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def seed(data_dir):
    data_dir_safety(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["HOMENEST_DATA_DIR"] = str(data_dir)
    os.environ["HOMENEST_DEMO_MODE"] = "1"

    from homenest.data import storage
    importlib.reload(storage)
    from homenest.auth import auth_store
    importlib.reload(auth_store)
    AccountStore = auth_store.AccountStore
    load_properties = storage.load_properties
    load_users = storage.load_users
    save_properties = storage.save_properties
    save_users = storage.save_users

    listings = build_listings()
    existing_properties = load_properties()
    kept_properties = [row for row in existing_properties if row.get("demo_dataset_id") != DATASET_ID]
    save_properties([*kept_properties, *listings])

    profiles = dict(load_users())
    credentials = {}
    store = AccountStore()
    with store._connection() as connection:
        connection.execute("DELETE FROM accounts WHERE email LIKE '%@demo.homenest.invalid'")
    for user_id, name, email, role in USERS:
        password = "Demo-" + secrets.token_urlsafe(18)
        store.create_account(email, name, password, role)
        profiles[user_id] = {
            "full_name": name,
            "email": email,
            "phone": f"000000{int(user_id[-2:]):04d}",
            "bio": "Hồ sơ giả lập của HomeNest demo.",
        }
        credentials[email] = {"role": role, "password": password}
    save_users(profiles)

    manifest = {
        "dataset_id": DATASET_ID,
        "synthetic": True,
        "isolated": True,
        "disclaimer": DISCLAIMER,
        "data_dir": str(data_dir),
        "listing_count": len(listings),
        "account_count": len(credentials),
        "roles": {"User": 10, "Admin": 2, "Manager": 0},
        "publication_statuses": sorted(set(row["publication_status"] for row in listings)),
    }
    write_json(data_dir / "demo_manifest.json", manifest)
    write_json(data_dir / "demo_credentials.json", credentials)

    return manifest


def verify(data_dir):
    if not (data_dir / "demo_manifest.json").exists():
        raise ValueError("Không tìm thấy bộ dữ liệu demo trong thư mục này.")
    manifest = json.loads((data_dir / "demo_manifest.json").read_text(encoding="utf-8"))
    listings = json.loads((data_dir / "properties.json").read_text(encoding="utf-8"))
    tagged = [row for row in listings if row.get("demo_dataset_id") == DATASET_ID]
    if len(tagged) != 180 or len(listings) != 180:
        raise ValueError("Bộ tin demo không đầy đủ hoặc chứa dữ liệu ngoài dataset.")
    accounts = sqlite3.connect(data_dir / "accounts.sqlite3")
    try:
        account_count = accounts.execute(
            "SELECT COUNT(*) FROM accounts WHERE email LIKE '%@demo.homenest.invalid'"
        ).fetchone()[0]
    finally:
        accounts.close()
    if account_count != len(USERS):
        raise ValueError("Số tài khoản demo không khớp.")
    if manifest.get("disclaimer") != DISCLAIMER:
        raise ValueError("Thiếu nhãn cảnh báo dữ liệu demo.")
    return {"listing_count": len(tagged), "account_count": account_count, "dataset_id": DATASET_ID}


def reset(data_dir):
    marker = data_dir / "demo_manifest.json"
    if not marker.exists():
        raise ValueError("Không reset thư mục chưa được xác nhận là HomeNest demo.")
    manifest = json.loads(marker.read_text(encoding="utf-8"))
    if manifest.get("dataset_id") != DATASET_ID or manifest.get("synthetic") is not True:
        raise ValueError("Manifest không thuộc dataset demo được quản lý.")

    properties = data_dir / "properties.json"
    if properties.exists():
        rows = json.loads(properties.read_text(encoding="utf-8"))
        kept = [row for row in rows if row.get("demo_dataset_id") != DATASET_ID]
        write_json(properties, kept)

    users = data_dir / "users.json"
    if users.exists():
        rows = json.loads(users.read_text(encoding="utf-8"))
        write_json(users, {key: value for key, value in rows.items()
                           if not str(value.get("email", "")).endswith("@demo.homenest.invalid")})

    account_db = data_dir / "accounts.sqlite3"
    if account_db.exists():
        connection = sqlite3.connect(account_db)
        try:
            connection.execute("DELETE FROM accounts WHERE email LIKE '%@demo.homenest.invalid'")
            connection.commit()
        finally:
            connection.close()
    marker.unlink(missing_ok=True)
    (data_dir / "demo_credentials.json").unlink(missing_ok=True)
    return {"reset_dataset": DATASET_ID}


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--seed", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--reset", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=PROJECT_ROOT / "runtime" / "homenest_demo")
    args = parser.parse_args(argv)
    data_dir = args.data_dir.resolve()
    try:
        if args.dry_run:
            print(json.dumps({
                "data_dir": str(data_dir),
                "listing_count": 180,
                "account_count": len(USERS),
                "synthetic": True,
                "disclaimer": DISCLAIMER,
            }, ensure_ascii=False, indent=2))
            return 0
        if args.seed:
            result = seed(data_dir)
            result["run"] = "Đã tạo dữ liệu demo"
        elif args.verify:
            result = verify(data_dir)
            result["run"] = "Đã xác minh dữ liệu demo"
        else:
            result = reset(data_dir)
            result["run"] = "Đã reset chỉ dữ liệu demo"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, json.JSONDecodeError, sqlite3.Error) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
