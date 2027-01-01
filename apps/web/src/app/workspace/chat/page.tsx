import { ChatWorkspace } from '@/components/chat-workspace';

export default async function ChatPage({ searchParams }: { searchParams: Promise<{ thread?: string; folder?: string }> }) {
  const { thread, folder } = await searchParams;
  return <ChatWorkspace initialThread={thread} context={folder ? { scope: 'folder', targetId: folder } : undefined} />;
}
