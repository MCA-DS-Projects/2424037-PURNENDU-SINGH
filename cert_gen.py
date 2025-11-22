from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import pandas as pd
from PIL import Image, ImageDraw, ImageFont
from PIL import __path__ as PIL_PATHS

from utils.zip_utils import create_zip_from_files

REQUIRED_COLUMNS = {"name", "course", "email"}
DEFAULT_FIELDS = ["name", "course", "email", "certificate_number", "date"]


@dataclass
class TemplateInfo:
    name: str
    slug: str
    path: Path
    is_default: bool = False


def ensure_directories(*paths: Path):
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)


def copy_default_fonts(font_folder: Path, default_fonts: List[Dict[str, str]]):
    """Copy bundled PIL fonts into the static/fonts directory if they are missing."""
    pil_fonts_dir = Path(PIL_PATHS[0]) / "fonts"
    ensure_directories(font_folder)

    for font in default_fonts:
        source = pil_fonts_dir / font["file"]
        destination = font_folder / font["file"]
        if source.exists() and not destination.exists():
            destination.write_bytes(source.read_bytes())


def list_fonts(font_folder: Path, default_fonts: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """
    Return all available fonts for the UI dropdown.

    - First, copy bundled PIL fonts listed in ``default_fonts`` into ``font_folder``.
    - Then, include:
      * every configured default font that actually exists on disk
      * every ``.ttf`` file found in ``font_folder`` (so users can drop custom fonts in)
    """
    copy_default_fonts(font_folder, default_fonts)
    fonts: List[Dict[str, str]] = []

    # Track files we've already added to avoid duplicates
    seen_files = set()

    # Include configured defaults if present
    for font in default_fonts:
        file_path = font_folder / font["file"]
        if file_path.exists():
            fonts.append({"name": font["name"], "file": str(file_path)})
            seen_files.add(file_path.resolve())

    # Include any extra .ttf fonts that were manually dropped into the folder
    if font_folder.exists():
        for ttf_path in font_folder.glob("*.ttf"):
            resolved = ttf_path.resolve()
            if resolved in seen_files:
                continue

            # Derive a human-readable name from the filename
            stem = ttf_path.stem.replace("_", " ").strip()
            display_name = stem.title() or ttf_path.name
            fonts.append({"name": display_name, "file": str(ttf_path)})
            seen_files.add(resolved)

    return fonts


def ensure_default_templates(template_dir: Path) -> List[TemplateInfo]:
    """Create simple default certificate templates if they don't already exist."""
    ensure_directories(template_dir)
    defaults = [
        ("Merito Classic", "merito-classic", (243, 244, 246), (37, 99, 235)),
        ("Merito Midnight", "merito-midnight", (15, 23, 42), (248, 250, 252)),
        ("Merito Sunset", "merito-sunset", (255, 247, 237), (234, 88, 12)),
    ]

    templates: List[TemplateInfo] = []

    for name, slug, bg_color, accent in defaults:
        file_path = template_dir / f"{slug}.png"
        if not file_path.exists():
            create_template_image(file_path, name, bg_color, accent)
        templates.append(TemplateInfo(name=name, slug=slug, path=file_path, is_default=True))

    # Include user-uploaded templates
    for png_file in template_dir.glob("*.png"):
        if png_file.name not in {f"{slug}.png" for _, slug, *_ in defaults}:
            templates.append(
                TemplateInfo(name=png_file.stem.replace("_", " ").title(), slug=png_file.stem, path=png_file)
            )

    return templates


def create_template_image(path: Path, title: str, bg_color: Tuple[int, int, int], accent_color: Tuple[int, int, int]):
    width, height = 1600, 1100
    image = Image.new("RGB", (width, height), color=bg_color)
    draw = ImageDraw.Draw(image)

    border_margin = 60
    draw.rectangle(
        [border_margin, border_margin, width - border_margin, height - border_margin],
        outline=accent_color,
        width=6,
    )

    font_path = Path(PIL_PATHS[0]) / "fonts" / "DejaVuSans-Bold.ttf"
    try:
        font_title = ImageFont.truetype(str(font_path), 80)
    except (OSError, IOError):
        font_title = ImageFont.load_default()
    
    text = title
    tb = draw.textbbox((0, 0), text, font=font_title)
    text_width, text_height = tb[2] - tb[0], tb[3] - tb[1]
    draw.text(
        ((width - text_width) / 2, 200),
        text,
        fill=accent_color,
        font=font_title,
    )

    subtitle = "Certificate of Achievement"
    try:
        font_sub = ImageFont.truetype(str(font_path), 48)
    except (OSError, IOError):
        font_sub = ImageFont.load_default()
    sb = draw.textbbox((0, 0), subtitle, font=font_sub)
    sub_width, sub_height = sb[2] - sb[0], sb[3] - sb[1]
    draw.text(((width - sub_width) / 2, 320), subtitle, fill=accent_color, font=font_sub)

    image.save(path, "PNG")


def allowed_file(filename: str, allowed: Iterable[str]) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed


def load_attendees(data_file: Path) -> List[Dict[str, str]]:
    suffix = data_file.suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(data_file)
    else:
        df = pd.read_excel(data_file)

    df.columns = [column.strip().lower() for column in df.columns]
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")

    df.fillna("", inplace=True)
    return df.to_dict(orient="records")


def parse_mapping(mapping_json: str) -> Dict[str, Dict[str, float]]:
    mapping = json.loads(mapping_json)
    parsed = {}
    for field, config in mapping.items():
        parsed[field] = {
            "x_pct": float(config.get("x_pct", 0.5)),
            "y_pct": float(config.get("y_pct", 0.5)),
            "font_size": int(config.get("font_size", 42)),
            "color": config.get("color", "#1E293B"),
            "alignment": config.get("alignment", "center"),
        }
    return parsed


def format_certificate_number(index: int, prefix: str, date_code: str) -> str:
    prefix = prefix.strip() or "001"
    return f"{prefix}-{date_code}-{index + 1:03d}"


def render_certificate(
    template_path: Path,
    output_path: Path,
    mapping: Dict[str, Dict[str, float]],
    data: Dict[str, str],
    common_details: Dict[str, str],
    font_path: Path,
) -> Path:
    image = Image.open(template_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    width, height = image.size

    for field, config in mapping.items():
        text_value = data.get(field) or common_details.get(field) or ""
        if not text_value:
            continue

        font_size = config.get("font_size", 42)
        try:
            font = ImageFont.truetype(str(font_path), font_size)
        except OSError:
            font = ImageFont.load_default()

        text_color = config.get("color", "#1E293B")

        x = float(config.get("x_pct", 0.5)) * width
        y = float(config.get("y_pct", 0.5)) * height

        bbox = draw.textbbox((0, 0), text_value, font=font)
        text_width, text_height = bbox[2] - bbox[0], bbox[3] - bbox[1]

        alignment = config.get("alignment", "center")
        if alignment == "center":
            x -= text_width / 2
        elif alignment == "right":
            x -= text_width

        y -= text_height / 2
        draw.text((x, y), text_value, font=font, fill=text_color)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, "PNG")
    return output_path


def generate_certificates(
    template_path: Path,
    attendees: List[Dict[str, str]],
    mapping: Dict[str, Dict[str, float]],
    common_details: Dict[str, str],
    font_path: Path,
    output_dir: Path,
    prefix: str,
    date_code: str,
) -> List[Path]:
    generated_files = []
    ensure_directories(output_dir)

    for index, attendee in enumerate(attendees):
        row_data = attendee.copy()
        certificate_number = format_certificate_number(index, prefix, date_code)
        row_data["certificate_number"] = certificate_number
        row_data.setdefault("date", common_details.get("date", date_code))

        filename = f"{attendee.get('name', 'attendee').replace(' ', '_')}_{certificate_number}.png"
        output_path = output_dir / filename
        render_certificate(template_path, output_path, mapping, row_data, common_details, font_path)
        generated_files.append(output_path)

    return generated_files


def generate_preview(
    template_path: Path,
    mapping: Dict[str, Dict[str, float]],
    sample_data: Dict[str, str],
    common_details: Dict[str, str],
    font_path: Path,
    preview_path: Path,
) -> Path:
    ensure_directories(preview_path.parent)
    render_certificate(template_path, preview_path, mapping, sample_data, common_details, font_path)
    return preview_path


def bundle_certificates(files: List[Path], zip_path: Path) -> Path:
    return create_zip_from_files(files, zip_path)

# Empty file
