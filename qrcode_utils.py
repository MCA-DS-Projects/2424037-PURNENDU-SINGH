from pathlib import Path
from typing import Optional

import qrcode


def generate_qr_code(data: str, output_path: Path, box_size: int = 10, border: int = 4) -> Path:
    """Generate a QR code image for the supplied data."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=box_size,
        border=border,
    )
    qr.add_data(data)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")
    img.save(output_path)
    return output_path


