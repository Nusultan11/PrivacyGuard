---
name: usability-engineering
description: Make the PrivacyGuard window clear, honest, and accessible for non-technical Russian-speaking users. Use when changing app/static, user-facing messages in messages.py or the T table in app.js, a user flow, confirmations, progress or error states, or the README and user guides.
---

# Usability Engineering

## Activate when

- A change alters what the user sees, reads, or does.

## Rules

1. Each screen answers: what happened, what is protected, what to do next.
2. Plain Russian. No error codes, English, or jargon (token, regex, Vault, worker). Dynamic strings in the `T` table; server messages in `messages.py`.
3. Error message: what happened and how to fix it, next to the cause, with focus moved to it. No blame, humour, or "invalid".
4. Never hide a limit: missed names, partial coverage, TXT-only output, unrestorable PDF.
5. Confirm irreversible or sensitive actions and name the consequence: deleting history, showing restored values (`SR-08`).
6. Every control performs a real operation; a disabled control says why.
7. Long work shows progress; the window never appears frozen.
8. WCAG 2.2 AA: keyboard order matches reading order; visible focus not hidden; accessible names; contrast 4.5:1; pointer targets at least 24×24 px; status changes announced (`aria-live`); `prefers-reduced-motion`; 375 px without horizontal scroll.
9. No framework, build step, or external resource; CSP `'self'` (D-10).
10. Keep README, [guide.md](../../../docs/user/guide.md), and [guide.ru.md](../../../docs/user/guide.ru.md) worded like the window.

## Critical failure modes

- Success shown before verification finished.
- Technical exception text in the window.
- Focus lost after a dialog closes or content updates.

## Done when

Each affected flow (success, rejection, confirmation, restore) is exercised in the installed window with keyboard only and at 375 px; console shows no errors or CSP violations (`QR-09`).

Sources: W3C WCAG 2.2; GOV.UK Design System (error message, validation pattern); Nielsen, 10 Usability Heuristics.
