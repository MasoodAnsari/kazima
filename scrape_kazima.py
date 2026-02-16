"""
Scraper for kazima.co.in (Shopify store)
Fetches all products, collections, and categories via Shopify JSON API
and exports them to CSV files.
"""

import csv
import json
import os
import re
import time
import requests
from html import unescape

BASE_URL = "https://www.kazima.co.in"
OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def strip_html(html_text):
    """Remove HTML tags and decode entities."""
    if not html_text:
        return ""
    text = re.sub(r"<[^>]+>", " ", html_text)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    # Limit description length for CSV readability
    if len(text) > 500:
        text = text[:497] + "..."
    return text


def fetch_json(url, params=None):
    """Fetch JSON from URL with retry logic."""
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=HEADERS, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            print(f"  Attempt {attempt+1} failed for {url}: {e}")
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    return None


def fetch_all_products():
    """Fetch all products from Shopify JSON API, paginating through all pages."""
    all_products = []
    page = 1
    while True:
        print(f"  Fetching products page {page}...")
        data = fetch_json(f"{BASE_URL}/products.json", {"limit": 250, "page": page})
        if not data or "products" not in data or len(data["products"]) == 0:
            break
        all_products.extend(data["products"])
        print(f"    Got {len(data['products'])} products (total: {len(all_products)})")
        if len(data["products"]) < 250:
            break
        page += 1
        time.sleep(1)
    return all_products


def fetch_all_collections():
    """Fetch all collections from Shopify JSON API."""
    all_collections = []
    page = 1
    while True:
        print(f"  Fetching collections page {page}...")
        data = fetch_json(f"{BASE_URL}/collections.json", {"limit": 250, "page": page})
        if not data or "collections" not in data or len(data["collections"]) == 0:
            break
        all_collections.extend(data["collections"])
        print(f"    Got {len(data['collections'])} collections (total: {len(all_collections)})")
        if len(data["collections"]) < 250:
            break
        page += 1
        time.sleep(1)
    return all_collections


def fetch_collection_products(collection_handle):
    """Fetch products belonging to a specific collection."""
    data = fetch_json(f"{BASE_URL}/collections/{collection_handle}/products.json", {"limit": 250})
    if data and "products" in data:
        return data["products"]
    return []


def build_product_collection_map(collections):
    """Build a mapping of product_id -> list of collection titles."""
    product_to_collections = {}
    for i, coll in enumerate(collections):
        handle = coll.get("handle", "")
        title = coll.get("title", "")
        if handle in ("frontpage",):  # skip homepage
            continue
        print(f"  Mapping collection {i+1}/{len(collections)}: {title}...")
        products = fetch_collection_products(handle)
        for p in products:
            pid = p["id"]
            if pid not in product_to_collections:
                product_to_collections[pid] = []
            if title not in product_to_collections[pid]:
                product_to_collections[pid].append(title)
        time.sleep(0.5)
    return product_to_collections


def write_products_csv(products, product_collection_map, filepath):
    """Write products CSV with all variant rows."""
    fieldnames = [
        "Product ID", "Product Name", "Handle", "Description", "Category (Product Type)",
        "Collections", "Vendor", "Tags", "Image URLs",
        "Variant Title", "Variant SKU", "Option1 Name", "Option1 Value",
        "Option2 Name", "Option2 Value", "Option3 Name", "Option3 Value",
        "List Price (Compare At)", "Sell Price", "Discount Amount", "Discount %",
        "Product URL"
    ]

    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for product in products:
            pid = product["id"]
            title = product.get("title", "")
            handle = product.get("handle", "")
            description = strip_html(product.get("body_html", ""))
            product_type = product.get("product_type", "")
            vendor = product.get("vendor", "")
            tags = ", ".join(product.get("tags", [])) if isinstance(product.get("tags"), list) else product.get("tags", "")
            collections_list = ", ".join(product_collection_map.get(pid, []))
            # Use first collection as category if product_type is empty
            if not product_type and product_collection_map.get(pid):
                product_type = product_collection_map[pid][0]

            # Collect all image URLs
            images = product.get("images", [])
            image_urls = " | ".join([img.get("src", "") for img in images])

            # Options metadata
            options = product.get("options", [])
            option_names = [opt.get("name", "") for opt in options]

            variants = product.get("variants", [])
            if not variants:
                variants = [{}]

            for variant in variants:
                variant_title = variant.get("title", "Default")
                variant_sku = variant.get("sku", "")
                sell_price = variant.get("price", "")
                compare_price = variant.get("compare_at_price", "")

                # Calculate discount
                discount_amt = ""
                discount_pct = ""
                if compare_price and sell_price:
                    try:
                        cp = float(compare_price)
                        sp = float(sell_price)
                        if cp > sp:
                            discount_amt = f"{cp - sp:.2f}"
                            discount_pct = f"{((cp - sp) / cp * 100):.1f}%"
                    except (ValueError, TypeError):
                        pass

                # Option values
                opt1_val = variant.get("option1", "")
                opt2_val = variant.get("option2", "")
                opt3_val = variant.get("option3", "")

                row = {
                    "Product ID": pid,
                    "Product Name": title,
                    "Handle": handle,
                    "Description": description,
                    "Category (Product Type)": product_type,
                    "Collections": collections_list,
                    "Vendor": vendor,
                    "Tags": tags,
                    "Image URLs": image_urls,
                    "Variant Title": variant_title,
                    "Variant SKU": variant_sku,
                    "Option1 Name": option_names[0] if len(option_names) > 0 else "",
                    "Option1 Value": opt1_val,
                    "Option2 Name": option_names[1] if len(option_names) > 1 else "",
                    "Option2 Value": opt2_val,
                    "Option3 Name": option_names[2] if len(option_names) > 2 else "",
                    "Option3 Value": opt3_val,
                    "List Price (Compare At)": compare_price if compare_price else "",
                    "Sell Price": sell_price,
                    "Discount Amount": discount_amt,
                    "Discount %": discount_pct,
                    "Product URL": f"{BASE_URL}/products/{handle}"
                }
                writer.writerow(row)

    print(f"  Products CSV written: {filepath}")


def write_collections_csv(collections, filepath):
    """Write collections CSV."""
    fieldnames = [
        "Collection ID", "Collection Title", "Handle", "Description",
        "Image URL", "Collection URL", "Published", "Updated At"
    ]

    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for coll in collections:
            image_url = ""
            if coll.get("image"):
                image_url = coll["image"].get("src", "")

            row = {
                "Collection ID": coll.get("id", ""),
                "Collection Title": coll.get("title", ""),
                "Handle": coll.get("handle", ""),
                "Description": strip_html(coll.get("body_html", "")),
                "Image URL": image_url,
                "Collection URL": f"{BASE_URL}/collections/{coll.get('handle', '')}",
                "Published": coll.get("published_at", ""),
                "Updated At": coll.get("updated_at", ""),
            }
            writer.writerow(row)

    print(f"  Collections CSV written: {filepath}")


def write_categories_csv(products, product_collection_map, collections, filepath):
    """Write categories CSV derived from collections (since product_type is unused on this store)."""
    # Build category data from collection mapping
    category_map = {}
    for coll in collections:
        title = coll.get("title", "")
        handle = coll.get("handle", "")
        if handle in ("frontpage",):
            continue
        category_map[title] = {
            "handle": handle,
            "count": 0,
            "sample_products": [],
            "image": coll.get("image", {}).get("src", "") if coll.get("image") else "",
        }

    # Count products per collection
    for pid, coll_titles in product_collection_map.items():
        # Find the product name
        pname = ""
        for p in products:
            if p["id"] == pid:
                pname = p.get("title", "")
                break
        for ct in coll_titles:
            if ct in category_map:
                category_map[ct]["count"] += 1
                if len(category_map[ct]["sample_products"]) < 5:
                    category_map[ct]["sample_products"].append(pname)

    fieldnames = ["Category/Collection Name", "Handle", "Product Count", "Image URL",
                  "Collection URL", "Sample Products"]

    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for cat_name in sorted(category_map.keys()):
            info = category_map[cat_name]
            row = {
                "Category/Collection Name": cat_name,
                "Handle": info["handle"],
                "Product Count": info["count"],
                "Image URL": info["image"],
                "Collection URL": f"{BASE_URL}/collections/{info['handle']}",
                "Sample Products": " | ".join(info["sample_products"]),
            }
            writer.writerow(row)

    print(f"  Categories CSV written: {filepath}")


def main():
    print("=" * 60)
    print("KAZIMA.CO.IN - Product Catalog Scraper")
    print("=" * 60)

    # Step 1: Fetch all collections
    print("\n[1/5] Fetching all collections...")
    collections = fetch_all_collections()
    print(f"  Total collections: {len(collections)}")

    # Step 2: Fetch all products
    print("\n[2/5] Fetching all products...")
    products = fetch_all_products()
    print(f"  Total products: {len(products)}")

    # Step 3: Build product-to-collection mapping
    print("\n[3/5] Building product-collection mapping...")
    product_collection_map = build_product_collection_map(collections)
    print(f"  Mapped {len(product_collection_map)} products to collections")

    # Step 4: Write CSV files
    print("\n[4/5] Writing CSV files...")

    products_csv = os.path.join(OUTPUT_DIR, "kazima_products.csv")
    collections_csv = os.path.join(OUTPUT_DIR, "kazima_collections.csv")
    categories_csv = os.path.join(OUTPUT_DIR, "kazima_categories.csv")

    write_products_csv(products, product_collection_map, products_csv)
    write_collections_csv(collections, collections_csv)
    write_categories_csv(products, product_collection_map, collections, categories_csv)

    # Step 5: Summary
    print("\n[5/5] Summary:")
    print(f"  Products:    {len(products)}")
    total_variants = sum(len(p.get("variants", [])) for p in products)
    print(f"  Variants:    {total_variants}")
    print(f"  Collections: {len(collections)}")
    categories = set(p.get("product_type", "") for p in products if p.get("product_type"))
    print(f"  Categories:  {len(categories)}")
    print(f"\nOutput files:")
    print(f"  {products_csv}")
    print(f"  {collections_csv}")
    print(f"  {categories_csv}")
    print("\nDone!")


if __name__ == "__main__":
    main()
