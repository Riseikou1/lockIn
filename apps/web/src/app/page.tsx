import Link from 'next/link';
import { ArrowRight, BookOpen, FileText, FolderOpen, LockKeyhole } from 'lucide-react';
import { Brand } from '@/components/brand';
import { Button } from '@/components/ui/button';

export default function LandingPage() {
  return <div className="public-page">
    <header className="public-header public-width">
      <Brand />
      <Link className="public-nav-link" href="/sign-in">Sign in <ArrowRight size={16} aria-hidden /></Link>
    </header>
    <main id="main-content" className="public-width">
      <section className="landing-hero">
        <div className="landing-copy">
          <div className="eyebrow"><span className="signal-dot" /> YOUR ACADEMIC WORKSPACE</div>
          <h1>A little more room <em>to learn.</em></h1>
          <p>Give every course a home. Keep lectures, readings, and assignments together in one private workspace that’s ready when you are.</p>
          <Button asChild className="landing-cta"><Link href="/sign-in">Open your workspace <ArrowRight size={18} aria-hidden /></Link></Button>
        </div>
        <div className="landing-art" aria-hidden="true">
          <div className="art-orbit art-orbit-one" /><div className="art-orbit art-orbit-two" />
          <div className="art-orbit art-orbit-three" /><div className="art-sun" />
          <div className="paper paper-back" /><div className="paper paper-middle" />
          <div className="paper paper-front">
            <BookOpen size={35} strokeWidth={1.2} /><div className="paper-heading" />
            <div className="paper-line" /><div className="paper-line paper-line-short" />
            <div className="paper-rule" /><div className="paper-line" /><div className="paper-line" />
            <div className="paper-line paper-line-short" />
          </div>
          <div className="art-lock"><LockKeyhole size={23} strokeWidth={1.5} /></div>
        </div>
      </section>
      <section className="landing-features" aria-label="Workspace features">
        <div className="landing-feature"><FolderOpen aria-hidden size={21} /><div><h2>One home per course</h2><p>Give each class its own workspace.</p></div></div>
        <div className="landing-feature"><FileText aria-hidden size={21} /><div><h2>Materials within reach</h2><p>Save, organize, and download your files.</p></div></div>
        <div className="landing-feature"><LockKeyhole aria-hidden size={21} /><div><h2>Private by default</h2><p>Only you can access your library.</p></div></div>
      </section>
    </main>
  </div>;
}
