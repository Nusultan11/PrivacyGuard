---
name: product-ux
description: Decide what PrivacyGuard should do for non-technical users and build the window clearly, honestly, and accessibly. Use when choosing or prioritizing a feature, changing a user flow, app/static (HTML, CSS, app.js), the T table, user-facing messages in messages.py, confirmations, progress, empty or error states, or the README and user guides.
---

# Product, Frontend, UX

## Purpose
Every change to what the user can do, see, or read solves an observed user problem and states limits honestly.

## Activate when
- A change touches `app/static/`, `messages.py`, the `T` table, README, or the user guides.

## Decision rules
1. Name the user problem and the flow step it blocks (install, intake, review, protect, restore, history). No observed problem: do not build.
2. Rank by user harm removed, then frequency, risk, maintenance cost. Fix an existing flow before adding a feature.
3. Reject options, settings, and screens that only move a decision to the user.
4. Each screen answers: what happened, what is protected, what to do next. One primary action per step.
5. Errors state cause and fix next to their source; focus moves to them. No blame, no "invalid".
6. A confirmation names its consequence (`SR-08`); a disabled control says why.
7. Handle loading, success, failure, empty, expired session, and lost server. Long work shows progress; re-render only what changed.
8. Visual design: system font, one accent colour, a spacing scale, hierarchy by size and weight; no decorative motion.

## Requirements
- AGENTS.md §3 (plain Russian, `T` table, D-10) and §4.3 (window UI row).
- WCAG 2.2 AA: contrast 4.5:1, targets ≥ 24×24 px, focus order equals reading order, focus not obscured, `aria-live` for status.
- State limits where they apply: missed names, partial coverage, TXT-only output, unrestorable PDF.

## Prohibited
- Success shown before verification finished.
- Exception text, error codes, or words like token, regex, Vault, worker in the window.
- Focus lost after a dialog closes or content updates.

## Verification
- Installed window for every changed flow (`QR-09`): success, rejection, confirmation; console free of errors and CSP violations; 375 px without horizontal scroll; keyboard-only pass.
- README and both user guides use the window's exact wording.
