# PiInk repository notes

Raspberry Pi e-ink picture frame: a single-process Flask app (`src/webserver.py`) driving a Pimoroni Inky Impression display plus four GPIO buttons. No tests, lint, typecheck, or build config exist.

## Running / installing

- Production start: `sudo bash scripts/start.sh` (run from repo root or `scripts/`). It kills any `python` process on port 80 and launches `python src/webserver.py` — root is required because Flask binds port 80 and GPIO/e-ink need privileges.
- Full install: `sudo bash install.sh` -> `scripts/setup.sh`. Raspberry Pi OS only (writes `/boot/config.txt`, runs `raspi-config`, edits `/etc/rc.local`, apt-installs `inky`, `sysvbanner`, `fonts-freefont-ttf`, avahi/netatalk). Not usable on a dev machine.
- Runtime deps are pinned in `config/requirements.txt` (Python 3.9-era, includes `inky`, `RPi.GPIO`, `Pillow==8.1.2`, `flask`). Setup installs them with `pip`.
- Cannot run `src/webserver.py` off-device: `inky.auto`, `RPi.GPIO`, and SPI/I2C are initialized at import time. Use `python -m py_compile src/*.py` for local validation.

## Code layout and quirks

- `PATH` is the repo root (parent of `src/`). Uploaded images go to root-level `img/` (auto-created), settings live in root `config/settings.json` (gitignored, auto-created by `loadSettings` if missing), and the info screen saves `img/infoImage.png`.
- Flask is created with `Flask(__name__)` inside `src/`, so templates are resolved from `src/templates/main.html`. Root-level `static/code.js` is currently unreferenced; don't move templates/static without checking.
- `src/generateInfo.py` relies on system font `FreeSans.ttf` (provided by `fonts-freefont-ttf`) and deletes all files in `../img` before writing the info image.
- GPIO buttons are BCM pins 5/6/16/24 = A (info), B/C (rotate -90/+90), D (reboot). Buttons call `sudo reboot` / `sudo shutdown` directly.
- POST `/` with multipart field `file` returns plain text `200` for non-form uploads (used by `curl -X POST -F file=@image.png piink.local`); browser form submissions expect `submit` field values (`Reboot`, `Shutdown`, `rotateImage`, `clearGhost`, `Save Settings`, `Upload Image`).
- `main.html` loads Bootstrap/Font Awesome from CDNs, so the WebUI needs internet for full styling.
