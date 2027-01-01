'use client';

import { Languages, SunMoon } from 'lucide-react';
import { ThemePicker } from './theme';
import { useLocale } from '@/lib/locale';

export function PublicControls() {
  const { language, select, t } = useLocale();
  return <div className="public-controls">
    <label className="language-select"><Languages size={16} aria-hidden />
      <select aria-label={t('Interface language', '화면 언어')} value={language} onChange={(event) => select(event.target.value === 'ko' ? 'ko' : 'en')}>
        <option value="en">English</option><option value="ko">한국어</option>
      </select>
    </label>
    <details className="public-theme">
      <summary aria-label={t('Color theme', '색상 테마')}><SunMoon size={18} aria-hidden /></summary>
      <ThemePicker />
    </details>
  </div>;
}
