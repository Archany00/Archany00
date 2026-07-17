const form = document.getElementById("url-form");
const input = document.getElementById("url-input");
const pasteBtn = document.getElementById("paste-btn");
const fetchBtn = document.getElementById("fetch-btn");
const errorMsg = document.getElementById("error-msg");
const result = document.getElementById("result");
const resultThumb = document.getElementById("result-thumb");
const resultTitle = document.getElementById("result-title");
const resultMeta = document.getElementById("result-meta");
const downloadStatus = document.getElementById("download-status");
const qualityButtons = document.querySelectorAll(".quality-btn");

let currentUrl = "";

function showError(message) {
  errorMsg.textContent = message;
  errorMsg.hidden = false;
}

function clearError() {
  errorMsg.hidden = true;
  errorMsg.textContent = "";
}

function hideResult() {
  result.hidden = true;
  downloadStatus.hidden = true;
}

function formatDuration(seconds) {
  if (!seconds && seconds !== 0) return "";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60)
    .toString()
    .padStart(2, "0");
  return `${m}:${s}`;
}

async function fetchVideoInfo(url) {
  clearError();
  hideResult();
  fetchBtn.disabled = true;
  fetchBtn.textContent = "جارِ الجلب...";

  try {
    const res = await fetch("/api/info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();

    if (!res.ok) {
      showError(data.error || "حدث خطأ غير متوقع");
      return;
    }

    currentUrl = url;
    resultTitle.textContent = data.title || "بدون عنوان";
    const metaParts = [];
    if (data.uploader) metaParts.push(data.uploader);
    if (data.duration) metaParts.push(formatDuration(data.duration));
    if (data.site) metaParts.push(data.site);
    resultMeta.textContent = metaParts.join(" · ");

    if (data.thumbnail) {
      resultThumb.src = data.thumbnail;
      resultThumb.hidden = false;
    } else {
      resultThumb.hidden = true;
    }

    result.hidden = false;
  } catch (err) {
    showError("تعذر الاتصال بالخادم");
  } finally {
    fetchBtn.disabled = false;
    fetchBtn.textContent = "جلب الفيديو";
  }
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const url = input.value.trim();
  if (!url) return;
  fetchVideoInfo(url);
});

pasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      input.value = text.trim();
    }
  } catch (err) {
    showError("تعذر الوصول إلى الحافظة، الصق الرابط يدويًا");
  }
});

qualityButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    if (!currentUrl) return;
    const quality = btn.dataset.quality;
    downloadStatus.hidden = false;
    downloadStatus.textContent = "جارِ تجهيز التحميل، قد يستغرق ذلك بعض الوقت حسب حجم الفيديو...";

    const downloadUrl = `/api/download?url=${encodeURIComponent(currentUrl)}&quality=${quality}`;
    window.location.href = downloadUrl;

    setTimeout(() => {
      downloadStatus.textContent = "إذا لم يبدأ التحميل تلقائيًا، جرّب مرة أخرى أو اختر جودة مختلفة.";
    }, 6000);
  });
});

function extractSharedUrl() {
  const params = new URLSearchParams(window.location.search);
  const sharedUrl = params.get("url") || params.get("text") || "";
  const urlMatch = sharedUrl.match(/https?:\/\/\S+/);
  return urlMatch ? urlMatch[0] : "";
}

window.addEventListener("DOMContentLoaded", () => {
  const shared = extractSharedUrl();
  if (shared) {
    input.value = shared;
    fetchVideoInfo(shared);
    window.history.replaceState({}, document.title, "/");
  }
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
