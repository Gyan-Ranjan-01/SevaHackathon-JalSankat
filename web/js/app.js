/**
 * JalSanket Frontend Application Logic
 * Control-room UI with email-whitelisted operator authentication, live/replay
 * hydrographs (with GloFAS p25-p75, ML p10-p90, and return-period threshold lines),
 * ensemble consensus action planner, and real/simulated SMS dispatch.
 */

let stationsData = [];
let currentStationId = null;
let currentMode = "live"; // "live" or "replay"
let currentAuth = { authenticated: false, email: null, role: "public" };
let lastAlertLevelByStation = {};
let hydrographChart = null;
let leafletMap = null;
let mapMarkers = {};
let speechSynth = window.speechSynthesis;
let currentUtterance = null;

// UI Translations Dictionary (EN / BN / HI)
const I18N = {
  en: {
    overview: "Overview",
    hydrographs: "Hydrographs & Forecast",
    alerts: "Alert Composer",
    modelcard: "Model Card & Skill",
    about: "About & Roadmap",
    monitoredBasins: "Monitored Basins",
    leadTimeLabel: "Lead Time Window",
    leadTimeVal: "1 - 3 Days Ahead",
    highestStatus: "Highest Basin Status",
    dataFeed: "Data Feed Status",
    footerDisclaimer: "Prototype for demonstration. Not an official warning. Follow IMD, CWC and State Disaster Management Authority advisories."
  },
  bn: {
    overview: "সামগ্রিক চিত্র",
    hydrographs: "হাইড্রোগ্রাফ ও পূর্বাভাস",
    alerts: "সতর্কবার্তা প্রেরণ",
    modelcard: "মডেল কার্ড ও দক্ষতা",
    about: "বিবরণ ও রোডম্যাপ",
    monitoredBasins: "নজরদারি অববাহিকা",
    leadTimeLabel: "পূর্বাভাস সময়সীমা",
    leadTimeVal: "১ - ৩ দিন আগে",
    highestStatus: "সর্বোচ্চ সতর্কতা স্তর",
    dataFeed: "তথ্য উৎসের অবস্থা",
    footerDisclaimer: "প্রদর্শনের জন্য প্রোটোটাইপ। এটি সরকারি সতর্কতা নয়। IMD, CWC এবং রাজ্য দুর্যোগ ব্যবস্থাপনা কর্তৃপক্ষের নির্দেশিকা অনুসরণ করুন।"
  },
  hi: {
    overview: "अवलोकन",
    hydrographs: "हाइड्रोग्राफ और पूर्वानुमान",
    alerts: "चेतावनी प्रेषण",
    modelcard: "मॉडल कार्ड और क्षमता",
    about: "विवरण और रोडमैप",
    monitoredBasins: "निगरानी वाले बेसिन",
    leadTimeLabel: "पूर्वानुमान अवधि",
    leadTimeVal: "1 - 3 दिन पहले",
    highestStatus: "उच्चतम बेसिन स्थिति",
    dataFeed: "डेटा फ़ीड स्थिति",
    footerDisclaimer: "प्रदर्शन के लिए प्रोटोटाइप। यह आधिकारिक चेतावनी नहीं है। IMD, CWC और राज्य आपदा प्रबंधन प्राधिकरण की सलाह का पालन करें।"
  }
};

// Initialize Application
document.addEventListener("DOMContentLoaded", () => {
  setupNavigation();
  setupAccessibilityUtilities();
  setupLanguageSelector();
  setupAuthUI();
  initMap();
  checkAuthStatus();
  loadProvidersStatus();
  loadStations().then(() => {
    checkUrlParams();
  });
  setupAlertComposer();
  loadAlertLogs();
  loadMetricsTable();
  const updatedEl = document.getElementById("footer-last-updated");
  if (updatedEl) {
    updatedEl.textContent = new Date().toLocaleString();
  }
});

function setupAccessibilityUtilities() {
  const sizeBtns = document.querySelectorAll(".text-size-btn[data-size]");
  sizeBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      sizeBtns.forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const px = btn.getAttribute("data-size") || "16";
      document.documentElement.style.fontSize = `${px}px`;
    });
  });

  const themeBtns = document.querySelectorAll(".text-size-btn[data-theme-choice]");
  const applyTheme = (theme) => {
    if (theme === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    themeBtns.forEach(b => {
      const active = b.getAttribute("data-theme-choice") === theme;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", active ? "true" : "false");
    });
    try {
      localStorage.setItem("jalsanket_theme", theme);
    } catch (_e) {
      // ignore storage errors
    }
    if (hydrographChart) {
      const isDark = theme === "dark";
      const tickColor = isDark ? "#B8C0CC" : "#4A5260";
      const gridColor = isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(26, 26, 26, 0.08)";
      hydrographChart.options.plugins.legend.labels.color = tickColor;
      hydrographChart.options.scales.x.ticks.color = tickColor;
      hydrographChart.options.scales.x.grid.color = gridColor;
      hydrographChart.options.scales.y.ticks.color = tickColor;
      hydrographChart.options.scales.y.title.color = tickColor;
      hydrographChart.options.scales.y.grid.color = gridColor;
      hydrographChart.update();
    }
  };

  let savedTheme = "light";
  try {
    savedTheme = localStorage.getItem("jalsanket_theme") || "light";
  } catch (_e) {
    savedTheme = "light";
  }
  applyTheme(savedTheme);

  themeBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      applyTheme(btn.getAttribute("data-theme-choice") || "light");
    });
  });

  const a11yModal = document.getElementById("a11y-modal-overlay");
  const openA11y = document.getElementById("btn-open-a11y");
  const closeA11y = document.getElementById("btn-close-a11y-modal");
  if (openA11y && a11yModal) {
    openA11y.addEventListener("click", (e) => {
      e.preventDefault();
      a11yModal.classList.add("open");
    });
  }
  if (closeA11y && a11yModal) {
    closeA11y.addEventListener("click", () => a11yModal.classList.remove("open"));
    a11yModal.addEventListener("click", (e) => {
      if (e.target === a11yModal) a11yModal.classList.remove("open");
    });
  }
}

function checkUrlParams() {
  const urlParams = new URLSearchParams(window.location.search);
  const tab = urlParams.get("tab");
  const mode = urlParams.get("mode");
  const asof = urlParams.get("asof");
  const themeParam = urlParams.get("theme");
  if (themeParam === "dark" || themeParam === "light") {
    const themeBtn = document.querySelector(`.text-size-btn[data-theme-choice="${themeParam}"]`);
    if (themeBtn) themeBtn.click();
  }

  if (tab === "hydrograph") {
    const hydroBtn = document.querySelector('[data-tab="hydrograph-screen"]');
    if (hydroBtn) hydroBtn.click();
    if (mode === "replay") {
      switchMode("replay");
      if (asof) {
        document.getElementById("replay-date-picker").value = asof;
        loadStationForecast(currentStationId, "replay", asof);
      }
    }
  } else if (tab === "composer") {
    const compBtn = document.querySelector('[data-tab="composer-screen"]');
    if (compBtn) compBtn.click();
    triggerAlertPreview();
  } else if (tab === "modelcard") {
    const mcBtn = document.querySelector('[data-tab="modelcard-screen"]');
    if (mcBtn) mcBtn.click();
  }
}

// 1. Navigation Setup
function setupNavigation() {
  const tabs = document.querySelectorAll(".tab-btn");
  tabs.forEach(tab => {
    tab.addEventListener("click", () => {
      tabs.forEach(t => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");

      const targetId = tab.getAttribute("data-tab");
      document.querySelectorAll(".screen-section").forEach(sec => sec.classList.remove("active"));
      const targetSec = document.getElementById(targetId);
      if (targetSec) targetSec.classList.add("active");

      const pageTitle = tab.textContent.trim();
      const bcEl = document.getElementById("breadcrumb-current");
      const h1El = document.getElementById("page-title-h1");
      if (bcEl) bcEl.textContent = pageTitle;
      if (h1El) h1El.textContent = pageTitle;

      if (targetId === "overview-screen" && leafletMap) {
        setTimeout(() => leafletMap.invalidateSize(), 200);
      }
      if (targetId === "composer-screen") {
        triggerAlertPreview();
      }
    });
  });

  document.getElementById("btn-mode-live").addEventListener("click", () => switchMode("live"));
  document.getElementById("btn-mode-replay").addEventListener("click", () => switchMode("replay"));
  document.getElementById("btn-run-replay").addEventListener("click", () => {
    const asof = document.getElementById("replay-date-picker").value;
    loadStationForecast(currentStationId, "replay", asof);
  });
}

// 2. UI Language Switcher
function setupLanguageSelector() {
  const sel = document.getElementById("ui-lang-select");
  sel.addEventListener("change", (e) => {
    const lang = e.target.value;
    const t = I18N[lang] || I18N.en;

    document.querySelector(".nav-txt-overview").textContent = t.overview;
    document.querySelector(".nav-txt-hydrographs").textContent = t.hydrographs;
    document.querySelector(".nav-txt-alerts").textContent = t.alerts;
    document.querySelector(".nav-txt-modelcard").textContent = t.modelcard;
    document.querySelector(".nav-txt-about").textContent = t.about;

    document.getElementById("lbl-monitored-basins").textContent = t.monitoredBasins;
    document.getElementById("lbl-lead-time").textContent = t.leadTimeLabel;
    document.getElementById("val-lead-time").textContent = t.leadTimeVal;
    document.getElementById("lbl-highest-status").textContent = t.highestStatus;
    document.getElementById("lbl-data-feed").textContent = t.dataFeed;
    document.getElementById("footer-disclaimer-text").textContent = t.footerDisclaimer;
  });
}

// 2B. Operator Auth (Email Whitelist + OTP)
function setupAuthUI() {
  const modal = document.getElementById("auth-modal-overlay");
  const openModal = () => {
    modal.classList.add("open");
    document.getElementById("auth-modal-status").textContent = "";
  };
  const closeModal = () => modal.classList.remove("open");

  document.getElementById("btn-auth-modal").addEventListener("click", () => {
    if (currentAuth.authenticated) {
      logoutOperator();
    } else {
      openModal();
    }
  });
  document.getElementById("btn-composer-signin").addEventListener("click", openModal);
  document.getElementById("btn-close-auth-modal").addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  document.getElementById("btn-back-to-email").addEventListener("click", () => {
    document.getElementById("auth-step-otp").style.display = "none";
    document.getElementById("auth-step-email").style.display = "flex";
    document.getElementById("auth-modal-status").textContent = "";
  });

  document.getElementById("btn-request-otp").addEventListener("click", requestOperatorOtp);
  document.getElementById("btn-verify-otp").addEventListener("click", verifyOperatorOtp);
}

async function checkAuthStatus() {
  try {
    const res = await fetch("/api/auth/me");
    const data = await res.json();
    currentAuth = data;
    applyAuthUIState();
  } catch (err) {
    console.error("Auth check failed:", err);
  }
}

function applyAuthUIState() {
  const pillBtn = document.getElementById("btn-auth-modal");
  const pillText = document.getElementById("auth-pill-text");
  const userStatus = document.getElementById("auth-user-status");
  const lockBox = document.getElementById("composer-admin-lock");
  const sendBtn = document.getElementById("btn-send-simulated");
  const dirCard = document.getElementById("admin-directory-card");

  if (currentAuth.authenticated && currentAuth.role === "admin") {
    pillBtn.classList.add("authenticated");
    pillText.textContent = "Sign out";
    if (userStatus) userStatus.textContent = `Signed in: ${currentAuth.email}`;
    if (lockBox) lockBox.style.display = "none";
    if (sendBtn) sendBtn.disabled = false;
    if (dirCard) dirCard.style.display = "block";
    loadSubscribers();
  } else {
    pillBtn.classList.remove("authenticated");
    pillText.textContent = "Operator sign in";
    if (userStatus) userStatus.textContent = "Public viewer";
    if (lockBox) lockBox.style.display = "block";
    if (sendBtn) sendBtn.disabled = true;
    if (dirCard) dirCard.style.display = "none";
  }
  loadAlertLogs();
}

async function requestOperatorOtp() {
  const email = document.getElementById("auth-email-input").value.trim();
  const statusEl = document.getElementById("auth-modal-status");
  statusEl.className = "field-help";
  statusEl.style.color = "";
  statusEl.textContent = "Verifying email against whitelist...";

  try {
    const res = await fetch("/api/auth/request-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Email not authorized");
    }
    statusEl.className = "field-help status-text-ready";
    statusEl.textContent = data.message;
    document.getElementById("auth-step-email").style.display = "none";
    document.getElementById("auth-step-otp").style.display = "flex";
    document.getElementById("auth-otp-input").focus();
  } catch (err) {
    statusEl.className = "field-help status-text-danger";
    statusEl.textContent = `Access Denied: ${err.message}`;
  }
}

async function verifyOperatorOtp() {
  const email = document.getElementById("auth-email-input").value.trim();
  const otp = document.getElementById("auth-otp-input").value.trim();
  const statusEl = document.getElementById("auth-modal-status");
  statusEl.className = "field-help";
  statusEl.style.color = "";
  statusEl.textContent = "Verifying OTP...";

  try {
    const res = await fetch("/api/auth/verify-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, otp })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Invalid verification code");
    }
    currentAuth = { authenticated: true, email: data.email, role: data.role };
    applyAuthUIState();
    document.getElementById("auth-modal-overlay").classList.remove("open");
    document.getElementById("auth-otp-input").value = "";
    document.getElementById("auth-step-otp").style.display = "none";
    document.getElementById("auth-step-email").style.display = "flex";
  } catch (err) {
    statusEl.className = "field-help status-text-danger";
    statusEl.textContent = err.message;
  }
}

async function logoutOperator() {
  await fetch("/api/auth/logout", { method: "POST" });
  currentAuth = { authenticated: false, email: null, role: "public" };
  applyAuthUIState();
}

// 3. Map Initialization (Zero API Key Basemaps)
function initMap() {
  leafletMap = L.map("leaflet-map").setView([24.2, 86.8], 7);

  const esriDark = L.layerGroup([
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 16,
      attribution: "Tiles &copy; Esri"
    }),
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 16
    })
  ]);

  const osmStandard = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  });

  const esriSat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 18,
    attribution: "Tiles &copy; Esri &mdash; Earthstar Geographics"
  });

  esriDark.addTo(leafletMap);
  L.control.layers({
    "Dark Canvas": esriDark,
    "OpenStreetMap": osmStandard,
    "Satellite View": esriSat
  }, null, { position: "topright" }).addTo(leafletMap);
}

// 4. Load Stations & All-Basin Live Statuses
async function loadStations() {
  try {
    const res = await fetch("/api/stations");
    const json = await res.json();
    stationsData = json.stations || [];

    const stSelect = document.getElementById("station-select");
    const compStSelect = document.getElementById("comp-station-select");
    stSelect.innerHTML = "";
    compStSelect.innerHTML = "";

    const listContainer = document.getElementById("stations-list-container");
    listContainer.innerHTML = "";

    stationsData.forEach((st) => {
      const opt1 = document.createElement("option");
      opt1.value = st.id;
      opt1.textContent = `${st.name} (${st.river}, ${st.state})`;
      stSelect.appendChild(opt1);

      const opt2 = document.createElement("option");
      opt2.value = st.id;
      opt2.textContent = `${st.name} (${st.state})`;
      compStSelect.appendChild(opt2);

      const lat = st.snapped_lat;
      const lon = st.snapped_lon;
      const marker = L.circleMarker([lat, lon], {
        radius: 9,
        fillColor: "#0284c7",
        color: "#ffffff",
        weight: 2,
        opacity: 1,
        fillOpacity: 0.85
      }).addTo(leafletMap);

      marker.bindPopup(`
        <div style="font-family: sans-serif; font-size: 13px;">
          <strong style="color: #0369a1;">${st.name}</strong><br>
          <b>River:</b> ${st.river}<br>
          <b>Basin:</b> ${st.basin}<br>
          <b>Location:</b> ${st.district}, ${st.state}<br>
          <b>Snapped Coords:</b> ${lat.toFixed(3)}°N, ${lon.toFixed(3)}°E<br>
          <b>Watch (2yr):</b> ${st.thresholds?.watch || "N/A"} m³/s<br>
          <small style="color:#475569;">Modelled discharge (GloFAS via Open-Meteo)</small><br>
          <a href="#hydrograph" onclick="selectStationFromMap('${st.id}')" style="color: #2563eb; font-weight: bold; display: inline-block; margin-top: 5px;">View Forecast Hydrograph &rarr;</a>
        </div>
      `);
      mapMarkers[st.id] = marker;

      const card = document.createElement("div");
      card.className = "station-badge-card";
      card.innerHTML = `
        <div class="st-top">
          <div>
            <div class="st-name">${st.name}</div>
            <div class="st-basin">${st.basin} • ${st.district}, ${st.state} • Modelled (GloFAS)</div>
          </div>
          <span class="severity-tag severity-normal" id="card-badge-${st.id}">Normal</span>
        </div>
        <div class="st-metrics-preview">
          <div class="st-m-item">
            <div class="m-lbl">Watch (2-yr)</div>
            <div class="m-val">${st.thresholds?.watch?.toFixed(0) || "-"} m³/s</div>
          </div>
          <div class="st-m-item">
            <div class="m-lbl">Warning (5-yr)</div>
            <div class="m-val">${st.thresholds?.warning?.toFixed(0) || "-"} m³/s</div>
          </div>
          <div class="st-m-item">
            <div class="m-lbl">Danger (20-yr)</div>
            <div class="m-val">${st.thresholds?.danger?.toFixed(0) || "-"} m³/s</div>
          </div>
        </div>
      `;
      card.addEventListener("click", () => selectStation(st.id));
      listContainer.appendChild(card);
    });

    if (stationsData.length > 0) {
      currentStationId = stationsData[0].id;
      updateComposerVillages();
      refreshAllStationsOverview();
    }

    stSelect.addEventListener("change", (e) => {
      currentStationId = e.target.value;
      loadStationForecast(currentStationId, currentMode);
    });

    compStSelect.addEventListener("change", () => {
      updateComposerVillages();
      triggerAlertPreview();
    });
  } catch (err) {
    console.error("Failed to load stations:", err);
  }
}

async function refreshAllStationsOverview() {
  const rank = { NORMAL: 0, WATCH: 1, WARNING: 2, DANGER: 3 };
  let highest = "NORMAL";

  await Promise.all(
    stationsData.map(async (st, idx) => {
      try {
        const res = await fetch(`/api/station/${st.id}/live`);
        if (!res.ok) return;
        const data = await res.json();
        const lvl = data.alert?.level || "NORMAL";
        lastAlertLevelByStation[st.id] = lvl;
        if ((rank[lvl] || 0) > (rank[highest] || 0)) highest = lvl;

        applyBadgeStyle(document.getElementById(`card-badge-${st.id}`), lvl);
        updateMapMarker(st.id, lvl);

        if (idx === 0) {
          updateAlertSummary(data);
          renderHydrograph(data);
          renderActionIntelligence(data);
        }
      } catch (e) {
        console.warn(`Live status check failed for ${st.id}:`, e);
      }
    })
  );

  const highEl = document.getElementById("stat-highest-status");
  if (highEl) {
    const lvlKey = String(highest || "NORMAL").toLowerCase();
    const labelMap = { normal: "Normal", watch: "Watch", warning: "Warning", danger: "Danger" };
    highEl.innerHTML = `<span class="severity-tag severity-${lvlKey}">${labelMap[lvlKey] || highest}</span>`;
  }
}

window.selectStationFromMap = function(stationId) {
  selectStation(stationId);
};

function selectStation(stationId) {
  currentStationId = stationId;
  document.getElementById("station-select").value = stationId;
  const hydroTab = document.querySelector('[data-tab="hydrograph-screen"]');
  if (hydroTab) hydroTab.click();
  loadStationForecast(currentStationId, currentMode);
}

function switchMode(mode) {
  currentMode = mode;
  const btnLive = document.getElementById("btn-mode-live");
  const btnReplay = document.getElementById("btn-mode-replay");
  const hindcastPanel = document.getElementById("hindcast-controls-panel");

  if (mode === "live") {
    btnLive.className = "btn-gov-primary";
    btnReplay.className = "btn-gov-outline";
    hindcastPanel.style.display = "none";
    loadStationForecast(currentStationId, "live");
  } else {
    btnReplay.className = "btn-gov-primary";
    btnLive.className = "btn-gov-outline";
    hindcastPanel.style.display = "block";
    const asof = document.getElementById("replay-date-picker").value;
    loadStationForecast(currentStationId, "replay", asof);
  }
}

// 5. Load Live or Replay Forecast
async function loadStationForecast(stationId, mode = "live", asofDate = null) {
  if (!stationId) return;

  const url = mode === "live"
    ? `/api/station/${stationId}/live`
    : `/api/station/${stationId}/replay?asof=${asofDate || "2021-08-01"}`;

  try {
    const res = await fetch(url);
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Forecast request failed");
    }
    const data = await res.json();

    updateAlertSummary(data);
    renderHydrograph(data);
    renderActionIntelligence(data);

    if (mode === "replay" && data.top_peaks) {
      renderQuickPeaks(data.top_peaks);
    }
    updateMapMarker(stationId, data.alert?.level);
  } catch (err) {
    console.error("Failed to fetch forecast:", err);
    document.getElementById("asb-rationale-text").textContent = `Error: ${err.message}`;
  }
}

function applyBadgeStyle(badgeEl, level) {
  if (!badgeEl) return;
  if (level === "DANGER") {
    badgeEl.className = "severity-tag severity-danger";
    badgeEl.textContent = "Danger (20-yr flood)";
  } else if (level === "WARNING") {
    badgeEl.className = "severity-tag severity-warning";
    badgeEl.textContent = "Warning (5-yr flood)";
  } else if (level === "WATCH") {
    badgeEl.className = "severity-tag severity-watch";
    badgeEl.textContent = "Watch (2-yr flood)";
  } else {
    badgeEl.className = "severity-tag severity-normal";
    badgeEl.textContent = "Normal";
  }
}

function updateAlertSummary(data) {
  const noticeBox = document.getElementById("live-feed-notice");
  const noticeText = document.getElementById("live-feed-notice-text");
  const feedStatus = data.open_meteo_status;
  if (noticeBox && noticeText && feedStatus && (feedStatus.flood === "stale_cache" || feedStatus.rain === "stale_cache" || feedStatus.error)) {
    noticeBox.style.display = "block";
    const ageMin = feedStatus.flood_cache_age_min ? ` (last cached ${feedStatus.flood_cache_age_min} min ago)` : "";
    noticeText.innerHTML = `Open-Meteo public feed fallback active${ageMin}. Displaying last cached GloFAS observations. <strong>No API key is required!</strong> Switch to <strong>Replay Hindcast</strong> to simulate historical floods.`;
  } else if (noticeBox) {
    noticeBox.style.display = "none";
  }

  const alert = data.alert || {};
  const level = alert.level || "NORMAL";
  const badge = document.getElementById("asb-level-badge");
  const cardBanner = document.getElementById("alert-summary-banner");
  const risingPill = document.getElementById("asb-rising-pill");

  cardBanner.className = "alert-summary-box";
  if (level === "DANGER") cardBanner.classList.add("alert-danger");
  else if (level === "WARNING") cardBanner.classList.add("alert-warning");
  else if (level === "WATCH") cardBanner.classList.add("alert-watch");

  applyBadgeStyle(badge, level);
  risingPill.style.display = alert.is_rising_fast ? "inline-block" : "none";

  document.getElementById("asb-station-title").textContent = `${data.station?.name} (${data.station?.river})`;
  document.getElementById("asb-window-text").textContent = `Expected Window: ${alert.expected_window || "Normal conditions"}`;
  document.getElementById("asb-rationale-text").textContent = alert.rationale || "";

  applyBadgeStyle(document.getElementById(`card-badge-${data.station?.id}`), level);
}

function renderActionIntelligence(data) {
  const intel = data.action_intelligence;
  const pillsEl = document.getElementById("consensus-pills");
  const crestEl = document.getElementById("crest-timing-summary");
  const listEl = document.getElementById("action-checklist-ul");
  const jumpBtn = document.getElementById("btn-jump-to-composer");

  if (!intel || !pillsEl || !crestEl || !listEl) return;

  pillsEl.innerHTML = `
    <span class="consensus-item">Watch consensus: <strong>${intel.tracks_above_watch}/${intel.ensemble_tracks_total}</strong> tracks</span>
    <span class="consensus-item">Warning consensus: <strong>${intel.tracks_above_warning}/${intel.ensemble_tracks_total}</strong> tracks</span>
    <span class="consensus-item">Danger consensus: <strong>${intel.tracks_above_danger}/${intel.ensemble_tracks_total}</strong> tracks</span>
  `;

  crestEl.textContent = intel.projected_peak_date
    ? `Projected 72h Peak Crest: ${intel.projected_peak_m3s} m³/s on ${intel.projected_peak_date}.`
    : "No elevated crest projected.";

  listEl.innerHTML = "";
  (intel.preparedness_checklist || []).forEach(item => {
    const li = document.createElement("li");
    li.textContent = item;
    listEl.appendChild(li);
  });

  if (jumpBtn) {
    jumpBtn.onclick = () => {
      document.getElementById("comp-station-select").value = data.station.id;
      updateComposerVillages();
      document.getElementById("comp-level-select").value = intel.recommended_sms_level || "watch";
      const compTab = document.querySelector('[data-tab="composer-screen"]');
      if (compTab) compTab.click();
    };
  }
}

function updateMapMarker(stationId, level) {
  const marker = mapMarkers[stationId];
  if (!marker) return;

  let color = "#10b981";
  if (level === "WATCH") color = "#f59e0b";
  else if (level === "WARNING") color = "#f97316";
  else if (level === "DANGER") color = "#ef4444";

  marker.setStyle({ fillColor: color });
}

function renderQuickPeaks(peaks) {
  const container = document.getElementById("quick-peaks-container");
  container.innerHTML = "";

  peaks.forEach((p, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-gov-outline btn-gov-sm";
    btn.textContent = `Peak ${idx + 1}: ${p.date} (${p.peak_discharge_m3s} m³/s)`;
    btn.addEventListener("click", () => {
      document.getElementById("replay-date-picker").value = p.date;
      loadStationForecast(currentStationId, "replay", p.date);
    });
    container.appendChild(btn);
  });
}

// 6. Chart.js Hydrograph Rendering (with GloFAS p25-p75 + ML p10-p90 + Threshold Lines)
function renderHydrograph(data) {
  const canvas = document.getElementById("hydrograph-canvas");
  const ctx = canvas.getContext("2d");

  const thresholds = data.thresholds || {};
  const watchTh = thresholds.watch || 0;
  const warningTh = thresholds.warning || 0;
  const dangerTh = thresholds.danger || 0;

  document.getElementById("leg-th-watch").textContent = `Watch: ${watchTh.toFixed(1)} m³/s`;
  document.getElementById("leg-th-warning").textContent = `Warning: ${warningTh.toFixed(1)} m³/s`;
  document.getElementById("leg-th-danger").textContent = `Danger: ${dangerTh.toFixed(1)} m³/s`;

  const labels = [];
  const dischargeValues = [];
  const glofasMedianValues = [];
  const glofasP25Values = [];
  const glofasP75Values = [];
  const mlMedianValues = [];
  const mlP10Values = [];
  const mlP90Values = [];
  const rainfallValues = [];

  if (data.mode === "live") {
    const history = data.history_30d || [];
    const glofas = data.glofas_7d_forecast || [];
    const ml = data.jalsanket_ml_3d_forecast || [];

    history.forEach(h => {
      labels.push(h.date);
      dischargeValues.push(h.discharge_m3s);
      glofasMedianValues.push(null);
      glofasP25Values.push(null);
      glofasP75Values.push(null);
      mlMedianValues.push(null);
      mlP10Values.push(null);
      mlP90Values.push(null);
      rainfallValues.push(h.rain_mm || 0);
    });

    const mlMap = {};
    ml.forEach(m => { mlMap[m.date] = m; });

    glofas.forEach(g => {
      labels.push(g.date);
      dischargeValues.push(null);
      glofasMedianValues.push(g.median_m3s);
      glofasP25Values.push(g.p25_m3s);
      glofasP75Values.push(g.p75_m3s);
      rainfallValues.push(g.rain_forecast_mm || 0);

      const m = mlMap[g.date];
      if (m) {
        mlMedianValues.push(m.discharge_median_m3s);
        mlP10Values.push(m.p10_m3s);
        mlP90Values.push(m.p90_m3s);
      } else {
        mlMedianValues.push(null);
        mlP10Values.push(null);
        mlP90Values.push(null);
      }
    });
  } else {
    const hydro = data.hydrograph || [];
    hydro.forEach(h => {
      labels.push(h.date);
      dischargeValues.push(h.actual_discharge_m3s);
      glofasMedianValues.push(h.persistence_m3s);
      glofasP25Values.push(null);
      glofasP75Values.push(null);
      mlMedianValues.push(h.pred_median_m3s);
      mlP10Values.push(h.p10_m3s);
      mlP90Values.push(h.p90_m3s);
      rainfallValues.push(h.rain_mm || 0);
    });
  }

  const watchLine = labels.map(() => watchTh);
  const warningLine = labels.map(() => warningTh);
  const dangerLine = labels.map(() => dangerTh);

  if (hydrographChart) {
    hydrographChart.destroy();
  }

  const datasets = [
    {
      label: data.mode === "live" ? "Modelled Discharge (GloFAS m³/s)" : "Actual River Discharge (m³/s)",
      data: dischargeValues,
      borderColor: "#38bdf8",
      backgroundColor: "rgba(56, 189, 248, 0.08)",
      borderWidth: 2.5,
      tension: 0.25,
      pointRadius: 2,
      yAxisID: "y"
    },
    {
      label: "JalSanket ML Forecast (Median m³/s)",
      data: mlMedianValues,
      borderColor: "#c084fc",
      borderDash: [6, 4],
      borderWidth: 3,
      tension: 0.2,
      pointRadius: 4,
      pointBackgroundColor: "#c084fc",
      yAxisID: "y"
    },
    {
      label: "JalSanket p90 Upper",
      data: mlP90Values,
      borderColor: "rgba(192, 132, 252, 0.45)",
      borderWidth: 1,
      pointRadius: 0,
      fill: "+1",
      backgroundColor: "rgba(192, 132, 252, 0.16)",
      yAxisID: "y"
    },
    {
      label: "JalSanket p10 Lower",
      data: mlP10Values,
      borderColor: "rgba(192, 132, 252, 0.45)",
      borderWidth: 1,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      label: data.mode === "live" ? "GloFAS 7d Median (m³/s)" : "Persistence Baseline (m³/s)",
      data: glofasMedianValues,
      borderColor: "#94a3b8",
      borderDash: [3, 3],
      borderWidth: 2,
      pointRadius: 2,
      yAxisID: "y"
    }
  ];

  if (data.mode === "live") {
    datasets.push(
      {
        label: "GloFAS p75 Upper",
        data: glofasP75Values,
        borderColor: "rgba(148, 163, 184, 0.35)",
        borderWidth: 1,
        pointRadius: 0,
        fill: "+1",
        backgroundColor: "rgba(148, 163, 184, 0.14)",
        yAxisID: "y"
      },
      {
        label: "GloFAS p25 Lower",
        data: glofasP25Values,
        borderColor: "rgba(148, 163, 184, 0.35)",
        borderWidth: 1,
        pointRadius: 0,
        fill: false,
        yAxisID: "y"
      }
    );
  }

  datasets.push(
    {
      label: "Watch Threshold (2-Yr)",
      data: watchLine,
      borderColor: "rgba(245, 158, 11, 0.75)",
      borderDash: [5, 5],
      borderWidth: 1.5,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      label: "Warning Threshold (5-Yr)",
      data: warningLine,
      borderColor: "rgba(249, 115, 22, 0.8)",
      borderDash: [5, 5],
      borderWidth: 1.5,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      label: "Danger Threshold (20-Yr)",
      data: dangerLine,
      borderColor: "rgba(239, 68, 68, 0.85)",
      borderDash: [4, 4],
      borderWidth: 1.75,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      type: "bar",
      label: "Precipitation (mm)",
      data: rainfallValues,
      backgroundColor: "rgba(14, 165, 233, 0.35)",
      yAxisID: "yRain",
      barThickness: 6
    }
  );

  const isDarkTheme = document.documentElement.getAttribute("data-theme") === "dark";
  const tickColor = isDarkTheme ? "#B8C0CC" : "#4A5260";
  const gridColor = isDarkTheme ? "rgba(255, 255, 255, 0.08)" : "rgba(26, 26, 26, 0.08)";
  const rainColor = isDarkTheme ? "#7CC0FF" : "#0B5CAD";

  hydrographChart = new Chart(ctx, {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: {
          display: true,
          labels: { color: tickColor, font: { size: 11 } }
        },
        tooltip: {
          backgroundColor: isDarkTheme ? "#1B2028" : "#FFFFFF",
          titleColor: isDarkTheme ? "#F3F4F6" : "#1A1A1A",
          bodyColor: isDarkTheme ? "#B8C0CC" : "#4A5260",
          borderColor: isDarkTheme ? "#363E4A" : "#C9CED6",
          borderWidth: 1
        }
      },
      scales: {
        x: {
          grid: { color: gridColor },
          ticks: { color: tickColor, maxTicksLimit: 10 }
        },
        y: {
          type: "linear",
          position: "left",
          grid: { color: gridColor },
          ticks: { color: tickColor },
          title: { display: true, text: "Discharge (m³/s)", color: tickColor }
        },
        yRain: {
          type: "linear",
          position: "right",
          grid: { display: false },
          ticks: { color: rainColor },
          title: { display: true, text: "Rainfall (mm)", color: rainColor },
          min: 0,
          suggestedMax: 100
        }
      }
    }
  });
}

// 7. Alert Composer, Providers & Admin Directory
let pendingConfirmAction = null;
let cachedSubscribersCount = 0;

async function loadProvidersStatus() {
  try {
    const res = await fetch("/api/providers/status");
    if (!res.ok) return;
    const data = await res.json();
    const providers = data.providers || {};
    const tbody = document.getElementById("provider-status-tbody");
    if (!tbody) return;

    tbody.innerHTML = "";
    const addRow = (channel, statusText, statusClass) => {
      const tr = document.createElement("tr");
      const tdCh = document.createElement("td");
      tdCh.textContent = channel;
      const tdSt = document.createElement("td");
      tdSt.className = statusClass;
      tdSt.textContent = statusText;
      tr.append(tdCh, tdSt);
      tbody.appendChild(tr);
    };

    addRow("MockProvider (Simulated)", "Ready (Default)", "status-text-ready");
    addRow(
      "Twilio (Live SMS)",
      providers.twilio?.ready ? "Ready (Armed via .env)" : "Disabled (.env)",
      providers.twilio?.ready ? "status-text-ready" : "status-text-off"
    );
    addRow(
      "MSG91 (India DLT SMS)",
      providers.msg91?.ready ? "Ready (Armed via .env)" : "Disabled (.env)",
      providers.msg91?.ready ? "status-text-ready" : "status-text-off"
    );
  } catch (err) {
    console.warn("Provider status check failed:", err);
  }
}

function updateLiveChannelWarning() {
  const providerSel = document.getElementById("comp-provider-select");
  const warningEl = document.getElementById("live-channel-warning");
  if (!providerSel || !warningEl) return;
  const isLive = providerSel.value === "twilio" || providerSel.value === "msg91";
  warningEl.style.display = isLive ? "block" : "none";
}

function openDispatchConfirmation({ severity, channelLabel, recipientCountText, messageText, onConfirm }) {
  const modal = document.getElementById("confirm-dispatch-modal");
  const summaryEl = document.getElementById("confirm-dispatch-summary");
  if (!modal || !summaryEl) {
    onConfirm();
    return;
  }

  summaryEl.innerHTML = "";
  const lines = [
    ["Severity", severity.toUpperCase()],
    ["Channel", channelLabel],
    ["Recipients", recipientCountText],
    ["Full message", messageText]
  ];
  lines.forEach(([k, v]) => {
    const p = document.createElement("p");
    p.style.marginBottom = "6px";
    const strong = document.createElement("strong");
    strong.textContent = `${k}: `;
    const span = document.createElement("span");
    span.textContent = v;
    p.append(strong, span);
    summaryEl.appendChild(p);
  });

  pendingConfirmAction = onConfirm;
  modal.classList.add("open");
}

function setupAlertComposer() {
  const vilSelect = document.getElementById("comp-village-select");
  const lvlSelect = document.getElementById("comp-level-select");
  const langSelect = document.getElementById("comp-lang-select");
  const winInput = document.getElementById("comp-window-input");
  const provSelect = document.getElementById("comp-provider-select");

  [vilSelect, lvlSelect, langSelect, winInput].forEach(elem => {
    elem.addEventListener("change", triggerAlertPreview);
    elem.addEventListener("input", triggerAlertPreview);
  });
  if (provSelect) {
    provSelect.addEventListener("change", updateLiveChannelWarning);
    updateLiveChannelWarning();
  }

  const confirmModal = document.getElementById("confirm-dispatch-modal");
  const closeConfirm = () => {
    if (confirmModal) confirmModal.classList.remove("open");
    pendingConfirmAction = null;
  };
  document.getElementById("btn-close-confirm-modal")?.addEventListener("click", closeConfirm);
  document.getElementById("btn-cancel-confirm")?.addEventListener("click", closeConfirm);
  document.getElementById("btn-confirm-send")?.addEventListener("click", async () => {
    const action = pendingConfirmAction;
    closeConfirm();
    if (action) await action();
  });

  document.getElementById("btn-play-voice").addEventListener("click", playVoiceAlert);
  document.getElementById("btn-stop-voice").addEventListener("click", stopVoiceAlert);
  document.getElementById("btn-copy-caution").addEventListener("click", copyCitizenNotice);
  document.getElementById("btn-send-simulated").addEventListener("click", sendAlertDispatch);
  document.getElementById("btn-refresh-logs").addEventListener("click", loadAlertLogs);
  document.getElementById("btn-add-subscriber").addEventListener("click", addSubscriber);
  document.getElementById("btn-broadcast-station").addEventListener("click", broadcastStationAlerts);
}

function updateComposerVillages() {
  const stId = document.getElementById("comp-station-select").value;
  const st = stationsData.find(s => s.id === stId);
  const vilSelect = document.getElementById("comp-village-select");
  vilSelect.innerHTML = "";

  if (st && st.villages) {
    st.villages.forEach(v => {
      const opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      vilSelect.appendChild(opt);
    });
  }
}

async function triggerAlertPreview() {
  const stId = document.getElementById("comp-station-select").value;
  const st = stationsData.find(s => s.id === stId);
  const village = document.getElementById("comp-village-select").value;
  const level = document.getElementById("comp-level-select").value;
  const lang = document.getElementById("comp-lang-select").value;
  const windowStr = document.getElementById("comp-window-input").value;

  if (!st || !village) return;

  try {
    const res = await fetch("/api/alerts/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        level,
        language: lang,
        village,
        river: st.river,
        window: windowStr
      })
    });

    if (!res.ok) throw new Error("Failed to preview alert");
    const data = await res.json();

    const bodyBox = document.getElementById("composer-rendered-body");
    bodyBox.textContent = data.rendered_text;

    if (data.script === "Bengali") bodyBox.style.fontFamily = "var(--font-bengali)";
    else if (data.script === "Devanagari") bodyBox.style.fontFamily = "var(--font-devanagari)";
    else bodyBox.style.fontFamily = "var(--font-sans)";

    updateSegmentMeter(data.segment_info);

    const voiceNote = document.getElementById("voice-fallback-note");
    if (data.voice?.fallback_note) {
      voiceNote.textContent = data.voice.fallback_note;
      voiceNote.style.display = "block";
    } else {
      voiceNote.style.display = "none";
    }
  } catch (err) {
    console.error("Alert preview error:", err);
  }
}

function updateSegmentMeter(info) {
  if (!info) return;

  const summaryEl = document.getElementById("sms-length-summary");
  if (!summaryEl) return;

  const maxChars = info.encoding === "UCS-2" ? 134 : 306;
  const encLabel = info.encoding === "UCS-2" ? "Unicode" : "GSM-7";
  const segLabel = `${info.segments} ${info.segments === 1 ? "segment" : "segments"}`;
  let line = `${info.char_count} / ${maxChars} characters, ${segLabel} (${encLabel})`;
  if (info.segments > 2) {
    line += " - exceeds 2-segment limit";
    summaryEl.className = "sms-length-line status-text-danger";
  } else {
    summaryEl.className = "sms-length-line";
  }
  summaryEl.textContent = line;
}

function copyCitizenNotice() {
  const msg = document.getElementById("composer-rendered-body").textContent.trim();
  const fullNotice = `${msg}\n\n[Prototype for demonstration. Not an official warning. Follow IMD, CWC and SDMA advisories.]`;
  navigator.clipboard.writeText(fullNotice).then(() => {
    const statusMsg = document.getElementById("send-status-msg");
    statusMsg.style.display = "block";
    statusMsg.className = "gov-notice gov-notice-success";
    statusMsg.textContent = "Citizen caution notice copied to clipboard.";
    setTimeout(() => { statusMsg.style.display = "none"; }, 4000);
  });
}

function playVoiceAlert() {
  const text = document.getElementById("composer-rendered-body").textContent.trim();
  const lang = document.getElementById("comp-lang-select").value;

  if (!text || !speechSynth) {
    alert("Speech synthesis is not supported on this browser.");
    return;
  }

  stopVoiceAlert();

  currentUtterance = new SpeechSynthesisUtterance(text);
  if (lang === "bn") currentUtterance.lang = "bn-IN";
  else if (lang === "hi" || lang === "bho" || lang === "mai") currentUtterance.lang = "hi-IN";
  else currentUtterance.lang = "en-IN";

  currentUtterance.rate = 0.95;
  currentUtterance.onend = () => {
    document.getElementById("btn-stop-voice").style.display = "none";
  };

  speechSynth.speak(currentUtterance);
  document.getElementById("btn-stop-voice").style.display = "inline-flex";
}

function stopVoiceAlert() {
  if (speechSynth && speechSynth.speaking) {
    speechSynth.cancel();
  }
  document.getElementById("btn-stop-voice").style.display = "none";
}

async function sendAlertDispatch() {
  const stId = document.getElementById("comp-station-select").value;
  const st = stationsData.find(s => s.id === stId);
  const village = document.getElementById("comp-village-select").value;
  const level = document.getElementById("comp-level-select").value;
  const lang = document.getElementById("comp-lang-select").value;
  const recipient = document.getElementById("comp-recipient-input").value;
  const windowStr = document.getElementById("comp-window-input").value;
  const providerSel = document.getElementById("comp-provider-select");
  const provider = providerSel.value;
  const channelLabel = providerSel.options[providerSel.selectedIndex]?.text || provider;
  const messageText = document.getElementById("composer-rendered-body").textContent.trim();

  const executeSend = async () => {
    const statusMsg = document.getElementById("send-status-msg");
    try {
      const res = await fetch("/api/alerts/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          recipient,
          station_id: stId,
          village,
          river: st.river,
          level,
          language: lang,
          window: windowStr,
          provider
        })
      });

      const json = await res.json();
      if (!res.ok) {
        throw new Error(json.detail || "Dispatch failed");
      }

      statusMsg.style.display = "block";
      if (json.success) {
        statusMsg.className = "gov-notice gov-notice-success";
        statusMsg.textContent = `Dispatched via ${json.provider}. ID: ${json.message_id} (${json.segments} segment(s))`;
      } else {
        statusMsg.className = "gov-notice gov-notice-danger";
        statusMsg.textContent = `${json.provider}: ${json.error}`;
      }

      setTimeout(() => { statusMsg.style.display = "none"; }, 6000);
      loadAlertLogs();
    } catch (err) {
      statusMsg.style.display = "block";
      statusMsg.className = "gov-notice gov-notice-danger";
      statusMsg.textContent = `Dispatch blocked: ${err.message}`;
    }
  };

  if (provider === "twilio" || provider === "msg91") {
    openDispatchConfirmation({
      severity: level,
      channelLabel,
      recipientCountText: `1 recipient (${recipient})`,
      messageText,
      onConfirm: executeSend
    });
  } else {
    await executeSend();
  }
}

async function loadSubscribers() {
  if (!currentAuth.authenticated) return;
  try {
    const res = await fetch("/api/subscribers");
    if (!res.ok) return;
    const data = await res.json();
    const tbody = document.getElementById("subscribers-tbody");
    tbody.innerHTML = "";

    const subs = data.subscribers || [];
    cachedSubscribersCount = subs.length;
    if (subs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6">No test numbers registered yet. Add your phone above to test SMS broadcasts.</td></tr>`;
      return;
    }

    subs.forEach(s => {
      const tr = document.createElement("tr");
      const tdName = document.createElement("td");
      tdName.textContent = s.name;
      const tdPhone = document.createElement("td");
      tdPhone.textContent = s.phone;
      const tdSt = document.createElement("td");
      tdSt.textContent = s.station_id;
      const tdVil = document.createElement("td");
      tdVil.textContent = s.village;
      const tdLang = document.createElement("td");
      tdLang.textContent = s.language;
      const tdAct = document.createElement("td");
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-gov-outline btn-gov-sm";
      delBtn.textContent = "Remove";
      delBtn.onclick = async () => {
        await fetch(`/api/subscribers/${s.id}`, { method: "DELETE" });
        loadSubscribers();
      };
      tdAct.appendChild(delBtn);

      tr.append(tdName, tdPhone, tdSt, tdVil, tdLang, tdAct);
      tbody.appendChild(tr);
    });
  } catch (err) {
    console.warn("Failed to load subscribers:", err);
  }
}

async function addSubscriber() {
  const name = document.getElementById("sub-name-input").value.trim();
  const phone = document.getElementById("sub-phone-input").value.trim();
  const station_id = document.getElementById("comp-station-select").value;
  const village = document.getElementById("comp-village-select").value;
  const language = document.getElementById("sub-lang-select").value;

  try {
    const res = await fetch("/api/subscribers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, phone, station_id, village, language })
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.detail || "Failed to add contact");
    document.getElementById("sub-name-input").value = "";
    document.getElementById("sub-phone-input").value = "";
    loadSubscribers();
  } catch (err) {
    alert(err.message);
  }
}

async function broadcastStationAlerts() {
  const station_id = document.getElementById("comp-station-select").value;
  const level = document.getElementById("comp-level-select").value;
  const windowStr = document.getElementById("comp-window-input").value;
  const providerSel = document.getElementById("comp-provider-select");
  const provider = providerSel.value;
  const channelLabel = providerSel.options[providerSel.selectedIndex]?.text || provider;
  const messageText = document.getElementById("composer-rendered-body").textContent.trim();

  const executeBroadcast = async () => {
    try {
      const res = await fetch("/api/alerts/broadcast", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ station_id, level, window: windowStr, provider })
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Broadcast failed");

      const statusMsg = document.getElementById("send-status-msg");
      statusMsg.style.display = "block";
      statusMsg.className = json.succeeded > 0 ? "gov-notice gov-notice-success" : "gov-notice gov-notice-danger";
      statusMsg.textContent = `Broadcast complete via ${json.provider}: ${json.succeeded}/${json.total_targeted} delivered.`;
      loadAlertLogs();
    } catch (err) {
      alert(err.message);
    }
  };

  if (provider === "twilio" || provider === "msg91") {
    openDispatchConfirmation({
      severity: level,
      channelLabel,
      recipientCountText: `${cachedSubscribersCount} registered station recipient(s) (in each recipient's preferred language; preview shown below)`,
      messageText,
      onConfirm: executeBroadcast
    });
  } else {
    await executeBroadcast();
  }
}

async function loadAlertLogs() {
  try {
    const res = await fetch("/api/alerts/log?limit=15");
    const json = await res.json();
    const tbody = document.getElementById("alert-logs-tbody");
    tbody.innerHTML = "";

    const logs = json.logs || [];
    if (logs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="9">No alerts dispatched yet.</td></tr>`;
      return;
    }

    logs.forEach(log => {
      const tr = document.createElement("tr");
      const tsShort = log.timestamp ? log.timestamp.split("T")[1].substring(0, 8) : "";

      const tdId = document.createElement("td");
      const code = document.createElement("code");
      code.textContent = log.message_id;
      tdId.appendChild(code);

      const tdTs = document.createElement("td");
      tdTs.textContent = tsShort;

      const tdSt = document.createElement("td");
      tdSt.textContent = log.station_id;

      const tdVil = document.createElement("td");
      tdVil.textContent = `${log.village} (${log.recipient})`;

      const tdLvl = document.createElement("td");
      const badge = document.createElement("span");
      const lvlKey = String(log.level || "watch").toLowerCase();
      badge.className = `severity-tag severity-${lvlKey}`;
      badge.textContent = lvlKey.charAt(0).toUpperCase() + lvlKey.slice(1);
      tdLvl.appendChild(badge);

      const tdLang = document.createElement("td");
      tdLang.textContent = log.language;

      const tdSeg = document.createElement("td");
      tdSeg.textContent = `${log.segments} (${log.encoding})`;

      const tdMsg = document.createElement("td");
      tdMsg.style.maxWidth = "260px";
      tdMsg.title = log.message;
      tdMsg.textContent = log.message;

      const tdStatus = document.createElement("td");
      tdStatus.className = "status-text-ready";
      tdStatus.textContent = log.status || "SIMULATED";

      tr.append(tdId, tdTs, tdSt, tdVil, tdLvl, tdLang, tdSeg, tdMsg, tdStatus);
      tbody.appendChild(tr);
    });
  } catch (err) {
    console.error("Failed to load alert logs:", err);
  }
}

// 8. Model Card & Metrics Table (All-Days + Jun-Oct + POD/FAR/CSI)
async function loadMetricsTable() {
  try {
    const res = await fetch("/api/metrics");
    const metricsData = await res.json();
    const tbody = document.getElementById("metrics-tbody");
    tbody.innerHTML = "";

    for (const st of Object.values(metricsData)) {
      const stName = st.station_name;
      const horizons = st.horizons || {};

      for (const [hKey, hData] of Object.entries(horizons)) {
        const allD = hData.all_days || {};
        const mon = hData.monsoon_june_oct || {};
        const cov = hData.uncertainty_p10_p90?.empirical_coverage || 0;
        const ew = hData.events_watch_level || {};
        const ewarn = hData.events_warning_level || {};

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><strong>${stName}</strong></td>
          <td><code>${hKey}</code></td>
          <td><span class="status-text-ready">${allD.nse_ml?.toFixed(3)}</span> / <span class="status-text-off">${allD.nse_persistence?.toFixed(3)}</span></td>
          <td><strong style="color:var(--color-link);">${mon.nse_ml?.toFixed(3)}</strong> / <span class="status-text-off">${mon.nse_persistence?.toFixed(3)}</span></td>
          <td>${allD.rmse_ml_m3s?.toFixed(1)} / ${allD.mae_ml_m3s?.toFixed(1)}</td>
          <td><strong style="color:var(--color-link);">${(cov * 100).toFixed(1)}%</strong></td>
          <td>${ew.pod?.toFixed(2)} / ${ew.far?.toFixed(2)} / <b>${ew.csi?.toFixed(2)}</b></td>
          <td>${ewarn.pod?.toFixed(2)} / ${ewarn.far?.toFixed(2)} / <b>${ewarn.csi?.toFixed(2)}</b></td>
        `;
        tbody.appendChild(tr);
      }
    }
  } catch (err) {
    console.error("Failed to load metrics table:", err);
  }
}
