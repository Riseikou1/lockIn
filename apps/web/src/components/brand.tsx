import Link from 'next/link';
import { BookOpen } from 'lucide-react';

export function Brand({ href = '/' }: { href?: string }) {
  return <Link href={href} className="brand" aria-label="AI Buddy home">
    <span className="brand-mark"><BookOpen aria-hidden size={18} strokeWidth={1.8} /></span>
    <span>AI Buddy<span className="brand-period">.</span></span>
  </Link>;
}
