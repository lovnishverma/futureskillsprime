import logging
import urllib.request
import tempfile
import os
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor, as_completed
from PIL import Image, ImageOps
import cloudinary.uploader

def _normalize_image_url(url, target_size=None):
    if not url:
        return url
    if url.lower().endswith('.pdf'):
        url = url[:-4] + '.jpg'
    # Ask Cloudinary to resize/compress server-side so we never pull 5-10 MB phone photos into RAM
    if 'res.cloudinary.com/' in url and '/upload/' in url and target_size:
        w, h = target_size
        transform = f"w_{w},h_{h},c_limit,q_75,f_jpg"
        prefix, rest = url.split('/upload/', 1)
        if not rest.startswith(('w_', 'c_', 'q_', 'f_')):
            url = f"{prefix}/upload/{transform}/{rest}"
    return url

def _download_bytes(url, timeout=10, target_size=None):
    norm_url = _normalize_image_url(url, target_size=target_size)
    with urllib.request.urlopen(norm_url, timeout=timeout) as resp:
        return resp.read()

def prefetch_images(url_targets, max_workers=6, timeout=10):
    """Download unique image URLs concurrently into an in-memory dict {url: bytes}.
    Accepts either an iterable of urls or (url, target_size) tuples.
    """
    unique = {}
    for item in url_targets:
        if isinstance(item, tuple):
            url, target_size = item
        else:
            url, target_size = item, (400, 400)
        if url and url not in unique:
            unique[url] = target_size
    if not unique:
        return {}
    cache = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_download_bytes, u, timeout, sz): u
            for u, sz in unique.items()
        }
        for future in as_completed(future_map):
            url = future_map[future]
            try:
                cache[url] = future.result()
            except Exception as e:
                logging.error(f"Failed to prefetch image {url}: {e}")
    return cache

def fetch_image_as_jpeg(url, target_size=None, timeout=10, raw_bytes=None):
    if raw_bytes is None:
        raw_bytes = _download_bytes(url, timeout=timeout, target_size=target_size)

    img = Image.open(BytesIO(raw_bytes))
    if img.mode in ("RGBA", "P"):
        if img.mode == "RGBA":
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[3])
            img = bg
        else:
            img = img.convert("RGB")
        
    if target_size:
        img = ImageOps.exif_transpose(img)
        
        # Auto-crop signatures (target aspect ratio > 1)
        if target_size[0] > target_size[1]:
            try:
                from PIL import ImageFilter
                gray = img.convert('L')
                w, h = img.size
                bx, by = int(w*0.02), int(h*0.02)
                edges = gray.filter(ImageFilter.FIND_EDGES).crop((bx, by, w-bx, h-by))
                max_edge = edges.getextrema()[1]
                threshold = max(20, int(max_edge * 0.2))
                bw = edges.point(lambda x: 255 if x > threshold else 0, '1')
                bbox = bw.getbbox()
                if bbox:
                    l, t, r, b = bbox
                    l += bx; t += by; r += bx; b += by
                    pad_x = int((r-l)*0.05)
                    pad_y = int((b-t)*0.05)
                    img = img.crop((max(0, l-pad_x), max(0, t-pad_y), min(w, r+pad_x), min(h, b+pad_y)))
            except Exception as e:
                logging.error(f"Auto-crop failed: {e}")
                
        img = ImageOps.contain(img, target_size, Image.Resampling.LANCZOS if hasattr(Image, 'Resampling') else Image.ANTIALIAS)
        
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    img.save(path, format="JPEG")
    return path

def upload_to_cloudinary(file_obj, folder_name):
    """Upload file directly to Cloudinary and return secure URL."""
    if not file_obj or file_obj.filename == '':
        return None
    try:
        res = cloudinary.uploader.upload(file_obj, folder=folder_name, resource_type="image")
        return res.get("secure_url")
    except Exception as e:
        logging.error(f"Cloudinary upload failed: {e}")
        return None
