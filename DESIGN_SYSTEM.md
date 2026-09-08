# DESIGN_SYSTEM

## Tokens (`apps/web/src/tokens.css` convention)
--bg:#0b0f17; --panel:#121826; --text:#e6ebf4; --muted:#93a0b8;
--accent:#4f8cff; --ok:#2fbf71; --warn:#e5a13d; --bad:#e5534b;
--radius:10px; --gap:12px; font: Inter/system.

## Components
Button (primary/ghost/danger), Card, Table (sticky header), Modal (focus trap),
Nav (sidebar), Badge (status colors), Form (labels, inline errors), Toast,
Empty/Loading/Error states, Workflow stepper (✓/●/○), SSE event feed.

## A11y
Contrast>=4.5, keyboard-navigable nav/modals, visible focus rings,
aria-live for pipeline events, reduced-motion media query, responsive mobile UX.
