---
name: product-ux
description: Decide what PrivacyGuard should do for non-technical users and build the window clearly, honestly, and accessibly. Use when choosing or prioritizing a feature, changing a user flow, app/static (HTML, CSS, app.js), the T table, user-facing messages in messages.py, confirmations, progress, empty or error states, or the README and user guides.
---

# Product, Frontend, UI/UX

## Activate when

- A change alters what the user can do, sees, or reads. Mandatory window rules: AGENTS.md §3, §5.

## Product decisions

1. Name the user problem and the flow step it blocks (install, intake, review, protect, restore, history). No observed problem: do not build.
2. Rank by user harm removed, then frequency, risk, and maintenance cost. Fix an existing flow before adding a feature.
3. Reject options, settings, and screens that only shift a decision to the user.

## Interface rules

4. Each screen answers: what happened, what is protected, what to do next. One primary action per step.
5. Avoid words like token, regex, Vault, worker. Server messages go in `messages.py`.
6. Error: cause and fix, next to its source, focus moved to it. No blame or "invalid".
7. Limits to state where they apply: missed names, partial coverage, TXT-only output, unrestorable PDF.
8. A confirmation names the consequence (`SR-08`). A disabled control says why.
9. Handle loading, success, failure, empty, expired session, and lost server. Long work shows progress; the window never freezes. Re-render only what changed.
10. Visual design: system font, one accent colour, spacing scale, hierarchy by size and weight. No decorative gradients, card grids, or motion without meaning.
11. WCAG 2.2 AA beyond §5: contrast 4.5:1, targets ≥ 24×24 px, focus order equals reading order, focus not obscured, `aria-live` for status.

## Critical failure modes

- Success shown before verification finished.
- Exception text in the window.
- Focus lost after a dialog closes or content updates.

Sources: W3C WCAG 2.2; GOV.UK Design System (error messages, question pages); Nielsen, 10 Usability Heuristics; web.dev (INP, rendering); MDN ARIA live regions.
