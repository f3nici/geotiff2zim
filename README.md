# GeoTIFF to ZIM Converter 🗺️

Converts a folder of GeoTIFF files into a `.zim` file that can be browsed as an interactive offline map in [Kiwix](https://kiwix.org).

## How It Works

1. **Merges** all GeoTIFF files into a single virtual raster (VRT)
2. **Reprojects** to Web Mercator (EPSG:3857)
3. **Generates** XYZ map tiles at configurable zoom levels using GDAL
4. **Builds** a Leaflet-based web map viewer with coordinate search
5. **Packages** everything into a `.zim` file using `zimwriterfs`

## Quick Start (Dockge)

1. Create a new stack in Dockge
2. Paste the contents of `docker-compose.yml`
3. Edit the volume paths:
   - `/path/to/your/geotiffs` → folder containing your `.tif` files
   - `/path/to/your/output` → where the `.zim` file will be saved
4. Click **Start** and wait for the conversion to complete
5. Load the `.zim` file in Kiwix

## Configuration

All settings are configurable via environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `ZIM_NAME` | `geotiff-maps` | Output filename (without `.zim`) |
| `ZIM_TITLE` | `GeoTIFF Maps` | Title shown in Kiwix library |
| `ZIM_DESCRIPTION` | `Offline map...` | Description in Kiwix |
| `MIN_ZOOM` | `0` | Minimum tile zoom level |
| `MAX_ZOOM` | `18` | Maximum tile zoom level (auto-adjusted) |
| `TILE_FORMAT` | `png` | Tile format: `png` or `webp` |
| `NUM_PROCESSES` | `0` | CPU cores for tiling (0 = auto) |
| `ZIM_LANGUAGE` | `eng` | ISO 639-3 language code |
| `ZIM_CREATOR` | `geotiff-to-zim` | Creator metadata |
| `ZIM_PUBLISHER` | `Self-hosted` | Publisher metadata |

## Serving with Kiwix

Uncomment the `kiwix-serve` section in `docker-compose.yml` to automatically serve the generated `.zim` file. It will be available at `http://your-server:8888`.

Alternatively, load the `.zim` file in:
- **Kiwix Desktop** (Windows/Mac/Linux)
- **Kiwix Android** (mobile)
- **Kiwix Serve** (Docker/self-hosted)

## Map Features

The generated ZIM includes:
- **Pan and zoom** navigation
- **Coordinate search** (enter lat/lon to jump to a location)
- **Cursor coordinates** display
- **Responsive** layout for desktop and mobile
- **Offline** - no internet required once loaded in Kiwix

## Performance Tips

- **Large datasets**: Use `tmpfs` mount for `/tmp/work` (uncommented in compose file) to speed up tile generation
- **WebP tiles**: Set `TILE_FORMAT=webp` for ~30-50% smaller `.zim` files
- **Limit zoom**: Lower `MAX_ZOOM` dramatically reduces tile count and processing time. Each zoom level roughly quadruples the number of tiles.
- **Resource limits**: Use the `deploy.resources` section for large datasets

## Supported Input Formats

Any GDAL-compatible GeoTIFF:
- `.tif`, `.tiff`, `.geotiff`
- Any CRS (auto-reprojected to Web Mercator)
- Single or multi-band rasters
- Files in subdirectories are found recursively
