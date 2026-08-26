import { useEffect, useMemo, useState } from "react";
import { BrandLogo } from "./BrandLogo";

type Props = {
  onSelect: (prompt: string) => void;
  disabled?: boolean;
};

/** Larger pool — 5 shown at a time, rotated every 5s. */
const ALL_STARTERS = [
  "What is a credit guarantee scheme?",
  "Eligibility for lending institutions",
  "How do I contact NCGTC?",
  "What is ECLGS?",
  "What does NCGTC do?",
  "Guarantee fee for MSME schemes",
  "Who can join as a Member Lending Institution?",
  "Documents required for credit guarantee",
  "Difference between ECLGS and CGTMSE",
  "Where can I find NCGTC circulars?",
  "What is the role of NCGTC under DFS?",
  "How is guarantee cover calculated?",
  "MSME eligibility for credit guarantee",
  "How do I raise a grievance with NCGTC?",
  "Board and organization of NCGTC",
];

const VISIBLE = 5;
const ROTATE_MS = 5000;

function pickBatch(offset: number): string[] {
  const out: string[] = [];
  for (let i = 0; i < VISIBLE; i += 1) {
    out.push(ALL_STARTERS[(offset + i) % ALL_STARTERS.length]);
  }
  return out;
}

export function StarterPrompts({ onSelect, disabled = false }: Props) {
  const [batchIndex, setBatchIndex] = useState(0);
  const [animKey, setAnimKey] = useState(0);
  const [clicked, setClicked] = useState<string | null>(null);
  const [paused, setPaused] = useState(false);

  const prompts = useMemo(() => pickBatch(batchIndex * VISIBLE), [batchIndex]);

  useEffect(() => {
    if (paused || disabled) return;
    const id = window.setInterval(() => {
      setBatchIndex((n) => n + 1);
      setAnimKey((k) => k + 1);
    }, ROTATE_MS);
    return () => window.clearInterval(id);
  }, [paused, disabled]);

  function handleSelect(prompt: string) {
    if (disabled) return;
    setClicked(prompt);
    // Brief click pulse, then fire the chat send.
    window.setTimeout(() => {
      onSelect(prompt);
      setClicked(null);
    }, 220);
  }

  return (
    <div className="flex h-full flex-col items-center justify-center px-6 py-12">
      <div className="anim-rise w-full max-w-xl text-center">
        <div className="glass-panel-strong mx-auto flex h-[4.5rem] w-[4.5rem] items-center justify-center rounded-2xl p-2">
          <BrandLogo size={52} />
        </div>
        <h1 className="mt-5 text-2xl font-bold tracking-tight text-deep">
          How can I help you today?
        </h1>
        <p className="mx-auto mt-2 max-w-md text-[15px] leading-[1.55] text-text-muted">
          Ask about credit guarantee schemes, eligibility, or how to reach NCGTC. You can also
          attach a document below.
        </p>

        <div
          key={animKey}
          className="starter-grid mt-8 grid gap-2.5 sm:grid-cols-1"
          aria-live="polite"
          onMouseEnter={() => setPaused(true)}
          onMouseLeave={() => setPaused(false)}
          onFocusCapture={() => setPaused(true)}
          onBlurCapture={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
              setPaused(false);
            }
          }}
        >
          {prompts.map((prompt, i) => {
            const isClicked = clicked === prompt;
            return (
              <button
                key={`${animKey}-${prompt}`}
                type="button"
                disabled={disabled}
                onClick={() => handleSelect(prompt)}
                style={{ animationDelay: `${60 + i * 55}ms` }}
                className={[
                  "starter-chip glass-panel-strong rounded-xl px-4 py-3.5 text-left text-sm font-bold text-deep",
                  "disabled:opacity-40",
                  isClicked ? "starter-chip--clicked" : "",
                ].join(" ")}
              >
                {prompt}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
