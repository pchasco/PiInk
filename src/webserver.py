import json
import math
import os
import random
import tempfile
import threading
import time
import traceback
import urllib.request
import uuid
from datetime import datetime, timezone
from io import BytesIO
from urllib.parse import unquote, urlparse

from flask import Flask, flash, jsonify, render_template, request, send_from_directory
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageOps

try:
    from inky.auto import auto
    INKY_AVAILABLE = True
except Exception:
    auto = None
    INKY_AVAILABLE = False

try:
    import RPi.GPIO as GPIO
    GPIO_AVAILABLE = True
except Exception:
    GPIO = None
    GPIO_AVAILABLE = False


# Gpio button pins from top to bottom
# 5 == info
# 6 == rotate clockwise
# 16 == rotate counterclockwise
# 24 == reboot
BUTTONS = [5, 6, 16, 24]

ORIENTATION = 0
ADJUST_AR = False

try:
    RESAMPLE_LANCZOS = Image.Resampling.LANCZOS
    RESAMPLE_BICUBIC = Image.Resampling.BICUBIC
    TRANSPOSE_ROTATE_90 = Image.Transpose.ROTATE_90
    TRANSPOSE_ROTATE_180 = Image.Transpose.ROTATE_180
    TRANSPOSE_ROTATE_270 = Image.Transpose.ROTATE_270
except AttributeError:
    RESAMPLE_LANCZOS = Image.LANCZOS
    RESAMPLE_BICUBIC = Image.BICUBIC
    TRANSPOSE_ROTATE_90 = Image.ROTATE_90
    TRANSPOSE_ROTATE_180 = Image.ROTATE_180
    TRANSPOSE_ROTATE_270 = Image.ROTATE_270


class MockDisplay:
    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.resolution = (width, height)
        self.image = None

    def set_border(self, *args, **kwargs):
        pass

    def set_image(self, img):
        self.image = img

    def show(self):
        pass


PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_FOLDER = os.path.join(PATH, "img")
CONFIG_DIR = os.path.join(PATH, "config")
SETTINGS_FILE = os.path.join(CONFIG_DIR, "settings.json")
LIBRARY_FILE = os.path.join(CONFIG_DIR, "library.json")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
FORMAT_EXTENSIONS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
EXT_BY_FORMAT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
MAX_IMAGE_BYTES = 50 * 1024 * 1024
DEFAULT_REEL_INTERVAL = 60

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(CONFIG_DIR, exist_ok=True)

if INKY_AVAILABLE:
    try:
        inky_display = auto(ask_user=True, verbose=True)
    except Exception as exc:
        print(f"Unable to initialize Inky display, using mock display: {exc}")
        inky_display = MockDisplay(
            int(os.environ.get("PIINK_WIDTH", "800")),
            int(os.environ.get("PIINK_HEIGHT", "480")),
        )
else:
    inky_display = MockDisplay(
        int(os.environ.get("PIINK_WIDTH", "800")),
        int(os.environ.get("PIINK_HEIGHT", "480")),
    )

DISPLAY_IS_MOCK = isinstance(inky_display, MockDisplay)
RUNNING_ON_HARDWARE = (not DISPLAY_IS_MOCK) or GPIO_AVAILABLE

try:
    inky_display.set_border(inky_display.BLACK)
except Exception:
    pass

if GPIO_AVAILABLE:
    try:
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(BUTTONS, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    except Exception as exc:
        print(f"Unable to initialize GPIO buttons: {exc}")
        GPIO_AVAILABLE = False

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_IMAGE_BYTES + (1024 * 1024)
app.secret_key = os.environ.get("PIINK_SECRET_KEY") or str(random.randint(100000, 999999))

DATA_LOCK = threading.RLock()
SETTINGS_LOCK = threading.RLock()
SCHED_LOCK = threading.RLock()
DISPLAY_LOCK = threading.RLock()

LAST_ADVANCE = time.time()
SLIDESHOW_STOP = threading.Event()
SLIDESHOW_STARTED = False
SLIDESHOW_START_LOCK = threading.Lock()


class UserError(Exception):
    status_code = 400


class NotFoundError(UserError):
    status_code = 404


def _truthy(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "on", "yes", "checked", "aria-checked=\"true\""}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _write_json_atomic(path, data, *args, **kwargs):
    directory = os.path.dirname(path) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".piink-", suffix=".tmp", dir=directory)
    os.close(fd)
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, *args, **kwargs)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def normalize_orientation(value):
    text = str(value).strip().lower()
    if text in {"1", "vertical", "portrait", "v"} or "vert" in text or "port" in text:
        return "Vertical"
    return "Horizontal"


def _load_settings_unlocked():
    raw = {}
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as handle:
            loaded = json.load(handle)
            if isinstance(loaded, dict):
                raw = loaded
    except Exception:
        raw = {}
    orientation = normalize_orientation(raw.get("orientation", "Horizontal"))
    ar_raw = raw.get("adjust_aspect_ratio")
    if isinstance(ar_raw, str):
        adjust = ar_raw.strip().lower() in {
            "checked",
            "true",
            "on",
            "1",
            "yes",
            'aria-checked="true"',
        }
    else:
        adjust = bool(ar_raw)
    return raw, orientation, adjust


def get_settings():
    with SETTINGS_LOCK:
        _, orientation, adjust = _load_settings_unlocked()
        return {"orientation": orientation, "adjust_aspect_ratio": adjust}


def save_settings(orientation, adjust_aspect_ratio):
    with SETTINGS_LOCK:
        raw, _, _ = _load_settings_unlocked()
        raw["orientation"] = normalize_orientation(orientation)
        raw["adjust_aspect_ratio"] = "checked" if _truthy(adjust_aspect_ratio) else ""
        _write_json_atomic(SETTINGS_FILE, raw)
    return get_settings()


def ensure_settings():
    if not os.path.exists(SETTINGS_FILE):
        save_settings("Horizontal", False)


def loadSettings():
    settings = get_settings()
    if settings["orientation"] == "Horizontal":
        horizontal = "checked"
        vertical = ""
    else:
        horizontal = ""
        vertical = "checked"
    return ("checked" if settings["adjust_aspect_ratio"] else ""), horizontal, vertical


def saveSettings(orientationHorizontal, orientationVertical, adjustAR):
    orientation = "Horizontal" if orientationHorizontal == "checked" else "Vertical"
    save_settings(orientation, _truthy(adjustAR))


def _empty_library():
    return {"images": [], "reels": [], "active_reel": None, "current_image": None}


def _format_for_ext(ext):
    return FORMAT_EXTENSIONS.get(ext.lower())


def _allowed_file(filename):
    return "." in (filename or "") and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def allowed_file(filename):
    return _allowed_file(filename)


def _image_path(record):
    return os.path.join(UPLOAD_FOLDER, record["filename"])


def _image_size_or_none(path):
    try:
        with Image.open(path) as img:
            return img.size
    except Exception:
        return None


def _scan_existing_images():
    records = []
    try:
        names = sorted(os.listdir(UPLOAD_FOLDER))
    except OSError:
        return records
    for filename in names:
        if filename == "infoImage.png" or filename.startswith("."):
            continue
        path = os.path.join(UPLOAD_FOLDER, filename)
        if not os.path.isfile(path) or not _allowed_file(filename):
            continue
        size = _image_size_or_none(path)
        if not size:
            continue
        try:
            mtime = datetime.fromtimestamp(
                os.path.getmtime(path), timezone.utc
            ).isoformat(timespec="seconds")
        except OSError:
            mtime = _now_iso()
        image_id = uuid.uuid4().hex[:12]
        records.append(
            {
                "id": image_id,
                "filename": filename,
                "name": filename,
                "width": size[0],
                "height": size[1],
                "created": mtime,
                "updated": mtime,
            }
        )
    return records


def _load_library_unlocked():
    if not os.path.exists(LIBRARY_FILE):
        data = _empty_library()
        data["images"] = _scan_existing_images()
        _write_json_atomic(LIBRARY_FILE, data, indent=2)
        return data

    try:
        with open(LIBRARY_FILE, encoding="utf-8") as handle:
            loaded = json.load(handle)
            if not isinstance(loaded, dict):
                loaded = _empty_library()
    except Exception:
        loaded = _empty_library()

    data = _empty_library()
    data["images"] = loaded.get("images") if isinstance(loaded.get("images"), list) else []
    data["reels"] = loaded.get("reels") if isinstance(loaded.get("reels"), list) else []
    data["active_reel"] = loaded.get("active_reel")
    data["current_image"] = loaded.get("current_image")

    changed = False
    clean_images = []
    valid_ids = set()
    for record in data["images"]:
        if not isinstance(record, dict):
            changed = True
            continue
        filename = record.get("filename")
        image_id = record.get("id")
        if not filename or not image_id:
            changed = True
            continue
        path = os.path.join(UPLOAD_FOLDER, filename)
        if not os.path.isfile(path):
            changed = True
            continue
        if record.get("width") is None or record.get("height") is None:
            size = _image_size_or_none(path)
            if size:
                record["width"], record["height"] = size
                changed = True
        record.setdefault("name", filename)
        record.setdefault("created", _now_iso())
        record.setdefault("updated", record["created"])
        clean_images.append(record)
        valid_ids.add(image_id)
    data["images"] = clean_images

    clean_reels = []
    seen_reels = set()
    for reel in data["reels"]:
        if not isinstance(reel, dict):
            changed = True
            continue
        reel_id = reel.get("id")
        if not reel_id or reel_id in seen_reels:
            changed = True
            continue
        seen_reels.add(reel_id)
        image_ids = reel.get("images") if isinstance(reel.get("images"), list) else []
        filtered = []
        seen = set()
        for image_id in image_ids:
            if image_id in valid_ids and image_id not in seen:
                filtered.append(image_id)
                seen.add(image_id)
            else:
                changed = True
        reel["images"] = filtered
        reel.setdefault("name", "Reel")
        try:
            reel["interval"] = _parse_interval(reel.get("interval", DEFAULT_REEL_INTERVAL))
        except UserError:
            reel["interval"] = DEFAULT_REEL_INTERVAL
            changed = True
        clean_reels.append(reel)
    data["reels"] = clean_reels

    if data["active_reel"] not in seen_reels:
        if data["active_reel"] is not None:
            changed = True
        data["active_reel"] = None
    if data["current_image"] not in valid_ids:
        if data["current_image"] is not None:
            changed = True
        data["current_image"] = None

    if changed:
        _write_json_atomic(LIBRARY_FILE, data, indent=2)
    return data


def _write_library_unlocked(data):
    _write_json_atomic(LIBRARY_FILE, data, indent=2)


def _find_image(data, image_id):
    for record in data["images"]:
        if record["id"] == image_id:
            return record
    return None


def _find_reel(data, reel_id):
    for reel in data["reels"]:
        if reel["id"] == reel_id:
            return reel
    return None


def _serialize_image(record):
    return {
        "id": record["id"],
        "name": record.get("name") or record["filename"],
        "filename": record["filename"],
        "width": record.get("width"),
        "height": record.get("height"),
        "created": record.get("created"),
        "updated": record.get("updated"),
        "url": f"/library/{record['id']}",
    }


def _serialize_reel(reel):
    return {
        "id": reel["id"],
        "name": reel.get("name") or "Reel",
        "interval": reel.get("interval", DEFAULT_REEL_INTERVAL),
        "images": list(reel.get("images", [])),
        "created": reel.get("created"),
        "updated": reel.get("updated"),
    }


def _normalize_pil(img):
    try:
        if getattr(img, "is_animated", False):
            img.seek(0)
    except Exception:
        pass
    try:
        img = ImageOps.exif_transpose(img)
    except Exception:
        pass
    img.load()
    return img


def _flatten_image(img):
    if img.mode == "RGB":
        return img
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (0, 0, 0))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    return img.convert("RGB")


def _save_pil_atomic(img, path, fmt):
    directory = os.path.dirname(path) or UPLOAD_FOLDER
    fd, tmp_path = tempfile.mkstemp(prefix=".piink-", suffix=".tmp", dir=directory)
    os.close(fd)
    try:
        out = img
        if fmt == "JPEG":
            if out.mode in ("RGBA", "LA", "P"):
                if out.mode != "RGBA":
                    out = out.convert("RGBA")
                background = Image.new("RGB", out.size, (255, 255, 255))
                alpha = out.split()[-1] if "A" in out.getbands() else None
                background.paste(out.convert("RGB"), mask=alpha)
                out = background
            elif out.mode != "RGB":
                out = out.convert("RGB")
            out.save(tmp_path, format="JPEG", quality=95)
        elif fmt == "PNG":
            if out.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                out = out.convert("RGBA")
            out.save(tmp_path, format="PNG")
        elif fmt == "WEBP":
            if out.mode not in ("RGB", "RGBA"):
                out = out.convert("RGBA" if "A" in out.getbands() else "RGB")
            out.save(tmp_path, format="WEBP", quality=95)
        else:
            raise UserError("Unsupported image format")
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _clean_display_name(name, fallback):
    if name is None:
        return fallback
    text = str(name).replace("\x00", "").strip()
    if not text:
        return fallback
    return text[:120]


def _create_stored_image(image_id, pil, display_name, ext):
    fmt = _format_for_ext(ext)
    if not fmt:
        raise UserError("Unsupported image format")
    clean_name = _clean_display_name(display_name, f"image{ext}")
    safe = secure_filename(clean_name) or f"image{ext}"
    stem, _ = os.path.splitext(safe)
    if not stem:
        stem = "image"
    stem = stem[:60]
    stored = f"{image_id}_{stem}{ext.lower()}"
    path = os.path.join(UPLOAD_FOLDER, stored)
    try:
        _save_pil_atomic(pil, path, fmt)
    except UserError:
        raise
    except Exception as exc:
        raise UserError(f"Unable to save image: {exc}")
    return stored, pil.width, pil.height, path


def _read_storage_image(file_storage):
    filename = os.path.basename(file_storage.filename or "")
    if not filename or not _allowed_file(filename):
        raise UserError("Unsupported media type. Use PNG, JPG, JPEG or WEBP.")
    ext = os.path.splitext(filename)[1].lower()
    try:
        with Image.open(file_storage.stream) as img:
            normalized = _normalize_pil(img).copy()
    except Exception:
        raise UserError("Invalid or unreadable image file.")
    return normalized, ext, filename


def _read_url_image(url, name=None):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UserError("Invalid image URL.")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PiInk/1.0"})
        with urllib.request.urlopen(req, timeout=15) as response:
            raw = response.read(MAX_IMAGE_BYTES + 1)
    except Exception as exc:
        raise UserError(f"Unable to download image: {exc}")
    if len(raw) > MAX_IMAGE_BYTES:
        raise UserError("Image is too large.")
    try:
        with Image.open(BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt not in EXT_BY_FORMAT:
                raise UserError("Unsupported image format.")
            ext = EXT_BY_FORMAT[fmt]
            url_ext = os.path.splitext(parsed.path)[1].lower()
            if url_ext in FORMAT_EXTENSIONS:
                ext = url_ext
            normalized = _normalize_pil(img).copy()
    except UserError:
        raise
    except Exception:
        raise UserError("Invalid image at URL.")
    display_name = name if name else unquote(os.path.basename(parsed.path)) or f"image{ext}"
    return normalized, ext, display_name


def add_image_from_pil(pil, display_name, ext):
    image_id = uuid.uuid4().hex[:12]
    name = _clean_display_name(display_name, f"image{ext}")
    stored, width, height, path = _create_stored_image(image_id, pil, name, ext)
    now = _now_iso()
    record = {
        "id": image_id,
        "filename": stored,
        "name": name,
        "width": width,
        "height": height,
        "created": now,
        "updated": now,
    }
    try:
        with DATA_LOCK:
            data = _load_library_unlocked()
            data["images"].append(record)
            _write_library_unlocked(data)
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        raise
    return dict(record)


def add_image_from_storage(file_storage):
    pil, ext, name = _read_storage_image(file_storage)
    return add_image_from_pil(pil, name, ext)


def add_image_from_url(url, name=None):
    pil, ext, source_name = _read_url_image(url, name=name)
    return add_image_from_pil(pil, name or source_name, ext)


def update_image(image_id, name=None, file_storage=None, url=None):
    new_image = None
    if file_storage is not None and getattr(file_storage, "filename", ""):
        new_image = _read_storage_image(file_storage)
    elif url:
        new_image = _read_url_image(url, name=name)
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        if not record:
            raise NotFoundError("Image not found")
        old_filename = record["filename"]
        old_path = os.path.join(UPLOAD_FOLDER, old_filename)
        stored = None
        changed = False
        if new_image is not None:
            pil, ext, source_name = new_image
            display_name = name if name is not None else source_name
            display_name = _clean_display_name(display_name, record.get("name") or source_name)
            stored, width, height, _ = _create_stored_image(
                image_id, pil, display_name, ext
            )
            record["filename"] = stored
            record["name"] = display_name
            record["width"] = width
            record["height"] = height
            changed = True
        elif name is not None:
            record["name"] = _clean_display_name(name, record.get("name") or record["filename"])
            changed = True
        if not changed:
            return dict(record)
        record["updated"] = _now_iso()
        try:
            _write_library_unlocked(data)
        except Exception:
            if stored and stored != old_filename:
                try:
                    os.remove(os.path.join(UPLOAD_FOLDER, stored))
                except OSError:
                    pass
            raise
        if stored and stored != old_filename:
            try:
                os.remove(old_path)
            except OSError:
                pass
        return dict(record)


def _rotate_pil(img, degrees):
    normalized = float(degrees) % 360
    if normalized == 0:
        return img
    if normalized == 90:
        return img.transpose(TRANSPOSE_ROTATE_90)
    if normalized == 180:
        return img.transpose(TRANSPOSE_ROTATE_180)
    if normalized == 270:
        return img.transpose(TRANSPOSE_ROTATE_270)
    return img.rotate(degrees, expand=True, resample=RESAMPLE_BICUBIC)


def rotate_image(image_id, degrees):
    try:
        degrees = float(degrees)
    except (TypeError, ValueError):
        raise UserError("Invalid rotation angle")
    if not math.isfinite(degrees):
        raise UserError("Invalid rotation angle")
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        if not record:
            raise NotFoundError("Image not found")
        if degrees % 360 == 0:
            return dict(record)
        path = _image_path(record)
        ext = os.path.splitext(record["filename"])[1].lower()
        fmt = _format_for_ext(ext)
        if not fmt:
            raise UserError("Unsupported image format")
        try:
            with Image.open(path) as img:
                normalized = _normalize_pil(img)
                rotated = _rotate_pil(normalized, degrees)
                _save_pil_atomic(rotated, path, fmt)
                width, height = rotated.size
        except UserError:
            raise
        except Exception:
            raise UserError("Unable to rotate image")
        record["width"] = width
        record["height"] = height
        record["updated"] = _now_iso()
        _write_library_unlocked(data)
        return dict(record)


def crop_image(image_id, left, top, right, bottom):
    try:
        left = int(round(float(left)))
        top = int(round(float(top)))
        right = int(round(float(right)))
        bottom = int(round(float(bottom)))
    except (TypeError, ValueError):
        raise UserError("Crop coordinates must be numbers")
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        if not record:
            raise NotFoundError("Image not found")
        path = _image_path(record)
        ext = os.path.splitext(record["filename"])[1].lower()
        fmt = _format_for_ext(ext)
        if not fmt:
            raise UserError("Unsupported image format")
        try:
            with Image.open(path) as img:
                normalized = _normalize_pil(img)
                img_width, img_height = normalized.size
                left = max(0, min(img_width - 1, left))
                top = max(0, min(img_height - 1, top))
                right = max(left + 1, min(img_width, right))
                bottom = max(top + 1, min(img_height, bottom))
                if right - left < 1 or bottom - top < 1:
                    raise UserError("Crop area is too small")
                if (left, top, right, bottom) == (0, 0, img_width, img_height):
                    return dict(record)
                cropped = normalized.crop((left, top, right, bottom))
                _save_pil_atomic(cropped, path, fmt)
                width, height = cropped.size
        except UserError:
            raise
        except Exception:
            raise UserError("Unable to crop image")
        record["width"] = width
        record["height"] = height
        record["updated"] = _now_iso()
        _write_library_unlocked(data)
        return dict(record)


def delete_image(image_id):
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        if not record:
            raise NotFoundError("Image not found")
        filename = record["filename"]
        data["images"] = [img for img in data["images"] if img["id"] != image_id]
        for reel in data["reels"]:
            reel["images"] = [img_id for img_id in reel.get("images", []) if img_id != image_id]
        if data.get("current_image") == image_id:
            data["current_image"] = None
        _write_library_unlocked(data)
    try:
        os.remove(os.path.join(UPLOAD_FOLDER, filename))
    except OSError:
        pass
    return dict(record)


def _parse_interval(value):
    try:
        interval = float(value)
    except (TypeError, ValueError):
        raise UserError("Interval must be a number of seconds")
    if not math.isfinite(interval) or interval < 1:
        raise UserError("Interval must be at least 1 second")
    if interval > 30 * 24 * 60 * 60:
        raise UserError("Interval is too large")
    if float(interval).is_integer():
        return int(interval)
    return round(interval, 1)


def _validate_image_ids(data, values):
    if values is None:
        return []
    if isinstance(values, str):
        text = values.strip()
        if not text:
            values = []
        elif text.startswith("["):
            try:
                values = json.loads(text)
            except Exception:
                raise UserError("Invalid image list")
        else:
            values = [part.strip() for part in text.split(",") if part.strip()]
    if not isinstance(values, list):
        raise UserError("Image list must be an array")
    valid_ids = {record["id"] for record in data["images"]}
    result = []
    seen = set()
    for item in values:
        if isinstance(item, dict):
            item = item.get("id") or item.get("image_id")
        item = str(item)
        if item not in valid_ids:
            raise UserError(f"Image not found: {item}")
        if item not in seen:
            result.append(item)
            seen.add(item)
    return result


def create_reel(name=None, interval=DEFAULT_REEL_INTERVAL, images=None):
    parsed_interval = _parse_interval(interval if interval not in (None, "") else DEFAULT_REEL_INTERVAL)
    with DATA_LOCK:
        data = _load_library_unlocked()
        fallback_name = f"Reel {len(data['reels']) + 1}"
        clean_name = _clean_display_name(name, fallback_name)
        image_ids = _validate_image_ids(data, images)
        now = _now_iso()
        reel = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "interval": parsed_interval,
            "images": image_ids,
            "created": now,
            "updated": now,
        }
        data["reels"].append(reel)
        _write_library_unlocked(data)
        return dict(reel)


def update_reel(reel_id, payload):
    with DATA_LOCK:
        data = _load_library_unlocked()
        reel = _find_reel(data, reel_id)
        if not reel:
            raise NotFoundError("Reel not found")
        if "name" in payload and payload.get("name") is not None:
            reel["name"] = _clean_display_name(payload.get("name"), reel.get("name") or "Reel")
        if "interval" in payload and payload.get("interval") not in (None, ""):
            reel["interval"] = _parse_interval(payload.get("interval"))
        if "images" in payload:
            reel["images"] = _validate_image_ids(data, payload.get("images") or [])
        elif "image_ids" in payload:
            reel["images"] = _validate_image_ids(data, payload.get("image_ids") or [])
        reel["updated"] = _now_iso()
        _write_library_unlocked(data)
        return dict(reel)


def delete_reel(reel_id):
    global LAST_ADVANCE
    with DATA_LOCK:
        data = _load_library_unlocked()
        reel = _find_reel(data, reel_id)
        if not reel:
            raise NotFoundError("Reel not found")
        data["reels"] = [item for item in data["reels"] if item["id"] != reel_id]
        if data.get("active_reel") == reel_id:
            data["active_reel"] = None
            with SCHED_LOCK:
                LAST_ADVANCE = time.time()
        _write_library_unlocked(data)
        return dict(reel)


def add_image_to_reel(reel_id, image_id):
    with DATA_LOCK:
        data = _load_library_unlocked()
        reel = _find_reel(data, reel_id)
        if not reel:
            raise NotFoundError("Reel not found")
        if not _find_image(data, image_id):
            raise NotFoundError("Image not found")
        if image_id not in reel["images"]:
            reel["images"].append(image_id)
        reel["updated"] = _now_iso()
        _write_library_unlocked(data)
        return dict(reel)


def remove_image_from_reel(reel_id, image_id):
    with DATA_LOCK:
        data = _load_library_unlocked()
        reel = _find_reel(data, reel_id)
        if not reel:
            raise NotFoundError("Reel not found")
        reel["images"] = [img_id for img_id in reel.get("images", []) if img_id != image_id]
        reel["updated"] = _now_iso()
        _write_library_unlocked(data)
        return dict(reel)


def activate_reel(reel_id):
    global LAST_ADVANCE
    with DATA_LOCK:
        data = _load_library_unlocked()
        reel = _find_reel(data, reel_id)
        if not reel:
            raise NotFoundError("Reel not found")
        data["active_reel"] = reel_id
        _write_library_unlocked(data)
        reel_copy = dict(reel)
    with SCHED_LOCK:
        LAST_ADVANCE = 0
    return reel_copy


def deactivate_reel():
    global LAST_ADVANCE
    with DATA_LOCK:
        data = _load_library_unlocked()
        data["active_reel"] = None
        _write_library_unlocked(data)
    with SCHED_LOCK:
        LAST_ADVANCE = time.time()
    return {"active_reel": None}


def _reel_image_ids(data, reel):
    return [
        image_id
        for image_id in reel.get("images", [])
        if _find_image(data, image_id) is not None
    ]


def _get_display_size():
    try:
        width = int(inky_display.width)
        height = int(inky_display.height)
        if width > 0 and height > 0:
            return width, height
    except Exception:
        pass
    resolution = getattr(inky_display, "resolution", (800, 480))
    return int(resolution[0]), int(resolution[1])


def changeOrientation(img, orientation):
    if isinstance(orientation, bool):
        vertical = orientation
    elif isinstance(orientation, (int, float)):
        vertical = int(orientation) == 1
    elif orientation is None:
        vertical = get_settings()["orientation"] == "Vertical"
    else:
        vertical = normalize_orientation(orientation) == "Vertical"
    if vertical:
        return _rotate_pil(img, 90)
    return img


def adjustAspectRatio(img, adjustARBool):
    width, height = _get_display_size()
    do_adjust = _truthy(adjustARBool) if isinstance(adjustARBool, str) else bool(adjustARBool)
    img = _flatten_image(img)
    if do_adjust:
        ratio = min(width / img.width, height / img.height)
        resized_width = max(1, int(round(img.width * ratio)))
        resized_height = max(1, int(round(img.height * ratio)))
        resized = img.resize((resized_width, resized_height), RESAMPLE_LANCZOS)
        background = Image.new("RGB", (width, height), (0, 0, 0))
        offset = (
            int(round((width - resized_width) / 2)),
            int(round((height - resized_height) / 2)),
        )
        background.paste(resized, offset)
        return background
    return img.resize((width, height), RESAMPLE_LANCZOS)


def prepare_display_image(img, orientation, adjustAR):
    normalized = _normalize_pil(img)
    oriented = changeOrientation(normalized, orientation)
    return adjustAspectRatio(oriented, adjustAR)


def updateEink(filename, orientation=None, adjustAR=None):
    if orientation is None or orientation == "":
        orientation = 1 if get_settings()["orientation"] == "Vertical" else 0
    if adjustAR is None:
        adjustAR = get_settings()["adjust_aspect_ratio"]
    if os.path.isabs(filename):
        path = filename
    else:
        path = os.path.join(UPLOAD_FOLDER, filename)
    with DISPLAY_LOCK:
        try:
            with Image.open(path) as img:
                rendered = prepare_display_image(img, orientation, adjustAR)
        except Exception as exc:
            raise UserError(f"Unable to display image: {exc}")
        inky_display.set_image(rendered)
        inky_display.show()
    return True


def display_library_image(image_id):
    global LAST_ADVANCE
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        if not record:
            raise NotFoundError("Image not found")
        path = _image_path(record)
    settings = get_settings()
    orientation = 1 if settings["orientation"] == "Vertical" else 0
    adjust_ar = settings["adjust_aspect_ratio"]
    with DISPLAY_LOCK:
        try:
            with Image.open(path) as img:
                rendered = prepare_display_image(img, orientation, adjust_ar)
        except FileNotFoundError:
            raise NotFoundError("Image file not found")
        except Exception as exc:
            raise UserError(f"Unable to display image: {exc}")
        inky_display.set_image(rendered)
        inky_display.show()
    with SCHED_LOCK:
        LAST_ADVANCE = time.time()
    with DATA_LOCK:
        data = _load_library_unlocked()
        if _find_image(data, image_id):
            data["current_image"] = image_id
            _write_library_unlocked(data)
    return True


def clearScreen():
    with DISPLAY_LOCK:
        width, height = _get_display_size()
        blank = Image.new("RGB", size=(width, height), color=(255, 255, 255))
        inky_display.set_image(blank)
        inky_display.show()
        with DATA_LOCK:
            data = _load_library_unlocked()
            current = data.get("current_image")
            if not current and data["images"]:
                current = data["images"][0]["id"]
        if current:
            try:
                display_library_image(current)
            except Exception:
                traceback.print_exc()
    return True


def show_info_screen():
    import generateInfo

    width, height = _get_display_size()
    generateInfo.infoGen(width, height)
    updateEink("infoImage.png", 0, "")
    return True


def rotate_current_image(degrees):
    with DATA_LOCK:
        data = _load_library_unlocked()
        current = data.get("current_image")
        if not current or not _find_image(data, current):
            if data["images"]:
                current = data["images"][0]["id"]
            else:
                raise UserError("No images in the library")
    rotate_image(current, degrees)
    display_library_image(current)
    return current


def rotateImage(deg):
    return rotate_current_image(deg)


def _delete_info_image_only():
    info_path = os.path.join(UPLOAD_FOLDER, "infoImage.png")
    try:
        if os.path.exists(info_path):
            os.remove(info_path)
    except OSError:
        pass


def deleteImage():
    _delete_info_image_only()


def advance_slideshow(reel_id=None):
    with DATA_LOCK:
        data = _load_library_unlocked()
        if reel_id is None:
            reel_id = data.get("active_reel")
        if not reel_id:
            return None
        reel = _find_reel(data, reel_id)
        if not reel:
            return None
        image_ids = _reel_image_ids(data, reel)
        if not image_ids:
            return None
        current = data.get("current_image")
        if current in image_ids:
            next_id = image_ids[(image_ids.index(current) + 1) % len(image_ids)]
        else:
            next_id = image_ids[0]
    display_library_image(next_id)
    return next_id


def show_next_library_image():
    with DATA_LOCK:
        data = _load_library_unlocked()
        next_id = None
        active = data.get("active_reel")
        if active:
            reel = _find_reel(data, active)
            if reel:
                image_ids = _reel_image_ids(data, reel)
                if image_ids:
                    current = data.get("current_image")
                    if current in image_ids:
                        next_id = image_ids[(image_ids.index(current) + 1) % len(image_ids)]
                    else:
                        next_id = image_ids[0]
        if next_id is None:
            image_ids = [record["id"] for record in data["images"]]
            if image_ids:
                current = data.get("current_image")
                if current in image_ids:
                    next_id = image_ids[(image_ids.index(current) + 1) % len(image_ids)]
                else:
                    next_id = image_ids[0]
    if next_id is None:
        return None
    display_library_image(next_id)
    return next_id


def _slideshow_worker():
    global LAST_ADVANCE
    while not SLIDESHOW_STOP.is_set():
        try:
            with DATA_LOCK:
                data = _load_library_unlocked()
                active = data.get("active_reel")
                reel = _find_reel(data, active) if active else None
                interval = float(reel.get("interval", DEFAULT_REEL_INTERVAL)) if reel else None
                has_images = bool(reel and _reel_image_ids(data, reel))
            with SCHED_LOCK:
                due = (
                    reel is not None
                    and has_images
                    and interval is not None
                    and time.time() - LAST_ADVANCE >= interval
                )
            if due:
                try:
                    if advance_slideshow(active) is None:
                        with SCHED_LOCK:
                            LAST_ADVANCE = time.time()
                except Exception:
                    traceback.print_exc()
                    with SCHED_LOCK:
                        LAST_ADVANCE = time.time()
        except Exception:
            traceback.print_exc()
        SLIDESHOW_STOP.wait(1.0)


def start_slideshow_thread():
    global SLIDESHOW_STARTED
    with SLIDESHOW_START_LOCK:
        if SLIDESHOW_STARTED:
            return
        SLIDESHOW_STARTED = True
        thread = threading.Thread(target=_slideshow_worker, name="piink-slideshow", daemon=True)
        thread.start()


def _power_action(action):
    if action not in ("reboot", "shutdown"):
        raise UserError("Invalid power action")
    command = "sudo reboot" if action == "reboot" else "sudo shutdown"
    executed = RUNNING_ON_HARDWARE or os.environ.get("PIINK_FORCE_POWER") == "1"
    if executed:
        os.system(command)
    return {"action": action, "executed": executed}


def _build_state():
    with DATA_LOCK:
        data = _load_library_unlocked()
        images = [_serialize_image(record) for record in data["images"]]
        reels = [_serialize_reel(reel) for reel in data["reels"]]
        active = data.get("active_reel")
        current = data.get("current_image")
    settings = get_settings()
    width, height = _get_display_size()
    with SCHED_LOCK:
        last_advance = LAST_ADVANCE
    slideshow = {
        "active": active is not None,
        "reel_id": active,
        "last_advance": last_advance,
        "next_in": None,
        "interval": None,
    }
    if active:
        active_reel = next((reel for reel in reels if reel["id"] == active), None)
        if active_reel:
            interval = float(active_reel["interval"])
            slideshow["interval"] = active_reel["interval"]
            slideshow["next_in"] = max(0, round((last_advance + interval) - time.time()))
    return {
        "images": images,
        "reels": reels,
        "active_reel": active,
        "current_image": current,
        "settings": settings,
        "display": {
            "width": width,
            "height": height,
            "mock": DISPLAY_IS_MOCK,
        },
        "slideshow": slideshow,
    }


def _render_main():
    ar_switch, horizontal, vertical = loadSettings()
    return render_template(
        "main.html",
        horizontalOrientationRadioCheck=horizontal,
        verticalOrientationRadioCheck=vertical,
        arSwitchCheck=ar_switch,
        initial_state=_build_state(),
    )


def _json_or_form():
    payload = request.get_json(silent=True)
    if isinstance(payload, dict):
        return payload
    return request.form.to_dict()


def handleButton(pin):
    try:
        if pin == 5:
            print("--A-- Pressed: Show PiInk info")
            show_info_screen()
        elif pin == 6:
            print("--B-- Pressed: Rotate image clockwise")
            rotate_current_image(-90)
        elif pin == 16:
            print("--C-- Pressed: Rotate image counter clockwise")
            rotate_current_image(90)
        elif pin == 24:
            print("--D-- Pressed: Reboot the Pi")
            _power_action("reboot")
    except Exception:
        traceback.print_exc()


@app.errorhandler(UserError)
def handle_user_error(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": str(error)}), error.status_code
    if request.path.startswith("/library/") or request.path.startswith("/uploads/"):
        return str(error), error.status_code
    flash(str(error))
    return _render_main(), error.status_code


@app.route("/", methods=["GET", "POST"])
def upload_file():
    if request.method == "POST":
        submit = request.form.get("submit", "")
        if "file" in request.files or submit == "Upload Image":
            file = request.files.get("file")
            image_link = (request.form.get("text") or request.form.get("url") or "").strip()
            is_api_like = len(request.form) == 0
            if file and file.filename:
                if not _allowed_file(file.filename):
                    message = "Error: Unsupported Media or Invalid Link!"
                    if is_api_like:
                        return message, 400
                    flash(message)
                    return _render_main()
                try:
                    record = add_image_from_storage(file)
                    display_library_image(record["id"])
                    if is_api_like:
                        return "File uploaded successfully", 200
                    flash(f"Added {record['name']} to the library and displayed it.")
                except UserError as exc:
                    if is_api_like:
                        return str(exc), 400
                    flash(f"Error: {exc}")
                    return _render_main()
            elif image_link:
                try:
                    record = add_image_from_url(image_link)
                    display_library_image(record["id"])
                    if is_api_like:
                        return "File uploaded successfully", 200
                    flash(f"Added {record['name']} to the library and displayed it.")
                except UserError as exc:
                    if is_api_like:
                        return str(exc), 400
                    flash(f"Error: {exc}")
                    return _render_main()
            else:
                message = "Error: Unsupported Media or Invalid Link!"
                if is_api_like:
                    return message, 400
                flash(message)
                return _render_main()
            return _render_main()

        if submit == "Reboot":
            print("reboot")
            _power_action("reboot")
            flash("Reboot requested.")
            return _render_main()

        if submit == "Shutdown":
            print("shutdown")
            _power_action("shutdown")
            flash("Shutdown requested.")
            return _render_main()

        if submit == "rotateImage":
            print("rotating image")
            try:
                rotate_current_image(-90)
                flash("Rotated the current image clockwise.")
            except UserError as exc:
                flash(str(exc))
            return _render_main()

        if submit == "clearGhost":
            print("ghosting clear call!")
            clearScreen()
            flash("Ghosting cleared.")
            return _render_main()

        if submit == "Save Settings":
            if request.form.get("frame_orientation") == "Horizontal Orientation":
                orientation = "Horizontal"
            else:
                orientation = "Vertical"
            adjust = _truthy(request.form.get("adjust_ar"))
            save_settings(orientation, adjust)
            flash("Settings saved.")
            return _render_main()

    return _render_main()


@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


@app.route("/library/<image_id>")
def library_image(image_id):
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        filename = record["filename"] if record else None
    if not filename:
        raise NotFoundError("Image not found")
    response = send_from_directory(UPLOAD_FOLDER, filename, conditional=True)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.route("/api/state", methods=["GET"])
def api_state():
    return jsonify(_build_state())


@app.route("/api/images", methods=["POST"])
def api_add_images():
    created = []
    files = request.files.getlist("file") + request.files.getlist("files")
    if files and any(item and item.filename for item in files):
        for file_storage in files:
            if not file_storage or not file_storage.filename:
                continue
            if not _allowed_file(file_storage.filename):
                raise UserError(
                    f"Unsupported media type for {file_storage.filename}. Use PNG, JPG, JPEG or WEBP."
                )
            created.append(add_image_from_storage(file_storage))
    else:
        payload = _json_or_form()
        url = payload.get("url") or payload.get("text") or payload.get("image_link")
        name = payload.get("name")
        if not url:
            raise UserError("No image file or URL provided.")
        created.append(add_image_from_url(str(url).strip(), name=name))
    if not created:
        raise UserError("No image file or URL provided.")
    if _truthy(request.values.get("display") or _json_or_form().get("display")):
        display_library_image(created[0]["id"])
    return (
        jsonify(
            {
                "images": [_serialize_image(item) for item in created],
                "image": _serialize_image(created[0]),
            }
        ),
        201,
    )


@app.route("/api/images/<image_id>", methods=["PATCH", "PUT", "POST"])
def api_update_image(image_id):
    payload = _json_or_form()
    name = payload.get("name") if "name" in payload else None
    file_storage = request.files.get("file")
    url = payload.get("url")
    record = update_image(image_id, name=name, file_storage=file_storage, url=url)
    if _truthy(payload.get("display")):
        display_library_image(image_id)
    return jsonify({"image": _serialize_image(record)})


@app.route("/api/images/<image_id>", methods=["DELETE"])
def api_delete_image(image_id):
    record = delete_image(image_id)
    return jsonify({"ok": True, "deleted": _serialize_image(record)})


@app.route("/api/images/<image_id>/rotate", methods=["POST"])
def api_rotate_image(image_id):
    payload = _json_or_form()
    degrees = payload.get("degrees")
    if degrees is None:
        direction = str(payload.get("direction", "")).strip().lower()
        if direction in {"left", "ccw", "counterclockwise", "counter-clockwise"}:
            degrees = 90
        elif direction in {"right", "cw", "clockwise"}:
            degrees = -90
        else:
            degrees = 90
    record = rotate_image(image_id, degrees)
    if _truthy(payload.get("display")):
        display_library_image(image_id)
    return jsonify({"image": _serialize_image(record)})


@app.route("/api/images/<image_id>/crop", methods=["POST"])
def api_crop_image(image_id):
    payload = _json_or_form()
    for field in ("left", "top", "right", "bottom"):
        if field not in payload:
            raise UserError(f"Missing crop field: {field}")
    record = crop_image(
        image_id,
        payload.get("left"),
        payload.get("top"),
        payload.get("right"),
        payload.get("bottom"),
    )
    if _truthy(payload.get("display")):
        display_library_image(image_id)
    return jsonify({"image": _serialize_image(record)})


@app.route("/api/images/<image_id>/display", methods=["POST"])
def api_display_image(image_id):
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        if not record:
            raise NotFoundError("Image not found")
        serialized = _serialize_image(dict(record))
    display_library_image(image_id)
    return jsonify({"ok": True, "image": serialized})


@app.route("/api/reels", methods=["POST"])
def api_create_reel():
    payload = _json_or_form()
    images = payload.get("images") if "images" in payload else payload.get("image_ids")
    reel = create_reel(
        name=payload.get("name"),
        interval=payload.get("interval", DEFAULT_REEL_INTERVAL),
        images=images,
    )
    return jsonify({"reel": _serialize_reel(reel)}), 201


@app.route("/api/reels/<reel_id>", methods=["PATCH", "PUT", "POST"])
def api_update_reel(reel_id):
    payload = _json_or_form()
    reel = update_reel(reel_id, payload)
    return jsonify({"reel": _serialize_reel(reel)})


@app.route("/api/reels/<reel_id>", methods=["DELETE"])
def api_delete_reel(reel_id):
    reel = delete_reel(reel_id)
    return jsonify({"ok": True, "deleted": _serialize_reel(reel)})


@app.route("/api/reels/<reel_id>/images", methods=["POST"])
def api_reel_add_image(reel_id):
    payload = _json_or_form()
    image_id = payload.get("image_id") or payload.get("id")
    if not image_id:
        raise UserError("Missing image id")
    reel = add_image_to_reel(reel_id, str(image_id))
    return jsonify({"reel": _serialize_reel(reel)})


@app.route("/api/reels/<reel_id>/images/<image_id>", methods=["DELETE"])
def api_reel_remove_image(reel_id, image_id):
    reel = remove_image_from_reel(reel_id, image_id)
    return jsonify({"reel": _serialize_reel(reel)})


@app.route("/api/reels/<reel_id>/activate", methods=["POST"])
def api_activate_reel(reel_id):
    reel = activate_reel(reel_id)
    return jsonify({"ok": True, "reel": _serialize_reel(reel)})


@app.route("/api/reels/<reel_id>/deactivate", methods=["POST"])
def api_deactivate_reel(reel_id):
    with DATA_LOCK:
        data = _load_library_unlocked()
        if not _find_reel(data, reel_id):
            raise NotFoundError("Reel not found")
    deactivate_reel()
    return jsonify({"ok": True})


@app.route("/api/slideshow/stop", methods=["POST"])
def api_stop_slideshow():
    deactivate_reel()
    return jsonify({"ok": True})


@app.route("/api/slideshow/next", methods=["POST"])
def api_slideshow_next():
    active = _build_state()["active_reel"]
    image_id = advance_slideshow(active) if active else show_next_library_image()
    if not image_id:
        raise UserError("No images available")
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        serialized = _serialize_image(dict(record)) if record else None
    return jsonify({"ok": True, "image": serialized})


@app.route("/api/settings", methods=["GET", "PUT", "PATCH", "POST"])
def api_settings():
    if request.method == "GET":
        return jsonify(get_settings())
    payload = _json_or_form()
    current = get_settings()
    orientation = (
        normalize_orientation(payload["orientation"])
        if "orientation" in payload
        else current["orientation"]
    )
    if "adjust_aspect_ratio" in payload:
        adjust = _truthy(payload["adjust_aspect_ratio"])
    elif "adjust_ar" in payload:
        adjust = _truthy(payload["adjust_ar"])
    else:
        adjust = current["adjust_aspect_ratio"]
    return jsonify(save_settings(orientation, adjust))


@app.route("/api/display/clear-ghost", methods=["POST"])
def api_clear_ghost():
    clearScreen()
    return jsonify({"ok": True})


@app.route("/api/display/info", methods=["POST"])
def api_display_info():
    show_info_screen()
    return jsonify({"ok": True})


@app.route("/api/display/next", methods=["POST"])
def api_display_next():
    image_id = show_next_library_image()
    if not image_id:
        raise UserError("No images available")
    with DATA_LOCK:
        data = _load_library_unlocked()
        record = _find_image(data, image_id)
        serialized = _serialize_image(dict(record)) if record else None
    return jsonify({"ok": True, "image": serialized})


@app.route("/api/power", methods=["POST"])
def api_power():
    payload = _json_or_form()
    result = _power_action(str(payload.get("action", "")).strip().lower())
    return jsonify({"ok": True, **result})


@app.route("/api/reboot", methods=["POST"])
def api_reboot():
    result = _power_action("reboot")
    return jsonify({"ok": True, **result})


@app.route("/api/shutdown", methods=["POST"])
def api_shutdown():
    result = _power_action("shutdown")
    return jsonify({"ok": True, **result})


ensure_settings()
with DATA_LOCK:
    _load_library_unlocked()

if GPIO_AVAILABLE:
    try:
        for pin in BUTTONS:
            GPIO.add_event_detect(pin, GPIO.FALLING, handleButton, bouncetime=250)
    except Exception as exc:
        print(f"Unable to register GPIO button handlers: {exc}")

if os.environ.get("PIINK_DISABLE_SCHEDULER") != "1":
    start_slideshow_thread()


if __name__ == "__main__":
    start_slideshow_thread()
    host = os.environ.get("PIINK_HOST", "0.0.0.0")
    port = int(os.environ.get("PIINK_PORT", "80"))
    app.run(host=host, port=port)
