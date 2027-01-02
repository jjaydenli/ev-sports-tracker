export const ICON_PROPS = { "aria-hidden": true, focusable: false } as const;

export function Chevron({ className }: { className?: string }) {
  return (
    <svg className={className} width="12" height="12" viewBox="0 0 12 12" {...ICON_PROPS}>
      <path
        d="M3 4.5 6 7.5 9 4.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function SortArrow({ up }: { up: boolean }) {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" {...ICON_PROPS}>
      <path d={up ? "M3 8h6L6 4z" : "M3 4h6L6 8z"} fill="currentColor" />
    </svg>
  );
}

/** Two slider rails with knobs: the Filters trigger. */
export function Sliders() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" {...ICON_PROPS}>
      <g fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
        <path d="M2 5h6M12 5h2M2 11h2M8 11h6" />
        <circle cx="10" cy="5" r="1.8" />
        <circle cx="6" cy="11" r="1.8" />
      </g>
    </svg>
  );
}

export function Magnifier() {
  return (
    <svg className="mag" width="16" height="16" viewBox="0 0 16 16" {...ICON_PROPS}>
      <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M10.5 10.5 14 14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

export function Warning() {
  return (
    <svg className="shaky" viewBox="0 0 12 12" {...ICON_PROPS}>
      <path d="M6 1.4 11 10.4H1Z" />
      <path d="M6 4.6v2.6M6 8.8v.1" />
    </svg>
  );
}

/** A row's check circle: a tick, a dash (`mixed`, the All row) or an × (`hide`, a hidden pick). */
export function Tick({ mixed = false, hide = false }: { mixed?: boolean; hide?: boolean }) {
  return (
    <span className="tick">
      {/* Keyed by shape, so a tick that becomes a dash draws again. */}
      <svg key={mixed ? "m" : hide ? "h" : "t"} width="12" height="12" viewBox="0 0 12 12" {...ICON_PROPS}>
        <path
          pathLength={1}
          d={mixed ? "M3 6h6" : hide ? "M3.5 3.5l5 5M8.5 3.5l-5 5" : "M2.5 6.2 5 8.5 9.5 3.5"}
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  );
}
