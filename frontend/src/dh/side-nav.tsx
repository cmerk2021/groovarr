import { Fragment, useLayoutEffect, useRef, type MouseEvent } from "react";
import "./side-nav.css";

export interface SideNavItem {
  href: string;
  label: string;
  tag?: string | number;
}
export interface SideNavGroup {
  title: string;
  items: SideNavItem[];
}

export function SideNav({
  groups,
  current,
  onNavigate,
  label = "Sections",
}: {
  groups: SideNavGroup[];
  current: string | undefined;
  onNavigate?: (href: string, event: MouseEvent) => void;
  label?: string;
}) {
  const nav = useRef<HTMLElement>(null);
  const first = useRef(true);

  useLayoutEffect(() => {
    const element = nav.current;
    if (!element) return;
    const place = (animate: boolean) => {
      const chosen = element.querySelector<HTMLElement>("a[aria-current]");
      if (!chosen) return;
      element.toggleAttribute("data-still", !animate);
      element.style.setProperty("--dh-sidenav-top", chosen.offsetTop + "px");
      element.setAttribute("data-ready", "");
    };
    place(!first.current);
    first.current = false;
    const watcher = new ResizeObserver(() => place(false));
    watcher.observe(element);
    return () => watcher.disconnect();
  }, [current]);

  return (
    <nav className="dh-sidenav" aria-label={label} ref={nav}>
      {groups.map((group) => (
        <Fragment key={group.title}>
          <p>{group.title}</p>
          {group.items.map((item) => (
            <a
              key={item.href}
              href={item.href}
              aria-current={item.href === current ? "page" : undefined}
              onClick={(event) => onNavigate?.(item.href, event)}
            >
              {item.label}
              {item.tag != null && <b>{item.tag}</b>}
            </a>
          ))}
        </Fragment>
      ))}
    </nav>
  );
}
