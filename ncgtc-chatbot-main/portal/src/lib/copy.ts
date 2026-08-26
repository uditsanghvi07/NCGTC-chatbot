export type Lang = "en" | "hi";

export const copy = {
  en: {
    greeting: "Welcome to NCGTC. How can I help you today?",
    askName: "Welcome to National Credit Guarantee Trustee Company.\nMay I have your name, please?",
    namedHello: (name: string) =>
      `Thank you, ${name}. I am the NCGTC AI Assistant, your credit-guarantee helper. How can I help you today?`,
    placeholderName: "Type your name…",
    placeholderChat: "Ask about a scheme, or attach a document",
    otherAsk: "Sure. What would you like to ask? Type your question below.",
    online: "Online",
    title: "NCGTC AI Assistant",
    english: "English (en)",
    hindi: "Hindi (hi)",
    quickHint: "Quick links",
    uploadReady: (file: string) => `Attached: ${file} — ready. Ask a question about it.`,
    uploadFail: (file: string) => `Attached: ${file} — upload failed.`,
    micUnsupported: "Voice input is not supported in this browser. Please type your message.",
    listening: "Listening…",
  },
  hi: {
    greeting: "एनसीजीटीसी में आपका स्वागत है। मैं आज आपकी कैसे मदद कर सकता हूँ?",
    askName: "नेशनल क्रेडिट गारंटी ट्रस्टी कंपनी में आपका स्वागत है।\nकृपया अपना नाम बताइए।",
    namedHello: (name: string) =>
      `धन्यवाद, ${name}। मैं एनसीजीटीसी AI Assistant हूँ। आज मैं आपकी कैसे मदद कर सकता हूँ?`,
    placeholderName: "अपना नाम लिखें…",
    placeholderChat: "योजना पूछें, या दस्तावेज़ संलग्न करें",
    otherAsk: "ज़रूर। आप क्या जानना चाहते हैं? अपना प्रश्न नीचे लिखें।",
    online: "ऑनलाइन",
    title: "एनसीजीटीसी AI Assistant",
    english: "English (en)",
    hindi: "हिन्दी (hi)",
    quickHint: "त्वरित लिंक",
    uploadReady: (file: string) => `संलग्न: ${file} — तैयार। इसके बारे में पूछें।`,
    uploadFail: (file: string) => `संलग्न: ${file} — अपलोड विफल।`,
    micUnsupported: "इस ब्राउज़र में वॉइस इनपुट उपलब्ध नहीं है। कृपया टाइप करें।",
    listening: "सुन रहा हूँ…",
  },
};

export type QuickAction = {
  id: string;
  labelEn: string;
  labelHi: string;
  prompt: string;
};

export const QUICK_ACTIONS: QuickAction[] = [
  {
    id: "about",
    labelEn: "About",
    labelHi: "परिचय",
    prompt: "What is NCGTC and what does it do?",
  },
  {
    id: "schemes",
    labelEn: "Schemes",
    labelHi: "योजनाएँ",
    prompt: "Which credit guarantee schemes does NCGTC manage?",
  },
  {
    id: "eclgs",
    labelEn: "ECLGS",
    labelHi: "ECLGS",
    prompt: "What is ECLGS?",
  },
  {
    id: "financials",
    labelEn: "Financials",
    labelHi: "वित्तीय",
    prompt: "What is NCGTC's revenue and financial overview for the latest year?",
  },
  {
    id: "eligibility",
    labelEn: "Eligibility",
    labelHi: "पात्रता",
    prompt: "Who is eligible as a Member Lending Institution under NCGTC schemes?",
  },
  {
    id: "policies",
    labelEn: "Policies",
    labelHi: "नीतियाँ",
    prompt: "What policies does NCGTC publish, including CSR and RTI?",
  },
  {
    id: "reports",
    labelEn: "Reports",
    labelHi: "रिपोर्ट",
    prompt: "Where can I find NCGTC publications and annual reports?",
  },
  {
    id: "contact",
    labelEn: "Contact",
    labelHi: "संपर्क",
    prompt: "How do I contact NCGTC?",
  },
  {
    id: "careers",
    labelEn: "Careers",
    labelHi: "करियर",
    prompt: "What career opportunities does NCGTC offer?",
  },
];
