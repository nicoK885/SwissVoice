"""Export SwissVoice home-screen icons with Inkscape from the supplied SVG."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

OUT = Path(__file__).resolve().parents[1] / "frontend" / "public" / "icons"


def main() -> None:
    source = (OUT / "icon.svg").read_text(encoding="utf-8")
    if 'rx="44"' not in source or "translate(26 26) scale(0.74)" not in source:
        raise ValueError("Review the full-bleed background and maskable safe zone for this artwork.")
    square = source.replace(' rx="44"', "", 1)
    mask = square.replace("translate(26 26) scale(0.74)", "translate(32 32) scale(0.68)")
    with TemporaryDirectory() as tmp:
        svg = Path(tmp) / "export.svg"
        for filename, size, artwork in [
            ("icon-192.png", 192, source),
            ("icon-512.png", 512, source),
            ("apple-touch-icon.png", 180, square),
            ("icon-maskable-512.png", 512, mask),
        ]:
            svg.write_text(artwork, encoding="utf-8")
            subprocess.run(
                ["inkscape", str(svg), "-w", str(size), "-o", str(OUT / filename)], check=True
            )


if __name__ == "__main__":
    main()
