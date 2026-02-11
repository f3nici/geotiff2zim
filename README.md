# GeoTIFF to ZIM Converter 🗺️

Converts a folder of GeoTIFF files into a `.zim` file that can be browsed as an interactive offline map in [Kiwix](https://kiwix.org).

## How It Works

1. **Merges** all GeoTIFF files into a single virtual raster (VRT)
2. **Reprojects** to Web Mercator (EPSG:3857)
3. **Generates** XYZ map tiles at configurable zoom levels using GDAL
4. **Builds** a Leaflet-based web map viewer with coordinate search
5. **Packages** everything into a `.zim` file using `zimwriterfs`

## Quick Start (Dockger-compose)

```yaml
services:
  geotiff-to-zim:
    image: f3nici/geotiff2zim:latest
    container_name: geotiff2zim
    restart: no # Ensure it doesnt restart and try to remake the file.
    environment:
      - ZIM_NAME=fenicimaps
      - ZIM_TITLE=Offline Maps
      - ZIM_DESCRIPTION=Offline maps
      - ZIM_CREATOR=fenici
      - ZIM_PUBLISHER=f3nici
      - ZIM_LANGUAGE=eng
      - MIN_ZOOM=0
      - MAX_ZOOM=18
      - TILE_FORMAT=png
      - NUM_PROCESSES=4 # Number of Cores to use (0 means all)
      - GDAL_MEMORY=12 # Amount of RAM to use in GB
    volumes:
      # Location of all .tif files
      - ./input:/data/input:ro
      # Location you want the .zim file to be put
      - ./output:/data/output
networks: {}
```

## Configuration

All settings are configurable via environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `ZIM_NAME` | `geotiff-maps` | Output filename (without `.zim`) |
| `ZIM_TITLE` | `GeoTIFF Maps` | Title shown in Kiwix library |
| `ZIM_DESCRIPTION` | `Offline map...` | Description in Kiwix |
| `ZIM_CREATOR` | `geotiff-to-zim` | Creator metadata |
| `ZIM_PUBLISHER` | `Self-hosted` | Publisher metadata |
| `MIN_ZOOM` | `0` | Minimum tile zoom level |
| `MAX_ZOOM` | `18` | Maximum tile zoom level (auto-adjusted) |
| `TILE_FORMAT` | `png` | Tile format: `png` or `webp` |
| `ZIM_LANGUAGE` | `eng` | ISO 639-3 language code |
| `NUM_PROCESSES` | `0` | CPU cores for tiling (0 = auto) |
| `GDAL_MEMORY` | `12` | RAM to use when creating file |

## Serving with Kiwix

Load the `.zim` file in:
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

- **Large datasets**: Increase `GDAL_MEMORY` to speed up tile generation
- **WebP tiles**: Set `TILE_FORMAT=webp` for ~30-50% smaller `.zim` files
- **Limit zoom**: Lower `MAX_ZOOM` dramatically reduces tile count and processing time. Each zoom level roughly quadruples the number of tiles.

## Supported Input Formats

Any GDAL-compatible GeoTIFF:
- `.tif`, `.tiff`, `.geotiff`
- Any CRS (auto-reprojected to Web Mercator)
- Single or multi-band rasters
- Files in subdirectories are found recursively
