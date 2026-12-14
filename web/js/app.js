/**
 * JalSanket Frontend Application Logic
 * Plain-language 1-3 day flood outlook & village alert portal (EN / HI / BN)
 * plus Operator Command Strip, Advisories/Overrides, Directory Edit,
 * Multi-Station Dry-Run Broadcast, Audit Log Export/Purge, CWC Gauge
 * Verification, and System Telemetry Diagnostics.
 */

let stationsData = [];
let currentStationId = null;
let currentMode = "live"; // "live" or "replay"
let currentAuth = { authenticated: false, email: null, role: "public", expires_at: null };
let lastAlertLevelByStation = {};
let lastModelLevelByStation = {};
let lastOverrideByStation = {};
let lastLiveSummaryByStation = {};
let activeAdvisories = [];
let lastForecastData = null;
let lastProvidersData = null;
let currentUiLang = "en";
let hydrographChart = null;
let leafletMap = null;
let osmStandardLayer = null;
let esriDarkLayer = null;
let mapMarkers = {};
let speechSynth = window.speechSynthesis;
let currentUtterance = null;
let pendingConfirmAction = null;
let cachedSubscribersCount = 0;
let cachedSubscribersList = [];
let pendingDeleteSubId = null;
let dirFilterDebounceTimer = null;
let logFilterDebounceTimer = null;
const openModalStack = [];

const TOOLTIP_PLACEMENTS = {
  gandak_hajipur: { direction: "right", offset: [10, 0] },
  kosi_kursela: { direction: "left", offset: [-10, 0] },
  darakeswar_arambagh: { direction: "top", offset: [0, -12] },
  damodar_udaynarayanpur: { direction: "bottom", offset: [0, 12] }
};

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

function locStationName(stOrId) {
  if (!stOrId) return "";
  if (typeof stOrId === "string") {
    const found = stationsData.find(s => s.id === stOrId);
    return PLACE_I18N.stations[stOrId]?.[currentUiLang] || found?.name || stOrId;
  }
  return PLACE_I18N.stations[stOrId.id]?.[currentUiLang] || stOrId.name || stOrId.id || "";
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
    operatorSignin: "Operator sign in",
    signOut: "Sign out",
    emergencyHelpline: "Helpline: 112",
    brandTitle: "JalSanket (জলসংকেত / जलसंकेत)",
    brandSubtitle: "Simple 1–3 day flood outlook and village alert helper for West Bengal & Bihar",
    tabStatus: "Flood Status",
    tabAlerts: "Village Alerts (SMS)",
    tabLearn: "Learn",
    tabInfo: "Accuracy & Info",
    operatorModePill: "OPERATOR MODE",
    cmdForceRefresh: "Force Refresh Feeds",
    cmdRefreshing: "Refreshing feeds...",
    cmdAdvisoryOverride: "Issue Advisory / Override",
    cmdMultiBroadcast: "Multi-Station Broadcast",
    cmdManageMenu: "Manage ▾",
    cmdMenuDrafts: "Approvals & Drafts",
    cmdMenuPilot: "Pilot Feedback",
    cmdMenuGovernance: "CAP, Observed CSV, Policy & Consent",
    cmdMenuTrackRecord: "Prospective Track Record",
    cmdDiagnostics: "Diagnostics",
    sourcesSideHeading: "Sources side by side (1–3 day outlook vs Official portals)",
    reviewPanelSummary: "Approval drill & governed drafts (Operator — tap to open)",
    pilotPanelSummary: "Shadow exercise · staff feedback and results (Operator)",
    learnHeading: "Flood Knowledge & Official Sources",
    learnSubtitle: "Plain-language guides based on IMD, CWC, and NDMA public guidance. Every card lists its source and verification date.",
    btnPrintLearn: "Print Hub Guides",
    learnSearchLabel: "Search topics (e.g. DVC, Kosi, cumec, NDMA, 112, shelter)",
    phLearnSearch: "Type to filter guides...",
    trackRecordSummary: "Track record: prospective hit rate, misses & baselines (tap to view)",
    colTrSource: "Source",
    colTrScored: "Scored Forecasts",
    colTrHits: "Watch Hits",
    colTrMisses: "Misses",
    colTrFalseAlarms: "False Alarms",
    colTrHitRate: "Hit Rate",
    colTrLead: "Lead (days)",
    colTrMae: "MAE (m³/s)",
    govModalTitle: "Governance, CAP, Observed Data & Consent Hub",
    cmdSmsArmed: "Live SMS Armed",
    cmdSmsMockOnly: "SMS: Simulated Only",
    cmdOverridesCount: "Overrides:",
    cmdFeedsOk: "Feeds:",
    pickRiverHeading: "1. Choose your river / area",
    feedNoticeTitle: "Data notice:",
    risingFast: "Water rising fast",
    whatToDoTitle: "What to do right now:",
    btnOpenAlertComposer: "Open Village SMS / Voice Alert",
    btnManageAdvisory: "Manage Advisory / Override",
    btnForceRefreshStation: "Refresh Station Feed",
    outlook3DayHeading: "2. Next 3 days outlook",
    rainCaveatSummary: "Rain & sudden flood warning note (tap to read)",
    mapSummary: "River Map: locations & dot meanings (tap to open)",
    graphSummary: "River flow graph & test past floods (2021–2025 — tap to open)",
    mapBtnAll: "Show all 4 rivers",
    mapBtnSelected: "Zoom to selected river",
    legDotGreen: "Green: Safe (Normal)",
    legDotYellow: "Yellow: Watch (Be Careful)",
    legDotOrange: "Orange: Warning (Flood Risk)",
    legDotRed: "Red: Danger (High Risk)",
    legDotRing: "Highlight Ring: Selected river",
    mapWhatDotMeans: "What each dot shows: A ~5 km computer river checkpoint (GloFAS), NOT a physical CWC gauge or flooded village boundary. Phase 2 plans Sentinel-1 satellite flood-area mapping.",
    mapPopupVillages: "Example areas",
    mapPopupStatus: "Status",
    mapPopupSelected: "Currently selected",
    mapPopupOverrideTag: "Override active",
    btnLiveMode: "Current Forecast",
    btnReplayMode: "Test Past Floods (2021–2025)",
    hindcastModeTitle: "Past Flood Replay:",
    hindcastModeDesc: "See what the model predicted before a real past flood:",
    btnRunReplay: "Show Past Flood",
    quickPeaksLabel: "Major past floods:",
    mapCardTitle: "River Map (West Bengal & Bihar)",
    consensusSummary: "Technical details: thresholds & model agreement (tap to open)",
    projectedPeakLabel: "Projected peak:",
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
    btnOperatorSignin: "Operator sign in",
    liveChannelWarning: "Live SMS channel selected: Sending will transmit a real SMS and ask for confirmation.",
    compRecipientLabel: "Test phone number",
    compProviderLabel: "SMS Channel",
    optProvMock: "Simulated SMS (Mock log only)",
    optProvTwilio: "Twilio (Live SMS via .env)",
    optProvMsg91: "MSG91 (India DLT via .env)",
    provDisabledTag: "(Disabled in .env)",
    providerDisabledHint: "Live gateways disabled by server .env are locked; simulated SMS logging remains available.",
    colChannel: "Channel",
    colStatus: "Status",
    btnSendSim: "Send simulated alert (log only)",
    btnSendLive: "Send live SMS (confirmation required)",
    multiBroadcastSummary: "Multi-station threshold broadcast & dry-run preflight (Operator)",
    multiBroadcastHelp: "Target active contacts across qualifying rivers meeting a minimum flood level, in each subscriber's preferred language. Run a Dry-Run preview first to verify exact recipient counts.",
    multiStationsLabel: "Target stations (checked stations evaluated)",
    multiMinLevelLabel: "Minimum effective station level",
    multiLvlWatch: "WATCH or higher",
    multiLvlWarning: "WARNING or higher",
    multiLvlDanger: "DANGER only",
    multiOverrideLevelLabel: "Template severity override (optional)",
    multiAutoLevel: "Use each station's effective level",
    btnMultiDryRun: "Preview Affected Contacts (Dry-Run)",
    btnMultiDispatch: "Dispatch Multi-Station Broadcast",
    dryRunHeading: "Dry-Run Pre-Flight Breakdown",
    dryRunQualifying: "Qualifying stations:",
    dryRunSkipped: "Below threshold / skipped:",
    dryRunTotalTargeted: "Total active recipients targeted:",
    dryRunNoneMatched: "No stations meet the selected flood threshold or no active contacts match.",
    directorySummary: "Registered recipient phone directory (Operator — tap to open)",
    directoryHelp: "Add verified field test numbers, edit status, or broadcast to registered station officers.",
    btnBroadcastStation: "Broadcast to registered numbers",
    subNameLabel: "Contact name",
    subPhoneLabel: "Phone number",
    subStationLabel: "River / Station",
    subVillageLabel: "Village",
    subLangLabel: "Preferred language",
    subRoleLabel: "Role / note",
    subActiveLabel: "Active for station broadcasts",
    btnAddContact: "Add contact",
    phSubName: "Field Officer",
    phSubPhone: "+9198XXXXXXXX",
    phDirSearch: "Search name, phone, village...",
    phLogSearch: "Search village, message, ID...",
    filterAllStations: "All stations",
    filterAllLangs: "All languages",
    filterAllStatus: "All statuses",
    filterActiveOnly: "Active only",
    filterInactiveOnly: "Paused only",
    filterAllLevels: "All levels",
    filterAllProviders: "All channels",
    levelWatchShort: "WATCH",
    levelWarningShort: "WARNING",
    levelDangerShort: "DANGER",
    statusSimOpt: "Simulated",
    statusSentOpt: "Sent (Live)",
    statusFailedOpt: "Failed",
    colSubName: "Name",
    colSubPhone: "Phone",
    colSubStation: "Station",
    colSubVillage: "Village",
    colSubLang: "Language",
    colSubStatus: "Status",
    colSubAction: "Action",
    statusActive: "Active",
    statusPaused: "Paused",
    btnEditContact: "Edit",
    btnDeleteContact: "Delete",
    btnConfirmDelete: "Confirm",
    btnSaveChanges: "Save Changes",
    editSubModalTitle: "Edit Contact",
    subAddedMsg: "Contact added to directory.",
    subUpdatedMsg: "Contact updated.",
    subDeletedMsg: "Contact removed.",
    subValidationMsg: "Please enter a contact name and valid phone number.",
    auditLogSummary: "Sent test message history (tap to view)",
    btnRefreshLog: "Refresh",
    btnExportCsv: "Export CSV",
    btnExportJson: "Export JSON",
    btnClearSimLogs: "Clear Simulated Logs",
    btnConfirmClear: "Confirm Clear",
    logsClearedMsg: "Cleared simulated log entries.",
    logCountSummary: "Showing {shown} of {total} matching logs",
    colLogId: "ID",
    colLogTimeUtc: "Time (UTC)",
    colLogStation: "Station",
    colLogVillage: "Village",
    colLogLevel: "Level",
    colLogLang: "Lang",
    colLogLength: "Length",
    colLogMessage: "Message",
    colLogStatus: "Status",
    pilotSheetSummary: "2027 Pilot Field Sheet: Shelters & safe roads worksheet (tap to open)",
    pilotSheetHelp: "Blank worksheet for Panchayat/Block consultations. Fill only with verified local information.",
    pilotShelterLabel: "Verified elevated shelter / high ground",
    pilotRouteLabel: "Safe road & first road cut off",
    pilotPartnerLabel: "Local contact role (Panchayat / Teacher / NGO)",
    pilotFallbackLabel: "Non-SMS backup channels",
    phPilotShelter: "e.g. Panchayat Bhawan / Elevated School",
    phPilotRoute: "e.g. Main embankment road",
    phPilotPartner: "Role & local verification note",
    valPilotFallback: "Panchayat loudspeaker / volunteer / 112",
    btnCopySheet: "Copy worksheet",
    btnPrintSheet: "Print",
    aboutHeading: "About JalSanket",
    aboutSummary: "JalSanket turns public river and rain data into simple 1–3 day flood outlooks and local-language village alerts for Bihar and West Bengal. It is a community communication helper — it does NOT replace CWC, IMD, NDMA, or District Administration warnings.",
    helplinePrefix: "Emergency Helpline:",
    aboutSourcesSummary: "Where the data comes from & honest limitations (tap to read)",
    aboutSourcesBody: "Data comes from Copernicus GloFAS v4 and Open-Meteo Weather feeds (not physical CWC river gauges). SMS is currently simulated. ~5 km global grids cannot predict sudden embankment breaches, localized flash floods, or unannounced dam gate openings.",
    metricsMatrixSummary: "Technical accuracy report: 2021–2025 backtest scores (tap to view)",
    modelTruthSummary: "Backtests compare against GloFAS reanalysis (2021-2025) using pre-test thresholds (1984-2020) and non-crossing [p10, p90] bounds.",
    colMetStation: "Station",
    colMetHorizon: "Horizon",
    colMetNse: "NSE (ML / Persist)",
    colMetMonsoonNse: "Jun–Oct NSE",
    colMetRmseMae: "RMSE / MAE",
    colMetCov: "p10-p90 Cov.",
    colMetWidth: "Mean Width",
    colMetWatchCsi: "Watch CSI",
    colMetWarnCsi: "Warn CSI",
    snapshotsSummary: "Daily live forecast comparison log (tap to view)",
    snapshotsHelp: "Logs daily live predictions vs. GloFAS forecasts so accuracy can be verified fairly during future floods.",
    btnRefreshSnapshots: "Refresh",
    colSnapDate: "Date",
    colSnapStation: "Station",
    colSnapLevel: "Level",
    colSnapJs3d: "JalSanket 3d",
    colSnapGlofas3d: "GloFAS 3d",
    colSnapFeed: "Feed",
    colSnapGauge: "Observed CWC Gauge",
    btnSaveGauge: "Save",
    phGaugeM3s: "m³/s",
    phGaugeNote: "Gauge note (opt.)",
    gaugeSavedMsg: "Observed CWC gauge reading recorded.",
    gaugeInvalidMsg: "Enter a non-negative CWC gauge discharge reading (m³/s).",
    gaugeVerifiedTag: "Verified",
    aboutRoadmapSummary: "2027 Village Pilot & future plans (tap to read)",
    roadmapDisclosure: "Honest Disclosure: No field deployment, physical CWC gauge calibration, or commercial SMS delivery is active today.",
    roadmapItem1: "2027 Monsoon Pilot in 3–4 flood-prone villages: verify shelters, safe roads, local-language phrasing, and SMS comprehension.",
    roadmapItem2: "Independent comparison against physical CWC gauges and live snapshot logs.",
    roadmapItem3: "TRAI DLT registration for real Indian SMS and Sentinel-1 flood mapping.",
    authModalTitle: "Operator sign in",
    authModalHelp: "Sign in with a whitelisted email (ADMIN_WHITELIST_EMAILS) to test SMS logs and manage contacts.",
    authEmailLabel: "Operator email",
    btnRequestOtp: "Send 6-digit code",
    authOtpLabel: "6-digit code",
    btnVerifyOtp: "Verify & sign in",
    btnChangeEmail: "Change email",
    authSessionExpired: "Operator session expired. Please sign in again.",
    otpSentPrefix: "Verification code ready.",
    confirmModalTitle: "Confirm alert dispatch",
    confirmModalHelp: "Review severity, channel, recipients, and full message before sending.",
    confirmLblSeverity: "Severity",
    confirmLblChannel: "Channel",
    confirmLblRecipients: "Recipients",
    confirmLblMessage: "Message",
    btnConfirmSend: "Confirm & send",
    btnCancel: "Cancel",
    btnClose: "Close",
    a11yModalTitle: "Accessibility",
    a11yModalBody: "Follows GIGW & WCAG 2.1 AA principles: keyboard access, A-/A/A+ text size, clear labels alongside colours, and Bengali/Devanagari Unicode support.",
    advisoryBannerKicker: "OFFICIAL OPERATOR ADVISORY",
    advisoryModalTitle: "Official Operator Advisory & Level Override",
    advisoryModalHelp: "Publish a verified ground advisory or flood-level override (e.g., CWC gauge or DVC dam gate release). Raw GloFAS/ML model output stays visible separately for transparency.",
    advStationLabel: "Station scope",
    advStationAll: "All 4 stations",
    advLevelLabel: "Override flood level (optional)",
    advNoLevelOverride: "Advisory banner only (keep model level)",
    advHeadlineLabel: "Advisory headline",
    advSourceLabel: "Official source reference",
    advMessageLabel: "Advisory message",
    advExpiryLabel: "Expires in (hours, 1–168)",
    phAdvHeadline: "e.g. DVC Panchet Dam Gate Release Notice",
    phAdvSource: "e.g. CWC Gauge / District Control Room",
    phAdvMessage: "Clear instructions for citizens and field officers...",
    btnPublishAdvisory: "Publish Advisory / Override",
    advActiveHeading: "Active Advisories",
    advHistoryHeading: "Advisory Audit History",
    colAdvStation: "Station",
    colAdvLevel: "Override",
    colAdvHeadline: "Headline",
    colAdvStatus: "State",
    colAdvIssuer: "Issuer / Time",
    btnClearAdvisory: "Clear Override",
    advEmptyActive: "No active operator advisories or manual overrides.",
    advEmptyHistory: "No advisory history entries recorded yet.",
    advIssuedSuccess: "Operator advisory published.",
    advClearedSuccess: "Active advisory cleared.",
    advValidationError: "Headline and message are required.",
    advModelOutputTruth: "GloFAS / JalSanket Model Output:",
    telemetryModalTitle: "Operator Telemetry & System Diagnostics",
    telemetryModalHelp: "Live cache TTLs, SMS gateway readiness, operational counts, and auth posture (non-secret).",
    teleStationCache: "Station Feed Cache & Latency",
    teleProviders: "SMS Gateway Readiness",
    teleCounts: "Operational Counts",
    teleAuthPosture: "Auth & Security Posture",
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
    replayDay1: "Replay +1 Day",
    replayDay2: "+2 Days",
    replayDay3: "+3 Days",
    rainLabel: "Rain",
    flowLabel: "River flow",
    mmUnit: "mm",
    modelNodeNote: "Modelled river estimate (not a physical gauge)",
    viewGraphLink: "View River Graph →",
    chartTitleLive: "River Flow Graph (Last 30 days & Next 3–7 days)",
    chartTitleArchive: "Offline Historical Data Graph (Not Live)",
    chartTitleReplay: "Past Flood Replay Graph",
    chartAxisFlow: "River Flow (m³/s)",
    chartAxisRain: "Rainfall (mm)",
    chartLegObs: "Modelled River Flow (GloFAS)",
    chartLegReanalysis: "Past River Flow (GloFAS)",
    chartLegMl: "JalSanket Forecast",
    chartLegMlBand: "JalSanket [p10–p90]",
    chartLegGlofas: "GloFAS 7-Day Forecast",
    chartLegGlofasBand: "GloFAS [p25–p75]",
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
    copiedSheet: "Pilot worksheet copied.",
    voiceUnsupported: "Speech synthesis is not supported on this browser.",
    voiceNoNative: "No native {lang} voice installed on this device; browser default speech voice will be used.",
    feedLiveApi: "Live API",
    feedCache: "Cache",
    feedStaleCache: "Stale Cache",
    feedSeededArchive: "Archive Seed",
    statusSimDelivered: "DELIVERED (SIMULATED)",
    statusSentLive: "SENT (LIVE)",
    statusFailed: "FAILED",
    sheetHeader: "=== JalSanket 2027 Pilot Field Sheet ===",
    sheetStation: "Station",
    sheetVillage: "Example Village",
    sheetShelter: "Elevated Shelter / High Ground",
    sheetRoute: "Safe Route & First Road Cut Off",
    sheetPartner: "Local Partner Role",
    sheetFallback: "Backup Channels",
    sheetDraftAlert: "Draft Alert (NEEDS NATIVE REVIEW)",
    sheetHelpline: "Helpline: 112",
    sheetVerifyFallback: "[Verify locally]"
  },
  hi: {
    skipToMain: "मुख्य जानकारी पर जाएं",
    uiLangLabel: "भाषा चुनें:",
    themeLabel: "रंग:",
    themeLight: "साफ़ (हल्का)",
    themeDark: "गहरा",
    textSizeLabel: "अक्षर:",
    publicViewer: "सार्वजनिक दृश्य",
    signedInPrefix: "ऑपरेटर:",
    operatorSignin: "ऑपरेटर साइन इन",
    signOut: "लॉगआउट",
    emergencyHelpline: "मदद नंबर: 112",
    brandTitle: "जलसंकेत (JalSanket)",
    brandSubtitle: "बिहार और पश्चिम बंगाल के लिए अगले 3 दिनों की बाढ़ जानकारी और सरल गाँव संदेश",
    tabStatus: "बाढ़ की स्थिति",
    tabAlerts: "गाँव संदेश (SMS)",
    tabLearn: "सीखें (गाइड)",
    tabInfo: "भरोसा और जानकारी",
    operatorModePill: "ऑपरेटर मोड",
    cmdManageMenu: "प्रबंधन ▾",
    cmdMenuDrafts: "मंजूरी और ड्राफ्ट",
    cmdMenuPilot: "पायलट फ़ीडबैक",
    cmdMenuGovernance: "CAP, गेज CSV, नीति व सहमति",
    cmdMenuTrackRecord: "प्रॉस्पेक्टिव ट्रैक रिकॉर्ड",
    sourcesSideHeading: "स्रोत साथ-साथ (1–3 दिन का अनुमान बनाम सरकारी पोर्टल)",
    reviewPanelSummary: "मंजूरी अभ्यास और ड्राफ्ट (ऑपरेटर — खोलने के लिए दबाएं)",
    pilotPanelSummary: "शैडो अभ्यास · स्टाफ प्रतिक्रिया व परिणाम (ऑपरेटर)",
    learnHeading: "बाढ़ की जानकारी और आधिकारिक स्रोत",
    learnSubtitle: "IMD, CWC और NDMA के सार्वजनिक दिशानिर्देशों पर आधारित सरल गाइड।",
    btnPrintLearn: "गाइड प्रिंट करें",
    learnSearchLabel: "विषय खोजें (जैसे DVC, कोसी, क्यूमेक, NDMA, 112, आश्रय)",
    phLearnSearch: "गाइड फ़िल्टर करने के लिए लिखें...",
    trackRecordSummary: "ट्रैक रिकॉर्ड: पूर्वानुमान सटीकता और तुलना (देखने के लिए दबाएं)",
    colTrSource: "स्रोत",
    colTrScored: "जाँचे गए अनुमान",
    colTrHits: "सही निगरानी",
    colTrMisses: "चूक",
    colTrFalseAlarms: "झूठे अलर्ट",
    colTrHitRate: "सफलता दर",
    colTrLead: "लीड (दिन)",
    colTrMae: "त्रुटि MAE",
    govModalTitle: "गवर्नेंस, CAP, वास्तविक गेज डेटा व सहमति केंद्र",
    cmdForceRefresh: "लाइव डेटा रीफ्रेश करें",
    cmdRefreshing: "डेटा रीफ्रेश हो रहा है...",
    cmdAdvisoryOverride: "सलाह / स्तर बदलें",
    cmdMultiBroadcast: "बहु-नदी प्रसारण",
    cmdDiagnostics: "सिस्टम जांच",
    cmdSmsArmed: "लाइव SMS सक्रिय",
    cmdSmsMockOnly: "SMS: केवल सिमुलेशन",
    cmdOverridesCount: "सक्रिय बदलाव:",
    cmdFeedsOk: "फ़ीड:",
    pickRiverHeading: "1. अपनी नदी / इलाका चुनें",
    feedNoticeTitle: "डेटा सूचना:",
    risingFast: "पानी तेज़ी से बढ़ रहा है",
    whatToDoTitle: "अभी क्या करें:",
    btnOpenAlertComposer: "गाँव संदेश (SMS / आवाज़) देखें",
    btnManageAdvisory: "आधिकारिक सलाह / स्तर बदलें",
    btnForceRefreshStation: "नदी डेटा ताज़ा करें",
    outlook3DayHeading: "2. अगले 3 दिनों का हाल",
    rainCaveatSummary: "तेज़ बारिश व अचानक पानी बढ़ने की चेतावनी (पढ़ने के लिए दबाएं)",
    mapSummary: "नदी नक्शा: स्थान व हरे/लाल बिंदु का मतलब (खोलने के लिए दबाएं)",
    graphSummary: "नदी बहाव ग्राफ़ और पुरानी बाढ़ जाँच (2021–2025 — खोलने के लिए दबाएं)",
    mapBtnAll: "सभी 4 नदियाँ दिखाएं",
    mapBtnSelected: "चुनी हुई नदी ज़ूम करें",
    legDotGreen: "हरा: सुरक्षित (सामान्य)",
    legDotYellow: "पीला: सावधान (नज़र रखें)",
    legDotOrange: "नारंगी: चेतावनी (बाढ़ का डर)",
    legDotRed: "लाल: खतरा (ऊंचे स्थान जाएं)",
    legDotRing: "हाइलाइट घेरा: चुनी गई नदी",
    mapWhatDotMeans: "नक्शे का बिंदु क्या दिखाता है: हर बिंदु ~5 किमी का कंप्यूटर नदी जांच केंद्र (GloFAS) है — यह असली सरकारी गेज या डूबे गाँव की सीमा नहीं है। डूब क्षेत्र का सैटेलाइट नक्शा अगले चरण (Phase 2) में है।",
    mapPopupVillages: "उदाहरण इलाके",
    mapPopupStatus: "स्थिति",
    mapPopupSelected: "अभी चुनी हुई नदी",
    mapPopupOverrideTag: "ऑपरेटर बदलाव सक्रिय",
    btnLiveMode: "अभी का अनुमान",
    btnReplayMode: "पुरानी बाढ़ देखें (2021–2025)",
    hindcastModeTitle: "पुरानी बाढ़ का उदाहरण:",
    hindcastModeDesc: "देखें कि पुरानी बाढ़ से पहले मॉडल ने क्या चेतावनी दी थी:",
    btnRunReplay: "परिणाम देखें",
    quickPeaksLabel: "पुरानी बड़ी बाढ़:",
    mapCardTitle: "नदी का नक्शा (बिहार व पश्चिम बंगाल)",
    consensusSummary: "तकनीकी जानकारी: बाढ़ स्तर व मॉडल मिलान (खोलने के लिए दबाएं)",
    projectedPeakLabel: "संभावित अधिकतम बहाव:",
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
    authLockText: "नकली या टेस्ट SMS भेजने के लिए ऑपरेटर साइन इन ज़रूरी है।",
    btnOperatorSignin: "ऑपरेटर साइन इन",
    liveChannelWarning: "लाइव SMS चुना गया है: भेजने से पहले पुष्टि करनी होगी।",
    compRecipientLabel: "टेस्ट मोबाइल नंबर",
    compProviderLabel: "संदेश माध्यम",
    optProvMock: "नकली SMS (केवल लॉग)",
    optProvTwilio: "Twilio (लाइव SMS - .env द्वारा)",
    optProvMsg91: "MSG91 (भारत DLT - .env द्वारा)",
    provDisabledTag: "(.env में बंद)",
    providerDisabledHint: "जो माध्यम सर्वर .env में बंद हैं वे चुने नहीं जा सकते; नकली SMS लॉगिंग उपलब्ध है।",
    colChannel: "माध्यम",
    colStatus: "स्थिति",
    btnSendSim: "नकली टेस्ट संदेश भेजें (केवल लॉग)",
    btnSendLive: "असली SMS भेजें (पुष्टि ज़रूरी)",
    multiBroadcastSummary: "कई नदियों पर स्तर-आधारित प्रसारण और ड्राई-रन जांच (ऑपरेटर)",
    multiBroadcastHelp: "चुने गए न्यूनतम बाढ़ स्तर को पार करने वाली नदियों के सक्रिय संपर्कों को उनकी पसंदीदा भाषा में संदेश भेजें। पहले ड्राई-रन प्रीव्यू देखें।",
    multiStationsLabel: "नदियाँ चुनें (जिनकी स्थिति जांची जाएगी)",
    multiMinLevelLabel: "न्यूनतम प्रभावी बाढ़ स्तर",
    multiLvlWatch: "WATCH या अधिक",
    multiLvlWarning: "WARNING या अधिक",
    multiLvlDanger: "केवल DANGER",
    multiOverrideLevelLabel: "संदेश स्तर बदलाव (वैकल्पिक)",
    multiAutoLevel: "प्रत्येक नदी का प्रभावी स्तर रखें",
    btnMultiDryRun: "प्रभावित संपर्क देखें (ड्राई-रन)",
    btnMultiDispatch: "बहु-नदी प्रसारण भेजें",
    dryRunHeading: "ड्राई-रन पूर्व-जांच विवरण",
    dryRunQualifying: "पात्र नदियाँ:",
    dryRunSkipped: "स्तर से कम / छोड़ी गईं:",
    dryRunTotalTargeted: "कुल लक्षित सक्रिय संपर्क:",
    dryRunNoneMatched: "चुने गए स्तर पर कोई नदी या सक्रिय संपर्क नहीं मिला।",
    directorySummary: "दर्ज फ़ोन नंबर सूची (ऑपरेटर — खोलने के लिए दबाएं)",
    directoryHelp: "टेस्ट मोबाइल नंबर जोड़ें, संपादित करें या दर्ज नंबरों पर संदेश भेजें।",
    btnBroadcastStation: "सभी दर्ज नंबरों पर भेजें",
    subNameLabel: "नाम",
    subPhoneLabel: "मोबाइल नंबर",
    subStationLabel: "नदी / केंद्र",
    subVillageLabel: "गाँव",
    subLangLabel: "पसंदीदा भाषा",
    subRoleLabel: "पद / नोट",
    subActiveLabel: "प्रसारण के लिए सक्रिय",
    btnAddContact: "जोड़ें",
    phSubName: "फील्ड अधिकारी",
    phSubPhone: "+9198XXXXXXXX",
    phDirSearch: "नाम, नंबर या गाँव खोजें...",
    phLogSearch: "गाँव, संदेश या ID खोजें...",
    filterAllStations: "सभी नदियाँ",
    filterAllLangs: "सभी भाषाएँ",
    filterAllStatus: "सभी स्थितियाँ",
    filterActiveOnly: "केवल सक्रिय",
    filterInactiveOnly: "केवल रुके हुए",
    filterAllLevels: "सभी स्तर",
    filterAllProviders: "सभी माध्यम",
    levelWatchShort: "WATCH",
    levelWarningShort: "WARNING",
    levelDangerShort: "DANGER",
    statusSimOpt: "नकली (Simulated)",
    statusSentOpt: "भेजा गया (लाइव)",
    statusFailedOpt: "विफल",
    colSubName: "नाम",
    colSubPhone: "मोबाइल नंबर",
    colSubStation: "नदी केंद्र",
    colSubVillage: "गाँव",
    colSubLang: "भाषा",
    colSubStatus: "स्थिति",
    colSubAction: "कार्य",
    statusActive: "सक्रिय",
    statusPaused: "रुका हुआ",
    btnEditContact: "संपादित करें",
    btnDeleteContact: "हटाएं",
    btnConfirmDelete: "पुष्टि करें",
    btnSaveChanges: "बदलाव सहेजें",
    editSubModalTitle: "संपर्क संपादित करें",
    subAddedMsg: "संपर्क सूची में जोड़ा गया।",
    subUpdatedMsg: "संपर्क विवरण अपडेट किया गया।",
    subDeletedMsg: "संपर्क हटाया गया।",
    subValidationMsg: "कृपया नाम और मान्य मोबाइल नंबर दर्ज करें।",
    auditLogSummary: "भेजे गए टेस्ट संदेशों की सूची (देखने के लिए दबाएं)",
    btnRefreshLog: "ताज़ा करें",
    btnExportCsv: "CSV डाउनलोड",
    btnExportJson: "JSON डाउनलोड",
    btnClearSimLogs: "नकली लॉग साफ़ करें",
    btnConfirmClear: "साफ़ करने की पुष्टि करें",
    logsClearedMsg: "नकली संदेश लॉग हटा दिए गए।",
    logCountSummary: "कुल {total} में से {shown} लॉग दिखाए जा रहे हैं",
    colLogId: "आईडी",
    colLogTimeUtc: "समय (UTC)",
    colLogStation: "नदी केंद्र",
    colLogVillage: "गाँव / नंबर",
    colLogLevel: "स्तर",
    colLogLang: "भाषा",
    colLogLength: "लंबाई",
    colLogMessage: "संदेश",
    colLogStatus: "स्थिति",
    pilotSheetSummary: "2027 गाँव पायलट पर्चा: आश्रय व सुरक्षित रास्ते लिखने के लिए (खोलें)",
    pilotSheetHelp: "पंचायत, ब्लॉक या स्थानीय लोगों के साथ गाँव के ऊंचे आश्रय और सुरक्षित रास्ते लिखने का खाली पर्चा।",
    pilotShelterLabel: "गाँव का पक्का ऊँचा आश्रय स्थल",
    pilotRouteLabel: "सुरक्षित रास्ता और सबसे पहले डूबने वाली सड़क",
    pilotPartnerLabel: "स्थानीय मददगार (पंचायत / शिक्षक / संस्था)",
    pilotFallbackLabel: "SMS के बिना सूचना देने का तरीका",
    phPilotShelter: "उदा. पंचायत भवन / ऊँचा स्कूल",
    phPilotRoute: "उदा. मुख्य तटबंध सड़क",
    phPilotPartner: "पद व स्थानीय सत्यापन नोट",
    valPilotFallback: "पंचायत लाउडस्पीकर / स्वयंसेवक / 112",
    btnCopySheet: "पर्चा कॉपी करें",
    btnPrintSheet: "प्रिंट करें",
    aboutHeading: "जलसंकेत क्या है?",
    aboutSummary: "जलसंकेत इंटरनेट पर उपलब्ध नदी और बारिश के सरकारी/वैज्ञानिक डेटा से बिहार और पश्चिम बंगाल के लिए अगले 1–3 दिनों की सरल बाढ़ जानकारी और स्थानीय भाषा में संदेश तैयार करता है। यह CWC, IMD, NDMA या जिला प्रशासन की जगह नहीं लेता — केवल मददगार है।",
    helplinePrefix: "आपातकालीन मदद नंबर:",
    aboutSourcesSummary: "डेटा कहाँ से आता है और इसकी सीमाएँ क्या हैं (पढ़ने के लिए दबाएं)",
    aboutSourcesBody: "यह डेटा Copernicus GloFAS और Open-Meteo से आता है (असली नदी गेज से नहीं)। अभी SMS सेवा नकली (Simulated) है। यह मॉडल अचानक बांध टूटने, डैम के अचानक गेट खुलने या स्थानीय तेज़ बारिश की पूरी गारंटी नहीं दे सकता।",
    metricsMatrixSummary: "तकनीकी जाँच रिपोर्ट: 2021–2025 के मॉडल आँकड़े (देखने के लिए दबाएं)",
    modelTruthSummary: "यह जाँच 2021–2025 के पुराने GloFAS डेटा पर की गई है (1984–2020 के आधार पर सीमा तय की गई है)।",
    colMetStation: "नदी केंद्र",
    colMetHorizon: "अवधि",
    colMetNse: "NSE (ML / बेसलाइन)",
    colMetMonsoonNse: "जून–अक्टू. NSE",
    colMetRmseMae: "RMSE / MAE",
    colMetCov: "p10-p90 कवरेज",
    colMetWidth: "औसत चौड़ाई",
    colMetWatchCsi: "Watch CSI",
    colMetWarnCsi: "Warn CSI",
    snapshotsSummary: "रोज़ाना के लाइव अनुमान तुलना लॉग (देखने के लिए दबाएं)",
    snapshotsHelp: "भविष्य में असली नदी गेज और GloFAS से मिलान करने के लिए रोज़ का अनुमान यहाँ दर्ज होता है।",
    btnRefreshSnapshots: "ताज़ा करें",
    colSnapDate: "तारीख",
    colSnapStation: "नदी केंद्र",
    colSnapLevel: "स्तर",
    colSnapJs3d: "जलसंकेत 3-दिन",
    colSnapGlofas3d: "GloFAS 3-दिन",
    colSnapFeed: "डेटा स्रोत",
    colSnapGauge: "असली CWC गेज (m³/s)",
    btnSaveGauge: "सहेजें",
    phGaugeM3s: "m³/s",
    phGaugeNote: "टिप्पणी (वैकल्पिक)",
    gaugeSavedMsg: "CWC गेज रीडिंग दर्ज की गई।",
    gaugeInvalidMsg: "कृपया 0 या उससे अधिक मान्य CWC गेज मान दर्ज करें।",
    gaugeVerifiedTag: "सत्यापित",
    aboutRoadmapSummary: "2027 का गाँव पायलट और आगे की योजना (पढ़ने के लिए दबाएं)",
    roadmapDisclosure: "साफ़ जानकारी: अभी किसी गाँव में असली तैनाती या व्यावसायिक SMS सेवा शुरू नहीं हुई है।",
    roadmapItem1: "2027 के मानसून में 3–4 गाँवों में पायलट: सुरक्षित रास्ते, आश्रय और स्थानीय भाषा की समझ की जाँच।",
    roadmapItem2: "असली नदी गेज (CWC) और लाइव लॉग के साथ सटीकता की जाँच।",
    roadmapItem3: "भारत में असली SMS के लिए TRAI DLT पंजीकरण और उपग्रह बाढ़ नक्शा।",
    authModalTitle: "ऑपरेटर साइन इन",
    authModalHelp: "टेस्ट संदेश भेजने के लिए अधिकृत ईमेल (ADMIN_WHITELIST_EMAILS) से साइन इन करें।",
    authEmailLabel: "ऑपरेटर ईमेल",
    btnRequestOtp: "6-अंकों का कोड भेजें",
    authOtpLabel: "6-अंकों का कोड",
    btnVerifyOtp: "जांचें और साइन इन करें",
    btnChangeEmail: "ईमेल बदलें",
    authSessionExpired: "ऑपरेटर सत्र समाप्त हो गया। कृपया फिर से साइन इन करें।",
    otpSentPrefix: "सत्यापन कोड तैयार है।",
    confirmModalTitle: "संदेश भेजने की पुष्टि करें",
    confirmModalHelp: "भेजने से पहले स्तर, माध्यम और पूरा संदेश पढ़ लें।",
    confirmLblSeverity: "खतरे का स्तर",
    confirmLblChannel: "माध्यम",
    confirmLblRecipients: "प्राप्तकर्ता",
    confirmLblMessage: "संदेश",
    btnConfirmSend: "पुष्टि करें और भेजें",
    btnCancel: "रद्द करें",
    btnClose: "बंद करें",
    a11yModalTitle: "सुगम्यता जानकारी",
    a11yModalBody: "यह पोर्टल बड़े अक्षर (A+/A-), साफ़ रंग, कीबोर्ड और हिंदी/बंगाली भाषा का पूरा समर्थन करता है।",
    advisoryBannerKicker: "आधिकारिक ऑपरेटर सलाह",
    advisoryModalTitle: "ऑपरेटर सलाह और स्तर परिवर्तन",
    advisoryModalHelp: "असली CWC गेज या DVC डैम गेट सूचना के आधार पर सलाह जारी करें। पारदर्शिता के लिए GloFAS/ML मॉडल मान अलग दिखाई देते रहेंगे।",
    advStationLabel: "नदी क्षेत्र",
    advStationAll: "सभी 4 नदियाँ",
    advLevelLabel: "बाढ़ स्तर बदलें (वैकल्पिक)",
    advNoLevelOverride: "केवल सलाह बैनर (मॉडल स्तर रखें)",
    advHeadlineLabel: "शीर्षक",
    advSourceLabel: "आधिकारिक स्रोत संदर्भ",
    advMessageLabel: "सलाह संदेश",
    advExpiryLabel: "समाप्ति समय (घंटे, 1–168)",
    phAdvHeadline: "उदा. DVC पंचेत डैम गेट निकासी सूचना",
    phAdvSource: "उदा. CWC गेज / जिला नियंत्रण कक्ष",
    phAdvMessage: "नागरिकों व फील्ड कर्मियों के लिए स्पष्ट निर्देश...",
    btnPublishAdvisory: "सलाह जारी करें",
    advActiveHeading: "सक्रिय सलाह",
    advHistoryHeading: "सलाह इतिहास",
    colAdvStation: "नदी",
    colAdvLevel: "बदला स्तर",
    colAdvHeadline: "शीर्षक",
    colAdvStatus: "स्थिति",
    colAdvIssuer: "जारीकर्ता / समय",
    btnClearAdvisory: "हटाएं",
    advEmptyActive: "अभी कोई सक्रिय ऑपरेटर सलाह नहीं है।",
    advEmptyHistory: "अभी कोई सलाह इतिहास दर्ज नहीं है।",
    advIssuedSuccess: "ऑपरेटर सलाह जारी हो गई।",
    advClearedSuccess: "सक्रिय सलाह हटा दी गई।",
    advValidationError: "शीर्षक और संदेश दोनों भरना आवश्यक है।",
    advModelOutputTruth: "GloFAS / जलसंकेत मॉडल अनुमान:",
    telemetryModalTitle: "ऑपरेटर टेलीमेट्री और सिस्टम जांच",
    telemetryModalHelp: "लाइव कैश समय, SMS माध्यम तैयारी, गणना और सुरक्षा स्थिति।",
    teleStationCache: "नदी फ़ीड कैश और विलंब",
    teleProviders: "SMS गेटवे तैयारी",
    teleCounts: "सिस्टम गणना",
    teleAuthPosture: "लॉगिन और सुरक्षा स्थिति",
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
    replayDay1: "रीप्ले +1 दिन",
    replayDay2: "+2 दिन",
    replayDay3: "+3 दिन",
    rainLabel: "बारिश",
    flowLabel: "बहाव",
    mmUnit: "मिमी",
    modelNodeNote: "कंप्यूटर मॉडल अनुमान (असली गेज नहीं)",
    viewGraphLink: "नदी ग्राफ़ देखें →",
    chartTitleLive: "नदी के पानी का ग्राफ़ (पिछले 30 दिन और अगले दिन)",
    chartTitleArchive: "पुरानी संग्रहीत जानकारी (लाइव नहीं)",
    chartTitleReplay: "पुरानी बाढ़ का ग्राफ़",
    chartAxisFlow: "नदी बहाव (m³/s)",
    chartAxisRain: "बारिश (मिमी)",
    chartLegObs: "नदी बहाव (GloFAS मॉडल)",
    chartLegReanalysis: "पिछला नदी बहाव (GloFAS)",
    chartLegMl: "जलसंकेत अनुमान",
    chartLegMlBand: "जलसंकेत [p10–p90]",
    chartLegGlofas: "GloFAS 7-दिन अनुमान",
    chartLegGlofasBand: "GloFAS [p25–p75]",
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
    copiedSheet: "पायलट पर्चा कॉपी हो गया।",
    voiceUnsupported: "इस ब्राउज़र में आवाज़ सुनाने की सुविधा उपलब्ध नहीं है।",
    voiceNoNative: "इस डिवाइस पर {lang} आवाज़ उपलब्ध नहीं है; ब्राउज़र की डिफ़ॉल्ट आवाज़ चलेगी।",
    feedLiveApi: "लाइव API",
    feedCache: "कैश",
    feedStaleCache: "पुराना कैश",
    feedSeededArchive: "संग्रहीत डेटा",
    statusSimDelivered: "भेजा गया (नकली लॉग)",
    statusSentLive: "भेजा गया (लाइव)",
    statusFailed: "विफल",
    sheetHeader: "=== जलसंकेत 2027 गाँव पायलट पर्चा ===",
    sheetStation: "नदी केंद्र",
    sheetVillage: "उदाहरण गाँव",
    sheetShelter: "ऊँचा आश्रय स्थल",
    sheetRoute: "सुरक्षित रास्ता और पहली डूबने वाली सड़क",
    sheetPartner: "स्थानीय मददगार",
    sheetFallback: "वैकल्पिक सूचना माध्यम",
    sheetDraftAlert: "नमूना चेतावनी (स्थानीय जाँच ज़रूरी)",
    sheetHelpline: "मदद नंबर: 112",
    sheetVerifyFallback: "[स्थानीय जाँच करें]"
  },
  bn: {
    skipToMain: "মূল তথ্যে যান",
    uiLangLabel: "ভাষা:",
    themeLabel: "রঙ:",
    themeLight: "হালকা",
    themeDark: "গাঢ়",
    textSizeLabel: "অক্ষর:",
    publicViewer: "সাধারণ দর্শক",
    signedInPrefix: "অপারেটর:",
    operatorSignin: "অপারেটর সাইন ইন",
    signOut: "লগআউট",
    emergencyHelpline: "সাহায্য: 112",
    brandTitle: "জলসংকেত (JalSanket)",
    brandSubtitle: "পশ্চিমবঙ্গ ও বিহারের জন্য ১–৩ দিনের সহজ বন্যা পূর্বাভাস ও গ্রামের বার্তা",
    tabStatus: "বন্যার অবস্থা",
    tabAlerts: "গ্রামের বার্তা (SMS)",
    tabLearn: "শিখুন (গাইড)",
    tabInfo: "তথ্য ও ভরসা",
    operatorModePill: "অপারেটর মোড",
    cmdManageMenu: "পরিচালনা ▾",
    cmdMenuDrafts: "অনুমোদন ও খসড়া",
    cmdMenuPilot: "পাইলট মতামত",
    cmdMenuGovernance: "CAP, গেজ CSV, নীতি ও সম্মতি",
    cmdMenuTrackRecord: "সম্ভাব্য ট্র্যাক রেকর্ড",
    sourcesSideHeading: "উৎস পাশাপাশি (১–৩ দিনের পূর্বাভাস বনাম সরকারি পোর্টাল)",
    reviewPanelSummary: "অনুমোদন অনুশীলন ও খসড়া (অপারেটর — খুলতে চাপুন)",
    pilotPanelSummary: "শ্যাডো অনুশীলন · কর্মীদের মতামত ও ফলাফল (অপারেটর)",
    learnHeading: "বন্যা জ্ঞান ও সরকারি উৎস",
    learnSubtitle: "IMD, CWC ও NDMA-এর জনসাধারণের নির্দেশিকার ওপর ভিত্তি করে সহজ গাইড।",
    btnPrintLearn: "গাইড প্রিন্ট করুন",
    learnSearchLabel: "বিষয় খুঁজুন (যেমন DVC, কোশী, কিউমেক, NDMA, 112, আশ্রয়)",
    phLearnSearch: "গাইড খুঁজতে লিখুন...",
    trackRecordSummary: "ট্র্যাক রেকর্ড: পূর্বাভাসের নির্ভুলতা ও তুলনা (দেখতে চাপুন)",
    colTrSource: "উৎস",
    colTrScored: "যাচাইকৃত পূর্বাভাস",
    colTrHits: "সঠিক সতর্কতা",
    colTrMisses: "বাদ পড়া",
    colTrFalseAlarms: "ভুল সংকেত",
    colTrHitRate: "সফলতার হার",
    colTrLead: "অগ্রিম সময় (দিন)",
    colTrMae: "গড় ত্রুটি MAE",
    govModalTitle: "গভর্নেন্স, CAP, গেজ ডেটা ও সম্মতি কেন্দ্র",
    cmdForceRefresh: "লাইভ ডেটা রিফ্রেশ",
    cmdRefreshing: "রিফ্রেশ হচ্ছে...",
    cmdAdvisoryOverride: "পরামর্শ / স্তর পরিবর্তন",
    cmdMultiBroadcast: "বহু-নদী সম্প্রচার",
    cmdDiagnostics: "সিস্টেম ডায়াগনস্টিকস",
    cmdSmsArmed: "লাইভ SMS সক্রিয়",
    cmdSmsMockOnly: "SMS: শুধুমাত্র নকল লগ",
    cmdOverridesCount: "সক্রিয় পরিবর্তন:",
    cmdFeedsOk: "ফিড:",
    pickRiverHeading: "১. আপনার নদী / এলাকা বেছে নিন",
    feedNoticeTitle: "তথ্য বিজ্ঞপ্তি:",
    risingFast: "জল দ্রুত বাড়ছে",
    whatToDoTitle: "এখনই কী করবেন:",
    btnOpenAlertComposer: "গ্রামের SMS / ভয়েস বার্তা দেখুন",
    btnManageAdvisory: "পরামর্শ / স্তর পরিবর্তন",
    btnForceRefreshStation: "নদীর তথ্য রিফ্রেশ করুন",
    outlook3DayHeading: "২. আগামী ৩ দিনের অবস্থা",
    rainCaveatSummary: "বৃষ্টি ও হঠাৎ বন্যার সতর্কতা নোট (পড়তে চাপুন)",
    mapSummary: "নদীর মানচিত্র: অবস্থান ও সবুজ/লাল বিন্দুর অর্থ (খুলতে চাপুন)",
    graphSummary: "নদীর প্রবাহ গ্রাফ ও পুরনো বন্যা পরীক্ষা (২০২১–২০২৫ — খুলতে চাপুন)",
    mapBtnAll: "সব ৪টি নদী দেখান",
    mapBtnSelected: "নির্বাচিত নদী জুম করুন",
    legDotGreen: "সবুজ: নিরাপদ (স্বাভাবিক)",
    legDotYellow: "হলুদ: নজরদারি (সাবধান)",
    legDotOrange: "কমলা: সতর্কতা (বন্যার ঝুঁকি)",
    legDotRed: "লাল: বিপদ (উঁচু আশ্রয়ে যান)",
    legDotRing: "হাইলাইট বৃত্ত: নির্বাচিত নদী",
    mapWhatDotMeans: "মানচিত্রের বিন্দু কী বোঝায়: প্রতিটি বিন্দু প্রায় ৫ কিমি কম্পিউটার নদী পরীক্ষা কেন্দ্র (GloFAS) — এটি সরাসরি সরকারি গেজ বা প্লাবিত গ্রামের সীমানা নয়। স্যাটেলাইট বন্যা-মানচিত্র পরবর্তী ধাপে (Phase 2) যুক্ত হবে।",
    mapPopupVillages: "নমুনা এলাকা",
    mapPopupStatus: "অবস্থা",
    mapPopupSelected: "বর্তমানে নির্বাচিত",
    mapPopupOverrideTag: "অপারেটর পরিবর্তন সক্রিয়",
    btnLiveMode: "বর্তমান পূর্বাভাস",
    btnReplayMode: "পুরনো বন্যা দেখুন (২০২১–২০২৫)",
    hindcastModeTitle: "পুরনো বন্যার পরীক্ষা:",
    hindcastModeDesc: "দেখুন পুরনো বন্যার আগে মডেল কী পূর্বাভাস দিয়েছিল:",
    btnRunReplay: "ফলাফল দেখুন",
    quickPeaksLabel: "পুরনো বড় বন্যা:",
    mapCardTitle: "নদীর মানচিত্র (পশ্চিমবঙ্গ ও বিহার)",
    consensusSummary: "প্রযুক্তিগত বিবরণ: বিপদসীমা ও মডেল মিল (খুলতে চাপুন)",
    projectedPeakLabel: "সম্ভাব্য সর্বোচ্চ প্রবাহ:",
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
    authLockText: "টেস্ট SMS লগ পাঠাতে অপারেটর সাইন ইন প্রয়োজন।",
    btnOperatorSignin: "অপারেটর সাইন ইন",
    liveChannelWarning: "লাইভ SMS নির্বাচিত: পাঠানোর আগে নিশ্চিত করতে হবে।",
    compRecipientLabel: "টেস্ট ফোন নম্বর",
    compProviderLabel: "SMS মাধ্যম",
    optProvMock: "নকল SMS (শুধুমাত্র লগ)",
    optProvTwilio: "Twilio (লাইভ SMS - .env দ্বারা)",
    optProvMsg91: "MSG91 (ভারত DLT - .env দ্বারা)",
    provDisabledTag: "(.env-এ বন্ধ)",
    providerDisabledHint: "সার্ভার .env-এ বন্ধ থাকা গেটওয়ে নির্বাচন করা যাবে না; নকল SMS লগিং চালু আছে।",
    colChannel: "মাধ্যম",
    colStatus: "অবস্থা",
    btnSendSim: "নকল (Simulated) বার্তা পাঠান",
    btnSendLive: "আসল SMS পাঠান (নিশ্চিতকরণ প্রয়োজন)",
    multiBroadcastSummary: "বহু-নদী স্তরভিত্তিক সম্প্রচার ও ড্রাই-রান পরীক্ষা (অপারেটর)",
    multiBroadcastHelp: "ন্যূনতম বন্যার স্তর অতিক্রম করা নদীগুলোর সক্রিয় গ্রাহকদের নিজ নিজ ভাষায় বার্তা পাঠান। আগে ড্রাই-রান প্রিভিউ দেখে নিন।",
    multiStationsLabel: "নদী নির্বাচন করুন",
    multiMinLevelLabel: "ন্যূনতম কার্যকর বন্যার স্তর",
    multiLvlWatch: "WATCH বা তার বেশি",
    multiLvlWarning: "WARNING বা তার বেশি",
    multiLvlDanger: "শুধুমাত্র DANGER",
    multiOverrideLevelLabel: "টেমপ্লেট স্তর পরিবর্তন (ঐচ্ছিক)",
    multiAutoLevel: "প্রতিটি নদীর কার্যকর স্তর ব্যবহার করুন",
    btnMultiDryRun: "প্রাপক প্রিভিউ (ড্রাই-রান)",
    btnMultiDispatch: "বহু-নদী বার্তা পাঠান",
    dryRunHeading: "ড্রাই-রান পূর্ব-পরীক্ষা বিবরণ",
    dryRunQualifying: "যোগ্য নদীসমূহ:",
    dryRunSkipped: "স্তরের নিচে / বাদ:",
    dryRunTotalTargeted: "মোট সক্রিয় প্রাপক:",
    dryRunNoneMatched: "নির্বাচিত স্তরে কোনো নদী বা সক্রিয় প্রাপক পাওয়া যায়নি।",
    directorySummary: "নিবন্ধিত ফোন নম্বর তালিকা (অপারেটর — খুলুন)",
    directoryHelp: "পরীক্ষামূলক নম্বর যোগ করুন, সম্পাদনা করুন বা নিবন্ধিত নম্বরে পাঠান।",
    btnBroadcastStation: "সব নিবন্ধিত নম্বরে পাঠান",
    subNameLabel: "নাম",
    subPhoneLabel: "ফোন নম্বর",
    subStationLabel: "নদী / কেন্দ্র",
    subVillageLabel: "গ্রাম",
    subLangLabel: "পছন্দের ভাষা",
    subRoleLabel: "ভূমিকা / নোট",
    subActiveLabel: "সম্প্রচারের জন্য সক্রিয়",
    btnAddContact: "যোগ করুন",
    phSubName: "ফিল্ড অফিসার",
    phSubPhone: "+9198XXXXXXXX",
    phDirSearch: "নাম, নম্বর বা গ্রাম খুঁজুন...",
    phLogSearch: "গ্রাম, বার্তা বা ID খুঁজুন...",
    filterAllStations: "সব নদী",
    filterAllLangs: "সব ভাষা",
    filterAllStatus: "সব অবস্থা",
    filterActiveOnly: "শুধু সক্রিয়",
    filterInactiveOnly: "শুধু বিরতি",
    filterAllLevels: "সব স্তর",
    filterAllProviders: "সব মাধ্যম",
    levelWatchShort: "WATCH",
    levelWarningShort: "WARNING",
    levelDangerShort: "DANGER",
    statusSimOpt: "নকল (Simulated)",
    statusSentOpt: "পাঠানো (লাইভ)",
    statusFailedOpt: "ব্যর্থ",
    colSubName: "নাম",
    colSubPhone: "ফোন নম্বর",
    colSubStation: "নদী কেন্দ্র",
    colSubVillage: "গ্রাম",
    colSubLang: "ভাষা",
    colSubStatus: "অবস্থা",
    colSubAction: "কার্য",
    statusActive: "সক্রিয়",
    statusPaused: "বিরতি",
    btnEditContact: "সম্পাদনা",
    btnDeleteContact: "মুছুন",
    btnConfirmDelete: "নিশ্চিত",
    btnSaveChanges: "সংরক্ষণ করুন",
    editSubModalTitle: "যোগাযোগ সম্পাদনা",
    subAddedMsg: "তালিকায় যোগাযোগ যোগ হয়েছে।",
    subUpdatedMsg: "যোগাযোগের তথ্য হালনাগাদ হয়েছে।",
    subDeletedMsg: "যোগাযোগ মুছে ফেলা হয়েছে।",
    subValidationMsg: "অনুগ্রহ করে নাম এবং বৈধ ফোন নম্বর দিন।",
    auditLogSummary: "পাঠানো টেস্ট বার্তার তালিকা (দেখতে চাপুন)",
    btnRefreshLog: "রিফ্রেশ",
    btnExportCsv: "CSV ডাউনলোড",
    btnExportJson: "JSON ডাউনলোড",
    btnClearSimLogs: "নকল লগ মুছুন",
    btnConfirmClear: "মুছতে নিশ্চিত করুন",
    logsClearedMsg: "নকল বার্তার লগ মুছে ফেলা হয়েছে।",
    logCountSummary: "মোট {total}-এর মধ্যে {shown}টি লগ দেখানো হচ্ছে",
    colLogId: "আইডি",
    colLogTimeUtc: "সময় (UTC)",
    colLogStation: "নদী কেন্দ্র",
    colLogVillage: "গ্রাম / নম্বর",
    colLogLevel: "স্তর",
    colLogLang: "ভাষা",
    colLogLength: "দৈর্ঘ্য",
    colLogMessage: "বার্তা",
    colLogStatus: "অবস্থা",
    pilotSheetSummary: "২০২৭ পাইলট ফিল্ড শিট: আশ্রয় ও নিরাপদ রাস্তা লেখার পাতা (খুলুন)",
    pilotSheetHelp: "পঞ্চায়েত বা স্থানীয়দের সাথে উঁচু আশ্রয় ও নিরাপদ রাস্তা লেখার খালি ফর্ম।",
    pilotShelterLabel: "যাচাইকৃত উঁচু আশ্রয়কেন্দ্র",
    pilotRouteLabel: "নিরাপদ রাস্তা ও আগে ডোবা রাস্তা",
    pilotPartnerLabel: "স্থানীয় যোগাযোগ (পঞ্চায়েত / শিক্ষক / সংস্থা)",
    pilotFallbackLabel: "SMS ছাড়া বিকল্প প্রচার",
    phPilotShelter: "যেমন পঞ্চায়েত ভবন / উঁচু স্কুল",
    phPilotRoute: "যেমন মূল বাঁধের রাস্তা",
    phPilotPartner: "ভূমিকা ও স্থানীয় নোট",
    valPilotFallback: "পঞ্চায়েত মাইক / স্বেচ্ছাসেবক / 112",
    btnCopySheet: "ফর্ম কপি করুন",
    btnPrintSheet: "প্রিন্ট",
    aboutHeading: "জলসংকেত কী?",
    aboutSummary: "জলসংকেত সরকারি ও বৈজ্ঞানিক নদী-বৃষ্টির তথ্য থেকে পশ্চিমবঙ্গ ও বিহারের জন্য সহজ ১–৩ দিনের বন্যার খবর এবং স্থানীয় ভাষায় বার্তা তৈরি করে। এটি CWC, IMD বা প্রশাসনের বিকল্প নয় — কেবল সহায়ক।",
    helplinePrefix: "জরুরি সাহায্য নম্বর:",
    aboutSourcesSummary: "তথ্যের উৎস ও সীমাবদ্ধতা (পড়তে চাপুন)",
    aboutSourcesBody: "তথ্য Copernicus GloFAS ও Open-Meteo থেকে আসে (সরাসরি নদী গেজ নয়)। বর্তমানে SMS পাঠানো নকল (Simulated)। হঠাৎ বাঁধ ভাঙা বা ড্যাম গেট খোলা এই মডেল ধরতে পারে না।",
    metricsMatrixSummary: "প্রযুক্তিগত পরীক্ষা: ২০২১–২০২৫ মডেল স্কোর (দেখতে চাপুন)",
    modelTruthSummary: "২০২১–২০২৫ GloFAS তথ্যের উপর পরীক্ষা করা হয়েছে (১৯৮৪–২০২০ ভিত্তিক সীমা)।",
    colMetStation: "নদী কেন্দ্র",
    colMetHorizon: "সময়সীমা",
    colMetNse: "NSE (ML / বেসলাইন)",
    colMetMonsoonNse: "জুন–অক্টো. NSE",
    colMetRmseMae: "RMSE / MAE",
    colMetCov: "p10-p90 কভারেজ",
    colMetWidth: "গড় প্রস্থ",
    colMetWatchCsi: "Watch CSI",
    colMetWarnCsi: "Warn CSI",
    snapshotsSummary: "দৈনিক লাইভ পূর্বাভাস তুলনা লগ (দেখতে চাপুন)",
    snapshotsHelp: "ভবিষ্যতে আসল গেজ ও GloFAS-এর সাথে তুলনার জন্য দৈনিক পূর্বাভাস এখানে সংরক্ষিত হয়।",
    btnRefreshSnapshots: "রিফ্রেশ",
    colSnapDate: "তারিখ",
    colSnapStation: "নদী কেন্দ্র",
    colSnapLevel: "স্তর",
    colSnapJs3d: "জলসংকেত ৩-দিন",
    colSnapGlofas3d: "GloFAS ৩-দিন",
    colSnapFeed: "তথ্য উৎস",
    colSnapGauge: "পর্যবেক্ষিত CWC গেজ (m³/s)",
    btnSaveGauge: "সংরক্ষণ",
    phGaugeM3s: "m³/s",
    phGaugeNote: "নোট (ঐচ্ছিক)",
    gaugeSavedMsg: "CWC গেজ পাঠ সংরক্ষিত হয়েছে।",
    gaugeInvalidMsg: "অনুগ্রহ করে ০ বা তার বেশি বৈধ CWC গেজ মান লিখুন।",
    gaugeVerifiedTag: "যাচাইকৃত",
    aboutRoadmapSummary: "২০২৭ গ্রাম পাইলট ও ভবিষ্যৎ পরিকল্পনা (পড়তে চাপুন)",
    roadmapDisclosure: "স্বচ্ছ ঘোষণা: এখনও কোনো মাঠে পরীক্ষা বা বাণিজ্যিক SMS চালু হয়নি।",
    roadmapItem1: "২০২৭ বর্ষায় ৩–৪টি গ্রামে পাইলট: আশ্রয়, নিরাপদ রাস্তা ও ভাষার সহজতা যাচাই।",
    roadmapItem2: "আসল CWC গেজ ও লাইভ লগের সাথে নিরপেক্ষ তুলনা।",
    roadmapItem3: "ভারতীয় SMS-এর জন্য TRAI DLT ও স্যাটেলাইট বন্যা মানচিত্র।",
    authModalTitle: "অপারেটর সাইন ইন",
    authModalHelp: "টেস্ট লগ পাঠাতে অনুমোদিত ইমেইল দিয়ে সাইন ইন করুন।",
    authEmailLabel: "অপারেটর ইমেইল",
    btnRequestOtp: "৬-অঙ্কের কোড পাঠান",
    authOtpLabel: "৬-অঙ্কের কোড",
    btnVerifyOtp: "যাচাই ও সাইন ইন",
    btnChangeEmail: "ইমেইল বদলান",
    authSessionExpired: "অপারেটর সেশনের মেয়াদ শেষ হয়েছে। অনুগ্রহ করে আবার সাইন ইন করুন।",
    otpSentPrefix: "যাচাইকরণ কোড প্রস্তুত।",
    confirmModalTitle: "বার্তা পাঠানো নিশ্চিত করুন",
    confirmModalHelp: "পাঠানোর আগে স্তর, মাধ্যম ও বার্তাটি দেখে নিন।",
    confirmLblSeverity: "ঝুঁকির স্তর",
    confirmLblChannel: "মাধ্যম",
    confirmLblRecipients: "প্রাপক",
    confirmLblMessage: "বার্তা",
    btnConfirmSend: "নিশ্চিত করে পাঠান",
    btnCancel: "বাতিল",
    btnClose: "বন্ধ করুন",
    a11yModalTitle: "সহজলভ্যতা",
    a11yModalBody: "বড় অক্ষর (A+/A-), স্পষ্ট রঙ ও বাংলা/হিন্দি ইউনিকোড সমর্থিত।",
    advisoryBannerKicker: "সরকারি অপারেটর পরামর্শ",
    advisoryModalTitle: "অপারেটর পরামর্শ ও বন্যার স্তর পরিবর্তন",
    advisoryModalHelp: "CWC গেজ বা DVC ড্যাম গেট তথ্যের ভিত্তিতে পরামর্শ প্রকাশ করুন। স্বচ্ছতার জন্য মূল GloFAS/ML মডেল ফলাফল আলাদাভাবে দৃশ্যমান থাকবে।",
    advStationLabel: "নদীর এলাকা",
    advStationAll: "সব ৪টি নদী",
    advLevelLabel: "বন্যার স্তর পরিবর্তন (ঐচ্ছিক)",
    advNoLevelOverride: "শুধুমাত্র পরামর্শ ব্যানার (মডেল স্তর রাখুন)",
    advHeadlineLabel: "শিরোনাম",
    advSourceLabel: "সরকারি সূত্র",
    advMessageLabel: "পরামর্শ বার্তা",
    advExpiryLabel: "মেয়াদ (ঘণ্টা, ১–১৬৮)",
    phAdvHeadline: "যেমন DVC পাঞ্চেত ড্যাম জল ছাড়ার বিজ্ঞপ্তি",
    phAdvSource: "যেমন CWC গেজ / জেলা কন্ট্রোল রুম",
    phAdvMessage: "নাগরিক ও কর্মীদের জন্য স্পষ্ট নির্দেশনা...",
    btnPublishAdvisory: "পরামর্শ প্রকাশ করুন",
    advActiveHeading: "সক্রিয় পরামর্শ",
    advHistoryHeading: "পরামর্শ ইতিহাস",
    colAdvStation: "নদী",
    colAdvLevel: "পরিবর্তন",
    colAdvHeadline: "শিরোনাম",
    colAdvStatus: "অবস্থা",
    colAdvIssuer: "প্রকাশক / সময়",
    btnClearAdvisory: "বাতিল করুন",
    advEmptyActive: "কোনো সক্রিয় অপারেটর পরামর্শ নেই।",
    advEmptyHistory: "এখনও কোনো পরামর্শ ইতিহাস নেই।",
    advIssuedSuccess: "অপারেটর পরামর্শ প্রকাশিত হয়েছে।",
    advClearedSuccess: "সক্রিয় পরামর্শ সরানো হয়েছে।",
    advValidationError: "শিরোনাম ও বার্তা উভয়ই আবশ্যক।",
    advModelOutputTruth: "GloFAS / জলসংকেত মডেল ফলাফল:",
    telemetryModalTitle: "অপারেটর টেলিমেট্রি ও সিস্টেম ডায়াগনস্টিকস",
    telemetryModalHelp: "লাইভ ক্যাশ মেয়াদ, SMS গেটওয়ে প্রস্তুতি, সংখ্যা এবং নিরাপত্তা অবস্থান।",
    teleStationCache: "নদী ফিড ক্যাশ ও লেটেন্সি",
    teleProviders: "SMS গেটওয়ে প্রস্তুতি",
    teleCounts: "সিস্টেম পরিসংখ্যান",
    teleAuthPosture: "লগইন ও নিরাপত্তা অবস্থান",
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
    replayDay1: "রিপ্লে +১ দিন",
    replayDay2: "+২ দিন",
    replayDay3: "+৩ দিন",
    rainLabel: "বৃষ্টি",
    flowLabel: "জলপ্রবাহ",
    mmUnit: "মিমি",
    modelNodeNote: "মডেল অনুমান (সরাসরি গেজ নয়)",
    viewGraphLink: "নদীর গ্রাফ দেখুন →",
    chartTitleLive: "নদীর জলপ্রবাহ গ্রাফ (গত ৩০ দিন ও আগামী দিন)",
    chartTitleArchive: "পুরনো সংরক্ষিত তথ্য (লাইভ নয়)",
    chartTitleReplay: "পুরনো বন্যার গ্রাফ",
    chartAxisFlow: "জলপ্রবাহ (m³/s)",
    chartAxisRain: "বৃষ্টিপাত (মিমি)",
    chartLegObs: "নদীর প্রবাহ (GloFAS)",
    chartLegReanalysis: "পুরনো প্রবাহ (GloFAS)",
    chartLegMl: "জলসংকেত পূর্বাভাস",
    chartLegMlBand: "জলসংকেত [p10–p90]",
    chartLegGlofas: "GloFAS ৭-দিন পূর্বাভাস",
    chartLegGlofasBand: "GloFAS [p25–p75]",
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
    copiedSheet: "ফর্ম কপি হয়েছে।",
    voiceUnsupported: "এই ব্রাউজারে ভয়েস সুবিধা সমর্থিত নয়।",
    voiceNoNative: "এই ডিভাইসে {lang} কণ্ঠস্বর নেই; ব্রাউজারের ডিফল্ট কণ্ঠস্বর ব্যবহার হবে।",
    feedLiveApi: "লাইভ API",
    feedCache: "ক্যাশ",
    feedStaleCache: "পুরনো ক্যাশ",
    feedSeededArchive: "সংরক্ষিত আর্কাইভ",
    statusSimDelivered: "পাঠানো (নকল লগ)",
    statusSentLive: "পাঠানো (লাইভ)",
    statusFailed: "ব্যর্থ",
    sheetHeader: "=== জলসংকেত ২০২৭ পাইলট ফিল্ড শিট ===",
    sheetStation: "নদী কেন্দ্র",
    sheetVillage: "উদাহরণ গ্রাম",
    sheetShelter: "উঁচু আশ্রয়কেন্দ্র",
    sheetRoute: "নিরাপদ রাস্তা ও প্রথম ডোবা রাস্তা",
    sheetPartner: "স্থানীয় যোগাযোগ",
    sheetFallback: "বিকল্প প্রচার মাধ্যম",
    sheetDraftAlert: "খসড়া বার্তা (স্থানীয় যাচাই প্রয়োজন)",
    sheetHelpline: "জরুরি সাহায্য: 112",
    sheetVerifyFallback: "[স্থানীয়ভাবে যাচাই করুন]"
  }
};

function t(key) {
  return (I18N[currentUiLang] && I18N[currentUiLang][key]) || I18N.en[key] || key;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showInlineNotice(el, message, kind = "info") {
  if (!el) return;
  if (!message) {
    el.style.display = "none";
    el.textContent = "";
    return;
  }
  el.style.display = "block";
  el.className = "gov-notice";
  if (kind === "success") el.classList.add("gov-notice-success");
  else if (kind === "danger") el.classList.add("gov-notice-danger");
  else if (kind === "warning") el.classList.add("gov-notice-warning");
  el.textContent = message;
}

function getCsrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)jalsanket_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

async function apiFetchJson(url, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && !headers.has("X-CSRF-Token")) {
    const csrf = getCsrfToken();
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const res = await fetch(url, { ...options, headers });
  const contentType = res.headers.get("content-type") || "";
  let data = null;
  if (contentType.includes("application/json")) {
    data = await res.json();
  } else {
    const txt = await res.text();
    try {
      data = JSON.parse(txt);
    } catch (_e) {
      data = { detail: txt || res.statusText };
    }
  }
  if (!res.ok) {
    if (res.status === 401 && currentAuth.authenticated) {
      currentAuth = { authenticated: false, email: null, role: "public", expires_at: null };
      applyAuthUIState();
      throw new Error(t("authSessionExpired"));
    }
    throw new Error(data?.detail || `Request failed (${res.status})`);
  }
  return data;
}

function formatUtcShort(isoStr) {
  if (!isoStr) return "";
  const s = String(isoStr);
  if (s.includes("T")) {
    const timePart = s.split("T")[1].replace("Z", "").split("+")[0].substring(0, 8);
    return `${timePart} UTC`;
  }
  return s;
}

function formatFeedSource(src) {
  if (!src) return "-";
  const map = {
    live_api: t("feedLiveApi"),
    cache: t("feedCache"),
    stale_cache: t("feedStaleCache"),
    seeded_archive: t("feedSeededArchive")
  };
  return map[src] || src;
}

function formatLogStatus(statusStr) {
  const s = String(statusStr || "DELIVERED_SIMULATED").toUpperCase();
  if (s === "DELIVERED_SIMULATED") return t("statusSimDelivered");
  if (s === "SENT" || s === "DELIVERED" || s === "QUEUED") return t("statusSentLive");
  if (s.includes("FAIL")) return t("statusFailed");
  return s;
}

function formatLevelLabel(level) {
  const u = String(level || "NORMAL").toUpperCase();
  if (u === "DANGER") return t("sevDanger");
  if (u === "WARNING") return t("sevWarning");
  if (u === "WATCH") return t("sevWatch");
  return t("sevNormal");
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

function buildPlainExplanation(data) {
  const alert = data.alert || {};
  const level = alert.level || "NORMAL";
  const peak = alert.peak_forecast_m3s ?? 0;
  const th = data.thresholds || {};
  const river = locRiverName(data.station?.river);
  const win = buildLocalizedWindowText(alert.expected_window);

  if (currentUiLang === "hi") {
    if (level === "DANGER") {
      return `${river} नदी में पानी खतरे के स्तर (${Math.round(th.danger || 0)} m³/s) से ऊपर (${peak} m³/s) जाने का अनुमान है (${win})। तुरंत स्थानीय प्रशासन की सलाह मानें।`;
    }
    if (level === "WARNING") {
      return `${river} नदी में पानी चेतावनी स्तर (${Math.round(th.warning || 0)} m³/s) से ऊपर (${peak} m³/s) पहुंच सकता है (${win})। परिवार, बुजुर्गों और मवेशियों को सुरक्षित रखने की तैयारी करें।`;
    }
    if (level === "WATCH") {
      return `${river} नदी में पानी बढ़कर निगरानी स्तर (${Math.round(th.watch || 0)} m³/s) तक पहुंच सकता है (${win})। मवेशी व जरूरी कागजात सुरक्षित रखें।`;
    }
    return `अगले 3 दिनों में ${river} नदी सुरक्षित स्तर पर रहने की संभावना है (अधिकतम अनुमान ${peak} m³/s, जबकि सतर्कता सीमा ${Math.round(th.watch || 0)} m³/s है)। अभी बाढ़ का खतरा नहीं दिख रहा।`;
  }

  if (currentUiLang === "bn") {
    if (level === "DANGER") {
      return `${river} নদীর জল বিপদসীমা (${Math.round(th.danger || 0)} m³/s) ছাড়িয়ে ${peak} m³/s হতে পারে (${win})। দ্রুত স্থানীয় প্রশাসনের নির্দেশ মেনে উঁচু স্থানে যান।`;
    }
    if (level === "WARNING") {
      return `${river} নদীর জল সতর্কতা সীমা (${Math.round(th.warning || 0)} m³/s) পার করে ${peak} m³/s হতে পারে (${win})। শিশু, প্রবীণ ও গবাদিপশু নিরাপদে সরানোর প্রস্তুতি নিন।`;
    }
    if (level === "WATCH") {
      return `${river} নদীর জল বাড়ছে এবং নজরদারি সীমায় (${Math.round(th.watch || 0)} m³/s) পৌঁছাতে পারে (${win})। পশু ও জরুরি কাগজ নিরাপদে রাখুন।`;
    }
    return `আগামী ৩ দিন ${river} নদীর জল স্বাভাবিক থাকার সম্ভাবনা (সর্বোচ্চ অনুমান ${peak} m³/s, নজরদারি সীমা ${Math.round(th.watch || 0)} m³/s)। আপাতত বন্যার ঝুঁকি নেই।`;
  }

  if (level === "DANGER") {
    return `${river} river is projected to reach ${peak} m³/s, above the severe flood Danger level (${Math.round(th.danger || 0)} m³/s) ${win.toLowerCase()}. Follow local authorities immediately.`;
  }
  if (level === "WARNING") {
    return `${river} river is projected to reach ${peak} m³/s, above the flood Warning level (${Math.round(th.warning || 0)} m³/s) ${win.toLowerCase()}. Prepare to move vulnerable family members and livestock.`;
  }
  if (level === "WATCH") {
    return `${river} river may rise to ${peak} m³/s (above Watch level ${Math.round(th.watch || 0)} m³/s) ${win.toLowerCase()}. Keep livestock and documents ready.`;
  }
  return `No flood is expected in ${river} over the next 3 days (peak estimate ${peak} m³/s, below Watch level ${Math.round(th.watch || 0)} m³/s).`;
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

// Accessible Modal Stack Manager (Escape + Backdrop + Focus Restoration)
function openModal(overlay, focusTarget = null) {
  if (!overlay) return;
  const triggerEl = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  if (!openModalStack.some(item => item.overlay === overlay)) {
    openModalStack.push({ overlay, triggerEl });
  }
  overlay.classList.add("open");
  const target = focusTarget || overlay.querySelector(
    'input:not([type="hidden"]):not(:disabled), select:not(:disabled), textarea:not(:disabled), button:not(:disabled)'
  );
  if (target instanceof HTMLElement) {
    requestAnimationFrame(() => target.focus());
  }
}

function closeModal(overlay) {
  if (!overlay) return;
  overlay.classList.remove("open");
  if (overlay.id === "confirm-dispatch-modal") {
    pendingConfirmAction = null;
  }
  const idx = openModalStack.findIndex(item => item.overlay === overlay);
  if (idx !== -1) {
    const [{ triggerEl }] = openModalStack.splice(idx, 1);
    if (triggerEl && document.contains(triggerEl)) {
      triggerEl.focus();
    }
  }
}

function setupGlobalModalDismissal() {
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && openModalStack.length > 0) {
      e.preventDefault();
      const top = openModalStack[openModalStack.length - 1];
      closeModal(top.overlay);
    }
  });
  document.querySelectorAll(".modal-overlay").forEach(overlay => {
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) {
        closeModal(overlay);
      }
    });
  });
}

function applyUiLanguage(lang) {
  currentUiLang = I18N[lang] ? lang : "en";
  document.documentElement.lang = currentUiLang;
  const draftUiNotice = document.getElementById("draft-ui-notice");
  if (draftUiNotice) {
    draftUiNotice.style.display = currentUiLang === "en" ? "none" : "block";
  }
  if (window._renderLearnCards) window._renderLearnCards();
  try {
    localStorage.setItem("jalsanket_ui_lang", currentUiLang);
  } catch (_e) {
    // ignore
  }

  document.querySelectorAll("[data-i18n]").forEach(el => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key);
  });

  document.querySelectorAll("[data-i18n-placeholder]").forEach(el => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.setAttribute("placeholder", t(key));
  });

  document.querySelectorAll("[data-i18n-default-val]").forEach(el => {
    const key = el.getAttribute("data-i18n-default-val");
    if (!key) return;
    const prevVals = [I18N.en[key], I18N.hi[key], I18N.bn[key]];
    if (!el.value || prevVals.includes(el.value)) {
      el.value = t(key);
    }
  });

  const activeTab = document.querySelector(".tab-btn.active");
  if (activeTab) {
    const h1El = document.getElementById("page-title-h1");
    if (h1El) h1El.textContent = activeTab.textContent.trim();
  }

  applyAuthUIState();
  populateStationSelects();
  renderStationCardsList();
  updateComposerVillages();
  updateDirectoryVillages();
  loadProvidersStatus();
  loadForecastSnapshots();
  loadMetricsTable();

  if (lastForecastData) {
    updateAlertSummary(lastForecastData);
    render3DayOutlook(lastForecastData);
    renderHydrograph(lastForecastData);
    renderActionIntelligence(lastForecastData);
  }
  refreshMapMarkersPresentation();
  triggerAlertPreview();
}

// Initialize Application
document.addEventListener("DOMContentLoaded", () => {
  setupGlobalModalDismissal();
  setupNavigation();
  setupAccessibilityUtilities();
  setupLanguageSelector();
  setupAuthUI();
  initMap();
  checkAuthStatus();
  loadProvidersStatus();
  loadAdvisories();
  loadStations().then(() => {
    checkUrlParams();
  });
  setupAlertComposer();
  setupAdminPowerControls();
  setupPilotPrepSheet();
  setupLearnTab();
  setupUnifiedV3Controls();
  registerServiceWorker();
  loadAlertLogs();
  loadMetricsTable();
  loadTrackRecord();
  loadClaimsSummary();

  const mapAccordion = document.getElementById("map-details");
  if (mapAccordion) {
    mapAccordion.addEventListener("toggle", () => {
      if (mapAccordion.open) {
        setTimeout(() => {
          if (leafletMap) {
            leafletMap.invalidateSize();
            fitMapToAllStations();
          }
        }, 80);
      }
    });
  }

  const graphAccordion = document.getElementById("map-graph-details");
  if (graphAccordion) {
    graphAccordion.addEventListener("toggle", () => {
      if (graphAccordion.open) {
        setTimeout(() => {
          if (hydrographChart) hydrographChart.resize();
        }, 80);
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
  const applyTextSize = (pxStr) => {
    const px = ["14", "16", "18"].includes(String(pxStr)) ? String(pxStr) : "16";
    document.documentElement.style.fontSize = `${px}px`;
    sizeBtns.forEach(b => {
      const isAct = b.getAttribute("data-size") === px;
      b.classList.toggle("active", isAct);
      b.setAttribute("aria-pressed", isAct ? "true" : "false");
    });
    try {
      localStorage.setItem("jalsanket_text_size", px);
    } catch (_e) {
      // ignore
    }
  };

  let savedSize = "16";
  try {
    savedSize = localStorage.getItem("jalsanket_text_size") || "16";
  } catch (_e) {
    savedSize = "16";
  }
  applyTextSize(savedSize);

  sizeBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      applyTextSize(btn.getAttribute("data-size") || "16");
    });
  });

  const themeBtns = document.querySelectorAll(".text-size-btn[data-theme-choice]");
  const applyTheme = (theme) => {
    const isDark = theme === "dark";
    if (isDark) {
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

    if (leafletMap && osmStandardLayer && esriDarkLayer) {
      if (isDark) {
        if (leafletMap.hasLayer(osmStandardLayer)) leafletMap.removeLayer(osmStandardLayer);
        if (!leafletMap.hasLayer(esriDarkLayer)) esriDarkLayer.addTo(leafletMap);
      } else {
        if (leafletMap.hasLayer(esriDarkLayer)) leafletMap.removeLayer(esriDarkLayer);
        if (!leafletMap.hasLayer(osmStandardLayer)) osmStandardLayer.addTo(leafletMap);
      }
      refreshMapMarkersPresentation();
    }

    if (hydrographChart) {
      const tickColor = isDark ? "#B8C0CC" : "#4A5260";
      const gridColor = isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(26, 26, 26, 0.08)";
      const rainColor = isDark ? "#7CC0FF" : "#0B5CAD";
      hydrographChart.options.plugins.legend.labels.color = tickColor;
      hydrographChart.options.plugins.tooltip.backgroundColor = isDark ? "#1B2028" : "#FFFFFF";
      hydrographChart.options.plugins.tooltip.titleColor = isDark ? "#F3F4F6" : "#1A1A1A";
      hydrographChart.options.plugins.tooltip.bodyColor = isDark ? "#B8C0CC" : "#4A5260";
      hydrographChart.options.plugins.tooltip.borderColor = isDark ? "#363E4A" : "#C9CED6";
      hydrographChart.options.scales.x.ticks.color = tickColor;
      hydrographChart.options.scales.x.grid.color = gridColor;
      hydrographChart.options.scales.y.ticks.color = tickColor;
      hydrographChart.options.scales.y.title.color = tickColor;
      hydrographChart.options.scales.y.grid.color = gridColor;
      hydrographChart.options.scales.yRain.ticks.color = rainColor;
      hydrographChart.options.scales.yRain.title.color = rainColor;
      hydrographChart.update("none");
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
      openModal(a11yModal, closeA11y);
    });
  }
  if (closeA11y && a11yModal) {
    closeA11y.addEventListener("click", () => closeModal(a11yModal));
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
    if (mapDetails) mapDetails.open = true;
    if (mode === "replay") {
      switchMode("replay");
      if (asof) {
        document.getElementById("replay-date-picker").value = asof;
        loadStationForecast(currentStationId, "replay", asof);
      }
    }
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
        triggerAlertPreview();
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
  const openAuthModal = () => {
    document.getElementById("auth-modal-status").textContent = "";
    openModal(modal, document.getElementById("auth-email-input"));
  };
  const closeAuthModal = () => closeModal(modal);

  document.getElementById("btn-auth-modal").addEventListener("click", () => {
    if (currentAuth.authenticated) {
      logoutOperator();
    } else {
      openAuthModal();
    }
  });
  document.getElementById("btn-composer-signin")?.addEventListener("click", openAuthModal);
  document.getElementById("btn-close-auth-modal")?.addEventListener("click", closeAuthModal);

  document.getElementById("btn-back-to-email")?.addEventListener("click", () => {
    document.getElementById("auth-step-otp").style.display = "none";
    document.getElementById("auth-step-email").style.display = "flex";
    document.getElementById("auth-modal-status").textContent = "";
    document.getElementById("auth-email-input")?.focus();
  });

  document.getElementById("btn-request-otp")?.addEventListener("click", requestOperatorOtp);
  document.getElementById("btn-verify-otp")?.addEventListener("click", verifyOperatorOtp);
}

async function checkAuthStatus() {
  try {
    const data = await apiFetchJson("/api/auth/me");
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
  const deliveryDetails = document.getElementById("delivery-channel-details");
  const dirCard = document.getElementById("admin-directory-card");
  const multiCard = document.getElementById("multi-broadcast-details");
  const cmdBar = document.getElementById("operator-command-bar");
  const cmdEmail = document.getElementById("cmd-operator-email");
  const adminLogActions = document.getElementById("admin-log-actions");

  const role = currentAuth.role || "public";
  const isOperator = Boolean(currentAuth.authenticated && (role === "admin" || role === "superadmin"));
  const caps = currentAuth.capabilities || {};
  const canSubscribers = Boolean(isOperator && (caps.manage_subscribers || role === "superadmin"));
  const canPurgeOrExport = Boolean(isOperator && (caps.purge_simulated_logs || role === "superadmin"));
  const canDispatch = Boolean(isOperator && (caps.dispatch_alerts || role === "superadmin"));

  const cmdRolePill = document.getElementById("cmd-role-pill");
  const reviewPanel = document.getElementById("review-panel");
  const pilotPanel = document.getElementById("pilot-panel");
  const drillSaveBtn = document.getElementById("drill-save");
  const multiDispatchBtn = document.getElementById("btn-multi-dispatch");

  document.querySelectorAll(".admin-only-btn").forEach(el => {
    el.style.display = isOperator ? "inline-flex" : "none";
  });

  if (isOperator) {
    pillBtn?.classList.add("authenticated");
    if (pillText) pillText.textContent = t("signOut");
    if (userStatus) userStatus.textContent = `${t("signedInPrefix")} ${currentAuth.email} (${role})`;
    if (cmdRolePill) cmdRolePill.textContent = role === "superadmin" ? "OPERATOR (SUPERADMIN)" : "OPERATOR (ADMIN)";
    if (cmdBar) cmdBar.style.display = "block";
    if (cmdEmail) cmdEmail.textContent = currentAuth.email || "";
    if (lockBox) lockBox.style.display = "none";
    if (sendBtn) sendBtn.disabled = !canDispatch;
    if (reviewPanel) reviewPanel.hidden = false;
    if (pilotPanel) pilotPanel.hidden = false;
    if (drillSaveBtn) drillSaveBtn.hidden = false;
    if (multiDispatchBtn) multiDispatchBtn.style.display = canDispatch ? "inline-flex" : "none";
    if (dirCard) {
      dirCard.style.display = canSubscribers ? "block" : "none";
      dirCard.open = canSubscribers;
    }
    if (multiCard) multiCard.style.display = "block";
    if (adminLogActions) adminLogActions.style.display = canPurgeOrExport ? "inline-flex" : "none";
    updateCommandStripChips();
    if (canSubscribers) loadSubscribers();
    loadTelemetrySummary();
    loadDraftsList();
  } else {
    pillBtn?.classList.remove("authenticated");
    if (pillText) pillText.textContent = t("operatorSignin");
    if (userStatus) userStatus.textContent = t("publicViewer");
    if (cmdBar) cmdBar.style.display = "none";
    if (lockBox) lockBox.style.display = "block";
    if (sendBtn) sendBtn.disabled = true;
    if (deliveryDetails) deliveryDetails.open = false;
    if (reviewPanel) reviewPanel.hidden = true;
    if (pilotPanel) pilotPanel.hidden = true;
    if (drillSaveBtn) drillSaveBtn.hidden = true;
    if (dirCard) {
      dirCard.style.display = "none";
      dirCard.open = false;
    }
    if (multiCard) {
      multiCard.style.display = "none";
      multiCard.open = false;
    }
    if (adminLogActions) adminLogActions.style.display = "none";
  }
  loadAlertLogs();
  loadForecastSnapshots();
}

async function requestOperatorOtp() {
  const email = document.getElementById("auth-email-input").value.trim();
  const statusEl = document.getElementById("auth-modal-status");
  statusEl.className = "field-help";
  statusEl.textContent = "...";

  try {
    const res = await fetch("/api/auth/request-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Email not authorized");
    statusEl.className = "field-help status-text-ready";
    statusEl.textContent = currentUiLang === "en"
      ? data.message
      : `${t("otpSentPrefix")} (${data.email})`;
    document.getElementById("auth-step-email").style.display = "none";
    document.getElementById("auth-step-otp").style.display = "flex";
    document.getElementById("auth-otp-input").focus();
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
    const res = await fetch("/api/auth/verify-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, otp })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Invalid verification code");
    currentAuth = {
      authenticated: true,
      email: data.email,
      role: data.role,
      expires_at: data.expires_at || null
    };
    applyAuthUIState();
    closeModal(document.getElementById("auth-modal-overlay"));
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
  currentAuth = { authenticated: false, email: null, role: "public", expires_at: null };
  applyAuthUIState();
}

// 3. Map Initialization
function initMap() {
  if (!window.L) {
    const mapBox = document.getElementById("leaflet-map");
    if (mapBox) {
      mapBox.innerHTML =
        "<p class='field-help'><strong>Offline map fallback:</strong> External map tiles unavailable.</p>" +
        "<p class='field-help'>West Bengal: Darakeswar (22.88°N, 87.78°E) • Damodar (22.72°N, 87.98°E)</p>" +
        "<p class='field-help'>Bihar: Kosi (25.41°N, 87.26°E) • Gandak (25.69°N, 85.21°E)</p>";
    }
    return;
  }
  leafletMap = L.map("leaflet-map").setView([24.2, 86.8], 6);

  osmStandardLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  });

  esriDarkLayer = L.layerGroup([
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 16,
      attribution: "Tiles &copy; Esri"
    }),
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 16
    })
  ]);

  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  (isDark ? esriDarkLayer : osmStandardLayer).addTo(leafletMap);

  L.control.layers({
    "OpenStreetMap": osmStandardLayer,
    "Dark Canvas": esriDarkLayer
  }, null, { position: "topright" }).addTo(leafletMap);
}

// 4. Populate Station Selectors & Simple River Picker Cards
function populateSelectWithStations(selectEl, includeAllOption = false, allLabel = "") {
  if (!selectEl) return;
  const prev = selectEl.value;
  selectEl.innerHTML = "";
  if (includeAllOption) {
    const optAll = document.createElement("option");
    optAll.value = allLabel === "all_value" ? "all" : "";
    optAll.textContent = allLabel === "all_value" ? t("advStationAll") : t("filterAllStations");
    selectEl.appendChild(optAll);
  }
  stationsData.forEach(st => {
    const opt = document.createElement("option");
    opt.value = st.id;
    opt.textContent = locStationName(st);
    selectEl.appendChild(opt);
  });
  if (prev && Array.from(selectEl.options).some(o => o.value === prev)) {
    selectEl.value = prev;
  } else if (!includeAllOption && currentStationId) {
    selectEl.value = currentStationId;
  }
}

function populateStationSelects() {
  if (!stationsData.length) return;
  populateSelectWithStations(document.getElementById("station-select"));
  populateSelectWithStations(document.getElementById("comp-station-select"));
  populateSelectWithStations(document.getElementById("sub-station-select"));
  populateSelectWithStations(document.getElementById("edit-sub-station"));
  populateSelectWithStations(document.getElementById("dir-filter-station"), true);
  populateSelectWithStations(document.getElementById("log-filter-station"), true);
  populateSelectWithStations(document.getElementById("adv-station-select"), true, "all_value");
  renderMultiStationCheckboxes();
}

function renderMultiStationCheckboxes() {
  const box = document.getElementById("multi-stations-checkboxes");
  if (!box || !stationsData.length) return;
  const prevChecked = new Set(
    Array.from(box.querySelectorAll('input[type="checkbox"]:checked')).map(el => el.value)
  );
  const hadInputs = box.querySelectorAll('input[type="checkbox"]').length > 0;
  box.innerHTML = "";

  stationsData.forEach(st => {
    const label = document.createElement("label");
    label.className = "multi-station-check-item";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = st.id;
    cb.checked = hadInputs ? prevChecked.has(st.id) : true;
    const span = document.createElement("span");
    const lvl = lastAlertLevelByStation[st.id] || "NORMAL";
    span.textContent = `${locRiverName(st.river)} (${lvl})`;
    label.append(cb, span);
    box.appendChild(label);
  });
}

function renderStationCardsList() {
  const listContainer = document.getElementById("stations-list-container");
  if (!listContainer || !stationsData.length) return;
  listContainer.innerHTML = "";

  stationsData.forEach((st) => {
    const currentLvl = lastAlertLevelByStation[st.id] || "NORMAL";
    const hasOverride = Boolean(lastOverrideByStation[st.id] || getActiveOverrideForStation(st.id, null));
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `station-pick-card${st.id === currentStationId ? " selected" : ""}`;

    const fullName = locStationName(st);
    const parts = fullName.split("—");
    const titlePart = (parts[0] || st.river).trim();
    const subPart = (parts[1] || `${st.district}, ${st.state}`).trim();

    const textCol = document.createElement("div");
    const nameDiv = document.createElement("div");
    nameDiv.className = "station-pick-name";
    nameDiv.textContent = titlePart;
    if (hasOverride) {
      const ovChip = document.createElement("span");
      ovChip.className = "override-chip";
      ovChip.textContent = t("mapPopupOverrideTag");
      nameDiv.appendChild(ovChip);
    }
    const subDiv = document.createElement("div");
    subDiv.className = "station-pick-sub";
    subDiv.textContent = subPart;
    textCol.append(nameDiv, subDiv);

    const badge = document.createElement("span");
    badge.className = "severity-tag severity-normal";
    badge.id = `card-badge-${st.id}`;
    applyBadgeStyle(badge, currentLvl);

    btn.append(textCol, badge);
    btn.addEventListener("click", () => selectStation(st.id));
    listContainer.appendChild(btn);
  });
}

function buildMarkerPopupHtml(st) {
  const lvl = lastAlertLevelByStation[st.id] || "NORMAL";
  const vilList = (st.villages || []).map(v => locVillageName(v)).join(", ");
  const isSel = st.id === currentStationId;
  const hasOverride = Boolean(lastOverrideByStation[st.id] || getActiveOverrideForStation(st.id, null));
  const selTag = isSel ? ` <small class="map-popup-selected">(${escapeHtml(t("mapPopupSelected"))})</small>` : "";
  const ovTag = hasOverride ? `<br><span class="override-chip">${escapeHtml(t("mapPopupOverrideTag"))}</span>` : "";

  return `
    <div class="map-popup-content">
      <strong>${escapeHtml(locStationName(st))}</strong>${selTag}<br>
      <b>${escapeHtml(t("mapPopupStatus"))}:</b> ${escapeHtml(formatLevelLabel(lvl))}${ovTag}<br>
      <b>${escapeHtml(t("mapPopupVillages"))}:</b> ${escapeHtml(vilList)}<br>
      <small class="map-popup-coords">${st.snapped_lat.toFixed(3)}°N, ${st.snapped_lon.toFixed(3)}°E • ${escapeHtml(t("modelNodeNote"))}</small><br>
      <button type="button" class="map-popup-link" onclick="window.selectStationFromMap('${escapeHtml(st.id)}')">${escapeHtml(t("viewGraphLink"))}</button>
    </div>
  `;
}

function refreshMapMarkersPresentation() {
  if (!stationsData.length) return;
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const selectedRingColor = isDark ? "#7CC0FF" : "#0B3D6E";
  const defaultBorderColor = isDark ? "#1B2028" : "#FFFFFF";

  stationsData.forEach(st => {
    const marker = mapMarkers[st.id];
    if (!marker) return;
    const lvl = lastAlertLevelByStation[st.id] || "NORMAL";
    const isSel = st.id === currentStationId;

    let color = "#10b981";
    if (lvl === "WATCH") color = "#f59e0b";
    else if (lvl === "WARNING") color = "#f97316";
    else if (lvl === "DANGER") color = "#ef4444";

    marker.setStyle({
      fillColor: color,
      radius: isSel ? 12 : 9,
      color: isSel ? selectedRingColor : defaultBorderColor,
      weight: isSel ? 3.5 : 2,
      fillOpacity: 0.92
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
  leafletMap.fitBounds(coords, { padding: [48, 48], maxZoom: 8 });
}

function zoomMapToSelectedStation() {
  if (!leafletMap || !currentStationId) return;
  const st = stationsData.find(s => s.id === currentStationId);
  if (st) {
    leafletMap.invalidateSize();
    leafletMap.setView([st.snapped_lat, st.snapped_lon], 9, { animate: false });
    requestAnimationFrame(() => {
      mapMarkers[st.id]?.openPopup();
    });
  }
}

async function loadStations() {
  try {
    const res = await fetch("/api/stations");
    const json = await res.json();
    stationsData = json.stations || [];
    if (stationsData.length > 0 && !currentStationId) {
      currentStationId = stationsData[0].id;
    }
    populateStationSelects();
    renderStationCardsList();

    if (window.L && leafletMap) {
      stationsData.forEach((st) => {
        const lat = st.snapped_lat;
        const lon = st.snapped_lon;
        const marker = L.circleMarker([lat, lon], {
          radius: 9,
          fillColor: "#10b981",
          color: "#ffffff",
          weight: 2,
          opacity: 1,
          fillOpacity: 0.92
        }).addTo(leafletMap);

        const placement = TOOLTIP_PLACEMENTS[st.id] || { direction: "top", offset: [0, -10] };
        marker.bindTooltip(locRiverName(st.river), {
          permanent: true,
          direction: placement.direction,
          offset: placement.offset,
          className: "map-river-label"
        });
        marker.bindPopup(buildMarkerPopupHtml(st), {
          autoPan: true,
          autoPanPaddingTopLeft: L.point(24, 96),
          autoPanPaddingBottomRight: L.point(24, 24),
          maxWidth: 280
        });
        marker.on("click", () => selectStation(st.id));
        mapMarkers[st.id] = marker;
      });
      refreshMapMarkersPresentation();
    }

    if (stationsData.length > 0) {
      updateComposerVillages();
      updateDirectoryVillages();
      refreshAllStationsOverview();
    }

    document.getElementById("comp-station-select")?.addEventListener("change", () => {
      updateComposerVillages();
      triggerAlertPreview();
    });
    document.getElementById("sub-station-select")?.addEventListener("change", updateDirectoryVillages);
  } catch (err) {
    console.error("Failed to load stations:", err);
  }
}

async function loadAdvisories() {
  try {
    const data = await apiFetchJson("/api/advisories");
    activeAdvisories = Array.isArray(data) ? data : (data.advisories || []);
    updateCommandStripChips();
    renderStationCardsList();
    if (lastForecastData) {
      updateAlertSummary(lastForecastData);
    }
    refreshMapMarkersPresentation();
  } catch (_e) {
    // Endpoint may not be loaded in standalone static test; fail silently
  }
}

function getActiveOverrideForStation(stationId, liveData = null) {
  if (liveData && liveData.operator_override) {
    return liveData.operator_override;
  }
  if (!stationId || !Array.isArray(activeAdvisories)) return null;
  const now = Date.now();
  return activeAdvisories.find(advItem => {
    const expRaw = advItem.expires_at || advItem.expires_at_utc;
    const expMs = expRaw ? Date.parse(expRaw) : Infinity;
    const isActive = (!advItem.status || advItem.status === "active") && (!Number.isFinite(expMs) || expMs > now);
    return isActive && (advItem.station_id === stationId || advItem.station_id === "all");
  }) || null;
}

async function refreshAllStationsOverview() {
  await Promise.all(
    stationsData.map(async (st) => {
      try {
        const res = await fetch(`/api/station/${st.id}/live`);
        if (!res.ok) return;
        const data = await res.json();
        const modelLvl = data.alert?.level || "NORMAL";
        const overrideObj = getActiveOverrideForStation(st.id, data);
        const effLvl = data.effective_level || overrideObj?.override_level || modelLvl;

        lastModelLevelByStation[st.id] = modelLvl;
        lastAlertLevelByStation[st.id] = effLvl;
        lastOverrideByStation[st.id] = Boolean(overrideObj);
        lastLiveSummaryByStation[st.id] = data;

        applyBadgeStyle(document.getElementById(`card-badge-${st.id}`), effLvl);
        updateMapMarker(st.id, effLvl);

        if (st.id === currentStationId && currentMode === "live") {
          updateAlertSummary(data);
          render3DayOutlook(data);
          renderHydrograph(data);
          renderActionIntelligence(data);
        }
      } catch (e) {
        console.warn(`Live status check failed for ${st.id}:`, e);
      }
    })
  );
  renderStationCardsList();
  renderMultiStationCheckboxes();
  updateCommandStripChips();
  loadForecastSnapshots();
}

window.selectStationFromMap = function(stationId) {
  selectStation(stationId);
  const graphDetails = document.getElementById("map-graph-details");
  if (graphDetails) {
    graphDetails.open = true;
  }
  setTimeout(() => {
    if (hydrographChart) hydrographChart.resize();
    document.getElementById("hydrograph-canvas")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, 140);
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

  const url = mode === "live"
    ? `/api/station/${stationId}/live`
    : `/api/station/${stationId}/replay?asof=${asofDate || "2021-08-01"}`;

  const netBanner = document.getElementById("network-fallback-banner");
  try {
    const res = await fetch(url);
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Forecast request failed");
    }
    const data = await res.json();
    const isOfflineCached = res.headers.get("X-JalSanket-Offline") === "1";
    if (netBanner) {
      if (isOfflineCached) {
        netBanner.style.display = "block";
        netBanner.textContent = "Offline or network fallback active: showing cached snapshot. Live updates will resume when connected.";
      } else {
        netBanner.style.display = "none";
        netBanner.textContent = "";
      }
    }
    const modelLvl = data.alert?.level || "NORMAL";
    const overrideObj = mode === "live" ? getActiveOverrideForStation(stationId, data) : null;
    const effLvl = mode === "live" ? (data.effective_level || overrideObj?.override_level || modelLvl) : modelLvl;

    if (mode === "live") {
      lastModelLevelByStation[stationId] = modelLvl;
      lastAlertLevelByStation[stationId] = effLvl;
      lastOverrideByStation[stationId] = Boolean(overrideObj);
      lastLiveSummaryByStation[stationId] = data;
    }

    updateAlertSummary(data);
    render3DayOutlook(data);
    renderHydrograph(data);
    renderActionIntelligence(data);

    if (mode === "replay" && data.top_peaks) {
      renderQuickPeaks(data.top_peaks);
    }
    if (mode === "live") {
      updateMapMarker(stationId, effLvl);
      renderStationCardsList();
      renderMultiStationCheckboxes();
    }
  } catch (err) {
    console.error("Failed to fetch forecast:", err);
    if (netBanner) {
      netBanner.style.display = "block";
      netBanner.textContent = "Offline or network fallback active: showing last available / bundled snapshot. Live updates will resume when connected.";
    }
    document.getElementById("asb-rationale-text").textContent = err.message;
  }
}

function applyBadgeStyle(badgeEl, level) {
  if (!badgeEl) return;
  const u = String(level || "NORMAL").toUpperCase();
  if (u === "DANGER") {
    badgeEl.className = "severity-tag severity-danger";
    badgeEl.textContent = t("sevDanger");
  } else if (u === "WARNING") {
    badgeEl.className = "severity-tag severity-warning";
    badgeEl.textContent = t("sevWarning");
  } else if (u === "WATCH") {
    badgeEl.className = "severity-tag severity-watch";
    badgeEl.textContent = t("sevWatch");
  } else {
    badgeEl.className = "severity-tag severity-normal";
    badgeEl.textContent = t("sevNormal");
  }
}

function render3DayOutlook(data) {
  const container = document.getElementById("outlook-3day-grid");
  if (!container) return;
  const th = data.thresholds || {};
  const watchTh = th.watch || 1000;
  const warnTh = th.warning || 2000;
  const dangerTh = th.danger || 3000;

  const mlList = data.mode === "live" ? (data.jalsanket_ml_3d_forecast || []) : (data.predictions_1_to_3d || []);
  const gfList = data.glofas_7d_forecast || [];
  const dayNames = data.mode === "replay"
    ? [t("replayDay1"), t("replayDay2"), t("replayDay3")]
    : [t("day1Label"), t("day2Label"), t("day3Label")];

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

    const titleDiv = document.createElement("div");
    titleDiv.className = "outlook-day-title";
    titleDiv.textContent = dayNames[i];
    if (dateStr) {
      const small = document.createElement("small");
      small.style.fontWeight = "400";
      small.style.color = "var(--color-text-secondary)";
      small.textContent = ` (${dateStr})`;
      titleDiv.appendChild(small);
    }

    const badge = document.createElement("span");
    applyBadgeStyle(badge, dayLvl);

    const metaDiv = document.createElement("div");
    metaDiv.className = "outlook-day-meta";
    metaDiv.textContent = `${rainLine}${t("flowLabel")}: ${Math.round(maxFlow)} m³/s`;

    card.append(titleDiv, badge, metaDiv);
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
      const endDt = feedStatus.archive_end_date || data.data_as_of || "2025-12-31";
      if (currentUiLang === "hi") {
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
      if (currentUiLang === "hi") {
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

  renderSourcesComparison(data);

  const confBox = document.getElementById("low-confidence-advisory");
  if (confBox) {
    const ca = data.confidence_advisory;
    const msg = ca?.advisory_note || ca?.advisory_text;
    if (ca && (ca.low_confidence || ca.p90_warning_advisory) && msg) {
      confBox.style.display = "block";
      confBox.textContent = msg;
    } else {
      confBox.style.display = "none";
      confBox.textContent = "";
    }
  }

  // Official Operator Advisory / Manual Flood Override Banner (Public & Operator)
  const alert = data.alert || {};
  const modelLevel = alert.level || "NORMAL";
  const overrideObj = data.mode === "live" ? getActiveOverrideForStation(data.station?.id, data) : null;
  const effectiveLevel = data.mode === "live"
    ? (data.effective_level || overrideObj?.override_level || modelLevel)
    : modelLevel;

  const advBanner = document.getElementById("operator-advisory-banner");
  const truthLine = document.getElementById("asb-model-truth-line");
  if (advBanner) {
    if (overrideObj) {
      advBanner.style.display = "block";
      const ovBadge = document.getElementById("oab-override-badge");
      if (ovBadge) {
        if (overrideObj.override_level) {
          ovBadge.style.display = "inline-block";
          applyBadgeStyle(ovBadge, overrideObj.override_level);
        } else {
          ovBadge.style.display = "none";
        }
      }
      document.getElementById("oab-headline").textContent = overrideObj.headline || "";
      document.getElementById("oab-message").textContent = overrideObj.message || "";
      const expRaw = overrideObj.expires_at || overrideObj.expires_at_utc;
      const expStr = expRaw ? formatUtcShort(expRaw) : "";
      document.getElementById("oab-expiry").textContent = expStr ? `Expires: ${expStr}` : "";
      const metaParts = [];
      if (overrideObj.source_reference) metaParts.push(overrideObj.source_reference);
      if (overrideObj.issued_by) metaParts.push(overrideObj.issued_by);
      document.getElementById("oab-meta").textContent = metaParts.join(" • ");
    } else {
      advBanner.style.display = "none";
    }
  }

  if (truthLine) {
    if (overrideObj && overrideObj.override_level && overrideObj.override_level !== modelLevel) {
      truthLine.style.display = "block";
      const peakVal = alert.peak_forecast_m3s ?? 0;
      truthLine.textContent = `${t("advModelOutputTruth")} ${formatLevelLabel(modelLevel)} (${peakVal} m³/s)`;
    } else {
      truthLine.style.display = "none";
      truthLine.textContent = "";
    }
  }

  const badge = document.getElementById("asb-level-badge");
  const cardBanner = document.getElementById("alert-summary-banner");
  const risingPill = document.getElementById("asb-rising-pill");

  cardBanner.className = "alert-summary-box";
  if (effectiveLevel === "DANGER") cardBanner.classList.add("alert-danger");
  else if (effectiveLevel === "WARNING") cardBanner.classList.add("alert-warning");
  else if (effectiveLevel === "WATCH") cardBanner.classList.add("alert-watch");

  applyBadgeStyle(badge, effectiveLevel);
  risingPill.style.display = alert.is_rising_fast ? "inline-block" : "none";

  document.getElementById("asb-station-title").textContent = locStationName(data.station);
  document.getElementById("asb-window-text").textContent = effectiveLevel === "NORMAL" ? "" : buildLocalizedWindowText(alert.expected_window);
  document.getElementById("asb-rationale-text").textContent = buildPlainExplanation(data);

  const tipsUl = document.getElementById("action-checklist-ul");
  if (tipsUl) {
    tipsUl.innerHTML = "";
    buildPlainTips(effectiveLevel).forEach(tip => {
      const li = document.createElement("li");
      li.textContent = tip;
      tipsUl.appendChild(li);
    });
  }

  applyBadgeStyle(document.getElementById(`card-badge-${data.station?.id}`), effectiveLevel);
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
    thBox.textContent = `${t("chartLegWatch")}: ${Math.round(th.watch)} m³/s • ${t("chartLegWarn")}: ${Math.round(th.warning)} m³/s • ${t("chartLegDanger")}: ${Math.round(th.danger)} m³/s`;
  }

  if (intel && pillsEl && crestEl) {
    pillsEl.innerHTML = `
      <span class="consensus-item">${escapeHtml(t("chartLegWatch"))}: <strong>${intel.tracks_above_watch}/${intel.ensemble_tracks_total}</strong></span>
      <span class="consensus-item">${escapeHtml(t("chartLegWarn"))}: <strong>${intel.tracks_above_warning}/${intel.ensemble_tracks_total}</strong></span>
      <span class="consensus-item">${escapeHtml(t("chartLegDanger"))}: <strong>${intel.tracks_above_danger}/${intel.ensemble_tracks_total}</strong></span>
    `;
    if (noteEl) {
      noteEl.textContent = currentUiLang === "hi"
        ? "4 मॉडल अनुमान ट्रैक (2 GloFAS + 2 जलसंकेत)"
        : (currentUiLang === "bn" ? "৪টি মডেল ট্র্যাক (২টি GloFAS + ২টি জলসংকেত)" : (intel.tracks_note || ""));
    }
    crestEl.textContent = intel.projected_peak_date
      ? `${t("projectedPeakLabel")} ${intel.projected_peak_m3s} m³/s (${intel.projected_peak_date})`
      : "";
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

// 6. Chart.js Hydrograph Rendering
function renderHydrograph(data) {
  const canvas = document.getElementById("hydrograph-canvas");
  if (!canvas || !window.Chart) return;
  const ctx = canvas.getContext("2d");

  const thresholds = data.thresholds || {};
  const watchTh = thresholds.watch || 0;
  const warningTh = thresholds.warning || 0;
  const dangerTh = thresholds.danger || 0;

  document.getElementById("leg-th-watch").textContent = `${t("chartLegWatch")}: ${watchTh.toFixed(0)} m³/s`;
  document.getElementById("leg-th-warning").textContent = `${t("chartLegWarn")}: ${warningTh.toFixed(0)} m³/s`;
  document.getElementById("leg-th-danger").textContent = `${t("chartLegDanger")}: ${dangerTh.toFixed(0)} m³/s`;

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
      label: t("chartLegMlBand"),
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
      hideFromLegend: true,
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
        label: t("chartLegGlofasBand"),
        data: glofasP75Values,
        borderColor: "rgba(148, 163, 184, 0.35)",
        borderWidth: 1,
        pointRadius: 0,
        fill: "+1",
        backgroundColor: "rgba(148, 163, 184, 0.14)",
        hideFromLegend: true,
        yAxisID: "y"
      },
      {
        label: "GloFAS p25",
        data: glofasP25Values,
        borderColor: "rgba(148, 163, 184, 0.35)",
        borderWidth: 1,
        pointRadius: 0,
        fill: false,
        hideFromLegend: true,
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
      hideFromLegend: true,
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
      hideFromLegend: true,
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
      hideFromLegend: true,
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
  const isMobile = window.innerWidth <= 600;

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
          labels: {
            color: tickColor,
            boxWidth: isMobile ? 10 : 20,
            padding: isMobile ? 6 : 10,
            font: { size: isMobile ? 10 : 11 },
            filter: (item, chartData) => {
              const ds = chartData.datasets[item.datasetIndex];
              return !ds?.hideFromLegend;
            }
          }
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
          ticks: { color: tickColor, maxTicksLimit: isMobile ? 6 : 10 }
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
function syncProviderSelectOptions(selectEl, providers) {
  if (!selectEl || !providers) return;
  const twilioReady = Boolean(providers.twilio?.ready);
  const msg91Ready = Boolean(providers.msg91?.ready);

  const mockOpt = selectEl.querySelector('option[value="mock"]');
  const twOpt = selectEl.querySelector('option[value="twilio"]');
  const m91Opt = selectEl.querySelector('option[value="msg91"]');

  if (mockOpt) mockOpt.textContent = t("optProvMock");
  if (twOpt) {
    twOpt.disabled = !twilioReady;
    twOpt.textContent = twilioReady ? t("optProvTwilio") : `${t("optProvTwilio")} ${t("provDisabledTag")}`;
  }
  if (m91Opt) {
    m91Opt.disabled = !msg91Ready;
    m91Opt.textContent = msg91Ready ? t("optProvMsg91") : `${t("optProvMsg91")} ${t("provDisabledTag")}`;
  }

  if ((selectEl.value === "twilio" && !twilioReady) || (selectEl.value === "msg91" && !msg91Ready)) {
    selectEl.value = "mock";
  }
}

async function loadProvidersStatus() {
  try {
    const res = await fetch("/api/providers/status");
    if (!res.ok) return;
    const data = await res.json();
    lastProvidersData = data;
    const providers = data.providers || {};

    syncProviderSelectOptions(document.getElementById("comp-provider-select"), providers);
    syncProviderSelectOptions(document.getElementById("multi-provider-select"), providers);
    updateLiveChannelWarning();

    const disabledHint = document.getElementById("provider-disabled-note");
    if (disabledHint) {
      const anyDisabled = !providers.twilio?.ready || !providers.msg91?.ready;
      disabledHint.style.display = anyDisabled ? "block" : "none";
      disabledHint.textContent = anyDisabled ? t("providerDisabledHint") : "";
    }

    const tbody = document.getElementById("provider-status-tbody");
    if (tbody) {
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
      addRow("Twilio (Live SMS)", providers.twilio?.ready ? armedLbl : offLbl, providers.twilio?.ready ? "status-text-ready" : "status-text-off");
      addRow("MSG91 (India DLT SMS)", providers.msg91?.ready ? armedLbl : offLbl, providers.msg91?.ready ? "status-text-ready" : "status-text-off");
    }
    updateCommandStripChips();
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
    [t("confirmLblSeverity"), String(severity || "").toUpperCase()],
    [t("confirmLblChannel"), channelLabel],
    [t("confirmLblRecipients"), recipientCountText],
    [t("confirmLblMessage"), messageText]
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
  openModal(modal, document.getElementById("btn-cancel-confirm"));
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
  const closeConfirm = () => closeModal(confirmModal);
  document.getElementById("btn-close-confirm-modal")?.addEventListener("click", closeConfirm);
  document.getElementById("btn-cancel-confirm")?.addEventListener("click", closeConfirm);
  document.getElementById("btn-confirm-send")?.addEventListener("click", async () => {
    const action = pendingConfirmAction;
    pendingConfirmAction = null;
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

  // Directory filters
  document.getElementById("dir-filter-q")?.addEventListener("input", () => {
    clearTimeout(dirFilterDebounceTimer);
    dirFilterDebounceTimer = setTimeout(loadSubscribers, 220);
  });
  ["dir-filter-station", "dir-filter-lang", "dir-filter-active"].forEach(id => {
    document.getElementById(id)?.addEventListener("change", loadSubscribers);
  });

  // Audit log filters
  document.getElementById("log-filter-q")?.addEventListener("input", () => {
    clearTimeout(logFilterDebounceTimer);
    logFilterDebounceTimer = setTimeout(loadAlertLogs, 220);
  });
  ["log-filter-station", "log-filter-level", "log-filter-status", "log-filter-provider", "log-filter-limit"].forEach(id => {
    document.getElementById(id)?.addEventListener("change", loadAlertLogs);
  });
}

function populateVillagesForStation(stationSelectEl, villageSelectEl) {
  if (!stationSelectEl || !villageSelectEl) return;
  const stId = stationSelectEl.value;
  const prevVal = villageSelectEl.value;
  const st = stationsData.find(s => s.id === stId);
  villageSelectEl.innerHTML = "";
  if (st && st.villages) {
    st.villages.forEach(v => {
      const opt = document.createElement("option");
      opt.value = v;
      opt.textContent = locVillageName(v);
      villageSelectEl.appendChild(opt);
    });
    if (prevVal && st.villages.includes(prevVal)) {
      villageSelectEl.value = prevVal;
    }
  }
}

function updateComposerVillages() {
  populateVillagesForStation(
    document.getElementById("comp-station-select"),
    document.getElementById("comp-village-select")
  );
}

function updateDirectoryVillages() {
  populateVillagesForStation(
    document.getElementById("sub-station-select"),
    document.getElementById("sub-village-select")
  );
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
    bodyBox.style.fontFamily = "var(--font-family-base)";
    bodyBox.setAttribute("lang", lang);

    updateSegmentMeter(data.segment_info);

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
    showInlineNotice(statusMsg, t("copiedNotice"), "success");
    setTimeout(() => { statusMsg.style.display = "none"; }, 4000);
  });
}

function playVoiceAlert() {
  const text = document.getElementById("composer-rendered-body").textContent.trim();
  const lang = document.getElementById("comp-lang-select").value;
  const voiceNote = document.getElementById("voice-fallback-note");

  if (!text || !speechSynth) {
    if (voiceNote) {
      voiceNote.textContent = t("voiceUnsupported");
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
      voiceNote.textContent = t("voiceNoNative").replace("{lang}", targetLang);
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
  const channelLabel = providerSel.options[providerSel.selectedIndex]?.text || provider;
  const messageText = document.getElementById("composer-rendered-body").textContent.trim();

  const executeSend = async () => {
    const statusMsg = document.getElementById("send-status-msg");
    try {
      const json = await apiFetchJson("/api/alerts/send", {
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

      if (json.success) {
        showInlineNotice(statusMsg, `${json.provider} — ${json.message_id} (${json.segments} ${t("segLabelPlural")})`, "success");
      } else {
        showInlineNotice(statusMsg, `${json.provider}: ${json.error}`, "danger");
      }
      setTimeout(() => { statusMsg.style.display = "none"; }, 6000);
      loadAlertLogs();
    } catch (err) {
      showInlineNotice(statusMsg, err.message, "danger");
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
  if (!currentAuth.authenticated || currentAuth.role !== "superadmin") return;
  try {
    const params = new URLSearchParams();
    const q = document.getElementById("dir-filter-q")?.value.trim();
    const st = document.getElementById("dir-filter-station")?.value;
    const lang = document.getElementById("dir-filter-lang")?.value;
    const activeVal = document.getElementById("dir-filter-active")?.value;

    if (q) params.set("q", q);
    if (st) params.set("station_id", st);
    if (lang) params.set("language", lang);
    if (activeVal === "true" || activeVal === "false") params.set("active", activeVal);

    const qs = params.toString();
    const data = await apiFetchJson(`/api/subscribers${qs ? `?${qs}` : ""}`);
    const tbody = document.getElementById("subscribers-tbody");
    if (!tbody) return;
    tbody.innerHTML = "";

    const subs = data.subscribers || [];
    cachedSubscribersList = subs;
    cachedSubscribersCount = subs.length;
    if (subs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7">-</td></tr>`;
      return;
    }

    subs.forEach(s => {
      const tr = document.createElement("tr");
      const isActive = s.active !== false;

      const tdName = document.createElement("td");
      tdName.setAttribute("data-label", t("colSubName"));
      tdName.textContent = s.name;

      const tdPhone = document.createElement("td");
      tdPhone.setAttribute("data-label", t("colSubPhone"));
      tdPhone.textContent = s.phone;

      const tdSt = document.createElement("td");
      tdSt.setAttribute("data-label", t("colSubStation"));
      tdSt.textContent = locStationName(s.station_id);

      const tdVil = document.createElement("td");
      tdVil.setAttribute("data-label", t("colSubVillage"));
      tdVil.textContent = locVillageName(s.village);

      const tdLang = document.createElement("td");
      tdLang.setAttribute("data-label", t("colSubLang"));
      tdLang.textContent = s.language;

      const tdStat = document.createElement("td");
      tdStat.setAttribute("data-label", t("colSubStatus"));
      const statBadge = document.createElement("span");
      statBadge.className = `severity-tag ${isActive ? "severity-normal" : "severity-watch"}`;
      statBadge.textContent = isActive ? t("statusActive") : t("statusPaused");
      tdStat.appendChild(statBadge);

      const tdAct = document.createElement("td");
      tdAct.setAttribute("data-label", t("colSubAction"));
      const actWrap = document.createElement("div");
      actWrap.className = "inline-confirm-wrap";

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn-gov-outline btn-gov-sm";
      editBtn.textContent = t("btnEditContact");
      editBtn.setAttribute("aria-label", `${t("btnEditContact")} ${s.name} (${s.phone})`);
      editBtn.addEventListener("click", () => openEditSubscriberModal(s));

      if (pendingDeleteSubId === s.id) {
        const confirmDelBtn = document.createElement("button");
        confirmDelBtn.type = "button";
        confirmDelBtn.className = "btn-gov-danger btn-gov-sm";
        confirmDelBtn.textContent = t("btnConfirmDelete");
        confirmDelBtn.setAttribute("aria-label", `${t("btnConfirmDelete")} ${s.name} (${s.phone})`);
        confirmDelBtn.addEventListener("click", () => deleteSubscriberConfirmed(s.id));

        const cancelDelBtn = document.createElement("button");
        cancelDelBtn.type = "button";
        cancelDelBtn.className = "btn-gov-outline btn-gov-sm";
        cancelDelBtn.textContent = t("btnCancel");
        cancelDelBtn.addEventListener("click", () => {
          pendingDeleteSubId = null;
          loadSubscribers();
        });
        actWrap.append(editBtn, confirmDelBtn, cancelDelBtn);
      } else {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn-gov-outline btn-gov-sm btn-danger-outline";
        delBtn.textContent = t("btnDeleteContact");
        delBtn.setAttribute("aria-label", `${t("btnDeleteContact")} ${s.name} (${s.phone})`);
        delBtn.addEventListener("click", () => {
          pendingDeleteSubId = s.id;
          loadSubscribers();
        });
        actWrap.append(editBtn, delBtn);
      }
      tdAct.appendChild(actWrap);

      tr.append(tdName, tdPhone, tdSt, tdVil, tdLang, tdStat, tdAct);
      tbody.appendChild(tr);
    });
  } catch (err) {
    console.warn("Failed to load subscribers:", err);
  }
}

async function deleteSubscriberConfirmed(subId) {
  const dirMsg = document.getElementById("directory-status-msg");
  try {
    await apiFetchJson(`/api/subscribers/${encodeURIComponent(subId)}`, { method: "DELETE" });
    pendingDeleteSubId = null;
    showInlineNotice(dirMsg, t("subDeletedMsg"), "success");
    loadSubscribers();
    loadTelemetrySummary();
  } catch (err) {
    pendingDeleteSubId = null;
    showInlineNotice(dirMsg, err.message, "danger");
    loadSubscribers();
  }
}

async function addSubscriber() {
  const name = document.getElementById("sub-name-input").value.trim();
  const phone = document.getElementById("sub-phone-input").value.trim();
  const station_id = document.getElementById("sub-station-select").value || document.getElementById("comp-station-select").value;
  const village = document.getElementById("sub-village-select").value || document.getElementById("comp-village-select").value;
  const language = document.getElementById("sub-lang-select").value;
  const dirMsg = document.getElementById("directory-status-msg");

  if (!name || !phone) {
    showInlineNotice(dirMsg, t("subValidationMsg"), "danger");
    return;
  }

  try {
    await apiFetchJson("/api/subscribers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, phone, station_id, village, language })
    });
    document.getElementById("sub-name-input").value = "";
    document.getElementById("sub-phone-input").value = "";
    showInlineNotice(dirMsg, t("subAddedMsg"), "success");
    loadSubscribers();
    loadTelemetrySummary();
  } catch (err) {
    showInlineNotice(dirMsg, err.message, "danger");
  }
}

function openEditSubscriberModal(sub) {
  const modal = document.getElementById("edit-subscriber-modal");
  if (!modal) return;
  document.getElementById("edit-sub-id").value = sub.id;
  document.getElementById("edit-sub-name").value = sub.name || "";
  document.getElementById("edit-sub-phone").value = sub.phone || "";
  const stSel = document.getElementById("edit-sub-station");
  const vilSel = document.getElementById("edit-sub-village");
  populateSelectWithStations(stSel);
  stSel.value = sub.station_id;
  populateVillagesForStation(stSel, vilSel);
  if (sub.village) vilSel.value = sub.village;
  document.getElementById("edit-sub-lang").value = sub.language || "hi";
  document.getElementById("edit-sub-role").value = sub.role_title || "";
  document.getElementById("edit-sub-active").checked = sub.active !== false;
  showInlineNotice(document.getElementById("edit-sub-status"), "");
  openModal(modal, document.getElementById("edit-sub-name"));
}

async function saveEditedSubscriber() {
  const subId = document.getElementById("edit-sub-id").value;
  const statusEl = document.getElementById("edit-sub-status");
  const payload = {
    name: document.getElementById("edit-sub-name").value.trim(),
    phone: document.getElementById("edit-sub-phone").value.trim(),
    station_id: document.getElementById("edit-sub-station").value,
    village: document.getElementById("edit-sub-village").value,
    language: document.getElementById("edit-sub-lang").value,
    role_title: document.getElementById("edit-sub-role").value.trim(),
    active: document.getElementById("edit-sub-active").checked
  };
  if (!payload.name || !payload.phone) {
    showInlineNotice(statusEl, t("subValidationMsg"), "danger");
    return;
  }

  try {
    await apiFetchJson(`/api/subscribers/${encodeURIComponent(subId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    closeModal(document.getElementById("edit-subscriber-modal"));
    showInlineNotice(document.getElementById("directory-status-msg"), t("subUpdatedMsg"), "success");
    loadSubscribers();
    loadTelemetrySummary();
  } catch (err) {
    showInlineNotice(statusEl, err.message, "danger");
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
  const dirMsg = document.getElementById("directory-status-msg");
  const statusMsg = document.getElementById("send-status-msg");

  const executeBroadcast = async () => {
    try {
      const json = await apiFetchJson("/api/alerts/broadcast", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ station_id, level, window: windowStr, provider })
      });
      const kind = json.succeeded > 0 ? "success" : "danger";
      const msg = `${json.provider}: ${json.succeeded}/${json.total_targeted}`;
      showInlineNotice(statusMsg, msg, kind);
      showInlineNotice(dirMsg, msg, kind);
      loadAlertLogs();
      loadTelemetrySummary();
    } catch (err) {
      showInlineNotice(dirMsg, err.message, "danger");
      showInlineNotice(statusMsg, err.message, "danger");
    }
  };

  if (provider === "twilio" || provider === "msg91") {
    const stationSubsCount = cachedSubscribersList.filter(s => s.station_id === station_id && s.active !== false).length || cachedSubscribersCount;
    openDispatchConfirmation({
      severity: level,
      channelLabel,
      recipientCountText: `${stationSubsCount}`,
      messageText,
      onConfirm: executeBroadcast
    });
  } else {
    await executeBroadcast();
  }
}

function getAuditLogFilterParams() {
  const params = new URLSearchParams();
  const st = document.getElementById("log-filter-station")?.value;
  const lvl = document.getElementById("log-filter-level")?.value;
  const statusVal = document.getElementById("log-filter-status")?.value;
  const prov = document.getElementById("log-filter-provider")?.value;
  const q = document.getElementById("log-filter-q")?.value.trim();
  const limit = document.getElementById("log-filter-limit")?.value || "15";

  if (st) params.set("station_id", st);
  if (lvl) params.set("level", lvl);
  if (statusVal) params.set("status", statusVal);
  if (prov) params.set("provider", prov);
  if (q) params.set("q", q);
  if (limit) params.set("limit", limit);
  return params;
}

async function loadAlertLogs() {
  try {
    const params = getAuditLogFilterParams();
    const json = await apiFetchJson(`/api/alerts/log?${params.toString()}`);
    const tbody = document.getElementById("alert-logs-tbody");
    if (!tbody) return;
    tbody.innerHTML = "";

    const logs = json.logs || [];
    const totalMatching = json.total_matching ?? json.count ?? logs.length;
    const summaryEl = document.getElementById("log-total-summary");
    if (summaryEl) {
      summaryEl.textContent = t("logCountSummary")
        .replace("{shown}", String(logs.length))
        .replace("{total}", String(totalMatching));
    }

    if (logs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="9">-</td></tr>`;
      return;
    }

    logs.forEach(log => {
      const tr = document.createElement("tr");
      const tsDisplay = formatUtcShort(log.timestamp);

      const tdId = document.createElement("td");
      tdId.setAttribute("data-label", t("colLogId"));
      const code = document.createElement("code");
      code.textContent = log.message_id;
      tdId.appendChild(code);

      const tdTs = document.createElement("td");
      tdTs.setAttribute("data-label", t("colLogTimeUtc"));
      tdTs.title = log.timestamp || "";
      tdTs.textContent = tsDisplay;

      const tdSt = document.createElement("td");
      tdSt.setAttribute("data-label", t("colLogStation"));
      tdSt.textContent = locStationName(log.station_id);

      const tdVil = document.createElement("td");
      tdVil.setAttribute("data-label", t("colLogVillage"));
      tdVil.textContent = `${locVillageName(log.village)} (${log.recipient})`;

      const tdLvl = document.createElement("td");
      tdLvl.setAttribute("data-label", t("colLogLevel"));
      const badge = document.createElement("span");
      const lvlKey = String(log.level || "watch").toLowerCase();
      badge.className = `severity-tag severity-${lvlKey}`;
      badge.textContent = lvlKey.toUpperCase();
      tdLvl.appendChild(badge);

      const tdLang = document.createElement("td");
      tdLang.setAttribute("data-label", t("colLogLang"));
      tdLang.textContent = log.language;

      const tdSeg = document.createElement("td");
      tdSeg.setAttribute("data-label", t("colLogLength"));
      tdSeg.textContent = `${log.segments} (${log.encoding})`;

      const tdMsg = document.createElement("td");
      tdMsg.setAttribute("data-label", t("colLogMessage"));
      tdMsg.className = "log-msg-cell";
      tdMsg.title = log.message;
      tdMsg.textContent = log.message;

      const tdStatus = document.createElement("td");
      tdStatus.setAttribute("data-label", t("colLogStatus"));
      const isFail = String(log.status || "").toUpperCase().includes("FAIL") || log.success === false;
      tdStatus.className = isFail ? "status-text-danger" : "status-text-ready";
      tdStatus.textContent = formatLogStatus(log.status);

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

    for (const [stId, st] of Object.entries(metricsData)) {
      const stName = locStationName(stId) || st.station_name;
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
          <td><strong>${escapeHtml(stName)}</strong></td>
          <td><code>${escapeHtml(hKey)}</code></td>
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

// 9. Prospective Forecast Snapshots (+ Operator CWC Gauge Verification) & Pilot Prep Sheet
async function loadForecastSnapshots() {
  const tbody = document.getElementById("snapshots-tbody");
  if (!tbody) return;
  const isAdmin = Boolean(currentAuth.authenticated && (currentAuth.role === "admin" || currentAuth.role === "superadmin"));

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
      tbody.innerHTML = `<tr><td colspan="7">${emptyMsg}</td></tr>`;
      return;
    }

    snaps.forEach(s => {
      const tr = document.createElement("tr");
      const jsStr = (s.jalsanket_3d || []).map(x => `${x.point_m3s}`).join(" / ");
      const glStr = (s.glofas_3d || []).map(x => `${x.median_m3s}`).join(" / ");

      const tdDate = document.createElement("td");
      tdDate.setAttribute("data-label", t("colSnapDate"));
      const codeDate = document.createElement("code");
      codeDate.textContent = s.issue_date;
      tdDate.appendChild(codeDate);

      const tdStation = document.createElement("td");
      tdStation.setAttribute("data-label", t("colSnapStation"));
      tdStation.textContent = locStationName(s.station_id) || s.station_name || s.station_id;

      const tdLvl = document.createElement("td");
      tdLvl.setAttribute("data-label", t("colSnapLevel"));
      const lvlBadge = document.createElement("span");
      applyBadgeStyle(lvlBadge, s.alert_level || "NORMAL");
      tdLvl.appendChild(lvlBadge);

      const tdJs = document.createElement("td");
      tdJs.setAttribute("data-label", t("colSnapJs3d"));
      const codeJs = document.createElement("code");
      codeJs.textContent = jsStr || "-";
      tdJs.appendChild(codeJs);

      const tdGl = document.createElement("td");
      tdGl.setAttribute("data-label", t("colSnapGlofas3d"));
      const codeGl = document.createElement("code");
      codeGl.textContent = glStr || "-";
      tdGl.appendChild(codeGl);

      const tdFeed = document.createElement("td");
      tdFeed.setAttribute("data-label", t("colSnapFeed"));
      tdFeed.textContent = formatFeedSource(s.feed_source);

      const tdGauge = document.createElement("td");
      tdGauge.setAttribute("data-label", t("colSnapGauge"));
      if (isAdmin && s.snapshot_id) {
        const wrap = document.createElement("div");
        wrap.className = "snapshot-verify-inline";

        const valInput = document.createElement("input");
        valInput.type = "number";
        valInput.min = "0";
        valInput.step = "0.1";
        valInput.className = "form-control snapshot-verify-input";
        valInput.placeholder = t("phGaugeM3s");
        valInput.setAttribute("aria-label", `${t("colSnapGauge")} ${s.issue_date} ${locStationName(s.station_id)}`);
        if (s.observed_cwc_gauge_m3s !== null && s.observed_cwc_gauge_m3s !== undefined) {
          valInput.value = s.observed_cwc_gauge_m3s;
        }

        const noteInput = document.createElement("input");
        noteInput.type = "text";
        noteInput.className = "form-control snapshot-note-input";
        noteInput.placeholder = t("phGaugeNote");
        noteInput.setAttribute("aria-label", `${t("phGaugeNote")} ${s.issue_date}`);
        if (s.verification_note) noteInput.value = s.verification_note;

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "btn-gov-outline btn-gov-sm";
        saveBtn.textContent = t("btnSaveGauge");
        saveBtn.addEventListener("click", () => saveSnapshotGaugeReading(s.snapshot_id, valInput.value, noteInput.value));

        wrap.append(valInput, noteInput, saveBtn);
        tdGauge.appendChild(wrap);

        if (s.observed_cwc_gauge_m3s !== null && s.observed_cwc_gauge_m3s !== undefined) {
          const verMeta = document.createElement("div");
          verMeta.className = "field-help";
          verMeta.textContent = `${t("gaugeVerifiedTag")}: ${s.observed_cwc_gauge_m3s} m³/s`;
          tdGauge.appendChild(verMeta);
        }
      } else if (s.observed_cwc_gauge_m3s !== null && s.observed_cwc_gauge_m3s !== undefined) {
        const txt = `${s.observed_cwc_gauge_m3s} m³/s${s.verification_note ? ` (${s.verification_note})` : ""}`;
        tdGauge.textContent = txt;
      } else {
        tdGauge.textContent = "—";
      }

      tr.append(tdDate, tdStation, tdLvl, tdJs, tdGl, tdFeed, tdGauge);
      tbody.appendChild(tr);
    });
  } catch (err) {
    console.warn("Failed to load forecast snapshots:", err);
  }
}

async function saveSnapshotGaugeReading(snapshotId, rawValue, noteValue) {
  const statusEl = document.getElementById("snapshots-status-msg");
  const numVal = Number(rawValue);
  if (rawValue === "" || !Number.isFinite(numVal) || numVal < 0) {
    showInlineNotice(statusEl, t("gaugeInvalidMsg"), "danger");
    return;
  }

  try {
    await apiFetchJson(`/api/admin/snapshots/${encodeURIComponent(snapshotId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        observed_cwc_gauge_m3s: numVal,
        verification_note: noteValue.trim() || null
      })
    });
    showInlineNotice(statusEl, t("gaugeSavedMsg"), "success");
    loadForecastSnapshots();
    loadTelemetrySummary();
  } catch (err) {
    showInlineNotice(statusEl, err.message, "danger");
  }
}

function setupPilotPrepSheet() {
  document.getElementById("btn-refresh-snapshots")?.addEventListener("click", loadForecastSnapshots);
  document.getElementById("btn-print-pilot-sheet")?.addEventListener("click", () => window.print());
  document.getElementById("btn-copy-pilot-sheet")?.addEventListener("click", () => {
    const stSel = document.getElementById("comp-station-select");
    const stText = stSel?.options[stSel.selectedIndex]?.text || "";
    const vilSel = document.getElementById("comp-village-select");
    const vil = vilSel?.options[vilSel.selectedIndex]?.text || vilSel?.value || "";
    const fallbackNote = t("sheetVerifyFallback");
    const shelter = document.getElementById("pilot-shelter-input")?.value.trim() || fallbackNote;
    const safeRoute = document.getElementById("pilot-saferoute-input")?.value.trim() || fallbackNote;
    const partner = document.getElementById("pilot-partner-input")?.value.trim() || fallbackNote;
    const fallback = document.getElementById("pilot-fallback-input")?.value.trim() || "";
    const smsText = document.getElementById("composer-rendered-body")?.textContent.trim() || "";

    const sheet = [
      t("sheetHeader"),
      `${t("sheetStation")}: ${stText}`,
      `${t("sheetVillage")}: ${vil}`,
      `${t("sheetShelter")}: ${shelter}`,
      `${t("sheetRoute")}: ${safeRoute}`,
      `${t("sheetPartner")}: ${partner}`,
      `${t("sheetFallback")}: ${fallback}`,
      `${t("sheetDraftAlert")}: ${smsText}`,
      t("sheetHelpline")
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

// ==============================================================================
// 10. ADMIN EXTRA POWERS (Command Strip, Advisories, Feed Refresh,
//     Multi-Station Broadcast, Audit Log Export/Purge, Telemetry Diagnostics)
// ==============================================================================
function setupAdminPowerControls() {
  // Command Strip Quick Actions
  document.getElementById("btn-cmd-refresh-feeds")?.addEventListener("click", () => forceRefreshFeeds(null));
  document.getElementById("btn-status-refresh-feed")?.addEventListener("click", () => forceRefreshFeeds(currentStationId));
  document.getElementById("btn-cmd-open-advisory")?.addEventListener("click", () => openAdvisoryModal());
  document.getElementById("btn-status-manage-advisory")?.addEventListener("click", () => openAdvisoryModal(currentStationId));
  document.getElementById("btn-cmd-multi-broadcast")?.addEventListener("click", () => {
    document.querySelector('[data-tab="composer-screen"]')?.click();
    const multiDetails = document.getElementById("multi-broadcast-details");
    if (multiDetails) {
      multiDetails.open = true;
      setTimeout(() => multiDetails.scrollIntoView({ behavior: "smooth", block: "start" }), 100);
    }
  });
  document.getElementById("btn-cmd-open-telemetry")?.addEventListener("click", openTelemetryModal);

  // Advisory Modal Controls
  const advModal = document.getElementById("advisory-modal-overlay");
  document.getElementById("btn-close-advisory-modal")?.addEventListener("click", () => closeModal(advModal));
  document.getElementById("btn-publish-advisory")?.addEventListener("click", publishAdvisory);
  document.getElementById("btn-refresh-advisories")?.addEventListener("click", refreshAdvisoryModalLists);

  // Edit Subscriber Modal Controls
  const editSubModal = document.getElementById("edit-subscriber-modal");
  document.getElementById("btn-close-edit-sub-modal")?.addEventListener("click", () => closeModal(editSubModal));
  document.getElementById("btn-cancel-edit-sub")?.addEventListener("click", () => closeModal(editSubModal));
  document.getElementById("btn-save-edit-sub")?.addEventListener("click", saveEditedSubscriber);
  document.getElementById("edit-sub-station")?.addEventListener("change", () => {
    populateVillagesForStation(
      document.getElementById("edit-sub-station"),
      document.getElementById("edit-sub-village")
    );
  });

  // Telemetry Modal Controls
  const teleModal = document.getElementById("telemetry-modal-overlay");
  document.getElementById("btn-close-telemetry-modal")?.addEventListener("click", () => closeModal(teleModal));
  document.getElementById("btn-refresh-telemetry")?.addEventListener("click", loadTelemetryIntoModal);

  // Multi-Station Broadcast Controls
  document.getElementById("btn-multi-dry-run")?.addEventListener("click", () => runMultiStationBroadcast(true));
  document.getElementById("btn-multi-dispatch")?.addEventListener("click", () => runMultiStationBroadcast(false));

  // Audit Log Export & Purge Controls
  document.getElementById("btn-export-logs-csv")?.addEventListener("click", () => exportAuditLogs("csv"));
  document.getElementById("btn-export-logs-json")?.addEventListener("click", () => exportAuditLogs("json"));
  document.getElementById("btn-clear-sim-logs")?.addEventListener("click", () => {
    document.getElementById("clear-logs-confirm-wrap").style.display = "inline-flex";
  });
  document.getElementById("btn-cancel-clear-logs")?.addEventListener("click", () => {
    document.getElementById("clear-logs-confirm-wrap").style.display = "none";
  });
  document.getElementById("btn-confirm-clear-logs")?.addEventListener("click", clearSimulatedAuditLogs);
}

function updateCommandStripChips(telemetry = null) {
  const feedChip = document.getElementById("cmd-feed-freshness");
  const smsChip = document.getElementById("cmd-sms-readiness");
  const ovChip = document.getElementById("cmd-override-count");

  if (ovChip) {
    const ovCount = telemetry?.counts?.active_advisories
      ?? telemetry?.counts?.active_overrides
      ?? activeAdvisories.length
      ?? 0;
    ovChip.textContent = `${t("cmdOverridesCount")} ${ovCount}`;
  }

  if (smsChip) {
    const providers = telemetry?.providers || lastProvidersData?.providers || {};
    const liveArmed = telemetry?.providers?.live_sms_armed
      ?? Boolean(providers.twilio?.ready || providers.msg91?.ready);
    smsChip.textContent = liveArmed ? t("cmdSmsArmed") : t("cmdSmsMockOnly");
  }

  if (feedChip) {
    const stationEntries = Object.values(lastLiveSummaryByStation);
    if (telemetry?.station_cache || telemetry?.stations) {
      const cacheList = Object.values(telemetry.station_cache || telemetry.stations || {});
      const liveN = cacheList.filter(c => c.flood_source === "live_api" || c.flood === "live_api" || c.feed_source === "live_api").length;
      feedChip.textContent = `${t("cmdFeedsOk")} ${liveN}/${cacheList.length || 4} Live`;
    } else if (stationEntries.length > 0) {
      const liveN = stationEntries.filter(d => d.open_meteo_status?.flood === "live_api").length;
      const cacheN = stationEntries.filter(d => d.open_meteo_status?.flood === "cache").length;
      feedChip.textContent = `${t("cmdFeedsOk")} ${liveN} Live / ${cacheN} Cache`;
    } else {
      feedChip.textContent = `${t("cmdFeedsOk")} ...`;
    }
  }
}

function showCommandToast(msg) {
  const toast = document.getElementById("operator-command-toast");
  if (!toast) return;
  toast.textContent = msg;
  toast.style.display = "block";
  setTimeout(() => {
    toast.style.display = "none";
  }, 6000);
}

async function forceRefreshFeeds(stationId = null) {
  const cmdBtn = document.getElementById("btn-cmd-refresh-feeds");
  const stBtn = document.getElementById("btn-status-refresh-feed");
  if (cmdBtn) cmdBtn.disabled = true;
  if (stBtn) stBtn.disabled = true;
  showCommandToast(t("cmdRefreshing"));

  try {
    const data = await apiFetchJson("/api/admin/feeds/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(stationId ? { station_id: stationId } : {})
    });
    const list = Array.isArray(data) ? data : (data.results || data.stations || []);
    const summary = list.map(r => `${locRiverName(r.station_id) || r.station_id}: ${formatFeedSource(r.flood_source || r.feed_mode)} (${r.latency_ms ?? "?"}ms)`).join(" • ");
    showCommandToast(summary || "Feeds refreshed.");

    await loadAdvisories();
    if (currentMode !== "live") {
      switchMode("live");
    }
    await refreshAllStationsOverview();
    if (currentStationId) {
      await loadStationForecast(currentStationId, "live");
    }
    await loadTelemetrySummary();
  } catch (err) {
    showCommandToast(err.message);
  } finally {
    if (cmdBtn) cmdBtn.disabled = false;
    if (stBtn) stBtn.disabled = false;
  }
}

async function openAdvisoryModal(defaultStationId = null) {
  const modal = document.getElementById("advisory-modal-overlay");
  const stSel = document.getElementById("adv-station-select");
  if (stSel && defaultStationId) {
    stSel.value = defaultStationId;
  }
  showInlineNotice(document.getElementById("advisory-modal-status"), "");
  openModal(modal, document.getElementById("adv-headline-input"));
  await refreshAdvisoryModalLists();
}

async function refreshAdvisoryModalLists() {
  const activeBox = document.getElementById("advisory-active-list");
  const histTbody = document.getElementById("advisory-history-tbody");

  try {
    const activeData = await apiFetchJson("/api/advisories");
    activeAdvisories = Array.isArray(activeData) ? activeData : (activeData.advisories || []);
    if (activeBox) {
      activeBox.innerHTML = "";
      if (activeAdvisories.length === 0) {
        const p = document.createElement("p");
        p.className = "field-help";
        p.textContent = t("advEmptyActive");
        activeBox.appendChild(p);
      } else {
        activeAdvisories.forEach(adv => {
          const item = document.createElement("div");
          item.className = "advisory-list-item";
          const left = document.createElement("div");
          const title = document.createElement("strong");
          title.textContent = `${adv.station_id === "all" ? t("advStationAll") : locStationName(adv.station_id)} — ${adv.headline}`;
          const meta = document.createElement("div");
          meta.className = "field-help";
          meta.textContent = `${adv.override_level || "Banner only"} • ${adv.source_reference || "-"} • ${adv.issued_by || ""}`;
          left.append(title, meta);

          const clrBtn = document.createElement("button");
          clrBtn.type = "button";
          clrBtn.className = "btn-gov-outline btn-gov-sm btn-danger-outline";
          clrBtn.textContent = t("btnClearAdvisory");
          clrBtn.addEventListener("click", () => clearAdvisoryForStation(adv.station_id));

          item.append(left, clrBtn);
          activeBox.appendChild(item);
        });
      }
    }

    if (histTbody && currentAuth.authenticated && (currentAuth.role === "admin" || currentAuth.role === "superadmin")) {
      const histData = await apiFetchJson("/api/admin/advisories/history");
      const historyList = Array.isArray(histData) ? histData : (histData.history || histData.advisories || []);
      histTbody.innerHTML = "";
      if (historyList.length === 0) {
        histTbody.innerHTML = `<tr><td colspan="5">${escapeHtml(t("advEmptyHistory"))}</td></tr>`;
      } else {
        historyList.forEach(h => {
          const tr = document.createElement("tr");
          const tdSt = document.createElement("td");
          tdSt.textContent = h.station_id === "all" ? t("advStationAll") : locStationName(h.station_id);
          const tdLvl = document.createElement("td");
          tdLvl.textContent = h.override_level || "—";
          const tdHead = document.createElement("td");
          tdHead.textContent = h.headline || "";
          const tdState = document.createElement("td");
          tdState.textContent = h.status || "active";
          const tdIss = document.createElement("td");
          tdIss.textContent = `${h.issued_by || "-"} (${formatUtcShort(h.issued_at_utc || h.created_at)})`;
          tr.append(tdSt, tdLvl, tdHead, tdState, tdIss);
          histTbody.appendChild(tr);
        });
      }
    }
    updateCommandStripChips();
  } catch (err) {
    showInlineNotice(document.getElementById("advisory-modal-status"), err.message, "danger");
  }
}

async function publishAdvisory() {
  const statusEl = document.getElementById("advisory-modal-status");
  const station_id = document.getElementById("adv-station-select").value;
  const override_level = document.getElementById("adv-level-select").value || null;
  const headline = document.getElementById("adv-headline-input").value.trim();
  const message = document.getElementById("adv-message-input").value.trim();
  const source_reference = document.getElementById("adv-source-input").value.trim() || null;
  const expires_in_hours = Math.min(168, Math.max(1, Number(document.getElementById("adv-expiry-input").value) || 24));

  if (!headline || !message) {
    showInlineNotice(statusEl, t("advValidationError"), "danger");
    return;
  }

  try {
    await apiFetchJson("/api/admin/advisories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        station_id,
        override_level,
        headline,
        message,
        source_reference,
        expires_in_hours
      })
    });
    document.getElementById("adv-headline-input").value = "";
    document.getElementById("adv-message-input").value = "";
    showInlineNotice(statusEl, t("advIssuedSuccess"), "success");
    await refreshAdvisoryModalLists();
    if (currentMode !== "live") {
      switchMode("live");
    }
    await refreshAllStationsOverview();
    if (currentStationId) {
      await loadStationForecast(currentStationId, "live");
    }
    await loadTelemetrySummary();
  } catch (err) {
    showInlineNotice(statusEl, err.message, "danger");
  }
}

async function clearAdvisoryForStation(stationId) {
  const statusEl = document.getElementById("advisory-modal-status");
  try {
    await apiFetchJson(`/api/admin/advisories/${encodeURIComponent(stationId)}`, { method: "DELETE" });
    showInlineNotice(statusEl, t("advClearedSuccess"), "success");
    await refreshAdvisoryModalLists();
    await refreshAllStationsOverview();
    if (currentStationId && currentMode === "live") {
      await loadStationForecast(currentStationId, "live");
    }
    await loadTelemetrySummary();
  } catch (err) {
    showInlineNotice(statusEl, err.message, "danger");
  }
}

async function runMultiStationBroadcast(dryRun) {
  const checkedIds = Array.from(
    document.querySelectorAll('#multi-stations-checkboxes input[type="checkbox"]:checked')
  ).map(el => el.value);
  const min_level = document.getElementById("multi-min-level-select").value;
  const level_override = document.getElementById("multi-level-override-select").value || null;
  const windowStr = document.getElementById("multi-window-select").value;
  const providerSel = document.getElementById("multi-provider-select");
  const provider = providerSel.value;
  const channelLabel = providerSel.options[providerSel.selectedIndex]?.text || provider;

  const previewBox = document.getElementById("multi-broadcast-preview");
  const statusBox = document.getElementById("multi-broadcast-status");

  const payload = {
    station_ids: checkedIds.length > 0 ? checkedIds : null,
    min_level,
    level_override,
    window: windowStr,
    provider,
    dry_run: dryRun
  };

  const execute = async (isDry) => {
    try {
      const resData = await apiFetchJson("/api/admin/alerts/broadcast-multi", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, dry_run: isDry })
      });

      const rawQual = resData.qualifying_stations || resData.matching_stations || resData.stations || [];
      const qualifying = Array.isArray(rawQual) ? rawQual : Object.values(rawQual);
      const rawSkip = resData.skipped_stations || [];
      const skipped = Array.isArray(rawSkip) ? rawSkip : Object.values(rawSkip);
      const totalTargeted = resData.total_targeted ?? resData.targeted_count ?? 0;

      if (previewBox) {
        previewBox.style.display = "block";
        previewBox.innerHTML = "";
        const h = document.createElement("strong");
        h.textContent = `${t("dryRunHeading")} — ${t("dryRunTotalTargeted")} ${totalTargeted}`;
        previewBox.appendChild(h);

        if (qualifying.length > 0) {
          const pQual = document.createElement("p");
          pQual.className = "field-help";
          pQual.style.marginTop = "4px";
          pQual.textContent = `${t("dryRunQualifying")} ${qualifying.map(q => {
            if (typeof q === "string") return locStationName(q);
            const id = q.station_id || q.id;
            const lvl = q.effective_level || q.level || "";
            const cnt = q.targeted_count ?? q.recipient_count ?? q.count ?? "";
            return `${locStationName(id)}${lvl ? ` [${lvl}]` : ""}${cnt !== "" ? ` (${cnt})` : ""}`;
          }).join(" | ")}`;
          previewBox.appendChild(pQual);
        } else {
          const pNone = document.createElement("p");
          pNone.className = "field-help";
          pNone.style.marginTop = "4px";
          pNone.textContent = t("dryRunNoneMatched");
          previewBox.appendChild(pNone);
        }

        if (skipped.length > 0) {
          const pSkip = document.createElement("p");
          pSkip.className = "field-help";
          pSkip.style.marginTop = "2px";
          pSkip.textContent = `${t("dryRunSkipped")} ${skipped.map(s => (typeof s === "string" ? locStationName(s) : locStationName(s.station_id || s.id))).join(", ")}`;
          previewBox.appendChild(pSkip);
        }
      }

      if (!isDry) {
        const succeeded = resData.succeeded ?? 0;
        const failed = resData.failed ?? 0;
        showInlineNotice(
          statusBox,
          `${resData.provider || provider}: ${succeeded}/${totalTargeted} (${failed} failed)`,
          succeeded > 0 ? "success" : "warning"
        );
        loadAlertLogs();
        loadTelemetrySummary();
      } else {
        showInlineNotice(statusBox, "");
      }
      return resData;
    } catch (err) {
      showInlineNotice(statusBox, err.message, "danger");
      return null;
    }
  };

  if (dryRun) {
    await execute(true);
    return;
  }

  // Always run dry-run preflight before asking confirmation for live/multi dispatch
  const preflight = await execute(true);
  if (!preflight) return;
  const targeted = preflight.total_targeted ?? preflight.targeted_count ?? 0;
  openDispatchConfirmation({
    severity: level_override || min_level,
    channelLabel,
    recipientCountText: `${targeted}`,
    messageText: `${t("multiBroadcastSummary")} (${min_level}) — ${channelLabel}`,
    onConfirm: async () => { await execute(false); }
  });
}

async function exportAuditLogs(format) {
  const statusEl = document.getElementById("log-admin-status");
  try {
    const params = getAuditLogFilterParams();
    params.delete("limit");
    params.set("format", format);
    const res = await fetch(`/api/admin/alerts/export?${params.toString()}`);
    if (!res.ok) {
      if (res.status === 401) {
        currentAuth = { authenticated: false, email: null, role: "public", expires_at: null };
        applyAuthUIState();
        throw new Error(t("authSessionExpired"));
      }
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Export failed (${res.status})`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `jalsanket_alert_logs.${format}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showInlineNotice(statusEl, "");
  } catch (err) {
    showInlineNotice(statusEl, err.message, "danger");
  }
}

async function clearSimulatedAuditLogs() {
  const statusEl = document.getElementById("log-admin-status");
  const confirmWrap = document.getElementById("clear-logs-confirm-wrap");
  try {
    const data = await apiFetchJson("/api/admin/alerts/log?scope=simulated", { method: "DELETE" });
    if (confirmWrap) confirmWrap.style.display = "none";
    const cleared = data.deleted_count ?? data.deleted ?? data.cleared ?? "";
    showInlineNotice(statusEl, `${t("logsClearedMsg")}${cleared !== "" ? ` (${cleared})` : ""}`, "success");
    loadAlertLogs();
    loadTelemetrySummary();
  } catch (err) {
    if (confirmWrap) confirmWrap.style.display = "none";
    showInlineNotice(statusEl, err.message, "danger");
  }
}

async function loadTelemetrySummary() {
  if (!currentAuth.authenticated || (currentAuth.role !== "admin" && currentAuth.role !== "superadmin")) return null;
  try {
    const data = await apiFetchJson("/api/admin/telemetry");
    updateCommandStripChips(data);
    return data;
  } catch (_e) {
    return null;
  }
}

async function openTelemetryModal() {
  const modal = document.getElementById("telemetry-modal-overlay");
  openModal(modal, document.getElementById("btn-refresh-telemetry"));
  await loadTelemetryIntoModal();
}

async function loadTelemetryIntoModal() {
  const body = document.getElementById("telemetry-modal-body");
  if (!body) return;
  body.innerHTML = `<p class="field-help">...</p>`;
  try {
    const data = await apiFetchJson("/api/admin/telemetry");
    updateCommandStripChips(data);
    body.innerHTML = "";

    // 1. Operational Counts KPIs
    const counts = data.counts || {};
    const countsSec = document.createElement("div");
    countsSec.className = "modal-section-block";
    countsSec.style.borderTop = "none";
    countsSec.style.paddingTop = "0";
    const countsTitle = document.createElement("h4");
    countsTitle.className = "modal-section-title";
    countsTitle.textContent = t("teleCounts");
    const countsGrid = document.createElement("div");
    countsGrid.className = "telemetry-grid";
    Object.entries(counts).forEach(([k, v]) => {
      const kpi = document.createElement("div");
      kpi.className = "telemetry-kpi";
      const lbl = document.createElement("div");
      lbl.className = "telemetry-kpi-lbl";
      lbl.textContent = k.replace(/_/g, " ");
      const val = document.createElement("div");
      val.className = "telemetry-kpi-val";
      val.textContent = typeof v === "object" && v !== null ? JSON.stringify(v) : String(v ?? "-");
      kpi.append(lbl, val);
      countsGrid.appendChild(kpi);
    });
    countsSec.append(countsTitle, countsGrid);
    body.appendChild(countsSec);

    // 2. Per-station Cache State
    const cacheMap = data.station_cache || data.stations || {};
    const cacheEntries = Array.isArray(cacheMap)
      ? cacheMap.map(item => [item.station_id || item.id, item])
      : Object.entries(cacheMap);
    if (cacheEntries.length > 0) {
      const cacheSec = document.createElement("div");
      cacheSec.className = "modal-section-block";
      const cacheTitle = document.createElement("h4");
      cacheTitle.className = "modal-section-title";
      cacheTitle.textContent = t("teleStationCache");
      const scroll = document.createElement("div");
      scroll.className = "table-scroll";
      const tbl = document.createElement("table");
      tbl.className = "gov-table";
      tbl.innerHTML = `
        <thead>
          <tr>
            <th>${escapeHtml(t("colSnapStation"))}</th>
            <th>Flood / Rain</th>
            <th>Age (min)</th>
            <th>TTL (s)</th>
            <th>Error</th>
          </tr>
        </thead>
      `;
      const tb = document.createElement("tbody");
      cacheEntries.forEach(([stId, info]) => {
        const tr = document.createElement("tr");
        const tdS = document.createElement("td");
        tdS.textContent = locStationName(stId);
        const tdSrc = document.createElement("td");
        tdSrc.textContent = `${info.flood_source || info.flood || "-"} / ${info.rain_source || info.rain || "-"}`;
        const tdAge = document.createElement("td");
        tdAge.textContent = info.cache_age_minutes ?? info.flood_cache_age_min ?? "-";
        const tdTtl = document.createElement("td");
        tdTtl.textContent = info.ttl_remaining_seconds ?? "-";
        const tdErr = document.createElement("td");
        tdErr.textContent = info.last_error || info.error || "—";
        tr.append(tdS, tdSrc, tdAge, tdTtl, tdErr);
        tb.appendChild(tr);
      });
      tbl.appendChild(tb);
      scroll.appendChild(tbl);
      cacheSec.append(cacheTitle, scroll);
      body.appendChild(cacheSec);
    }

    // 3. Providers & Auth Posture
    const provSec = document.createElement("div");
    provSec.className = "modal-section-block";
    const provTitle = document.createElement("h4");
    provTitle.className = "modal-section-title";
    provTitle.textContent = `${t("teleProviders")} & ${t("teleAuthPosture")}`;
    const postGrid = document.createElement("div");
    postGrid.className = "telemetry-grid";

    const providers = data.providers || {};
    Object.entries(providers).forEach(([k, v]) => {
      const kpi = document.createElement("div");
      kpi.className = "telemetry-kpi";
      const lbl = document.createElement("div");
      lbl.className = "telemetry-kpi-lbl";
      lbl.textContent = `provider: ${k}`;
      const val = document.createElement("div");
      val.className = "telemetry-kpi-val";
      val.textContent = typeof v === "object" && v !== null
        ? (v.ready ? "Ready" : "Disabled")
        : String(v);
      kpi.append(lbl, val);
      postGrid.appendChild(kpi);
    });

    const authInfo = data.auth || data.auth_posture || {};
    Object.entries(authInfo).forEach(([k, v]) => {
      const kpi = document.createElement("div");
      kpi.className = "telemetry-kpi";
      const lbl = document.createElement("div");
      lbl.className = "telemetry-kpi-lbl";
      lbl.textContent = k.replace(/_/g, " ");
      const val = document.createElement("div");
      val.className = "telemetry-kpi-val";
      val.textContent = String(v ?? "-");
      kpi.append(lbl, val);
      postGrid.appendChild(kpi);
    });

    provSec.append(provTitle, postGrid);
    body.appendChild(provSec);
  } catch (err) {
    body.innerHTML = "";
    const errDiv = document.createElement("div");
    errDiv.className = "gov-notice gov-notice-danger";
    errDiv.textContent = err.message;
    body.appendChild(errDiv);
  }
}

// ==============================================================================
// 11. Unified v3+ Modules: PWA, Sources Side-by-Side, Learn, Track Record, Drafts & Governance
// ==============================================================================
function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js").catch(() => null);
}

function renderSourcesComparison(data) {
  const grid = document.getElementById("sources-side-grid");
  const banner = document.getElementById("sources-disagreement-banner");
  if (!grid) return;

  const sc = data?.sources_comparison;
  if (!sc) {
    grid.innerHTML = `<div class="source-compare-card"><span class="field-help">-</span></div>`;
    if (banner) banner.style.display = "none";
    return;
  }

  if (banner) {
    if (sc.sources_disagree && sc.comparison_note) {
      banner.style.display = "block";
      banner.textContent = sc.comparison_note;
    } else if (sc.comparison_note && data.mode === "replay") {
      banner.style.display = "block";
      banner.textContent = sc.comparison_note;
    } else {
      banner.style.display = "none";
    }
  }

  const js = sc.jalsanket || {};
  const gl = sc.glofas || {};
  const off = sc.official_portals || {};
  const cards = [
    {
      title: "JalSanket 1–3d ML",
      badge: js.level || "NORMAL",
      lines: [
        `Peak: ${js.peak_m3s ?? "-"} m³/s`,
        `Upper p90: ${js.peak_p90_m3s ?? "-"} m³/s`,
        js.disclaimer || "Modelled causal ML forecast",
      ],
    },
    {
      title: "Copernicus GloFAS v4",
      badge: gl.level || "NORMAL",
      lines: [
        `Median peak: ${gl.peak_median_m3s ?? "-"} m³/s`,
        `Range: [${gl.p25_m3s ?? "-"} – ${gl.p75_m3s ?? "-"}]`,
        gl.source || "Open-Meteo Flood API",
      ],
    },
    {
      title: "Official CWC / State",
      badge: null,
      lines: [
        off.cwc_portal || "CWC Flood Forecast",
        off.state_agency || "State WRD / FMISC",
        `Helpline: ${off.emergency_helpline || "112"}`,
      ],
    },
  ];

  grid.innerHTML = "";
  cards.forEach(c => {
    const card = document.createElement("div");
    card.className = "source-compare-card";
    const h3 = document.createElement("h3");
    h3.textContent = c.title;
    card.appendChild(h3);
    if (c.badge) {
      const b = document.createElement("span");
      applyBadgeStyle(b, c.badge);
      card.appendChild(b);
    }
    c.lines.forEach(line => {
      const p = document.createElement("div");
      p.className = "field-help";
      p.textContent = line;
      card.appendChild(p);
    });
    grid.appendChild(card);
  });
}

function setupLearnTab() {
  const container = document.getElementById("learn-cards-container");
  const searchEl = document.getElementById("learn-search-input");
  const printBtn = document.getElementById("btn-print-learn");
  if (!container) return;

  const renderCards = () => {
    const cards = Array.isArray(window.JALSANKET_LEARN_CARDS) ? window.JALSANKET_LEARN_CARDS : [];
    const q = (searchEl?.value || "").trim().toLowerCase();
    const filtered = cards.filter(c => {
      const loc = c[currentUiLang] || c.en || {};
      if (!q) return true;
      const hay = `${loc.title || ""} ${loc.body || ""} ${(loc.bullets || []).join(" ")} ${c.sourceLabel || ""} ${c.category || ""}`.toLowerCase();
      return hay.includes(q);
    });
    container.innerHTML = "";
    if (!filtered.length) {
      container.innerHTML = `<div class="gov-panel"><span class="field-help">No matching guides found.</span></div>`;
      return;
    }
    filtered.forEach(c => {
      const loc = c[currentUiLang] || c.en || {};
      const card = document.createElement("article");
      card.className = "learn-card";
      const h3 = document.createElement("h3");
      h3.textContent = loc.title || "";
      const sum = document.createElement("p");
      sum.className = "text-sm";
      sum.textContent = loc.body || "";
      card.append(h3, sum);
      if (Array.isArray(loc.bullets) && loc.bullets.length) {
        const ul = document.createElement("ul");
        ul.style.paddingLeft = "18px";
        ul.style.margin = "0";
        loc.bullets.forEach(b => {
          const li = document.createElement("li");
          li.className = "text-sm";
          li.textContent = b;
          ul.appendChild(li);
        });
        card.appendChild(ul);
      }
      const meta = document.createElement("div");
      meta.className = "learn-card-meta";
      meta.textContent = `${c.sourceLabel || "NDMA / CWC / IMD"} • ${c.lastChecked || ""}`;
      card.appendChild(meta);
      container.appendChild(card);
    });
  };

  window._renderLearnCards = renderCards;
  renderCards();
  searchEl?.addEventListener("input", renderCards);
  printBtn?.addEventListener("click", () => window.print());
}

async function loadClaimsSummary() {
  const box = document.getElementById("claims-summary-box");
  if (!box) return;
  try {
    const data = await apiFetchJson("/api/claims");
    box.innerHTML = "";
    const strong = document.createElement("strong");
    strong.textContent = "Verified Summary: ";
    const span = document.createElement("span");
    span.textContent = `${data.evaluation_window || ""} — ${data.positioning || ""}`;
    box.append(strong, span);
  } catch (_e) {
    // Keep fallback text
  }
}

async function loadTrackRecord() {
  const noteEl = document.getElementById("track-record-note");
  const tbody = document.getElementById("track-record-tbody");
  const splitEl = document.getElementById("track-record-split-cards");
  if (!tbody) return;

  try {
    const data = await apiFetchJson("/api/verification/track-record");
    if (noteEl) noteEl.textContent = data.note || "";
    if (splitEl) {
      splitEl.innerHTML = "";
      const cards = [
        ["Physical CWC Gauge Samples", String(data.physical_observed_count ?? 0)],
        ["GloFAS Reanalysis Samples", String(data.glofas_reanalysis_count ?? 0)],
        ["Total Scored Predictions", String(data.total_scored_predictions ?? 0)],
      ];
      cards.forEach(([lblText, valText]) => {
        const kpi = document.createElement("div");
        kpi.className = "telemetry-kpi";
        const lbl = document.createElement("div");
        lbl.className = "telemetry-kpi-lbl";
        lbl.textContent = lblText;
        const val = document.createElement("div");
        val.className = "telemetry-kpi-val";
        val.textContent = valText;
        kpi.append(lbl, val);
        splitEl.appendChild(kpi);
      });
    }

    tbody.innerHTML = "";
    const baselines = data.baselines || {};
    Object.entries(baselines).forEach(([src, stats]) => {
      const tr = document.createElement("tr");
      const cols = [
        src,
        String(stats.scored_forecasts ?? 0),
        String(stats.watch_hits ?? 0),
        String(stats.watch_misses ?? 0),
        String(stats.watch_false_alarms ?? 0),
        stats.watch_hit_rate != null ? `${Math.round(stats.watch_hit_rate * 100)}%` : "-",
        stats.mean_lead_days != null ? String(stats.mean_lead_days) : "-",
        stats.mae_m3s != null ? String(stats.mae_m3s) : "-",
      ];
      cols.forEach(val => {
        const td = document.createElement("td");
        td.textContent = val;
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
  } catch (_e) {
    if (noteEl) noteEl.textContent = "Track record unavailable offline.";
  }
}

async function loadDraftsList() {
  const box = document.getElementById("drill-drafts");
  if (!box || !currentAuth.authenticated) return;
  try {
    const data = await apiFetchJson("/api/alerts/drafts");
    const drafts = data.drafts || [];
    box.innerHTML = "";
    if (!drafts.length) {
      box.innerHTML = `<p class="field-help" style="margin-top:8px;">No drafts created yet.</p>`;
      return;
    }
    drafts.slice(0, 8).forEach(d => {
      const card = document.createElement("div");
      card.className = "advisory-list-item";
      const left = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = `${d.draft_id} • ${d.station_id} (${d.village}) [${d.level.toUpperCase()}]`;
      const meta = document.createElement("div");
      meta.className = "field-help";
      meta.textContent = `Status: ${d.status} • Approvals: ${(d.approvers || []).length}/${d.approvals_required} • By: ${d.created_by}`;
      left.append(title, meta);
      const right = document.createElement("div");
      right.style.display = "flex";
      right.style.gap = "6px";
      if (d.status === "PENDING_APPROVAL" && d.created_by !== currentAuth.email) {
        const appBtn = document.createElement("button");
        appBtn.type = "button";
        appBtn.className = "btn-gov-primary btn-gov-sm";
        appBtn.textContent = "Approve";
        appBtn.addEventListener("click", async () => {
          try {
            await apiFetchJson(`/api/alerts/drafts/${d.draft_id}/approve`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ reason: "Verified forecast sources & local copy" }),
            });
            loadDraftsList();
          } catch (err) {
            showInlineNotice(document.getElementById("drill-status"), err.message, "danger");
          }
        });
        right.appendChild(appBtn);
      }
      card.append(left, right);
      box.appendChild(card);
    });
  } catch (_e) {
    // ignore
  }
}

function setupUnifiedV3Controls() {
  // Compact Manage dropdown in Operator Command Bar
  const manageBtn = document.getElementById("btn-cmd-manage-menu");
  const popover = document.getElementById("cmd-manage-popover");
  if (manageBtn && popover) {
    manageBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const isOpen = popover.style.display === "flex";
      popover.style.display = isOpen ? "none" : "flex";
      manageBtn.setAttribute("aria-expanded", String(!isOpen));
    });
    document.addEventListener("click", () => {
      popover.style.display = "none";
      manageBtn.setAttribute("aria-expanded", "false");
    });
    popover.querySelectorAll(".cmd-menu-item").forEach(btn => {
      btn.addEventListener("click", () => {
        const action = btn.getAttribute("data-cmd-action");
        popover.style.display = "none";
        manageBtn.setAttribute("aria-expanded", "false");
        if (action === "drafts") {
          document.querySelector('.tab-btn[data-tab="composer-screen"]')?.click();
          const rp = document.getElementById("review-panel");
          if (rp) { rp.hidden = false; rp.open = true; rp.scrollIntoView({ behavior: "smooth" }); }
        } else if (action === "pilot") {
          document.querySelector('.tab-btn[data-tab="composer-screen"]')?.click();
          const pp = document.getElementById("pilot-panel");
          if (pp) { pp.hidden = false; pp.open = true; pp.scrollIntoView({ behavior: "smooth" }); }
        } else if (action === "track-record") {
          document.querySelector('.tab-btn[data-tab="info-screen"]')?.click();
          const tr = document.getElementById("track-record-details");
          if (tr) { tr.open = true; tr.scrollIntoView({ behavior: "smooth" }); }
          loadTrackRecord();
        } else if (action === "governance") {
          const isSuper = currentAuth.role === "superadmin";
          ["gov-cap-card", "gov-consent-card", "gov-policy-card"].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = isSuper ? "flex" : "none";
          });
          openModal(document.getElementById("governance-modal-overlay"), manageBtn);
        }
      });
    });
  }

  document.getElementById("btn-close-governance-modal")?.addEventListener("click", () => {
    closeModal(document.getElementById("governance-modal-overlay"));
  });

  // Approval Drill: Preview 5 languages & Create Draft
  let lastDrillPreviews = {};
  document.getElementById("drill-preview")?.addEventListener("click", async () => {
    const stId = document.getElementById("comp-station-select")?.value;
    const st = stationsData.find(s => s.id === stId) || stationsData[0];
    const village = document.getElementById("comp-village-select")?.value || st?.villages?.[0] || "Village";
    const level = document.getElementById("comp-level-select")?.value || "watch";
    const win = document.getElementById("comp-window-select")?.value || "24-48 hrs";
    const container = document.getElementById("drill-texts");
    if (!container || !st) return;
    container.innerHTML = "";
    lastDrillPreviews = {};
    for (const lang of ["en", "hi", "bn", "bho", "mai"]) {
      const res = await apiFetchJson("/api/alerts/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ level, language: lang, village, river: st.river, window: win }),
      });
      lastDrillPreviews[lang] = res.rendered_text;
      const card = document.createElement("div");
      card.className = "drill-lang-card";
      card.innerHTML = `<strong>${lang.toUpperCase()}</strong><p>${escapeHtml(res.rendered_text)}</p>`;
      container.appendChild(card);
    }
  });

  document.getElementById("drill-save")?.addEventListener("click", async () => {
    const statusEl = document.getElementById("drill-status");
    const stId = document.getElementById("comp-station-select")?.value;
    const st = stationsData.find(s => s.id === stId) || stationsData[0];
    const village = document.getElementById("comp-village-select")?.value || st?.villages?.[0] || "Village";
    const level = document.getElementById("comp-level-select")?.value || "watch";
    const win = document.getElementById("comp-window-select")?.value || "24-48 hrs";
    try {
      if (Object.keys(lastDrillPreviews).length < 5) {
        document.getElementById("drill-preview")?.click();
        throw new Error("Click 'Preview five languages' first, then create draft.");
      }
      await apiFetchJson("/api/alerts/drafts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          station_id: st.id,
          village,
          river: st.river,
          level,
          window: win,
          preview_texts: lastDrillPreviews,
          previews_viewed: ["en", "hi", "bn", "bho", "mai"],
          sources_snapshot: { note: document.getElementById("drill-source")?.value || "Live Portal Review" },
        }),
      });
      showInlineNotice(statusEl, "Governed draft created.", "success");
      loadDraftsList();
    } catch (err) {
      showInlineNotice(statusEl, err.message, "danger");
    }
  });

  document.getElementById("drill-refresh")?.addEventListener("click", loadDraftsList);

  async function refreshPilotMetrics() {
    const resBox = document.getElementById("pilot-results");
    if (!resBox || !currentAuth.authenticated) return;
    try {
      const metrics = await apiFetchJson("/api/pilot/metrics");
      resBox.textContent = `Simulations only · ${metrics.sent ?? 0} approved messages · Recorded feedback entries: ${metrics.feedback_count ?? 0}`;
    } catch (err) {
      resBox.textContent = "Simulations only · Pilot metrics unavailable.";
    }
  }

  document.getElementById("pilot-panel")?.addEventListener("toggle", (e) => {
    if (e.target.open) refreshPilotMetrics();
  });

  // Pilot Feedback Form
  document.getElementById("pilot-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const saveEl = document.getElementById("pilot-save");
    const fd = new FormData(e.target);
    try {
      await apiFetchJson("/api/pilot/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cohort: fd.get("group"),
          language: fd.get("language"),
          understood: fd.get("understood") === "true",
          action: fd.get("action"),
          tolerates: fd.get("tolerates_false_alarm") === "true",
        }),
      });
      if (saveEl) saveEl.textContent = "Pilot feedback recorded.";
      await refreshPilotMetrics();
      e.target.reset();
    } catch (err) {
      if (saveEl) saveEl.textContent = err.message;
    }
  });

  // Governance Modal Actions
  const govStatus = document.getElementById("gov-modal-status");
  document.getElementById("btn-gov-import-observed")?.addEventListener("click", async () => {
    try {
      const csvText = document.getElementById("gov-observed-csv")?.value || "";
      const res = await apiFetchJson("/api/observed/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ csv_text: csvText }),
      });
      showInlineNotice(govStatus, `Imported ${res.imported ?? 0} observed rows.`, "success");
      loadTrackRecord();
    } catch (err) {
      showInlineNotice(govStatus, err.message, "danger");
    }
  });

  document.getElementById("btn-gov-ingest-cap")?.addEventListener("click", async () => {
    try {
      const xmlText = document.getElementById("gov-cap-xml")?.value || "";
      const res = await apiFetchJson("/api/alerts/official-cap/ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ xml_text: xmlText }),
      });
      showInlineNotice(govStatus, `Ingested CAP alerts: ${res.ingested ?? 0}.`, "success");
    } catch (err) {
      showInlineNotice(govStatus, err.message, "danger");
    }
  });

  document.getElementById("btn-gov-load-cap")?.addEventListener("click", async () => {
    try {
      const res = await apiFetchJson("/api/alerts/official-cap");
      const el = document.getElementById("gov-cap-list");
      if (el) el.textContent = `Active CAP bulletins: ${(res.alerts || []).length}`;
    } catch (err) {
      showInlineNotice(govStatus, err.message, "danger");
    }
  });

  document.getElementById("btn-gov-submit-consent")?.addEventListener("click", async () => {
    try {
      const src = document.getElementById("gov-consent-source")?.value || "panchayat";
      const csvText = document.getElementById("gov-consent-csv")?.value || "";
      const res = await apiFetchJson(`/api/registrations/${src}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ csv_text: csvText }),
      });
      showInlineNotice(govStatus, `Processed consent commands: ${res.processed ?? 0}.`, "success");
    } catch (err) {
      showInlineNotice(govStatus, err.message, "danger");
    }
  });

  document.getElementById("btn-gov-save-policy")?.addEventListener("click", async () => {
    try {
      const cooldown = Number(document.getElementById("gov-pol-cooldown")?.value || 6);
      const cap = Number(document.getElementById("gov-pol-cap")?.value || 50);
      await apiFetchJson("/api/policies", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cooldown_hours: cooldown, daily_cap: cap }),
      });
      showInlineNotice(govStatus, "Policy updated.", "success");
    } catch (err) {
      showInlineNotice(govStatus, err.message, "danger");
    }
  });

  document.getElementById("btn-gov-audit-export")?.addEventListener("click", () => {
    window.open("/api/audit-log/export?fmt=csv", "_blank", "noopener");
  });
}
