#!/usr/bin/env python3
"""
GeoTIFF to ZIM Converter
========================
Converts a folder of GeoTIFF files into a browsable map packaged as a .zim file.

Pipeline:
1. Merge all GeoTIFFs into a single VRT (virtual raster)
2. Reproject to EPSG:3857 (Web Mercator) if needed
3. Generate XYZ map tiles using gdal2tiles
4. Build a Leaflet-based web viewer
5. Package everything into a .zim file using zimwriterfs
"""

import os
import sys
import glob
import json
import shutil
import subprocess
import argparse
import math
from pathlib import Path
from xml.etree import ElementTree as ET

# --- Configuration ---
INPUT_DIR = os.environ.get("INPUT_DIR", "/data/input")
OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "/data/output")
WORK_DIR = "/tmp/work"
TILES_DIR = os.path.join(WORK_DIR, "tiles")
WEB_DIR = os.path.join(WORK_DIR, "web")
ZIM_NAME = os.environ.get("ZIM_NAME", "geotiff-maps")
ZIM_TITLE = os.environ.get("ZIM_TITLE", "GeoTIFF Maps")
ZIM_DESCRIPTION = os.environ.get("ZIM_DESCRIPTION", "Offline map generated from GeoTIFF files")
ZIM_CREATOR = os.environ.get("ZIM_CREATOR", "geotiff-to-zim")
ZIM_PUBLISHER = os.environ.get("ZIM_PUBLISHER", "Self-hosted")
ZIM_LANGUAGE = os.environ.get("ZIM_LANGUAGE", "eng")
MIN_ZOOM = int(os.environ.get("MIN_ZOOM", "0"))
MAX_ZOOM = int(os.environ.get("MAX_ZOOM", "18"))
TILE_FORMAT = os.environ.get("TILE_FORMAT", "png")  # png or webp
NUM_PROCESSES = int(os.environ.get("NUM_PROCESSES", "0"))  # 0 = auto
GDAL_MEMORY = int(os.environ.get("GDAL_MEMORY", "2"))  # GB for gdalwarp working memory


def run(cmd, desc="", check=True):
    """Run a shell command with real-time output streaming."""
    print(f"\n{'='*60}")
    print(f"  {desc}" if desc else f"  Running: {cmd[:80]}...")
    print(f"{'='*60}")
    print(f"$ {cmd}\n", flush=True)

    # Use stdbuf to disable output buffering from GDAL tools
    wrapped_cmd = f'stdbuf -oL -eL {cmd}'

    process = subprocess.Popen(
        wrapped_cmd, shell=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1
    )

    for char in iter(lambda: process.stdout.read(1), ''):
        sys.stdout.write(char)
        sys.stdout.flush()

    process.wait()

    if check and process.returncode != 0:
        print(f"\nERROR: Command failed with exit code {process.returncode}")
        sys.exit(1)
    return process


def find_geotiffs(input_dir):
    """Find all GeoTIFF files in the input directory."""
    extensions = ["*.tif", "*.tiff", "*.geotiff", "*.TIF", "*.TIFF"]
    files = []
    for ext in extensions:
        files.extend(glob.glob(os.path.join(input_dir, "**", ext), recursive=True))
    return sorted(set(files))


def get_raster_info(filepath):
    """Get raster metadata using gdalinfo."""
    result = subprocess.run(
        ["gdalinfo", "-json", filepath],
        capture_output=True, text=True
    )
    if result.returncode == 0:
        return json.loads(result.stdout)
    return None


def get_bounds_from_vrt(vrt_path):
    """Extract geographic bounds from a VRT/raster file."""
    result = subprocess.run(
        ["gdalinfo", "-json", vrt_path],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        return None

    info = json.loads(result.stdout)

    # Try to get bounds from cornerCoordinates
    corners = info.get("cornerCoordinates", {})
    if corners:
        ul = corners.get("upperLeft", [0, 0])
        lr = corners.get("lowerRight", [0, 0])

        # Check if already in geographic coordinates (rough check)
        if abs(ul[0]) <= 180 and abs(lr[0]) <= 180:
            return {
                "west": min(ul[0], lr[0]),
                "south": min(ul[1], lr[1]),
                "east": max(ul[0], lr[0]),
                "north": max(ul[1], lr[1]),
            }

    # If in projected coords, use wgs84Extent if available
    wgs84 = info.get("wgs84Extent", {})
    if wgs84 and "coordinates" in wgs84:
        coords = wgs84["coordinates"][0]  # outer ring
        lons = [c[0] for c in coords]
        lats = [c[1] for c in coords]
        return {
            "west": min(lons),
            "south": min(lats),
            "east": max(lons),
            "north": max(lats),
        }

    return None


def calculate_native_zoom(raster_path, bounds):
    """Calculate the max zoom level that matches the native resolution of the raster."""
    result = subprocess.run(
        ["gdalinfo", "-json", raster_path],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        return 16

    info = json.loads(result.stdout)
    size = info.get("size", [0, 0])
    width_px, height_px = size[0], size[1]

    if width_px == 0 or height_px == 0 or not bounds:
        return 16

    # Calculate ground resolution in meters per pixel
    center_lat = (bounds["north"] + bounds["south"]) / 2
    lat_range_m = (bounds["north"] - bounds["south"]) * 111320
    lon_range_m = (bounds["east"] - bounds["west"]) * 111320 * math.cos(math.radians(center_lat))

    res_x = lon_range_m / width_px
    res_y = lat_range_m / height_px
    native_res = min(res_x, res_y)  # finest resolution

    if native_res <= 0:
        return 16

    # At zoom z, each tile pixel = 156543.03 * cos(lat) / 2^z meters
    # Solve for z: z = log2(156543.03 * cos(lat) / native_res)
    zoom = math.log2(156543.03 * math.cos(math.radians(center_lat)) / native_res)
    zoom = int(math.ceil(zoom))

    # Clamp to sane range
    return max(0, min(zoom, 22))


def merge_geotiffs(tif_files, output_vrt):
    """Merge multiple GeoTIFFs into a single VRT."""
    file_list = os.path.join(WORK_DIR, "input_files.txt")
    with open(file_list, "w") as f:
        for tf in tif_files:
            f.write(tf + "\n")

    run(
        f'gdalbuildvrt -input_file_list "{file_list}" "{output_vrt}"',
        desc="Merging GeoTIFFs into virtual raster (VRT)"
    )


def reproject_to_mercator(input_path, output_path):
    """Reproject raster to EPSG:3857 (Web Mercator)."""
    threads = NUM_PROCESSES if NUM_PROCESSES > 0 else os.cpu_count() or 4
    run(
        f'gdalwarp -t_srs EPSG:3857 -r bilinear '
        f'-multi -wo NUM_THREADS={threads} '
        f'-co COMPRESS=LZW -co TILED=YES -co BIGTIFF=IF_SAFER '
        f'-wm {GDAL_MEMORY * 1024 * 1024 * 1024} '
        f'"{input_path}" "{output_path}"',
        desc=f"Reprojecting to Web Mercator (EPSG:3857) using {threads} threads"
    )


def generate_tiles(input_raster, tiles_dir, min_zoom, max_zoom):
    """Generate XYZ map tiles using gdal2tiles."""
    os.makedirs(tiles_dir, exist_ok=True)

    processes = NUM_PROCESSES if NUM_PROCESSES > 0 else os.cpu_count() or 4

    run(
        f'gdal2tiles.py --xyz '
        f'--zoom={min_zoom}-{max_zoom} '
        f'--resampling=average '
        f'--tiledriver={"PNG" if TILE_FORMAT == "png" else "WEBP"} '
        f'--processes={processes} '
        f'"{input_raster}" "{tiles_dir}"',
        desc=f"Generating map tiles (zoom {min_zoom}-{max_zoom}) using {processes} processes"
    )


def build_leaflet_viewer(web_dir, tiles_rel_path, bounds, min_zoom, max_zoom):
    """Create a Leaflet-based HTML map viewer."""
    os.makedirs(web_dir, exist_ok=True)

    # Calculate center
    center_lat = (bounds["north"] + bounds["south"]) / 2
    center_lon = (bounds["east"] + bounds["west"]) / 2

    # Determine initial zoom to fit bounds
    lat_range = bounds["north"] - bounds["south"]
    lon_range = bounds["east"] - bounds["west"]
    extent = max(lat_range, lon_range)
    if extent > 90:
        init_zoom = 3
    elif extent > 30:
        init_zoom = 5
    elif extent > 10:
        init_zoom = 7
    elif extent > 1:
        init_zoom = 10
    elif extent > 0.1:
        init_zoom = 13
    else:
        init_zoom = 15
    init_zoom = max(min_zoom, min(init_zoom, max_zoom))

    tile_ext = "png" if TILE_FORMAT == "png" else "webp"

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{ZIM_TITLE}</title>
    <link rel="stylesheet" href="leaflet/leaflet.css" />
    <script src="leaflet/leaflet.js"></script>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
        #map {{ width: 100vw; height: 100vh; }}
        .info-panel {{
            position: absolute;
            top: 10px;
            right: 10px;
            z-index: 1000;
            background: rgba(255,255,255,0.95);
            padding: 12px 16px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.2);
            max-width: 280px;
            font-size: 13px;
        }}
        .info-panel h3 {{
            margin: 0 0 6px 0;
            font-size: 15px;
        }}
        .info-panel .coords {{
            color: #666;
            font-family: monospace;
            font-size: 12px;
            margin-top: 6px;
        }}
        .search-container {{
            position: absolute;
            top: 10px;
            left: 50px;
            z-index: 1000;
        }}
        .search-container input {{
            width: 260px;
            padding: 8px 12px;
            border: 2px solid #ccc;
            border-radius: 6px;
            font-size: 14px;
            outline: none;
            background: white;
            box-shadow: 0 2px 6px rgba(0,0,0,0.15);
        }}
        .search-container input:focus {{
            border-color: #4A90D9;
        }}
        .search-container button {{
            padding: 8px 14px;
            margin-left: 4px;
            background: #4A90D9;
            color: white;
            border: none;
            border-radius: 6px;
            cursor: pointer;
            font-size: 14px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.15);
        }}
    </style>
</head>
<body>
    <div id="map"></div>

    <div class="search-container">
        <input type="text" id="coord-search" placeholder="Lat, Lon (e.g. -31.95, 115.86)" />
        <button onclick="goToCoords()">Go</button>
    </div>

    <div class="info-panel">
        <h3>{ZIM_TITLE}</h3>
        <p>{ZIM_DESCRIPTION}</p>
        <div class="coords" id="cursor-coords">Move cursor over map</div>
    </div>

    <script>
        var bounds = L.latLngBounds(
            L.latLng({bounds['south']}, {bounds['west']}),
            L.latLng({bounds['north']}, {bounds['east']})
        );

        var map = L.map('map', {{
            center: [{center_lat}, {center_lon}],
            zoom: {init_zoom},
            minZoom: {min_zoom},
            maxZoom: 22
        }});

        // GeoTIFF tile layer
        L.tileLayer('{tiles_rel_path}/{{z}}/{{x}}/{{y}}.{tile_ext}', {{
            minZoom: {min_zoom},
            maxZoom: 22,
            maxNativeZoom: {max_zoom},
            bounds: bounds,
            attribution: '{ZIM_CREATOR}',
            errorTileUrl: ''
        }}).addTo(map);

        // Fit to bounds
        map.fitBounds(bounds);

        // Show coordinates on mouse move
        map.on('mousemove', function(e) {{
            document.getElementById('cursor-coords').innerHTML =
                'Lat: ' + e.latlng.lat.toFixed(6) + ', Lon: ' + e.latlng.lng.toFixed(6);
        }});

        // Coordinate search
        function goToCoords() {{
            var input = document.getElementById('coord-search').value.trim();
            var parts = input.split(/[,\\s]+/);
            if (parts.length >= 2) {{
                var lat = parseFloat(parts[0]);
                var lon = parseFloat(parts[1]);
                if (!isNaN(lat) && !isNaN(lon)) {{
                    map.setView([lat, lon], Math.max(map.getZoom(), {init_zoom + 2}));
                    L.marker([lat, lon]).addTo(map)
                        .bindPopup('Lat: ' + lat.toFixed(6) + '<br>Lon: ' + lon.toFixed(6))
                        .openPopup();
                }}
            }}
        }}

        document.getElementById('coord-search').addEventListener('keypress', function(e) {{
            if (e.key === 'Enter') goToCoords();
        }});
    </script>
</body>
</html>"""

    with open(os.path.join(web_dir, "index.html"), "w") as f:
        f.write(html_content)

    # Create a simple favicon
    create_illustration(web_dir)

    print(f"  Leaflet viewer created at {web_dir}/index.html")


def create_illustration(web_dir):
    """Create a 48x48 PNG illustration for ZIM (required by zimwriterfs)."""
    import struct
    import zlib

    width, height = 48, 48
    # Create a simple blue map icon as raw RGBA pixels
    pixels = []
    for y in range(height):
        row = []
        for x in range(width):
            # Blue rounded square with white border effect
            cx, cy = abs(x - 23.5), abs(y - 23.5)
            if cx > 20 or cy > 20 or (cx > 17 and cy > 17):
                row.extend([0, 0, 0, 0])  # transparent corners
            elif cx > 18 or cy > 18 or (cx > 15 and cy > 15):
                row.extend([255, 255, 255, 255])  # white border
            else:
                row.extend([74, 144, 217, 255])  # blue fill
        pixels.append(bytes([0] + row))  # filter byte + row

    raw = b''.join(pixels)
    compressed = zlib.compress(raw)

    def chunk(ctype, data):
        c = ctype + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)

    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
    png += chunk(b'IDAT', compressed)
    png += chunk(b'IEND', b'')

    with open(os.path.join(web_dir, "illustration.png"), "wb") as f:
        f.write(png)


def download_leaflet(web_dir):
    """Download Leaflet JS/CSS for offline use."""
    leaflet_dir = os.path.join(web_dir, "leaflet")
    os.makedirs(leaflet_dir, exist_ok=True)

    leaflet_version = "1.9.4"
    base_url = f"https://unpkg.com/leaflet@{leaflet_version}/dist"

    for fname in ["leaflet.js", "leaflet.css"]:
        target = os.path.join(leaflet_dir, fname)
        if not os.path.exists(target):
            run(
                f'curl -sL "{base_url}/{fname}" -o "{target}"',
                desc=f"Downloading {fname}"
            )

    # Also grab the marker images
    images_dir = os.path.join(leaflet_dir, "images")
    os.makedirs(images_dir, exist_ok=True)
    for img in ["marker-icon.png", "marker-icon-2x.png", "marker-shadow.png"]:
        target = os.path.join(images_dir, img)
        if not os.path.exists(target):
            run(
                f'curl -sL "{base_url}/images/{img}" -o "{target}"',
                desc=f"Downloading {img}",
                check=False
            )


def build_zim(web_dir, output_path):
    """Package the web directory into a .zim file."""
    threads = NUM_PROCESSES if NUM_PROCESSES > 0 else os.cpu_count() or 4
    run(
        f'zimwriterfs '
        f'--welcome "index.html" '
        f'--illustration "illustration.png" '
        f'--language "{ZIM_LANGUAGE}" '
        f'--title "{ZIM_TITLE}" '
        f'--description "{ZIM_DESCRIPTION}" '
        f'--longDescription "{ZIM_DESCRIPTION}" '
        f'--creator "{ZIM_CREATOR}" '
        f'--publisher "{ZIM_PUBLISHER}" '
        f'--name "{ZIM_NAME}" '
        f'--threads {threads} '
        f'"{web_dir}" "{output_path}"',
        desc=f"Packaging into ZIM file using {threads} threads"
    )


def main():
    print(r"""
   ___           _____ _  __  __    ___         ________  __
  / _ \___ ___  /_  _/(_)/ _|/ _|  / _ | ___   /_  __/ / / /
 / , _/ -_) _ \  / / / // _// _/  / __ |/ _ \   / / / /_/ /
/_/|_|\__/\___/ /_/ /_//_/ /_/   /_/ |_|\___/  /_/  \____/
                                          ... to ZIM converter
    """)

    # Step 1: Find GeoTIFFs
    print(f"\n📂 Scanning for GeoTIFF files in: {INPUT_DIR}")
    tif_files = find_geotiffs(INPUT_DIR)

    if not tif_files:
        print("❌ No GeoTIFF files found! Place .tif/.tiff files in the input directory.")
        sys.exit(1)

    print(f"✅ Found {len(tif_files)} GeoTIFF file(s):")
    for f in tif_files:
        size_mb = os.path.getsize(f) / (1024 * 1024)
        print(f"   - {os.path.basename(f)} ({size_mb:.1f} MB)")

    # Step 2: Setup working directories
    os.makedirs(WORK_DIR, exist_ok=True)
    os.makedirs(TILES_DIR, exist_ok=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Step 3: Merge into VRT
    merged_vrt = os.path.join(WORK_DIR, "merged.vrt")
    if len(tif_files) == 1:
        merged_vrt = tif_files[0]
        print("\n📎 Single file mode - skipping merge step")
    else:
        merge_geotiffs(tif_files, merged_vrt)

    # Step 4: Get bounds and determine zoom levels
    bounds = get_bounds_from_vrt(merged_vrt)
    if not bounds:
        print("❌ Could not determine geographic bounds. Are these valid GeoTIFFs?")
        sys.exit(1)

    print(f"\n🌍 Geographic bounds:")
    print(f"   North: {bounds['north']:.6f}")
    print(f"   South: {bounds['south']:.6f}")
    print(f"   East:  {bounds['east']:.6f}")
    print(f"   West:  {bounds['west']:.6f}")

    # Auto-calculate max zoom from native resolution
    effective_max_zoom = MAX_ZOOM
    native_zoom = calculate_native_zoom(merged_vrt, bounds)
    print(f"\n🔍 Native resolution zoom level: {native_zoom}")

    if MAX_ZOOM < native_zoom:
        print(f"   MAX_ZOOM ({MAX_ZOOM}) is lower than native — using MAX_ZOOM")
        print(f"   (Set MAX_ZOOM={native_zoom} to get full resolution)")
        effective_max_zoom = MAX_ZOOM
    else:
        print(f"   Using native zoom level {native_zoom} for full resolution")
        effective_max_zoom = native_zoom

    # Warn about tile count at high zoom levels
    if effective_max_zoom >= 14:
        est_tiles = 0
        for z in range(MIN_ZOOM, effective_max_zoom + 1):
            est_tiles += 4 ** z  # rough upper bound
        print(f"\n⚠️  High zoom level ({effective_max_zoom}) will generate many tiles")
        print(f"   This may take a while and produce a large ZIM file")

    # Step 5: Reproject to Web Mercator
    mercator_tif = os.path.join(WORK_DIR, "mercator.tif")
    reproject_to_mercator(merged_vrt, mercator_tif)

    # Step 6: Generate tiles
    generate_tiles(mercator_tif, TILES_DIR, MIN_ZOOM, effective_max_zoom)

    # Step 7: Build the web viewer
    # Move tiles into web directory structure
    web_tiles_dir = os.path.join(WEB_DIR, "tiles")
    if os.path.exists(web_tiles_dir):
        shutil.rmtree(web_tiles_dir)
    shutil.copytree(TILES_DIR, web_tiles_dir)

    # Download Leaflet for offline use
    download_leaflet(WEB_DIR)

    # Build the HTML viewer
    build_leaflet_viewer(WEB_DIR, "tiles", bounds, MIN_ZOOM, effective_max_zoom)

    # Step 8: Count total files for info
    total_files = sum(1 for _ in Path(WEB_DIR).rglob("*") if _.is_file())
    total_size = sum(f.stat().st_size for f in Path(WEB_DIR).rglob("*") if f.is_file())
    print(f"\n📊 Web content: {total_files} files, {total_size / (1024*1024):.1f} MB")

    # Step 9: Build ZIM
    zim_output = os.path.join(OUTPUT_DIR, f"{ZIM_NAME}.zim")
    build_zim(WEB_DIR, zim_output)

    # Done!
    zim_size = os.path.getsize(zim_output) / (1024 * 1024)
    print(f"\n{'='*60}")
    print(f"  ✅ SUCCESS!")
    print(f"  📦 ZIM file: {zim_output}")
    print(f"  📏 Size: {zim_size:.1f} MB")
    print(f"  🔎 Zoom levels: {MIN_ZOOM}-{effective_max_zoom}")
    print(f"{'='*60}")
    print(f"\nLoad this .zim file in Kiwix to browse your maps offline!")


if __name__ == "__main__":
    main()
