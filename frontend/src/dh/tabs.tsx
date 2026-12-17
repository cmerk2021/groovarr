import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import "./tabs.css";

/** Controlled tab bar with a mark that slides to the chosen tab. */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  kind = "line",
  label = "Tabs",
}: {
  tabs: { key: T; label: ReactNode }[];
  value: T;
  onChange: (v: T) => void;
  kind?: "line" | "pill";
  label?: string;
}) {
  const list = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const el = list.current;
    if (!el) return;
    const place = () => {
      const tab = el.querySelector<HTMLElement>('[aria-selected="true"]');
      if (!tab) return;
      el.style.setProperty("--x", String(tab.offsetLeft));
      el.style.setProperty("--w", String(tab.offsetWidth));
      el.style.setProperty("--on", "1");
    };
    place();
    const watch = new ResizeObserver(place);
    watch.observe(el);
    return () => watch.disconnect();
  }, [value, tabs.length]);

  useEffect(() => {
    const frame = requestAnimationFrame(() => setReady(true));
    return () => cancelAnimationFrame(frame);
  }, []);

  const move = (event: KeyboardEvent, index: number) => {
    const last = tabs.length - 1;
    const map: Record<string, number> = {
      ArrowRight: index === last ? 0 : index + 1,
      ArrowLeft: index === 0 ? last : index - 1,
      Home: 0,
      End: last,
    };
    const to = map[event.key];
    if (to === undefined) return;
    event.preventDefault();
    list.current?.querySelectorAll<HTMLElement>('[role="tab"]')[to]?.focus();
    onChange(tabs[to].key);
  };

  return (
    <div className="dh-tabs" data-kind={kind} style={{ marginBottom: kind === "line" ? 16 : 16 }}>
      <div className="dh-tabs-list" role="tablist" aria-label={label} ref={list} data-ready={ready ? "" : undefined}>
        {tabs.map((t, i) => (
          <button
            type="button"
            role="tab"
            key={t.key}
            aria-selected={t.key === value}
            tabIndex={t.key === value ? 0 : -1}
            onClick={() => onChange(t.key)}
            onKeyDown={(e) => move(e, i)}
          >
            {t.label}
          </button>
        ))}
        <i className="dh-tabs-mark" aria-hidden="true" />
      </div>
    </div>
  );
}
