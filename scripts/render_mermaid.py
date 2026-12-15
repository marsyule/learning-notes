"""Render Mermaid diagrams only in the generated website sources."""
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

FENCE = re.compile(r"(?m)^ {0,3}\x60{3,}[ \t]*mermaid[ \t]*$")
IMAGE = re.compile(r"!\[[^\]]*\]\(\./([^)\s]+\.svg)(?:\s+\"[^\"]*\")?\)")


# SVGs generated with width="100%" have no useful intrinsic width in browsers.
# Preserve their aspect ratio and choose natural dimensions bounded for reading.
SVG_OPEN = re.compile(r"<svg\b[^>]*>", re.DOTALL)


def normalize_svg_size(path, root):
    viewbox = root.get("viewBox", "").replace(",", " ").split()
    if len(viewbox) != 4:
        raise RuntimeError(f"{path}: missing or invalid viewBox")
    width, height = map(float, viewbox[2:])
    if not (width > 0 and height > 0):
        raise RuntimeError(f"{path}: invalid diagram dimensions")
    # Keep small diagrams at natural size; scale down tall/wide diagrams only.
    scale = min(1.0, 900 / width, 560 / height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    text = path.read_text(encoding="utf-8")
    match = SVG_OPEN.search(text)
    if match is None:
        raise RuntimeError(f"{path}: missing SVG opening tag")
    tag = match.group()
    tag = re.sub(r'\s+(?:width|height)=(?:"[^"]*"|\'[^\']*\')', "", tag)
    tag = tag[:-1] + f' width="{w}" height="{h}">'
    path.write_text(text[:match.start()] + tag + text[match.end():], encoding="utf-8")


with TemporaryDirectory() as tmp:
    config = Path(tmp) / "puppeteer.json"
    config.write_text('{"args":["--no-sandbox","--disable-setuid-sandbox"]}', encoding="utf-8")
    sources = [*Path("deepagents").glob("chapter*.md"),
               *Path("agent-architecture").glob("*.md"),
               *Path("how-agentic").glob("*.md")]
    for source in sorted(sources):
        text = source.read_text(encoding="utf-8")
        count = len(FENCE.findall(text))
        if not count:
            continue
        target = Path("docs") / source.parent / ("index.md" if source.name == "README.md" else source.name)
        subprocess.run([
            "mmdc", "-i", str(source), "-o", str(target),
            "-p", str(config), "-t", "neutral", "-b", "white",
        ], check=True)
        rendered = target.read_text(encoding="utf-8")
        if FENCE.search(rendered):
            raise RuntimeError(f"{target}: unconverted Mermaid fence")
        images = [name for name in IMAGE.findall(rendered)
                  if name.startswith(target.stem + "-")]
        if len(images) != count:
            raise RuntimeError(f"{target}: expected {count} diagrams, found {len(images)}")
        for name in images:
            path = target.parent / name
            root = ElementTree.parse(path).getroot()
            if root.tag != "{http://www.w3.org/2000/svg}svg":
                raise RuntimeError(f"{path}: not an SVG")
            normalize_svg_size(path, root)
            ElementTree.parse(path)
        print(f"{target}: rendered and validated {count} SVG diagrams", flush=True)
