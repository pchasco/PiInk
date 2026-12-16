(() => {
    "use strict";

    const $ = (selector, root = document) => root.querySelector(selector);
    const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

    let state = {
        images: [],
        reels: [],
        active_reel: null,
        current_image: null,
        settings: { orientation: "Horizontal", adjust_aspect_ratio: false },
        display: { width: 800, height: 480, mock: true },
        slideshow: { active: false, reel_id: null, next_in: null },
    };

    let selectedReelId = null;
    let editorDirty = false;
    let settingsDirty = false;
    let editImageId = null;
    let confirmResolver = null;
    let polling = false;
    let uploadBusy = false;

    const cropState = {
        imageId: null,
        naturalW: 1,
        naturalH: 1,
        rect: { x: 0, y: 0, w: 1, h: 1 },
    };
    let cropDrag = null;

    function escapeHtml(value) {
        return String(value == null ? "" : value).replace(/[&<>"']/g, (char) => {
            return {
                "&": "&amp;",
                "<": "&lt;",
                ">": "&gt;",
                '"': "&quot;",
                "'": "&#39;",
            }[char];
        });
    }

    function icon(name) {
        return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
    }

    function clamp(value, min, max) {
        return Math.min(Math.max(value, min), max);
    }

    function formatDuration(seconds) {
        const total = Math.max(0, Math.round(Number(seconds) || 0));
        if (total < 60) {
            return `${total}s`;
        }
        const hours = Math.floor(total / 3600);
        const minutes = Math.floor((total % 3600) / 60);
        const secs = total % 60;
        if (hours > 0) {
            if (secs) {
                return `${hours}h ${minutes}m ${secs}s`;
            }
            return minutes ? `${hours}h ${minutes}m` : `${hours}h`;
        }
        return secs ? `${minutes}m ${secs}s` : `${minutes}m`;
    }

    function imageSrc(image) {
        const version = encodeURIComponent(image.updated || image.created || "");
        return `${image.url}?v=${version}`;
    }

    function toast(message, type = "info", duration = 3600) {
        const stack = $("#toast-stack");
        if (!stack) {
            return;
        }
        const element = document.createElement("div");
        element.className = `toast${type === "info" ? "" : ` ${type}`}`;
        element.textContent = message;
        stack.appendChild(element);
        window.setTimeout(() => {
            element.style.opacity = "0";
            element.style.transform = "translateY(6px)";
            element.style.transition = "opacity 0.18s ease, transform 0.18s ease";
            window.setTimeout(() => element.remove(), 220);
        }, duration);
    }

    async function api(path, options = {}) {
        const method = options.method || "GET";
        const body = options.body;
        const requestOptions = { method, headers: { ...(options.headers || {}) } };
        if (body instanceof FormData) {
            requestOptions.body = body;
        } else if (body !== undefined) {
            requestOptions.headers["Content-Type"] = "application/json";
            requestOptions.body = JSON.stringify(body);
        }
        let response;
        try {
            response = await fetch(path, requestOptions);
        } catch (error) {
            throw new Error("Network error. Is PiInk reachable?");
        }
        let data = null;
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
            try {
                data = await response.json();
            } catch (error) {
                data = null;
            }
        } else {
            try {
                data = await response.text();
            } catch (error) {
                data = "";
            }
        }
        if (!response.ok) {
            let message;
            if (data && typeof data === "object" && data.error) {
                message = data.error;
            } else if (typeof data === "string" && data.trim()) {
                message = data.trim();
            } else {
                message = `Request failed (${response.status})`;
            }
            throw new Error(message);
        }
        return data;
    }

    async function runTask(button, task) {
        if (button) {
            button.disabled = true;
            button.classList.add("is-busy");
        }
        try {
            return await task();
        } catch (error) {
            toast(error && error.message ? error.message : "Something went wrong", "error", 5000);
            return undefined;
        } finally {
            if (button && button.isConnected) {
                button.disabled = false;
                button.classList.remove("is-busy");
            }
        }
    }

    function applyState(next) {
        if (!next || typeof next !== "object") {
            return;
        }
        state = next;
        const ids = state.reels.map((reel) => reel.id);
        if (!selectedReelId || !ids.includes(selectedReelId)) {
            selectedReelId =
                state.active_reel && ids.includes(state.active_reel)
                    ? state.active_reel
                    : ids[0] || null;
        }
        editorDirty = false;
        settingsDirty = false;
        renderAll();
    }

    async function refreshState() {
        const next = await api("/api/state");
        applyState(next);
    }

    function renderAll() {
        renderHeader();
        renderLibrary();
        renderReels();
        renderSettings();
    }

    function renderHeader() {
        const summary = $("#device-summary");
        const display = state.display || { width: 800, height: 480, mock: true };
        if (summary) {
            summary.textContent = `${display.width} × ${display.height} display${display.mock ? " · mock" : ""}`;
        }
        const pill = $("#slideshow-pill");
        const pillText = $("#slideshow-pill-text");
        const active = Boolean(state.slideshow && state.slideshow.active);
        if (pill) {
            pill.classList.toggle("hidden", !active);
        }
        if (pillText) {
            if (active) {
                const reel = state.reels.find((item) => item.id === state.active_reel);
                pillText.textContent = reel ? `Slideshow: ${reel.name}` : "Slideshow";
            } else {
                pillText.textContent = "Slideshow";
            }
        }
    }

    function renderLibrary() {
        const grid = $("#library-grid");
        const empty = $("#library-empty");
        const count = $("#library-count");
        if (!grid || !empty) {
            return;
        }
        const display = state.display || { width: 800, height: 480 };
        if (count) {
            count.textContent = state.images.length
                ? `${state.images.length} image${state.images.length === 1 ? "" : "s"} · ${display.width} × ${display.height}`
                : "No images yet";
        }
        if (!state.images.length) {
            grid.innerHTML = "";
            grid.classList.add("hidden");
            empty.classList.remove("hidden");
            return;
        }
        grid.classList.remove("hidden");
        empty.classList.add("hidden");
        grid.innerHTML = state.images
            .map((image) => {
                const current = state.current_image === image.id;
                const alt = escapeHtml(image.name);
                return `
                    <article class="image-card${current ? " is-current" : ""}" data-image-id="${image.id}">
                        <div class="thumb-wrap">
                            <img src="${escapeHtml(imageSrc(image))}" alt="${alt}" loading="lazy">
                            ${current ? '<span class="badge on-image">On display</span>' : ""}
                        </div>
                        <div class="image-card-body">
                            <div class="image-meta">
                                <h3 class="image-name" title="${alt}">${alt}</h3>
                                <span class="muted">${image.width} × ${image.height}</span>
                            </div>
                            <div class="image-actions">
                                <button class="btn primary btn-small" type="button" data-action="display" data-id="${image.id}">
                                    ${icon("monitor")}
                                    Display
                                </button>
                                <div class="icon-group">
                                    <button class="icon-btn" type="button" data-action="rotate-ccw" data-id="${image.id}" aria-label="Rotate ${alt} left" title="Rotate left">
                                        ${icon("rotate-ccw")}
                                    </button>
                                    <button class="icon-btn" type="button" data-action="rotate-cw" data-id="${image.id}" aria-label="Rotate ${alt} right" title="Rotate right">
                                        ${icon("rotate-cw")}
                                    </button>
                                    <button class="icon-btn" type="button" data-action="crop" data-id="${image.id}" aria-label="Crop ${alt}" title="Crop">
                                        ${icon("crop")}
                                    </button>
                                    <button class="icon-btn" type="button" data-action="edit" data-id="${image.id}" aria-label="Edit ${alt}" title="Rename or replace">
                                        ${icon("edit")}
                                    </button>
                                    <button class="icon-btn danger-text" type="button" data-action="delete" data-id="${image.id}" aria-label="Delete ${alt}" title="Delete">
                                        ${icon("trash")}
                                    </button>
                                </div>
                            </div>
                        </div>
                    </article>
                `;
            })
            .join("");
    }

    function renderReels() {
        renderReelList();
        renderReelEditor();
    }

    function renderReelList() {
        const list = $("#reel-list");
        const empty = $("#reel-list-empty");
        if (!list || !empty) {
            return;
        }
        if (!state.reels.length) {
            list.innerHTML = "";
            list.classList.add("hidden");
            empty.classList.remove("hidden");
            return;
        }
        list.classList.remove("hidden");
        empty.classList.add("hidden");
        list.innerHTML = state.reels
            .map((reel) => {
                const active = state.active_reel === reel.id;
                const selected = selectedReelId === reel.id;
                const name = escapeHtml(reel.name);
                return `
                    <button class="reel-list-item${selected ? " is-selected" : ""}" type="button" data-reel-id="${reel.id}" aria-pressed="${selected ? "true" : "false"}">
                        <span class="reel-list-icon" aria-hidden="true">${icon("slideshow")}</span>
                        <span class="reel-list-text">
                            <strong>${name}</strong>
                            <small>${reel.images.length} image${reel.images.length === 1 ? "" : "s"} · ${formatDuration(reel.interval)}</small>
                        </span>
                        ${active ? '<span class="status-dot" title="Active slideshow"></span>' : ""}
                    </button>
                `;
            })
            .join("");
    }

    function renderReelEditor() {
        const editor = $("#reel-editor");
        if (!editor) {
            return;
        }
        const reel = state.reels.find((item) => item.id === selectedReelId);
        if (!reel) {
            editor.innerHTML = `
                <div class="empty-state">
                    ${icon("slideshow")}
                    <h3>No reel selected</h3>
                    <p>Create a reel to turn your image library into a slideshow.</p>
                    <button class="btn primary" type="button" data-reel-action="new">
                        ${icon("plus")}
                        New reel
                    </button>
                </div>
            `;
            editorDirty = false;
            return;
        }
        const active = state.active_reel === reel.id;
        const imageMap = new Map(state.images.map((image) => [image.id, image]));
        const reelImages = reel.images.map((id) => imageMap.get(id)).filter(Boolean);
        const available = state.images.filter((image) => !reel.images.includes(image.id));
        const safeName = escapeHtml(reel.name);
        const nextHint =
            active && state.slideshow && state.slideshow.next_in != null
                ? ` Next update in about ${formatDuration(state.slideshow.next_in)}.`
                : "";
        const presetIntervals = [30, 60, 300, 900, 3600];
        editor.innerHTML = `
            <div class="reel-editor-head">
                <div class="reel-title-row">
                    <h3>${safeName}</h3>
                    ${active ? `<span class="badge success"><span class="pulse" aria-hidden="true"></span> Active</span>` : ""}
                </div>
                <div class="button-row">
                    ${
                        active
                            ? `<button class="btn danger-soft" type="button" data-reel-action="deactivate">${icon("stop")} Stop slideshow</button>`
                            : `<button class="btn primary" type="button" data-reel-action="activate">${icon("play")} Start slideshow</button>`
                    }
                    ${
                        active
                            ? `<button class="btn secondary" type="button" data-reel-action="next">${icon("next")} Next image</button>`
                            : ""
                    }
                    <button class="btn ghost danger-text" type="button" data-reel-action="delete">${icon("trash")} Delete reel</button>
                </div>
            </div>
            <form id="reel-details-form" class="reel-details-form">
                <div class="field">
                    <label for="reel-name-input">Reel name</label>
                    <input id="reel-name-input" type="text" maxlength="120" value="${safeName}" autocomplete="off">
                </div>
                <div class="field">
                    <label for="reel-interval-input">Interval (seconds)</label>
                    <div class="input-with-presets">
                        <input id="reel-interval-input" type="number" min="1" step="1" value="${escapeHtml(reel.interval)}">
                        <div class="preset-row">
                            ${presetIntervals
                                .map(
                                    (seconds) =>
                                        `<button type="button" class="chip" data-interval-preset="${seconds}">${formatDuration(seconds)}</button>`
                                )
                                .join("")}
                        </div>
                    </div>
                    <p class="hint" id="reel-interval-hint">Images advance every ${formatDuration(reel.interval)}.${nextHint}</p>
                </div>
                <div class="form-actions">
                    <button class="btn primary" type="submit">Save reel</button>
                </div>
            </form>
            <div class="reel-images-section">
                <div class="subsection-heading">
                    <h4>Images in this reel</h4>
                    <span class="muted">${reelImages.length} image${reelImages.length === 1 ? "" : "s"}</span>
                </div>
                ${
                    reelImages.length
                        ? `<ol class="reel-image-list">
                            ${reelImages
                                .map((image, index) => {
                                    const name = escapeHtml(image.name);
                                    return `
                                        <li class="reel-image-row">
                                            <span class="reel-index">${index + 1}</span>
                                            <img class="reel-thumb" src="${escapeHtml(imageSrc(image))}" alt="">
                                            <div class="reel-image-meta">
                                                <span class="item-name">${name}</span>
                                                <span class="muted">${image.width} × ${image.height}</span>
                                            </div>
                                            <div class="row-actions">
                                                <button class="icon-btn small" type="button" data-reel-action="move-up" data-image-id="${image.id}" ${index === 0 ? "disabled" : ""} aria-label="Move ${name} up" title="Move up">${icon("up")}</button>
                                                <button class="icon-btn small" type="button" data-reel-action="move-down" data-image-id="${image.id}" ${index === reelImages.length - 1 ? "disabled" : ""} aria-label="Move ${name} down" title="Move down">${icon("down")}</button>
                                                <button class="icon-btn small danger-text" type="button" data-reel-action="remove-image" data-image-id="${image.id}" aria-label="Remove ${name} from reel" title="Remove from reel">${icon("close")}</button>
                                            </div>
                                        </li>
                                    `;
                                })
                                .join("")}
                        </ol>`
                        : `<div class="empty-inline">No images in this reel yet. Add some from your library below.</div>`
                }
            </div>
            <div class="reel-picker-section">
                <div class="subsection-heading">
                    <h4>Add from library</h4>
                    <span class="muted">${available.length} available</span>
                </div>
                ${
                    available.length
                        ? `<div class="picker-grid">
                            ${available
                                .map((image) => {
                                    const name = escapeHtml(image.name);
                                    return `
                                        <button class="picker-item" type="button" data-reel-action="add-image" data-image-id="${image.id}" aria-label="Add ${name} to reel">
                                            <img src="${escapeHtml(imageSrc(image))}" alt="" loading="lazy">
                                            <span class="picker-plus" aria-hidden="true">${icon("plus")}</span>
                                            <span class="picker-name">${name}</span>
                                        </button>
                                    `;
                                })
                                .join("")}
                        </div>`
                        : `<div class="empty-inline">${state.images.length ? "Every library image is already in this reel." : "Add images to your library first, then return here to build a reel."}</div>`
                }
            </div>
        `;
        editorDirty = false;
    }

    function renderSettings() {
        const orientation = (state.settings && state.settings.orientation) || "Horizontal";
        $$('#settings-form input[name="orientation"]').forEach((input) => {
            input.checked = input.value === orientation;
        });
        const adjustInput = $("#adjust-ar-input");
        if (adjustInput) {
            adjustInput.checked = Boolean(state.settings && state.settings.adjust_aspect_ratio);
        }
        settingsDirty = false;
        const info = $("#device-info");
        if (!info) {
            return;
        }
        const display = state.display || { width: 800, height: 480, mock: true };
        const current = state.images.find((image) => image.id === state.current_image);
        const active = Boolean(state.slideshow && state.slideshow.active);
        info.innerHTML = `
            <div class="info-row"><span>Display resolution</span><strong>${display.width} × ${display.height}</strong></div>
            <div class="info-row"><span>Display mode</span><strong>${display.mock ? "Mock (no E-Ink detected)" : "Inky Impression"}</strong></div>
            <div class="info-row"><span>Current image</span><strong>${current ? escapeHtml(current.name) : "None"}</strong></div>
            <div class="info-row"><span>Slideshow</span><strong>${active ? "Active" : "Stopped"}</strong></div>
        `;
    }

    function activateTab(name) {
        $$(".tab").forEach((button) => {
            const active = button.dataset.tab === name;
            button.classList.toggle("is-active", active);
            button.setAttribute("aria-selected", active ? "true" : "false");
        });
        $$(".tab-panel").forEach((panel) => {
            panel.classList.toggle("is-active", panel.dataset.panel === name);
        });
    }

    function openModal(id) {
        const modal = document.getElementById(id);
        if (!modal) {
            return;
        }
        modal.classList.remove("hidden");
        modal.setAttribute("aria-hidden", "false");
        document.body.classList.add("modal-open");
    }

    function hideModal(id) {
        const modal = document.getElementById(id);
        if (!modal) {
            return;
        }
        modal.classList.add("hidden");
        modal.setAttribute("aria-hidden", "true");
        if (!document.querySelector(".modal:not(.hidden)")) {
            document.body.classList.remove("modal-open");
        }
    }

    function closeModal(id) {
        let resolver = null;
        if (id === "confirm-modal" && confirmResolver) {
            resolver = confirmResolver;
            confirmResolver = null;
        }
        if (id === "crop-modal") {
            cropState.imageId = null;
            cropDrag = null;
            const image = $("#crop-image");
            if (image) {
                image.removeAttribute("src");
            }
        }
        if (id === "edit-modal") {
            editImageId = null;
            const fileInput = $("#edit-file-input");
            if (fileInput) {
                fileInput.value = "";
            }
        }
        hideModal(id);
        if (resolver) {
            resolver(false);
        }
    }

    function confirmAction({ title = "Confirm", message = "", confirmLabel = "Delete" }) {
        return new Promise((resolve) => {
            if (confirmResolver) {
                const previous = confirmResolver;
                confirmResolver = null;
                previous(false);
            }
            confirmResolver = resolve;
            $("#confirm-title").textContent = title;
            $("#confirm-message").textContent = message;
            $("#confirm-ok-btn").textContent = confirmLabel;
            openModal("confirm-modal");
        });
    }

    function openReelModal() {
        const nameInput = $("#new-reel-name");
        const intervalInput = $("#new-reel-interval");
        if (nameInput) {
            nameInput.value = `Reel ${state.reels.length + 1}`;
        }
        if (intervalInput) {
            intervalInput.value = "60";
        }
        openModal("reel-modal");
        window.setTimeout(() => {
            if (nameInput) {
                nameInput.focus();
                nameInput.select();
            }
        }, 40);
    }

    function openEditModal(imageId) {
        const image = state.images.find((item) => item.id === imageId);
        if (!image) {
            return;
        }
        editImageId = imageId;
        const nameInput = $("#edit-name-input");
        const fileInput = $("#edit-file-input");
        const subtitle = $("#edit-image-subtitle");
        if (nameInput) {
            nameInput.value = image.name;
        }
        if (fileInput) {
            fileInput.value = "";
        }
        if (subtitle) {
            subtitle.textContent = `${image.width} × ${image.height}`;
        }
        openModal("edit-modal");
        window.setTimeout(() => {
            if (nameInput) {
                nameInput.focus();
                nameInput.select();
            }
        }, 40);
    }

    function updateCropBox() {
        const imageElement = $("#crop-image");
        const boxElement = $("#crop-box");
        const readout = $("#crop-readout");
        if (!imageElement || !boxElement) {
            return;
        }
        const width = imageElement.clientWidth;
        const height = imageElement.clientHeight;
        if (!width || !height || !cropState.naturalW || !cropState.naturalH) {
            return;
        }
        const scaleX = width / cropState.naturalW;
        const scaleY = height / cropState.naturalH;
        const rect = cropState.rect;
        boxElement.style.left = `${rect.x * scaleX}px`;
        boxElement.style.top = `${rect.y * scaleY}px`;
        boxElement.style.width = `${Math.max(0, rect.w) * scaleX}px`;
        boxElement.style.height = `${Math.max(0, rect.h) * scaleY}px`;
        if (readout) {
            readout.textContent = `${Math.round(rect.x)}, ${Math.round(rect.y)} · ${Math.round(rect.w)} × ${Math.round(rect.h)} px`;
        }
    }

    function setCropRect(rect) {
        const nw = cropState.naturalW;
        const nh = cropState.naturalH;
        const x = clamp(rect.x, 0, Math.max(0, nw - 1));
        const y = clamp(rect.y, 0, Math.max(0, nh - 1));
        const w = clamp(rect.w, 1, nw - x);
        const h = clamp(rect.h, 1, nh - y);
        cropState.rect = { x, y, w, h };
        updateCropBox();
    }

    function fitCropAspect(aspect) {
        const nw = cropState.naturalW;
        const nh = cropState.naturalH;
        if (!nw || !nh || !Number.isFinite(aspect) || aspect <= 0) {
            return;
        }
        let width = nw;
        let height = width / aspect;
        if (height > nh) {
            height = nh;
            width = height * aspect;
        }
        setCropRect({
            x: (nw - width) / 2,
            y: (nh - height) / 2,
            w: width,
            h: height,
        });
    }

    function openCropModal(imageId) {
        const image = state.images.find((item) => item.id === imageId);
        if (!image) {
            return;
        }
        cropState.imageId = imageId;
        cropState.naturalW = image.width || 1;
        cropState.naturalH = image.height || 1;
        cropState.rect = { x: 0, y: 0, w: cropState.naturalW, h: cropState.naturalH };
        const nameElement = $("#crop-image-name");
        if (nameElement) {
            nameElement.textContent = `${image.name} · ${image.width} × ${image.height}`;
        }
        const fitButton = $("#crop-fit-btn");
        if (fitButton) {
            fitButton.textContent =
                state.settings && state.settings.orientation === "Vertical"
                    ? "Fit portrait display"
                    : "Fit landscape display";
        }
        const imageElement = $("#crop-image");
        if (!imageElement) {
            return;
        }
        imageElement.onload = () => {
            cropState.naturalW = imageElement.naturalWidth || image.width || 1;
            cropState.naturalH = imageElement.naturalHeight || image.height || 1;
            cropState.rect = {
                x: 0,
                y: 0,
                w: cropState.naturalW,
                h: cropState.naturalH,
            };
            updateCropBox();
        };
        imageElement.onerror = () => {
            toast("Unable to load image for cropping", "error");
        };
        openModal("crop-modal");
        const version = encodeURIComponent(image.updated || image.created || "");
        imageElement.src = `${image.url}?v=${version}&_=${Date.now()}`;
        updateCropBox();
    }

    function cropPointFromEvent(event) {
        const imageElement = $("#crop-image");
        if (!imageElement) {
            return { x: 0, y: 0 };
        }
        const rect = imageElement.getBoundingClientRect();
        if (!rect.width || !rect.height) {
            return { x: 0, y: 0 };
        }
        const x = ((event.clientX - rect.left) / rect.width) * cropState.naturalW;
        const y = ((event.clientY - rect.top) / rect.height) * cropState.naturalH;
        return {
            x: clamp(x, 0, cropState.naturalW),
            y: clamp(y, 0, cropState.naturalH),
        };
    }

    function setUploadBusy(busy) {
        uploadBusy = busy;
        const dropzone = $("#dropzone");
        if (dropzone) {
            dropzone.classList.toggle("is-busy", busy);
        }
    }

    async function uploadFiles(fileList) {
        const files = Array.from(fileList || []).filter((file) => file && file.name);
        if (!files.length || uploadBusy) {
            return;
        }
        setUploadBusy(true);
        let success = 0;
        for (let index = 0; index < files.length; index += 1) {
            const file = files[index];
            const form = new FormData();
            form.append("file", file, file.name);
            try {
                if (files.length > 1) {
                    toast(`Uploading ${index + 1} of ${files.length}: ${file.name}`, "info", 1500);
                } else {
                    toast(`Uploading ${file.name}`, "info", 1500);
                }
                await api("/api/images", { method: "POST", body: form });
                success += 1;
            } catch (error) {
                toast(`${file.name}: ${error.message}`, "error", 5000);
            }
        }
        setUploadBusy(false);
        if (success) {
            try {
                await refreshState();
                toast(`Added ${success} image${success === 1 ? "" : "s"} to the library`, "success");
            } catch (error) {
                toast(error.message, "error");
            }
        }
    }

    async function saveReelDetails(reel, button) {
        const nameInput = $("#reel-name-input");
        const intervalInput = $("#reel-interval-input");
        if (!nameInput || !intervalInput) {
            return;
        }
        const name = nameInput.value.trim();
        const interval = Number(intervalInput.value);
        if (!Number.isFinite(interval) || interval < 1) {
            toast("Interval must be at least 1 second", "error");
            intervalInput.focus();
            return;
        }
        await runTask(button, async () => {
            await api(`/api/reels/${reel.id}`, {
                method: "PATCH",
                body: { name, interval },
            });
            editorDirty = false;
            await refreshState();
            toast("Reel saved", "success");
        });
    }

    async function updateReelImages(reelId, imageIds) {
        const body = { images: imageIds };
        const nameInput = $("#reel-name-input");
        const intervalInput = $("#reel-interval-input");
        if (nameInput && intervalInput) {
            const interval = Number(intervalInput.value);
            if (Number.isFinite(interval) && interval >= 1) {
                body.name = nameInput.value.trim();
                body.interval = interval;
            }
        }
        await api(`/api/reels/${reelId}`, { method: "PATCH", body });
        editorDirty = false;
        await refreshState();
        toast("Reel updated", "success");
    }

    function inModalOrEditing() {
        if (document.querySelector(".modal:not(.hidden)")) {
            return true;
        }
        if (editorDirty || settingsDirty) {
            return true;
        }
        const active = document.activeElement;
        return Boolean(
            active && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)
        );
    }

    async function pollState() {
        if (document.hidden || polling || inModalOrEditing()) {
            return;
        }
        polling = true;
        try {
            const next = await api("/api/state");
            if (inModalOrEditing()) {
                state = next;
                renderHeader();
            } else {
                applyState(next);
            }
        } catch (error) {
            // Ignore transient poll failures; user actions show errors.
        } finally {
            polling = false;
        }
    }

    function bindEvents() {
        $$(".tab").forEach((button) => {
            button.addEventListener("click", () => activateTab(button.dataset.tab));
        });

        document.addEventListener("click", (event) => {
            const closer = event.target.closest("[data-close-modal]");
            if (closer) {
                event.preventDefault();
                closeModal(closer.dataset.closeModal);
            }
        });

        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape") {
                const open = document.querySelector(".modal:not(.hidden)");
                if (open) {
                    closeModal(open.id);
                }
            }
        });

        $("#confirm-ok-btn").addEventListener("click", () => {
            const resolver = confirmResolver;
            confirmResolver = null;
            hideModal("confirm-modal");
            if (resolver) {
                resolver(true);
            }
        });

        const dropzone = $("#dropzone");
        const fileInput = $("#file-input");
        if (fileInput) {
            fileInput.addEventListener("change", (event) => {
                uploadFiles(event.target.files);
                event.target.value = "";
            });
        }
        if (dropzone) {
            ["dragenter", "dragover"].forEach((eventName) => {
                dropzone.addEventListener(eventName, (event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    dropzone.classList.add("is-dragging");
                });
            });
            ["dragleave", "dragend"].forEach((eventName) => {
                dropzone.addEventListener(eventName, (event) => {
                    event.preventDefault();
                    dropzone.classList.remove("is-dragging");
                });
            });
            dropzone.addEventListener("drop", (event) => {
                event.preventDefault();
                event.stopPropagation();
                dropzone.classList.remove("is-dragging");
                uploadFiles(event.dataTransfer.files);
            });
            dropzone.addEventListener("keydown", (event) => {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    if (fileInput) {
                        fileInput.click();
                    }
                }
            });
        }
        window.addEventListener("dragover", (event) => {
            if (!(event.target instanceof Element) || !event.target.closest("#dropzone")) {
                event.preventDefault();
            }
        });
        window.addEventListener("drop", (event) => {
            if (!(event.target instanceof Element) || !event.target.closest("#dropzone")) {
                event.preventDefault();
            }
        });

        const urlForm = $("#url-form");
        if (urlForm) {
            urlForm.addEventListener("submit", (event) => {
                event.preventDefault();
                const input = $("#url-input");
                if (!input) {
                    return;
                }
                const url = input.value.trim();
                if (!url) {
                    toast("Enter an image URL", "error");
                    input.focus();
                    return;
                }
                runTask($("#url-add-btn"), async () => {
                    toast("Downloading image...", "info", 2000);
                    await api("/api/images", { method: "POST", body: { url } });
                    input.value = "";
                    await refreshState();
                    toast("Image added to library", "success");
                });
            });
        }

        const libraryGrid = $("#library-grid");
        if (libraryGrid) {
            libraryGrid.addEventListener("click", (event) => {
                const button = event.target.closest("button[data-action]");
                if (!button) {
                    return;
                }
                const imageId = button.dataset.id;
                const action = button.dataset.action;
                const image = state.images.find((item) => item.id === imageId);
                if (!image) {
                    return;
                }
                if (action === "display") {
                    runTask(button, async () => {
                        toast("Updating E-Ink display...", "info", 2500);
                        await api(`/api/images/${imageId}/display`, { method: "POST" });
                        await refreshState();
                        toast(`Now showing ${image.name}`, "success");
                    });
                } else if (action === "rotate-ccw" || action === "rotate-cw") {
                    const degrees = action === "rotate-ccw" ? 90 : -90;
                    runTask(button, async () => {
                        await api(`/api/images/${imageId}/rotate`, {
                            method: "POST",
                            body: { degrees },
                        });
                        await refreshState();
                        toast(`Rotated ${image.name} ${action === "rotate-ccw" ? "left" : "right"}`, "success");
                    });
                } else if (action === "crop") {
                    openCropModal(imageId);
                } else if (action === "edit") {
                    openEditModal(imageId);
                } else if (action === "delete") {
                    runTask(button, async () => {
                        const ok = await confirmAction({
                            title: "Delete image",
                            message: `Remove "${image.name}" from the library? It will also be removed from any reels.`,
                            confirmLabel: "Delete image",
                        });
                        if (!ok) {
                            return;
                        }
                        await api(`/api/images/${imageId}`, { method: "DELETE" });
                        await refreshState();
                        toast("Image deleted", "success");
                    });
                }
            });
        }

        const newReelButton = $("#new-reel-btn");
        if (newReelButton) {
            newReelButton.addEventListener("click", openReelModal);
        }
        const newReelEmptyButton = $("#new-reel-empty-btn");
        if (newReelEmptyButton) {
            newReelEmptyButton.addEventListener("click", openReelModal);
        }

        const reelCreateForm = $("#reel-create-form");
        if (reelCreateForm) {
            reelCreateForm.addEventListener("submit", (event) => {
                event.preventDefault();
                const nameInput = $("#new-reel-name");
                const intervalInput = $("#new-reel-interval");
                const name = nameInput ? nameInput.value.trim() : "";
                const interval = intervalInput ? Number(intervalInput.value) : NaN;
                if (!Number.isFinite(interval) || interval < 1) {
                    toast("Interval must be at least 1 second", "error");
                    if (intervalInput) {
                        intervalInput.focus();
                    }
                    return;
                }
                runTask($("#reel-create-btn"), async () => {
                    const result = await api("/api/reels", {
                        method: "POST",
                        body: { name, interval },
                    });
                    if (result && result.reel) {
                        selectedReelId = result.reel.id;
                    }
                    hideModal("reel-modal");
                    editorDirty = false;
                    await refreshState();
                    toast("Reel created", "success");
                });
            });
        }

        const reelList = $("#reel-list");
        if (reelList) {
            reelList.addEventListener("click", (event) => {
                const button = event.target.closest("[data-reel-id]");
                if (!button) {
                    return;
                }
                selectedReelId = button.dataset.reelId;
                editorDirty = false;
                renderReels();
            });
        }

        const reelEditor = $("#reel-editor");
        if (reelEditor) {
            reelEditor.addEventListener("input", (event) => {
                if (event.target.matches("#reel-name-input, #reel-interval-input")) {
                    editorDirty = true;
                }
                if (event.target.id === "reel-interval-input") {
                    const hint = $("#reel-interval-hint");
                    const value = Number(event.target.value);
                    if (hint && Number.isFinite(value) && value >= 1) {
                        const active = state.active_reel === selectedReelId;
                        const next =
                            active && state.slideshow && state.slideshow.next_in != null
                                ? ` Next update in about ${formatDuration(state.slideshow.next_in)}.`
                                : "";
                        hint.textContent = `Images advance every ${formatDuration(value)}.${next}`;
                    }
                }
            });
            reelEditor.addEventListener("submit", (event) => {
                const form = event.target.closest("#reel-details-form");
                if (!form) {
                    return;
                }
                event.preventDefault();
                const reel = state.reels.find((item) => item.id === selectedReelId);
                if (!reel) {
                    return;
                }
                saveReelDetails(reel, form.querySelector('button[type="submit"]'));
            });
            reelEditor.addEventListener("click", (event) => {
                const reel = state.reels.find((item) => item.id === selectedReelId);
                const presetButton = event.target.closest("[data-interval-preset]");
                if (presetButton && reel) {
                    const input = $("#reel-interval-input");
                    if (input) {
                        input.value = presetButton.dataset.intervalPreset;
                    }
                    editorDirty = true;
                    saveReelDetails(reel, presetButton);
                    return;
                }
                const button = event.target.closest("[data-reel-action]");
                if (!button) {
                    return;
                }
                const action = button.dataset.reelAction;
                if (action === "new") {
                    openReelModal();
                    return;
                }
                if (!reel) {
                    return;
                }
                const imageId = button.dataset.imageId;
                if (action === "activate") {
                    runTask(button, async () => {
                        await api(`/api/reels/${reel.id}/activate`, { method: "POST" });
                        await refreshState();
                        toast(`Started slideshow: ${reel.name}`, "success");
                    });
                } else if (action === "deactivate") {
                    runTask(button, async () => {
                        await api(`/api/reels/${reel.id}/deactivate`, { method: "POST" });
                        await refreshState();
                        toast("Slideshow stopped", "success");
                    });
                } else if (action === "next") {
                    runTask(button, async () => {
                        toast("Updating E-Ink display...", "info", 2500);
                        await api("/api/display/next", { method: "POST" });
                        await refreshState();
                        toast("Next image displayed", "success");
                    });
                } else if (action === "delete") {
                    runTask(button, async () => {
                        const ok = await confirmAction({
                            title: "Delete reel",
                            message: `Delete "${reel.name}"? Your images will stay in the library.`,
                            confirmLabel: "Delete reel",
                        });
                        if (!ok) {
                            return;
                        }
                        await api(`/api/reels/${reel.id}`, { method: "DELETE" });
                        if (selectedReelId === reel.id) {
                            selectedReelId = null;
                        }
                        await refreshState();
                        toast("Reel deleted", "success");
                    });
                } else if (action === "move-up" || action === "move-down") {
                    const imageIds = [...reel.images];
                    const index = imageIds.indexOf(imageId);
                    if (index < 0) {
                        return;
                    }
                    const swapIndex = action === "move-up" ? index - 1 : index + 1;
                    if (swapIndex < 0 || swapIndex >= imageIds.length) {
                        return;
                    }
                    [imageIds[index], imageIds[swapIndex]] = [imageIds[swapIndex], imageIds[index]];
                    runTask(button, () => updateReelImages(reel.id, imageIds));
                } else if (action === "remove-image") {
                    if (!imageId) {
                        return;
                    }
                    const imageIds = reel.images.filter((id) => id !== imageId);
                    runTask(button, () => updateReelImages(reel.id, imageIds));
                } else if (action === "add-image") {
                    if (!imageId) {
                        return;
                    }
                    const imageIds = [...reel.images, imageId];
                    runTask(button, () => updateReelImages(reel.id, imageIds));
                }
            });
        }

        const settingsForm = $("#settings-form");
        if (settingsForm) {
            settingsForm.addEventListener("change", () => {
                settingsDirty = true;
            });
            settingsForm.addEventListener("submit", (event) => {
                event.preventDefault();
                const orientationInput = $('#settings-form input[name="orientation"]:checked');
                const orientation = orientationInput ? orientationInput.value : "Horizontal";
                const adjustInput = $("#adjust-ar-input");
                const adjust = adjustInput ? adjustInput.checked : false;
                const button = event.submitter || $('#settings-form button[type="submit"]');
                runTask(button, async () => {
                    await api("/api/settings", {
                        method: "PUT",
                        body: { orientation, adjust_aspect_ratio: adjust },
                    });
                    settingsDirty = false;
                    await refreshState();
                    toast("Settings saved", "success");
                });
            });
        }

        const nextButton = $("#display-next-btn");
        if (nextButton) {
            nextButton.addEventListener("click", () => {
                runTask(nextButton, async () => {
                    toast("Updating E-Ink display...", "info", 2500);
                    await api("/api/display/next", { method: "POST" });
                    await refreshState();
                    toast("Next image displayed", "success");
                });
            });
        }
        const clearGhostButton = $("#clear-ghost-btn");
        if (clearGhostButton) {
            clearGhostButton.addEventListener("click", () => {
                runTask(clearGhostButton, async () => {
                    toast("Clearing ghosting...", "info", 2500);
                    await api("/api/display/clear-ghost", { method: "POST" });
                    await refreshState();
                    toast("Ghosting cleared", "success");
                });
            });
        }
        const showInfoButton = $("#show-info-btn");
        if (showInfoButton) {
            showInfoButton.addEventListener("click", () => {
                runTask(showInfoButton, async () => {
                    toast("Generating info screen...", "info", 2500);
                    await api("/api/display/info", { method: "POST" });
                    await refreshState();
                    toast("Info screen sent to display", "success");
                });
            });
        }

        const powerOpenButton = $("#power-open-btn");
        if (powerOpenButton) {
            powerOpenButton.addEventListener("click", () => openModal("power-modal"));
        }
        const powerModal = $("#power-modal");
        if (powerModal) {
            powerModal.addEventListener("click", (event) => {
                const button = event.target.closest("[data-power]");
                if (!button) {
                    return;
                }
                const action = button.dataset.power;
                runTask(button, async () => {
                    const result = await api("/api/power", {
                        method: "POST",
                        body: { action },
                    });
                    hideModal("power-modal");
                    const label = action === "reboot" ? "Reboot" : "Shutdown";
                    if (result && result.executed === false) {
                        toast(`${label} simulated (mock hardware mode)`, "info");
                    } else {
                        toast(`${label} requested...`, "success");
                    }
                });
            });
        }

        const editForm = $("#edit-form");
        if (editForm) {
            editForm.addEventListener("submit", (event) => {
                event.preventDefault();
                if (!editImageId) {
                    return;
                }
                const imageId = editImageId;
                const nameInput = $("#edit-name-input");
                const fileInput = $("#edit-file-input");
                const name = nameInput ? nameInput.value.trim() : "";
                const file = fileInput && fileInput.files && fileInput.files[0];
                const form = new FormData();
                form.append("name", name);
                if (file) {
                    form.append("file", file, file.name);
                }
                runTask($("#edit-submit-btn"), async () => {
                    await api(`/api/images/${imageId}`, { method: "PATCH", body: form });
                    closeModal("edit-modal");
                    await refreshState();
                    toast("Image updated", "success");
                });
            });
        }

        const cropStage = $("#crop-stage");
        if (cropStage) {
            cropStage.addEventListener("pointerdown", (event) => {
                if (!cropState.imageId) {
                    return;
                }
                if (event.pointerType === "mouse" && event.button !== 0) {
                    return;
                }
                const handleElement = event.target.closest("[data-handle]");
                const boxElement = event.target.closest("#crop-box");
                const point = cropPointFromEvent(event);
                const current = { ...cropState.rect };
                if (handleElement) {
                    cropDrag = {
                        mode: "resize",
                        handle: handleElement.dataset.handle,
                        startPoint: point,
                        startRect: current,
                    };
                } else if (boxElement) {
                    cropDrag = {
                        mode: "move",
                        startPoint: point,
                        startRect: current,
                    };
                } else {
                    cropDrag = {
                        mode: "new",
                        anchor: point,
                        before: current,
                    };
                    cropState.rect = { x: point.x, y: point.y, w: 0, h: 0 };
                    updateCropBox();
                }
                try {
                    cropStage.setPointerCapture(event.pointerId);
                } catch (error) {
                    // Pointer capture is not available in every browser.
                }
                event.preventDefault();
            });

            cropStage.addEventListener("pointermove", (event) => {
                if (!cropDrag) {
                    return;
                }
                const point = cropPointFromEvent(event);
                if (cropDrag.mode === "move") {
                    const start = cropDrag.startRect;
                    const dx = point.x - cropDrag.startPoint.x;
                    const dy = point.y - cropDrag.startPoint.y;
                    const x = clamp(start.x + dx, 0, Math.max(0, cropState.naturalW - start.w));
                    const y = clamp(start.y + dy, 0, Math.max(0, cropState.naturalH - start.h));
                    cropState.rect = { x, y, w: start.w, h: start.h };
                } else if (cropDrag.mode === "resize") {
                    const start = cropDrag.startRect;
                    const handle = cropDrag.handle;
                    const minSize = Math.min(10, Math.max(1, Math.min(cropState.naturalW, cropState.naturalH)));
                    let left = start.x;
                    let top = start.y;
                    let right = start.x + start.w;
                    let bottom = start.y + start.h;
                    if (handle.includes("w")) {
                        left = clamp(point.x, 0, right - minSize);
                    }
                    if (handle.includes("e")) {
                        right = clamp(point.x, left + minSize, cropState.naturalW);
                    }
                    if (handle.includes("n")) {
                        top = clamp(point.y, 0, bottom - minSize);
                    }
                    if (handle.includes("s")) {
                        bottom = clamp(point.y, top + minSize, cropState.naturalH);
                    }
                    cropState.rect = {
                        x: left,
                        y: top,
                        w: right - left,
                        h: bottom - top,
                    };
                } else if (cropDrag.mode === "new") {
                    const anchor = cropDrag.anchor;
                    cropState.rect = {
                        x: Math.min(anchor.x, point.x),
                        y: Math.min(anchor.y, point.y),
                        w: Math.abs(point.x - anchor.x),
                        h: Math.abs(point.y - anchor.y),
                    };
                }
                updateCropBox();
                event.preventDefault();
            });

            const endDrag = (event) => {
                if (!cropDrag) {
                    return;
                }
                const drag = cropDrag;
                cropDrag = null;
                try {
                    cropStage.releasePointerCapture(event.pointerId);
                } catch (error) {
                    // Ignore if the pointer capture was already released.
                }
                if (drag.mode === "new") {
                    if (cropState.rect.w < 5 || cropState.rect.h < 5) {
                        cropState.rect = drag.before;
                    } else {
                        setCropRect(cropState.rect);
                    }
                }
                updateCropBox();
            };
            cropStage.addEventListener("pointerup", endDrag);
            cropStage.addEventListener("pointercancel", endDrag);
        }

        const cropFullButton = $("#crop-full-btn");
        if (cropFullButton) {
            cropFullButton.addEventListener("click", () => {
                setCropRect({
                    x: 0,
                    y: 0,
                    w: cropState.naturalW,
                    h: cropState.naturalH,
                });
            });
        }
        const cropFitButton = $("#crop-fit-btn");
        if (cropFitButton) {
            cropFitButton.addEventListener("click", () => {
                const display = state.display || { width: 800, height: 480 };
                const aspect =
                    state.settings && state.settings.orientation === "Vertical"
                        ? display.height / display.width
                        : display.width / display.height;
                fitCropAspect(aspect);
            });
        }
        const cropLandscapeButton = $("#crop-landscape-btn");
        if (cropLandscapeButton) {
            cropLandscapeButton.addEventListener("click", () => {
                const display = state.display || { width: 800, height: 480 };
                fitCropAspect(display.width / display.height);
            });
        }
        const cropPortraitButton = $("#crop-portrait-btn");
        if (cropPortraitButton) {
            cropPortraitButton.addEventListener("click", () => {
                const display = state.display || { width: 800, height: 480 };
                fitCropAspect(display.height / display.width);
            });
        }
        const cropApplyButton = $("#crop-apply-btn");
        if (cropApplyButton) {
            cropApplyButton.addEventListener("click", () => {
                if (!cropState.imageId) {
                    return;
                }
                const imageId = cropState.imageId;
                const left = clamp(Math.round(cropState.rect.x), 0, cropState.naturalW - 1);
                const top = clamp(Math.round(cropState.rect.y), 0, cropState.naturalH - 1);
                const right = clamp(
                    Math.round(cropState.rect.x + cropState.rect.w),
                    left + 1,
                    cropState.naturalW
                );
                const bottom = clamp(
                    Math.round(cropState.rect.y + cropState.rect.h),
                    top + 1,
                    cropState.naturalH
                );
                if (right - left < 1 || bottom - top < 1) {
                    toast("Choose a larger crop area", "error");
                    return;
                }
                runTask(cropApplyButton, async () => {
                    await api(`/api/images/${imageId}/crop`, {
                        method: "POST",
                        body: { left, top, right, bottom },
                    });
                    closeModal("crop-modal");
                    await refreshState();
                    toast("Image cropped", "success");
                });
            });
        }

        window.addEventListener("resize", () => {
            const modal = $("#crop-modal");
            if (modal && !modal.classList.contains("hidden")) {
                updateCropBox();
            }
        });
    }

    function init() {
        let loaded = false;
        const stateElement = $("#initial-state");
        if (stateElement) {
            try {
                applyState(JSON.parse(stateElement.textContent));
                loaded = true;
            } catch (error) {
                loaded = false;
            }
        }
        const flashesElement = $("#initial-flashes");
        if (flashesElement) {
            try {
                const flashes = JSON.parse(flashesElement.textContent);
                if (Array.isArray(flashes)) {
                    flashes.forEach((message) => {
                        const text = String(message);
                        toast(text, /error/i.test(text) ? "error" : "success", 4500);
                    });
                }
            } catch (error) {
                // Ignore malformed flash messages.
            }
        }
        bindEvents();
        if (!loaded) {
            refreshState().catch((error) => toast(error.message, "error"));
        }
        window.setInterval(pollState, 5000);
        document.addEventListener("visibilitychange", () => {
            if (!document.hidden) {
                pollState();
            }
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
