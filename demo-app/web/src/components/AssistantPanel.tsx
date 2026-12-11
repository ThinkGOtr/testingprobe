// Bayi asistanı: başlıktaki "Asistan" düğmesi + sağdan açılan sohbet paneli.
// Not: bu bileşendeki elemanlar bilerek data-testid taşımaz. data-testid listesi mobil/masaüstü
// sürümlerle paylaşılan kimlik sözleşmesidir (kimlikler.json); asistan yalnız web'dedir.
// Sunucuda model anahtarı yoksa (/asistan/durum → etkin: false) düğme hiç görünmez.
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type AssistantTurn } from "../api";

const SUGGESTIONS = [
  "Hangi kampanyalar var?",
  "Minimum sipariş tutarı ne kadar?",
  "Portakal gazozundan 7 adet alırsam kaç bedava?",
  "Son siparişimin tutarı ne?",
];
const MAX_LEN = 2000;
const HISTORY_TURNS = 10;

interface ChatMessage {
  rol: AssistantTurn["rol"];
  icerik: string;
  hata?: boolean;
}

export interface AssistantState {
  enabled: boolean;
  open: boolean;
  setOpen: (open: boolean) => void;
  toggle: ReactNode;
}

export function useAssistant(signedIn: boolean): AssistantState {
  const [enabled, setEnabled] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!signedIn) {
      setEnabled(false);
      setOpen(false);
      return;
    }
    let active = true;
    api
      .assistantStatus()
      .then((s) => active && setEnabled(s.etkin))
      .catch(() => active && setEnabled(false));
    return () => {
      active = false;
    };
  }, [signedIn]);

  const toggle = enabled ? (
    <button
      type="button"
      className="btn btn-ghost assistant-toggle"
      aria-expanded={open}
      aria-controls="bayi-asistani"
      onClick={() => setOpen(!open)}
    >
      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.8A8 8 0 1 1 21 12z" />
      </svg>
      <span className="assistant-toggle-label">Asistan</span>
    </button>
  ) : null;

  return { enabled, open, setOpen, toggle };
}

export function AssistantPanel({ state }: { state: AssistantState }) {
  const { enabled, open, setOpen } = state;
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, busy]);

  const send = useCallback(
    async (question: string) => {
      const q = question.trim();
      if (!q || busy) return;
      // Geçmiş yalnız başarılı kullanıcı/asistan çiftlerinden kurulur (sunucu sırayı doğrular).
      const history: AssistantTurn[] = [];
      for (let i = 0; i + 1 < messages.length; i++) {
        const a = messages[i];
        const b = messages[i + 1];
        if (a.rol === "kullanici" && b.rol === "asistan" && !b.hata) {
          history.push({ rol: a.rol, icerik: a.icerik }, { rol: b.rol, icerik: b.icerik });
          i++;
        }
      }
      setMessages((m) => [...m, { rol: "kullanici", icerik: q }]);
      setText("");
      setBusy(true);
      try {
        const r = await api.askAssistant(q, history.slice(-HISTORY_TURNS));
        setMessages((m) => [...m, { rol: "asistan", icerik: r.yanit }]);
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : "Asistana ulaşılamadı.";
        setMessages((m) => [...m, { rol: "asistan", icerik: msg, hata: true }]);
      } finally {
        setBusy(false);
        inputRef.current?.focus();
      }
    },
    [busy, messages],
  );

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void send(text);
  }

  if (!enabled) return null;

  return (
    <section
      id="bayi-asistani"
      className="assistant-panel"
      role="dialog"
      aria-modal="false"
      aria-labelledby="bayi-asistani-baslik"
      hidden={!open}
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
    >
      <header className="assistant-head">
        <div>
          <h2 id="bayi-asistani-baslik">Bayi asistanı</h2>
          <p className="muted">Kampanya, sipariş kuralları ve hesabınızla ilgili sorular</p>
        </div>
        <button
          type="button"
          className="btn btn-ghost assistant-close"
          aria-label="Asistanı kapat"
          onClick={() => setOpen(false)}
        >
          ✕
        </button>
      </header>

      <div className="assistant-log" role="log" aria-live="polite" aria-label="Asistan mesajları" ref={logRef}>
        {messages.length === 0 && (
          <div className="assistant-empty">
            <p className="muted">Merhaba! Size nasıl yardımcı olabilirim? Örneğin:</p>
            <ul className="assistant-suggestions" aria-label="Örnek sorular">
              {SUGGESTIONS.map((s) => (
                <li key={s}>
                  <button type="button" className="assistant-chip" onClick={() => void send(s)}>
                    {s}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {messages.map((m, i) => (
          <div
            key={i}
            className={`assistant-msg ${m.rol === "kullanici" ? "from-user" : "from-bot"}${m.hata ? " is-error" : ""}`}
          >
            <span className="sr-only">{m.rol === "kullanici" ? "Siz: " : "Asistan: "}</span>
            {m.icerik}
          </div>
        ))}
        {busy && (
          <div className="assistant-msg from-bot is-typing" role="status">
            Yanıt hazırlanıyor…
          </div>
        )}
      </div>

      <form className="assistant-form" onSubmit={onSubmit}>
        <label htmlFor="asistan-soru" className="sr-only">
          Asistana sorunuz
        </label>
        <textarea
          id="asistan-soru"
          ref={inputRef}
          rows={2}
          maxLength={MAX_LEN}
          value={text}
          placeholder="Sorunuzu yazın…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send(text);
            }
          }}
        />
        <button type="submit" className="btn btn-primary" disabled={busy || !text.trim()}>
          Gönder
        </button>
      </form>
      <p className="assistant-note muted">
        Asistan yalnızca bilgi verir; sepet ve sipariş işlemlerini portal sayfalarından yapın.
      </p>
    </section>
  );
}
