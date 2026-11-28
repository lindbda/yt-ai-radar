# YT-AI Radar — Custom Design System (`DESIGN.md`)

**Name:** Bioluminescent Command Radar  
**Source Shortlist (from [styles.refero.design](https://styles.refero.design)):**
1. **Factory** (*"Terminal war room at midnight"*) → **Typography & Telemetry Hierarchy**
2. **Metaview** (*"Bioluminescent control room"*) → **Color Palette & Radar Bloom Atmosphere** *(paired with **Podscan.fm** emerald/paper tokens for Light Mode)*
3. **Raycast** (*"Midnight command center, coral neon"*) → **Tactile Keycap Shadows, Glass Command Dock & Coral Punctuation**

---

## 1. Typography (from Factory)
- **Display & Body:** `'Geist', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif`
  - Weights: `400`, `500`, `600`, `700`
  - Tight negative tracking on headings: `-0.035em` (hero `h1`), `-0.02em` (section/card headings)
- **Telemetry, Badges, Metadata & Eyebrows:** `'Geist Mono', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace`
  - Weights: `400`, `500`, `600`
  - Used with `font-variant-numeric: tabular-nums` for scores (`8.82/10`), counts, durations, dates, and `11px` uppercase tracked eyebrows (`letter-spacing: 0.08em`).

---

## 2. Color Palette (from Metaview + Raycast Punctuation)

### Dark Mode — Bioluminescent Control Room (Default)
| Token | Hex | Role |
| :--- | :--- | :--- |
| `--bg` | `#000a06` | Deep Forest abyssal page canvas |
| `--surface` | `#0a1a14` | Pine Bark primary card & dock surface |
| `--surface-2` | `#10241c` | Elevated recessed input wells & inner pills |
| `--surface-3` | `#161818` | Charcoal overlay & hover lift |
| `--border` | `#183328` | Subtle pine hairline border |
| `--border-strong` | `#244b3b` | Focused / active hairline border |
| `--text` | `#ffffff` | Primary Paper White headings & copy |
| `--text-soft` | `#d9d9d9` | Silver body copy |
| `--muted` | `#828282` | Smoke metadata & secondary labels |
| `--accent` | `#7affb4` | Electric Mint live radar signal, active tabs, Must-Watch glow |
| `--accent-ink` | `#001a10` | Deep ink text inside solid mint fills |
| `--coral` | `#ff6363` | Raycast Coral Pulse (alerts, `#sponsored-tool`, reset hover) |
| `--amber` | `#fbbf24` | Useful Skim (`5–7`) & Rank #1 gold |
| `--slate` | `#94a3b8` | Skip / Light (`1–4`) |

- **Signature Radial Bloom:** `radial-gradient(ellipse 80% 50% at 50% -10%, rgba(16, 94, 66, 0.38) 0%, rgba(10, 58, 43, 0.16) 45%, rgba(0, 10, 6, 0) 78%)`

### Light Mode — Paper Signal Console (Podscan.fm-inspired)
| Token | Hex | Role |
| :--- | :--- | :--- |
| `--bg` | `#f4f5f4` | Crisp fog paper canvas |
| `--surface` | `#ffffff` | Pure card surface |
| `--surface-2` | `#edf2ef` | Subtle mint-tinted wells |
| `--border` | `#d8e2dc` | Ash hairline border |
| `--text` | `#18181b` | Onyx Ink primary text |
| `--muted` | `#52525b` | Graphite secondary text |
| `--accent` | `#059669` | Emerald Signal primary accent |
| `--coral` | `#dc2626` | Alert / sponsored punctuation |

---

## 3. Surfaces, Shadows & Radii (from Raycast)
- **Tactile Keycap Button Stack:**  
  `box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08), 0 0 0 1px rgba(255, 255, 255, 0.10), inset 0 -1px 0 rgba(0, 0, 0, 0.35);`
- **Hairline Card Ring:**  
  `box-shadow: 0 0 0 1px rgba(122, 255, 180, 0.06) inset, 0 12px 32px rgba(0, 0, 0, 0.45);`
- **Radii:** Badges `6px` · Buttons/Inputs `8px` · Channel Cards `12px` · Video Cards `16px` · Pills `9999px`
- **Grid:** `1360px` max-width · `8px` spacing ladder · zero horizontal overflow (`min-width: 0` on all flex/grid text containers).
