---
name: Hesabino
description: A Persian-first, local accounting desktop app organized around the Solar Hijri calendar.
colors:
  petrol: "#0d3540"
  petrol-hover: "#164b50"
  nav-text: "#d8e8e2"
  nav-muted: "#99bdb4"
  paper: "#eff5f2"
  surface: "#ffffff"
  surface-alt: "#e2eeea"
  surface-border: "#c8d9d3"
  ink: "#173641"
  muted-ink: "#596f6b"
  teal: "#167d7a"
  teal-deep: "#10635e"
  teal-soft: "#e2efea"
  selection: "#cfe5dd"
  table-heading: "#dce9e4"
  footer: "#e2ece8"
  disabled: "#879b96"
  saffron: "#94620a"
  vermilion: "#b5473e"
  positive: "#177354"
typography:
  display:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "20pt"
    fontWeight: 700
  title:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "12pt"
    fontWeight: 700
  body:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "10pt"
    fontWeight: 400
  navigation:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "10pt"
    fontWeight: 700
  table:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "10pt"
    fontWeight: 700
  label:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "8pt"
    fontWeight: 400
  calendar:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "9pt"
    fontWeight: 400
  today:
    fontFamily: "Tahoma, sans-serif"
    fontSize: "9pt"
    fontWeight: 700
rounded:
  none: "0px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "18px"
components:
  button-primary:
    backgroundColor: "{colors.teal}"
    textColor: "#ffffff"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "10px 14px"
  button-secondary:
    backgroundColor: "{colors.surface-alt}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "9px 12px"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "7px 8px"
  navigation-active:
    backgroundColor: "{colors.teal}"
    textColor: "#ffffff"
    typography: "{typography.navigation}"
    rounded: "{rounded.none}"
    padding: "10px 12px"
  panel:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "16px"
  table-heading:
    backgroundColor: "{colors.table-heading}"
    textColor: "{colors.petrol}"
    typography: "{typography.table}"
    rounded: "{rounded.none}"
    padding: "8px"
  calendar-day:
    backgroundColor: "{colors.surface-alt}"
    textColor: "{colors.ink}"
    typography: "{typography.calendar}"
    rounded: "{rounded.none}"
    padding: "6px 2px"
  calendar-today:
    backgroundColor: "{colors.teal}"
    textColor: "#ffffff"
    typography: "{typography.today}"
    rounded: "{rounded.none}"
    padding: "6px 2px"
---

# Design System: Hesabino

## Overview

**Creative North Star: "Solar Hijri Accounting Almanac"**

The interface treats the Solar Hijri date as the organizing context for real accounting activity. Its visual voice is calm, precise, dependable, and contemporary: pale calendar-paper surfaces and a deep petrol navigation rail make the daily work legible, while teal marks the current day and the most important action.

The calendar is a signature cue, not a replacement for familiar accounting controls. Keep the existing workflows, factual copy, logo, right-to-left Persian presentation, local data model, and visible empty states. The three daily paths—journal entry, invoices, and settlement/check follow-up—remain direct and easy to find.

**Key Characteristics:**
- Solar Hijri chronology paired with real financial activity.
- Persian-first, right-to-left composition and Tahoma typography.
- Restrained petrol, teal, saffron, and vermilion on a light green-white ground.
- Flat, square-edged controls with clear borders and practical density.

## Colors

The palette pairs a stable petrol shell with quiet calendar-paper surfaces; teal is reserved for primary action and current-date emphasis, while saffron, vermilion, and green distinguish financial states.

### Primary
- **Deep Petrol** (`#0d3540`): Persistent navigation and strong structural text.
- **Clear Teal** (`#167d7a`): Primary actions and the current Solar Hijri day.
- **Deep Teal** (`#10635e`): Pressed and emphasized action states.

### Secondary
- **Saffron** (`#94620a`): Warning and caution states.
- **Vermilion** (`#b5473e`): Negative or destructive states.
- **Ledger Green** (`#177354`): Positive financial states.

### Neutral
- **Calendar Paper** (`#eff5f2`): Main workspace background.
- **White Surface** (`#ffffff`): Forms, panels, and table surfaces.
- **Soft Green Surface** (`#e2eeea`): Secondary controls and calendar cells.
- **Petrol Ink** (`#173641`): Main text.
- **Muted Green Ink** (`#596f6b`): Supporting text.
- **Surface Border** (`#c8d9d3`): Full outlines and separators.

### Named Rules
**The Teal Is a Signal Rule.** Keep teal for the primary action, today's date, and positive emphasis; do not use it as general decoration.

## Typography

**Display Font:** Tahoma (with sans-serif fallback)  
**Body Font:** Tahoma (with sans-serif fallback)  
**Label Font:** Tahoma

**Character:** Familiar Persian letterforms, high legibility, and a quiet hierarchy. Keep numeric values and accounting tables crisp; use weight and size, not decorative effects, to distinguish levels.

### Hierarchy
- **Display** (700, 20pt): Page titles.
- **Title** (700, 12pt): Section and panel headings.
- **Body** (400, 10pt): Forms, tables, navigation, and explanatory text.
- **Label** (400, 8pt): Compact calendar weekday labels.

### Named Rules
**The Working-Data Rule.** Do not shrink financial values or form labels below the established body scale to fit; reflow the layout instead.

## Layout

Use a right-to-left application shell with a grouped, collapsible navigation rail on the right and a flexible workspace on the left. Keep the four operational groups visible as clear section headers; show the current group's pages beneath it. The workspace has a horizontally scrollable row of open-page tabs, with a persistent overview tab and a close action on other tabs. Closing the active tab returns to the preceding open tab. On the dashboard, place the wider recent-activity area on the left and the compact Solar Hijri month grid on the right. Keep the four balance summaries in a continuous band and put journal entry, invoices, and settlement/check follow-up in a direct action row.

At compact widths the dashboard work areas stack, with activity first and the calendar second. The navigation condenses below 900px; dashboard metrics use a two-column arrangement below 1050px; form grids reflow below 900px and 1100px. The main window keeps a 760px minimum where the display allows it, while internal dialogs can shrink to their own minimum sizes and long content remains scrollable. Preserve the full seven-column calendar and readable Persian labels at each size.

## Elevation & Depth

The interface is flat by design. Separate regions with pale tonal surfaces, complete borders, and spacing; do not add decorative shadows or floating-card effects.

**The Surface-First Rule.** Use color and a full outline to establish hierarchy; reserve depth effects for a real interaction requirement.

## Shapes

Use square-edged native Tk controls with no decorative corner radius. Panels use complete, fine borders; calendar day cells use a regular seven-column rhythm and a filled teal treatment only for today.

## Components

### Buttons
- **Shape:** Square native control (`0px` radius).
- **Primary:** Teal fill, white bold text, and 14px × 10px padding; reserve for the highest-priority action.
- **Secondary:** Soft green surface, petrol text, and a fine native border.
- **States:** Use the existing teal hover/pressed map and preserve visible keyboard focus.

### Cards / Containers
- **Background:** White surface on calendar paper.
- **Border:** Full surface-border outline; no shadow.
- **Internal Padding:** 16px for work panels and 18px × 14px for balance cells.
- **Metric band:** One continuous four-part strip separated by fine rules, not a stack of isolated hero cards.

### Inputs / Fields
- **Style:** White field, right-aligned Persian input, fine surface border, and 8px × 7px padding.
- **Focus:** Keep native keyboard focus visible; do not replace it with color alone.

### Navigation
- **Style:** Persistent petrol rail on the right with light Persian text and four collapsible operational groups.
- **Active:** Teal fill with white text; inactive items remain quiet and readable.
- **Compact:** Retain the right-side orientation and condense labels before hiding navigation; preserve the user's expanded/collapsed group state through resizes.
- **Workspace tabs:** Keep the open pages in a horizontal, scrollable strip; the overview cannot be closed and closing the active page returns to its preceding open page.

### Solar Hijri Calendar
The signature component is a compact, real month grid. Keep seven weekday columns, mark the actual current date in teal, and leave dates blank when the book has no recorded activity; never fabricate activity to fill the dashboard.

## Do's and Don'ts

### Do:
- **Do** keep all screens right-to-left and preserve the Solar Hijri and rial conventions.
- **Do** make the journal, invoice, and settlement/check paths immediately reachable.
- **Do** show actual accounting data and honest empty states.
- **Do** keep the seven-column calendar intact when the dashboard reflows.

### Don't:
- **Don't** replace standard forms, tables, or navigation with the calendar metaphor.
- **Don't** use teal as decoration outside the primary action, current date, and positive emphasis.
- **Don't** add unsupported cloud, real-time, or automatic-data claims.
- **Don't** introduce rounded cards, decorative shadows, or invented dashboard activity.
