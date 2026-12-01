# D-033 prototype (Claude Design, project 14a35061-60aa-49b8-9c81-347060a417c5)

Design reference only: inline styles and a template runtime. Rebuild in `web/` with CSS modules and tokens; never
copy markup. Content in these files is sample text.

Open: `cd design/prototype-d033 && python3 -m http.server <your port>` then
`http://127.0.0.1:<port>/Prototype.dc.html` (desktop, 1280) or `.../Prototype%20Phone.dc.html` (390px frame).
Switch page without clicking: `localStorage.setItem('cain-proto', JSON.stringify({page:'latest'}))` (phone key
`cain-proto-phone`), then reload. Pages: home article latest top voices glossary entry saved people sources.
Rendered references: `screenshots/ref/p-<page>.png` (desktop), `ph-<page>.png` (phone), `p-search.png`,
`p-review.png`.

| Page | Prototype.dc.html lines | Prototype Phone.dc.html lines |
| --- | --- | --- |
| Masthead + search panel | 22–69 | 27–32, sheet 175–219 |
| Home | 73–107 | 33–61 |
| Article | 109–136 | 62–78 |
| Latest | 138–156 | 79–90 |
| Top | 158–164 | 91–95 |
| Voices (1a watermark) | 166–172 | 96–100 |
| Glossary | 174–191 | 101–113 |
| Entry | 193–217 | 114–127 |
| Saved | 219–230 | 128–140 |
| People | 232–245 | 141–152 |
| Sources | 247–258 | 153–160 |
| Footer | 260 | 161 |
| Review overlay | 262–283 | (in the Saved block / logic) |
| Behaviour (logic class) | 285–454 (`renderVals` 375+) | 220–401 (`renderVals` 310+) |

Intent notes: `All Screens.dc.html` round 2 (the `<li>` list at the top and the caption under each frame).
Owner decisions: docs/DECISIONS.md D-033.
