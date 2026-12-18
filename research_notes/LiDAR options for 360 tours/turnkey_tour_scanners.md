# Turnkey tripod "virtual tour" 3D scanners (Matterport-style) — can a startup feed its OWN platform from them?

Research date: 2026-12-18. All prices are as seen on that date unless a page date is given.

**How to read the source labels**

- **[P] = primary source that I fetched and read in full** (only four: the Matterport Platform Subscription Agreement PDF of May 9 2023, and three GitHub READMEs).
- **[S] = unconfirmed (search summary only).** The page itself could not be opened from this session (matterport.com, support.matterport.com, matterport.github.io, realsee.ai, 4dkankan.ai, widdim.com, eBay, B&H, Adorama and most others are outside the session's network allowlist). The fact comes from a search engine's summary/quote of that page. Treat every [S] price and spec as needing a direct check before money is spent.
- Used-market figures are **asking prices**, not sold prices. No eBay "sold" data could be retrieved.

---

## 1. Matterport Pro2 and Pro3: prices, use without a subscription, what the exports and API give, terms, third-party tools

### Takeaway
A used Pro2 (about $800–$1,500 asking) is the only Matterport depth camera inside a $2,000 budget, but officially it only works through Matterport's cloud on a paid Professional plan, the exports are sold per space, and Matterport's API terms forbid using its API/SDK data to build a competing product. One open-source project (trinocular, MIT) can fire a Pro2 and pull raw depth + colour frames with no cloud, but it does no stitching, no registration and no mesh, so it is a research starting point, not a working capture pipeline.

### Cited Findings

**Prices — new**
- Pro3 camera launch/list price US$3,995 (tripod mount, battery and charger included); Acceleration Kit US$7,995 [S] — [Matterport news release](https://matterport.com/news/matterport-reinvents-digital-twin-revolutionary-pro3-camera-and-new-cloud-platform); 2026 guides still quote $3,995 [S] — [MeltFlex AI pricing guide](https://www.meltflexai.com/blog/matterport-pricing), [Jamil Academy](https://www.jamilacademy.com/blog/matterport-cost)
- Conflicting retailer figures for the same camera: Adorama shows "New: $5,995.00" for Pro3 camera-only and $6,595 for the Performance Kit [S] — [Adorama used Pro3 listing](https://www.adorama.com/vdcmtpp3.html), [Adorama Performance Kit](https://www.adorama.com/matterport-pro3-3d-performance-kit-4k-360-camera/p/mtpp3pk); another reseller lists the Performance Kit at $4,495 [S] — [ASG](https://www.asg-companies.com/matterport-pro3-bundle); Amazon bundle with tripod $5,907.30 [S] — [Amazon](https://www.amazon.com/Matterport-Creating-Professional-Experiences-Photography/dp/B0C6R9N83V). The sources do not agree on the current Pro3 price ($3,995 vs $5,995); I could not open Matterport's store to settle it.
- "Pro3 Plus Package": Performance Kit for $1,995 when bought with a 24-month Professional plan of 50+ spaces [S] — [Matterport store, Pro3 Plus Package](https://matterport.com/store/product/pro3-plus-package); a pricing tracker reports a "$1,995 Pro3 bundle" added in October 2026 [S] — [PricingSaaS diff 2026-W42](https://pricingsaas.com/companies/matterport/diffs/2026W42)
- Pro2 (MC250) new: B&H lists $3,395 regular with a sale price of $1,499, "limited supply at this price"; the Pro2 kit with tripod and case is "No Longer Available" [S] — [B&H Matterport cameras](https://www.bhphotovideo.com/c/buy/matterport-cameras/ci/52246), [B&H Pro2 kit](https://www.bhphotovideo.com/c/product/1649991-REG/matterport_mc250_pro2_3d_camera.html). No official discontinuation notice was found; Matterport's store still has a Pro2 page [S] — [Matterport store cam-mc250](https://matterport.com/ja/store/product/cam-mc250)

**Prices — used (asking, not sold)**
- Pro2: Matterfix pre-owned $795 + free shipping [S] — [Matterfix sales](https://www.matterfix.io/sales); Adorama used $864 [S] — [Adorama](https://www.adorama.com/us1944152.html); B&H used from $868.95 [S] — [B&H](https://www.bhphotovideo.com/c/product/1554016-REG/matterport_mc250_us_mc250_pro2_professional_3d.html); eBay asking $850 to $1,500 "or best offer" [S] — [eBay search](https://www.ebay.com/sch/i.html?_nkw=matterport+pro+2+used&_sop=12)
- Pro3: Adorama used camera-only $4,610, used Performance Kit $4,850 [S] — [Adorama](https://www.adorama.com/vdcmtpp3.html), [Adorama kit](https://www.adorama.com/vdcmtpp3pk.html); eBay open-box $5,199.99 [S] — [eBay](https://www.ebay.com/p/15056793565). No used Pro3 was found under $3,000.

**Specs**
- Pro3: LiDAR, under 20 s per sweep, 134.2 MP equirectangular panorama, ±20 mm at 10 m, minimum range 0.5 m, normal range 20 m and "extended range up to 100 m … available in e57 files only", about 1.5 million points per scan, 100K points/s [S] — [Matterport store Pro3](https://matterport.com/store/product/cam-mc300-x), [Matterport camera comparison](https://matterport.com/cameras?device=c), [B&H](https://www.bhphotovideo.com/c/product/1720519-REG/matterport_mc300_pro_3_3d.html)
- Pro3 announced 30 Aug 2022 [S] — [Inman](https://www.inman.com/2022/08/30/matterport-unveils-its-most-advanced-camera-to-date-the-pro3/amp/)
- Pro2: 134.2 MP panorama, "downloadable image resolution is the same" as Pro3, range "just under five meters", about 4 million points per scan (another Matterport table says up to 5M in high-density mode); Pro3 is "up to 4X faster than Pro2" [S] — [Matterport store Pro3](https://matterport.com/en-gb/store/product/cam-mc300-x), [Matterport cameras](https://matterport.com/en-gb/cameras)
- Pro2 hardware as observed by an owner: "three color cameras and three depth sensors stacked vertically"; each colour camera takes six frames at 60° headings, 2560×1920, 16-bit JPEG XR; depth strips are 360° at 0.1° per column with 16-bit range plus IR [P] — [trinocular README](https://github.com/atmarx/trinocular)
- App: Pro3 "pairs with iOS or Android devices running the Matterport Capture app" [S] — [Matterport store Pro3](https://matterport.com/store/product/cam-mc300-x)

**Can a Pro2/Pro3 be used without a Matterport subscription?**
- Officially no. "Spaces created with the Matterport Pro3, Pro2, Pro2 Lite, and Pro1 cameras cannot be uploaded to Free Plans"; Starter is excluded too; Professional or higher is required [S] — [Matterport price list](https://support.matterport.com/s/article/Matterport-Price-List), [Upload Your Space](https://support.matterport.com/s/article/How-to-Upload-Your-Model?language=en_US), [Matterport store Pro3](https://matterport.com/store/product/cam-mc300-x)
- Professional plan: about $108/month for 10 active spaces ($90/month billed annually), rising to $698/month for 150 spaces; a different tracker checked 2026-11-01 says "from $69/mo" [S] — [3dtourmaker](https://3dtourmaker.com/matterport-pricing), [Vistura](https://vistura.app/blog/matterport-pricing), [frontdeskreview](https://frontdeskreview.com/software/virtual-tour-software/matterport/). Sources conflict.
- The Capture app's own "Export" feature only makes an offline backup of capture data; Matterport states it is "not possible to download 3D tours to view offline" [S] — [Matterport support, Export feature](https://support.matterport.com/s/article/How-to-use-the-Export-feature-in-Matterport-Capture?language=en_US)
- Unofficially, a Pro2 can be driven directly. The camera is "an nginx server on its own open WiFi network, speaking HTTPS to anyone holding the right client certificate. And that certificate ships inside every copy of the app." The project provides a curl wrapper and FastAPI web app for `/getState`, `/startSweep`, `/cancelSweep`, `/getSweep` (about 30 MB protobuf per sweep) [P] — [trinocular README](https://github.com/atmarx/trinocular)
- Limits of that route, in the author's words: tested on "one camera on firmware 1.1.620"; depth units unverified; depth-to-colour alignment unsolved ("No stitching or registration yet"); a point cloud, sweep alignment, mesh and viewer — "None of that exists here yet"; "Firmware updates may change or close any of this"; the user must extract the certificates from their own copy of the Capture APK; MIT licence [P] — [trinocular README](https://github.com/atmarx/trinocular), [trinocular PROTOCOL.md](https://raw.githubusercontent.com/atmarx/trinocular/main/PROTOCOL.md)
- An older Matterport cloud agreement (2020) said "You may not access the Raw Sensor Data on, or extract the Raw Sensor Data from, any Matterport Camera or the Capture App in any manner" [S] — [Cloud Subscription Agreement Nov 2020](https://matterport.com/legal/cloud-subscription-agreement-nov2020). That clause would only bind someone who has accepted Matterport's agreement.
- No equivalent open tool for the Pro3 was found.

**What MatterPak, E57 and the API actually contain**
- MatterPak: colourised point cloud (.XYZ), 3D mesh (.OBJ) with JPG textures, reflected ceiling plan image, high-resolution floor plan image [S] — [Matterport MatterPak page](https://matterport.com/add-ons/matterpak). Panoramas and sweep poses are not in that list.
- E57 (separate paid add-on, not part of MatterPak): one file with a high-density point cloud for every scan location; "registered, meaning the pose of each scan position is included"; "panoramic imagery from all scan positions is included as skyboxes" [S] — [Matterport support, E57 overview](https://support.matterport.com/s/article/Overview-of-Matterport-E57-File?language=en_US)
- E57 price: $89 at launch in 2022 on Professional plans and up; $109 per 2026 guides; depth-camera spaces only (Pro cameras, BLK360) [S] — [Matterport blog](https://matterport.com/blog/introducing-matterport-e57), [MeltFlex AI](https://www.meltflexai.com/blog/matterport-pricing), [Virtual Space Studios](https://www.virtualspacestudios.com/services/e57-file)
- Model API (GraphQL): add-on identifiers `mp:matterpak`, `mp:obj`, `mp:obj-low-res`, `mp:e57`; the API can order them and return signed download links [S] — [Model API add-ons](https://matterport.github.io/showcase-sdk/modelapi_ordering_addons.html)
- Model API panoramas: "currently only available as skyboxes" (six cube faces), rendered in 4K, "bundled with position and rotation data"; a `locations` query returns position x, y, z, floor and room per sweep; docs say the Model API is available at all account levels [S] — [Matterport API FAQs](https://support.matterport.com/hc/en-us/articles/360047933533-API-FAQs), [Model API sample queries](https://matterport.github.io/showcase-sdk/modelapi_snippets.html). These doc pages are of mixed age (some several years old).
- "High Resolution Imagery Pack" add-on is Business and Enterprise only [S] — [Model API add-ons](https://matterport.github.io/developer-docs/api/model/ordering-addons/)

**Terms: may exported data be hosted on a competing platform?**
- MatterPak is defined as files "exportable from Customer's existing Matterport Spaces and which can be utilized by Customer outside of the Platform" (para 2.7.1) [P] — [Matterport PSA, May 9 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)
- Ownership: the customer owns Customer Data and each Matterport Space (9.1, 9.2); Matterport keeps a "non-exclusive, irrevocable, perpetual, royalty-free, sub-licensable license" to use each Space (9.3) [P] — [Matterport PSA 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)
- Paid export files ("Matterport Digital Assets") are **owned by Matterport**; the customer gets "an irrevocable, sublicensable, non-exclusive, perpetual, worldwide license to use, evaluate, reproduce, display, and distribute each Matterport Digital Asset", with sub-licensees bound by the Terms of Use (9.5) [P] — [Matterport PSA 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)
- API/SDK restriction (SDK and API Terms, 7.1.6): the customer shall not "use the Matterport APIs, any third-party API, Matterport SDKs, or Matterport Content to download raw data, to re-create any Matterport proprietary service or app or to create any product or service that competes with a Matterport product or service". "Matterport Content" is defined as "any content or data on the Platform that is made available through the use of a Matterport API and/or Matterport SDK". APIs/SDKs are for "Internal Purposes"; commercial use needs a separate agreement with fees or revenue share [P] — [Matterport PSA 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)
- In the 2023 text the word "competes" appears only in that API/SDK schedule, not in the main body or in the Digital Assets licence (9.5) [P] — [Matterport PSA 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)
- The May 15 2025 PSA carries the same "competes with a Matterport product or service" wording [S] — [Matterport PSA, May 15 2025](https://assets.ctfassets.net/icnj41gkyohw/TYfOMjYtGgIe7IxaAmwu8/8c51c6bf02c7c8883b659b31ac59a68b/Matterport_-_Platform_Subscription_Agreement__PSA__05152025.pdf)
- On expiry the customer "will cease to have any ability to export any previously purchased Matterport Digital Assets or Customer Image Data" (11.2) [P] — [Matterport PSA 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)

**Third-party tools**
- trinocular — direct local control of a Pro2, raw data only (see above) [P] — [trinocular](https://github.com/atmarx/trinocular)
- matterport-dl — archives an already-published Matterport tour for offline viewing (walkthrough, dollhouse, floor plan, skyboxes) by downloading the public viewer's assets; "not in any way associated with or supported by Matterport" [P] — [matterport-dl README](https://github.com/rebane2001/matterport-dl). It does not control a camera, and it reuses Matterport's own viewer, so it is an archiving tool, not a route to a separate platform.

### Inferences
- A legitimate "Pro2 as a data source" workflow costs, per year, roughly a Professional plan ($1,080–$1,296) plus about $109 per space for E57 (pano skyboxes + poses + point cloud) plus MatterPak per space for the OBJ mesh. That recurring cost exceeds the whole $2,000 hardware budget within the first year or two.
- The 2023 PSA wording suggests a split: paid export files may be used and distributed outside the platform under a perpetual licence, while anything pulled through the API/SDK may not be used to build a competitor. A startup building a Matterport-like platform is exactly the "competing product" case, so the API route is contractually closed and the add-on route is at best a grey area that needs a lawyer, not a search result.
- Panoramas come out of Matterport's API and E57 as skyboxes (the API docs say "rendered in 4K"), not as the 134 MP equirectangular original. For a platform whose selling point is a 120 MP Insta360 X6 panorama, Matterport's export would be a downgrade in image quality.
- The Pro2's range of under 5 m and the unfinished state of trinocular (no stitching, no alignment, depth scale unverified, single firmware) mean the "buy a used Pro2 and drive it ourselves" idea replaces one engineering project (X6 + LiDAR rig) with a harder one (reverse-engineered sensor calibration), while depending on certificates extracted from Matterport's app.

### Gaps
- Current official Pro3 and Pro2 store prices on 2026-12-18 (matterport.com unreachable; sources conflict between $3,995 and $5,995 for Pro3).
- eBay sold prices for Pro2/Pro3.
- Pro2 release date and its sensing principle (structured light) were not confirmed by any source retrieved.
- Current MatterPak price per space (sources gave only inconsistent floor-plan prices).
- Exact resolution of "4K" skybox faces, and whether full-resolution equirectangular panoramas can be downloaded for Pro2/Pro3 spaces.
- Whether the PSA in force in December 2026 is still the May 15 2025 version, and its exact text (PDF host blocked).
- Whether Matterport firmware after 1.1.620 closes the local Pro2 API; trinocular's publication date and activity (GitHub repo page not reachable, only raw files).

---

## 2. 4DKanKan (4DAGE): Meta, Minion, Mega, Pro

### Takeaway
4DKanKan is the one vendor in this category that advertises an offline, self-processed workflow with open export formats (LAS, PLY, E57, OBJ, JPG), but the LiDAR models are above budget (Minion about €3,000, Meta about €5,900–€7,500 from the French distributor), no US-dollar list price is published, and no SDK for driving the device was found — only a web-viewer SDK.

### Cited Findings

**Meta (hybrid tripod + wearable SLAM LiDAR scanner)**
- Range 0.2–70 m, accuracy ±1 cm, field of view 360°×320°, panorama 16384×8192 px, outputs LAS, PLY, E57, OBJ, JPG, about 2.9 kg with battery, 905 nm Class 1 laser [S] — [4DKanKan Meta product page](https://4dkankan.ai/products/meta)
- Two capture modes: terrestrial (tripod) scanning and wearable SLAM; about 200,000 points/s; up to 500 scan positions per project (older reseller listing) [S] — [Recap Survey](https://recap-survey.com/4dkankan-meta/)
- FCC grant March 2025 to Zhuhai 4DAGE Technology [S] — [FCC ID 2BN6E-4DKANKAN-META](https://fccid.io/2BN6E-4DKANKAN-META)
- Price: no manufacturer list price ("Contact for pricing") [S] — [4dkankan.ai](https://4dkankan.ai/); French distributor Widdim shows 5,899 € on its marketplace page (tax status ambiguous in the summary) and "7 499 € HT au lieu de 9374 € HT" on its main site; rental 315 € HT/month on a 12-month term [S] — [Widdim marketplace Meta](https://marketplace.widdim.com/scanners-3d-accessoires/202-4dkankan-meta.html), [Widdim 4DKanKan page](https://widdim.com/4dage-4dkankan), [Widdim Meta rental](https://marketplace.widdim.com/scanners-3d-accessoires/211-4dkankan-meta-location.html). Figures conflict; a Japanese review says no price has been published [S] — [Advalay review](https://advalay.jp/26141/)
- Licensing: vendor page describes "unlimited online use or a one-time offline license", cloud editing or "offline desktop tools with USB exports" [S] — [4DKanKan Meta product page](https://4dkankan.ai/products/meta); offline version runs on a Windows desktop, data moves by USB drive, activation on one computer and transferable [S] — [Recap Survey](https://recap-survey.com/4dkankan-meta/)
- French distributor software prices: Offline 1,200 € HT/year, unlimited spaces, free downloads; Premium online 980 € HT/year with 20 € per project download [S] — [Widdim Meta software licence](https://marketplace.widdim.com/logiciels/214-licence-logiciel-4dkankan-meta.html). This conflicts with the vendor's "one-time offline license" wording.
- Japan: Mega/Meta one-month use ¥19,900 [S] — [4DKanKan Japan store](https://apps.4dkankan.jp/e-commerce/)
- OBJ download from the cloud is documented in the user manual [S] — [Meta user manual (Widdim copy)](https://widdim.com/hubfs/Technologies/4DKankan/4Dage4DKanKan-METAUserManual.pdf?hsLang=fr)

**Minion**
- Price: 2,997 € HT (instead of 3,746 € HT) for the kit at the French distributor; an older (about 15 months) distributor blog gave 2,699 € HT with accessories; rental 154 € and leasing 117 € (tax incl.) [S] — [Widdim marketplace Minion](https://marketplace.widdim.com/scanners-3d-accessoires/201-4dkankan-minion.html), [Widdim blog comparison](https://blog.widdim.com/le-scanning-3d/quel-scanner-3d-est-fait-pour-vous-le-comparatif-complet)
- About 20 s per scan, accuracy "a few centimetres", positioned for virtual tours not survey; 1-inch sensor, F3.2, 64 GB storage, 8-hour battery, Wi-Fi 2.4/5 GHz, USB-C; offline mode highlighted by the distributor [S] — [Widdim blog](https://blog.widdim.com/le-scanning-3d/quel-scanner-3d-est-fait-pour-vous-le-comparatif-complet), [Widdim marketplace Minion](https://marketplace.widdim.com/scanners-3d-accessoires/201-4dkankan-minion.html)
- Older distributor software pricing: 40 € HT/month (40 spaces) or 980 € HT/year unlimited [S] — [Widdim blog](https://blog.widdim.com/le-scanning-3d/quel-scanner-3d-est-fait-pour-vous-le-comparatif-complet)

**Mega**
- Outputs JPEG, LAS, PLY, E57, OBJ; 905 nm laser; point accuracy 1σ ≤ 1 cm at 20 m [S] — [4DKanKan Japan docs](https://docs.4dkankan.jp/docs/docs-meta/product-description/)
- Japan price ¥7,920,000 incl. tax (Tajima) and ¥8,308,000 (AXEL), the AXEL page later marked "Discontinued" [S] — [Tajima](https://jpn.tajimatool.co.jp/series/458), [AXEL Global](https://www.axel-gl.com/en/asone/d/67-6601-23/). Far above budget.

**Pro (older camera)**
- Alibaba listing by 4DAGE: US$209–$1,999 per set, with an "SDK" option at US$1,799 [S] — [Alibaba](https://www.alibaba.com/product-detail/4DKanKan-Pro-3D-camera-space-capturing_62183626283.html)
- Forum reports: camera shown at $1,799 on the 4DKanKan site; an older post gives RMB 9,800 (about $1,400) with 10 GB of cloud storage and paid storage tiers from $19/month [S] — [We Get Around Network thread](https://www.wegetaroundnetwork.com/topic/12444/should-i-buy-a-4dkankan-pro-3d-camera-and-use-the-4dage-platform/). Undated and possibly stale.

**SDK / API**
- The Meta manual distinguishes an SDK that is "exclusively on the client side" for customising the 3D player (extra material, marker icons) from an API that connects to the user's back end [S] — [Meta user manual](https://widdim.com/hubfs/Technologies/4DKankan/4Dage4DKanKan-METAUserManual.pdf?hsLang=fr)
- The public GitHub repository `4Dage-Developer/4dage-sdk` has a README containing only a link to docs.4dkankan.com [P] — [4dage-sdk](https://github.com/4Dage-Developer/4dage-sdk); the repo ships `kankan-sdk.js` (a web viewer SDK) [S] — [4dage-sdk](https://github.com/4Dage-Developer/4dage-sdk)

### Inferences
- If the offline licence really gives unlimited local processing with free LAS/PLY/E57/OBJ/JPG export, 4DKanKan Minion or Meta is the closest thing to "buy a scanner, own the data". The catch is price (Minion about €3,000 before tax and software, which is roughly 1.5× the whole budget) and an annual licence if the distributor's terms apply.
- Every 4DKanKan SDK reference found is about embedding or customising their viewer. Nothing indicates a third-party Android app could trigger the scanner, which the startup's own-app plan would need.

### Gaps
- No US-dollar or manufacturer list price for Meta or Minion; all figures are from one French distributor and disagree with each other.
- Whether the Minion contains a LiDAR and its range/accuracy numbers — not stated in any retrieved source.
- Whether exports include per-panorama pose (position + orientation) in a documented format. E57 normally carries scan poses, but no 4DKanKan source confirming this was retrieved.
- Whether the offline licence is one-time (vendor) or annual (distributor).
- App platform (iOS/Android) for Meta/Minion; licence terms on reusing exported data on another platform; whether the Pro has depth sensing.
- No independent user review of Meta/Minion export quality was found (no We Get Around or Reddit thread).

---

## 3. Realsee cheaper devices (Poincaré, G1 gimbal, Galois M2) and data export

### Takeaway
The Galois M2 has dropped to US$2,999 (promotional, regular $5,499) and Realsee has no monthly subscription: capture and processing are free and each export is bought with credits (about $2.25–$3 each). Panoramas, OBJ/GLB mesh, E57/PLY point cloud and RAW images are all downloadable per tour for a fee, which makes Realsee the most open of the mainstream tour-scanner vendors, though still pay-per-export and $1,000 over budget.

### Cited Findings
- Price change: Galois M2 standard kit "US$2,999.00" against regular "US$5,499.00", "Limited Time Only"; premium bundle $3,799 (regular $6,424) [S] — [Realsee store, M2 standard kit](https://www.realsee.ai/products/realsee-galois-m2-3d-lidar-camera-standard-kit); B&H kit $2,999 and ProScan bundle $3,999 [S] — [B&H](https://www.bhphotovideo.com/c/product/1791796-REG/realsee_technology_rs41010_galois_m2_3d_lidar.html), [B&H ProScan](https://www.bhphotovideo.com/c/product/1899458-REG/realsee_technology_rs41025_galois_m2_3d_lidar.html); Adorama still shows $5,199 for a bundle [S] — [Adorama](https://www.adorama.com/realsee-galois-m2-134-mp-3d-lidar-camera-bundle-16gb/p/rlrs41025). A "Black Friday Sale 2026" page exists [S] — [Realsee](https://www.realsee.ai/pages/black-friday-sale)
- New in 2026: Galois P4 at US$7,499, 24K imagery, 100 m LiDAR range, marketed "No monthly subscription"; product page dated 19 March 2026 [S] — [Realsee Galois P4](https://www.realsee.ai/pages/galois-p4), [Realsee vs Matterport 2026](https://www.realsee.ai/blogs/help-center/realsee-vs-matterport-2026-lidar-cameras-pricing-workflow-compared)
- Galois M2 specs: 134 MP / 16K panorama, scanning range 0.2–25 m, error under ±20 mm (retailers disagree whether at 5 m or 10 m), about 32 s per scan (Realsee's own comparison table), up to 8 hours battery [S] — [Realsee Galois M2](https://www.realsee.ai/pages/galois-m2), [Realsee vs Matterport 2026](https://www.realsee.ai/blogs/help-center/realsee-vs-matterport-2026-lidar-cameras-pricing-workflow-compared), [ATEC](https://www.atecorp.com/products/realsee/galois-m2)
- App: Realsee VR app, iOS 13+ (iPhone 8 or newer) and Android 8.0+ with at least 4 GB RAM; on Google Play [S] — [Realsee help center](https://www.realsee.ai/blogs/help-center/WXkgZ2w4), [Google Play](https://play.google.com/store/apps/details?id=com.realsee.android.oversea)
- Billing: "pay-as-you-go with no monthly subscription"; capture and upload are free; for Galois M2, Galois P4 and Poincaré "credits are not deducted during project generation"; one credit activates and hosts one tour for one month; credits cost US$2.25–$3.00 depending on bundle and expire after one year [S] — [Realsee credit plans](https://home.realsee.ai/en/credit-plans), [Realsee credits](https://www.realsee.ai/products/realsee-credits-40), [Realsee cost calculator](https://www.realsee.ai/blogs/case-studies/realsee-3d-tour-cost-calculator)
- Export price list (per tour): panoramas as JPG, 5 credits regardless of number of scan points; 3D model in OBJ, FBX, GLTF or GLB, 5 credits; point cloud E57/PLY, 20 credits (or 10 downloads for $590); all RAW images, 15 credits; snapshots free [S] — [Realsee deliverables](https://home.realsee.ai/en/deliverables-downloads), [Realsee add-ons overview](https://www.realsee.ai/blogs/help-center/add-ons-overview), [Realsee point cloud store item](https://home.realsee.ai/en/store-item/1643645260)
- G1 gimbal (phone-based): downloadable items are "Panorama File, Model, Schematic Floor Plan, Space Video, Cubemap"; point cloud is not on the G1 list; price about $299 in a comparison written roughly 19 months ago; Realsee's store now says contact sales [S] — [Realsee add-ons overview](https://www.realsee.ai/blogs/help-center/add-ons-overview), [note.com comparison](https://note.com/chousa_survey/n/na758e8ed0cfd?hl=en)
- Developer side: Five SDK (`@realsee/five`, version 6.8.9, built on Three.js) renders a "work" described by a `work.json` that "contains panoramic imagery, depth, geometry, and the camera path"; there is also an OpenAPI with a published reference [S] — [Realsee developer platform](https://developer.realsee.ai/), [Five SDK docs](https://developer.realsee.ai/docs/five-sdk), [API reference](https://developer.realsee.ai/api-reference)

### Inferences
- At 10 credits (panoramas + mesh) a tour's reusable data costs about $22.50–$30; adding the point cloud takes it to about $67–$90. For a startup scanning a handful of pilot properties that is cheap; at hundreds of properties a month it becomes the dominant cost.
- The existence of `work.json` with imagery, depth, geometry and camera path shows Realsee's own data model already holds panorama positions. Whether that file can be exported and legally used in a non-Realsee viewer was not established.
- The Galois M2 at $2,999 is now within $300 of the already-evaluated iGUIDE PLANIX Pro ($2,699) and $2,500 below the $5,499 figure the buyer was working from.

### Gaps
- Whether the panorama download includes each panorama's position and orientation (poses) in a usable file.
- Realsee's terms of service on using exported data in a competing platform — not retrieved.
- Poincaré current price and availability; used Galois M2 prices; current G1 price; whether the G1 has any depth sensor.
- Whether any SDK lets a third-party app drive a Galois (none found; all developer material concerns viewing and cloud API).
- How long the $2,999 M2 promotion lasts.

---

## 4. Other candidates and 2026 launches

### Takeaway
Nothing else in the purpose-built tour-scanner category both fits about $2,000–$3,000 and opens its data: the remaining products are either subscription-only rentals (Giraffe360), closed free tools (Zillow 3D Home), plain 360 cameras with no depth sensing (Ricoh, Insta360), or survey scanners that export freely but cost more even used (Leica BLK360 G1 about $3,800–$7,000, Faro Focus S70 about $15,000+).

### Cited Findings

**Giraffe360**
- Subscription-only; the camera is supplied with the plan and must be returned "within seven (7) business days" on cancellation [S] — [Giraffe360 campaign terms](https://www.giraffe360.com/us/campaign-terms-of-service-previous/)
- On cancellation the client may download client data "other than any Giraffe360 Content that is not supported or usable outside of the Giraffe360 Service such as virtual tours" for three days [S] — [Giraffe360 cancellation and refund policy (US/Canada, dated 12/21/23)](https://www.giraffe360.com/us/refund-policy-us/)
- Price: official page (over a year old) from £159/month on a 12-month commitment; 2026 third-party guides say about £399/month with camera; a US review says from $89/month. Sources conflict [S] — [Giraffe360 build your plan](https://www.giraffe360.com/build-your-plan/), [Splattour](https://splattour.com/en/alternativa-giraffe360), [RealtySoftware](https://realtysoftware.org/tool/giraffe360)

**Leica BLK360 G1 (used)**
- eBay asking prices $3,800 (lowest seen), $5,000–$5,800 typical, up to $6,999 [S] — [eBay listing](https://www.ebay.com/itm/157845878690), [eBay listing (Japan)](https://www.ebay.com/itm/820213963833), [eBay Leica BLK](https://www.ebay.com/shop/leica-blk?_nkw=leica+blk)
- Some used units are sold with "NO SOFTWARE LICENSE INCLUDED" [S] — [Machinio](https://www.machinio.com/model/leica-blk360-g1)
- Leica made Cyclone FIELD 360 export "available to all users", publishing E57 from a tablet or phone, as "an immediate, free upgrade"; the free BLK Live app can "export unregistered .e57 point cloud files" [S] — [Leica Cyclone REGISTER 360 licensing](https://rcdocs.leica-geosystems.com/v1/docs/cyclone-register-360-licensing), [Leica BLK360 workflow](https://shop.leica-geosystems.com/global/reality-capture/blk360/workflow)
- Panorama JPG export exists from Cyclone REGISTER 360 PLUS 2023 onward; images inside an unstructured E57 require a Cyclone WORKFLOW licence [S] — [Leica licensing](https://rcdocs.leica-geosystems.com/v1/docs/cyclone-register-360-licensing), [Cyclone WORKFLOW specs](https://rcdocs.leica-geosystems.com/docs/technical-specifications-cyclone-workflow)
- Matterport has a BLK360 G1 camera page, and a reseller describes Matterport E57 as available for spaces made with "a Matterport Pro or Leica BLK360" [S] — [Matterport BLK360 G1 page](https://matterport.com/de/leica-blk360-g1), [Virtual Space Studios](https://www.virtualspacestudios.com/services/e57-file)

**Faro Focus (used)**
- Focus S70 asking $14,800–$17,100 on eBay, up to $22,000; refurbished €19,990 ex VAT; one outlier at $7,400 [S] — [eBay](https://www.ebay.com/itm/176376318552), [Machineseeker](https://www.machineseeker.co.uk/faro-faro+focus+s70+cpo/i-14627338), [Rodohep](https://rodohep.com/?p=11447). Out of budget.

**Plain 360 cameras (no LiDAR or depth)**
- Insta360 X5 about $549.99, Ricoh THETA Z1 about $1,000, THETA X about $600 (Matterport guide, May 2026); Matterport's supported list is Ricoh THETA A1, X, Z1, V, SC2 and Insta360 X5, X4, X3, One RS 1-inch, One RS, One X, One R, One X2; Matterport says floor-plan accuracy from 360 cameras is lower than from a 3D camera [S] — [Matterport 360 cameras](https://matterport.com/cameras/360-cameras?nw=o), [Matterport best 360 cameras for real estate](https://matterport.com/blog/best-360-cameras-real-estate)

**Software-only or phone-based services**
- Zillow 3D Home: free, Zillow-hosted, "no export options", stitched panoramas with no true 3D mesh [S] — [The Future 3D comparison](https://www.thefuture3d.com/equipment/compare/matterport-vs-zillow-3d/), [R2U](https://r2u.io/en/blog/matterport-alternatives/)
- CubiCasa: phone-scan floor plans, LITE free, PLUS $15, PLUS 3D $65 per order, CAD files $35 (checked 2 Nov 2026) [S] — [floorplanto3d comparison](https://www.floorplanto3d.ai/compare/cubicasa-alternative)
- Asteroom from $19.99/month [S] — [Capterra](https://www.capterra.com/p/206409/Asteroom/); Metareal Stage $9.95/month (older article) [S] — [PanoCool comparison](https://docs.pano.cool/matterport-alternatives/); Cupix price by request [S] — [Splattour](https://splattour.com/en/alternativa-matterport)

**Adjacent hardware noted in passing (handheld/mountable, not tripod tour scanners)**
- 3DMakerpro Eagle LiDAR scanner: official store $3,998 (1 camera) and $4,898 (4 cameras) in the listed configuration; one retailer sale price $3,188.80; the $1,799/$2,299 figures were February 2025 pre-order prices; exports PLY point cloud, OBJ mesh, Gaussian-splat PLY and "3D Panoramic Tour Data (OBJ)" [S] — [3DMakerpro store](https://store.3dmakerpro.com/products/eagle), [RobotShop](https://www.robotshop.com/products/3d-makerpro-eagle-lidar-scanner-148mp-3d-gaussian-splat-scenes-spcial-camera), [3DWithUs launch article](https://3dwithus.com/3dmakerpro-eagle-launch-lidar-based-spatial-3d-scanner)

**2026 launches**
- Realsee Galois P4 ($7,499), see section 3 [S] — [Realsee Galois P4](https://www.realsee.ai/pages/galois-p4)
- 3i Beamo Pro (already evaluated): announced 15 Dec 2026 as a handheld 2D-LiDAR + 360 camera floor-plan scanner, shipping Q1 2027 [S] — [EIN Presswire](https://www.einnews.com/pr_news/961544196/3i-unveils-beamo-pro-a-handheld-lidar-floor-plan-scanner)
- Intergeo 2026: FARO Focus i.1 / i.1 X and the "entry-level" Rovi i.1 mobile package, Sokkia SRS1/SRS2, Z+F MMS One/Two — all survey-class, none a low-cost tour scanner [S] — [BIM Digest](https://www.bimdigest.com/blog/spotlight-faro-focus-i1/), [GPS World](https://www.gpsworld.com/sokkia-solutions-showcased-at-intergeo-2026/), [Laserscanning Europe](https://www.laserscanning-europe.com/en/blog/intergeo-2026-every-mission-needs-hero)
- A forum poster speculates about a Matterport "Pro4" in 2027 from the five-year camera cycle; this is speculation, not an announcement [S] — [We Get Around Network](https://www.wegetaroundnetwork.com/topic/21667/surprised-by-the-pro3-price-drop-is-there-something-i-should-know/)

### Inferences
- A used BLK360 G1 is the only device here whose data leaves the device through a free vendor app in an open format (E57) with no cloud account, but at $3,800–$7,000 used it is two to three times the budget, and its panorama export path depends on paid Leica desktop licences.
- No CES 2026 or Intergeo 2026 product was found that changes the picture for a sub-$3,000 tripod tour scanner with open export.

### Gaps
- NavVis: no price retrieved (the brief already classes it as too expensive).
- Trisio Lite2, Pivo: nothing retrieved.
- Cupix, Metareal, Asteroom: export formats and self-hosting rights not retrieved.
- Giraffe360 Go Cam: sensor type (LiDAR or not), resolution and whether any 3D data is exportable were not confirmed.
- BLK360 G1 panorama resolution and scan time were not retrieved; current Cyclone REGISTER 360 PLUS price not retrieved.
- XGRIDS PortalCam and Leica BLK360 SE prices were searched and not found.
- CES 2026 coverage specific to this category: no relevant result.

---

## 5. Which of these give an open export of panoramas + poses + mesh with no recurring fee?

### Takeaway
None was confirmed to do all three with no recurring or per-export fee. The closest are 4DKanKan with its offline licence (open formats, but above budget and with unclear licence cost) and Realsee (no subscription, but every export is paid per tour); Matterport fails on every count.

### Cited Findings

| Device | New price | Used (asking) | Recurring / per-export cost | Panoramas out | Poses out | Mesh out | Point cloud out | Device-control SDK |
|---|---|---|---|---|---|---|---|---|
| Matterport Pro2 | $1,499 sale / $3,395 list at B&H [S] | $795–$1,500 [S] | Professional plan required, about $90–$108/month [S]; E57 about $109 per space [S] | Skybox only: in E57 and via API at 4K [S] | Yes, in E57 and via API [S] | OBJ in MatterPak (paid) [S] | XYZ in MatterPak, E57 (paid) [S] | None official; trinocular raw-only [P] |
| Matterport Pro3 | $3,995 (launch/guides) to $5,995 (Adorama) [S] | $4,610+ [S] | Same as Pro2 | Same | Same | Same | Same, 100 m range in E57 only [S] | None found |
| Realsee Galois M2 | $2,999 promo / $5,499 regular [S] | not found | No subscription; credits at $2.25–$3 [S] | JPG, 5 credits per tour [S]; RAW 15 credits [S] | Not confirmed | OBJ/FBX/GLTF/GLB, 5 credits [S] | E57/PLY, 20 credits [S] | None found |
| 4DKanKan Minion | about €2,997 HT (FR distributor) [S] | not found | Offline licence: one-time per vendor, 1,200 € HT/year per FR distributor [S] | JPG [S] | Not confirmed | OBJ [S] | LAS/PLY/E57 listed for Meta/Mega [S]; Minion not confirmed | None found (viewer SDK only) |
| 4DKanKan Meta | about €5,899–€7,499 (FR distributor) [S] | not found | Same as Minion | JPG, 16K [S] | Not confirmed | OBJ [S] | LAS/PLY/E57 [S] | None found |
| Leica BLK360 G1 | not researched | $3,800–$6,999 [S] | None for E57 via free app [S]; desktop licences for more | JPG via paid Register 360 PLUS [S] | Not confirmed (free app exports "unregistered" E57 [S]) | Not confirmed | E57 free [S] | Not researched |
| Giraffe360 | rental only | n/a | Subscription, 12-month term [S] | Client data downloadable; virtual tours excluded [S] | Not confirmed | Not confirmed | Not confirmed | Not found |
| Zillow 3D Home | free app | n/a | Free | No export [S] | No export [S] | No mesh exists [S] | No export [S] | Not found |

Row sources: [Matterport PSA 2023](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf), [Matterport E57 overview](https://support.matterport.com/s/article/Overview-of-Matterport-E57-File?language=en_US), [Matterport MatterPak](https://matterport.com/add-ons/matterpak), [Matterport API FAQs](https://support.matterport.com/hc/en-us/articles/360047933533-API-FAQs), [trinocular](https://github.com/atmarx/trinocular), [Realsee deliverables](https://home.realsee.ai/en/deliverables-downloads), [Realsee M2 store](https://www.realsee.ai/products/realsee-galois-m2-3d-lidar-camera-standard-kit), [4DKanKan Meta](https://4dkankan.ai/products/meta), [Widdim Meta licence](https://marketplace.widdim.com/logiciels/214-licence-logiciel-4dkankan-meta.html), [Widdim Minion](https://marketplace.widdim.com/scanners-3d-accessoires/201-4dkankan-minion.html), [Leica licensing](https://rcdocs.leica-geosystems.com/v1/docs/cyclone-register-360-licensing), [Giraffe360 refund policy](https://www.giraffe360.com/us/refund-policy-us/), [The Future 3D on Zillow](https://www.thefuture3d.com/equipment/compare/matterport-vs-zillow-3d/).

- Self-hosting exists on the software side, not the scanner side: roundups of Matterport alternatives say 3DVista exports a tour as HTML5 to the user's own server at no extra cost, and that Andarama is free to self-host and open source [S] — [Andarama](https://andarama.com/en/blog/matterport-alternatives/), [PanoCool roundup](https://docs.pano.cool/matterport-alternatives/). The search summary did not say which roundup made the 3DVista statement. These are tour builders for 360 photos, not depth-capture devices.

### Inferences
- For the stated plan (own Android app, own platform, about $2,000 all-in), no ready-made scanner is a better buy than the planned rig on the evidence found. The cheapest turnkey units that export open data (Galois M2 at $2,999, Minion at about €3,000) exceed the budget by 50% before any software or per-tour fees, and none exposes a way for a third-party Android app to trigger capture, so the startup's app would have to sit downstream of the vendor's app and cloud.
- A turnkey scanner would still be useful as a reference instrument: buying a handful of Realsee tours' worth of exports (about $70–$90 each with point cloud) would give ground-truth panoramas, meshes and point clouds to benchmark the home-built rig against, without owning the hardware if a unit can be rented or borrowed.
- The only sub-$2,000 device with depth sensing here is a used Pro2, and it is the most locked-down in both contract and practice.

### Gaps
- No source confirmed, for Realsee or 4DKanKan, that panorama poses are exported in a documented, reusable form. This is the single most important unknown for the buyer and needs a direct question to each vendor or a test export.
- Licence terms for reusing Realsee and 4DKanKan exports on a competing platform were not retrieved.

---

## 6. What do users report about lock-in and export limits?

### Takeaway
The documented complaints concentrate on Matterport: tours cannot be downloaded for offline or third-party hosting, exports are paid add-ons that stop being available when the subscription ends, and Pro-camera scans cannot be used on the free or Starter tiers. Evidence for the other vendors is thin; no independent user reports on Realsee or 4DKanKan export limits were found.

### Cited Findings
- Matterport's own support text: it is "not possible to download 3D tours to view offline"; export is an offline backup of capture data [S] — [Matterport support](https://support.matterport.com/s/article/How-to-use-the-Export-feature-in-Matterport-Capture?language=en_US)
- Contract: on termination or expiry the customer "will cease to have any ability to export any previously purchased Matterport Digital Assets or Customer Image Data" [P] — [Matterport PSA 2023, para 11.2](https://s3.amazonaws.com/EULA/71b99d1e-1afc-4603-ae80-87a62306331a_EULA.pdf)
- A consumer-rights wiki documents the May 2025 pricing restructure: hosting scans from Pro1, Pro2, Pro2 Lite and Pro3 now requires Professional or higher; once hosting lapses the tour is archived [S] — [Consumer Rights Wiki](https://consumerrights.wiki/w/Matterport_May_2025_subscription_pricing_restructure)
- "You cannot downgrade from a paid plan to a Free plan" [S] — [Matterport price list](https://support.matterport.com/s/article/Matterport-Price-List)
- An E57 can only be downloaded while its space is active, and only for spaces captured entirely with depth cameras (competitor blog, treat with caution) [S] — [Spacery](https://spacery.dev/migrate/matterport)
- Review-site anecdotes: "several long-time users report losing access to all tours after short gaps"; one user reportedly found the account closed and about 100 hosted spaces gone after paying the balance; an AWS Marketplace reviewer calls the mandatory monthly hosting fee the most frustrating part. These are secondary reports I could not verify [S] — [TeliportMe review roundup](https://teliportme.com/matterport-reviews), [AWS Marketplace reviews](https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-4vq263k42hgc4)
- Platform risk: Zillow removed Matterport tours from its listings on 20 October 2025 after the API agreement with Matterport's owner CoStar was not renewed; CoStar disputes the account [S] — [PFRE Tour](https://pfretour.com/resources/will-a-3d-tour-show-on-zillow), [The Future 3D](https://www.thefuture3d.com/blog/costar-matterport-zillow-impact/)
- A long-running forum thread exists on exporting many Matterport tours to host elsewhere, and the open-source matterport-dl archiver exists for the same reason [S] — [We Get Around Network](https://www.wegetaroundnetwork.com/topic/13690/how-to-export-many-matterport-tours-and-host-them-on-other-platforms/); [P] — [matterport-dl](https://github.com/rebane2001/matterport-dl)
- Giraffe360: one review says subscription prices were "raised without adequate notice according to some long-term subscribers" (single source) [S] — [RealtySoftware](https://realtysoftware.org/tool/giraffe360)
- 4DKanKan Pro: an older forum thread reports the platform's cloud pricing as high and tiered by storage [S] — [We Get Around Network](https://www.wegetaroundnetwork.com/topic/12444/should-i-buy-a-4dkankan-pro-3d-camera-and-use-the-4dage-platform/)

### Inferences
- The pattern across vendors is that the hardware is the cheap part and the data path is where the vendor earns: subscription (Matterport, Giraffe360), per-export credits (Realsee), or annual software licence (4DKanKan via distributor). A startup whose product is the platform would be paying a competitor's toll on every property.
- The same lock-in the startup would suffer as a buyer is the market opening for its own platform: "you own your panoramas, poses and mesh" is a claim none of the incumbents confirmed here can make without a fee.

### Gaps
- No Reddit (r/Matterport, r/VirtualTour) threads were returned by search, so first-hand user reports are missing; the complaints above come from review aggregators, a wiki and competitor blogs.
- No independent user reports on Realsee or 4DKanKan export limits, or on whether Realsee credit prices have changed over time.
