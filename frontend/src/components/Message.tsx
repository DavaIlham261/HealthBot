// Satu pesan. Pertanyaan pengguna ditampilkan apa adanya; jawaban asisten dirender
// sebagai Markdown (daftar, huruf tebal, dst.) dan diikuti tautan sumbernya.

import Markdown from "react-markdown";
import type { ChatMessage } from "../types";
import { isHttpUrl, sourceHost, sourceLabel } from "../utils";

export default function Message({ message }: { message: ChatMessage }) {
  if (message.role === "user") {
    return <div className="msg-user">{message.content}</div>;
  }

  const sources = message.sources.filter(isHttpUrl);
  const waiting = message.pending && message.content === "";

  return (
    <article className="msg-bot">
      {waiting ? (
        <p className="typing" role="status">
          <span className="sr-only">Sedang menyusun jawaban</span>
          <i />
          <i />
          <i />
        </p>
      ) : (
        <div className="prose">
          {/* react-markdown tidak merender HTML mentah, jadi aman dari XSS. */}
          <Markdown
            components={{
              // Semua tautan di dalam jawaban dibuka di tab baru.
              a: ({ node: _node, ...rest }) => <a {...rest} target="_blank" rel="noopener noreferrer" />,
            }}
          >
            {message.content}
          </Markdown>
        </div>
      )}

      {message.error && (
        <p className="msg-error" role="alert">
          {message.error}
        </p>
      )}

      {sources.length > 0 && (
        <div className="sources">
          <p className="sources-title">Sumber</p>
          <ul>
            {sources.map((url) => (
              <li key={url}>
                <a href={url} target="_blank" rel="noopener noreferrer" title={url}>
                  <span className="source-name">{sourceLabel(url)}</span>
                  <span className="source-host">{sourceHost(url)}</span>
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}
