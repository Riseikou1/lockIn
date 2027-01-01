'use client';

import { useSyncExternalStore } from 'react';
import { Laptop, Moon, Sun } from 'lucide-react';
import { useLocale } from '@/lib/locale';

const themeKey = 'ai-buddy-theme';
const themeEvent = 'ai-buddy-theme-change';
const choices = [{ id: 'system', title: 'System', ko: '시스템', icon: Laptop }, { id: 'light', title: 'Light', ko: '라이트', icon: Sun }, { id: 'dark', title: 'Dark', ko: '다크', icon: Moon }] as const;
type Theme = typeof choices[number]['id'];


function savedTheme(): Theme {
  try {
    const value = localStorage.getItem(themeKey);
    return value === 'dark' || value === 'light' ? value : 'system';
  } catch { return 'system'; }
}

function subscribe(callback: () => void) {
  window.addEventListener(themeEvent, callback);
  return () => window.removeEventListener(themeEvent, callback);
}

function choose(theme: Theme) {
  try { localStorage.setItem(themeKey, theme); } catch { /* The current tab can still change theme. */ }
  if (theme === 'system') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  window.dispatchEvent(new Event(themeEvent));
}

export function ThemePicker() {
  const { t } = useLocale();
  const active = useSyncExternalStore(subscribe, savedTheme, () => 'system');
  return <fieldset className="theme-options" aria-label={t('Color theme', '색상 테마')}>
    {choices.map(({ id, title, ko, icon: Icon }) => <label className={active === id ? 'theme-option selected' : 'theme-option'} key={id}>
      <input type="radio" name="theme" value={id} checked={active === id} onChange={() => choose(id)} />
      <Icon aria-hidden size={19} /><span>{t(title, ko)}</span>
    </label>)}
  </fieldset>;
}
