const APP_BASE_URL = "http://127.0.0.1:8765";

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

function getSelectedOptions() {
  const fmt = document.getElementById("format-select").value;
  const resVal = document.getElementById("resolution-select").value;
  return {
    format: fmt,
    max_height: resVal ? parseInt(resVal, 10) : null,
  };
}

async function checkAppHealth() {
  const pill = document.getElementById("app-status");
  try {
    const res = await fetch(`${APP_BASE_URL}/health`, { method: "GET" });
    if (res.ok) {
      pill.textContent = "App Online";
      pill.className = "status-pill online";
      return true;
    }
  } catch (_) {}
  pill.textContent = "App Offline";
  pill.className = "status-pill offline";
  return false;
}

function scanDomForVideos() {
  const found = [];
  const title = document.title || "";
  let hasBlobOrEmptyVideo = false;

  document.querySelectorAll("video, video source").forEach((el) => {
    const src = el.currentSrc || el.src;
    if (src && src.startsWith("http")) {
      found.push({
        url: src,
        title,
        type: src.includes(".m3u8") ? "HLS (.m3u8)" : "HTML5 Video",
        size: "DOM Element",
        resolutions: "",
        source: "dom",
      });
    } else if (el.tagName === "VIDEO") {
      hasBlobOrEmptyVideo = true;
    }
  });

  if (found.length === 0 && hasBlobOrEmptyVideo && window.location.href.startsWith("http")) {
    found.push({
      url: window.location.href,
      title,
      type: "Page Video",
      size: "Best via App",
      resolutions: "",
      source: "page",
    });
  }
  return found;
}

async function loadMedia() {
  checkAppHealth();

  const formatSelect = document.getElementById("format-select");
  const resSelect = document.getElementById("resolution-select");
  formatSelect.addEventListener("change", () => {
    resSelect.disabled = formatSelect.value === "mp3";
  });

  const tab = await getActiveTab();
  if (!tab) return;

  const key = `tab_${tab.id}`;
  const stored = await chrome.storage.session.get(key);
  let items = stored[key] || [];

  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: scanDomForVideos,
    });
    const domItems = (results && results[0] && results[0].result) || [];
    for (const d of domItems) {
      if (!items.some((x) => x.url === d.url)) {
        items.push(d);
      }
    }
  } catch (_) {}

  renderList(items, tab.id);
}

async function markItemStatus(tabId, url, statusLabel) {
  const key = `tab_${tabId}`;
  const stored = await chrome.storage.session.get(key);
  const items = (stored[key] || []).map((i) =>
    i.url === url ? { ...i, doneStatus: statusLabel } : i
  );
  await chrome.storage.session.set({ [key]: items });
  renderList(items, tabId);
}

function renderList(items, tabId) {
  const listEl = document.getElementById("media-list");
  const statusEl = document.getElementById("status-text");
  const copyAllBtn = document.getElementById("copy-all-btn");
  const sendAllBtn = document.getElementById("send-all-btn");

  statusEl.textContent = `${items.length} media item(s) detected`;
  listEl.innerHTML = "";

  if (items.length === 0) {
    listEl.innerHTML =
      '<div class="empty-state">No downloadable videos detected yet. Play a video on the page to capture it.</div>';
    copyAllBtn.disabled = true;
    sendAllBtn.disabled = true;
    return;
  }

  copyAllBtn.disabled = false;
  sendAllBtn.disabled = false;

  copyAllBtn.onclick = async () => {
    const allUrls = items.map((i) => i.url).join("\n");
    await navigator.clipboard.writeText(allUrls);
    copyAllBtn.textContent = "Copied!";
    setTimeout(() => (copyAllBtn.textContent = "Copy All"), 1200);
  };

  sendAllBtn.onclick = async () => {
    const opts = getSelectedOptions();
    try {
      const res = await fetch(`${APP_BASE_URL}/enqueue`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          urls: items.map((i) => i.url),
          ...opts,
        }),
      });
      if (res.ok) {
        const updated = items.map((i) => ({ ...i, doneStatus: "Sent to App" }));
        await chrome.storage.session.set({ [`tab_${tabId}`]: updated });
        renderList(updated, tabId);
        return;
      }
      sendAllBtn.textContent = "Error";
    } catch (_) {
      sendAllBtn.textContent = "App Offline";
    }
    setTimeout(() => (sendAllBtn.textContent = "Send All"), 1500);
  };

  items.forEach((item) => {
    const card = document.createElement("div");
    card.className = "media-card";

    if (item.title) {
      const titleDiv = document.createElement("div");
      titleDiv.className = "media-title";
      titleDiv.textContent = item.title;
      titleDiv.title = item.title;
      card.appendChild(titleDiv);
    }

    const badges = document.createElement("div");
    badges.className = "badges";

    const typeBadge = document.createElement("span");
    typeBadge.className = "badge-type";
    typeBadge.textContent = item.type;
    badges.appendChild(typeBadge);

    if (item.resolutions) {
      const resBadge = document.createElement("span");
      resBadge.className = "badge-res";
      resBadge.textContent = item.resolutions;
      badges.appendChild(resBadge);
    }

    const sizeBadge = document.createElement("span");
    sizeBadge.className = "badge-size";
    sizeBadge.textContent = item.size;
    badges.appendChild(sizeBadge);

    if (item.doneStatus) {
      const doneBadge = document.createElement("span");
      doneBadge.className = "badge-done";
      doneBadge.textContent = item.doneStatus;
      badges.appendChild(doneBadge);
    }

    const urlDiv = document.createElement("div");
    urlDiv.className = "media-url";
    urlDiv.textContent = item.url;
    urlDiv.title = item.url;

    const actions = document.createElement("div");
    actions.className = "card-actions";

    const copyBtn = document.createElement("button");
    copyBtn.className = "btn-ghost";
    copyBtn.textContent = "Copy";
    copyBtn.onclick = async () => {
      await navigator.clipboard.writeText(item.url);
      copyBtn.textContent = "Copied!";
      setTimeout(() => (copyBtn.textContent = "Copy"), 1200);
    };
    actions.appendChild(copyBtn);

    const isDirectFile = !item.type.startsWith("HLS") && !item.type.startsWith("DASH");
    const dlBtn = document.createElement("button");
    dlBtn.className = "btn-secondary";
    dlBtn.textContent = "Download";
    dlBtn.onclick = async () => {
      if (isDirectFile) {
        chrome.downloads.download({ url: item.url, saveAs: true }, (downloadId) => {
          if (downloadId) {
            markItemStatus(tabId, item.url, "Downloaded");
          }
        });
      } else {
        const opts = getSelectedOptions();
        try {
          const res = await fetch(`${APP_BASE_URL}/enqueue`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: item.url, title: item.title || "", ...opts }),
          });
          if (res.ok) {
            await markItemStatus(tabId, item.url, "Sent to App");
            return;
          }
        } catch (_) {}
        chrome.downloads.download({ url: item.url, saveAs: true }, (downloadId) => {
          if (downloadId) {
            markItemStatus(tabId, item.url, "Downloaded");
          }
        });
      }
    };
    actions.appendChild(dlBtn);

    const sendBtn = document.createElement("button");
    sendBtn.className = "btn-primary";
    sendBtn.textContent = "Send to App";
    sendBtn.onclick = async () => {
      const opts = getSelectedOptions();
      try {
        const res = await fetch(`${APP_BASE_URL}/enqueue`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: item.url, title: item.title || "", ...opts }),
        });
        if (res.ok) {
          await markItemStatus(tabId, item.url, "Sent to App");
          return;
        }
        sendBtn.textContent = "Error";
      } catch (_) {
        sendBtn.textContent = "App Offline";
      }
      setTimeout(() => (sendBtn.textContent = "Send to App"), 1500);
    };
    actions.appendChild(sendBtn);

    card.appendChild(badges);
    card.appendChild(urlDiv);
    card.appendChild(actions);
    listEl.appendChild(card);
  });

  document.getElementById("clear-btn").onclick = async () => {
    await chrome.storage.session.set({ [`tab_${tabId}`]: [] });
    chrome.action.setBadgeText({ tabId, text: "" });
    renderList([], tabId);
  };
}

document.addEventListener("DOMContentLoaded", loadMedia);
