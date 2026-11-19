/**
 * JalSanket Frontend Application Logic
 * Clean, modular, responsive control-room interface.
 */

let stationsData = [];
let currentStationId = null;
let currentMode = "live"; // "live" or "replay"
let hydrographChart = null;
let leafletMap = null;
let mapMarkers = {};
let speechSynth = window.speechSynthesis;
let currentUtterance = null;

// UI Translations Dictionary
const I18N = {
  en: {
    brandTitle: "JalSanket",
    overview: "Overview",
    hydrographs: "Hydrographs & Forecast",
    alerts: "Alert Composer",
    modelcard: "Model Card & Skill",
    about: "About & Roadmap",
    leadTime: "1 - 3 Days Ahead",
    monitoredBasins: "Monitored Basins"
  },
  bn: {
    brandTitle: "জলসংকেত (JalSanket)",
    overview: "সামগ্রিক চিত্র",
    hydrographs: "হাইড্রোগ্রাফ ও পূর্বাভাস",
    alerts: "সতর্কবার্তা প্রস্তুতকারক",
    modelcard: "মডেল কার্ড ও দক্ষতা",
    about: "বিবরণ ও ভবিষ্যৎ রূপরেখা",
    leadTime: "১ - ৩ দিন আগে পূর্বাভাস",
    monitoredBasins: "নজরদারিকৃত নদী অববাহিকা"
  },
  hi: {
    brandTitle: "जलसंकेत (JalSanket)",
    overview: "अवलोकन (Overview)",
    hydrographs: "हाइड्रोग्राफ और पूर्वानुमान",
    alerts: "चेतावनी संदेश निर्माता",
    modelcard: "मॉडल कार्ड और क्षमता",
    about: "विवरण और कार्ययोजना",
    leadTime: "1 - 3 दिन पूर्व चेतावनी",
    monitoredBasins: "निगरानी वाले नदी बेसिन"
  }
};

// Initialize Application
document.addEventListener("DOMContentLoaded", () => {
  setupNavigation();
  setupLanguageSelector();
  initMap();
  loadStations().then(() => {
    checkUrlParams();
  });
  setupAlertComposer();
  loadAlertLogs();
  loadMetricsTable();
});

function checkUrlParams() {
  const urlParams = new URLSearchParams(window.location.search);
  const tab = urlParams.get("tab");
  const mode = urlParams.get("mode");
  const asof = urlParams.get("asof");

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
      tabs.forEach(t => t.classList.remove("active"));
      tab.classList.add("active");

      const targetId = tab.getAttribute("data-tab");
      document.querySelectorAll(".screen-section").forEach(sec => sec.classList.remove("active"));
      const targetSec = document.getElementById(targetId);
      if (targetSec) targetSec.classList.add("active");

      if (targetId === "overview-screen" && leafletMap) {
        setTimeout(() => leafletMap.invalidateSize(), 200);
      }
    });
  });

  // Mode buttons (Live vs Replay)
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
  });
}

// 3. Map Initialization
function initMap() {
  // Center between Bengal and Bihar
  leafletMap = L.map("leaflet-map").setView([24.2, 86.8], 7);

  // 1. Dark Canvas Base + Reference (100% Free, Zero API Key Required)
  const esriDark = L.layerGroup([
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 16,
      attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ'
    }),
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 16
    })
  ]);

  // 2. OpenStreetMap Standard (100% Free, Zero API Key Required)
  const osmStandard = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  });

  // 3. Satellite Imagery (100% Free, Zero API Key Required)
  const esriSat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 18,
    attribution: 'Tiles &copy; Esri &mdash; Earthstar Geographics'
  });

  // Add default Dark Canvas layer to match control room theme
  esriDark.addTo(leafletMap);

  // Layer control switcher for judges and operators
  const baseMaps = {
    "🌙 Dark Canvas": esriDark,
    "🗺️ OpenStreetMap": osmStandard,
    "🛰️ Satellite View": esriSat
  };
  L.control.layers(baseMaps, null, { position: "topright" }).addTo(leafletMap);
}

// 4. Load Stations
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

    stationsData.forEach((st, idx) => {
      // Add option to dropdowns
      const opt1 = document.createElement("option");
      opt1.value = st.id;
      opt1.textContent = `${st.name} (${st.river}, ${st.state})`;
      stSelect.appendChild(opt1);

      const opt2 = document.createElement("option");
      opt2.value = st.id;
      opt2.textContent = `${st.name} (${st.state})`;
      compStSelect.appendChild(opt2);

      // Add map marker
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
          <b>Watch Threshold (2yr):</b> ${st.thresholds?.watch || "N/A"} m³/s<br>
          <a href="#hydrograph" onclick="selectStationFromMap('${st.id}')" style="color: #2563eb; font-weight: bold; display: inline-block; margin-top: 5px;">View Forecast Hydrograph &rarr;</a>
        </div>
      `);
      mapMarkers[st.id] = marker;

      // Add Station Card to Overview List
      const card = document.createElement("div");
      card.className = "station-badge-card";
      card.innerHTML = `
        <div class="st-top">
          <div>
            <div class="st-name">${st.name}</div>
            <div class="st-basin">${st.basin} • ${st.district}, ${st.state}</div>
          </div>
          <span class="badge-level badge-normal" id="card-badge-${st.id}">🟢 NORMAL</span>
        </div>
        <div class="st-metrics-preview">
          <div class="st-m-item">
            <div class="m-lbl">WATCH (2-YR)</div>
            <div class="m-val">${st.thresholds?.watch?.toFixed(0) || "-"} m³/s</div>
          </div>
          <div class="st-m-item">
            <div class="m-lbl">WARNING (5-YR)</div>
            <div class="m-val">${st.thresholds?.warning?.toFixed(0) || "-"} m³/s</div>
          </div>
          <div class="st-m-item">
            <div class="m-lbl">DANGER (20-YR)</div>
            <div class="m-val">${st.thresholds?.danger?.toFixed(0) || "-"} m³/s</div>
          </div>
        </div>
      `;
      card.addEventListener("click", () => {
        selectStation(st.id);
      });
      listContainer.appendChild(card);
    });

    if (stationsData.length > 0) {
      currentStationId = stationsData[0].id;
      loadStationForecast(currentStationId, "live");
      updateComposerVillages();
    }

    // Change listeners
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

window.selectStationFromMap = function(stationId) {
  selectStation(stationId);
};

function selectStation(stationId) {
  currentStationId = stationId;
  document.getElementById("station-select").value = stationId;
  
  // Switch to hydrograph tab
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
    btnLive.classList.add("active");
    btnReplay.classList.remove("active");
    hindcastPanel.style.display = "none";
    loadStationForecast(currentStationId, "live");
  } else {
    btnReplay.classList.add("active");
    btnLive.classList.remove("active");
    hindcastPanel.style.display = "flex";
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

    // If in replay mode, render quick peaks
    if (mode === "replay" && data.top_peaks) {
      renderQuickPeaks(data.top_peaks);
    }

    // Update marker color on map
    updateMapMarker(stationId, data.alert?.level);

  } catch (err) {
    console.error("Failed to fetch forecast:", err);
    document.getElementById("asb-rationale-text").textContent = `Error: ${err.message}`;
  }
}

function updateAlertSummary(data) {
  // Data feed notice for rate limits or API key advisory
  const noticeBox = document.getElementById("live-feed-notice");
  const noticeText = document.getElementById("live-feed-notice-text");
  const feedStatus = data.open_meteo_status;
  if (noticeBox && noticeText && feedStatus && (feedStatus.flood === "stale_cache" || feedStatus.rain === "stale_cache" || feedStatus.error)) {
    noticeBox.style.display = "block";
    const ageMin = feedStatus.flood_cache_age_min ? ` (last cached ${feedStatus.flood_cache_age_min} min ago)` : "";
    noticeText.innerHTML = `Open-Meteo public free-tier rate limit active${ageMin}. Displaying verified last cached GloFAS observations. <strong>No API key is required to evaluate JalSanket!</strong> You can also switch to <strong>Replay Hindcast</strong> mode to test historical flood peaks with full ML predictions.`;
  } else if (noticeBox) {
    noticeBox.style.display = "none";
  }

  const alert = data.alert || {};
  const level = alert.level || "NORMAL";
  const badge = document.getElementById("asb-level-badge");
  const cardBanner = document.getElementById("alert-summary-banner");
  const risingPill = document.getElementById("asb-rising-pill");

  // Reset classes
  cardBanner.className = "alert-summary-box";
  badge.className = "badge-level";

  if (level === "DANGER") {
    cardBanner.classList.add("alert-danger");
    badge.className = "badge-level badge-danger";
    badge.innerHTML = "🚨 DANGER (20-Yr Flood)";
  } else if (level === "WARNING") {
    cardBanner.classList.add("alert-warning");
    badge.className = "badge-level badge-warning";
    badge.innerHTML = "⚠️ WARNING (5-Yr Flood)";
  } else if (level === "WATCH") {
    cardBanner.classList.add("alert-watch");
    badge.className = "badge-level badge-watch";
    badge.innerHTML = "👁️ WATCH (2-Yr Flood)";
  } else {
    badge.className = "badge-level badge-normal";
    badge.innerHTML = "🟢 NORMAL";
  }

  // Rising fast pill
  risingPill.style.display = alert.is_rising_fast ? "inline-block" : "none";

  document.getElementById("asb-station-title").textContent = `${data.station?.name} (${data.station?.river})`;
  document.getElementById("asb-window-text").textContent = `Expected Window: ${alert.expected_window || "Normal conditions"}`;
  document.getElementById("asb-rationale-text").textContent = alert.rationale || "";

  // Update card badge in overview list
  const cardBadge = document.getElementById(`card-badge-${data.station?.id}`);
  if (cardBadge) {
    cardBadge.className = badge.className;
    cardBadge.innerHTML = badge.innerHTML;
  }
}

function updateMapMarker(stationId, level) {
  const marker = mapMarkers[stationId];
  if (!marker) return;

  let color = "#10b981"; // normal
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
    btn.className = "peak-btn";
    btn.textContent = `Peak ${idx + 1}: ${p.date} (${p.peak_discharge_m3s} m³/s)`;
    btn.addEventListener("click", () => {
      document.getElementById("replay-date-picker").value = p.date;
      loadStationForecast(currentStationId, "replay", p.date);
    });
    container.appendChild(btn);
  });
}

// 6. Chart.js Hydrograph Rendering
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

  let labels = [];
  let dischargeValues = [];
  let glofasMedianValues = [];
  let mlMedianValues = [];
  let mlP10Values = [];
  let mlP90Values = [];
  let rainfallValues = [];

  if (data.mode === "live") {
    const history = data.history_30d || [];
    const glofas = data.glofas_7d_forecast || [];
    const ml = data.jalsanket_ml_3d_forecast || [];

    // Historical points
    history.forEach(h => {
      labels.push(h.date);
      dischargeValues.push(h.discharge_m3s);
      glofasMedianValues.push(null);
      mlMedianValues.push(null);
      mlP10Values.push(null);
      mlP90Values.push(null);
      rainfallValues.push(h.rain_mm || 0);
    });

    // Forecast points
    const mlMap = {};
    ml.forEach(m => { mlMap[m.date] = m; });

    glofas.forEach(g => {
      labels.push(g.date);
      dischargeValues.push(null);
      glofasMedianValues.push(g.median_m3s);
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
    // Replay mode hydrograph
    const hydro = data.hydrograph || [];
    hydro.forEach(h => {
      labels.push(h.date);
      dischargeValues.push(h.actual_discharge_m3s);
      glofasMedianValues.push(h.persistence_m3s);
      mlMedianValues.push(h.pred_median_m3s);
      mlP10Values.push(h.p10_m3s);
      mlP90Values.push(h.p90_m3s);
      rainfallValues.push(h.rain_mm || 0);
    });
  }

  if (hydrographChart) {
    hydrographChart.destroy();
  }

  hydrographChart = new Chart(ctx, {
    type: "line",
    data: {
      labels: labels,
      datasets: [
        {
          label: data.mode === "live" ? "Historical Discharge (GloFAS m³/s)" : "Actual River Discharge (m³/s)",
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
          label: "JalSanket p90 Upper Bound",
          data: mlP90Values,
          borderColor: "rgba(192, 132, 252, 0.4)",
          borderWidth: 1,
          pointRadius: 0,
          fill: "+1",
          backgroundColor: "rgba(192, 132, 252, 0.15)",
          yAxisID: "y"
        },
        {
          label: "JalSanket p10 Lower Bound",
          data: mlP10Values,
          borderColor: "rgba(192, 132, 252, 0.4)",
          borderWidth: 1,
          pointRadius: 0,
          fill: false,
          yAxisID: "y"
        },
        {
          label: data.mode === "live" ? "GloFAS 7-Day Ensemble Median (m³/s)" : "Persistence Baseline (m³/s)",
          data: glofasMedianValues,
          borderColor: "#94a3b8",
          borderDash: [3, 3],
          borderWidth: 2,
          pointRadius: 2,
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
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: {
        mode: "index",
        intersect: false
      },
      plugins: {
        legend: {
          display: true,
          labels: { color: "#cbd5e1", font: { size: 11 } }
        },
        tooltip: {
          backgroundColor: "#0f172a",
          borderColor: "#334155",
          borderWidth: 1
        }
      },
      scales: {
        x: {
          grid: { color: "rgba(255, 255, 255, 0.05)" },
          ticks: { color: "#94a3b8", maxTicksLimit: 12 }
        },
        y: {
          type: "linear",
          position: "left",
          grid: { color: "rgba(255, 255, 255, 0.06)" },
          ticks: { color: "#cbd5e1" },
          title: { display: true, text: "Discharge (m³/s)", color: "#94a3b8" }
        },
        yRain: {
          type: "linear",
          position: "right",
          grid: { display: false },
          ticks: { color: "#38bdf8" },
          title: { display: true, text: "Rainfall (mm)", color: "#38bdf8" },
          min: 0,
          suggestedMax: 100
        }
      }
    }
  });
}

// 7. Alert Composer Logic
function setupAlertComposer() {
  const stSelect = document.getElementById("comp-station-select");
  const vilSelect = document.getElementById("comp-village-select");
  const lvlSelect = document.getElementById("comp-level-select");
  const langSelect = document.getElementById("comp-lang-select");
  const winInput = document.getElementById("comp-window-input");

  [vilSelect, lvlSelect, langSelect, winInput].forEach(elem => {
    elem.addEventListener("change", triggerAlertPreview);
    elem.addEventListener("input", triggerAlertPreview);
  });

  // Audio voice synthesis
  document.getElementById("btn-play-voice").addEventListener("click", playVoiceAlert);
  document.getElementById("btn-stop-voice").addEventListener("click", stopVoiceAlert);

  // Send simulated alert
  document.getElementById("btn-send-simulated").addEventListener("click", sendSimulatedAlert);
  document.getElementById("btn-refresh-logs").addEventListener("click", loadAlertLogs);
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
        level: level,
        language: lang,
        village: village,
        river: st.river,
        window: windowStr
      })
    });

    if (!res.ok) throw new Error("Failed to preview alert");
    const data = await res.json();

    // Render message body
    const bodyBox = document.getElementById("composer-rendered-body");
    bodyBox.textContent = data.rendered_text;

    // Apply font family based on script
    if (data.script === "Bengali") bodyBox.style.fontFamily = "var(--font-bengali)";
    else if (data.script === "Devanagari") bodyBox.style.fontFamily = "var(--font-devanagari)";
    else bodyBox.style.fontFamily = "var(--font-sans)";

    // Update segment meter
    updateSegmentMeter(data.segment_info);

    // Voice fallback note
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

  const countText = document.getElementById("seg-counter-text");
  const badge = document.getElementById("seg-count-badge");
  const fill = document.getElementById("seg-progress-fill");

  countText.textContent = `Characters: ${info.char_count} / ${info.segments * info.multi_limit || 134}`;
  badge.textContent = `${info.segments} Segment${info.segments > 1 ? "s" : ""} (${info.encoding})`;

  // Progress bar percentage relative to 2-segment maximum (134 chars for UCS-2, 306 for GSM-7)
  const maxChars = info.encoding === "UCS-2" ? 134 : 306;
  const pct = Math.min(100, Math.round((info.char_count / maxChars) * 100));
  fill.style.width = `${pct}%`;

  fill.className = "seg-progress-fill";
  if (info.segments > 2) {
    fill.classList.add("over-limit");
    badge.textContent += " ⚠️ EXCEEDS 2-SEGMENT BUDGET";
    badge.style.color = "#ef4444";
  } else if (info.segments === 2) {
    fill.classList.add("two-seg");
    badge.style.color = "#f59e0b";
  } else {
    badge.style.color = "#10b981";
  }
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
  if (lang === "bn") {
    currentUtterance.lang = "bn-IN";
  } else if (lang === "hi" || lang === "bho" || lang === "mai") {
    currentUtterance.lang = "hi-IN"; // fallback as documented
  } else {
    currentUtterance.lang = "en-IN";
  }

  currentUtterance.rate = 0.95; // clear cadenced speaking for emergency alert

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

async function sendSimulatedAlert() {
  const stId = document.getElementById("comp-station-select").value;
  const st = stationsData.find(s => s.id === stId);
  const village = document.getElementById("comp-village-select").value;
  const level = document.getElementById("comp-level-select").value;
  const lang = document.getElementById("comp-lang-select").value;
  const recipient = document.getElementById("comp-recipient-input").value;
  const windowStr = document.getElementById("comp-window-input").value;

  try {
    const res = await fetch("/api/alerts/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        recipient: recipient,
        station_id: stId,
        village: village,
        river: st.river,
        level: level,
        language: lang,
        window: windowStr,
        provider: "mock"
      })
    });

    if (!res.ok) throw new Error("Failed to dispatch alert");
    const json = await res.json();

    const statusMsg = document.getElementById("send-status-msg");
    statusMsg.style.display = "block";
    statusMsg.textContent = `✓ Alert dispatched successfully! Message ID: ${json.message_id} (${json.segments} segment(s))`;

    setTimeout(() => { statusMsg.style.display = "none"; }, 5000);
    loadAlertLogs();

  } catch (err) {
    alert(`Dispatch error: ${err.message}`);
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
      tbody.innerHTML = `<tr><td colspan="9" style="text-align: center; color: var(--text-dim);">No alerts dispatched yet. Use the composer above to simulate an emergency alert.</td></tr>`;
      return;
    }

    logs.forEach(log => {
      const tr = document.createElement("tr");
      const tsShort = log.timestamp ? log.timestamp.split("T")[1].substring(0, 8) : "";
      tr.innerHTML = `
        <td><code style="color: #38bdf8;">${log.message_id}</code></td>
        <td>${tsShort}</td>
        <td>${log.station_id}</td>
        <td><strong>${log.village}</strong></td>
        <td><span class="badge-level badge-${log.level.toLowerCase()}">${log.level}</span></td>
        <td>${log.language}</td>
        <td>${log.segments} (${log.encoding})</td>
        <td style="max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${log.message}">${log.message}</td>
        <td><span style="color: #34d399; font-weight: 600;">SIMULATED</span></td>
      `;
      tbody.appendChild(tr);
    });

  } catch (err) {
    console.error("Failed to load alert logs:", err);
  }
}

// 8. Model Card & Metrics Table
async function loadMetricsTable() {
  try {
    const res = await fetch("/api/metrics");
    const metricsData = await res.json();
    const tbody = document.getElementById("metrics-tbody");
    tbody.innerHTML = "";

    for (const [stId, st] of Object.entries(metricsData)) {
      const stName = st.station_name;
      const river = st.river;
      const horizons = st.horizons || {};

      for (const [hKey, hData] of Object.entries(horizons)) {
        const allD = hData.all_days || {};
        const cov = hData.uncertainty_p10_p90?.empirical_coverage || 0;
        const csiWatch = hData.events_watch_level?.csi || 0;
        const csiWarning = hData.events_warning_level?.csi || 0;

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><strong>${stName}</strong></td>
          <td>${river}</td>
          <td><code style="background: rgba(255,255,255,0.06); padding: 2px 6px; border-radius: 4px;">${hKey}</code></td>
          <td style="color: #34d399; font-weight: bold;">${allD.nse_ml?.toFixed(3)}</td>
          <td style="color: #94a3b8;">${allD.nse_persistence?.toFixed(3)}</td>
          <td>${allD.rmse_ml_m3s?.toFixed(1)}</td>
          <td>${allD.mae_ml_m3s?.toFixed(1)}</td>
          <td style="color: #38bdf8; font-weight: 600;">${(cov * 100).toFixed(1)}%</td>
          <td>${csiWatch.toFixed(2)}</td>
          <td>${csiWarning.toFixed(2)}</td>
        `;
        tbody.appendChild(tr);
      }
    }
  } catch (err) {
    console.error("Failed to load metrics table:", err);
  }
}
