# Nodemere offer page history

These local snapshots preserve the editable page and its styles. The working page lives in `src/pages/OfferPage.jsx` and `src/pages/OfferPage.css`. The snapshots share the app’s existing route, fonts, and logo.

| Design | Description |
| --- | --- |
| [Dark](versions/dark/) | Original editable design with dark panels and pink and purple accents. |
| [Blue and white](versions/blue-and-white/) | First white panels and blue icons with the original dark header. Reconstructed and checked against the original build. |
| [Document grid](versions/document-grid/) | Continuous navy background, centered header, boxed monthly and annual tables, and a scrolling layout. |
| [Black viewport](versions/black-viewport/) | Full document fitted to the window with a pure black background and no reserved scrollbar space. |
| [Stacked screenshot 1.0.3](screenshots/1.0.3.png) | Full page with both introductory panels, product payout tables and Lead Intelligence before the introductory panels were removed. |
| [Duet screenshot 1.0.4](screenshots/1.0.4.png) | Product tables and conditions on the left, Lead Intelligence and the example on the right. |
| [Panorama screenshot 1.0.5](screenshots/1.0.5.png) | Three product tables across the top, a wide Lead Intelligence panel and a four-column footer. |
| [Briefing screenshot 1.0.6](screenshots/1.0.6.png) | Navy header and Lead Intelligence first, followed by one commission table comparing all three products. |
| [Duet screenshot 1.0.7](screenshots/1.0.7.png) | Updated Lead Intelligence copy and Uncapped earnings, 1920 × 1080. |
| [Panorama screenshot 1.0.8](screenshots/1.0.8.png) | Updated Lead Intelligence copy and Uncapped earnings, 1920 × 1080. Reference for the portrait options below. |
| [Briefing screenshot 1.0.9](screenshots/1.0.9.png) | Updated Lead Intelligence copy and Uncapped earnings, 1920 × 1080. |
| [Devin A · Circle 1.0.10](screenshots/1.0.10.png) | Panorama preview only, 904 × 518. An 88 px circular portrait sits beside the name, role and note. |
| [Devin B · Portrait tile 1.0.11](screenshots/1.0.11.png) | Panorama preview only, 904 × 518. A 116 px wide portrait fills the left edge of the note. |
| [Devin C · Layered portrait 1.0.12](screenshots/1.0.12.png) | Panorama preview only, 904 × 518. A tilted, white-framed portrait overlaps the note. |
| [Devin portrait 1.0.13](screenshots/1.0.13.png) | Panorama preview only, 904 × 518. First alternate portrait in the 88 px circle. |
| [Devin portrait 1.0.14](screenshots/1.0.14.png) | Panorama preview only, 904 × 518. Revised portrait with the arms moved inward, cropped at 1.43× with a 60% 12% transform origin. |

## Saving and restoring

Save each design under a new descriptive folder in `versions/` with both offer page files. Record its name and distinguishing details here. For a restore, preserve any unsaved design first, then copy the selected pair into `src/pages/`. Verify the offer route on the checkout serving port 5173. A full restore includes the wording and figures from that design.

## Screenshot filenames

Save offer screenshots in `screenshots/`. Start with `1.0.1.png` and increment only the last number on each image save, including from `1.0.9.png` to `1.0.10.png`. Change the first number only at Keagan’s explicit direction. Link the image to the matching design in this index. Code saves do not consume image numbers. Git commits and releases follow the project's own numbering.
