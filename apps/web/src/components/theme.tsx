'use client';

import { useSyncExternalStore } from 'react';
import { Laptop, Moon, Sun } from 'lucide-react';

const themeKey = 'ai-buddy-theme';
const themeEvent = 'ai-buddy-theme-change';
const choices = [{ id: 'system', title: 'System', icon: Laptop }, { id: 'light', title: 'Light', icon: Sun }, { id: 'dark', title: 'Dark', icon: Moon }] as const;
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
  const active = useSyncExternalStore(subscribe, savedTheme, () => 'system');
  return <fieldset className="theme-options" aria-label="Color theme">
    {choices.map(({ id, title, icon: Icon }) => <label className={active === id ? 'theme-option selected' : 'theme-option'} key={id}>
      <input type="radio" name="theme" value={id} checked={active === id} onChange={() => choose(id)} />
      <Icon aria-hidden size={19} /><span>{title}</span>
    </label>)}
  </fieldset>;
}
