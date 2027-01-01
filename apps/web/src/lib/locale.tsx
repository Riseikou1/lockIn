'use client';

import { createContext, useContext, useState } from 'react';

type Language = 'en' | 'ko';
type Preferences = {
  language: Language; output: Language;
  select: (next: Language) => void; selectOutput: (next: Language) => void;
};
const Locale = createContext<Preferences>({ language: 'en', output: 'en', select: () => undefined, selectOutput: () => undefined });

function save(key: string, language: Language) {
  document.cookie = `${key}=${language}; Path=/; Max-Age=31536000; SameSite=Lax${location.protocol === 'https:' ? '; Secure' : ''}`;
}

export function LocaleProvider({ initial, initialOutput, children }: {
  initial: Language; initialOutput: Language; children: React.ReactNode;
}) {
  const [language, setLanguage] = useState(initial);
  const [output, setOutput] = useState(initialOutput);
  function select(next: Language) {
    setLanguage(next);
    document.documentElement.lang = next;
    save('lockin-language', next);
  }
  function selectOutput(next: Language) {
    setOutput(next);
    save('lockin-output-language', next);
  }
  return <Locale.Provider value={{ language, output, select, selectOutput }}>{children}</Locale.Provider>;
}

export function useLocale() {
  const preferences = useContext(Locale);
  return { ...preferences, t: (english: string, korean: string) => preferences.language === 'ko' ? korean : english };
}
