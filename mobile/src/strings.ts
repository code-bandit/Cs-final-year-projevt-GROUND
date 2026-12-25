import type { Language } from "./api";

/**
 * Screen text in the three languages (QA D-16). Advice and outlook answers come from the server in the chosen
 * language; this table covers the app's own labels. The Pidgin and Yorùbá labels were written by the project team
 * and still need a check by a native speaker (see reports/qa_audit/README.md).
 */
const EN = {
  tabOutlook: "Outlook", tabWarnings: "Warnings", tabReport: "Report", tabAsk: "Ask", tabAbout: "About",
  subtitle: "Flood and heat outlook · Yaba–Bariga",
  yourArea: "Your area", welcome: "Welcome", findPrompt: "Find your area to see its outlook",
  updated: (t: string) => `Updated ${t} · a new outlook comes every evening`,
  loading: "Loading the outlook…", noOutlook: "No outlook has been published yet.",
  locateMe: "Locate me", findMyArea: "Find my area", choose: "Choose", hideList: "Hide list",
  tomorrow: "Tomorrow", nextDay: "Next day", nextTwoWeeks: "Next two weeks", day: "Day",
  whereFlood: "Where is the flooding?", howBad: "How bad is it?", anythingElse: "Anything else? (optional)",
  sendReport: "Send report", typeQuestion: "Type your question…",
};
type Strings = typeof EN;

const PCM: Strings = {
  tabOutlook: "Outlook", tabWarnings: "Warning", tabReport: "Report", tabAsk: "Ask", tabAbout: "About",
  subtitle: "Flood and heat outlook · Yaba–Bariga",
  yourArea: "Your area", welcome: "You don come", findPrompt: "Find your area make you see the outlook",
  updated: (t: string) => `Dem update am ${t} · new outlook dey come every evening`,
  loading: "Outlook dey load…", noOutlook: "No outlook don come out yet.",
  locateMe: "Find where I dey", findMyArea: "Find my area", choose: "Choose", hideList: "Hide the list",
  tomorrow: "Tomorrow", nextDay: "Next day", nextTwoWeeks: "The next two weeks", day: "Day",
  whereFlood: "Where the flood dey?", howBad: "How e bad reach?", anythingElse: "Anything else? (if you want)",
  sendReport: "Send report", typeQuestion: "Type your question…",
};

const YO: Strings = {
  tabOutlook: "Àsọtẹ́lẹ̀", tabWarnings: "Ìkìlọ̀", tabReport: "Ròyìn", tabAsk: "Béèrè", tabAbout: "Nípa wa",
  subtitle: "Àsọtẹ́lẹ̀ ìkún omi àti ooru · Yaba–Bariga",
  yourArea: "Agbègbè yín", welcome: "Ẹ káàbọ̀", findPrompt: "Ẹ wá agbègbè yín láti rí àsọtẹ́lẹ̀ rẹ̀",
  updated: (t: string) => `Ìmúdójúìwọ̀n ${t} · àsọtẹ́lẹ̀ tuntun ń dé ní gbogbo ìrọ̀lẹ́`,
  loading: "Ó ń gbé àsọtẹ́lẹ̀ wá…", noOutlook: "Kò tíì sí àsọtẹ́lẹ̀ kankan.",
  locateMe: "Wá ibi tí mo wà", findMyArea: "Wá agbègbè mi", choose: "Yàn", hideList: "Pa àkójọ dé",
  tomorrow: "Ọ̀la", nextDay: "Ọjọ́ kejì", nextTwoWeeks: "Ọ̀sẹ̀ méjì tó ń bọ̀", day: "Ọjọ́",
  whereFlood: "Níbo ni omi ti kún?", howBad: "Báwo ló ṣe le tó?", anythingElse: "Ṣé nǹkan mìíràn wà? (kò pọn dandan)",
  sendReport: "Fi ìròyìn ránṣẹ́", typeQuestion: "Ẹ kọ ìbéèrè yín…",
};

const ALL: Record<Language, Strings> = { en: EN, pcm: PCM, yo: YO };
export const strings = (lang: Language): Strings => ALL[lang] ?? EN;
