import { ChatApp } from "./components/ChatApp";

/**
 * Single-page NCGTC Assistant — one frontend, one port.
 * Left: chat history sidebar (new chat, switch, remove-from-list).
 * Right: message thread + composer (send + attach a document).
 */
export default function App() {
  return <ChatApp />;
}
