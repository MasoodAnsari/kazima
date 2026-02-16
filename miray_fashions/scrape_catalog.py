"""
Miray Fashions Catalog Scraper
Scrapes all products from mirayfashions.com sitemap, extracts product data
and image URLs, and saves to CSV files.
"""

import csv
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PRODUCTS_CSV = os.path.join(BASE_DIR, "miray_products.csv")
COLLECTIONS_CSV = os.path.join(BASE_DIR, "miray_collections.csv")
SITEMAP_URL = "https://www.mirayfashions.com/sitemap.xml"
COLLECTIONS_URL = "https://www.mirayfashions.com/collections"

MAX_WORKERS = 5
TIMEOUT = 30
DELAY = 0.2  # seconds between requests per thread

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def fetch_sitemap():
    """Fetch and parse the sitemap to get all product URLs."""
    print("Fetching sitemap...")
    resp = requests.get(SITEMAP_URL, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()

    root = ET.fromstring(resp.content)
    ns = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}

    urls = []
    for url_elem in root.findall("ns:url", ns):
        loc = url_elem.find("ns:loc", ns)
        if loc is not None:
            urls.append(loc.text.strip())

    product_urls = [u for u in urls if "/category/" in u]
    other_urls = [u for u in urls if "/category/" not in u]

    print(f"  Total sitemap URLs: {len(urls)}")
    print(f"  Product URLs: {len(product_urls)}")
    print(f"  Other URLs: {len(other_urls)}")
    return product_urls, other_urls


def extract_product_data(url):
    """Scrape a single product page and extract all data."""
    time.sleep(DELAY)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except Exception as e:
        return {"url": url, "error": str(e)}

    soup = BeautifulSoup(resp.text, "html.parser")

    data = {
        "url": url,
        "name": "",
        "price": "",
        "compare_price": "",
        "description": "",
        "category": "",
        "handle": "",
        "product_id": "",
        "image_urls": [],
        "error": None,
    }

    # Parse URL structure: /category/{category}/{handle}/{id}
    path_parts = urlparse(url).path.strip("/").split("/")
    if len(path_parts) >= 4:
        data["category"] = path_parts[1]
        data["handle"] = path_parts[2]
        data["product_id"] = path_parts[3]
    elif len(path_parts) >= 3:
        data["category"] = path_parts[1]
        data["handle"] = path_parts[2]

    # Try JSON-LD structured data first (most reliable)
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            ld = json.loads(script.string)
            if isinstance(ld, dict) and ld.get("@type") == "Product":
                data["name"] = ld.get("name", "")
                data["description"] = ld.get("description", "")
                if "offers" in ld:
                    offers = ld["offers"]
                    if isinstance(offers, dict):
                        data["price"] = str(offers.get("price", ""))
                    elif isinstance(offers, list) and offers:
                        data["price"] = str(offers[0].get("price", ""))
                if "image" in ld:
                    imgs = ld["image"]
                    if isinstance(imgs, str):
                        data["image_urls"].append(imgs)
                    elif isinstance(imgs, list):
                        data["image_urls"].extend(imgs)
                break
        except (json.JSONDecodeError, TypeError):
            continue

    # Fallback: meta tags
    if not data["name"]:
        og_title = soup.find("meta", property="og:title")
        if og_title:
            data["name"] = og_title.get("content", "")

    if not data["description"]:
        og_desc = soup.find("meta", property="og:description")
        if og_desc:
            data["description"] = og_desc.get("content", "")

    if not data["price"]:
        price_meta = soup.find("meta", property="product:price:amount")
        if price_meta:
            data["price"] = price_meta.get("content", "")

    # Collect ALL Cloudinary image URLs from the page
    cloudinary_urls = set()
    for img in soup.find_all("img"):
        src = img.get("src", "")
        if "res.cloudinary.com" in src and "/miray/" in src:
            cloudinary_urls.add(src.split("?")[0])
        srcset = img.get("srcset", "")
        for part in srcset.split(","):
            part = part.strip().split(" ")[0]
            if "res.cloudinary.com" in part and "/miray/" in part:
                cloudinary_urls.add(part.split("?")[0])

    # Also check og:image and other meta image tags
    for meta in soup.find_all("meta"):
        content = meta.get("content", "")
        if "res.cloudinary.com" in content and "/miray/" in content:
            cloudinary_urls.add(content.split("?")[0])

    # Also search the raw HTML for cloudinary URLs (Next.js embeds data in scripts)
    for match in re.findall(r'https://res\.cloudinary\.com/djtva6hec/image/upload/[^"\'\\,\s]+', resp.text):
        clean = match.split("?")[0]
        if "/miray/" in clean:
            cloudinary_urls.add(clean)

    # Merge with JSON-LD images, dedup
    all_urls = []
    seen = set()
    for u in data["image_urls"]:
        clean = u.split("?")[0]
        if clean not in seen:
            seen.add(clean)
            all_urls.append(clean)
    for u in sorted(cloudinary_urls):
        clean = u.split("?")[0]
        if clean not in seen:
            seen.add(clean)
            all_urls.append(clean)

    data["image_urls"] = all_urls
    return data


def scrape_collections():
    """Scrape the collections page."""
    print("\nScraping collections page...")
    try:
        resp = requests.get(COLLECTIONS_URL, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except Exception as e:
        print(f"  Error fetching collections: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    collections = []

    # Look for collection links and images
    cloudinary_imgs = {}
    for img in soup.find_all("img"):
        src = img.get("src", "")
        if "res.cloudinary.com" in src and "/miray/" in src:
            # Try to find the parent link
            parent_a = img.find_parent("a")
            if parent_a:
                href = parent_a.get("href", "")
                alt = img.get("alt", "")
                cloudinary_imgs[href] = {"image": src.split("?")[0], "alt": alt}

    # Also search raw HTML for collection data
    for match in re.findall(r'href="(/collections/[^"]+)"', resp.text):
        if match not in cloudinary_imgs:
            cloudinary_imgs[match] = {"image": "", "alt": ""}

    for href, info in cloudinary_imgs.items():
        handle = href.strip("/").split("/")[-1] if "/" in href else href
        collections.append({
            "title": info["alt"] or handle.replace("-", " ").title(),
            "handle": handle,
            "url": f"https://www.mirayfashions.com{href}" if href.startswith("/") else href,
            "image_url": info["image"],
        })

    # Also try to find collection data from the Next.js script tags
    for script in soup.find_all("script"):
        text = script.string or ""
        # Look for collection-related data in Next.js hydration scripts
        for m in re.findall(r'"name"\s*:\s*"([^"]+)".*?"slug"\s*:\s*"([^"]+)".*?"image"\s*:\s*"(https://res\.cloudinary\.com[^"]+)"', text):
            name, slug, image = m
            if not any(c["handle"] == slug for c in collections):
                collections.append({
                    "title": name,
                    "handle": slug,
                    "url": f"https://www.mirayfashions.com/collections/{slug}",
                    "image_url": image.split("?")[0],
                })

    print(f"  Found {len(collections)} collections")
    return collections


def save_products_csv(products):
    """Save product data to CSV."""
    with open(PRODUCTS_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Product ID", "Product Name", "Handle", "Description", "Category",
            "Price", "Compare Price", "Image URLs", "Product URL"
        ])
        for p in products:
            if p.get("error"):
                continue
            writer.writerow([
                p["product_id"],
                p["name"],
                p["handle"],
                p["description"],
                p["category"],
                p["price"],
                p["compare_price"],
                " | ".join(p["image_urls"]),
                p["url"],
            ])
    print(f"\nProducts CSV saved: {PRODUCTS_CSV}")


def save_collections_csv(collections):
    """Save collection data to CSV."""
    with open(COLLECTIONS_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["Collection Title", "Handle", "Image URL", "Collection URL"])
        for c in collections:
            writer.writerow([
                c["title"],
                c["handle"],
                c.get("image_url", ""),
                c["url"],
            ])
    print(f"Collections CSV saved: {COLLECTIONS_CSV}")


def main():
    product_urls, other_urls = fetch_sitemap()

    # Scrape all product pages concurrently
    print(f"\nScraping {len(product_urls)} product pages ({MAX_WORKERS} threads)...\n")
    products = []
    errors = []
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(extract_product_data, url): url for url in product_urls}
        done = 0
        for future in as_completed(futures):
            result = future.result()
            done += 1
            if result.get("error"):
                errors.append(result)
            else:
                products.append(result)
            if done % 20 == 0 or done == len(product_urls):
                elapsed = time.time() - start_time
                print(f"  [{done}/{len(product_urls)}] {len(products)} OK, {len(errors)} errors ({elapsed:.1f}s)")

    elapsed = time.time() - start_time
    total_images = sum(len(p["image_urls"]) for p in products)
    print(f"\nScraping complete in {elapsed:.1f}s")
    print(f"  Products scraped: {len(products)}")
    print(f"  Errors: {len(errors)}")
    print(f"  Total image URLs: {total_images}")

    if errors:
        print("\n  Failed URLs:")
        for e in errors[:10]:
            print(f"    {e['url']}: {e['error']}")

    # Sort by category then name
    products.sort(key=lambda p: (p.get("category", ""), p.get("name", "")))

    save_products_csv(products)

    # Scrape collections
    collections = scrape_collections()
    save_collections_csv(collections)

    print(f"\n{'='*50}")
    print(f"SUMMARY")
    print(f"  Products: {len(products)}")
    print(f"  Total product images: {total_images}")
    print(f"  Collections: {len(collections)}")
    print(f"  Errors: {len(errors)}")


if __name__ == "__main__":
    main()
