import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps


def read_preview(image_path):
    if not isinstance(image_path, (str, Path)) or not str(image_path):
        raise ValueError('image path must be a non-empty string or Path')
    path = Path(image_path).expanduser().absolute()
    with path.open('rb') as stream:
        header = stream.read(26)
    if header.startswith(b'\x89PNG\r\n\x1a\n') and header[24:25] != b'\x08':
        raise ValueError('only 8-bit PNG is supported; render an 8-bit sRGB preview')
    with Image.open(path) as opened:
        if opened.format not in ('PNG', 'JPEG') or opened.mode not in ('RGB', 'RGBA'):
            raise ValueError('expected an 8-bit RGB PNG/JPEG preview, not RAW, palette, or grayscale')
        if getattr(opened, 'n_frames', 1) != 1:
            raise ValueError('animated images are not supported')
        icc = opened.info.get('icc_profile')
        image = ImageOps.exif_transpose(opened)
        if image.mode == 'RGBA' or 'transparency' in opened.info:
            alpha = np.asarray(image.convert('RGBA'))[:, :, 3]
            if np.any(alpha != 255):
                raise ValueError('transparent pixels are not supported; composite onto an explicit background first')
        image = image.convert('RGB')
        if icc:
            try:
                image = ImageCms.profileToProfile(
                    image, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                    ImageCms.createProfile('sRGB'), outputMode='RGB',
                )
            except (ImageCms.PyCMSError, OSError, ValueError) as exc:
                raise ValueError('invalid or unsupported embedded ICC profile') from exc
        pixels = np.asarray(image, dtype=np.uint8)
    return pixels, {
        'image_path': str(path),
        'color_management': {
            'working_space': 'sRGB',
            'source': 'embedded_icc' if icc else 'assumed_srgb',
            'measurement_bit_depth': 8,
            'exif_orientation_applied': True,
        },
    }
