// Self-hosted fonts (no Google Fonts or CDN requests — PRIV-01). Latin: Source Serif 4 + IBM Plex.
// Chinese: KingHwa OldSong (京華老宋体 v2.002, D-032), split by unicode-range so a page downloads only the
// characters it shows; only weight 400 exists. Noto SC is no longer bundled; it stays in the font stacks only
// for readers who have it installed.
import '@fontsource/source-serif-4/400.css'
import '@fontsource/source-serif-4/600.css'
import '@fontsource/source-serif-4/700.css'
import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/ibm-plex-mono/400.css'
import '@fontsource/ibm-plex-mono/500.css'

// The KingHwa @font-face list is ~270 KB gzipped (one rule per chunk): load it as its own stylesheet after
// the app's CSS instead of blocking first paint; Chinese shows in a fallback face until it arrives (font-display: swap).
void import('@chinese-fonts/jhlst/dist/京華老宋体v2_002/result.css')
