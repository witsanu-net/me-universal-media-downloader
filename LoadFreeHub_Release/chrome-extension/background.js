const MEDIA_EXT_RE = /\.(m3u8|mpd|mp4|webm|mov|m4v)(\?|$)/i;
const SEGMENT_IGNORE_RE = /\.(ts|m4s|key|vtt|srt|webmanifest|json|js|css)(\?|$)/i;
const APP_BRIDGE_URL = "http://127.0.0.1:8765/enqueue";

function classifyMedia(url, contentType = "") {
  const ct = contentType.toLowerCase();
  const path = url.split("?")[0].toLowerCase();

  if (ct.includes("mpegurl") || path.endsWith(".m3u8")) return "HLS (.m3u8)";
  if (ct.includes("dash+xml") || path.endsWith(".mpd")) return "DASH (.mpd)";
  if (ct.includes("video/mp4") || path.endsWith(".mp4") || path.endsWith(".m4v")) return "MP4";
  if (ct.includes("video/webm") || path.endsWith(".webm")) return "WEBM";
  if (ct.includes("video/quicktime") || path.endsWith(".mov")) return "MOV";
  if (ct.startsWith("video/")) return ct.replace("video/", "").toUpperCase();
  return null;
}

function formatBytes(bytes) {
  if (!bytes || isNaN(bytes) || bytes <= 0) return "Adaptive / Unknown";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let val = Number(bytes);
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(1)} ${units[idx]}`;
}

async function parseHlsResolutions(url) {
  try {
    const res = await fetch(url);
    if (!res.ok) return "";
    const text = await res.text();
    if (!text.includes("#EXT-X-STREAM-INF")) return "";
    const matches = [...text.matchAll(/RESOLUTION=\d+x(\d+)/g)];
    const heights = [...new Set(matches.map((m) => `${m[1]}p`))];
    return heights.slice(0, 4).join(", ");
  } catch (_) {
    return "";
  }
}

async function getTabMedia(tabId) {
  const key = `tab_${tabId}`;
  const data = await chrome.storage.session.get(key);
  return data[key] || [];
}

async function saveTabMedia(tabId, items) {
  // Sort: HLS/DASH/MP4 first
  const priority = (t) => (t.startsWith("HLS") ? 0 : t.startsWith("DASH") ? 1 : t === "MP4" ? 2 : 3);
  items.sort((a, b) => priority(a.type) - priority(b.type));

  const key = `tab_${tabId}`;
  await chrome.storage.session.set({ [key]: items });
  const count = items.length;
  chrome.action.setBadgeText({ tabId, text: count > 0 ? String(count) : "" });
  chrome.action.setBadgeBackgroundColor({ tabId, color: "#2563EB" });
}

chrome.webRequest.onHeadersReceived.addListener(
  async (details) => {
    if (details.tabId < 0) return;
    if (SEGMENT_IGNORE_RE.test(details.url)) return;

    const headers = details.responseHeaders || [];
    const ctHeader = headers.find((h) => h.name.toLowerCase() === "content-type");
    const clHeader = headers.find((h) => h.name.toLowerCase() === "content-length");

    const contentType = ctHeader ? ctHeader.value : "";
    const contentLength = clHeader ? parseInt(clHeader.value, 10) : 0;

    const mediaType = classifyMedia(details.url, contentType);
    if (!mediaType && !MEDIA_EXT_RE.test(details.url)) return;

    const items = await getTabMedia(details.tabId);
    if (items.some((item) => item.url === details.url)) return;

    let title = "";
    try {
      const tab = await chrome.tabs.get(details.tabId);
      title = tab.title || "";
    } catch (_) {}

    const resolutions = mediaType && mediaType.startsWith("HLS")
      ? await parseHlsResolutions(details.url)
      : "";

    items.push({
      url: details.url,
      title,
      type: mediaType || "VIDEO",
      size: formatBytes(contentLength),
      resolutions,
      source: "network",
    });

    await saveTabMedia(details.tabId, items);
  },
  { urls: ["<all_urls>"] },
  ["responseHeaders"]
);

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.session.remove(`tab_${tabId}`);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading" && changeInfo.url) {
    saveTabMedia(tabId, []);
  }
});

// Context Menu: Right-click any video or link to send to Desktop App
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "send-to-umd",
    title: "Send to Universal Media Downloader",
    contexts: ["video", "audio", "link", "page"],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "send-to-umd") return;
  const targetUrl = info.srcUrl || info.linkUrl || info.pageUrl || (tab && tab.url);
  if (!targetUrl) return;
  try {
    await fetch(APP_BRIDGE_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: targetUrl }),
    });
  } catch (_) {
    // Desktop app may be offline
  }
});
