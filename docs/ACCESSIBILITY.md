# Accessibility Audit & Improvements

## Before & After Summary

| Metric / Check | Baseline (Before) | After Semantic Fixes |
| --- | --- | --- |
| **ESLint (`eslint-plugin-jsx-a11y`)** | 4 errors, 0 warnings | **0 errors, 0 warnings** |
| **axe-core: Overview** | 0 violations | **0 violations** |
| **axe-core: Company Research** | 2 critical (`select-name`) | **0 violations** |
| **axe-core: Paper Portfolio** | 0 violations | **0 violations** |
| **axe-core: Quarantine** | 1 critical (`select-name`) | **0 violations** |
| **axe-core: Data Status** | 0 violations | **0 violations** |
| **Lighthouse Accessibility (`/`)** | 100 / 100 | **100 / 100** |
| **Keyboard-only Tab & Form Check** | Not automated | **Passed** (`SELECT,BUTTON,A,INPUT,TEXTAREA,BODY`, live feed typable without mouse) |
| **Backend & Integration (`pytest`)** | 17 passed | **17 passed** |
| **Frontend Build (`vite build`)** | 0 errors | **0 errors** |

## Fixes Applied (Semantic & Testing Only)
1. **Form Labels & Controls**:
   - Associated every `<label>` in `CompanyPage.jsx` with its control via `htmlFor` + `id` (`#feed-title`, `#feed-source`, `#feed-ticker`, `#feed-text`), added `aria-required="true"` on the required feed text field, and linked validation/API errors with `aria-describedby`.
   - Added explicit `aria-label` attributes to header `<select>` controls (`Select company` in `CompanyPage.jsx`, `Filter quarantine log by detection layer` in `QuarantinePage.jsx`).
2. **Landmarks, Skip Link & Heading Hierarchy**:
   - Added a keyboard-only `.skip-link` (`Skip to main content`) targeting `<main id="main-content">`.
   - Added `aria-label="Primary"` on `<nav>` and ensured one `<h1>` per page with no skipped heading levels (converted `Key Risks` and `What Would Change View` labels in `CompanyPage.jsx` from `<div>` to `<h3>`).
3. **Navigation, Toggles & Button Types**:
   - Added `aria-current="page"` on the active navigation tab and `aria-pressed` on `Listen to Judge Brief`, `English`, and `Hindi` toggles.
   - Added explicit `type="button"` on all non-submit buttons.
4. **Tables**:
   - Added `scope="col"` on every `<th>` and `aria-label` on every `<table>` across `OverviewPage.jsx`, `PortfolioPage.jsx`, `QuarantinePage.jsx`, and `StatusPage.jsx`.
5. **Charts**:
   - Wrapped Recharts `<LineChart>` containers in `role="img"` with dynamic `aria-label` summaries built from the real fetched price/equity/drawdown data (date range, start, and end values), paired with `.sr-only` text summaries.
6. **Language, Document Title & Focus Management**:
   - Verified `<html lang="en">` in `frontend/index.html`, set `lang="hi"` on Hindi summary text when active, updated `document.title` per tab, and moved keyboard focus to the page `<h1>` on tab switches.
7. **Live Regions, Focus Styles & Motion**:
   - Added `role="alert"` on error banners and `aria-live="polite"` on loading messages, status notices, and the live re-run step trace.
   - Added high-contrast `:focus-visible` outlines on links, buttons, and dark-header nav tabs, plus `@media (prefers-reduced-motion: reduce)` handling.
   - Verified computed WCAG AA contrast ratios across all active foreground/background pairs (no colour changes were required; all active pairs exceed 4.5:1) and verified no controls are smaller than 24x24px.

## Visual Comparison & What Remains
- Baseline and post-fix screenshots (`scratch/baseline_screenshots/` vs `scratch/after_screenshots/`) show identical layout, colours, and typography (`overview.png` is byte-for-byte identical at `154,299` bytes).
- **What remains**: Automated Lighthouse was measured on the default `/` route (`100/100`), while `axe-core` and keyboard checks covered all 5 pages. Manual screen-reader testing (NVDA/VoiceOver) can be performed during final QA.
