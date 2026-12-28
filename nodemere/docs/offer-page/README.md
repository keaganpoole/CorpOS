# Nodemere offer page history

These local snapshots preserve the editable page and its styles. The working page lives in `src/pages/OfferPage.jsx` and `src/pages/OfferPage.css`. The snapshots share the app’s existing route, fonts, and logo.

| Design | Description |
| --- | --- |
| [Market E · 25% initial / 5% renewals](versions/commission-25-5/) | Separate editable Market E variation. Initial subscription commission is 25%; eligible first-year renewals are 5%; all payout examples recalculate from these rates. |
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
| [Playbook screenshot 1.0.15](screenshots/1.0.15.png) | Superseded Playbook concept. 1920 x 1080. |
| [Dialogue screenshot 1.0.16](screenshots/1.0.16.png) | Superseded Dialogue concept. 1920 x 1080. |
| [Toolkit screenshot 1.0.17](screenshots/1.0.17.png) | Superseded Toolkit concept. 1920 x 1080. |
| [Duet A screenshot 1.0.18](screenshots/1.0.18.png) | Superseded Duet A copy experiment. 1920 x 1080. |
| [Duet B screenshot 1.0.19](screenshots/1.0.19.png) | Superseded Duet B copy experiment. 1920 x 1080. |
| [Duet C screenshot 1.0.20](screenshots/1.0.20.png) | Superseded Duet C copy experiment. 1920 x 1080. |
| [Duet A screenshot 1.0.21](screenshots/1.0.21.png) | Original Duet copy and lead example, with approved personalized presentation copy in a fourth feature. 1920 x 1080. |
| [Duet B screenshot 1.0.22](screenshots/1.0.22.png) | Original Duet copy and lead example, with approved personalized presentation copy in Devin's existing feature. 1920 x 1080. |
| [Duet C screenshot 1.0.23](screenshots/1.0.23.png) | Original Duet copy and lead example, with approved personalized presentation copy in a separate callout. 1920 x 1080. |
| [Duet A screenshot 1.0.24](screenshots/1.0.24.png) | Hyper-Personalized Product Demos as a standalone fourth feature with approved revised wording. |
| [Duet B screenshot 1.0.25](screenshots/1.0.25.png) | Same standalone feature separated by a subtle divider. |
| [Duet C screenshot 1.0.26](screenshots/1.0.26.png) | Same standalone feature within a subtle callout. |

| [Market A screenshot 1.0.27](screenshots/1.0.27.png) | Market Opportunity cards above Commission Breakdown; right-hand Duet A lead intelligence preserved. 1920 x 1080. |
| [Market B screenshot 1.0.28](screenshots/1.0.28.png) | Market Opportunity cards below the compensation conditions. 1920 x 1080. |
| [Market C screenshot 1.0.29](screenshots/1.0.29.png) | Full-width market strip above both Duet columns; compact spacing to fit. 1920 x 1080. |

| [Market A screenshot 1.0.30](screenshots/1.0.30.png) | Approved opportunity introduction and earnings illustration above the market layout. 1920 x 1080. |
| [Market B screenshot 1.0.31](screenshots/1.0.31.png) | Approved opportunity introduction and earnings illustration above the market layout. 1920 x 1080. |
| [Market C screenshot 1.0.32](screenshots/1.0.32.png) | Approved opportunity introduction and earnings illustration above the market layout. 1920 x 1080. |

| [Market E screenshot 1.0.33](screenshots/1.0.33.png) | Approved graphite recruitment offer, refined Ultra and Pro labels, final earnings copy and illustrative 4.1 Google rating. |

## Saving and restoring

Save each design under a new descriptive folder in `versions/` with both offer page files. Record its name and distinguishing details here. For a restore, preserve any unsaved design first, then copy the selected pair into `src/pages/`. Verify the offer route on the checkout serving port 5173. A full restore includes the wording and figures from that design.

## Screenshot filenames

Save offer screenshots in `screenshots/`. Start with `1.0.1.png` and increment only the last number on each image save, including from `1.0.9.png` to `1.0.10.png`. Change the first number only at Keagan’s explicit direction. Link the image to the matching design in this index. Code saves do not consume image numbers. Git commits and releases follow the project's own numbering.
