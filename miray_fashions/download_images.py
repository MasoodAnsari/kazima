"""
Miray Fashions Image Downloader
Downloads all product and collection images into an organized folder structure.

Folder structure:
  images/
    products/{handle}/1.jpg, 2.jpg, ...
    collections/{handle}/banner.jpg
    download_report.txt
"""

import csv
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from urllib.parse import urlparse

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGES_DIR = os.path.join(BASE_DIR, "images")
PRODUCTS_DIR = os.path.join(IMAGES_DIR, "products")
COLLECTIONS_DIR = os.path.join(IMAGES_DIR, "collections")
PRODUCTS_CSV = os.path.join(BASE_DIR, "miray_products.csv")
COLLECTIONS_CSV = os.path.join(BASE_DIR, "miray_collections.csv")
REPORT_FILE = os.path.join(IMAGES_DIR, "download_report.txt")

MAX_WORKERS = 10
MAX_RETRIES = 3
TIMEOUT = 30

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
}


def get_extension(url):
    """Determine file extension from URL."""
    path = urlparse(url).path.lower()
    if path.endswith(".png"):
        return ".png"
    elif path.endswith(".webp"):
        return ".webp"
    elif path.endswith(".gif"):
        return ".gif"
    return ".jpg"


def read_product_images():
    """Read product CSV and return {handle: [url1, url2, ...]} with unique URLs per handle."""
    handle_images = defaultdict(list)
    seen = defaultdict(set)
    with open(PRODUCTS_CSV, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            handle = row["Handle"].strip()
            urls_str = row.get("Image URLs", "").strip()
            if not handle or not urls_str:
                continue
            for url in urls_str.split(" | "):
                url = url.strip()
                if url and url not in seen[handle]:
                    seen[handle].add(url)
                    handle_images[handle].append(url)
    return dict(handle_images)


def read_collection_images():
    """Read collection CSV and return {handle: url} for collections with images."""
    handle_images = {}
    with open(COLLECTIONS_CSV, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            handle = row["Handle"].strip()
            url = row.get("Image URL", "").strip()
            if handle and url:
                handle_images[handle] = url
    return handle_images


def download_file(url, dest_path):
    """Download a single file with retry logic. Returns (dest_path, success, size, error)."""
    if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
        return (dest_path, True, os.path.getsize(dest_path), "skipped (exists)")

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True)
            resp.raise_for_status()
            with open(dest_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)
            size = os.path.getsize(dest_path)
            if size == 0:
                os.remove(dest_path)
                return (dest_path, False, 0, "empty file")
            return (dest_path, True, size, None)
        except Exception as e:
            if attempt == MAX_RETRIES:
                # Clean up partial file
                if os.path.exists(dest_path):
                    os.remove(dest_path)
                return (dest_path, False, 0, str(e))
            time.sleep(1)

    return (dest_path, False, 0, "unknown error")


def main():
    os.makedirs(PRODUCTS_DIR, exist_ok=True)
    os.makedirs(COLLECTIONS_DIR, exist_ok=True)

    print("Reading CSVs...")
    product_images = read_product_images()
    collection_images = read_collection_images()

    total_product_urls = sum(len(urls) for urls in product_images.values())
    print(f"Found {len(product_images)} products with {total_product_urls} images")
    print(f"Found {len(collection_images)} collections with images")

    # Build download tasks: (url, dest_path)
    tasks = []

    for handle, urls in product_images.items():
        folder = os.path.join(PRODUCTS_DIR, handle)
        os.makedirs(folder, exist_ok=True)
        for i, url in enumerate(urls, start=1):
            ext = get_extension(url)
            dest = os.path.join(folder, f"{i}{ext}")
            tasks.append((url, dest))

    for handle, url in collection_images.items():
        folder = os.path.join(COLLECTIONS_DIR, handle)
        os.makedirs(folder, exist_ok=True)
        ext = get_extension(url)
        dest = os.path.join(folder, f"banner{ext}")
        tasks.append((url, dest))

    total = len(tasks)
    print(f"\nTotal download tasks: {total}")
    print(f"Starting download with {MAX_WORKERS} threads...\n")

    successes = 0
    failures = 0
    skipped = 0
    total_size = 0
    failed_list = []
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(download_file, url, dest): (url, dest) for url, dest in tasks}
        done_count = 0
        for future in as_completed(futures):
            dest_path, success, size, error = future.result()
            done_count += 1
            if success:
                total_size += size
                if error == "skipped (exists)":
                    skipped += 1
                else:
                    successes += 1
            else:
                failures += 1
                url, _ = futures[future]
                failed_list.append((url, dest_path, error))

            if done_count % 50 == 0 or done_count == total:
                elapsed = time.time() - start_time
                print(f"  [{done_count}/{total}] {successes} downloaded, {skipped} skipped, {failures} failed ({elapsed:.1f}s)")

    elapsed = time.time() - start_time
    size_mb = total_size / (1024 * 1024)

    print(f"\n{'='*50}")
    print(f"Download complete in {elapsed:.1f}s")
    print(f"  Downloaded: {successes}")
    print(f"  Skipped (already existed): {skipped}")
    print(f"  Failed: {failures}")
    print(f"  Total size: {size_mb:.1f} MB")

    # Write report
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write("MIRAY FASHIONS IMAGE DOWNLOAD REPORT\n")
        f.write(f"{'='*50}\n")
        f.write(f"Date: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Total tasks: {total}\n")
        f.write(f"Downloaded: {successes}\n")
        f.write(f"Skipped (already existed): {skipped}\n")
        f.write(f"Failed: {failures}\n")
        f.write(f"Total size: {size_mb:.1f} MB\n")
        f.write(f"Time elapsed: {elapsed:.1f}s\n")
        f.write(f"Products: {len(product_images)} handles, {total_product_urls} images\n")
        f.write(f"Collections: {len(collection_images)} with banners\n")
        if failed_list:
            f.write(f"\nFAILED DOWNLOADS:\n")
            f.write(f"{'-'*50}\n")
            for url, dest, error in failed_list:
                f.write(f"  URL: {url}\n  Dest: {dest}\n  Error: {error}\n\n")

    print(f"\nReport saved to: {REPORT_FILE}")


if __name__ == "__main__":
    main()
