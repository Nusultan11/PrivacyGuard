---
name: product-ux
description: Decide what PrivacyGuard should do for non-technical users and build the window clearly, honestly, and accessibly. Use when choosing or prioritizing a feature, changing a user flow, app/static (HTML, CSS, app.js), the T table, user-facing messages in messages.py, confirmations, progress, empty or error states, or the README and user guides.
---

# Product, Frontend, UI/UX

## Activate when

- A change alters what the user can do, sees, or reads.

## Product decisions

1. Name the user problem and the flow step it blocks (install, intake, review, protect, restore, history). No observed problem: do not build.
2. Rank by user harm removed, then frequency, risk, and maintenance cost. Fix an existing flow before adding a feature.
3. Reject options, settings, and screens that only shift a decision to the user.

## Interface rules

4. Each screen answers: what happened, what is protected, what to do next. One primary action per step.
5. Plain Russian; no codes, English, or jargon (token, regex, Vault, worker). Dynamic strings in `T`; server messages in `messages.py`.
6. Error: cause and fix, next to its source, focus moved to it. No blame or "invalid".
7. Never hide a limit: missed names, partial coverage, TXT-only output, unrestorable PDF.
8. Confirm irreversible or sensitive actions and name the consequence (`SR-08`).
9. Every control performs a real operation; a disabled control says why. No placeholders.
10. Handle loading, success, failure, empty, expired session, and lost server states. Long work shows progress; the window never freezes. Re-render only what changed.
11. Visual design: system font, one accent colour, spacing scale, hierarchy by size and weight. No decorative gradients, card grids, or motion without meaning.
12. WCAG 2.2 AA: reading-order focus, visible focus, accessible names, contrast 4.5:1, targets ≥ 24×24 px, `aria-live` status, `prefers-reduced-motion`, 375 px without horizontal scroll.
13. No framework, build step, inline script, or external resource; CSP `'self'` (D-10).
14. Keep README, [guide.md](../../../docs/user/guide.md), and [guide.ru.md](../../../docs/user/guide.ru.md) worded like the window.

## Critical failure modes

- Success shown before verification finished.
- Exception text in the window.
- Focus lost after a dialog closes or content updates.

## Done when

Each affected flow (success, rejection, confirmation, restore) is exercised in the installed window by keyboard and at 375 px; console has no errors or CSP violations (`QR-09`).

Sources: W3C WCAG 2.2; GOV.UK Design System (error messages, question pages); Nielsen, 10 Usability Heuristics; web.dev (INP, rendering); MDN ARIA live regions.
