# Low-cost handheld / portable 3D LiDAR SLAM scanners (not previously evaluated) — state as of 18 December 2026

**How to read these notes (applies to every section):**
- Research date: 2026-12-18. Every price below was read on that date; the underlying page date is given where the source stated one, otherwise it is unknown.
- Verification level. In this session WebFetch could only reach github.com. Every manufacturer, retailer and review site I tried was blocked (store.3dmakerpro.com, lidarnews.com, all3dp.com, 3dnatives.com, radiancefields.com, antonmansson.com, manifoldtechltd.github.io). So:
  - **[GH-read]** = I read the page itself (GitHub only).
  - **[SSO]** = "unconfirmed (search summary only)": the fact comes from a web-search result summary of the linked page, not from reading the page. This is the case for almost all prices and specs below. Treat them as leads to verify before buying.
- Buyer lens used for judgement: Insta360 X6 120MP stills at tripod stations (not video), needs X/Y/heading per photo + floor plan + 3D for Dollhouse; own Android app + own web platform; no Raspberry Pi / mini-PC / external computer in the field; LiDAR budget about $500–1,500 (total with camera about $2,000).
- Excluded as already evaluated: SLAMTEC M2M3, Aurora / Aurora S, Feima Pocket 3D, Unitree L2, Livox Mid-360, Beamo Pro, iGUIDE PLANIX Pro, RoboBaton Viobot2, Realsee Galois, iPhone LiDAR.

---

## 1. Which handheld 3D LiDAR SLAM scanners under ~$2,500 exist now (and what is just over budget)?

### Takeaway
Only one finished, not-yet-evaluated handheld LiDAR SLAM scanner sits inside the $500–1,500 LiDAR budget: the **3DMakerPro Raven** (list $1,699, seen from about $1,274–1,360 at resellers). The other sub-$2,500 finds are a tripod station scanner (**3DMakerPro Owl**, $1,499–2,599), bare SLAM sensors that need a Linux host (**Manifold Odin1** $999, **RoboSense AC1** $1,999, **RoboSense Airy** $999) and a DIY build; every other named candidate is $2,650 or more, most of them far more.

### Cited Findings

#### A. In budget (≤ ~$2,500)

**A1. 3DMakerPro Raven (Standard, 1 camera) — the only new in-budget finished handheld**
- Launch: launched globally 12 March 2026; regular price $1,699, first 100 units $999 [SSO] — [3D Printing Industry](https://3dprintingindustry.com/news/raven-series-by-3dmakerpro-makes-professional-grade-lidar-scanning-accessible-249965/)
- Price, official store: sale price $1,699.00 (page date unknown) [SSO] — [3DMakerpro store](https://store.3dmakerpro.com/products/raven)
- Price, resellers: Standard $1,340.73 (down from $1,699.39) [SSO] — [3DJake](https://www.3djake.com/3dmakerpro/raven); "from $1,274" [SSO] — [3DWithUs](https://3dwithus.com/3dmakerpro-spatial-lidar-3d-scanners); $1,359.00 [SSO] — [MatterHackers](https://www.matterhackers.com/store/l/3dmakerpro-raven-lidar-scanner/sk/MZDEJ7Z2); EU €1,368.75 Standard / €2,149 Max [SSO] — [Strato3D](https://strato3d.it/en/blogs/notizie/3dmakerpro-raven-scanner-lidar-recensione). Also sold by [B&H](https://www.bhphotovideo.com/c/product/1976169-REG/3dmakerpro_raven_lidar_scanner.html) and [Amazon](https://www.amazon.com/3DMakerpro-Raven-Handheld-LiDAR-Scanner/dp/B0H7RVC1V7) (prices not retrieved).
- Variants: Standard 1 camera $1,699; Max 2 cameras $2,699; Max RTK 2 cameras + RTK antenna $3,499; RTK kit sold separately at $800 [SSO] — [3DWithUs](https://3dwithus.com/3dmakerpro-spatial-lidar-3d-scanners). Max RTK seen at $2,616.75 sale [SSO] — [RobotShop](https://www.robotshop.com/products/3d-makerpro-raven-max-rtk-lidar-scanner-212mp-camera-with-rtk) and $3,499 [SSO] — [B&H](https://www.bhphotovideo.com/c/product/1976171-REG/3dmakerpro_raven_max_rtk_lidar.html)
- LiDAR: 150,000 points/s; FOV 360° horizontal × 40° vertical; accuracy 2 cm @ 10 m, 3 cm @ 20 m, 5 cm @ 40 m; detection range 40 m @ 10% reflectivity / 50 m @ 80%; 905 nm Class 1 [SSO] — [3D Printers Depot](https://3dprintersdepot.com/products/3dmakerpro-raven-lidar-spatial-scanner); [B&H Max RTK](https://www.bhphotovideo.com/c/product/1976171-REG/3dmakerpro_raven_max_rtk_lidar.html). One listing gives "scan range 80–100 m", a different measure [SSO] — [3Digital review](https://3digital.tech/en/blogs/stampa-3d/3dmakerpro-raven-analisi)
- Body: 1.1 kg full rig; 3.9-inch AMOLED touchscreen; 8-core 2.4 GHz processor; 32 GB internal storage + microSD; 46 Wh hot-swappable battery in the handle, about 2 hours; 12 MP camera(s) [SSO] — [Lidar News review](https://lidarnews.com/3dmakerpro-raven-review/); [3D Printers Depot](https://3dprintersdepot.com/products/3dmakerpro-raven-lidar-spatial-scanner)
- 360 camera: official "360 Camera Kit" is a mounting bracket, $50 (store, RobotShop) or $89.99 (3Digital); "compatible with selected 360 cameras, such as Insta360 X4 and Insta360 X5"; purpose is higher-quality RGB point clouds and Gaussian splatting. The X6 is not named [SSO] — [3DMakerpro 360 Camera Kit](https://store.3dmakerpro.com/products/360-camera-kit); [RobotShop](https://www.robotshop.com/products/3d-makerpro-360-camera-kit-lidar-scanner-of-3dmakerpro)
- Processing: data is pulled from the scanner over its Wi-Fi hotspot (hostname "Raven" / 192.168.20.110), USB-C drive or SD card into **RayStudio** on a PC; RayStudio requires Windows 10/11 64-bit, no macOS; minimum i7 / 32 GB RAM / NVIDIA RTX 3060 8 GB; recommended i7 / 64 GB / RTX 4060 16 GB; Gaussian splatting requires an NVIDIA GPU [SSO] — [3DMakerpro Raven beginner's guide](https://geo.3dmakerpro.com/blogs/software-guide/beginner-s-guide-how-to-use-the-raven-lidar-scanner-and-ray-studio); [RayStudio page](https://geo.3dmakerpro.com/pages/raystudio)
- Sources disagree on how much runs on the device: one review calls it "standalone … onboard processing — no phone required" [SSO] — [3DTechValley](https://www.3dtechvalley.com/raven-lidar-3d-scanner-review/); Lidar News says dense point clouds need a capable PC with a dedicated graphics card [SSO] — [Lidar News](https://lidarnews.com/3dmakerpro-raven-review/)
- Licence: RayStudio is free [SSO] — [3D Printing Industry](https://3dprintingindustry.com/news/raven-series-by-3dmakerpro-makes-professional-grade-lidar-scanning-accessible-249965/)
- Exports: LAS, PCD, PLY, OBJ, E57, XYZ per one listing; official FAQ says LAS/LAZ, PLY, OBJ; press lists colour point cloud (PLY), Gaussian-splat dataset (PLY), coloured mesh (OBJ) [SSO] — [3D Printers Depot](https://3dprintersdepot.com/products/3dmakerpro-raven-lidar-spatial-scanner); [3DMakerpro store](https://store.3dmakerpro.com/products/raven)
- No trajectory / pose export, SDK or phone app was found in any source (see Gaps).

**A2. 3DMakerPro Owl — tripod station LiDAR scanner with its own HDR panoramas (not handheld SLAM in the base model)**
- Launch: sales start 3 November 2026; non-US dispatch from 10 Nov 2026, US from 20 Nov 2026 [SSO] — [3DMakerpro Owl page](https://store.3dmakerpro.com/en-gb/pages/owl); [Print3DIndex](https://www.print3dindex.com/scanners/3dmakerpro-owl)
- Price: Owl Standard (3 cameras) $1,499 first 100 units, then $1,599, MSRP $2,599; Premium (adds tripod, accessory kit, two power banks, case) $1,699 then $1,799, listed $2,799; Owl Max Premium (5 cameras, adds handheld mode) $2,499 then $2,599, MSRP $3,999 [SSO] — [3DMakerpro Owl page](https://store.3dmakerpro.com/pages/owl); [3D Printing Industry](https://3dprintingindustry.com/news/3dmakerpros-owl-3d-scanner-aims-to-make-lidar-scanning-affordable-256120/)
- LiDAR: 192,000 points/s; 360° horizontal × 280° vertical; 5 mm accuracy at 10 m; up to 60 m radius at 20% reflectivity [SSO] — [All3DP](https://all3dp.com/4/3dmakerpro-owl-meet-the-lidar-scanner-that-captures-point-clouds-4k-hdr-panoramas-in-one-pass/)
- Body: 1.6 kg; 199 × 139 × 100 mm; 10,000 mAh battery, about two hours [SSO] — [All3DP](https://all3dp.com/4/3dmakerpro-owl-meet-the-lidar-scanner-that-captures-point-clouds-4k-hdr-panoramas-in-one-pass/)
- Panorama resolution conflicts between sources: "4K HDR" versus "16,000 × 8,000 px HDR, 10-bit RAW, three 48 MP cameras" [SSO] — [All3DP](https://all3dp.com/4/3dmakerpro-owl-meet-the-lidar-scanner-that-captures-point-clouds-4k-hdr-panoramas-in-one-pass/); [3druck](https://3druck.com/en/sponsored/3dmakerpro-owl-stationary-lidar-scanner-captures-point-cloud-and-hdr-panorama-in-a-single-pass-05163352/)
- Control: no display; operated from a phone or tablet over the scanner's Wi-Fi hotspot with 3DMakerpro's RayScan app; one listing says Android phone/tablet, iPhone or iPad [SSO] — [Eolas Prints how-to](https://eolasprints.com/blogs/lidar-3d-scanning/how-to-use-3dmakerpro-owl-lidar-scanner); [Geo-matching](https://geo-matching.com/products/3dmakerpro-owl-lidar-scanner)
- Processing: RayStudio on a "reasonably powerful Windows PC"; RayStudio is free, no subscription or per-project limit [SSO] — [All3DP review](https://all3dp.com/1/3dmakerpro-owl-scanning-big-on-a-smaller-budget/)
- Exports: PLY, E57, OBJ, PNG panoramas; whole-project E57 export took about a minute for a roughly 1 GB file [SSO] — [All3DP review](https://all3dp.com/1/3dmakerpro-owl-scanning-big-on-a-smaller-budget/)
- Handheld 2 cm scanning is limited to the Owl Max Premium; Gaussian splatting is not on the standard Owl according to one review [SSO] — [All3DP review](https://all3dp.com/1/3dmakerpro-owl-scanning-big-on-a-smaller-budget/)

**A3. Manifold Tech Odin1 — a SLAM sensor module, not a finished scanner**
- Price: $999 at US retailers [SSO] — [Robotics Center](https://www.roboticscenter.ai/store/product/manifold-tech-odin-1); [AIFit Lab](https://aifitlab.com/products/manifold-tech-odin-1); EU €1,199 sale [SSO] — [OpenELAB](https://openelab.io/products/manifold-tech-odin1-slam-sensor). An "Odin1-Lite" (274 g, dToF LiDAR + one global-shutter RGB camera + IMU, Ethernet) is also listed at $999 [SSO] — [OpenELAB](https://openelab.com/products/manifold-tech-odin1-lite-scanner)
- Specs: range 30 m @ 10% / 70 m @ 90%, minimum 0.2 m; built-in SLAM accuracy ±5 cm + 1%; pose output up to 1000 Hz; 9–26 V, 15 W, IP67 [SSO] — [AIFit Lab](https://aifitlab.com/products/manifold-tech-odin-1); [OpenELAB](https://openelab.io/products/manifold-tech-odin1-slam-sensor)
- SLAM and relocalization run "inside Odin1, not open-sourced"; the host consumes odometry, TF and point clouds; connection is USB (vendor ID 2207, product ID 0019); the stack is tested on Ubuntu 20.04 / ROS1 Noetic on Jetson or x86 **[GH-read]** — [ManifoldTechLtd/Odin-Nav-Stack](https://github.com/manifoldtechltd/Odin-Nav-Stack)
- Manufacturer's spec table lists the software interface as "SDK and ROS interface for the Linux platform"; no Android, Windows or phone app found [SSO] — [Manifold Odin1 product page](https://www.3dmanifold.com/products/odin1/)
- Post-processing: MindCloud platform, exports LAS, OBJ, E57, USD [SSO] — [RobotShop](https://www.robotshop.com/products/manifold-manifold-odin-1-spatial-memory-module)

**A4. RoboSense sensors (no handheld scanner product found)**
- Active Camera AC1: $1,999 in RoboSense's own store; $2,800–3,333 elsewhere; open-source drivers and C/C++, ROS, ROS 2 SDKs. It is a robotics depth sensor, not a handheld scanner [SSO] — [RoboSense store AC1](https://store.robosense.ai/products/ac1); [OpenELAB](https://openelab.io/products/robosense-ac1-lidar-depth-camera-pre-sale)
- Airy 96-beam hemispherical LiDAR: $999 device-only in RoboSense's store; 360° × 90° FOV; about 860,000 pts/s; ±1 cm; 0.24 kg; 9–32 V, under 8 W; outputs UDP over Ethernet, so it needs a computer [SSO] — [RoboSense store Airy](https://store.robosense.ai/products/airy)

**A5. DIY: OpenSLAM (Livox Mid-360 + NanoPi Zero 2)**
- Open-source build guide (MIT), 69 stars; Livox Mid-360 or Mid-360S, NanoPi Zero 2 (2 GB), microSD, 1/4-inch screw, 3D-printed body; total cost not stated; author calls it "not a finished project" **[GH-read]** — [Werdna0107/OpenSLAM](https://github.com/Werdna0107/OpenSLAM)
- One 2026 cost guide puts a home-built Mid-360 rig at roughly $1,500 (Mid-360 $899–1,350 plus compute) [SSO] — [SmartBotParts](https://smartbotparts.com/articles/handheld-lidar-scanner-cost.html)

**A6. Same hardware as the already-evaluated Feima Pocket 3D, under other names (noted only)**
- Topodrone Pocket 3D: $1,999; 16-channel LiDAR, 360° × 40°, 0.15–100 m; 700 g; processed in SLAM GO POST Pro [SSO] — [Topodrone product page](https://topodrone.com/product/lidar/slamlidar/pocket-3d/); [Topodrone blog](https://topodrone.com/blog/introducing-the-new-pocket-3d/)
- SlamScanner.com (US): "Limited Time Introductory Price: $1,299" for the scanner alone, no camera [SSO] — [SlamScanner.com](https://slamscanner.com/product/pocket-3d-professional-3dgs-scanner/)
- Foxtech also sells it [SSO] — [pocket3d.info](https://pocket3d.info/products/pocket-3d)

#### B. Over budget but notable (about $2,500–4,000)

| Device | Price found (read 2026-12-18) | Key facts | Source |
|---|---|---|---|
| 3DMakerPro Raven Max (2 cameras) | $2,699 list; €2,149 | Same LiDAR as Raven | [SSO] [3DWithUs](https://3dwithus.com/3dmakerpro-spatial-lidar-3d-scanners) |
| 3DMakerPro Owl Max Premium | $2,499–2,599 promo; $3,999 MSRP | 5 cameras, adds handheld mode | [SSO] [3DMakerpro Owl](https://store.3dmakerpro.com/pages/owl) |
| 3DMakerPro Eagle (Standard, 1 × 48 MP) | $3,198 sale / $3,998 regular (store); $3,188.80 RobotShop; Feb 2025 launch MSRP $3,499 | 360° × 59°; 2 cm @ 10 m; 1.5 kg; 3.5-inch screen; RayStudio; outputs PLY, 3DGS PLY, OBJ, "3D panoramic tour data (OBJ)" | [SSO] [3DMakerpro Eagle](https://store.3dmakerpro.com/products/eagle); [RobotShop](https://www.robotshop.com/products/3d-makerpro-eagle-lidar-scanner-148mp-3d-gaussian-splat-scenes-spcial-camera) |
| Geosun GS-200G | $2,650–2,900 Alibaba; €3,500 ex tax EU | Livox Mid-360, 200,000 pts/s, 360° × 59°, RTK/PPK | [SSO] [Alibaba](https://www.alibaba.com/product-detail/Geosun-GS-200G-5cm-Absolute-Accuracy_1601610563197.html); [surveying.shop](https://surveying.shop/geosun-gs-200g-slam) |
| GreenValley LiGrip O1 Lite | $2,744 at one US reseller; €6,573 incl. VAT at an EU shop; $25,000–30,000 on Alibaba (conflict) | Livox Mid-360, 200,000 pts/s, 360° × (−7° to 52°), about 1.0 kg, 47.5 Wh / 3 h, LAZ output | [SSO] [Laserman USA](https://lasermanusa.com/products/greenvalley-ligrip-o1-lite-lightweight-3d-laser-scanner?shpxid=ad4c3544-f4cd-4bb1-bb08-a93cadb4b195); [Epotronic](https://epotronic.com/eng/GREENVALLEY-LiGrip-O1-Lite/E014GGR) |
| SkylandX MetaCam Air 2 | €3,200 ex tax (€3,968 incl.); $4,480–4,580 FOB; $5,000 US | 200,000 pts/s; MetaCam Go app (Android/iOS), MetaCam Studio (Windows), MetaCam Cloud; exports LAS, PCD, PLY, RCP, E57, 3DGS PLY, OBJ, JPEG | [SSO] [surveying.shop](https://surveying.shop/skyland-x-metacam-air2-slam); [AIFit Lab](https://aifitlab.com/products/skylandx-metacam-air2-lidar-scanner); [Geo-matching](https://geo-matching.com/products/metacam-air-2) |
| SHARE C1 (renamed S20 SE) | $3,999 retail; Kickstarter (4 Nov–19 Dec 2025) super early bird advertised at $2,199 | Livox Mid-360, 200,000 pts/s, 955 g, 180 min, 2 × 2.3 MP global shutter; SHARE Capture mobile app; PointClouds Studio (PC) "currently free" | [SSO] [Mirror Mapper](https://www.mirrormapper.com.au/products/share-c1); [BackerGuardian](https://backerguardian.com/campaign/share-c1); [Kickstarter](https://www.kickstarter.com/projects/share3dcam/share-c1-worlds-1st-personal-3d-lidar-spatial-camera) |
| SHARE SLAM S20 | $3,500 (Alibaba) to $4,999 (maker's store); €3,500–4,800 EU | 200,000 pts/s, 40 m @ low reflectivity, 2 × 1-inch 16 MP cameras, 1,079 g, 150 min | [SSO] [SHARE store](https://store.share3dcam.com/products/shareslams20); [Accio](https://www.accio.com/business/share-slam-s20) |
| FJD Trion P1 | $3,999 (one reseller) to $5,999 / $6,999 (official stores) | Trion Model licence extra (Basic $899) | [SSO] [SLAM Nerds](https://slamnerds.com/blogs/fjd-trion/trion-scanner-buyers-guide); [FJD US](https://us.fjdynamics.com/products/fjd-trion-p1-3d-scanner?shpxid=d39123d7-b9c4-496f-b6a0-1ba842018472) |
| Manifold MindPalace Pocket 2 | from $3,495; $3,995 (512 GB) | Robotics / teleoperation capture device | [SSO] [Robotics Center](https://www.roboticscenter.ai/store/product/manifold-tech-mindpalace-pocket-2/); [AIFit Lab](https://aifitlab.com/products/manifold-tech-mindpalace-pocket-2) |

#### C. Checked and confirmed far over budget

- XGRIDS PortalCam: $4,999 package (XGRIDS store, Rock Robotic), Premium $6,499; 870 g; about 60 min per battery; four 12 MP cameras; LCC software, cloud processing option [SSO] — [XGRIDS store](https://store.xgrids.com/products/portalcam); [Rock Robotic](https://store.rockrobotic.com/XGRIDS-PortalCam-Standard-Package-p807648544)
- XGRIDS Lixel K1: $12,499 (Rev1 Tech), $13,700 (AIFit Lab); Lixel Studio is Windows-only and one source cites about $2,000/year [SSO] — [Rev1 Tech](https://rev1tech.com/shop/3d-scanning/lidar/slam/lixel-kity-k1); [Accio](https://www.accio.com/business/xgrids-k1-price)
- CHCNAV RS10: no official price; marketplace listings about US$14,500 [SSO] — [CHCNAV](https://chcnav.com/product-detail/rs10); [eBay.de](https://www.ebay.de/itm/277213871254)
- CHCNAV RS7: $6,100 (Alibaba) to $9,999; €6,999 CoPre bundle; 64 channels, 360° × 189°, 1.2 kg [SSO] — [GLG3D](https://www.glg3d.com/chcnav-rs7); [Epotronic](https://epotronic.com/eng/CHCNAV-RS7-SLAM-3D-Laser-Scanner-with-40-m-to-64-m-Range-CoPre-Bundle/CRS1003.1)
- FJD Trion P2: MSRP $9,999; $8,652 with Insta360 X5 at one reseller [SSO] — [My Surveying Direct](https://www.mysurveyingdirect.com/products/fj-dynamics-trion-p2-lidar-scanner)
- Realsee Poincare: $9,999 (eBay) to $12,800 (Adorama); 16-line laser; 4.96 lb [SSO] — [Adorama](https://www.adorama.com/realsee-poincare-slam-handheld-3d-lidar-scanner-kit-16gb/p/rlpcckit); [Amazon](https://www.amazon.com/Realsee-Poincare-SLAM-3D-LiDAR/dp/B0GNK9F7XM)
- 4DKanKan Meta: €5,899 incl. tax (France), €8,431.78 (Slovakia), ¥4,389,000 incl. tax (Japan); Mega ¥7,920,000; one-month Mega/Meta licence ¥19,900 [SSO] — [Widdim](https://marketplace.widdim.com/scanners-3d-accessoires/202-4dkankan-meta.html); [TAJIMA](https://jpn.tajimatool.co.jp/product/4975364143235); [4DKanKan Japan](https://apps.4dkankan.jp/e-commerce/)
- SkylandX MetaCam Air 3 (announced October 2026, 360° × 240° LiDAR): no price published as of the October 2026 articles [SSO] — [3D Mag](https://www.3dmag.com/news/skylandx-launches-metacam-air-3-handheld-lidar-scanner/); [Unmanned Systems Technology](https://www.unmannedsystemstechnology.com/2026/10/skylandx-introduces-metacam-air-3-for-survey-grade-reality-capture/)

#### D. 2026 crowdfunding

- No 2026 Kickstarter/Indiegogo handheld LiDAR SLAM scanner was found. The 2026 Kickstarter scanners that surfaced are object scanners, not LiDAR room scanners: Revopoint MIRACO 2 (Nov 2026, from $1,425) and Revopoint POP 4 (May 2026, from $579) [SSO] — [All3DP MIRACO 2](https://all3dp.com/4/revopoint-launches-miraco-2-on-kickstarter-scan-in-one-create-with-agents/); [All3DP POP 4](https://all3dp.com/4/revopoint-launches-pop-4-on-kickstarter-a-hybrid-3d-scanner-with-blue-laser-and-infrared-technology/)
- The only crowdfunded LiDAR spatial scanner found is the SHARE C1 (Kickstarter, late 2025; see table B).

### Inferences
- Within the stated LiDAR budget ($500–1,500) the realistic new shortlist is one device, the Raven Standard at reseller prices of about $1,274–1,360. With the roughly $630 X6 that lands at about $1,900–2,000, the top of the total budget; at the $1,699 list price it exceeds it.
- The Owl is the only new sub-$2,500 device whose capture model is "tripod stations", which matches the buyer's workflow, but it shoots its own panoramas, so it would replace the X6 rather than pair with it.
- The $999 sensors (Odin1, Airy) are cheap but are components: each needs a host computer running Linux/ROS, which the buyer has ruled out.
- "Low-cost handheld SLAM" in late 2026 still mostly means $2,650–5,000; the sub-$2,000 tier is the Raven and the Pocket 3D family the buyer already knows.

### Gaps
- No "3DMakerPro Eagle Lite" was found in any source; the Eagle line appears to be Standard and Max only.
- Raven tripod thread: no source confirmed a 1/4-inch thread. One FAQ mentions mounting only as a DIY process. The official manual (on [manuals.plus](https://manuals.plus/ae/1005012450183089) and the Precision 3D Works product page) could not be fetched.
- Raven LiDAR channel count and the LiDAR module supplier were not stated in any source I could read.
- B&H and Amazon prices for the Raven on 18 Dec 2026 could not be retrieved; a 3DMakerpro Black Friday banner ending 14 Dec 2026 was mentioned, so store prices may have just changed.
- LiGrip O1 Lite at $2,744 rests on a single reseller listing and conflicts sharply with other listings; treat as unverified.
- Looq qCam: no hardware price found. It is described as a handheld photogrammetry camera with cloud processing, not a LiDAR scanner — [Looq AI directory entry](https://neura.market/ai-tools-directory/image-generators/looq-ai) [SSO].
- AliExpress listings were not directly searchable; no sub-$1,500 OEM "pocket" LiDAR scanner other than the Pocket 3D family surfaced.
- Newer successors of already-evaluated devices were not researched, except that 3i announced on 15 Dec 2026 a "Beamo Pro" handheld LiDAR floor-plan scanner for Q1 2027 [SSO] — [EIN Presswire](https://www.einnews.com/pr_news/961544196/3i-unveils-beamo-pro-a-handheld-lidar-floor-plan-scanner). I could not tell whether that is the same product the buyer already evaluated.

---

## 2. Which officially support the Insta360 X6 or X5, and does any support a station / still-photo mode?

### Takeaway
No new sub-$2,500 scanner was found that names the Insta360 X6; the only X6 mentions are the already-evaluated Pocket 3D (reseller listing) and the $6,100–9,999 CHCNAV RS7 (announced for INTERGEO, September 2026). X5 support exists on the Raven (via a $50 bracket) and the FJD Trion P1/P2, but no source describes a mode that takes single high-resolution stills at tripod stations and returns a pose per still.

### Cited Findings
- Raven: the 360 Camera Kit is compatible with "selected 360 cameras, such as Insta360 X4 and Insta360 X5"; X6 not named [SSO] — [3DMakerpro 360 Camera Kit](https://store.3dmakerpro.com/products/360-camera-kit)
- Pocket 3D (already evaluated): a Foxtech listing names the X6 alongside X4, X4 Air, X5 and DJI Osmo 360 as compatible cameras [SSO] — [pocket3d.info](https://pocket3d.info/products/pocket-3d)
- CHCNAV RS7: CHCNAV said it would show the RS7 paired with the Insta360 X6 for Gaussian splatting at INTERGEO 2026 (15–17 September, Munich); shipping status not confirmed [SSO] — [Global CORS Networks](https://corsstations.com/news/chcnav-pairs-rs7-slam-scanner-with-insta360-x6-for-photorealistic-3d-gaussian-splatting/)
- FJD Trion P2: brochure lists "Insta360 X3; Insta360 X5" as supported; firmware V1.2.0 (dated 22 June 2026) added manual shutter and ISO for "Insta360 X3 and X5 time-lapse mode". X6 not listed [SSO] — [FJD Trion P2 firmware V1.2.0](https://www.fjdtrion.com/blog/product-updates-2/fjd-trion-p2-firmware-v1-2-0-1053); [FJD Trion P2 brochure](https://globalgpssystems.com/wp-content/uploads/2026/04/EN_20260331_FJD-Trion-P2_Brochure_compressed.pdf)
- An independent SLAM scanner test reported that an external Insta360 "fails to record, which interrupts workflows" on one scanner [SSO] — [3Dsurvey, 7 SLAM scanners put to the test](https://3dsurvey.si/7-slam-scanners-put-to-the-test/)
- OpenSLAM (DIY) lists Insta360 panoramic camera support for colouring and panoramic tours, without naming models **[GH-read]** — [Werdna0107/OpenSLAM](https://github.com/Werdna0107/OpenSLAM)
- Station-based capture exists on the Owl, but with its own cameras: stations planned no more than 5 m apart with line of sight between them [SSO] — [All3DP review](https://all3dp.com/1/3dmakerpro-owl-scanning-big-on-a-smaller-budget/)
- Context on the camera: the Insta360 X6 launched 12 August 2026 from US$699.99 and has its own Gaussian-splat capture feature, reported as not supported in the US at launch [SSO] — [IK3D](https://ik3d.fr/insta360-just-put-gaussian-splat-capture-in-your-pocket-the-x6-turns-a-699-camera-into-a-one-loop-radiance-field-scanner-powered-by-the-kiri-engine-team/)

### Inferences
- Every external-360-camera integration found (Raven, Trion, Pocket 3D family) is built around continuous video or time-lapse while walking, for colourising clouds and training splats. None is documented as "press shutter at a station, get that photo's pose".
- For the buyer's still-photo workflow the scanner's job reduces to supplying a timestamped trajectory; the photo-to-pose match would have to be done in the buyer's own app by timestamp. That makes trajectory export (question 4) the deciding feature, more than official camera support.
- Lack of X6 naming on the Raven kit may only be a mount/bracket issue since the kit is a mechanical bracket, but that is not confirmed.

### Gaps
- Whether the Raven's 360 kit uses video or stills, and how it time-syncs to the LiDAR, is not documented in any source found.
- Whether FJD's "time-lapse mode" yields individually posed stills is not documented in the sources found.
- X6 support on XGRIDS, SHARE, 3DMakerPro and SkylandX: nothing found either way.

---

## 3. Which process in a phone app (Android?) or on-device, without a Windows PC?

### Takeaway
None of the new sub-$2,500 finished scanners avoids a Windows PC: Raven and Owl both finish in RayStudio, which needs Windows and an NVIDIA GPU (minimum RTX 3060 8 GB). The only PC-free paths found are sensor modules with on-device SLAM that still need a Linux host (Odin1), cloud processing on over-budget devices (PortalCam, MetaCam), and a DIY project whose mapper runs on Android.

### Cited Findings
- Raven: point-cloud resolve, colourising, meshing, splats and export are done in RayStudio on Windows 10/11; minimum i7 / 32 GB / RTX 3060 8 GB [SSO] — [RayStudio page](https://geo.3dmakerpro.com/pages/raystudio); [RayStudio workflow tutorial](https://geo.3dmakerpro.com/blogs/software-guide/raystudio-workflow-tutorial)
- Raven Gaussian splat training: 1–2 hours for a five-minute scan [SSO] — [Radiance Fields on RayStudio 3DGS](https://radiancefields.com/3dmakerpro-adds-3dgs-support-for-raystudio)
- Owl: controlled from a phone/tablet app (RayScan); processing in RayStudio on a Windows PC [SSO] — [Eolas Prints how-to](https://eolasprints.com/blogs/lidar-3d-scanning/how-to-use-3dmakerpro-owl-lidar-scanner)
- Odin1: SLAM runs on the device ("MindSLAM"), but it delivers pose and map output to a host; SDK and ROS interface are Linux-only [SSO] — [Manifold Odin1](https://www.3dmanifold.com/products/odin1/); confirmed for the ROS stack **[GH-read]** — [Odin-Nav-Stack](https://github.com/manifoldtechltd/Odin-Nav-Stack)
- OpenSLAM (DIY): controlled by an Android app (AtlasScanner.apk) over the scanner's Wi-Fi; its post-processor "A2 mapper v5" is listed for Windows and Android and turns the recorded .bin into a .las point cloud and a trajectory **[GH-read]** — [Werdna0107/OpenSLAM](https://github.com/Werdna0107/OpenSLAM)
- Phone-side LiDAR SLAM exists as a hobby project on iOS only: "AV Scan iOS" runs LiDAR-inertial odometry, loop closure and rendering on an iPhone/iPad with a RoboSense Airy over a USB-C Ethernet adapter; exports PLY, PCD, E57; 0 stars, 8 commits, no Android **[GH-read]** — [callen0817/av-ios](https://github.com/callen0817/av-ios)
- Over budget, for reference: MetaCam Air 2 has the MetaCam Go app (Android/iOS) with live coloured preview, plus MetaCam Cloud for processing [SSO] — [SkylandX MetaCam Air 2](https://skylandx.com/metacam-air-2/); PortalCam's basic package uses cloud processing that "requires no powerful computer" [SSO] — [Rock Robotic](https://store.rockrobotic.com/XGRIDS-PortalCam-Standard-Package-p807648544); SHARE C1 ships with the SHARE Capture mobile app for preview and collection, with processing in PointClouds Studio on PC [SSO] — [BackerGuardian](https://backerguardian.com/campaign/share-c1)

### Inferences
- "No computer in the field" is satisfiable with the Raven and Owl (capture is standalone or phone-controlled), but "no Windows PC anywhere" is not: an office PC with an NVIDIA GPU is required to turn a Raven/Owl capture into a usable cloud.
- For the buyer's pipeline this means that a Raven would add a Windows desktop step between field capture and their web platform, unless 3DMakerPro's raw project files can be parsed directly, which no source documents.
- The Odin1 conflicts with the buyer's hard rule: its closed SDK is Linux-only over USB, so a phone cannot be the host without an Android build that no source shows exists.

### Gaps
- How much the Raven computes on-device (live preview, real-time trajectory) is contradictory across sources and not settled by a primary document.
- MetaCam Cloud pricing was not found.
- No Android-native processing app from any commercial vendor in this price class was found.

---

## 4. Which export an optimized trajectory with timestamps or per-photo camera poses in an open, documented format?

### Takeaway
No in-budget device was found with a documented trajectory or camera-pose export: every Raven/Owl/Eagle source lists only point-cloud and mesh formats. The clearest evidence of posed-photo output is on over-budget SHARE hardware (pose-tagged photos, COLMAP bridge) and on the DIY OpenSLAM route.

### Cited Findings
- Raven / RayStudio: official page lists LAS, PCD, PLY, OBJ, E57, XYZ; no source confirms trajectory, camera-pose or COLMAP export, and one news site says it is "not yet clear" what splat export formats are supported [SSO] — [RayStudio page](https://geo.3dmakerpro.com/pages/raystudio); [Radiance Fields](https://radiancefields.com/3dmakerpro-adds-3dgs-support-for-raystudio)
- Eagle: outputs include "3D Panoramic Tour Data (OBJ)"; one listing says tours can be published to the "JimuMeta" cloud, while a comparison says the Eagle has no client-facing tour viewer, measurement interface or floor-plan output [SSO] — [RobotShop Eagle](https://www.robotshop.com/products/3d-makerpro-eagle-lidar-scanner-148mp-3d-gaussian-splat-scenes-spcial-camera); [TheFuture3D Eagle vs Matterport Pro3](https://www.thefuture3d.com/equipment/compare/3dmakerpro-eagle-vs-matterport-pro3/)
- Owl: exports PLY, E57, OBJ and PNG panoramas [SSO] — [All3DP review](https://all3dp.com/1/3dmakerpro-owl-scanning-big-on-a-smaller-budget/)
- SHARE S20 (over budget): vendor pages describe "pose-tagged photos" for photogrammetry, mesh and 3DGS workflows [SSO] — [Geo-matching SHARE S20](https://geo-matching.com/products/share-slam-s20)
- SHARE published a "pose2colmap" bridge article ("When Scan Data Isn't Locked"), described for the SHARE C1, mapping its fisheye model to COLMAP's OPENCV_FISHEYE [SSO] — [SHARE3DCAM news](https://www.share3dcam.com/en/news/pose2colmap-open-data-community.html)
- Unofficial S20 tool: reads the S20's raw folder (`all_*.bag`, plus `BASE.BIN` / `ROVER_PPKRAW.bin` outdoors, factory `calibration.yaml`) and writes `trajectory.txt` and `trajectory.las` "with GPS times", LAZ clouds, and optionally `images/` + `sparse/0/` as a COLMAP model; Windows 10/11, DirectX 12 GPU, Apache-2.0, tested on one S20, not endorsed by SHARE **[GH-read]** — [wagadao-y/s20-slam](https://github.com/wagadao-y/s20-slam)
- OpenSLAM (DIY): A2 mapper outputs a .las cloud and a trajectory; the page does not describe timestamps or camera poses; E57 panorama output is "upcoming" **[GH-read]** — [Werdna0107/OpenSLAM](https://github.com/Werdna0107/OpenSLAM)
- Odin1: odometry at about 10 Hz and high-rate odometry at about 400 Hz (measured 401 samples/s on firmware 0.14.1), coloured SLAM cloud, IMU, calibration file and saved maps are readable through a community Python driver; mapping output saved as PCD in the ROS stack **[GH-read]** — [orribbie/odinlib](https://github.com/orribbie/odinlib); [Odin-Nav-Stack](https://github.com/manifoldtechltd/Odin-Nav-Stack)
- MetaCam Air 2 (over budget): exports LAS, PCD, PLY, RCP, E57, 3DGS PLY, OBJ, JPEG; no trajectory or panorama-pose export mentioned [SSO] — [Geo-matching MetaCam Air 2](https://geo-matching.com/products/metacam-air-2)
- Topodrone describes SLAM GO POST Pro (the already-evaluated Pocket 3D software) as producing "pose aware panoramas" [SSO] — [Topodrone blog](https://topodrone.com/blog/introducing-the-new-pocket-3d/)

### Inferences
- On the evidence found, the already-evaluated Pocket 3D family remains the only sub-$2,000 product whose vendor material explicitly advertises posed panoramas; the Raven's ability to give X/Y/heading per photo is undocumented and should be assumed absent until 3DMakerPro confirms it.
- A fallback for any scanner that exports only a point cloud is to localise each X6 still against the cloud in the buyer's own software, which is a substantial engineering task compared with reading a trajectory file.
- The Odin1 is the only cheap device with a readable live pose stream, but only through a Linux host.

### Gaps
- No primary RayStudio documentation of project file structure, trajectory or panorama-position export could be read. This is the single most important open question for the Raven and should be put to 3DMakerPro support directly.
- What "3D Panoramic Tour Data (OBJ)" from the Eagle actually contains (panorama positions or not) is not documented in any source found.
- Whether SHARE's COLMAP bridge is official for the S20 as well as the C1 is unconfirmed.

---

## 5. Does any offer an SDK or documented protocol usable from a third-party Android app?

### Takeaway
No handheld scanner in or near budget was found with an SDK or documented protocol that a third-party Android app could use to control it or read live position. SDKs exist only on sensor modules (Odin1, RoboSense AC1/Airy; Linux/ROS) and as marketing claims on over-budget survey units (SHARE S20, CHCNAV RS7).

### Cited Findings
- 3DMakerPro Raven / Owl / Eagle: no SDK, API or protocol documentation found in any source; the only documented interfaces are the Wi-Fi hotspot download into RayStudio and USB/SD export [SSO] — [3DMakerpro Raven beginner's guide](https://geo.3dmakerpro.com/blogs/software-guide/beginner-s-guide-how-to-use-the-raven-lidar-scanner-and-ray-studio)
- Manifold Odin1: "full SDK" with ROS 1 and ROS 2 support on Linux; described by one vendor as a development interface, not a finished system [SSO] — [OpenELAB](https://openelab.io/products/manifold-tech-odin1-slam-sensor). The SDK is a closed library under its own licence; the MIT community wrapper downloads it at build time and supports Linux aarch64/x86-64 only (only aarch64 tested), USB 3.0, one program per device **[GH-read]** — [orribbie/odinlib](https://github.com/orribbie/odinlib)
- RoboSense AC1: open-source drivers and C/C++, ROS, ROS 2 SDKs [SSO] — [OpenELAB RoboSense AC1](https://openelab.io/products/robosense-ac1-lidar-depth-camera-pre-sale)
- SHARE S20 (over budget): product pages claim "an open SDK and hardware interface" for device communication, data transfer and operational control, aimed at robot integration; no public API documentation found [SSO] — [Geo-matching SHARE S20](https://geo-matching.com/products/share-slam-s20)
- CHCNAV RS7 (over budget): product page claims "open hardware interface and SDK support"; live pose stream not confirmed [SSO] — [CHCNAV RS7](https://geospatial.chcnav.com/products/chcnav-rs7)
- 4DKanKan: an "SDK option" at US$1,799 appears on an Alibaba listing for the older 4DKanKan Pro camera only; nothing found for Meta/Mega [SSO] — [Alibaba 4DKanKan Pro](https://www.alibaba.com/product-detail/4DKanKan-Pro-3D-camera-space-capturing_62183626283.html)
- OpenSLAM (DIY): scanner is controlled by its own Android APK over Wi-Fi; the repository is MIT, but the A2 mapper is separate freeware **[GH-read]** — [Werdna0107/OpenSLAM](https://github.com/Werdna0107/OpenSLAM)

### Inferences
- A third-party Android app showing the operator's live position on a floor plan is not achievable with any new in-budget finished scanner on current evidence; integration would be file-based and after the scan.
- If live position inside the buyer's app is a hard requirement, the candidates are devices with an open pose stream, which in this price class are sensor modules that break the "no external computer" rule, or the already-evaluated devices.

### Gaps
- I could not check 3DMakerPro's support site for any undocumented network API on the Raven hotspot.
- SHARE's and CHCNAV's SDK terms, platforms (Android or not) and availability to small buyers are unknown.

---

## 6. What do independent reviewers say about indoor accuracy and floor/ceiling coverage in small rooms?

### Takeaway
Independent reviews place the 3DMakerPro units as usable room-scale tools with caveats: narrow vertical FOV needing extra passes for ceilings and confined spaces, phantom points from mirrors and glass, a steep learning curve, and weak results against survey-grade SLAM units. No independent small-room accuracy measurement of the Raven was found.

### Cited Findings
- Raven, Lidar News review: "steep learning curve and occasional black-box software behavior" but "still produced strong scans"; active indoor scans take two to five minutes per room; verdict "solid capability in a lightweight, self-contained system" [SSO] — [Lidar News](https://lidarnews.com/3dmakerpro-raven-review/)
- Raven, secondary summary of the same review: phantom points from mirrors and glass [SSO, second-hand] — [BeamAndScan](https://beamandscan.com/best-lidar-scanner/)
- Raven, 3Digital review: "capturing ceilings in indoor scans or working in confined spaces will also require more passes"; also notes the first published Raven scans "did not look particularly convincing" [SSO] — [3Digital](https://3digital.tech/en/blogs/stampa-3d/3dmakerpro-raven-analisi)
- Raven, Strato3D: 2 cm class accuracy, "not 0.5 mm"; says the 360° × 40° FOV leaves practically no blind spots "if you walk normally" [SSO] — [Strato3D](https://strato3d.it/en/blogs/notizie/3dmakerpro-raven-scanner-lidar-recensione)
- Raven, user review on the official store: "very little information on what settings are responsible for what" [SSO] — [3DMakerpro store](https://store.3dmakerpro.com/products/raven)
- Raven technique guidance: calibrate on a level surface about 15 s, loop back to the start, walk about 1 m/s [SSO] — [3DTechValley](https://www.3dtechvalley.com/raven-lidar-3d-scanner-review/)
- Eagle, TheFuture3D (April 2026): "legitimate consumer-grade tool for room-scale environment capture"; reports floor-parallelism drift in multi-storey scans; ranks well below XGRIDS L2 Pro and Trimble X12 on accuracy [SSO] — [TheFuture3D](https://www.thefuture3d.com/blog/3dmakerpro-eagle-review-consumer-spatial-scanner/)
- Eagle, 3Dsurvey test: "not a survey-grade tool, but it delivers scans at a very accessible price"; "the processed point clouds of 3DMakerPro Eagle are not winning the contest" [SSO] — [3Dsurvey](https://3dsurvey.si/7-slam-scanners-put-to-the-test/)
- Eagle, user comment: struggles in low-light indoor conditions [SSO] — [3DMakerpro Eagle page](https://geo.3dmakerpro.com/products/eagle?variant=54260661059952)
- Owl, All3DP review: a project that "looks promising on the tablet doesn't necessarily translate into a correctly registered point cloud"; stations no more than 5 m apart with line of sight [SSO] — [All3DP](https://all3dp.com/1/3dmakerpro-owl-scanning-big-on-a-smaller-budget/)
- General, 3Dsurvey indoor guide (March 2026): "lower-cost SLAM scanners demonstrated clear limitations for precision-critical tasks"; outcomes "often depend more on workflow choices than on the hardware itself"; FJD Trion P1 "decent results in short-range or well-overlapped scans" [SSO] — [3Dsurvey indoor guide](https://3dsurvey.si/slam-scanners-for-indoor-mapping-guide/); [3Dsurvey](https://3dsurvey.si/7-slam-scanners-put-to-the-test/)
- General: a multi-storey indoor SLAM paper notes that when a 16-line LiDAR moves horizontally, "the number of points scanned on the ground is relatively minor" — [arXiv 2202.08487](https://arxiv.org/pdf/2202.08487) [SSO]
- General: a vendor handheld-SLAM guide says a scanner carried perfectly level undersamples the ceiling, corridors are geometrically weak, and doors are "the silent killers of otherwise good scans" [SSO] — [Tersus handheld LiDAR SLAM guidance](https://tersus-gnss.com/file/document/handheld-lidar-slam-guidance)
- Wide-FOV comparison points: Owl 360° × 280° and CHCNAV RS7 360° × 189°, versus Raven 360° × 40° (vendor figures) [SSO] — [All3DP Owl](https://all3dp.com/4/3dmakerpro-owl-meet-the-lidar-scanner-that-captures-point-clouds-4k-hdr-panoramas-in-one-pass/); [GLG3D RS7](https://www.glg3d.com/chcnav-rs7)

### Inferences
- A 360° × 40° sensor (Raven, and the Pocket 3D family at the same FOV) will capture walls well but needs deliberate tilting or extra passes to fill floors and ceilings in small rooms, which matters for a Dollhouse view with complete surfaces.
- A 2 cm class accuracy is ample for floor plans and photo positions in a virtual tour; the practical risks for this buyer are coverage holes and mirror/glass artefacts, not centimetre accuracy.
- The Owl's 280° vertical coverage from a tripod would give the most complete room shells of anything under $2,600, at the cost of a slower station-by-station workflow and reported registration problems.

### Gaps
- No independent, measured small-room (residential) accuracy or completeness test of the Raven or Owl was found; the reviews are qualitative.
- The full text of the Lidar News Raven review and the 3Dsurvey comparison could not be read, so the quotes above are from search summaries and may lack context.
- No Reddit (r/LiDAR, r/3DScanning) threads on the Raven or Owl surfaced in search.
