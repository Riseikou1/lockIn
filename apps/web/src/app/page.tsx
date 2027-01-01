'use client';

import Link from 'next/link';
import { ArrowRight, FileText, Layers3, MessageSquare, Sparkles } from 'lucide-react';
import { Brand } from '@/components/brand';
import { PublicControls } from '@/components/public-controls';
import { Button } from '@/components/ui/button';
import { useLocale } from '@/lib/locale';

export default function LandingPage() {
  const { t } = useLocale();
  return <div className="public-page landing-page">
    <header className="public-header public-width">
      <Brand />
      <div className="public-actions"><PublicControls />
        <Link className="public-nav-link" href="/sign-in">{t('Sign in', '로그인')} <ArrowRight size={16} aria-hidden /></Link>
      </div>
    </header>
    <main id="main-content" className="public-width">
      <section className="product-hero">
        <h1>{t('Turn your study materials into understanding.', '학습 자료를 이해하는 데서 공부를 시작하세요.')}</h1>
        <p>{t('Bring your notes, slides, and PDFs together. Ask questions, get page-by-page explanations, and practice what you learn.',
          '노트, 슬라이드와 PDF를 한곳에 모으세요. 궁금한 점을 물어보고, 페이지별 설명을 읽고, 배운 내용을 연습하세요.')}</p>
        <Button asChild className="landing-cta"><Link href="/sign-in">{t('Get started', '시작하기')} <ArrowRight size={18} aria-hidden /></Link></Button>
      </section>
      <section className="product-preview" aria-label={t('Example study workspace', '학습 공간 예시')}>
        <div className="preview-header"><FileText size={18} aria-hidden /><strong>{t('Study guide · Cell biology', '학습 가이드 · 세포 생물학')}</strong>
          <span>{t('Example', '예시')}</span></div>
        <div className="preview-layout">
          <article className="sample-document">
            <span>{t('PAGE 4', '4페이지')}</span>
            <h2>{t('How a cell makes ATP', '세포가 ATP를 만드는 방법')}</h2>
            <p>{t('The electron transport chain builds a proton gradient across the inner mitochondrial membrane.',
              '전자 전달계는 미토콘드리아 내막을 사이에 두고 양성자 농도 기울기를 만듭니다.')}</p>
            <ol><li>{t('Electrons move through the chain.', '전자가 전달계를 따라 이동합니다.')}</li>
              <li>{t('Protons build up outside the inner membrane.', '양성자가 내막 바깥쪽에 쌓입니다.')}</li>
              <li>{t('ATP synthase uses the gradient to make ATP.', 'ATP 합성효소가 농도 기울기를 이용해 ATP를 만듭니다.')}</li></ol>
          </article>
          <article className="sample-chat">
            <h2><Sparkles size={17} aria-hidden /> {t('AI Chat', 'AI 채팅')}</h2>
            <p className="sample-question">{t('Why does the proton gradient matter?', '양성자 농도 기울기가 왜 중요한가요?')}</p>
            <p>{t('It stores energy. As protons flow back through ATP synthase, the enzyme uses that energy to combine ADP and phosphate into ATP.',
              '농도 차이가 에너지를 저장합니다. 양성자가 ATP 합성효소를 통해 돌아올 때, 효소는 그 에너지로 ADP와 인산을 결합해 ATP를 만듭니다.')}</p>
            <div className="sample-source"><FileText size={14} aria-hidden /> {t('Cell biology · Page 4', '세포 생물학 · 4페이지')}</div>
          </article>
        </div>
      </section>
      <section className="landing-features" aria-label={t('Study features', '학습 기능')}>
        <div className="landing-feature"><MessageSquare aria-hidden size={21} /><div><h2>{t('Ask your materials', '자료에 질문하기')}</h2>
          <p>{t('Chat about a document or an entire folder.', '문서나 폴더 전체에 대해 질문하세요.')}</p></div></div>
        <div className="landing-feature"><FileText aria-hidden size={21} /><div><h2>{t('Study page by page', '페이지별로 학습하기')}</h2>
          <p>{t('Read saved explanations alongside the original.', '원본과 저장한 설명을 함께 보세요.')}</p></div></div>
        <div className="landing-feature"><Layers3 aria-hidden size={21} /><div><h2>{t('Practice what you learn', '배운 내용 연습하기')}</h2>
          <p>{t('Make notes, flashcards, and quizzes from your sources.', '자료를 바탕으로 노트, 플래시카드와 퀴즈를 만드세요.')}</p></div></div>
      </section>
    </main>
  </div>;
}
