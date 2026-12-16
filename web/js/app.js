/**
 * JalSanket Frontend Application Logic
 * Simple, everyday-user flood status & village alert portal (EN / HI / BN)
 * with progressive disclosure dropdowns for technical charts, maps, backtest
 * metrics, operator SMS dispatch, and pilot verification worksheets.
 */

let stationsData = [];
let currentStationId = null;
let currentMode = "live"; // "live" or "replay"
let currentAuth = { authenticated: false, email: null, role: "public" };
let lastAlertLevelByStation = {};
let forecastSummaryByStation = {};
let lastForecastData = null;
let quickReplayBaseDate = "2024-09-16";
let _quickReplayTimer = null;
let currentUiLang = "en";
let hydrographChart = null;
let leafletMap = null;
let mapMarkers = {};
let speechSynth = window.speechSynthesis;
let currentUtterance = null;
let pendingConfirmAction = null;
let cachedSubscribersCount = 0;
let appConfigData = {
  replay_min_date: "2010-01-01",
  replay_max_date: "2026-12-01",
  default_replay_date: "2024-09-16"
};
let fallbackSnapshotData = null;
let leafletLoadingPromise = null;
let chartJsLoadingPromise = null;

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function getCookieValue(name) {
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

async function apiFetch(url, options = {}) {
  const opts = { ...options };
  const method = (opts.method || "GET").toUpperCase();
  opts.headers = { ...(opts.headers || {}) };
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCookieValue("jalsanket_csrf");
    if (csrf && !opts.headers["X-CSRF-Token"]) {
      opts.headers["X-CSRF-Token"] = csrf;
    }
  }
  return fetch(url, opts);
}

function showNetworkBanner(msg) {
  const banner = document.getElementById("network-fallback-banner");
  if (!banner) return;
  if (msg) {
    banner.textContent = msg;
    banner.style.display = "block";
  } else {
    banner.style.display = "none";
  }
}

async function getFallbackSnapshot() {
  if (fallbackSnapshotData) return fallbackSnapshotData;
  for (const url of ["/static/data/fallback_snapshot.json", "/data/fallback_snapshot.json"]) {
    try {
      const res = await fetch(url);
      if (res.ok) {
        fallbackSnapshotData = await res.json();
        return fallbackSnapshotData;
      }
    } catch (_e) {
      // try next path
    }
  }
  return null;
}

async function fetchJsonWithFallback(url, fallbackBuilder, timeoutMs = null) {
  const effectiveTimeout = timeoutMs ?? (fallbackBuilder ? 15000 : 20000);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), effectiveTimeout);
  try {
    const res = await fetch(url, { signal: ctrl.signal });
    clearTimeout(timer);
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      throw new Error(errBody.detail || `HTTP ${res.status}`);
    }
    const json = await res.json();
    if (res.headers.get("X-JalSanket-Offline") === "1") {
      if (json.mode === "live") json.is_live_data = false;
      showNetworkBanner(
        currentUiLang === "hi"
          ? "ऑफ़लाइन — पिछला सहेजा हुआ डेटा दिखाया जा रहा है (लाइव नहीं)।"
          : (currentUiLang === "bn"
            ? "অফলাইন — আগের সংরক্ষিত তথ্য দেখানো হচ্ছে (লাইভ নয়)।"
            : "Offline — showing cached device data (not live).")
      );
    } else {
      showNetworkBanner(null);
    }
    return json;
  } catch (err) {
    clearTimeout(timer);
    if (fallbackBuilder) {
      const fb = await fallbackBuilder();
      if (fb) {
        showNetworkBanner(
          currentUiLang === "hi"
            ? "सर्वर धीमा या ऑफ़लाइन है — सहेजा हुआ पिछला डेटा दिखाया जा रहा है (लाइव होने पर अपने आप ताज़ा होगा)।"
            : (currentUiLang === "bn"
              ? "সার্ভার ধীর বা অফলাইন — সংরক্ষিত আগের তথ্য দেখানো হচ্ছে (সর্বশেষ লাইভ নয়)।"
              : "Server waking up or offline — showing cached snapshot (not guaranteed live).")
        );
        return url.endsWith("/live") ? { ...fb, is_live_data: false } : fb;
      }
    }
    throw err;
  }
}

function ensureLeafletLoaded() {
  if (!leafletLoadingPromise) {
    leafletLoadingPromise = (async () => {
      const cssPromise = document.querySelector('link[href*="/static/assets/leaflet/leaflet.css"]')
        ? Promise.resolve()
        : new Promise((resolve) => {
          const css = document.createElement("link");
          css.rel = "stylesheet";
          css.href = "/static/assets/leaflet/leaflet.css";
          css.onload = resolve;
          css.onerror = resolve;
          document.head.appendChild(css);
        });
      const jsPromise = window.L
        ? Promise.resolve()
        : new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = "/static/assets/leaflet/leaflet.js";
          script.onload = resolve;
          script.onerror = reject;
          document.head.appendChild(script);
        });
      const geoPromise = fetch("/static/data/regional-map.json").then((r) => {
        if (!r.ok) throw new Error("Regional geography unavailable");
        return r.json();
      });
      const [, , geography] = await Promise.all([cssPromise, jsPromise, geoPromise]);
      await initMap(geography);
    })().catch(() => {
      const label = document.getElementById("map-source");
      if (label) label.textContent = "Map unavailable. Select a station from the river list.";
      leafletLoadingPromise = null;
    });
  }
  return leafletLoadingPromise;
}

function ensureChartJsLoaded() {
  if (location.pathname === "/demo" || appConfigData?.demo_mode) return Promise.resolve();
  if (window.Chart) return Promise.resolve();
  if (chartJsLoadingPromise) return chartJsLoadingPromise;
  chartJsLoadingPromise = new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js";
    script.onload = () => {
      if (lastForecastData) renderHydrograph(lastForecastData);
      resolve();
    };
    script.onerror = () => resolve();
    document.head.appendChild(script);
  });
  return chartJsLoadingPromise;
}

// Localized metadata for stations, rivers, places, and demo villages
const PLACE_I18N = {
  stations: {
    darakeswar_arambagh: {
      en: "Darakeswar — Arambagh, Hooghly (WB)",
      hi: "द्वारकेश्वर नदी — आरामबाग, हुगली (पश्चिम बंगाल)",
      bn: "দ্বারকেশ্বর নদী — আরামবাগ, হুগলি (পশ্চিমবঙ্গ)"
    },
    damodar_udaynarayanpur: {
      en: "Damodar — Udaynarayanpur, Howrah (WB)",
      hi: "दामोदर नदी — उदयनारायणपुर, हावड़ा (पश्चिम बंगाल)",
      bn: "দামোদর নদী — উদয়নারায়ণপুর, হাওড়া (পশ্চিমবঙ্গ)"
    },
    kosi_kursela: {
      en: "Kosi — Kursela, Katihar (Bihar)",
      hi: "कोसी नदी — कुरसेला, कटिहार (बिहार)",
      bn: "কোশী নদী — কুরসেলা, কাটিহার (বিহার)"
    },
    gandak_hajipur: {
      en: "Gandak — Hajipur, Vaishali (Bihar)",
      hi: "गंडक नदी — हाजीपुर, वैशाली (बिहार)",
      bn: "গণ্ডক নদী — হাজিপুর, বৈশালী (বিহার)"
    }
  },
  rivers: {
    Darakeswar: { en: "Darakeswar", hi: "द्वारकेश्वर", bn: "দ্বারকেশ্বর" },
    Damodar: { en: "Damodar", hi: "दामोदर", bn: "দামোদর" },
    Kosi: { en: "Kosi", hi: "कोसी", bn: "কোশী" },
    Gandak: { en: "Gandak", hi: "गंडक", bn: "গণ্ডক" }
  },
  villages: {
    Arambagh: { en: "Arambagh", hi: "आरामबाग", bn: "আরামবাগ" },
    Goghat: { en: "Goghat", hi: "गोघाट", bn: "গোঘাট" },
    Khanakul: { en: "Khanakul", hi: "खानाकुल", bn: "খানাকুল" },
    Pursurah: { en: "Pursurah", hi: "पुरशुरा", bn: "পুরশুড়া" },
    Udaynarayanpur: { en: "Udaynarayanpur", hi: "उदयनारायणपुर", bn: "উদয়নারায়ণপুর" },
    Amta: { en: "Amta", hi: "आमता", bn: "আমতা" },
    Kursela: { en: "Kursela", hi: "कुरसेला", bn: "কুরসেলা" },
    Baltara: { en: "Baltara", hi: "बलतारा", bn: "বলতারা" },
    Hajipur: { en: "Hajipur", hi: "हाजीपुर", bn: "হাজিপুর" },
    Sonepur: { en: "Sonepur", hi: "सोनपुर", bn: "সোনপুর" }
  }
};

function locStationName(st) {
  if (!st) return "";
  return PLACE_I18N.stations[st.id]?.[currentUiLang] || st.name;
}

function locRiverName(river) {
  return PLACE_I18N.rivers[river]?.[currentUiLang] || river || "";
}

function locVillageName(village) {
  return PLACE_I18N.villages[village]?.[currentUiLang] || village || "";
}

// Complete Plain-Language Dictionary (EN / HI / BN)
const I18N = {
  en: {
    skipToMain: "Skip to main content",
    uiLangLabel: "Language:",
    themeLabel: "Theme:",
    themeLight: "Light",
    themeDark: "Dark",
    textSizeLabel: "Text:",
    publicViewer: "Public view",
    signedInPrefix: "Operator:",
    operatorSignin: "Operator login",
    signOut: "Sign out",
    emergencyHelpline: "Helpline: 112",
    brandTitle: "JalSanket (জলসংকেত / जलसंकेत)",
    brandSubtitle: "Last-mile flood communication layer for West Bengal & Bihar (with human approval)",
    tabStatus: "Flood Status",
    tabAlerts: "Village Alerts (SMS)",
    tabLearn: "Learn & Guides",
    tabInfo: "Accuracy & Info",
    tabShortStatus: "Status",
    tabShortAlerts: "Alerts",
    tabShortLearn: "Learn",
    tabShortInfo: "About",
    pickRiverHeading: "1. Choose your river / area",
    myVillageLabel: "My area near river (saved on device):",
    btnShareStatus: "Share Status",
    btnPrintNotice: "Print Panchayat Notice",
    learnHeading: "Flood Knowledge & Official Sources",
    feedNoticeTitle: "Data notice:",
    risingFast: "Water rising fast",
    whatToDoTitle: "What to do right now:",
    btnOpenAlertComposer: "Open Village SMS / Voice Alert",
    outlook3DayHeading: "2. Next 3 days outlook",
    rainCaveatSummary: "Rain & sudden flood warning note (tap to read)",
    mapSummary: "River Map: locations & dot meanings (tap to open)",
    graphSummary: "River flow graph & test past floods (2010–2026 — tap to open)",
    mapBtnAll: "Show all 4 rivers",
    mapBtnSelected: "Zoom to selected river",
    legDotGreen: "Green: Normal model tier",
    legDotGrey: "Grey: No current forecast",
    legDotYellow: "Yellow: Watch (Be Careful)",
    legDotOrange: "Orange: Warning (Flood Risk)",
    legDotRed: "Red: Danger (High Risk)",
    legDotRing: "Dark Ring: Selected river",
    mapWhatDotMeans: "What each dot shows: A ~5 km computer river checkpoint (GloFAS), NOT a physical CWC gauge or flooded village boundary. Phase 2 plans Sentinel-1 satellite flood-area mapping.",
    mapPopupVillages: "Example areas",
    mapPopupStatus: "Status",
    mapPopupSelected: "Currently selected",
    btnLiveMode: "Current Forecast",
    btnReplayMode: "Test Past Floods (2010–2026)",
    hindcastModeTitle: "Past Flood Replay:",
    hindcastModeDesc: "See what the model predicted before a real past flood:",
    btnRunReplay: "Show Past Flood",
    quickPeaksLabel: "Major past floods:",
    mapCardTitle: "River Map (West Bengal & Bihar)",
    consensusSummary: "Technical details: thresholds & model agreement (tap to open)",
    composeHeading: "Make a Village Alert Message",
    compStationLabel: "1. River & Area",
    compVillageLabel: "2. Example Village",
    compVillageHelp: "Demo placeholder names only; real pilot villages will be finalized locally.",
    compLevelLabel: "3. Risk Level",
    optWatch: "Watch (Be careful)",
    optWarning: "Warning (Prepare / Move elderly)",
    optDanger: "Danger (Move to high ground)",
    compLangLabel: "4. Message Language",
    compWindowLabel: "5. When water may rise",
    win24: "Within next 24 hours",
    win48: "In 24–48 hours",
    win72: "In 48–72 hours",
    previewHeading: "Message Preview (For Basic Phones)",
    draftNoticeText: "Draft message (needs local native-speaker review). Prototype demo only — not an official warning.",
    btnVoicePreview: "Listen (Voice)",
    btnStopVoice: "Stop",
    btnCopyNotice: "Copy Message",
    deliveryDetailsSummary: "Test SMS sending & gateway settings (Operator tools — tap to open)",
    authLockText: "Sign in as an authorized operator to send test SMS logs or manage phone numbers.",
    btnOperatorSignin: "Operator login",
    liveChannelWarning: "Live SMS channel selected: Sending will transmit a real SMS and ask for confirmation.",
    compRecipientLabel: "Test phone number",
    compProviderLabel: "SMS Channel",
    colChannel: "Channel",
    colStatus: "Status",
    btnSendSim: "Send simulated alert (log only)",
    btnSendLive: "Send live SMS (confirmation required)",
    directorySummary: "Registered recipient phone directory (Operator — tap to open)",
    directoryHelp: "Add verified field test numbers or broadcast to registered station officers.",
    btnBroadcastStation: "Broadcast to registered numbers",
    subNameLabel: "Contact name",
    subPhoneLabel: "Phone number",
    subLangLabel: "Preferred language",
    btnAddContact: "Add contact",
    auditLogSummary: "Sent test message history (tap to view)",
    btnRefreshLog: "Refresh",
    pilotSheetSummary: "2027 Pilot Field Sheet: Shelters & safe roads worksheet (tap to open)",
    pilotSheetHelp: "Blank worksheet for Panchayat/Block consultations. Fill only with verified local information.",
    pilotShelterLabel: "Verified elevated shelter / high ground",
    pilotRouteLabel: "Safe road & first road cut off",
    pilotPartnerLabel: "Local contact role (Panchayat / Teacher / NGO)",
    pilotFallbackLabel: "Non-SMS backup channels",
    btnCopySheet: "Copy worksheet",
    btnPrintSheet: "Print",
    aboutHeading: "About JalSanket (Last-Mile Layer)",
    aboutSummary: "JalSanket is a last-mile flood communication layer — NOT a claim of a better forecast. CWC, state water departments, IMD, and Google already publish forecasts; JalSanket combines official and open signals, links checkpoints to villages, and prepares plain-language local alerts with human approval before sending.",
    helplinePrefix: "Emergency Helpline:",
    aboutSourcesSummary: "Where the data comes from & honest limitations (tap to read)",
    aboutSourcesBody: "Data comes from Copernicus GloFAS v4 and Open-Meteo Weather feeds (not physical CWC river gauges). SMS is currently simulated. ~5 km global grids cannot predict sudden embankment breaches, localized flash floods, or unannounced dam gate openings.",
    metricsMatrixSummary: "Technical accuracy report: 2010–2026 Walk-Forward scores (tap to view)",
    modelTruthSummary: "Walk-Forward (2010–2026) and Leave-One-Year-Out cross-validation against GloFAS reanalysis (1997–2026) with non-crossing [p10, p90] bounds.",
    snapshotsSummary: "Daily live forecast comparison log (tap to view)",
    snapshotsHelp: "Logs daily live predictions vs. GloFAS forecasts so accuracy can be verified fairly during future floods.",
    btnRefreshSnapshots: "Refresh",
    aboutRoadmapSummary: "2027 Village Pilot & future plans (tap to read)",
    roadmapDisclosure: "Honest Disclosure: No field deployment, physical CWC gauge calibration, or commercial SMS delivery is active today.",
    roadmapItem1: "2027 Monsoon Pilot in 3–4 flood-prone villages: verify shelters, safe roads, local-language phrasing, and SMS comprehension.",
    roadmapItem2: "Independent comparison against physical CWC gauges and live snapshot logs.",
    roadmapItem3: "TRAI DLT registration for real Indian SMS and Sentinel-1 flood mapping.",
    authModalTitle: "Operator login",
    authModalHelp: "Sign in with a whitelisted email (ADMIN_WHITELIST_EMAILS) to test SMS logs and manage contacts.",
    authEmailLabel: "Operator email",
    btnRequestOtp: "Send 4-digit code",
    authOtpLabel: "4-digit code",
    btnVerifyOtp: "Verify & sign in",
    btnChangeEmail: "Change email",
    confirmModalTitle: "Confirm alert dispatch",
    confirmModalHelp: "Review severity, channel, recipients, and full message before sending.",
    btnConfirmSend: "Confirm & send",
    btnCancel: "Cancel",
    btnClose: "Close",
    a11yModalTitle: "Accessibility",
    a11yModalBody: "Follows GIGW & WCAG 2.1 AA principles: keyboard access, A-/A/A+ text size, clear labels alongside colours, and Bengali/Devanagari Unicode support.",
    footerDisclaimer: "Prototype for demonstration. Not an official warning. Follow IMD, CWC and State Disaster Management Authority advisories.",
    footerSources: "Data: Open-Meteo.com, Copernicus / GloFAS",
    footerUpdatedLabel: "Updated:",
    a11yLink: "Accessibility",
    footerEmergency: "Emergency: 112",
    sevNormal: "Safe (Normal)",
    sevWatch: "Watch (Be Careful)",
    sevWarning: "Warning (Flood Risk)",
    sevDanger: "Danger (High Flood Risk)",
    day1Label: "Tomorrow (Day 1)",
    day2Label: "Day 2",
    day3Label: "Day 3",
    replayDay1: "Replay day 1",
    replayDay2: "Replay day 2",
    replayDay3: "Replay day 3",
    snapDay1: "Snapshot +1d",
    snapDay2: "Snapshot +2d",
    snapDay3: "Snapshot +3d",
    rainLabel: "Rain",
    flowLabel: "River flow",
    mmUnit: "mm",
    modelNodeNote: "Modelled river estimate (not a physical gauge)",
    viewGraphLink: "View River Graph →",
    chartTitleLive: "River Flow Graph (Last 30 days & Next 3–7 days)",
    sourcesSideHeading: "River forecasts and official bulletins",
    demoArchive: "Offline demonstration. The archive ends on {date}. Live data requests are switched off.",
    pastRun: "Historical",
    chartTitleArchive: "Offline Historical Data Graph (Not Live)",
    chartTitleReplay: "Past Flood Replay Graph",
    chartAxisFlow: "River Flow (m³/s)",
    chartAxisRain: "Rainfall (mm)",
    chartLegObs: "Modelled River Flow (GloFAS)",
    chartLegReanalysis: "Past River Flow (GloFAS)",
    chartLegMl: "JalSanket Forecast",
    chartLegGlofas: "GloFAS 7-Day Forecast",
    chartLegPersist: "Baseline (Today's Flow)",
    chartLegWatch: "Watch Level",
    chartLegWarn: "Warning Level",
    chartLegDanger: "Danger Level",
    chartLegRain: "Rain (mm)",
    charsLabel: "characters",
    segLabelSingular: "SMS part",
    segLabelPlural: "SMS parts",
    smsTooLong: "too long for 2 SMS parts",
    copiedNotice: "Message copied.",
    copiedSheet: "Pilot worksheet copied."
  },
  hi: {
    skipToMain: "मुख्य जानकारी पर जाएं",
    uiLangLabel: "भाषा चुनें:",
    themeLabel: "रंग:",
    themeLight: "साफ़ (हल्का)",
    themeDark: "गहरा",
    textSizeLabel: "अक्षर:",
    publicViewer: "सार्वजनिक दृश्य",
    signedInPrefix: "लॉगिन:",
    operatorSignin: "ऑपरेटर लॉगिन",
    signOut: "लॉगआउट",
    emergencyHelpline: "मदद नंबर: 112",
    brandTitle: "जलसंकेत (JalSanket)",
    brandSubtitle: "बिहार और पश्चिम बंगाल के लिए अगले 3 दिनों की बाढ़ जानकारी और सरल गाँव संदेश",
    tabStatus: "बाढ़ की स्थिति",
    tabAlerts: "गाँव संदेश (SMS)",
    tabLearn: "सीखें और मदद",
    tabInfo: "भरोसा और जानकारी",
    tabShortStatus: "स्थिति",
    tabShortAlerts: "संदेश",
    tabShortLearn: "सीखें",
    tabShortInfo: "जानकारी",
    pickRiverHeading: "1. अपनी नदी / इलाका चुनें",
    myVillageLabel: "नदी के पास मेरा इलाका (फ़ोन में सहेजा गया):",
    btnShareStatus: "स्थिति साझा करें",
    btnPrintNotice: "पंचायत सूचना प्रिंट करें",
    learnHeading: "बाढ़ जानकारी और सरकारी स्रोत",
    feedNoticeTitle: "डेटा सूचना:",
    risingFast: "पानी तेज़ी से बढ़ रहा है",
    whatToDoTitle: "अभी क्या करें:",
    btnOpenAlertComposer: "गाँव संदेश (SMS / आवाज़) देखें",
    outlook3DayHeading: "2. अगले 3 दिनों का हाल",
    rainCaveatSummary: "तेज़ बारिश व अचानक पानी बढ़ने की चेतावनी (पढ़ने के लिए दबाएं)",
    mapSummary: "नदी नक्शा: स्थान व हरे/लाल बिंदु का मतलब (खोलने के लिए दबाएं)",
    graphSummary: "नदी बहाव ग्राफ़ और पुरानी बाढ़ जाँच (2010–2026 — खोलने के लिए दबाएं)",
    mapBtnAll: "सभी 4 नदियाँ दिखाएं",
    mapBtnSelected: "चुनी हुई नदी ज़ूम करें",
    legDotGreen: "हरा: सामान्य मॉडल स्तर",
    legDotGrey: "धूसर: वर्तमान पूर्वानुमान उपलब्ध नहीं",
    legDotYellow: "पीला: सावधान (नज़र रखें)",
    legDotOrange: "नारंगी: चेतावनी (बाढ़ का डर)",
    legDotRed: "लाल: खतरा (ऊंचे स्थान जाएं)",
    legDotRing: "गहरा घेरा: चुनी गई नदी",
    mapWhatDotMeans: "नक्शे का बिंदु क्या दिखाता है: हर बिंदु ~5 किमी का कंप्यूटर नदी जांच केंद्र (GloFAS) है — यह असली सरकारी गेज या डूबे गाँव की सीमा नहीं है। डूब क्षेत्र का सैटेलाइट नक्शा अगले चरण (Phase 2) में है।",
    mapPopupVillages: "उदाहरण इलाके",
    mapPopupStatus: "स्थिति",
    mapPopupSelected: "अभी चुनी हुई नदी",
    btnLiveMode: "अभी का अनुमान",
    btnReplayMode: "पुरानी बाढ़ देखें (2010–2026)",
    hindcastModeTitle: "पुरानी बाढ़ का उदाहरण:",
    hindcastModeDesc: "देखें कि पुरानी बाढ़ से पहले मॉडल ने क्या चेतावनी दी थी:",
    btnRunReplay: "परिणाम देखें",
    quickPeaksLabel: "पुरानी बड़ी बाढ़:",
    mapCardTitle: "नदी का नक्शा (बिहार व पश्चिम बंगाल)",
    consensusSummary: "तकनीकी जानकारी: बाढ़ स्तर व मॉडल मिलान (खोलने के लिए दबाएं)",
    composeHeading: "गाँव के लिए चेतावनी संदेश बनाएं",
    compStationLabel: "1. नदी और इलाका चुनें",
    compVillageLabel: "2. उदाहरण गाँव चुनें",
    compVillageHelp: "ये केवल उदाहरण नाम हैं; असली पायलट गाँव स्थानीय लोगों के साथ तय होंगे।",
    compLevelLabel: "3. खतरे का स्तर",
    optWatch: "सतर्क रहें (निगरानी)",
    optWarning: "चेतावनी (तैयारी करें / बुजुर्गों को बचाएं)",
    optDanger: "खतरा (ऊंचे सुरक्षित स्थान जाएं)",
    compLangLabel: "4. संदेश की भाषा",
    compWindowLabel: "5. पानी बढ़ने का संभावित समय",
    win24: "अगले 24 घंटे में",
    win48: "24 से 48 घंटे में",
    win72: "48 से 72 घंटे में",
    previewHeading: "फ़ोन पर दिखने वाला संदेश",
    draftNoticeText: "यह नमूना संदेश (DRAFT) है — स्थानीय लोगों से भाषा जाँच बाकी है। यह सरकारी चेतावनी नहीं है।",
    btnVoicePreview: "आवाज़ में सुनें",
    btnStopVoice: "रोकें",
    btnCopyNotice: "संदेश कॉपी करें",
    deliveryDetailsSummary: "संदेश भेजने का परीक्षण (केवल ऑपरेटर के लिए — खोलने के लिए दबाएं)",
    authLockText: "नकली या टेस्ट SMS भेजने के लिए ऑपरेटर लॉगिन ज़रूरी है।",
    btnOperatorSignin: "ऑपरेटर लॉगिन",
    liveChannelWarning: "लाइव SMS चुना गया है: भेजने से पहले पुष्टि करनी होगी।",
    compRecipientLabel: "टेस्ट मोबाइल नंबर",
    compProviderLabel: "संदेश माध्यम",
    colChannel: "माध्यम",
    colStatus: "स्थिति",
    btnSendSim: "नकली टेस्ट संदेश भेजें (केवल लॉग)",
    btnSendLive: "असली SMS भेजें (पुष्टि ज़रूरी)",
    directorySummary: "दर्ज फ़ोन नंबर सूची (ऑपरेटर — खोलने के लिए दबाएं)",
    directoryHelp: "टेस्ट मोबाइल नंबर जोड़ें या दर्ज नंबरों पर संदेश भेजें।",
    btnBroadcastStation: "सभी दर्ज नंबरों पर भेजें",
    subNameLabel: "नाम",
    subPhoneLabel: "मोबाइल नंबर",
    subLangLabel: "पसंदीदा भाषा",
    btnAddContact: "जोड़ें",
    auditLogSummary: "भेजे गए टेस्ट संदेशों की सूची (देखने के लिए दबाएं)",
    btnRefreshLog: "ताज़ा करें",
    pilotSheetSummary: "2027 गाँव पायलट पर्चा: आश्रय व सुरक्षित रास्ते लिखने के लिए (खोलें)",
    pilotSheetHelp: "पंचायत, ब्लॉक या स्थानीय लोगों के साथ गाँव के ऊंचे आश्रय और सुरक्षित रास्ते लिखने का खाली पर्चा।",
    pilotShelterLabel: "गाँव का पक्का ऊँचा आश्रय स्थल",
    pilotRouteLabel: "सुरक्षित रास्ता और सबसे पहले डूबने वाली सड़क",
    pilotPartnerLabel: "स्थानीय मददगार (पंचायत / शिक्षक / संस्था)",
    pilotFallbackLabel: "SMS के बिना सूचना देने का तरीका",
    btnCopySheet: "पर्चा कॉपी करें",
    btnPrintSheet: "प्रिंट करें",
    aboutHeading: "जलसंकेत क्या है?",
    aboutSummary: "जलसंकेत एक लास्ट-माइल बाढ़ संदेश सेवा है — यह CWC, IMD, राज्य विभागों या Google से बेहतर पूर्वानुमान का दावा नहीं करती। यह उपलब्ध संकेतों को सरल भाषा और मानव-स्वीकृति के साथ गाँव संदेशों में बदलती है।",
    helplinePrefix: "आपातकालीन मदद नंबर:",
    aboutSourcesSummary: "डेटा कहाँ से आता है और इसकी सीमाएँ क्या हैं (पढ़ने के लिए दबाएं)",
    aboutSourcesBody: "यह डेटा Copernicus GloFAS और Open-Meteo से आता है (असली नदी गेज से नहीं)। अभी SMS सेवा नकली (Simulated) है। यह मॉडल अचानक बांध टूटने, डैम के अचानक गेट खुलने या स्थानीय तेज़ बारिश की पूरी गारंटी नहीं दे सकता।",
    metricsMatrixSummary: "तकनीकी जाँच रिपोर्ट: 2010–2026 के मॉडल आँकड़े (देखने के लिए दबाएं)",
    modelTruthSummary: "यह जाँच 2010–2026 वॉक-फ़ॉरवर्ड और 1997–2026 GloFAS डेटा पर की गई है।",
    snapshotsSummary: "रोज़ाना के लाइव अनुमान तुलना लॉग (देखने के लिए दबाएं)",
    snapshotsHelp: "भविष्य में असली नदी गेज और GloFAS से मिलान करने के लिए रोज़ का अनुमान यहाँ दर्ज होता है।",
    btnRefreshSnapshots: "ताज़ा करें",
    aboutRoadmapSummary: "2027 का गाँव पायलट और आगे की योजना (पढ़ने के लिए दबाएं)",
    roadmapDisclosure: "साफ़ जानकारी: अभी किसी गाँव में असली तैनाती या व्यावसायिक SMS सेवा शुरू नहीं हुई है।",
    roadmapItem1: "2027 के मानसून में 3–4 गाँवों में पायलट: सुरक्षित रास्ते, आश्रय और स्थानीय भाषा की समझ की जाँच।",
    roadmapItem2: "असली नदी गेज (CWC) और लाइव लॉग के साथ सटीकता की जाँच।",
    roadmapItem3: "भारत में असली SMS के लिए TRAI DLT पंजीकरण और उपग्रह बाढ़ नक्शा।",
    authModalTitle: "ऑपरेटर लॉगिन",
    authModalHelp: "टेस्ट संदेश भेजने के लिए अधिकृत ईमेल (ADMIN_WHITELIST_EMAILS) से लॉगिन करें।",
    authEmailLabel: "ऑपरेटर ईमेल",
    btnRequestOtp: "4-अंकों का कोड भेजें",
    authOtpLabel: "4-अंकों का कोड",
    btnVerifyOtp: "जांचें और लॉगिन करें",
    btnChangeEmail: "ईमेल बदलें",
    confirmModalTitle: "संदेश भेजने की पुष्टि करें",
    confirmModalHelp: "भेजने से पहले स्तर, माध्यम और पूरा संदेश पढ़ लें।",
    btnConfirmSend: "पुष्टि करें और भेजें",
    btnCancel: "रद्द करें",
    btnClose: "बंद करें",
    a11yModalTitle: "सुगम्यता जानकारी",
    a11yModalBody: "यह पोर्टल बड़े अक्षर (A+/A-), साफ़ रंग, कीबोर्ड और हिंदी/बंगाली भाषा का पूरा समर्थन करता है।",
    footerDisclaimer: "यह केवल प्रदर्शन के लिए प्रोटोटाइप है, सरकारी चेतावनी नहीं। हमेशा IMD, CWC और आपदा प्रबंधन विभाग की सलाह मानें।",
    footerSources: "डेटा स्रोत: Open-Meteo.com, Copernicus / GloFAS",
    footerUpdatedLabel: "अपडेट:",
    a11yLink: "सुगम्यता",
    footerEmergency: "मदद: 112",
    sevNormal: "सुरक्षित (सामान्य)",
    sevWatch: "सावधान (नज़र रखें)",
    sevWarning: "चेतावनी (बाढ़ का डर)",
    sevDanger: "खतरा (तुरंत सुरक्षित स्थान जाएं)",
    day1Label: "कल (पहला दिन)",
    day2Label: "परसों (दूसरा दिन)",
    day3Label: "तीसरा दिन",
    replayDay1: "रीप्ले दिन 1",
    replayDay2: "रीप्ले दिन 2",
    replayDay3: "रीप्ले दिन 3",
    snapDay1: "संग्रह दिन 1",
    snapDay2: "संग्रह दिन 2",
    snapDay3: "संग्रह दिन 3",
    rainLabel: "बारिश",
    flowLabel: "बहाव",
    mmUnit: "मिमी",
    modelNodeNote: "कंप्यूटर मॉडल अनुमान (असली गेज नहीं)",
    viewGraphLink: "नदी ग्राफ़ देखें →",
    chartTitleLive: "नदी के पानी का ग्राफ़ (पिछले 30 दिन और अगले दिन)",
    sourcesSideHeading: "नदी के पूर्वानुमान और आधिकारिक बुलेटिन",
    demoArchive: "ऑफ़लाइन डेमो। संग्रह में {date} तक के आँकड़े हैं। लाइव डेटा बंद है।",
    pastRun: "ऐतिहासिक",
    chartTitleArchive: "पुरानी संग्रहीत जानकारी (लाइव नहीं)",
    chartTitleReplay: "पुरानी बाढ़ का ग्राफ़",
    chartAxisFlow: "नदी बहाव (m³/s)",
    chartAxisRain: "बारिश (मिमी)",
    chartLegObs: "नदी बहाव (GloFAS मॉडल)",
    chartLegReanalysis: "पिछला नदी बहाव (GloFAS)",
    chartLegMl: "जलसंकेत अनुमान",
    chartLegGlofas: "GloFAS 7-दिन अनुमान",
    chartLegPersist: "आज जैसा ही बहाव (तुलना)",
    chartLegWatch: "सावधान स्तर",
    chartLegWarn: "चेतावनी स्तर",
    chartLegDanger: "खतरा स्तर",
    chartLegRain: "बारिश (मिमी)",
    charsLabel: "अक्षर",
    segLabelSingular: "SMS हिस्सा",
    segLabelPlural: "SMS हिस्से",
    smsTooLong: "2 SMS से बड़ा है",
    copiedNotice: "संदेश कॉपी हो गया।",
    copiedSheet: "पायलट पर्चा कॉपी हो गया।"
  },
  bn: {
    skipToMain: "মূল তথ্যে যান",
    uiLangLabel: "ভাষা:",
    themeLabel: "রঙ:",
    themeLight: "হালকা",
    themeDark: "গাঢ়",
    textSizeLabel: "অক্ষর:",
    publicViewer: "সাধারণ দর্শক",
    signedInPrefix: "লগইন:",
    operatorSignin: "অপারেটর লগইন",
    signOut: "লগআউট",
    emergencyHelpline: "সাহায্য: 112",
    brandTitle: "জলসংকেত (JalSanket)",
    brandSubtitle: "পশ্চিমবঙ্গ ও বিহারের জন্য ১–৩ দিনের সহজ বন্যা পূর্বাভাস ও গ্রামের বার্তা",
    tabStatus: "বন্যার অবস্থা",
    tabAlerts: "গ্রামের বার্তা (SMS)",
    tabLearn: "জানুন ও সহায়তা",
    tabInfo: "তথ্য ও ভরসা",
    tabShortStatus: "অবস্থা",
    tabShortAlerts: "বার্তা",
    tabShortLearn: "জানুন",
    tabShortInfo: "তথ্য",
    pickRiverHeading: "১. আপনার নদী / এলাকা বেছে নিন",
    myVillageLabel: "নদীর কাছে আমার এলাকা (ডিভাইসে সংরক্ষিত):",
    btnShareStatus: "অবস্থা শেয়ার করুন",
    btnPrintNotice: "পঞ্চায়েত নোটিশ প্রিন্ট করুন",
    learnHeading: "বন্যা তথ্য ও সরকারি উৎস",
    feedNoticeTitle: "তথ্য বিজ্ঞপ্তি:",
    risingFast: "জল দ্রুত বাড়ছে",
    whatToDoTitle: "এখনই কী করবেন:",
    btnOpenAlertComposer: "গ্রামের SMS / ভয়েস বার্তা দেখুন",
    outlook3DayHeading: "২. আগামী ৩ দিনের অবস্থা",
    rainCaveatSummary: "বৃষ্টি ও হঠাৎ বন্যার সতর্কতা নোট (পড়তে চাপুন)",
    mapSummary: "নদীর মানচিত্র: অবস্থান ও সবুজ/লাল বিন্দুর অর্থ (খুলতে চাপুন)",
    graphSummary: "নদীর প্রবাহ গ্রাফ ও পুরনো বন্যা পরীক্ষা (২০১০–২০২৬ — খুলতে চাপুন)",
    mapBtnAll: "সব ৪টি নদী দেখান",
    mapBtnSelected: "নির্বাচিত নদী জুম করুন",
    legDotGreen: "সবুজ: মডেলের স্বাভাবিক স্তর",
    legDotGrey: "ধূসর: বর্তমান পূর্বাভাস পাওয়া যাচ্ছে না",
    legDotYellow: "হলুদ: নজরদারি (সাবধান)",
    legDotOrange: "কমলা: সতর্কতা (বন্যার ঝুঁকি)",
    legDotRed: "লাল: বিপদ (উঁচু আশ্রয়ে যান)",
    legDotRing: "গাঢ় বৃত্ত: নির্বাচিত নদী",
    mapWhatDotMeans: "মানচিত্রের বিন্দু কী বোঝায়: প্রতিটি বিন্দু প্রায় ৫ কিমি কম্পিউটার নদী পরীক্ষা কেন্দ্র (GloFAS) — এটি সরাসরি সরকারি গেজ বা প্লাবিত গ্রামের সীমানা নয়। স্যাটেলাইট বন্যা-মানচিত্র পরবর্তী ধাপে (Phase 2) যুক্ত হবে।",
    mapPopupVillages: "নমুনা এলাকা",
    mapPopupStatus: "অবস্থা",
    mapPopupSelected: "বর্তমানে নির্বাচিত",
    btnLiveMode: "বর্তমান পূর্বাভাস",
    btnReplayMode: "পুরনো বন্যা দেখুন (২০১০–২০২৬)",
    hindcastModeTitle: "পুরনো বন্যার পরীক্ষা:",
    hindcastModeDesc: "দেখুন পুরনো বন্যার আগে মডেল কী পূর্বাভাস দিয়েছিল:",
    btnRunReplay: "ফলাফল দেখুন",
    quickPeaksLabel: "পুরনো বড় বন্যা:",
    mapCardTitle: "নদীর মানচিত্র (পশ্চিমবঙ্গ ও বিহার)",
    consensusSummary: "প্রযুক্তিগত বিবরণ: বিপদসীমা ও মডেল মিল (খুলতে চাপুন)",
    composeHeading: "গ্রামের সতর্কবার্তা তৈরি করুন",
    compStationLabel: "১. নদী ও এলাকা",
    compVillageLabel: "২. উদাহরণ গ্রাম",
    compVillageHelp: "শুধুমাত্র নমুনা নাম; আসল পাইলট গ্রাম স্থানীয়ভাবে ঠিক হবে।",
    compLevelLabel: "৩. ঝুঁকির স্তর",
    optWatch: "নজরদারি (সাবধান থাকুন)",
    optWarning: "সতর্কতা (প্রস্তুতি নিন)",
    optDanger: "বিপদ (উঁচু আশ্রয়ে যান)",
    compLangLabel: "৪. বার্তার ভাষা",
    compWindowLabel: "৫. জল বাড়ার সম্ভাব্য সময়",
    win24: "আগামী ২৪ ঘণ্টার মধ্যে",
    win48: "২৪ থেকে ৪৮ ঘণ্টায়",
    win72: "৪৮ থেকে ৭২ ঘণ্টায়",
    previewHeading: "ফোনে যেমন বার্তা দেখাবে",
    draftNoticeText: "এটি খসড়া বার্তা (DRAFT) — স্থানীয় মানুষের দ্বারা যাচাই বাকি। এটি সরকারি সতর্কতা নয়।",
    btnVoicePreview: "শুনুন (ভয়েস)",
    btnStopVoice: "থামান",
    btnCopyNotice: "বার্তা কপি করুন",
    deliveryDetailsSummary: "পরীক্ষামূলক SMS পাঠানো (অপারেটর টুলস — খুলুন)",
    authLockText: "টেস্ট SMS লগ পাঠাতে অপারেটর লগইন প্রয়োজন।",
    btnOperatorSignin: "অপারেটর লগইন",
    liveChannelWarning: "লাইভ SMS নির্বাচিত: পাঠানোর আগে নিশ্চিত করতে হবে।",
    compRecipientLabel: "টেস্ট ফোন নম্বর",
    compProviderLabel: "SMS মাধ্যম",
    colChannel: "মাধ্যম",
    colStatus: "অবস্থা",
    btnSendSim: "নকল (Simulated) বার্তা পাঠান",
    btnSendLive: "আসল SMS পাঠান (নিশ্চিতকরণ প্রয়োজন)",
    directorySummary: "নিবন্ধিত ফোন নম্বর তালিকা (অপারেটর — খুলুন)",
    directoryHelp: "পরীক্ষামূলক নম্বর যোগ করুন বা নিবন্ধিত নম্বরে পাঠান।",
    btnBroadcastStation: "সব নিবন্ধিত নম্বরে পাঠান",
    subNameLabel: "নাম",
    subPhoneLabel: "ফোন নম্বর",
    subLangLabel: "পছন্দের ভাষা",
    btnAddContact: "যোগ করুন",
    auditLogSummary: "পাঠানো টেস্ট বার্তার তালিকা (দেখতে চাপুন)",
    btnRefreshLog: "রিফ্রেশ",
    pilotSheetSummary: "২০২৭ পাইলট ফিল্ড শিট: আশ্রয় ও নিরাপদ রাস্তা লেখার পাতা (খুলুন)",
    pilotSheetHelp: "পঞ্চায়েত বা স্থানীয়দের সাথে উঁচু আশ্রয় ও নিরাপদ রাস্তা লেখার খালি ফর্ম।",
    pilotShelterLabel: "যাচাইকৃত উঁচু আশ্রয়কেন্দ্র",
    pilotRouteLabel: "নিরাপদ রাস্তা ও আগে ডোবা রাস্তা",
    pilotPartnerLabel: "স্থানীয় যোগাযোগ (পঞ্চায়েত / শিক্ষক / সংস্থা)",
    pilotFallbackLabel: "SMS ছাড়া বিকল্প প্রচার",
    btnCopySheet: "ফর্ম কপি করুন",
    btnPrintSheet: "প্রিন্ট",
    aboutHeading: "জলসংকেত কী?",
    aboutSummary: "জলসংকেত হলো লাস্ট-মাইল বন্যা যোগাযোগ স্তর — এটি CWC, IMD বা Google-এর পূর্বাভাসের চেয়ে ভালো বলে দাবি করে না। এটি প্রাপ্ত তথ্যকে সহজ স্থানীয় ভাষায় ও মানুষের অনুমোদন সাপেক্ষে গ্রামের বার্তায় রূপ দেয়।",
    helplinePrefix: "জরুরি সাহায্য নম্বর:",
    aboutSourcesSummary: "তথ্যের উৎস ও সীমাবদ্ধতা (পড়তে চাপুন)",
    aboutSourcesBody: "তথ্য Copernicus GloFAS ও Open-Meteo থেকে আসে (সরাসরি নদী গেজ নয়)। বর্তমানে SMS পাঠানো নকল (Simulated)। হঠাৎ বাঁধ ভাঙা বা ড্যাম গেট খোলা এই মডেল ধরতে পারে না।",
    metricsMatrixSummary: "প্রযুক্তিগত পরীক্ষা: ২০১০–২০২৬ মডেল স্কোর (দেখতে চাপুন)",
    modelTruthSummary: "২০১০–২০২৬ ওয়াক-ফরোয়ার্ড ও ১৯৯৭–২০২৬ GloFAS তথ্যের উপর যাচাই করা হয়েছে।",
    snapshotsSummary: "দৈনিক লাইভ পূর্বাভাস তুলনা লগ (দেখতে চাপুন)",
    snapshotsHelp: "ভবিষ্যতে আসল গেজ ও GloFAS-এর সাথে তুলনার জন্য দৈনিক পূর্বাভাস এখানে সংরক্ষিত হয়।",
    btnRefreshSnapshots: "রিফ্রেশ",
    aboutRoadmapSummary: "২০২৭ গ্রাম পাইলট ও ভবিষ্যৎ পরিকল্পনা (পড়তে চাপুন)",
    roadmapDisclosure: "স্বচ্ছ ঘোষণা: এখনও কোনো মাঠে পরীক্ষা বা বাণিজ্যিক SMS চালু হয়নি।",
    roadmapItem1: "২০২৭ বর্ষায় ৩–৪টি গ্রামে পাইলট: আশ্রয়, নিরাপদ রাস্তা ও ভাষার সহজতা যাচাই।",
    roadmapItem2: "আসল CWC গেজ ও লাইভ লগের সাথে নিরপেক্ষ তুলনা।",
    roadmapItem3: "ভারতীয় SMS-এর জন্য TRAI DLT ও স্যাটেলাইট বন্যা মানচিত্র।",
    authModalTitle: "অপারেটর লগইন",
    authModalHelp: "টেস্ট লগ পাঠাতে অনুমোদিত ইমেইল দিয়ে লগইন করুন।",
    authEmailLabel: "অপারেটর ইমেইল",
    btnRequestOtp: "৪-অঙ্কের কোড পাঠান",
    authOtpLabel: "৪-অঙ্কের কোড",
    btnVerifyOtp: "যাচাই ও লগইন",
    btnChangeEmail: "ইমেইল বদলান",
    confirmModalTitle: "বার্তা পাঠানো নিশ্চিত করুন",
    confirmModalHelp: "পাঠানোর আগে স্তর, মাধ্যম ও বার্তাটি দেখে নিন।",
    btnConfirmSend: "নিশ্চিত করে পাঠান",
    btnCancel: "বাতিল",
    btnClose: "বন্ধ করুন",
    a11yModalTitle: "সহজলভ্যতা",
    a11yModalBody: "বড় অক্ষর (A+/A-), স্পষ্ট রঙ ও বাংলা/হিন্দি ইউনিকোড সমর্থিত।",
    footerDisclaimer: "প্রদর্শনের জন্য প্রোটোটাইপ, সরকারি সতর্কতা নয়। সবসময় IMD, CWC ও প্রশাসনের পরামর্শ মেনে চলুন।",
    footerSources: "তথ্য: Open-Meteo.com, Copernicus / GloFAS",
    footerUpdatedLabel: "আপডেট:",
    a11yLink: "সহজলভ্যতা",
    footerEmergency: "জরুরি: 112",
    sevNormal: "নিরাপদ (স্বাভাবিক)",
    sevWatch: "নজরদারি (সাবধান)",
    sevWarning: "সতর্কতা (বন্যার ঝুঁকি)",
    sevDanger: "বিপদ (উঁচু আশ্রয়ে যান)",
    day1Label: "আগামীকাল (দিন ১)",
    day2Label: "পরশু (দিন ২)",
    day3Label: "তৃতীয় দিন",
    replayDay1: "রিপ্লে দিন ১",
    replayDay2: "রিপ্লে দিন ২",
    replayDay3: "রিপ্লে দিন ৩",
    snapDay1: "সংগ্রহ দিন ১",
    snapDay2: "সংগ্রহ দিন ২",
    snapDay3: "সংগ্রহ দিন ৩",
    rainLabel: "বৃষ্টি",
    flowLabel: "জলপ্রবাহ",
    mmUnit: "মিমি",
    modelNodeNote: "মডেল অনুমান (সরাসরি গেজ নয়)",
    viewGraphLink: "নদীর গ্রাফ দেখুন →",
    chartTitleLive: "নদীর জলপ্রবাহ গ্রাফ (গত ৩০ দিন ও আগামী দিন)",
    sourcesSideHeading: "নদীর পূর্বাভাস ও সরকারি বুলেটিন",
    demoArchive: "অফলাইন ডেমো। {date} পর্যন্ত তথ্য সংরক্ষিত আছে। লাইভ তথ্য আনা বন্ধ আছে।",
    pastRun: "ঐতিহাসিক",
    chartTitleArchive: "পুরনো সংরক্ষিত তথ্য (লাইভ নয়)",
    chartTitleReplay: "পুরনো বন্যার গ্রাফ",
    chartAxisFlow: "জলপ্রবাহ (m³/s)",
    chartAxisRain: "বৃষ্টিপাত (মিমি)",
    chartLegObs: "নদীর প্রবাহ (GloFAS)",
    chartLegReanalysis: "পুরনো প্রবাহ (GloFAS)",
    chartLegMl: "জলসংকেত পূর্বাভাস",
    chartLegGlofas: "GloFAS ৭-দিন পূর্বাভাস",
    chartLegPersist: "আজকের প্রবাহ (তুলনা)",
    chartLegWatch: "নজরদারি সীমা",
    chartLegWarn: "সতর্কতা সীমা",
    chartLegDanger: "বিপদ সীমা",
    chartLegRain: "বৃষ্টি (মিমি)",
    charsLabel: "অক্ষর",
    segLabelSingular: "SMS অংশ",
    segLabelPlural: "SMS অংশ",
    smsTooLong: "২টি SMS-এর চেয়ে বড়",
    copiedNotice: "বার্তা কপি হয়েছে।",
    copiedSheet: "ফর্ম কপি হয়েছে।"
  }
};

function t(key) {
  return (I18N[currentUiLang] && I18N[currentUiLang][key]) || I18N.en[key] || key;
}

function buildLocalizedWindowText(rawWindow) {
  const w = String(rawWindow || "").toLowerCase();
  if (currentUiLang === "hi") {
    if (w.includes("0") && w.includes("24") && !w.includes("48")) return "अगले 24 घंटे के भीतर";
    if (w.includes("24") && w.includes("48")) return "24 से 48 घंटे में";
    if (w.includes("48") && w.includes("72")) return "48 से 72 घंटे में";
    return "अगले 3 दिनों में बाढ़ का खतरा नहीं";
  }
  if (currentUiLang === "bn") {
    if (w.includes("0") && w.includes("24") && !w.includes("48")) return "আগামী ২৪ ঘণ্টার মধ্যে";
    if (w.includes("24") && w.includes("48")) return "২৪ থেকে ৪৮ ঘণ্টায়";
    if (w.includes("48") && w.includes("72")) return "৪৮ থেকে ৭২ ঘণ্টায়";
    return "আগামী ৩ দিনে বন্যার ঝুঁকি নেই";
  }
  return rawWindow || "No flood expected in next 72 hours";
}

function resolveRunState(data) {
  if (!data) return "stale";
  if (data.mode === "replay") return "replay";
  if (appConfigData?.demo_mode || location.pathname === "/demo" || data.open_meteo_status?.is_seeded_archive) return "demo_replay";
  if (data.is_live_data) return "live";
  return "stale";
}

function buildPlainExplanation(data) {
  const alert = data.alert || {};
  const level = alert.level || "NORMAL";
  const peak = alert.peak_forecast_m3s ?? 0;
  const th = data.thresholds || {};
  const river = locRiverName(data.station?.river);
  const win = buildLocalizedWindowText(alert.expected_window);
  const stateKind = resolveRunState(data);
  const dateTag = data.asof_date || data.data_as_of || "";
  const statePrefix = stateKind === "replay"
    ? `[Replay ${dateTag}] `
    : (stateKind === "demo_replay"
      ? `[Replay demo · ${dateTag}] `
      : (stateKind === "stale" ? `[Cached snapshot · ${dateTag}] ` : ""));

  if (currentUiLang === "hi") {
    if (level === "DANGER") {
      return `${statePrefix}${river} नदी में पानी खतरे के स्तर (${Math.round(th.danger || 0)} m³/s) से ऊपर (${peak} m³/s) जाने का अनुमान है (${win})। तुरंत स्थानीय प्रशासन की सलाह मानें।`;
    }
    if (level === "WARNING") {
      return `${statePrefix}${river} नदी में पानी चेतावनी स्तर (${Math.round(th.warning || 0)} m³/s) से ऊपर (${peak} m³/s) पहुंच सकता है (${win})। परिवार, बुजुर्गों और मवेशियों को सुरक्षित रखने की तैयारी करें।`;
    }
    if (level === "WATCH") {
      return `${statePrefix}${river} नदी में पानी बढ़कर निगरानी स्तर (${Math.round(th.watch || 0)} m³/s) तक पहुंच सकता है (${win})। मवेशी व जरूरी कागजात सुरक्षित रखें।`;
    }
    return `${statePrefix}${river} नदी में इस अवधि में बाढ़ का खतरा नहीं दिख रहा (अधिकतम अनुमान ${peak} m³/s, सतर्कता सीमा ${Math.round(th.watch || 0)} m³/s)।`;
  }

  if (currentUiLang === "bn") {
    if (level === "DANGER") {
      return `${statePrefix}${river} নদীর জল বিপদসীমা (${Math.round(th.danger || 0)} m³/s) ছাড়িয়ে ${peak} m³/s হতে পারে (${win})। দ্রুত স্থানীয় প্রশাসনের নির্দেশ মেনে উঁচু স্থানে যান।`;
    }
    if (level === "WARNING") {
      return `${statePrefix}${river} নদীর জল সতর্কতা সীমা (${Math.round(th.warning || 0)} m³/s) পার করে ${peak} m³/s হতে পারে (${win})। শিশু, প্রবীণ ও গবাদিপশু নিরাপদে সরানোর প্রস্তুতি নিন।`;
    }
    if (level === "WATCH") {
      return `${statePrefix}${river} নদীর জল বাড়ছে এবং নজরদারি সীমায় (${Math.round(th.watch || 0)} m³/s) পৌঁছাতে পারে (${win})। পশু ও জরুরি কাগজ নিরাপদে রাখুন।`;
    }
    return `${statePrefix}${river} নদীর জল এই সময়ে স্বাভাবিক সীমার মধ্যে (সর্বোচ্চ অনুমান ${peak} m³/s, নজরদারি সীমা ${Math.round(th.watch || 0)} m³/s)।`;
  }

  if (level === "DANGER") {
    return `${statePrefix}${river} river reaches ${peak} m³/s, above severe Danger level (${Math.round(th.danger || 0)} m³/s) ${win.toLowerCase()}. Follow local authorities immediately.`;
  }
  if (level === "WARNING") {
    return `${statePrefix}${river} river reaches ${peak} m³/s, above Warning level (${Math.round(th.warning || 0)} m³/s) ${win.toLowerCase()}. Prepare to move vulnerable family members and livestock.`;
  }
  if (level === "WATCH") {
    return `${statePrefix}${river} river may rise to ${peak} m³/s (above Watch level ${Math.round(th.watch || 0)} m³/s) ${win.toLowerCase()}. Keep livestock and documents ready.`;
  }
  return `${statePrefix}${river} peak estimate is ${peak} m³/s (below Watch level ${Math.round(th.watch || 0)} m³/s).`;
}

function buildPlainTips(level) {
  if (currentUiLang === "hi") {
    if (level === "DANGER") {
      return [
        "जिला प्रशासन / पंचायत की सलाह मानकर तुरंत ऊंचे आश्रय या सुरक्षित जगह जाएं।",
        "बुजुर्गों, बच्चों, गर्भवती महिलाओं और मवेशियों को पहले सुरक्षित रास्ते से निकालें।",
        "बाढ़ के तेज़ पानी में पैदल या वाहन न ले जाएं। मदद के लिए 112 पर कॉल करें।"
      ];
    }
    if (level === "WARNING") {
      return [
        "मवेशी, अनाज, दवाइयाँ और ज़रूरी कागजात ऊंचे स्थान पर रख दें।",
        "बुजुर्गों व बच्चों को सुरक्षित आश्रय ले जाने के लिए तैयार रहें और सुरक्षित रास्ता देख लें।",
        "रेडियो, फोन और पंचायत की सूचनाओं पर ध्यान रखें; समस्या होने पर 112 डायल करें।"
      ];
    }
    if (level === "WATCH") {
      return [
        "नदी किनारे के खेत व मवेशियों पर नज़र रखें और ज़रूरी कागज़ संभाल कर रखें।",
        "फोन चार्ज रखें और पंचायत या ब्लॉक से मिलने वाली जानकारी देखते रहें।",
        "घबराएं नहीं — यह केवल पहले से सावधान रहने की सूचना है।"
      ];
    }
    return [
      "अभी नदी का स्तर सामान्य है — रोज़मर्रा के काम सुरक्षित रूप से जारी रखें।",
      "मानसून के दौरान समय-समय पर इस पेज और मौसम विभाग (IMD) की सूचना देखते रहें।",
      "किसी भी आपात स्थिति में हमेशा 112 पर कॉल करें।"
    ];
  }
  if (currentUiLang === "bn") {
    if (level === "DANGER") {
      return [
        "পঞ্চায়েত ও প্রশাসনের পরামর্শ মেনে এখনই উঁচু নিরাপদ আশ্রয়কেন্দ্রে যান।",
        "শিশু, প্রবীণ ও গবাদিপশুকে নিরাপদ রাস্তা দিয়ে আগে সরিয়ে নিন।",
        "বানের জলে নামবেন না বা গাড়ি চালাবেন না। জরুরি সাহায্যে 112-এ কল করুন।"
      ];
    }
    if (level === "WARNING") {
      return [
        "গবাদিপশু, চাল-ডাল, ওষুধ ও জরুরি কাগজপত্র উঁচু জায়গায় তুলে রাখুন।",
        "শিশু ও প্রবীণদের নিরাপদ আশ্রয়ে নিয়ে যাওয়ার রাস্তা আগে থেকে ঠিক করে রাখুন।",
        "পঞ্চায়েতের ঘোষণা ও সরকারি সতর্কবার্তা লক্ষ্য রাখুন (সাহায্যের জন্য 112)।"
      ];
    }
    if (level === "WATCH") {
      return [
        "নদীর পাড়ের জমি ও গবাদিপশুর দিকে নজর রাখুন এবং জরুরি নথি নিরাপদে রাখুন।",
        "মোবাইল চার্জ রাখুন এবং স্থানীয় পঞ্চায়েতের খবরের দিকে খেয়াল রাখুন।",
        "আতঙ্কিত হবেন না — এটি কেবল আগাম সাবধানতার বার্তা।"
      ];
    }
    return [
      "এখন নদীর জল স্বাভাবিক আছে — দৈনন্দিন কাজ স্বাভাবিকভাবে চালিয়ে যান।",
      "বর্ষাকালে নিয়মিত এই পেজ এবং আবহাওয়া দপ্তরের (IMD) খবর দেখুন।",
      "যে কোনো জরুরি প্রয়োজনে 112 নম্বরে ফোন করুন।"
    ];
  }
  if (level === "DANGER") {
    return [
      "Follow District Administration / Panchayat directions and move to an elevated shelter via a safe road.",
      "Prioritize elderly family members, children, pregnant women, and livestock.",
      "Do not walk or drive through floodwater. Call 112 in any emergency."
    ];
  }
  if (level === "WARNING") {
    return [
      "Move livestock, stored grain, medicines, and key documents to higher ground.",
      "Confirm the safest road to your nearby elevated shelter for children and elderly.",
      "Stay tuned to Panchayat announcements and official IMD/CWC updates (helpline: 112)."
    ];
  }
  if (level === "WATCH") {
    return [
      "Keep an eye on low-lying fields and livestock near the riverbank; secure documents.",
      "Keep mobile phones charged and listen for local Panchayat or block updates.",
      "No panic needed — this is an early heads-up so you have extra time."
    ];
  }
  return [
    "River levels look safe right now — continue normal daily activities.",
    "Check back periodically during heavy monsoon rain and follow official IMD/CWC updates.",
    "For any emergency, dial 112."
  ];
}

function buildPlainRainNote(rc) {
  if (!rc) return "";
  if (currentUiLang === "hi") {
    if (rc.elevated_local_rain) {
      return `ध्यान दें: अगले 24 घंटे में ${rc.max_24h_rain_mm} मिमी (और 3 दिन में ${rc.cum_72h_rain_mm} मिमी) तेज़ बारिश का अनुमान है। बड़े नदी मॉडल छोटे नालों या अचानक स्थानीय जलभराव को नहीं पकड़ पाते, इसलिए स्थानीय मौसम सूचना (IMD) भी देखें।`;
    }
    return `यह मॉडल ~5 किमी ग्रिड पर काम करता है — अचानक स्थानीय तेज़ बारिश, तटबंध टूटने या डैम गेट खुलने की स्थिति में स्थानीय प्रशासन व IMD की सूचना ज़रूर देखें।`;
  }
  if (currentUiLang === "bn") {
    if (rc.elevated_local_rain) {
      return `সতর্কতা: আগামী ২৪ ঘণ্টায় ${rc.max_24h_rain_mm} মিমি (৩ দিনে ${rc.cum_72h_rain_mm} মিমি) ভারী বৃষ্টির পূর্বাভাস আছে। গ্লোবাল মডেল স্থানীয় জলাবদ্ধতা বা হঠাৎ বন্যা সবসময় ধরতে পারে না — IMD-র খবরও দেখুন।`;
    }
    return `এই মডেল ~৫ কিমি গ্রিডে কাজ করে — হঠাৎ স্থানীয় ভারী বৃষ্টি, বাঁধ ভাঙা বা ড্যাম গেট খোলার ক্ষেত্রে স্থানীয় প্রশাসন ও IMD-র খবর অনুসরণ করুন।`;
  }
  return rc.caveat_note;
}

function applyUiLanguage(lang) {
  currentUiLang = I18N[lang] ? lang : "en";
  document.documentElement.lang = currentUiLang;
  try {
    localStorage.setItem("jalsanket_ui_lang", currentUiLang);
  } catch (_e) {
    // ignore
  }

  document.querySelectorAll("[data-i18n]").forEach(el => {
    const key = el.getAttribute("data-i18n");
    if (key && t(key) !== key) el.textContent = t(key);
  });

  const draftNotice = document.getElementById("draft-ui-notice");
  if (draftNotice) {
    if (currentUiLang === "hi") {
      draftNotice.textContent = "प्रारंभिक अनुवाद (Draft translation) — 2027 पायलट में स्थानीय वक्ताओं से भाषा जांच बाकी है।";
      draftNotice.style.display = "block";
    } else if (currentUiLang === "bn") {
      draftNotice.textContent = "খসড়া অনুবাদ (Draft translation) — ২০২৭ পাইলটে স্থানীয় মানুষের দ্বারা যাচাই বাকি আছে।";
      draftNotice.style.display = "block";
    } else {
      draftNotice.style.display = "none";
    }
  }

  const activeTab = document.querySelector(".tab-btn.active");
  if (activeTab) {
    const h1El = document.getElementById("page-title-h1");
    if (h1El) h1El.textContent = activeTab.textContent.trim();
  }

  applyAuthUIState();
  updateLiveChannelWarning();
  populateStationSelects();
  populateMyVillageSelector();
  renderStationCardsList();
  updateComposerVillages();
  loadProvidersStatus();
  loadForecastSnapshots();
  renderLearnCards();

  if (lastForecastData) {
    updateAlertSummary(lastForecastData);
    render3DayOutlook(lastForecastData);
    renderHydrograph(lastForecastData);
    renderActionIntelligence(lastForecastData);
  }
  refreshMapMarkersPresentation();
  triggerAlertPreview();
}

let _deferredInitDone = false;
function runDeferredDashboardLoads() {
  if (_deferredInitDone) return;
  _deferredInitDone = true;
  loadServiceStatusBadge();
  loadProvidersStatus();
  loadAlertLogs();
  loadMetricsTable();
  loadClaimsSummary();
  loadTrackRecord();
}

// Initialize Application
document.addEventListener("DOMContentLoaded", () => {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  setupNavigation();
  setupAccessibilityUtilities();
  setupLanguageSelector();
  setupAuthUI();
  setupLearnTab();
  setupMyVillageAndShare();
  checkAuthStatus();
  loadAppConfig();
  loadStations().then(() => {
    checkUrlParams();
  });
  setupAlertComposer();
  setupPilotPrepSheet();
  setupQuickReplaySlider();
  setupGovernanceCsvTools();

  const prefBtn = document.getElementById("btn-toggle-display-prefs");
  const prefBox = document.getElementById("utility-display-controls");
  if (prefBtn && prefBox) {
    prefBtn.addEventListener("click", () => {
      const open = prefBox.classList.toggle("open");
      prefBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  document.getElementById("btn-open-map-quick")?.addEventListener("click", () => {
    const mapDet = document.getElementById("map-details");
    if (mapDet) {
      mapDet.open = true;
      mapDet.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });

  document.getElementById("review-panel")?.addEventListener("toggle", (ev) => {
    if (ev.target.open) loadOutboxSummary();
  });

  const scheduleIdle = window.requestIdleCallback || ((fn) => setTimeout(fn, 450));
  scheduleIdle(runDeferredDashboardLoads);

  document.getElementById("btn-print-noticeboard")?.addEventListener("click", () => {
    window.print();
  });

  const mapAccordion = document.getElementById("map-details");
  if (mapAccordion) {
    mapAccordion.addEventListener("toggle", () => {
      if (mapAccordion.open) {
        ensureLeafletLoaded().then(() => {
          setTimeout(() => {
            if (leafletMap) {
              leafletMap.invalidateSize();
              fitMapToAllStations();
            }
          }, 80);
        });
      }
    });
  }

  const graphAccordion = document.getElementById("map-graph-details");
  if (graphAccordion) {
    graphAccordion.addEventListener("toggle", () => {
      if (graphAccordion.open) {
        if (lastForecastData) renderHydrograph(lastForecastData);
        ensureChartJsLoaded().then(() => {
          setTimeout(() => {
            if (hydrographChart) hydrographChart.resize();
          }, 80);
        });
      }
    });
  }

  document.getElementById("btn-map-fit-all")?.addEventListener("click", fitMapToAllStations);
  document.getElementById("btn-map-zoom-selected")?.addEventListener("click", zoomMapToSelectedStation);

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
      // ignore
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
    document.querySelector('[data-tab="status-screen"]')?.click();
    const mapDetails = document.getElementById("map-graph-details");
    if (mapDetails) {
      mapDetails.open = true;
      ensureChartJsLoaded();
    }
    if (mode === "replay") {
      switchMode("replay");
      if (asof) {
        document.getElementById("replay-date-picker").value = asof;
        loadStationForecast(currentStationId, "replay", asof);
      }
    }
  } else if (tab === "learn") {
    document.querySelector('[data-tab="learn-screen"]')?.click();
  } else if (tab === "composer") {
    document.querySelector('[data-tab="composer-screen"]')?.click();
    triggerAlertPreview();
  } else if (tab === "modelcard") {
    document.querySelector('[data-tab="info-screen"]')?.click();
    const mDetails = document.getElementById("metrics-matrix-details");
    if (mDetails) mDetails.open = true;
  }
}

// 1. Navigation Setup (3 Clear Tabs)
function setupNavigation() {
  const tabs = document.querySelectorAll(".tab-btn");
  tabs.forEach(tab => {
    tab.addEventListener("click", () => {
      tabs.forEach(tBtn => {
        tBtn.classList.remove("active");
        tBtn.setAttribute("aria-selected", "false");
      });
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");

      const targetId = tab.getAttribute("data-tab");
      document.querySelectorAll(".screen-section").forEach(sec => sec.classList.remove("active"));
      document.getElementById(targetId)?.classList.add("active");

      const h1El = document.getElementById("page-title-h1");
      if (h1El) h1El.textContent = tab.textContent.trim();

      if (targetId === "status-screen") {
        setTimeout(() => {
          if (leafletMap) leafletMap.invalidateSize();
          if (hydrographChart) hydrographChart.resize();
        }, 100);
      }
      if (targetId === "composer-screen") {
        runDeferredDashboardLoads();
        triggerAlertPreview();
      }
      if (targetId === "info-screen") {
        runDeferredDashboardLoads();
      }
    });
  });

  document.getElementById("btn-mode-live")?.addEventListener("click", () => switchMode("live"));
  document.getElementById("btn-mode-replay")?.addEventListener("click", () => switchMode("replay"));
  document.getElementById("btn-run-replay")?.addEventListener("click", () => {
    const asof = document.getElementById("replay-date-picker").value;
    loadStationForecast(currentStationId, "replay", asof);
  });
}

// 2. UI Language Switcher
function setupLanguageSelector() {
  const sel = document.getElementById("ui-lang-select");
  let savedLang = "en";
  try {
    savedLang = localStorage.getItem("jalsanket_ui_lang") || "en";
  } catch (_e) {
    savedLang = "en";
  }
  if (I18N[savedLang]) {
    sel.value = savedLang;
    applyUiLanguage(savedLang);
  }

  sel.addEventListener("change", (e) => {
    const lang = e.target.value;
    applyUiLanguage(lang);
    const compLang = document.getElementById("comp-lang-select");
    if (compLang && (lang === "en" || lang === "bn" || lang === "hi")) {
      compLang.value = lang;
      triggerAlertPreview();
    }
  });
}

// 2B. Operator Auth (Email Whitelist + OTP)
function setupAuthUI() {
  const modal = document.getElementById("auth-modal-overlay");
  const openModal = () => {
    modal.classList.add("open");
    const emailEl = document.getElementById("auth-email-input");
    if (emailEl && !emailEl.value.trim()) {
      emailEl.value = "admin@jalsanket.local";
    }
    document.getElementById("auth-modal-status").textContent = "";
    const hintBox = document.getElementById("demo-otp-hint-box");
    if (hintBox) {
      if (appConfigData.demo_mode && appConfigData.demo_otp_hint) {
        hintBox.textContent = `Offline Demo Mode: sign in with superadmin@jalsanket.local (or admin@jalsanket.local) and demo OTP ${appConfigData.demo_otp_hint}.`;
        hintBox.style.display = "block";
      } else {
        hintBox.style.display = "none";
      }
    }
  };
  const closeModal = () => modal.classList.remove("open");

  document.getElementById("btn-auth-modal").addEventListener("click", () => {
    if (currentAuth.authenticated) {
      logoutOperator();
    } else {
      openModal();
    }
  });
  document.getElementById("btn-composer-signin")?.addEventListener("click", openModal);
  document.getElementById("btn-close-auth-modal")?.addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  document.getElementById("btn-back-to-email")?.addEventListener("click", () => {
    document.getElementById("auth-step-otp").style.display = "none";
    document.getElementById("auth-step-email").style.display = "flex";
    document.getElementById("auth-modal-status").textContent = "";
  });

  document.getElementById("btn-request-otp")?.addEventListener("click", requestOperatorOtp);
  document.getElementById("btn-verify-otp")?.addEventListener("click", verifyOperatorOtp);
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
  const roleNote = document.getElementById("superadmin-role-note");
  const tplCard = document.getElementById("template-manager-details");

  const isAuth = Boolean(currentAuth.authenticated);
  const role = currentAuth.role || "public";
  const isSuperadmin = isAuth && role === "superadmin";
  const isAdmin = isAuth && (role === "admin" || role === "superadmin");

  const panel = document.getElementById("pilot-panel");
  const govTools = document.getElementById("governance-tools-panel");
  panel.hidden = !isAdmin;
  document.getElementById("review-panel").hidden = !isAdmin;
  if (govTools) govTools.hidden = !isAdmin;
  if (!isAdmin) clearDrill();
  if (!isAdmin) {
    panel.open = false;
    if (govTools) govTools.open = false;
    document.getElementById("pilot-form").reset();
    document.getElementById("pilot-results").textContent = "";
  }
  if (isAdmin) {
    pillBtn?.classList.add("authenticated");
    if (pillText) pillText.textContent = t("signOut");
    if (userStatus) userStatus.textContent = `${t("signedInPrefix")} ${currentAuth.email} (${role})`;
    if (lockBox) lockBox.style.display = "none";
    if (sendBtn) sendBtn.disabled = !isSuperadmin;
    if (roleNote) roleNote.style.display = isSuperadmin ? "none" : "block";
    if (dirCard) dirCard.style.display = isSuperadmin ? "block" : "none";
    if (tplCard) tplCard.style.display = isSuperadmin ? "block" : "none";
    if (isSuperadmin) {
      loadSubscribers();
      loadTemplateManager();
    }
  } else {
    pillBtn?.classList.remove("authenticated");
    if (pillText) pillText.textContent = t("operatorSignin");
    if (userStatus) userStatus.textContent = t("publicViewer");
    if (lockBox) lockBox.style.display = "block";
    if (sendBtn) sendBtn.disabled = true;
    if (roleNote) roleNote.style.display = "none";
    if (dirCard) dirCard.style.display = "none";
    if (tplCard) tplCard.style.display = "none";
  }
  loadAlertLogs();
}

async function requestOperatorOtp() {
  const email = document.getElementById("auth-email-input").value.trim();
  const statusEl = document.getElementById("auth-modal-status");
  statusEl.className = "field-help";
  statusEl.textContent = "...";

  try {
    const res = await apiFetch("/api/auth/request-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Email not authorized");
    statusEl.className = "field-help status-text-ready";
    statusEl.textContent = data.message;
    const hintBox = document.getElementById("demo-otp-hint-box");
    if (hintBox && data.demo_otp) {
      hintBox.textContent = `Offline Demo Mode OTP: ${data.demo_otp}`;
      hintBox.style.display = "block";
    }
    document.getElementById("auth-step-email").style.display = "none";
    document.getElementById("auth-step-otp").style.display = "flex";
    const otpEl = document.getElementById("auth-otp-input");
    if (otpEl) {
      otpEl.value = data.demo_otp || "0000";
      otpEl.focus();
    }
  } catch (err) {
    statusEl.className = "field-help status-text-danger";
    statusEl.textContent = err.message;
  }
}

async function verifyOperatorOtp() {
  const email = document.getElementById("auth-email-input").value.trim();
  const otp = document.getElementById("auth-otp-input").value.trim();
  const statusEl = document.getElementById("auth-modal-status");
  statusEl.className = "field-help";

  try {
    const res = await apiFetch("/api/auth/verify-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, otp })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Invalid verification code");
    currentAuth = { authenticated: true, email: data.email, role: data.role };
    applyAuthUIState();
    document.getElementById("auth-modal-overlay").classList.remove("open");
    document.getElementById("auth-otp-input").value = "0000";
    document.getElementById("auth-step-otp").style.display = "none";
    document.getElementById("auth-step-email").style.display = "flex";
  } catch (err) {
    statusEl.className = "field-help status-text-danger";
    statusEl.textContent = err.message;
  }
}

async function logoutOperator() {
  await apiFetch("/api/auth/logout", { method: "POST" });
  currentAuth = { authenticated: false, email: null, role: "public" };
  applyAuthUIState();
}

// 3. Map Initialization (lazy-loaded on accordion open)
// Local geography is independent of external street tile availability.
async function initMap(prefetchedGeo = null) {
  const container = document.getElementById("leaflet-map");
  const label = document.getElementById("map-source");
  const streets = document.getElementById("map-streets");
  const local = document.getElementById("map-regional");
  if (!window.L) throw new Error("Leaflet unavailable");
  let geography = prefetchedGeo;
  if (!geography) {
    const response = await fetch("/static/data/regional-map.json");
    if (!response.ok) throw new Error("Regional geography unavailable");
    geography = await response.json();
  }
  leafletMap = L.map(container, {
    center: [24.2, 86.8], zoom: 6, minZoom: 6, maxZoom: 10,
    zoomSnap: 0.25, maxBounds: [[17, 79], [31, 95]], scrollWheelZoom: false
  });
  const map = leafletMap;
  map.attributionControl.setPrefix(false);
  L.control.scale({ imperial: false, maxWidth: 100 }).addTo(map);
  map.createPane("geography").style.zIndex = 300;
  const regional = L.layerGroup();
  const towns = geography.features.filter(f => f.properties.kind === "town")
    .sort((a, b) => b.properties.pop - a.properties.pop);
  L.geoJSON(geography, {
    filter: f => f.properties.kind !== "town",
    pane: "geography", interactive: false,
    attribution: '<a href="https://www.naturalearthdata.com/">Natural Earth</a> · 1:10m',
    style: f => f.properties.kind === "land"
      ? { color: "#8cbfcb", weight: 1, fillColor: "#f5f4e9", fillOpacity: 1 }
      : { color: "#429eca", weight: Math.max(1.3, 4.2 - f.properties.rank * 0.42), opacity: 0.9 }
  }).addTo(regional);
  const cityLayer = L.layerGroup().addTo(regional);
  function drawPlaces() {
    cityLayer.clearLayers();
    if (!map.hasLayer(regional)) return;
    const size = map.getSize();
    const blocked = Object.values(mapMarkers).map(marker =>
      marker.getTooltip()?.getElement()?.getBoundingClientRect()).filter(Boolean);
    const origin = container.getBoundingClientRect();
    const taken = blocked.map(r => [r.left - origin.left - 18, r.top - origin.top - 12,
      r.right - origin.left + 18, r.bottom - origin.top + 12]);
    for (const place of towns) {
      const pos = L.GeoJSON.coordsToLatLng(place.geometry.coordinates);
      const {x, y} = map.latLngToContainerPoint(pos);
      const name = place.properties.name;
      const right = x + 9 + name.length * 7;
      if (x < 8 || y < 13 || y > size.y - 30 || right > size.x - 5 || (x < 50 && y < 90)) continue;
      if (taken.some(([a,b,c,d]) => x - 12 < c && right > a && y - 14 < d && y + 14 > b)) continue;
      taken.push([x - 10, y - 13, right + 10, y + 13]);
      L.marker(pos, { interactive: false, keyboard: false, icon: L.divIcon({
        className: "map-town", html: escapeHtml(name), iconAnchor: [3, 9], iconSize: [right - x, 18]
      }) }).addTo(cityLayer);
    }
  }
  const streetTiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
  });
  let timer;
  function chooseRegional(failed = false) {
    clearTimeout(timer);
    map.removeLayer(streetTiles);
    map.setMaxZoom(10);
    regional.addTo(map);
    local.setAttribute("aria-pressed", "true");
    streets.setAttribute("aria-pressed", "false");
    label.textContent = failed ? "Street tiles unavailable. Showing the local overview." : "Regional overview · major rivers only";
    drawPlaces();
  }
  function chooseStreets() {
    if (streets.hidden || map.hasLayer(streetTiles)) return;
    if (!navigator.onLine) return chooseRegional(true);
    map.removeLayer(regional);
    map.setMaxZoom(18);
    label.textContent = "Loading streets…";
    local.setAttribute("aria-pressed", "false");
    streets.setAttribute("aria-pressed", "true");
    timer = setTimeout(() => chooseRegional(true), 10000);
    streetTiles.addTo(map);
  }
  streetTiles.on("tileerror", () => {
    if (map.hasLayer(streetTiles)) setTimeout(() => {
      if (map.hasLayer(streetTiles)) chooseRegional(true);
    }, 0);
  });
  streetTiles.on("load", () => {
    clearTimeout(timer);
    if (map.hasLayer(streetTiles)) label.textContent = "Street map · OpenStreetMap";
  });
  streets.hidden = location.pathname === "/demo" || appConfigData.demo_mode !== false;
  local.onclick = () => chooseRegional();
  streets.onclick = chooseStreets;
  map.on("moveend resize", drawPlaces);
  chooseRegional();
  setupGaugeLayer(map);
  renderMapMarkers();
  refreshMapMarkersPresentation();
  fitMapToAllStations();
  drawPlaces();
}

async function setupGaugeLayer(map) {
  const el = name => document.getElementById("gauge-" + name);
  const info = el("info");
  const toggle = el("toggle");
  const agency = el("agency");
  const station = el("station");
  const layer = L.layerGroup();
  const markers = new Map();
  const names = {cwc: "CWC · Subernarekha", wb: "West Bengal · Subernarekha", bihar: "Bihar Water Department"};
  try {
    const response = await fetch("/api/gauges", { cache: "no-store" });
    if (!response.ok) throw new Error();
    const {feeds} = await response.json();
    for (const [key, feed] of Object.entries(feeds)) {
      if (!feed.stations.length) continue;
      feed.stations.sort((a,b) => a.station.localeCompare(b.station));
      agency.add(new Option(names[key] + " (" + feed.stations.length + ")", key));
      for (const row of feed.stations) {
        const marker = L.marker([row.lat, row.lon], {
          title: row.station + " · " + feed.agency, alt: row.station,
          icon: L.divIcon({className: "map-gauge", iconSize: [13,13]}), riseOnHover: true
        });
        marker.bindTooltip(escapeHtml(row.station));
        marker.on("click", () => {
          agency.value = key;
          fillStations();
          station.value = String(feed.stations.indexOf(row));
          showReading();
          const popup = document.createElement("div");
          popup.textContent = row.station + " · " + el("value").textContent + " · " + el("time").textContent;
          L.popup().setLatLng(marker.getLatLng()).setContent(popup).openOn(map);
        });
        marker.addTo(layer);
        markers.set(row, marker);
      }
    }
    if (!markers.size) {
      info.textContent = "No local gauge snapshot. Run python -m app.services.gauge_service on the server to import the public files.";
      return;
    }
    info.textContent = markers.size + " regional stations · Purple squares show archived gauge locations.";
    toggle.disabled = false;
    el("picker").hidden = false;
    function fillStations() {
      station.replaceChildren(...feeds[agency.value].stations.map((row, i) => new Option(row.station, String(i))));
    }
    function showReading() {
      const feed = feeds[agency.value];
      const row = feed.stations[Number(station.value)];
      for (const [item,marker] of markers) {
        marker.getElement()?.classList.toggle("is-focused", row === item);
      }
      el("value").textContent = Number.isFinite(row.stage_m) ? row.stage_m + " m · raw reading" : "Withheld · " + row.quality;
      el("time").textContent = "Recorded " + row.time.replace("T", " ") + " (source time)";
      el("place").textContent = [row.district, row.state, row.river === "-" ? "" : row.river].filter(Boolean).join(" · ");
      const source = document.createElement("a");
      source.href = feed.url;
      source.textContent = "Download source CSV";
      source.rel = "noopener noreferrer";
      source.target = "_blank";
      el("source").replaceChildren("NWDP · Snapshot retrieved " + feed.fetched_at.slice(0,10) + " UTC · ", source);
      return markers.get(row);
    }
    agency.onchange = () => { fillStations(); showReading(); };
    station.onchange = showReading;
    toggle.onchange = () => {
      map.closePopup();
      if (toggle.checked) layer.addTo(map);
      else map.removeLayer(layer);
      showReading();
    };
    el("focus").onclick = () => {
      toggle.checked = true;
      toggle.onchange();
      const marker = showReading();
      map.setView(marker.getLatLng(), 9, { animate: false });
      marker.openTooltip();
    };
    fillStations();
    showReading();
  } catch {
    info.textContent = "Gauge archive unavailable. Check the agency catalogue for source records.";
  }
}

function renderMapMarkers() {
  if (!window.L || !leafletMap || !stationsData.length) return;
  stationsData.forEach((st) => {
    if (mapMarkers[st.id]) return;
    const marker = L.circleMarker([st.snapped_lat, st.snapped_lon], {
      radius: 9,
      fillColor: "#64748b",
      color: "#ffffff",
      weight: 2,
      opacity: 1,
      fillOpacity: 0.9
    }).addTo(leafletMap);

    marker.bindTooltip(locRiverName(st.river), {
      permanent: true,
      direction: st.snapped_lon < 87.8 ? "left" : "right",
      offset: [st.snapped_lon < 87.8 ? -10 : 10, 0],
      className: "map-river-label"
    });
    marker.bindPopup(buildMarkerPopupHtml(st));
    marker.on("click", () => selectStation(st.id));
    mapMarkers[st.id] = marker;
  });
}

// 4. Populate Station Selectors & Simple River Picker Cards
function populateStationSelects() {
  if (!stationsData.length) return;
  const stSelect = document.getElementById("station-select");
  const compStSelect = document.getElementById("comp-station-select");
  const prevComp = compStSelect?.value;

  if (stSelect) {
    stSelect.innerHTML = "";
    stationsData.forEach(st => {
      const opt = document.createElement("option");
      opt.value = st.id;
      opt.textContent = locStationName(st);
      stSelect.appendChild(opt);
    });
    if (currentStationId) stSelect.value = currentStationId;
  }

  if (compStSelect) {
    compStSelect.innerHTML = "";
    stationsData.forEach(st => {
      const opt = document.createElement("option");
      opt.value = st.id;
      opt.textContent = locStationName(st);
      compStSelect.appendChild(opt);
    });
    if (prevComp) compStSelect.value = prevComp;
  }
}

function buildMiniBarsHtml(stationId) {
  const sum = forecastSummaryByStation[stationId];
  if (!sum || !sum.bars || !sum.bars.length) {
    return '<span class="mini-bar-strip" aria-hidden="true"><span class="mini-bar mini-bar-archive" style="height:6px;"></span><span class="mini-bar mini-bar-archive" style="height:6px;"></span><span class="mini-bar mini-bar-archive" style="height:6px;"></span></span>';
  }
  const watch = Math.max(1, Number(sum.thresholds?.watch || 500));
  const barsHtml = sum.bars.slice(0, 3).map((b) => {
    const flow = Number(b.flow || 0);
    const pct = Math.max(18, Math.min(100, Math.round((flow / (watch * 1.4)) * 100)));
    const cls = b.level === "DANGER" ? "mini-bar-danger"
      : (b.level === "WARNING" ? "mini-bar-warning"
        : (b.level === "WATCH" ? "mini-bar-watch" : (sum.stateKind === "stale" ? "mini-bar-archive" : "")));
    return `<span class="mini-bar ${cls}" style="height:${pct}%;" title="${escapeHtml(b.date || "")}: ${Math.round(flow)} m³/s"></span>`;
  }).join("");
  return `<span class="mini-bar-strip" aria-label="3-day flow strip">${barsHtml}</span>`;
}

function renderMiniBasinStrip() {
  const host = document.getElementById("mini-basin-strip");
  if (!host || !stationsData.length) return;
  const coords = {
    gandak_hajipur: { x: 96, y: 18, label: "Gandak" },
    kosi_kursela: { x: 184, y: 18, label: "Kosi" },
    darakeswar_arambagh: { x: 244, y: 39, label: "Darakeswar" },
    damodar_udaynarayanpur: { x: 288, y: 42, label: "Damodar" }
  };
  const colorFor = (lvl, kind) => {
    if (kind === "stale" || lvl === "UNAVAILABLE") return "#64748b";
    if (lvl === "DANGER") return "#ef4444";
    if (lvl === "WARNING") return "#f97316";
    if (lvl === "WATCH") return "#f59e0b";
    return kind === "demo_replay" || kind === "replay" ? "#0b5cad" : "#10b981";
  };
  const dots = stationsData.map((st) => {
    const pos = coords[st.id] || { x: 60, y: 28, label: st.river };
    const sum = forecastSummaryByStation[st.id];
    const fill = colorFor(lastAlertLevelByStation[st.id] || "UNAVAILABLE", sum?.stateKind);
    const active = st.id === currentStationId;
    return `<g style="cursor:pointer;" onclick="selectStationFromMap('${st.id}')">
      <circle cx="${pos.x}" cy="${pos.y}" r="${active ? 7 : 5}" fill="${fill}" stroke="${active ? "#0B3D6E" : "#ffffff"}" stroke-width="${active ? 2.5 : 1.5}"></circle>
      <text x="${pos.x + 9}" y="${pos.y + 4}" font-size="10" fill="currentColor" font-weight="${active ? "700" : "500"}">${escapeHtml(locRiverName(st.river))}</text>
    </g>`;
  }).join("");
  host.innerHTML = `
    <div style="font-size:12px;color:var(--color-text-secondary);"><strong>4 Basins (Bihar &amp; WB):</strong> Tap any river dot</div>
    <svg class="mini-basin-svg" viewBox="0 0 360 54" role="img" aria-label="Schematic positions of Gandak, Kosi, Darakeswar and Damodar checkpoints">
      <path d="M22 22 C85 16, 130 24, 195 22 C240 24, 270 36, 315 44" fill="none" stroke="#93c5fd" stroke-width="2" stroke-dasharray="3 2"></path>
      ${dots}
    </svg>
  `;
}

function renderStationCardsList() {
  const listContainer = document.getElementById("stations-list-container");
  if (!listContainer || !stationsData.length) return;
  const existingCount = listContainer.querySelectorAll(".station-pick-card").length;
  if (existingCount === stationsData.length) {
    stationsData.forEach((st) => {
      const btn = listContainer.querySelector(`[data-station-card="${st.id}"]`);
      if (!btn) return;
      btn.className = `station-pick-card${st.id === currentStationId ? " selected" : ""}`;
      const sum = forecastSummaryByStation[st.id];
      const currentLvl = lastAlertLevelByStation[st.id] || "UNAVAILABLE";
      applyBadgeStyle(btn.querySelector(`#card-badge-${st.id}`), currentLvl, sum?.stateKind);
      const rightEl = btn.querySelector(".station-pick-right");
      const oldStrip = rightEl?.querySelector(".mini-bar-strip");
      if (rightEl && oldStrip) {
        oldStrip.outerHTML = buildMiniBarsHtml(st.id);
      }
    });
    renderMiniBasinStrip();
    return;
  }

  listContainer.innerHTML = "";
  stationsData.forEach((st) => {
    const sum = forecastSummaryByStation[st.id];
    const currentLvl = lastAlertLevelByStation[st.id] || "UNAVAILABLE";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.setAttribute("data-station-card", st.id);
    btn.className = `station-pick-card${st.id === currentStationId ? " selected" : ""}`;

    const fullName = locStationName(st);
    const parts = fullName.split("—");
    const titlePart = (parts[0] || st.river).trim();
    const subPart = (parts[1] || `${st.district}, ${st.state}`).trim();

    btn.innerHTML = `
      <div>
        <div class="station-pick-name">${escapeHtml(titlePart)}</div>
        <div class="station-pick-sub">${escapeHtml(subPart)}</div>
      </div>
      <div class="station-pick-right">
        <span class="severity-tag severity-normal" id="card-badge-${st.id}"></span>
        ${buildMiniBarsHtml(st.id)}
      </div>
    `;
    btn.addEventListener("click", () => selectStation(st.id));
    listContainer.appendChild(btn);
    applyBadgeStyle(btn.querySelector(`#card-badge-${st.id}`), currentLvl, sum?.stateKind);
  });
  renderMiniBasinStrip();
}

function buildMarkerPopupHtml(st) {
  const lvl = lastAlertLevelByStation[st.id] || "UNAVAILABLE";
  const lvlKey = lvl === "DANGER" ? "sevDanger" : (lvl === "WARNING" ? "sevWarning" : (lvl === "WATCH" ? "sevWatch" : "sevNormal"));
  const vilList = (st.village_source === "official_lgd_csv" ? "LGD · " : "Demo · ") +
    (st.villages || []).map(v => locVillageName(v)).join(", ");
  const isSel = st.id === currentStationId;
  return `
    <div style="font-family: sans-serif; font-size: 13px; line-height: 1.45;">
      <strong>${escapeHtml(locStationName(st))}</strong>${isSel ? ` <small style="color:#0B3D6E;">(${escapeHtml(t("mapPopupSelected"))})</small>` : ""}<br>
      <b>${escapeHtml(t("mapPopupStatus"))}:</b> ${lvl === "UNAVAILABLE" ? "—" : escapeHtml(t(lvlKey))}<br>
      <b>${escapeHtml(t("mapPopupVillages"))}:</b> ${escapeHtml(vilList)}<br>
      <small style="color:#4A5260;">${st.snapped_lat.toFixed(3)}°N, ${st.snapped_lon.toFixed(3)}°E • ${t("modelNodeNote")}</small><br>
      <a href="#status" onclick="selectStationFromMap('${st.id}')" style="color: #0B5CAD; font-weight: bold; display: inline-block; margin-top: 4px;">${t("viewGraphLink")}</a>
    </div>
  `;
}

function refreshMapMarkersPresentation() {
  if (!stationsData.length) return;
  stationsData.forEach(st => {
    const marker = mapMarkers[st.id];
    if (!marker) return;
    const lvl = lastAlertLevelByStation[st.id] || "UNAVAILABLE";
    const isSel = st.id === currentStationId;

    let color = lvl === "NORMAL" ? "#10b981" : "#64748b";
    if (lvl === "WATCH") color = "#f59e0b";
    else if (lvl === "WARNING") color = "#f97316";
    else if (lvl === "DANGER") color = "#ef4444";

    marker.setStyle({
      fillColor: color,
      radius: isSel ? 12 : 9,
      color: isSel ? "#0B3D6E" : "#ffffff",
      weight: isSel ? 3.5 : 2,
      fillOpacity: 0.9
    });
    if (marker.getTooltip()) {
      marker.setTooltipContent(locRiverName(st.river));
    }
    marker.setPopupContent(buildMarkerPopupHtml(st));
  });
}

function fitMapToAllStations() {
  if (!leafletMap || !stationsData.length) return;
  const coords = stationsData.map(st => [st.snapped_lat, st.snapped_lon]);
  leafletMap.fitBounds(coords, { paddingTopLeft: [82, 55], paddingBottomRight: [82, 62], maxZoom: 8 });
}

function zoomMapToSelectedStation() {
  if (!leafletMap || !currentStationId) return;
  const st = stationsData.find(s => s.id === currentStationId);
  if (st) {
    leafletMap.setView([st.snapped_lat, st.snapped_lon], 10);
    mapMarkers[st.id]?.openPopup();
  }
}

async function loadStations() {
  try {
    const json = await fetchJsonWithFallback("/api/stations", async () => {
      const fb = await getFallbackSnapshot();
      return fb ? { stations: fb.stations || [] } : null;
    });
    stationsData = json.stations || [];
    if (stationsData.length > 0 && !currentStationId) {
      let savedVillage = "";
      try {
        savedVillage = localStorage.getItem("jalsanket_my_village") || "";
      } catch (_e) {
        savedVillage = "";
      }
      const matchedStation = savedVillage
        ? stationsData.find(st => (st.villages || []).includes(savedVillage))
        : null;
      currentStationId = matchedStation ? matchedStation.id : stationsData[0].id;
    }
    populateStationSelects();
    populateMyVillageSelector();
    renderStationCardsList();
    renderMapMarkers();
    refreshMapMarkersPresentation();

    if (stationsData.length > 0) {
      updateComposerVillages();
      refreshAllStationsOverview();
    }

    document.getElementById("comp-station-select")?.addEventListener("change", () => {
      updateComposerVillages();
      triggerAlertPreview();
    });
  } catch (err) {
    console.error("Failed to load stations:", err);
  }
}

function cacheStationSummary(stationId, data) {
  if (!stationId || !data) return;
  const stateKind = resolveRunState(data);
  const mlList = data.mode === "live" ? (data.jalsanket_ml_3d_forecast || []) : (data.predictions_1_to_3d || []);
  const gfList = data.glofas_7d_forecast || [];
  const th = data.thresholds || {};
  const watchTh = Number(th.watch || 1000);
  const warnTh = Number(th.warning || 2000);
  const dangerTh = Number(th.danger || 3000);
  const bars = [0, 1, 2].map((i) => {
    const ml = mlList[i] || {};
    const gf = gfList[i] || {};
    const flow = Math.max(Number(ml.discharge_median_m3s ?? ml.pred_median_m3s ?? 0), Number(gf.median_m3s ?? 0));
    let level = "NORMAL";
    if (flow >= dangerTh) level = "DANGER";
    else if (flow >= warnTh) level = "WARNING";
    else if (flow >= watchTh) level = "WATCH";
    return { date: ml.date || gf.date || "", flow, level };
  });
  const cardLvl = stateKind === "stale" ? "UNAVAILABLE" : (data.alert?.level || "NORMAL");
  lastAlertLevelByStation[stationId] = cardLvl;
  forecastSummaryByStation[stationId] = { stateKind, thresholds: th, bars, dataAsOf: data.asof_date || data.data_as_of || "" };
}

async function refreshAllStationsOverview() {
  const active = stationsData.find(s => s.id === currentStationId) || stationsData[0];
  if (active) {
    try {
      const data = await fetchJsonWithFallback(`/api/station/${active.id}/live`, async () => {
        const fb = await getFallbackSnapshot();
        return fb?.live?.[active.id] || fb?.forecasts?.[active.id] || null;
      });
      cacheStationSummary(active.id, data);
      renderStationCardsList();
      updateMapMarker(active.id, lastAlertLevelByStation[active.id]);
      updateAlertSummary(data);
      render3DayOutlook(data);
      if (document.getElementById("map-graph-details")?.open) renderHydrograph(data);
      renderActionIntelligence(data);
    } catch (e) {
      console.warn(`Live status check failed for ${active.id}:`, e);
    }
  }

  const others = stationsData.filter(s => !active || s.id !== active.id);
  setTimeout(() => {
    Promise.all(
      others.map(async (st) => {
        try {
          const data = await fetchJsonWithFallback(`/api/station/${st.id}/live`, async () => {
            const fb = await getFallbackSnapshot();
            return fb?.live?.[st.id] || fb?.forecasts?.[st.id] || null;
          });
          cacheStationSummary(st.id, data);
          renderStationCardsList();
          updateMapMarker(st.id, lastAlertLevelByStation[st.id]);
        } catch (e) {
          console.warn(`Live status check failed for ${st.id}:`, e);
        }
      })
    ).then(() => loadForecastSnapshots());
  }, 150);
}

window.selectStationFromMap = function(stationId) {
  selectStation(stationId);
};

function selectStation(stationId) {
  currentStationId = stationId;
  const stSel = document.getElementById("station-select");
  if (stSel) stSel.value = stationId;
  renderStationCardsList();
  refreshMapMarkersPresentation();
  loadStationForecast(currentStationId, currentMode);
}

function switchMode(mode) {
  currentMode = mode;
  const btnLive = document.getElementById("btn-mode-live");
  const btnReplay = document.getElementById("btn-mode-replay");
  const hindcastPanel = document.getElementById("hindcast-controls-panel");

  if (mode === "live") {
    btnLive.className = "btn-gov-primary btn-gov-sm";
    btnReplay.className = "btn-gov-outline btn-gov-sm";
    hindcastPanel.style.display = "none";
    loadStationForecast(currentStationId, "live");
  } else {
    btnReplay.className = "btn-gov-primary btn-gov-sm";
    btnLive.className = "btn-gov-outline btn-gov-sm";
    hindcastPanel.style.display = "block";
    const asof = document.getElementById("replay-date-picker").value;
    loadStationForecast(currentStationId, "replay", asof);
  }
}

async function loadStationForecast(stationId, mode = "live", asofDate = null) {
  if (!stationId) return;

  const defaultReplay = appConfigData.default_replay_date || "2024-09-16";
  const url = mode === "live"
    ? `/api/station/${stationId}/live`
    : `/api/station/${stationId}/replay?asof=${asofDate || defaultReplay}`;

  try {
    const data = await fetchJsonWithFallback(
      url,
      mode === "live"
        ? async () => {
          const fb = await getFallbackSnapshot();
          return fb?.live?.[stationId] || fb?.forecasts?.[stationId] || null;
        }
        : null
    );
    if (stationId !== currentStationId || mode !== currentMode) return;

    cacheStationSummary(stationId, data);
    renderStationCardsList();
    updateAlertSummary(data);
    render3DayOutlook(data);
    renderHydrograph(data);
    renderActionIntelligence(data);
    updateQuickReplayReadout(data);

    if (mode === "replay" && data.top_peaks) {
      renderQuickPeaks(data.top_peaks);
    }
    updateMapMarker(stationId, lastAlertLevelByStation[stationId]);
  } catch (err) {
    if (mode === "live") updateMapMarker(stationId, "UNAVAILABLE");
    console.error("Failed to fetch forecast:", err);
    document.getElementById("asb-rationale-text").textContent = err.message;
  }
}

function applyBadgeStyle(badgeEl, level, stateKind = null) {
  if (!badgeEl) return;
  const suffix = stateKind === "live" ? " · Live"
    : (stateKind === "replay" || stateKind === "demo_replay" ? " · Replay" : "");
  if (level === "UNAVAILABLE" || stateKind === "stale") {
    badgeEl.className = "severity-tag severity-archive";
    badgeEl.textContent = currentUiLang === "hi" ? "संग्रहीत (लाइव नहीं)" :
      currentUiLang === "bn" ? "সংরক্ষিত (লাইভ নয়)" : "Stale · Not Live";
    return;
  }
  if (level === "DANGER") {
    badgeEl.className = "severity-tag severity-danger";
    badgeEl.textContent = t("sevDanger") + suffix;
  } else if (level === "WARNING") {
    badgeEl.className = "severity-tag severity-warning";
    badgeEl.textContent = t("sevWarning") + suffix;
  } else if (level === "WATCH") {
    badgeEl.className = "severity-tag severity-watch";
    badgeEl.textContent = t("sevWatch") + suffix;
  } else {
    badgeEl.className = stateKind === "demo_replay" ? "severity-tag severity-archive" : "severity-tag severity-normal";
    badgeEl.textContent = t("sevNormal") + suffix;
  }
}

function render3DayOutlook(data) {
  const container = document.getElementById("outlook-3day-grid");
  if (!container) return;
  const th = data.thresholds || {};
  const watchTh = th.watch || 1000;
  const warnTh = th.warning || 2000;
  const dangerTh = th.danger || 3000;

  const stateKind = resolveRunState(data);
  const mlList = data.mode === "live" ? (data.jalsanket_ml_3d_forecast || []) : (data.predictions_1_to_3d || []);
  const gfList = data.glofas_7d_forecast || [];
  const dayNames = (stateKind === "replay" || stateKind === "demo_replay")
    ? [t("replayDay1"), t("replayDay2"), t("replayDay3")]
    : (stateKind === "stale"
      ? [t("snapDay1"), t("snapDay2"), t("snapDay3")]
      : [t("day1Label"), t("day2Label"), t("day3Label")]);

  container.innerHTML = "";
  for (let i = 0; i < 3; i++) {
    const ml = mlList[i] || {};
    const gf = gfList[i] || {};
    const mlFlow = Number(ml.discharge_median_m3s ?? ml.pred_median_m3s ?? 0);
    const gfFlow = Number(gf.median_m3s ?? 0);
    const maxFlow = Math.max(mlFlow, gfFlow);
    const rainMm = gf.rain_forecast_mm;

    let dayLvl = "NORMAL";
    if (maxFlow >= dangerTh) dayLvl = "DANGER";
    else if (maxFlow >= warnTh) dayLvl = "WARNING";
    else if (maxFlow >= watchTh) dayLvl = "WATCH";

    const card = document.createElement("div");
    card.className = "outlook-day-card";
    const dateStr = ml.date || gf.date || "";
    const rainLine = rainMm !== undefined && rainMm !== null ? `${t("rainLabel")}: ${rainMm} ${t("mmUnit")} • ` : "";

    card.innerHTML = `
      <div class="outlook-day-title">${dayNames[i]}${dateStr ? ` <small style="font-weight:400;color:var(--color-text-secondary);">(${dateStr})</small>` : ""}</div>
      <span class="severity-tag severity-normal"></span>
      <div class="outlook-day-meta">${rainLine}${t("flowLabel")}: ${Math.round(maxFlow)} m³/s</div>
    `;
    applyBadgeStyle(card.querySelector(".severity-tag"), stateKind === "stale" ? "UNAVAILABLE" : dayLvl, stateKind);
    container.appendChild(card);
  }
}

function updateAlertSummary(data) {
  lastForecastData = data;
  const noticeBox = document.getElementById("live-feed-notice");
  const noticeText = document.getElementById("live-feed-notice-text");
  const feedStatus = data.open_meteo_status;
  const sourceBadge = document.getElementById("chart-source-indicator");
  const mainTitle = document.getElementById("chart-main-title");

  if (data.mode === "replay") {
    if (noticeBox) noticeBox.style.display = "none";
    if (mainTitle) mainTitle.textContent = `${t("chartTitleReplay")} (${data.asof_date})`;
    if (sourceBadge) sourceBadge.textContent = data.data_as_of || data.asof_date || "";
  } else if (feedStatus && feedStatus.is_seeded_archive) {
    if (noticeBox && noticeText) {
      noticeBox.className = "gov-notice gov-notice-danger";
      noticeBox.style.display = "block";
      const endDt = feedStatus.archive_end_date || data.data_as_of || "—";
      if (appConfigData?.demo_mode || location.pathname === "/demo" || feedStatus.error?.startsWith("Offline demo mode")) {
        noticeBox.className = "gov-notice";
        noticeText.textContent = `Offline demonstration (Replay demo, data from ${endDt}). Live data requests are switched off.`;
      } else if (currentUiLang === "hi") {
        noticeText.textContent = `इंटरनेट / Open-Meteo अभी उपलब्ध नहीं है, इसलिए ${endDt} तक का पुराना संग्रहीत डेटा दिखाया जा रहा है (यह आज की लाइव स्थिति नहीं है)।`;
      } else if (currentUiLang === "bn") {
        noticeText.textContent = `Open-Meteo এখন পাওয়া যাচ্ছে না, তাই ${endDt} পর্যন্ত পুরনো সংরক্ষিত তথ্য দেখানো হচ্ছে (এটি আজকের লাইভ অবস্থা নয়)।`;
      } else {
        noticeText.textContent = `Open-Meteo unavailable; showing historical archive ending ${endDt} (NOT today's live river conditions).`;
      }
    }
    if (mainTitle) mainTitle.textContent = t("chartTitleArchive");
    if (sourceBadge) sourceBadge.textContent = feedStatus.archive_end_date || data.data_as_of || "";
  } else if (feedStatus && (feedStatus.flood === "stale_cache" || feedStatus.rain === "stale_cache" || feedStatus.error)) {
    if (noticeBox && noticeText) {
      noticeBox.className = "gov-notice gov-notice-warning";
      noticeBox.style.display = "block";
      const ageMin = feedStatus.flood_cache_age_min ? ` (${feedStatus.flood_cache_age_min} min)` : "";
      if (["seeded_archive", "stale_cache"].includes(feedStatus.rain) && ["live_api", "cache"].includes(feedStatus.flood)) {
        noticeText.textContent = currentUiLang === "hi" ? "वर्षा डेटा उपलब्ध नहीं है। संयुक्त पूर्वानुमान का उपयोग न करें।" :
          currentUiLang === "bn" ? "বৃষ্টির তথ্য পাওয়া যাচ্ছে না। সম্মিলিত পূর্বাভাস ব্যবহার করবেন না।" :
          "River data loaded. Current rainfall is unavailable, so the combined forecast is unavailable.";
      } else if (currentUiLang === "hi") {
        noticeText.textContent = `लाइव सेवा धीमी होने के कारण पिछला सहेजा हुआ डेटा दिखाया जा रहा है${ageMin}।`;
      } else if (currentUiLang === "bn") {
        noticeText.textContent = `লাইভ পরিষেবা ধীর থাকায় আগের সংরক্ষিত তথ্য দেখানো হচ্ছে${ageMin}।`;
      } else {
        noticeText.textContent = `Showing last cached GloFAS observations${ageMin}.`;
      }
    }
    if (mainTitle) mainTitle.textContent = t("chartTitleLive");
    if (sourceBadge) sourceBadge.textContent = data.data_as_of || "";
  } else {
    if (noticeBox) noticeBox.style.display = "none";
    if (mainTitle) mainTitle.textContent = t("chartTitleLive");
    if (sourceBadge) sourceBadge.textContent = `${t("modelNodeNote")} (${data.data_as_of || ""})`;
  }

  const historical = data.mode !== "replay" && !data.is_live_data;
  if (historical && mainTitle) mainTitle.textContent = t("chartTitleArchive") + " · " + (data.data_as_of || "");
  const rainBox = document.getElementById("rainfall-caveat-notice");
  const rainText = document.getElementById("rainfall-caveat-text");
  const rc = data.rainfall_caveat;
  if (rainBox && rainText && rc) {
    rainBox.style.display = "block";
    rainBox.className = rc.elevated_local_rain ? "gov-accordion gov-accordion-warning" : "gov-accordion";
    rainBox.open = Boolean(rc.elevated_local_rain);
    rainText.textContent = buildPlainRainNote(rc);
  } else if (rainBox) {
    rainBox.style.display = "none";
  }

  const alert = data.alert || {};
  const level = alert.level || "NORMAL";
  const stateKind = resolveRunState(data);
  const badge = document.getElementById("asb-level-badge");
  const cardBanner = document.getElementById("alert-summary-banner");
  const risingPill = document.getElementById("asb-rising-pill");

  cardBanner.className = "alert-summary-box";
  if (level === "DANGER") cardBanner.classList.add("alert-danger");
  else if (level === "WARNING") cardBanner.classList.add("alert-warning");
  else if (level === "WATCH") cardBanner.classList.add("alert-watch");

  applyBadgeStyle(badge, stateKind === "stale" ? "UNAVAILABLE" : level, stateKind);
  risingPill.style.display = alert.is_rising_fast ? "inline-block" : "none";

  document.getElementById("asb-station-title").textContent = locStationName(data.station);
  document.getElementById("asb-window-text").textContent = level === "NORMAL" ? "" : buildLocalizedWindowText(alert.expected_window);
  document.getElementById("asb-rationale-text").textContent = buildPlainExplanation(data);

  const lowConfEl = document.getElementById("low-confidence-advisory");
  const adv = data.confidence_advisory || {};
  if (lowConfEl) {
    if (adv.low_confidence || (adv.p90_warning_advisory && level !== "WARNING" && level !== "DANGER")) {
      if (currentUiLang === "hi") {
        lowConfEl.textContent = adv.low_confidence
          ? "कम भरोसा सूचना (द्वारकेश्वर): अचानक तेज बारिश में 2–3 दिन पहले बड़ी बाढ़ पकड़ना कठिन है (p50 ने 0/4 और p90 ने 3/4 पुरानी घटनाएं पकड़ीं)। भारी बारिश में हमेशा CWC/IMD सलाह देखें।"
          : `ऊपरी सीमा (p90) चेतावनी स्तर तक पहुँच रही है — सतर्क रहें और नया अपडेट देखते रहें।`;
      } else if (currentUiLang === "bn") {
        lowConfEl.textContent = adv.low_confidence
          ? "কম নির্ভরযোগ্যতা নোট (দ্বারকেশ্বর): হঠাৎ ভারী বৃষ্টিতে ২–৩ দিন আগে বড় বন্যা ধরা কঠিন (p50 ০/৪ এবং p90 ৩/৪টি পুরনো ঘটনা ধরেছে)। ভারী বর্ষণে CWC/IMD সতর্কতা দেখুন।"
          : "উচ্চ সীমা (p90) সতর্কতা সীমা ছুঁয়েছে — নিয়মিত আপডেট লক্ষ্য রাখুন।";
      } else {
        lowConfEl.textContent = adv.advisory_note || "Lower confidence on rapid surges — monitor CWC/IMD updates closely.";
      }
      lowConfEl.style.display = "block";
    } else {
      lowConfEl.style.display = "none";
    }
  }

  renderSourcesSideBySide(data);
  renderYesterdayComparison(data);

  const tipsUl = document.getElementById("action-checklist-ul");
  if (tipsUl) {
    tipsUl.innerHTML = "";
    buildPlainTips(level).forEach(tip => {
      const li = document.createElement("li");
      li.textContent = tip;
      tipsUl.appendChild(li);
    });
  }

  applyBadgeStyle(document.getElementById(`card-badge-${data.station?.id}`), stateKind === "stale" ? "UNAVAILABLE" : level, stateKind);
}

function renderActionIntelligence(data) {
  const intel = data.action_intelligence;
  const th = data.thresholds || {};
  const thBox = document.getElementById("station-thresholds-detail");
  const pillsEl = document.getElementById("consensus-pills");
  const noteEl = document.getElementById("consensus-tracks-note");
  const crestEl = document.getElementById("crest-timing-summary");
  const jumpBtn = document.getElementById("btn-jump-to-composer");

  if (thBox && th.watch) {
    const modeTag = (data.station?.official_threshold_registry?.active_mode === "official_cwc_gauge")
      ? "Official CWC Gauge Stage"
      : "Model-relative (GloFAS 1997–2026 Gumbel)";
    thBox.textContent = `${t("chartLegWatch")}: ${Math.round(th.watch)} m³/s • ${t("chartLegWarn")}: ${Math.round(th.warning)} m³/s • ${t("chartLegDanger")}: ${Math.round(th.danger)} m³/s • Mode: ${modeTag}`;
  }

  if (intel && pillsEl && crestEl) {
    pillsEl.innerHTML = `
      <span class="consensus-item">${t("chartLegWatch")}: <strong>${intel.tracks_above_watch}/${intel.ensemble_tracks_total}</strong></span>
      <span class="consensus-item">${t("chartLegWarn")}: <strong>${intel.tracks_above_warning}/${intel.ensemble_tracks_total}</strong></span>
      <span class="consensus-item">${t("chartLegDanger")}: <strong>${intel.tracks_above_danger}/${intel.ensemble_tracks_total}</strong></span>
    `;
    if (noteEl) {
      noteEl.textContent = currentUiLang === "hi"
        ? "4 मॉडल अनुमान ट्रैक (2 GloFAS + 2 जलसंकेत)"
        : (currentUiLang === "bn" ? "৪টি মডেল ট্র্যাক (২টি GloFAS + ২টি জলসংকেত)" : (intel.tracks_note || ""));
    }
    const adv = data.confidence_advisory || {};
    const probTxt = adv.warning_probability_1_3d !== undefined && adv.warning_probability_1_3d !== null
      ? ` • 1–3d Warning Prob: ${Math.round(adv.warning_probability_1_3d * 100)}% (Watch: ${Math.round((adv.watch_probability_1_3d || 0) * 100)}%)`
      : "";
    crestEl.textContent = (intel.projected_peak_date
      ? `${intel.projected_peak_m3s} m³/s (${intel.projected_peak_date})`
      : "") + probTxt;
  }

  if (jumpBtn && data.station) {
    jumpBtn.onclick = () => {
      document.getElementById("comp-station-select").value = data.station.id;
      updateComposerVillages();
      document.getElementById("comp-level-select").value = intel?.recommended_sms_level || "watch";
      const winStr = String(data.alert?.expected_window || "");
      const winSel = document.getElementById("comp-window-input");
      if (winSel) {
        if (winStr.includes("0 to 24")) winSel.value = "Within 0 to 24 hours";
        else if (winStr.includes("48 to 72")) winSel.value = "Within 48 to 72 hours";
        else winSel.value = "Within 24 to 48 hours";
      }
      document.querySelector('[data-tab="composer-screen"]')?.click();
    };
  }
}

function updateMapMarker(stationId, level) {
  if (level) {
    lastAlertLevelByStation[stationId] = level;
  }
  refreshMapMarkersPresentation();
}

function renderQuickPeaks(peaks) {
  const container = document.getElementById("quick-peaks-container");
  if (!container) return;
  container.innerHTML = "";
  peaks.forEach((p, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-gov-outline btn-gov-sm";
    btn.textContent = `#${idx + 1}: ${p.date} (${Math.round(p.peak_discharge_m3s)} m³/s)`;
    btn.addEventListener("click", () => {
      document.getElementById("replay-date-picker").value = p.date;
      loadStationForecast(currentStationId, "replay", p.date);
    });
    container.appendChild(btn);
  });
}

// 6. Chart.js Hydrograph Rendering (lazy-loaded on accordion open)
function renderHydrograph(data) {
  const canvas = document.getElementById("hydrograph-canvas");
  if (!canvas || !data) return;
  const thresholds = data.thresholds || {};
  const watchTh = thresholds.watch || 0;
  const warningTh = thresholds.warning || 0;
  const dangerTh = thresholds.danger || 0;

  document.getElementById("leg-th-watch").textContent = `${t("chartLegWatch")}: ${watchTh.toFixed(0)} m³/s`;
  document.getElementById("leg-th-warning").textContent = `${t("chartLegWarn")}: ${warningTh.toFixed(0)} m³/s`;
  document.getElementById("leg-th-danger").textContent = `${t("chartLegDanger")}: ${dangerTh.toFixed(0)} m³/s`;

  const ctx = canvas.getContext("2d");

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
  if (!window.Chart) {
    // A network-free plot for the replay and local archive. Break lines across missing values.
    canvas.width = 720;
    canvas.height = 400;
    canvas.style.width = "100%";
    canvas.style.height = "auto";
    const series = [
      ["GloFAS history", dischargeValues, "#075985"],
      [data.mode === "live" ? "GloFAS outlook" : "Persistence", glofasMedianValues, "#a14707"],
      ["JalSanket", mlMedianValues, "#6941a5"]
    ];
    const max = Math.max(1, ...series.flatMap(s => s[1]).filter(Number.isFinite)) * 1.1;
    const x = i => 100 + 590 * i / Math.max(1, labels.length - 1);
    const y = v => 345 - v * 265 / max;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, 720, 400);
    ctx.font = "20px sans-serif";
    ctx.fillStyle = "#243447";
    ctx.fillText("m³/s", 12, 55);
    ctx.fillText(labels[0] || "", 100, 385);
    ctx.fillText(labels.at(-1) || "", 570, 385);
    for (let i = 0; i <= 4; i++) {
      const value = max * i / 4;
      ctx.fillText(Math.round(value), 12, y(value) + 6);
      ctx.fillStyle = "#d5dee8";
      ctx.fillRect(100, y(value), 590, 1);
      ctx.fillStyle = "#243447";
    }
    series.forEach(([name, values, color], n) => {
      ctx.strokeStyle = ctx.fillStyle = color;
      ctx.fillText(name, 100 + n * 210, 36);
      ctx.lineWidth = 4;
      ctx.setLineDash([[], [10, 6], [4, 4]][n]);
      ctx.beginPath();
      values.forEach((v, i) => {
        if (!Number.isFinite(v)) return;
        if (Number.isFinite(values[i - 1])) ctx.lineTo(x(i), y(v));
        else ctx.moveTo(x(i), y(v));
        ctx.fillRect(x(i) - 3, y(v) - 3, 6, 6);
      });
      ctx.stroke();
    });
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", series.map(([name, values]) => name + " (m³/s) " +
      values.map((v, i) => Number.isFinite(v) ? labels[i] + " " + v : "").filter(Boolean).join(", ")).join(". "));
    return;
  }
  canvas.style.removeProperty("width");
  canvas.style.removeProperty("height");
  const warningLine = labels.map(() => warningTh);
  const dangerLine = labels.map(() => dangerTh);

  if (hydrographChart) hydrographChart.destroy();

  const datasets = [
    {
      label: data.mode === "live" ? t("chartLegObs") : t("chartLegReanalysis"),
      data: dischargeValues,
      borderColor: "#38bdf8",
      backgroundColor: "rgba(56, 189, 248, 0.08)",
      borderWidth: 2.5,
      tension: 0.25,
      pointRadius: 2,
      yAxisID: "y"
    },
    {
      label: t("chartLegMl"),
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
      label: "p90",
      data: mlP90Values,
      borderColor: "rgba(192, 132, 252, 0.45)",
      borderWidth: 1,
      pointRadius: 0,
      fill: "+1",
      backgroundColor: "rgba(192, 132, 252, 0.16)",
      yAxisID: "y"
    },
    {
      label: "p10",
      data: mlP10Values,
      borderColor: "rgba(192, 132, 252, 0.45)",
      borderWidth: 1,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      label: data.mode === "live" ? t("chartLegGlofas") : t("chartLegPersist"),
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
        label: "GloFAS p75",
        data: glofasP75Values,
        borderColor: "rgba(148, 163, 184, 0.35)",
        borderWidth: 1,
        pointRadius: 0,
        fill: "+1",
        backgroundColor: "rgba(148, 163, 184, 0.14)",
        yAxisID: "y"
      },
      {
        label: "GloFAS p25",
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
      label: t("chartLegWatch"),
      data: watchLine,
      borderColor: "rgba(245, 158, 11, 0.75)",
      borderDash: [5, 5],
      borderWidth: 1.5,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      label: t("chartLegWarn"),
      data: warningLine,
      borderColor: "rgba(249, 115, 22, 0.8)",
      borderDash: [5, 5],
      borderWidth: 1.5,
      pointRadius: 0,
      fill: false,
      yAxisID: "y"
    },
    {
      label: t("chartLegDanger"),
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
      label: t("chartLegRain"),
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
          title: { display: true, text: t("chartAxisFlow"), color: tickColor }
        },
        yRain: {
          type: "linear",
          position: "right",
          grid: { display: false },
          ticks: { color: rainColor },
          title: { display: true, text: t("chartAxisRain"), color: rainColor },
          min: 0,
          suggestedMax: 100
        }
      }
    }
  });
}

// 7. Alert Composer, Providers & Admin Directory
async function loadProvidersStatus() {
  try {
    const res = await fetch("/api/providers/status");
    if (!res.ok) return;
    const data = await res.json();
    const providers = data.providers || {};
    const tbody = document.getElementById("provider-status-tbody");
    if (!tbody) return;

    const readyLbl = currentUiLang === "hi" ? "तैयार (डिफ़ॉल्ट)" : (currentUiLang === "bn" ? "প্রস্তুত (ডিফল্ট)" : "Ready (Default)");
    const armedLbl = currentUiLang === "hi" ? "सक्रिय (.env)" : (currentUiLang === "bn" ? "সক্রিয় (.env)" : "Ready (.env)");
    const offLbl = currentUiLang === "hi" ? "बंद (.env)" : (currentUiLang === "bn" ? "বন্ধ (.env)" : "Disabled (.env)");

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

    addRow("MockProvider (Simulated)", readyLbl, "status-text-ready");
    addRow("Twilio (Live SMS)", offLbl, "status-text-off");
    addRow("MSG91 (India DLT SMS)", offLbl, "status-text-off");
  } catch (err) {
    console.warn("Provider status check failed:", err);
  }
}

function updateLiveChannelWarning() {
  const providerSel = document.getElementById("comp-provider-select");
  const warningEl = document.getElementById("live-channel-warning");
  const sendLbl = document.getElementById("btn-send-label");
  if (!providerSel || !warningEl) return;
  const isLive = providerSel.value === "twilio" || providerSel.value === "msg91";
  warningEl.style.display = isLive ? "block" : "none";
  if (sendLbl) {
    sendLbl.textContent = isLive ? t("btnSendLive") : t("btnSendSim");
  }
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
    ["Message", messageText]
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
    if (!elem) return;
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

  document.getElementById("btn-play-voice")?.addEventListener("click", playVoiceAlert);
  document.getElementById("btn-stop-voice")?.addEventListener("click", stopVoiceAlert);
  document.getElementById("btn-copy-caution")?.addEventListener("click", copyCitizenNotice);
  document.getElementById("btn-send-simulated")?.addEventListener("click", sendAlertDispatch);
  document.getElementById("btn-refresh-logs")?.addEventListener("click", loadAlertLogs);
  document.getElementById("btn-add-subscriber")?.addEventListener("click", addSubscriber);
  document.getElementById("btn-broadcast-station")?.addEventListener("click", broadcastStationAlerts);
  document.getElementById("btn-export-csv")?.addEventListener("click", exportSubscribersCsv);
  document.getElementById("csv-import-input")?.addEventListener("change", importSubscribersCsv);
  document.getElementById("btn-save-template")?.addEventListener("click", saveTemplateVersion);
}

function updateComposerVillages() {
  const stSel = document.getElementById("comp-station-select");
  const vilSelect = document.getElementById("comp-village-select");
  if (!stSel || !vilSelect) return;
  const stId = stSel.value;
  const prevVal = vilSelect.value;
  const st = stationsData.find(s => s.id === stId);
  vilSelect.innerHTML = "";

  if (st && st.villages) {
    st.villages.forEach(v => {
      const opt = document.createElement("option");
      opt.value = v;
      opt.textContent = locVillageName(v);
      vilSelect.appendChild(opt);
    });
    if (prevVal && st.villages.includes(prevVal)) {
      vilSelect.value = prevVal;
    }
  }
}

async function triggerAlertPreview() {
  const stId = document.getElementById("comp-station-select")?.value;
  const st = stationsData.find(s => s.id === stId);
  const village = document.getElementById("comp-village-select")?.value;
  const level = document.getElementById("comp-level-select")?.value;
  const lang = document.getElementById("comp-lang-select")?.value;
  const windowStr = document.getElementById("comp-window-input")?.value;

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

    const cardText = document.getElementById("noticeboard-card-text");
    const cardMeta = document.getElementById("noticeboard-card-meta");
    const cardBadge = document.getElementById("noticeboard-review-badge");
    if (cardText) cardText.textContent = data.rendered_text;
    if (cardMeta) cardMeta.textContent = `${locStationName(st)} · ${village} · ${level.toUpperCase()} (${lang.toUpperCase()})`;
    if (cardBadge) {
      const reviewed = data.review_status === "native_reviewed";
      cardBadge.textContent = reviewed ? "Native-speaker reviewed" : "DRAFT — needs native review";
      cardBadge.className = `severity-tag ${reviewed ? "severity-normal" : "severity-watch"}`;
    }

    const voiceNote = document.getElementById("voice-fallback-note");
    if (voiceNote) {
      if (data.voice?.fallback_note) {
        if (currentUiLang === "hi") {
          voiceNote.textContent = "बोलकर सुनाने के लिए हिंदी (hi-IN) आवाज़ का उपयोग हो रहा है।";
        } else if (currentUiLang === "bn") {
          voiceNote.textContent = "ভয়েস প্রিভিউয়ের জন্য হিন্দি (hi-IN) কণ্ঠস্বর ব্যবহার হচ্ছে।";
        } else {
          voiceNote.textContent = data.voice.fallback_note;
        }
        voiceNote.style.display = "block";
      } else {
        voiceNote.style.display = "none";
      }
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
  const segLabel = `${info.segments} ${info.segments === 1 ? t("segLabelSingular") : t("segLabelPlural")}`;
  let line = `${info.char_count} / ${maxChars} ${t("charsLabel")} • ${segLabel}`;
  if (info.segments > 2) {
    line += ` — ${t("smsTooLong")}`;
    summaryEl.className = "sms-length-line status-text-danger";
  } else {
    summaryEl.className = "sms-length-line";
  }
  summaryEl.textContent = line;
}

function copyCitizenNotice() {
  const msg = document.getElementById("composer-rendered-body").textContent.trim();
  const fullNotice = `${msg}\n\n[${t("footerDisclaimer")}]`;
  navigator.clipboard?.writeText(fullNotice).then(() => {
    const statusMsg = document.getElementById("send-status-msg");
    statusMsg.style.display = "block";
    statusMsg.className = "gov-notice gov-notice-success";
    statusMsg.textContent = t("copiedNotice");
    setTimeout(() => { statusMsg.style.display = "none"; }, 4000);
  });
}

function playVoiceAlert() {
  const text = document.getElementById("composer-rendered-body").textContent.trim();
  const lang = document.getElementById("comp-lang-select").value;
  const voiceNote = document.getElementById("voice-fallback-note");

  if (!text || !speechSynth) {
    if (voiceNote) {
      voiceNote.textContent = "Speech synthesis is not supported on this browser.";
      voiceNote.style.display = "block";
    }
    return;
  }

  stopVoiceAlert();

  let targetLang = "en-IN";
  if (lang === "bn") targetLang = "bn-IN";
  else if (lang === "hi" || lang === "bho" || lang === "mai") targetLang = "hi-IN";

  currentUtterance = new SpeechSynthesisUtterance(text);
  currentUtterance.lang = targetLang;

  const voices = speechSynth.getVoices ? speechSynth.getVoices() : [];
  if (voices.length > 0) {
    const baseLang = targetLang.split("-")[0];
    const matched = voices.find(v => v.lang === targetLang) || voices.find(v => v.lang.startsWith(baseLang));
    if (matched) {
      currentUtterance.voice = matched;
    } else if (voiceNote) {
      voiceNote.textContent = currentUiLang === "hi"
        ? `इस डिवाइस पर ${targetLang} आवाज़ उपलब्ध नहीं है; ब्राउज़र की डिफ़ॉल्ट आवाज़ चलेगी।`
        : `No native ${targetLang} voice installed on this device; browser default speech voice will be used.`;
      voiceNote.style.display = "block";
    }
  }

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
  const stopBtn = document.getElementById("btn-stop-voice");
  if (stopBtn) stopBtn.style.display = "none";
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
  const dryRun = Boolean(document.getElementById("comp-dry-run-checkbox")?.checked);
  const channelLabel = providerSel.options[providerSel.selectedIndex]?.text || provider;
  const messageText = document.getElementById("composer-rendered-body").textContent.trim();

  const executeSend = async () => {
    const statusMsg = document.getElementById("send-status-msg");
    try {
      const res = await apiFetch("/api/alerts/send", {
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
          provider,
          dry_run: dryRun
        })
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Dispatch failed");

      statusMsg.style.display = "block";
      if (json.success) {
        statusMsg.className = "gov-notice gov-notice-success";
        statusMsg.textContent = `${json.provider} — ${json.message_id} (${json.segments} ${t("segLabelPlural")})`;
      } else {
        statusMsg.className = "gov-notice gov-notice-danger";
        statusMsg.textContent = `${json.provider}: ${json.error}`;
      }
      setTimeout(() => { statusMsg.style.display = "none"; }, 6000);
      loadAlertLogs();
    } catch (err) {
      statusMsg.style.display = "block";
      statusMsg.className = "gov-notice gov-notice-danger";
      statusMsg.textContent = err.message;
    }
  };

  if (provider === "twilio" || provider === "msg91") {
    openDispatchConfirmation({
      severity: level,
      channelLabel,
      recipientCountText: `1 (${recipient})`,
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
      tbody.innerHTML = `<tr><td colspan="6">-</td></tr>`;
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
      delBtn.textContent = "×";
      delBtn.onclick = async () => {
        await apiFetch(`/api/subscribers/${s.id}`, { method: "DELETE" });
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
    const res = await apiFetch("/api/subscribers", {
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
  const dryRun = Boolean(document.getElementById("comp-dry-run-checkbox")?.checked);
  const channelLabel = providerSel.options[providerSel.selectedIndex]?.text || provider;
  const messageText = document.getElementById("composer-rendered-body").textContent.trim();

  const executeBroadcast = async () => {
    try {
      const res = await apiFetch("/api/alerts/broadcast", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ station_id, level, window: windowStr, provider, dry_run: dryRun })
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Broadcast failed");

      const statusMsg = document.getElementById("send-status-msg");
      statusMsg.style.display = "block";
      statusMsg.className = json.succeeded > 0 ? "gov-notice gov-notice-success" : "gov-notice gov-notice-danger";
      statusMsg.textContent = `${json.provider}: ${json.succeeded}/${json.total_targeted}`;
      loadAlertLogs();
    } catch (err) {
      alert(err.message);
    }
  };

  if (provider === "twilio" || provider === "msg91") {
    openDispatchConfirmation({
      severity: level,
      channelLabel,
      recipientCountText: `${cachedSubscribersCount}`,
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
    if (!tbody) return;
    tbody.innerHTML = "";

    const logs = json.logs || [];
    if (logs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="9">-</td></tr>`;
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
      badge.textContent = lvlKey.toUpperCase();
      tdLvl.appendChild(badge);

      const tdLang = document.createElement("td");
      tdLang.textContent = log.language;

      const tdSeg = document.createElement("td");
      tdSeg.textContent = `${log.segments} (${log.encoding})`;

      const tdMsg = document.createElement("td");
      tdMsg.style.maxWidth = "240px";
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

// 8. Model Card & Metrics Table
async function loadMetricsTable() {
  try {
    const res = await fetch("/api/metrics");
    const metricsData = await res.json();
    const tbody = document.getElementById("metrics-tbody");
    if (!tbody) return;
    tbody.innerHTML = "";

    for (const st of Object.values(metricsData)) {
      const stName = st.station_name;
      const horizons = st.horizons || {};

      for (const [hKey, hData] of Object.entries(horizons)) {
        const allD = hData.all_days || {};
        const mon = hData.monsoon_june_oct || {};
        const unc = hData.uncertainty_p10_p90 || {};
        const cov = unc.empirical_coverage || 0;
        const width = unc.mean_width_m3s ?? 0;
        const ew = hData.events_watch_level || {};
        const ewarn = hData.events_warning_level || {};

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><strong>${stName}</strong></td>
          <td><code>${hKey}</code></td>
          <td><span class="status-text-ready">${allD.nse_ml?.toFixed(3)}</span> / <span class="status-text-off">${allD.nse_persistence?.toFixed(3)}</span></td>
          <td><strong style="color:var(--color-link);">${mon.nse_ml?.toFixed(3)}</strong></td>
          <td>${allD.rmse_ml_m3s?.toFixed(1)} / ${allD.mae_ml_m3s?.toFixed(1)}</td>
          <td><strong style="color:var(--color-link);">${(cov * 100).toFixed(1)}%</strong></td>
          <td>${width.toFixed(1)}</td>
          <td><b>${ew.csi?.toFixed(2)}</b></td>
          <td><b>${ewarn.csi?.toFixed(2)}</b></td>
        `;
        tbody.appendChild(tr);
      }
    }
  } catch (err) {
    console.error("Failed to load metrics table:", err);
  }
}

// 9. Prospective Forecast Snapshots & Pilot Prep Sheet
async function loadForecastSnapshots() {
  const tbody = document.getElementById("snapshots-tbody");
  if (!tbody) return;
  try {
    const res = await fetch("/api/forecasts/snapshots?limit=15");
    if (!res.ok) return;
    const data = await res.json();
    const snaps = data.snapshots || [];
    tbody.innerHTML = "";
    if (snaps.length === 0) {
      const emptyMsg = currentUiLang === "hi"
        ? "अभी कोई लाइव स्नैपशॉट दर्ज नहीं है (लाइव डेटा लोड होने पर अपने आप दर्ज होगा)।"
        : (currentUiLang === "bn" ? "এখনো কোনো লাইভ স্ন্যাপশট নেই (লাইভ ডেটা এলে স্বয়ংক্রিয়ভাবে যুক্ত হবে)।" : "No live snapshots logged yet.");
      tbody.innerHTML = `<tr><td colspan="6">${emptyMsg}</td></tr>`;
      return;
    }
    snaps.forEach(s => {
      const tr = document.createElement("tr");
      const jsStr = (s.jalsanket_3d || []).map(x => `${x.point_m3s}`).join(" / ");
      const glStr = (s.glofas_3d || []).map(x => `${x.median_m3s}`).join(" / ");
      tr.innerHTML = `
        <td><code>${escapeHtml(s.issue_date)}</code></td>
        <td>${escapeHtml(s.station_name || s.station_id)}</td>
        <td><span class="severity-tag severity-${escapeHtml(String(s.alert_level || "normal").toLowerCase())}">${escapeHtml(s.alert_level || "NORMAL")}</span></td>
        <td><code>${escapeHtml(jsStr || "-")}</code></td>
        <td><code>${escapeHtml(glStr || "-")}</code></td>
        <td>${escapeHtml(s.feed_source || "-")}</td>
      `;
      tbody.appendChild(tr);
    });
  } catch (err) {
    console.warn("Failed to load forecast snapshots:", err);
  }
}

function setupPilotPrepSheet() {
  document.getElementById("btn-refresh-snapshots")?.addEventListener("click", loadForecastSnapshots);
  document.getElementById("btn-print-pilot-sheet")?.addEventListener("click", () => window.print());
  document.getElementById("btn-copy-pilot-sheet")?.addEventListener("click", () => {
    const stSel = document.getElementById("comp-station-select");
    const stText = stSel?.options[stSel.selectedIndex]?.text || "";
    const vil = document.getElementById("comp-village-select")?.value || "";
    const shelter = document.getElementById("pilot-shelter-input")?.value.trim() || "[Verify locally]";
    const safeRoute = document.getElementById("pilot-saferoute-input")?.value.trim() || "[Verify locally]";
    const partner = document.getElementById("pilot-partner-input")?.value.trim() || "[Verify locally]";
    const fallback = document.getElementById("pilot-fallback-input")?.value.trim() || "";
    const smsText = document.getElementById("composer-rendered-body")?.textContent.trim() || "";

    const sheet = [
      "=== JalSanket 2027 Pilot Field Sheet ===",
      `Station: ${stText}`,
      `Example Village: ${vil}`,
      `Elevated Shelter / High Ground: ${shelter}`,
      `Safe Route & First Road Cut Off: ${safeRoute}`,
      `Local Partner Role: ${partner}`,
      `Backup Channels: ${fallback}`,
      `Draft Alert (NEEDS NATIVE REVIEW): ${smsText}`,
      "Helpline: 112"
    ].join("\n");

    navigator.clipboard?.writeText(sheet).then(() => {
      const statusEl = document.getElementById("pilot-sheet-status");
      if (statusEl) {
        statusEl.textContent = t("copiedSheet");
        setTimeout(() => { statusEl.textContent = ""; }, 4000);
      }
    });
  });
}

// 10. v2 Extensions: Config, Status Badge, My Village, Share, Learn Hub, Templates, CSV
async function loadAppConfig() {
  try {
    const res = await fetch("/api/config");
    if (!res.ok) return;
    const cfg = await res.json();
    appConfigData = { ...appConfigData, ...cfg };
    const demoBanner = document.getElementById("demo-mode-banner");
    if (demoBanner) {
      demoBanner.style.display = cfg.demo_mode ? "block" : "none";
    }
    const picker = document.getElementById("replay-date-picker");
    if (picker) {
      if (cfg.replay_min_date) picker.min = cfg.replay_min_date;
      if (cfg.replay_max_date) picker.max = cfg.replay_max_date;
      if (cfg.default_replay_date) picker.value = cfg.default_replay_date;
    }
  } catch (_e) {
    // keep defaults
  }
}

async function loadServiceStatusBadge() {
  const el = document.getElementById("footer-last-updated");
  if (!el) return;
  try {
    const res = await fetch("/api/status");
    if (!res.ok) return;
    const data = await res.json();
    const freshTxt = data.data_fresh ? "Fresh" : `Age ${data.forecast_age_hours ?? "?"}h`;
    const dateTxt = data.latest_snapshot_date || new Date().toISOString().split("T")[0];
    el.textContent = `${dateTxt} (${freshTxt})`;
  } catch (_e) {
    el.textContent = "Cached / Offline";
  }
}

function populateMyVillageSelector() {
  const sel = document.getElementById("my-village-select");
  if (!sel || !stationsData.length) return;
  const saved = (() => {
    try { return localStorage.getItem("jalsanket_my_village") || ""; } catch (_e) { return ""; }
  })();
  sel.innerHTML = "";
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "--";
  sel.appendChild(placeholder);

  stationsData.forEach(st => {
    (st.villages || []).forEach(v => {
      const opt = document.createElement("option");
      opt.value = `${st.id}::${v}`;
      opt.textContent = `${locVillageName(v)} (${locRiverName(st.river)})`;
      sel.appendChild(opt);
    });
  });

  if (saved) {
    const match = Array.from(sel.options).find(o => o.value.endsWith(`::${saved}`));
    if (match) sel.value = match.value;
  }
}

function setupMyVillageAndShare() {
  const sel = document.getElementById("my-village-select");
  sel?.addEventListener("change", () => {
    const val = sel.value;
    if (!val) return;
    const [stId, village] = val.split("::");
    try { localStorage.setItem("jalsanket_my_village", village); } catch (_e) {}
    if (stId && stId !== currentStationId) selectStation(stId);
    const compSt = document.getElementById("comp-station-select");
    const compVil = document.getElementById("comp-village-select");
    if (compSt && stId) {
      compSt.value = stId;
      updateComposerVillages();
      if (compVil && village) compVil.value = village;
      triggerAlertPreview();
    }
  });

  document.getElementById("btn-print-notice")?.addEventListener("click", () => window.print());
  document.getElementById("btn-share-status")?.addEventListener("click", async () => {
    const stName = document.getElementById("asb-station-title")?.textContent || "JalSanket";
    const lvl = document.getElementById("asb-level-badge")?.textContent || "";
    const reason = document.getElementById("asb-rationale-text")?.textContent || "";
    const shareText = `${stName}: ${lvl}\n${reason}\n[Modelled GloFAS estimate — follow CWC/IMD/NDMA & Helpline 112]`;
    const fb = document.getElementById("share-status-feedback");
    try {
      if (navigator.share) {
        await navigator.share({ title: `JalSanket — ${stName}`, text: shareText });
      } else if (navigator.clipboard) {
        await navigator.clipboard.writeText(shareText);
      }
      if (fb) {
        fb.textContent = t("copiedNotice");
        fb.style.display = "block";
        setTimeout(() => { fb.style.display = "none"; }, 4000);
      }
    } catch (_e) {
      // cancelled share
    }
  });
}

function setupLearnTab() {
  document.getElementById("learn-search-input")?.addEventListener("input", renderLearnCards);
  document.getElementById("btn-print-learn")?.addEventListener("click", () => window.print());
  renderLearnCards();
}

function renderLearnCards() {
  const container = document.getElementById("learn-cards-container");
  if (!container) return;
  const cards = window.JALSANKET_LEARN_CARDS || [];
  const query = (document.getElementById("learn-search-input")?.value || "").trim().toLowerCase();
  container.innerHTML = "";

  const filtered = cards.filter(card => {
    if (!query) return true;
    const loc = card[currentUiLang] || card.en;
    const hay = `${loc.title} ${loc.body} ${(loc.bullets || []).join(" ")} ${card.sourceLabel}`.toLowerCase();
    return hay.includes(query);
  });

  if (filtered.length === 0) {
    const p = document.createElement("p");
    p.className = "field-help";
    p.textContent = "No matching guides found.";
    container.appendChild(p);
    return;
  }

  filtered.forEach(card => {
    const loc = card[currentUiLang] || card.en;
    const article = document.createElement("article");
    article.className = "gov-panel";
    article.style.marginBottom = "12px";

    const h3 = document.createElement("h3");
    h3.className = "gov-panel-heading";
    h3.style.marginBottom = "6px";
    h3.textContent = loc.title;

    const body = document.createElement("p");
    body.style.fontSize = "14px";
    body.style.marginBottom = "8px";
    body.textContent = loc.body;

    const ul = document.createElement("ul");
    ul.className = "plain-tips-list";
    ul.style.marginBottom = "10px";
    (loc.bullets || []).forEach(b => {
      const li = document.createElement("li");
      li.textContent = b;
      ul.appendChild(li);
    });

    const meta = document.createElement("div");
    meta.className = "field-help";
    meta.style.margin = "0";
    const srcA = document.createElement("a");
    srcA.href = card.sourceUrl;
    srcA.target = "_blank";
    srcA.rel = "noopener noreferrer";
    srcA.textContent = card.sourceLabel;
    meta.append("Source: ", srcA);
    if (card.secondaryUrl) {
      const secA = document.createElement("a");
      secA.href = card.secondaryUrl;
      secA.target = "_blank";
      secA.rel = "noopener noreferrer";
      secA.textContent = card.secondaryLabel;
      meta.append(" • ", secA);
    }
    meta.append(` • Last checked: ${card.lastChecked}`);

    article.append(h3, body, ul, meta);
    container.appendChild(article);
  });
}

async function exportSubscribersCsv() {
  try {
    const res = await apiFetch("/api/subscribers/export");
    if (!res.ok) throw new Error("Export failed");
    const csv = await res.text();
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "jalsanket_subscribers.csv";
    a.click();
  } catch (err) {
    alert(err.message);
  }
}

async function importSubscribersCsv(event) {
  const file = event.target?.files?.[0];
  if (!file) return;
  try {
    const csv_text = await file.text();
    const res = await apiFetch("/api/subscribers/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ csv_text })
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.detail || "CSV import failed");
    loadSubscribers();
  } catch (err) {
    alert(err.message);
  } finally {
    event.target.value = "";
  }
}

async function loadTemplateManager() {
  try {
    const res = await fetch("/api/templates");
    if (!res.ok) return;
    const data = await res.json();
    const lvl = document.getElementById("comp-level-select")?.value || "watch";
    const lang = document.getElementById("comp-lang-select")?.value || "hi";
    const entry = data.templates?.[lvl]?.[lang];
    const txt = document.getElementById("tpl-edit-text");
    const rev = document.getElementById("tpl-edit-review");
    if (entry && txt) txt.value = entry.template || "";
    if (entry && rev) rev.value = entry.review_status || "draft";
  } catch (_e) {
    // ignore
  }
}

async function loadClaimsSummary() {
  const box = document.getElementById("claims-summary-box");
  if (!box) return;
  try {
    const res = await fetch("/api/claims");
    if (!res.ok) return;
    const data = await res.json();
    const epItems = (data.warning_episodes || [])
      .map(w => `${w.station_name}: p50 ${w.p50_episodes_hit}/${w.p50_episodes_total}, p90 ${w.p90_episodes_hit}/${w.p50_episodes_total}`)
      .join(" • ");
    box.innerHTML = `
      <div><strong>Headline Summary (<code>docs/CLAIMS.md</code>):</strong> ${escapeHtml(data.evaluation_window || "")}</div>
      <div style="margin-top:4px; color:var(--color-text-secondary);">Warning episodes caught (17 seasons): ${escapeHtml(epItems)}</div>
    `;
  } catch (_e) {
    box.textContent = "Headline metrics from docs/CLAIMS.md (offline cached view).";
  }
}

function renderYesterdayComparison(data) {
  const panel = document.getElementById("recent-accuracy-panel");
  const heading = document.getElementById("recent-accuracy-heading");
  const grid = document.getElementById("recent-accuracy-grid");
  const noteEl = document.getElementById("recent-accuracy-note");
  const snapBtn = document.getElementById("btn-load-latest-snapshot");
  if (!panel || !grid) return;

  const yc = data?.yesterday_comparison;
  if (!yc || data?.mode === "replay") {
    panel.style.display = "none";
    return;
  }
  panel.style.display = "block";

  if (heading) {
    heading.textContent = currentUiLang === "hi"
      ? "कल का अनुमान बनाम आज का वास्तविक और कल का पूर्वानुमान"
      : (currentUiLang === "bn"
        ? "গতকালের পূর্বাভাস বনাম আজকের বাস্তব ও আগামীকাল"
        : "Yesterday's prediction vs. Today's actual & Tomorrow");
  }

  const errSign = yc.error_m3s > 0 ? "+" : "";
  const pctStr = yc.abs_error_pct != null ? ` (${yc.abs_error_pct}%)` : "";
  const bandClass = yc.within_p10_p90 ? "severity-normal" : "severity-watch";
  const bandLabel = yc.within_p10_p90
    ? (currentUiLang === "hi" ? "p10–p90 सीमा के भीतर" : (currentUiLang === "bn" ? "p10–p90 সীমার মধ্যে" : "Inside p10–p90 band"))
    : (currentUiLang === "hi" ? "p10–p90 सीमा के बाहर" : (currentUiLang === "bn" ? "p10–p90 সীমার বাইরে" : "Outside p10–p90 band"));

  const tmr = yc.tomorrow_forecast;
  const lblYest = currentUiLang === "hi" ? "कल का अनुमान" : (currentUiLang === "bn" ? "গতকালের পূর্বাভাস" : "Yesterday's forecast");
  const lblToday = currentUiLang === "hi" ? "आज का वास्तविक (GloFAS)" : (currentUiLang === "bn" ? "আজকের বাস্তব (GloFAS)" : "Today's GloFAS actual");
  const lblTmr = currentUiLang === "hi" ? "कल के लिए अनुमान" : (currentUiLang === "bn" ? "আগামীকালের পূর্বাভাস" : "Forecast for tomorrow");

  grid.innerHTML = `
    <div class="source-compare-card">
      <h3>${escapeHtml(lblYest)} (${escapeHtml(yc.yesterday_date)} → ${escapeHtml(yc.target_date)})</h3>
      <div style="font-size:18px;font-weight:700;color:var(--color-heading);">${escapeHtml(String(yc.yesterday_predicted_m3s))} m³/s</div>
      <div class="field-help" style="margin:0;">p10–p90: ${escapeHtml(String(yc.yesterday_p10_m3s ?? "-"))}–${escapeHtml(String(yc.yesterday_p90_m3s ?? "-"))} m³/s</div>
    </div>
    <div class="source-compare-card">
      <h3>${escapeHtml(lblToday)} (${escapeHtml(yc.target_date)})</h3>
      <div style="font-size:18px;font-weight:700;color:var(--color-heading);">${escapeHtml(String(yc.today_actual_m3s))} m³/s</div>
      <div><span class="severity-tag ${bandClass}">${escapeHtml(errSign + yc.error_m3s + " m³/s" + pctStr)} · ${escapeHtml(bandLabel)}</span></div>
    </div>
    <div class="source-compare-card">
      <h3>${escapeHtml(lblTmr)}${tmr ? ` (${escapeHtml(tmr.date)})` : ""}</h3>
      <div style="font-size:18px;font-weight:700;color:var(--color-heading);">${tmr ? escapeHtml(String(tmr.discharge_median_m3s)) + " m³/s" : "-"}</div>
      <div class="field-help" style="margin:0;">${tmr ? `p10–p90: ${escapeHtml(String(tmr.p10_m3s ?? "-"))}–${escapeHtml(String(tmr.p90_m3s ?? "-"))} m³/s · GloFAS: ${escapeHtml(String(tmr.glofas_median_m3s ?? "-"))} m³/s` : ""}</div>
    </div>
  `;

  if (noteEl) {
    noteEl.textContent = currentUiLang === "hi"
      ? `${yc.yesterday_date} तक के डेटा से ${yc.target_date} का कैज़ुअल अनुमान बनाम GloFAS मॉडल वास्तविक मान (भौतिक CWC गेज नहीं)।`
      : (currentUiLang === "bn"
        ? `${yc.yesterday_date} পর্যন্ত তথ্য থেকে ${yc.target_date}-এর অনুমান ও GloFAS বাস্তব প্রবাহ (সরাসরি CWC গেজ নয়)।`
        : `Causal 1-day check (${yc.yesterday_date} data -> ${yc.target_date} GloFAS modelled actual; not physical CWC gauge readings).`);
  }

  if (snapBtn && data.station?.id) {
    snapBtn.hidden = true;
    getFallbackSnapshot().then((fb) => {
      const fbStation = fb?.live?.[data.station.id];
      const fbDate = fbStation?.data_as_of;
      if (fbStation && fbStation.yesterday_comparison && fbDate && data.data_as_of && fbDate > data.data_as_of) {
        snapBtn.textContent = `View ${fbDate} live snapshot`;
        snapBtn.hidden = false;
        snapBtn.onclick = () => {
          cacheStationSummary(data.station.id, fbStation);
          renderStationCardsList();
          updateAlertSummary(fbStation);
          render3DayOutlook(fbStation);
          renderActionIntelligence(fbStation);
          renderHydrograph(fbStation);
        };
      }
    }).catch(() => {});
  }
}

function renderSourcesSideBySide(data) {
  const grid = document.getElementById("sources-side-grid");
  const disagreeBox = document.getElementById("sources-disagreement-banner");
  let sc = data.sources_comparison;
  if (!grid) return;
  grid.replaceChildren();
  if (disagreeBox) disagreeBox.style.display = "none";
  if (!sc) {
    const mlPeak = Math.max(0, ...(data.jalsanket_ml_3d_forecast || []).map(x => Number(x.discharge_median_m3s || 0)));
    const gfPeak = Math.max(0, ...(data.glofas_7d_forecast || []).map(x => Number(x.median_m3s || 0)));
    sc = {
      sources_disagree: false,
      jalsanket: { label: "JalSanket 1–3d Modelled Outlook", level: data.alert?.level || "NORMAL", peak_m3s: Math.round(mlPeak), data_kind: "Cached model summary." },
      glofas: { label: "Copernicus GloFAS 1–3d Forecast", level: data.alert?.level || "NORMAL", peak_m3s: gfPeak ? Math.round(gfPeak) : null, data_kind: "Cached GloFAS outlook." },
      official_bulletin: {
        label: "Official CWC & State Bulletins",
        status_text: "Check the official portals for gauge heights and warnings.",
        links: [{ name: "CWC Flood Portal", url: "https://ffs.india-water.gov.in/" }, { name: "NDMA SACHET", url: "https://sachet.ndma.gov.in/" }]
      }
    };
  }

  if (disagreeBox) {
    if (sc.sources_disagree) {
      disagreeBox.textContent = sc.comparison_note || "Forecast sources disagree — check official CWC/IMD advisories.";
      disagreeBox.style.display = "block";
    } else {
      disagreeBox.style.display = "none";
    }
  }

  const js = {...sc.jalsanket};
  const gl = {...sc.glofas};
  if (data.open_meteo_status?.is_seeded_archive) {
    js.label = "JalSanket historical model run";
    gl.label = "GloFAS historical reanalysis";
    gl.data_kind = "Archived modelled discharge for the days after the replay date.";
  }
  const off = sc.official_bulletin || {};
  const past = data.mode === "replay" || !data.is_live_data;
  const tier = source => past && data.open_meteo_status?.rain === "seeded_archive" &&
    !data.open_meteo_status?.is_seeded_archive ? "Incomplete data" : past ? t("pastRun") + " · " + (data.asof_date || data.data_as_of || "—") +
    " · " + (source.level || "—") : source.level || "—";
  const linkHtml = (off.links || [])
    .map(l => `<a href="${escapeHtml(l.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(l.name)}</a>`)
    .join(" · ");

  grid.innerHTML = `
    <div class="source-compare-card">
      <h3>${escapeHtml(js.label || "JalSanket 1–3d Modelled Outlook")}</h3>
        <div><span class="severity-tag severity-${past ? "archive" : escapeHtml(String(js.level).toLowerCase())}">${escapeHtml(tier(js))}</span></div>
      <div class="field-help" style="margin:0;">Peak: ${js.peak_m3s != null ? `${js.peak_m3s} m³/s` : "-"} ${js.p90_peak_m3s != null ? `(p10–p90 max: ${js.p10_peak_m3s}–${js.p90_peak_m3s})` : ""}</div>
      <div class="field-help" style="margin:0;">${escapeHtml(js.data_kind || "")}</div>
    </div>
    <div class="source-compare-card">
      <h3>${escapeHtml(gl.label || "Copernicus GloFAS 1–3d Forecast")}</h3>
        <div><span class="severity-tag severity-${past ? "archive" : escapeHtml(String(gl.level).toLowerCase())}">${escapeHtml(tier(gl))}</span></div>
      <div class="field-help" style="margin:0;">Peak: ${gl.peak_m3s != null ? `${gl.peak_m3s} m³/s` : "Replay mode / unavailable"}</div>
      <div class="field-help" style="margin:0;">${escapeHtml(gl.data_kind || "")}</div>
    </div>
    <div class="source-compare-card">
      <h3>${escapeHtml(off.label || "Official CWC & State Bulletins")}</h3>
        <div class="gauge-reading" hidden></div>
      <div class="field-help" style="margin:0;">${escapeHtml(off.status_text || "")}</div>
      <div style="font-size:13px; margin-top:4px;">${linkHtml}</div>
      <div class="field-help" style="margin:0;">Emergency: <strong>112</strong></div>
    </div>
  `;
  const gauge = grid.querySelector(".gauge-reading");
  if (data.station?.id && data.mode !== "replay" && !past) {
    fetch("/api/observed/" + encodeURIComponent(data.station.id) + "?limit=1")
      .then(res => res.ok ? res.json() : null)
      .then(result => {
        const row = result?.readings?.[0];
        if (!row || !gauge.isConnected) return;
        const readings = [];
        if (Number.isFinite(row.stage_m)) readings.push(row.stage_m + " m gauge height");
        if (Number.isFinite(row.discharge_m3s)) readings.push(row.discharge_m3s + " m³/s discharge");
        if (!readings.length) return;
        gauge.textContent = ["Latest manual import", row.date, ...readings, row.source, row.quality_flag].join(" · ");
        gauge.hidden = false;
      }).catch(() => {});
  }
}

async function loadTrackRecord() {
  const tbody = document.getElementById("track-record-tbody");
  const noteEl = document.getElementById("track-record-note");
  if (!tbody) return;
  try {
    const res = await fetch("/api/verification/track-record");
    if (!res.ok) return;
    const data = await res.json();
    if (noteEl) noteEl.textContent = data.note || "";
    const baselines = data.baselines || {};
    tbody.innerHTML = "";
    for (const [key, label] of [
      ["jalsanket", "JalSanket 1–3d"],
      ["glofas", "GloFAS Median"],
      ["persistence", "Persistence Baseline"]
    ]) {
      const b = baselines[key] || {};
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><strong>${escapeHtml(label)}</strong></td>
        <td>${b.scored_forecasts ?? 0}</td>
        <td>${b.watch_hits ?? 0}</td>
        <td>${b.watch_misses ?? 0}</td>
        <td>${b.watch_false_alarms ?? 0}</td>
        <td>${b.watch_hit_rate != null ? `${(b.watch_hit_rate * 100).toFixed(1)}%` : "-"}</td>
        <td>${b.mean_lead_days != null ? b.mean_lead_days : "-"}</td>
        <td>${b.mae_m3s != null ? b.mae_m3s : "-"}</td>
      `;
      tbody.appendChild(tr);
    }
  } catch (_e) {
    if (noteEl) noteEl.textContent = "Track record unavailable offline.";
  }
}

async function saveTemplateVersion() {
  const level = document.getElementById("comp-level-select")?.value || "watch";
  const language = document.getElementById("comp-lang-select")?.value || "hi";
  const template_text = document.getElementById("tpl-edit-text")?.value.trim() || "";
  const review_status = document.getElementById("tpl-edit-review")?.value || "draft";
  const statusEl = document.getElementById("tpl-edit-status");
  try {
    const res = await apiFetch("/api/templates", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ level, language, template_text, review_status })
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.detail || "Save failed");
    if (statusEl) statusEl.textContent = "Saved template version.";
    triggerAlertPreview();
  } catch (err) {
    if (statusEl) statusEl.textContent = err.message;
  }
}

async function refreshPilot() {
  const output = document.getElementById("pilot-results");
  const percent = value => value == null ? "No data" : Math.round(value * 100) + "%";
  try {
    const response = await apiFetch("/api/pilot/metrics");
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (!currentAuth.authenticated) return;
    const lines = [
      "Simulations only · " + data.sent + " approved messages",
      "Delivered within ten minutes: " + percent(data.delivery_within_10_minutes),
      "Mean lead time: " + (data.mean_lead_minutes == null ? "No matched outcomes" : Math.round(data.mean_lead_minutes) + " min"),
      ...data.feedback.map(row => row.cohort + " (" + row.responses + ") · Understood " + percent(row.comprehension) +
        " · Acted " + percent(row.acted) + " · Would accept another alert " + percent(row.false_alarm_tolerance))
    ];
    output.replaceChildren(...lines.map(line => {
      const p = document.createElement("p");
      p.textContent = line;
      return p;
    }));
  } catch {
    output.textContent = "Results unavailable.";
  }
}

document.getElementById("pilot-panel").addEventListener("toggle", event => {
  if (event.target.open) refreshPilot();
});
document.getElementById("pilot-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector("button");
  const status = document.getElementById("pilot-save");
  button.disabled = true;
  try {
    const result = await apiFetch("/api/pilot/feedback", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form)))
    });
    if (!result.ok) throw new Error();
    form.reset();
    status.textContent = "Feedback recorded.";
    await refreshPilot();
  } catch {
    status.textContent = "Save unconfirmed. Check results before trying again.";
  } finally {
    button.disabled = false;
  }
});

function drill(id) { return document.getElementById("drill-" + id); }

function clearDrill() {
  drill("save").hidden = true;
  drill("source").value = "";
  for (const id of ["texts", "drafts", "status"]) drill(id).replaceChildren();
}

async function drillRequest(path, body) {
  const res = await apiFetch("/api/alerts/" + path, body ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  } : {});
  const data = await res.json();
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check all required fields.");
  if (!currentAuth.authenticated) throw new Error("Sign in again.");
  return data;
}

function drillAction(button, action) {
  button.onclick = async () => {
    button.disabled = true;
    drill("status").textContent = "";
    try { await action(); }
    catch (err) { drill("status").textContent = err.message; }
    finally { button.disabled = false; }
  };
}

function showTranslations(parent, texts) {
  for (const [language, text] of Object.entries(texts)) {
    const p = document.createElement("p");
    p.lang = language;
    p.textContent = language.toUpperCase() + " · " + text;
    parent.append(p);
  }
}

async function loadDrafts() {
  const target = drill("drafts");
  const {drafts} = await drillRequest("drafts");
  target.replaceChildren();
  for (const d of drafts) {
    const row = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = [d.village, d.level, d.status, d.approvers.length + "/" + d.approvals_required,
      d.escalated ? "Review overdue" : ""].join(" · ");
    row.append(summary);
    const context = document.createElement("p");
    context.textContent = "Expires " + d.expires_at + " · " + JSON.stringify(d.sources || {});
    row.append(context);
    showTranslations(row, d.rendered_by_lang);
    if (["PENDING_APPROVAL", "APPROVED"].includes(d.status)) {
      const approved = d.status === "APPROVED";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn-gov-outline";
      button.textContent = approved ? "Simulate approved message" : "Approve after review";
      drillAction(button, async () => {
        const reason = window.prompt("Record the reason for your decision")?.trim();
        if (!reason) return;
        const language = document.getElementById("comp-lang-select").value;
        await drillRequest("drafts/" + d.draft_id + (approved ? "/dispatch" : "/approve"),
          approved ? {reason, language, recipient: "simulation", provider: "mock"} : {reason});
        await loadDrafts();
      });
      row.append(button);
    }
    target.append(row);
  }
  if (!drafts.length) target.textContent = "No drafts yet.";
}

drillAction(drill("refresh"), loadDrafts);
drillAction(drill("preview"), async () => {
  drill("save").hidden = true;
  drill("texts").replaceChildren();
  const value = id => document.getElementById("comp-" + id).value;
  const station_id = value("station-select");
  const fields = {village: value("village-select"), level: value("level-select"),
    river: stationsData.find(s => s.id === station_id).river, window: value("window-input") || "24-48 hrs"};
  const previews_viewed = ["en", "hi", "bn", "bho", "mai"];
  const preview_texts = {};
  for (const language of previews_viewed) {
    const item = await drillRequest("preview", {...fields, language});
    preview_texts[language] = item.rendered_text;
  }
  showTranslations(drill("texts"), preview_texts);
  drill("save").hidden = false;
  drillAction(drill("save"), async () => {
    const source = drill("source").value.trim();
    if (!source) throw new Error("Enter the source and its issue date.");
    await drillRequest("drafts", {...fields, station_id, preview_texts, previews_viewed, sources_snapshot: {source}});
    drill("save").hidden = true;
    drill("texts").replaceChildren();
    await loadDrafts();
    await loadOutboxSummary();
  });
});

function shiftIsoDate(isoDate, deltaDays) {
  const parts = String(isoDate || "2024-09-16").split("-").map(Number);
  const dt = new Date(Date.UTC(parts[0], (parts[1] || 1) - 1, (parts[2] || 1) + Number(deltaDays || 0)));
  return dt.toISOString().slice(0, 10);
}

function updateQuickReplayReadout(data) {
  const alertBox = document.getElementById("quick-replay-alert");
  const exitBtn = document.getElementById("btn-exit-quick-replay");
  const dateLabel = document.getElementById("quick-replay-date-label");
  if (!alertBox || !dateLabel) return;
  if (data.mode !== "replay") {
    alertBox.style.display = "none";
    if (exitBtn) exitBtn.hidden = true;
    return;
  }
  if (exitBtn) exitBtn.hidden = false;
  const lvl = data.alert?.level || "NORMAL";
  const peak = data.alert?.peak_forecast_m3s ?? "-";
  dateLabel.textContent = `${data.asof_date} · ${locRiverName(data.station?.river)} (${lvl}, ${peak} m³/s)`;
  const village = data.station?.villages?.[0] || "Village";
  const river = locRiverName(data.station?.river);
  const msg = lvl === "NORMAL"
    ? `Replay ${data.asof_date}: ${river} forecast peak ${peak} m³/s — below Watch threshold (no village alert sent).`
    : `Draft ${lvl} Alert (${village}): ${river} forecast reaches ${peak} m³/s in replay ${data.asof_date}. Dial 112 in emergency.`;
  alertBox.className = lvl === "DANGER" ? "gov-notice gov-notice-danger"
    : (lvl === "WARNING" || lvl === "WATCH" ? "gov-notice gov-notice-warning" : "gov-notice");
  alertBox.textContent = msg;
  alertBox.style.display = "block";
}

function setupQuickReplaySlider() {
  const slider = document.getElementById("quick-replay-slider");
  const exitBtn = document.getElementById("btn-exit-quick-replay");
  const presets = document.getElementById("quick-replay-presets");
  if (!slider) return;

  function triggerSliderReplay() {
    const asof = shiftIsoDate(quickReplayBaseDate, slider.value);
    const stId = currentStationId || stationsData[0]?.id;
    const picker = document.getElementById("replay-date-picker");
    if (picker) picker.value = asof;
    currentMode = "replay";
    const btnLive = document.getElementById("btn-mode-live");
    const btnReplay = document.getElementById("btn-mode-replay");
    const hindcastPanel = document.getElementById("hindcast-controls-panel");
    if (btnLive && btnReplay && hindcastPanel) {
      btnReplay.className = "btn-gov-primary btn-gov-sm";
      btnLive.className = "btn-gov-outline btn-gov-sm";
      hindcastPanel.style.display = "block";
    }
    clearTimeout(_quickReplayTimer);
    _quickReplayTimer = setTimeout(() => {
      if (stId) loadStationForecast(stId, "replay", asof);
    }, 120);
  }

  presets?.querySelectorAll("button[data-preset-station]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const stId = btn.getAttribute("data-preset-station");
      const dt = btn.getAttribute("data-preset-date");
      if (stId) currentStationId = stId;
      if (dt) quickReplayBaseDate = dt;
      slider.value = "-1";
      renderStationCardsList();
      triggerSliderReplay();
    });
  });

  slider.addEventListener("input", triggerSliderReplay);
  exitBtn?.addEventListener("click", () => {
    clearTimeout(_quickReplayTimer);
    switchMode("live");
  });
}

async function loadOutboxSummary() {
  const el = document.getElementById("drill-outbox-summary");
  if (!el || !currentAuth.authenticated) return;
  try {
    const res = await fetch("/api/outbox?limit=5");
    if (!res.ok) return;
    const data = await res.json();
    const c = data.counts || {};
    el.textContent = `Outbox queue: ${c.pending ?? 0} pending · ${c.leased ?? 0} leased · ${c.simulated ?? 0} simulated · ${c.failed ?? 0} failed`;
  } catch {
    el.textContent = "Outbox queue status unavailable.";
  }
}

function setupGovernanceCsvTools() {
  const statusEl = document.getElementById("gov-tools-status");
  document.getElementById("btn-import-lgd")?.addEventListener("click", async () => {
    const csv_text = document.getElementById("gov-lgd-csv")?.value.trim();
    if (!csv_text || !statusEl) return;
    try {
      const res = await apiFetch("/api/villages/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ csv_text, replace_placeholders: true })
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || "LGD import failed");
      statusEl.textContent = `LGD import: ${body.imported} villages imported (${body.skipped} skipped).`;
      await loadStations();
    } catch (e) {
      statusEl.textContent = e.message;
    }
  });
  document.getElementById("btn-import-obs")?.addEventListener("click", async () => {
    const csv_text = document.getElementById("gov-obs-csv")?.value.trim();
    if (!csv_text || !statusEl) return;
    try {
      const res = await apiFetch("/api/observed/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ csv_text })
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || "Observed CSV import failed");
      statusEl.textContent = `Observed gauges: ${body.inserted_or_updated} rows stored (${body.skipped} skipped).`;
      await loadTrackRecord();
    } catch (e) {
      statusEl.textContent = e.message;
    }
  });
}
