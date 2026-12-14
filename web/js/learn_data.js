/**
 * JalSanket Information Hub (Learn Tab) — EN / HI / BN
 * Every card carries source portal links and last-checked date (2026-12-05).
 */
window.JALSANKET_LEARN_CARDS = [
  {
    id: "alert-levels",
    category: "levels",
    sourceLabel: "Open-Meteo GloFAS API & JalSanket Model Card",
    sourceUrl: "https://open-meteo.com/en/docs/flood-api",
    secondaryLabel: "CWC Flood Forecasting Portal",
    secondaryUrl: "https://ffs.india-water.gov.in/",
    lastChecked: "2026-12-05",
    en: {
      title: "1. Understand Alert Levels (Watch, Warning, Danger)",
      body: "JalSanket computes Watch (2-year), Warning (5-year), and Danger (20-year) thresholds from GloFAS v4 annual maximum modelled discharge (1997–2026) using the Gumbel extreme-value distribution. These are model-relative levels—NOT official Central Water Commission (CWC) gauge Warning or Danger water levels (m). Always follow official CWC, IMD, NDMA/SACHET, and District Administration orders.",
      bullets: [
        "Safe (Normal): Projected 1–3 day flow stays below the 2-year modelled threshold.",
        "Watch (Yellow): Projected flow crosses the 2-year return level — monitor bulletins and prepare grain/livestock plans.",
        "Warning (Orange): Crosses 5-year modelled level — move livestock, elderly, and critical documents to higher ground.",
        "Danger (Red): Crosses 20-year modelled level — coordinate with local administration / shelter teams / Helpline 112."
      ]
    },
    hi: {
      title: "1. चेतावनी स्तर समझें (नज़रदारी, चेतावनी, खतरा) [Draft]",
      body: "जलसंकेत 1997–2026 के GloFAS मॉडल प्रवाह पर गम्बेल विधि से वॉच (2-साल), वॉर्निंग (5-साल) और डेंजर (20-साल) स्तर निकालता है। ये सरकारी CWC गेज स्तर नहीं हैं। हमेशा CWC, IMD, NDMA/SACHET और जिला प्रशासन के निर्देश मानें।",
      bullets: [
        "सुरक्षित (Safe): अगले 3 दिन पानी 2-साल स्तर से नीचे रहने का अनुमान।",
        "सतर्कता (Watch): 2-साल स्तर से ऊपर — खबर सुनें और तैयारी रखें।",
        "चेतावनी (Warning): 5-साल स्तर से ऊपर — मवेशी, बुजुर्ग और जरूरी कागज सुरक्षित रखें।",
        "खतरा (Danger): 20-साल स्तर से ऊपर — ऊँचे आश्रय जाएँ और 112 पर संपर्क करें।"
      ]
    },
    bn: {
      title: "1. সতর্কতা স্তর বুঝুন (নজরদারি, সতর্কতা, বিপদ) [Draft]",
      body: "জলসংকেত ১৯৯৭–২০২৬ সালের GloFAS মডেল প্রবাহ থেকে গাম্বেল পদ্ধতিতে ২-বছর (নজরদারি), ৫-বছর (সতর্কতা) ও ২০-বছর (বিপদ) সীমা হিসাব করে। এগুলি সরকারি CWC গেজের বিপদসীমা নয়। সর্বদা CWC, IMD, NDMA/SACHET ও জেলা প্রশাসনের নির্দেশ মানুন।",
      bullets: [
        "নিরাপদ (Safe): আগামী ৩ দিন জল ২-বছরের সীমার নিচে থাকার সম্ভাবনা।",
        "নজরদারি (Watch): ২-বছরের সীমা ছাড়ালে — সতর্ক থাকুন ও প্রস্তুতি নিন।",
        "সতর্কতা (Warning): ৫-বছরের সীমা ছাড়ালে — গবাদি পশু, বয়স্ক ও নথি নিরাপদ স্থানে নিন।",
        "বিপদ (Danger): ২০-বছরের সীমা ছাড়ালে — উঁচু আশ্রয়ে যান ও ১১২ হেল্পলাইনে যোগাযোগ করুন।"
      ]
    }
  },
  {
    id: "flood-checklist",
    category: "preparedness",
    sourceLabel: "NDMA SACHET Do's & Don'ts Portal",
    sourceUrl: "https://sachet.ndma.gov.in/",
    secondaryLabel: "NDMA Official Portal",
    secondaryUrl: "https://ndma.gov.in/",
    lastChecked: "2026-12-05",
    en: {
      title: "2. Before, During & After a Flood (NDMA Guidance)",
      body: "Practical household readiness based on National Disaster Management Authority (NDMA) public flood safety guidance.",
      bullets: [
        "Before Floods: Keep Aadhaar/ration/land papers in waterproof bags; prepare an emergency kit (torch, dry food, ORS, essential medicines, drinking water); identify the nearest elevated shelter and high-ground livestock tether spot with local Panchayat volunteers.",
        "During Floods: Switch off main electrical supply and gas valves before water enters; avoid walking or driving through moving floodwater; do not touch wet electrical poles or fallen wires; use clean boiled or chlorinated water.",
        "After Floods: Stay alert for venomous snakes/insects in damp corners; inspect structure and electrical wiring before reconnecting power; report contaminated wells and water-borne symptoms to local ASHA/PHC teams or Helpline 112."
      ]
    },
    hi: {
      title: "2. बाढ़ से पहले, दौरान और बाद की तैयारी (NDMA) [Draft]",
      body: "राष्ट्रीय आपदा प्रबंधन प्राधिकरण (NDMA) के जन-सुरक्षा निर्देशों पर आधारित घरेलू चेकलिस्ट।",
      bullets: [
        "पहले: आधार/राशन/जमीन के कागज वॉटरप्रूफ थैली में रखें; टॉर्च, सूखा खाना, ORS, दवाई तैयार रखें; मवेशी व परिवार के लिए ऊँची जगह तय करें।",
        "दौरान: घर में पानी आने से पहले बिजली और गैस बंद करें; बहते पानी में पैदल या गाड़ी से न निकलें; गिरे तारों से दूर रहें; उबला या क्लोरीन वाला पानी पिएँ।",
        "बाद में: सांप/कीड़ों से सतर्क रहें; बिजली चालू करने से पहले जाँच कराएँ; बीमारी या पानी खराबी पर नजदीकी स्वास्थ्य केंद्र या 112 पर बताएं।"
      ]
    },
    bn: {
      title: "2. বন্যার আগে, চলাকালীন ও পরে করণীয় (NDMA) [Draft]",
      body: "জাতীয় বিপর্যয় মোকাবিলা কর্তৃপক্ষ (NDMA)-এর সাধারণ বন্যা সুরক্ষা নির্দেশিকা অনুসারে জরুরি তালিকা।",
      bullets: [
        "আগে: আধার/রেশন/জমির কাগজ জলনিরোধক ব্যাগে রাখুন; টর্চ, শুকনো খাবার, ORS, ওষুধ গুছিয়ে রাখুন; উঁচু আশ্রয় ও গবাদি পশুর জায়গা ঠিক রাখুন।",
        "চলাকালীন: জল ঢোকার আগে মেইন সুইচ ও গ্যাস বন্ধ করুন; স্রোতের জলে হাঁটবেন না; ভেজা বৈদ্যুতিক খুঁটি এড়িয়ে চলুন; ফোটানো বা নিরাপদ জল পান করুন।",
        "পরে: সাপ ও পোকামাকড় থেকে সতর্ক থাকুন; বিদ্যুৎ চালুর আগে তার পরীক্ষা করুন; অসুস্থতা বা জলদূষণে স্থানীয় স্বাস্থ্যকেন্দ্র বা ১১২ নম্বরে জানান।"
      ]
    }
  },
  {
    id: "river-guides",
    category: "rivers",
    sourceLabel: "CWC Flood Forecasting Portal",
    sourceUrl: "https://ffs.india-water.gov.in/",
    secondaryLabel: "Central Water Commission (CWC)",
    secondaryUrl: "https://cwc.gov.in/",
    lastChecked: "2026-12-05",
    en: {
      title: "3. River & Basin Guides (WB & Bihar Checkpoints)",
      body: "JalSanket monitors 4 ~5 km GloFAS checkpoints upstream/near rural flood corridors. Official physical gauge monitoring and dam operations remain strictly under CWC and basin authorities.",
      bullets: [
        "Darakeswar at Arambagh (Hooghly, WB): Snapped at 22.925°N, 87.725°E upstream of the Mundeswari confluence. Flashy monsoon basin where short-duration rain can raise levels quickly.",
        "Damodar near Udaynarayanpur (Howrah, WB): Lower Damodar/Mundeswari reach (22.725°N, 87.875°E). Flows are heavily regulated by Damodar Valley Corporation (DVC) reservoirs (Maithon, Panchet, Durgapur Barrage) — monitor official DVC/WB advisories during releases.",
        "Kosi near Kursela (Katihar, Bihar): Himalayan river near Ganga confluence (25.475°N, 87.275°E); broad seasonal rise makes multi-day trend strong, though local embankment breaches cannot be seen on 5 km grids.",
        "Gandak at Hajipur (Vaishali, Bihar): Himalayan reach (25.625°N, 85.125°E) near Sonepur/Hajipur corridor; follow CWC and district embankment alerts alongside multi-day outlooks."
      ]
    },
    hi: {
      title: "3. चारों नदियों की जानकारी (पश्चिम बंगाल व बिहार) [Draft]",
      body: "जलसंकेत चार 5-किमी GloFAS बिंदुओं की निगरानी करता है। असली गेज व बैराज संचालन CWC और संबंधित विभाग करते हैं।",
      bullets: [
        "द्वारकेश्वर (आरामबाग, हुगली, बंगाल): तेज बारिश में पानी जल्दी बढ़ता है।",
        "दामोदर (उदयनारायणपुर, हावड़ा, बंगाल): मैथन, पंचेत व दुर्गापुर (DVC) बांध से पानी छोड़े जाने पर तेज उफान आ सकता है — आधिकारिक DVC सूचना देखें।",
        "कोसी (कुर्सेला, कटिहार, बिहार): हिमालयी नदी — बहु-दिवसीय अनुमान स्थिर, पर तटबंध टूटने की स्थानीय घटना 5-किमी ग्रिड में नहीं दिखती।",
        "गंडक (हाजीपुर, वैशाली, बिहार): हाजीपुर/सोनपुर क्षेत्र के पास — CWC गेज व जिला सूचना साथ में देखें।"
      ]
    },
    bn: {
      title: "3. চারটি নদীর পরিচিতি (পশ্চিমবঙ্গ ও বিহার) [Draft]",
      body: "জলসংকেত চারটি ~৫ কিমি GloFAS মডেল বিন্দু পর্যবেক্ষণ করে। আসল গেজ ও বাঁধের জল ছাড়া CWC ও সংশ্লিষ্ট কর্তৃপক্ষ পরিচালনা করে।",
      bullets: [
        "দ্বারকেশ্বর (আরামবাগ, হুগলি): ভারী বৃষ্টিতে দ্রুত জল বাড়তে পারে।",
        "দামোদর (উদয়নারায়ণপুর, হাওড়া): মাইথন, পাঞ্চেত ও দুর্গাপুর (DVC) জলাধার থেকে জল ছাড়ার ওপর প্রবাহ নির্ভর করে — সরকারি DVC সতর্কবার্তা দেখুন।",
        "কোসী (কুরসেলা, কাটিহার, বিহার): হিমালয়ান অববাহিকা — ২–৩ দিনের প্রবণতা তুলনামূলক স্থির, তবে স্থানীয় বাঁধ ভাঙা ৫ কিমি গ্রিডে ধরা পড়ে না।",
        "গণ্ডক (হাজিপুর, বৈশালী, বিহার): সোনপুর/হাজিপুর অঞ্চল — সর্বদা CWC ও জেলা প্রশাসনের তথ্য মিলিয়ে দেখুন।"
      ]
    }
  },
  {
    id: "read-forecast",
    category: "forecast",
    sourceLabel: "JalSanket Model Card & Walk-Forward Results",
    sourceUrl: "https://github.com/Soumadipta-Konar/jalsanket/blob/main/docs/model_card.md",
    secondaryLabel: "Open-Meteo Flood Documentation",
    secondaryUrl: "https://open-meteo.com/en/docs/flood-api",
    lastChecked: "2026-12-05",
    en: {
      title: "4. How to Read Forecasts, [p10, p90] Bands & False Alarms",
      body: "No river forecast is a guarantee. Showing the spread alongside the median keeps uncertainty visible.",
      bullets: [
        "Uncertainty Band [p10, p90]: Roughly 80% of outcomes are targeted to fall between p10 (optimistic low) and p90 (high risk). Wide bands warn that sudden upstream spikes or rainfall uncertainty are high.",
        "Why Forecasts Change: Each day brings new GloFAS discharge and ERA5 rainfall; a forecast issued 3 days out can rise or fall tomorrow.",
        "False Alarms vs. Missed Peaks: A Watch alert that does not turn into a flood is better used as cheap preparation, whereas high Warning-level crests on Bengal rivers remain hard to predict 3 days in advance."
      ]
    },
    hi: {
      title: "4. पूर्वानुमान, [p10, p90] दायरा और गलत अलर्ट कैसे समझें [Draft]",
      body: "कोई भी मॉडल 100% पक्का नहीं होता; संभावित कम और ज्यादा दायरा साथ दिखाया जाता है।",
      bullets: [
        "[p10, p90] दायरा: निचला और ऊपरी संभावित प्रवाह — बड़ा अंतर दिखने पर सावधानी बढ़ाएँ।",
        "अनुमान क्यों बदलता है: हर दिन नई बारिश व नदी डाटा जुड़ता है।",
        "झूठा अलार्म बनाम तैयारी: सतर्कता में हल्की तैयारी सस्ती पड़ती है, पर बंगाल में 3 दिन पहले बड़ा शिखर पकड़ना अभी कमजोर है।"
      ]
    },
    bn: {
      title: "4. পূর্বাভাস ও [p10, p90] অনিশ্চয়তার পরিসর কীভাবে বুঝবেন [Draft]",
      body: "কোনো মডেলই শতভাগ নিশ্চিত নয়; তাই সম্ভাব্য সর্বনিম্ন ও সর্বোচ্চ পরিসর একসাথে দেখানো হয়।",
      bullets: [
        "[p10, p90] পরিসর: সম্ভাব্য নিম্ন ও উচ্চ সীমা — ব্যবধান বড় হলে হঠাৎ জল বাড়ার ঝুঁকি মাথায় রাখুন।",
        "পূর্বাভাস বদলানোর কারণ: প্রতিদিন নতুন বৃষ্টি ও নদীর তথ্য যুক্ত হয়।",
        "ভুল সতর্কতা বনাম প্রস্তুতি: আগাম প্রস্তুতিতে ক্ষতি কমে, তবে পশ্চিমবঙ্গের নদীতে ৩ দিন আগে বড় চূড়া ধরা কঠিন।"
      ]
    }
  },
  {
    id: "official-sources",
    category: "sources",
    sourceLabel: "IMD Mausam Portal",
    sourceUrl: "https://mausam.imd.gov.in/",
    secondaryLabel: "NDMA SACHET Alerts",
    secondaryUrl: "https://sachet.ndma.gov.in/",
    lastChecked: "2026-12-05",
    en: {
      title: "5. Official Government Sources & Emergency Contact",
      body: "Always treat official government bulletins as authoritative over any last-mile prototype.",
      bullets: [
        "Unified National Emergency Helpline: 112 (Confirmed active nationwide ERSS number; click-to-call in header/footer).",
        "IMD Weather & Heavy Rain Warnings: https://mausam.imd.gov.in/ (Checked 2026-12-05).",
        "CWC Official Portal & Flood Forecasts: https://cwc.gov.in/ & https://ffs.india-water.gov.in/ (Checked 2026-12-05).",
        "NDMA Official Portal & SACHET Alerts: https://ndma.gov.in/ & https://sachet.ndma.gov.in/ (Checked 2026-12-05).",
        "In emergencies, call 112 and confirm local Block / District Control Room contacts directly with your District Administration."
      ]
    },
    hi: {
      title: "5. आधिकारिक सरकारी स्रोत और आपातकालीन नंबर [Draft]",
      body: "किसी भी प्रोटोटाइप से ऊपर सरकारी चेतावनी ही अंतिम है।",
      bullets: [
        "राष्ट्रीय आपातकालीन नंबर: 112 (प्रमाणित सक्रिय नंबर)।",
        "IMD मौसम चेतावनी: https://mausam.imd.gov.in/ (जाँच: 2026-12-05)।",
        "CWC बाढ़ पूर्वानुमान: https://ffs.india-water.gov.in/ (जाँच: 2026-12-05)।",
        "NDMA SACHET अलर्ट: https://sachet.ndma.gov.in/ (जाँच: 2026-12-05)।",
        "आपात स्थिति में 112 डायल करें और ब्लॉक/जिला प्रशासन की स्थानीय हेल्पलाइन का पालन करें।"
      ]
    },
    bn: {
      title: "5. সরকারি নির্ভরযোগ্য উৎস ও জরুরি যোগাযোগ [Draft]",
      body: "সর্বদা সরকারি সতর্কবার্তাকে চূড়ান্ত হিসেবে মানুন।",
      bullets: [
        "জাতীয় জরুরি হেল্পলাইন: 112 (সক্রিয় নম্বর)।",
        "IMD আবহাওয়া সতর্কতা: https://mausam.imd.gov.in/ (দেখা হয়েছে: 2026-12-05)।",
        "CWC সরকারি বন্যা পূর্বাভাস: https://ffs.india-water.gov.in/ (দেখা হয়েছে: 2026-12-05)।",
        "NDMA SACHET পোর্টাল: https://sachet.ndma.gov.in/ (দেখা হয়েছে: 2026-12-05)।",
        "জরুরি প্রয়োজনে 112 নম্বরে কল করুন এবং স্থানীয় জেলা ও ব্লক প্রশাসনের নির্দেশ মানুন।"
      ]
    }
  },
  {
    id: "glossary",
    category: "glossary",
    sourceLabel: "JalSanket Data Dictionary & Model Card",
    sourceUrl: "https://github.com/Soumadipta-Konar/jalsanket/blob/main/docs/model_card.md",
    secondaryLabel: "Open-Meteo Flood Glossary",
    secondaryUrl: "https://open-meteo.com/en/docs/flood-api",
    lastChecked: "2026-12-05",
    en: {
      title: "6. Glossary & FAQ",
      body: "Plain-English definitions of hydrological and forecasting terms shown in JalSanket.",
      bullets: [
        "Cumec (m³/s): Cubic meters of river water flowing past a point every second.",
        "Return Period (2-yr, 5-yr, 20-yr): Average statistical interval between flood crests of at least that size — NOT a schedule; a '20-year' flood can happen twice in one decade.",
        "Hindcast / Replay: Running the forecast strictly on past data up to a historical date (never seeing future days) to test what the model would have warned.",
        "Persistence Baseline: Predicting tomorrow's flow equals today's flow — strong at 1-day lead on slow rivers, so an ML model must beat it at 2–3 days to add real value.",
        "Barrage Release: Controlled opening of dam/barrage gates (such as DVC reservoirs on Damodar) that can surge downstream flow abruptly."
      ]
    },
    hi: {
      title: "6. शब्दावली और अक्सर पूछे जाने वाले सवाल [Draft]",
      body: "पोर्टल में प्रयुक्त शब्दों के सरल अर्थ:",
      bullets: [
        "m³/s (क्यूमेक): प्रति सेकंड नदी से बहने वाले पानी की मात्रा (घन मीटर प्रति सेकंड)।",
        "रिटर्न पीरियड (2/5/20 साल): औसतन कितने सालों में ऐसा उफान एक बार आता है — यह गारंटी नहीं कि अगले 20 साल दोबारा नहीं आएगा।",
        "हाइंडकास्ट (Replay): किसी पुरानी तारीख तक के डाटा से जांचना कि मॉडल ने उस समय क्या चेतावनी दी होती।",
        "पर्सिस्टेंस बेसलाइन: यह मानकर चलना कि कल का बहाव आज जैसा रहेगा।",
        "बैराज रिलीज: बांध के फाटक खुलने से अचानक आने वाला पानी (जैसे दामोदर पर DVC बांध)।"
      ]
    },
    bn: {
      title: "6. শব্দকোষ ও সাধারণ প্রশ্ন [Draft]",
      body: "পোর্টালে ব্যবহৃত পরিভাষার সহজ অর্থ:",
      bullets: [
        "m³/s (কিউমেক): প্রতি সেকেন্ডে নদী দিয়ে প্রবাহিত জলের পরিমাণ (ঘনমিটার/সেকেন্ড)।",
        "রিটার্ন পিরিয়ড (২/৫/২০ বছর): পরিসংখ্যান অনুযায়ী কত বছরে এমন বন্যা গড়ে একবার আসে।",
        "হাইন্ডকাস্ট (Replay): অতীতের কোনো নির্দিষ্ট দিনের আগে পর্যন্ত তথ্য ব্যবহার করে মডেল কী পূর্বাভাস দিত তা পরীক্ষা করা।",
        "পারসিসটেন্স বেসলাইন: আগামীকালও আজকের মতো জল থাকবে ধরে নেওয়া — ২–৩ দিনের পূর্বাভাস এর চেয়ে ভালো হওয়া জরুরি।",
        "ব্যারেজ রিলিজ: বাঁধ বা ব্যারেজের গেট খুলে দিলে ভাটিতে হঠাৎ জল বেড়ে যাওয়া (যেমন দামোদরে DVC)।"
      ]
    }
  }
];
