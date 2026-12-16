"use strict";

const $ = (id) => document.getElementById(id);
const player = $("player");
const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
const round = (n) => Math.round(n * 1000) / 1000;
const pct = (n) => (n / media.duration) * 100 + "%";
const current = () => clips[active];
const checked = () => clips.filter((c) => c.selected);
let en = localStorage.getItem("lang") === "en";
const t = (id, english) => (en ? english : id);
let media,
  clips,
  active,
  timer,
  engine,
  uploading = false,
  busy = false;
let stopAtEnd = false;
let jobs = [];
let preferredCrop;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function notify(message = "") {
  $("notice").hidden = !message;
  $("notice").textContent = message;
  if (message) $("notice").scrollIntoView({ block: "nearest" });
}
function time(value, precise = false) {
  const ms = Math.round(value * 1000);
  const sec = Math.floor(ms / 1000);
  const parts = [Math.floor(sec / 60) % 60, sec % 60];
  if (sec >= 3600) parts.unshift(Math.floor(sec / 3600));
  return (
    parts.map((n) => String(n).padStart(2, "0")).join(":") +
    (precise && ms % 1000 ? ((ms % 1000) / 1000).toFixed(3).slice(1).replace(/0+$/, "") : "")
  );
}
function parseTime(value) {
  if (!/^(?:\d+:){0,2}\d+(?:\.\d+)?$/.test(value.trim())) return NaN;
  return value
    .trim()
    .split(":")
    .map(Number)
    .reduce((sum, n) => (n < 60 ? sum * 60 + n : NaN));
}
async function api(path, data) {
  const form = data instanceof FormData;
  const response = await fetch(
    "/api/" + path,
    data
      ? {
          method: "POST",
          headers: form ? { "X-Clipper": "studio" } : { "Content-Type": "application/json" },
          body: form ? data : JSON.stringify(data),
        }
      : {},
  );
  const result = await response.json();
  if (!result.ok && path !== "health") throw new Error(result.error || response.statusText);
  return result;
}

function translate() {
  document.documentElement.lang = en ? "en" : "id";
  $("lang").querySelector("span").textContent = en ? "EN" : "ID";
  document.querySelectorAll("[data-en]").forEach((node) => {
    node.dataset.id ??= node.textContent;
    node.textContent = en ? node.dataset.en : node.dataset.id;
  });
  $("url").placeholder = t(
    "Tempel tautan video YouTube di sini",
    "Paste a YouTube video link here",
  );
  $("health").textContent = engine?.error || t("Mesin lokal", "Local engine");
  $("health").classList.toggle("fail", !!engine?.error);
  if (media) {
    labels();
    drawList();
    configure();
  }
  if (!$("jobs").hidden) showJobs();
}
$("lang").onclick = () => {
  en = !en;
  localStorage.setItem("lang", en ? "en" : "id");
  translate();
};

// Each suggestion becomes an editable, exact export interval.
function load(info, segments = []) {
  player.pause();
  stopAtEnd = false;
  if (media?.file) URL.revokeObjectURL(media.src);
  media = info;
  $("srtUpload").value = "";
  $("subtitle_source").value = info.id ? "auto" : "whisper";
  for (const option of $("subtitle_source").options)
    option.disabled = !info.id && ["auto", "youtube"].includes(option.value);
  active = 0;
  const youtube = !!media.id;
  $("yt").hidden = !youtube;
  $("watch").hidden = !youtube;
  $("yt").replaceChildren();
  $("stage").classList.toggle("demo", !!info.demo);
  $("compare").setAttribute("aria-pressed", "false");
  document.querySelector(".caption").hidden = false;
  $("bigplay").hidden = false;
  player.hidden = youtube;
  $("play").hidden =
    $("mute").hidden =
    $("back").hidden =
    $("forward").hidden =
    $("full").hidden =
      youtube;
  $("title").textContent = [info.title, info.uploader].filter(Boolean).join(" · ");
  $("total").textContent = time(info.duration);
  $("subtitle").disabled = $("normalize").disabled = !!info.demo;
  if (info.demo) $("subtitle").checked = $("normalize").checked = false;
  if (youtube) {
    const img = element("img");
    img.alt = "";
    img.onerror = () => {
      if (!img.src.endsWith("hqdefault.jpg")) img.src = info.thumbnail;
      else img.style.display = "none";
    };
    img.src = "https://i.ytimg.com/vi/" + info.id + "/maxresdefault.jpg";
    $("yt").append(img);
  } else {
    player.src = info.src;
  }
  clips = segments.map((seg) => ({
    ...seg,
    start: round(seg.start),
    end: round(Math.min(info.duration, seg.start + seg.duration)),
    selected: true,
  }));
  if (!clips.length) clips.push({ start: 0, end: Math.min(info.duration, 30), selected: true });
  const bars = $("bars");
  bars.replaceChildren();
  for (const point of info.heatmap) {
    const bar = element("i");
    bar.style.height = Math.max(4, point.score * 100) + "%";
    bar.style.flexGrow = point.end - point.start;
    bar.dataset.center = (point.start + point.end) / 2;
    bars.append(bar);
  }
  $("ticks").replaceChildren(
    ...Array.from({ length: 6 }, (_, i) => element("span", time((i * info.duration) / 5))),
  );
  labels();
  focusClip(0);
  configure();
}
function labels() {
  $("badge").textContent = media.demo ? "Demo" : media.id ? "YouTube" : t("Lokal", "Local");
  $("chartTitle").textContent = media.heatmap.length ? "Heatmap" : "Timeline";
  $("hint").textContent = media.demo
    ? t("Data simulasi", "Simulated data")
    : media.heatmap.length
      ? "Most Replayed"
      : media.chapters?.length
        ? t("Dari chapter", "From chapters")
        : t("Potong manual", "Manual trim");
}
function position(n) {
  $("position").textContent = time(n);
  $("cursor").style.left = pct(n);
}
function seek(n) {
  stopAtEnd = false;
  if (!media.id) player.currentTime = n;
  position(n);
}
function resetPreview() {
  if (media.id) {
    $("yt").querySelector("iframe")?.remove();
    $("yt").querySelector("img").hidden = false;
    $("bigplay").hidden = false;
    document.querySelector(".caption").hidden = false;
  }
}
function focusClip(index) {
  player.pause();
  active = index;
  resetPreview();
  seek(current().start);
  drawRange();
  drawList();
}
function drawRange() {
  const { start, end } = current();
  if (media.id) $("watch").href = media.webpage_url + "?t=" + Math.floor(start);
  $("range").style.left = pct(start);
  $("range").style.width = pct(end - start);
  for (const [id, n] of [
    ["inPoint", start],
    ["outPoint", end],
  ]) {
    const handle = $(id);
    handle.style.left = pct(n);
    handle.setAttribute("aria-valuenow", n);
    handle.setAttribute("aria-valuemax", media.duration);
    handle.setAttribute("aria-valuetext", time(n, true));
  }
  for (const bar of $("bars").children) {
    bar.classList.toggle("lit", bar.dataset.center >= start && bar.dataset.center <= end);
  }
  $("start").value = time(start, true);
  $("end").value = time(end, true);
  $("duration").textContent = time(end - start, true);
}
function peakFor(clip) {
  if (media.demo) return null;
  let peak = null;
  for (const point of media.heatmap) {
    const center = (point.start + point.end) / 2;
    if (center >= clip.start && center < clip.end && (!peak || point.score > peak.score))
      peak = { center, score: point.score };
  }
  return peak;
}
function suggestedTitle(clip, i) {
  const peak = peakFor(clip);
  const at = peak?.center ?? (clip.start + clip.end) / 2;
  const chapter = media.chapters?.find((c) => c.start <= at && at < c.end);
  if (clip.title) return clip.title;
  if (chapter?.title && chapter.start >= clip.start) return chapter.title;
  if (clip.detail?.title) return clip.detail.title;
  if (chapter?.title) return chapter.title;
  if (peak) return t("Bagian sekitar ", "Around ") + time(peak.center);
  return media.demo ? media.title : t("Klip ", "Clip ") + (i + 1);
}
function clipName(clip) {
  return (clip.customTitle || suggestedTitle(clip, clips.indexOf(clip))).slice(0, 120);
}
let detailTimer;
function queueDetails() {
  clearTimeout(detailTimer);
  if (!media.id || !(media.original_captions?.length || media.manual_captions?.length)) return;
  const missing = clips.filter((clip) => !clip.detail);
  if (!missing.length) return;
  const source = media;
  detailTimer = setTimeout(async () => {
    const requests = missing.map((clip) => {
      const detail = { loading: true };
      clip.detail = detail;
      return { clip, detail, start: clip.start, end: clip.end };
    });
    let details;
    try {
      ({ details } = await api("clip-details", {
        url: source.url,
        segments: requests.map(({ start, end }) => ({ start, end })),
      }));
    } catch {
      // Descriptions are optional. Keep the heatmap and all edits usable.
      details = [];
    }
    if (media !== source) return;
    requests.forEach(({ clip, detail }, i) => {
      if (clip.detail === detail) clip.detail = details[i] || {};
    });
    drawList();
  }, 350);
}
function clipTool(name, label, action) {
  const button = element("button", null, "clipTool");
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(
    $("clipTools")
      .content.querySelector("." + name)
      .cloneNode(true),
  );
  button.onclick = action;
  return button;
}
function rename(clip, i) {
  const field = $("clipTitle");
  field.value = clipName(clip);
  $("renameClip").querySelector("form").onsubmit = (event) => {
    event.preventDefault();
    clip.customTitle = field.value.trim();
    $("renameClip").close();
    drawList();
    $("clips").children[i]?.querySelector(".clipTool")?.focus({ preventScroll: true });
  };
  $("renameClip").showModal();
  field.select();
}
$("cancelTitle").onclick = () => $("renameClip").close();

function drawList() {
  const hasTrack = media.id && (media.original_captions?.length || media.manual_captions?.length);
  const pending = hasTrack && clips.some((c) => !c.detail || c.detail.loading);
  const hasDetails = clips.some((c) => c.detail?.title);
  $("scoreHint").hidden = media.demo || !media.heatmap.length;
  $("listStatus").hidden = !media.id;
  $("listStatus").textContent = pending
    ? t("Membaca subtitle untuk judul klip\u2026", "Reading captions for clip titles\u2026")
    : hasDetails
      ? t(
          "Judul dari chapter atau subtitle. Klik pensil untuk mengedit.",
          "Titles from chapters or captions. Use the pencil to rename.",
        )
      : media.chapters?.length
        ? t("Judul dari chapter video.", "Titles from video chapters.")
        : t(
            "Belum ada usulan judul. Klik pensil untuk memberi judul.",
            "No suggested titles. Use the pencil to add one.",
          );
  queueDetails();
  $("count").textContent = checked().length + " / " + clips.length;
  $("all").textContent =
    checked().length === clips.length
      ? t("Batal pilih", "Deselect all")
      : t("Pilih semua", "Select all");
  $("clips").replaceChildren(
    ...clips.map((clip, i) => {
      const row = element("div", null, "clip" + (active === i ? " active" : ""));
      const box = element("input");
      box.type = "checkbox";
      box.checked = clip.selected;
      box.setAttribute("aria-label", t("Pilih", "Select") + " " + (i + 1) + " · " + clipName(clip));
      box.onchange = () => {
        clip.selected = box.checked;
        drawList();
      };
      const name = clipName(clip);
      const btn = element("button", null, "clipInfo");
      btn.setAttribute("aria-current", String(active === i));
      const duration = +round(clip.end - clip.start).toFixed(2);
      const timing = element(
        "span",
        time(clip.start, true) + " \u2013 " + time(clip.end, true),
        "clipTime",
      );
      timing.prepend(element("b", "#" + (i + 1)));
      timing.append(element("span", duration + t(" dtk", "s")));
      btn.append(element("strong", name), timing);
      if (clip.detail?.excerpt)
        btn.append(element("span", "\u201c" + clip.detail.excerpt + "\u201d", "clipQuote"));
      btn.onclick = () => focusClip(i);
      row.append(box, btn);
      const score = clip.score ?? peakFor(clip)?.score;
      if (score != null) {
        const value = Math.round(score * 100);
        const rating = element("div", null, "score");
        rating.setAttribute("aria-describedby", "scoreHint");
        const number = element("strong", value);
        number.append(element("span", "/100"));
        const meter = element("span", null, "scoreBar");
        meter.style.setProperty("--value", value + "%");
        rating.append(element("span", t("Putar ulang", "Replay")), number, meter);
        row.append(rating);
      }
      const tools = element("div", null, "clipTools");
      tools.append(
        clipTool("pencil", t("Ubah judul", "Rename") + " \u00b7 " + name, () => rename(clip, i)),
      );
      if (clips.length > 1)
        tools.append(
          clipTool("x", t("Hapus", "Remove") + " \u00b7 " + name, () => {
            clips.splice(i, 1);
            focusClip(active > i ? active - 1 : Math.min(active, clips.length - 1));
          }),
        );
      row.append(tools);
      return row;
    }),
  );
  $("add").disabled = clips.length >= 30;
  summary();
}
$("all").onclick = () => {
  const value = checked().length !== clips.length;
  clips.forEach((c) => (c.selected = value));
  drawList();
};
$("add").onclick = () => {
  const start = current().end + 1 <= media.duration ? current().end : 0;
  clips.push({ start, end: round(Math.min(media.duration, start + 15)), selected: true });
  focusClip(clips.length - 1);
};
function edit(start, end) {
  player.pause();
  resetPreview();
  Object.assign(current(), {
    start: round(start),
    end: round(end),
    selected: true,
    score: null,
    title: null,
    detail: null,
  });
  drawRange();
  seek(current().start);
}
function applyTimes(event) {
  let start = parseTime($("start").value);
  let end = parseTime($("end").value);
  // Moving either boundary past the other relocates the selection.
  if (start >= end) {
    const length = current().end - current().start;
    if (event.target.id === "start") end = Math.min(media.duration, start + length);
    else start = Math.max(0, end - length);
  }
  if (!(start >= 0 && end <= media.duration + 0.001 && end - start >= 0.99999)) {
    notify(
      t(
        "Pilih minimal 1 detik di dalam video. Pakai detik atau MM:SS.",
        "Choose at least 1 second within the video. Use seconds or MM:SS.",
      ),
    );
    drawRange();
    return;
  }
  notify();
  edit(start, end);
  drawList();
}
for (const input of [$("start"), $("end")]) {
  input.onchange = applyTimes;
  input.onkeydown = (e) => {
    if (e.key === "Enter") input.blur();
  };
}
function moveHandle(id, n) {
  const { start, end } = current();
  if (id === "inPoint") edit(clamp(n, 0, end - 1), end);
  else edit(start, clamp(n, start + 1, media.duration));
}
for (const id of ["inPoint", "outPoint"]) {
  $(id).onkeydown = (e) => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    moveHandle(
      id,
      (id === "inPoint" ? current().start : current().end) +
        (e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? 1 : 0.1),
    );
    drawList();
  };
}
const track = $("track");
track.onpointerdown = (event) => {
  if (event.button !== 0) return;
  const id = event.target.id;
  const rect = track.getBoundingClientRect();
  const value = (e) => clamp((e.clientX - rect.left) / rect.width, 0, 1) * media.duration;
  const { start, end } = current();
  const origin = value(event);
  track.setPointerCapture(event.pointerId);
  track.onpointermove = (e) => {
    if (id === "inPoint" || id === "outPoint") moveHandle(id, value(e));
    else {
      const next = clamp(
        (id === "range" ? start - origin : -(end - start) / 2) + value(e),
        0,
        media.duration - (end - start),
      );
      edit(next, next + end - start);
    }
  };
  if (id !== "range" && !event.target.classList.contains("handle")) track.onpointermove(event);
  track.onlostpointercapture = () => {
    track.onpointermove = null;
    drawList();
  };
};

async function togglePlay() {
  const { start, end } = current();
  if (media.id) {
    const frame = element("iframe");
    frame.src =
      "https://www.youtube-nocookie.com/embed/" +
      media.id +
      "?autoplay=1&start=" +
      Math.floor(start) +
      "&end=" +
      Math.ceil(end);
    frame.allow = "autoplay; fullscreen";
    frame.title = media.title;
    $("yt").querySelector("img").hidden = true;
    $("yt").append(frame);
    $("bigplay").hidden = document.querySelector(".caption").hidden = true;
  } else if (player.paused) {
    if (player.currentTime < start || player.currentTime >= end - 0.05) seek(start);
    stopAtEnd = true;
    try {
      await player.play();
    } catch (e) {
      notify(e.message);
    }
  } else player.pause();
}
player.ontimeupdate = () => {
  if (media.id) return;
  if (stopAtEnd && player.currentTime >= current().end) {
    player.pause();
    seek(current().end);
  }
  position(player.currentTime);
};
player.onplay = player.onpause = () => {
  $("bigplay").hidden = !player.paused;
  $("play").classList.toggle("active", !player.paused);
  redraw();
};
$("bigplay").onclick = $("play").onclick = player.onclick = togglePlay;
$("back").onclick = () => {
  player.pause();
  seek(current().start);
};
$("forward").onclick = () => {
  player.pause();
  seek(current().end);
};
$("mute").onclick = () => {
  player.muted = !player.muted;
  $("mute").classList.toggle("active", player.muted);
};
$("full").onclick = () => player.requestFullscreen?.() ?? player.webkitEnterFullscreen?.();

// Draw source framing at preview resolution, independent of the final encode.
const canvas = $("framed");
let animation;
function redraw() {
  cancelAnimationFrame(animation);
  if (canvas.hidden || player.readyState < 2) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width,
    h = canvas.height;
  const sw = player.videoWidth,
    sh = player.videoHeight;
  const fit = Math.min(w / sw, h / sh),
    cover = Math.max(w / sw, h / sh);
  const mode = $("crop").value;
  function centered(scale) {
    ctx.drawImage(player, (w - sw * scale) / 2, (h - sh * scale) / 2, sw * scale, sh * scale);
  }
  ctx.fillStyle = "black";
  ctx.fillRect(0, 0, w, h);
  if (mode === "blur") {
    ctx.filter = "blur(10px) brightness(75%)";
    centered(cover * 1.12);
    ctx.filter = "none";
  }
  centered(["fit", "blur"].includes(mode) ? fit : cover);
  if (mode.startsWith("split")) {
    const height = Math.floor(h / 8) * 2;
    ctx.drawImage(
      player,
      mode === "split_left" ? 0 : sw - w / cover,
      sh - height / cover,
      w / cover,
      height / cover,
      0,
      h - height,
      w,
      height,
    );
  }
  if (!player.paused) animation = requestAnimationFrame(redraw);
}
player.onloadeddata = player.onseeked = redraw;
$("compare").onclick = () => {
  $("compare").setAttribute("aria-pressed", String(canvas.hidden));
  configure();
};
canvas.onclick = togglePlay;
document.addEventListener("keydown", (e) => {
  if (
    e.code === "Space" &&
    e.target === document.body &&
    !$("editor").hidden &&
    !$("modal").open &&
    !$("yt").querySelector("iframe")
  ) {
    e.preventDefault();
    togglePlay();
  }
});

function sourceChanged() {
  $("scanopts").hidden = !$("url").value.trim();
  summary();
}
$("url").oninput = sourceChanged;
$("paste").onclick = async () => {
  try {
    $("url").value = await navigator.clipboard.readText();
    sourceChanged();
  } catch {
    $("url").focus();
    notify(t("Tempel tautan langsung ke kolom YouTube.", "Paste directly into the YouTube field."));
  }
};
$("source").onsubmit = async (e) => {
  e.preventDefault();
  if (busy) return;
  notify();
  busy = true;
  const url = $("url").value.trim();
  $("scan").querySelector("span").textContent = t("Menganalisis…", "Analyzing…");
  summary();
  try {
    const data = await api("scan", {
      url,
      padding: $("padding").value,
      max_clips: $("max_clips").value,
    });
    load({ ...data.preview, url }, data.segments);
    if (!data.segments.length)
      notify(
        t(
          "Tidak ada rekomendasi. Geser batas klip untuk memilih waktu.",
          "No suggestions. Drag the clip handles to trim manually.",
        ),
      );
  } catch (err) {
    notify(err.message);
  } finally {
    busy = false;
    translate();
  }
};
$("upload").onclick = () => $("file").click();
$("file").onchange = () => {
  const file = $("file").files[0];
  if (!file) return;
  $("file").value = "";
  if (file.size >= 2 * 1024 ** 3)
    return notify(t("File harus di bawah 2 GB.", "File must be under 2 GB."));
  const src = URL.createObjectURL(file);
  const video = element("video");
  busy = true;
  summary();
  const fail = () => {
    URL.revokeObjectURL(src);
    busy = false;
    summary();
    notify(
      t(
        "Video tidak bisa diputar atau terlalu pendek. Coba MP4 H.264, minimal 1 detik.",
        "Cannot preview. Try H.264 MP4, at least 1 second.",
      ),
    );
  };
  video.onerror = fail;
  video.preload = "metadata";
  video.onloadedmetadata = () => {
    if (!Number.isFinite(video.duration) || video.duration < 1 || !video.videoWidth) return fail();
    notify();
    busy = false;
    $("url").value = "";
    load({ file, src, title: file.name, duration: round(video.duration), heatmap: [] });
    sourceChanged();
  };
  video.src = src;
};

function summary() {
  const n = checked().length;
  const reviewed = checked().filter((clip) => clip.review);
  const changed = reviewed.some((clip) => clip.review.key !== reviewKey(clip));
  $("editStatus").hidden = !reviewed.length;
  $("editStatus").textContent = changed
    ? t(
        "Rentang atau sumber berubah. Koreksi lama tidak dipakai untuk klip yang berubah.",
        "Range or source changed. Previous edits won't apply to changed clips.",
      )
    : t(
        "Koreksi aktif untuk " + reviewed.length + " klip.",
        "Edits applied to " + reviewed.length + " clip(s).",
      );
  const typed = $("url").value.trim();
  const stale = typed && typed !== media.url;
  const needModel =
    $("subtitle").checked && $("subtitle_source").value === "whisper" && engine && !engine.whisper;
  $("export").disabled = !!(uploading || busy || stale || !n || engine?.error || needModel);
  $("scan").disabled = $("upload").disabled = $("url").disabled = $("paste").disabled = busy;
  $("export").querySelector("span").textContent = uploading
    ? t("Menyiapkan…", "Preparing…")
    : t("Ekspor " + n + " klip", "Export " + n + (n === 1 ? " clip" : " clips"));
  $("note").textContent =
    engine?.error ||
    (stale
      ? t("Analisis tautan baru dulu.", "Analyze the new link first.")
      : needModel
        ? t("Instal requirements-subtitles.txt", "Install requirements-subtitles.txt")
        : media.demo
          ? t("Video demo tanpa suara", "Silent demo video")
          : t("Tersimpan di folder clips/", "Saved in clips/"));
}
function configure() {
  const ratio = $("config").elements.ratio.value;
  const original = ratio === "original";
  const crop = $("crop");
  for (const item of crop.options)
    item.disabled =
      (item.value.startsWith("split") || item.value === "speaker") && ratio === "16:9";
  crop.value = preferredCrop ?? (media.demo ? "default" : "speaker");
  if (original || crop.selectedOptions[0].disabled) crop.value = "default";
  $("trackingHint").hidden = crop.value !== "speaker";
  $("resolution").disabled = crop.disabled = original;
  const s = Number($("resolution").value);
  const [a, b] = ratio.split(":").map(Number);
  $("compare").hidden = original || !!media.id || crop.value === "speaker";
  canvas.hidden = $("compare").hidden || $("compare").getAttribute("aria-pressed") !== "true";
  $("stage").classList.toggle("framed", !canvas.hidden);
  if (!canvas.hidden) {
    canvas.width = (360 * a) / Math.min(a, b);
    canvas.height = (360 * b) / Math.min(a, b);
    redraw();
  }
  $("size").textContent = original
    ? t("Ukuran asli", "Original size")
    : [a, b].map((n) => (s * n) / Math.min(a, b)).join(" × ") + " px";
  $("platform").textContent = {
    "9:16": "Shorts, Reels, TikTok",
    "4:5": "Instagram Feed",
    "1:1": t("Persegi", "Square"),
    "16:9": "YouTube",
    original: t("Ikuti video sumber", "Match source"),
  }[ratio];
  $("subsettings").hidden = !$("subtitle").checked;
  const source = $("subtitle_source").value;
  const srt = source === "srt";
  $("srtFile").hidden = !srt;
  $("srtUpload").required = srt && $("subtitle").checked;
  $("languageLabel").hidden = srt;
  $("modelLabel").hidden = $("whisperHelp").hidden = srt || source === "youtube";
  $("reviewCaptions").hidden = source === "whisper";
  $("transcriptNote").textContent = {
    auto: t(
      "Pakai subtitle YouTube sesuai bahasa. Jika tidak tersedia, gunakan Whisper.",
      "Use matching YouTube captions, then Whisper if unavailable.",
    ),
    youtube: t(
      "Hanya trek bahasa yang dipilih, tanpa terjemahan otomatis.",
      "Matching tracks only, without automatic translation.",
    ),
    whisper: t("Audio ditranskrip di PC saat ekspor.", "Audio is transcribed locally at export."),
    srt: t("Teks dipotong mengikuti batas tiap klip.", "Cues are trimmed to each clip."),
  }[source];
  $("custom").hidden = $("font").value !== "custom";
  const sample = $("typeSample");
  sample.hidden = !$("custom").hidden;
  sample.dataset.style = $("subtitle_style").value;
  sample.dataset.position = $("subtitle_location").value;
  sample.style.fontFamily = '"' + $("font").value + '", sans-serif';
  sample.style.fontSize = { small: "18px", medium: "22px", large: "26px" }[
    $("subtitle_size").value
  ];
  $("subtitle_font").required = !$("custom").hidden && $("subtitle").checked;
  summary();
}
$("config").onchange = (event) => {
  if (event.target.id === "crop") preferredCrop = event.target.value;
  configure();
};
function reviewKey(clip) {
  const file = $("srtUpload").files[0];
  return JSON.stringify([
    clip.start,
    clip.end,
    $("subtitle_source").value,
    $("language").value,
    file?.name,
    file?.lastModified,
  ]);
}
async function transcriptInput(selection) {
  const enabled = $("subtitle").checked;
  const source = $("subtitle_source").value;
  const data = {
    url: media.url,
    subtitle: enabled,
    subtitle_source: source,
    language: $("language").value,
    vocabulary: $("vocabulary").value.trim(),
    segments: selection.map((clip) => {
      const segment = { start: clip.start, end: clip.end, title: clipName(clip) };
      if (enabled && clip.review?.key === reviewKey(clip)) segment.caption_edits = clip.review.rows;
      return segment;
    }),
  };
  if (enabled && source === "srt") {
    const file = $("srtUpload").files[0];
    if (!file || file.size > 2000000)
      throw Error(t("Pilih SRT hingga 2 MB.", "Choose an SRT up to 2 MB."));
    data.subtitle_srt = await file.text();
  }
  return data;
}
$("cancelReview").onclick = () => $("review").close();
$("reviewCaptions").onclick = async () => {
  const selection = checked();
  const keys = selection.map(reviewKey);
  const button = $("reviewCaptions");
  notify();
  button.disabled = true;
  button.textContent = t("Memuat transkrip…", "Loading transcript…");
  try {
    if (!selection.length) throw Error(t("Pilih klip dulu.", "Select a clip first."));
    const data = await api("transcript", await transcriptInput(selection));
    if (
      selection.length !== checked().length ||
      selection.some((clip, i) => checked()[i] !== clip || reviewKey(clip) !== keys[i])
    )
      return;
    const list = $("cueList");
    list.replaceChildren();
    $("reviewSource").textContent = data.source;
    const drafts = data.clips.map((rows, i) => {
      const clip = selection[i];
      const previous = clip.review?.key === keys[i] ? clip.review.rows : [];
      list.append(
        element(
          "h3",
          t("Klip ", "Clip ") +
            (clips.indexOf(clip) + 1) +
            " · " +
            time(clip.start) +
            " – " +
            time(clip.end),
        ),
      );
      if (!rows.length)
        list.append(
          element("p", t("Tidak ada teks di rentang ini.", "No captions in this range.")),
        );
      return rows.map(({ start, text }, j) => {
        const row = element("label");
        const input = element("textarea");
        input.maxLength = 800;
        input.rows = 2;
        input.value =
          previous[j]?.original === text && previous[j].start === start ? previous[j].text : text;
        row.append(element("span", time(start, true)), input);
        list.append(row);
        return { input, start, original: text };
      });
    });
    $("saveReview").onclick = () => {
      drafts.forEach((group, i) => {
        const rows = group.map(({ input, start, original }) => ({
          start,
          original,
          text: input.value.trim(),
        }));
        selection[i].review = rows.some((r) => r.original !== r.text)
          ? { key: keys[i], rows }
          : null;
      });
      $("review").close();
      summary();
    };
    $("review").showModal();
    list.scrollTop = 0;
  } catch (err) {
    notify(err.message);
  } finally {
    button.disabled = false;
    button.textContent = t("Periksa transkrip", "Review transcript");
  }
};
$("config").onsubmit = async (e) => {
  e.preventDefault();
  if ($("export").disabled) return;
  notify();
  const data = {
    ratio: $("config").elements.ratio.value,
    subtitle: $("subtitle").checked,
    normalize: $("normalize").checked,
    subtitle_font: !$("subtitle").checked
      ? "Arial"
      : $("custom").hidden
        ? $("font").value
        : $("subtitle_font").value.trim() || "Arial",
    subtitle_fontsdir:
      $("custom").hidden || !$("subtitle").checked ? "fonts" : $("subtitle_fontsdir").value,
    demo: !!media.demo,
    url: media.url,
  };
  try {
    Object.assign(data, await transcriptInput(checked()));
  } catch (err) {
    notify(err.message);
    return;
  }
  for (const id of [
    "crop",
    "resolution",
    "language",
    "whisper_model",
    "subtitle_location",
    "subtitle_style",
    "subtitle_size",
    "download_mode",
  ])
    data[id] = $(id).value;
  let payload = data;
  if (media.file) {
    payload = new FormData();
    payload.append("video", media.file);
    payload.append("settings", JSON.stringify(data));
  }
  uploading = true;
  summary();
  try {
    await api("clip", payload);
    view(true);
  } catch (err) {
    notify(err.message);
  } finally {
    uploading = false;
    summary();
  }
};

let requestId = 0;
async function refresh() {
  const id = ++requestId;
  clearTimeout(timer);
  try {
    const data = await api("jobs");
    if (id !== requestId) return;
    $("historyError").hidden = true;
    jobs = data.jobs;
    const running = jobs.some((job) => !job.finished_at);
    $("pending").hidden = !running;
    if (!$("jobs").hidden) showJobs();
    if (running) timer = setTimeout(refresh, 1200);
  } catch (err) {
    if (id !== requestId) return;
    $("historyError").hidden = false;
    $("historyError").textContent = err.message;
    if (!$("jobs").hidden) timer = setTimeout(refresh, 4000);
  }
}
function view(history) {
  window.history.replaceState(null, "", history ? "#exports" : location.pathname + location.search);
  if (!history) pausePreviews();
  $("editor").hidden = history;
  $("jobs").hidden = !history;
  $("studio").setAttribute("aria-pressed", !history);
  $("history").setAttribute("aria-pressed", history);
  if (history) {
    player.pause();
    resetPreview();
    refresh();
  }
  window.scrollTo(0, 0);
}
$("studio").onclick = $("return").onclick = () => view(false);
$("history").onclick = () => view(true);
window.addEventListener("hashchange", () => view(location.hash === "#exports"));
function pausePreviews(except) {
  for (const video of $("results").querySelectorAll("video")) {
    if (video !== except && !video.paused) video.pause();
  }
}

let expandedPreview;
$("close").onclick = () => $("modal").close();
$("modal").onclose = () => {
  const output = $("output");
  output.pause();
  if (expandedPreview?.currentSrc && output.readyState >= 1)
    expandedPreview.currentTime = output.currentTime;
  expandedPreview = null;
  output.removeAttribute("src");
  output.load();
};
function playbackError() {
  return t(
    "Video tidak bisa diputar di sini. Coba unduh MP4.",
    "Unable to play this preview. Try downloading the MP4.",
  );
}

function createResult(base, file) {
  const row = $("resultTemplate").content.firstElementChild.cloneNode(true);
  const video = row.querySelector("video");
  const cover = row.querySelector(".previewCover");
  const src = base + file.name;
  row.style.setProperty("--aspect", file.width / file.height);
  const poster = new Image();
  poster.alt = "";
  poster.loading = "lazy";
  poster.decoding = "async";
  poster.onerror = () => {
    poster.hidden = true;
  };
  poster.src = src + "/poster.jpg";
  cover.prepend(poster);
  cover.querySelector("b").textContent = time(file.duration);
  video.onplay = () => pausePreviews(video);
  video.onerror = () => {
    video.hidden = true;
    cover.hidden = false;
    row.querySelector(".error").hidden = false;
  };
  cover.onclick = () => {
    pausePreviews(video);
    row.querySelector(".error").hidden = true;
    video.src = src + "?preview=1";
    video.hidden = false;
    cover.hidden = true;
    video.focus({ preventScroll: true });
    video.play().catch(() => {
      if (video.error) video.onerror();
    });
  };
  return row;
}

function labelResult(row, base, file) {
  const video = row.querySelector("video");
  const name = file.title || file.name;
  const playLabel = t("Putar", "Play") + " · " + name;
  video.setAttribute("aria-label", playLabel);
  row.querySelector(".previewCover").setAttribute("aria-label", playLabel);
  const info = row.querySelector(".resultInfo");
  const meta = [
    file.title && file.name,
    file.width + "×" + file.height,
    (file.size / 1048576).toFixed(2) + " MB",
  ];
  info.replaceChildren(
    element("h3", name),
    element("div", meta.filter(Boolean).join(" · "), "meta"),
  );
  if (Number.isFinite(file.start) && Number.isFinite(file.end))
    info.append(
      element(
        "p",
        t("Sumber", "Source") + " · " + time(file.start, true) + " – " + time(file.end, true),
      ),
    );
  if (file.caption_source) info.append(element("p", "Subtitle · " + file.caption_source));
  const stats = file.tracking;
  if (stats) {
    const summary = stats.face_samples
      ? t(
          `Wajah terlihat di ${stats.face_samples}/${stats.samples} sampel · ${stats.switches} perubahan bingkai`,
          `Faces in ${stats.face_samples}/${stats.samples} samples · ${stats.switches} framing changes`,
        )
      : t("Tanpa wajah terdeteksi · Potong tengah", "No face detected · Center crop");
    info.append(element("p", "YuNet · " + summary));
  }
  const actions = element("div", null, "actions");
  const expand = element("button", t("Perbesar", "Expand"));
  expand.prepend($("full").querySelector("svg").cloneNode(true));
  expand.onclick = () => {
    pausePreviews();
    expandedPreview = video;
    $("filename").textContent = name;
    const output = $("output");
    $("playError").hidden = true;
    output.onerror = () => {
      $("playError").textContent = playbackError();
      $("playError").hidden = false;
    };
    output.src = base + file.name + "?preview=1";
    if (video.currentTime && !video.ended) output.currentTime = video.currentTime;
    $("modal").showModal();
    output.play().catch(() => {
      if (output.error) output.onerror();
    });
  };
  actions.append(expand);
  for (const filename of [file.name, file.srt].filter(Boolean)) {
    const link = element("a", filename === file.srt ? "SRT" : t("Unduh MP4", "Download MP4"));
    link.href = base + filename;
    link.download = filename;
    actions.append(link);
  }
  const error = element("p", playbackError(), "error");
  error.hidden = !video.error;
  error.setAttribute("role", "alert");
  info.append(actions, error);
}

function showJobs() {
  const status = {
    queued: t("Mengantre", "Queued"),
    running: t("Memproses", "Processing"),
    done: t("Selesai", "Completed"),
    partial: t("Sebagian gagal", "Partially failed"),
    error: t("Gagal", "Failed"),
    probe: t("Membaca video", "Reading video"),
    tracking: t("Melacak pembicara · YuNet", "Tracking speaker · YuNet"),
    render: t("Merender", "Rendering"),
    verify: t("Memeriksa", "Verifying"),
    download: t("Mengunduh", "Downloading"),
    subtitle_model_load: t("Memuat Whisper", "Loading Whisper"),
    subtitle_source: t("Membaca subtitle sumber", "Reading source captions"),
    subtitle_transcribe: t("Membuat subtitle", "Transcribing"),
  };
  if (!jobs.length) {
    $("results").replaceChildren(
      element(
        "p",
        t(
          "Belum ada ekspor. Pilih klip di Studio untuk mulai.",
          "No exports yet. Select clips in Studio to begin.",
        ),
        "panel job",
      ),
    );
    return;
  }
  // A running batch publishes completed files one at a time. Keep playing
  // video nodes attached when progress changes or other jobs appear.
  const results = $("results");
  const ids = new Set(jobs.map((job) => job.id));
  for (const node of [...results.children]) if (!ids.has(node.dataset.job)) node.remove();
  jobs.forEach((job, index) => {
    let card = results.children[index];
    if (card?.dataset.job !== job.id) {
      card = element("article", null, "panel job");
      card.dataset.job = job.id;
      card.append(element("div", null, "jobInfo"), element("div", null, "jobFiles"));
      results.insertBefore(card, results.children[index] || null);
    }
    const info = card.querySelector(".jobInfo");
    const header = element("div", null, "line");
    header.append(
      element("h2", job.title),
      element("strong", status[job.stage || job.status] + " · " + job.success + "/" + job.total),
    );
    info.replaceChildren(
      header,
      element(
        "p",
        job.ratio + " · " + new Date(job.created_at).toLocaleString(en ? "en-US" : "id-ID"),
      ),
    );
    if (!job.finished_at) {
      const progress = element("progress");
      if (job.total && job.done) {
        progress.max = job.total;
        progress.value = job.done;
      }
      info.append(progress);
    }
    if (job.error || job.logs.length)
      info.append(element("div", job.logs.join("\n") || job.error, "error"));
    const files = card.querySelector(".jobFiles");
    const base = "/clips/" + job.id + "/";
    job.outputs.forEach((file, i) => {
      let row = files.children[i];
      if (!row) {
        row = createResult(base, file);
        files.append(row);
      }
      if (row.lang !== document.documentElement.lang) {
        row.lang = document.documentElement.lang;
        labelResult(row, base, file);
      }
    });
  });
}

// Synthetic data is attached solely to the silent built-in example.
const demoPoints = Array.from({ length: 120 }, (_, i) => {
  const peak = (x, width) => Math.exp(-Math.pow((i - x) / width, 2));
  const score =
    (0.15 + 0.28 * peak(13, 7) + 0.82 * peak(48, 10) + 0.48 * peak(73, 7) + 0.61 * peak(98, 9)) *
    (0.78 + 0.2 * Math.cos(3 * i) + 0.1 * Math.sin(i));
  return { start: i / 4, end: (i + 1) / 4, score: Math.min(1, score) };
});
load(
  {
    demo: true,
    title: "Alpine Sunset",
    duration: 30,
    src: "/static/sample.mp4",
    heatmap: demoPoints,
  },
  [{ start: 8, duration: 8 }],
);
translate();
api("health")
  .then((result) => {
    engine = result;
    translate();
  })
  .catch((e) => notify(e.message));
if (location.hash === "#exports") view(true);
else refresh();
