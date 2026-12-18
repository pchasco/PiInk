<h1 align="center">PiInk - A Raspberry Pi Powered E-Ink Picture Frame</h1>

![all 3 piinks](https://github.com/tlstommy/PiInk/assets/36305669/9531da45-1ef7-40e7-9d1f-2fef53ca01f3)


### An open-source, low-power, digital picture frame that gives images a natural, paper-like, aesthetic.

**Features:**
- **Mobile-Friendly Web UI**: A responsive, touch-friendly interface to manage PiInk over the network.
- **Image Library**: Upload images by file or URL, then rename, replace, rotate and crop them for the display.
- **Slideshow Reels**: Build multiple playlists from your library, reorder images and set an adjustable interval for each reel.
- **Display Controls**: Set orientation and aspect-ratio handling, advance images, clear ghosting, show an info screen, and reboot or shut down from the WebUI.
- **Self-Contained UI**: Responsive CSS and JavaScript are served locally, so the WebUI works on your local network without CDN access.
- **Test Without Hardware**: Falls back to a mock display when E-Ink hardware or GPIO is unavailable.
- **Low Power**: The E-Ink display only needs power to change images, allowing pictures to persist on the frame.
- **Natural Aesthetic**: No backlight and the unique E-Ink technology make images look as if they are printed onto paper.
- **Open Source**: PiInk is under the MIT License, so modify it as you see fit!

# Table of Contents
* [Overview](#piink---a-raspberry-pi-powered-e-ink-picture-frame)
* [Installation](#installation)
* [WebUI & PiInk Buttons](#webui--piink-buttons)
   * [Managing Your Image Library](#managing-your-image-library)
   * [Slideshow Reels](#slideshow-reels)
   * [Settings & Display Controls](#settings--display-controls)
   * [Command Line Uploads](#command-line-uploads)
   * [PiInk Buttons](#piink-buttons)
* [Running Without E-Ink Hardware](#running-without-e-ink-hardware)
* [Parts List](#parts-list)
   * [E-Ink Display](#e-ink-display)
   * [3D Printed Stand](#3d-printed-stand)
* [Frame Assembly](#piink-frame-assembly)
* [Demo](#demo)
* [Issues & Suggestions](#issues--suggestions)


# Installation

To install, clone the repository, run the install script, and follow the on-screen instructions:

```bash
git clone https://github.com/tlstommy/PiInk.git
cd PiInk
sudo bash install.sh

```

Upon reboot, the PiInk program will start and be accessible on the web at the Raspberry Pi's IP address or at `piink.local` 


# WebUI & PiInk Buttons

**The PiInk can be controlled via the WebUI which can be found at the Raspberry Pi's IP address or at `piink.local`**

| Image Library | Slideshow Reels |
| :---: | :---: |
| ![PiInk image library](library_screenshot.png) | ![PiInk slideshow reels](slideshow_screenshot.png) |



### Managing your image library
Use the **Library** tab to add and edit images stored on the PiInk. Images are kept in the `img/` folder and library/reel state is saved in `config/library.json`, so your library survives restarts.

- **Add images**: tap the upload area to choose files or drag-and-drop PNG, JPG, JPEG or WEBP files (multiple files supported), or add an image directly from a URL.
- **Display**: send any library image to the E-Ink frame; the active image is marked **On display**.
- **Rotate and crop**: rotate images 90° left or right, or use the interactive cropper. Crop presets include **Full image**, **Fit current orientation**, **Landscape**, and **Portrait** so you can match the display aspect ratio.
- **Update**: rename an image or replace its file while keeping its library ID and membership in existing reels.
- **Remove**: delete an image from the library and all reels. The E-Ink frame keeps showing its last displayed image until another image is sent.

### Slideshow reels
Use the **Slideshow** tab to turn your library into slideshows. You can create multiple reels, each with its own name, image list and interval.

- Set an interval in seconds or use the quick presets (`30s`, `1m`, `5m`, `15m`, `1h`).
- Add images from the library, remove them, and reorder them with the up/down controls.
- Tap **Start slideshow** to activate a reel. PiInk advances through its images automatically at the configured interval and remembers the active reel and current image across restarts.
- Tap **Stop slideshow** to stop advancing, or **Next image** to advance immediately.
- E-Ink refreshes take several seconds, so choose an interval longer than a single refresh (typically 15–30 seconds or more).

**If you ever are unable to access the WebUI, press the `A` button on the back of the PiInk and an info screen will pop up.**

### Settings & Display Controls
In the **Settings** tab you can configure how images are prepared for the display:

- **Orientation**: choose **Landscape** or **Portrait**; portrait rotates the image 90° before fitting it to the display.
- **Preserve aspect ratio**: fit the whole image with a black border instead of stretching it to the display resolution.
- **Display controls**: **Show next image**, **Clear ghosting** (scrubs the display and restores the current image), and **Show info screen**.
- **Power**: open the power button in the top right to reboot or shut down the Raspberry Pi.

Settings are stored in `config/settings.json`, and library/reel data is stored in `config/library.json`.

### Command Line Uploads
Images can be uploaded from the command line with cURL. The image is added to the library and sent to the display immediately:

```bash
curl -X POST -F file=@image.png piink.local
```

The WebUI uses local JSON endpoints under `/api/` for library, reels, settings, display controls and power actions. For example, `POST /api/images` accepts a multipart `file` upload or JSON `{"url": "https://example.com/photo.jpg"}`.

### PiInk Buttons
Located on the backside of the PiInk's display are four buttons: A, B, C, and D. Each of these buttons is designed to execute a specific operation on the PiInk. Refer to the table below for the function associated with each button:
| Button | Function |
| :---: |:---|
| `A` | Display the PiInk info screen |
| `B` | Rotate the current library image clockwise and display it |
| `C` | Rotate the current library image counterclockwise and display it |
| `D` | Reboot the PiInk |


# Running Without E-Ink Hardware

PiInk automatically falls back to a mock 800×480 display when the `inky` library or `RPi.GPIO` is unavailable. This lets you run and test the full WebUI, image library, cropping/rotation, reels, slideshow scheduler and info screen on a normal computer. Display actions update the mock display instead of E-Ink hardware, and reboot/shutdown actions are simulated unless `PIINK_FORCE_POWER=1`.

After installing the Python dependencies from `config/requirements.txt`, start the server locally on a non-privileged port:

```bash
PIINK_HOST=127.0.0.1 PIINK_PORT=8000 python3 src/webserver.py
```

Useful environment variables:
- `PIINK_HOST` / `PIINK_PORT`: server bind address and port (defaults: `0.0.0.0` and `80`, which requires root)
- `PIINK_WIDTH` / `PIINK_HEIGHT`: mock display resolution (defaults: `800` × `480`)
- `PIINK_DISABLE_SCHEDULER=1`: disables the background slideshow thread
- `PIINK_FORCE_POWER=1`: allows simulated power actions to execute the real reboot/shutdown command


# Parts List

PiInk's 3D printed mount is tailored to fit the Raspberry Pi Zero family, but it's versatile enough to be used with any Raspberry Pi model. Here's what you'll need to build your own PiInk:

- **Raspberry Pi**: Purchase a Pi Zero or other Raspberry Pi model from websites like [Adafruit](https://www.adafruit.com/category/105) or [Pimoroni](https://shop.pimoroni.com/collections/raspberry-pi).
- **E-Ink Display**: Specific details are in the next section.
- **3D-Printed Stand**: Required for mounting the E-Ink Display.

### E-Ink Display


**PiInk uses a Pimoroni Inky Impression E-Ink Display, available in 3 sizes: 4", 5.7", & 7.3" You can purchase one at the links below.**
###### Note: The larger the display, the longer it takes to refresh an image.
- **[4 Inch Display](https://shop.pimoroni.com/products/inky-impression-4)**
- **[5.7 Inch Display](https://shop.pimoroni.com/products/inky-impression-5-7)**
- **[7.3 Inch Display](https://shop.pimoroni.com/products/inky-impression-7-3)**

The included mounting hardware is used to secure the Inky Impression to the 3D-printed stand.

### 3D Printed Stand

Find 3D printable stand files in the [STL folder](https://github.com/tlstommy/PiInk/tree/main/STL) or on [Printables.com](https://www.printables.com/model/552238-piink-a-raspberry-pi-powered-e-ink-picture-frame). Select the appropriate stand for your E-Ink display size from the table below:

| E-Ink Display                  | STL file                                                                                           |
| ------------------------------ |:--------------------------------------------------------------------------------------------------:|
| Inky Impression - 4.0 Inches   | [4 Inch Stand](https://github.com/tlstommy/PiInk/blob/main/STL/PiInk_stand_4_Inch.stl)             |
| Inky Impression - 5.7 Inches   | [5.7 Inch Stand](https://github.com/tlstommy/PiInk/blob/main/STL/PiInk_stand_5.7_Inch.stl)         |
| Inky Impression - 7.3 Inches   | [7.3 Inch Stand](https://github.com/tlstommy/PiInk/blob/main/STL/PiInk_stand_7.3_Inch.stl)         |


#### Recommended Printing Settings
- Layer Height: 0.15mm
- Infill: 10%-15%
- Supports: Baseplate

# PiInk Frame Assembly

Mounting the PiInk onto the PiInk stand is a straightforward process that can be completed in 3 simple steps.

**You will need the following materials that are included with the Inky Impression:**
- (2) Standoffs
- (2) Screws
  
### Step 1: Attach the Pi Zero and install the standoffs to the lower mounting holes.
![Assembly Step 1](https://github.com/tlstommy/PiInk/assets/36305669/aee84a70-efd5-4cc2-aec4-e3419f7ba9ac)

### Step 2: Secure the stand onto standoffs using the screws. They will thread themselves.
![Assembly Step 2](https://github.com/tlstommy/PiInk/assets/36305669/31585b41-ff0b-4884-9739-a2917a938b48)

### Step 3: Route the Raspberry Pi power cable behind the PiInk stand.
![Assembly Step 3](https://github.com/tlstommy/PiInk/assets/36305669/84fbf238-1630-4371-92aa-cf4432f78f38)

# Demo

**Below is a video showing the PiInk updating to a new image.**

[IMG_0512 (1).webm](https://github.com/tlstommy/PiInk/assets/36305669/4dda6b41-d10e-469c-a952-cf3f85b38dbc)




# Issues & Suggestions
If you encounter any issues or have any suggestions, please submit them through the [GitHub Issues](https://github.com/tlstommy/piink/issues) page. Your feedback is greatly appreciated!




